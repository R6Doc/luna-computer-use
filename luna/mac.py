"""Computer Control layer for macOS: screenshots + mouse/keyboard via Quartz.

Needs Screen Recording + Accessibility permission for the terminal app running this.
Coordinates exposed to the model are a normalized 0-1000 grid (Qwen3-VL's native
convention), converted here to screen points, so Retina scaling never leaks upward.
"""
import base64
import io
import os
import subprocess
import tempfile
import time

import ApplicationServices as AX
import Quartz
from Foundation import NSURL
from PIL import Image

MAX_SHOT_WIDTH = 1280  # downscale screenshots to keep image tokens reasonable


def screen_size() -> tuple[float, float]:
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return b.size.width, b.size.height


DASHBOARD_TITLE = "Luna Computer Control"  # <title> of the web UI; its browser window is hidden from the model


def _windows():
    """On-screen windows, front to back."""
    return Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []


def _is_dashboard(w) -> bool:
    return DASHBOARD_TITLE in (w.get("kCGWindowName") or "")


def _capture_without_dashboard(path: str) -> bool:
    """Render the screen as if the dashboard window did not exist. False if there is no dashboard to hide."""
    wins = _windows()
    if not any(_is_dashboard(w) for w in wins):
        return False
    ids = [w["kCGWindowNumber"] for w in wins if not _is_dashboard(w) and w.get("kCGWindowOwnerPID") != os.getpid()]
    img = Quartz.CGWindowListCreateImageFromArray(Quartz.CGRectInfinite, ids, Quartz.kCGWindowImageBoundsIgnoreFraming)
    if img is None:
        return False
    dest = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(path), "public.png", 1, None)
    Quartz.CGImageDestinationAddImage(dest, img, None)
    return bool(Quartz.CGImageDestinationFinalize(dest))


def dashboard_covers(px: float, py: float) -> bool:
    """True if the topmost window at this screen point is the dashboard (a click there would hit the control panel)."""
    for w in _windows():
        if w.get("kCGWindowLayer", 0) != 0 or w.get("kCGWindowOwnerPID") == os.getpid():
            continue
        b = w["kCGWindowBounds"]
        if b["X"] <= px <= b["X"] + b["Width"] and b["Y"] <= py <= b["Y"] + b["Height"]:
            return _is_dashboard(w)
    return False


def screenshot_b64() -> str:
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        if not _capture_without_dashboard(f.name):
            subprocess.run(["screencapture", "-x", "-C", f.name], check=True)  # -C includes cursor
        img = Image.open(f.name).convert("RGB")
    if img.width > MAX_SHOT_WIDTH:
        img = img.resize((MAX_SHOT_WIDTH, round(img.height * MAX_SHOT_WIDTH / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


_ax_apps: dict = {}


def _pid_at(px: float, py: float):
    for w in _windows():
        if w.get("kCGWindowLayer", 0) != 0 or w.get("kCGWindowOwnerPID") == os.getpid() or _is_dashboard(w):
            continue
        b = w["kCGWindowBounds"]
        if b["X"] <= px <= b["X"] + b["Width"] and b["Y"] <= py <= b["Y"] + b["Height"]:
            return w["kCGWindowOwnerPID"]
    return None


def _ax_chain(px: float, py: float):
    """Roles/titles from the element under a screen point up to the window, via the Accessibility API."""
    pid = _pid_at(px, py)
    if pid is None:
        return None
    app = _ax_apps.setdefault(pid, AX.AXUIElementCreateApplication(pid))
    err, hit = AX.AXUIElementCopyElementAtPosition(app, px, py, None)
    if err != 0 or hit is None:
        return None
    out, cur = [], hit
    for _ in range(8):
        _, role = AX.AXUIElementCopyAttributeValue(cur, "AXRole", None)
        _, title = AX.AXUIElementCopyAttributeValue(cur, "AXTitle", None)
        out.append((str(role), str(title) if title else ""))
        err, parent = AX.AXUIElementCopyAttributeValue(cur, "AXParent", None)
        if err != 0 or parent is None:
            break
        cur = parent
    return out


def link_at(px: float, py: float):
    """Title of the link under this point, '' if a link without a title, None if not a link / unknown."""
    try:
        chain = _ax_chain(px, py)
    except Exception:
        return None
    for role, title in chain or []:
        if role == "AXLink":
            return title or ""
    return None


def avoid_links(px: float, py: float):
    """For text selection: if (px,py) is on a link, slide along the line (then neighbouring lines) to plain text.
    Returns (px, py, note). Raises if no plain text is nearby."""
    link = link_at(px, py)
    if link is None:
        return px, py, ""
    for dy in (0, 18, -18, 36, -36):
        for dx in range(14, 260, 14):
            for sign in (-1, 1):
                x, y = px + sign * dx, py + dy
                chain = None
                try:
                    chain = _ax_chain(x, y)
                except Exception:
                    pass
                if chain and chain[0][0] == "AXStaticText" and all(r != "AXLink" for r, _ in chain):
                    return x, y, f"(Your point was on the link '{link}', which would navigate away, so Luna selected from plain text next to it.)"
    raise ValueError(f"That point is on the link '{link}': clicking it navigates away. Choose a spot on plain black text, not blue.")


def _pt(x: float, y: float) -> tuple[float, float]:
    w, h = screen_size()
    return max(0, min(w - 1, x / 1000 * w)), max(0, min(h - 1, y / 1000 * h))


def _mouse(kind, x, y, button=Quartz.kCGMouseButtonLeft, clicks=1):
    ev = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
    Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, clicks)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def move(x, y):
    px, py = _pt(x, y)
    _mouse(Quartz.kCGEventMouseMoved, px, py)


hook_glide = None  # set by overlay: (px, py) -> animates agent cursor, blocks until it arrives
hook_pulse = None
hook_key = None   # (combo) -> keycap display
hook_text = None  # (text) -> typed-text display
hook_label = None  # (text) -> caption shown next to the agent cursor


def click(x, y, button="left", count=1):
    px, py = _pt(x, y)
    note = ""
    if count >= 2 and button == "left":
        px, py, note = avoid_links(px, py)
    if dashboard_covers(px, py):
        raise ValueError("That point is covered by the Luna control panel window, which is hidden from your screenshots. Do NOT click there. Bring the app you need to the front first (open_app or open_url), then click.")
    if hook_glide:
        hook_glide(px, py)
    if button == "right":
        down, up, b = Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight
    else:
        down, up, b = Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft
    _mouse(Quartz.kCGEventMouseMoved, px, py)
    time.sleep(0.05)
    for i in range(1, count + 1):
        _mouse(down, px, py, b, i)
        _mouse(up, px, py, b, i)
        if hook_pulse and i == 1:
            hook_pulse()
        time.sleep(0.05)
    return note


def drag(x1, y1, x2, y2):
    """Press at (x1,y1), move to (x2,y2) with the button held, release. Used to select text or move things."""
    import threading
    a, b = _pt(x1, y1), _pt(x2, y2)
    ax, ay, note = avoid_links(*a)
    a = (ax, ay)
    for px, py in (a, b):
        if dashboard_covers(px, py):
            raise ValueError("That point is covered by the Luna control panel window. Bring the target app to the front first.")
    if hook_glide:
        hook_glide(*a)
    _mouse(Quartz.kCGEventMouseMoved, *a)
    time.sleep(0.05)
    _mouse(Quartz.kCGEventLeftMouseDown, *a)
    if hook_glide:
        threading.Thread(target=hook_glide, args=b, daemon=True).start()  # cursor overlay travels while the real drag happens
    steps = 20
    for i in range(1, steps + 1):
        t = i / steps
        _mouse(Quartz.kCGEventLeftMouseDragged, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        time.sleep(0.03)
    _mouse(Quartz.kCGEventLeftMouseUp, *b)
    if hook_pulse:
        hook_pulse()
    return note


def scroll(direction: str, amount: int = 5):
    dy = {"up": amount, "down": -amount}.get(direction, 0)
    dx = {"left": amount, "right": -amount}.get(direction, 0)
    ev = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, dy * 3, dx * 3)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def type_text(text: str):
    """Paste via the clipboard: unicode key events are rejected by Spotlight and many apps (the beep)."""
    if hook_text:
        hook_text(text)
    old = subprocess.run(["pbpaste"], capture_output=True).stdout
    subprocess.run(["pbcopy"], input=text.encode(), check=True)
    time.sleep(0.05)
    key("cmd+v", show=False)
    time.sleep(0.25)  # let the target app read the pasteboard before restoring it
    subprocess.run(["pbcopy"], input=old, check=True)


KEYCODES = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
    "escape": 53, "esc": 53, "left": 123, "right": 124, "down": 125, "up": 126,
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "o": 31, "u": 32,
    "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
    "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29,
    "l_bracket": 33, "r_bracket": 30, "comma": 43, "period": 47, "slash": 44, "minus": 27, "equal": 24,
}
MODS = {
    "cmd": Quartz.kCGEventFlagMaskCommand, "command": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift, "alt": Quartz.kCGEventFlagMaskAlternate,
    "option": Quartz.kCGEventFlagMaskAlternate, "ctrl": Quartz.kCGEventFlagMaskControl,
    "control": Quartz.kCGEventFlagMaskControl,
}


def key(combo: str, show: bool = True):
    """e.g. 'cmd+space', 'return', 'cmd+shift+4'."""
    if show and hook_key:
        hook_key(combo)
    parts = [p.strip().lower() for p in combo.split("+")]
    flags, main = 0, None
    for p in parts:
        if p in MODS:
            flags |= MODS[p]
        else:
            main = p
    if main not in KEYCODES:
        raise ValueError(f"unsupported key '{main}'")
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, KEYCODES[main], down)
        Quartz.CGEventSetFlags(ev, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
    time.sleep(0.3)


def open_app(name: str):
    subprocess.run(["open", "-a", name], check=True)


def front_window() -> str:
    """'Safari - "Cabo San Lucas - Wikipedia"' for the frontmost real window (dashboard excluded)."""
    for w in _windows():
        if w.get("kCGWindowLayer", 0) == 0 and w.get("kCGWindowOwnerPID") != os.getpid() and not _is_dashboard(w):
            b = w["kCGWindowBounds"]
            if b["Width"] > 200 and b["Height"] > 200:
                return f'{w.get("kCGWindowOwnerName")} - "{w.get("kCGWindowName") or "untitled"}"'
    return "none"

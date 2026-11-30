"""Transparent click-through overlay with a white/blue 'agent cursor' that glides to each click target.
Must run its NSApplication loop on the main thread (see web.py); glide()/pulse() are safe from any thread."""
import math
import time

import AppKit
import objc
from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered, NSBezierPath,
                    NSColor, NSScreen, NSView, NSWindow, NSWindowStyleMaskBorderless)
from Foundation import NSMakeRect, NSTimer
from PyObjCTools import AppHelper

BLUE = (0.15, 0.45, 1.0)


class CursorView(NSView):
    def initWithFrame_(self, f):
        self = objc.super(CursorView, self).initWithFrame_(f)
        self.x = self.y = 0.0
        self.sx = self.sy = self.tx = self.ty = 0.0
        self.t0, self.dur = 0.0, 0.0
        self.visible = False
        self.ripple = None  # (x, y, start_time)
        self.label = ""
        self.banner = None  # (kind, title, detail, start_time)
        self.keys = []  # [(kind, [caps] | text, start_time)]
        return self

    def isFlipped(self):
        return True  # use top-left origin, same as CGEvent coordinates

    def tick_(self, _):
        now = time.time()
        if self.dur > 0:
            t = min(1.0, (now - self.t0) / self.dur)
            e = 1 - (1 - t) ** 3  # ease-out cubic
            self.x = self.sx + (self.tx - self.sx) * e
            self.y = self.sy + (self.ty - self.sy) * e
            if t >= 1.0:
                self.dur = 0
        self.setNeedsDisplay_(True)

    def draw_keys(self):
        now = time.time()
        self.keys = [k for k in self.keys if now - k[2] < 2.2][-3:]
        H, W = self.bounds().size.height, self.bounds().size.width
        y = H - 70 - 46 * (len(self.keys) - 1)
        for kind, content, t0 in self.keys:
            age = now - t0
            alpha = 1.0 if age < 1.6 else max(0.0, 1 - (age - 1.6) / 0.6)
            font = AppKit.NSFont.systemFontOfSize_weight_(17, 0.4)
            attrs = {AppKit.NSFontAttributeName: font, AppKit.NSForegroundColorAttributeName: NSColor.colorWithCalibratedWhite_alpha_(1, alpha)}
            items = [content] if kind == "text" else content
            sizes = [AppKit.NSString.stringWithString_(c).sizeWithAttributes_(attrs) for c in items]
            widths = [max(38, sz.width + 22) if kind != "text" else sz.width + 30 for sz in sizes]
            x = (W - (sum(widths) + 8 * (len(items) - 1))) / 2
            for c, sz, w in zip(items, sizes, widths):
                if kind == "text":
                    NSColor.colorWithCalibratedRed_green_blue_alpha_(*BLUE, 0.92 * alpha).setFill()
                else:
                    NSColor.colorWithCalibratedWhite_alpha_(0.1, 0.92 * alpha).setFill()
                r = NSMakeRect(x, y, w, 38)
                path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(r, 10, 10)
                path.fill()
                if kind != "text":
                    NSColor.colorWithCalibratedWhite_alpha_(1, 0.35 * alpha).setStroke()
                    path.setLineWidth_(1.2)
                    path.stroke()
                AppKit.NSString.stringWithString_(c).drawAtPoint_withAttributes_((x + (w - sz.width) / 2, y + (38 - sz.height) / 2), attrs)
                x += w + 8
            y += 46

    def draw_banner(self):
        if not self.banner:
            return
        kind, title, detail, t0 = self.banner
        age = time.time() - t0
        if age > 6.0:
            self.banner = None
            return
        pop = min(1.0, age / 0.25)                       # quick slide/fade in
        alpha = pop * (1.0 if age < 5.2 else max(0.0, 1 - (age - 5.2) / 0.8))
        W = self.bounds().size.width
        tf = AppKit.NSFont.systemFontOfSize_weight_(18, 0.6)
        df = AppKit.NSFont.systemFontOfSize_weight_(13, 0.2)
        ta = {AppKit.NSFontAttributeName: tf, AppKit.NSForegroundColorAttributeName: NSColor.colorWithCalibratedWhite_alpha_(1, alpha)}
        da = {AppKit.NSFontAttributeName: df, AppKit.NSForegroundColorAttributeName: NSColor.colorWithCalibratedWhite_alpha_(1, 0.85 * alpha)}
        ts = AppKit.NSString.stringWithString_(title).sizeWithAttributes_(ta)
        ds = AppKit.NSString.stringWithString_(detail).sizeWithAttributes_(da) if detail else None
        w = min(760, max(ts.width, ds.width if ds else 0) + 80)
        h = 62 if detail else 48
        x, y = (W - w) / 2, 64 - (1 - pop) * 20
        col = {"done": (0.10, 0.62, 0.36), "fail": (0.80, 0.22, 0.22), "stop": (0.35, 0.38, 0.45)}[kind]
        NSColor.colorWithCalibratedRed_green_blue_alpha_(*col, 0.96 * alpha).setFill()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, h), 16, 16).fill()
        icon = {"done": "\u2713", "fail": "\u2715", "stop": "\u25A0"}[kind]
        AppKit.NSString.stringWithString_(icon).drawAtPoint_withAttributes_((x + 20, y + (h - ts.height) / 2), ta)
        AppKit.NSString.stringWithString_(title).drawAtPoint_withAttributes_((x + 50, y + (8 if detail else (h - ts.height) / 2)), ta)
        if detail:
            AppKit.NSString.stringWithString_(detail).drawAtPoint_withAttributes_((x + 50, y + 34), da)

    def drawRect_(self, rect):
        self.draw_keys()
        self.draw_banner()
        if not self.visible:
            return
        x, y = self.x, self.y
        # blue glow
        for r, a in ((26, 0.10), (18, 0.18), (11, 0.28)):
            NSColor.colorWithCalibratedRed_green_blue_alpha_(*BLUE, a).setFill()
            NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x - r, y - r, 2 * r, 2 * r)).fill()
        # ripple
        if self.ripple:
            rx, ry, rs = self.ripple
            p = (time.time() - rs) / 0.5
            if p >= 1:
                self.ripple = None
            else:
                r = 8 + 34 * p
                NSColor.colorWithCalibratedRed_green_blue_alpha_(*BLUE, 0.9 * (1 - p)).setStroke()
                path = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(rx - r, ry - r, 2 * r, 2 * r))
                path.setLineWidth_(3)
                path.stroke()
        # action label pill next to the cursor
        if self.label:
            attrs = {AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(13, 0.3),
                     AppKit.NSForegroundColorAttributeName: NSColor.whiteColor()}
            ns = AppKit.NSString.stringWithString_(self.label)
            sz = ns.sizeWithAttributes_(attrs)
            bx, by = x + 18, y + 22
            NSColor.colorWithCalibratedRed_green_blue_alpha_(*BLUE, 0.95).setFill()
            NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(bx, by, sz.width + 20, sz.height + 8), 11, 11).fill()
            ns.drawAtPoint_withAttributes_((bx + 10, by + 4), attrs)
        # arrow: white body, blue outline
        pts = [(0, 0), (0, 17), (4.2, 13.2), (7, 20), (10, 18.8), (7.3, 12.3), (12.5, 12.3)]
        path = NSBezierPath.bezierPath()
        path.moveToPoint_((x + pts[0][0], y + pts[0][1]))
        for px, py in pts[1:]:
            path.lineToPoint_((x + px, y + py))
        path.closePath()
        NSColor.whiteColor().setFill()
        path.fill()
        NSColor.colorWithCalibratedRed_green_blue_alpha_(*BLUE, 1).setStroke()
        path.setLineWidth_(2)
        path.setLineJoinStyle_(1)
        path.stroke()


_view = None


def start(on_ready=None):
    """Blocks forever running the Cocoa loop. Call from the main thread."""
    global _view
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    frame = NSScreen.mainScreen().frame()
    win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
    win.setOpaque_(False)
    win.setBackgroundColor_(NSColor.clearColor())
    win.setIgnoresMouseEvents_(True)
    win.setLevel_(AppKit.NSScreenSaverWindowLevel)
    win.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorStationary
                               | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
    win.setSharingType_(1 if __import__("os").environ.get("LUNA_OVERLAY_VISIBLE_TO_CAPTURE") else 0)  # 0 hides it from screenshots
    _view = CursorView.alloc().initWithFrame_(NSMakeRect(0, 0, frame.size.width, frame.size.height))
    win.setContentView_(_view)
    win.orderFrontRegardless()
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1 / 60, _view, "tick:", None, True)
    if on_ready:
        on_ready()
    AppHelper.runEventLoop(installInterrupt=True)


def glide(x, y, duration=0.55):
    """Move the agent cursor to screen point (x, y); blocks until it arrives."""
    if _view is None:
        return

    def go():
        v = _view
        if not v.visible:
            v.x, v.y = x, y - 60  # first appearance: drop in from above
        v.visible = True
        v.sx, v.sy, v.tx, v.ty, v.t0, v.dur = v.x, v.y, x, y, time.time(), duration
    AppHelper.callAfter(go)
    time.sleep(duration + 0.05)


def pulse():
    if _view is None:
        return

    def go():
        _view.ripple = (_view.x, _view.y, time.time())
    AppHelper.callAfter(go)


def hide(delay=2.0):
    if _view is None:
        return
    time.sleep(delay)
    AppHelper.callAfter(lambda: (setattr(_view, "visible", False), setattr(_view, "label", "")))


def set_label(text: str):
    """Show the cursor (first time: screen centre) with a short caption of the current action."""
    if _view is None:
        return

    def go():
        v = _view
        if not v.visible:
            f = NSScreen.mainScreen().frame()
            v.x, v.y = f.size.width / 2, f.size.height / 2
            v.visible = True
        v.label = text
    AppHelper.callAfter(go)


_SYM = {"cmd": "\u2318", "command": "\u2318", "shift": "\u21e7", "alt": "\u2325", "option": "\u2325", "ctrl": "\u2303",
        "control": "\u2303", "return": "\u21a9", "enter": "\u21a9", "tab": "\u21e5", "space": "Space", "delete": "\u232b",
        "backspace": "\u232b", "escape": "\u238b", "esc": "\u238b", "left": "\u2190", "right": "\u2192", "up": "\u2191", "down": "\u2193"}


def show_key(combo: str):
    caps = [_SYM.get(p.strip().lower(), p.strip().upper()) for p in combo.split("+")]
    _push(("keys", caps, time.time()))


def show_text(text: str):
    t = text.replace("\n", " \u21a9 ")
    _push(("text", "\u2328  " + (t if len(t) <= 60 else t[:59] + "\u2026"), time.time()))


def _push(item):
    if _view is None:
        return
    AppHelper.callAfter(lambda: _view.keys.append(item))


def show_banner(kind: str, title: str, detail: str = ""):
    """kind: done | fail | stop. Big banner at the top of the screen, fades after ~6s."""
    if _view is None:
        return
    d = detail if len(detail) <= 90 else detail[:89] + "\u2026"
    AppHelper.callAfter(lambda: setattr(_view, "banner", (kind, title, d, time.time())))

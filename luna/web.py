"""Local web UI: python -m luna.web  ->  http://127.0.0.1:8765  (bound to localhost only)."""
import base64, json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import agent, mac, overlay

S = {"task": "", "started": 0, "ended": 0, "model": agent.MODEL, "running": False, "log": [], "shot": "", "pending": None, "result": "", "auto": False}
stop = threading.Event()
decision = threading.Event()
verdict = {"ok": False}


def log(m): S["log"].append(m)


def confirm(name, args):
    if S["auto"]:
        return True
    S["pending"] = {"name": name, "args": args}
    decision.clear()
    while not decision.wait(0.3):
        if stop.is_set():
            break
    S["pending"] = None
    return verdict["ok"] and not stop.is_set()


def announce(result: str):
    """Big on-screen banner + sound so you know the task ended without watching the dashboard."""
    import subprocess
    if result.startswith("DONE"):
        kind, title, sound = "done", "Task complete", "Glass"
    elif result.startswith("STOPPED"):
        kind, title, sound = "stop", "Task stopped", "Pop"
    else:
        kind, title, sound = "fail", "Task failed", "Basso"
    detail = result.split(":", 1)[1].strip() if ":" in result else ""
    overlay.show_banner(kind, title, detail)
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{sound}.aiff"])


def worker(task, auto, max_steps):
    try:
        S["result"] = agent.run(task, max_steps, auto, log=log, stop=stop,
                                on_shot=lambda b: S.__setitem__("shot", b), confirm=confirm)
    except Exception as e:
        S["result"] = f"ERROR: {e}"
    log(S["result"])
    announce(S["result"])
    S["running"] = False
    S["ended"] = time.time()
    overlay.hide()


class H(BaseHTTPRequestHandler):
    def _send(self, body, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        path = self.path.split("?", 1)[0]  # ignore cache-busting query strings
        if path == "/state":
            self._send(json.dumps({k: S[k] for k in ("model", "running", "log", "pending", "result", "started", "ended", "task")}))
        elif path == "/shot.jpg":
            b64 = S["shot"] if S["running"] and S["shot"] else mac.screenshot_b64()  # live preview when idle
            self._send(base64.b64decode(b64), "image/jpeg")
        else:
            self._send(PAGE(), "text/html")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        d = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/run" and not S["running"]:
            S.update(running=True, log=[], result="", auto=bool(d.get("auto")), started=time.time(), ended=0, task=d["task"])
            stop.clear()
            threading.Thread(target=worker, args=(d["task"], S["auto"], 40), daemon=True).start()
        elif self.path == "/stop":
            stop.set(); decision.set()
        elif self.path == "/decide":
            verdict["ok"] = bool(d.get("ok")); decision.set()
        self._send("{}")

    def log_message(self, *a): pass


import pathlib
PAGE = lambda: (pathlib.Path(__file__).parent / "index.html").read_bytes()  # re-read each request (hot reload)

if __name__ == "__main__":
    print("Luna UI: http://127.0.0.1:8765")
    mac.hook_glide, mac.hook_pulse, mac.hook_label = overlay.glide, overlay.pulse, overlay.set_label
    mac.hook_key, mac.hook_text = overlay.show_key, overlay.show_text
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 8765), H).serve_forever, daemon=True).start()
    overlay.start()  # Cocoa loop must own the main thread

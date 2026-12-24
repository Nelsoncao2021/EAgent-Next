"""Local HTTP + SSE server that hosts the UI and bridges it to the Python backend."""
import json
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import paths, winutil
from .logger import log

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}


class UiServer:
    def __init__(self, api, hub, web_dir, on_idle=None, start_port=17321):
        self.api = api
        self.hub = hub
        self.web_dir = web_dir
        self.token = secrets.token_urlsafe(18)
        self.last_seen = time.time()
        self.on_idle = on_idle
        self._stop = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # silence default access log
                pass

            # ---------------------------------------------------- helpers
            def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if body:
                    try:
                        self.wfile.write(body)
                    except Exception:
                        pass

            def _json(self, obj, code=200):
                self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

            def _authorized(self, query):
                tok = self.headers.get("X-Token") or (query.get("t") or [""])[0]
                return secrets.compare_digest(tok or "", outer.token)

            # ---------------------------------------------------- GET
            def do_GET(self):
                parts = urlsplit(self.path)
                path = parts.path
                query = parse_qs(parts.query)
                outer.last_seen = time.time()
                if path == "/events":
                    if not self._authorized(query):
                        self._json({"ok": False, "error": "unauthorized"}, 403)
                        return
                    return self._sse()
                if path in ("/", "/index.html"):
                    return self._static("index.html")
                if path == "/favicon.ico":
                    ico = paths.resource_path("app.ico")
                    if os.path.exists(ico):
                        return self._send(200, open(ico, "rb").read(), "image/x-icon")
                    return self._send(404, b"", "image/x-icon")
                if path == "/api/heartbeat":
                    outer.last_seen = time.time()
                    return self._send(204)
                if path.startswith("/api/"):
                    return self._json({"ok": False, "error": "use POST"}, 405)
                return self._static(path.lstrip("/"))

            def _static(self, rel):
                rel = rel.replace("\\", "/")
                if ".." in rel or rel.startswith("/"):
                    return self._send(403, b"forbidden", "text/plain")
                full = os.path.abspath(os.path.join(outer.web_dir, rel))
                if not full.startswith(os.path.abspath(outer.web_dir)):
                    return self._send(403, b"forbidden", "text/plain")
                if not os.path.isfile(full):
                    return self._send(404, b"not found", "text/plain")
                ext = os.path.splitext(full)[1].lower()
                try:
                    data = open(full, "rb").read()
                except Exception:
                    return self._send(500, b"read error", "text/plain")
                return self._send(200, data, MIME.get(ext, "application/octet-stream"))

            def _sse(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                try:
                    self.wfile.write(b": connected\n\n")
                    self.wfile.flush()
                except Exception:
                    return
                q = outer.hub.subscribe()
                outer.last_seen = time.time()
                try:
                    while not outer._stop.is_set():
                        try:
                            event, data = q.get(timeout=12)
                        except Exception:
                            try:
                                self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                            except Exception as exc:
                                log.warn("SSE 心跳写入失败: %s" % exc)
                                break
                            continue
                        payload = json.dumps({"event": event, "data": data}, ensure_ascii=False, default=str)
                        try:
                            self.wfile.write(("data: " + payload + "\n\n").encode("utf-8"))
                            self.wfile.flush()
                        except Exception as exc:
                            log.warn("SSE 推送失败（客户端已断开）: %s" % exc)
                            break
                        if event == "shutdown":
                            break
                finally:
                    outer.hub.unsubscribe(q)
                    log.info("SSE 连接结束")

            # ---------------------------------------------------- POST
            def do_POST(self):
                parts = urlsplit(self.path)
                path = parts.path
                outer.last_seen = time.time()
                if not path.startswith("/api/"):
                    return self._json({"ok": False, "error": "not found"}, 404)
                if not self._authorized(parse_qs(parts.query)):
                    return self._json({"ok": False, "error": "unauthorized"}, 403)
                name = path[5:].strip("/")
                if not name or name.startswith("_") or not hasattr(outer.api, name) or not callable(getattr(outer.api, name)):
                    return self._json({"__wrapped": True, "ok": False, "error": "unknown method: %s" % name}, 404)
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(length) if length else b"{}"
                    body = json.loads(raw.decode("utf-8") or "{}")
                    args = body.get("args") or []
                    if not isinstance(args, list):
                        args = [args]
                    result = getattr(outer.api, name)(*args)
                    self._json({"__wrapped": True, "ok": True, "data": result})
                except Exception as exc:  # noqa: BLE001
                    log.error("接口 %s 异常: %s" % (name, exc))
                    self._json({"__wrapped": True, "ok": False, "error": str(exc)}, 200)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", start_port), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._monitor = threading.Thread(target=self._idle_monitor, daemon=True)

    def start(self):
        self._thread.start()
        self._monitor.start()

    def stop(self):
        self._stop.set()
        try:
            self.httpd.shutdown()
        except Exception:
            pass

    def _idle_monitor(self):
        """Exit when the UI window has been closed (no heartbeat / no SSE client for a while)."""
        while not self._stop.wait(2.0):
            if self.hub.client_count() > 0:
                continue
            if time.time() - self.last_seen > 12:
                log.info("超过 12 秒未收到界面心跳，判定窗口已关闭")
                if self.on_idle:
                    try:
                        self.on_idle()
                    except Exception:
                        pass
                return

    def url(self, with_token=True):
        base = "http://127.0.0.1:%d/" % self.port
        return base + ("?t=" + self.token if with_token else "")


# --------------------------------------------------------------------------- UI window launcher
def _find_browser_exe():
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return ""


def _ui_window_exists():
    for w in winutil.enum_windows():
        if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["title"].startswith("EAgent Next"):
            return True
    return False


def open_ui_window(url, width=1280, height=840, profile=None):
    """Open the UI in a dedicated Chromium app window. Returns True when a window appeared."""
    profile = profile or paths.data_dir("ui_profile")
    exe = _find_browser_exe()
    if not exe:
        return False
    args = [
        exe,
        "--app=" + url,
        "--user-data-dir=" + profile,
        "--window-size=%d,%d" % (int(width), int(height)),
        "--no-first-run",
        "--no-default-browser-check",
        "--no-service-autorun",
        "--disable-sync",
        "--disable-background-mode",
        "--disable-component-update",
        "--disable-features=Translate,msEdgeTranslate,msEdgeSyncPromo,msEdgeFirstRunExperience,msEdgeIdentityFRE,"
        "msEdgeProfileImport,msEdgeWhatsNew,msEdgeWelcomePage,CalculateNativeWinOcclusion",
        "--disable-popup-blocking",
    ]
    try:
        creation = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(args, creationflags=creation, close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        log.error("启动界面窗口失败: %s" % exc)
        return False
    for _ in range(24):
        time.sleep(0.25)
        if _ui_window_exists():
            time.sleep(0.4)
            return True
    return False


def close_ui_window(profile=None):
    """Terminate the Chromium processes that belong to the UI profile."""
    profile = (profile or paths.data_dir("ui_profile")).replace("\\", "/").lower()
    try:
        import psutil
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                name = (p.info.get("name") or "").lower()
                if "msedge" not in name and "chrome" not in name:
                    continue
                cmd = " ".join(p.info.get("cmdline") or []).replace("\\", "/").lower()
                if profile in cmd and "--app=" in cmd:
                    p.terminate()
            except Exception:
                continue
    except Exception:
        pass

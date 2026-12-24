"""Minimal Chrome DevTools Protocol client + Edge/Chrome launcher for EAgent Next."""
import json
import os
import re
import subprocess
import time
import urllib.request

import psutil
import websocket

from . import paths, sites, winutil
from .logger import log

BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]

class CDPError(Exception):
    pass


def http_json(url, timeout=3):
    req = urllib.request.Request(url, headers={"User-Agent": "EAgentNext"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


class CDPClient:
    """Synchronous CDP connection. One request at a time (guarded by a lock)."""

    def __init__(self, ws_url, timeout=10):
        self.ws_url = ws_url
        self._lock = __import__("threading").RLock()
        self._id = 0
        self._closed = False
        self.ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True, max_size=None)
        self.ws.settimeout(timeout)

    def close(self):
        self._closed = True
        try:
            self.ws.close()
        except Exception:
            pass

    def send(self, method, params=None, timeout=10):
        with self._lock:
            if self._closed:
                raise CDPError("CDP connection closed")
            self._id += 1
            rid = self._id
            payload = {"id": rid, "method": method}
            if params is not None:
                payload["params"] = params
            try:
                self.ws.settimeout(timeout)
                self.ws.send(json.dumps(payload, ensure_ascii=False))
                deadline = time.time() + timeout
                while True:
                    left = deadline - time.time()
                    if left <= 0:
                        raise CDPError("CDP timeout: %s" % method)
                    self.ws.settimeout(max(0.2, left))
                    raw = self.ws.recv()
                    if not raw:
                        continue
                    try:
                        msg = json.loads(raw)
                    except Exception:
                        continue
                    if msg.get("id") == rid:
                        if "error" in msg:
                            raise CDPError("%s: %s" % (method, msg["error"].get("message", msg["error"])))
                        return msg.get("result", {})
            except CDPError:
                raise
            except Exception as exc:  # websocket errors / timeouts
                raise CDPError("CDP %s failed: %s" % (method, exc))

    def evaluate(self, expression, timeout=8, by_value=True, await_promise=False):
        params = {"expression": expression, "returnByValue": by_value}
        if await_promise:
            params["awaitPromise"] = True
        res = self.send("Runtime.evaluate", params, timeout=timeout)
        if res.get("exceptionDetails"):
            raise CDPError("JS exception: %s" % json.dumps(res["exceptionDetails"], ensure_ascii=False)[:300])
        return res.get("result", {})

    def eval_value(self, expression, timeout=8):
        r = self.evaluate(expression, timeout=timeout, by_value=True)
        return r.get("value")

    def eval_json(self, expression, timeout=8):
        val = self.eval_value(expression, timeout=timeout)
        if val is None:
            return None
        try:
            return json.loads(val)
        except Exception:
            return None


class BrowserManager:
    """Locates, launches and arranges the debug browser."""

    def __init__(self, config):
        self.config = config
        self._launched_pid = None

    def site(self, platform):
        return sites.get_site(self.config, platform)

    # ------------------------------------------------------------ discovery
    def browser_exe(self):
        custom = (self.config.get("browser_path") or "").strip().strip('"')
        if custom and os.path.exists(custom):
            return custom
        for c in BROWSER_CANDIDATES:
            if os.path.exists(c):
                return c
        return ""

    def port(self):
        return int(self.config.get("cdp_port") or 7891)

    def is_running(self):
        try:
            info = http_json("http://127.0.0.1:%d/json/version" % self.port(), timeout=1.5)
            return bool(info.get("webSocketDebuggerUrl"))
        except Exception:
            return False

    def version_info(self):
        try:
            return http_json("http://127.0.0.1:%d/json/version" % self.port(), timeout=1.5)
        except Exception:
            return None

    def pages(self):
        try:
            return http_json("http://127.0.0.1:%d/json" % self.port(), timeout=3)
        except Exception:
            return []

    def find_page(self, platform):
        cfg = sites.get_site(self.config, platform)
        rx = re.compile(cfg["url_match"])
        for p in self.pages():
            if p.get("type") == "page" and rx.search(p.get("url", "")):
                return p
        return None

    def _open_tab(self, url):
        """Ask a running debug browser to open a new tab (via the browser-level CDP socket)."""
        try:
            info = http_json("http://127.0.0.1:%d/json/version" % self.port(), timeout=2)
            ws_url = info.get("webSocketDebuggerUrl")
            if not ws_url:
                return False
            c = CDPClient(ws_url, timeout=4)
            try:
                r = c.send("Target.createTarget", {"url": url}, timeout=6)
                return bool(r.get("targetId"))
            finally:
                c.close()
        except Exception as exc:
            log.warn("复用调试浏览器打开新标签失败: %s" % exc)
            return False

    # ------------------------------------------------------------ launch/close
    def launch(self, platform):
        """Start the debug browser if needed. Returns (ok, message)."""
        cfg = sites.get_site(self.config, platform)
        port = self.port()
        if self.is_running():
            if self.find_page(platform):
                return True, "调试浏览器已在运行"
            # Reuse the running browser: open the platform page in a new tab.
            if self._open_tab(cfg["url"]):
                for _ in range(12):
                    time.sleep(0.3)
                    if self.find_page(platform):
                        return True, "已复用调试浏览器并打开平台页面"
            return True, "调试浏览器已在运行，但未能自动打开平台页面"

        exe = self.browser_exe()
        if not exe:
            return False, "未找到 Edge / Chrome，请在设置中指定浏览器路径"
        profile = paths.profile_dir()
        args = [
            exe,
            "--remote-debugging-port=%d" % port,
            "--user-data-dir=%s" % profile,
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-popup-blocking",
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--remote-allow-origins=*",
            "--disable-features=CalculateNativeWinOcclusion",
            "--disable-blink-features=AutomationControlled",
            "--test-type",
            "--app=%s" % cfg["url"],
        ]
        try:
            creation = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            proc = subprocess.Popen(args, creationflags=creation, close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._launched_pid = proc.pid
            log.info("已启动浏览器: %s" % exe)
        except Exception as exc:
            return False, "启动浏览器失败: %s" % exc

        for _ in range(40):
            time.sleep(0.5)
            if self.is_running():
                time.sleep(0.6)
                return True, "浏览器已启动，调试端口 %d 就绪" % port
        return False, "调试端口 %d 未就绪（浏览器可能启动失败）" % port

    def close(self):
        port = self.port()
        if not self.is_running():
            return True
        try:
            info = http_json("http://127.0.0.1:%d/json/version" % port, timeout=2)
            ws_url = info.get("webSocketDebuggerUrl")
            if ws_url:
                c = CDPClient(ws_url, timeout=3)
                try:
                    c.send("Browser.close", {}, timeout=3)
                except Exception:
                    pass
                c.close()
        except Exception:
            pass
        for _ in range(6):
            time.sleep(0.3)
            if not self.is_running():
                break
        if self.is_running():
            for pid in self._browser_pids():
                try:
                    psutil.Process(pid).terminate()
                except Exception:
                    pass
            time.sleep(0.5)
            for pid in self._browser_pids():
                try:
                    psutil.Process(pid).kill()
                except Exception:
                    pass
            time.sleep(0.3)
        return not self.is_running()

    def _browser_pids(self):
        """PIDs of browser processes that belong to our debug port/profile."""
        port = self.port()
        needle = "--remote-debugging-port=%d" % port
        pids = set()
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cmd = " ".join(proc.info.get("cmdline") or [])
                name = (proc.info.get("name") or "").lower()
                if needle in cmd and ("chrome" in name or "msedge" in name):
                    pids.add(proc.info["pid"])
            except Exception:
                continue
        return pids

    # ------------------------------------------------------------ window helpers
    def browser_windows(self):
        pids = self._browser_pids()
        out = []
        for w in winutil.enum_windows():
            if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["rect"][2] > 300 and w["rect"][3] > 200:
                if not pids or w["pid"] in pids:
                    out.append(w)
        if not out:
            for w in winutil.enum_windows():
                if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["rect"][2] > 300 and w["rect"][3] > 200:
                    out.append(w)
        return out

    def browser_hwnd(self, platform):
        cfg = sites.get_site(self.config, platform)
        wins = self.browser_windows()
        for w in wins:
            t = (w.get("title") or "").lower()
            if any(k.lower() in t for k in cfg.get("title_match", [])):
                return w["hwnd"]
        return wins[0]["hwnd"] if wins else 0

    def focus_browser(self, platform):
        hwnd = self.browser_hwnd(platform)
        if not hwnd:
            return False, "未找到浏览器窗口"
        winutil.set_foreground(hwnd)
        return True, "已切换到浏览器窗口"

    def dock_side_by_side(self, own_hwnd, platform):
        """Arrange our window on the left and the browser on the right."""
        hwnd = self.browser_hwnd(platform)
        if not hwnd or not own_hwnd:
            return False, "未找到可并排的窗口"
        sw, sh = winutil.screen_size()
        # undo maximize
        winutil.user32.ShowWindow(hwnd, winutil.SW_RESTORE)
        winutil.user32.ShowWindow(own_hwnd, winutil.SW_RESTORE)
        left_w = int(sw * 0.42)
        gap = 0
        winutil.move_window(own_hwnd, 0, 0, left_w - gap, sh - 40)
        winutil.move_window(hwnd, left_w, 0, sw - left_w, sh - 40)
        winutil.set_foreground(hwnd)
        return True, "已并排：左侧 EAgent Next / 右侧浏览器"

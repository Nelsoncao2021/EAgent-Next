"""EAgent Next - application entry point (local UI server + Chromium app window)."""
import ctypes
import json
import os
import sys
import threading
import time
import webbrowser

from app import paths, winutil
from app import server as ui_server
from app.app import Api
from app.events import EventHub
from app.logger import log


def _set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _single_instance():
    """Returns a mutex handle, or None when another instance is already running."""
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Global\\EAgentNext_SingleInstance_v2")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except Exception:
        return True


def _runtime_file():
    return os.path.join(paths.data_root(), "runtime.json")


def _attach_to_existing():
    """Second launch: just bring the already-running instance's window back."""
    try:
        with open(_runtime_file(), "r", encoding="utf-8") as f:
            info = json.load(f)
        url = info.get("url")
        if not url:
            return False
        for w in winutil.enum_windows():
            if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["title"].startswith("EAgent Next"):
                winutil.set_foreground(w["hwnd"])
                return True
        return ui_server.open_ui_window(url)
    except Exception:
        return False


def main():
    _set_dpi_aware()
    mutex = _single_instance()
    if mutex is None:
        if _attach_to_existing():
            return
        ctypes.windll.user32.MessageBoxW(None, "[EAgent Next] 程序已在后台运行，不要多开~", "EAgent Next", 0x40)
        return

    hub = EventHub()
    shutdown = threading.Event()
    api = Api(hub, on_quit=shutdown.set)

    srv = None
    for port in range(17321, 17345):
        try:
            srv = ui_server.UiServer(api, hub, paths.web_dir(), on_idle=shutdown.set, start_port=port)
            break
        except OSError:
            continue
    if srv is None:
        ctypes.windll.user32.MessageBoxW(None, "无法启动本地界面服务（端口 17321-17344 均被占用）。", "EAgent Next", 0x30)
        return
    srv.start()

    cfg = api._config.all()
    win = cfg.get("window") or {}
    width = max(1000, int(win.get("w") or 1280))
    height = max(680, int(win.get("h") or 840))
    url = srv.url()
    try:
        with open(_runtime_file(), "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "port": srv.port, "url": url, "started": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    except Exception:
        pass

    log.info("EAgent Next %s 启动（数据目录：%s，界面端口：%d）" % (paths.APP_VERSION, paths.data_root(), srv.port))
    if api._config.legacy_note:
        log.info(api._config.legacy_note)

    opened = False
    if os.environ.get("EAGENT_NO_UI_WINDOW") == "1":
        log.info("EAGENT_NO_UI_WINDOW=1，跳过自动打开界面窗口")
    else:
        opened = ui_server.open_ui_window(url, width, height)
        if not opened:
            log.warn("未能创建独立应用窗口，改用默认浏览器打开界面")
            webbrowser.open(url)
    api._set_ready()

    def probe():
        time.sleep(1.0)
        try:
            api.emit("diagnose", api._agent.diagnose())
        except Exception:
            pass
        try:
            from app import skills as _skills
            api.emit("skills", {"skills": _skills.list_skills()})
        except Exception:
            pass
    threading.Thread(target=probe, daemon=True).start()

    try:
        while not shutdown.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass

    api.shutdown()
    srv.stop()
    ui_server.close_ui_window()
    try:
        os.remove(_runtime_file())
    except Exception:
        pass
    time.sleep(0.4)
    os._exit(0)


if __name__ == "__main__":
    main()

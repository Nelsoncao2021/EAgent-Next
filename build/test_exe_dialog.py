"""Verify the native folder picker works inside the packaged exe (tkinter bundled) and returns on cancel."""
import ctypes, json, os, shutil, subprocess, sys, tempfile, threading, time
import requests
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from app import winutil

EXE = os.path.join(ROOT, "dist", "EAgentNext.exe")
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_dialog_test")
shutil.rmtree(DATA, ignore_errors=True)
env = dict(os.environ, EAGENT_NEXT_DATA=DATA, EAGENT_NO_UI_WINDOW="1")
proc = subprocess.Popen([EXE], env=env, cwd=ROOT)
try:
    rt = os.path.join(DATA, "runtime.json")
    t0 = time.time()
    while not os.path.exists(rt) and time.time() - t0 < 30:
        time.sleep(0.3)
    info = json.load(open(rt, encoding="utf-8"))
    base = "http://127.0.0.1:%d" % info["port"]
    token = info["url"].split("?t=")[1]
    result = {}
    def call():
        r = requests.post(base + "/api/choose_workdir", json={"args": []}, headers={"X-Token": token}, timeout=60)
        result["resp"] = r.json()
    th = threading.Thread(target=call, daemon=True)
    th.start()
    dlg = None
    t1 = time.time()
    while time.time() - t1 < 10:
        time.sleep(0.4)
        for w in winutil.enum_windows():
            if w["visible"] and w["title"] in ("选择文件夹", "浏览文件夹", "Select Folder") and w["class"] == "#32770":
                dlg = w
                break
        if dlg:
            break
    print("dialog:", dlg)
    if dlg:
        ctypes.windll.user32.PostMessageW(dlg["hwnd"], 0x0010, 0, 0)  # WM_CLOSE
    th.join(timeout=10)
    print("api response:", result.get("resp"))
    print("DIALOG TEST OK" if dlg and result.get("resp", {}).get("data", {}).get("cancelled") else "DIALOG TEST FAILED")
    requests.post(base + "/api/quit_app", json={"args": []}, headers={"X-Token": token}, timeout=5)
    time.sleep(2)
finally:
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass

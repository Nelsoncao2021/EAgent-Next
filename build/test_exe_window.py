"""Launch the packaged exe in normal (windowed) mode, screenshot the window, close it, verify exit."""
import os, sys, time, subprocess, tempfile, shutil, ctypes
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from app import winutil
from PIL import ImageGrab
import psutil

DATA = os.path.join(tempfile.gettempdir(), "eagent_next_exe_window")
shutil.rmtree(DATA, ignore_errors=True)
env = dict(os.environ, EAGENT_NEXT_DATA=DATA)
env.pop("EAGENT_NO_UI_WINDOW", None)
proc = subprocess.Popen([os.path.join(ROOT, "dist", "EAgentNext.exe")], env=env, cwd=ROOT)
hwnd = 0
try:
    t0 = time.time()
    while time.time() - t0 < 30:
        time.sleep(0.5)
        for w in winutil.enum_windows():
            if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["title"].startswith("EAgent Next") and w["rect"][2] > 600:
                hwnd = w["hwnd"]
                break
        if hwnd and time.time() - t0 > 7:
            break
    if not hwnd:
        print("WINDOW_NOT_FOUND")
        logdir = os.path.join(DATA, "logs")
        if os.path.isdir(logdir):
            for f in os.listdir(logdir):
                print(open(os.path.join(logdir, f), encoding="utf-8").read()[-2000:])
    else:
        winutil.set_foreground(hwnd)
        time.sleep(1.5)
        x, y, w, h = winutil.get_window_rect(hwnd)
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        img.save(os.path.join(ROOT, "build", "exe_window_shot.png"))
        print("WINDOW OK", (x, y, w, h), "shot saved")
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        t1 = time.time()
        while time.time() - t1 < 35:
            time.sleep(1)
            if proc.poll() is not None:
                print("exe exited after %.1fs code=%s" % (time.time() - t1, proc.returncode))
                break
        else:
            print("EXE_STILL_RUNNING")
finally:
    if proc.poll() is None:
        try:
            p = psutil.Process(proc.pid)
            for c in p.children(recursive=True):
                try: c.kill()
                except Exception: pass
            p.kill()
        except Exception:
            pass
print("DONE")

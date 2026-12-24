"""Launch the real app (with its Chromium app window), screenshot the window, then close it and verify clean exit."""
import os, sys, time, subprocess, tempfile, shutil, json
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from app import winutil
from PIL import ImageGrab
import psutil, ctypes

DATA = os.path.join(tempfile.gettempdir(), "eagent_next_window_test")
if "--keep" not in sys.argv:
    shutil.rmtree(DATA, ignore_errors=True)
out = os.path.join(ROOT, "build", "window_shot.png")
env = dict(os.environ, EAGENT_NEXT_DATA=DATA)
env.pop("EAGENT_NO_UI_WINDOW", None)
proc = subprocess.Popen([os.path.join(ROOT, ".venv", "Scripts", "python.exe"), os.path.join(ROOT, "main.py")], env=env, cwd=ROOT,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
hwnd = 0
try:
    t0 = time.time()
    while time.time() - t0 < 30:
        time.sleep(0.5)
        for w in winutil.enum_windows():
            if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["title"].startswith("EAgent Next") and w["rect"][2] > 600:
                hwnd = w["hwnd"]
                print("WINDOW:", w)
                break
        if hwnd and time.time() - t0 > 6:
            break
    if not hwnd:
        print("WINDOW_NOT_FOUND")
        print(open(os.path.join(DATA, "logs", os.listdir(os.path.join(DATA, "logs"))[0]), encoding="utf-8").read()[-1500:])
    else:
        winutil.set_foreground(hwnd)
        time.sleep(1.2)
        x, y, w, h = winutil.get_window_rect(hwnd)
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        img.save(out)
        print("SHOT", out, img.size, "title:", winutil.enum_windows() and [ww["title"] for ww in winutil.enum_windows() if ww["hwnd"] == hwnd])
        # close the window like a user clicking X
        print("closing window with WM_CLOSE...")
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        t1 = time.time()
        while time.time() - t1 < 40:
            time.sleep(1)
            if proc.poll() is not None:
                print("backend exited after %.1fs, code %s" % (time.time() - t1, proc.returncode))
                break
        else:
            print("BACKEND_STILL_RUNNING after 40s")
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

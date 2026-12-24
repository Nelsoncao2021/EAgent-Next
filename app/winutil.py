"""Small ctypes helpers around Win32 APIs used by EAgent Next."""
import ctypes
import ctypes.wintypes as wt
import os
import sys

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x2
SW_HIDE = 0
SW_SHOW = 5
SW_RESTORE = 9
SW_MAXIMIZE = 3
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
SM_CXSCREEN = 0
SM_CYSCREEN = 1

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
KEYEVENTF_KEYUP = 0x0002


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _argtypes():
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindow.argtypes = [wt.HWND]
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowTextLengthW.argtypes = [wt.HWND]
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.GetForegroundWindow.restype = wt.HWND
    user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_void_p]


_argtypes()

EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def enum_windows():
    """Return list of dicts for all top-level windows."""
    out = []

    def _cb(hwnd, lparam):
        try:
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 2)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 255)
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            r = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            out.append({
                "hwnd": int(hwnd),
                "title": buf.value,
                "class": cls.value,
                "pid": int(pid.value),
                "visible": bool(user32.IsWindowVisible(hwnd)),
                "rect": (r.left, r.top, r.right - r.left, r.bottom - r.top),
            })
        except Exception:
            pass
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return out


def own_hwnd():
    """Top-level visible window owned by the current process."""
    pid = os.getpid()
    best = None
    for w in enum_windows():
        if w["pid"] == pid and w["visible"] and w["rect"][2] > 300 and w["rect"][3] > 200:
            best = w["hwnd"]
    return best or 0


def ui_hwnd():
    """Top-level window of the EAgent Next UI (Chromium app window hosted in another process)."""
    best = 0
    best_area = 0
    for w in enum_windows():
        if w["class"] == "Chrome_WidgetWin_1" and w["visible"] and w["title"].startswith("EAgent Next"):
            area = w["rect"][2] * w["rect"][3]
            if area > best_area:
                best_area = area
                best = w["hwnd"]
    return best or own_hwnd()


def show_window(hwnd, cmd):
    if hwnd:
        user32.ShowWindow(hwnd, cmd)


def set_alpha(hwnd, alpha):
    """Set whole-window opacity (0..255). 255 restores."""
    if not hwnd:
        return
    try:
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not (style & WS_EX_LAYERED):
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
        user32.SetLayeredWindowAttributes(hwnd, 0, max(0, min(255, int(alpha))), LWA_ALPHA)
    except Exception:
        pass


def clear_alpha(hwnd):
    if not hwnd:
        return
    try:
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
    except Exception:
        pass


def set_topmost(hwnd, topmost=True):
    if not hwnd:
        return False
    ok = user32.SetWindowPos(hwnd, HWND_TOPMOST if topmost else HWND_NOTOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    return bool(ok)


def set_foreground(hwnd):
    if not hwnd:
        return False
    try:
        user32.ShowWindow(hwnd, SW_RESTORE)
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def move_window(hwnd, x, y, w, h):
    if not hwnd:
        return False
    return bool(user32.MoveWindow(hwnd, int(x), int(y), int(w), int(h), True))


def get_window_rect(hwnd):
    r = RECT()
    if hwnd and user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return (r.left, r.top, r.right - r.left, r.bottom - r.top)
    return (0, 0, 0, 0)


def screen_size():
    return user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)


def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def set_cursor_pos(x, y):
    return bool(user32.SetCursorPos(int(x), int(y)))


def mouse_click(x, y, action=0):
    """action: 0 left single, 1 left double, 2 right single, 3 right double."""
    set_cursor_pos(x, y)
    down, up = (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP) if action in (2, 3) else (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
    times = 2 if action in (1, 3) else 1
    for _ in range(times):
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)
        if times > 1:
            import time
            time.sleep(0.08)
    return True


def press_keys(vk_codes):
    codes = [int(c) for c in vk_codes if c]
    for vk in codes:
        user32.keybd_event(vk, 0, 0, 0)
        import time
        time.sleep(0.02)
    for vk in reversed(codes):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        import time
        time.sleep(0.02)
    return True


def is_admin():
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_as_admin():
    """Relaunch current executable elevated. Returns True when launched."""
    try:
        if getattr(sys, "frozen", False):
            exe, params = sys.executable, ""
        else:
            exe = sys.executable
            params = '"%s"' % os.path.abspath(sys.argv[0])
        rc = shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1)
        return rc > 32
    except Exception:
        return False


def set_titlebar_dark(hwnd, dark=True):
    """Enable/disable immersive dark title bar (Win10 2004+ / Win11)."""
    if not hwnd:
        return
    try:
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old)
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(hwnd), ctypes.c_uint(attr), ctypes.byref(value), ctypes.sizeof(value))
            if res == 0:
                break
    except Exception:
        pass


def set_window_icon(hwnd, ico_path):
    if not hwnd or not ico_path or not os.path.exists(ico_path):
        return
    try:
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        hicon = user32.LoadImageW(None, ico_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
        if hicon:
            WM_SETICON = 0x0080
            user32.SendMessageW(hwnd, WM_SETICON, 1, hicon)
            user32.SendMessageW(hwnd, WM_SETICON, 0, hicon)
    except Exception:
        pass

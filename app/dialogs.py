"""Native file/folder pickers backed by tkinter (runs on a dedicated thread)."""
import os
import queue
import threading

_q = queue.Queue()
_started = False
_lock = threading.Lock()


def _worker():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    while True:
        req = _q.get()
        if req is None:
            break
        kind, initial, result_q = req
        try:
            if kind == "folder":
                path = filedialog.askdirectory(parent=root, title="选择文件夹", initialdir=initial or os.path.expanduser("~"))
                result_q.put(path or "")
            else:
                paths = filedialog.askopenfilenames(parent=root, title="选择文件", initialdir=initial or os.path.expanduser("~"))
                result_q.put(list(paths or []))
        except Exception as exc:  # noqa: BLE001
            result_q.put(exc)
        try:
            root.update()
        except Exception:
            pass
    try:
        root.destroy()
    except Exception:
        pass


def _ensure():
    global _started
    with _lock:
        if not _started:
            threading.Thread(target=_worker, daemon=True).start()
            _started = True


def pick_folder(initial=""):
    _ensure()
    q = queue.Queue()
    _q.put(("folder", initial, q))
    res = q.get()
    if isinstance(res, Exception):
        raise res
    return res


def pick_files(initial=""):
    _ensure()
    q = queue.Queue()
    _q.put(("files", initial, q))
    res = q.get()
    if isinstance(res, Exception):
        raise res
    return res

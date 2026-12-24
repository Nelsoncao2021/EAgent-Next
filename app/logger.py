"""Thread-safe application logger with live subscribers (UI log panel)."""
import collections
import os
import threading
import time

from . import paths


class Logger:
    def __init__(self):
        self._lock = threading.Lock()
        self._buf = collections.deque(maxlen=3000)
        self._subs = []
        self._file = None
        self._day = ""
        self._last_push = 0.0

    def subscribe(self, fn):
        with self._lock:
            self._subs.append(fn)

    def _open(self):
        day = time.strftime("%Y%m%d")
        if self._file and self._day == day:
            return
        try:
            if self._file:
                self._file.close()
            self._file = open(os.path.join(paths.log_dir(), "run-%s.log" % day), "a", encoding="utf-8")
            self._day = day
        except Exception:
            self._file = None

    def log(self, level, msg):
        ts = time.strftime("%H:%M:%S")
        entry = {"t": ts, "ts": time.time(), "level": level, "msg": str(msg)}
        with self._lock:
            self._buf.append(entry)
            try:
                self._open()
                if self._file:
                    self._file.write("[%s] [%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), level, msg))
                    self._file.flush()
            except Exception:
                pass
            subs = list(self._subs)
        for fn in subs:
            try:
                fn(entry)
            except Exception:
                pass

    def debug(self, msg):
        self.log("debug", msg)

    def info(self, msg):
        self.log("info", msg)

    def ok(self, msg):
        self.log("ok", msg)

    def warn(self, msg):
        self.log("warn", msg)

    def error(self, msg):
        self.log("error", msg)

    def history(self, limit=800):
        with self._lock:
            return list(self._buf)[-limit:]

    def clear(self):
        with self._lock:
            self._buf.clear()

    def log_dir(self):
        return paths.log_dir()


log = Logger()

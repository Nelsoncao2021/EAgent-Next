"""Tool parsing + local execution (PowerShell, upload, screenshot, zoom, mouse/keyboard, open, topmost)."""
import os
import re
import subprocess
import threading
import time

import psutil
from PIL import Image, ImageDraw, ImageGrab

from . import paths, winutil
from .logger import log

MARK = "_完全保留本行注释"

TOOL_MARKERS = [
    ("ps", "# EAgent_ps_识别头" + MARK, "# EAgent_ps_识别尾" + MARK),
    ("upload", "EAgent_上传文件_识别头" + MARK, "EAgent_上传文件_识别尾" + MARK),
    ("screenshot", "EAgent_getjpg_识别头" + MARK, "EAgent_getjpg_识别尾" + MARK),
    ("zoom", "EAgent_图片放大_识别头" + MARK, "EAgent_图片放大_识别尾" + MARK),
    ("topmost", "EAgent_窗口_置顶_识别头" + MARK, "EAgent_窗口_置顶_识别尾" + MARK),
    ("mouse", "EAgent_mouse_simulate_识别头" + MARK, "EAgent_mouse_simulate_识别尾" + MARK),
    ("keyboard", "EAgent_keyboard_识别头" + MARK, "EAgent_keyboard_识别尾" + MARK),
    ("open", "EAgent_open_识别头" + MARK, "EAgent_open_识别尾" + MARK),
]

TOOL_LABELS = {
    "ps": "执行 PowerShell",
    "upload": "上传文件给 AI",
    "screenshot": "屏幕截图",
    "zoom": "图片放大分割",
    "topmost": "窗口置顶",
    "mouse": "模拟鼠标",
    "keyboard": "模拟键盘",
    "open": "打开文件",
}

MAX_UPLOAD_FILES = 20


class ToolCall:
    def __init__(self, kind, head, tail, raw, payload):
        self.kind = kind
        self.head = head
        self.tail = tail
        self.raw = raw
        self.payload = payload

    def to_dict(self):
        return {"kind": self.kind, "label": TOOL_LABELS.get(self.kind, self.kind), "code": self.payload.strip()}


def mid(text, start, end):
    i = text.find(start)
    if i < 0:
        return ""
    i += len(start)
    j = text.find(end, i)
    if j < 0:
        return text[i:]
    return text[i:j]


def parse_tool(reply):
    """Return ToolCall for the first recognised tool marker in the AI reply, or None."""
    if not reply:
        return None
    best = None
    for kind, head, tail in TOOL_MARKERS:
        i = reply.find(head)
        if i >= 0 and (best is None or i < best[0]):
            best = (i, kind, head, tail)
    if not best:
        return None
    _, kind, head, tail = best
    payload = mid(reply, head, tail)
    if not payload.strip():
        return None
    return ToolCall(kind, head, tail, reply, payload)


class ToolExecutor:
    def __init__(self, config, emit=None):
        self.config = config
        self.emit = emit or (lambda *a, **k: None)
        self._proc = None
        self._lock = threading.Lock()
        self._cancelled = threading.Event()

    # ------------------------------------------------------------------ process control
    def cancel(self):
        self._cancelled.set()
        with self._lock:
            proc = self._proc
        if proc is not None:
            self._kill_tree(proc)

    def reset_cancel(self):
        self._cancelled.clear()

    @staticmethod
    def _kill_tree(proc):
        try:
            p = psutil.Process(proc.pid)
            for ch in p.children(recursive=True):
                try:
                    ch.kill()
                except Exception:
                    pass
            p.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def kill_powershell(self):
        """Kill lingering powershell/pwsh processes (original 'auto kill ps' behaviour)."""
        killed = 0
        for name in ("powershell.exe", "pwsh.exe"):
            try:
                for p in psutil.process_iter(["pid", "name"]):
                    if (p.info.get("name") or "").lower() == name:
                        try:
                            p.kill()
                            killed += 1
                        except Exception:
                            pass
            except Exception:
                pass
        if killed:
            log.info("已清理 %d 个残留 PowerShell 进程" % killed)

    # ------------------------------------------------------------------ PowerShell
    def run_powershell(self, code, on_start=None):
        d = paths.temp_dir()
        ts = time.strftime("%H%M%S") + "_%03d" % (int(time.time() * 1000) % 1000)
        ps1 = os.path.join(d, "ps_%s.ps1" % ts)
        out_file = os.path.join(d, "ps_%s_out.txt" % ts)
        wrapper = os.path.join(d, "_run_wrapper.ps1")
        if not os.path.exists(wrapper):
            with open(wrapper, "w", encoding="utf-8-sig") as f:
                f.write(
                    "param([string]$ScriptPath,[string]$OutFile)\r\n"
                    "$ProgressPreference='SilentlyContinue'\r\n"
                    "try { [Console]::OutputEncoding=[Text.Encoding]::UTF8 } catch {}\r\n"
                    "$global:LASTEXITCODE=0\r\n"
                    "& $ScriptPath *>&1 | Out-File -FilePath $OutFile -Encoding utf8\r\n"
                    "if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) { Add-Content -Path $OutFile -Value ('[exit code] ' + $LASTEXITCODE) -Encoding utf8 }\r\n"
                )
        header = "# EAgent Next | %s\r\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write(header + code)
        try:
            if os.path.exists(out_file):
                os.remove(out_file)
        except Exception:
            pass
        log.info("执行 PowerShell 脚本: %s" % os.path.basename(ps1))
        if on_start:
            on_start(ps1)
        flags = 0x08000000  # CREATE_NO_WINDOW
        if self.config.get("show_console"):
            flags = 0x00000010  # CREATE_NEW_CONSOLE
        args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", wrapper,
                "-ScriptPath", ps1, "-OutFile", out_file]
        t0 = time.time()
        try:
            proc = subprocess.Popen(args, creationflags=flags, cwd=paths.temp_dir())
        except Exception as exc:
            return {"ok": False, "output": "", "error": "无法启动 PowerShell: %s" % exc, "ps1": ps1, "out_file": out_file, "elapsed": 0}
        with self._lock:
            self._proc = proc
        timeout = int(self.config.get("tool_timeout") or 0)
        while proc.poll() is None:
            if self._cancelled.is_set():
                self._kill_tree(proc)
                with self._lock:
                    self._proc = None
                return {"ok": False, "cancelled": True, "output": "", "error": "已停止", "ps1": ps1, "out_file": out_file, "elapsed": time.time() - t0}
            if timeout and time.time() - t0 > timeout:
                self._kill_tree(proc)
                with self._lock:
                    self._proc = None
                return {"ok": False, "timeout": True, "output": "", "error": "脚本执行超时（%d 秒）" % timeout, "ps1": ps1, "out_file": out_file, "elapsed": time.time() - t0}
            time.sleep(0.08)
        with self._lock:
            self._proc = None
        output = ""
        if os.path.exists(out_file):
            raw = open(out_file, "rb").read()
            output = raw.decode("utf-8-sig", errors="replace")
        output = output.replace("\ufeff", "").lstrip("?").replace("\r\n", "\n").strip("\n")
        log.info("PowerShell 执行结束（退出码 %s，输出 %d 字符，%.1fs）" % (proc.returncode, len(output), time.time() - t0))
        return {"ok": proc.returncode == 0, "output": output, "error": "", "ps1": ps1, "out_file": out_file, "elapsed": time.time() - t0}

    # ------------------------------------------------------------------ other tools
    def screenshot(self):
        d = paths.temp_dir()
        out = os.path.join(d, "屏幕截图.jpg")
        try:
            if os.path.exists(out):
                os.remove(out)
        except Exception:
            pass
        own = winutil.own_hwnd()
        ui = winutil.ui_hwnd()
        for h in {own, ui}:
            winutil.show_window(h, winutil.SW_HIDE)
        time.sleep(0.28)
        try:
            img = ImageGrab.grab(all_screens=False).convert("RGB")
            logical_w, logical_h = winutil.screen_size()
            phys_w, phys_h = img.size
            scale_x = phys_w / float(logical_w) if logical_w else 1.0
            scale_y = phys_h / float(logical_h) if logical_h else 1.0
            mx, my = winutil.cursor_pos()
            px, py = mx * scale_x, my * scale_y
            half = 10 * scale_x
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            dr = ImageDraw.Draw(overlay)
            dr.rectangle([px - half, py - half, px + half, py + half], fill=(255, 225, 0, 150))
            img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
            img.save(out, "JPEG", quality=88)
        except Exception as exc:
            log.error("截图失败: %s" % exc)
            return {"ok": False, "error": "截图失败: %s" % exc}
        finally:
            for h in {own, ui}:
                winutil.show_window(h, winutil.SW_SHOW)
        return {
            "ok": True, "path": out, "phys_w": phys_w, "phys_h": phys_h,
            "logical_w": logical_w, "logical_h": logical_h, "mouse": (mx, my),
        }

    def zoom_image(self, src, cols, rows):
        d = paths.temp_dir()
        cols = max(1, min(6, cols or 2))
        rows = max(1, min(6, rows or 2))
        if cols * rows > MAX_UPLOAD_FILES:
            return {"ok": False, "error": "分割数量 %dx%d 超过 %d 张上限" % (cols, rows, MAX_UPLOAD_FILES)}
        try:
            img = Image.open(src).convert("RGB")
        except Exception as exc:
            return {"ok": False, "error": "无法打开图片 %s: %s" % (src, exc)}
        w, h = img.size
        files = []
        idx = 0
        for r in range(rows):
            for c in range(cols):
                idx += 1
                x0, x1 = int(w * c / cols), int(w * (c + 1) / cols)
                y0, y1 = int(h * r / rows), int(h * (r + 1) / rows)
                part = img.crop((x0, y0, x1, y1))
                fp = os.path.join(d, "图片放大_%d.jpg" % idx)
                part.save(fp, "JPEG", quality=90)
                files.append(fp)
        return {"ok": True, "files": files, "cols": cols, "rows": rows}

    def open_path(self, path, args=""):
        try:
            if not path or not os.path.exists(path):
                return {"ok": False, "error": "路径不存在: %s" % path}
            if args.strip():
                subprocess.Popen('"%s" %s' % (path, args.strip()), shell=True)
            else:
                os.startfile(path)  # noqa: S606
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": "打开失败: %s" % exc}

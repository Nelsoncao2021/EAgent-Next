"""Built-in skills: unpack the bundled 7z archive and describe SKILL.md folders."""
import os
import re
import shutil
import threading

from . import paths
from .logger import log

_INDEX_CACHE = None
_EXTRACT_LOCK = threading.Lock()


def ensure_skills(force=False):
    """Extract bundled skills into the data SKILL directory once. Returns skills dir."""
    dst = paths.skills_dir()
    marker = os.path.join(dst, ".extracted_v3")
    if os.path.exists(marker) and not force:
        return dst
    with _EXTRACT_LOCK:
        if os.path.exists(marker) and not force:
            return dst
        return _extract(dst, marker, force)


def _extract(dst, marker, force=False):
    src = paths.resource_path("skills.7z")
    if not os.path.exists(src):
        return dst
    tmp = dst + "_tmp_%d" % os.getpid()
    try:
        import py7zr
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        with py7zr.SevenZipFile(src, mode="r") as z:
            z.extractall(path=tmp)
        # Archive layout: EAgent内置/<skill folders> + 用户自定义/. Flatten skills into SKILL/.
        def move_children(src_root):
            for name in os.listdir(src_root):
                s = os.path.join(src_root, name)
                d = os.path.join(dst, name)
                if os.path.isdir(s):
                    if os.path.exists(d):
                        shutil.rmtree(d, ignore_errors=True)
                    shutil.move(s, d)
        for top in os.listdir(tmp):
            p = os.path.join(tmp, top)
            if not os.path.isdir(p):
                continue
            if top == "EAgent内置":
                move_children(p)
            else:
                d = os.path.join(dst, top)
                if os.path.exists(d):
                    shutil.rmtree(d, ignore_errors=True)
                shutil.move(p, d)
        shutil.rmtree(tmp, ignore_errors=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write("ok")
        log.info("已解压内置技能包到 %s" % dst)
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(tmp, ignore_errors=True)
        log.warn("解压内置技能包失败: %s" % exc)
    return dst


def _parse_frontmatter(text):
    name, desc = "", ""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if m:
        block = m.group(1)
        for line in block.splitlines():
            if re.match(r"^\s*name\s*:", line):
                name = line.split(":", 1)[1].strip().strip("\"'")
            elif re.match(r"^\s*description\s*:", line):
                desc = line.split(":", 1)[1].strip().strip("\"'")
            elif desc and line.startswith(" ") and not re.match(r"^\s*\w+\s*:", line):
                desc += " " + line.strip()
    if not name:
        h = re.search(r"^#\s+(.+)$", text, re.M)
        if h:
            name = h.group(1).strip()
    return name, desc


def list_skills():
    global _INDEX_CACHE
    root = ensure_skills()
    out = []
    try:
        for name in sorted(os.listdir(root), key=lambda s: s.lower()):
            if name.startswith(".") or name.startswith("_"):
                continue
            d = os.path.join(root, name)
            if not os.path.isdir(d):
                continue
            md = os.path.join(d, "SKILL.md")
            disp, desc = name, ""
            if os.path.exists(md):
                try:
                    text = open(md, "r", encoding="utf-8", errors="replace").read()
                    n, desc = _parse_frontmatter(text)
                    disp = n or name
                except Exception:
                    pass
            files = 0
            for _, _, fs in os.walk(d):
                files += len(fs)
            out.append({"id": name, "name": disp, "description": desc[:400], "files": files, "path": d})
    except Exception as exc:  # noqa: BLE001
        log.warn("读取技能列表失败: %s" % exc)
    _INDEX_CACHE = out
    return out

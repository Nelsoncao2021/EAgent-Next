"""Work-directory snapshots and change reports (replaces the old external diff PowerShell script)."""
import difflib
import hashlib
import html
import json
import os
import time

from .logger import log

IGNORE_DIRS = {".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode", "$RECYCLE.BIN", "System Volume Information"}
MAX_FILES = 20000
HASH_LIMIT = 4 * 1024 * 1024      # hash files up to 4 MB
COPY_LIMIT = 512 * 1024           # keep a copy of text files up to 512 KB for diff rendering
TEXT_EXTS = {".txt", ".md", ".py", ".js", ".ts", ".json", ".html", ".htm", ".css", ".xml", ".yml", ".yaml", ".ini", ".cfg",
             ".csv", ".log", ".ps1", ".bat", ".cmd", ".c", ".cpp", ".h", ".hpp", ".java", ".cs", ".go", ".rs", ".php", ".sql",
             ".sh", ".toml", ".vue", ".jsx", ".tsx", ".svg", ".gitignore", ".env"}


def _is_text(path, ext):
    if ext in TEXT_EXTS:
        return True
    try:
        with open(path, "rb") as f:
            chunk = f.read(4096)
        return b"\x00" not in chunk
    except Exception:
        return False


def snapshot(workdir, snap_dir):
    """Create a manifest (+text copies) of workdir. Returns manifest dict."""
    files = {}
    content_dir = os.path.join(snap_dir, "files")
    os.makedirs(content_dir, exist_ok=True)
    count = 0
    for root, dirs, names in os.walk(workdir):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for n in names:
            if count >= MAX_FILES:
                break
            full = os.path.join(root, n)
            rel = os.path.relpath(full, workdir)
            try:
                st = os.stat(full)
            except Exception:
                continue
            if not os.path.isfile(full):
                continue
            ext = os.path.splitext(n)[1].lower()
            rec = {"size": st.st_size, "mtime": st.st_mtime_ns, "sha1": ""}
            if st.st_size <= HASH_LIMIT:
                try:
                    h = hashlib.sha1()
                    with open(full, "rb") as f:
                        for chunk in iter(lambda: f.read(262144), b""):
                            h.update(chunk)
                    rec["sha1"] = h.hexdigest()
                except Exception:
                    pass
            if st.st_size <= COPY_LIMIT and _is_text(full, ext):
                dst = os.path.join(content_dir, rel)
                try:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with open(full, "rb") as f:
                        data = f.read()
                    with open(dst, "wb") as f:
                        f.write(data)
                    rec["text_copy"] = True
                except Exception:
                    pass
            files[rel.replace("\\", "/")] = rec
            count += 1
    manifest = {"workdir": workdir, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "files": files}
    with open(os.path.join(snap_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False)
    return manifest


def load_manifest(snap_dir):
    try:
        with open(os.path.join(snap_dir, "manifest.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def diff_manifests(old, new):
    a = (old or {}).get("files", {})
    b = (new or {}).get("files", {})
    added = sorted(k for k in b if k not in a)
    removed = sorted(k for k in a if k not in b)
    changed = []
    for k in sorted(set(a) & set(b)):
        ra, rb = a[k], b[k]
        if ra.get("sha1") and rb.get("sha1"):
            if ra["sha1"] != rb["sha1"]:
                changed.append(k)
        elif ra.get("size") != rb.get("size") or ra.get("mtime") != rb.get("mtime"):
            changed.append(k)
    return {"added": added, "removed": removed, "changed": changed}


def _read_text(path, limit=400000):
    try:
        raw = open(path, "rb").read(limit)
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                return raw.decode(enc)
            except Exception:
                continue
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _diff_html(old_text, new_text, rel):
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    out = ['<div class="file"><div class="fname">✎ %s</div><pre class="diff">' % html.escape(rel)]
    for line in difflib.unified_diff(old_lines, new_lines, lineterm="", n=2):
        esc = html.escape(line)
        if line.startswith("+++") or line.startswith("---"):
            cls = "meta"
        elif line.startswith("@@"):
            cls = "hunk"
        elif line.startswith("+"):
            cls = "add"
        elif line.startswith("-"):
            cls = "del"
        else:
            cls = "ctx"
        out.append('<span class="%s">%s</span>' % (cls, esc))
    out.append("</pre></div>")
    return "".join(out)


def make_report(snap_dir, workdir, out_html, title="工作目录变更报告"):
    old = load_manifest(snap_dir)
    new = snapshot(workdir, os.path.join(os.path.dirname(snap_dir), "_diff_new"))
    if not old:
        d = {"added": [], "removed": [], "changed": []}
    else:
        d = diff_manifests(old, new)
    total = len(d["added"]) + len(d["removed"]) + len(d["changed"])
    parts = []
    if d["added"]:
        parts.append('<div class="file"><div class="fname add">＋ 新增文件</div><ul>' +
                     "".join("<li>%s</li>" % html.escape(x) for x in d["added"]) + "</ul></div>")
    if d["removed"]:
        parts.append('<div class="file"><div class="fname del">－ 删除文件</div><ul>' +
                     "".join("<li>%s</li>" % html.escape(x) for x in d["removed"]) + "</ul></div>")
    for rel in d["changed"]:
        old_copy = os.path.join(snap_dir, "files", rel)
        new_path = os.path.join(workdir, rel)
        old_rec = (old or {}).get("files", {}).get(rel, {})
        if os.path.exists(old_copy) and os.path.exists(new_path):
            parts.append(_diff_html(_read_text(old_copy), _read_text(new_path), rel))
        else:
            parts.append('<div class="file"><div class="fname">✎ %s（二进制或大文件已修改）</div></div>' % html.escape(rel))
    doc = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>%s</title>
<style>
body{margin:0;background:#0f1419;color:#d7dee8;font-family:"Segoe UI","Microsoft YaHei",sans-serif;padding:28px 34px}
h1{font-size:22px;margin:0 0 6px}.sub{color:#8b98a9;font-size:13px;margin-bottom:18px}
.stats{display:flex;gap:12px;margin-bottom:22px}.stat{background:#18202b;border:1px solid #263244;border-radius:10px;padding:12px 18px}
.stat b{font-size:20px;display:block}.add-c{color:#4ade80}.del-c{color:#f87171}.mod-c{color:#fbbf24}
.file{background:#131a23;border:1px solid #223042;border-radius:10px;margin-bottom:14px;overflow:hidden}
.fname{padding:9px 14px;background:#18222f;font-size:13px;font-weight:600;color:#93c5fd}
.fname.add{color:#4ade80}.fname.del{color:#f87171}
ul{margin:8px 0;padding-left:26px}li{font-family:Consolas,monospace;font-size:13px;line-height:1.7}
pre.diff{margin:0;padding:10px 14px;overflow-x:auto;font-family:Consolas,"Cascadia Mono",monospace;font-size:12.5px;line-height:1.55}
pre.diff span{display:block;white-space:pre}.add{background:#123524;color:#86efac}.del{background:#3b1717;color:#fca5a5}
.hunk{color:#93c5fd}.meta{color:#8b98a9}.ctx{color:#b6c2d1}
.empty{color:#8b98a9;padding:30px;text-align:center}
</style></head><body><h1>%s</h1><div class="sub">目录：%s ｜ 生成时间：%s</div>
<div class="stats"><div class="stat"><b class="add-c">%d</b>新增</div><div class="stat"><b class="del-c">%d</b>删除</div>
<div class="stat"><b class="mod-c">%d</b>修改</div></div>%s</body></html>""" % (
        html.escape(title), html.escape(title), html.escape(workdir), time.strftime("%Y-%m-%d %H:%M:%S"),
        len(d["added"]), len(d["removed"]), len(d["changed"]),
        "".join(parts) if total else '<div class="empty">没有检测到任何文件变化</div>')
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(doc)
    return {"added": d["added"], "removed": d["removed"], "changed": d["changed"], "total": total, "html": out_html}

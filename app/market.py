"""DSH market integration: browse the curated DSH plugin catalog and install skills into EAgent Next.

Catalog source: awesome-dsh-plugin (https://awesome-dsh-plugin.com/plugins.json).
DSH plugins are npm/cordis packages for DeepSeek Harness, so EAgent Next cannot load them
directly. For plugins whose GitHub repository ships a SKILL.md (Agent Skill), this module
downloads the repo tarball and installs that skill into the EAgent Next SKILL directory so it
becomes immediately available to the assistant. For all other plugins, the UI offers copying
the native ``dsh plugin add`` command or handing the README to the assistant for installation.
"""
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
import time
from urllib.parse import urlsplit

import requests

from . import paths, skills
from .logger import log

CATALOG_URLS = [
    "https://awesome-dsh-plugin.com/plugins.json",
    "https://cdn.jsdelivr.net/npm/dsh-plugin-catalog/index.json",
    "https://dshmarket.com/index.json",
]
CACHE_TTL = 6 * 3600          # refresh catalog at most once every 6 hours
MAX_TARBALL = 120 * 1024 * 1024   # some popular repos exceed 30 MB (e.g. billion-context)
MAX_SKILL_DIR = 8 * 1024 * 1024
MAX_FILES = 1200
USER_AGENT = "EAgentNext-Market/2.0"

_LOCK = threading.RLock()
_MEM = {"data": None, "mtime": 0}
_DSH_MEM = {"mtime": 0, "info": None}


def _market_dir():
    d = os.path.join(paths.data_root(), "market")
    os.makedirs(d, exist_ok=True)
    return d


def _cache_path():
    return os.path.join(_market_dir(), "catalog.json")


def _installed_path():
    return os.path.join(_market_dir(), "installed.json")


# ------------------------------------------------------------------ catalog
def _valid_catalog(data):
    return isinstance(data, dict) and isinstance(data.get("plugins"), list) and len(data["plugins"]) > 0


def _fetch_catalog(timeout=25):
    last_err = ""
    for url in CATALOG_URLS:
        try:
            r = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            data = r.json()
            if not _valid_catalog(data):
                last_err = "目录结构无效: %s" % url
                continue
            tmp = _cache_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, _cache_path())
            _MEM["data"] = data
            _MEM["mtime"] = time.time()
            log.info("已更新 DSH 插件目录：%d 个插件" % len(data["plugins"]))
            return data, {"offline": False, "source": url, "error": ""}
        except Exception as exc:  # noqa: BLE001
            last_err = "%s: %s" % (url, exc)
            log.warn("拉取 DSH 目录失败 %s" % last_err)
    return None, {"offline": True, "source": "", "error": last_err}


def load_catalog(force=False, timeout=25):
    """Return (catalog, meta). Uses in-memory / on-disk cache; falls back to cache when offline."""
    with _LOCK:
        cache = _cache_path()
        now = time.time()
        if not force:
            if _MEM["data"] is not None and now - _MEM["mtime"] < CACHE_TTL:
                return _MEM["data"], {"offline": False, "source": "memory", "error": ""}
            if os.path.exists(cache) and now - os.path.getmtime(cache) < CACHE_TTL:
                try:
                    data = json.load(open(cache, "r", encoding="utf-8"))
                    if _valid_catalog(data):
                        _MEM["data"] = data
                        _MEM["mtime"] = now
                        return data, {"offline": False, "source": "cache", "error": ""}
                except Exception:
                    pass
        data, meta = _fetch_catalog(timeout=timeout)
        if data is not None:
            return data, meta
        # offline fallback: stale cache is better than nothing
        if os.path.exists(cache):
            try:
                stale = json.load(open(cache, "r", encoding="utf-8"))
                if _valid_catalog(stale):
                    _MEM["data"] = stale
                    _MEM["mtime"] = now
                    meta["offline"] = True
                    meta["source"] = "stale-cache"
                    return stale, meta
            except Exception:
                pass
        return {"plugins": [], "categories": {}, "count": 0, "updated": ""}, meta


def _repo_of(url):
    """Extract 'owner/repo' from a GitHub URL (ignoring /tree/... subpaths)."""
    try:
        parts = [p for p in urlsplit(url or "").path.split("/") if p]
        if len(parts) >= 2 and parts[1]:
            return parts[0] + "/" + parts[1].replace(".git", "")
    except Exception:
        pass
    return ""


def _normalize(raw, categories=None):
    cats = categories or {}
    cat = raw.get("category") or ""
    desc = raw.get("description") or {}
    if isinstance(desc, str):
        desc = {"zh": desc}
    zh = (desc.get("zh") or "").strip()
    en = (desc.get("en") or "").strip()
    owner = raw.get("owner") or ""
    name = raw.get("name") or ""
    npm = raw.get("npm") or ""
    install = raw.get("install") or ("dsh plugin --profile web add %s" % npm if npm else "")
    return {
        "id": "%s/%s" % (owner, name),
        "name": name,
        "owner": owner,
        "repo": _repo_of(raw.get("url")),
        "npm": npm,
        "version": raw.get("version") or "",
        "category": cat,
        "category_label": (cats.get(cat) or {}).get("zh") or cat,
        "description": (zh or en)[:600],
        "description_en": en[:600],
        "url": raw.get("url") or "",
        "page": raw.get("page") or "",
        "install": install,
        "tarball": raw.get("tarball") or "",
        "capabilities": raw.get("capabilities") or [],
        "capabilityRedLines": raw.get("capabilityRedLines") or [],
        "stars": int(raw.get("stars") or 0),
        "downloads": int(raw.get("downloads") or 0),
        "icon": raw.get("icon") or "",
        "added": raw.get("added") or "",
    }


def categories():
    data, meta = load_catalog()
    out = []
    for key, val in (data.get("categories") or {}).items():
        out.append({"id": key, "name": (val or {}).get("zh") or key, "en": (val or {}).get("en") or key})
    out.sort(key=lambda x: x["name"])
    return {"ok": True, "categories": out, "updated": data.get("updated", ""), "count": data.get("count", 0),
            "offline": meta.get("offline", False), "error": meta.get("error", "")}


def status():
    data, meta = load_catalog()
    return {"ok": True, "count": len(data.get("plugins") or []), "updated": data.get("updated", ""),
            "cached": os.path.exists(_cache_path()), "offline": meta.get("offline", False),
            "source": meta.get("source", ""), "error": meta.get("error", ""),
            "installed": len(read_installed())}


def find_entry(plugin_id):
    """Look up a raw catalog entry by 'owner/name' (or by npm package name)."""
    data, _ = load_catalog()
    target = (plugin_id or "").strip()
    for raw in data.get("plugins") or []:
        if "%s/%s" % (raw.get("owner", ""), raw.get("name", "")) == target:
            return raw
    for raw in data.get("plugins") or []:
        if raw.get("npm") == target or raw.get("name") == target:
            return raw
    return None


def search(q="", category="", sort="downloads", page=1, page_size=24, force=False):
    data, meta = load_catalog(force=force)
    raws = data.get("plugins") or []
    cats = data.get("categories") or {}
    q = (q or "").strip().lower()
    terms = [t for t in re.split(r"\s+", q) if t] if q else []
    filtered = []
    for raw in raws:
        if category and raw.get("category") != category:
            continue
        if terms:
            blob = " ".join(str(raw.get(k) or "") for k in ("name", "owner", "npm", "category", "install"))
            d = raw.get("description") or {}
            if isinstance(d, dict):
                blob += " " + str(d.get("zh") or "") + " " + str(d.get("en") or "")
            else:
                blob += " " + str(d)
            blob = blob.lower()
            if not all(t in blob for t in terms):
                continue
        filtered.append(raw)
    if sort == "stars":
        filtered.sort(key=lambda x: int(x.get("stars") or 0), reverse=True)
    elif sort == "added":
        filtered.sort(key=lambda x: str(x.get("added") or ""), reverse=True)
    elif sort == "name":
        filtered.sort(key=lambda x: str(x.get("name") or "").lower())
    else:
        filtered.sort(key=lambda x: int(x.get("downloads") or 0), reverse=True)
    try:
        page = max(1, int(page or 1))
    except Exception:
        page = 1
    try:
        page_size = max(1, min(60, int(page_size or 24)))
    except Exception:
        page_size = 24
    start = (page - 1) * page_size
    chunk = filtered[start:start + page_size]
    installed_ids = {x.get("id") for x in read_installed()}
    items = [_normalize(x, cats) for x in chunk]
    for it in items:
        it["installed"] = it["id"] in installed_ids
    return {"ok": True, "items": items, "total": len(filtered), "page": page, "page_size": page_size,
            "pages": (len(filtered) + page_size - 1) // page_size,
            "updated": data.get("updated", ""), "catalog_count": len(raws),
            "offline": meta.get("offline", False), "error": meta.get("error", "")}


def detail(plugin_id):
    raw = find_entry(plugin_id)
    if not raw:
        return {"ok": False, "error": "插件不存在于目录中"}
    data, meta = load_catalog()
    item = _normalize(raw, data.get("categories") or {})
    item["installed"] = any(x.get("id") == item["id"] for x in read_installed())
    return {"ok": True, "item": item, "raw_page": raw.get("page") or "", "offline": meta.get("offline", False)}


# ------------------------------------------------------------------ installed registry
def read_installed():
    p = _installed_path()
    if not os.path.exists(p):
        return []
    try:
        d = json.load(open(p, "r", encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _write_installed(rows):
    p = _installed_path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def installed():
    rows = read_installed()
    have = {s["id"] for s in skills.list_skills()}
    for r in rows:
        r["present"] = r.get("skill_id") in have
    return {"ok": True, "installed": rows}


def install_command(plugin_id):
    raw = find_entry(plugin_id)
    if not raw:
        return {"ok": False, "error": "插件不存在于目录中"}
    item = _normalize(raw)
    return {"ok": True, "id": item["id"], "name": item["name"],
            "command": item["install"], "npm": item["npm"], "url": item["url"], "page": item["page"]}


def ai_install_prompt(plugin_id):
    """Build a self-contained prompt asking the assistant to install a DSH plugin via its README."""
    raw = find_entry(plugin_id)
    if not raw:
        return {"ok": False, "error": "插件不存在于目录中"}
    item = _normalize(raw)
    text = (
        "请帮我安装 DSH 插件 %s（%s）。\n"
        "仓库地址：%s\n"
        "目录安装命令：%s\n"
        "请先读取该仓库的 README / SKILL.md 核实安装方式与安全风险，再按原版工具协议逐步执行；"
        "涉及写入或执行脚本前请先征求我确认。"
    ) % (item["name"], item["owner"], item["url"] or item["page"], item["install"])
    return {"ok": True, "text": text, "item": item}


# ------------------------------------------------------------------ skill installation
def _safe_slug(text):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", (text or "").strip()).strip("-._")
    return slug[:60] or "dsh-plugin"


def _download_bytes(url, timeout=40):
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host not in ("codeload.github.com", "github.com"):
        raise ValueError("不允许从该主机下载插件源码: %s" % host)
    r = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT}, stream=True)
    r.raise_for_status()
    buf = io.BytesIO()
    total = 0
    for chunk in r.iter_content(65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_TARBALL:
            raise ValueError("插件源码包超过 %d MB 限制" % (MAX_TARBALL // 1024 // 1024))
        buf.write(chunk)
    return buf.getvalue()


def _tarball_urls(repo, raw=None):
    """Candidate tarball URLs, including release tarball and the repo's default branch."""
    owner_repo = repo.strip("/")
    urls = []
    # 1. catalog-provided prebuilt release tarball (fastest, no build scripts)
    tarball = (raw or {}).get("tarball") or ""
    if tarball.startswith("https://") and urlsplit(tarball).hostname in ("github.com", "codeload.github.com"):
        urls.append(tarball)
    # 2. default branch discovered via GitHub API (handles develop / trunk / etc.)
    try:
        r = requests.get("https://api.github.com/repos/%s" % owner_repo,
                         headers={"User-Agent": USER_AGENT}, timeout=8)
        if r.status_code == 200:
            branch = (r.json() or {}).get("default_branch")
            if branch and re.match(r"^[A-Za-z0-9._/-]+$", branch):
                urls.append("https://codeload.github.com/%s/tar.gz/refs/heads/%s" % (owner_repo, branch))
    except Exception:
        pass
    # 3. common branches / HEAD
    urls += [
        "https://codeload.github.com/%s/tar.gz/HEAD" % owner_repo,
        "https://codeload.github.com/%s/tar.gz/refs/heads/main" % owner_repo,
        "https://codeload.github.com/%s/tar.gz/refs/heads/master" % owner_repo,
    ]
    # deduplicate preserving order
    out, seen = [], set()
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _collect_skill_dirs(tar_bytes):
    """Extract SKILL.md-bearing directories from a GitHub tarball into a temp dir."""
    tmp = os.path.join(_market_dir(), "_dl_%d" % os.getpid())
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    count = 0
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            name = member.name.replace("\\", "/")
            parts = [p for p in name.split("/") if p]
            if not parts or any(p in (".git", "node_modules", "__pycache__") or p.startswith(".") for p in parts[:-1]):
                continue
            # strip top-level "<repo>-<commit>/" prefix
            target = os.path.join(tmp, *parts[1:]) if len(parts) > 1 else os.path.join(tmp, parts[0])
            abs_target = os.path.abspath(target)
            if not abs_target.startswith(os.path.abspath(tmp) + os.sep):
                continue
            if count >= MAX_FILES:
                break
            fobj = tf.extractfile(member)
            if fobj is None:
                continue
            data = fobj.read(MAX_SKILL_DIR)
            os.makedirs(os.path.dirname(abs_target), exist_ok=True)
            with open(abs_target, "wb") as out:
                out.write(data)
            count += 1
    found = []
    for root, dirs, files in os.walk(tmp):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__") and not d.startswith(".")]
        if "SKILL.md" in files:
            found.append(root)
    # Prefer top-level / shallow SKILL.md directories; drop nested ones inside an already chosen dir.
    found.sort(key=lambda p: (p.count(os.sep), p))
    picked = []
    for root in found:
        if any(root.startswith(p + os.sep) for p in picked):
            continue
        picked.append(root)
        if len(picked) >= 5:
            break
    return tmp, picked


def _unique_skill_id(base, used):
    sid = base
    n = 2
    while sid in used:
        sid = "%s-%d" % (base, n)
        n += 1
    used.add(sid)
    return sid


def install_skill(plugin_id=None, url=None):
    """Install a DSH plugin's SKILL.md into EAgent Next's SKILL directory.

    Returns {"ok": bool, "skills": [...], "installed": [...], "message": ...}.
    """
    raw = find_entry(plugin_id) if plugin_id else None
    if raw is None and not url:
        return {"ok": False, "error": "插件不存在于目录中"}
    repo = _repo_of(url or (raw.get("url") if raw else ""))
    if not repo and not raw:
        return {"ok": False, "error": "无法解析插件 GitHub 仓库地址"}
    item = _normalize(raw) if raw else {"id": plugin_id or repo, "name": (repo or "plugin").split("/")[-1],
                                       "owner": (repo or "/").split("/")[0], "url": url or "", "npm": "",
                                       "install": ""}
    pid = item["id"]

    tar_bytes = None
    last_err = ""
    for turl in (_tarball_urls(repo, raw) if repo else []):
        try:
            tar_bytes = _download_bytes(turl, timeout=60)
            break
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
    if tar_bytes is None:
        return {"ok": False, "error": "下载插件源码失败：%s" % last_err}

    tmp, dirs = _collect_skill_dirs(tar_bytes)
    if not dirs:
        shutil.rmtree(tmp, ignore_errors=True)
        dsh = detect_dsh()
        hint = ("该插件没有 SKILL.md，属于 DSH 原生插件，请点「装到 DSH」按钮直接安装。"
                if dsh.get("available") else
                "该插件仓库中未找到 SKILL.md，无法作为 EAgent Next 技能安装。可复制 DSH 命令或交给 AI 安装。")
        return {"ok": False, "error": hint, "suggest_dsh": bool(dsh.get("available"))}
    try:
        skill_root = skills.ensure_skills()
        existing = {x["id"] for x in skills.list_skills()}
        used = set(existing)
        rows = read_installed()
        # remove previous installation of the same plugin
        rows = [r for r in rows if r.get("id") != pid]
        added = []
        base = _safe_slug(item["npm"] or item["name"])
        for i, src in enumerate(dirs):
            sid = _unique_skill_id(base if len(dirs) == 1 else "%s-%d" % (base, i + 1), used)
            dst = os.path.join(skill_root, sid)
            if os.path.exists(dst):
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
            added.append({
                "id": pid,
                "name": item["name"],
                "owner": item["owner"],
                "url": item["url"],
                "install": item["install"],
                "skill_id": sid,
                "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "source": "dsh-market",
            })
        rows = added + rows
        _write_installed(rows)
        log.ok("已从 DSH 市场安装技能：%s（%d 个技能目录）" % (item["name"], len(added)))
        return {"ok": True, "skills": added, "installed": rows,
                "message": "已安装为 %d 个 EAgent Next 技能" % len(added)}
    except Exception as exc:  # noqa: BLE001
        log.error("安装 DSH 插件技能失败: %s" % exc)
        return {"ok": False, "error": "安装失败: %s" % exc}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def uninstall_skill(plugin_id):
    rows = read_installed()
    keep = []
    removed = []
    skill_root = skills.ensure_skills()
    for r in rows:
        if r.get("id") == plugin_id:
            sid = r.get("skill_id")
            d = os.path.join(skill_root, sid) if sid else ""
            if sid and os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
            removed.append(r)
        else:
            keep.append(r)
    if not removed:
        return {"ok": False, "error": "未找到已安装的插件"}
    _write_installed(keep)
    log.ok("已卸载 DSH 市场插件技能：%s" % plugin_id)
    return {"ok": True, "removed": removed, "installed": keep}


# ------------------------------------------------------------------ native DSH installation
DSH_EXTRA_CANDIDATES = [
    r"D:/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd"),
    r"C:/Program Files/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd",
]


def _find_dsh_exe(config=None):
    custom = ""
    if config:
        custom = (config.get("dsh_exe") or "").strip().strip('"')
    if custom and os.path.exists(custom):
        return custom
    for c in DSH_EXTRA_CANDIDATES:
        if os.path.exists(c):
            return c
    for name in ("dsh.cmd", "dsh.exe", "dsh"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def _dsh_home(config=None):
    custom = ""
    if config:
        custom = (config.get("dsh_home") or "").strip().strip('"')
    if custom and os.path.isdir(custom):
        return custom
    env = os.environ.get("DSH_HOME") or ""
    if env and os.path.isdir(env):
        return env
    # derive from installed exe: ...\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd
    exe = _find_dsh_exe(config)
    if exe:
        p = os.path.dirname(exe)
        for _ in range(5):
            p = os.path.dirname(p)
            if os.path.basename(p).lower() == "deepseek harness":
                cand = os.path.join(p, "dsh-home")
                if os.path.isdir(cand):
                    return cand
    return ""


def _profiles(config=None):
    home = _dsh_home(config)
    base = os.path.join(home, "profiles") if home else ""
    out = []
    if base and os.path.isdir(base):
        for name in sorted(os.listdir(base)):
            if os.path.isdir(os.path.join(base, name)) and not name.startswith("."):
                out.append(name)
    return out


def detect_dsh(config=None, force=False):
    """Detect a local DeepSeek Harness (DSH) installation and its profiles."""
    with _LOCK:
        now = time.time()
        if not force and _DSH_MEM["info"] is not None and now - _DSH_MEM["mtime"] < 60:
            return dict(_DSH_MEM["info"])
        exe = _find_dsh_exe(config)
        info = {"available": bool(exe), "exe": exe, "version": "", "profiles": _profiles(config),
                "dsh_home": _dsh_home(config), "default_profile": ""}
        if exe:
            try:
                creation = 0x08000000  # CREATE_NO_WINDOW
                r = subprocess.run([exe, "--version"], capture_output=True, timeout=15, creationflags=creation)
                info["version"] = (r.stdout or r.stderr).decode("utf-8", errors="replace").strip().splitlines()[0][:80] if (r.stdout or r.stderr) else ""
            except Exception:
                pass
            profs = info["profiles"]
            pref = (config or {}).get("dsh_profile") or ""
            if pref in profs:
                info["default_profile"] = pref
            elif "desktop" in profs:
                info["default_profile"] = "desktop"
            elif "web" in profs:
                info["default_profile"] = "web"
            elif profs:
                info["default_profile"] = profs[0]
            else:
                info["default_profile"] = "web"
        _DSH_MEM["info"] = info
        _DSH_MEM["mtime"] = now
        return dict(info)


def _npm_package(plugin_id, raw=None):
    raw = raw or find_entry(plugin_id)
    if not raw:
        return ""
    return (raw.get("npm") or "").strip()


def _run_dsh(config, args, timeout=420):
    exe = _find_dsh_exe(config)
    if not exe:
        raise RuntimeError("未检测到本机 DeepSeek Harness (dsh) 命令")
    creation = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run([exe] + args, capture_output=True, timeout=timeout, creationflags=creation)
    out = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", errors="replace")
    return proc.returncode, out.strip()


def install_dsh(plugin_id, profile=None, config=None):
    """Install a catalog plugin into the local DSH profile via ``dsh plugin add``."""
    dsh = detect_dsh(config)
    if not dsh["available"]:
        return {"ok": False, "error": "未检测到本机 DeepSeek Harness，请先安装 DSH 或使用「复制 DSH 命令」"}
    raw = find_entry(plugin_id)
    pkg = _npm_package(plugin_id, raw)
    if not pkg:
        return {"ok": False, "error": "该插件未声明 npm 包名，无法用 DSH 直接安装；请点「交给 AI 安装」"}
    prof = _cli_profile(profile, config).strip()
    item = _normalize(raw) if raw else {"id": plugin_id, "name": plugin_id, "owner": "", "npm": pkg}
    log.info("调用 DSH 安装插件: dsh plugin --profile %s add %s" % (prof, pkg))
    try:
        code, out = _run_dsh(config, ["plugin", "--profile", prof, "add", pkg])
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "DSH 安装超时（%d 秒）" % 420, "package": pkg, "profile": prof}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "调用 DSH 失败: %s" % exc, "package": pkg, "profile": prof}
    ok = code == 0
    log.ok("DSH 安装成功: %s" % pkg) if ok else log.warn("DSH 安装失败 (%d): %s" % (code, out[-400:]))
    return {"ok": ok, "package": pkg, "profile": prof, "name": item["name"],
            "exit_code": code, "output": out[-3000:],
            "message": ("已安装到 DSH profile「%s」：%s" % (prof, pkg)) if ok else
                       ("DSH 安装失败（退出码 %d）：%s" % (code, out[-300:]))}


def uninstall_dsh(plugin_id, profile=None, config=None):
    """Remove a catalog plugin from the local DSH profile."""
    dsh = detect_dsh(config)
    if not dsh["available"]:
        return {"ok": False, "error": "未检测到本机 DeepSeek Harness"}
    pkg = _npm_package(plugin_id)
    if not pkg:
        return {"ok": False, "error": "该插件未声明 npm 包名"}
    prof = _cli_profile(profile, config).strip()
    try:
        code, out = _run_dsh(config, ["plugin", "--profile", prof, "remove", pkg], timeout=180)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "调用 DSH 失败: %s" % exc}
    ok = code == 0
    return {"ok": ok, "package": pkg, "profile": prof, "output": out[-2000:],
            "message": ("已从 DSH profile「%s」移除：%s" % (prof, pkg)) if ok else
                       ("DSH 卸载失败：%s" % out[-300:])}


def dsh_installed(profile=None, config=None):
    """List package names installed in a DSH profile."""
    dsh = detect_dsh(config)
    if not dsh["available"]:
        return {"ok": False, "error": "未检测到本机 DeepSeek Harness", "packages": []}
    prof = _cli_profile(profile, config).strip()
    try:
        code, out = _run_dsh(config, ["plugin", "--profile", prof, "list", "--depth=0"], timeout=90)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "packages": []}
    pkgs = set()
    for line in out.splitlines():
        m = re.search(r"[├└│\s]*(?:@[\w.-]+/)?[\w.-]+@[\w.+-]+", line)
        if m and ("dsh-profile-" not in line):
            token = m.group(0).strip()
            pkgs.add(token.rsplit("@", 1)[0])
    return {"ok": code == 0, "profile": prof, "packages": sorted(pkgs), "raw": out[-4000:]}


def installable_profiles(config=None):
    """Profiles that accept ``dsh plugin add`` from the CLI.

    The Electron-managed ``desktop`` profile is excluded: DSH rejects CLI access to it.
    ``web`` is a shipped template that DSH creates on first use, so it is always a valid
    target even when the directory does not exist yet.
    """
    dsh = detect_dsh(config)
    profs = [p for p in (dsh.get("profiles") or []) if p != "desktop"]
    if "web" not in profs:
        profs.insert(0, "web")
    return profs


def _cli_profile(profile, config=None):
    """Pick the profile used for plugin install/uninstall/list."""
    profs = installable_profiles(config)
    if profile and profile != "desktop":
        return profile
    if "web" in profs:
        return "web"
    if "headless" in profs:
        return "headless"
    if profs:
        return profs[0]
    dsh = detect_dsh(config)
    return dsh.get("default_profile") or "web"

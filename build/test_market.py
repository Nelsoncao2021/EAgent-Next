"""Tests for DSH market integration: catalog, search/pagination, skill install/uninstall, safety, UI wiring."""
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_market_test")
shutil.rmtree(DATA, ignore_errors=True)
os.environ["EAGENT_NEXT_DATA"] = DATA
os.environ["EAGENT_NO_UI_WINDOW"] = "1"

from app import market, paths, skills
from app.app import Api


def make_tarball(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in files.items():
            data = content.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


print("=== 1. catalog load & cache ===")
st = market.status()
print("status:", st)
assert st["ok"] and st["count"] > 1000, st
assert st["cached"] and os.path.exists(market._cache_path())
st2 = market.status()
assert st2["source"] in ("memory", "cache")
print("catalog cached OK")

print("=== 2. categories / search / sort / pagination ===")
cats = market.categories()["categories"]
assert len(cats) >= 10, len(cats)
r = market.search("browser", sort="stars", page=1, page_size=5)
print("search total:", r["total"], "returned:", len(r["items"]), "pages:", r["pages"])
assert r["ok"] and 0 < len(r["items"]) <= 5 and r["pages"] > 1
assert r["items"][0]["stars"] >= r["items"][-1]["stars"]
assert all("id" in x and "install" in x and "description" in x for x in r["items"])
r2 = market.search(page=2, page_size=5, category=r["items"][0]["category"])
print("category page2:", r2["total"], len(r2["items"]))
assert r2["ok"] and r2["page"] == 2
print("search OK")

print("=== 3. install command & AI prompt ===")
pid = r["items"][0]["id"]
cmd = market.install_command(pid)
prompt = market.ai_install_prompt(pid)
print("cmd:", cmd["command"][:90])
assert cmd["ok"] and cmd["command"].startswith("dsh plugin")
assert prompt["ok"] and pid.split("/")[1] in prompt["text"] and cmd["command"] in prompt["text"]
print("command/AI prompt OK")

print("=== 4. install SKILL.md plugin (mocked tarball) ===")
sample_id = "unit/skill-demo"
skill_md = "---\nname: Demo Skill\ndescription: 测试技能\n---\n# Demo Skill\n真实步骤\n"
tb = make_tarball({
    "skill-demo-abcdef/README.md": "hello\n",
    "skill-demo-abcdef/SKILL.md": skill_md,
    "skill-demo-abcdef/scripts/run.py": "print('ok')\n",
})
orig_download = market._download_bytes
market._download_bytes = lambda url, timeout=40: tb
try:
    res = market.install_skill(sample_id, url="https://github.com/unit/skill-demo")
    print("install:", res)
    assert res["ok"] and len(res["skills"]) == 1
    sid = res["skills"][0]["skill_id"]
    sl = {s["id"]: s for s in skills.list_skills()}
    assert sid in sl and sl[sid]["name"] == "Demo Skill"
    assert os.path.exists(os.path.join(paths.skills_dir(), sid, "scripts", "run.py"))
    ins = market.installed()
    assert any(x["id"] == sample_id and x["present"] for x in ins["installed"])

    print("=== 5. uninstall ===")
    u = market.uninstall_skill(sample_id)
    print("uninstall:", u["ok"], len(u["removed"]))
    assert u["ok"]
    assert not os.path.exists(os.path.join(paths.skills_dir(), sid))
    assert not any(x["id"] == sample_id for x in market.installed()["installed"])

    print("=== 6. no SKILL.md -> graceful failure ===")
    market._download_bytes = lambda url, timeout=40: make_tarball({"p-123/README.md": "no skill here\n"})
    bad = market.install_skill("unit/no-skill", url="https://github.com/unit/no-skill")
    print("no-skill:", bad)
    assert not bad["ok"] and "SKILL.md" in bad["error"]

    print("=== 7. path traversal blocked ===")
    evil = make_tarball({"repo-abc/../../evil.txt": "pwn", "repo-abc/SKILL.md": skill_md})
    market._download_bytes = lambda url, timeout=40: evil
    tmp, dirs = market._collect_skill_dirs(evil)
    try:
        assert not os.path.exists(os.path.join(DATA, "market", "..", "evil.txt"))
        assert dirs and os.path.exists(os.path.join(dirs[0], "SKILL.md"))
        print("traversal blocked, found:", len(dirs))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
finally:
    market._download_bytes = orig_download


print("=== 8. DSH native detection & install (mocked subprocess) ===")
dsh = market.detect_dsh()
print("detect_dsh:", dsh)
assert isinstance(dsh.get("available"), bool)
orig_run = market._run_dsh
market._DSH_MEM["info"] = {"available": True, "exe": "dsh.cmd", "version": "test",
                           "profiles": ["desktop"], "dsh_home": "", "default_profile": "desktop"}
market._run_dsh = lambda cfg, args, timeout=420: (0, "Packages: +1\n+ dsh-progress-nudge 0.3.1\nDone in 2.5s")
try:
    r = market.install_dsh("buaaflyaway/dsh-progress-nudge", config={})
    print("install_dsh:", r["ok"], r["package"], r["profile"])
    # desktop is Electron-managed and rejected by the CLI -> falls back to a CLI profile
    assert r["ok"] and r["package"] == "dsh-progress-nudge" and r["profile"] == "web"
    u = market.uninstall_dsh("buaaflyaway/dsh-progress-nudge", config={})
    assert u["ok"] and u["package"] == "dsh-progress-nudge"
    lst = market.dsh_installed(config={})
    assert lst["ok"] and isinstance(lst["packages"], list)
    # desktop must never be offered as a CLI target
    assert "desktop" not in market.installable_profiles(config={})
    assert market._cli_profile("desktop", config={}) != "desktop"
    # tarball URL candidates include default branch + HEAD
    urls = market._tarball_urls("owner/repo", {"tarball": "https://github.com/owner/repo/releases/download/v1/x.tgz"})
    assert len(urls) >= 3 and urls[0].endswith(".tgz")
    print("DSH native OK")
finally:
    market._run_dsh = orig_run
    market._DSH_MEM["info"] = None

print("=== 9. Api methods ===")
api = Api()
assert api.market_status()["ok"]
assert api.market_categories()["ok"]
assert api.market_search("context", page_size=3)["ok"]
assert api.market_installed()["ok"]
assert api.market_detail(pid)["ok"]
assert api.market_install_command(pid)["ok"]
assert api.market_ai_prompt(pid)["ok"]
assert api.market_dsh_status()["ok"]
assert "dsh" in api.market_dsh_status()
print("API OK")

print("=== 10. front-end wiring ===")
html = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
js = open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()
css = open(os.path.join(ROOT, "web", "style.css"), encoding="utf-8").read()
assert 'data-page="market"' in html and 'id="page-market"' in html and 'id="marketGrid"' in html
assert 'id="marketDshBar"' in html
assert "loadMarket" in js and "bindMarket" in js and "openMarketDetail" in js
for name in ("market_categories", "market_search", "market_install", "market_uninstall",
             "market_ai_prompt", "market_detail", "market_installed",
             "market_dsh_status", "market_install_dsh", "market_uninstall_dsh",
             "doMarketDshInstall", "renderMarketDshBar"):
    assert name in js, name
assert ".market-grid" in css and ".market-card" in css and ".market-dsh-bar" in css
print("front-end OK")

print("ALL MARKET TESTS PASSED")

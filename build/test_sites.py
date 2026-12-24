"""Tests for the multi-platform web chat site registry, overrides, custom sites and engine dispatch."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_sites_test")
shutil.rmtree(DATA, ignore_errors=True)
os.environ["EAGENT_NEXT_DATA"] = DATA
os.environ["EAGENT_NO_UI_WINDOW"] = "1"

from app import sites, web_engine
from app.app import Api
from app.cdp import BrowserManager
from app.config import Config

REQUIRED = ["DeepSeek", "ChatGPT", "Claude", "Gemini", "豆包", "元宝"]
print("=== 1. built-in site registry ===")
for sid in REQUIRED:
    assert sid in sites.BUILTIN_SITES, "missing site: " + sid
s = sites.site_ids()
assert len(s) >= 8 and all(x in s for x in REQUIRED), s
assert "GPT" in s or "ChatGPT" in s
print("  sites:", s)
for site in sites.get_sites():
    assert site["url"].startswith("http"), site["id"]
    assert site["url_match"], site["id"]
    assert site["engine"] in ("native", "script"), site["id"]
    assert site["send_mode"] in ("auto", "enter"), site["id"]
    for k in ("assistant", "user", "input", "sendBtn", "stopBtn", "exclude"):
        assert isinstance(site["selectors"].get(k), list), (site["id"], k)
    if site["engine"] == "native":
        for k in ("assistant", "user", "input"):
            assert site["selectors"][k], (site["id"], k)
print("  built-in definitions OK")

print("=== 2. overrides + custom sites merge ===")
cfg = {
    "site_overrides": {
        "ChatGPT": {"send_mode": "enter", "selectors": {"input": ["#my-input"]}},
    },
    "custom_sites": [
        {"id": "通义", "name": "通义千问", "url": "https://chat.qwen.ai/", "selectors": {"input": ["textarea"], "assistant": [".assistant"]}},
    ],
}
merged = {x["id"]: x for x in sites.get_sites(cfg)}
assert merged["ChatGPT"]["send_mode"] == "enter"
assert merged["ChatGPT"]["selectors"]["input"] == ["#my-input"]
assert merged["ChatGPT"]["selectors"]["assistant"] == sites.BUILTIN_SITES["ChatGPT"]["selectors"]["assistant"]
assert merged["ChatGPT"]["overridden"] is True
assert merged["DeepSeek"]["overridden"] is False
assert merged["通义"]["custom"] is True
assert merged["通义"]["url_match"]
print("  merge OK")

print("=== 3. Api site management ===")
api = Api()
b = api.get_bootstrap()
assert [x["id"] for x in b["sites"]] == sites.SITE_ORDER
assert "ChatGPT" in b["platforms"] and "Gemini" in b["platforms"] and "豆包" in b["platforms"]
r = api.save_site("Claude", {"selectors": {"input": ["#custom-claude"]}, "stable_ticks": 18})
assert r["ok"]
cl = [x for x in r["sites"] if x["id"] == "Claude"][0]
assert cl["selectors"]["input"] == ["#custom-claude"] and cl["stable_ticks"] == 18 and cl["overridden"]
r = api.reset_site("Claude")
assert r["ok"]
cl = [x for x in r["sites"] if x["id"] == "Claude"][0]
assert not cl["overridden"] and cl["stable_ticks"] == 14
r = api.add_custom_site({"name": "通义千问", "url": "https://chat.qwen.ai/", "selectors": {"input": ["textarea"], "assistant": [".msg"]}})
assert r["ok"] and r["id"] == "通义千问"
r = api.save_site(r["id"], {"send_mode": "enter"})
assert r["ok"]
r = api.delete_custom_site("通义千问")
assert r["ok"] and "通义千问" not in sites.site_ids(api._config.all())
r = api.add_custom_site({"name": "Bad", "url": "not-a-url"})
assert not r["ok"]
print("  API OK")

print("=== 4. engine dispatch ===")
bm = BrowserManager(Config())
for sid in sites.site_ids():
    eng = web_engine.create_web_engine({"platform": sid}, bm)
    expected = "ScriptWebEngine" if sites.get_site(None, sid)["engine"] == "script" else "NativeWebEngine"
    assert type(eng).__name__ == expected, (sid, type(eng).__name__, expected)
    if expected == "NativeWebEngine":
        js = eng.js()
        assert set(js.keys()) == {"last_assistant", "counts", "focus_input", "btn_state", "click_stop", "click_send"}
        assert all(js.values())
print("  dispatch OK")

print("=== 5. generated JS syntax ===")
payload = {sid: web_engine._make_js(sites.get_site(None, sid))
           for sid in sites.site_ids() if sites.get_site(None, sid)["engine"] == "native"}
try:
    p = subprocess.run(["node", "-e",
        "let s='';process.stdin.on('data',d=>s+=d);process.stdin.on('end',()=>{"
        "const all=JSON.parse(s);let n=0;for(const [k,js] of Object.entries(all))"
        "for(const [m,c] of Object.entries(js)){try{new Function(c);n++}catch(e){"
        "console.error(k,m,e.message);process.exit(1)}}console.log('JS snippets OK:',n);});"],
        input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    print(" ", p.stdout.strip())
except FileNotFoundError:
    print("  node unavailable, skipped JS parse check")

print("=== 6. front-end wiring ===")
html = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
js = open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()
assert '<option value="智谱清言">智谱清言</option>' not in html
assert 'id="siteList"' in html and 'id="siteAddBtn"' in html
for needle in ("renderPlatformOptions", "renderSiteList", "openSiteEditor", "openAddSiteDialog",
               "bindSites", "probe_site", "add_custom_site", "save_site", "reset_site"):
    assert needle in js, needle
assert "ChatGPT" in html and "Gemini" in html and "豆包" in html
print("  front-end OK")

print("ALL SITE TESTS PASSED")

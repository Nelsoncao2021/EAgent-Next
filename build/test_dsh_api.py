"""API-level checks for the DSH link bridge endpoints."""
import os, sys, tempfile
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
os.environ["EAGENT_NEXT_DATA"] = os.path.join(tempfile.gettempdir(), "eagent_dsh_api_test")
os.environ["EAGENT_NO_UI_WINDOW"] = "1"

import requests
from app.app import Api

api = Api()
st = api.dsh_link_status()
print("status keys:", sorted(st.keys()))
assert st["ok"] and "dsh" in st and "bridge" in st

r = api.dsh_bridge_start()
assert r["ok"] and r["status"]["bridge"]["running"], r
b = api._bridge
# /v1/models without auth is fine; /chat/completions requires bearer
resp = requests.post(b.base_url() + "/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]}, timeout=10)
assert resp.status_code == 401, resp.status_code
models = requests.get(b.base_url() + "/models", timeout=10).json()
assert models["data"], models
print("bridge HTTP + auth OK")

assert api.dsh_run_task("   ")["ok"] is False
api._dsh_busy = True
assert api.dsh_run_task("test")["ok"] is False
api._dsh_busy = False
print("busy/empty guards OK")

api.dsh_bridge_stop()
assert not api._bridge.running
print("DSH API TESTS PASSED")

# ---- one-click link: guards + status fields ----
st = api.dsh_link_status()
assert "can_run_headless" in st and "login_ok" in st and "platform" in st, st.keys()
print("one-click status fields OK")

events = []
api._hub = type("H", (), {"publish": lambda self, ev, data: events.append((ev, data))})()

# not available -> graceful error
orig_detect = api._dsh_link.status
api._dsh_link.status = lambda bridge, cfg=None: {"ok": True, "dsh": {"available": False}, "bridge": {"running": False}}
r = api.dsh_one_click_link()
assert r["ok"] is False and "未检测到" in r["error"], r
# no headless profile -> graceful error
api._dsh_link.status = lambda bridge, cfg=None: {"ok": True, "dsh": {"available": True}, "can_run_headless": False, "bridge": {"running": False}}
r = api.dsh_one_click_link()
assert r["ok"] is False and "headless" in r["error"], r
api._dsh_link.status = orig_detect
# busy guard
api._dsh_busy = True
r = api.dsh_one_click_link()
assert r["ok"] is False and "正在执行" in r["error"], r
api._dsh_busy = False
print("one-click guards OK")

# not logged in -> step event + need_login, no crash
api._dsh_login_ok = lambda: False
api._bm.is_running = lambda: True
r = api.dsh_one_click_link()
assert r["ok"] and r["started"], r
import time as _time
t0 = _time.time()
while api._dsh_busy and _time.time() - t0 < 20:
    _time.sleep(0.2)
done = [d for ev, d in events if ev == "dsh_link_done"]
steps = [d for ev, d in events if ev == "dsh_link_step"]
assert done and done[-1]["ok"] is False and done[-1].get("need_login"), done
assert steps and steps[0]["name"] == "检查网页模型登录" and steps[0]["ok"] is False, steps
print("one-click not-logged-in path OK")

print("DSH ONE-CLICK TESTS PASSED")

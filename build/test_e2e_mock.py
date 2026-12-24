"""End-to-end test with a mock DeepSeek page: real browser launch, CDP driving, approval, PowerShell tool, follow-up, diff."""
import json, os, shutil, sys, tempfile, threading, time, queue
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_e2e")
shutil.rmtree(DATA, ignore_errors=True)
os.environ["EAGENT_NEXT_DATA"] = DATA
MOCK_PORT = 18080
os.environ["EAGENT_MOCK_URL"] = "http://127.0.0.1:%d/" % MOCK_PORT

from app import paths, skills, winutil
from app.cdp import BrowserManager
from app.config import Config
from app.events import EventHub
from app.history import History
from app.agent import Agent

# --- mock server
handler = partial(SimpleHTTPRequestHandler, directory=os.path.join(ROOT, "build", "mock_deepseek"))
class Quiet(handler.func):
    def log_message(self, *a):
        pass
httpd = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), partial(Quiet, directory=os.path.join(ROOT, "build", "mock_deepseek")))
threading.Thread(target=httpd.serve_forever, daemon=True).start()

workdir = os.path.join(DATA, "workdir")
os.makedirs(workdir, exist_ok=True)
open(os.path.join(workdir, "readme.txt"), "w", encoding="utf-8").write("hello\n")

cfg = Config()
cfg.update({"engine": "web", "platform": "DeepSeek", "workdir": workdir, "auto_exec": False, "delay_enabled": False,
            "auto_diff": True, "reply_timeout": 60, "cdp_port": 7891, "append_every": 3,
            "auto_append_text": "记得按角色扮演设定执行,注意[识别头/识别尾]语法", "theme": "dark"})
hub = EventHub()
q = hub.subscribe()
history = History()
bm = BrowserManager(cfg)
agent = Agent(cfg, hub.publish, history, bm)

def drain(seconds, handler_fn=None, stop_when=None):
    end = time.time() + seconds
    while time.time() < end:
        try:
            ev, data = q.get(timeout=0.2)
            handler_fn(ev, data) if handler_fn else None
            if stop_when and stop_when():
                return True
        except queue.Empty:
            if stop_when and stop_when():
                return True
    return stop_when() if stop_when else False

state = {"approval": None, "deltas": 0, "tools": []}

def on_event(ev, data):
    if ev == "approval":
        state["approval"] = data
        print("  [event] approval:", data["kind"], repr(data["code"][:60]))
    elif ev == "delta":
        state["deltas"] += 1
    elif ev == "message":
        m = data["message"]
        print("  [event] message:", m["role"], (m.get("content") or "")[:40].replace("\n", " "), m.get("auto", ""))
    elif ev == "message_update" and "tool" in data.get("patch", {}):
        t = data["patch"]["tool"]
        state["tools"].append(t)
        print("  [event] tool:", t["status"], repr(t.get("result", "")[:60]))
    elif ev == "diff":
        print("  [event] diff:", data.get("total"))
    elif ev == "toast":
        print("  [event] toast:", data["kind"], data["text"][:80])

print("=== 1. start new session (approve tool) ===")
res = agent.start_session("new")
print("start_session:", res)
assert res.get("ok"), res
approved = {"done": False}
def h1(ev, data):
    on_event(ev, data)
    if ev == "approval" and not approved["done"]:
        approved["done"] = True
        agent.resolve_approval(True, False)
ok = drain(60, h1, lambda: approved["done"] and not agent.busy and agent.phase == "idle")
print("finished:", ok, "deltas:", state["deltas"], "phase:", agent.phase)
assert ok, "session 1 did not finish"
msgs = agent.session["messages"]
for m in msgs:
    print("  msg:", m["role"], "|", (m.get("content") or "")[:70].replace("\n", " "), "|", (m.get("tool") or {}).get("status", ""))
assert [m["role"] for m in msgs] == ["user", "assistant", "tool", "user", "assistant"], [m["role"] for m in msgs]
assert msgs[2]["tool"]["status"] == "done" and "MOCK_OK" in msgs[2]["tool"]["result"]
assert "任务完成" in msgs[4]["content"]
assert state["deltas"] > 2, "expected streaming deltas"
assert os.path.exists(os.path.join(paths.temp_dir(), "diff_report.html")), "diff report missing"
print("session 1 OK; title:", agent.session["title"], "rounds/steps:", agent.rounds, agent.steps)

print("=== 2. deny approval ===")
state["approval"] = None
res = agent.start_session("new")
assert res.get("ok"), res
denied = {"done": False}
def h2(ev, data):
    on_event(ev, data)
    if ev == "approval" and not denied["done"]:
        denied["done"] = True
        agent.resolve_approval(False, False)
ok = drain(60, h2, lambda: denied["done"] and not agent.busy and agent.phase == "idle")
msgs = agent.session["messages"]
for m in msgs:
    print("  msg:", m["role"], "|", (m.get("content") or "")[:70].replace("\n", " "), "|", (m.get("tool") or {}).get("status", ""))
assert ok
assert msgs[2]["role"] == "tool" and msgs[2]["tool"]["status"] == "denied"
assert msgs[3]["role"] == "user" and "停下" in msgs[3]["content"]
assert "已停止操作" in msgs[4]["content"]
print("session 2 OK")

print("=== 3. stop while streaming ===")
state["deltas"] = 0
res = agent.start_session("new")
assert res.get("ok"), res
stopped = {"done": False}
def h3(ev, data):
    on_event(ev, data)
    if ev == "delta" and not stopped["done"]:
        stopped["done"] = True
        agent.stop()
ok = drain(30, h3, lambda: not agent.busy and agent.phase == "idle")
print("stop result:", ok, "phase:", agent.phase)
assert ok
print("session 3 OK")

bm.close()
httpd.shutdown()
print("E2E MOCK TEST PASSED")

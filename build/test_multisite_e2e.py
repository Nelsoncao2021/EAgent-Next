"""End-to-end test of the generic NativeWebEngine on a ChatGPT-like page.

Verifies contenteditable input, button-based sending (send_mode="auto"), streaming
replies, stop-button cancellation, diagnose and new_chat through a custom site.
"""
import os, queue, shutil, sys, tempfile, threading, time
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_multisite_e2e")
shutil.rmtree(DATA, ignore_errors=True)
os.environ["EAGENT_NEXT_DATA"] = DATA
os.environ["EAGENT_NO_UI_WINDOW"] = "1"

from app import paths
from app.agent import Agent
from app.cdp import BrowserManager
from app.config import Config
from app.events import EventHub
from app.history import History

PORT = 18082
SITE_ID = "MockGeneric"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


httpd = ThreadingHTTPServer(("127.0.0.1", PORT),
                            partial(Quiet, directory=os.path.join(ROOT, "build", "mock_generic")))
threading.Thread(target=httpd.serve_forever, daemon=True).start()

workdir = os.path.join(DATA, "workdir")
os.makedirs(workdir, exist_ok=True)
open(os.path.join(workdir, "readme.txt"), "w", encoding="utf-8").write("hello\n")

cfg = Config()
cfg.update({
    "engine": "web",
    "platform": SITE_ID,
    "workdir": workdir,
    "auto_exec": False,
    "delay_enabled": False,
    "auto_diff": True,
    "reply_timeout": 60,
    "cdp_port": 7893,
    "custom_sites": [{
        "id": SITE_ID,
        "name": "ChatGPT Mock",
        "url": "http://127.0.0.1:%d/" % PORT,
        "new_chat_url": "http://127.0.0.1:%d/" % PORT,
        "engine": "native",
        "send_mode": "auto",
        "stable_ticks": 10,
        "fail_fast_sec": 15,
        "selectors": {
            "assistant": ['[data-message-author-role="assistant"] .markdown', '[data-message-author-role="assistant"]'],
            "user": ['[data-message-author-role="user"]'],
            "input": ['#prompt-textarea', 'div[contenteditable="true"].ProseMirror'],
            "sendBtn": ['[data-testid="send-button"]'],
            "stopBtn": ['[data-testid="stop-button"]'],
            "exclude": ["button", "svg"],
        },
    }],
})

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
            if handler_fn:
                handler_fn(ev, data)
            if stop_when and stop_when():
                return True
        except queue.Empty:
            if stop_when and stop_when():
                return True
    return stop_when() if stop_when else False


print("=== 1. launch + diagnose custom site ===")
lr = agent.launch_browser()
print("launch_browser:", lr)
diag = agent.diagnose()
print("diagnose:", diag)
assert diag.get("connected") and diag.get("has_input"), diag
assert diag.get("platform") == SITE_ID

print("=== 2. full tool loop on button-send / contenteditable page ===")
res = agent.start_session("new")
print("start_session:", res)
assert res.get("ok"), res
deltas = [0]
approved = [False]


def h1(ev, data):
    if ev == "delta":
        deltas[0] += 1
    elif ev == "approval" and not approved[0]:
        approved[0] = True
        print("  approval:", repr(data["code"][:60]))
        agent.resolve_approval(True, False)


ok = drain(60, h1, lambda: approved[0] and not agent.busy and agent.phase == "idle")
assert ok, "session did not finish"
msgs = agent.session["messages"]
for m in msgs:
    print("  msg:", m["role"], "|", (m.get("content") or "")[:70].replace("\n", " "), "|", (m.get("tool") or {}).get("status", ""))
assert [m["role"] for m in msgs] == ["user", "assistant", "tool", "user", "assistant"], [m["role"] for m in msgs]
assert msgs[2]["tool"]["status"] == "done" and "MOCK_OK" in msgs[2]["tool"]["result"]
assert "任务完成" in msgs[4]["content"]
assert deltas[0] > 2, "expected streaming deltas, got %d" % deltas[0]
print("session 1 OK; deltas:", deltas[0])

print("=== 3. new_chat + stop while streaming ===")
r = agent.new_chat()
print("new_chat:", r)
assert r.get("ok"), r
res = agent.start_session("new")
assert res.get("ok"), res
stopped = [False]


def h2(ev, data):
    if ev == "delta" and not stopped[0]:
        stopped[0] = True
        agent.stop()


ok = drain(30, h2, lambda: not agent.busy and agent.phase == "idle")
assert ok and stopped[0], "stop did not complete"
print("stop OK")

bm.close()
httpd.shutdown()
print("MULTISITE E2E TEST PASSED")

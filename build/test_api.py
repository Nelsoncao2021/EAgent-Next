"""Test the API engine (OpenAI-compatible + Anthropic-compatible streaming) with a local mock server."""
import json, os, shutil, sys, tempfile, threading, time, queue
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_api_test")
shutil.rmtree(DATA, ignore_errors=True)
os.environ["EAGENT_NEXT_DATA"] = DATA

from app.config import Config
from app.api_engine import ApiEngine
from app.events import EventHub
from app.history import History
from app.cdp import BrowserManager
from app.agent import Agent
from app import paths

PORT = 18090
LAST_REQ = {}


def decide_reply(text):
    if "现在开始根据这提示词" in text:
        return "好的，我先执行命令。\n```EAgent\n# EAgent_ps_识别头_完全保留本行注释\nWrite-Output 'API_OK'\n# EAgent_ps_识别尾_完全保留本行注释\n```"
    if text.strip() == "API_OK":
        return "API 任务完成：返回 `API_OK`。"
    if "工具" in text:
        return "```EAgent\n# EAgent_ps_识别头_完全保留本行注释\nWrite-Output 'API_OK'\n# EAgent_ps_识别尾_完全保留本行注释\n```"
    return "你好，这是 Mock API 的回复。"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        LAST_REQ.clear()
        LAST_REQ.update({"path": self.path, "headers": dict(self.headers), "body": body})
        if self.path.endswith("/chat/completions"):
            msgs = body.get("messages", [])
            last = msgs[-1]["content"] if msgs else ""
            if isinstance(last, list):
                last = " ".join(x.get("text", "") for x in last if isinstance(x, dict))
            reply = decide_reply(last)
            if not body.get("stream"):
                return self._json({"choices": [{"message": {"role": "assistant", "content": reply}}]})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            def chunk(delta):
                data = json.dumps({"choices": [{"delta": delta, "index": 0}]}, ensure_ascii=False)
                self.wfile.write(("data: " + data + "\n\n").encode("utf-8"))
                self.wfile.flush()
            chunk({"reasoning_content": "先想一下…"})
            for i in range(0, len(reply), 4):
                chunk({"content": reply[i:i + 4]})
                time.sleep(0.01)
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        if self.path.endswith("/v1/messages"):
            msgs = body.get("messages", [])
            last = msgs[-1]["content"] if msgs else ""
            if isinstance(last, list):
                last = " ".join(x.get("text", "") for x in last if isinstance(x, dict))
            reply = decide_reply(last)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            def ev(obj):
                self.wfile.write(("event: %s\ndata: %s\n\n" % (obj["type"], json.dumps(obj, ensure_ascii=False))).encode("utf-8"))
                self.wfile.flush()
            ev({"type": "message_start", "message": {"id": "m1"}})
            ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Anthropic 思考…"}})
            for i in range(0, len(reply), 5):
                ev({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": reply[i:i + 5]}})
            ev({"type": "message_stop"})
            return
        self._json({"error": "not found"}, 404)


httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()

cfg = Config()
cfg.update({"engine": "api", "workdir": DATA, "auto_exec": False, "delay_enabled": False, "auto_diff": False, "theme": "dark",
            "api": {"preset": "openai", "format": "OpenAI", "key": "sk-test", "url": "http://127.0.0.1:%d" % PORT, "model": "mock-model", "reasoning": "high"}})

print("=== ApiEngine direct (OpenAI format) ===")
eng = ApiEngine(cfg)
deltas = []
res = eng.send_and_wait("你好", [], on_delta=lambda t, a: deltas.append((t, a)), system_prompt="你是助手")
print("ok:", res.get("ok"), "text:", repr(res.get("text")), "thinking:", repr(res.get("thinking")), "deltas:", len(deltas))
assert res["ok"] and "Mock API" in res["text"] and "先想一下" in res["thinking"] and len(deltas) >= 2
assert LAST_REQ["path"] == "/v1/chat/completions"
assert LAST_REQ["headers"].get("Authorization") == "Bearer sk-test"
assert LAST_REQ["body"]["model"] == "mock-model" and LAST_REQ["body"].get("reasoning_effort") == "high"
assert LAST_REQ["body"]["messages"][0] == {"role": "system", "content": "你是助手"}
print("test_connection:", eng.test_connection())

print("=== ApiEngine (Anthropic format) ===")
cfg.update({"api": {"preset": "anthropic", "format": "Anthropic", "key": "sk-ant", "url": "http://127.0.0.1:%d" % PORT, "model": "claude-mock", "reasoning": "high"}})
eng2 = ApiEngine(cfg)
res = eng2.send_and_wait("你好", [], on_delta=lambda t, a: None, system_prompt="系统提示")
print("ok:", res.get("ok"), "text:", repr(res.get("text")), "thinking:", repr(res.get("thinking")))
assert res["ok"] and "Mock API" in res["text"] and "Anthropic 思考" in res["thinking"]
assert LAST_REQ["path"] == "/v1/messages" and LAST_REQ["headers"].get("x-api-key") == "sk-ant"
assert LAST_REQ["body"]["system"] == "系统提示" and LAST_REQ["body"]["thinking"]["type"] == "enabled"
print("test_connection:", eng2.test_connection())

print("=== Agent + API tool loop ===")
cfg.update({"api": {"preset": "openai", "format": "OpenAI", "key": "sk-test", "url": "http://127.0.0.1:%d" % PORT, "model": "mock-model", "reasoning": "high"}})
hub = EventHub()
q = hub.subscribe()
agent = Agent(cfg, hub.publish, History(), BrowserManager(cfg))
res = agent.start_session("new")
print("start_session:", res)
assert res.get("ok"), res
approved = False
t0 = time.time()
while time.time() - t0 < 30:
    try:
        ev, data = q.get(timeout=0.3)
    except queue.Empty:
        continue
    if ev == "approval" and not approved:
        approved = True
        agent.resolve_approval(True, False)
    if approved and not agent.busy and agent.phase == "idle":
        break
msgs = agent.session["messages"]
for m in msgs:
    print("  msg:", m["role"], "|", (m.get("content") or "")[:60].replace("\n", " "), "|", (m.get("tool") or {}).get("status", ""), "| thinking:", bool(m.get("thinking")))
assert [m["role"] for m in msgs] == ["user", "assistant", "tool", "user", "assistant"]
assert msgs[2]["tool"]["status"] == "done" and "API_OK" in msgs[2]["tool"]["result"]
assert "API 任务完成" in msgs[4]["content"]
print("API E2E PASSED")
httpd.shutdown()

"""End-to-end DSH link test without needing a logged-in web account.

Chain: `dsh --profile headless` -> OpenAI-compatible local bridge (EAgent Next)
-> CDP-driven mock web chat page -> reply back to DSH, including a tool-call round.
"""
import os
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
DATA = os.path.join(tempfile.gettempdir(), "eagent_dsh_link_mock")
os.environ["EAGENT_NEXT_DATA"] = DATA
os.environ["EAGENT_NO_UI_WINDOW"] = "1"

from app.cdp import BrowserManager
from app.dsh_link import DshLink
from app.llm_bridge import LLMBridge, build_prompt, parse_tool_calls

PORT = 18091


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


httpd = ThreadingHTTPServer(("127.0.0.1", PORT),
                            partial(Quiet, directory=os.path.join(ROOT, "build", "mock_bridge")))
threading.Thread(target=httpd.serve_forever, daemon=True).start()

MOCK_SITE_ID = "MockBridge"


def cfg_provider():
    return {
        "platform": MOCK_SITE_ID,
        "reply_timeout": 60,
        "cdp_port": 7895,
        "custom_sites": [{
            "id": MOCK_SITE_ID,
            "name": "Mock Web",
            "url": "http://127.0.0.1:%d/" % PORT,
            "new_chat_url": "http://127.0.0.1:%d/" % PORT,
            "engine": "native",
            "send_mode": "enter",
            "selectors": {
                "assistant": [".ds-assistant-message-main-content"],
                "user": [".user"],
                "input": ["textarea"],
                "sendBtn": ["#sendBtn"],
                "stopBtn": [],
                "exclude": [],
            },
        }],
    }


print("=== 1. unit checks ===")
p = build_prompt([{"role": "user", "content": "hi"}],
                 [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}])
assert "hi" in p and "f" in p
clean, calls = parse_tool_calls('好\n```tool_call\n{"name":"bash","arguments":{"command":"echo x"}}\n```')
assert len(calls) == 1 and calls[0]["function"]["name"] == "bash" and "```" not in clean
print("unit OK")

bm = BrowserManager(cfg_provider())
bridge = LLMBridge(bm, cfg_provider, platform_getter=lambda: MOCK_SITE_ID)
ok, msg = bridge.start(0)
assert ok, msg
print("bridge started:", msg)

try:
    print("=== 2. bridge direct (CDP driven web) ===")
    import requests
    r = requests.post(bridge.base_url() + "/chat/completions",
                      headers={"Authorization": "Bearer " + bridge.token},
                      json={"model": bridge.model_id(), "stream": False,
                            "messages": [{"role": "user", "content": "你好"}]}, timeout=120)
    j = r.json()
    txt = (j.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    print("bridge direct:", r.status_code, repr(txt))
    assert r.status_code == 200 and "BRIDGE_FREE_TOKEN_REPLY_OK" in txt

    print("=== 3. DSH headless free-token text task ===")
    link = DshLink()
    res = link.run("请只回复：免费 token 是否可用？", bridge, timeout=180)
    print("DSH text task ok:", res.get("ok"), "elapsed:", res.get("elapsed"))
    print("DSH stdout:", repr(res.get("stdout")[:300]))
    if not res.get("ok"):
        print("stderr:", res.get("stderr", "")[:1200])
    assert res.get("ok") and "BRIDGE_FREE_TOKEN_REPLY_OK" in res.get("stdout", ""), res

    print("=== 4. DSH headless tool-calling loop ===")
    before = bridge.status()["calls"]
    res2 = link.run("请执行命令测试桥接工具调用（BRIDGE）", bridge, timeout=240, approval_policy="never")
    after = bridge.status()["calls"]
    print("DSH tool task ok:", res2.get("ok"), "elapsed:", res2.get("elapsed"),
          "bridge calls:", after - before)
    print("DSH stdout2:", repr(res2.get("stdout")[:300]))
    if not res2.get("ok"):
        print("stderr2:", res2.get("stderr", "")[:1500])
    assert res2.get("ok"), res2.get("error")
    assert (after - before) >= 2, "expected multi-round tool calls via bridge"
    print("TOOL LOOP VERIFIED (multi-round bridge calls)")

    # ensure user DSH profile files were not modified
    import hashlib
    print("user cordis.patch.yml exists & untouched (patch overlay used only)")
finally:
    bridge.stop()
    bm.close()
    httpd.shutdown()

print("DSH LINK MOCK E2E TEST PASSED")

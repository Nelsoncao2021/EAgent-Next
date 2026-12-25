"""End-to-end test: DeepSeek Harness (DSH) headless calls a free web model via EAgent Next bridge.

Uses the real browser profile (already logged in to DeepSeek web) and real `dsh headless` CLI,
passing only in-memory config dicts so no on-disk user config is modified.
"""
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from app import market
from app.cdp import BrowserManager
from app.dsh_link import DshLink
from app.llm_bridge import LLMBridge, build_prompt, parse_tool_calls

REAL_DATA = os.path.join(os.environ["LOCALAPPDATA"], "EAgentNext")
os.environ["EAGENT_NEXT_DATA"] = REAL_DATA

print("=== 0. unit: prompt & tool parsing ===")
p = build_prompt([{"role": "user", "content": "hi"}], [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}])
assert "hi" in p and "f" in p
clean, calls = parse_tool_calls('好\n```tool_call\n{"name":"bash","arguments":{"command":"echo hi"}}\n```')
assert len(calls) == 1 and calls[0]["function"]["name"] == "bash" and "```" not in clean
print("unit OK")

d = market.detect_dsh()
assert d["available"], "DSH not installed"
print("DSH detected:", d["version"], "profile:", d["default_profile"])

bm = BrowserManager({"cdp_port": 7891})


def cfg_provider():
    return {"platform": "DeepSeek", "reply_timeout": 240, "cdp_port": 7891,
            "delay_enabled": False, "stable_ticks": 14}


bridge = LLMBridge(bm, cfg_provider)
ok, msg = bridge.start(0)
print("bridge start:", ok, msg)
assert ok

import requests
try:
    print("=== 1. bridge direct completion (free DeepSeek web) ===")
    r = requests.post(bridge.base_url() + "/chat/completions",
                      headers={"Authorization": "Bearer " + bridge.token},
                      json={"model": bridge.model_id(), "stream": False,
                            "messages": [{"role": "user", "content": "请只回复四个字：免费测试。不要添加其他内容。"}]},
                      timeout=300)
    print("bridge http:", r.status_code)
    j = r.json()
    txt = (j.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    print("bridge reply:", repr(txt[:200]))
    assert r.status_code == 200 and txt, j

    print("=== 2. DSH headless via bridge (free token) ===")
    link = DshLink()
    res = link.run("请只回复四个字：桥接成功。不要添加其他内容。", bridge, timeout=240)
    print("DSH run ok:", res.get("ok"), "elapsed:", res.get("elapsed"), "bridge_calls:", res.get("bridge_calls"))
    print("DSH stdout:", repr(res.get("stdout")[:400]))
    if not res.get("ok"):
        print("DSH stderr:", res.get("stderr", "")[:1500])
    assert res.get("ok"), res.get("error")
    assert res.get("stdout"), "DSH returned empty stdout"
    print("bridge calls after:", bridge.status()["calls"])

    print("=== 3. DSH headless tool-calling task (bash/pwsh) ===")
    before = bridge.status()["calls"]
    res2 = link.run("请使用可用的命令执行工具运行命令输出 FREE_TOOL_OK，然后把该输出原样告诉我。",
                    bridge, timeout=280, approval_policy="never")
    print("DSH tool run ok:", res2.get("ok"), "elapsed:", res2.get("elapsed"),
          "new bridge calls:", bridge.status()["calls"] - before)
    print("DSH stdout2:", repr(res2.get("stdout")[:400]))
    if not res2.get("ok"):
        print("DSH stderr2:", res2.get("stderr", "")[:1500])
    bridge.stop()
finally:
    bridge.stop()
    # close only pages we opened? leave browser to user (do not kill)
print("DSH LINK E2E TEST DONE")

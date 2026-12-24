"""Web chat platform registry: built-in sites, selector overrides and user-defined custom sites.

Every site is described by a plain dict so that the generic native CDP engine can drive any
web chat UI. Built-in definitions can be overridden per user (``site_overrides``) and new sites
can be added (``custom_sites``) from the settings UI.
"""
import copy
import os
import re

# --------------------------------------------------------------------------- selector defaults
EMPTY_SELECTORS = {
    "assistant": [],
    "user": [],
    "input": [],
    "sendBtn": [],
    "stopBtn": [],
    "exclude": [],
}

BUILTIN_SITES = {
    "DeepSeek": {
        "name": "DeepSeek",
        "url": "https://chat.deepseek.com",
        "new_chat_url": "https://chat.deepseek.com",
        "url_match": r"chat\.deepseek\.com",
        "title_match": ["DeepSeek"],
        "engine": "native",
        "send_mode": "enter",
        "stable_ticks": 10,
        "fail_fast_sec": 15,
        "login_url_match": r"/sign_in|/login|account\.deepseek",
        "selectors": {
            "assistant": [".ds-assistant-message-main-content", '[class*="ds-assistant-message-main-content"]'],
            "user": ['[class*="fbb737a4"]'],
            "input": ["textarea"],
            "sendBtn": ['div[role="button"].ds-button--primary.ds-button--circle',
                        '[role="button"][aria-label*="发送"]', '[role="button"][aria-label*="Send"]'],
            "stopBtn": ['div[role="button"].ds-button--primary.ds-button--circle'],
            "exclude": [],
        },
        "note": "免费网页版，原生流式驱动（与原版一致）",
    },
    "ChatGPT": {
        "name": "ChatGPT",
        "url": "https://chatgpt.com/",
        "new_chat_url": "https://chatgpt.com/",
        "url_match": r"chatgpt\.com|chat\.openai\.com",
        "title_match": ["ChatGPT"],
        "engine": "native",
        "send_mode": "auto",
        "stable_ticks": 14,
        "fail_fast_sec": 20,
        "login_url_match": r"/auth/|/login|auth\.openai\.com",
        "selectors": {
            "assistant": ['[data-message-author-role="assistant"]', 'div[data-message-author-role="assistant"] .markdown'],
            "user": ['[data-message-author-role="user"]'],
            "input": ["#prompt-textarea", 'div[contenteditable="true"].ProseMirror', 'div[contenteditable="true"]'],
            "sendBtn": ['[data-testid="send-button"]', 'button[aria-label="Send prompt"]', 'button[data-testid="send-button"]'],
            "stopBtn": ['[data-testid="stop-button"]', 'button[aria-label="Stop streaming"]', 'button[aria-label*="Stop"]'],
            "exclude": ["button", "svg", '[data-testid="webpage-citation-pill"]', ".sr-only"],
        },
        "note": "需在浏览器窗口登录 chatgpt.com",
    },
    "Claude": {
        "name": "Claude",
        "url": "https://claude.ai/new",
        "new_chat_url": "https://claude.ai/new",
        "url_match": r"claude\.ai",
        "title_match": ["Claude"],
        "engine": "native",
        "send_mode": "auto",
        "stable_ticks": 14,
        "fail_fast_sec": 20,
        "login_url_match": r"/login|/magic-link|claude\.ai/oauth",
        "selectors": {
            "assistant": ['div.font-claude-message', '[data-testid="assistant-message"]', ".font-claude-response"],
            "user": ['[data-testid="user-message"]', ".font-user-message"],
            "input": ['div[contenteditable="true"].ProseMirror', '[data-testid="chat-input"]', 'div[contenteditable="true"]'],
            "sendBtn": ['button[aria-label="Send message"]', 'button[aria-label="Send Message"]', 'button[type="submit"]'],
            "stopBtn": ['button[aria-label="Stop response"]', 'button[aria-label="Stop Response"]', 'button[aria-label*="Stop"]'],
            "exclude": ["button", "svg", ".sr-only"],
        },
        "note": "需在浏览器窗口登录 claude.ai",
    },
    "Gemini": {
        "name": "Gemini",
        "url": "https://gemini.google.com/app",
        "new_chat_url": "https://gemini.google.com/app",
        "url_match": r"gemini\.google\.com",
        "title_match": ["Gemini"],
        "engine": "native",
        "send_mode": "auto",
        "stable_ticks": 14,
        "fail_fast_sec": 20,
        "login_url_match": r"accounts\.google\.com|/signin",
        "selectors": {
            "assistant": ["model-response .markdown.markdown-main-panel", "model-response .markdown", "model-response message-content", "model-response"],
            "user": ["user-query .query-text", "user-query", ".user-query-container"],
            "input": ['div.ql-editor[contenteditable="true"]', "rich-textarea .ql-editor", 'div[contenteditable="true"]'],
            "sendBtn": ["button.send-button", 'button[aria-label*="Send"]', 'button[aria-label*="发送"]'],
            "stopBtn": ["button.send-button.stop", 'button[aria-label*="Stop"]', 'button[aria-label*="停止"]'],
            "exclude": ["button", "svg", ".response-footer", ".actions-container", ".cdk-visually-hidden"],
        },
        "note": "需在浏览器窗口登录 Google 账号后使用 gemini.google.com",
    },
    "豆包": {
        "name": "豆包",
        "url": "https://www.doubao.com/chat/",
        "new_chat_url": "https://www.doubao.com/chat/",
        "url_match": r"doubao\.com",
        "title_match": ["豆包", "Doubao"],
        "engine": "native",
        "send_mode": "auto",
        "stable_ticks": 14,
        "fail_fast_sec": 20,
        "login_url_match": r"/login|passport|sso",
        "selectors": {
            "assistant": ['[data-testid="receive_message"] .flow-markdown-body', '[data-testid="receive_message"]', ".flow-markdown-body", '[data-testid="message_text_content"]'],
            "user": ['[data-testid="send_message"]', '[data-testid="send_message"] [data-testid="message_text_content"]'],
            "input": ['textarea[data-testid="chat_input_input"]', "textarea", 'div[contenteditable="true"]'],
            "sendBtn": ['[data-testid="chat_input_send_button"]', 'button[aria-label*="发送"]', '[role="button"][aria-label*="发送"]'],
            "stopBtn": ['[data-testid="chat_input_stop_button"]', 'button[aria-label*="停止"]', '[role="button"][aria-label*="停止"]'],
            "exclude": ["button", "svg"],
        },
        "note": "需在浏览器窗口登录豆包（doubao.com）",
    },
    "Kimi": {
        "name": "Kimi",
        "url": "https://www.kimi.com/",
        "new_chat_url": "https://www.kimi.com/",
        "url_match": r"kimi\.com|kimi\.moonshot\.cn|moonshot\.cn",
        "title_match": ["Kimi", "Moonshot"],
        "engine": "native",
        "send_mode": "auto",
        "stable_ticks": 14,
        "fail_fast_sec": 20,
        "login_url_match": r"/login|/signup|passport",
        "experimental": True,
        "selectors": {
            "assistant": [".segment-content-box .markdown", ".markdown", '[class*="segment-assistant"]'],
            "user": [".segment-user .markdown", '[class*="segment-user"]', '[class*="user-content"]'],
            "input": ['div[contenteditable="true"]', "textarea"],
            "sendBtn": ['[data-testid="msh-chatinput-send-button"]', '[class*="send-button"]', 'button[aria-label*="发送"]'],
            "stopBtn": ['[class*="stop-button"]', 'button[aria-label*="停止"]'],
            "exclude": ["button", "svg"],
        },
        "note": "实验性支持：页面结构可能变化，可在「管理平台与选择器」中调整",
    },
    "元宝": {
        "name": "元宝",
        "url": "https://yuanbao.tencent.com/chat/naQivTmsDa",
        "new_chat_url": "https://yuanbao.tencent.com/chat/naQivTmsDa",
        "url_match": r"yuanbao\.tencent\.com",
        "title_match": ["元宝", "yuanbao"],
        "engine": "script",
        "script": ("yuanbao_ps1.ps1", "yuanbao_ps2.ps1"),
        "send_mode": "enter",
        "selectors": copy.deepcopy(EMPTY_SELECTORS),
        "note": "兼容模式（原版脚本驱动，无实时流式输出）",
    },
    "智谱清言": {
        "name": "智谱清言",
        "url": "https://chatglm.cn/main/alltoolsdetail?lang=zh",
        "new_chat_url": "https://chatglm.cn/main/alltoolsdetail?lang=zh",
        "url_match": r"chatglm\.cn",
        "title_match": ["智谱清言", "chatglm"],
        "engine": "script",
        "script": ("zhipu_ps1.ps1", "zhipu_ps2.ps1"),
        "send_mode": "enter",
        "selectors": copy.deepcopy(EMPTY_SELECTORS),
        "note": "兼容模式（原版脚本驱动，无实时流式输出）",
    },
}

# Order shown in the UI
SITE_ORDER = ["DeepSeek", "ChatGPT", "Claude", "Gemini", "豆包", "Kimi", "元宝", "智谱清言"]

# Test hook: point the DeepSeek driver at a local mock page (used by automated E2E tests).
_MOCK_URL = os.environ.get("EAGENT_MOCK_URL")
if _MOCK_URL:
    BUILTIN_SITES["DeepSeek"].update({
        "url": _MOCK_URL,
        "new_chat_url": _MOCK_URL,
        "url_match": re.escape(_MOCK_URL.split("//", 1)[-1].split("/")[0]),
        "title_match": ["DeepSeek Mock", "Mock"],
    })

ALLOWED_OVERRIDE_KEYS = ("url", "new_chat_url", "url_match", "title_match", "send_mode", "stable_ticks",
                         "fail_fast_sec", "login_url_match", "note")
_ALLOWED_OVERRIDE_KEYS = ALLOWED_OVERRIDE_KEYS  # backwards compatibility


def _merge_selectors(base, override):
    out = copy.deepcopy(EMPTY_SELECTORS)
    for k in out:
        base_v = (base or {}).get(k)
        if base_v:
            out[k] = list(base_v)
    for k, v in (override or {}).items():
        if k not in out:
            continue
        if isinstance(v, str):
            v = [v] if v.strip() else []
        out[k] = [str(x).strip() for x in (v or []) if str(x).strip()]
    return out


def _normalize_site(raw, builtin=None):
    """Normalize a site definition (from config or user input)."""
    src = builtin or {}
    site = {
        "id": raw.get("id") or src.get("id") or raw.get("name") or "Custom",
        "name": raw.get("name") or src.get("name") or raw.get("id") or "自定义平台",
        "url": raw.get("url") or src.get("url") or "",
        "new_chat_url": raw.get("new_chat_url") or src.get("new_chat_url") or raw.get("url") or src.get("url") or "",
        "url_match": raw.get("url_match") or src.get("url_match") or "",
        "title_match": raw.get("title_match") or src.get("title_match") or [],
        "engine": src.get("engine", raw.get("engine", "native")),
        "send_mode": raw.get("send_mode") or src.get("send_mode") or "auto",
        "stable_ticks": int(raw.get("stable_ticks") or src.get("stable_ticks") or 14),
        "fail_fast_sec": int(raw.get("fail_fast_sec") or src.get("fail_fast_sec") or 20),
        "login_url_match": raw.get("login_url_match") or src.get("login_url_match") or "",
        "selectors": _merge_selectors(src.get("selectors"), raw.get("selectors")),
        "builtin": bool(builtin),
        "experimental": bool(src.get("experimental", False)),
        "note": raw.get("note") or src.get("note") or "",
    }
    if src.get("script"):
        site["script"] = src["script"]
    if not site["url_match"] and site["url"]:
        try:
            host = re.sub(r"^https?://", "", site["url"]).split("/")[0]
            site["url_match"] = re.escape(host)
        except Exception:
            site["url_match"] = ""
    if not site["title_match"]:
        site["title_match"] = [site["name"]]
    return site


def get_sites(config=None):
    """Return ordered list of merged site dicts (built-ins + overrides + custom)."""
    overrides = {}
    custom = []
    if config is not None:
        overrides = config.get("site_overrides") or {}
        custom = config.get("custom_sites") or []
    out = []
    seen = set()
    for sid in SITE_ORDER:
        base = copy.deepcopy(BUILTIN_SITES[sid])
        base["id"] = sid
        ov = overrides.get(sid) or {}
        merged = {}
        for k in _ALLOWED_OVERRIDE_KEYS:
            if k in ov and ov[k] not in (None, ""):
                merged[k] = ov[k]
        if "selectors" in ov:
            merged["selectors"] = _merge_selectors(base.get("selectors"), ov.get("selectors"))
        site = _normalize_site(merged, builtin=base)
        site["overridden"] = bool(ov)
        out.append(site)
        seen.add(sid)
    for raw in custom:
        if not isinstance(raw, dict):
            continue
        site = _normalize_site(raw, builtin=None)
        if not site["id"] or site["id"] in seen:
            continue
        site["custom"] = True
        site["overridden"] = False
        out.append(site)
        seen.add(site["id"])
    # custom overrides for builtin ids that are not in SITE_ORDER (future-proof)
    for sid, ov in overrides.items():
        if sid in seen or sid not in BUILTIN_SITES:
            continue
        base = copy.deepcopy(BUILTIN_SITES[sid])
        base["id"] = sid
        site = _normalize_site(ov, builtin=base)
        site["overridden"] = True
        out.append(site)
        seen.add(sid)
    return out


def get_site(config, site_id):
    sites = get_sites(config)
    for s in sites:
        if s["id"] == site_id:
            return s
    for s in sites:
        if s["id"] == "DeepSeek":
            return s
    return _normalize_site({"id": "DeepSeek"}, builtin=BUILTIN_SITES["DeepSeek"])


def site_ids(config=None):
    return [s["id"] for s in get_sites(config)]


def normalize_selectors_payload(payload):
    """Sanitize selector JSON edited in the UI: each key -> list of strings."""
    out = {}
    if not isinstance(payload, dict):
        return out
    for k in EMPTY_SELECTORS:
        v = payload.get(k)
        if isinstance(v, str):
            v = [v] if v.strip() else []
        if isinstance(v, list):
            out[k] = [str(x).strip() for x in v if str(x).strip()]
    return out

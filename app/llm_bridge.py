"""Local OpenAI-compatible bridge backed by EAgent Next's free web chat engines.

Lets an external agent runtime (such as DeepSeek Harness via ``llm-pi-ai`` with
``api: openai-completions``) call chat completions without any paid API key: requests are
executed against a free web chat platform (DeepSeek / ChatGPT / ... ) driven by CDP.

Security: binds to 127.0.0.1 only and requires a local bearer token.
"""
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .web_engine import create_web_engine
from .logger import log

MAX_CONTEXT_CHARS = 48000
MAX_TOOL_RESULT_CHARS = 4000
GEN_LOCK = threading.Lock()


class _DictConfig(dict):
    def get(self, k, default=None):  # dict already has get; keep explicit for clarity
        return super().get(k, default)


def _content_to_text(content):
    """OpenAI message content can be a string or an array of parts."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict):
                if part.get("type") == "text":
                    out.append(str(part.get("text") or ""))
                elif part.get("type") == "image_url":
                    out.append("[图片]")
        return "\n".join(x for x in out if x)
    return str(content)


def build_prompt(messages, tools=None):
    """Flatten an OpenAI chat messages array into a single self-contained prompt."""
    blocks = []
    system_parts = []
    for m in messages or []:
        role = m.get("role")
        text = _content_to_text(m.get("content")).strip()
        if role == "system":
            if text:
                system_parts.append(text)
            continue
        if role == "user":
            if text:
                blocks.append("【用户】\n" + text)
        elif role == "assistant":
            tc = m.get("tool_calls") or []
            if tc:
                for t in tc:
                    fn = t.get("function") or {}
                    blocks.append("【助手请求工具】\n" + json.dumps(
                        {"name": fn.get("name", ""), "arguments": _safe_json(fn.get("arguments", "{}"))},
                        ensure_ascii=False))
            if text:
                blocks.append("【助手】\n" + text)
        elif role == "tool":
            body = text[:MAX_TOOL_RESULT_CHARS] + ("…（截断）" if len(text) > MAX_TOOL_RESULT_CHARS else "")
            blocks.append("【工具返回结果】\n" + body)
    if system_parts:
        blocks.insert(0, "【系统指令】\n" + "\n\n".join(system_parts))
    if tools:
        defs = []
        for t in tools or []:
            fn = t.get("function") or t
            name = fn.get("name") or ""
            if not name:
                continue
            defs.append({
                "name": name,
                "description": (fn.get("description") or "")[:500],
                "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
            })
        if defs:
            tool_spec = json.dumps(defs, ensure_ascii=False)
            blocks.append(
                "【可用工具定义】\n你可以调用以下工具之一。需要调用工具时，只输出一个 ```tool_call 代码块，内容为 JSON，"
                "形如 {\"name\": \"工具名\", \"arguments\": {...参数...}}，不要输出多余解释；"
                "如果无需工具或已经得到答案，直接正常文字回答。\n" + tool_spec[:16000])
    blocks.append("【指令】请结合以上上下文与最新工具返回结果，给出本轮回答或下一步工具调用。")
    full = "\n\n".join(blocks)
    if len(full) > MAX_CONTEXT_CHARS:
        full = full[-MAX_CONTEXT_CHARS:]
    return full


def _safe_json(s):
    if isinstance(s, (dict, list)):
        return s
    try:
        return json.loads(s or "{}")
    except Exception:
        return {"raw": s}


def parse_tool_calls(text):
    """Extract tool call JSON blocks from a model reply. Returns (clean_text, tool_calls)."""
    calls = []
    cleaned = text or ""

    def _make(name, args):
        cid = "call_" + secrets.token_hex(4)
        calls.append({
            "id": cid,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args if isinstance(args, (dict, list)) else {"value": args}, ensure_ascii=False)},
        })

    # 1. fenced blocks ```tool_call ... ``` or ```json ... ```
    pattern = re.compile(r"```(?:tool_call|json)?\s*(\{.*?\})\s*```", re.S)
    spans = []
    for m in pattern.finditer(cleaned):
        try:
            obj = json.loads(m.group(1))
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if isinstance(obj.get("tool_calls"), list):
            for c in obj["tool_calls"]:
                fn = (c or {}).get("function") or {}
                if fn.get("name"):
                    args = fn.get("arguments") or {}
                    _make(fn["name"], _safe_json(args) if isinstance(args, str) else args)
            spans.append(m.span())
        elif obj.get("name") and ("arguments" in obj or "parameters" in obj):
            args = obj.get("arguments", obj.get("parameters", {}))
            _make(str(obj["name"]), _safe_json(args) if isinstance(args, str) else args)
            spans.append(m.span())
    for s, e in reversed(spans):
        cleaned = cleaned[:s] + cleaned[e:]
    return cleaned.strip(), calls


class LLMBridge:
    """Runs a local OpenAI-compatible HTTP server in a daemon thread."""

    def __init__(self, bm, config_provider, platform_getter=None):
        self.bm = bm
        self._config_provider = config_provider      # callable returning dict-like config
        self._platform_getter = platform_getter or (lambda: (self._config_provider().get("platform") or "DeepSeek"))
        self.token = "eagent-" + secrets.token_hex(8)
        self.httpd = None
        self._thread = None
        self.port = None
        self.calls = 0
        self.last_error = ""
        self.last_reply = ""
        self.started_at = 0

    # ------------------------------------------------------------------ lifecycle
    def start(self, port=0):
        if self.httpd is not None:
            return True, self.base_url()
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _auth_ok(self):
                auth = self.headers.get("Authorization") or ""
                return auth.strip() == "Bearer " + bridge.token

            def _json(self, obj, code=200):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except Exception:
                    pass

            def do_GET(self):
                path = self.path.split("?")[0]
                if path in ("/v1/models", "/models"):
                    model = bridge.model_id()
                    return self._json({"object": "list", "data": [
                        {"id": model, "object": "model", "created": int(time.time()), "owned_by": "eagent-next-web"}
                    ]})
                if path in ("/health", "/v1/health"):
                    return self._json({"ok": True, "model": bridge.model_id(), "platform": bridge.platform()})
                return self._json({"error": {"message": "not found"}}, 404)

            def do_POST(self):
                path = self.path.split("?")[0]
                if path not in ("/v1/chat/completions", "/chat/completions"):
                    return self._json({"error": {"message": "not found"}}, 404)
                if not self._auth_ok():
                    return self._json({"error": {"message": "unauthorized"}}, 401)
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                except Exception as exc:
                    return self._json({"error": {"message": "bad json: %s" % exc}}, 400)
                return bridge.handle_completion(self, body)

        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            self.httpd.daemon_threads = True
            self.port = self.httpd.server_address[1]
            self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self._thread.start()
            self.started_at = time.time()
            log.ok("本地免费模型桥接已启动: %s" % self.base_url())
            return True, self.base_url()
        except Exception as exc:  # noqa: BLE001
            self.httpd = None
            return False, str(exc)

    def stop(self):
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
            except Exception:
                pass
            self.httpd = None

    @property
    def running(self):
        return self.httpd is not None

    def base_url(self):
        return "http://127.0.0.1:%d/v1" % self.port if self.port else ""

    def platform(self):
        return self._platform_getter()

    def model_id(self):
        return "eagent-web-%s" % re.sub(r"[^a-zA-Z0-9_-]", "-", self.platform())

    def set_platform(self, platform):
        if platform:
            self._platform_getter = lambda p=platform: p

    def status(self):
        return {"running": self.running, "base_url": self.base_url(), "token": self.token if self.running else "",
                "model": self.model_id(), "platform": self.platform(), "calls": self.calls,
                "last_error": self.last_error, "last_reply": self.last_reply[-200:]}

    # ------------------------------------------------------------------ completion
    def handle_completion(self, handler, body):
        messages = body.get("messages") or []
        tools = body.get("tools")
        stream = bool(body.get("stream"))
        cfg = dict(self._config_provider())
        # bridge runs against a free web platform, never API mode
        platform = body.get("x-eagent-platform") or self.platform()
        cfg["platform"] = platform
        if not cfg.get("reply_timeout"):
            cfg["reply_timeout"] = 300
        prompt = build_prompt(messages, tools)
        model = body.get("model") or self.model_id()

        with GEN_LOCK:
            self.calls += 1
            engine = create_web_engine(_DictConfig(cfg), self.bm)
            ok, msg = engine.launch()
            if not ok:
                self.last_error = msg
                return handler._json({"error": {"message": "浏览器启动失败: %s" % msg}}, 500)
            # fresh chat so each request sees only the supplied context
            try:
                engine.new_chat()
            except Exception:
                pass
            t0 = time.time()
            cancel = threading.Event()
            result = engine.send_and_wait(prompt, cancel_event=cancel)
        elapsed = round(time.time() - t0, 1)
        if not result.get("ok") and not result.get("text"):
            self.last_error = result.get("error") or "未知错误"
            if "输入框" in self.last_error or "未登录" in self.last_error:
                self.last_error = ("网页平台 %s 未就绪/未登录（%s）。请在 EAgent Next 调试浏览器中登录该平台网页版后重试。"
                                   % (platform, self.last_error))
            log.error("桥接请求失败: %s" % self.last_error)
            return handler._json({"error": {"message": self.last_error, "type": "bridge_error"}}, 500)

        text = result.get("text") or ""
        clean, calls = parse_tool_calls(text)
        self.last_error = ""
        self.last_reply = text
        log.ok("桥接返回（%s，用时 %ss，工具调用 %d 个）" % (platform, elapsed, len(calls)))
        usage = {"prompt_tokens": len(prompt) // 3, "completion_tokens": len(text) // 3,
                 "total_tokens": (len(prompt) + len(text)) // 3}

        message = {"role": "assistant", "content": clean or (None if calls else "")}
        finish = "stop"
        if calls:
            message["tool_calls"] = calls
            finish = "tool_calls"

        if not stream:
            return handler._json({"id": "chatcmpl-" + secrets.token_hex(6), "object": "chat.completion",
                                  "created": int(time.time()), "model": model,
                                  "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                                  "usage": usage})

        # SSE streaming
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.end_headers()

        def send_chunk(delta, fr=None):
            payload = {"id": "chatcmpl-stream", "object": "chat.completion.chunk", "created": int(time.time()),
                       "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": fr}]}
            handler.wfile.write(("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8"))
            handler.wfile.flush()

        try:
            send_chunk({"role": "assistant"})
            if clean:
                for i in range(0, len(clean), 24):
                    send_chunk({"content": clean[i:i + 24]})
            if calls:
                for i, c in enumerate(calls):
                    send_chunk({"tool_calls": [{"index": i, "id": c["id"], "type": "function",
                                               "function": c["function"]}]})
            send_chunk({}, finish)
            handler.wfile.write(b"data: [DONE]\n\n")
            handler.wfile.flush()
        except Exception:
            pass

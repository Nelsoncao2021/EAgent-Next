"""API engine: OpenAI-compatible and Anthropic-compatible streaming chat completions."""
import base64
import json
import mimetypes
import os
import threading
import time

import requests

from .logger import log

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


class ApiEngine:
    name = "api"

    def __init__(self, config):
        self.config = config
        self.messages = []          # normalized OpenAI-style history
        self._lock = threading.Lock()

    def reset(self):
        with self._lock:
            self.messages = []

    # ------------------------------------------------------------------ helpers
    def _api(self):
        return self.config.get("api") or {}

    @staticmethod
    def _read_text_file(path, limit=30000):
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
            try:
                return raw.decode(enc)[:limit]
            except Exception:
                continue
        return raw.decode("utf-8", errors="replace")[:limit]

    def _build_openai_content(self, text, files):
        blocks = [{"type": "text", "text": text}]
        extra_notes = []
        for f in files or []:
            if not os.path.exists(f):
                extra_notes.append("[附件不存在: %s]" % f)
                continue
            ext = os.path.splitext(f)[1].lower()
            if ext in IMAGE_EXT:
                mime = mimetypes.guess_type(f)[0] or "image/png"
                b64 = base64.b64encode(open(f, "rb").read()).decode("ascii")
                blocks.append({"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}})
            else:
                try:
                    content = self._read_text_file(f)
                    extra_notes.append("----- 附件: %s -----\n%s" % (f, content))
                except Exception as exc:
                    extra_notes.append("[附件读取失败: %s: %s]" % (f, exc))
        if extra_notes:
            blocks[0]["text"] = text + "\n\n" + "\n\n".join(extra_notes)
        return blocks if len(blocks) > 1 else blocks[0]["text"]

    def _build_anthropic_content(self, content):
        if isinstance(content, str):
            return content
        out = []
        for b in content:
            if b.get("type") == "text":
                out.append({"type": "text", "text": b.get("text", "")})
            elif b.get("type") == "image_url":
                url = b.get("image_url", {}).get("url", "")
                if url.startswith("data:") and ";base64," in url:
                    head, data = url.split(";base64,", 1)
                    out.append({"type": "image", "source": {"type": "base64", "media_type": head[5:], "data": data}})
        return out if out else ""

    def _anthropic_messages(self):
        out = []
        for m in self.messages:
            role = m.get("role")
            if role == "assistant":
                content = m.get("content") or ""
                if not content:
                    continue
                out.append({"role": "assistant", "content": content})
            else:
                out.append({"role": "user", "content": self._build_anthropic_content(m.get("content"))})
        return out

    # ------------------------------------------------------------------ send
    def send_and_wait(self, text, files=None, on_delta=None, cancel_event=None, system_prompt=""):
        api = self._api()
        key = (api.get("key") or "").strip()
        base = (api.get("url") or "").strip().rstrip("/")
        model = (api.get("model") or "").strip()
        reasoning = (api.get("reasoning") or "disabled").lower()
        fmt = (api.get("format") or "OpenAI").lower()
        if not (key and base and model):
            return {"ok": False, "error": "API 未配置完整（需要 Key / URL / 模型名）", "code": 1}
        t0 = time.time()
        user_content = self._build_openai_content(text, files or [])
        with self._lock:
            history = list(self.messages)
        history.append({"role": "user", "content": user_content})

        answer, thinking = "", ""
        last_push = [0.0]

        def emit(force=False):
            if not on_delta:
                return
            now = time.time()
            if force or now - last_push[0] > 0.08:
                last_push[0] = now
                on_delta(thinking, answer)

        try:
            if fmt == "anthropic":
                url = base if base.endswith("/v1/messages") else base + "/v1/messages"
                max_tokens = {"disabled": 8192, "high": 16384, "max": 32768}.get(reasoning, 8192)
                body = {"model": model, "max_tokens": max_tokens, "messages": self._anthropic_messages(), "stream": True}
                if system_prompt:
                    body["system"] = system_prompt
                if reasoning != "disabled":
                    body["thinking"] = {"type": "enabled", "budget_tokens": 20000 if reasoning == "max" else 10000}
                headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
                resp = requests.post(url, headers=headers, json=body, stream=True, timeout=(15, 600))
                if resp.status_code >= 400:
                    return {"ok": False, "error": "HTTP %d: %s" % (resp.status_code, resp.text[:500]), "code": 1}
                for raw in resp.iter_lines(decode_unicode=False):
                    if cancel_event is not None and cancel_event.is_set():
                        resp.close()
                        return {"ok": False, "cancelled": True, "error": "已停止", "code": 5}
                    if not raw:
                        continue
                    line = raw.decode("utf-8", errors="replace")
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    typ = obj.get("type")
                    if typ == "content_block_delta":
                        d = obj.get("delta") or {}
                        if d.get("type") == "text_delta":
                            answer += d.get("text", "")
                            emit()
                        elif d.get("type") == "thinking_delta":
                            thinking += d.get("thinking", "")
                            emit()
                    elif typ == "error":
                        return {"ok": False, "error": "API 错误: %s" % json.dumps(obj.get("error"), ensure_ascii=False), "code": 1}
            else:
                url = base if base.endswith("/chat/completions") else (base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions")
                msgs = []
                if system_prompt:
                    msgs.append({"role": "system", "content": system_prompt})
                msgs.extend(history)
                body = {"model": model, "messages": msgs, "stream": True}
                if reasoning == "disabled":
                    body["thinking"] = {"type": "disabled"}
                else:
                    body["reasoning_effort"] = reasoning
                headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
                resp = requests.post(url, headers=headers, json=body, stream=True, timeout=(15, 600))
                if resp.status_code >= 400:
                    return {"ok": False, "error": "HTTP %d: %s" % (resp.status_code, resp.text[:500]), "code": 1}
                for raw in resp.iter_lines(decode_unicode=False):
                    if cancel_event is not None and cancel_event.is_set():
                        resp.close()
                        return {"ok": False, "cancelled": True, "error": "已停止", "code": 5}
                    if not raw:
                        continue
                    line = raw.decode("utf-8", errors="replace")
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    if obj.get("error"):
                        return {"ok": False, "error": "API 错误: %s" % json.dumps(obj["error"], ensure_ascii=False), "code": 1}
                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("reasoning_content"):
                        thinking += delta["reasoning_content"]
                        emit()
                    if delta.get("reasoning"):
                        thinking += delta["reasoning"]
                        emit()
                    if delta.get("content"):
                        answer += delta["content"]
                        emit()
        except requests.exceptions.RequestException as exc:
            return {"ok": False, "error": "网络错误: %s" % exc, "code": 1}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "API 调用异常: %s" % exc, "code": 1}

        if not answer.strip() and not thinking.strip():
            return {"ok": False, "error": "API 返回了空内容", "code": 1}
        emit(force=True)
        with self._lock:
            self.messages.append({"role": "user", "content": user_content})
            self.messages.append({"role": "assistant", "content": answer, "reasoning_content": thinking})
        log.ok("API 回复完成 (%d 字，用时 %.1fs)" % (len(answer), time.time() - t0))
        return {"ok": True, "text": answer, "thinking": thinking}

    def test_connection(self):
        """Lightweight connectivity / credential check using a 1-token request."""
        api = self._api()
        key, base, model = (api.get("key") or "").strip(), (api.get("url") or "").strip().rstrip("/"), (api.get("model") or "").strip()
        if not (key and base and model):
            return {"ok": False, "error": "请先填写 Key / URL / 模型名"}
        fmt = (api.get("format") or "OpenAI").lower()
        try:
            if fmt == "anthropic":
                url = base if base.endswith("/v1/messages") else base + "/v1/messages"
                r = requests.post(url, headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                                  json={"model": model, "max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]}, timeout=30)
            else:
                url = base if base.endswith("/chat/completions") else (base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions")
                r = requests.post(url, headers={"Authorization": "Bearer " + key},
                                  json={"model": model, "max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]}, timeout=30)
            if r.status_code < 400:
                return {"ok": True, "message": "连接成功（HTTP %d）" % r.status_code}
            return {"ok": False, "error": "HTTP %d: %s" % (r.status_code, r.text[:300])}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "连接失败: %s" % exc}

"""Conversation history persistence (one JSON file per session)."""
import json
import os
import re
import threading
import time
import uuid

from . import paths
from .logger import log


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class History:
    def __init__(self):
        self._lock = threading.RLock()
        self.dir = paths.history_dir()

    def _path(self, sid):
        return os.path.join(self.dir, sid + ".json")

    def create(self, engine="web", platform="DeepSeek", workdir=""):
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        session = {
            "id": sid, "title": "新对话", "created": _now(), "updated": _now(),
            "engine": engine, "platform": platform, "workdir": workdir,
            "messages": [], "rounds": 0, "steps": 0,
        }
        self.save(session)
        return session

    def save(self, session):
        with self._lock:
            session["updated"] = _now()
            try:
                p = self._path(session["id"])
                tmp = p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(session, f, ensure_ascii=False, indent=1)
                os.replace(tmp, p)
            except Exception as exc:
                log.warn("保存会话失败: %s" % exc)

    def add_message(self, session, role, content, **extra):
        msg = {"id": uuid.uuid4().hex[:10], "role": role, "content": content, "ts": _now()}
        msg.update(extra)
        session["messages"].append(msg)
        if role == "user" and session.get("title") in ("新对话", "", None) and not extra.get("auto"):
            title = re.sub(r"\s+", " ", content or "").strip()
            skip_prefixes = ("现在开始根据这提示词", "原临时文件夹已被清空", "停下", "程序报错了", "报错了")
            if title and not title.startswith(skip_prefixes):
                session["title"] = (title[:26] + "…") if len(title) > 26 else title
        self.save(session)
        return msg

    def update_message(self, session, msg_id, **fields):
        for m in session["messages"]:
            if m.get("id") == msg_id:
                m.update(fields)
                break
        self.save(session)

    def list(self):
        out = []
        with self._lock:
            try:
                names = os.listdir(self.dir)
            except Exception:
                names = []
            for name in names:
                if not name.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(self.dir, name), "r", encoding="utf-8") as f:
                        s = json.load(f)
                    out.append({
                        "id": s.get("id"), "title": s.get("title", "未命名"),
                        "created": s.get("created", ""), "updated": s.get("updated", ""),
                        "engine": s.get("engine", "web"), "platform": s.get("platform", ""),
                        "workdir": s.get("workdir", ""), "count": len(s.get("messages", [])),
                        "rounds": s.get("rounds", 0), "steps": s.get("steps", 0),
                        "preview": next((m.get("content", "") for m in s.get("messages", []) if m.get("role") == "assistant"), "")[:80],
                    })
                except Exception:
                    continue
        out.sort(key=lambda x: x.get("updated", ""), reverse=True)
        return out

    def get(self, sid):
        try:
            with open(self._path(sid), "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def delete(self, sid):
        try:
            os.remove(self._path(sid))
            return True
        except Exception:
            return False

    def rename(self, sid, title):
        s = self.get(sid)
        if not s:
            return False
        s["title"] = (title or "").strip()[:60] or "未命名"
        self.save(s)
        return True

    def export_markdown(self, sid):
        s = self.get(sid)
        if not s:
            return None
        lines = ["# %s" % s.get("title", "EAgent 对话"), "",
                 "- 创建时间：%s" % s.get("created", ""),
                 "- 引擎：%s %s" % ("网页版" if s.get("engine") == "web" else "API", s.get("platform", "")),
                 "- 工作目录：%s" % (s.get("workdir") or "未设置"),
                 "- 轮次 / 步数：%s / %s" % (s.get("rounds", 0), s.get("steps", 0)), "", "---", ""]
        for m in s.get("messages", []):
            role = m.get("role")
            if role == "user":
                lines += ["## 🧑 用户", "", m.get("content", ""), ""]
                for f in m.get("files") or []:
                    lines.append("- 附件：`%s`" % f)
                lines.append("")
            elif role == "assistant":
                lines += ["## 🤖 助手", ""]
                if m.get("thinking"):
                    lines += ["<details><summary>思考过程</summary>", "", m["thinking"], "", "</details>", ""]
                lines += [m.get("content", ""), ""]
            elif role == "tool":
                t = m.get("tool") or {}
                lines += ["### 🛠 %s · %s" % (t.get("label", "工具"), t.get("status", "")), "",
                          "```powershell", t.get("code", ""), "```", ""]
                if t.get("result"):
                    lines += ["**结果**", "", "```", t["result"][:4000], "```", ""]
        out_dir = paths.data_dir("exports")
        fp = os.path.join(out_dir, "%s.md" % sid)
        with open(fp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return fp

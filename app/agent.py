"""Agent orchestrator: conversation turn lifecycle, tool loop, approvals, counters, snapshots."""
import os
import random
import shutil
import threading
import time
import uuid

from . import diff_tool, paths, prompts, skills, tools, winutil
from .api_engine import ApiEngine
from .logger import log
from .web_engine import create_web_engine

PHASE_LABELS = {
    "idle": "空闲",
    "waiting_delay": "延迟等待中",
    "sending": "正在发送",
    "waiting_reply": "等待 AI 回复",
    "tool_running": "正在执行工具",
    "waiting_approval": "等待授权",
    "stopped": "已停止",
}


class Agent:
    def __init__(self, config, emit, history, bm):
        self.config = config
        self.emit = emit
        self.history = history
        self.bm = bm
        self.tool = tools.ToolExecutor(config, emit)
        self.api = ApiEngine(config)
        self.web = create_web_engine(config, bm)
        self._web_platform = config.get("platform") or "DeepSeek"

        self.session = None
        self.busy = False
        self.phase = "idle"
        self.rounds = 0
        self.steps = 0
        self.error_attempts = 0
        self.cancel_event = threading.Event()
        self._skip_delay = threading.Event()
        self._approval = None
        self._delay = None
        self._lock = threading.RLock()
        self._snapshot_dir = None
        self._stream_msg_id = None
        self._last_diff = None
        self._started = False

    # ------------------------------------------------------------------ helpers
    def engine_mode(self):
        return self.config.get("engine") or "web"

    def _ensure_web_engine(self):
        platform = self.config.get("platform") or "DeepSeek"
        if platform != self._web_platform or self.web is None:
            try:
                self.web.stop()
            except Exception:
                pass
            self.web = create_web_engine(self.config, self.bm)
            self._web_platform = platform
        return self.web

    def engine(self):
        if self.engine_mode() == "api":
            return self.api
        return self._ensure_web_engine()

    def state(self):
        with self._lock:
            return {
                "engine": self.engine_mode(),
                "platform": self.config.get("platform"),
                "busy": self.busy,
                "phase": self.phase,
                "phase_label": PHASE_LABELS.get(self.phase, self.phase),
                "rounds": self.rounds,
                "steps": self.steps,
                "workdir": self.config.get("workdir") or "",
                "session_id": self.session.get("id") if self.session else None,
                "session_title": self.session.get("title") if self.session else None,
                "started": self._started,
                "api_ready": self.config.api_ready(),
                "delay": dict(self._delay) if self._delay else None,
                "approval": ({"id": self._approval["id"], **self._approval["info"]} if self._approval else None),
            }

    def _emit_state(self):
        self.emit("state", self.state())

    def _set_phase(self, phase):
        self.phase = phase
        self._emit_state()

    def current_session(self):
        return self.session

    # ------------------------------------------------------------------ setup / session
    def prepare_workdir(self, workdir=None):
        """Validate workdir, reset temp dir, unpack skills, reset snapshot."""
        if workdir:
            workdir = os.path.abspath(workdir)
            if not os.path.isdir(workdir):
                return False, "目录不存在"
            self.config.set("workdir", workdir)
            self.config.save()
        wd = self.config.get("workdir") or ""
        if not wd or not os.path.isdir(wd):
            return False, "请先选择工作目录"
        d = paths.temp_dir()
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
        skills.ensure_skills()
        self._snapshot_dir = None
        self.ensure_snapshot()
        return True, wd

    def ensure_snapshot(self):
        wd = self.config.get("workdir") or ""
        if not wd or not os.path.isdir(wd):
            return None
        snap = os.path.join(paths.temp_dir(), "snapshot_0")
        if self._snapshot_dir and os.path.exists(os.path.join(self._snapshot_dir, "manifest.json")):
            return self._snapshot_dir
        try:
            os.makedirs(snap, exist_ok=True)
            diff_tool.snapshot(wd, snap)
            self._snapshot_dir = snap
            log.info("已创建工作目录快照（用于变更比对）")
        except Exception as exc:  # noqa: BLE001
            log.warn("创建快照失败: %s" % exc)
        return self._snapshot_dir

    def start_session(self, mode="new"):
        """Start a conversation (new prompt upload, or continue in the cleared temp dir)."""
        if self.busy:
            return {"ok": False, "error": "当前有任务正在执行"}
        ok, wd = self.prepare_workdir()
        if not ok:
            return {"ok": False, "error": wd}
        engine = self.engine()
        if self.engine_mode() == "web":
            ok, msg = engine.launch()
            if not ok:
                return {"ok": False, "error": msg}
            info = engine.diagnose()
            if not info.get("logged_in"):
                return {"ok": False, "error": "浏览器已打开，但还没检测到登录后的输入框。请先在浏览器里登录 %s，再点击开始。" % self.config.get("platform")}
        else:
            if not self.config.api_ready():
                return {"ok": False, "error": "请先在设置中配置 API（Key / URL / 模型）"}

        self.session = self.history.create(self.engine_mode(), self.config.get("platform"), wd)
        self.api.reset()
        self.rounds = 0
        self.steps = 0
        self.error_attempts = 0
        self._started = True
        self._last_diff = None
        temp = paths.temp_dir()
        sys_prompt = prompts.build_system_prompt(self.config, wd, temp, paths.skills_dir())
        self._system_prompt = sys_prompt
        auto_append = self.config.get("auto_append_text") or ""

        if mode == "continue":
            text = prompts.MSG_OLD_CHAT.format(temp=temp)
            files = []
            opts = {"force_append": False, "auto_followup": False}
        else:
            role_file = os.path.join(temp, "角色扮演.txt")
            with open(role_file, "w", encoding="utf-8-sig") as f:
                f.write(sys_prompt)
            text = prompts.with_auto_append(prompts.MSG_NEW_CHAT, auto_append, True)
            files = [role_file]
            opts = {"force_append": False, "auto_followup": False}
        self.emit("session", {"session": self.session})
        self._emit_state()
        self._launch_worker(text, files, opts)
        return {"ok": True, "session_id": self.session["id"]}

    def send_user(self, text, files=None):
        if self.busy:
            return {"ok": False, "error": "上一步还在执行中"}
        text = (text or "").strip()
        files = [f for f in (files or []) if f and os.path.exists(f)]
        if not text and not files:
            return {"ok": False, "error": "内容为空"}
        wd = self.config.get("workdir") or ""
        if not wd or not os.path.isdir(wd):
            return {"ok": False, "error": "请先选择工作目录"}
        if self.engine_mode() == "api" and not self.config.api_ready():
            return {"ok": False, "error": "请先配置 API"}
        if self.session is None:
            ok, wd_or_err = self.prepare_workdir()
            if not ok:
                return {"ok": False, "error": wd_or_err}
            temp = paths.temp_dir()
            self._system_prompt = prompts.build_system_prompt(self.config, wd, temp, paths.skills_dir())
            if self.engine_mode() == "web":
                ok, msg = self.engine().launch()
                if not ok:
                    return {"ok": False, "error": msg}
                info = self.engine().diagnose()
                if not info.get("logged_in"):
                    return {"ok": False, "error": "浏览器已打开，但还没检测到登录后的输入框。请先登录 %s 再发送。" % self.config.get("platform")}
                role_file = os.path.join(temp, "角色扮演.txt")
                with open(role_file, "w", encoding="utf-8-sig") as f:
                    f.write(self._system_prompt)
                if role_file not in files:
                    files = [role_file] + files
            self.session = self.history.create(self.engine_mode(), self.config.get("platform"), wd)
            self.rounds = 0
            self.steps = 0
            self._started = True
            self.emit("session", {"session": self.session})
        self._launch_worker(text, files, {"force_append": False, "auto_followup": False})
        return {"ok": True}

    def _launch_worker(self, text, files, opts):
        self.cancel_event.clear()
        self._skip_delay.clear()
        self.tool.reset_cancel()
        self.busy = True
        self.phase = "sending"
        self._emit_state()
        t = threading.Thread(target=self._worker, args=(text, files, opts), daemon=True)
        t.start()

    # ------------------------------------------------------------------ main loop
    def _worker(self, text, files, opts):
        log.info("开始处理任务")
        try:
            while True:
                res = self._do_send(text, files, opts)
                action = res.get("action")
                if action == "followup":
                    text, files, opts = res["text"], res.get("files") or [], res.get("opts") or {"auto_followup": True}
                    continue
                break
        except Exception as exc:  # noqa: BLE001
            log.error("任务线程异常: %s" % exc)
            self.emit("toast", {"kind": "error", "text": "内部错误: %s" % exc})
        finally:
            self.busy = False
            self._approval = None
            self._delay = None
            self._stream_msg_id = None
            self.phase = "idle"
            self._emit_state()
            log.info("任务处理结束")

    def _counters_for_send(self):
        self.rounds += 1
        self._emit_state()

    def _do_send(self, text, files, opts):
        auto_followup = bool(opts.get("auto_followup"))
        force_append = bool(opts.get("force_append"))
        is_api = self.engine_mode() == "api"
        auto_append = self.config.get("auto_append_text") or ""
        every = int(self.config.get("append_every") or 3)

        # 1. human-like delay before auto follow-ups (web mode only, requires auto-exec like the original)
        if auto_followup and not is_api and self.config.get("delay_enabled") and self.config.get("auto_exec") and self.rounds > 0:
            lo, hi = int(self.config.get("delay_min") or 0), int(self.config.get("delay_max") or 0)
            total = random.randint(lo, max(lo, hi))
            if total > 0:
                self.phase = "waiting_delay"
                for left in range(total, 0, -1):
                    if self.cancel_event.is_set():
                        self._delay = None
                        return {"action": "done"}
                    if self._skip_delay.is_set():
                        break
                    self._delay = {"remaining": left, "total": total}
                    self._emit_state()
                    for _ in range(10):
                        if self.cancel_event.is_set():
                            self._delay = None
                            return {"action": "done"}
                        if self._skip_delay.is_set():
                            break
                        time.sleep(0.1)
                    if self._skip_delay.is_set():
                        break
                self._delay = None
                log.info("延迟等待结束，继续发送")

        # 2. auto append anti-drift prompt every N sends
        self._counters_for_send()
        send_text = text
        if force_append or (auto_append and every > 0 and (self.rounds + self.steps) % every == 0):
            send_text = prompts.with_auto_append(text, auto_append, True)

        # 3. record user message in session
        user_msg = self.history.add_message(self.session, "user", text, files=files, auto=auto_followup)
        self.emit("message", {"message": user_msg})

        # 4. assistant placeholder
        if is_api and not getattr(self, "_system_prompt", None):
            self._system_prompt = prompts.build_system_prompt(self.config, self.config.get("workdir") or "", paths.temp_dir(), paths.skills_dir())
        asst = self.history.add_message(self.session, "assistant", "", streaming=True)
        self._stream_msg_id = asst["id"]
        self.emit("message", {"message": asst})

        self.phase = "sending"
        self._emit_state()
        engine = self.engine()

        last_emit = [0.0]
        last_payload = [None]

        def on_delta(*args):
            # DeepSeek passes (text,), API passes (thinking, answer)
            if is_api:
                thinking, answer = args[0], args[1]
            else:
                thinking, answer = "", args[0]
            now = time.time()
            if now - last_emit[0] < 0.09:
                return
            last_emit[0] = now
            if last_payload[0] == (thinking, answer):
                return
            last_payload[0] = (thinking, answer)
            self.emit("delta", {"id": asst["id"], "text": answer, "thinking": thinking})

        self.phase = "waiting_reply"
        self._emit_state()
        if is_api:
            result = engine.send_and_wait(send_text, files, on_delta=on_delta, cancel_event=self.cancel_event,
                                          system_prompt=getattr(self, "_system_prompt", ""))
        else:
            result = engine.send_and_wait(send_text, files, on_delta=on_delta, cancel_event=self.cancel_event)

        if result.get("cancelled"):
            self.history.update_message(self.session, asst["id"], content=result.get("error") or "已停止", streaming=False, stopped=True)
            self.emit("message_update", {"id": asst["id"], "patch": {"content": result.get("error") or "已停止", "streaming": False, "stopped": True}})
            return {"action": "done"}

        if not result.get("ok"):
            err = result.get("error") or "未知错误"
            log.error("发送/等待失败: %s" % err)
            self.history.update_message(self.session, asst["id"], content="⚠ 出错了：%s" % err, streaming=False, error=True)
            self.emit("message_update", {"id": asst["id"], "patch": {"content": "⚠ 出错了：%s" % err, "streaming": False, "error": True}})
            self.error_attempts += 1
            fatal = ("未配置" in err) or ("未找到 Edge" in err) or ("API 调用异常" in err and "未配置" in err)
            if self.error_attempts < 3 and not fatal:
                retry_text = prompts.ERR_EMPTY_API if is_api else prompts.ERR_EMPTY_WEB
                log.warn("第 %d 次自动重试" % self.error_attempts)
                return {"action": "followup", "text": retry_text, "files": [], "opts": {"auto_followup": True}}
            self.emit("toast", {"kind": "error", "text": "多次重试后仍失败：%s" % err})
            return {"action": "done"}

        self.error_attempts = 0
        reply_text = result.get("text") or ""
        thinking = result.get("thinking") or ""
        patch = {"content": reply_text, "streaming": False}
        if thinking:
            patch["thinking"] = thinking
        self.history.update_message(self.session, asst["id"], **patch)
        self.emit("message_update", {"id": asst["id"], "patch": patch})

        # 5. tool dispatch
        call = tools.parse_tool(reply_text)
        if call is not None:
            return self._handle_tool(call)

        # marker-like text without a recognised tool
        if "_识别头_完全保留本行注释" in reply_text:
            log.warn("检测到疑似工具标记但无法识别，提示 AI 重试")
            return {"action": "followup", "text": prompts.ERR_NO_TOOL, "files": [], "opts": {"auto_followup": True}}

        # 6. round complete -> diff report
        self._after_round()
        return {"action": "done"}

    # ------------------------------------------------------------------ tools
    def _handle_tool(self, call):
        self.steps += 1
        self.rounds -= 1
        log.info("识别到工具调用: %s" % tools.TOOL_LABELS.get(call.kind, call.kind))
        tool_msg = self.history.add_message(
            self.session, "tool", "",
            tool={"kind": call.kind, "label": tools.TOOL_LABELS.get(call.kind, call.kind), "code": call.payload.strip(),
                  "status": "pending", "result": ""})
        self.emit("message", {"message": tool_msg})
        mid = tool_msg["id"]

        def update(status, result="", **extra):
            t = dict(tool_msg["tool"])
            t["status"] = status
            t["result"] = result
            t.update(extra)
            self.history.update_message(self.session, mid, tool=t)
            self.emit("message_update", {"id": mid, "patch": {"tool": t}})

        # PowerShell needs explicit user approval unless auto-exec is on
        if call.kind == "ps" and not self.config.get("auto_exec"):
            approved, always = self._ask_approval(call)
            if always:
                self.config.update({"auto_exec": True})
                self.emit("config_changed", {"config": self.config.all()})
            if not approved:
                update("denied", "用户拒绝了本次执行")
                log.warn("用户拒绝执行 PowerShell")
                return {"action": "followup", "text": prompts.MSG_DENIED, "files": [], "opts": {"auto_followup": True}}

        self.phase = "tool_running"
        self._emit_state()
        self.emit("tool_state", {"id": mid, "status": "running"})
        update("running", "")

        try:
            if call.kind == "ps":
                res = self.tool.run_powershell(call.payload.strip())
                if res.get("cancelled"):
                    update("cancelled", "已停止")
                    return {"action": "done"}
                output = res.get("output") or ""
                if res.get("error") and not output:
                    update("error", res["error"])
                    return {"action": "followup",
                            "text": "PowerShell 启动失败：%s\nps脚本：%s" % (res["error"], call.payload.strip()),
                            "files": [], "opts": {"auto_followup": True}}
                preview = output if output else "(无输出)"
                if len(preview) > 4000:
                    preview = preview[:4000] + "\n… (已截断，完整内容见输出文件)"
                update("done" if res.get("ok") else "error", preview, elapsed=round(res.get("elapsed") or 0, 1),
                       out_file=res.get("out_file"), ps1=res.get("ps1"))
                if not output:
                    fb = ("我通过 PowerShell 运行脚本，正常时应产生输出，但这次没有任何输出，说明脚本写得不对。\n"
                          "脚本：\n%s" % call.payload.strip())
                    return {"action": "followup", "text": fb, "files": [], "opts": {"auto_followup": True}}
                if len(output) > 1000:
                    out_file = res.get("out_file")
                    update("done", preview, out_file=out_file, attached=out_file)
                    fb = "输出内容较长（%d 字符），已作为文件附上，请读取该文件。" % len(output)
                    return {"action": "followup", "text": fb, "files": [out_file], "opts": {"auto_followup": True}}
                return {"action": "followup", "text": output, "files": [], "opts": {"auto_followup": True}}

            if call.kind == "upload":
                inner = tools.mid(call.payload, "agent_上传文件_head(", ")agent_上传文件_end")
                raw_files = [x.strip().strip("'\"") for x in inner.split(",")] if inner.strip() else []
                valid = [f for f in raw_files if f and os.path.exists(f)]
                missing = [f for f in raw_files if f and not os.path.exists(f)]
                fb = "给你这个文件\n" + inner.strip()
                if missing:
                    fb += "\n\n以下文件不存在：" + "、".join(missing)
                if len(raw_files) > tools.MAX_UPLOAD_FILES:
                    fb += "\n\n不能这样，当前上传%d个文件，超过%d个限制，无法主动返回文件内容。你应该分批上传%d个文件" % (
                        len(raw_files), tools.MAX_UPLOAD_FILES, tools.MAX_UPLOAD_FILES)
                update("done" if valid else "error", "附加 %d 个文件" % len(valid) + (("\n缺失: " + "; ".join(missing)) if missing else ""))
                if not valid:
                    return {"action": "followup", "text": "上传失败：没有找到任何有效文件。\n" + fb, "files": [], "opts": {"auto_followup": True}}
                return {"action": "followup", "text": fb, "files": valid, "opts": {"auto_followup": True}}

            if call.kind == "screenshot":
                res = self.tool.screenshot()
                if not res.get("ok"):
                    update("error", res.get("error", "截图失败"))
                    return {"action": "followup", "text": "截图失败：%s" % res.get("error"), "files": [], "opts": {"auto_followup": True}}
                mx, my = res["mouse"]
                fb = ("我的物理屏幕高x宽是%d x %d，逻辑屏幕高x宽是%d x %d。还有当前鼠标逻辑坐标XY是(%d,%d)" % (
                    res["phys_h"], res["phys_w"], res["logical_h"], res["logical_w"], mx, my))
                update("done", fb, image=res["path"])
                return {"action": "followup", "text": fb, "files": [res["path"]], "opts": {"auto_followup": True}}

            if call.kind == "zoom":
                src = tools.mid(call.payload, "图片放大_1_star(", ")_1_图片放大_end").strip().strip("'\"")
                try:
                    cols = int(tools.mid(call.payload, "图片放大_2_star(", ")_2_图片放大_end").strip() or 2)
                    rows = int(tools.mid(call.payload, "图片放大_3_star(", ")_3_图片放大_end").strip() or 2)
                except Exception:
                    cols, rows = 2, 2
                res = self.tool.zoom_image(src, cols, rows)
                if not res.get("ok"):
                    update("error", res.get("error", "分割失败"))
                    return {"action": "followup", "text": "图片放大失败：%s" % res.get("error"), "files": [], "opts": {"auto_followup": True}}
                parts = res["files"]
                fb = "图片放大\n" + "\n".join(parts)
                if len(parts) > tools.MAX_UPLOAD_FILES:
                    fb += "\n\n不能这样，当前上传%d个图片。超过%d个限制。用【工具：上传文件】分批上传图片。" % (len(parts), tools.MAX_UPLOAD_FILES)
                update("done", "已分割为 %d 张（%d列 x %d行）" % (len(parts), cols, rows), files=parts)
                return {"action": "followup", "text": fb, "files": parts, "opts": {"auto_followup": True}}

            if call.kind == "topmost":
                hwnd_s = tools.mid(call.payload, "窗口_置顶_1_star(", ")_窗口_置顶_1_end").strip()
                flag_s = tools.mid(call.payload, "窗口_置顶_2_star(", ")_窗口_置顶_2_end").strip().lower()
                flag = flag_s in ("真", "true", "1", "yes")
                try:
                    ok = winutil.set_topmost(int(hwnd_s), flag)
                except Exception:
                    ok = False
                fb = "窗口置顶结果是[%s]。记得取消顶置" % ("真" if ok else "假")
                update("done" if ok else "error", fb)
                return {"action": "followup", "text": fb, "files": [], "opts": {"auto_followup": True}}

            if call.kind == "mouse":
                try:
                    x = int(tools.mid(call.payload, "agent_mouse_simulate_1_start(", ")_agent_mouse_simulate_1_end").strip())
                    y = int(tools.mid(call.payload, "agent_mouse_simulate_2_start(", ")_agent_mouse_simulate_2_end").strip())
                    act = int(tools.mid(call.payload, "agent_mouse_simulate_3_start(", ")_agent_mouse_simulate_3_end").strip() or 0)
                except Exception:
                    update("error", "参数解析失败（需要整数 X、Y、行为）")
                    return {"action": "followup", "text": "鼠标参数解析失败，请检查 X/Y/行为 是否为整数。", "files": [], "opts": {"auto_followup": True}}
                hid = {winutil.own_hwnd(), winutil.ui_hwnd()}
                for h in hid:
                    winutil.show_window(h, winutil.SW_HIDE)
                time.sleep(0.45)
                winutil.mouse_click(x, y, act)
                time.sleep(0.15)
                for h in hid:
                    winutil.show_window(h, winutil.SW_SHOW)
                cx, cy = winutil.cursor_pos()
                fb = "已执行，除非我自己动了鼠标。现在鼠标所在屏幕逻辑XY坐标是(%d,%d)" % (cx, cy)
                update("done", fb)
                return {"action": "followup", "text": fb, "files": [], "opts": {"auto_followup": True}}

            if call.kind == "keyboard":
                vks = []
                for i in (1, 2, 3):
                    s = tools.mid(call.payload, "agent_keyboard_simulate_%d_start(" % i, ")_agent_keyboard_simulate_%d_end" % i).strip()
                    if s:
                        try:
                            vks.append(int(s))
                        except Exception:
                            pass
                hw = tools.mid(call.payload, "agent_keyboard_simulate_4_start(", ")_agent_keyboard_simulate_4_end").strip()
                hid = {winutil.own_hwnd(), winutil.ui_hwnd()}
                for h in hid:
                    winutil.show_window(h, winutil.SW_HIDE)
                time.sleep(0.45)
                if hw:
                    try:
                        winutil.set_foreground(int(hw))
                        time.sleep(0.3)
                    except Exception:
                        pass
                winutil.press_keys(vks)
                time.sleep(0.1)
                for h in hid:
                    winutil.show_window(h, winutil.SW_SHOW)
                fb = "执行了"
                update("done", "按键: %s" % (vks or "无"))
                return {"action": "followup", "text": fb, "files": [], "opts": {"auto_followup": True}}

            if call.kind == "open":
                path = tools.mid(call.payload, "open_1_(", ")_1_end").strip()
                args = tools.mid(call.payload, "open_2_(", ")_2_end").strip()
                res = self.tool.open_path(path, args)
                fb = "执行了" if res.get("ok") else "打开失败：%s" % res.get("error")
                update("done" if res.get("ok") else "error", fb)
                return {"action": "followup", "text": fb, "files": [], "opts": {"auto_followup": True}}

            update("error", "未知工具类型")
            return {"action": "done"}
        except Exception as exc:  # noqa: BLE001
            log.error("工具执行异常: %s" % exc)
            update("error", "工具执行异常: %s" % exc)
            return {"action": "followup", "text": "工具执行异常：%s" % exc, "files": [], "opts": {"auto_followup": True}}

    # ------------------------------------------------------------------ approval
    def _ask_approval(self, call):
        ev = threading.Event()
        aid = uuid.uuid4().hex[:8]
        info = {"kind": call.kind, "label": tools.TOOL_LABELS.get(call.kind, call.kind), "code": call.payload.strip()}
        self._approval = {"id": aid, "event": ev, "allow": False, "always": False, "info": info}
        self.phase = "waiting_approval"
        self._emit_state()
        self.emit("approval", {"id": aid, **info})
        deadline = time.time() + 300
        while time.time() < deadline:
            if ev.wait(0.15):
                break
            if self.cancel_event.is_set():
                break
        ap = self._approval
        self._approval = None
        self.emit("approval_closed", {"id": aid})
        if ap and ev.is_set():
            return bool(ap["allow"]), bool(ap["always"])
        return False, False

    def resolve_approval(self, allow, always=False):
        with self._lock:
            ap = self._approval
            if not ap:
                return False
            ap["allow"] = bool(allow)
            ap["always"] = bool(always) and bool(allow)
            ap["event"].set()
        self._emit_state()
        return True

    # ------------------------------------------------------------------ stop
    def stop(self):
        log.warn("用户触发停止")
        self.cancel_event.set()
        try:
            self.engine().stop()
        except Exception:
            pass
        try:
            self.tool.cancel()
        except Exception:
            pass
        ap = self._approval
        if ap:
            ap["allow"] = False
            ap["event"].set()
        return {"ok": True}

    def skip_delay(self):
        """Skip the remaining random delay without cancelling the task."""
        if self.phase == "waiting_delay":
            self._skip_delay.set()
            return {"ok": True}
        return {"ok": False}

    def interrupt_delay(self):
        return self.stop()

    # ------------------------------------------------------------------ diff
    def _after_round(self):
        if not self.config.get("auto_diff"):
            return
        wd = self.config.get("workdir") or ""
        if not wd or not self._snapshot_dir:
            return
        try:
            out_html = os.path.join(paths.temp_dir(), "diff_report.html")
            rep = diff_tool.make_report(self._snapshot_dir, wd, out_html)
            self._last_diff = rep
            payload = {k: (v[:300] if isinstance(v, list) else v) for k, v in rep.items()}
            self.emit("diff", payload)
            if rep["total"]:
                log.info("本轮工作目录变更：新增 %d / 删除 %d / 修改 %d" % (len(rep["added"]), len(rep["removed"]), len(rep["changed"])))
                self.emit("toast", {"kind": "info", "text": "本轮修改了 %d 个文件（新增 %d / 删除 %d / 修改 %d）" % (
                    rep["total"], len(rep["added"]), len(rep["removed"]), len(rep["changed"]))})
        except Exception as exc:  # noqa: BLE001
            log.warn("生成变更报告失败: %s" % exc)

    def refresh_diff(self, reset_snapshot=False):
        wd = self.config.get("workdir") or ""
        if not wd or not os.path.isdir(wd):
            return {"ok": False, "error": "请先选择工作目录"}
        if reset_snapshot or not self._snapshot_dir:
            self._snapshot_dir = None
            self.ensure_snapshot()
            return {"ok": True, "added": [], "removed": [], "changed": [], "total": 0, "html": "", "note": "已重置基线快照"}
        out_html = os.path.join(paths.temp_dir(), "diff_report.html")
        rep = diff_tool.make_report(self._snapshot_dir, wd, out_html)
        self._last_diff = rep
        return {"ok": True, **{k: (v[:500] if isinstance(v, list) else v) for k, v in rep.items()}}

    # ------------------------------------------------------------------ browser helpers
    def launch_browser(self):
        engine = self._ensure_web_engine()
        ok, msg = engine.launch()
        info = engine.diagnose() if ok else {"connected": False, "logged_in": False, "detail": msg}
        return {"ok": ok, "message": msg, "info": info}

    def diagnose(self):
        if self.engine_mode() == "api":
            api = self.config.get("api") or {}
            return {"engine": "api", "connected": bool(api.get("key")), "logged_in": bool(api.get("key")),
                    "detail": "API 模式：%s / %s" % (api.get("model", ""), api.get("url", "")) if api.get("key") else "API 未配置"}
        return self.engine().diagnose()

    def new_chat(self):
        if self.busy:
            return {"ok": False, "error": "当前有任务正在执行"}
        if self.engine_mode() == "api":
            self.api.reset()
            self.session = None
            self._started = False
            self.rounds = 0
            self.steps = 0
            self._emit_state()
            return {"ok": True, "message": "已开启新的 API 对话（上下文已清空）"}
        ok, msg = self.engine().new_chat()
        if ok:
            self.session = None
            self._started = False
            self.rounds = 0
            self.steps = 0
            self._emit_state()
        return {"ok": ok, "message": msg}

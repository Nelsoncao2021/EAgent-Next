"""UI bridge: exposes Python methods to the front-end (HTTP API) and pushes live events (SSE)."""
import os
import shutil
import sys
import threading
import time
import webbrowser

from . import dialogs, market, paths, prompts, sites, skills, winutil
from .agent import Agent
from .cdp import BrowserManager
from .config import Config
from .history import History
from .logger import log


class Api:
    def __init__(self, hub=None, on_quit=None):
        self._config = Config()
        self._history = History()
        self._bm = BrowserManager(self._config)
        self._agent = Agent(self._config, self.emit, self._history, self._bm)
        self._hub = hub
        self._on_quit = on_quit
        self._log_buf = []
        self._log_lock = threading.Lock()
        self._ready = False
        self._shutting_down = False
        log.subscribe(self._on_log)
        self._start_log_pump()

    # ------------------------------------------------------------------ events
    def _on_log(self, entry):
        with self._log_lock:
            self._log_buf.append(entry)

    def _start_log_pump(self):
        def pump():
            while True:
                time.sleep(0.18)
                with self._log_lock:
                    if not self._log_buf:
                        continue
                    items = self._log_buf[:60]
                    del self._log_buf[:60]
                self.emit("log", items)
        threading.Thread(target=pump, daemon=True).start()

    def emit(self, event, data):
        if not self._hub:
            return
        try:
            self._hub.publish(event, data)
        except Exception:
            pass

    def _set_ready(self):
        self._ready = True
        self.emit("state", self._agent.state())

    # ------------------------------------------------------------------ bootstrap
    def get_bootstrap(self):
        cfg = self._config.all()
        temp = paths.temp_dir()
        sys_prompt = prompts.build_system_prompt(self._config, cfg.get("workdir") or "", temp, paths.skills_dir())
        diag = self._agent.diagnose()
        all_sites = sites.get_sites(self._config)
        return {
            "ok": True,
            "version": paths.APP_VERSION,
            "config": cfg,
            "state": self._agent.state(),
            "diagnose": diag,
            "is_admin": winutil.is_admin(),
            "paths": {
                "data": paths.data_root(), "temp": temp, "logs": paths.log_dir(),
                "history": paths.history_dir(), "skills": paths.skills_dir(), "exports": paths.data_dir("exports"),
                "profile": paths.profile_dir(),
            },
            "sites": all_sites,
            "site_order": sites.SITE_ORDER,
            "platforms": {s["id"]: {"url": s["url"], "name": s["name"], "engine": s["engine"]} for s in all_sites},
            "prompt": {
                "effective": sys_prompt,
                "default": prompts.default_system_prompt(),
                "is_custom": bool((cfg.get("system_prompt") or "").strip()),
                "auto_append": cfg.get("auto_append_text") or "",
                "append_every": cfg.get("append_every") or 3,
            },
            "legacy_note": self._config.legacy_note,
            "github": paths.GITHUB_URL,
        }

    def report_js_error(self, message):
        log.error("前端错误: %s" % message)
        return {"ok": True}

    # ------------------------------------------------------------------ config
    def set_config(self, patch):
        if not isinstance(patch, dict):
            return {"ok": False, "error": "bad patch"}
        # engine/platform switches reset runtime context
        old_engine, old_platform = self._config.get("engine"), self._config.get("platform")
        self._config.update(patch)
        if self._config.get("engine") != old_engine or self._config.get("platform") != old_platform:
            self._agent.cancel_event.set()
            try:
                self._agent.engine().stop()
            except Exception:
                pass
            self._agent.session = None
            self._agent._started = False
            self._agent.rounds = 0
            self._agent.steps = 0
            self._agent.api.reset()
        self.emit("config_changed", {"config": self._config.all()})
        self.emit("state", self._agent.state())
        return {"ok": True, "config": self._config.all(), "state": self._agent.state()}

    def choose_workdir(self):
        try:
            path = dialogs.pick_folder(self._config.get("workdir") or "")
        except Exception as exc:
            return {"ok": False, "error": "打开目录选择框失败: %s" % exc}
        if not path:
            return {"ok": False, "cancelled": True}
        return self.set_workdir(path)

    def set_workdir(self, path):
        path = (path or "").strip().strip('"')
        if not path or not os.path.isdir(path):
            return {"ok": False, "error": "目录不存在: %s" % path}
        self._config.update({"workdir": os.path.abspath(path)})
        if self._agent.busy:
            self._agent.stop()
        self._agent.session = None
        self._agent._started = False
        self._agent.rounds = 0
        self._agent.steps = 0
        ok, msg = self._agent.prepare_workdir()
        self.emit("config_changed", {"config": self._config.all()})
        self.emit("state", self._agent.state())
        self.emit("diff", {"added": [], "removed": [], "changed": [], "total": 0, "html": "", "note": "已切换工作目录并重建基线快照"})
        log.ok("工作目录已设置为 %s" % self._config.get("workdir"))
        return {"ok": ok, "workdir": self._config.get("workdir"), "error": None if ok else msg}

    def choose_files(self):
        try:
            res = dialogs.pick_files(self._config.get("workdir") or "")
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        if not res:
            return {"ok": False, "cancelled": True}
        return {"ok": True, "files": list(res)}

    # ------------------------------------------------------------------ session / chat
    def start_session(self, mode="new"):
        res = self._agent.start_session(mode)
        if not res.get("ok"):
            self.emit("toast", {"kind": "error", "text": res.get("error", "启动失败")})
        return res

    def send_message(self, text, files=None):
        res = self._agent.send_user(text, files or [])
        if not res.get("ok"):
            self.emit("toast", {"kind": "error", "text": res.get("error", "发送失败")})
        return res

    def stop(self):
        return self._agent.stop()

    def skip_delay(self):
        return self._agent.skip_delay()

    def resolve_approval(self, allow, always=False):
        return {"ok": self._agent.resolve_approval(bool(allow), bool(always))}

    def new_chat(self):
        res = self._agent.new_chat()
        self.emit("toast", {"kind": "info" if res.get("ok") else "error", "text": res.get("message", res.get("error", ""))})
        self.emit("state", self._agent.state())
        return res

    # ------------------------------------------------------------------ browser
    def launch_browser(self):
        res = self._agent.launch_browser()
        self.emit("diagnose", res.get("info") or {})
        self.emit("toast", {"kind": "ok" if res.get("ok") else "error", "text": res.get("message", "")})
        return res

    def close_browser(self):
        ok = self._bm.close()
        info = self._agent.diagnose()
        self.emit("diagnose", info)
        self.emit("toast", {"kind": "ok" if ok else "warn", "text": "调试浏览器已关闭" if ok else "浏览器未在运行"})
        return {"ok": ok}

    def focus_browser(self):
        ok, msg = self._bm.focus_browser(self._config.get("platform"))
        return {"ok": ok, "message": msg}

    def dock_browser(self):
        ok, msg = self._bm.dock_side_by_side(winutil.ui_hwnd(), self._config.get("platform"))
        self.emit("toast", {"kind": "ok" if ok else "warn", "text": msg})
        return {"ok": ok, "message": msg}

    def diagnose(self):
        info = self._agent.diagnose()
        self.emit("diagnose", info)
        return info

    # ------------------------------------------------------------------ sites management
    def get_sites(self):
        return {"ok": True, "sites": sites.get_sites(self._config),
                "overrides": self._config.get("site_overrides") or {},
                "custom": self._config.get("custom_sites") or []}

    def _sites_changed(self):
        self._agent._web_platform = None  # force web engine rebuild on next use
        self.emit("sites_changed", {"sites": sites.get_sites(self._config)})

    def save_site(self, site_id, patch):
        """Update a built-in site's overrides or edit a custom site."""
        if not site_id or not isinstance(patch, dict):
            return {"ok": False, "error": "参数无效"}
        all_cfg = self._config.all()
        overrides = dict(all_cfg.get("site_overrides") or {})
        custom = list(all_cfg.get("custom_sites") or [])
        idx_custom = {c.get("id"): i for i, c in enumerate(custom) if isinstance(c, dict)}
        if site_id in sites.BUILTIN_SITES:
            cur = dict(overrides.get(site_id) or {})
            allowed = set(sites.ALLOWED_OVERRIDE_KEYS) | {"selectors"}
            for k, v in patch.items():
                if k not in allowed:
                    continue
                cur[k] = sites.normalize_selectors_payload(v) if k == "selectors" else v
            if cur:
                overrides[site_id] = cur
            else:
                overrides.pop(site_id, None)
            self._config.update({"site_overrides": overrides})
        elif site_id in idx_custom:
            i = idx_custom[site_id]
            entry = dict(custom[i] or {})
            for k, v in patch.items():
                if k in ("id", "engine", "builtin", "custom", "overridden"):
                    continue
                entry[k] = sites.normalize_selectors_payload(v) if k == "selectors" else v
            custom[i] = entry
            self._config.update({"custom_sites": custom})
        else:
            return {"ok": False, "error": "站点不存在: %s" % site_id}
        self._sites_changed()
        log.ok("已保存 %s 站点配置" % site_id)
        return {"ok": True, "sites": sites.get_sites(self._config)}

    def reset_site(self, site_id):
        """Restore built-in default selectors / settings (or remove a custom site)."""
        all_cfg = self._config.all()
        overrides = dict(all_cfg.get("site_overrides") or {})
        if site_id in overrides:
            overrides.pop(site_id, None)
            self._config.update({"site_overrides": overrides})
            self._sites_changed()
            log.ok("已恢复 %s 默认配置" % site_id)
        return {"ok": True, "sites": sites.get_sites(self._config)}

    def add_custom_site(self, site):
        """Register a new user-defined web chat platform."""
        if not isinstance(site, dict):
            return {"ok": False, "error": "参数无效"}
        name = str(site.get("name") or "").strip()
        url = str(site.get("url") or "").strip()
        if not name or not url.startswith(("http://", "https://")):
            return {"ok": False, "error": "请填写平台名称和以 http(s):// 开头的网址"}
        all_cfg = self._config.all()
        used = set(sites.site_ids(all_cfg))
        sid = str(site.get("id") or name).strip()
        base = sid
        n = 2
        while sid in used:
            sid = "%s_%d" % (base, n)
            n += 1
        entry = dict(site)
        entry["id"] = sid
        entry["name"] = name
        entry["url"] = url
        entry["new_chat_url"] = str(site.get("new_chat_url") or url).strip()
        entry["engine"] = "native"
        entry["selectors"] = sites.normalize_selectors_payload(site.get("selectors"))
        custom = list(all_cfg.get("custom_sites") or [])
        custom.append(entry)
        self._config.update({"custom_sites": custom})
        self._sites_changed()
        log.ok("已添加自定义平台: %s" % name)
        return {"ok": True, "id": sid, "sites": sites.get_sites(self._config)}

    def delete_custom_site(self, site_id):
        all_cfg = self._config.all()
        custom = [c for c in (all_cfg.get("custom_sites") or [])
                  if not (isinstance(c, dict) and c.get("id") == site_id)]
        if len(custom) == len(all_cfg.get("custom_sites") or []):
            return {"ok": False, "error": "自定义平台不存在"}
        patch = {"custom_sites": custom}
        if all_cfg.get("platform") == site_id:
            patch["platform"] = "DeepSeek"
        self._config.update(patch)
        self._sites_changed()
        log.ok("已删除自定义平台: %s" % site_id)
        return {"ok": True, "sites": sites.get_sites(self._config), "platform": self._config.get("platform")}

    def probe_site(self, site_id):
        """Launch/focus the platform page and report whether its input is detected."""
        s = sites.get_site(self._config, site_id)
        tmp_cfg = dict(self._config.all())
        tmp_cfg["platform"] = s["id"]
        tmp_bm = BrowserManager(tmp_cfg)
        from .web_engine import create_web_engine
        eng = create_web_engine(tmp_cfg, tmp_bm)
        ok, msg = eng.launch()
        info = eng.diagnose() or {}
        info["launch_ok"] = bool(ok)
        info["launch_msg"] = msg
        return {"ok": True, "site": s, "info": info}

    # ------------------------------------------------------------------ prompt
    def get_prompt(self):
        cfg = self._config.all()
        temp = paths.temp_dir()
        return {
            "effective": prompts.build_system_prompt(self._config, cfg.get("workdir") or "", temp, paths.skills_dir()),
            "default": prompts.default_system_prompt(),
            "is_custom": bool((cfg.get("system_prompt") or "").strip()),
            "auto_append": cfg.get("auto_append_text") or "",
            "append_every": cfg.get("append_every") or 3,
        }

    def save_prompt(self, system_text, auto_append, append_every):
        default = prompts.default_system_prompt().strip()
        system_text = system_text or ""
        store = "" if system_text.strip() == default else system_text
        try:
            every = max(1, min(20, int(append_every or 3)))
        except Exception:
            every = 3
        self._config.update({"system_prompt": store, "auto_append_text": auto_append or "", "append_every": every})
        self.emit("config_changed", {"config": self._config.all()})
        log.ok("提示词设置已保存")
        return {"ok": True, "is_custom": bool(store.strip())}

    def reset_prompt(self):
        self._config.update({"system_prompt": ""})
        self.emit("config_changed", {"config": self._config.all()})
        return {"ok": True, **self.get_prompt()}

    # ------------------------------------------------------------------ API
    def save_api(self, api_cfg):
        cur = self._config.get("api") or {}
        cur.update(api_cfg or {})
        self._config.update({"api": cur})
        self.emit("config_changed", {"config": self._config.all()})
        self.emit("state", self._agent.state())
        return {"ok": True, "api": self._config.get("api")}

    def test_api(self, api_cfg=None):
        if api_cfg:
            self.save_api(api_cfg)
        res = self._agent.api.test_connection()
        return res

    # ------------------------------------------------------------------ history
    def list_history(self):
        return self._history.list()

    def get_session(self, sid):
        s = self._history.get(sid)
        return {"ok": bool(s), "session": s}

    def delete_session(self, sid):
        ok = self._history.delete(sid)
        return {"ok": ok}

    def rename_session(self, sid, title):
        return {"ok": self._history.rename(sid, title)}

    def export_session(self, sid):
        fp = self._history.export_markdown(sid)
        if not fp:
            return {"ok": False, "error": "会话不存在"}
        return {"ok": True, "path": fp}

    def load_session(self, sid):
        """Continue a saved session transcript in the chat view (read-only context note)."""
        s = self._history.get(sid)
        if not s:
            return {"ok": False, "error": "会话不存在"}
        return {"ok": True, "session": s}

    # ------------------------------------------------------------------ skills
    def list_skills(self):
        return {"ok": True, "skills": skills.list_skills(), "dir": paths.skills_dir()}

    def open_skill(self, skill_id):
        d = os.path.join(paths.skills_dir(), skill_id)
        if os.path.isdir(d):
            os.startfile(d)  # noqa: S606
            return {"ok": True}
        return {"ok": False, "error": "技能目录不存在"}

    def reload_skills(self):
        skills.ensure_skills(force=True)
        return {"ok": True, "skills": skills.list_skills()}

    # ------------------------------------------------------------------ DSH market
    def market_status(self):
        return market.status()

    def market_categories(self):
        return market.categories()

    def market_search(self, q="", category="", sort="downloads", page=1, page_size=24, force=False):
        return market.search(q, category, sort, page, page_size, force)

    def market_detail(self, plugin_id):
        return market.detail(plugin_id)

    def market_refresh(self):
        return market.search(force=True, page_size=1)

    def market_installed(self):
        return market.installed()

    def market_dsh_status(self, force=False):
        return {"ok": True, "dsh": market.detect_dsh(self._config.all(), force=bool(force)),
                "installed": market.dsh_installed(config=self._config.all())}

    def market_install_dsh(self, plugin_id, profile=None):
        res = market.install_dsh(plugin_id, profile or None, self._config.all())
        self.emit("toast", {"kind": "ok" if res.get("ok") else "error",
                           "text": (res.get("message") or res.get("error") or "")[:160]})
        return res

    def market_uninstall_dsh(self, plugin_id, profile=None):
        res = market.uninstall_dsh(plugin_id, profile or None, self._config.all())
        self.emit("toast", {"kind": "ok" if res.get("ok") else "error",
                           "text": (res.get("message") or res.get("error") or "")[:160]})
        return res

    def market_install(self, plugin_id, url=None):
        res = market.install_skill(plugin_id, url)
        self.emit("skills", {"skills": skills.list_skills()})
        self.emit("toast", {"kind": "ok" if res.get("ok") else "error",
                           "text": (res.get("message") or res.get("error") or "")[:160]})
        return res

    def market_uninstall(self, plugin_id):
        res = market.uninstall_skill(plugin_id)
        self.emit("skills", {"skills": skills.list_skills()})
        self.emit("toast", {"kind": "ok" if res.get("ok") else "error",
                           "text": "已卸载插件技能" if res.get("ok") else (res.get("error") or "卸载失败")})
        return res

    def market_install_command(self, plugin_id):
        return market.install_command(plugin_id)

    def market_ai_prompt(self, plugin_id):
        return market.ai_install_prompt(plugin_id)

    # ------------------------------------------------------------------ diff
    def refresh_diff(self, reset=False):
        return self._agent.refresh_diff(bool(reset))

    def open_diff_report(self):
        html = os.path.join(paths.temp_dir(), "diff_report.html")
        if not os.path.exists(html):
            rep = self._agent.refresh_diff(False)
            if not rep.get("ok"):
                return rep
        os.startfile(html)  # noqa: S606
        return {"ok": True, "path": html}

    # ------------------------------------------------------------------ logs / misc
    def get_logs(self):
        return {"ok": True, "logs": log.history()}

    def clear_logs(self):
        log.clear()
        return {"ok": True}

    def open_path(self, path):
        try:
            if path and os.path.exists(path):
                os.startfile(path)  # noqa: S606
                return {"ok": True}
            return {"ok": False, "error": "路径不存在"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_url(self, url):
        try:
            webbrowser.open(url)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def restart_as_admin(self):
        if winutil.is_admin():
            return {"ok": False, "error": "当前已是管理员权限"}
        if not getattr(sys, "frozen", False):
            return {"ok": False, "error": "仅打包后的 exe 支持以管理员身份重启"}
        ok = winutil.run_as_admin()
        if ok:
            self._shutdown_soon()
        return {"ok": ok}

    def _shutdown_soon(self):
        def later():
            time.sleep(0.5)
            if self._on_quit:
                try:
                    self._on_quit()
                    return
                except Exception:
                    pass
            os._exit(0)
        threading.Thread(target=later, daemon=True).start()

    def shutdown(self):
        """Called by the server when the UI window is gone: save state, close debug browser, kill PS."""
        if self._shutting_down:
            return
        self._shutting_down = True
        log.info("界面已关闭，正在退出…")
        try:
            self._agent.cancel_event.set()
            self._agent.engine().stop()
        except Exception:
            pass
        try:
            if self._config.get("auto_kill_ps"):
                self._agent.tool.kill_powershell()
        except Exception:
            pass
        try:
            self._bm.close()
        except Exception:
            pass
        try:
            self._config.save()
        except Exception:
            pass
        try:
            log.info("程序退出")
            if self._hub:
                self._hub.publish("shutdown", {})
        except Exception:
            pass

    def reset_all(self):
        """Delete app data (history, logs, skills, temp, config); the app quits afterwards."""
        try:
            self._agent.stop()
            self._bm.close()
        except Exception:
            pass
        time.sleep(0.8)
        root = paths.data_root()
        try:
            shutil.rmtree(root, ignore_errors=True)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        log.warn("已重置全部数据目录: %s" % root)
        return {"ok": True}

    def quit_app(self):
        self._shutdown_soon()
        return {"ok": True}

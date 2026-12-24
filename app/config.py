"""Persistent configuration for EAgent Next (JSON, with one-time import from legacy EAgent)."""
import configparser
import copy
import json
import os
import threading
import time

from . import paths, sites

DEFAULT_CONFIG = {
    "engine": "web",                # web | api
    "platform": "DeepSeek",         # any id from sites.site_ids()
    "workdir": "",
    "theme": "dark",                # dark | light
    "delay_enabled": True,
    "delay_min": 10,
    "delay_max": 20,
    "auto_exec": False,
    "auto_kill_ps": True,
    "show_console": False,
    "append_every": 3,
    "auto_diff": True,
    "auto_append_text": "记得按角色扮演设定执行,注意[识别头/识别尾]语法",
    "system_prompt": "",            # empty -> bundled default prompt
    "browser_path": "",
    "cdp_port": 7891,
    "reply_timeout": 400,
    "tool_timeout": 0,              # seconds, 0 = unlimited (stop button always works)
    "enter_to_send": False,         # False -> Ctrl+Enter sends, True -> Enter sends
    "draft": "",
    "window": {"w": 1280, "h": 840},
    "api": {
        "preset": "deepseek",       # deepseek | openai | anthropic
        "format": "OpenAI",         # OpenAI | Anthropic
        "key": "",
        "url": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "reasoning": "high",
    },
    "site_overrides": {},           # per-site selector / URL overrides
    "custom_sites": [],             # user-defined web chat platforms
    "dsh_exe": "",                  # optional explicit path to dsh CLI
    "dsh_home": "",                 # optional explicit DSH_HOME directory
    "dsh_profile": "",              # target DSH profile (empty -> auto detect)
    "legacy_imported": False,
}

PLATFORM_INDEX = {0: "DeepSeek", 1: "智谱清言", 2: "元宝", 3: "API"}


def _deep_merge(base, override):
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self):
        self._lock = threading.RLock()
        self.path = paths.config_path()
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.legacy_note = ""
        self.load()

    # ------------------------------------------------------------------ load/save
    def load(self):
        with self._lock:
            loaded = None
            if os.path.exists(self.path):
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                except Exception:
                    loaded = None
            self.data = _deep_merge(DEFAULT_CONFIG, loaded or {})
            if not loaded and not self.data.get("legacy_imported"):
                self._import_legacy()
            self._sanitize()

    def _sanitize(self):
        d = self.data
        if d.get("engine") not in ("web", "api"):
            d["engine"] = "web"
        if d.get("platform") not in sites.site_ids(d):
            d["platform"] = "DeepSeek"
        if not isinstance(d.get("site_overrides"), dict):
            d["site_overrides"] = {}
        if not isinstance(d.get("custom_sites"), list):
            d["custom_sites"] = []
        try:
            d["cdp_port"] = int(d.get("cdp_port") or 7891)
        except Exception:
            d["cdp_port"] = 7891
        try:
            d["append_every"] = max(1, min(20, int(d.get("append_every") or 3)))
        except Exception:
            d["append_every"] = 3
        try:
            d["reply_timeout"] = max(30, min(1800, int(d.get("reply_timeout") or 400)))
        except Exception:
            d["reply_timeout"] = 400
        try:
            d["delay_min"] = max(0, int(d.get("delay_min") or 0))
            d["delay_max"] = max(d["delay_min"], int(d.get("delay_max") or 0))
        except Exception:
            d["delay_min"], d["delay_max"] = 10, 20
        wd = (d.get("workdir") or "").strip()
        if wd and not os.path.isdir(wd):
            wd = ""
        d["workdir"] = wd

    def _import_legacy(self):
        ini = os.path.join(paths.legacy_root(), "config.ini")
        if not os.path.exists(ini):
            return
        try:
            raw = open(ini, "rb").read()
            text = None
            for enc in ("gbk", "utf-8-sig", "utf-8"):
                try:
                    text = raw.decode(enc)
                    break
                except Exception:
                    continue
            if text is None:
                text = raw.decode("gbk", errors="ignore")
            cp = configparser.ConfigParser()
            cp.read_string(text)
            main = cp["主配置"] if cp.has_section("主配置") else {}
            api = cp["API"] if cp.has_section("API") else {}

            def bget(sec, key, default=False):
                v = str(sec.get(key, "")).strip().lower()
                if not v:
                    return default
                return v in ("真", "true", "1", "yes")

            wd = str(main.get("工作目录", "")).strip()
            if wd and os.path.isdir(wd):
                self.data["workdir"] = wd
            self.data["delay_min"] = int(str(main.get("额外延迟(秒)_最低", main.get("最低", "10"))).strip() or 10)
            self.data["delay_max"] = int(str(main.get("额外延迟(秒)_最高", main.get("最高", "20"))).strip() or 20)
            self.data["auto_exec"] = bget(main, "允许自动执行", False)
            self.data["auto_kill_ps"] = bget(main, "自动杀ps", True)
            self.data["auto_diff"] = bget(main, "自动比对", False)
            self.data["theme"] = "dark" if bget(main, "夜间模式", False) else "light"
            idx = int(str(main.get("模型选择", "0")).strip() or 0)
            plat = PLATFORM_INDEX.get(idx, "DeepSeek")
            if plat == "API":
                self.data["engine"] = "api"
            else:
                self.data["engine"] = "web"
                self.data["platform"] = plat
            if api:
                key = str(api.get("API_key", "")).strip()
                if key and key != "sk-***":
                    self.data["api"]["key"] = key
                url = str(api.get("API_url", "")).strip()
                if url:
                    self.data["api"]["url"] = url
                model = str(api.get("API_模型名", "")).strip()
                if model:
                    self.data["api"]["model"] = model
                reasoning = str(api.get("API_推理强度", "")).strip().lower()
                if reasoning in ("disabled", "high", "max"):
                    self.data["api"]["reasoning"] = reasoning
                fmt = str(api.get("API_兼容格式", "")).strip()
                if fmt in ("OpenAI", "Anthropic"):
                    self.data["api"]["format"] = fmt
                    self.data["api"]["preset"] = "anthropic" if fmt == "Anthropic" else "deepseek"
            self.data["legacy_imported"] = True
            self.legacy_note = "已从旧版 EAgent 配置导入设置"
            self.save()
        except Exception as exc:  # noqa: BLE001
            self.legacy_note = "旧版配置导入失败: %s" % exc

    def save(self):
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
                return True
            except Exception:
                return False

    # ------------------------------------------------------------------ accessors
    def get(self, key, default=None):
        with self._lock:
            return copy.deepcopy(self.data.get(key, default))

    def set(self, key, value):
        with self._lock:
            self.data[key] = value

    def update(self, patch: dict):
        with self._lock:
            for k, v in (patch or {}).items():
                if k in ("api",) and isinstance(v, dict):
                    self.data["api"].update(v)
                elif k in self.data:
                    self.data[k] = v
            self._sanitize()
            self.save()

    def all(self):
        with self._lock:
            return copy.deepcopy(self.data)

    def reset(self):
        with self._lock:
            keep_workdir = self.data.get("workdir", "")
            self.data = copy.deepcopy(DEFAULT_CONFIG)
            self.data["legacy_imported"] = True
            self.data["workdir"] = keep_workdir
            self.save()

    def api_ready(self) -> bool:
        api = self.data.get("api", {})
        return bool(api.get("key") and api.get("url") and api.get("model"))

    def now_iso(self):
        return time.strftime("%Y-%m-%d %H:%M:%S")

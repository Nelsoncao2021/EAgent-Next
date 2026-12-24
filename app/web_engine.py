"""Web engine: drive free web chat pages through the browser's CDP debugging port.

A single generic ``NativeWebEngine`` drives every ``engine="native"`` site from
``sites.py`` using its selector map, send mode and stability settings (DeepSeek,
ChatGPT, Claude, Gemini, 豆包, Kimi and user-defined custom sites).  Sites marked
``engine="script"`` (智谱清言 / 元宝) still use the original bundled PowerShell CDP
scripts for compatibility.
"""
import base64
import json
import os
import random
import re
import subprocess
import threading
import time

from . import paths, sites, winutil
from .cdp import CDPClient, CDPError, BrowserManager
from .logger import log

# --------------------------------------------------------------------------- generic selector JS

def _make_js(site):
    """Build the JS snippets for a site from its selector map."""
    sel = json.dumps(site.get("selectors") or {}, ensure_ascii=False)
    prelude = """
var SEL = __SEL__;
function visible(el){
    if(!el) return false;
    try {
        var s=getComputedStyle(el);
        if(s.display==='none' || s.visibility==='hidden' || parseFloat(s.opacity||'1')===0) return false;
        var r=el.getBoundingClientRect();
        return r.width>0 && r.height>0;
    } catch(e){ return true; }
}
function pick(key, onlyVisible){
    var list = SEL[key]||[];
    if(typeof list==='string') list=[list];
    var out=[], seen=[];
    for(var i=0;i<list.length;i++){
        try {
            var els=document.querySelectorAll(list[i]);
            for(var j=0;j<els.length;j++){
                if(onlyVisible && !visible(els[j])) continue;
                if(seen.indexOf(els[j])<0){ seen.push(els[j]); out.push(els[j]); }
            }
        } catch(e){}
    }
    return out;
}
function cleanText(el){
    if(!el) return '';
    var c=el.cloneNode(true), ex=SEL.exclude||[];
    try { if(c.matches){ for(var q=0;q<ex.length;q++){ if(c.matches(ex[q])) return ''; } } } catch(e){}
    for(var k=0;k<ex.length;k++){
        try {
            var bad=c.querySelectorAll(ex[k]);
            for(var b=bad.length-1;b>=0;b--){ if(bad[b]&&bad[b].parentNode) bad[b].parentNode.removeChild(bad[b]); }
        } catch(e){}
    }
    return (c.innerText || c.textContent || '').replace(/\\u00a0/g,' ').replace(/\\r\\n/g,'\\n').trim();
}
function inputEl(){ return pick('input', true)[0] || null; }
function inputVal(el){
    if(!el) return '';
    return (el.value !== undefined) ? (el.value||'') : (el.innerText||el.textContent||'');
}
function norm(s){ return String(s||'').replace(/[\\u200b\\u200c\\u200d\\ufeff]/g,'').replace(/\\r\\n/g,'\\n').replace(/\\s+/g,' ').trim(); }
""".replace("__SEL__", sel)

    last_assistant = prelude + """
(function(){
    var a=pick('assistant');
    if(a.length===0) return JSON.stringify({count:0,text:''});
    return JSON.stringify({count:a.length, text:cleanText(a[a.length-1])});
})()
"""
    counts = prelude + """
(function(){
    var ta=inputEl();
    return JSON.stringify({
        assistants: pick('assistant').length,
        users: pick('user').length,
        hasInput: !!ta,
        valueLen: ta ? inputVal(ta).length : -1,
        title: document.title,
        url: location.href,
        bodyText: (document.body ? (document.body.innerText||'') : '').slice(0, 400)
    });
})()
"""
    focus_input = prelude + """
(function(){
    var ta=inputEl();
    if(!ta) return JSON.stringify({ok:false, err:'no input'});
    ta.focus();
    try { if(ta.select) ta.select(); } catch(e){}
    if(ta.isContentEditable){
        try {
            var r=document.createRange(); r.selectNodeContents(ta);
            var s=window.getSelection(); s.removeAllRanges(); s.addRange(r);
        } catch(e){}
    }
    var v=inputVal(ta);
    return JSON.stringify({ok:true, len:v.length, norm:norm(v), editable:!!ta.isContentEditable});
})()
"""
    btn_state = prelude + """
(function(){
    var stops=pick('stopBtn', true), btns=pick('sendBtn', true), all=stops.concat(btns);
    for(var i=0;i<all.length;i++){
        var el=all[i];
        var t=((el.getAttribute('aria-label')||'')+' '+(el.getAttribute('title')||'')).toLowerCase();
        var svg=el.querySelector('svg'), p=svg&&svg.querySelector('path');
        var d=p?(p.getAttribute('d')||''):'';
        if(t.indexOf('stop')>=0 || t.indexOf('停止')>=0 || d.indexOf('M2 4.88C2 3.68009')===0)
            return JSON.stringify({ok:true, isStop:true, via:'signal'});
    }
    if(stops.length && !btns.length) return JSON.stringify({ok:true, isStop:true, via:'stopOnly'});
    return JSON.stringify({ok:true, isStop:false});
})()
"""
    click_stop = prelude + """
(function(){
    var stops=pick('stopBtn', true), btns=pick('sendBtn', true), all=stops.concat(btns);
    for(var i=0;i<all.length;i++){
        var el=all[i];
        var t=((el.getAttribute('aria-label')||'')+' '+(el.getAttribute('title')||'')).toLowerCase();
        var svg=el.querySelector('svg'), p=svg&&svg.querySelector('path');
        var d=p?(p.getAttribute('d')||''):'';
        if(t.indexOf('stop')>=0 || t.indexOf('停止')>=0 || d.indexOf('M2 4.88C2 3.68009')===0){
            el.click(); return 'CLICKED';
        }
    }
    for(var j=0;j<stops.length;j++){
        if(btns.indexOf(stops[j])<0){ stops[j].click(); return 'CLICKED'; }
    }
    return 'NO_STOP';
})()
"""
    click_send = prelude + """
(function(){
    var btns=pick('sendBtn', true), w=window.innerWidth, h=window.innerHeight, best=null;
    for(var i=0;i<btns.length;i++){
        var el=btns[i];
        var t=((el.getAttribute('aria-label')||'')+' '+(el.getAttribute('title')||'')).toLowerCase();
        if(t.indexOf('stop')>=0 || t.indexOf('停止')>=0) continue;
        var r=el.getBoundingClientRect();
        if(r.x < w*0.4 || r.y < h*0.5) continue;
        best=el;
    }
    if(!best && btns.length) best=btns[btns.length-1];
    if(!best) return 'NO_BTN';
    if(best.disabled) return 'DISABLED';
    best.click(); return 'CLICKED';
})()
"""
    return {
        "last_assistant": last_assistant,
        "counts": counts,
        "focus_input": focus_input,
        "btn_state": btn_state,
        "click_stop": click_stop,
        "click_send": click_send,
    }


def _norm_text(s):
    s = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", s or "")
    return re.sub(r"\s+", " ", s.replace("\r\n", "\n")).strip()


class BaseWebEngine:
    name = "web"

    def launch(self):
        raise NotImplementedError

    def new_chat(self):
        raise NotImplementedError

    def diagnose(self):
        raise NotImplementedError

    def send_and_wait(self, text, files=None, on_delta=None, cancel_event=None):
        raise NotImplementedError

    def stop(self):
        pass


class NativeWebEngine(BaseWebEngine):
    """Generic native CDP driver for any web chat site with streaming support."""

    def __init__(self, config, bm: BrowserManager, platform=None):
        self.config = config
        self.bm = bm
        self.platform = platform or config.get("platform") or "DeepSeek"
        self.client = None
        self._lock = threading.RLock()
        self._stop_flag = threading.Event()

    def site(self):
        return sites.get_site(self.config, self.platform)

    def js(self):
        return _make_js(self.site())

    # ------------------------------------------------------------ connection
    def _connect(self, fresh=False):
        with self._lock:
            if self.client is not None and not fresh:
                return self.client
            if self.client is not None:
                self.client.close()
                self.client = None
            page = self.bm.find_page(self.platform)
            if not page:
                raise CDPError("未找到 %s 页面，请先启动浏览器并登录" % self.platform)
            c = CDPClient(page["webSocketDebuggerUrl"], timeout=10)
            try:
                c.send("Page.enable", {}, timeout=4)
                c.send("Runtime.enable", {}, timeout=4)
                c.send("Page.bringToFront", {}, timeout=4)
                c.send("Emulation.setFocusEmulationEnabled", {"enabled": True}, timeout=4)
            except Exception:
                pass
            self.client = c
            return c

    def disconnect(self):
        with self._lock:
            if self.client is not None:
                try:
                    self.client.close()
                except Exception:
                    pass
                self.client = None

    def launch(self):
        ok, msg = self.bm.launch(self.platform)
        if ok:
            try:
                self._connect()
            except CDPError as exc:
                log.warn("CDP 连接暂不可用: %s" % exc)
        return ok, msg

    def new_chat(self):
        """Navigate the platform page back to its start page (fresh conversation)."""
        cfg = self.site()
        js = self.js()
        ok, msg = self.bm.launch(self.platform)
        if not ok:
            return False, msg
        try:
            c = self._connect(fresh=True)
            c.send("Page.navigate", {"url": cfg["new_chat_url"] or cfg["url"]}, timeout=8)
            deadline = time.time() + 20
            while time.time() < deadline:
                time.sleep(0.4)
                try:
                    info = c.eval_json(js["counts"], timeout=3) or {}
                    if info.get("hasInput") and info.get("assistants", 0) == 0:
                        time.sleep(0.5)
                        return True, "已切换到新对话"
                except CDPError:
                    pass
            return True, "已重新加载 %s 页面" % self.platform
        except CDPError as exc:
            self.disconnect()
            return False, "新对话失败: %s" % exc

    def diagnose(self):
        cfg = self.site()
        js = self.js()
        info = {"engine": "web", "platform": self.platform, "port": self.bm.port(),
                "browser_running": self.bm.is_running(), "site_engine": cfg.get("engine", "native")}
        ver = self.bm.version_info()
        if ver:
            info["browser"] = ver.get("Browser", "")
        if not info["browser_running"]:
            info.update({"connected": False, "logged_in": False, "detail": "调试浏览器未启动"})
            return info
        try:
            c = self._connect()
            d = c.eval_json(js["counts"], timeout=5) or {}
            info.update({
                "connected": True,
                "url": d.get("url", ""),
                "title": d.get("title", ""),
                "has_input": bool(d.get("hasInput")),
                "logged_in": bool(d.get("hasInput")),
                "assistants": d.get("assistants", 0),
                "users": d.get("users", 0),
                "detail": "页面就绪" if d.get("hasInput") else "未检测到输入框：可能未登录或页面仍在加载",
            })
        except CDPError as exc:
            info.update({"connected": False, "logged_in": False, "detail": str(exc)})
        return info

    # ------------------------------------------------------------ send flow
    def send_and_wait(self, text, files=None, on_delta=None, cancel_event=None):
        files = [f for f in (files or []) if f]
        cfg = self.site()
        js = self.js()
        timeout = int(self.config.get("reply_timeout") or 400)
        stable_ticks = int(cfg.get("stable_ticks") or 14)
        fail_fast_sec = int(cfg.get("fail_fast_sec") or 20)
        send_mode = cfg.get("send_mode") or "auto"
        self._stop_flag.clear()
        t0 = time.time()

        def cancelled():
            return self._stop_flag.is_set() or (cancel_event is not None and cancel_event.is_set())

        try:
            c = self._connect()
        except CDPError as exc:
            return {"ok": False, "error": str(exc), "code": 1}

        try:
            # 1. baseline of the current last answer
            base = c.eval_json(js["last_assistant"], timeout=5) or {}
            last0 = base.get("text", "") or ""
            log.info("[%s] 发送消息 %d 字%s" % (self.platform, len(text), ("，附件 %d 个" % len(files)) if files else ""))

            # 2. upload attachments
            if files:
                ok_up, msg_up = self._upload_files(c, files)
                if not ok_up:
                    return {"ok": False, "error": msg_up, "code": 1}
                log.info(msg_up)

            # 3. focus + insert text
            r = c.eval_json(js["focus_input"], timeout=6)
            if not r or not r.get("ok"):
                return {"ok": False, "error": "注入失败: 找不到输入框（可能未登录，或需要在设置中调整该平台选择器）", "code": 1}
            try:
                c.send("Input.insertText", {"text": text}, timeout=15)
            except CDPError as exc:
                return {"ok": False, "error": "注入失败: %s" % exc, "code": 1}
            r = c.eval_json(js["focus_input"], timeout=6) or {}
            expected = _norm_text(text)
            if not r.get("ok") or _norm_text(r.get("norm")) != expected:
                return {"ok": False, "error": "注入失败: 文本校验不一致（len=%s, 期望=%d 字）" % (r.get("len"), len(text)), "code": 1}
            log.ok("消息已注入输入框")

            # 4. human-like pause, then send via Enter or send button
            time.sleep(random.randint(300, 900) / 1000.0)
            c.eval_json(js["focus_input"], timeout=4)
            sent = False
            if send_mode == "auto":
                try:
                    s = c.eval_value(js["click_send"], timeout=5)
                    if s == "CLICKED":
                        sent = True
                        log.info("已点击发送按钮")
                except CDPError:
                    pass
            if not sent:
                try:
                    c.send("Input.dispatchKeyEvent", {
                        "type": "keyDown", "key": "Enter", "code": "Enter",
                        "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13,
                        "text": "\r", "unmodifiedText": "\r"}, timeout=6)
                    time.sleep(0.03)
                    c.send("Input.dispatchKeyEvent", {
                        "type": "keyUp", "key": "Enter", "code": "Enter",
                        "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}, timeout=6)
                    sent = True
                except CDPError as exc:
                    return {"ok": False, "error": "发送失败: %s" % exc, "code": 1}
            log.info("已发送，等待回复...")

            # 5. poll for the answer (with live streaming callback)
            deadline = time.time() + timeout
            fail_fast_deadline = time.time() + fail_fast_sec
            prev_text = last0
            stable = 0
            saw_new = False
            saw_stop = False
            null_ticks = 0
            probe = 0
            final_text = ""
            last_push = ""
            while time.time() < deadline:
                if cancelled():
                    try:
                        if c.eval_value(js["click_stop"], timeout=2) == "NO_STOP":
                            c.send("Input.dispatchKeyEvent", {
                                "type": "keyDown", "key": "Escape", "code": "Escape",
                                "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27}, timeout=2)
                    except Exception:
                        pass
                    return {"ok": False, "cancelled": True, "error": "已停止", "code": 5}
                time.sleep(0.1)
                try:
                    cur = c.eval_json(js["last_assistant"], timeout=5)
                except CDPError:
                    cur = None
                if cur is None:
                    null_ticks += 1
                    if null_ticks >= 10:
                        self.disconnect()
                        return {"ok": False, "error": "CDP 连续无响应，通道疑似断开，建议开启新对话", "code": 3}
                    continue
                null_ticks = 0
                cur_text = cur.get("text", "") or ""
                if not saw_new and not saw_stop:
                    probe += 1
                    if probe >= 10:
                        probe = 0
                        try:
                            b = c.eval_json(js["btn_state"], timeout=3) or {}
                            if b.get("ok") and b.get("isStop"):
                                saw_stop = True
                                log.info("检测到生成中状态")
                        except CDPError:
                            pass
                        if not saw_stop and time.time() > fail_fast_deadline:
                            return {"ok": False, "error": "%d 秒内未进入生成状态且没有新回复（可能未登录/被限流/选择器需调整）" % fail_fast_sec, "code": 4}
                if not saw_new:
                    if cur_text and cur_text != last0:
                        saw_new = True
                        prev_text = cur_text
                        log.info("发现新回复 (%d 字)" % len(cur_text))
                        if on_delta:
                            on_delta(cur_text)
                            last_push = cur_text
                    continue
                if cur_text == prev_text:
                    stable += 1
                    if stable >= stable_ticks:
                        final_text = cur_text
                        break
                else:
                    stable = 0
                    prev_text = cur_text
                    if on_delta and cur_text != last_push:
                        on_delta(cur_text)
                        last_push = cur_text
            if not final_text:
                return {"ok": False, "error": "等待回复超时（%d 秒）" % timeout, "code": 2}
            log.ok("收到回复 (%d 字，用时 %.1fs)" % (len(final_text), time.time() - t0))
            return {"ok": True, "text": final_text}
        except CDPError as exc:
            self.disconnect()
            return {"ok": False, "error": str(exc), "code": 1}

    def _upload_files(self, c, files):
        for f in files:
            if not os.path.exists(f):
                return False, "附件不存在: %s" % f
        try:
            c.send("DOM.enable", {}, timeout=5)
            res = c.evaluate("document.querySelector('input[type=\"file\"]')", timeout=6, by_value=False)
            obj_id = res.get("objectId")
            if not obj_id:
                return False, "上传失败: 页面中找不到文件输入框"
            c.send("DOM.setFileInputFiles", {"files": [os.path.abspath(f) for f in files], "objectId": obj_id}, timeout=20)
            time.sleep(2.6)
            return True, "已附加 %d 个文件" % len(files)
        except CDPError as exc:
            return False, "上传失败: %s" % exc

    def stop(self):
        self._stop_flag.set()


# Keep the original name as an alias for backwards compatibility
DeepSeekEngine = NativeWebEngine


class ScriptWebEngine(BaseWebEngine):
    """Fallback engine for script-driven sites (智谱清言 / 元宝)."""

    def __init__(self, config, bm: BrowserManager, platform):
        self.config = config
        self.bm = bm
        self.platform = platform
        self._proc = None
        self._stop_flag = threading.Event()

    def _scripts(self):
        site = sites.get_site(self.config, self.platform)
        sc = site.get("script")
        if sc and isinstance(sc, (list, tuple)) and len(sc) == 2:
            return tuple(sc)
        return self.SCRIPTS.get(self.platform, ("yuanbao_ps1.ps1", "yuanbao_ps2.ps1"))

    SCRIPTS = {
        "智谱清言": ("zhipu_ps1.ps1", "zhipu_ps2.ps1"),
        "元宝": ("yuanbao_ps1.ps1", "yuanbao_ps2.ps1"),
    }

    def _ps_exe(self):
        return "powershell.exe"

    def _write_scripts(self):
        p1, p2 = self._scripts()
        d = paths.temp_dir()
        dst1 = os.path.join(d, "1_启动调试浏览器.ps1")
        dst2 = os.path.join(d, "2_发送并等待回复.ps1")
        for src, dst in ((p1, dst1), (p2, dst2)):
            data = open(paths.resource_path(src), "rb").read()
            if data[:3] == b"\xef\xbb\xbf":
                data = data[3:]
            with open(dst, "wb") as f:
                f.write(data)
        return dst1, dst2

    def launch(self):
        if self.bm.is_running() and self.bm.find_page(self.platform):
            return True, "调试浏览器已在运行"
        ok, msg = self.bm.launch(self.platform)
        return ok, msg

    def new_chat(self):
        cfg = sites.get_site(self.config, self.platform)
        if not self.bm.is_running():
            return self.launch()
        page = self.bm.find_page(self.platform)
        if not page:
            return self.bm.launch(self.platform)
        try:
            c = CDPClient(page["webSocketDebuggerUrl"], timeout=8)
            c.send("Page.navigate", {"url": cfg["url"]}, timeout=8)
            c.close()
            time.sleep(1.5)
            return True, "已切换到新对话"
        except CDPError as exc:
            return False, "新对话失败: %s" % exc

    def diagnose(self):
        info = {"engine": "web", "platform": self.platform, "port": self.bm.port(),
                "browser_running": self.bm.is_running(), "site_engine": "script"}
        ver = self.bm.version_info()
        if ver:
            info["browser"] = ver.get("Browser", "")
        page = self.bm.find_page(self.platform) if info["browser_running"] else None
        if not page:
            info.update({"connected": False, "logged_in": False, "detail": "未找到平台页面，请启动浏览器并登录"})
            return info
        info.update({"connected": True, "url": page.get("url", ""), "title": page.get("title", ""), "logged_in": True,
                     "detail": "页面已连接（该平台使用兼容模式脚本，无实时流式输出）"})
        return info

    def send_and_wait(self, text, files=None, on_delta=None, cancel_event=None):
        files = [f for f in (files or []) if f]
        self._stop_flag.clear()
        timeout = int(self.config.get("reply_timeout") or 400)
        ps1, ps2 = self._write_scripts()
        if not self.bm.is_running() or not self.bm.find_page(self.platform):
            ok, msg = self.launch()
            if not ok:
                return {"ok": False, "error": msg, "code": 1}
        d = paths.temp_dir()
        msg_file = os.path.join(d, "msg.b64")
        reply_file = os.path.join(d, "reply.txt")
        with open(msg_file, "wb") as f:
            f.write(base64.b64encode(text.encode("utf-8")))
        try:
            if os.path.exists(reply_file):
                os.remove(reply_file)
        except Exception:
            pass

        def q(s):
            return "'" + s.replace("'", "''") + "'"

        files_arg = ""
        if files:
            files_arg = " -Files " + ",".join(q(f) for f in files)
        cmd = "& %s -MessageB64 %s%s -OutputFile %s -Timeout %d -Encoding gbk" % (q(ps2), q(msg_file), files_arg, q(reply_file), timeout)
        log.info("调用 %s 兼容脚本发送消息..." % self.platform)
        try:
            creation = 0x08000000  # CREATE_NO_WINDOW
            proc = subprocess.Popen([self._ps_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                                    cwd=d, creationflags=creation, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self._proc = proc
            deadline = time.time() + timeout + 40
            while proc.poll() is None:
                if self._stop_flag.is_set() or (cancel_event is not None and cancel_event.is_set()):
                    self._kill_proc(proc)
                    return {"ok": False, "cancelled": True, "error": "已停止", "code": 5}
                if time.time() > deadline:
                    self._kill_proc(proc)
                    return {"ok": False, "error": "等待回复超时", "code": 2}
                time.sleep(0.2)
            out = b""
            try:
                out = proc.stdout.read() or b""
            except Exception:
                pass
            self._proc = None
        except Exception as exc:
            return {"ok": False, "error": "调用平台脚本失败: %s" % exc, "code": 1}

        if os.path.exists(reply_file):
            raw = open(reply_file, "rb").read()
            text_out = ""
            for enc in ("gbk", "utf-8"):
                try:
                    text_out = raw.decode(enc)
                    break
                except Exception:
                    continue
            if text_out.strip():
                log.ok("收到回复 (%d 字)" % len(text_out))
                return {"ok": True, "text": text_out}
        detail = (out or b"").decode("utf-8", errors="replace")[-400:]
        log.error("平台脚本未返回回复: %s" % detail)
        return {"ok": False, "error": "平台脚本未返回回复: %s" % detail.strip()[:300], "code": 1}

    def _kill_proc(self, proc):
        try:
            import psutil
            p = psutil.Process(proc.pid)
            for ch in p.children(recursive=True):
                try:
                    ch.kill()
                except Exception:
                    pass
            p.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def stop(self):
        self._stop_flag.set()
        if self._proc is not None:
            self._kill_proc(self._proc)


def create_web_engine(config, bm):
    platform = config.get("platform") or "DeepSeek"
    site = sites.get_site(config, platform)
    if site.get("engine") == "script":
        return ScriptWebEngine(config, bm, platform)
    return NativeWebEngine(config, bm, platform)

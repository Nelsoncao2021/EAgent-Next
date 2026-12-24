"""Headless Chrome UI test: starts the real backend, opens the UI via CDP, screenshots each page."""
import base64, json, os, shutil, subprocess, sys, tempfile, time
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from app.cdp import CDPClient
import requests

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_ui_e2e")
PROFILE = os.path.join(tempfile.gettempdir(), "eagent_next_chrome_profile")
SHOTS = os.path.join(ROOT, "build", "shots")
os.makedirs(SHOTS, exist_ok=True)
shutil.rmtree(DATA, ignore_errors=True)
shutil.rmtree(PROFILE, ignore_errors=True)

env = dict(os.environ, EAGENT_NEXT_DATA=DATA, EAGENT_NO_UI_WINDOW="1")
srv = subprocess.Popen([os.path.join(ROOT, ".venv", "Scripts", "python.exe"), os.path.join(ROOT, "main.py")], env=env, cwd=ROOT,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
chrome = None
try:
    rt = os.path.join(DATA, "runtime.json")
    t0 = time.time()
    while not os.path.exists(rt) and time.time() - t0 < 20:
        time.sleep(0.2)
    info = json.load(open(rt, encoding="utf-8"))
    url = info["url"]
    print("server url:", url)
    chrome = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", "--user-data-dir=" + PROFILE,
                               "--window-size=1400,900", "--hide-scrollbars", "--no-sandbox", "--disable-gpu", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    page = None
    for _ in range(40):
        time.sleep(0.3)
        try:
            pages = requests.get("http://127.0.0.1:9333/json", timeout=2).json()
            page = next((p for p in pages if p.get("type") == "page"), None)
            if page:
                break
        except Exception:
            pass
    assert page, "no chrome page"
    cdp = CDPClient(page["webSocketDebuggerUrl"], timeout=15)
    cdp.send("Page.enable")
    cdp.send("Runtime.enable")
    cdp.send("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 900, "deviceScaleFactor": 1, "mobile": False})
    cdp.send("Page.navigate", {"url": url})
    time.sleep(3.0)

    def js(expr):
        return cdp.eval_value(expr, timeout=10)

    def shot(name):
        r = cdp.send("Page.captureScreenshot", {"format": "png"}, timeout=20)
        fp = os.path.join(SHOTS, name + ".png")
        open(fp, "wb").write(base64.b64decode(r["data"]))
        print("shot", fp)

    print("title:", js("document.title"))
    print("status:", js("document.querySelector('#statusTitle').textContent"), "|", js("document.querySelector('#statusSub').textContent"))
    print("onboarding visible:", js("!document.querySelector('#onboarding').classList.contains('hidden')"))
    print("version badge:", js("document.querySelector('#verBadge').textContent"))
    shot("01_chat_onboarding")

    # navigate pages
    for page_name in ["history", "skills", "market", "changes", "logs", "settings"]:
        js("document.querySelector('#nav [data-page=%s]').click()" % page_name)
        if page_name == "market":
            for _ in range(40):
                time.sleep(0.5)
                if js("document.querySelectorAll('#marketGrid .market-card').length") > 0:
                    break
            print("market cards:", js("document.querySelectorAll('#marketGrid .market-card').length"),
                  "| categories:", js("document.querySelectorAll('#marketCategory option').length"))
        else:
            time.sleep(0.9)
        shot("02_%s" % page_name)
    # settings scroll bottom
    js("document.querySelector('#page-settings .page-inner').scrollTop = 99999")
    time.sleep(0.4)
    shot("03_settings_bottom")

    # theme toggle light
    js("document.querySelector('#themeSeg [data-theme=light]').click()")
    time.sleep(0.8)
    js("document.querySelector('#page-settings .page-inner').scrollTop = 0")
    shot("04_settings_light")
    print("theme:", js("document.body.dataset.theme"))
    js("document.querySelector('#themeSeg [data-theme=dark]').click()")
    time.sleep(0.5)

    # back to chat, test composer interactions
    js("document.querySelector('#nav [data-page=chat]').click()")
    time.sleep(0.4)
    js("document.querySelector('#btnDraft').click()")
    time.sleep(0.3)
    js("document.querySelector('#draftText').value='常用提示词：先读取目录树再动手'; document.querySelector('#draftText').dispatchEvent(new Event('input'))")
    time.sleep(1.0)
    shot("05_chat_draft")
    js("document.querySelector('#draftInsert').click()")
    print("input value:", js("document.querySelector('#input').value"))

    # test a fake conversation render via internal event push
    js("""(function(){
      window.__push('session', {session:{id:'t1',title:'测试会话',messages:[]}});
      window.__push('message', {message:{id:'u1',role:'user',content:'帮我整理一下工作目录，并统计文件数量',ts:'2026-12-25 04:30:00',files:['C:\\\\work\\\\demo.txt']}});
      window.__push('message', {message:{id:'a1',role:'assistant',content:'',streaming:true,ts:'2026-12-25 04:30:01'}});
      window.__push('message', {message:{id:'t2',role:'tool',tool:{kind:'ps',label:'执行 PowerShell',code:'# 统计文件数量\\n(Get-ChildItem -Recurse -File).Count',status:'pending',result:''},ts:'2026-12-25 04:30:02'}});
    })()""")
    time.sleep(0.5)
    js("window.__push('delta', {id:'a1', text:'我先扫描一下工作目录的结构，然后统计文件数量。\\n\\n```powershell\\n(Get-ChildItem -Recurse -File).Count\\n```', thinking:''})")
    time.sleep(0.4)
    js("window.__push('approval', {id:'ap1', kind:'ps', label:'执行 PowerShell', code:'# 统计文件数量\\n(Get-ChildItem -Recurse -File).Count\\n# EAgent_ps_识别尾'})")
    time.sleep(0.6)
    shot("06_chat_approval")
    print("approval modal:", js("!!document.querySelector('#approvalModal')"))
    js("document.querySelector('#apAllow').click()")
    time.sleep(0.6)
    js("window.__push('message_update', {id:'t2', patch:{tool:{kind:'ps',label:'执行 PowerShell',code:'(Get-ChildItem -Recurse -File).Count',status:'done',result:'42',elapsed:1.3}}})")
    js("window.__push('message_update', {id:'a1', patch:{content:'工作目录里一共有 **42** 个文件。\\n\\n- 新增 2 个\\n- 修改 1 个\\n\\n| 类型 | 数量 |\\n|---|---|\\n| 文本 | 30 |\\n| 图片 | 12 |', streaming:false}})")
    js("window.__push('diff', {added:['docs/new.md','src/app.py'], removed:['old.txt'], changed:['README.md'], total:4})")
    time.sleep(0.6)
    js("document.querySelector('#chatScroll').scrollTop = 0")
    time.sleep(0.3)
    shot("07_chat_conversation")
    js("document.querySelector('#chatScroll').scrollTop = 99999")
    time.sleep(0.3)
    shot("08_chat_conversation_bottom")

    # config API check via page fetch
    res = js("""(async()=>{ const r = await fetch('/api/set_config',{method:'POST',headers:{'Content-Type':'application/json','X-Token':new URLSearchParams(location.search).get('t')},body:JSON.stringify({args:[{delay_enabled:false,append_every:4}]})}); const j=await r.json(); return JSON.stringify({ok:j.ok, delay:j.data.config.delay_enabled, every:j.data.config.append_every}); })()""")
    print("set_config via api (promise):", res)

    # logs page after activity
    js("document.querySelector('#nav [data-page=logs]').click()")
    time.sleep(0.6)
    shot("09_logs")

    # check js errors in backend log
    logdir = os.path.join(DATA, "logs")
    errs = []
    for fn in os.listdir(logdir):
        txt = open(os.path.join(logdir, fn), encoding="utf-8").read()
        errs += [l for l in txt.splitlines() if "前端错误" in l or "[error]" in l]
    print("backend errors:", errs[:10])
    cdp.close()
finally:
    for p in (chrome, srv):
        if p:
            try:
                import psutil
                pr = psutil.Process(p.pid)
                for c in pr.children(recursive=True):
                    try: c.kill()
                    except Exception: pass
                pr.kill()
            except Exception:
                pass
print("UI TEST DONE")

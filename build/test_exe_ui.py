"""Test the packaged EAgentNext.exe: start it, drive the UI via headless Chrome, verify APIs, quit cleanly."""
import base64, json, os, shutil, subprocess, sys, tempfile, time
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from app.cdp import CDPClient
import requests

EXE = os.path.join(ROOT, "dist", "EAgentNext.exe")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_exe_test")
PROFILE = os.path.join(tempfile.gettempdir(), "eagent_next_chrome_profile2")
SHOTS = os.path.join(ROOT, "build", "shots")
os.makedirs(SHOTS, exist_ok=True)
shutil.rmtree(DATA, ignore_errors=True)
shutil.rmtree(PROFILE, ignore_errors=True)

env = dict(os.environ, EAGENT_NEXT_DATA=DATA, EAGENT_NO_UI_WINDOW="1")
srv = subprocess.Popen([EXE], env=env, cwd=ROOT)
chrome = None
try:
    rt = os.path.join(DATA, "runtime.json")
    t0 = time.time()
    while not os.path.exists(rt) and time.time() - t0 < 30:
        time.sleep(0.3)
    assert os.path.exists(rt), "exe did not start its server"
    info = json.load(open(rt, encoding="utf-8"))
    url = info["url"]
    print("exe server:", url)
    chrome = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9334", "--user-data-dir=" + PROFILE,
                               "--window-size=1400,900", "--hide-scrollbars", "--no-sandbox", "--disable-gpu", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    page = None
    for _ in range(40):
        time.sleep(0.3)
        try:
            pages = requests.get("http://127.0.0.1:9334/json", timeout=2).json()
            page = next((p for p in pages if p.get("type") == "page"), None)
            if page:
                break
        except Exception:
            pass
    cdp = CDPClient(page["webSocketDebuggerUrl"], timeout=15)
    cdp.send("Page.enable")
    cdp.send("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 900, "deviceScaleFactor": 1, "mobile": False})
    cdp.send("Page.navigate", {"url": url})
    time.sleep(4.0)

    def js(expr, await_promise=False):
        r = cdp.evaluate(expr, timeout=15, by_value=True, await_promise=await_promise)
        return r.get("value")

    print("title:", js("document.title"))
    print("skills badge:", js("document.querySelector('#skillsBadge').textContent"))
    print("prompt preview len:", js("document.querySelector('#promptPreview').textContent.length"))
    print("status:", js("document.querySelector('#statusTitle').textContent"))
    r = cdp.send("Page.captureScreenshot", {"format": "png"}, timeout=20)
    open(os.path.join(SHOTS, "10_exe_chat.png"), "wb").write(base64.b64decode(r["data"]))

    # test API roundtrip: set config, set workdir, prompt get/save
    wd = os.path.join(DATA, "work")
    os.makedirs(wd, exist_ok=True)
    res = js("""(async()=>{const T=new URLSearchParams(location.search).get('t');
      const call=async(n,a)=>{const r=await fetch('/api/'+n,{method:'POST',headers:{'Content-Type':'application/json','X-Token':T},body:JSON.stringify({args:a})});return await r.json();};
      const a=await call('set_workdir',[%s]);
      const b=await call('list_skills',[]);
      const c=await call('refresh_diff',[false]);
      return JSON.stringify({wd:a.data&&a.data.ok, workdir:a.data&&a.data.workdir, skills:b.data.skills.length, diff:c.data&&c.data.ok});
    })()""" % json.dumps(wd), await_promise=True)
    print("api roundtrip:", res)

    # approval flow through the real UI: push a fake approval event and click allow
    js("window.__push('approval', {id:'apx', kind:'ps', label:'执行 PowerShell', code:'Write-Output 123'})")
    time.sleep(0.5)
    print("approval modal shown:", js("!!document.querySelector('#approvalModal')"))
    js("document.querySelector('#apDeny').click()")
    time.sleep(0.5)

    # skills page screenshot
    js("document.querySelector('#nav [data-page=skills]').click()")
    time.sleep(0.8)
    r = cdp.send("Page.captureScreenshot", {"format": "png"}, timeout=20)
    open(os.path.join(SHOTS, "11_exe_skills.png"), "wb").write(base64.b64decode(r["data"]))
    print("skill cards:", js("document.querySelectorAll('#skillsGrid .skill-card').length"))

    # logs: ensure no frontend errors
    logdir = os.path.join(DATA, "logs")
    txt = "".join(open(os.path.join(logdir, f), encoding="utf-8").read() for f in os.listdir(logdir))
    errs = [l for l in txt.splitlines() if "前端错误" in l or "[error]" in l]
    print("backend errors:", errs[:5])
    cdp.close()

    # quit through API
    res = js("1") if False else None
    token = url.split("?t=")[1]
    r = requests.post("http://127.0.0.1:%d/api/quit_app" % info["port"], json={"args": []}, headers={"X-Token": token}, timeout=5).json()
    print("quit_app:", r.get("ok"))
    t1 = time.time()
    while time.time() - t1 < 20:
        time.sleep(0.5)
        if srv.poll() is not None:
            print("exe exited after %.1fs code=%s" % (time.time() - t1, srv.returncode))
            break
    else:
        print("EXE_STILL_RUNNING")
finally:
    if chrome:
        try:
            import psutil
            p = psutil.Process(chrome.pid)
            for c in p.children(recursive=True):
                try: c.kill()
                except Exception: pass
            p.kill()
        except Exception:
            pass
    if srv.poll() is None:
        try:
            srv.kill()
        except Exception:
            pass
print("EXE UI TEST DONE")

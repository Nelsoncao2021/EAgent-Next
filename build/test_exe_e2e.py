"""Frozen-exe end-to-end test against a mock DeepSeek page, driven purely through the HTTP API + SSE."""
import json, os, queue, shutil, subprocess, sys, tempfile, threading, time
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXE = os.path.join(ROOT, "dist", "EAgentNext.exe")
MOCK_PORT = 18081
DATA = os.path.join(tempfile.gettempdir(), "eagent_next_exe_e2e")
shutil.rmtree(DATA, ignore_errors=True)

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
httpd = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), partial(Quiet, directory=os.path.join(ROOT, "build", "mock_deepseek")))
threading.Thread(target=httpd.serve_forever, daemon=True).start()

env = dict(os.environ, EAGENT_NEXT_DATA=DATA, EAGENT_NO_UI_WINDOW="1", EAGENT_MOCK_URL="http://127.0.0.1:%d/" % MOCK_PORT)
proc = subprocess.Popen([EXE], env=env, cwd=ROOT)
try:
    rt = os.path.join(DATA, "runtime.json")
    t0 = time.time()
    while not os.path.exists(rt) and time.time() - t0 < 30:
        time.sleep(0.3)
    info = json.load(open(rt, encoding="utf-8"))
    base = "http://127.0.0.1:%d" % info["port"]
    token = info["url"].split("?t=")[1]
    print("exe server:", info["port"])

    def call(name, *args, timeout=60):
        r = requests.post(base + "/api/" + name, json={"args": list(args)}, headers={"X-Token": token}, timeout=timeout)
        j = r.json()
        if j.get("__wrapped"):
            if not j.get("ok"):
                raise RuntimeError("%s failed: %s" % (name, j.get("error")))
            return j.get("data")
        return j

    events = queue.Queue()
    stop_flag = threading.Event()
    import socket
    def sse():
        while not stop_flag.is_set():
            s = None
            try:
                s = socket.create_connection(("127.0.0.1", info["port"]), timeout=120)
                s.sendall(("GET /events?t=%s HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n" % token).encode())
                f = s.makefile("rb")
                for line in f:
                    if stop_flag.is_set():
                        break
                    if line.startswith(b"data:"):
                        m = json.loads(line[5:].decode("utf-8").strip())
                        events.put((m["event"], m["data"]))
            except Exception as exc:
                if not stop_flag.is_set():
                    print("sse reconnect:", repr(exc))
            finally:
                if s:
                    try: s.close()
                    except Exception: pass
            time.sleep(0.3)
    threading.Thread(target=sse, daemon=True).start()
    time.sleep(0.5)

    wd = os.path.join(DATA, "work")
    os.makedirs(wd, exist_ok=True)
    open(os.path.join(wd, "a.txt"), "w", encoding="utf-8").write("hello\n")
    cfg = call("set_config", {"engine": "web", "platform": "DeepSeek", "workdir": wd, "auto_exec": False, "delay_enabled": False,
                              "auto_diff": True, "reply_timeout": 60, "cdp_port": 7891, "append_every": 3, "theme": "dark"})
    print("config set:", cfg["ok"])

    res = call("start_session", "new")
    print("start_session:", res)
    assert res.get("ok"), res
    sid = res["session_id"]

    approved = False
    finished = False
    t1 = time.time()
    while time.time() - t1 < 90:
        try:
            ev, data = events.get(timeout=0.5)
        except queue.Empty:
            continue
        if ev not in ('log', 'delta', 'message', 'message_update', 'state'):
            print('EV', ev, str(data)[:120])
        if ev == "approval" and not approved:
            approved = True
            print("approval received:", data["label"], repr(data["code"][:50]))
            call("resolve_approval", True, False)
        elif ev == "toast":
            print("toast:", data.get("kind"), data.get("text")[:80])
        elif ev == "state":
            if approved and not data.get("busy") and data.get("phase") == "idle":
                finished = True
                break
        elif ev == "diff":
            print("diff event total:", data.get("total"))
    print("finished:", finished, "approved:", approved)
    assert finished and approved
    sess = call("get_session", sid)["session"]
    for m in sess["messages"]:
        print("  msg:", m["role"], "|", (m.get("content") or "")[:60].replace("\n", " "), "|", (m.get("tool") or {}).get("status", ""))
    assert [m["role"] for m in sess["messages"]] == ["user", "assistant", "tool", "user", "assistant"]
    assert sess["messages"][2]["tool"]["status"] == "done" and "MOCK_OK" in sess["messages"][2]["tool"]["result"]
    assert "任务完成" in sess["messages"][4]["content"]
    assert sess["title"].startswith("现在开始") is False, sess["title"]
    print("session title:", sess["title"])
    hist = call("list_history")
    print("history count:", len(hist))
    assert len(hist) == 1

    # direct send without pressing "start": new chat, then send a plain message
    print("new_chat:", call("new_chat"))
    time.sleep(1.5)
    res = call("send_message", "你好，直接发一条消息")
    print("direct send:", res)
    assert res.get("ok"), res
    t3 = time.time()
    while time.time() - t3 < 60:
        time.sleep(0.5)
        st = call("get_bootstrap")["state"]
        if not st.get("busy") and st.get("session_id"):
            break
    hist = call("list_history")
    print("history count after direct send:", len(hist))
    newest = sorted(hist, key=lambda s: s["updated"], reverse=True)[0]
    sess2 = call("get_session", newest["id"])["session"]
    for m in sess2["messages"]:
        print("  direct msg:", m["role"], "|", (m.get("content") or "")[:50].replace("\n", " "), "| files:", len(m.get("files") or []))
    assert sess2["messages"][0]["role"] == "user" and sess2["messages"][0]["content"] == "你好，直接发一条消息"
    assert "Mock 回复" in sess2["messages"][-1]["content"] or "收到消息" in sess2["messages"][-1]["content"]

    stop_flag.set()
    print("quit:", call("quit_app").get("ok"))
    t2 = time.time()
    while time.time() - t2 < 25:
        time.sleep(0.5)
        if proc.poll() is not None:
            print("exe exited after %.1fs code=%s" % (time.time() - t2, proc.returncode))
            break
    else:
        print("EXE_STILL_RUNNING")
    print("EXE E2E PASSED")
finally:
    httpd.shutdown()
    if proc.poll() is None:
        try:
            import psutil
            p = psutil.Process(proc.pid)
            for c in p.children(recursive=True):
                try: c.kill()
                except Exception: pass
            p.kill()
        except Exception:
            pass

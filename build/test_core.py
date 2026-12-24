import os, sys, time, json, tempfile, shutil
os.environ["EAGENT_NEXT_DATA"] = os.path.join(tempfile.gettempdir(), "eagent_next_test_data")
shutil.rmtree(os.environ["EAGENT_NEXT_DATA"], ignore_errors=True)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import paths, tools, skills, diff_tool, prompts, winutil
from app.config import Config
from app.history import History
from app.tools import ToolExecutor, parse_tool

cfg = Config()
print("config loaded:", cfg.get("engine"), cfg.get("platform"), cfg.get("workdir") or "(no workdir)")

# skills
sk = skills.list_skills()
print("skills:", len(sk), [s["id"] for s in sk[:5]])
assert len(sk) >= 20, "skills extraction failed"

# prompt
sp = prompts.build_system_prompt(cfg, r"C:\Work", paths.temp_dir(), paths.skills_dir())
assert "{{WORKDIR}}" not in sp and r"C:\Work" in sp and paths.skills_dir() in sp
print("prompt len:", len(sp))

# parse tool
reply = "说明\n```EAgent\n# EAgent_ps_识别头_完全保留本行注释\nWrite-Output 'hello'\n# EAgent_ps_识别尾_完全保留本行注释\n```"
call = parse_tool(reply)
print("tool:", call.kind, repr(call.payload.strip()))
assert call.kind == "ps"

# PowerShell execution
ex = ToolExecutor(cfg)
r = ex.run_powershell("Write-Output '你好 EAgent'\nWrite-Output ('sum=' + (2+3))")
print("ps ok:", r["ok"], "output:", repr(r["output"]), "elapsed", round(r["elapsed"], 2))
assert "你好 EAgent" in r["output"] and "sum=5" in r["output"]

# screenshot
s = ex.screenshot()
print("screenshot:", s.get("ok"), s.get("phys_w"), s.get("phys_h"), s.get("logical_w"), s.get("logical_h"), s.get("mouse"), os.path.getsize(s.get("path", "")) if s.get("ok") else 0)
assert s["ok"] and os.path.exists(s["path"])

# zoom
z = ex.zoom_image(s["path"], 2, 2)
print("zoom:", z.get("ok"), len(z.get("files", [])))
assert z["ok"] and len(z["files"]) == 4

# diff
wd = os.path.join(os.environ["EAGENT_NEXT_DATA"], "workdir_test")
os.makedirs(wd, exist_ok=True)
open(os.path.join(wd, "a.txt"), "w", encoding="utf-8").write("line1\nline2\n")
open(os.path.join(wd, "b.txt"), "w", encoding="utf-8").write("to delete\n")
snap = os.path.join(paths.temp_dir(), "snapshot_test")
diff_tool.snapshot(wd, snap)
open(os.path.join(wd, "a.txt"), "w", encoding="utf-8").write("line1\nline2 changed\nline3\n")
open(os.path.join(wd, "c.txt"), "w", encoding="utf-8").write("new file\n")
os.remove(os.path.join(wd, "b.txt"))
rep = diff_tool.make_report(snap, wd, os.path.join(paths.temp_dir(), "diff_test.html"))
print("diff:", rep["added"], rep["removed"], rep["changed"], rep["total"])
assert rep["added"] == ["c.txt"] and rep["removed"] == ["b.txt"] and rep["changed"] == ["a.txt"]
html = open(rep["html"], encoding="utf-8").read()
assert "line2 changed" in html and "c.txt" in html

# history
h = History()
sess = h.create("web", "DeepSeek", wd)
h.add_message(sess, "user", "帮我整理一下这个目录里的文件")
h.add_message(sess, "assistant", "好的，我先看看目录结构。")
print("history list:", h.list()[0]["title"], h.list()[0]["count"])
fp = h.export_markdown(sess["id"])
print("export:", os.path.exists(fp))
assert os.path.exists(fp)

# winutil
print("admin:", winutil.is_admin(), "screen:", winutil.screen_size(), "cursor:", winutil.cursor_pos())
print("ALL CORE TESTS PASSED")

# -*- coding: utf-8 -*-
"""Create the v2.0.0 GitHub Release and upload assets (uses git credential manager)."""
import json
import os
import subprocess
import sys
import urllib.request

REPO = "Nelsoncao2021/EAgent-Next"
TAG = "v2.0.0"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def token():
    p = subprocess.run(["git", "credential", "fill"],
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    d = dict(l.split("=", 1) for l in p.stdout.strip().splitlines() if "=" in l)
    return d["password"]


TOK = token()
HDRS = {"Authorization": "Bearer " + TOK, "Accept": "application/vnd.github+json",
        "User-Agent": "eagent-release", "X-GitHub-Api-Version": "2022-11-28"}


def api(method, path, data=None, raw=None, ctype=None):
    url = ("https://uploads.github.com" + path[4:]) if path.startswith("UP::") else ("https://api.github.com" + path)
    h = dict(HDRS)
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        h["Content-Type"] = "application/json"
    if raw is not None:
        body = raw
        h["Content-Type"] = ctype or "application/octet-stream"
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        b = r.read()
        return r.status, (json.loads(b) if b else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")


BODY = """## EAgent Next v2.0.0

基于开源项目 [YaoGaoChaoLe/EAgent](https://github.com/YaoGaoChaoLe/EAgent)（GPL-3.0）的二次开发与界面 / 功能全面优化版，**非原作者官方发布**。

### 下载

| 文件 | 说明 |
| --- | --- |
| `EAgentNext.exe` | 单文件可执行程序（约 25 MB，Windows 10/11 x64，无需安装 Python） |
| `EAgentNext-v2.0.0-windows-x64.zip` | 同一程序的压缩包（方便浏览器下载 / 校验） |

> 程序未做代码签名，首次运行可能触发 SmartScreen 提示，请核对下方 SHA-256 后选择「仍要运行」。

**SHA-256（EAgentNext.exe）**

```
af0e3ad3999f83672c876050cc8d32ac4c1539a3f88a09a5d09844f5a4723a2c
```

### 本版亮点

- **全新界面**：深色 / 浅色双主题、侧边栏六页（对话 / 历史 / 技能包 / 文件变更 / 运行日志 / 设置）、首次启动三步引导页。
- **多平台免费网页模型**：DeepSeek、ChatGPT、Claude、Gemini、豆包、Kimi、元宝、智谱清言 + 自定义平台，通用原生 CDP 流式引擎；另有 OpenAI / Anthropic 兼容 API 双引擎。
- **DSH 插件市场**：对接 awesome-dsh-plugin 社区目录（约 1.7 万插件），支持「装到 DSH」（原生 `dsh plugin add`）与「装成技能」双通道，自动避开桌面端独占的 `desktop` profile，安装到 CLI 可用的 `web` / `headless`。
- **⚡ 一键联动 DeepSeek Harness（免费 Token）**：设置页一键完成「检测登录 → 启动本地免费模型桥 → 调起 `dsh --profile headless` 验证」，DSH 经本地 OpenAI 兼容桥调用免费网页模型，**零 API 花费**（实测约 8~10 秒）。全程使用临时 `--patch` 叠加层，不修改你的 DSH 配置。
- **完整保留原版协议**：8 类工具标记、原始提示词、26 个内置技能包、`C://_EAgent//config.ini` 旧版配置自动导入。

### 运行要求

- Windows 10 / 11 x64；需本机已安装 Edge 或 Chrome（用于 CDP 驱动网页模型）。
- 「联动 DSH」需本机安装 DeepSeek Harness，并在调试浏览器中登录所选网页模型。
- 数据目录：`%LOCALAPPDATA%\\EAgentNext\\`（配置、历史、技能、日志、浏览器配置）。

### 使用前请阅读

本项目**仅供技术学习与交流**，按「现状」提供、**不附带任何担保**；会以当前用户权限在本机真实执行 AI 生成的命令与键鼠操作，网页版自动化可能违反平台协议并带来账号风险。请务必阅读仓库中的 [DISCLAIMER.md](https://github.com/Nelsoncao2021/EAgent-Next/blob/main/DISCLAIMER.md) 与 [NOTICE.md](https://github.com/Nelsoncao2021/EAgent-Next/blob/main/NOTICE.md)，自行备份数据、谨慎授权。
"""


def main():
    code, rel = api("GET", f"/repos/{REPO}/releases/tags/{TAG}")
    if code == 200:
        print("release already exists:", rel["html_url"])
        rel_id = rel["id"]
    else:
        code, rel = api("POST", f"/repos/{REPO}/releases", {
            "tag_name": TAG,
            "target_commitish": "main",
            "name": "EAgent Next v2.0.0",
            "body": BODY,
            "draft": False,
            "prerelease": False,
            "generate_release_notes": False,
        })
        print("create release:", code)
        if code not in (200, 201):
            print(rel)
            sys.exit(1)
        rel_id = rel["id"]

    assets = [
        ("EAgentNext.exe", os.path.join(ROOT, "dist", "EAgentNext.exe"), "application/vnd.microsoft.portable-executable"),
        ("EAgentNext-v2.0.0-windows-x64.zip", os.path.join(ROOT, "dist", "EAgentNext-v2.0.0-windows-x64.zip"), "application/zip"),
    ]
    # delete same-named existing assets (re-runnable)
    code, existing = api("GET", f"/repos/{REPO}/releases/{rel_id}/assets")
    if code == 200:
        for a in existing:
            if a["name"] in [n for n, _, _ in assets]:
                c, _ = api("DELETE", f"/repos/{REPO}/releases/assets/{a['id']}")
                print("delete old asset", a["name"], c)

    for name, path, ctype in assets:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            data = f.read()
        code, up = api("POST",
                       f"UP::/repos/{REPO}/releases/{rel_id}/assets?name={name}",
                       raw=data, ctype=ctype)
        print("upload", name, "->", code, (up.get("browser_download_url") if isinstance(up, dict) else up))
        if code not in (200, 201):
            sys.exit(1)

    code, rel = api("GET", f"/repos/{REPO}/releases/{rel_id}")
    print("RELEASE URL:", rel["html_url"])
    print("assets:", [(a["name"], a["size"]) for a in rel.get("assets", [])])


if __name__ == "__main__":
    main()

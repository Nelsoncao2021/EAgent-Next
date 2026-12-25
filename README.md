# EAgent Next v2.0

> **引用与二次优化声明**：本项目是基于开源项目 **[YaoGaoChaoLe/EAgent](https://github.com/YaoGaoChaoLe/EAgent)**（2026-12-22 正式版，`EAgent_1222_0026_vc7.exe`）进行的 **二次开发与界面 / 功能全面优化版**，非原作者官方发布。原项目以 GPL-3.0 协议开源，本项目沿用 **GPL-3.0** 协议，完整保留了原版的工具协议标记、内置提示词、内置技能包与旧版配置导入，并在此基础上重写了界面与核心逻辑、扩展了多网页模型与插件市场。详见 [NOTICE.md](NOTICE.md) 与 [LICENSE](LICENSE)。

> ⚠️ **免责声明**：本项目仅供学习交流，按「现状」提供，**无任何担保**；会以当前用户权限在本机真实执行 AI 生成的命令与键鼠操作，网页版自动化可能违反平台协议并带来账号风险。使用前请务必阅读 [DISCLAIMER.md](DISCLAIMER.md)，自行备份数据并审慎授权，一切后果由使用者自行承担。

核心思路不变：通过 Edge / Chrome 的 CDP 调试协议驱动 **免费网页版聊天模型**（DeepSeek、ChatGPT、Claude、Gemini、豆包、Kimi、元宝、智谱清言，并可自定义任意网页聊天平台），让 AI 输出工具指令、在本地执行 PowerShell / 截图 / 键鼠模拟 / 文件上传等操作。**完整保留原版的工具协议、内置提示词与 26 个内置技能**，旧版配置（`C:\_EAgent\config.ini`）首次启动自动导入。

---

## 1. 交付物

| 文件 | 说明 |
| --- | --- |
| `dist/EAgentNext.exe` | 单文件可执行程序（约 25 MB，无需安装 Python） |
| `app/` | Python 后端源码（CDP 驱动、工具执行、API 引擎、HTTP/SSE 服务） |
| `web/` | 全新前端界面（HTML + CSS + 原生 JS，无外部依赖、离线可用） |
| `build/` | 自动化测试脚本、模拟页面、测试截图 |
| `main.py` | 程序入口（本地界面服务 + Chromium 应用窗口） |

运行：双击 `dist/EAgentNext.exe` 即可（建议右键「以管理员身份运行」，与旧版一致；普通权限下也可运行，部分系统操作会受限，设置页提供「以管理员身份重启」）。

---

## 2. UI 升级（旧版 → Next）

| 维度 | 旧版 EAgent（易语言 + 皮肤模块） | EAgent Next |
| --- | --- | --- |
| 整体布局 | 固定 943×464 窗口，控件密集堆叠，靠滑块切换「设定 / 对话 / PowerShell / 实验性」 | 侧边栏导航 + 主工作区：**对话 / 历史记录 / 技能包 / 文件变更 / 运行日志 / 设置** 六大页面 |
| 视觉风格 | 经典 Win32 控件 + 第三方皮肤，信息层级弱 | 现代深色 / 浅色双主题（一键切换），圆角卡片、渐变强调色、统一图标与状态色，自绘滚动条 |
| 首次使用 | 左侧面板塞满按钮与说明，新用户不知从何下手 | **三步引导页**：选择工作目录 → 启动浏览器并登录 → 开始对话；每步实时显示状态与完成标记 |
| 对话展示 | 纯文本编辑框，工具代码与结果混在日志里 | 聊天气泡 + **Markdown 渲染**（标题 / 列表 / 表格 / 代码块一键复制 / 引用），工具调用独立卡片（状态徽章、可折叠、耗时、结果预览、截图缩略图） |
| AI 回复过程 | 只显示「助手正在思考…」，无过程反馈 | 网页版 **实时流式输出**（逐字上屏 + 光标），API 模式展示可折叠「思考过程」 |
| 命令审批 | 独立小窗口，纯文本 | 居中模态框：风险提示 + 等宽代码区 + 「允许执行 / 拒绝并停止 / 记住选择以后自动执行」 |
| 延迟等待 | 进度条 + 编辑框文字，无法跳过 | 顶部倒计时进度条，可点击「立即发送」跳过，不再需要中断任务 |
| 工作目录 | 标签文字 + 按钮 | 顶栏目录胶囊、引导页、设置页三处同步显示，支持一键打开 |
| 浏览器窗口 | 依赖 Win32 `SetParent` 把 Edge 硬塞进主窗口（易白屏 / 错位） | 调试浏览器独立窗口，新增「并排」一键左右分屏、「浏览器」聚焦 / 启动；界面本身以独立应用窗口运行，互不干扰 |
| 日志 | 滚动编辑框 | 独立日志页：按级别筛选、自动滚动、一键清空 / 打开日志目录 |
| 便签（草稿本） | 独立置顶小窗 | 对话页右侧滑出抽屉，自动保存，一键插入输入框 |
| 状态感知 | 无连接状态提示 | 侧边栏状态卡：未启动 / 等待登录 / 已连接·已登录，点击即重新检测 |

---

## 3. 功能升级

### 3.1 浏览器驱动与多平台网页模型
- **通用原生常驻 CDP 引擎**（WebSocket）：所有 `native` 平台共用一套选择器驱动的流式引擎，不再每发一条消息就启动 PowerShell 脚本，速度更快、可实时读取回复流。支持 `textarea` 与 `contenteditable` 输入框，以及「按 Enter 发送」和「点击发送按钮」两种发送模式。
- 内置网页聊天平台（在侧边栏 / 设置页切换）：

  | 平台 | 网址 | 驱动模式 | 说明 |
  | --- | --- | --- | --- |
  | DeepSeek | chat.deepseek.com | 原生流式 | 免费网页版，与原版行为一致 |
  | ChatGPT | chatgpt.com | 原生流式 | 需在应用浏览器内登录 |
  | Claude | claude.ai | 原生流式 | 需在应用浏览器内登录 |
  | Gemini | gemini.google.com | 原生流式 | 需登录 Google 账号 |
  | 豆包 | doubao.com | 原生流式 | 需登录豆包 |
  | Kimi | kimi.com | 原生流式（实验性） | 页面结构可能变化，可调整选择器 |
  | 元宝 | yuanbao.tencent.com | 兼容脚本 | 沿用原版脚本，无实时流式 |
  | 智谱清言 | chatglm.cn | 兼容脚本 | 沿用原版脚本，无实时流式 |

- **管理平台与选择器**（设置页）：对任意内置平台可编辑网址、网址匹配、发送方式及 6 类 CSS 选择器（回复 / 用户消息 / 输入框 / 发送按钮 / 停止按钮 / 排除元素）、一键「探测」当前页面是否检测到输入框、「恢复默认」；还可「添加自定义平台」接入任意网页聊天模型（如通义千问等），并删除自定义平台。所有覆盖与自定义平台保存在本机配置中。
- 发送细节：`Input.insertText` 注入 + 规范化文本长度校验 → 随机停顿 → 按 Enter 或点击发送按钮；新回复检查、稳定判定、生成状态 / fail-fast、停止按钮（或 Esc）取消、CDP 断线保护，均按各站点配置参数生效。
- 元宝 / 智谱清言沿用原版经过验证的 CDP 脚本（内置资源，零改动），通过统一接口调用。
- 新增 **页面诊断**：一键检测调试端口、浏览器版本、当前页面、输入框 / 登录状态。
- 修复旧版「复用已运行浏览器时无法打开平台页面」问题：通过 `Target.createTarget` 在新标签页打开。

### 3.2 工具执行
- 工具协议 **100% 兼容**：`EAgent_ps`、`EAgent_上传文件`、`EAgent_getjpg`、`EAgent_图片放大`、`EAgent_窗口_置顶`、`EAgent_mouse_simulate`、`EAgent_keyboard`、`EAgent_open` 全部保留，原版提示词可直接使用。
- PowerShell：UTF-8 无乱码执行与输出捕获、隐藏窗口 / 可选显示窗口、超时与停止按钮可随时终止进程树、长输出（>1000 字）自动转为附件回传。
- 截图 / 键鼠模拟前自动隐藏本程序窗口（含新的应用窗口），避免把自己截进去或挡住点击目标。
- 目录比对不再依赖外部 PowerShell 脚本：Python 内置快照 + SHA1 清单 + `difflib`，生成深色 HTML 差异报告（逐行红绿对比），每轮结束自动比对并在「文件变更」页展示新增 / 删除 / 修改清单。

### 3.3 引擎与模型
- **网页版 + API 双引擎**（侧边栏一键切换）。
- API 引擎原生实现（不再调用 PowerShell 脚本）：支持 OpenAI 兼容（`/v1/chat/completions`）与 Anthropic 兼容（`/v1/messages`）流式输出、`reasoning_content` / `thinking` 思考链展示、多轮上下文、图片 base64 与文本附件内联。
- API 配置支持 DeepSeek 官方 / OpenAI 兼容 / Anthropic 兼容三种预设，一键「测试连接」。

### 3.4 会话与数据
- **本地历史记录**：每次对话自动保存（消息、工具调用、代码、结果、思考过程），支持搜索、查看完整记录、重命名、删除、导出 Markdown。
- 会话标题自动取自首条真实用户消息（跳过「开始提示词」「自动回传」等噪声消息）。
- 配置改为 `%LOCALAPPDATA%\EAgentNext\config.json`（原子写入），首次启动自动导入旧版 `C:\_EAgent\config.ini` 的工作目录、延迟、自动执行、夜间模式、API 配置等。
- 内置 26 个技能包（另有 2 个分类目录）首次启动自动解压到 `%LOCALAPPDATA%\EAgentNext\SKILL`，技能页展示名称、描述、文件数，可搜索、打开目录、重新解压；也可放入自定义技能。
- 单实例：重复启动时不再只弹提示，而是直接把已运行实例的窗口带到前台。

### 3.5 DSH 插件市场（双通道安装）
- 侧边栏新增「插件市场」，对接 DeepSeek Harness 社区目录 `awesome-dsh-plugin.com/plugins.json`（约 17,000+ 插件，23 个分类），支持关键词搜索、分类筛选、按下载量 / Star / 收录时间 / 名称排序、分页浏览，目录本地缓存（6 小时刷新，离线自动回退缓存）。
- **通道一：装到 DSH（原生安装，推荐）**：自动检测本机安装的 DeepSeek Harness（`dsh` CLI 与其 profile），直接在市场卡片或详情弹窗点「装到 DSH」即调用 `dsh plugin --profile <profile> add <包名>` 真正把插件装进 DSH，并显示安装日志、支持「从 DSH 卸载」。`desktop` profile 由 DeepSeek Harness 桌面端独占管理、命令行无法写入，因此安装目标自动选择 CLI 可用的 `web`（或 `headless`）profile；可在市场顶部切换，或在设置中指定 `dsh_exe` / `dsh_home` / `dsh_profile`。
- **通道二：装成技能**：仓库含 `SKILL.md` 的插件可一键下载并安装为 EAgent Next 技能（写入 `%LOCALAPPDATA%\EAgentNext\SKILL`，立即出现在「技能包」页供 AI 使用），支持卸载与「已安装」视图；下载做主机白名单、大小与文件数限制、路径穿越防护，并支持 release tarball 与默认分支探测。
- **兜底方式**：不含 `SKILL.md` 的原生插件若未检测到本机 DSH，仍可一键复制 `dsh plugin --profile web add <包名>` 命令，或点「交给 AI 安装」把插件仓库与安装命令发给 AI，由其读取 README 并按原版工具协议、经审批后安装到 DSH。

### 3.6 与 DeepSeek Harness 联动（免费 Token 调用）
- **⚡ 一键联动 DSH（推荐）**：设置页「DeepSeek Harness 联动（免费 Token）」卡片点击 **「⚡ 一键联动 DSH」**，自动完成三步并实时显示进度：① 检测本机 DSH 与网页模型登录状态 → ② 启动本地免费模型桥 → ③ 调起 `dsh --profile headless` 测试任务，验证 DSH 确实能通过免费网页模型拿到回复（实测约 8~10 秒，零 API 花费）。引导页也有「一键联动」入口。
- **本地免费模型桥**：EAgent Next 在 `127.0.0.1` 启动一个 OpenAI 兼容接口（`/v1/chat/completions`，支持流式与工具调用转换，带随机 Bearer 鉴权），后端由 CDP 驱动**免费网页聊天模型**（当前所选平台）来回答。
- **DSH 零成本调用模型**：通过 `dsh --profile headless --patch <临时文件>` 注入 `llm-pi-ai` 的 OpenAI 兼容 provider 与 `agent-default-model`，让 DSH 的模型请求走本地免费网页桥，**不消耗任何付费 API token**。全程使用临时 `--patch` 叠加层，**不修改**用户的 `cordis.patch.yml` 等 DSH 配置文件。注意：`desktop` profile 由 DeepSeek Harness 桌面端独占管理，命令行无法启动，因此联动固定使用 CLI 可用的 `headless` profile。
- **在 EAgent Next 中调用 DSH**：插件市场页「交给 DSH 执行」可把任务交给 DSH headless 执行（DSH 可使用其已装插件与工具），结果自动回到 EAgent Next 对话流。
- 设置页卡片还提供：启动/停止免费模型桥、**测试免费链路**、打开调试浏览器登录模型；并显示 DSH 版本、headless 可用性、桥接地址、网页模型登录状态。
- 前提：本机安装 DeepSeek Harness，且在 EAgent Next 调试浏览器中登录所选网页模型（如 DeepSeek 网页版）。桥接每次请求开启干净网页会话并串行执行，避免上下文污染。

### 3.7 稳定性与体验
- 修复旧版「急停」后状态残留的问题：停止会同时取消延迟倒计时、终止 PowerShell 进程树、点击网页停止按钮、关闭审批等待。
- 自动重试逻辑保留（空回复 / 失败最多重试 3 次），重试原因与次数在界面可见。
- 应用退出清理：关闭界面窗口后后端自动退出（心跳 + SSE 检测），关闭调试浏览器、清理 PowerShell、保存配置；退出过程约 12 秒，不会残留后台进程。
- 设置页提供「重置全部数据」「以管理员身份重启」「打开数据 / 日志目录」。

---

## 4. 目录结构

```
EAgentNext/
├─ main.py                     入口：单实例 → 启动本地服务 → 打开应用窗口 → 心跳监控退出
├─ app/
│  ├─ paths.py                 路径与数据目录
│  ├─ config.py                配置（含旧版 INI 导入）
│  ├─ logger.py                日志缓冲 + 文件 + 推送
│  ├─ events.py                SSE 事件发布订阅
│  ├─ market.py                DSH 插件市场目录、搜索、技能安装与卸载
│  ├─ sites.py                 多平台站点注册表、选择器覆盖与自定义平台
│  ├─ cdp.py                   CDP 客户端 + 浏览器启动 / 窗口管理 / 并排分屏
│  ├─ web_engine.py            通用原生流式引擎 + 智谱/元宝脚本驱动
│  ├─ api_engine.py            OpenAI / Anthropic 流式引擎
│  ├─ tools.py                 工具解析与执行（PowerShell / 截图 / 鼠标键盘等）
│  ├─ agent.py                 任务编排：延迟、重试、审批、工具循环、计数器、变更报告
│  ├─ diff_tool.py             目录快照与 HTML 差异报告
│  ├─ history.py               历史会话
│  ├─ skills.py                技能解压与索引
│  ├─ dialogs.py               原生文件 / 目录选择框（tkinter 独立线程）
│  ├─ winutil.py               Win32 辅助（窗口枚举 / 显隐 / 键鼠 / 提权）
│  ├─ app.py                   对前端暴露的 API 方法
│  ├─ server.py                本地 HTTP + SSE 服务、应用窗口启动
│  └─ resources/               默认提示词、平台脚本、技能包、图标
├─ web/                        index.html / style.css / app.js
├─ build/                      测试脚本与截图
└─ dist/EAgentNext.exe         打包产物
```

架构说明：后端在 `127.0.0.1` 上启动一个仅本机可访问的 HTTP 服务（端口 17321 起自动选择），前端页面由同一个服务提供；界面运行在独立 Chromium 应用窗口（`--app` 模式，无地址栏、独立配置目录）。前后端通过带随机令牌的 JSON API 通信，实时事件走 SSE。这样界面与调试浏览器彻底解耦，也便于自动化测试。

---

## 5. 数据目录

默认 `%LOCALAPPDATA%\EAgentNext\`：

| 路径 | 内容 |
| --- | --- |
| `config.json` | 全部设置（可用环境变量 `EAGENT_NEXT_DATA` 改数据根目录） |
| `history/` | 历史会话 JSON |
| `logs/run-YYYYMMDD.log` | 运行日志 |
| `SKILL/` | 解压后的技能包 |
| `browser_profile/` | 调试浏览器（网页版）独立配置 |
| `ui_profile/` | 界面应用窗口独立配置 |
| `temp/` | 运行期临时目录（启动清空：提示词文件、PS 脚本、截图、差异报告） |
| `exports/` | 导出的 Markdown 会话 |

---

## 6. 从源码运行与构建

```powershell
# 环境：Windows 10/11，Python 3.11
python -m venv .venv
.venv\Scripts\python -m pip install pillow psutil websocket-client requests py7zr pyinstaller

# 开发运行
.venv\Scripts\python main.py

# 打包（单文件、无控制台）
.venv\Scripts\python -m PyInstaller --noconfirm --clean --onefile --noconsole --name EAgentNext ^
  --icon app/resources/app.ico --add-data "web;web" --add-data "app/resources;app/resources" main.py
```

---

## 7. 自动化验证

| 脚本 | 覆盖内容 | 结果 |
| --- | --- | --- |
| `build/test_core.py` | 配置、技能解压、提示词占位符、工具解析、PowerShell 中文输出、截图、图片分割、目录快照与差异、历史与导出 | 通过 |
| `build/test_api.py` | OpenAI / Anthropic 兼容流式（含思考链）、请求头与参数、测试连接、API 模式下完整工具循环 | 通过 |
| `build/test_e2e_mock.py` | 真实启动浏览器 → 模拟 DeepSeek 页面：注入上传、流式回复、工具解析、审批允许 / 拒绝、PowerShell 执行、自动回传、停止 | 通过 |
| `build/test_ui.py` | 无头 Chrome 驱动真实前端：引导页、六个页面、主题切换、便签、审批弹窗、Markdown 与工具卡片渲染、SSE 推送 | 通过 |
| `build/test_exe_ui.py` | 打包后的 exe：界面加载、28 个技能、工作目录、变更接口、审批弹窗、退出 | 通过 |
| `build/test_exe_dialog.py` | exe 内原生目录选择框弹出与取消 | 通过 |
| `build/test_exe_e2e.py` | exe 全链路（HTTP API + SSE 驱动）：模拟 DeepSeek 页面 → 工具审批 → PowerShell → 自动回传 → 直接发送 → 历史保存 → 干净退出 | 通过 |
| `build/test_exe_window.py` | exe 正常窗口模式启动、截图、关闭窗口后自动退出 | 通过 |
| `build/test_sites.py` | 多平台站点注册表、覆盖与自定义合并、站点管理接口、引擎分派、生成 JS 语法、前端接线 | 通过 |
| `build/test_multisite_e2e.py` | 通用原生引擎在 ChatGPT 风格页面（contenteditable + 按钮发送）上的完整工具循环、流式、停止、新对话 | 通过 |
| `build/test_market.py` | DSH 插件目录加载与缓存、分类/搜索/排序/分页、安装命令与 AI 引导、SKILL.md 安装与卸载、路径穿越防护、DSH 原生安装检测、前端接线 | 通过 |
| `build/test_dsh_link_mock.py` | 全链路：DSH headless → 本地免费模型桥 → CDP 网页驱动 → 流式回复 → DSH 多轮工具调用循环 | 通过 |
| `build/test_dsh_api.py` | DSH 联动 API 接口、一键联动（步骤事件 / 成功失败路径）、桥接 HTTP 与鉴权、并发/空任务保护 | 通过 |

测试截图见 `build/shots/` 与 `build/exe_window_shot.png`。

---

## 8. 已知限制

- 智谱清言 / 元宝使用原版兼容脚本，**没有实时流式输出**，且无页面登录态诊断（仅显示页面已连接）。
- 网页版依赖平台页面结构；若某平台官方改版导致输入框 / 回复识别失效，可在设置页「管理平台与选择器」中在线调整选择器或恢复默认，无需修改代码并重新打包。
- ChatGPT / Claude / Gemini / 豆包 / Kimi 等平台需要能正常访问并登录对应网站；各平台的账号风控策略不同，请合理设置延迟、避免高频请求。
- 网页版自动化与旧版一样存在账号风控风险，请合理设置延迟、避免高频请求；本项目仅供学习交流。
- 截图与键鼠模拟在隐藏本程序窗口的瞬间进行，屏幕会短暂闪烁；多显示器仅截取主屏（与旧版一致）。
- DSH 插件市场依赖联网访问社区目录与 GitHub；离线时使用本地缓存目录，但「装成技能」需下载对应仓库源码。收录不等于安全背书，安装第三方技能或插件前请留意其能力标签与来源。
- 程序未做代码签名，首次运行可能触发 SmartScreen 提示。

---

## 9. 免责声明

本项目**仅供技术学习与交流**，非任何模型 / 平台官方产品，与原作者无关联；按「现状」提供，**不附带任何担保**。软件会以当前用户权限在本机真实执行 AI 生成的命令与键鼠操作，网页版自动化可能违反平台协议并带来账号风险，第三方插件与技能亦存在安全风险。使用前请完整阅读 **[DISCLAIMER.md](DISCLAIMER.md)**，自行备份数据、谨慎授权，因使用本项目产生的一切后果由使用者自行承担。

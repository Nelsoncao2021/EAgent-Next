# 致谢与引用声明 / Attribution

## 本项目来源

**EAgent Next** 是对开源项目 **[YaoGaoChaoLe/EAgent](https://github.com/YaoGaoChaoLe/EAgent)** 的二次优化与功能扩展版本，并非原作者官方发布。

- 原项目：EAgent（A版 / Auto），由 [YaoGaoChaoLe](https://github.com/YaoGaoChaoLe) 创作，2026-12-22 正式版（`EAgent_1222_0026_vc7.exe`）。
- 原项目定位：0 tokens、0 门槛、轻量级，基于 DeepSeek 网页版制作的 Agent，通过 Edge 浏览器 CDP 调试协议让 AI 操控本地电脑。
- 原项目许可证：**GNU General Public License v3.0 (GPL-3.0)**，见本仓库 [LICENSE](LICENSE)。

## 二次优化内容

在完整保留原版核心机制的基础上进行了以下二次开发：

1. **沿用原版资产与协议**：
   - 原版 8 类工具识别头（`EAgent_ps`、`EAgent_上传文件`、`EAgent_getjpg`、`EAgent_图片放大`、`EAgent_窗口_置顶`、`EAgent_mouse_simulate`、`EAgent_keyboard`、`EAgent_open`）；
   - 2026-12-22 原始提示词（`app/resources/default_prompt.txt`）；
   - 内置技能包（`app/resources/skills.7z`）与元宝 / 智谱清言兼容脚本（`app/resources/*_ps*.ps1`）；
   - 旧版 `C:\_EAgent\config.ini` 配置自动导入。

2. **重写 UI 与后端**：以 Python 后端 + 本地 HTTP/SSE + Chromium `--app` 独立窗口，替代原易语言单文件界面；提供深色 / 浅色主题、对话 / 历史 / 技能 / 文件变更 / 运行日志 / 设置 / 插件市场等页面。

3. **功能扩展**：
   - 通用原生 CDP 网页驱动，支持 DeepSeek、ChatGPT、Claude、Gemini、豆包、Kimi、元宝、智谱清言及自定义网页聊天平台；
   - OpenAI / Anthropic 兼容 API 双引擎；
   - 逐条命令审批、历史会话、目录快照差异报告、选择器在线管理；
   - 对接 DSH 社区插件目录（awesome-dsh-plugin）的「插件市场」，可将含 `SKILL.md` 的插件安装为本机技能。

## 授权与免责

依据 GPL-3.0 第 5 条（Conveying Modified Source Versions），本衍生版本以显著声明标注修改事实与来源，并整体沿用 GPL-3.0 协议开源。本项目与原作者无关，任何因使用本项目产生的结果由使用者自行承担；完整免责声明见 [DISCLAIMER.md](DISCLAIMER.md)。网页版自动化请合理设置延迟并遵守对应平台规则，本项目仅供学习交流。

---

## English Summary

EAgent Next is a **secondary development / optimized fork** of **[YaoGaoChaoLe/EAgent](https://github.com/YaoGaoChaoLe/EAgent)** (GPL-3.0). It preserves the original tool protocol, system prompt, bundled skills and legacy config import, while rewriting the UI and backend in Python and adding multi-platform web chat support, an API engine, approval flow, session history, diff reports, and a DSH plugin market. Distributed under the same **GPL-3.0** license.

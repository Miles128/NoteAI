# Security Policy（安全策略）

## 报告漏洞

如果你发现 NoteAI 的安全漏洞，请通过以下任一私密渠道报告：

- 邮件：`myx28@qq.com`
- GitHub 私密安全公告：[提交 Private Vulnerability Report](https://github.com/Miles128/NoteAI/security/advisories/new)

**请不要通过公开 GitHub Issue 报告安全漏洞。** 报告中建议包含受影响版本、复现步骤、影响范围与可行的缓解办法。我们会尽快确认、评估并协调修复与披露。

## 披露与修复流程

1. 确认漏洞存在、影响版本与攻击前置条件（例如本地恶意 Markdown、恶意网页内容或外部服务响应）。
2. 排查同类代码路径并修复根因（不只修单点报错）。
3. 补充回归测试；当前 CI 包含 Ruff、mypy、pytest（带覆盖率门禁）、前端 `tsc`、RPC 契约对账与 Rust `clippy`/`cargo test`。
4. 发布修复版本并公开安全说明。

安全更新尽快发布；对可导致本地任意文件写入/执行或凭据泄露的高危问题优先安排紧急修复。

## 适用范围与信任边界

本策略适用于 NoteAI 桌面应用（Tauri 壳 + WebUI）、Python sidecar 及其内置 RPC/流水线逻辑。

以下对象不在本项目的直接修复范围内（但我们会处理 NoteAI 自身的集成不当问题）：

- 第三方依赖自身漏洞（请同时上报上游；我们跟进升级）
- 你配置的 LLM API 服务商或外部模型工具本身的安全问题
- 你自己主动安装的命令行工具（OpenCode、Codex、Gemini、Kimi CLI）上游漏洞
- 你主动授予权限后外部 CLI Agent 按其指令执行的合法操作（但外部内容绕过约束属于集成边界问题，欢迎报告）

## 当前安全模型须知（如实说明）

- **凭据存储**：API Key 等持久化凭据以明文文件存放在系统应用数据目录 `credentials/`（目录 0700、文件 0600），**不使用** macOS Keychain 或其他系统钥匙串；环境变量（如 `NOTEAI_API_KEY`）为只读优先覆盖。请确保操作系统登录账户本身安全、不共享系统账户。项目**没有**云同步功能。
- **Tauri WebView 与 RPC 面**：前端仅能通过 Rust 侧白名单调用已允许的 Python RPC；删除文件、清空存储、恢复备份、运行外部 CLI 等高危 RPC 有滑动窗口限流与审计日志。预览窗口接收的文件路径限制在当前工作区内（含符号链接逃逸检查）。CSP 禁外部脚本源但允许 `'unsafe-inline'` 脚本（兼容现有前端内联引导脚本），Markdown 渲染经 DOMPurify 清洗——如发现绕过 DOMPurify 可执行脚本的路径，请按高危报告。
- **联网请求与隐私**：联网 AI 搜索（`rag_web_search_enabled`，设置 → 知识问答 →「联网 AI 搜索」）**默认关闭**；显式开启后，问题文本会作为搜索词发往搜索引擎（Bing/DuckDuckGo/Baidu）或 DeepSeek 服务端联网工具（本地笔记正文不会整篇作为搜索词外发）。关闭开关时常规问答不发网页搜索请求；划词菜单显式选择「联网」属于单次主动指令。网页剪藏会请求你输入的 URL。下载与问答联网抓取均对 URL 做公网地址与重定向校验以防 SSRF。AI 功能总开关可阻止内置 LLM 请求。
- **外部 CLI Agent（高权限外部进程）**：文件移动、创建、改写等任务桥接给外部 CLI Agent 执行，子进程 `stdin` 为 `DEVNULL`（非交互模式）。当前默认 `skip_permissions=True`（自动批准工具调用）。安全边界：① **工作区强约束（D3）**：RPC 显式传入的 `workspace_path` 解析符号链接后必须等于当前 `config.workspace_path` 或位于其子目录内，越出工作区、`..` 或符号链接逃逸会被同步拒绝。② **写沙箱（D1）**：Codex 继续使用原生 `--sandbox workspace-write`；在 macOS 上 Kimi/Gemini/OpenCode 默认经系统自带 `sandbox-exec -p` 套外层 Seatbelt 写沙箱（`allow default` + `deny file-write*` + 仅放行工作区、临时目录、该 CLI 自身状态目录的写入白名单，不限制网络与读取）。非 macOS、`sandbox-exec` 不可用或显式 `sandbox_enabled: false` 时原样启动并在 `cli_agent_start` 事件携带 `sandbox_enforced: false`、界面显示未启用系统沙箱警告——**此时跨目录约束主要依赖 prompt，请只在你信任的工作区内容下运行或隔离目录中使用**。

## 用户侧最佳实践

- 不要把真实 API Key 提交进 git 或写进工作区 `schema.md` / 笔记正文；分享日志前注意打码（sidecar 日志默认不打印 Key，但错误文本可能包含服务地址）。
- 定期升级依赖（`uv lock --upgrade` 前先在测试分支跑全量测试）。
- 使用备份功能定期备份工作区（设置中的备份导出为 zip），重要资料仍建议保留独立离线副本。
- 仅在开启备份且了解后果的情况下执行覆盖式恢复备份；恢复属于 Rust 限流名单中的高危操作。

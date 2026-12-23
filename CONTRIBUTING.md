# 贡献指南

感谢你对 NoteAI 的关注！我们欢迎 Bug 修复、文档改进与新功能贡献。开始改代码前请先读根目录 [`AGENTS.md`](./AGENTS.md)（架构分层、线程/锁约定、提示词单源、Git 远程命名）和生效 PRD [`documents/PRD.md`](./documents/PRD.md)。

## 快速开始

环境要求：Python **3.12+**（`pyproject.toml` 要求 `>=3.12`）、Rust stable、`uv`、Node.js（CI 使用 Node 24 / Rust job 使用 Node 22）、Tauri v2 CLI。

```bash
# 1. Fork 并克隆仓库
git clone https://github.com/<your-username>/NoteAI.git
cd NoteAI

# 2. 安装依赖（用 uv，禁止直接用系统 pip install）
uv sync --extra dev --extra rag --extra ingest
npm ci

# 3. 启动 Tauri 开发环境（拉起桌面壳 + Python sidecar）
uv run python run.py
# 依赖已就绪时也可直接执行：cargo tauri dev
```

禁止用浏览器直接打开 `webui/index.html` 或用 `python -m http.server` 启动——前端必须通过 Tauri IPC 调用 Python sidecar。不要混用 `python/main.py`（sidecar 子进程入口）与 `run.py`（开发启动器）。

## 本地必跑检查（与 CI 对齐）

```bash
# Python 静态门禁（CI python-lint / python-typecheck）
uv run ruff check .
uv run ruff format --check .
uv run mypy config modules prompts python utils
uv run python scripts/check_prd_single_source.py
uv run python scripts/rag_eval.py --fixture tests/fixtures/rag_eval_queries.example.yaml --check

# Python 测试（默认快速路径约 20 秒，适合改一步测一步）
uv run pytest -q --tb=short

# CI 同款的覆盖率门禁路径（较慢约 2.5–3 分钟，提交大改动/删测试前跑）
uv run pytest --tb=short -ra --cov --cov-report=term
# 门禁 fail_under=68 定义在 pyproject.toml [tool.coverage.report]。
# 刻意不放进 pytest addopts，因此本地单跑部分文件不会被全库覆盖率下限误伤。
# 请绝不要用「删掉失败测试」的方式让测试变绿；确有功能下线时连对应死代码与死测试一起删并在提交说明写明。

# RPC 三方契约对账（纯 stdlib，CI rpc-contract job 秒级检查）
python3 scripts/sync_rpc_whitelist.py

# 前端构建与类型检查（CI frontend-lint）
npm run build:tiptap
npm run build:webui:min
npm run build:highlight
npm run stage:webui
npx tsc --noEmit -p webui/js/tsconfig.json

# Rust 检查（CI rust-check）
(cd src-tauri && cargo fmt --check && cargo clippy --lib --bins -- -D warnings && cargo test --lib)
```

## 开发规范

### 提交信息

采用 [Conventional Commits](https://www.conventionalcommits.org/) 格式：

```
<type>(<scope>): <description>

[optional body]
```

类型：`feat`（新功能）、`fix`（修复）、`docs`（文档）、`style`（格式）、`refactor`（重构）、`test`（测试）、`chore`（构建/工具）。中英文描述均可，正文说明「为什么改」和验证结果，例如：

```
fix(rag): 保留划词快速解释避免被完成事件覆盖

说明根因、修复方式与新增回归测试。
```

### Python 规范

- 格式化与 lint：`ruff`（line-length 120，规则见 `pyproject.toml`）。sidecar stdout 是 JSON-RPC 通道，业务模块禁止 `print`（T20 规则强制，会污染协议）。
- 类型：改动代码建议补参数/返回值类型注解，保持 `mypy` 全绿；不要用裸 `params.get` 假设类型而不做异常保护。
- 用户可见文件写入（笔记正文、WIKI.md、schema/规则、配置 JSON、凭据）一律用 `utils/atomic_write.atomic_write_text()`，不要裸 `open(..., 'w')` / `write_text()`。
- Frontmatter 解析统一用 `utils/text_utils.parse_frontmatter(text)`，不要另写正则。
- 传给 LLM 的系统/任务提示词只放 `prompts/yaml/*.yaml`，在 `prompts/__init__.py` 用 `get_prompt` 导出常量，业务代码 `.format()` 填充；不要在业务文件内联 prompt 字符串（AGENTS §1.3）。
- LLM 并发槽位：一次逻辑调用只占一个 `Semaphore(4)` 许可；流式超时与部分输出异常的 `no_retry` 语义见 `utils/llm_utils.py`。
- 语义关系类型唯一事实源是 `python/sidecar/semantic/relation_types.py`；`books/` 成品层排除规则见下文 §3 书籍层与 AGENTS 产品约定。

### 前端规范

- 源码是 `webui/js/*.ts`（TypeScript，`tsc --noEmit -p webui/js/tsconfig.json` 全量 `strict` 检查），通过 esbuild 打包；不是裸写散落 `.js`（`.js` 里的 `main.mjs` 与少量入口/构建文件除外）。
- 模块保持 IIFE 挂载 `window.*` 的约定，统一经 `window.api`（`webui/js/api.ts`）调后端，禁止绕过 `api.ts` 裸写 `api.invoke('...')`（`sync_rpc_whitelist.py` 会拦截）。
- 新增 RPC 必须四处同步：Python `router.register`、Rust `src-tauri/src/rpc.rs` 白名单、`webui/js/api.ts`（`API_DEFS` 或明确允许的直调 `pyCall`）与 `globals.d.ts` 类型；超时预算改 `config/rpc_timeouts.json` 单源文件。提交前跑 `python3 scripts/sync_rpc_whitelist.py`。
- 界面文案必须走 i18n 键（`data-i18n*` 或 `t('...')`），新增的 `window.t` / `_tr` 字面量键必须同时写进 `webui/locales/zh-CN.json` 和 `en.json`（`tests/unit/test_i18n_keys.py` 在 CI 强制）。不要把 HTML 标签字符串丢给自动 i18n 脚本翻译。
- 样式按功能写在对应模块 CSS（`webui/css/*.css`），遵循 `docs/DESIGN.md` 的设计令牌（圆角/阴影/强调色变量），尽量复用变量而非硬编码色值。
- 改完前端源码后运行 `npm run build:webui`（发布验证用 `build:webui:min`）并保证 `webui/js/error-handler.bundle.js`、`webui/js/storage.bundle.js` 等构建产物不重新入库。

### Rust 规范

- `cargo fmt --check` 与 `cargo clippy --lib --bins -- -D warnings` 零告警通过。
- 阻塞子进程/IO 注意生命周期与进程组清理；修改 `rpc.rs` 白名单或 `config/rpc_timeouts.json` 后同步跑 `cargo test --lib`。

### 工作区路径与平台

- 路径一律基于运行时 `config.workspace_path`，禁止硬编码个人目录。
- 当前安装包仅支持 macOS（`scripts/bundle_sidecar_python.sh` 与 Rust 进程组调用均面向 Unix/macOS）；不要提交破坏 macOS `cargo tauri build` 的改动。发布构建说明见 `AGENTS.md` §6 与 `scripts/smoke_sidecar_bundle.py`。

## 分支、远程与 Pull Request 流程

- 本仓库 git remote 名是 **`NoteAI`**（SSH：`git@github.com:Miles128/NoteAI.git`），不是 `origin`，禁止 HTTPS 推送。如果你 fork 到自己的仓库，请先把上游/个人远端名配置清楚，避免误推到错误地址。
- 分支命名：`feat/*`（新功能）、`fix`/`fix/*`（修复）、`refactor/*`（重构）、`docs/*`（文档）。不要直接在 `main` 上开发推送。
- 推送与建 PR（推荐闭环）：

```bash
git push NoteAI <branch-name>
gh pr create --base main --title "<type>(<scope>): ..." --body "..."
gh pr checks          # 确认 CI 各 job 状态
```

- PR 检查单参考 `.github/PULL_REQUEST_TEMPLATE.md`。CI 包含 6 个 job：`rpc-contract`、`python-lint`、`python-typecheck`、`python-test`（含覆盖率门禁）、`frontend-lint`、`rust-check`，全部变绿后再请求合并。
- 涉及产品行为变更（新入口、默认开关、权限策略变化）前，先在 `docs/PROPOSALS.md` 提出方案或与维护者对齐；确认采纳后同步更新 `documents/PRD.md`，保持 PRD、AGENTS 与代码一致。

## 报告问题

### Bug 报告

请使用 [Bug 模板](https://github.com/Miles128/NoteAI/issues/new?template=bug_report.md)，包含：

- 操作系统和版本（如 macOS 版本、芯片架构）
- NoteAI 版本（设置页左下角 / 关于页版本号）
- 复现步骤
- 期望行为 vs 实际行为
- 日志（如有；发出来前请去除 API Key、个人隐私路径与笔记内容）

### 安全漏洞

**不要发公开 Issue**，请按 [`SECURITY.md`](./SECURITY.md) 走邮件或 GitHub Private Vulnerability Report。

### 功能请求

请使用 [Feature Request 模板](https://github.com/Miles128/NoteAI/issues/new?template=feature_request.md)。

## 许可证

NoteAI 使用 MIT 许可证（见 [`LICENSE`](./LICENSE)），贡献即表示你同意你的代码在 MIT 许可证下发布。新增第三方依赖时请确认其许可证与 MIT 项目分发兼容。

<p align="center">
  <img src="./docs/screenshots/noteai-icon.png" alt="NoteAI app icon" width="180" />
</p>

<img width="1440" alt="NoteAI knowledge base dashboard" src="./docs/screenshots/noteai-dashboard.png" />

# 🧠 NoteAI

**English** · **[中文](#中文)** · [📋 PRD](./documents/PRD.md) · [🧭 方案提案（评审中）](./docs/PROPOSALS.md)

---

<a id="english"></a>

## English

**AI-native personal knowledge base desktop app** — collect sources, compile knowledge, discover links, and chat with the **RAG Assistant** grounded in your workspace.

> **Stop re-deriving, start compiling.**  
> Inspired by [Karpathy's LLM Wiki](https://gist.github.com/karpathy/442a6a6bf555914893e9891c11519de94f) — not one-off RAG, but knowledge **compiled into wiki** that compounds over time.

### 💡 Why NoteAI?

📝 Obsidian for notes + 💬 Claude for Q&A = two silos. Every chat starts from zero; insights rarely flow back into your library.

NoteAI unifies **capture → organize → research → Q&A** in one desktop app:

| You do | NoteAI helps |
|--------|----------------|
| 📥 Drop Word files / web pages / Markdown | 🔄 Auto-convert to Markdown, archive originals in `Raw/` |
| 📂 Skip folder planning | 🏷️ AI suggests topics (user-confirmed); filename-derived tags on document conversion / web download |
| 📚 Topics keep growing | 📑 Auto-generate & cascade-update topic surveys |
| ❓ Ask a question | 🤖 RAG Assistant searches your notes & surveys first |

### ✨ Highlights

- 🖥️ **Native desktop** — Tauri v2 + Python sidecar; local workspace, your data
- 🎛️ **AI master switch** — one click turns off every AI entry point and blocks model requests; CLI agents stay independent
- 🎨 **Personalization** — seven accent presets, hide status bar or home stats for a cleaner canvas
- 📐 **Tolaria-inspired note workspace** — Folder sidebar · Note list · Editor three columns, optional Inspector with three tabs (AI · Properties · Relations), and top-bar Notes / Graph / Chat view switch
- ✍️ **WYSIWYG** — Tiptap Markdown editor; in-app DOCX preview
- 🔄 **Ingest pipeline** — convert → compile → classify → index → crossref → cascade → lint → sync (resumable)
- 🕸️ **Knowledge graph** — topics, tags, bidirectional links (force-directed)
- 🤖 **RAG Assistant** — zvec hybrid search (dense + built-in FTS), HyDE fallback on weak hits, MMR + ONNX cross-encoder rerank; cited Notes evidence with clickable `[n]` links and optional follow-ups
- 🔌 **CLI agent bridge** — dispatch OpenCode / Codex / Gemini / Kimi into your vault with auto-generated `AGENTS.md`
- 📬 **Unified inbox** — ingest status, pending topics/links, conversion & survey failures, and Lint issues in one place
- 🔎 **Selection lookup** — streams a quick LLM explanation, then appends cited local knowledge (or explicit web evidence) without losing the first part
- 📊 **Health metrics** — survey coverage, avg outbound links, Lint count

### 📸 Product Tour

| Note preview | Knowledge graph |
|---|---|
| <img alt="NoteAI Markdown note preview" src="./docs/screenshots/noteai-note-preview.png" /> | <img alt="NoteAI force-directed knowledge graph" src="./docs/screenshots/noteai-knowledge-graph-network.png" /> |

| Mind-map view | CLI Agent workspace |
|---|---|
| <img alt="NoteAI knowledge graph mind map" src="./docs/screenshots/noteai-knowledge-graph-mindmap.png" /> | <img alt="NoteAI CLI Agent with knowledge graph" src="./docs/screenshots/noteai-cli-agent.png" /> |

### 🚀 Quick Start

**Requires**: Python 3.12+ · Rust · [Tauri CLI v2](https://v2.tauri.app/) · [uv](https://docs.astral.sh/uv/) recommended

```bash
git clone https://github.com/Miles128/NoteAI.git
cd NoteAI
uv sync --extra dev --extra rag --extra ingest
uv run python run.py
```

`run.py` checks deps and runs `cargo tauri dev` (Python sidecar included). First build bundles the Tiptap editor.

**Four steps**

1. 📂 **Open a workspace** — any local folder
2. ⚙️ **Settings → Model** — LLM API key (OpenAI-compatible; defaults to DeepSeek `https://api.deepseek.com` + `deepseek-flash` out of the box, matching the first-run wizard's default preset)
3. 📄 **Import sources** — PDF (text layer only, no OCR), DOCX, web download, or file import
4. 💬 **Open RAG Assistant** — ask questions or browse notes & graph

### 🧩 Features

#### 📐 Layout & Navigation (Tolaria-aligned)

| Feature | Description |
|---------|-------------|
| 📁 Folder sidebar | Show folders only; click to filter note list |
| 📄 Note list | All notes by default; folder's direct files when selected |
| ✍️ Editor | Tiptap WYSIWYG with autosave |
| 🔍 Inspector | Three tabs: AI (Q&A / CLI switch), Properties (tags view & inline editing), Relations (backlinks + semantic entities/concepts/relations) |
| ↔️ Resizers | 1px flat dividers; drag to resize sidebar & note list |

#### 📥 Capture & Convert

| Feature | Description |
|---------|-------------|
| 🌐 Web download | Batch URLs → Markdown (WeChat, Zhihu, etc.) |
| 📄 Format conversion | PDF (embedded text layer only, no OCR; scanned PDFs go to Inbox failure queue) / DOCX / PPTX / HTML / TXT → Markdown |
| 🔄 Auto-convert | Scan on workspace changes (5s debounce); originals → `Raw/`; watched suffixes `.md/.txt/.docx/.pptx/.html/.doc/.ppt` |
| ✨ Note compile | LLM strips headers/footers, neutral tone, searchable body |
| 📥 Import files | Copy to `Raw/` → convert in background |

#### 🗂️ Organize & Topics

| Feature | Description |
|---------|-------------|
| 📁 3-tier topics | `L1 > L2 > L3` → `Notes/` folders + frontmatter |
| 🏷️ Auto tags | Filename jieba tokens (stopwords/generic words filtered): cold start (<20 workspace MD filenames) skips cross-file threshold (up to 5 tags), otherwise >3 co-occurrences required; applied on conversion & web download; imported Markdown gets missing/empty tags filled (existing non-empty tags preserved); inline editable in Inspector Properties; indexed in `WIKI.md` (no `wiki/tags.md`) |
| 🧠 Topic suggestions | LLM proposes new / merged topics |
| 📚 WIKI index | `wiki/WIKI.md` + `{topic}_survey.md` |
| 📋 schema.md | Workspace rules: AI write scope, topic levels, conflicts |

#### 🔗 Links & Graph

| Feature | Description |
|---------|-------------|
| ↔️ Bidirectional links | Local filter + AI relevance; pending / confirmed |
| 🕸️ Graph views | Classic note/topic/tag graph & mind map (G3), plus semantic entity/concept graph with multiple layouts, path search and SVG/PNG export |
| 🔗 Relation integration & digestion | Metadata-driven consolidation (no type-count code edits): canonicalizes symmetric & dedups same-block edges (keeps cross-block weights), prunes invalid edges, preserves manual approve/reject/hold decisions across re-extraction and merges, digests corroborated pending relations into active evidence. Runs automatically after semantic compile/retry and in background maintenance (toggle in Settings → AI → Semantic KB, plus manual run button) |
| 🔍 Full-text search | Titles & body across workspace |

#### ✍️ Read & Edit

| Feature | Description |
|---------|-------------|
| 📝 Markdown | Tiptap WYSIWYG, autosave |
| 👁️ Preview | DOCX layout preview |
| 🪄 AI rewrite | Stream rewrite selection, diff & apply |
| 📑 Topic surveys | Read all notes in a topic; generate / cascade update |

#### 📚 Books & Writing

| Feature | Description |
|---------|-------------|
| 📚 Book library | Browse `books/`: book metadata, chapter outline, reading view and bookmarks |
| 🪄 AI writing pipeline | Generate outline → draft chapters → review report; stops at review for manual publish |
| 💬 Book Q&A | Ask within current chapter + neighbors (default), whole book, or source materials only; clickable source cards jump to chapters/notes |
| 📤 Export | Export current book draft as a single Markdown file with TOC and globally renumbered footnotes (button appears once chapters exist; backend does not require `published` status) |

> Books loop (proposal C, landed): outline editor (titles/add/remove/reorder), single-chapter rewrite (toolbar, TOC ↻ button, and review-issue shortcut) with old-draft backups in `.noteai/book_backups/`, and resume/write that only skips chapters marked `done` with non-empty content (`failed` chapters with residual old files are rewritten; failed rewrites keep the previous draft and show a retry badge).

#### 🤖 RAG Assistant

| Feature | Description |
|------|----------------|
| 💬 **Q&A mode** (default) | RAG over workspace Notes (topic surveys act as non-citable teaching skeletons); selection lookup streams a quick explanation, then cited local evidence (or explicit web evidence) |

File operations (create topics, move notes, refresh surveys, trigger ingest) are handled by the **[CLI Agent bridge](#-cli-agent-bridge)** — RAG chat itself does not execute file-operation tools.

Q&A mode notes:

- 💬 **Conversation history** — persisted per workspace in `.noteai/chat/chat.db` (max 100 conversations, messages >16KB zlib-compressed); reopen/rename/delete from the chat list and continue with limited L2 context (last 6 messages sent to the model)
- 🌐 **Web AI search** — `rag_web_search_enabled` is **off by default** (privacy opt-in): enable **Web AI search** in Settings → Knowledge Q&A to use DeepSeek's server-side `deepseek_web_search` tool on `api.deepseek.com` with verified model names (`deepseek-flash` and supported aliases like `deepseek-chat`/`deepseek-reasoner`, not `deepseek-v4-pro`), or client-side Bing → DuckDuckGo → Baidu fetching (capped by a 3.5s total deadline budget with background cancellation and graceful local-only fallback on other models/providers). Full local note bodies are never sent as search queries (see [proposal A](./docs/PROPOSALS.md) for the decision record)
- 📎 **Sentence-level citation boundary** — factual sentences carry `[n]` at sentence end (multi-source `[1][3]`, local and web aspects split into separate sentences); model general-knowledge supplements are labeled `(通用知识补充)` without `[n]`. Web citations render in a distinct violet accent with a "Web" badge vs local "Note" badges, so external info is visually separable from vault evidence
- 💾 **Saving output** — weekly briefs can be saved as notes; each Q&A answer bubble has a **Save as note** button that writes a note under `Notes/知识问答/` with `type: qa_archive` frontmatter and a Sources footer. QA archive notes are **excluded from RAG retrieval by default** (`include_qa_archive=False`) so AI answers do not cite their own past answers (echo-chamber guard); explicit `include_qa_archive: true` opts back in. Appending directly into `wiki/*_综述.md` is intentionally not offered (surveys are rebuilt views)
- 🧠 **User profile (L1)** — edit or clear it in Settings → Knowledge Q&A → **User profile** (saved per workspace to `.ai_memory/user_profile.json` with 0600 permission, max 4000 chars, never calls the LLM to distill). Injected in its own prompt section outside dialogue history and evidence, so it is never treated as an `[n]` source (proposal B1, landed)

**Retrieval**: query → zvec hybrid (dense 0.7 + built-in FTS 0.3, plus current-file candidates and optional LightRAG / graph expansion) → HyDE only on weak initial hits → MMR → ONNX cross-encoder rerank → context expansion → question-shape prompt (survey skeleton + cited Notes) → optional web augmentation → streaming LLM

#### 🔌 CLI Agent Bridge

| Feature | Description |
|---------|-------------|
| 🛠️ Agent selector | Pick OpenCode / Codex / Gemini / Kimi from the CLI panel |
| 📤 Dispatch | Send prompts to the chosen CLI agent with workspace as cwd |
| 📋 Auto AGENTS.md | Generate `AGENTS.md` describing vault structure for CLI agents |
| 📡 Stream events | Live output via `cli_agent_output` / `cli_agent_done` / `cli_agent_error` |
| 📝 Markdown output | Safe Markdown preview with compact, consistent typography |
| 🧭 Process view | Reasoning progress, workflow steps, and tool activity use consistent collapsible blocks |

Each run uses an **Answer First** hierarchy: `Final` is expanded at the top, while `Reasoning` and `Tools` remain available as quieter collapsed receipts below it.

### 📂 Workspace Layout

```
<workspace>/
├── Notes/              # 📓 Raw notes (Markdown, by topic)
├── wiki/               # 📚 Compiled: WIKI.md, surveys, log.md
├── Raw/                # 📦 Originals (PDF, DOCX, …)
├── books/              # 📚 Finished books (excluded from ingest & material pipelines)
├── schema.md           # 📋 AI rules (Schema wizard)
├── .noteai/            # ⚙️ Runtime: rag_index/, ingest state, logs…
└── .ai_memory/         # 👤 User profile, project rules
```

> Some docs say `NoteAI/`; code uses **`.noteai/`** (legacy name).

### 🏗️ Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│  🦀 Tauri v2 (Rust)                                                   │
│  ┌───────────────────────────────────────────────────────────────┐   │
│  │  webui/                                                         │   │
│  │  Folder Sidebar · Note List · Editor · Inspector (AI/Prop/Backlinks) │   │
│  └────────────────────────────────┬──────────────────────────────┘   │
│                                   │ invoke → JSON-RPC                  │
│  ┌────────────────────────────────▼──────────────────────────────┐   │
│  │  🐍 Python sidecar                                               │   │
│  │  Handlers · RAG · ingest · CLI agent bridge                       │   │
│  └───────────────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────┘
```

**Ingest pipeline**

```
schema → convert → compile → classify → index → crossref → cascade → lint → sync
```

### 🛠️ Tech Stack

| Layer | Stack |
|-------|--------|
| 🦀 Shell | Tauri v2, Rust |
| 🎨 Frontend | HTML / CSS / TypeScript (esbuild ESM chunks, IIFE `window.*` contracts), Tiptap, D3 |
| 🐍 Backend | Python 3.12+ sidecar, JSON-RPC |
| 🧬 RAG | zvec (dense + built-in FTS), fastembed (bge-small-zh), cross-encoder reranker |
| 📑 Docs | mammoth, html2text |
| 🇨🇳 Chinese NLP | jieba |
| 📦 Deps | uv · `pyproject.toml` |

### 📁 Repo Layout

```
NoteAI/
├── run.py              # 🚀 Dev launcher
├── src-tauri/          # 🦀 Tauri app
├── webui/              # 🎨 Frontend
├── python/sidecar/     # 🐍 RPC, handlers, RAG, ingest
├── modules/            # 📥 Download, convert, preview
├── utils/              # 🔧 LLM, topics, links, logging
├── prompts/            # 💬 Prompts
├── config/             # ⚙️ Config
└── tests/              # 🧪 Tests
```

### 🧪 Dev & Test

```bash
uv sync --extra dev --extra rag --extra ingest
uv run pytest                       # full suite (~20s, no coverage overhead)
uv run pytest --cov --cov-report=term  # CI coverage gate (fail_under=68)
npx tsc --noEmit -p webui/js/tsconfig.json
python3 scripts/sync_rpc_whitelist.py
```

See [PRD](./documents/PRD.md) for the active product definition and [Proposals](./docs/PROPOSALS.md) for non-active candidate plans.

### 🗺️ Roadmap

Aligned with the active [PRD](./documents/PRD.md) §5; non-active candidate directions are reviewed in [Proposals](./docs/PROPOSALS.md) before entering the PRD.

| Priority | Focus |
|----------|-------|
| 🔥 P0 / decision | 20-query golden-set evaluation of topic-first learning loop; optional web-search weak-hit trigger policy (default-off privacy, sentence-level citations, and a 3.5s deadline/cancellable client-fetch budget already landed in [proposal A](./docs/PROPOSALS.md)) |
| 🟡 P1 | Apple Developer ID signing & notarization for public DMG distribution (ad-hoc build/smoke already works); public DMG signing ([proposal H](./docs/PROPOSALS.md)) |
| 🟢 P2 | RPC IDL phase 2 codegen (deferred); CSS ownership & `any` tightening (I4 unspecified); unified dual-graph canvas (K1 pending confirmation). Landed: I1 phase 1 param validation, citation renumbering, I3/K2 splits, G1 relation integration & digestion ([proposal I](./docs/PROPOSALS.md)) |

### 🤝 Contributing

Contributions are welcome! Please read our [Contributing Guide](./CONTRIBUTING.md) to get started.

- Report Bugs: [Issue Tracker](https://github.com/Miles128/NoteAI/issues)
- Submit PRs: [Pull Requests](https://github.com/Miles128/NoteAI/pulls)

### 👤 Author & License

**Sihai (四海)** · [MIT License](./LICENSE)

### 📚 Referenced & Cited Projects

**Inspiration & design references**

| Project | Reference |
|---------|-----------|
| [Karpathy's LLM Wiki](https://gist.github.com/karpathy/442a6a6bf555914893e9891c11519de94f) | "Stop re-deriving, start compiling" — knowledge compiled into a wiki that compounds over time |
| Tolaria | Four-pane layout (folder sidebar · note list · editor · inspector) and minimal flat visual style |
| Obsidian | Interface style benchmark and comparison baseline |

**Key open-source projects**

| Project | Used for |
|---------|----------|
| [Tauri v2](https://v2.tauri.app/) | Rust desktop shell |
| [Tiptap](https://tiptap.dev/) | WYSIWYG Markdown editor |
| [D3](https://d3js.org/) | Force-directed knowledge graph |
| [zvec](https://github.com/alibaba/zvec) | Dense + built-in FTS hybrid index |
| [fastembed](https://github.com/qdrant/fastembed) | bge-small-zh-v1.5 embeddings and bge-reranker-base reranking |
| [LightRAG](https://github.com/HKUDS/LightRAG) | Optional graph recall channel (`rag_lightrag_mode`) |
| [jieba](https://github.com/fxsjy/jieba) | Chinese tokenization (tags & zvec FTS) |
| [mammoth](https://github.com/mwilliamson/python-mammoth) / [html2text](https://github.com/Alir3z4/html2text) / python-docx / python-pptx / markdownify / readability-lxml / BeautifulSoup | Document & web conversion to Markdown |
| [watchdog](https://github.com/gorakhargosh/watchdog) | Workspace file monitoring |
| [openai-python](https://github.com/openai/openai-python) | OpenAI-compatible LLM client |
| [pdfplumber](https://github.com/jsvine/pdfplumber) (MIT) | PDF embedded text-layer & table extraction for Markdown import (no OCR, no torch) |
| [highlight.js](https://highlightjs.org/) | Code block highlighting |
| [uv](https://docs.astral.sh/uv/) | Python dependency management |

External CLI agents supported by the bridge (OpenCode, Codex, Gemini, Kimi) are invoked as user-installed tools and are not bundled with NoteAI. `skip_permissions` currently defaults to `true` (auto-approval flags); model override input is passed to all four CLIs. Workspace directory is constrained to the current vault (`resolve_workspace_within_vault` rejects escapes and symlink jumps); on macOS non-native-sandbox CLIs (Kimi/Gemini/OpenCode) run under `sandbox-exec` write sandbox with explicit degraded-mode notice in the UI (`sandbox_enforced`), and Codex uses its native `--sandbox workspace-write` (D3+D1+G5 landed; D2 approval bridge not built).

---

<a id="中文"></a>

## 中文

**AI 原生的个人知识库桌面应用** — 采集资料、编译知识、发现关联，用「RAG 助手」从你的笔记里回答问题。

> **Stop re-deriving, start compiling.**  
> 灵感来自 [Karpathy LLM Wiki](https://gist.github.com/karpathy/442a6a6bf555914893e9891c11519de94f) — 不只临时 RAG，而是把知识**编译进 wiki**，持续增值。

### 💡 为什么需要 NoteAI？

📝 Obsidian 记笔记 + 💬 Claude 查资料 — 仍是两套系统：每次提问要从零解释背景，聊完的洞见也很难回到库里。

NoteAI 把 **采集 → 整理 → 研究 → 问答** 放进同一款桌面应用：

| 你做的事 | NoteAI 帮你做的 |
|---------|----------------|
| 📥 丢进网页 / Word | 🔄 自动转 Markdown、归档到 `Raw/` |
| 📂 不想先想文件夹 | 🏷️ AI 建议主题（待确认）；文档转换/网页下载时按文件名规则生成标签 |
| 📚 主题越积越多 | 📑 自动生成 / 级联更新主题综述 |
| ❓ 想问一个问题 | 🤖 RAG 助手先查你的笔记与综述，再回答 |

### ✨ 核心亮点

- 🖥️ **桌面原生** — Tauri v2 + Python sidecar，工作区在本地，数据在你手里
- 🎛️ **AI 总开关** — 一键关闭所有 AI 入口并阻止模型请求；CLI Agent 保持独立
- 🎨 **个性化** — 七套强调色，可隐藏状态栏与首页统计卡，界面更清爽
- 📐 **Tolaria 风格笔记工作区** — 目录 · 笔记列表 · 正文三栏，右侧检查器三个 Tab（AI / 属性 / 关联），顶部支持「笔记 / 图形 / 对话」切换
- ✍️ **所见即所得** — Tiptap 编辑 Markdown；DOCX 应用内预览
- 🔄 **自动入库流水线** — 转换 → 编译 → 分类 → 索引 → 交叉引用 → 综述 → 健康检查（可断点续跑）
- 🕸️ **知识图谱** — 主题、标签、双向链接力导向可视化
- 🤖 **RAG 助手** — zvec 稠密+FTS 混合检索、弱命中触发 HyDE、MMR + ONNX 精排；引用可点击定位到笔记，附追问建议，可开关联网补充
- 🔌 **CLI agent 桥接** — 在 vault 内调用 OpenCode / Codex / Gemini / Kimi，自动生成 `AGENTS.md`
- 📬 **统一待处理** — 入库状态、待分类/链接、转换与综述失败、Lint 问题一处处理
- 🔎 **划词检索** — 先流式输出 LLM 快速解释，再补本地引用证据（或显式选择联网证据），两段都保留不互相覆盖
- 📊 **健康度指标** — 综述覆盖率、均链数、Lint 问题数一目了然

### 🚀 快速开始

**环境**：Python 3.12+ · Rust · [Tauri CLI v2](https://v2.tauri.app/) · 推荐 [uv](https://docs.astral.sh/uv/)

```bash
git clone https://github.com/Miles128/NoteAI.git
cd NoteAI
uv sync --extra dev --extra rag --extra ingest
uv run python run.py
```

`run.py` 检查依赖并启动 `cargo tauri dev`（含 Python sidecar）。首次构建会打包 Tiptap 编辑器。

**四步上手**

1. 📂 **打开工作区** — 任意本地文件夹
2. ⚙️ **设置 → 模型** — 配置 LLM API Key（OpenAI 兼容接口；默认配置即 DeepSeek `https://api.deepseek.com` + `deepseek-flash`，首启引导默认预填同一组合，填入 Key 测连保存即可）
3. 📄 **导入资料** — 拖入 PDF（仅文字层，不做 OCR）/ DOCX，或用网页下载、导入文件
4. 💬 **打开RAG助手** — 侧栏提问，或浏览笔记与知识图谱

### 🧩 功能一览

#### 📐 布局与导航（对标 Tolaria）

| 功能 | 说明 |
|------|------|
| 📁 文件夹侧栏 | 仅显示文件夹；点击筛选中间笔记列表 |
| 📄 笔记列表 | 默认展示所有笔记；选中文件夹后仅显示该文件夹直接子文件 |
| ✍️ 编辑器 | Tiptap 所见即所得，自动保存 |
| 🔍 检查器 | 三个 Tab：AI（内切知识问答 / CLI）、属性（含标签展示与 `tags` 行内编辑）、关联（上半反向链接 + 下半笔记语义区块） |
| ↔️ 分隔线 | 1px 扁平分隔，可拖拽调整侧栏与笔记列表宽度 |

#### 📥 采集与转换

| 功能 | 说明 |
|------|------|
| 🌐 网页下载 | 批量 URL → Markdown（公众号、知乎等优化） |
| 📄 格式转换 | PDF（仅内嵌文字层，不做 OCR；扫描件进 Inbox 失败队列）/ DOCX / PPTX / HTML / TXT → Markdown |
| 🔄 自动转换 | 工作区变更后自动扫描转换（5s 防抖），原件进 `Raw/`；监听后缀 `.md/.txt/.docx/.pptx/.html/.doc/.ppt` |
| ✨ 笔记编译 | LLM 去页眉页脚、统一语气，产出可检索的正文 |
| 📥 导入文件 | 选文件 → 复制到 `Raw/` → 后台立即转换 |

#### 🗂️ 整理与主题

| 功能 | 说明 |
|------|------|
| 📁 三级主题 | `一级 > 二级 > 三级`，对应 `Notes/` 目录与 frontmatter |
| 🏷️ 自动标签 | 文件名 jieba 分词（过滤停用词与泛词）：冷启动（工作区 Markdown 文件名 `<20`）取消共现门槛、最多 5 个标签，达到 20 篇后恢复共现 >3 次规则；文档转换与网页下载时生成；直接导入 Markdown 时若 `tags` 缺失/为空则按原文件名补标签、已有非空标签保留原样；检查器属性 Tab 可行内编辑；标签汇入 `WIKI.md`（不另建 `tags.md`） |
| 🧠 主题建议 | LLM 分析结构，建议新建 / 合并主题 |
| 📚 WIKI 索引 | 自动维护 `wiki/WIKI.md` 与 `{主题}_综述.md` |
| 📋 schema.md | 工作区规范：AI 可写范围、主题层级、冲突策略 |

#### 🔗 链接与图谱

| 功能 | 说明 |
|------|------|
| ↔️ 双向链接 | 本地粗筛 + AI 精判；待确认 / 已确认 |
| 🕸️ 图谱视图 | 经典笔记/主题/标签力导向图与思维导图（G3）+ 语义实体/概念关系图（多布局、路径查找、SVG/PNG 导出） |
| 🔗 关系整合消化 | 元数据驱动的自动整合（不改类型数量代码）：对称边规范化与同块去重（保留跨块权重）、清理无效边、人工确认/驳回/挂起决策跨重抽与合并保留；待确认关系按「已有 active 吸收 + 跨文档佐证」消化为可用证据，其余留人工审阅。语义编译/重试后与后台维护自动执行，可在 设置 → AI 功能 → 语义知识库 关闭开关或手动点「立即整合消化关系」 |
| 🔍 全文搜索 | 工作区内标题与正文检索 |

#### ✍️ 阅读与编辑

| 功能 | 说明 |
|------|------|
| 📝 Markdown 编辑 | Tiptap 所见即所得，自动保存 |
| 👁️ 多格式预览 | DOCX 排版预览 |
| 🪄 AI 改写 | 流式改写整篇正文（保留 frontmatter），对比确认后应用 |
| 📑 主题综述 | 通读主题下笔记，生成 / 级联更新综述 |

#### 📚 书库与写作

| 功能 | 说明 |
|------|------|
| 📚 书库阅读 | 浏览 `books/`：书籍信息、章节目录、阅读视图与书签 |
| 🪄 AI 写书流水线 | 生成大纲 → 逐章写作（单章失败不阻塞后续）→ 审校报告；人工确认后发布 |
| 💬 书内问答 | 三档范围：当前章含相邻章（默认）/ 全书 / 仅素材；底部来源卡片点击跳转章节或原文 |
| 📤 导出 | 将当前书稿导出为单个 Markdown 文件，含目录、脚注全局重编号（有章节即显示导出按钮，后端未限制必须 `published`） |

> 书库闭环说明（提案 C 已落地）：界面已接入大纲编辑（改标题/增删/排序）与单章重写（工具栏「重新生成本章」、目录 `↻` 与审校「重写此章」），重写前旧稿自动备份到 `.noteai/book_backups/`；写书/续写只跳过 `status == 'done'` 且正文非空的章节，`failed` 残留旧稿也会重跑，单章重写失败保留原稿并显示可重试标记。

#### 🤖 RAG助手

| 模式 | 能做什么 |
|------|----------|
| 💬 **问答模式**（默认） | 检索工作区 Notes（主题综述只作讲解骨架不作 `[n]` 引用）；划词后先快速解释，再补本地引用（或显式联网）证据 |

文件操作（新建主题、移动笔记、更新综述、触发入库）交给 **[CLI Agent 桥接](#-cli-agent-桥接)** 执行——RAG 对话本身不调用文件操作工具。

问答模式要点：

- 💬 **会话历史** — 按工作区持久化到 `.noteai/chat/chat.db`（最多保留 100 个对话，单条 >16KB zlib 压缩）；可从对话列表重开续聊、重命名或删除，送入模型的历史限最近 6 条
- 🌐 **联网 AI 搜索** — `rag_web_search_enabled` **默认关闭**（隐私优先、显式授权）：在 设置 → 知识问答 开启「联网 AI 搜索」后，提问文本作为搜索词外发——仅 DeepSeek 官方 API + 实测白名单模型（`deepseek-flash` 及 `deepseek-chat`/`deepseek-reasoner` 等兼容别名，`deepseek-v4-pro` 除外）走服务端 `deepseek_web_search` 工具；其他模型/服务商回退客户端抓取 Bing → DuckDuckGo → Baidu 网页（客户端抓取共享 3.5s 绝对总预算、超时取消后台请求并降级本地证据）。本地笔记正文不会整篇作为搜索词外发（决策与工程配套记录见 [提案 A](./docs/PROPOSALS.md)）
- 📎 **句级引用与来源边界** — 事实/观点句句末紧跟 `[n]`（多源 `[1][3]`、本地与网页不同方面分句标注）；模型通用知识补充句注明「（通用知识补充）」且不挂编号。正文角标与来源卡片对最终引用子集统一连续重编号为 `[1..K]`（角标与卡片编号严格一一对应、无跳号），并用「笔记 / 网页 / 对象」徽标与分节区分来源（网页引用为独立紫色系，点击打开网页；笔记点击定位原文小节/行号），一眼分清哪句话来自哪里
- 💾 **输出保存** — 知识库周报可一键保存为笔记；对话回答气泡工具栏有「存为笔记」按钮，把回答正文（剥离追问哨兵）与参考来源列表存为 `Notes/知识问答/` 下的笔记（frontmatter 标 `type: qa_archive`）。存档笔记**默认不进入 RAG 检索**（防止 AI 引用自己上一轮回答的回音壁，显式 `include_qa_archive: true` 才可包含）；不直接拼接进会被重算覆盖的 `wiki/*_综述.md`
- 🧠 **用户画像（L1）** — 在 设置 → 知识问答 →「用户画像（可选）」编辑或清空，按工作区存入 `.ai_memory/user_profile.json`（0600 权限、上限 4000 字、保存不调 LLM 提炼）。通过独立 `{profile_section}` 段落注入，与对话历史和证据分离，不作为 `[n]` 引用来源（提案 B1 已落地）

**检索链路**：提问 → zvec 混合检索（稠密 0.7 + 内置 FTS 0.3，附当前文件候选；可选 LightRAG / 图谱扩展补候选）→ 初检弱时才 HyDE → MMR 去重 → ONNX cross-encoder 精排 → 上下文扩展 → 题型分流组装（综述骨架 + 可引用 Notes）→ 可选联网证据 → LLM 流式输出

#### 🔌 CLI Agent 桥接

| 功能 | 说明 |
|------|------|
| 🛠️ Agent 选择器 | 在 AI/CLI 面板切换 OpenCode / Codex / Gemini / Kimi |
| 📤 任务派发 | 以工作区为 cwd，向所选 CLI agent 发送提示词 |
| 📋 自动生成 AGENTS.md | 描述 vault 结构、主题体系、笔记规范，供外部 agent 读取 |
| 📡 流式事件 | 通过 `cli_agent_output` / `cli_agent_done` / `cli_agent_error` 实时展示 |
| 📝 Markdown 输出 | 安全预览 Markdown，采用紧凑统一的字号体系 |
| 🧭 过程视图 | 思考进度、工作流步骤与工具活动统一显示为可折叠区块 |

CLI Agent 的最终回复以安全 Markdown 预览显示；可见过程信息完成后默认折叠，原始协议 JSON 与终端噪声不会混入最终回答。
每次运行固定采用 **Answer First** 层级：顶部 `Final` 默认展开，`Reasoning` 与 `Tools` 作为安静的折叠收据排列在下方。

### 📂 工作区结构

```
<你的工作区>/
├── Notes/              # 📓 原始笔记（Markdown，按主题分文件夹）
├── wiki/               # 📚 AI 编译层：WIKI.md、主题综述、log.md
├── Raw/                # 📦 原件归档（PDF、DOCX、PPTX…）
├── books/              # 📚 成品书稿（不参与入库与素材管线）
├── schema.md           # 📋 工作区 AI 规范（Schema 向导生成）
├── .noteai/            # ⚙️ 运行时：rag_index/、ingest 状态、日志…
└── .ai_memory/         # 👤 用户画像、项目规则
```

> 文档中偶见 `NoteAI/` 目录名，代码里对应 **`.noteai/`**（历史称呼）。

### 🏗️ 架构

```
┌──────────────────────────────────────────────────────────────────────┐
│  🦀 Tauri v2（Rust）                                                    │
│  ┌───────────────────────────────────────────────────────────────┐   │
│  │  webui/                                                         │   │
│  │  文件夹侧栏 · 笔记列表 · 编辑器 · 检查器（AI/属性/反链）              │   │
│  └────────────────────────────────┬──────────────────────────────┘   │
│                                   │ invoke → JSON-RPC                  │
│  ┌────────────────────────────────▼──────────────────────────────┐   │
│  │  🐍 Python sidecar                                               │   │
│  │  Handlers · RAG · 入库流水线 · CLI agent 桥接                    │   │
│  └───────────────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────┘
```

**入库流水线（Ingest）**

```
schema → convert → compile → classify → index → crossref → cascade → lint → sync
         转换      笔记编译    分类      向量索引   交叉引用    综述     健康检查
```

### 🛠️ 技术栈

| 类别 | 技术 |
|------|------|
| 🦀 桌面壳 | Tauri v2、Rust |
| 🎨 前端 | HTML / CSS / TypeScript（esbuild ESM 分包、IIFE 挂载 `window.*`）、Tiptap、D3 |
| 🐍 后端 | Python 3.12+ sidecar、JSON-RPC |
| 🧬 RAG | zvec（稠密 + 内置 FTS）、fastembed（bge-small-zh）、cross-encoder 重排序 |
| 📑 文档 | mammoth、html2text |
| 🇨🇳 中文 | jieba 分词（标签提取 / zvec FTS 分词） |
| 📦 包管理 | uv · `pyproject.toml` |

### 📁 项目结构

```
NoteAI/
├── run.py              # 🚀 开发启动（Tauri dev + sidecar）
├── src-tauri/          # 🦀 Tauri 应用
├── webui/              # 🎨 前端
├── python/sidecar/     # 🐍 RPC 服务、handlers、RAG、入库
├── modules/            # 📥 下载、转换、预览
├── utils/              # 🔧 LLM、主题、链接、日志
├── prompts/            # 💬 提示词
├── config/             # ⚙️ 配置
└── tests/              # 🧪 测试
```

### 🧪 开发与测试

```bash
uv sync --extra dev --extra rag --extra ingest
uv run pytest                       # 全量测试（无覆盖率开销；模型缓存重置重载时约 30s–5min）
uv run pytest --cov --cov-report=term  # CI 覆盖率门禁（fail_under=68）
npx tsc --noEmit -p webui/js/tsconfig.json
python3 scripts/sync_rpc_whitelist.py
```

生效产品定义 → [PRD](./documents/PRD.md)；评审中的候选方案 → [方案提案](./docs/PROPOSALS.md)

### 🗺️ 路线图

与生效 [PRD](./documents/PRD.md) §5 对齐；未落地的候选方向先评审 [方案提案](./docs/PROPOSALS.md)，采纳后并入 PRD。

| 优先级 | 方向 |
|--------|------|
| 🔥 P0 / 待决策 | 「10 分钟学懂主题」20 题黄金集实测验收；可选的联网触发策略（本地弱命中才联网——默认关闭隐私授权、句级引用标注与 3.5s 客户端抓取总预算已落地，见 [提案 A](./docs/PROPOSALS.md)） |
| 🟡 P1 | macOS 对外分发 Developer ID 签名与公证（ad-hoc 打包与包内冒烟已通过）；对外 DMG 签名公证（[提案 H](./docs/PROPOSALS.md)） |
| 🟢 P2 | RPC IDL 阶段 2 代码生成（暂缓）；CSS 归位与 `any` 收紧（I4 未指定）；双图谱合一画布（K1 待确认）。已落地：I1 阶段 1 入参校验、引用编号重编、I3/K2 大文件拆分、G1 关系整合消化（[提案 I](./docs/PROPOSALS.md)） |

### 🤝 贡献

欢迎贡献！请阅读 [CONTRIBUTING.md](./CONTRIBUTING.md) 了解如何参与。

- 报告 Bug: [Issue Tracker](https://github.com/Miles128/NoteAI/issues)
- 提交 PR: [Pull Requests](https://github.com/Miles128/NoteAI/pulls)

### 👤 作者与许可

**四海** · [MIT License](./LICENSE)

### 📚 参考与引用的项目

**灵感与设计参考**

| 项目 | 参考内容 |
|------|----------|
| [Karpathy's LLM Wiki](https://gist.github.com/karpathy/442a6a6bf555914893e9891c11519de94f) | 「Stop re-deriving, start compiling」——把知识编译进 wiki，持续增值 |
| Tolaria | 四栏布局（文件夹侧栏 · 笔记列表 · 编辑器 · 检查器）与极简扁平风格 |
| Obsidian | 界面风格对标与对比基线 |

**主要开源项目**

| 项目 | 用途 |
|------|------|
| [Tauri v2](https://v2.tauri.app/) | Rust 桌面壳 |
| [Tiptap](https://tiptap.dev/) | 所见即所得 Markdown 编辑器 |
| [D3](https://d3js.org/) | 力导向知识图谱 |
| [zvec](https://github.com/alibaba/zvec) | 稠密 + 内置 FTS 混合索引 |
| [fastembed](https://github.com/qdrant/fastembed) | bge-small-zh-v1.5 向量与 bge-reranker-base 精排 |
| [LightRAG](https://github.com/HKUDS/LightRAG) | 可选图谱召回通道（`rag_lightrag_mode`） |
| [jieba](https://github.com/fxsjy/jieba) | 中文分词（标签提取 & zvec FTS） |
| [mammoth](https://github.com/mwilliamson/python-mammoth) / [html2text](https://github.com/Alir3z4/html2text) / python-docx / python-pptx / markdownify / readability-lxml / BeautifulSoup | 文档与网页转 Markdown |
| [watchdog](https://github.com/gorakhargosh/watchdog) | 工作区文件监听 |
| [openai-python](https://github.com/openai/openai-python) | OpenAI 兼容 LLM 客户端 |
| [pdfplumber](https://github.com/jsvine/pdfplumber)（MIT） | PDF 文字层与表格提取转 Markdown（不做 OCR、无 torch） |
| [highlight.js](https://highlightjs.org/) | 代码块高亮 |
| [uv](https://docs.astral.sh/uv/) | Python 依赖管理 |

CLI Agent 桥接支持的 OpenCode、Codex、Gemini、Kimi 均为用户自行安装的外部工具，不随 NoteAI 分发。当前 `skip_permissions` 默认为开启（自动批准工具参数）；四家均支持模型覆盖输入透传。目录边界已强约束在当前工作区内（`resolve_workspace_within_vault` 拒绝越界与 symlink 逃逸）；macOS 上 Kimi/Gemini/OpenCode 经 `sandbox-exec` 外层写沙箱运行并在降级时给出界面警告（`sandbox_enforced`），Codex 沿用原生 `--sandbox workspace-write`（D3+D1+G5 已落地；D2 人工批准桥未做）。

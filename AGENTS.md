# AGENTS.md

本文件为 AI 编码助手（Claude Code、Codex、Jcode、Trae Agent 等）提供 NoteAI 仓库的工作指南。它合并了原 `AGENTS.md` 与 `.trae/rules/project_rules.md`，以当前代码实际为准。

---

## 1. 项目规则

### 1.1 模块化要求

- **项目必须模块化**：每个功能模块独立成文件/目录，职责单一，禁止在单文件中混合多个不相关功能。
- **前端模块化**：JS/CSS 按功能拆分文件，通过统一入口加载，禁止所有代码堆在一个文件中。
- **后端模块化**：Python 按功能拆分模块（如 `ingest_pipeline.py`、`wiki_utils.py`），通过 `__init__.py` 统一导出。
- **模块间通信**：通过明确的接口/函数调用交互，禁止模块间直接操作彼此内部状态。

### 1.2 技术架构

- **前端**：Tauri v2 + TypeScript（`webui/js/*.ts`，esbuild 打包）。构建入口 `scripts/build-webui.mjs`（`npm run build:webui`），产物为 `webui/dist/main.js`（ESM + 分包）与经典 IIFE bundle（`storage.bundle.js`、`error-handler.bundle.js`，供 index.html 在模块前同步加载）；`webui/dist/` 已 gitignore，Tauri `beforeDevCommand`/`beforeBuildCommand` 自动构建。
- **后端**：Python sidecar，通过 stdin/stdout JSON-RPC 与前端通信。
- **前端调用后端**：统一使用 `window.api` 对象（定义在 `webui/js/api.ts`），禁止使用其他兼容层。
- **模块契约**：模块仍以 IIFE 挂载 `window.*`（如 `window.SettingsComponents`、`window.I18nModule`），无虚拟 DOM；`webui/js/main.mjs` 是打包入口，动态 import 控制加载顺序。TS 类型检查：`webui/js/tsconfig.json` + `tsc --noEmit`。
- **界面风格**：整体对标 Obsidian 应用。

### 1.3 Prompt 管理

所有传递给大模型的系统提示词必须放在 `prompts/` 目录下，禁止在业务代码中直接内联定义系统提示词。

- `prompts/yaml/*.yaml` 是**单一事实来源**；`prompts/__init__.py` 通过 `prompts/loader.py` 在导入时解析为常量。
- 提示词中可包含占位变量（如 `{topic_name}`、`{content}`），业务代码使用 `.format()` 填充。
- 新增提示词：先在 `prompts/yaml/` 添加 YAML，再在 `prompts/__init__.py` 导出对应常量。

### 1.4 应用启动

桌面 App 本身就是 **Tauri 应用**：Tauri 壳加载 `webui/` 并拉起 Python sidecar。启动方式：

```bash
uv run python run.py     # 开发者启动器（推荐）：检查 Python 依赖 + Tauri CLI 后执行 cargo tauri dev
cargo tauri dev          # 等效命令：依赖已就绪时直接启动 Tauri 开发模式
```

禁止直接用浏览器打开 `webui/index.html` 或用 `python -m http.server` 等方式启动（前端必须经由 Tauri IPC 调 sidecar）。

不要与 `python/main.py`（sidecar 进程入口，由 Tauri 壳拉起）混淆。

### 1.5 依赖管理

使用 `uv` 管理 Python 依赖，禁止直接使用系统 `pip install`：

```bash
uv sync --extra dev --extra rag --extra ingest   # 安装依赖（RAG 与采集转换链默认包含）
uv sync --extra lightrag                          # 可选：启用 LightRAG 图谱召回
uv run pytest                     # 运行测试
```

依赖声明于 `pyproject.toml`；`uv.lock` 提交入库。前端依赖走 npm（`package.json`）。

### 1.6 Git 仓库配置

- **远程仓库名**：`NoteAI`（不是 `origin`），SSH 地址 `git@github.com:Miles128/NoteAI.git`，禁止 HTTPS 推送。
- **推送**：`git push NoteAI <branch-name>`。
- **PR 流程**：推送后使用 `gh pr create --base main` 创建 PR，再 `gh pr checks` 确认 CI，形成"推送 → 建 PR → 确认 CI"闭环。

---

## 2. 构建与测试

```bash
uv sync --extra dev --extra rag --extra ingest   # 安装依赖
uv run pytest                     # 运行全部测试（111 单元 + 2 集成测试模块）
uv run python run.py              # 启动 Tauri dev 模式（检查依赖 + cargo tauri dev）
```

不要直接使用 `python run.py`，除非系统 Python 已安装项目依赖；开发一律用 `uv run python run.py`。

测试位于 `tests/`，通过 `pyproject.toml` 配置（`pythonpath = [".", "python"]`）。使用 `@pytest.fixture` 进行测试设置（如 `test_rpc_router.py`）。

## 3. 架构

```
Tauri v2 shell (src-tauri/)
  ├── webui/ (静态 HTML/CSS/JS，由 Tauri 加载)
  └── Python sidecar: stdin/stdout JSON-RPC (python/sidecar/)
```

**通信流程**：前端 JS → `window.api`（Tauri invoke）→ Rust → 拉起 Python sidecar → stdin/stdout JSON-RPC → `server.py:main()` 逐行读取，通过 `RpcRouter` 分发。

**Python sidecar**（`python/sidecar/server.py`）：`SidecarServer` 实例化 16 个 handler（book、cli_agent、component、config、files、ingest、intel、job、kb、links、rag、reliability、semantic、topics、transfer、workspace），每个都是 `BaseHandler` 的子类。`BaseHandler` 通过显式 `@property` 访问器代理 server 属性（如 `config`、`_send_response`、`_resolve_path`、`_start_task`、`_cached_or_compute`）——handler 需要访问新的 server 属性时，在 `base.py` 中添加 property。每个 handler 通过 `RpcRouter` 注册路由。

**请求分流**：RAG 对话默认全部走工作区证据链路；`rag_web_search_enabled`（默认开启）为常规问答补充联网搜索——DeepSeek 官方 API（`api.deepseek.com` + `deepseek-flash`）优先使用服务端 `deepseek_web_search` 工具并把 `annotations` 转为正文 `[n]` 网页引用，其他 provider 回退客户端抓取；划词显式覆盖（`selection_route` = web）时走联网回答；CLI Agent 桥接（`cli_agent_runner.py` + `cli_agent/`）将文件操作指令转交外部 CLI Agent 执行。

**RAG 流程**（`python/sidecar/rag/`）：query → HyDE rewrite → zvec 混合检索（dense 0.7 + sparse 0.3；稀疏侧用 zvec 内置 FTS + jieba 分词，实现见 `index_fts.py`，`index_core.py:_ensure_fts_index` 自动重建缺失的 FTS 索引；词法与向量共存于同一个 collection，不再有独立的 bm25s 索引）→ MMR 去重 → fastembed `TextCrossEncoder`（`Xenova/bge-reranker-base` INT8 ONNX，约 280MB，无 torch）→ 题型分流（`question_shape.py`）→ 综述进讲解骨架、Notes 进可引用原文 → LLM 流式输出。Embedding 使用 `BAAI/bge-small-zh-v1.5`（512 维，fastembed）。可选 `rag_lightrag_mode`（`off` / `chunks` / `graph`，默认 `off`）会在混合检索后并行补一路 LightRAG 召回（`lightrag_engine.py`，索引按工作区存放在 `.noteai/lightrag`，用 `scripts/lightrag_ingest.py` 显式建库；未安装、未建库或调用失败时静默降级为普通 RAG）。

**三层知识架构**：`Notes/`（原始 Markdown，不可变来源）→ `wiki/`（AI 编译的结构化知识）→ `Raw/`（原始 DOCX/PPTX 归档）。配置项 `ABSTRACT_FOLDER = "wiki"`。

**书籍层**（`python/sidecar/books/`）：`books/{book_id}/book.json` + `chapters/*.md` 是成品书稿，与 `Notes/`、`wiki/`、`Raw/` 同级（`config.BOOKS_FOLDER = "books"`）。流水线为大纲 → 逐章生成 → 自动审校 → 人工确认发布，支持书内问答与 Markdown 导出。`books/` 必须全局排除在文件监听、自动分类、链接发现、综述生成与 RAG 素材索引之外（`server.py` 的 watcher 过滤 + `books/materials.py` 只读 note/survey 素材），避免书稿被二次入库形成自引用循环。

## 4. 关键约定

- **Config**：单例 `config` 在 `config/app_config.py` 导入时加载。不要直接实例化 `AppConfig`，使用 `from config import config` 或 `from config.settings import config`。工作区路径通过 `config/workspace_state.py` 持久化；运行时值是 `config.workspace_path`。
- **Frontmatter**：规范解析器是 `utils/text_utils.parse_frontmatter(text)` → `(meta_dict, body_str)`。handler 中应使用 `self._parse_frontmatter()` 或直接导入，避免手写正则。
- **LLM 调用**：统一走 `utils/llm_utils`。`_LLM_SEMAPHORE = Semaphore(4)` 限制并发；`call_llm_raw()` 使用 `_retry_with_backoff()` 对限流指数退避。同步与流式变体都遵守信号量。输入 prompt 通过 `_clamp_prompt_text()` 截断到 `config.max_context_tokens`。
- **LLM 槽位归属**：`Semaphore` 不可重入，**一次逻辑调用只能取一个槽位**。`_retry_with_backoff()` 是流式路径的槽位持有者，`_run_stream_with_timeout()` 因此必须传 `slot_held=True`（历史上漏传，导致一次流式调用占两个槽位、有效并发减半）。自行调用 `_run_stream_with_timeout()` 的路径（如 `rewrite_with_llm_stream`）用默认的 `slot_held=False` 自行取还。超时分支由调用线程兜底 `slot.return_slot()`，`_LLMSlot` 保证旧线程的 `finally` 不会重复归还——**不要**改回「只由后台线程归还」。
- **文件写入**：用户可见内容（笔记正文、WIKI.md、`schema.md`、`project_rules.md`、配置 JSON）一律走 `utils/atomic_write.atomic_write_text()`，不要用裸 `write_text()` / `open(...,'w')`。`mode=None` 时会继承已有文件的权限位，新文件为 0600。纯运行时状态 JSON 可继续用 `temp + replace`。
- **Chunk ID**：`hashlib.sha256(f"{file_path}::{section_title or ''}::{content[:100]}".encode()).hexdigest()[:16]`，位于 `chunker.py:268`。注意 `section_title` 可能为 `None`；chunk 同时记录 `start_line` / `end_line` 供引用回溯。
- **线程安全**：`SidecarServer` 用锁保护 stdout（`_stdout_lock`）、运行中任务（`_running_tasks_lock`）、watcher 防抖（`_watcher_debounce_lock`）、自动转换（`_auto_convert_lock`）。`_cache` 是 TTLCache，无独立锁。RAG 对话按会话串行（`rag_handler.py` 的 `SessionGate`），不同会话可并行。历史上的 `_cache_lock` / `_link_discovery_lock` / `_rag_chat_lock` 均不存在（前两者从未被 `with` 使用，已删），不要照旧文档添加。
- **文件监听**：watchdog 监听工作区；3 秒防抖；忽略点文件、`wiki/` 目录及非媒体后缀。
- **语义关系类型**：13 类关系在 `python/sidecar/semantic/relation_types.py` 是单一事实源（`RELATION_TYPES` 及派生集合），抽取提示词、落库校验、查询闸门与 RAG 证据通道都从这里取集合，禁止另处写死字符串。新增类型必须同时合并或删除一条既有类型，保持总量不变（PRD §10.3）。
- **工作区路径**：始终使用 `config.workspace_path`，禁止硬编码。`scripts/` 中的脚本如需导入项目模块，先执行 `sys.path.insert(0, str(Path(__file__).parent.parent))`，再从 `config.settings` 导入。

## 5. 关键陷阱

- **RAG 可选通道降级**：LightRAG 召回、图谱扩展、HyDE、语义对象/关系/主题注入、联网搜索、索引查询、精排加载、LightRAG 空闲同步失败时统一调用 `sidecar/rag/degrade_stats.record(channel, error)`，计数经 `rag_index_status.degraded_stats` 与前端的 `retrieval_debug.degraded` 暴露。新增可选通道要同时补 `CHANNELS` 与前端通道名映射，并让失败路径走 `log_exception`（保留堆栈），不要只留一行 `logger.warning` 后静默返回空。
- **`rag/index.py:delete_by_file()`**：先查询 chunks 再删除（此前是 delete-then-query；zvec 的最终一致性可能丢失 sparse 索引条目）。
- **`rag/retriever.py:_rerank()`**：不再用 `rerank_score` 覆盖 `score`，两者同时保留；rerank 后排序使用 `rerank_score`。
- **`rag_chat_with_actions` RPC 已移除**：它只是 `rag_chat` 的别名。文件操作现在通过 CLI Agent 对话框完成（PRD §3.8）。内置的 `agent_runner.py` / `agent_handler.py`（6 个结构化工具）已删除。
- **`rag/index.py:hybrid_search()`**：sparse-only 命中会查询 zvec 的 body text；空 chunk 被丢弃（`filter_usable_chunks`），过期的 sparse id 被清理。
- **Embedder 模块**（`rag/embedder.py`）：HF 环境变量（`HF_ENDPOINT`、`NO_PROXY`）与 `FASTEMBED_CACHE_PATH` 在首次加载模型时惰性设置，而非导入时。使用 hf-mirror.com。
- **入库流水线**：`sidecar/ingest_pipeline.py` 编排；阶段实现在 `sidecar/ingest_stages.py`（`IngestCtx`）。测试 patch 仍打在 `sidecar.ingest_pipeline.*`（阶段函数运行时从该模块取名）。
- **`IGNORED_DIRS`**（`constants.py`）：小写匹配集合 `{"ai", "noteai", ".noteai", ".NoteAI", "wiki", "ai wiki", "ai-wiki", "ai_wiki", "aiwiki"}`。
- **WIKI.md 操作**：生产读写走 `sidecar/wiki_utils.py`（语义卡注入、综述开关等）；底层 CRUD/同步走 `utils/wiki_store.py` → `utils/wiki/{parse,crud,sync}.py`。测试与内部模块可直接 import store。
- **凭据存储**：环境变量为只读覆盖；持久化的 API key、云密码与 token 以**明文**文件（0600）存放于 `SYSTEM_APP_DATA_DIR/credentials/`。不要使用 macOS Keychain 或其他系统钥匙串。此前 Fernet 加密密钥绑定 hostname，hostname 变更后凭据静默失效，已改为明文（2026-09-20，用户决策）。
- **命题验证**：已随 C2b 去掉命题层；语义工作台只留实体/概念。
- **归档目录**（`docs/archive/`）：一次性迁移脚本（`docs/archive/scripts/`）与过期的分析文档统一归档于此，ruff/mypy 已排除该目录。
- **RAG 端点**除 LLM 信号量外无额外速率限制。

## 6. 项目记忆

- **`webui/js/`**：TypeScript 源码，esbuild 打包（`scripts/build-webui.mjs` → `webui/dist/`）；模块以 IIFE 挂载 `window.*`，无虚拟 DOM。状态在 `window.AppState` 与 `window.state`。`main.mjs` 是打包入口，经动态 import 控制模块加载顺序；`tsc --noEmit`（`webui/js/tsconfig.json`）做类型检查。
- **右侧检查器**（`webui/js/inspector.ts`）：AI/CLI/属性/反向链接/语义 多 Tab 面板；笔记的语义参数（实体/概念/相关）在「语义」Tab 中展示（命题层已随 C2b 移除），点击实体/概念经 `SemanticWorkbenchModule.openObject` 打开工作台详情。
- **Tauri sidecar**：配置在 `src-tauri/tauri.conf.json`。Python 二进制通过 `python/main.py` → `sidecar.server.main()` 解析。
- **测试覆盖**：111 个单元测试模块 + 2 个集成测试模块（含 `tests/integration/test_sidecar_contracts.py`）；发布前运行 `uv run pytest`。
- **Prompts**：`prompts/yaml/*.yaml` 是单一事实来源；`prompts/__init__.py` 经 `prompts/loader.py` 在导入时解析常量。
- **RAG 离线评测**：`scripts/rag_eval.py --fixture <yaml> --workspace <path>` 跑真实检索并输出 recall@k / MRR / 命中率；`--json-out` 存报告，`--baseline <report.json>` 与基线对比（默认允许下降 0.05，`--max-drop` 可调），`--min-recall` / `--min-mrr` / `--min-hit-rate` 卡绝对下限，任一不达标 exit 1。fixture 样例见 `tests/fixtures/rag_eval_queries.example.yaml`；`--check` 只校验结构（配合 `--workspace` 还会校验 gold 路径是否仍存在，CI 走这一步）。
- **语义图谱导出**：`export_semantic_graph` RPC 把前端快照写入工作区 `graph-exports/`（SVG / PNG），只写导出目录，不触碰 `Notes/` 与语义库。
- **Sidecar Python**：开发使用项目 `.venv`；发布包不内嵌 `.venv`。`scripts/bundle_sidecar_python.sh` 把无 `__pycache__` 的 Python 包暂存到 `src-tauri/resources/release/`，运行时用 `NOTEAI_PYTHON`、附近项目 `.venv` 或系统 `python3`。
- **`rag_enabled`**：默认 `True`（`config/app_config.py`）；关闭时拒绝对话与索引构建（无 classic 检索伪装 RAG）。全文搜索仍走 `utils/fulltext_index.py`（情报搜索等）。

---

## 7. 产品行为规范

- **链接索引**（`utils/link_indexer.py` 门面，实现在 `utils/links/{persist,discover,actions}.py`，存储于 `workspace/.links.json`）：保存触发的 `discover_cross_refs_for_file(use_llm=False)` 只产生「正文提及标题 / 对方摘要提及标题 / 共享实体概念」三类真实引用，先写成 `pending`，随后由收件箱全自动处理（`python/sidecar/pending_automation.py`，配置 `pending_auto_enabled` 默认开）批量确认；合并重复笔记与合并主题仍保留人工确认；**综述页不参与链接图**（`utils/links/persist.py:_is_survey_note`：文件名以「综述」结尾 **或** frontmatter `type: survey`，两条判据任一命中即剔除），它既不作来源也不进候选池，与 README 同级处理；**禁止**再引入「共享标签 / 语义相关 / 邻居传播 / 同主题」等对称弱启发式（曾导致 92% 链接双向爆炸；对应的 `_vector_search_candidates` / `_one_hop_neighbors` 生成器已作为死代码删除，别再挂回链路上）。语义共享建议的门槛是 `_SEMANTIC_SHARE_MIN = 6`（`utils/links/discover.py`）——3~5 这一档曾占用户待确认积压的 65%（1636 条已批量丢弃），**不要**再调低。两个全库治理接口 `backfill_semantic_bidirectional` / `purge_weak_links` 已于 2026-09-26 下线（Python 路由、Rust 白名单与 `DESTRUCTIVE_METHODS`、`api.ts` 封装全部移除）：前者只补「两侧都零边」的文档对、且一产出就是双份 pending，后者只对已绝迹的弱启发式 reason 生效，对真实工作区空转——**不要**再接回，历史弱链接爆炸的一次清洗已由其备份 `.links.json.bak`（16236→2533）证明完成。
- **综述写作规则**（硬化于 `prompts/yaml/cascade.yaml` 的 `CASCADE_SURVEY_NEW_PROMPT`/`CASCADE_SURVEY_UPDATE_PROMPT`）：综述定位为**简略概括而非复述**——每个知识点用 1-3 句讲清核心结论；完整代码、长表格、逐步操作等深度内容一律不写入综述，用「详见：文件名.md」替代；篇幅约为原始笔记总量的 10%-30%。修改综述提示词或撰写综述时须遵守此原则。
- **问答**：`question_shape.py` 启发式分型（定义 / 讲解 / 对比 / 缺口）；检索到的主题综述进入 `【讲解骨架】`，不得作为 `[n]` 引用。Notes 才进 `【可引用原文】`。产品赌注见 `documents/PRD.md` v4.4。
- NoteAI 内置 AI 功能（自动分类、标签提取、知识问答、综述生成、主题存储格式、两层记忆体系等）的产品行为规范见 [documents/PRD.md](documents/PRD.md) 第 12 章「通用 AI 行为规范」。编码代理修改仓库时无需加载该章节；仅当改动涉及这些产品行为时才查阅。

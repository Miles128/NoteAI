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
uv run pytest                     # 运行全部测试（当前 139 单元 + 2 集成测试模块；CI 另带 --cov 覆盖率门禁）
uv run pytest --cov --cov-report=term  # CI 同款覆盖率门禁路径（fail_under=68，较慢）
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

**请求分流**：RAG 对话默认全部走工作区证据链路；`rag_web_search_enabled`（**默认 False**，由 设置 → 知识问答 →「联网 AI 搜索」开关显式授权开启）在开启后按 **A2 按需触发**为常规问答补联网（`web_augment.should_supplement_web`：非寒暄且满足 强时效词 / 缺口题型 `gap` / 无可引原文 / 本地原文最高 `score` < `hyde_threshold`；本地命中良好时零网页抓取、原生也不声明 `tools`）——DeepSeek 官方 API（`api.deepseek.com` + `rag_config._DEEPSEEK_SERVER_SEARCH_MODELS` 白名单：`deepseek-flash` 及实测兼容别名 `deepseek-chat`/`deepseek-reasoner`/`deepseek-v4-flash`/`deepseek-v4-flash-vision-exp`；`deepseek-v4-pro` 实测不支持）优先使用服务端 `deepseek_web_search` 工具并把 `annotations` 转为正文 `[n]` 网页引用，其他 provider/模型回退客户端抓取（设置开关描述已写明原生与回退条件）；开关关闭时常规问答不发网页搜索请求、不声明联网工具；划词显式覆盖（`selection_route` = web，用户单次主动指令）时走联网回答；CLI Agent 桥接（`cli_agent_runner.py` + `cli_agent/`）将文件操作指令转交外部 CLI Agent 执行。
- **CLI Agent 安全边界（D3+D1+G5）**：`env.resolve_workspace_within_vault` 限制 CLI `workspace_path` 在当前工作区内（同步拒绝越界/symlink 逃逸）；`cli_agent/sandbox.py` 在 macOS 用 `sandbox-exec -p` 给 Kimi/Gemini/OpenCode 包 Seatbelt 写沙箱（Codex 原生沙箱跳过），不可用时 `sandbox_enforced=False` 并由前端 `cli-agent.ts` 显示 `cliAgent.sandboxDegradedNotice`；OpenCode prompt 的 `{path_example}` 由 `OpenCodeAgent._example_note_path` 动态生成，禁写个人目录示例。

**RAG 流程**（`python/sidecar/rag/`，顺序以 `retriever.py:retrieve` 为准，勿照旧文档以为 HyDE 必先跑或先精排再 MMR）：query 向量化 → zvec 混合检索（`rag_dense_weight` 默认 0.7 + FTS 稀疏；稀疏侧用 zvec 内置 FTS + jieba 分词，实现见 `index_fts.py`，词法与向量共存于同一个 collection，无独立 bm25s 索引）→ 若带 `current_file` 合并当前笔记最佳候选（不特权保送）→ 可选并行补 LightRAG（`rag_lightrag_mode` 默认 `off`）与图谱扩展（`rag_semantic_expand` 默认 False）候选 → **仅当初检弱/无结果**（无候选或 top score < `rag_hyde_threshold` 默认 0.33 且 `rag_hyde_enabled`）才触发 HyDE 改写补检索 → 候选截断（MMR cap 10）→ MMR 去重（本地 `retrieval_policy.mmr_select`）→ fastembed `TextCrossEncoder` 精排（`Xenova/bge-reranker-base` INT8 ONNX，无 torch，`rag_rerank_enabled` 默认开）→ 动态 top_k 与上下文扩展（`context_expand.py`）→ 题型分流（`question_shape.py`）与证据组装（综述只进【讲解骨架】不作 `[n]`；Notes 进【可引用原文】编 `[1..N]`；对象/关系/路径用独立 `O1`/`R1`/`P1` 编号）→ 非划词且 `rag_web_search_enabled`（默认 False）且 `should_supplement_web` 判定需联网（A2）时才并入联网补充证据（先本地检索判定，需要联网才在检索后启动客户端抓取或声明原生工具；客户端抓取受 `rag_web_search_timeout_seconds` 默认 3.5s 预算约束、HTTP 超时按剩余预算夹取并在结束/超时时用 `cancel_event` 取消剩余后台抓取；DeepSeek 白名单模型走原生 `deepseek_web_search` 工具）→ LLM 流式输出（句级/方面级引用标注：本地句末手写 `[n]`、通用知识补充注明不挂编号；DeepSeek 原生网页引用由服务端 `annotations` 按码点区间精确插入且流式收集做幂等合并；最后输出行首 `SUGGESTIONS_JSON` 哨兵行，`RagChatChunkBatcher(hold_sentinel=True)` 流式扣留行首哨兵前缀防 UI 闪现（误匹配即放、flush 保底放出未确认尾），`raw_decode` 解析支持追问含方括号，`rag_chat_done` 前经 `chat_support.renumber_cited_subset` 在剥离哨兵后的正文上筛出实际引用，并把数字编号按首现顺序对最终子集单次正则映射连续重编为 `[1..K]`（防互换串号；`O1` 等保持原形式；追问里同步映射、未引旧号去除），返回的 `answer` 与 `citations[].index` 同步一致；前端正文角标与来源卡片用「笔记/网页/对象」徽标与配色区分来源边界、多类来源并存时按类分节（分节不重编号），跳过代码块内的 `[n]`）。Embedding 为 `BAAI/bge-small-zh-v1.5`（512 维，fastembed）。LightRAG 索引按工作区存于 `.noteai/lightrag`，需 `scripts/lightrag_ingest.py` 显式建库，未装/未建库/失败时降级普通 RAG。检索结果有 5 分钟 TTL 缓存（`config_handler` 保存 RAG 参数时 `clear_query_cache`）。


**PDF 导入（仅文字层，不做 OCR）**：`modules/pdf_markdown.py` + `file_converter.PDFConverter` 用 `pdfplumber`（MIT，`ingest` extra 惰性导入）提取内嵌文字层与线框表格转 GFM Markdown；**严禁引入 OCR/视觉识别或 AGPL 的 PyMuPDF**；`_post_process` 不走 `clean_text`（它会压掉换行）；整本无文字层抛 `ScannedPdfError` → `convert_failures` → Inbox `convert_fail`，不在 `Notes/` 写空白笔记；预览 `FilePreviewer._preview_pdf` 返回 `type='docx', content_kind='markdown'` 走只读 Markdown 渲染（不恢复 pdf.js）。**问答存档防回音壁（E3a）**：「存为笔记」走 `create_note_from_draft`（`archive_qa=True`）写入 `Notes/知识问答/`，frontmatter 带 `type: qa_archive`/`origin: assistant`，由 `python/sidecar/rag/qa_archive.py` 统一标识与组装；`chunker` 标 `doc_kind='qa_archive'`，`retriever` 默认 `include_qa_archive=False` 排除（缓存键含该标志），显式 `include_qa_archive=True` 才包含。**三层知识架构**：`Notes/`（原始 Markdown，不可变来源）→ `wiki/`（AI 编译的结构化知识）→ `Raw/`（原始 DOCX/PPTX 归档）。配置项 `ABSTRACT_FOLDER = "wiki"`。

**书籍层**（`python/sidecar/books/`）：`books/{book_id}/book.json` + `chapters/*.md` 是成品书稿，与 `Notes/`、`wiki/`、`Raw/` 同级（`config.BOOKS_FOLDER = "books"`）。流水线为大纲 → 逐章生成 → 自动审校 → 人工确认发布，支持书内问答与 Markdown 导出。`books/` 必须全局排除在文件监听、自动分类、链接发现、综述生成与 RAG 素材索引之外（`server.py` 的 watcher 过滤 + `books/materials.py` 只读 note/survey 素材），避免书稿被二次入库形成自引用循环。

## 4. 关键约定

- **Config**：单例 `config` 在 `config/app_config.py` 导入时加载。不要直接实例化 `AppConfig`，使用 `from config import config` 或 `from config.settings import config`。工作区路径通过 `config/workspace_state.py` 持久化；运行时值是 `config.workspace_path`。默认 LLM 配置为 `api_base="https://api.deepseek.com"`、`model_name="deepseek-flash"`（首启预填与 `config_handler`/`llm_utils` 缺省值一致），用户已保存配置或 `NOTEAI_*` 环境变量优先。
- **Frontmatter**：规范解析器是 `utils/text_utils.parse_frontmatter(text)` → `(meta_dict, body_str)`。handler 中应使用 `self._parse_frontmatter()` 或直接导入，避免手写正则。
- **LLM 调用**：统一走 `utils/llm_utils`。`_LLM_SEMAPHORE = Semaphore(4)` 限制并发；`call_llm_raw()` 使用 `_retry_with_backoff()` 对限流指数退避。同步与流式变体都遵守信号量。输入 prompt 通过 `_clamp_prompt_text()` 截断到 `config.max_context_tokens`。
- **LLM 槽位归属**：`Semaphore` 不可重入，**一次逻辑调用只能取一个槽位**。`_retry_with_backoff()` 是流式路径的槽位持有者，`_run_stream_with_timeout()` 因此必须传 `slot_held=True`（历史上漏传，导致一次流式调用占两个槽位、有效并发减半）。自行调用 `_run_stream_with_timeout()` 的路径（如 `rewrite_with_llm_stream`）用默认的 `slot_held=False` 自行取还。超时分支由调用线程兜底 `slot.return_slot()`，`_LLMSlot` 保证旧线程的 `finally` 不会重复归还——**不要**改回「只由后台线程归还」。
- **文件写入**：用户可见内容（笔记正文、WIKI.md、`schema.md`、`project_rules.md`、配置 JSON）一律走 `utils/atomic_write.atomic_write_text()`，不要用裸 `write_text()` / `open(...,'w')`。`mode=None` 时会继承已有文件的权限位，新文件为 0600。纯运行时状态 JSON 可继续用 `temp + replace`。
- **Chunk ID**：`hashlib.sha256(f"{file_path}::{section_title or ''}::{content[:100]}".encode()).hexdigest()[:16]`，位于 `chunker.py:268`。注意 `section_title` 可能为 `None`；chunk 同时记录 `start_line` / `end_line` 供引用回溯。
- **线程安全**：`SidecarServer` 自身只持有 `_stdout_lock`（stdout 写入）与 `_running_tasks_lock`（`_running_tasks` 去重集合）；watcher 生命周期、防抖、自动转换的锁在 `WorkspaceWatcher` 上（分别是 `_lock`、`_debounce_lock`、`_auto_convert_lock`，访问时走 `self.watcher` / 对应内部锁，不要在 server 上找 `_watcher_debounce_lock` 属性）。`_cache` 是 TTLCache，无独立锁。RAG 对话按会话串行（`rag_handler.py` 的 `SessionGate`），不同会话可并行。历史上的 `_cache_lock` / `_link_discovery_lock` / `_rag_chat_lock` 均不存在（前两者从未被 `with` 使用，已删），不要照旧文档添加。
- **文件监听**：watchdog 监听工作区；变更发射防抖为 **5 秒**（`workspace_watcher._DEBOUNCE_SECONDS = 5.0`，以代码为准）；监听后缀集合 `WATCHED_WORKSPACE_SUFFIXES = {".md", ".txt", ".pdf", ".docx", ".pptx", ".html", ".doc", ".ppt"}`（不含 `.htm`，含 `.pdf`）；排除以 `.` 开头的路径段、`IGNORED_DIRS`（含 `.noteai`）、`books/` 以及 `wiki/`。
- **语义关系类型**：13 类定义在 `python/sidecar/semantic/relation_types.py` 是单一事实源（`RELATION_TYPES` 及派生集合），抽取提示词、落库校验、查询闸门与 RAG 证据通道都从这里取集合，禁止另处写死字符串。**当前实际有写入来源的只有 9 类**：8 类 LLM 抽取关系（`LLM_RELATION_TYPES`）+ 规则边 `MENTIONED_IN`（`store_object_relations.py` 按文档重建，source=对象、target=文档 ID，`block_id=NULL`）；4 个 `manual` 类型 `SAME_AS`/`COMPARES_WITH`/`CONTRADICTS`/`SUPPORTS` 只有枚举与查询闸门定义、生产代码无创建入口（`entity_merge.py` 合并时直接改写边端点，不写 `SAME_AS` 边）。负责人已拍板 G1（2026-12-24）：保留 13 类、不改 `relation_types.py` 与 13 类数量约束代码，不做 R1 收敛 9 类也不补写 R2 入口；关系类型集合的后续变化由已落地的关系整合消化引擎（`python/sidecar/semantic/relation_digest.py`）按元数据自动承接，不要随手往枚举里塞新字符串或删现有 manual 枚举。
- **工作区路径**：始终使用 `config.workspace_path`，禁止硬编码。`scripts/` 中的脚本如需导入项目模块，先执行 `sys.path.insert(0, str(Path(__file__).parent.parent))`，再从 `config.settings` 导入。
- **RPC 超时单源**：`config/rpc_timeouts.json` 是 RPC ack 超时秒数的唯一事实源（`default_timeout_secs` + `method_timeouts`），Rust `rpc.rs` 用 `include_str!` 编译读取，不再在 Rust 手写 `match` 魔法数字；`sync_rpc_whitelist.py` 与 pytest 校验键名必须对应已注册 Python 方法。长任务优先后台线程立即 ack + 事件流；必须在 RPC worker 内同步阻塞的长调用（如 `llm_rewrite_stream`、`uninstall_component`、`save_api_config`）必须标 `slow=True` 投慢池并保证 Rust 超时大于 Python 侧最坏耗时（`llm_rewrite_stream` 210s、`uninstall_component` 330s）。
- **RPC 契约声明表与代码生成（I1 阶段 2，已落地）**：`config/rpc_contract.json` 是 RPC 方法元数据的单一事实源（`slow`/`write`/`frontend`/`params_model`/可选 `ts` 包装签名）；`python3 scripts/sync_rpc_whitelist.py` 校验声明表 ↔ Python 注册 ↔ `api.ts` ↔ `rpc_schemas.py` 模型并检查生成物是否最新，`--fix` 由声明表重写 Rust `ALLOWED_PYTHON_METHODS` 与 `webui/js/rpc-types.generated.d.ts`。新增/修改 RPC：先改声明表并补 `rpc_schemas.py` 模型/注册 `params_model`，再跑 `--fix`；生成文件（`rpc-types.generated.d.ts`）禁止手改；`globals.d.ts` 的 `WindowApi extends RpcTypedApi`，已生成的方法不要重复手写声明。脚本必须保持纯 stdlib（CI `rpc-contract` 用 `--no-project` 跑），不得 import pydantic 或项目模块。
- **RPC 入参校验（I1 阶段 1）**：`RpcRouter.register(method, fn, *, slow=False, params_model=...)` 支持可选 pydantic `BaseModel` / `TypeAdapter` 入口闸门；校验失败在调用 handler 前返回 `INVALID_PARAMS`（`details.errors` 只含 `loc`/`msg`/`type`，严禁直接塞含原始 input/异常对象的 `exc.errors()` 以免 stdout JSON 序列化崩溃），通过后传**原始 `params`**（模型统一 `extra="ignore"`，新模型放 `python/sidecar/rpc_schemas.py`）。`scripts/sync_rpc_whitelist.py` 必须保持纯 stdlib（CI `rpc-contract` 用 `--no-project` 跑），不得 import pydantic 或项目模块。
- **`answer_with_rag` 拆分结构（I3）**：`python/sidecar/rag/chat_answer.py` 已拆为薄编排 `answer_with_rag`（~113 行，测试锁 `<150` 行）+ `build_rag_context_blocks`（纯函数返回 `ContextBlocks`）+ `augment_web_evidence` + `run_rag_llm_stream`（另 `_collect_object_and_relations`/`_collect_topic_overview`）。修改时保持 `retriever.retrieve` 与 `call_llm_raw_stream` 在函数体内延迟导入（测试 patch 源模块属性）、`fetch_web_sources`/`_start_web_search`/`degrade_stats` 走模块全局引用，禁止在模块顶层提前 `from ... import retrieve/call_llm_raw_stream` 固化引用。
- **关系整合消化（已落地，`python/sidecar/semantic/relation_digest.py`）**：保留 `relation_types.py` 13 类不动；引擎只从 `relation_types.py` 导出的 `RELATION_TYPE_CODES`/`SYMMETRIC_RELATION_TYPES`/`PENDING_RELATION_TYPES` 运行时读取类型集合，**模块源码禁止写任何具体关系类型代码字符串**（`test_relation_digest.py` AST 测试锁定），未来类型集合变化自动进入处理。人工确认/驳回/挂起经 `update_relation_status` 持久化到 `relation_decisions`（块键 + 规范三元组），块重抽 `save_block_extraction` 与实体/同名合并必须回放或 `remap_decisions_for_merge`（修复重抽丢人工驳回缺陷）；自动消化只吸收到已有 active 三元组或跨 ≥`relation_digest_min_documents`（默认 2）独立文档且达置信下限的 `pending` 类型边，跳过人工挂起，其余留人工审阅。自动挂载点：`compiler.compile_semantic_batch` 抽取后物化前、`retry_failed_blocks` 后、`pending_items.run_pending_cleanups_if_due` 后台节流（`relation_digest_enabled` 默认 True）。手动 RPC `digest_semantic_relations`（`slow=True`、120s 超时、`RelationDigestParams` 支持 `dry_run` SAVEPOINT 回滚）。**查询闸门**：`rejected` 边在 `graph_data`/`detail`/`object_wiki`/`workbench` 四处统一排除（勿回退成不过滤）。`entity_merge` 清理边时只能限定 `only_object_ids={keeper}` 范围，禁止顺手清掉无关自环边（`test_entity_merge_preserves_unrelated_self_relations...` 锁定）。
- **提示词单源细则**：`prompts/yaml/*.yaml` 迁移或修改 prompt 时，用 `|-`（去尾换行）或 `|`（保留一个尾换行）精确控制结尾空白；模板里若含 JSON 字面量大括号，`str.format()` 模板中须写成双大括号 `{{ }}`，并在 `test_prompts_yaml_contract.py` 用逐字相等断言守护。CLI 外部 agent 的边界模板也在 `cli_agent.yaml`。

## 5. 关键陷阱

- **RAG 可选通道降级**：LightRAG 召回/空闲同步、图谱扩展、HyDE、语义对象/关系/路径/主题全景注入、主题锚定、索引查询、精排加载、联网搜索（客户端抓取失败或超时）统一调用 `sidecar/rag/degrade_stats.record(channel, error)`，计数经 `rag_index_status.degraded_stats` 暴露。单条回答的降级提示读 `retrieval_debug["degraded"]`（`assistant.ts` 的 `channelNames` 负责映射展示；联网搜索由 `chat_answer._mark_web_search_degraded` 写入）。新增可选通道要同时补 `CHANNELS`、写入 `retrieval_debug["degraded"]`（若需单次回答提示）与前端 `channelNames` 映射，并让失败路径走 `log_exception`（保留堆栈），不要只留一行 `logger.warning` 后静默返回空。`tests/unit/test_i18n_keys.py` 会校验 `CHANNELS` 全部在前端映射内。
- **`rag/index.py:delete_by_file()`**：先查询 chunks 再删除（此前是 delete-then-query；zvec 的最终一致性可能丢失 sparse 索引条目）。
- **`rag/retriever.py:_rerank()`**：不再用 `rerank_score` 覆盖 `score`，两者同时保留；rerank 后排序使用 `rerank_score`。
- **`rag_chat_with_actions` RPC 已移除**：它只是 `rag_chat` 的别名。文件操作现在通过 CLI Agent 对话框完成（PRD §3.8）。内置的 `agent_runner.py` / `agent_handler.py`（6 个结构化工具）已删除。
- **`rag/index.py:hybrid_search()`**：sparse-only 命中会查询 zvec 的 body text；空 chunk 被丢弃（`filter_usable_chunks`），过期的 sparse id 被清理。
- **Embedder 模块**（`rag/embedder.py`）：HF 环境变量（`HF_ENDPOINT`、`NO_PROXY`）与 `FASTEMBED_CACHE_PATH` 在首次加载模型时惰性设置，而非导入时。使用 hf-mirror.com。
- **入库流水线**：`sidecar/ingest_pipeline.py` 编排；阶段实现在 `sidecar/ingest_stages.py`（`IngestCtx`）。测试 patch 仍打在 `sidecar.ingest_pipeline.*`（阶段函数运行时从该模块取名）。
- **`IGNORED_DIRS`**（`config/constants.py`）：全小写匹配集合 `{"ai", "noteai", ".noteai", "wiki", "ai wiki", "ai-wiki", "ai_wiki", "aiwiki"}`（共 8 项），由 `is_ignored_dir(dir_name)` 先 `.lower()` 后查集合；匹配大小写由该函数统一处理，集合内不要再放混合大小写死键。
- **WIKI.md 操作**：生产读写走 `sidecar/wiki_utils.py`（语义卡注入、综述开关等）；底层 CRUD/同步走 `utils/wiki_store.py` → `utils/wiki/{parse,crud,sync}.py`。测试与内部模块可直接 import store。
- **凭据存储**：环境变量为只读覆盖；持久化的 API key、云密码与 token 以**明文**文件（0600）存放于 `SYSTEM_APP_DATA_DIR/credentials/`。不要使用 macOS Keychain 或其他系统钥匙串。此前 Fernet 加密密钥绑定 hostname，hostname 变更后凭据静默失效，已改为明文（2026-09-20，用户决策）。
- **命题层**：已随 C2b 彻底下线（不写 Claim/Evidence 表，SQLite 也不再有这两张表）。语义工作台当前只有 3 个真实分类：`objects`（实体与概念，列表栏内可切实体/概念二级）、`quality`（实体质量）、`links`（双向链接）；旧 localStorage 里的 `claims`/`conflicts`/`brief` 等已下线分类值会被前端过滤。
- **归档目录**（`docs/archive/`）：一次性迁移脚本（`docs/archive/scripts/`）与过期的分析文档统一归档于此，ruff/mypy 已排除该目录。
- **RAG 端点**除 LLM 信号量外无额外速率限制。错误冷却文件 `.noteai/rag_index/error_state.json` 已按 E1 分级（提案 E1 已落地）：**仅 HTTP 401/403、配额/余额或明确鉴权失败写 60s 冷却**（`RagHandler._AUTH_COOLDOWN_SECONDS = 60`）；网络超时、连接重置、5xx、429 限流与本地检索异常不写全局冷却；冷却带 `fp`（`api_base + model_name + api_key 摘要` 哈希），改 Key/Base/模型或 60s 到期立即失效（旧无 `fp` 文件自动清理）；前端冷却错误带「立即重试」按钮（`force_retry: true` 跳过并删除冷却）。`rag_error_cooldown_seconds` 字段仅为配置兼容保留。
- **AI 改写链路（`llm_rewrite`）**：`llm_rewrite_stream` 只把去掉 frontmatter 的 `body` 送 `LLM_REWRITE_PROMPT`，prompt 明确要求**不输出 YAML frontmatter**（元数据由系统合并）；`llm_rewrite_apply` 必须再对 `rewritten_text` 调 `parse_frontmatter` 剥离模型可能带出的 frontmatter，并用 `write_frontmatter(meta or None, rewritten_body)` 合并磁盘最新 `fm`（禁止手拼 `yaml.dump` 导致 `---\n{}\n---` 或双 frontmatter），返回 `content` 供前端同步 `TiptapEditor.originalContent`。`read_file_raw` 的 `content` 是 **base64**（前端用 `window.b64DecodeUtf8` 解码，diff 左栏还需剥掉 frontmatter 再与纯正文对比）。
- **i18n 键门禁**：`window.t` / `_tr` 调用找不到键时原样返回键字符串（`i18n.ts`）。新增 `window.t('a.b')` / `_tr('a.b', ...)` 字面量键或 `data-i18n*` 属性键，必须同时写进 `webui/locales/zh-CN.json` 和 `en.json`（中英文扁平键集合必须相等），`tests/unit/test_i18n_keys.py` 在 CI 强制；禁止把 HTML 片段当文案交给自动 i18n 替换（曾把 `<div class="tiptap-deferred-mount">` 替换成截断伪键）。`set -e` 脚本里做信息型 `grep` 检查记得加 `|| true`，避免无匹配返回码 1 中断构建/测试链。

## 6. 项目记忆

- **CSS 治理（I4，已落地）**：组件样式写进对应组件 CSS（`pending.css`/`home.css`/`settings.css`/`assistant.css`/`inspector.css`/`components.css` 等），`layout.css` 只保留外壳布局（顶栏/状态栏/侧栏/分栏/面板显隐与宽度）；跨组件公共几何优先 CSS 变量或组件 CSS 共享规则，禁止新增跨组件逗号大规则与重复选择器（当前跨文件重复选择器为 0）。修改 `webui/css/` 后必须跑 `npm run css:check`（无头 Chrome 采样 1440×900 与 600×900 两视口的 `getComputedStyle` 并与 `tests/fixtures/css_style_baseline*.json.gz` 比对，零差异才通过；确需刷新基线仅限显式 `node scripts/css-style-snapshot.mjs --width <w> --height <h> --update --baseline <file>`）；`tests/unit/test_css_style_regression.py` 在 macOS + Chrome 环境自动执行该门禁，无 Chrome 或非 macOS（字体度量不同）时 skip。
- **`webui/js/`**：TypeScript 源码，esbuild 打包（`scripts/build-webui.mjs` → `webui/dist/`）；模块以 IIFE 挂载 `window.*`，无虚拟 DOM。状态在 `window.AppState` 与 `window.state`。`main.mjs` 是打包入口，经动态 import 控制模块加载顺序；`tsc --noEmit`（`webui/js/tsconfig.json`）做类型检查。
- **右侧检查器**（`webui/js/inspector.ts` + `webui/index.html`）：DOM 上是 **3 个物理 Tab**（`data-inspector-tab`）：`ai`（AI 对话，面板内部切换「知识库问答 / CLI Agent」子模式）、`properties`（文件属性，含 `tags` 标签 chip 展示与行内编辑，走 `save_file_content` 的 `frontmatter_patch`）、`relations`（上半区反向链接，下半区「语义」区块展示当前笔记的实体/概念/关系三元组）。点击语义 chip 经 `SemanticWorkbenchModule.openObject(kind, id)` 打开工作台详情；关系两端 kind 以后端 `note_semantic_context` 返回的 `source_kind`/`target_kind` 为准，禁止再写死 entity→concept。
- **Tauri sidecar**：配置在 `src-tauri/tauri.conf.json`。Python 二进制通过 `python/main.py` → `sidecar.server.main()` 解析。
- **回答阶段评测与自修复**（`python/sidecar/rag/answer_trace.py` / `answer_eval.py` / `answer_judge.py` / `answer_feedback.py` / `answer_repair.py` / `answer_critic.py`）：RAG 对话结束时 `_finish_chat` 把回答轨迹（含 `context`、`prompt_version`=prompts/yaml 指纹、citations、degraded）追加到 `<工作区>/.noteai/answer_eval/traces.jsonl`，`rag_chat_done` 返回 `trace_id`（chat_store messages 表 `trace_id` 列持久化）。`scripts/answer_eval.py` 跑确定性检查（引用越界/连续/未引用/顺序、哨兵泄漏、综述被引用、联网降级仍引网页）与可选 `--judge`（prompt 在 `prompts/yaml/answer_eval.yaml`，模型可用 `answer_eval_judge_model` 与回答模型解耦）和 `--calibrate`（用 `feedback.jsonl` 人工评分算 kappa/Spearman，要求 n≥20 且 kappa≥0.6）。人工反馈走 `answer_feedback_submit/list` RPC（落 `<工作区>/.noteai/answer_eval/feedback.jsonl`，标签/关键词归因到 answer_stage/retrieval_stage/data_gap/model_limit），前端回答工具栏有 👍/👎 与建议输入。修复闭环：`answer_repair.py` / `scripts/answer_repair.py` / `answer_repair_propose|list|decide` RPC 只对回答阶段可修且 ≥2 条独立 trace 的失败簇生成 LLM 提案写入 `repair_proposals.jsonl`，**只出提案不自动改 prompts/yaml**，人工审批（approved/rejected/applied/dismissed）。在线 critic（`answer_critic.py`）默认关闭（`answer_eval_critic_enabled`，设置页「回答自动局部修复」），仅对确定性违规做一次局部重写，超时/低置信/引入新引用/未改善均放行原答案，轨迹记 `critic_applied`。
- **测试覆盖**：当前 139 个单元测试模块（`tests/unit/test_*.py`）+ 2 个集成测试模块（`tests/integration/test_*.py`）。CI `python-test` 跑 `pytest --cov --cov-report=term` 并执行 `pyproject.toml` 的覆盖率下限（`fail_under=68`，I5 后实测总覆盖率约 74%）；本地日常 `uv run pytest` 不带 `--cov`（视 HF 模型缓存状态约 35–175s，`test_clear_storage_models_and_index` 重置 dense 模型后会触发后续用例重载模型），切勿把 `--cov` 放进 `addopts` 导致单跑部分文件误触全库下限。新增 RPC/契约/i18n 键/超时预算都有对应自动校验（见 §4/§5）。
- **语义星云图模块拆分（I2 K2）**：`webui/js/semantic-graph.ts` 只是薄协调器（~154 行，测试锁 `<300` 行，负责数据加载/模式启停与 `window.*` 挂载）；共享 `interface`、常量与可变状态袋 `_sg` 在 `semantic-graph-renderer.ts`（D3 绘制），交互在 `semantic-graph-interactions.ts`，工具栏/筛选/导出/待确认面板在 `semantic-graph-toolbar.ts`。改状态字段读写 `_sg.<field>`（禁止在别的模块顶层重绑导入或另起同名状态变量），跨模块函数经 ES 命名 import（`export function`），类型用 `import type`。
- **Prompts**：`prompts/yaml/*.yaml` 是单一事实来源；`prompts/__init__.py` 经 `prompts/loader.py` 在导入时解析常量。
- **RAG 离线评测**：`scripts/rag_eval.py --fixture <yaml> --workspace <path>` 跑真实检索并输出 recall@k / MRR / 命中率；`--json-out` 存报告，`--baseline <report.json>` 与基线对比（默认允许下降 0.05，`--max-drop` 可调），`--min-recall` / `--min-mrr` / `--min-hit-rate` 卡绝对下限，任一不达标 exit 1。fixture 样例见 `tests/fixtures/rag_eval_queries.example.yaml`；`--check` 只校验结构（配合 `--workspace` 还会校验 gold 路径是否仍存在，CI 走这一步）。
- **语义图谱导出**：`export_semantic_graph` RPC 把前端快照写入工作区 `graph-exports/`（SVG / PNG），只写导出目录，不触碰 `Notes/` 与语义库。
- **Sidecar Python 与 macOS 安装包**（2026-12-24 修复并实测通过）：
  - 开发态 `cargo tauri dev`：`find_python` 优先用仓库 `.venv`（按编译期 `CARGO_MANIFEST_DIR` 向上找，支持全局 `CARGO_TARGET_DIR`），`resolve_sidecar_script` 优先用源码 `python/main.py`（改 `.py` 重启 sidecar 即生效）；`beforeDevCommand` 末尾仍会跑 `NOTEAI_SKIP_BUNDLE_SMOKE=1 bash scripts/bundle_sidecar_python.sh` 只是为了给 Tauri 资源遍历器备好暂存目录，开发运行时不跑那份副本。
  - 发布暂存与瘦身（2026-12-24 H 瘦身落地）：`scripts/bundle_sidecar_python.sh` 把 `.venv` 拷成自包含运行时（合并 stdlib、修正 `pyvenv.cfg` 与 `bin/python*` 链接），剔除 `__editable__*`、`noteai-*.dist-info`、断链、开发工具包与 `config/config.json`，再平铺拷入 `main.py`、`sidecar/`、`config/`、`modules/`、`prompts/`、`utils/`。`PYPRUNE` 安全裁剪：stdlib `test`/`idlelib`/`tkinter` 等、开发包（pip/pytest/ruff/mypy/ast_serialize 及孤儿 `py.py`）+ **被删开发包 `RECORD` 顶层条目减去保留包 `RECORD` 顶层条目**的孤儿文件差集（mypy 的 40MB `<hash>__mypyc.so` 由此清掉）、包内 `tests/` 与 `__pycache__`（保留 `numpy/testing` 与所有 `*.dist-info`）、`*.pyi`（保留 `py.typed`）、`jieba/lac_small`（无 paddle 依赖、代码从不调用 `enable_paddle`）。**教训**：禁止按文件名一刀切删 `*__mypyc*.so`——`charset_normalizer` 和 `chardet` 的 mypyc 运行时也是这种命名，误删会让 `pdfminer`/`requests` 崩。冒烟 `smoke_sidecar_bundle.py` 用 `-B` + `PYTHONDONTWRITEBYTECODE=1`（防把 `.pyc` 烤进安装包），并断言 `pdfplumber`/`pdfminer`/cmap 资源 ≥100 个/`jieba.lcut` 正常；脚本末尾在冒烟后再清一次 `__pycache__`/`.pyc`。实测同代码受控对比：暂存 sidecar **340.78→267.95 MiB**，`.app` **353.02→279.54 MiB**，DMG **137.59→106.53 MiB**（详见提案 H）。
  - 打包与运行：`tauri.conf.json` `identifier` 为 `app.noteai.desktop`（用户拍板短期内不对外分发：不做公证/Win-Linux，只消 `.app` 后缀警告并瘦身；后端数据目录硬编码 `~/Library/Application Support/NoteAI` 与 Keychain 服务名 `"NoteAI"` 均不随 identifier 变）。`bundle.resources` 是 Map `{"resources/sidecar-python": "sidecar-python"}`，最终精确落在 `NoteAI.app/Contents/Resources/sidecar-python/`。Rust 侧 `python_ok` 校验 `Python >= 3.12` 且 `import openai`；打包态注入 `NOTEAI_BUNDLED_RUNTIME=1`，此时 `PROJECT_CONFIG_PATH` 写到用户目录 `SYSTEM_APP_DATA_DIR/config.json`（不写 `.app` 内破坏签名/只读），`package_manager` 拒绝卸载包内依赖。主窗口关闭会先给 stdin EOF 优雅退出（800ms 后 SIGKILL 进程组）再 `app.exit(0)`。
  - 本地构建产物命令：`cargo tauri build`（`bundle.targets` 为 `["app"]`，产出 ad-hoc 签名带资源封印的 `.app`，配置 `macOS.signingIdentity: "-"`、`hardenedRuntime: false`），随后执行 `bash scripts/build_macos_dmg.sh` 产出 DMG（脚本用 `hdiutil create` 直接压盘并 `hdiutil verify`，**不要**去跑裸 `cargo tauri build --bundles dmg` 的 `create-dmg` Finder AppleScript——非交互会话会 AppleEvent -1712 超时）。可用 `python3 scripts/smoke_sidecar_bundle.py --runtime <.app>/Contents/Resources/sidecar-python` 随时复验包内运行时。
  - 当前是 **ad-hoc 签名、未做 Developer ID 公证**：本机可直接运行，但公网浏览器下载带隔离属性会被 Gatekeeper 拦截。负责人已拍板短期内不对外分发（不做公证/公开 Release/Win-Linux，仅落地包瘦身与 identifier），历史限制分析见 PRD v4.4.20 修订说明；CI `release.yml` 已加 pytest、暂存冒烟与 `.app` 内冒烟作为发布前置门禁。
- **`rag_enabled`**：默认 `True`（`config/app_config.py`）；关闭时拒绝对话与索引构建（无 classic 检索伪装 RAG）。全文搜索仍走 `utils/fulltext_index.py`（情报搜索等）。

---

## 7. 产品行为规范

- **链接索引**（`utils/link_indexer.py` 门面，实现在 `utils/links/{persist,discover,actions}.py`，存储于 `workspace/.links.json`）：保存触发的 `discover_cross_refs_for_file(use_llm=False)` 只产生「正文提及标题 / 对方摘要提及标题 / 共享实体概念」三类真实引用，先写成 `pending`，随后由收件箱全自动处理（`python/sidecar/pending_automation.py`，配置 `pending_auto_enabled` 默认开）批量确认；合并重复笔记与合并主题候选由后台维护自动标记为已处理（不自动执行内容/目录合并），不再残留人工待办；**综述页不参与链接图**（`utils/links/persist.py:_is_survey_note`：文件名以「综述」结尾 **或** frontmatter `type: survey`，两条判据任一命中即剔除），它既不作来源也不进候选池，与 README 同级处理；**禁止**再引入「共享标签 / 语义相关 / 邻居传播 / 同主题」等对称弱启发式（曾导致 92% 链接双向爆炸；对应的 `_vector_search_candidates` / `_one_hop_neighbors` 生成器已作为死代码删除，别再挂回链路上）。语义共享建议的门槛是 `_SEMANTIC_SHARE_MIN = 6`（`utils/links/discover.py`）——3~5 这一档曾占用户待确认积压的 65%（1636 条已批量丢弃），**不要**再调低。两个全库治理接口 `backfill_semantic_bidirectional` / `purge_weak_links` 已于 2026-09-26 下线（Python 路由、Rust 白名单与 `DESTRUCTIVE_METHODS`、`api.ts` 封装全部移除）：前者只补「两侧都零边」的文档对、且一产出就是双份 pending，后者只对已绝迹的弱启发式 reason 生效，对真实工作区空转——**不要**再接回，历史弱链接爆炸的一次清洗已由其备份 `.links.json.bak`（16236→2533）证明完成。
- **链接待办与统一 Inbox 边界**：`collect_pending_items` 只产出 9 类：`topic`、`lint`、`merge_candidate`、`entity_quality`、`topic_merge_candidate`、`cascade_fail`、`convert_fail`、`semantic_materialize_fail`、`ingest`（`semantic_materialize_fail` 在 `materialize_documents` 失败时写入 `.noteai/semantic_materialize_failures.json`，由 `retry_semantic_materialize` / `dismiss_semantic_materialize_failure` 处理，成功物化自动清除）（G6 L-A 已落地：链接由后台 `pending_automation` 在 `pending_auto_enabled` 开启时自动确认、不进 Inbox，`pending.ts`/`home.ts`/`_PRIORITY` 的 `link`/`link_batch` 死分支已删并有 `test_pending_items.py` 防回归；链接查看/确认/驳回保留在语义工作台「双向链接」Tab）。`_get_all_pending` 快照本身只读 `collect_pending_items`，清理、错位阈值自动移动与自动确认在 `schedule_pending_maintenance` 启动的去重后台任务里跑，不得改回在快照 RPC 里同步全库扫描。后台 `pending_automation.auto_resolve_pending` 还自动消化错位 lint（超阈值移动、低于阈值记录保留）、重复内容 lint、重复笔记/相似主题合并候选（写入已处理状态，不改写笔记或合并主题目录）、实体质量复核，以及重试达上限的转换/综述失败自动移出队列，保证 Inbox 不长期残留待办。
- **综述写作规则**（硬化于 `prompts/yaml/cascade.yaml` 的 `CASCADE_SURVEY_NEW_PROMPT`/`CASCADE_SURVEY_UPDATE_PROMPT`）：综述定位为**简略概括而非复述**——每个知识点用 1-3 句讲清核心结论；完整代码、长表格、逐步操作等深度内容一律不写入综述，用「详见：文件名.md」替代；篇幅约为原始笔记总量的 10%-30%。修改综述提示词或撰写综述时须遵守此原则。
- **问答**：`question_shape.py` 启发式分型（定义 / 讲解 / 对比 / 缺口）；检索到的主题综述进入 `【讲解骨架】`，不得作为 `[n]` 引用。Notes 才进 `【可引用原文】`。产品赌注见 `documents/PRD.md` v4.4。
- NoteAI 内置 AI 功能（自动分类、标签提取、知识问答、综述生成、主题存储格式、两层记忆体系等）的产品行为规范见 [documents/PRD.md](documents/PRD.md) 第 12 章「通用 AI 行为规范」。编码代理修改仓库时无需加载该章节；仅当改动涉及这些产品行为时才查阅。

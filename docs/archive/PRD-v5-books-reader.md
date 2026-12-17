# NoteAI PRD v5.0 — AI 写知识书籍与 RAG 阅读器（已归档方案稿）

**版本**：v5.0 方案稿（已归档）
**日期**：2026-11-02
**状态**：已实现并并入 `documents/PRD.md` §13（v4.4）
**基线**：`documents/PRD.md` v4.2

> 说明：本文件是历史改造方案，仅供追溯。书籍模块的产品定义已并入 `documents/PRD.md` §13；本文与主 PRD 冲突时，以主 PRD 与 `AGENTS.md` 为准。

---

## 1. 产品定位

**一句话**：把资料编译成一本可读的书，并让 AI 以这本书和原始素材为证据陪你读。

产品从「AI 原生个人知识库」升级为「AI 写知识书籍 + RAG 阅读器」：

| 主线 | 目标 | 核心产出 |
|---|---|---|
| AI 写知识书籍 | 从素材自动生成结构化长书（大纲 → 章节 → 审校 → 成书） | `books/{book}/book.json` + `chapters/*.md` |
| RAG 阅读器 | 阅读时按「全书 / 当前章 / 素材」范围提问，引用可跳转 | 阅读器 UI + 书内 RAG 问答 |

**目标用户**：已经积累了一批资料，想直接得到一本成体系的书，而不是继续维护笔记和图谱的人。

**与 v4.2 的关系**：

- 保留底座：Tauri v2 + Python sidecar + JSON-RPC、Markdown、本地优先、RAG 检索、LLM 网关、采集转换。
- 改变主产物：`wiki/` 主题综述从「最终读物」降级为「写书的中间摘要」；`books/` 成为新的成品层。
- 保留素材能力：笔记、图谱、语义、CLI Agent 全部保留，收进「素材管理」二级入口，不删除。

---

## 2. 核心循环

```
采集/导入 → Notes 素材库 → AI 写书流水线 → books 书库 → RAG 阅读器
                ↑                                      │
                └────────── 证据检索 / 引用回链 ←────────┘
```

---

## 3. 已确认决策

| 项 | 决策 |
|---|---|
| 素材管理 | 保留，作为二级入口；不删除笔记、图谱、语义、CLI 等现有能力 |
| 书库目录 | `books/`（小写），位于当前工作区内 |
| 成书流程 | 全自动生成 + 人工确认；自动跑完大纲、章节、审校后停在「待确认」 |
| 导出 | 先只做 Markdown 导出；PDF/DOCX 后置 |
| 工作区 | 维持「单个活动工作区、可切换」；每本书绑定当前工作区 |
| 书内 RAG 默认范围 | 当前章 + 相邻章；阅读器可切换「全书 / 当前章 / 只看素材」 |
| 不做 | 不换 Electron、不重写 Python sidecar、不在 P0 引入 PDF/DOCX 导出、不引入跨工作区书库聚合 |

---

## 4. 术语与数据模型

### 4.1 术语

| 术语 | 定义 |
|---|---|
| 素材（Source） | `Notes/` 下的笔记，以及 `wiki/` 中由 NoteAI 生成的摘要/综述 |
| 书（Book） | 一本由 AI 编译、人工确认后发布的成体系读物 |
| 章节（Chapter） | 书的一级结构，对应一个 Markdown 文件 |
| 节（Section） | 章节内的二级结构，是生成与断点续跑的最小单位 |
| 引用（Citation） | 书中正文指向素材的可解析锚点，含文件、小节、片段 |
| 素材范围（Source Scope） | 一本书允许使用的素材集合（主题/标签/文件） |

### 4.2 目录结构

```
Workspace/
├── Raw/                      # 原始 DOCX/PPTX/PDF（不变）
├── Notes/                    # 素材笔记（不变，写书的证据源）
├── wiki/                     # 主题综述/语义物化（降级为中间层）
├── books/                    # 新增：成品书
│   └── {book-id}/
│       ├── book.json         # 书籍清单（唯一事实来源）
│       ├── chapters/
│       │   ├── 001-xxx.md
│       │   └── 002-xxx.md
│       ├── source_map.json   # 引用 → 素材文件/片段映射
│       └── assets/
└── .noteai/books/{book-id}/state.json  # 生成断点、进度、失败项
```

设计原则：

- 书稿是用户可见的 Markdown，可被外部编辑器读取，不锁进数据库。
- `book.json` 是书籍元数据与目录的唯一事实来源；章节正文以文件为准。
- 运行时状态放 `.noteai/`，避免污染书稿目录。

### 4.3 `book.json`

最小 schema：

```json
{
  "schema_version": 1,
  "id": "b_xxxxxxxx",
  "title": "……",
  "subtitle": "……",
  "status": "draft | generating | review | published | paused",
  "audience": "入门 / 进阶",
  "style": "教材体 / 手册体 / 综述体",
  "target_words": 30000,
  "source_scope": {
    "topics": ["L1 > L2"],
    "tags": [],
    "files": [],
    "use_surveys": true
  },
  "toc": [
    {
      "id": "c01",
      "title": "第一章 ……",
      "summary": "……",
      "objectives": ["……"],
      "estimated_words": 3000,
      "source_refs": ["Notes/xxx.md"],
      "status": "pending | writing | done | failed"
    }
  ],
  "created_at": "2026-11-02T10:00:00Z",
  "updated_at": "2026-11-02T10:00:00Z"
}
```

### 4.4 章节 frontmatter

```yaml
book_id: b_xxxxxxxx
chapter_id: c01
order: 1
title: 第一章 ……
status: draft | reviewed | published
source_refs: ["Notes/xxx.md"]
```

### 4.5 `source_map.json`

保存正文脚注与素材的对应关系，供阅读器悬停预览和「跳回原文」：

```json
{
  "c01": {
    "1": {
      "file_path": "Notes/xxx.md",
      "section_title": "第 3 节",
      "snippet": "……",
      "chunk_id": "……"
    }
  }
}
```

正文引用采用标准 Markdown 脚注：

```markdown
……核心结论[^1]。

[^1]: Notes/xxx.md · 第 3 节
```

### 4.6 运行时状态 `state.json`

```json
{
  "stage": "outline | writing | review",
  "status": "running | paused | failed | done",
  "progress": 0.42,
  "current_chapter": "c05",
  "current_section": "s3",
  "failed_items": [],
  "started_at": "2026-11-02T10:00:00Z",
  "updated_at": "2026-11-02T10:20:00Z"
}
```

### 4.7 RAG 索引元数据

在现有 chunk 元数据上新增：

| 字段 | 取值 | 用途 |
|---|---|---|
| `doc_kind` | `note` / `survey` / `book` | 区分素材与成书 |
| `book_id` | 书 ID 或空 | 书内检索过滤 |
| `chapter_id` | 章节 ID 或空 | 按章检索 |
| `chapter_order` | 数字或空 | 相邻章扩展 |

现有 `content/file_path/topic/tags_json/section_title` 保留。

---

## 5. AI 写书流水线

### 5.1 状态机

```
draft → generating → review（人工确认）→ published
                 ↘ paused（失败/取消，可续跑）
```

- `review` 是唯一人工确认点：阅读器展示审校报告，用户可直接改章节，确认后发布。
- 默认「全自动」：自动完成大纲、全部章节、自动审校，然后停在 `review`。
- 可选「每章暂停」：生成完一章后暂停，供人工确认再继续。
- 不自动发布；发布必须由用户显式触发。

### 5.2 阶段

| 阶段 | 输入 | 输出 | 说明 |
|---|---|---|---|
| 选素材 | `source_scope` | 素材清单 | 支持按主题、标签、文件选择；可包含 `wiki` 综述 |
| 覆盖分析 | 素材清单 + 目标大纲 | 覆盖度报告 | 标出素材充足、薄弱、缺失的主题 |
| 生成大纲 | 覆盖报告 | `toc` | 章节 + 每章目标 + 预估字数 + 来源建议 |
| 生成章节 | 大纲 + 素材证据 | 章节 Markdown | 章内按节生成，每节完成后落盘 |
| 自动审校 | 章节 + 素材 | `review.json` | 引用可解析性、覆盖度、重复率、风格一致性 |
| 发布 | 审校通过 | 更新 `status` + 重建书籍索引 | 触发一次书籍索引更新 |

### 5.3 全自动执行规则

- 每一步写盘后更新 `state.json`，失败时保留已完成内容。
- 章节按节生成：每节生成完立即 checkpoint，重试从失败节继续，不重写已完成节。
- 单章失败不阻塞后续章节：标记 `failed`，继续生成，最后统一重试。
- 全书完成后自动进入 `review`，并推送完成事件。
- 成本控制：每本书设置 token 预算与最大重试次数；超预算转 `paused`，不静默烧钱。

### 5.4 一致性与上下文

- 生成一次 `style_bible`（术语表、语气、章节模板、引用格式），后续每章携带。
- 每章只携带：大纲节点 + 前一章摘要 + 当前节证据，避免上下文膨胀。
- 写作路径只检索素材（`doc_kind=note/survey`），禁止检索 `book`，防止自引用污染。
- 术语以 `style_bible` 为准；跨章冲突由审校阶段标记。

### 5.5 质量门禁

发布前必须满足：

1. 引用可解析率 100%：每个脚注都能在 `source_map.json` 找到素材。
2. 不得出现虚构来源或「参考了某资料」但无对应文件。
3. 不得大段复制素材原文；用现有文本相似度做重复检测。
4. 章节覆盖大纲目标；缺失目标进入审校报告。
5. 字数在目标值的 ±30% 区间内。
6. 风格一致：人称、术语、章节结构符合 `style_bible`。

### 5.6 Prompt 管理

新增提示词放 `prompts/yaml/`，经 `prompts/loader.py` 解析、`prompts/__init__.py` 导出：

| 文件 | 用途 |
|---|---|
| `book_outline.yaml` | 大纲生成、大纲修订 |
| `book_chapter.yaml` | 章节/节生成 |
| `book_review.yaml` | 自动审校 |
| `book_style.yaml` | 风格圣经生成 |

---

## 6. RAG 后台

### 6.1 索引

现有 RAG 只索引 `Notes/**/*.md`（`python/sidecar/rag/retriever.py` 的 `_scan_files`）。改造为：

- 素材索引：继续扫描 `Notes/`，`doc_kind=note`；综述为 `doc_kind=survey`。
- 书籍索引：扫描 `books/*/chapters/*.md`，`doc_kind=book`，并写入 `book_id/chapter_id/chapter_order`。
- 书籍只有 `status=published` 的章节进入默认问答；草稿章节不参与默认检索。
- zvec schema 需新增倒排字段；这是一次 schema 变更，需走一次全量重建并 bump manifest version。

### 6.2 检索作用域

`rag_chat` 增加参数：

```json
{
  "question": "……",
  "scope": "book | chapter | source",
  "book_id": "b_xxx",
  "chapter_id": "c01",
  "current_chapter_text": "……",
  "history": []
}
```

| scope | 检索范围 | 用途 |
|---|---|---|
| `book` | 该书全部已发布章节 | 全书问答 |
| `chapter` | 当前章 + 相邻章（默认） | 阅读器主问答 |
| `source` | 仅 `note/survey` | 「这一章的说法有原文依据吗」 |
| 未传 | 保持现有行为 | 兼容旧聊天入口 |

### 6.3 写作与阅读隔离

| 路径 | 允许检索 |
|---|---|
| 写书 | `note` / `survey` |
| 阅读器问答 | `book`（默认）+ 可选 `source` |
| 素材聊天（旧入口） | 保持现状 |

### 6.4 引用契约

沿用现有 `citations` 结构，新增字段：

```json
{
  "index": 1,
  "file_path": "books/b_xxx/chapters/001-xxx.md",
  "file_name": "第一章 ……",
  "source_type": "book",
  "book_id": "b_xxx",
  "chapter_id": "c01",
  "heading": "……",
  "url": ""
}
```

前端据此滚动定位到章节与标题；素材引用仍可「跳回原文」。

---

## 7. 阅读器 UI

### 7.1 信息架构

主界面从「目录树 / 笔记列表 / 编辑器 / Inspector」改为阅读器优先：

| 区域 | 内容 |
|---|---|
| 左侧 | 书库列表（封面卡片、搜索、筛选） |
| 中间 | 当前书目录（章/节树）+ 阅读进度 |
| 右侧 | 正文阅读区（限宽、衬线字体、上一章/下一章） |
| Inspector | 「问这本书 / 这一章」+「引用」+「大纲」 |

### 7.2 视图

| 视图 | 说明 |
|---|---|
| 书库 | 默认首页；无书时引导「从主题生成第一本书」 |
| 阅读 | 默认进入；渲染 Markdown、脚注、章节导航、进度 |
| 编辑 | 复用 Tiptap，手工修改章节 |
| 生成 | 展示大纲、生成进度、失败项、重试与暂停 |
| 审校 | 展示 `review.json`，逐项确认后发布 |

### 7.3 交互

- 脚注悬停显示素材片段，点击跳转原文或对应素材位置。
- 阅读器内提问默认 `scope=chapter`，可切换全书/素材。
- 支持阅读进度、书签、划词提问（划词提问复用现有 selection lookup 能力）。
- 生成过程用可折叠过程卡片展示阶段与当前章节。

### 7.4 素材管理

- 侧边栏增加「书库 / 素材」切换。
- 「素材」内保留笔记、主题树、图谱、语义工作台、CLI Agent、Inbox、设置。
- 默认进入「书库」；素材入口不抢首屏，但功能不删除。

---

## 8. 前后端契约

### 8.1 新增 RPC

| 方法 | 用途 |
|---|---|
| `book_list` | 书列表 |
| `book_get` | 书详情 + 目录 |
| `book_create` | 新建书（含 `source_scope`） |
| `book_update_meta` | 修改标题/风格/目标字数 |
| `book_delete` | 删除书（需确认） |
| `book_outline_generate` | 生成大纲（异步任务） |
| `book_outline_save` | 保存人工修改的大纲 |
| `book_generate_all` | 全自动生成全书 |
| `book_generate_chapter` | 生成/重生成单章 |
| `book_cancel_generation` | 取消生成 |
| `book_status` | 进度、断点、失败项 |
| `book_review` | 审校报告 |
| `book_publish` | 人工确认后发布并重建书籍索引 |
| `book_export_markdown` | 导出合并 Markdown |
| `book_chat` | 书内 RAG 问答（带 scope） |

### 8.2 必须同步注册的 4 个位置

1. Python handler：`python/sidecar/handlers/book_handler.py`
2. 服务装配：`python/sidecar/server.py`
3. Rust 白名单：`src-tauri/src/rpc.rs` 的 `ALLOWED_PYTHON_METHODS` 与长任务超时
4. 前端 API：`webui/js/api.ts` 的 `API_DEFS` + `webui/js/globals.d.ts`

缺任意一处，前端调用会被 Rust 或 Python 拒绝。

### 8.3 事件

沿用现有 `python-event`：

- `book_outline_chunk`
- `book_chapter_chunk`
- `book_stage_done`
- `book_failed`
- `book_published`

---

## 9. 工作区隔离

### 9.1 工作区模型

当前项目是「单个活动工作区、可切换」：`config.workspace_path` 单值，`config/workspace_state.py` 只持久化一个路径。

因此：

- 每本书属于当前工作区，存放在 `{workspace}/books/`。
- 切换工作区即切换书库；不做跨工作区聚合。
- 若未来要「同时打开多个工作区」，另立需求，不在本 PRD 范围内。

### 9.2 `books/` 必须排除在素材管线之外

`books/` 下的章节不能被当成素材再次入库，否则会形成「AI 写书 → 被 ingest → 被分类 → 被生成综述」的循环。需要统一过滤：

| 位置 | 处理 |
|---|---|
| 文件监听（`server.py` 的 `_on_workspace_file_changed` / `_track_watcher_path`） | 路径含 `books/` 直接跳过 |
| 自动分类（`utils/topic/assigner.py`） | 跳过 `books/` |
| 链接发现（`utils/link_indexer.py` 及 `utils/links/`） | 跳过 `books/` |
| 综述生成（`python/sidecar/cascade.py` 的 `collect_topic_notes`） | 跳过 `books/` |
| 目录树（`workspace_handler.py` 的 `ALLOWED_ROOT_DIRS`） | 加入 `books`，使书库可见 |
| 素材索引扫描（`ingest_scan.py`） | 不把 `books/` 当素材扫描 |

注意：不要把 `books` 加进全局 `IGNORED_DIRS`，否则书籍索引和阅读器目录都会被排除；应在各素材管线中做显式排除。

---

## 10. 迁移与兼容

- 现有 `Notes/`、`wiki/`、`Raw/` 原样保留，不移动、不删除。
- 提供「从主题创建书」向导：主题 → 素材范围 → 自动生成大纲 → 自动写书 → 人工确认。
- `wiki/` 综述作为大纲参考与素材摘要，不直接复制进书。
- 首次启用书籍索引时触发一次 RAG 全量重建（schema 变更），保留旧索引备份。
- 未通过人工确认的书保持 `review`，不会出现在默认 RAG 阅读问答中。

---

## 11. 实施计划与验收

| 阶段 | 范围 | 验收标准 |
|---|---|---|
| P0 基础 | `BOOKS_FOLDER="books"`、工作区初始化、`books/store.py`、`book_handler`、阅读器静态渲染 | 切换两个工作区，各自显示各自书库；能打开手工放置的一本书并读完 |
| P1 大纲与全自动生成 | 素材覆盖分析、大纲生成、全书自动生成、断点续跑 | 从主题生成 8–15 章大纲；中断后能从失败节继续；生成 3 章且引用全部可解析 |
| P2 审校与发布 | `review.json`、人工确认、发布、书籍索引 | 审校报告可逐项查看；确认后书籍进入 RAG；草稿不参与默认问答 |
| P3 阅读器问答 | `book_chat`、scope、引用跳转、阅读进度 | 章节内提问有引用且可定位；可切换全书/当前章/素材 |
| P4 打磨与导出 | Markdown 导出、书签、划词提问、i18n | 导出合并 Markdown 含目录与脚注；旧主题可一键成书 |

**P0 最小闭环**：不调用任何 LLM，先验证「多工作区下能打开一本书并读完」。

---

## 12. 非目标

- 不换 Electron、不重写 Python sidecar。
- 不在 P0 做 PDF/DOCX 导出。
- 不做跨工作区书库聚合。
- 不做云端同步、多人协作。
- 不做全库知识图谱重写；现有图谱保留在素材管理中。
- 不做无人工确认的自动发布。

---

## 13. 风险与对策

| 风险 | 对策 |
|---|---|
| 自动写书 token 成本不可控 | 每本书设置 token 预算、最大重试次数；超预算转 `paused` |
| 书稿被再次 ingest，形成循环 | `books/` 在所有素材管线中显式排除 |
| 写作时检索到自己的草稿，自引用污染 | 写作只检索 `note/survey`；`book` 仅阅读问答可用 |
| 长篇生成中断 | 节级 checkpoint；失败章不阻塞后续章；统一重试 |
| 引用虚构或不可解析 | 发布门禁要求引用可解析率 100% |
| 索引 schema 变更导致旧索引失效 | 一次全量重建 + manifest version bump + 旧索引备份 |
| `Books`/`books` 大小写不一致（macOS 默认不区分） | 代码与文档统一使用小写 `books` |

---

## 14. 待确认

1. 书内 RAG 默认范围是否确认为「当前章 + 相邻章」；若希望默认全书，可在实施前调整。
2. `review` 阶段是否允许直接编辑章节后发布，还是必须重新跑审校。
3. 是否需要「每章暂停确认」作为可选开关（默认关闭）。
4. Markdown 导出形态：单文件合并版、按章分文件、或两者都提供（建议先单文件合并版）。

---

## 15. 关键文件索引

| 用途 | 文件 |
|---|---|
| 工作区目录常量 | `config/constants.py` |
| 工作区初始化 | `config/app_config.py` |
| 工作区状态 | `config/workspace_state.py` |
| 目录树根目录白名单 | `python/sidecar/handlers/workspace_handler.py` |
| 文件监听 | `python/sidecar/server.py` |
| 素材扫描 | `python/sidecar/ingest_scan.py` |
| 综述素材收集 | `python/sidecar/cascade.py` |
| RAG 扫描范围 | `python/sidecar/rag/retriever.py` |
| RAG schema | `python/sidecar/rag/index_core.py` |
| RAG chunk 元数据 | `python/sidecar/rag/chunker.py` |
| RAG 问答 | `python/sidecar/rag/chat_answer.py` |
| 新增书籍后端 | `python/sidecar/books/`、`python/sidecar/handlers/book_handler.py` |
| 新增提示词 | `prompts/yaml/book_*.yaml` |
| 新增阅读器前端 | `webui/js/book-library.ts`、`webui/js/reader.ts`、`webui/js/book-outline.ts`、`webui/js/book-chat.ts` |
| 前端 API 注册 | `webui/js/api.ts` |
| Rust 白名单 | `src-tauri/src/rpc.rs` |

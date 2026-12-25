# NoteAI PRD — AI 原生个人知识库

**版本**：v4.4.25（I4 CSS 计算样式回归门禁 + layout.css 跨组件归位/去重落地）
**日期**：2026-12-25
**状态**：当前产品定义（唯一有效 PRD）

> 本文件是 NoteAI 唯一有效的产品需求文档。历史方案仅可存放在 `docs/archive/`，不得作为功能范围、架构决策或开发优先级的依据。
>
> **2026-12-24 对齐修订说明（v4.4.1）**：对齐现行定义与实际代码：清理了 C2b 已下线命题（Claim）层的残留验收条款、已移除的 PDF/图片 OCR 现行 P0 描述、未接线的画像编辑/单章重生成/回答追加综述入口、关系类型数量描述与代码 13 类不一致、工作台与检查器/布局描述过时等问题。**已拍板的历史提案（A–I）均已并入本文件或明确不做，提案原文已从仓库删除（可从 git 历史追溯）**；修订前原文可从 git 提交 `8033cd1` 追溯。
>
> **2026-12-24 产品决策修订说明（v4.4.2）**：并入负责人拍板的三项产品决策（详见 §5.1、§8、§11.2、§12 与提案 A 决策记录）：① 隐私预期冲突由 设置 → 知识问答 →「联网 AI 搜索」开关显式授权治理，`rag_web_search_enabled` 默认 `False`；② 引用边界采用句级/方面级引用标注（句末 `[n]`、跨源分句标注、通用知识补充注明且不挂编号、本地 `[n]` 与原生网页 `annotations` 分流），前端角标与来源卡片区分「笔记 / 网页 / 对象」；③ 默认模型配置改为 `api_base="https://api.deepseek.com"`、`model_name="deepseek-flash"`（用户已保存配置与环境变量优先，首启预填输入框值）。
>
> **2026-12-24 工程配套修订说明（v4.4.3）**：提案 A 工程配套 1–4 全部并入生效范围（详见 §8、§12.7）：① 客户端联网抓取改为 `rag_web_search_timeout_seconds`（默认 3.5s）绝对总预算，HTTP 超时按剩余预算夹取并在结束/超时时取消后台剩余抓取；② 真实 `deepseek-flash` 流式实测确认 `annotations` 在最后带 `finish_reason` 的 chunk `delta` 一次性下发且落点在句末标点前；③ 白名单按线上实测更新为 `deepseek-flash` 及 4 个实测兼容别名（`deepseek-v4-pro` 实测 400 明确排除），设置文案写明原生/回退条件；④ 底部来源卡片多类来源并存时分节展示。
>
> **2026-12-24 A2 / G2 修订说明（v4.4.4）**：追加并入 A2 与 G2 两项推荐选项（详见 §8、§12.7 与提案 A/G2 记录）：① 联网开关开启后按 A2 只在强时效词、`gap` 题型、无本地可引原文或本地最高 `score` < `hyde_threshold` 时触发联网，本地命中良好时客户端零 HTTP 且原生不声明 `tools`；② 展示层经 `renumber_cited_subset` 把最终引用子集按首现顺序单次正则映射连续重编为 `[1..K]`（`O1` 等保留，追问同步映射/去未引旧号，角标与卡片严格对应无跳号）。
>
> **2026-12-24 PDF 导入修订说明（v4.4.5）**：按负责人拍板恢复 **PDF → Markdown 导入**（提案 F2），选开源 MIT 方案 **`pdfplumber`**（底层 `pdfminer.six` MIT，无 torch/模型下载、不依赖 AGPL PyMuPDF）：只提取内嵌文字层与表格线框，按字号层级输出 `##/###` 标题、GFM 表格、`> 第 N 页` 分页锚点，合并中英文折行并去页边页码；**不做 OCR**，整本无有效文字层抛 `ScannedPdfError` 进 Inbox `convert_fail` 且不在 `Notes/` 产空白笔记；`source`/`source_sha256` 幂等与 `Raw/` 原件归档沿用现有转换闭环；不恢复内置 pdf.js 阅读器，预览以只读 Markdown 渲染提取结果。
>
> **2026-12-24 提案落地修订说明（v4.4.6）**：并入 B1（§12）：L1 用户画像在 设置 → 知识问答 提供编辑卡片（`get_user_profile`/`save_user_profile` RPC，0600 原子写入，上限 4000 字），以 `{profile_section}` 独立槽位注入 `RAG_CHAT_PROMPT`（参考资料之外），不再混入对话历史。
>
> **2026-12-24 提案落地修订说明（v4.4.7）**：并入 E1（§8）：RAG 错误冷却分级，仅 401/403 鉴权与配额/余额失败写 60s 冷却（记录 Key 指纹），非鉴权错误不冷却；修改 `api_key`/`api_base`/`model_name` 立即失效旧冷却；`force_retry` 跳过冷却，前端错误气泡提供「立即重试」。
>
> **2026-12-24 提案落地修订说明（v4.4.8）**：并入 E2（§4/§11）：`_save_api_config` 保存与测连解耦（仅本地校验并夹取 `max_tokens`，不再自动发起网络测连），新增显式「测试连接」与「清除 Key」（`clear_api_key` 删除凭据不复活）及 `api_key_source` 来源提示；测试全局隔离真实凭据与配置文件路径，修复实例级 `save` patch 泄漏与 `api_key` 误写 `api_config.json` 问题。
>
> **2026-12-24 提案落地修订说明（v4.4.9）**：并入 E3a（§8/§12）：回答气泡支持「存为笔记」写入 `Notes/知识问答/`（frontmatter `type: qa_archive`、`origin: assistant`），chunk 标记 `doc_kind="qa_archive"`；`retriever.retrieve` 默认排除问答存档（`include_qa_archive=False`），问答显式开启 `include_qa` 才回引，防止 AI 回答自我回灌回音壁。
>
> **2026-12-24 提案落地修订说明（v4.4.10）**：并入 C（§13）：书库支持单章重写（覆盖前备份旧稿至 `.noteai/book_backups/{book_id}/` 后原子替换，空稿拒写，失败标 `failed` 并记 `failed_items` 可重跑）、生成中拒绝改大纲、大纲增删/排序/改题编辑保存（保留已写章状态与 id，同步已写章 frontmatter，移除章文件归档备份而非物理删除）与 AI 重规划二次确认。
>
> **2026-12-24 提案落地修订说明（v4.4.11）**：并入 D3+D1+G5（§9/CLI Agent）：CLI 工作区参数经 `resolve_workspace_within_vault` 强约束在当前 vault 内；macOS 非原生沙箱 Agent 经 `sandbox-exec` 外层写沙箱运行（仅放行工作区写权限，`sandbox_enforced` 下发前端并在降级时系统消息明示）；OpenCode 上下文示例路径改为运行时真实笔记路径 + 通用占位。
>
> **2026-12-24 提案落地修订说明（v4.4.12）**：并入 G3（§8）：`RagChatChunkBatcher` 支持 `hold_sentinel=True`（`answer_with_rag` 启用），流式输出行首 `\nSUGGESTIONS_JSON:` 哨兵先行扣留不推送 UI，确认后截断尾部追问 JSON；流结束未确认哨兵残余尾部在 `flush()` 放出避免丢正文，完整 `answer` 解析不受影响。
>
> **2026-12-24 提案落地修订说明（v4.4.13）**：并入 G4 T1（§12.1）：标签冷启动（工作区 Markdown 文件名 `<20`）取消跨文件共现门槛、归一化去重最多 5 个；MD 导入缺空 `tags` 时按原文件名补标签且保留原 YAML 其余行不动；检查器「属性」Tab 支持行内编辑 `tags`（经 `save_file_content` 的 `frontmatter_patch` 仅合并 `tags` 键）。
>
> **2026-12-24 提案落地修订说明（v4.4.14）**：并入 G6 L-A（§7）：确认维持「链接后台自动确认、不进统一 Inbox」弱打扰方向，删除 `pending_items._PRIORITY` 的 `link`/`link_batch` 死键、`pending.ts` 不可达的链接卡片渲染/按钮/摘要分支与相关样式及 locale 键、`home.ts` 死 `links` 计数与 `tree.ts` 无调用方的 `togglePendingLinksPanel`；保留后台自动确认与语义工作台「双向链接」查看/确认/驳回入口。
>
> **2026-12-24 提案落地修订说明（v4.4.15）**：并入 I1 阶段 1（§3）：新增 `python/sidecar/rpc_schemas.py` 与 `RpcRouter` `params_model` 入参闸门，首批覆盖 `save_file_content`（含 `frontmatter_patch` 兼容）、`move_file`、`rag_chat`、`book_get`、`book_chapter`、`book_outline_save`、`book_generate_chapter`、`save_ui_config` 共 8 个高故障面方法；缺必填/空白串/错误类型在 handler 执行前返回 `INVALID_PARAMS`（零文件/任务副作用），`save_ui_config` 空 `{}` 正常通过且保留原有 `_coerce_*` 容错语义。I1 阶段 2 全量 IDL 代码生成暂缓；`scripts/sync_rpc_whitelist.py` 保持纯 stdlib。
>
> **2026-12-25 CSS 归位修订说明（v4.4.25）**：落地 I4 的 CSS 治理部分：① 新增无额外依赖的计算样式快照回归门禁 `scripts/css-style-snapshot.mjs`（`npm run css:snapshot`/`css:check`）：无头 Chrome 加载 `webui/index.html` 静态标记 + 按原顺序链接的全部 CSS，采样 1587 个元素 × 7 个状态（default / views-open / settings-open / books-overlays-open / modals-open / semantic-panes-open / chat-page-open）的 `getComputedStyle`（含 `::before`/`::after`），基线存 `tests/fixtures/css_style_baseline.json.gz`（1440×900）与 `tests/fixtures/css_style_baseline_600x900.json.gz`（600×900 覆盖 ≤980/960/900/720/620/520 媒体查询断点）；`tests/unit/test_css_style_regression.py` 在 macOS + Chrome 环境自动跑双视口比对（无 Chrome 或非 macOS 时 skip，基线为 macOS Chrome 字体度量）。② 按回归结果分批归位：layout.css（3929→1143 行，定位为外壳布局/顶栏/状态栏/侧栏/分栏与共享壳样式）——隐藏待办与 Inbox 归 `pending.css`、首页仪表盘/周报/图谱首页归 `home.css`、设置面板与排版设置归 `settings.css`（三者在 index.html 紧随 layout.css 之后加载以保持原级联）；AI 对话面板/消息/引用/对话列表与 ai-pulse/ai-blink/ai-locate-flash 动画归 `assistant.css`；检查器面板样式归 `inspector.css`；`.note-list-header`/`.preview-header`/`.tiptap-toolbar`/`.graph-panel-header` 跨四组件共享顶栏规则拆分归位到各自组件 CSS。③ 去重：`.modal-overlay/.modal-header/.modal-body/.modal-footer` 重复定义合并到 `components.css`（保留原 tree.css 生效级联值：z-index 2000、display:none + `.active{display:flex}`、padding/border 取值不变）；`.semantic-detail-section` 保留 `semantic-workbench.css` 权威定义；`body` 基础规则保留 `layout.css`（variables.css 去重）。跨文件重复选择器 11→0；两视口计算样式快照逐项与基线零差异，全量 pytest 通过。
>
> **2026-12-25 架构与类型修订说明（v4.4.24）**：按负责人 2026-12-25 决定「I1 阶段 2 可以做、I4 同意、I2 K1 不做」落档：① **I1 阶段 2 已落地**——新增单一事实源声明表 `config/rpc_contract.json`（每个 RPC 方法声明 `slow` / `write` / `frontend` / `params_model` / 可选 `ts` 包装签名，覆盖全部已注册方法），`scripts/sync_rpc_whitelist.py` 保持纯 stdlib 并升级为：校验声明表 ↔ Python 注册 ↔ `api.ts` 包装 ↔ `rpc_schemas.py` 模型，`--fix` 由声明表生成 Rust `ALLOWED_PYTHON_METHODS` 与 `webui/js/rpc-types.generated.d.ts`（`RpcTypedApi` 类型安全包装 + `RpcMethodName` 联合类型）；`params_model` 入口闸门由 9 个扩展到 35 个方法（新增文件读写/删除/预览、创建草稿、改写写回、对话历史 CRUD、配置保存、主题解析/删除、语义关系状态与实体合并、导入/网页下载等），缺必填/空白/类型错误在 handler 前返回 `INVALID_PARAMS`；`globals.d.ts` 的 `WindowApi extends RpcTypedApi` 并移除 43 个已生成包装的手写 `Promise<any>` 声明。② **I4 的 TS 部分已落地**：`api.ts` 级联/特殊 API 返回 `RpcResult`、`getTauriInvoke`/`getTauriEventAPI` 显式类型、`_isRetryableError`/`_translateError` 入参 `unknown`、`ApiDef.params` 返回 `Record<string, unknown>`；`assistant.ts`/`state.ts`/`chat-history.ts` 的显式 `any` 清零（`AiContentElement` 类型、`RagChatRequestOptions`、`unknown` 状态读写、`Record<string, unknown>` 负载）；`globals.d.ts` 显式 `any` 由 330 降至 285。③ **I4 CSS 归位与 I2 K1 仍暂缓**：CSS 需要先具备计算样式回归基线，本次未盲改样式；K1 合一画布不做。
>
> **2026-12-25 提案收尾修订说明（v4.4.23）**：按负责人 2026-12-25 拍板落档：D2（Kimi ACP 批准桥）不做、H（公证/公开分发/Windows-Linux/进一步压体积）不做、I 维持暂缓（I1 阶段 2 / I4 CSS 与 `any` 收紧 / K1 合一画布不启动）；E4 采纳最小版（对话置顶不参与 100 条自动淘汰，不引入 LLM 自动起标题）；落地附录清理项：① 移除已完成迁移残留开关 `rag_semantic_objects_v2`（对象/关系证据恒为 `O`/`R` 编号，删除旧 v1 回退分支与配置字段）；② 文档明确组件按需安装（`package_manager` 安装到独立 app venv）仅为开发态/非打包态能力，打包版依赖随包内置，不作为打包态可用的运行时安装功能；③ 删除本地旧暂存目录 `src-tauri/resources/release/`（已被 `sidecar-python/` 流程取代）；④ `import_files` 改为先占位任务锁再复制 `Raw/`，任务忙碌时不再留下副本残留；⑤ 语义物化失败写入 `.noteai/semantic_materialize_failures.json` 并以第 9 类 Inbox 条目 `semantic_materialize_fail` 呈现，提供 `retry_semantic_materialize` / `dismiss_semantic_materialize_failure` RPC，下次成功物化自动清除对应条目。
>
> **2026-12-25 关系整合消化修订说明（v4.4.22）**：按负责人拍板「关系整合消化直接做」落地关系自动整合消化引擎（§10.3，提案 G1 决策配套能力），`relation_types.py` 仍保持 13 类一字未动：① 新增 `python/sidecar/semantic/relation_digest.py` 与 `relation_decisions` 表，所有规则从 `relation_types.py` 元数据集合运行时读取、源码零硬编码关系类型代码字符串（AST 测试锁定），未来类型集合变化无需改消化代码即自动进入处理；② 自动触发点：批量语义编译抽取后（物化之前）、失败块重试后、后台维护任务（节流 ≥60s），另提供 RPC `digest_semantic_relations`（`slow=True`、超时 120s、pydantic 入参模型支持 `dry_run`/`auto_confirm`）与 设置 → 语义知识库 开关「关系自动整合消化」（默认开）及「立即整合消化关系」按钮；③ 修复块重抽先删再插导致人工确认/驳回状态被重置的真实缺陷（决策按块+规范三元组持久化并在块重抽、实体合并与同名自动合并时回放/重映射，手动挂起 `pending` 不被自动提升）；④ 统一查询闸门：`rejected` 边在语义星云图、对象详情、聚合页与检查器笔记语义区块全部隐藏；⑤ 待确认消化以证据吸收与跨独立文档佐证为准（遵循置信度不表示命题真伪概率），其余保留人工审阅不盲拒。终验本机 CI 同款 `pytest --cov` 实测 **1144 passed、总覆盖率 74.38%**（较 v4.4.21 提升 0.23 个百分点，`fail_under=68` 通过），全量测试前后真实用户配置与凭据文件 SHA-256/mtime 完全不变。
>
> **2026-12-24 决策与终验修订说明（v4.4.21）**：① G1 落档：负责人拍板保留 13 类关系、不改 `relation_types.py` 与关系总量代码约束（不采纳 R1 收敛 9 类、不改 R2 补写代码），关系总量变化由关系整合消化处理（该引擎已在 v4.4.22 落地，见 §10.3）；§10.3/§10.7 相关说明同步。② 文档漂移总核对：README 中英文检查器标签编辑与 G4 T1 自动标签规则、CLI Agent 沙箱/目录边界（D3+D1+G5 已落地）更新为代码现状；PRD §5 CLI 权限说明与 §10 G1 后续方向、历史提案稿总览表与各提案标题/决策栏按真实落地与拍板状态对齐。③ 终验实测（本机）：CI 同款 `pytest --cov --cov-report=term` 全量 **1130 passed、总覆盖率 74.15%**（`fail_under=68` 通过；126 个单元测试模块 + 2 个集成测试模块）；`ruff check`/`ruff format --check`/`mypy`/`tsc`/前端构建与 staging/`node --check`/Rust `fmt`/`clippy`/`cargo test --lib`（14 passed）/RPC 白名单对账/`check_prd_single_source.py` 全绿；全量测试前后真实 `config/config.json`、`api_config.json` 与 `credentials/api_key.dat` 的 SHA-256、mtime 与权限位完全不变。
>
> **2026-12-24 打包与分发边界修订说明（v4.4.20）**：按负责人拍板「短期内不对外分发，但可以做瘦身」落地 H 的部分项：① 明确不做 Apple Developer ID 签名/公证、公开 Release 下载引导、Windows/Linux 跨平台；② `tauri.conf.json` `identifier` 改为 `app.noteai.desktop`（消除 `.app` 后缀冲突警告；后端数据目录与凭据路径不随 identifier 变化）；③ `bundle_sidecar_python.sh` 安全裁剪孤儿 `py.py`/`ast_serialize`、按被删开发包与保留包 `RECORD` 顶层条目差集清理 mypy 残留 `<hash>__mypyc.so`（保留 `charset_normalizer`/`chardet` 的 mypyc 运行时 `.so`，严禁按文件名一刀切）、包内 `tests/` 与 `*.pyi`（保留 `*.dist-info`/`py.typed`/`numpy/testing`）及 `jieba/lac_small`；④ 冒烟脚本改用 `-B` + `PYTHONDONTWRITEBYTECODE=1` 防把 `.pyc` 烤进包内并在末尾复清，冒烟新增 `pdfplumber`/`pdfminer`/cmap/jieba 分词断言。实测同代码受控对比：`.app` 353.02→279.54 MiB（-20.8%）、DMG 137.59→106.53 MiB（-22.6%），`codesign --verify --deep --strict`、`hdiutil verify`、包内冒烟与包内 PDF 转换实测全通过。`strip` 符号剥离与换 standalone Python 未做。
>
> **2026-12-24 前端结构修订说明（v4.4.19）**：并入 I2 K2（纯重构不改视图与交互）：`webui/js/semantic-graph.ts`（2,381 行）拆为 `semantic-graph-renderer.ts`（模型 interface、`_sg` 共享状态袋、D3 绘制与 tooltip/图例 DOM）、`semantic-graph-interactions.ts`（缩放/拖拽/点选/邻居展开/最短路径模式）、`semantic-graph-toolbar.ts`（scope/类型筛选/图例面板/布局控件/导出/待确认面板）与 154 行薄协调器 `semantic-graph.ts`（保留 `window.SemanticGraphModule` 15 个方法与 9 个全局入口、DOM id/class、i18n 键与 `semantic-graph-layout.ts` localStorage 键不变）。跨经典图 `G3.ts` 拖拽辅助合并与 K1 合一画布未做（超出纯重构边界）。
>
> **2026-12-24 代码结构修订说明（v4.4.18）**：并入 I3（§8 工程结构，纯重构不改产品行为）：`chat_answer.py` 的 `answer_with_rag` 由 427 行拆为 `build_rag_context_blocks`（纯函数拼装上下文分段与 `citations`，返回 `ContextBlocks`）、`augment_web_evidence`（联网结果等待/编号追加/降级标记）、`run_rag_llm_stream`（prompt 选择与 `{profile_section}` 槽位、`hold_sentinel=True` 哨兵扣留流式调用、异常兜底与 annotations/连续重编后处理）三块及薄编排（113 行）；保留全部运行时导入与模块全局 mock 点，两轮全量测试均 1126 passed。
>
> **2026-12-24 测试加固修订说明（v4.4.17）**：并入 I5 高价值薄弱面补测（不改产品行为）：新增 `test_package_manager.py`（86.03% 行覆盖，`subprocess.run` 全 mock）、`test_transfer_handler.py`（94.18%）、`test_workspace_state.py`（85.71%）、`test_cli_agent_env.py`（70.55%）及 `move_file` 冲突/越界/子目录安全集成用例；连同 v4.4.16 改写的 `_llm_rewrite_apply`（行覆盖 100%），全量 `--cov` 实测 **1123 passed、总覆盖率 74.07%**（CI 下限 `fail_under=68` 通过）。`_import_files` 先复制后抢占任务锁的现状副作用已测试锁定并记录在提案附录第 8 项。
>
> **2026-12-24 代码缺陷修复说明（v4.4.16）**：修复 AI 改写链路（§5）三处真实缺陷并修正 README 漂移：① `llm_rewrite.yaml` 原要求模型「输出包含 YAML frontmatter 的完整文档」，而 `_llm_rewrite_stream` 实际只送 `body`、`_llm_rewrite_apply` 又把磁盘 `fm` 直接拼在未剥离的模型输出前，导致双 frontmatter 块污染与空 frontmatter 写出 `---\n{}\n---`——现 prompt 对齐纯正文输入明确「不要输出 YAML frontmatter」，apply 端再防御剥离 `rewritten_text` 的 frontmatter 并用 `write_frontmatter` 合并非空原 `fm`（无 frontmatter 文件不注入 YAML 块），返回 `content`；② 前端 `rewrite.ts` diff 左栏原把 `readFileRaw` 的 base64 字符串直接 `marked.parse`（显示乱码），改为 `b64DecodeUtf8` 解码并剥离 frontmatter 与右栏正文同口径对比；③ 改写应用成功后同步 `TiptapEditor.originalContent` 为落盘 `content` 并清 `userEdited`，消除假未保存状态；README「流式改写选中段落」更正为「流式改写整篇正文（保留 frontmatter）」。

---

## 1. 产品定位

**一句话**：打开一个主题，10 分钟内搞清：已知什么、缺什么、接下来读哪 3 篇。问答只服务这件事。

**目标用户**：想用自己已经丢进来的资料学得更快的人，而不是再维护一套图谱后台。

**灵感**：Karpathy LLM Wiki — Stop re-deriving, start compiling.

**与竞品的区别**：
- Obsidian + ChatGPT = 两套系统，每次提问从零检索片段
- NoteAI = 采集 → 编译成可讲的骨架 → 按题型讲解并指回原文，而不是堆搜索摘要

语义知识库是可信底座，不是首页。系统仍自动抽取实体、概念和可追溯关联；只把高影响、无法自动判断的异常放进 Inbox。工作台、图谱、CLI 是进阶工具，不得和「打开主题就能学」抢默认注意力。

在知识库之上，书籍模块（§13）把主题素材编译成可读的成品书稿（`books/`）。书稿是并列的成品层，不替代笔记与综述，也不回灌素材管线。

### 1.1 冻结（v4.2 明确不做）

在「学得快」被 20 题黄金集和真实主题页验证之前，下列方向冻结：

- 全库 Chunk 相似度地图（后端文本相似度仅用于去重/合并评审，无全库可视化地图）
- 把语义工作台当首页
- 换 Electron、重写 Python sidecar
- 再加检索旋钮或新的弱启发式补链

> 注：原冻结项中的“新 CLI Agent”已实现（`cli_agent/` 四 agent bridge）；“Graph RAG”已实现第一版可视化（semantic-graph/G3），§11.4 的受控邻域扩展仍为后续方向。

---

---

## 2. 核心循环

```
丢资料 → AI 采集与整理 → 语义编译 → 知识库与 Wiki → 检索问答 → 回顾与输出
```

四大支柱：

| 支柱 | 职责 |
|---|---|
| **整理** | 自动主题归属与阈值整理、标签生成（文件名规则）、双向引用发现 |
| **编译** | 实体、概念与受控关系的语义编译；聚合为实体/概念语义页，并派生主题语义页、综述与查询索引 |
| **对话与输出** | 基于原文证据回答问题，输出可定位引用与有限追问 |
| **工作流** | 统一 Inbox、知识变化摘要、复习与可靠备份；CLI Agent 仅执行经用户授权的文件操作 |

RAG 定位为知识问答的检索层；图谱可视化已实现，语义邻域召回、LightRAG 与关系扩展属于可选增强通道，其失败时降级普通 RAG，不作为普通问答可用的前提。

---

## 3. 关键架构决策

| 项 | 决策 |
|---|---|
| 三层架构 | 保留 Notes / wiki / Raw |
| 主题事实来源 | `Notes/` 文件夹结构；`wiki/WIKI.md` 是自动生成的索引，不反向定义主题 |
| wiki 定位 | AI 编译层；主题综述、主题语义页和按类别聚合的语义知识页都是可重建的语义物化视图 |
| 语义编译 | Notes 为不可变源稿；先编译为带证据的语义 IR，再生成 Wiki 与查询索引 |
| 语义事实存储 | SQLite（`.noteai/compiler/semantic.db`）保存文档、块、实体、概念、关系、别名、提及、依赖、审计与变更日志；zvec（稠密向量 + 内置 FTS 稀疏）仅作派生查询索引 |
| Ingest pipeline | 保留总开关，默认**开**；关闭后仅手动触发 |
| 综述生成 | 批量入库结束后**后台异步**生成，UI 提示「正在生成」 |
| RAG vs CLI | 分离，不合并意图路由 |
| L1 用户画像 | 设置 → 知识问答编辑维护（B1 已落地），仅用于理解用户背景、独立 `{profile_section}` 注入，不作为知识库证据、不挂 `[n]` 引用 |
| L2 会话上下文 | 每次请求送入模型的历史最多取当前会话最近 6 条；对话消息记录持久化在 `.noteai/chat/chat.db` 供查看与重开续聊，但不调用 LLM 提炼摘要、不写入 `.noteai/memory/`、不形成长期人格记忆 |
| 云盘同步 | 已移除：云同步引擎与实验入口全部下线（见 §5.1） |
| RSS | 已移除：订阅、手动拉取与导入能力一并下线 |
| 凭据存储 | 环境变量只读优先；持久化凭据以明文文件（0600 权限）保存到 NoteAI 应用环境目录，不接入 macOS Keychain 等系统钥匙串（曾用 Fernet 加密，因 hostname 变更导致静默失效，改明文为有意权衡） |
| RPC 入参校验（I1 阶段 1） | `RpcRouter.register(..., params_model=...)` 支持 pydantic `BaseModel` / `TypeAdapter` 入口校验；失败在调用 handler 前返回结构化 `INVALID_PARAMS`（`details.errors` 只含 `loc`/`msg`/`type` 纯 JSON 字段），通过后把原始 `params` 原样传给 handler，模型统一 `extra="ignore"` 灰度兼容多传字段 |
| RPC 契约声明表与代码生成（I1 阶段 2） | `config/rpc_contract.json` 为方法名/`slow`/`write`/`frontend`/`params_model`/TS 包装类型单一事实源；`scripts/sync_rpc_whitelist.py`（纯 stdlib，CI `--no-project`）校验 Python 注册、`api.ts` 包装、`rpc_schemas.py` 模型并生成 Rust `ALLOWED_PYTHON_METHODS` 与 `webui/js/rpc-types.generated.d.ts`（`--fix` 重写）；`params_model` 闸门覆盖 35 个方法；43 个前端包装迁移到生成类型安全签名（其余方法逐步迁移） |

---

## 4. 非目标（明确不做）

| 功能 | 状态 |
|---|---|
| RAG 长期人格记忆与自动提炼 | 不做 |
| 云盘同步正式版 | 不做；实验入口已全部移除，未来重引须先明确冲突策略、加密边界与恢复路径 |
| 全连接知识图谱 | 不做；只维护由证据支持、类型受控、可增量失效的轻量语义图 |
| 无约束通用矛盾检测 | 不做；Claim 命题层已下线，不做基于自由文本命题的真假裁决；冲突/差异展示仅限受控来源（如智能整合保存的差异标记或审核队列记录） |
| 无证据、不可追溯的实体条目 | 不做；聚合实体页中的每个条目必须从语义库物化，并保留来源块与更新时间 |
| RSS 后台自动轮询 | 不做；RSS 能力已整体移除 |
| 人工维护关系图 | 不做；关系自动生成、自动失效，只在异常时提示 |
| 协作与云同步正式版 | 低优先级；先保证本地备份、导出与恢复 |
| 移动端 | 低优先级 |
| PDF / 图片 OCR 识别 | **OCR 明确不做**（不引入 OCR 引擎或视觉模型、不提取图片文字）；扫描件 PDF 与纯图片 PDF 因无内嵌文字层拒绝生成笔记并进 Inbox 转换失败项。PDF **内嵌文字层导入已回归支持**（见 §5 与提案 F 决策记录） |
| 全库 Chunk 相似度地图 | v4.2 冻结，见 §1.1（语义图谱可视化与 CLI Agent 桥接已实现，不在冻结范围） |
| 换 Electron 或重写 Python sidecar | v4.2 冻结，见 §1.1 |

---

## 5. 当前优先级

> 「已实现」指当前代码链路可用；未接线的入口或待负责人拍板的策略直接在本文件标注（不再另设非生效提案稿）。

| 改什么 | 为什么 | 状态 / 优先级 |
|---|---|---|
| Ingest pipeline 总开关默认开启 | 新资料默认进入整理闭环，用户可关闭（`ingest_auto_enabled` 默认 True） | P0（已实现） |
| 综述后台异步 + UI 状态提示 | 批量入库结束后在后台按规则更新受影响综述，不阻塞操作 | P0（已实现） |
| L2 有限会话上下文 + L1 用户画像（B1 已落地） | L2 只取最近 6 条消息且不自动提炼人格；L1 画像在 设置 → 知识问答 →「用户画像（可选）」手动编辑/清空，只写当前工作区文件不提炼 | 已实现 |
| RSS / 云同步能力整体移除 | 不做 RSS 后台轮询，不做云同步实验入口 | 已移除（P0 验收保持不回潮） |
| CLI Agent 状态与真实执行通道对齐 | 文件操作统一交外部 CLI（当前为 OpenCode / Codex / Gemini / Kimi 四家） | P0（已实现） |
| 转换可靠性（质量门禁、源文件哈希幂等、统一 Raw 归档） | 支持 PDF（仅文字层）/DOCX/DOC/PPTX/PPT/HTML/TXT 与网页 URL；不做 OCR | P0（已实现） |
| 智能内容整合（笔记合并候选） | 重叠与加权相似候选进 Inbox，用户审阅后才整合 | P0（代码已实现；§9.7 准确率 85% 目标需人工标注集实测验证） |
| 问答题型 + 综述作讲解骨架 | 定义 / 讲解 / 对比 / 缺口四型；综述组织讲解、Notes 作 `[n]` 证据 | P0（已实现） |
| 常规问答联网搜索补充（`rag_web_search_enabled`） | **默认 False（保护提问隐私）**，由 设置 → 知识问答 →「联网 AI 搜索」显式开启；开启后按需触发（弱命中/缺口/时效词才联网）；DeepSeek 白名单模型走原生工具，其余走客户端搜索抓取 | 代码已实现（提案 A 决策 + A2 已落地） |
| 对话会话历史持久化 | `.noteai/chat/chat.db`（SQLite WAL），最多 100 个未置顶对话、>16KB 压缩、重开续聊/重命名/置顶/删除；置顶对话不参与淘汰且排在列表最前 | 已实现 |
| 相似主题整合 | LLM 提议 3 个新主题名，预览冲突后迁移并写主题别名 | P1（已实现） |
| 全局视觉整理 | 目录/列表/正文三栏 + 顶部「笔记/图形/对话」切换与可展开检查器 | P1（进行中） |
| 整理巡检与主题错位阈值处理 | 非破坏巡检；高阈值错位自动移动、低阈值进 Inbox | P1（已实现） |
| 打包为独立桌面 App（macOS） | 自包含 sidecar（瘦身裁剪）、ad-hoc 资源封印签名、headless DMG、包内隔离冒烟均本机通过；`identifier=app.noteai.desktop`；短期不对外分发 | P1（**本机打包与冒烟已实现**；用户拍板短期不做 Developer ID 公证、公开分发与 Windows/Linux，见提案 H 与 v4.4.20 修订说明） |
| 全量实体语义知识库 | Entity/Concept 规范化、聚合页、增量失效与语义工作台（不含已下线 Claim 层） | P0（已实现） |
| 语义自动物化 | 抽取或合并后刷新实体/概念聚合页及受影响主题语义页，失败保留旧版并写入 `semantic_materialize_fail` Inbox 条目可重试/忽略 | P0（已实现） |
| 采集导入闭环 | 网页剪藏、PDF（文字层）/DOCX/DOC/PPTX/PPT/HTML/TXT、来源 URL/哈希去重、Raw 归档 | P0（已实现；不做 OCR） |
| 对话引用与追问 | `[n]` 点击定位笔记行/小节，追问建议 chips | P0（已实现） |
| AI 整篇正文改写 | 流式改写剥离 frontmatter 后的整篇正文，diff 对比确认后原子合并写回（保留磁盘原 frontmatter） | P1（已实现） |
| 自动整理与统一 Inbox | 只读快照聚合 9 类事项；清理/自动确认/阈值移动在去重后台维护任务里跑；链接不进 Inbox | P1（已实现；G6 L-A 已落地） |
| 回顾与输出（周报 / 主题简报） | 知识变化周报与主题简报（LLM 失败时输出结构化记录） | P1（已实现） |
| 本地可靠性 | 工作区备份/恢复、笔记导出、存储占用与缓存清理、索引健康检查 | P1（已实现） |
| 20 题主题黄金集与 Claim 黄金评测 | 产品赌注「10 分钟搞清主题」需黄金集验证；原 Claim 门禁评测随 C2b 下线 | 主题黄金集待建/验收（§1.1 前提）；Claim 评测已下线 |
| Chunk 相似度地图 | 全库稀疏近邻图与距离可视化 | 冻结（§9.5） |
| Graph RAG 进阶规划 | 语义图谱可视化已上线；`rag_semantic_expand`/`rag_relation_paths` 默认 False | P2（部分实现；默认关闭的实验增强按需开启） |


### 5.1 P0 验收标准

- 新安装时 Ingest 总开关为开启状态，关闭后文件变化不会自动启动 Ingest。
- L1 画像闭环（B1 已实现）：在 设置 → 知识问答 →「用户画像（可选）」编辑保存/清空，经 `get_user_profile` / `save_user_profile` RPC 读写当前工作区 `.ai_memory/user_profile.json`（`atomic_write_text` 强制 `0600`、上限 4000 字、超长或非字符串拒绝、空内容删除文件、未设置工作区拒绝保存、切工作区不串读、不调 LLM）。画像不再拼入 `history`，而是由 `answer_with_rag` 经 `RAG_CHAT_PROMPT` 独立 `{profile_section}`（`RAG_CHAT_PROFILE_SECTION`）注入在 `对话历史` 与 `参考资料` 之外，明确写明不视为证据、严禁作 `[n]` 引用，也不进入 `citations`。
- L2 每次请求送入模型的历史最多取当前会话最近 6 条（总字符预算 `min(5000, max(400, int(max_context_tokens * 0.25)))`，单条上限 1200 字首尾压缩，请求副本截断不改 DB 原文）；不写入 `.noteai/memory/`，不调用 LLM 做历史摘要或用户信息提取。对话消息本身持久化在 `.noteai/chat/chat.db` 供重开对话恢复展示。
- RAG 返回知识回答与引用，不暴露移动、创建、归档等文件操作工具；文件操作由 CLI Agent 执行。
- 云同步引擎与实验入口已全部移除；若未来重新引入，必须带「实验」标识。
- RSS 订阅、手动拉取、导入与相关定时器已全部移除；Sidecar 启动后不创建任何 RSS 任务。
- 已安装并选中的 CLI Agent 显示为可直接执行，不再出现“执行通道尚未接入”。
- API Key 和 Token 不写入系统钥匙串或工作区明文配置；持久化文件位于 NoteAI 应用环境目录，使用明文内容 + 0600 最小文件权限。
- **默认模型配置**：`AppConfig` 默认 `api_base = "https://api.deepseek.com"`、`model_name = "deepseek-flash"`、`disable_thinking = True`（与 DeepSeek 官方 `deepseek_web_search` 推荐模型及非思考搜索模式对齐，配置 Key 并开启「联网 AI 搜索」即走原生服务端联网工具，无需手改模型名）。首启引导默认预填该组合的输入框 `value` 与选中态（修复原先只填 placeholder、留空提交回退 `api.openai.com`/`gpt-4` 的 bug），`_save_api_config` / `_test_api_config` / `test_api_connection` 缺省值同步为 `deepseek-flash`。已显式保存过的用户 `api_base`/`model_name` 与 `NOTEAI_API_BASE`/`NOTEAI_MODEL_NAME` 环境变量覆盖优先，不被默认值覆盖；首启仍保留 OpenAI 兼容与本地 Ollama 预设供手动切换。

### 5.2 P0.5 WIKI 与增量索引一致性

- `wiki/WIKI.md` 是主题目录和全局标签目录的统一数据库；标签区由 NoteAI 管理，不再生成 `wiki/tags.md`。
- 单篇笔记的 `tags` 仍写在 Markdown frontmatter；全局标签列表及其文件引用由 `WIKI.md` 汇总，允许保留尚未关联文件的空标签。
- 启动同步只在主题、文件、摘要或标签索引不准确时写入 `WIKI.md`；内容准确时不更新时间戳、不改文件 mtime。
- WIKI 标签区使用显式托管标记，主题解析器不得把标签标题识别为主题。
- RAG 增量状态统一使用 `.noteai/rag_index/file_manifest.json`，不再以 `rag_index_state.json` 判断文件是否需要索引。
- 新增、修改和删除文件都通过同一 manifest 差异计算；稠密向量、zvec 内置 FTS 稀疏索引与 metadata 全部写入成功后才原子提交新 manifest（不使用独立 BM25/IDF 索引文件）。
- 增量失败时保留旧 manifest，使下次运行继续修复，不能把失败文件误标记为已索引。

### 5.3 CLI 输出呈现

- CLI Agent 最终回答统一按安全 Markdown 渲染，支持标题、列表、表格、引用、链接及代码块。
- Inspector 窄栏中 Markdown 正文固定使用统一阅读字号；标题通过字重和间距建立层级，不使用突兀的大字号。
- 思考进度、工作流和工具调用采用同一套可折叠过程卡片：运行中显示状态，结束后默认折叠。
- 原始终端控制符、协议 JSON 和系统噪声不得混入最终回答；过程信息与最终回答必须视觉分层。
- 不主动展示模型私有 chain-of-thought；仅展示 CLI 明确返回的可见 reasoning/progress 摘要。
- CLI 单次运行固定采用 Answer First 顺序：`Final` 默认展开并位于最前，`Reasoning` 与 `Tools` 位于其后且默认折叠；事件到达顺序不得改变这一层级。
- 当前注册的外部 CLI 只有 **OpenCode、Codex、Gemini、Kimi** 四家（无 Claude Code）。模型覆盖输入（`model`）四家均透传；`skip_permissions` 当前默认为 `true`（子进程 `stdin` 为 `DEVNULL` 非交互执行；工作区强约束与 macOS `sandbox-exec` 写沙箱等安全边界已按 D3+D1+G5 落地，见 §12.7 与 §5 下方 CLI 说明；D2 人工批准桥未做）。

## 6. 划词智能检索（已实现）

用户在笔记中选中词句或段落后，可从浮动工具条发起解释、知识库检索、笔记搜索或联网搜索，不打断阅读与写作。

### 6.1 用户体验

选中文本后，在选区附近显示极简浮动工具条：

| 动作 | 行为 |
|---|---|
| 问知识库（默认/auto） | 先流式输出 LLM 快速解释；随后自动补本地知识库证据（检索走本地证据链路，不做 LLM 联网意图分流，两段合并保留） |
| 搜笔记 | 打开本地全文搜索 |
| 联网搜索 | 先流式输出快速解释，再显式强制联网补充（`selection_route=web`）：DeepSeek 白名单模型可用原生 `deepseek_web_search` 工具，否则客户端 Bing 优先、失败回退 DuckDuckGo、Baidu |

快速解释不声明为已验证结论；后续的“知识库补充”带本地引用，“联网补充”带可点击网页来源。

### 6.2 产品边界

- 划词功能只负责解释、查找、补充背景。
- 不自动写回当前笔记。
- 若要插入结果，必须显式点击「插入当前位置」或「追加为补充说明」。
- 文件移动、创建、归档等操作继续交给 CLI Agent。
- RAG 仍然只做「问知识库并给引用」，不做文件操作。

### 6.3 查询构造与路由

选中文本较短时传递选区所在上下文（段落/选区上下文最多 2000 字符），避免短词误解释。

快速解释提示词统一存放在 `prompts/yaml/rag_assistant.yaml` 的 `SELECTION_QUICK_EXPLAIN_PROMPT`（不在代码内联）：

```text
你在帮助用户阅读笔记。先给出简洁、明确的快速解释；这不是检索结论，不要编造来源。

选中文本：{selection}
当前文件：{current_file}
上下文：{context}
```

路由与长度规则（以 `selection-tools.ts` 与 `rag_handler.py` 实现为准）：

- 选区归一化后长度 `< 2` 字忽略；`> 800` 字截断为前 800 字（`MAX_SELECTION_CHARS = 800`）；跨不兼容选区范围的选择不触发浮条。
- 请求带 `selection_lookup=True`：先流式输出快速解释，再推分隔行与第二阶段补充内容。
- 路由**仅尊重显式 UI 覆盖**，不做 LLM 意图分类分流：`selection_route` 为 `web` 时第二阶段走联网补充（`intent="web"`）；其余（含 `auto` 与「问知识库」）走本地 `_answer_with_rag`（内部标记 `selection_lookup=True` 不会触发常规问答的自动联网增强，保持纯本地补充证据）。
- 两段文本在 `rag_chat_done.answer` 中按 `answer_prefix` 合并返回，因此最终气泡、前端 `_chatHistory` 与 `chat.db` 落库的都是「快速解释 + 分隔线 + 补充答案」完整全文（本分支已修复原先第二阶段覆盖第一段的问题，并有真实 `_finish_chat` 回归测试）。


## 7. 统一 Inbox（已实现）

统一 Inbox 复用既有任务与队列文件，不另建第二份人工待办库。`_get_all_pending` 快照调用的 `collect_pending_items()` **当前实际产出以下 9 类 `type`**：

1. `ingest`：未完成、取消、失败或中断的入库状态；
2. `convert_fail`（文件转换失败）、`cascade_fail`（主题综述生成失败）与 `semantic_materialize_fail`（语义派生页物化失败，读取 `.noteai/semantic_materialize_failures.json`；支持重试 `retry_semantic_materialize` 或忽略 `dismiss_semantic_materialize_failure`，下次成功物化自动清除对应条目）：支持逐项重试或忽略；
3. `topic`：主题归属待确认项（`.ai` / pending topics 队列；支持选择目标主题或保留当前）；
4. `lint`：知识库健康检查问题（按当前文件状态过滤过期项，断链等走对应修复动作）；
5. `merge_candidate`（笔记合并候选）与 `topic_merge_candidate`（相似主题合并候选）：后台维护自动将候选标记为已处理（不自动改写/合并笔记与主题目录），不再残留为人工待办；
6. `entity_quality`：语义实体质量巡检问题（详情见 §10.12）。

**链接建议与 Inbox 的现状（重要边界）**：

- 代码**不产出** `link` / `link_batch` 类型的 Inbox 项（G6 L-A 已落地）：`pending_items._PRIORITY` 只含上述 9 类真实类型键，前端 `pending.ts` 与 `home.ts` 已无链接卡片/链接计数分支及相关 locale 键（`test_pending_items.py` 防回归锁定）。链接不在 Inbox 展示，也不在首页待办按链接计数。
- 链接建议的实际处理路径是：后台维护任务中的 `pending_automation.auto_resolve_pending` 在 `pending_auto_enabled`（默认 True）开启时执行 `_auto_confirm_links()` 批量自动确认；语义工作台「双向链接」分类与工作台链接详情也可查看/处理链接。弱启发式补链与 `_SEMANTIC_SHARE_MIN`（=6）门槛继续遵守 AGENTS §7 的历史反爆炸规则（不要把共享标签/邻居传播等弱边挂回）。

每项携带稳定类型、优先级和可执行动作。首页、Inbox 与标题栏的状态查询必须是**只读快照**：`_get_all_pending` 同步阶段只读 `collect_pending_items` 与主题候选标签，**不得在快照 RPC 里同步执行全库断链修复、文件移动或索引重建**。清理、错位阈值自动移动与自动确认由 `schedule_pending_maintenance` 触发的去重后台任务（`pending_maintenance`）执行；大工作区中状态 RPC 应在 2 秒内返回。后台请求失败必须在对应界面转成可理解的状态提示，不得产生全局未处理 Promise rejection。

主题错位待办采用自动处理：后台维护/刷新待办计数使用当前内容计算错位建议；当建议实际判定分数大于或等于用户设置的自动分类阈值（`topic_auto_assign_threshold`）且自动分类总开关开启时，移动笔记（可回退）、更新 frontmatter、同步 WIKI，并异步更新受影响主题的综述。低于阈值的错位建议由后台自动记录「保留当前主题」处理结果，不再进入 Inbox 等待人工确认。显示分数使用实际判定分数，不用四舍五入百分比参与比较。

自动消化仅做**可回退的主题移动或建议标记已处理**：内容合并、主题合并、删除原笔记与冲突处理不自动执行，但对应候选会被自动标记为已处理以保持收件箱为空（转换与综述失败按后台重试策略处理，重试达上限后自动移出队列，不等于删除原稿）。

网页下载本身已按规范化来源 URL 去重（重复 URL 跳过并返回 `duplicate: true`）；网页采集任务作为独立条目纳入 Inbox 聚合当前未接入（如需补齐纳入提案评审）。


## 8. RAG 引用完整性

- 普通 AI 对话默认进入工作区 RAG；常规问答在 `rag_web_search_enabled` 开启时（默认关闭，需用户在 设置 → 知识问答 →「联网 AI 搜索」显式开启）按 **A2 按需策略**补充联网搜索：先本地检索，仅在非寒暄问题满足「含强时效词（最新/今天/汇率/实时等或英文 latest/news 整词）｜缺口题型 `gap`｜无本地可引原文（综述/图谱背景/backlink 不算）｜本地原文最高 `score` 低于 `hyde_threshold`（默认 0.33）」任一条件时才触发联网——本地命中良好时客户端零网页抓取、原生模型也不声明 `tools`，提问词零外发。触发联网时：DeepSeek 官方 API 白名单模型用服务端 `deepseek_web_search` 工具并把 `annotations` 转为可点击网页引用，其他 provider 回退客户端检索；开关关闭时常规问答不发出任何网页搜索请求、不声明联网工具；划词「问知识库」仍只走本地证据，划词菜单显式选「联网」属单次主动指令，不使用 LLM 将 chat/general 静默分流到无检索回答。
- 当前打开笔记仅作为向量检索候选，与其他笔记共同排序；只有进入最终证据集时才可引用。
- 候选整数编号在**送入模型的上下文**中按进入【可引用原文】的顺序分配（本地 Notes 原文在前，联网补充网页候选续接在后）；结构化对象、关系与关系路径使用独立的 `O1`/`R1`/`P1` 编号（其中 `P` 段提示词明确要求不得写成引用）。**展示层对最终引用子集连续重编号为 `[1..K]`（提案 G2 已落地，`chat_support.renumber_cited_subset`）**：先对原始回答按全量候选归一化全角 `【1】` 与合并写法 `[1,2]` 为 `[1][2]` 并剔除越界编号（如 `[9]`），用 `json.JSONDecoder().raw_decode`（行首锚定哨兵）剥离 `SUGGESTIONS_JSON` 后，在正文里按 `[n]` **首次出现顺序**把实际引用的数字编号单次 `re.sub` 映射为 `1..K`（绝不循环 `replace`，编号互换如旧 `[2]`→新 `[1]`、旧 `[1]`→新 `[2]` 也不会二次替换串号），同步生成重编后的 `citations` 子集（每项 `index` 与正文一致、顺序按正文首现、复制 dict 不改入参）；`O1`/`R1` 保持原形式；追问建议里的数字编号同步用同一映射表替换，指向正文未引用旧编号的 `[n]` 去掉并收敛空格（避免错指重编后的其他来源），无建议时仍用模板兜底。哨兵里的 `[n]` 不会把未引用来源拉进列表。流式过程中 `answer_with_rag` 的 `RagChatChunkBatcher(hold_sentinel=True)` 独立扣留尾部与行首哨兵 `\nSUGGESTIONS_JSON:` 前缀匹配的部分，确认哨兵后不再向 UI 转发后续 token（定时器也不放出扣留尾；误匹配前缀立即放出、flush 时未确认哨兵则放出全部残余），因此正文流式输出时不再闪现 `SUGGESTIONS_JSON:[...]` 机器字符；完整哨兵仍保留在 LLM 返回字符串供 `raw_decode` 解析。底部卡片按类型分节时保留各条 `cite.index` 不变（组内编号递增、跨组以角标数字与正文对应），实现角标与来源严格一一对应且无跳号。
- **句级与方面级引用标注（引用边界）**：`rag_assistant.yaml` 要求每一句包含事实、数据、观点或结论的话都在**句末标点之前**紧随支撑它的编号（如 `……[1]。`），不只在段末统一挂一个编号；多源共同支撑写 `[1][3]`；库内与网页或不同来源的不同方面**分句写、分别标注**，不跨来源共用句末一个编号。模型自有知识/推断补充句须注明「（通用知识补充）」且不挂 `[n]`。联网引用规则按模式注入 `{web_citation_rule}`（`RAG_CHAT_WEB_RULE_CLIENT` / `RAG_CHAT_WEB_RULE_NATIVE`）：客户端抓取模式手写【联网搜索】块的 `[n]`；DeepSeek 原生模式本地 `[n]` 仍手写，网页引用不手写编号/网址而由服务端 `annotations`（`url_citation` 的 `start_index`/`end_index` Unicode 码点区间，官方在最后一个带 `finish_reason` 的 chunk `delta` 一次性下发，已于 2026-12-24 用真实 `deepseek-flash` 流式响应实测确认：`delta.annotations` 在 `finish_reason="stop"` chunk 一次性下发 2 条区间，插入点精确落在句号之前）精确插入到对应句子末尾，prompt 引导每个网页信息点单独成句、一句聚焦一个方面以便区间落准。流式 `_capture_stream_metadata` 对 `annotations` 做幂等合并（兼容累计快照或分片增量网关，不重复插入）。
- **引用来源边界的前端标识**：正文 `[n]` 按钮与底部来源卡片按来源类型区分——本地笔记用主题主色（徽标「笔记」）、网页来源用独立紫色系 `--color-link-outgoing`（徽标「网页」，点击新窗口打开 URL）、结构化对象用点线下划线（徽标「对象」，点击打开语义工作台详情）；底部卡片在存在多类来源时按「知识库笔记 / 联网网页（外部来源）/ 知识库对象」分节展示（`groupCitationsByOrigin` 只分组不改组内顺序与 `cite.index` 编号；仅一类来源时不额外显示分组小标题）。角标悬停提示标明「知识库笔记 / 网页来源 / 知识库对象」+ 标题 + 行号。代码块、行内代码、链接、script/style 内的 `[n]` 文本不转成引用按钮，避免代码下标被误标为引用。
- 主题综述可作为**讲解骨架**进入问答上下文，用来组织「已知 / 要点 / 缺口 / 下一步读哪几篇」；不得作为 `[n]` 引用来源，也不能单独充当事实。
- 关联笔记、backlink、topic_tree 不进入可引用 `[n]`（`backlink`/`topic_tree` 在组装时跳过）；LightRAG 图谱文本等无单一可跳转原文路径的背景块只进【图谱背景】段落、不占 `[n]` 编号。联网补充网页证据放在【联网搜索】独立段落（`rag_assistant.yaml` 要求引用时说明来自联网补充，不冒充知识库原文）。
- 每个由资料支撑的事实或结论必须紧随有效编号（本地 `[n]` 或对应网页编号，句级落点）；综述有概述但原文未检索到时，须写明缺少可点开的原文。知识库既无综述也无原文时应明确说明。

## 9. 智能整合与 Chunk 相似度地图（v3.2）

### 9.1 产品目标

系统自动发现重复、重叠或高度相关的笔记与主题，将可解释的候选送入统一 Inbox。AI 只在用户明确发起时生成整合稿或主题名称；默认不删除原笔记。

### 9.2 笔记合并候选

候选发现不调用 LLM，复用现有 Chunk 与 embedding，使用两条独立规则：

1. **内容重叠规则**：Chunk 两两余弦相似度不低于 `0.86`，且较短笔记至少 `60%` 的 Chunk 在另一篇存在匹配。
2. **语义相关规则**：标题相似度不低于 `0.82`；主题相同或主题相似度不低于 `0.85`；内容 Chunk 综合相似度不低于 `0.68`；最终综合分不低于 `0.76`。

综合评分权重：内容相似度 50%、标题相似度 25%、主题相似度 15%、Chunk 覆盖率 10%（`duplicate_review.py` 实测权重 `0.5/0.25/0.15/0.1`）。上述数值对应默认 **`balanced`（平衡）档**；代码 `_MERGE_PRESETS` 另内置 `conservative`（重叠 0.90/覆盖 0.70 等更严阈值）与 `aggressive`（重叠 0.80/覆盖 0.50 等更宽阈值）两档（由 `merge_preset` 选择，`merge_overrides` 可覆盖具体数值键）。

相似笔记先聚成候选组，避免生成大量两两重复项。一次最多整合 5 篇，用户可以从候选组中取消笔记。候选项必须展示触发原因、匹配 Chunk、覆盖率和综合分。

### 9.3 合并与删除安全边界

- 候选只自动进入 Inbox；用户点击“审阅合并”后才调用 LLM 生成整合稿。
- 默认生成新整合稿并保留全部原笔记。
- 删除授权仅对本次合并有效，不提供长期全局自动删除开关。
- 删除前逐篇展示文件名并二次确认，优先移入系统废纸篓，不做不可恢复删除。
- Chunk 分为重复、互补和冲突：重复内容保留更完整表达，互补内容按章节合并，冲突内容同时保留并标注来源。
- 检测到日期、数字、结论或否定关系冲突时，整合稿标记“存在待确认冲突”；冲突处理完成前禁止删除原笔记。
- 整合稿保存逐段来源映射。

### 9.4 相似主题整合

`balanced` 档主题候选阈值要求主题名相似度不低于 `0.88`（`topic_name`），且两边笔记内容聚类相似度不低于 `0.72`（`topic_content`；`conservative` 档为 0.90/0.76，`aggressive` 档为 0.84/0.66）。主题相似不能直接触发笔记内容合并。

主题合并流程：

1. 候选进入 Inbox，用户发起审阅。
2. LLM 读取主题名、综述与代表性 Chunk，提供 3 个新主题名及命名理由。
3. 用户选择或编辑新名称，预览迁移笔记、同名冲突与受影响综述。
4. 用户确认后更新目录、frontmatter、WIKI、索引与综述。
5. 两个旧主题名写入 `.noteai/topic_aliases.json`，统一映射到新主题。
6. 同名文件不覆盖，进入逐项冲突处理；旧目录清空后才删除。

### 9.5 全库 Chunk 相似度地图（后期 Pending）

本节仅保留后期产品定义，不进入 v3.2 当前开发范围。当前版本仅允许在智能合并候选扫描内部使用 Chunk 相似度，不提供全库关系图、距离画布、相似度矩阵或分层可视化入口，也不得在应用启动时构建关系图。

所有 Chunk 参与关系计算，但不绘制全量两两连线。每个 Chunk 默认仅保留 Top 6 近邻，并过滤低于阈值的边。

- 主题层：默认视图，展示知识簇、孤岛和主题间距离。
- 笔记层：放大主题或选择主题后展开笔记节点。
- Chunk 层：继续放大或选择笔记后展开 Chunk；点击节点显示原文、所属笔记、章节、距离和相似 Chunk。
- 支持网络图与相似度矩阵。
- 节点距离表达余弦距离，连线粗细表达相似度。

关系图独立保存为可续跑的稀疏图。入库时只更新新增或变化 Chunk 的近邻；删除或移动时同步处理节点。启动只校验版本与文件指纹，不重新计算全图。模型、Chunk 规则或参数变化时提示用户手动重建。

### 9.6 界面与视觉系统

笔记主工作区保持目录 / 笔记列表 / 正文三栏结构（右侧检查器面板按需展开），顶部标题栏当前提供「**笔记 / 图形 / 对话**」三态视图切换（`view-mode.ts`），不再使用旧“资料 / 阅读 / 关系”工作模式分栏命名。关系图在图形面板内展示，AI 对话可整页展开也可在检查器使用。Inbox 保留顶部待办图标与数量徽标；点击后稳定切换到完整待办内容页。

视觉继续使用现有蓝色作为主要操作强调色；整理重点是减少无效装饰、统一间距和交互状态，而不是更换品牌色或隐藏核心导航。保留浅色、深色、纸张、跟随系统四种主题及清晰键盘焦点。

### 9.7 性能与验收标准

- 后期 Chunk 图目标支持至少 10,000 个 Chunk、每个 Top 6 近邻；该指标不作为 v3.2 当前版本发布门槛。
- 合并候选扫描不调用 LLM；只有生成整合稿和主题命名时调用。
- 任何原笔记删除都必须存在本次操作的一次性授权记录。
- 人工标注测试集中，进入 Inbox 的合并候选准确率目标不低于 85%。
- 浅色、深色、纸张、跟随系统四种主题偏好下，笔记 / 图形 / 对话三种视图模式、Inbox、编辑器与关系图均可读可操作。

## 10. 语义知识编译器与全量实体知识库（v4.1）

> **模型范围说明（C2b 之后）**：命题（Claim）层与独立 Evidence 表已随 C2b 下线，当前语义模型只有 Document / Block / Entity / Concept / Relation（及 Mention、Alias、TopicState 等派生结构），**不再有任何 Claim 抽取、Claim 门禁或命题治理要求**。被删除的 Claim 版章节全文可在 git 提交 `8033cd1` 查阅。

### 10.1 问题陈述与成功定义

早期“编译”主要是清理转换后的 Markdown 并按主题生成综述，缺少稳定的结构化中间层，导致实体/概念跨笔记难以对齐、修改或删除来源后旧视图难以及时更新。语义知识编译器把 `Notes/` 视为不可变源稿，抽取受控类型的实体、概念与关系并物化为主题语义视图、聚合页与查询上下文。

成功标准（与当前实现边界一致）：

- `Notes/` 原文不被语义编译器改写；所有语义对象与关系都能追溯回来源文档/块或规则派生来源。
- 抽取出的 Entity、Concept 能在工作台与 `wiki/semantic/` 聚合页查询，并保留来源提及位置。
- 单篇笔记新增、修改或删除时只重编变化块，并按依赖范围刷新受影响的聚合页、主题状态与主题语义页，不触发无关主题重编。
- 任一抽取或物化阶段失败时保留上一版可用物化产物（原子替换、临时文件先写后换），下轮可按状态续跑。


### 10.2 输入与输出契约

输入：

- `Notes/**/*.md` 正文、规范 frontmatter 与主题文件夹路径（扫描排除点文件、忽略目录与综述等非源稿文件，具体规则见 `compiler.py` 扫描器）。
- 可选的原件来源、URL、日期等 frontmatter 元数据。
- `schema.md` 与 `.ai_memory/project_rules.md` / `.noteai/workspace_rules.json` 中的工作区规则。

输出：

- `.noteai/compiler/semantic.db`：SQLite 库，当前建表来自 `store_base.py` / `store_*.py`：`documents`、`blocks`、`block_extractions`、`concepts`、`entities`、`relations`、`semantic_mentions`、`entity_aliases`、`concept_aliases`、`dependencies`、`compile_runs`、`review_queue`、`semantic_audit_log`、`semantic_change_log`、`schema_meta`（**没有** Claim/Evidence 表）。
- `.noteai/compiler/manifest.json`：编译器版本、Schema 版本、输入哈希与最近成功构建信息（以 `compiler.py` 写入字段为准）。
- `wiki/semantic/实体.md` 与 `wiki/semantic/概念.md`：按类别聚合的单一实体页与单一概念页（收录规则见 §10.8.1）。
- `wiki/semantic/{一级主题}_语义.md`：按一级主题聚合的语义页（下属子主题作为嵌套小节合并呈现，不覆盖 `wiki/*_综述.md`）。
- 主题 `TopicState` 物化产物（`topic_state.py`）与既有 `wiki/*_综述.md`（主题综述由级联综述链路基于源笔记生成，不是语义物化器直接复制的骨架）。
- RAG 的 zvec 向量 + FTS 文档块索引为派生查询索引，不是语义事实来源；单 Entity/Concept 不建独立 Markdown 页（旧逐对象页由 `_cleanup_legacy_pages` 清理）。


### 10.3 SKIR 最小模型

当前语义对象模型：

| 对象 | 含义 | 物化 / 呈现方式 |
|---|---|---|
| Document | 一篇源笔记及其当前内容哈希/主题 | 语义库记录，不单独建页 |
| Block | 标题路径下的段落/表格/代码块等稳定块 | 语义库记录，带来源与行/块信息，不单独建页 |
| Topic | 来自 `Notes/` 文件夹的主题（最多三层） | 生成 `wiki/semantic/{一级主题}_语义.md` 中的相应主题小节；主题综述走级联链路 |
| Concept | 可复用的知识概念 | 工作台「实体与概念 → 概念」列表与详情；收录进 `wiki/semantic/概念.md` 聚合页（门槛见 §10.8.1） |
| Entity | 人物、组织、产品、模型、协议等受控类型实体 | 工作台「实体」列表与详情、实体质量巡检；收录进 `wiki/semantic/实体.md` 聚合页 |
| Relation | 两端实体/概念或对象与文档之间的受控类型边 | 图谱、工作台详情相关对象、检查器关系区与 RAG 关系上下文 |

**关系类型固定为 13 类**（`python/sidecar/semantic/relation_types.py` 的 `RELATION_TYPES` 是代码单一事实源，字段含 `tier`、`directed`、`transitive`、`neighbor`、`shortest_path`、`rag_evidence`、`pending`）：

| code | 中文 | 方向（`directed`） | tier | 当前真实写入来源 |
|---|---|---|---|---|
| `IS_A` | 属于 | 有向 | `llm` | LLM 抽取（前 8 类） |
| `PART_OF` | 组成 | 有向 | `llm` | LLM 抽取 |
| `USES` | 使用 | 有向 | `llm` | LLM 抽取 |
| `APPLIES_TO` | 适用于 | 有向 | `llm` | LLM 抽取 |
| `DERIVES_FROM` | 源自 | 有向 | `llm` | LLM 抽取 |
| `PRECEDES` | 先于 | 有向 | `llm` | LLM 抽取 |
| `REQUIRES` | 需要 | 有向 | `llm` | LLM 抽取 |
| `CAUSES` | 导致 | 有向 | `llm` | LLM 抽取（`pending=True` 默认待确认） |
| `SAME_AS` | 同一对象 | 对称（`directed=False`） | `manual` | **预留枚举/闸门；生产代码当前无写入入口**（实体合并直接改写边端点 ID，不写 `SAME_AS` 自环边） |
| `COMPARES_WITH` | 对比 | 对称 | `manual` | **预留枚举/闸门；当前无自动写入入口** |
| `CONTRADICTS` | 冲突 | 对称 | `manual` | **预留枚举/闸门；当前无自动写入入口** |
| `SUPPORTS` | 支持 | 有向 | `manual` | **预留枚举/闸门；原设计指向已下线 Claim，当前无写入入口** |
| `MENTIONED_IN` | 出现于 | 有向 | `rule` | 规则重建（`store_object_relations.py`：source=实体/概念 ID，target=文档 ID，按文档去重建一条结构边） |

**对称与派生集合**：

- `directed=False` 的对称类型（`SAME_AS` / `COMPARES_WITH` / `CONTRADICTS`）查询时双向展开（存储与去重由存储层处理；新增/修改以 `relation_types.py` 的 `SYMMETRIC_RELATION_TYPES` 为准）。
- 常用派生集合（全部由 `relation_types.py` 导出，禁止在业务代码写死）：`RELATION_TYPE_CODES`、`RELATION_TYPE_LABELS`、`LLM_RELATION_TYPES`（8 类）、`SYMMETRIC_RELATION_TYPES`、`PENDING_RELATION_TYPES`（含 `CAUSES`）、`SHORTEST_PATH_RELATION_TYPES`、`CLOSURE_RELATION_TYPES`、`RAG_EVIDENCE_RELATION_TYPES`。新增/调整类型规则：负责人已拍板 G1 保留 13 类、不改 `relation_types.py` 总量约束代码（不收敛 9 类、不补写代码入口），且所有类型集合仍从 `relation_types.py` 单一事实源导出；关系类型集合后续若变化，由关系整合消化引擎（本节下方，已落地）按元数据自动承接处理，无需改消化代码。

**写入分级与校验（对应 `extractor.py` 实测逻辑）**：

- **规则派生 `MENTIONED_IN`**：不调用 LLM。按受影响文档先删旧 `MENTIONED_IN` 再依 `semantic_mentions` 重建（`origin='rule'`、`edge_status='active'`、`confidence=1.0`、无单块 `block_id`，块的精确位置查 `semantic_mentions`）；文档删除时同步清理指向它的 `MENTIONED_IN`。
- **LLM 抽取前 8 类（`LLM_RELATION_TYPES`）**：
  - 只接受这 8 类 code（其余类型计数拒绝丢弃，不炸整块）；端点 `source`/`target` 规范化后必须属于**同一 Block 内已通过实体/概念噪声门禁的抽取对象**（`canonical_name` 匹配）；`source == target` 自环拒绝。
  - `evidence` 非空且**去除全部空白字符后**必须是来源 Block 正文去空白后的子串，否则该条边丢弃并计入 `relations_evidence_rejected`。
  - 同一 Block 内按 `(source, relation, target)` 去重，单 Block 上限 `_MAX_RELATIONS_PER_BLOCK = 8` 条。
  - `CAUSES` 以 `pending` 状态写入，经状态更新确认后才作为 active 边消费（其余 `LLM_RELATION_TYPES` 按默认 active 规则处理，以存储层写入状态为准）。
- **人工/流程（`manual` 4 类）**：当前 `update_relation_status` 只能更新**已存在关系**的审核状态（不新建关系）；`entity_merge.py` 合并实体时事务性重接/合并已有关系端点并写审计与去重，不生成 `SAME_AS` 边。无跨类型/高置信自动建边以外的黑箱补边。

**不建边的内容与反膨胀约束**：

- 共现不建「相关」兜底边（旧 `RELATED_TO` 已于 2026-12-18 下线；`MENTIONED_IN` 只表达对象出现在哪个文档的结构事实）。`quality.py` 的「孤立」判断也明确不把 `MENTIONED_IN` 算作受控语义关系。
- 相似度只在检索排序时计算，不固化成相似度边；`DEMO.md` 也明确当前关系边来自 8 类 LLM 抽取 + 结构边。
- 作者、组织、地点、指标值等属于对象字段；主题归属用 `documents.topic`；笔记之间的显式双向引用继续由 `.links.json` 链接索引承载，不进入语义关系表。

**边元数据**：`relations` 记录 `origin`（`rule` / `llm` / `manual`）、`edge_status`（`active` / `pending` / `rejected`）、`confidence` 与 `evidence_text`（规则 `MENTIONED_IN` 边的 `evidence_text` 为空串、块位置走 `semantic_mentions`）。置信度表示抽取可靠程度，不表示命题真伪概率。

**查询闸门（字段定义见 `relation_types.py`）**：

- 邻居/工作台关系导航：`neighbor=True`（当前 13 类都开启，含 `MENTIONED_IN` 用于结构导航）；`pending` 状态边在需要处淡化或单独状态筛选，具体过滤由调用接口决定。
- 两节点最短路：`SHORTEST_PATH_RELATION_TYPES` 排除 4 个 `manual` 类型（`SAME_AS`、`COMPARES_WITH`、`CONTRADICTS`、`SUPPORTS` 的 `shortest_path=False`），保留其余 9 类。
- 传递闭包：`CLOSURE_RELATION_TYPES` 仅 `IS_A`、`PART_OF`（`transitive=True`）；最大深度不超过 5 层。
- RAG 证据扩展：`RAG_EVIDENCE_RELATION_TYPES` = `MENTIONED_IN` + 8 个 `LLM_RELATION_TYPES`（结合 `active` 状态过滤）；问答正文中关系证据用独立 `R` 编号作辅助推理，`relation_context` 单跳展示时排除 `MENTIONED_IN` 纯结构边，不以关系证据替代 `[n]` Notes 原文。
- **`rejected` 查询闸门统一（v4.4.22 起）**：`edge_status = 'rejected'` 的边在语义关系星云图（`graph_data._load_relation_edges`）、对象详情（`detail.py`）、对象聚合页（`object_wiki.py`）与检查器笔记语义区块（`workbench.py`）一律隐藏，与最短路/邻居默认排除及 RAG 仅读 `active` 保持一致；`pending` 边仍在图上淡化展示并在待确认面板列出供人工审阅。

**关系自动整合消化（已落地，`python/sidecar/semantic/relation_digest.py`）**：

- **零类型硬编码、承接类型变化**：引擎运行时用 `RELATION_TYPE_CODES`、`SYMMETRIC_RELATION_TYPES`、`PENDING_RELATION_TYPES`（均源自 `relation_types.py`）判断合法类型、对称方向与默认状态，模块源码不含任何具体关系类型代码字符串（`test_relation_digest.py` AST 校验）。未来 `relation_types.py` 元数据集合或类型增减时自动进入整合消化，不需要在消化代码里逐类型补分支。
- **规范整合（纯 SQLite 单事务，不调 LLM、不改 Notes）**：清理未注册类型行、自环边与端点已删除/非 active 的悬空边（合法端点域包含 active 实体/概念及 `documents`，保留规则结构边）；对称关系统一 `source_id < target_id` 规范序；同「块 + 证据键 + 规范三元组」的重复/反向重复行合并为一条（`confidence` 取最大、状态按 `rejected > active > pending` 保护人工驳回），**保留不同块证据行**以维持图谱 `weight = COUNT(DISTINCT block_id)` 权重。支持 `only_object_ids` 限定范围（实体合并只清理本次 keeper 相关边，绝不清除无关自环或无关边）。
- **人工审核决策持久化（`relation_decisions` 表）**：`update_semantic_relation_status` 更新 `active`/`rejected`/`pending` 时，按「`COALESCE(block_id,'')` + 规范三元组」写入决策；`save_block_extraction` 块重抽插入新边后同事务回放决策（修复原先 `DELETE WHERE block_id` 重插导致人工驳回/确认在下次编译被重置的缺陷）；`entity_merge` 显式合并与 `merge_duplicate_entities` 同名自动合并同步重映射决策并重算规范三元组键（自环决策丢弃）。
- **待确认自动消化（`pending` 类型按元数据识别，不做全局盲确认）**：仅对 `edge_status = 'pending'` 且未被人工显式挂起（决策 `pending`）的行：同规范三元组在本轮运行前已有 `active` 行 → 吸收为 `active`（保留该块证据行，计入 `absorbed_into_active`）；否则跨 `relation_digest_min_documents`（默认 2，配置可调 1–20）个独立源文档且 `confidence >= relation_digest_min_confidence`（默认 0.6）→ 提升为 `active`（计入 `corroborated_promoted`）。单次运行提升上限 `max_promotions`（默认 500）防长事务，达到上限置 `promotions_capped=True` 留待下轮。其余未达门槛的 `pending` 边原样保留在待确认列表供人工审阅，不自动驳回（遵循置信度表示抽取可靠程度而非命题真伪概率）。
- **触发点、开关与 RPC**：自动在批量语义编译抽取后、物化之前运行（结果写入 `compile_semantic_batch` 返回的 `stats["relation_digest"]`，受影响文档并入本轮一次物化，异常仅记入 `stats["failures"]` 不拖垮编译）、`retry_failed_blocks` 末尾（含无失败块时的消化）以及后台维护 `run_pending_cleanups_if_due` 调用的 `run_relation_digest_if_due`（每工作区节流 ≥60s，仅在有实际边变更时才触发物化）。`relation_digest_enabled`（默认 True）可在 设置 → AI 功能 → 语义知识库「关系自动整合消化」关闭；同卡片提供「立即整合消化关系」按钮手动执行并刷新星云图。RPC `digest_semantic_relations`（`slow=True`、`method_timeouts` 120s、参数模型 `RelationDigestParams` 支持 `dry_run`、`auto_confirm`）支持 `dry_run=True` 经 SAVEPOINT 完整试算后回滚、零落盘。每次非试算运行后把摘要写入 `schema_meta` 键 `relation_digest_last_run` 供查询，有变更时触发受影响聚合页 best-effort 原子物化。
- **实体合并自身修复**：`entity_merge` 改写边端点后现在先按 `SYMMETRIC_RELATION_TYPES` 规范端点顺序再按原键去重，并在提交后对 keeper 范围做一次 `auto_confirm=False` 的结构整合，消除原先合并产生的反向重复对称边。

**历史已合并下线类型**：早期 `DEFINED_BY` / `INSTANCE_OF` / `MADE_OF` / `MEMBER_OF` / `STEP_OF` / `DEPENDS_ON` / `CAPABLE_OF` / `USED_FOR` / `ENABLES` / `MOTIVATED_BY` / `BASED_ON` / `EXTENDS` / `IMPLIES` / `REPLACES` / `SYNONYM_OF` / `ALIAS_OF` / `CLOSE_MATCH` / `CONTRASTS_WITH` / `OPPOSITE_OF` 等已按下表思想并入现有 13 类或交由链接索引/字段承担，不再是当前合法抽取类型（以 `LLM_RELATION_TYPES` 校验为准）：`DEFINED_BY→MENTIONED_IN 来源提及`、`INSTANCE_OF→IS_A`、`MADE_OF/MEMBER_OF/STEP_OF→PART_OF`、`DEPENDS_ON/CAPABLE_OF→USES`、`USED_FOR→APPLIES_TO`、`ENABLES/MOTIVATED_BY→CAUSES`、`BASED_ON/EXTENDS/IMPLIES/REPLACES→DERIVES_FROM`、`SYNONYM_OF/ALIAS_OF/CLOSE_MATCH→SAME_AS/别名表`、`CONTRASTS_WITH/OPPOSITE_OF→COMPARES_WITH`、`CITES→链接索引`。


### 10.4 编译数据流

```text
Scan → Normalize → Parse → Semantic Extract → Resolve → Link
     → Topic Reduce → Materialize → Index → Validate → Publish
```

- Scan：用内容哈希识别新增、修改、移动和删除。
- Normalize：确定性规范化与文本/格式解析，不使用 LLM 改写 `Notes/` 正文。
- Parse：生成带稳定 ID 的文档块（`blocks`）与结构解析记录。
- Semantic Extract：按块/批量调用 LLM 输出受 Schema 约束的实体、概念与关系候选（JSON 解析失败支持一次修复重试，见 `extractor.py`）。
- Resolve：名称规范化、别名/变体复用已有对象 ID、跨类同名候选进入治理流程（`cross_kind_resolver`），不静默硬合并不确定对象。
- Link：写入 `semantic_mentions` 块提及、通过校验的类型化关系与按文档重建的 `MENTIONED_IN` 规则边。
- Topic Reduce：聚合当前有效实体/概念形成主题状态摘要（`topic_state.py`）。
- Materialize：按依赖范围更新 `wiki/semantic/` 聚合页与主题语义页等派生视图（`materializer.py`）；与既有 LLM 级联综述链路互不覆盖对方文件。
- Index / Validate / Publish：更新派生查询上下文，运行结构与来源追溯校验，SQLite 事务提交与文件原子替换后发布；失败保留上一可用版本。


### 10.5 稳定身份与增量失效

- 文档身份由工作区内规范相对路径与内容哈希共同支撑（具体生成见 `semantic/ids.py`）；同一未修改文档重复编译不产生重复文档/块记录。
- 块 ID 由文档 ID、结构/序号路径与块内容摘要派生，未修改块的抽取在块哈希与策略版本未变时幂等跳过。
- 语义对象使用受控类型、规范化名称等稳定 ID（`ids.stable_id` 与 `name_fingerprint`），跨文件相同规范化名称的对象可复用身份与别名映射。
- 每个物化视图按依赖的文档/主题范围刷新（`materialize_documents(store, document_ids, ...)`）：修改时只重编变化块，删除时清理对应文档、块、提及与失效关系边，并只刷新受影响的聚合页与主题页，不清空全库重来。


### 10.6 失败模式与降级

| 失败 | 当前行为 |
|---|---|
| LLM 未配置或暂时不可用 / AI 总开关关闭 | 结构解析仍可生成 Document/Block（抽取状态标待处理/跳过抽取）；现有 RAG 与既有 WIKI 继续可用，语义编译不阻塞其他入库阶段 |
| LLM 输出非法 JSON / 不符合 Schema | 尝试一次修复（`build_repair_prompt`）；仍失败按块记录失败状态，不把未过校验的对象或边写入正式有效数据 |
| 单块抽取失败 | 其他块继续编译，文档状态为部分失败（`partial`）；工作台/概览展示完整/部分/待处理覆盖计数 |
| 数据库写入异常 | SQLite 事务回滚当前批次写入，保留已提交的历史有效数据；受 SQLite lock 时按 `materializer` 锁重试策略重试 |
| Wiki / 语义页物化失败 | 各页面写入器采用临时文件 + 原子替换，失败保留旧文件不留半写文件并记日志，同时写入工作区 `.noteai/semantic_materialize_failures.json` 并以统一 Inbox `semantic_materialize_fail` 条目暴露（`retry_semantic_materialize` 按记录的 `kind`/`target_id` 重试，支持 `relations`/`inputs` 按记录的文档与主题范围重跑 `materialize_documents`；`dismiss_semantic_materialize_failure` 忽略；下次成功物化自动清除对应条目） |
| 文件在编译中再次变化 | 内容哈希/块哈希不一致使旧抽取不复用或重跑，下次增量/全库编译按新哈希补编 |


### 10.7 安全和产品边界

- 语义编译器**不改写 `Notes/` 正文**；导入转换阶段的清洗/写 frontmatter 属于导入转换流程且保留原件归档 `Raw/`。
- 用户画像（L1）只帮助理解用户背景，不进入语义对象抽取，也不可成为 RAG 可引用证据。
- 全量实体/概念物化只消费当前 `status='active'` 且有合法来源的对象；不构建全连接相似度图，不静默删除原笔记或自动合并低置信实体（同名重复仅作候选，合并须显式确认）。
- RAG 回答优先引用 `Notes` 源块（`[n]`）；`wiki/semantic/` 页面、TopicState、结构化对象与关系用于组织讲解和推理辅助，不能替代可点开的原文唯一证据。


### 10.8 已实现范围与后续方向

**当前已实现（替代旧 Claim 版 Phase 列表）**：

- SQLite `semantic.db` Schema、事务写入、编译运行记录与 Manifest；Markdown 稳定块解析与内容哈希。
- Entity / Concept 与 8 类 LLM 关系的结构化抽取、JSON 修复重试、端点与 evidence 子串校验、名称规范化与变体/别名去重；`MENTIONED_IN` 规则边按文档增量重建；来源删除时清理文档提及与关联边。
- 块级 Diff、未变化块幂等跳过、按 `document_ids` 依赖范围刷新物化视图、原子文件发布。
- Entity 规范化与别名表（`entity_aliases` / `concept_aliases`）、别名添加 RPC、实体显式合并（预览影响范围、事务合并、写审计）；跨实体/概念同名候选审核与合并治理。
- `wiki/semantic/实体.md` 与 `wiki/semantic/概念.md` 聚合页、`wiki/semantic/{一级主题}_语义.md` 主题语义页、TopicState 物化及旧逐对象派生页清理。
- 语义工作台（实体/概念、实体质量、双向链接三类）、语义关系星云图（多布局、路径查找、SVG/PNG 导出）、检查器「关系」Tab 的当前笔记语义区块。
- RAG 侧可选增强：`object_context` 对象注入（`O` 编号）、`relation_context` 一跳关系证据（`R` 编号，随对象注入启用）、可选 `relation_paths` 两跳路径（`P` 编号，`rag_relation_paths` 默认 False）、可选 `topic_overview` 主题全景（`rag_topic_overview` 默认 True 且仅宽泛问题注入）以及 `rag_semantic_expand`（默认 False）图谱扩展候选召回。

**后续方向**：

- 4 个 `manual` 关系类型已拍板保留在 13 类枚举中（G1 不收敛 9 类、不改补写代码，见提案 G1 决策记录）；关系类型集合或总量后续若变化，由已落地的关系自动整合消化机制（§10.3）按元数据自动承接，无需逐类型改代码。
- Graph-RAG 更深一层的查询意图规划与多索引路由：现阶段按需组合已有向量/FTS、对象、关系与可选路径通道即可，不为“图谱完整”强建全连接图。

### 10.8.1 物化页面与门槛（与 `object_wiki.py` / `wiki.py` 对齐）

1. **实体/概念聚合页**（`wiki/semantic/实体.md`、`wiki/semantic/概念.md`）：
   - 每个类别只有一个聚合目标文件，不为单个 Entity/Concept 建独立 Markdown 页（`_cleanup_legacy_pages` 清理旧逐对象页）。
   - 收录门槛 `_MIN_MENTIONS = 3`：提及次数 **≥ 3** 的对象输出完整条目；1–2 次视为偶发提及不展开完整条目（仍在 SQLite 与工作台可查，避免聚合页膨胀到数 MB）。
   - 每个条目展示名称、类型（实体）、别名、描述与可追溯来源笔记/块位置；来源展示上限 `_MAX_SOURCES = 3`（超出折叠为「等 N 处」计数），文件带生成时间与输入摘要/哈希。
   - 收录与刷新采用原子替换，物化失败保留上一版文件。
2. **主题语义页**（`wiki/semantic/{一级主题}_语义.md`）：
   - 每个**一级主题**一个文件（`_target_path` = `wiki/semantic/{清洗后一级主题名}_语义.md`），下属二级/三级主题作为不同层级标题的**嵌套小节**合并在同一文件内，镜像 `WIKI.md` 书架层级；**不写入也不覆盖** `wiki/*_综述.md`（级联综述是独立 LLM 产物）。
   - 小节内当前主要渲染确定性（不调 LLM）的「**高频对象**」摘要（`_topic_object_summary`）：来自 `semantic_mentions` 聚合，过滤条件为 `mention_count >= 2` **或** `confidence >= 0.6`（两条件同时不足才跳过；SQL 先按提及数取前 `limit*2` 再过滤到最多 `_SUMMARY_LIMIT = 6` 个），描述截断 `_SUMMARY_DESC_CHARS = 60` 字，标注实体/概念类型与提及次数；无对象时显示「暂无高频语义对象。」。
   - `build_topic_wiki_page` 支持无副作用预览（一级主题返回整份合并页预览，子主题返回自身小节预览但 `target` 仍指向一级合并文件），显式发布才走 `materialize_topic_wiki_page` 原子写文件。

### 10.9 语义编译基础验收标准

- 同一未修改文档重复编译得到相同的 Document / Block 稳定身份，不新增重复记录；未修改块在块哈希与策略未变时跳过 LLM 重抽。
- 抽取关系全部属于 `LLM_RELATION_TYPES` 8 类或规则 `MENTIONED_IN`；不接受自环关系、非同块端点、非原文去空白子串 evidence 的边，单 Block LLM 关系不超过 8 条。
- `MENTIONED_IN` 结构边的 `source_id` 指向有效实体/概念、`target_id` 指向存在的文档 ID；文档或对象失效后相应规则边被清理重建，不留孤儿边。
- 来源笔记删除后，对应 Document/Block 提及与失效关系被清理，受影响的聚合页/主题页按新依赖重建；RAG 不把 `wiki/semantic/` 物化页当成唯一可引用证据。
- LLM 缺失、超时、非法 JSON、单块失败与数据库写异常均有自动化测试覆盖（见 `test_semantic_compiler.py`、`test_semantic_handler.py` 等）；语义编译失败不阻止既有分类、RAG 文档块索引和 WIKI 同步完成。
- 全量编译不修改 `Notes/` 任何源文件正文（编译前后哈希集合一致）；状态报告展示源文档总数、已解析/完整/部分/待处理文档数与对象计数。
- `uv run pytest` 全量通过；CI `python-test` 同时满足 `--cov` 覆盖率门禁。

### 10.9.1 全量实体语义知识库验收标准

- 全库编译完成后，每个通过解析与实体规范化门禁且 `status='active'` 的 Entity 在 `semantic.db` 中有稳定身份，可在工作台「实体」列表与详情查询到（不要求所有低频实体都进 Markdown 聚合页——聚合页有 `_MIN_MENTIONS = 3` 收录门槛）。
- `wiki/semantic/实体.md` 与 `wiki/semantic/概念.md` 中展示的条目符合类别与提及门槛，展示规范名称、受控类型/类别、别名（如有）、描述与来源笔记/块位置；来源超过 3 处时明确折叠计数，不伪装全量列出。
- 实体别名维护只写语义库 `entity_aliases` / 审计，不改写 `Notes/` 正文；实体合并必须经显式确认（支持合并预览查看来源、目标、关系/提及影响与重复情况），合并写入审计且可追溯到输入对象。
- 修改、移动或删除源笔记后，按依赖范围更新受影响的聚合页与主题页，不留下已失效对象的条目，也不生成逐实体替代页；发布失败保留上一份原子替换前文件。
- 点击工作台或聚合页/详情中的来源可回到对应 `Notes` 文件；检查器「关系」Tab 点击实体/概念/关系端点时用真实 `source_kind`/`target_kind` 打开对应工作台对象详情。

### 10.10 语义关系工作台（当前实现版）

工作台直接复用应用原生三栏，不在正文区域嵌套第二套三栏。它的配置主要存于**前端 localStorage**（`window.Storage.KEYS.SEMANTIC_WORKBENCH`，`settings-semantic.ts` 明确「唯一数据源：localStorage，后端不再持久化这三个键」；后端 `uiConfig` 仅作迁移兜底）：

- `semantic_workbench_enabled`（默认 `true`）：为 `false` 时隐藏左侧栏底部整个 `#semantic-sidebar-group` 语义分组并退出已打开的工作台，不删除语义库数据、不触发编译。
- `semantic_workbench_tabs`（默认 `['objects', 'quality', 'links']`）：允许勾选的常驻类别（至少保留一个，否则提示并恢复勾选）：
  1. `objects`：**实体与概念**（列表栏顶部有实体 / 概念二级切换按钮）；
  2. `quality`：**实体质量**（实体质量巡检列表与处理，支持状态筛选与跨类同名治理动作）；
  3. `links`：**双向链接**（链接列表与详情）。
  - 历史 localStorage 或 `uiConfig` 中的已下线值（如 `claims`、`evidence`、`conflicts`、`brief`）会被 `_SEMANTIC_TAB_VALUES` 白名单过滤掉。
- `semantic_workbench_intensity`（默认 `'standard'`）：控制语义对象列表的最低置信度过滤（后端 `semantic_handler._INTENSITY_MIN_CONFIDENCE`）：
  - `light`（精简）：最低置信度 **0.8**；
  - `standard`（标准）：最低置信度 **0.5**；
  - `deep`（深度）：`0.0`，显示全部（含无置信度历史行）。

工作台固定只读快照接口读取 `semantic.db`，打开工作台/搜索/筛选不得触发 LLM 抽取、全库重新编译或改写 `Notes/`（显式点击「编译全部」等按钮除外）。左侧栏语义分组标题旁展示覆盖率提示（`#semantic-coverage`），下方有「编译全部」按钮（`#semantic-compile-all`）与进度区（`#semantic-compile-progress`）。

#### 10.10.1 界面与交互要求

- DOM 布局（`webui/index.html` 实测结构）：
  - **左一 `#sidebar` → `#sidebar-pane-tree`**：上方保留文件夹树 `#file-tree`，同一滚动面板底部放 `#semantic-sidebar-group`（`#semantic-categories` 含 `data-category="objects|quality|links"` 三个按钮与 `#semantic-compile-all` 编译入口）；**文件夹树与语义入口在左一同面板共存**。
  - **左二 `#note-list-panel`**：普通模式显示 `#note-list-normal`，语义模式下切换显示 `#semantic-list-pane`（标题与计数、`entities/concepts` 二级切换 `#semantic-object-switch`、搜索框 `#semantic-search`、状态筛选 `#semantic-status-filter`、列表 `#semantic-workbench-list`）。
  - **右侧正文栏 `#content-panel`**：语义详情渲染在 `<main id="semantic-workbench-detail">`（隐藏普通正文区或与其切换显隐）。
  - 类别栏、对象列表栏、详情分别属于左一、左二与右侧正文三个原生区域，**DOM 中不得出现正文栏内部同时包含类别栏 + 列表栏 + 详情栏的嵌套三栏容器**。
- 交互规则：
  - 点击文件夹或普通笔记时退出语义模式，左二恢复 `#note-list-normal`；点击语义类别进入对应对象列表（再次点击当前已激活类别可收起/退出工作台，见 `setCategory`）。
  - 「实体与概念」类别在左二顶部通过 `#semantic-object-switch` 切换 `entities` / `concepts`，不额外增加左一一级按钮。
  - 左二支持关键词搜索（只读 SQL 查询，不调 LLM）、状态筛选（质量/链接类别按需显示 `#semantic-status-filter`）、选中态与独立滚动；列表/详情具备 Loading、Empty、Error 状态展示，接口失败不得产生未处理 Promise rejection。
  - 实体或概念详情展示规范名、别名、类型/描述、置信度、出现位置与来源块；点击来源打开对应 `Notes` 文件（按标题路径/位置定位）；关系展示两端对象与关系类型（中文标签）及来源；质量详情展示规则标识、原因、候选对象、审核状态与处理操作。
  - 概览/标题只陈述真实数量与编译状态，不引入「知识真假评分」或虚构健康分（`semantic-workbench.ts` 对此有明确注释约定）。
  - 搜索框、分段按钮、列表行与操作按钮具备可辨识的键盘焦点；四套主题偏好下可读，沿用主题强调色。
  - 首屏读取 RPC 在普通本地知识库目标 2 秒内返回；列表分页/限量返回，默认单页有上限（分页大小由 handler 参数约束）。

#### 10.10.2 全库语义编译

- 工作台/概览同时展示当前 `Notes/` 扫描范围内源笔记总数与语义库覆盖数（已解析、已完整抽取、部分失败、待处理/未编译），避免把增量批次条数误认为全库规模。
- 用户点击 `#semantic-compile-all` 显式启动「编译全部」（RPC `start_semantic_full_compile`）：后台扫描全部源 Markdown 而非只跑增量待更新列表；通过 `get_semantic_compile_status` 等状态查询与进度反馈展示当前文件、已处理/总数、成功与失败块。
- 全库编译在后台执行，切换/关闭工作台不取消后台任务；未变化且已成功抽取的块幂等跳过，失败块允许后续重试，不清空上一版有效语义对象。
- 全库编译**不修改 `Notes/` 正文**。LLM 不可用时按 §10.6 降级策略处理，文档解析与抽取状态如实区分展示。

#### 10.10.3 验收标准

- 工作台显示当前 `semantic.db` 的真实 Entity / Concept / Relation / Document / Block 数量，不使用硬编码演示数字（「编译全部」后按块/文档去重落库，重复全库编译保持幂等）。
- 搜索 Entity、Concept 与质量项时不调用 LLM，不修改 `Notes/` 或语义库业务状态（浏览状态除外）。
- 关系列表与来源详情展示中文关系标签（`relation_label`）或受控类型；无关系/无质量问题时明确显示空态，不把「未检测到问题」表述为「知识绝对无误」。
- 双向链接类别可查看已确认与待处理链接并复用确认/拒绝动作，结果与链接索引 `.links.json` 一致。
- 点击来源块、实体/概念条目或关系端点能打开对应来源笔记或正确 kind 的工作台对象详情；打开文件夹或点击来源笔记后左二回到普通笔记列表。
- 设置 → 语义 可彻底关闭工作台（左侧栏 `#semantic-sidebar-group` 隐藏）并持久化在 localStorage；开启时至少保留一个可见类别；三种强度（`light 0.8` / `standard 0.5` / `deep 全部`）按置信度过滤列表且不修改底层数据。
- DOM 断言：不存在位于正文栏内部且同时含类别栏、列表栏、详情栏的嵌套语义三栏容器。
- 新增/变更后端与前端契约测试后，`uv run pytest` 全量通过且 CI 覆盖率门禁达标。

### 10.11 语义知识治理（实体、别名、关系状态与审计）

命题（Claim）编辑/软删除与 Evidence 排除随 C2b 已一并移除。当前语义治理对象为 **Entity、Alias、Relation、质量审核记录与跨类同名问题**：

- **实体别名**：支持为实体添加非空、去重别名（写 `entity_aliases`），别名用于规范化映射与检索匹配，不静默合并两个实体，也不改写 `Notes/` 正文。
- **实体合并（显式审核动作）**：通过合并预览（`get_semantic_entity_merge_preview`）查看来源实体、目标实体、提及/关系影响与候选信息，用户确认后执行 `merge_semantic_entities`（`merge_entities` 在事务内重接提及/关系、合并别名、清理源实体并去重重算），随后触发受影响视图重建（`rebuild=True`）。
- **关系审核状态**：`update_semantic_relation_status`（`governance.py` 的 `update_relation_status`）只能对**已存在**的关系记录更新状态（如 `active` / `pending` / `rejected` 审核状态流转）；当前不能通过它新建一条 `COMPARES_WITH` 等关系。
- **审计日志**：合并、别名变更、关系审核与质量项忽略/审阅等治理动作写入 `semantic_audit_log`（追加式审计）并记录变更上下文；质量问题的「已审阅」状态持久化在 `review_queue` 中，按 `issue_id + 输入 fingerprint` 匹配——输入数据变化产生新 fingerprint 后旧「已审阅」不再掩盖新问题（见 `quality.py` `fingerprint` 逻辑）。

#### 10.11.1 验收标准

- 添加非空别名后写入 `entity_aliases` 并在实体详情展示；重复添加幂等，不写 `Notes/` 文件。
- 未确认预览时不合并实体；确认合并后源实体不再作为独立 active 实体重复出现，相关提及/关系与别名正确重接到目标实体，并生成审计记录。
- 关系状态更新只修改已存在关系状态，不产生半条状态或绕过类型闸门；输入 fingerprint 未变的质量项保持 `reviewed`（状态筛选 `pending` / `reviewed` / `all` 与 `quality_tab` 一致），输入变化后 fingerprint 不匹配则恢复按待处理展示。
- 治理失败时数据库事务回滚，不留下半条合并或半条审计记录。

### 10.12 实体质量巡检与治理闭环（当前 9 条规则）

`quality.py::collect_quality_issues` 是对当前 `semantic.db` 快照的**纯只读派生分析**：每次调用按当前行重算问题列表，不调用 LLM、不重新编译、不移动文件、不改写 `Notes/`。问题 ID 由 `quality_key` 稳定散列生成，状态（`pending`/`reviewed`）按 `review_queue` 中的 `fingerprint` 匹配恢复。

#### 10.12.1 范围

- **当前实际实现的 9 条规则 `rule`**（以 `quality.py` 中 `add(...)` 调用为准，与 `zh-CN.json` 的 `semantic.qualityRules` 对应）：
  1. `missing_source`：实体没有当前关联的来源块/提及（`semantic_mentions` 计数为 0）；
  2. `isolated`：实体只有来源提及，没有其他有效受控语义关系（明确排除 `MENTIONED_IN` 纯结构边）；
  3. `low_confidence`：实体抽取置信度 `< 0.6`；
  4. `uncontrolled_type`：实体 `entity_type` 为空（缺少受控类型标注）；
  5. `missing_description`：实体说明描述为空；
  6. `unlikely_entity_name`：`entity_type == "other"` 且名称匹配 3–12 位纯小写英文字母正则（小写普通英文词被误当实体）；
  7. `duplicate_candidate`：规范化名称或别名与其他实体重合（疑似重复候选，展示候选实体 ID/名称，不声明已重复）；
  8. `cross_kind_duplicate`：同名概念已存在（跨实体/概念同名候选，支持跳转跨类治理流程）；
  9. `dangling_relation`：发现关系端点对象已不存在（悬挂关系端点检查）。
- 工作台「实体质量」（`quality`）类别展示计数/列表（`quality_tab` 支持关键词 `query` 与 `status` ∈ `{"pending", "reviewed", "all"}` 筛选），每项包含稳定问题 ID、`rule`、`entity_id`、实体名称与类型、置信度、提及数、`reason`、候选 ID/名称/kind 列表、`fingerprint` 与 `status`。
- 质量问题可进入统一 Inbox（`type == "entity_quality"`），按稳定问题键/输入版本去重；输入变化后旧问题按新 fingerprint 重新计算状态，过期问题不作为当前有效待办误导用户（合并确认或来源变化后旧问题自动不再以当前形态出现）。

#### 10.12.2 非目标

- 不自动合并实体，不因名称相似或向量相似静默修改规范实体、别名或 `Notes/`。
- 不提供「知识真假评分」，不把抽取置信度解释为客观正确概率（`low_confidence` 只是抽取置信度低于阈值的事实陈述）。
- 不在质量巡检时调用 LLM、联网搜索或触发索引重建。
- 不把「当前规则未发现问题」表述为「实体库绝对无误」。

#### 10.12.3 验收标准

- 打开实体质量视图只读取当前语义快照（无 LLM、文件写入、`Notes/` 改动或索引重建副作用）。
- 各规则计数与列表来自同一次 `collect_quality_issues` 快照；空态文案清晰说明「当前规则未发现问题」而非绝对正确保证（对应界面本地化文案）。
- 每条问题都能定位到对应实体详情及候选对象；候选对象已失效时按后端返回数据安全处理，不生成指向不存在对象的假链接。
- 对 `duplicate_candidate` / `cross_kind_duplicate` 候选，用户显式确认前不修改实体；确认合并后写审计并按 fingerprint 刷新问题状态。
- 同一输入重复巡检不生成无限重复 Inbox 项；输入版本（fingerprint）变化后旧的 `reviewed` 标记不掩盖新形态问题。
- 新增规则或调整阈值时同步更新 `semantic.qualityRules` 中英文 i18n 键与本节列表，`uv run pytest` 通过。

### 10.13 语义物化与笔记关联

#### 范围

- 实体合并确认后，重建受影响的实体/概念聚合页与受影响一级主题语义页及依赖索引，并刷新失效的质量问题 fingerprint 状态（关闭输入已失效的旧问题展示）。
- 笔记完成语义抽取后，后台/事务后自动按依赖范围物化（`materializer.materialize_documents`），失败保留上一版本页面；用户无需逐条手工发布聚合页，也可在工作台做预览/发布操作。
- 实体质量规则集合以 §10.12.1 的 **9 条真实规则**为准（旧稿曾把「别名冲突/来源块失效」等未实现规则名混入本节，现已与 `quality.py` 对齐）。
- 聚合页条目展示名称、类别/类型、别名、描述、来源与（详情页/工作台中的）相关对象；Concept 与 Entity 的共现来源块可通过 `semantic_mentions` 追溯到具体 Block（共现本身不写成关系边）。
- 笔记阅读侧的语义关联通过**右侧检查器「关系」Tab 下半区「语义」区块**（`inspector.ts::loadSemantic`，调用 `get_note_semantic_context` → `workbench.note_semantic_context`）展示：当前文档的 `entities`、`concepts` 以及两端都在本文档对象集合中的 `relations`（含 `source_kind`/`target_kind`/`relation_label`）；点击 chip 调 `SemanticWorkbenchModule.openObject` 打开工作台详情，不自动写回 Markdown。

#### 边界与验收

- 所有聚合页与主题语义页都由 `semantic.db` 当前事实层派生；写入走原子替换，物化失败保留上一版本页面并进入统一 Inbox `semantic_materialize_fail` 可重试/忽略，成功物化后自动清除对应失败条目。
- 合并、别名维护、关系状态审核与质量忽略/审阅均为用户显式动作并写审计/审核队列；不改写 `Notes/` 正文。
- 检查器加载当前笔记语义上下文（`note_semantic_context`）为只读 SQL 查询，不触发 LLM、全库扫描或索引重建。
- 后端单元测试覆盖关系校验/端点 kind/物化门槛/质量问题 fingerprint/合并事务与审计；前端契约测试覆盖工作台分类白名单与检查器关系跳转 `kind` 使用真实字段；`uv run pytest` 全量通过。


## 11. 知识工作流后续路线（v4.2）

后续功能必须服务于“打开主题就能学得更快”。不得为了完整图谱、工作台或复杂治理增加日常维护成本。

### 11.1 采集与导入（P0）

- 当前支持导入/转换 DOCX、DOC、PPTX、PPT、HTML、HTM、TXT 与 Markdown，以及网页 URL 批量下载转 Markdown；原件归档 `Raw/`（文档转换归档原件文件，网页下载在有原始 HTML 时归档 `.html` 原件），保留来源路径/URL、时间与转换状态。
- 自动完成格式转换、质量评估（不达标不写低质正文）、`source_sha256` / 来源 URL 去重、初步主题分类与规则标签；**OCR 不做**（扫描件 PDF 无内嵌文字层时明确报「不做 OCR」并进入 Inbox `convert_fail`，不产出空白笔记；部分页无文字层时在该页标注跳过）。
  - PDF 导入细则（`modules/pdf_markdown.py` / `PDFConverter`）：依赖声明于 `ingest` extra（`pdfplumber>=0.11.0`，惰性导入）；`PDFConverter._post_process` 不走会把换行压成空格的通用 `clean_text`；纯扫描件正文非空白字符 <30 判为无文字层；导入对话框（Rust `open_file_dialog`）、拖拽（`app.ts`）、监控目录（`folder_watcher`）、工作区监听自动转换与文件树后缀集合均含 `.pdf`；笔记编译链 `_CONVERTED_SOURCE_EXTS` 含 `.pdf`。
- 需要人工处理的转换失败、权限失败或合并候选进入统一 Inbox（网页下载来源 URL 去重已内置；网页下载任务作为独立 Inbox 条目待单独接入）。不做 RSS / 后台轮询采集，不在后台静默抓取订阅源。


### 11.2 对话与可保存输出（P0）

- 知识问答先判题型（定义 / 讲解 / 对比 / 缺口），用主题综述做讲解骨架，用 `Notes` 原文块做可点击 `[n]` 证据；`wiki/semantic/` 语义页与结构化对象不能成为唯一事实来源。
- L2 会话上下文每次请求最多携带最近 6 条消息（预算见 §5.1/§12.6）。对话记录持久化在工作区 `.noteai/chat/chat.db`（最多 100 个未置顶对话；置顶对话不参与淘汰、不占名额）供列表查看、重开恢复界面与继续追问；重开恢复的是消息记录本身，送入模型时仍截取最近 6 条且不提炼长期人格记忆（本分支已修复重开对话后前端 `_chatHistory` 未回填导致追问丢上下文的 bug）。
- 联网补充受 `rag_web_search_enabled`（默认 False）与 A2 按需触发条件共同控制，联网网页证据放【联网搜索】独立块；隐私冲突由设置「联网 AI 搜索」开关治理（默认关闭、显式开启，且开启后本地命中良好仍零外发，开关旁常驻说明）。
- **E3a 问答回流（已落地）**：回答气泡工具栏提供「存为笔记」按钮，点击后调用 `createNoteFromDraft`（传 `archive_qa: true` 与 `qa_citations`）保存到 `Notes/知识问答/<标题>.md`（重名自动加 `_2` 序号）；`build_qa_archive_markdown` 生成 frontmatter `type: qa_archive` 与 `origin: assistant`、去掉追问哨兵的正文和文末「参考来源」列表（本地来源含路径/小节/行号，网页来源为 HTTP(S) 链接），保存后不额外触发 LLM 链接建议任务（普通文件监听索引照常），保存成功后按钮变为「已保存 · 打开笔记」可点击查看。**防回音壁**：`chunker._annotate_doc_kind` 把 `type: qa_archive` 标为独立 `doc_kind = "qa_archive"`；`retriever.retrieve` 默认 `include_qa_archive=False` 在初检、HyDE 后与最终扩展结果多层调用 `filter_qa_archive` 排除（缓存键也含 `include_qa_archive` 区分，`Notes/知识问答/` 路径同时兜底），书稿 `doc_kinds=["note", "survey"]` 取材也天然排除它；只有显式传 RPC 参数 `include_qa_archive: true` 才允许包含。明确不采用手拼进会被重算覆盖的 `wiki/*_综述.md`（E3b 不采纳）。


- **E1 错误冷却分级（已落地）**：仅 HTTP 401/403、配额/余额（`insufficient_quota`/余额不足）与明确鉴权失败写入 `.noteai/rag_index/error_state.json` 并固定冷却 60s；网络超时、连接重置、502/503、429 限流退避与检索异常交由 `_retry_with_backoff`/本次降级处理，不再写全局冷却锁全库 3 分钟。冷却记录 `fp`（绑定 `api_base`/`model_name`/Key 摘要哈希，不存明文 Key），更换 Key、API Base 或模型后冷却立即失效；冷却响应在界面提供「立即重试」按钮，发送 `force_retry: true` 跳过 `_check_error_reset` 并删除冷却文件。`rag_error_cooldown_seconds` 仅为配置兼容保留。

- **E2 API 配置保存、清除 Key 与测连解耦（已落地）**：`save_api_config` 只做格式校验（`api_base` URL 复用 `llm_utils.is_valid_api_base_url`、非掩码非空 Key 至少 10 位、`temperature` 0–2、数值类型）并原子落盘，**不在保存内调用 `test_api_connection`**（未测连也可保存温度/上下文参数；掩码或留空未显式清除时保留已有 Key 防误删）。测连走独立 `test_api_config`（设置页新增「测试连接」按钮、首启引导测试按钮均调用它）。清除 Key 需显式 `clear_api_key: true`（界面「清除 Key」按钮二次确认），后端调用 `keyring_store.delete_api_key()` 删除 `credentials/api_key.dat` 及旧回退文件；`AppConfig.save_to_file` **始终不把 `api_key` 字段写进 `api_config.json` 或 `config.json`**（只写 `credentials/` 0600 文件），清除后重启加载不会复活。`NOTEAI_API_KEY` 环境变量只读覆盖时 `_get_api_config` 返回 `api_key_source='env'`，界面显示提示并禁用 Key 输入框，后端拒绝用界面覆盖环境变量 Key（清除文件 Key 时也不会把环境变量 Key 重新写盘）。`max_tokens >= max_context_tokens` 时自动夹取到上下文窗口一半并在保存 `message` 说明。测试侧 `tests/conftest.py` 默认把 `SYSTEM_APP_DATA_DIR`/`API_CONFIG_FILE`/`PROJECT_CONFIG_PATH`/Keychain 全部隔离到 per-test `tmp_path`（有全量测试前后真实文件哈希不变验证与防回归测试）。

### 11.3 自动整理、Inbox 与回顾（P1）

- 自动提示相似笔记、主题归属、标签与缺失来源；默认不要求用户逐条确认。
- Inbox 只聚合会阻碍可靠知识产出的事项：导入失败、抽取失败、高影响质量异常和需明确授权的文件操作。
- 在入库或来源变化后自动生成“新增、更新、失效”的知识变化摘要；支持每日/每周回顾与按主题输出简报。

笔记编辑保持轻量：已有 Markdown、双向链接和反向链接能力；后续补充快速捕获、模板和块级引用时，必须保持原文件可读、可迁移，不引入私有格式锁定。

### 11.4 Graph RAG（P2）

Graph RAG 是在现有 RAG 上按需使用语义层的受控邻域扩展：查询先检索原始 Block，再根据 Entity、Concept、Relation 与 Topic 的可追溯关系补足上下文，最后仍以原始来源作答。

- 不建设全连接图、不要求人工维护关系、不因为共现关系自动宣称因果或事实。
- 只有图扩展能提升覆盖度或消歧时才启用；无足够证据时降级为普通 RAG。
- 每个由图扩展带入答案的结论仍必须返回到原始 Notes 证据。
- 当前实现：LightRAG 作为可选并行召回通道（`rag_lightrag_mode` 三档 `off` / `chunks` / `graph`，默认 `off`）。`chunks` 只复用块向量；`graph` 额外带入实体/关系上下文。索引按工作区隔离存放在 `.noteai/lightrag`，需用 `scripts/lightrag_ingest.py` 显式建库；未安装、未建库或调用失败时降级普通 RAG 并计入 `degrade_stats`（`lightrag` 通道）与 `retrieval_debug.degraded`（不再是完全无痕静默，界面会显示降级徽章）。另有本地语义库增强：`object_context`（默认开）、`relation_context`（默认开）、`topic_overview`（默认 True，仅宽泛问题）以及默认关闭的 `rag_semantic_expand`、`rag_relation_paths`（演示预设会开启后两者）。

### 11.5 本地可靠性与同步（P1 / 实验）

- 先提供本地备份、可移植导出、工作区迁移、索引健康检查与可恢复重建。
- 云同步引擎与实验入口已移除；重新引入前必须明确冲突策略、加密边界和恢复路径。

### 11.6 路线验收

- 正常使用“导入 → 查询 → 回顾”不需要维护实体或关系；人工输入只用于授权文件操作、修正高影响异常或保存输出。
- 所有问答、摘要、报告中的实质知识结论可回到 Notes 来源；生成失败不损坏原始资料或上一版派生产物。
- 导入、自动整理、问答、回顾和恢复各有端到端测试与明确失败状态。

## 12. 通用 AI 行为规范

以下规则适用于 NoteAI 内置 AI 功能（自动分类、标签提取、知识问答、综述生成等），作用于所有工作区。

### 12.1 标签规则（以 `utils/tag_extractor.py` 实现为准）

- **当前实现是「按文件名规则提取」，不是正文 jieba 词频自动打标签**（旧版 PRD 此句与 README 均有过时/简写，现已统一为实际算法）：
  1. 对文件名 stem 用 jieba 分词（`tokenize_filename`），区分英文 token 与中文 token；
  2. 优先收集相邻英文双词组合；英文单词（未被已接受双词组合包含的）与排除中文停用词后的中文词进入候选；
  3. 候选词在工作区 Markdown **文件名集合**中的出现次数必须 **严格大于 `OCCURRENCE_THRESHOLD = 3`**（即至少出现在 **4 个**不同文件的文件名中）；
  4. 再做大小写去重与泛词过滤（`_is_generic_word`），返回列表**不强制截断为 2–5 个**（「建议 2–5 个」只是期望形态，代码并未切片 `[:5]`）。
- **触发环节差异（注意冷启动表现）**：
  - 文档转换（`file_converter.py` 转换 DOCX/PPTX 等写出 Markdown 时）与网页下载保存（`web_downloader.py`）会调用上述提取并写 frontmatter `tags`；网页下载批次结束调用 `save_tags_md`，它只是同步 `WIKI.md` 的兼容别名，**不会生成 `wiki/tags.md`**。
  - **纯 Markdown 导入补全（G4 T1 已落地，`folder_import.import_markdown_file`）**：已有非空 `tags` 完全不动原文；缺失、`tags: []` 空列表或纯空白字符串时在原始 frontmatter 块内只插入/替换单行 `tags: [...]`（其余 YAML 行引号与正文一字不动），全部写盘走 `atomic_write_text`；`run_classify_stage` 仍只做主题分类不覆盖已有标签。
  - **冷启动修正（G4 T1 已落地）**：当工作区 Markdown 文件名总数 `< COLD_START_FILE_LIMIT`（20）时（含空库首篇转换尚未落盘），取消跨文件共现门槛、直接对当前文件名核心词过滤停用词/泛词并按去空白归一化去重，最多取 **5 个**标签；工作区达到 20 篇后恢复原有严格 `count > OCCURRENCE_THRESHOLD`（>3）跨文件规则不变。
- 标签编辑入口（G4 T1）：右侧检查器「属性」Tab 顶部 Frontmatter 区提供固定 `tags` 行内编辑框（逗号/中文逗号/顿号分隔，支持 `#` 前缀，去重并限制单标签 1–40 字、最多 20 个），保存走现有 `save_file_content` RPC 的可选 `frontmatter_patch: {tags: [...]}`（后端仅允许 `tags` 键、读磁盘最新正文合并 frontmatter 并 `atomic_write_text`，随后走原有链接发现与 watcher 索引/WIKI 同步链路），保存后自动刷新属性面板；不恢复旧侧栏标签面板或独立标签编辑页。
- 标签全局索引：单篇标签存于 frontmatter `tags`，由 `WIKI.md` 的托管标签区统一汇总（允许保留空标签；解析器通过托管标记不把标签标题误当主题）。


### 12.2 知识架构（三层 + 并列成品书层）

```
Raw/          ← 原始文件归档（PDF、DOCX、PPTX、HTML 原件等；扫描件 PDF 原件亦归档于 Raw 并对应 Inbox 失败项）
Notes/        ← 原始笔记（Markdown，按主题分文件夹，是检索与编译的源稿）
wiki/         ← AI 编译/组织层：WIKI.md 索引与托管标签区、主题综述、semantic/ 语义聚合与主题页、log.md
books/        ← 并列成品书稿层（§13，与三层隔离、不回灌素材管线）
```

- **Notes**：可采集转换或直接放入的 Markdown 笔记；按主题目录组织，标题以文件名 stem 为主。语义编译器不改写 `Notes/` 正文；导入转换阶段的清洗与 frontmatter 写入属导入流程并保留原件。
- **wiki**：派生层、可重建。`WIKI.md` 含主题目录、托管标签区及语义知识卡链接（`sync_semantic_links` 注入带托管标记的链接行）；主题综述存为 `{主题}_综述.md`（或按工作区综述路径规则），语义聚合页与一级主题语义页放 `wiki/semantic/`。
- **Raw**：非 Markdown 原件归档区；归档 PDF、DOC/DOCX、PPT/PPTX、网页原始 HTML 等支持的原件；**不做图片 OCR**。


### 12.3 AI 功能行为准则

1. **自动分类**: 以当前工作区 `Notes/` 文件夹结构为主题事实来源，`wiki/WIKI.md` 仅是自动生成的索引；不确定则标记 pending。
2. **标签提取**: 当前按 §12.1 的文件名规则生成并写入 frontmatter `tags`（避免通用词，共现门槛见 §12.1）；正文关键词（jieba TF-IDF）用于主题归属辅助、检索锚点与链接关键词等其他环节，不与导入标签混称。
3. **综述生成**: 默认针对工作区规则 `survey_at_level`（**默认 2，即二级主题**）映射出的综述主题（`resolve_survey_topic(t, survey_at_level)`），综合该主题下笔记内容生成/级联更新。
4. **知识问答**: 先判题型，用综述做骨架、Notes 做证据。回答服务「学得快」——已知什么、缺什么、接下来读哪几篇；不要复述检索片段。默认模型配置为 DeepSeek `deepseek-flash`（`api.deepseek.com`，默认非思考模式）；联网 AI 搜索默认关闭，由 设置 → 知识问答 →「联网 AI 搜索」开关显式开启；引用按句级/方面级标注（句末 `[n]`、跨源分句标注、通用知识补充注明且不挂编号，前端区分笔记/网页/对象来源徽标），详见 §8。
5. **级联更新**: 新资料入库时，主动检查并更新受影响的已有综述和 WIKI 条目。

### 12.4 文件命名规范

- 文件名 = 文章标题
- 中文命名优先
- 避免特殊字符（`/ \ : * ? " < > |`）
- 综述文件: `{主题名}_综述.md`

### 12.5 主题存储格式（所有工作区通用）

- YAML frontmatter: `topic: 一级 > 二级 > 三级`
- 文件系统: `Notes/一级/二级/三级/文件名.md`
- 分隔符: `>`
- 最多三层，三级下不再设子题

### 12.6 两层上下文体系

NoteAI 使用两层上下文：工作区绑定的 L1 画像，以及仅发送当前会话最近消息的 L2。

**L1：用户画像（工作区级）**

位置：`<工作区>/.ai_memory/user_profile.json`（含 `profile_md` 字段）

- 用户身份、偏好、知识背景，仅用于帮助 AI 理解用户
- **维护入口与槽位（B1 已落地）**：设置页「知识问答 → 用户画像（可选）」卡片提供 4000 字上限的 Markdown 编辑、字数提示、保存与清空；后端 `get_user_profile` / `save_user_profile` 校验非空工作区、类型与 4000 字上限，`atomic_write_text`（`mode=0o600`）原子写入、空内容删除文件、纯文件 IO 不调 LLM。画像经 `RAG_CHAT_PROFILE_SECTION` 放入独立 `{profile_section}`（位于 `对话历史` 之前、`参考资料` 之外），不再混入 `{history}`。
- RAG 对话只读使用；不得自动提炼、扩写或将其作为知识库证据（独立 `{profile_section}` 注入，画像内容不进入 `citations`）

**L2：有限会话上下文**

L2 送入模型的历史只包含当前会话最近 6 条消息（前端单次发送最多带最近 12 条供后端截断与主题锚定使用，后端 `_limited_history` 截取最后 6 条并应用 §5.1 字符预算；会话主题锚定可对更早历史用 `_extractive_compress` 后做 jieba 提词取最多 5 个锚点词辅助检索 query）：

- 对话历史保存在当前工作区 `.noteai/chat/chat.db`（SQLite + WAL），按工作区隔离，不进入知识库索引与链接图
- 对话列表最多保留 100 个未置顶对话，超出按更新时间淘汰最旧记录；置顶（pinned）对话不参与淘汰、不占 100 条额度，列表排序置顶优先（数据表 `pinned` 列在旧库连接时自动迁移补列）
- 单条消息超过 16KB 时以 zlib 无损压缩落盘，读取时透明解压；原始 Markdown 不丢失
- 发送给模型的历史受上下文预算限制，超长回答只在请求副本中自动首尾压缩，不修改存储原文
- 不调用 LLM 对用户画像做提炼，不形成长期人格记忆

**工作区运行时目录**

```
<工作区>/
├── .noteai/
│   ├── rag_index/    # zvec 索引（稠密 + 内置 FTS）
│   ├── chat/chat.db  # 对话历史（默认保留 100 个）
│   └── ingest_state.json 等
├── .ai_memory/
│   ├── user_profile.json   # 用户画像（L1）
│   └── project_rules.md    # 项目规则
└── wiki/
    └── log.md        # 统一变更日志（入库/级联/Lint/归档）
```

> 旧文档中的 `NoteAI/`、`NoteAI/profile.md` 为别名，请以 `.noteai`、`.ai_memory` 为准。旧版 `.noteai/memory/` 不再作为运行时会话来源。

### 12.7 产品运行边界

- Ingest 总开关默认开启；用户关闭后只允许手动触发。
- RAG 只做知识问答并给出引用，不执行文件移动、创建或归档。
- 文件操作统一交给已接通的外部 CLI Agent（OpenCode / Codex / Gemini / Kimi）。CLI 安全边界（提案 D3+D1 已落地）：显式传入 `workspace_path` 时解析符号链接后必须等于或位于当前 `config.workspace_path` 内，越界目录/`..`/symlink 逃逸在 handler 同步拒绝并在 `_validate_and_prepare` 双重拦截；macOS 上对无原生沙箱的 Kimi/Gemini/OpenCode 默认用系统自带 `sandbox-exec -p` 套 Seatbelt 外层写沙箱（`(allow default)` + `(deny file-write*)` + 仅放行当前工作区、系统临时目录与该 CLI 自身状态目录的写入，SBPL 路径转义 `"` 与 `\`），Codex 沿用原生 `--sandbox workspace-write` 不重复包裹；非 macOS、`sandbox-exec` 缺失或显式 `sandbox_enabled=False` 时降级直接启动，`cli_agent_start` 事件带 `sandbox_enforced`/`sandbox_mode`/`sandbox_reason` 且前端在 `sandbox_enforced === false` 时显示未启用系统沙箱警告。OpenCode 上下文 prompt 路径示例改为运行时真实工作区第一篇笔记相对路径（无真实文件时用通用 `Notes/主题A/术语手册.md` 占位），不再硬编码个人目录名（G5 已落地）。
- 组件按需安装（`package_manager` 把依赖组安装到 `SYSTEM_APP_DATA_DIR/venv`）仅定位为**开发态/非打包态高级能力**：打包版依赖随包内置并禁止卸载，不作为打包态可用的运行时安装功能；当前 sidecar 进程不会自动加载独立 app venv 的 `site-packages`，开发态以 `uv sync` 安装到主 `.venv` 为准。
- 云同步引擎与设置入口已全部移除；未来重新引入须先明确冲突策略、加密边界与恢复路径。
- RSS 能力已整体移除，不引入后台静默轮询/抓取；问答联网搜索默认关闭，用户可在 设置 → 知识问答 开启「联网 AI 搜索」，开启后仅在提问时按设置执行。
- 知识问答联网 AI 搜索默认关闭（`rag_web_search_enabled = False`），隐私预期冲突由设置开关显式授权 + 开启后 A2 按需触发双重治理：开关文案明示默认关闭、触发条件与外发范围，本地笔记正文不会整篇作为搜索词外发。触发联网后，DeepSeek 服务端工具仅在 `api_base` 主机为 `api.deepseek.com`、`model_name` 属于当前白名单 `_DEEPSEEK_SERVER_SEARCH_MODELS`（`{"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp", "deepseek-chat", "deepseek-reasoner"}`，2026-12-24 对线上 API 实测均 HTTP 200 接受工具声明；`deepseek-v4-pro` 实测 HTTP 400 明确不支持、不在白名单）且配置了 Key 时声明 `deepseek_web_search` 工具，流结束后把 `annotations` 区间转为正文 `[n]` 与网页来源；其他 provider 或模型（含 `deepseek-v4-pro`、非官方 API 主机）回退客户端抓取（Bing → DuckDuckGo → Baidu，跳过极短寒暄词）；设置开关描述文案已同步写明原生工具与回退抓取各自的适用配置，结果放在独立「【联网搜索】」外部证据块参与回答，不冒充知识库原文；客户端抓取在 A2 判定需要联网后启动（与后续语义注入/上下文拼装并行），共享 `rag_web_search_timeout_seconds`（默认 3.5s，可配置范围夹取 1–12s）的抓取时间预算（从抓取启动时计）；单次 HTTP socket 超时按剩余预算夹取，搜索/正文页抓取在预算耗尽或收到 `cancel_event` 时停止后续请求（超时的正文页在预算内退回 snippet），主流程取用结果或超时立即置位取消标志。客户端搜索失败/超时会降级为本地证据并计入一次 `degrade_stats` 的 `web_search` 计数以及本次 `retrieval_debug.degraded`（前端显示降级徽章）。

## 13. 书籍模块（v4.4，已实现）

书籍模块在知识库之上增加一层**成品书稿**：把已积累的素材编译成可读的书，并允许在书内按范围问答。它不改变知识库作为证据底座的地位——写书只读素材，成书不回灌素材管线。

### 13.1 目录与数据模型

```
<工作区>/
├── Notes/                  # 素材（写书证据源）
├── wiki/                   # 主题综述（可作为写书素材与大纲参考）
├── books/
│   └── {book_id}/
│       ├── book.json       # 书籍元数据与目录（唯一事实来源）
│       ├── chapters/*.md   # 章节正文（用户可见 Markdown）
│       └── exports/        # Markdown 导出
└── .noteai/                # 运行时状态
```

`books/` 与 `Notes/`、`wiki/`、`Raw/` 同级，随工作区隔离；不跨工作区聚合。书稿保持普通 Markdown，可被外部编辑器读取，不锁进数据库。

### 13.2 状态机与流水线

```text
draft → generating → review（人工确认）→ published
                 ↘ paused（取消；任务异常由 mark_failed 记失败状态）
```

- 流水线：素材范围 → 大纲 → 风格规范（style bible，失败时用 YAML 中的 `BOOK_DEFAULT_STYLE_BIBLE` 默认模板）→ 逐章生成 → 审校报告 → 人工确认发布。
- 写书完成后 `manifest.status` 进入 `"review"`，任务状态文件在全部章节成功时 `status="done"`、有失败章时 `status="failed"`（`failed_items` 记录章节与原因）；发布必须由用户显式触发（发布前检查审校可发布性，`summary.publishable` 不满足时发布按钮禁用），不自动发布。
- 当前 `generate_book` **单章失败不阻塞后续章节**：异常章节记 `entry["status"]="failed"` 并继续下一章；用户取消（`cancel_event`）时保存进度并把 `manifest.status` 与状态文件置为 `"paused"`，可点「开始写书/续写」重跑。
- **重跑跳过规则（当前代码行为）**：`generate_book` 遇到某章已有**非空正文文件**（`_existing_chapter`）即标记 `done` 并跳过（不重写已有正文）。因此界面上的「开始写书」承担续写/补写未写章节，不承担重写已写好的章节。
- **书库闭环（提案 C 已落地）**：支持单章重生成（工具栏「重新生成本章」、目录行 `↻` 按钮、审校报告问题项「重写此章」），重写覆盖前旧稿自动复制备份到 `.noteai/book_backups/{book_id}/`（不进 `books/`、不入索引/素材），新稿非空校验后经 `atomic_write_text` 原子替换；重写失败时原章节文件保持不变、目录项标 `failed`（目录显示「失败·可重试」与 `↻` 重试按钮）且 `write_state` 记录 `status='failed'` 与 `failed_items`；批量「开始写书/续写」只在 `entry.status == 'done'` 且正文非空时跳过，`failed` 残留旧稿也会重跑；工具栏「编辑大纲」弹窗支持改标题、新增/删除章节、上下调序与 AI 重新规划（二次确认、不删已写文件），经 `bookOutlineSave` 落盘时保留已有章节 `status`、为新章分配不撞旧 id 的 id、同步新 `order`/标题到章节 frontmatter，移除章节的已写文件移入 `.noteai/book_backups/` 而非物理删除；生成运行中拒绝保存大纲。所有单章重写复用 `_generating` 轮询与进度条。
- 写作只检索 `note` / `survey` 类型素材（`books/materials.py`），禁止检索书稿自身，避免自引用污染。


### 13.3 书内问答

- 范围三档：`chapter`（当前章 + 相邻章，默认）、`book`（全书）、`source`（仅素材）。
- 范围枚举为 `SCOPES = {"book", "chapter", "source"}`，`DEFAULT_SCOPE = "chapter"`。回答末尾以来源卡片列出实际被引用的来源（先对模型输出做 `_normalize_citations` 归一化 `【1】`/`[1,3]` 写法，再用 `_cited_sources` 过滤）；点击来源卡片：书籍引用定位并打开对应章节（可定位标题附近高亮），素材引用回到原文 `Notes` 文件并尝试定位小节标题。正文内联 `[n]` 当前为文本展示、主要跳转入口在来源卡片。
- 书稿不进入知识库的默认 RAG 检索；书内问答按所选范围即时读取章节构建上下文。书内问答子进程/流在独立 daemon 线程执行并通过 `book_chat_chunk` / `book_chat_done` / `book_chat_error` 事件回传，RPC 立即返回 `started`，不受 60s 普通 RPC 超时截断。

### 13.4 导出

- 当前支持 Markdown 单文件导出（含目录），脚注按全书出现顺序全局重编号以避免跨章编号冲突。
- 导出按钮在**有已写章节且当前不在生成中**时显示（`books.ts` 条件为 `hasBook && hasChapters && !_generating`）；后端导出函数本身不强制要求 `status == "published"`（旧 README「只能导出已发布书稿」不准确，已同步修正）。导出完成后在文件管理器中定位生成的文件（支持时）。
- PDF / DOCX / EPUB 书稿导出后置（导出非目标，见 §13.6；不影响 PDF 导入）。


### 13.5 隔离边界

`books/` 必须在文件监听、自动分类、链接发现、综述生成与素材索引扫描中显式排除，避免「写书 → 入库 → 分类 → 生成综述」的循环。**不要**把 `books` 加入全局 `IGNORED_DIRS`，否则书籍索引与阅读器目录也会被排除；应在各素材管线中做显式排除。

### 13.6 非目标

- 不做 PDF / DOCX 书稿导出、跨工作区书库聚合、自动发布、云端同步与多人协作（PDF **导入**文字层已支持）。
- 不改变现有笔记、图谱、语义与 CLI Agent 能力；书籍是并列的成品层，不是替代。

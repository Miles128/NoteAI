# NoteAI 产品与功能方案提案（PRD 研究稿 · 非生效 PRD）

> **文档性质**：本文是供产品负责人研究、取舍的方案提案集合，**不是生效需求文档**。
> - 唯一生效 PRD 仍为 [`documents/PRD.md`](../documents/PRD.md)；仓库不新增第二份名为 `PRD.md` 的文件（CI `check_prd_single_source.py` 强制）。
> - 本文件中的产品策略、新 UI 入口与交互取舍，**凡标题或决策栏已勾选「已拍板并落地 / 已落地」的条目均已修改代码并同步并入 [`documents/PRD.md`](../documents/PRD.md)**。截至本轮收尾的拍板总账：A（含工程配套 1–4 与 A2）全落地；B1 落地（B2 不采纳）；C 推荐闭环落地；D3+D1+G5 落地（D2 ACP 批准桥未做/暂缓）；E1/E2/E3a 落地（E3b 不采纳，E4 未指定参数维持现状）；F2 PDF 文字层导入落地、F3 OCR 不做；G2/G3/G4 T1/G5/G6 L-A 落地、G1 拍板保留 13 类不改代码；H 拍板短期内不对外分发（不做公证/公开 Release/Win-Linux），仅落地包瘦身与 identifier；I1 阶段 1、I2 K2、I3、I5 落地（I1 阶段 2、I4、K1 与跨经典图公共拖拽合并暂缓）；另在 I5 过程中修复了 AI 改写双 frontmatter/空 `{}` 块与 diff base64 乱码真实缺陷。已落地项以 [`documents/PRD.md`](../documents/PRD.md) 与代码为准；提案正文评审时点的「现状」快照保留作史料追溯。
> - 评审方式：每个提案末尾有「决策栏」。确定采纳的方案，先把对应章节合并/改写进 `documents/PRD.md`（同时把状态从「提案」改为「当前需求」），再进入开发。
>
> **基线说明**：提案基于 2026-12-24 代码快照（分支 `feat/rag-web-chat-and-audit-fixes`）。代码行号引用以该分支修复后为准。

## 总览与建议决策顺序

| 编号 | 提案主题 | 建议优先级 | 推荐结论（供参考） | 决策栏 |
|---|---|---|---|---|
| A | 联网搜索隐私治理、引用边界标注与默认模型 | P0（影响每次对话） | **已拍板落地（2026-12-24）**：联网 AI 搜索默认关闭；句级引用标注 + 来源徽标/分节；默认 `deepseek-flash`；工程配套 4 项已落地 | `- [x]` |
| B | L1 用户画像：补设置页维护入口，还是彻底下线 | P1 | **已拍板落地 B1（2026-12-24）**：设置页画像编辑/清空 + 独立 `{profile_section}` 段落 | `- [x]` |
| C | 书库单章重生成、失败重试与大纲编辑闭环 | P1 | **已拍板落地推荐闭环（2026-12-24）**：单章重写+旧稿备份+失败重跑+大纲编辑 UI | `- [x]` |
| D | CLI Agent 权限模式、人工批准桥与工作区安全边界 | P1（安全相关） | **已拍板落地 D3+D1+G5（2026-12-24）**：目录强约束 + macOS `sandbox-exec` 外层写沙箱与降级警告 + 动态示例 | `- [x]` |
| E | RAG 错误冷却、API 配置保存体验、对话保存与 L2 记忆口径 | P1 | E1/E2/E3a **已落地**；E3b 不采纳；E4（容量/自动起标题）未指定参数维持现状 | 部分落地（E1/E2/E3a `- [x]`，E4 未选） |
| F | PDF / OCR 采集是否回归产品范围 | P1（范围决策） | **已拍板落地 F2（2026-12-24）**：PDF 文字层导入已回归（选 MIT `pdfplumber`），OCR 明确不做、扫描件进 Inbox | `- [x]` |
| G | 关系类型收口、引用编号连续化、追问哨兵流式遮蔽与标签体验 | P2 | G1 **拍板保留 13 类不改代码 + 关系整合消化已直接落地**；G2/G3/G4 T1/G5/G6 L-A **均已落地** | `- [x]`（全部有拍板结论） |
| H | 安装包对外分发（Developer ID / 公证）、包体积与跨平台 | P1/P2 | **拍板短期不对外分发**（公证/公开 Release/Win-Linux 不做）；**包瘦身与 `app.noteai.desktop` 已落地并实测** | 部分落地（瘦身/identifier `- [x]`，分发不做） |
| I | 大型结构与工程重构提案（IDL 生成、双图谱收敛、CSS/大文件拆分等） | P2 | **I1 阶段 1、I2 K2、I3、I5 已落地**；I1 阶段 2、I4、K1 合一画布与跨图拖拽合并暂缓 | 部分落地（I1/I2/I3/I5 `- [x]`，其余暂缓） |

---

## 提案 A：联网搜索隐私治理、引用边界标注与默认模型（已拍板落地）

> **状态**：2026-12-24 负责人先拍板「隐私预期冲突」「引用边界风险」「默认模型」三项决策，随后追加「工程配套也做了」。以上三部分与下方四项工程配套均已在本分支落地代码、补齐单测、更新生效 PRD 与相关文档，并逐项跑通全量测试后提交。

### 决策结论与已实现内容

1. **隐私预期冲突 → 用设置里「联网 AI 搜索」开关来做**（负责人原话：「隐私预期冲突用 设置里开关联网 AI 搜索来做」）：
   - `rag_web_search_enabled` 默认改为 **`False`**，由 `设置 → 知识问答 →「联网 AI 搜索」` 显式开启（`AppConfig` 字段默认值、`rag_config.web_search_enabled()` 兜底值、`_save_ui_config` 的 `_coerce_bool` 缺省、`index.html` checkbox 去掉 `checked`、前端 `rag.ts` 回填 `uiConfig.rag_web_search_enabled === true` 全链一致）。
   - 开关标签改为「联网 AI 搜索 / Web AI search」，描述常驻明示隐私边界（默认关闭、提问文本作为搜索词外发、本地笔记正文不会整篇作为搜索词外发，并写明原生工具与客户端回退各自适用的模型范围，英文同步）。
   - 开关关闭时，常规问答**不启动客户端抓取线程，也不向 DeepSeek 声明 `deepseek_web_search` 工具**（`test_web_search_switch_off_blocks_deepseek_native_tool` 守护）。
   - 划词菜单显式点击「联网搜索」（`selection_route == "web"`）属于用户单次主动指令，不受全局自动联网开关关闭影响，仍按原流程走联网回答（PRD §6、§8 已写明）。
2. **引用边界风险 → 做引用标注：哪句话、哪几个方面来自哪里**（负责人原话：「引用边界风险 可以做 引用标注，那段话哪句话来自哪里或者哪几个方面」）：
   - **Prompt 句级/方面级规则**（`prompts/yaml/rag_assistant.yaml`）：每个含事实/数据/观点/结论的句子在句末标点之前紧随 `[n]`，不只在段末挂一个编号；多源共同支撑并列 `[1][3]`；不同来源/不同方面分句写、分别标注，不跨来源共用句末编号；模型自有知识补充句注明「（通用知识补充）」且不挂 `[n]`。
   - **双模式联网引用规则分流**：`RAG_CHAT_PROMPT` 新增 `{web_citation_rule}` 占位符，按是否声明 DeepSeek 原生工具注入 `RAG_CHAT_WEB_RULE_CLIENT`（手写【联网搜索】块 `[n]`）或 `RAG_CHAT_WEB_RULE_NATIVE`（本地 `[n]` 仍手写，网页不手写编号而由服务端 `annotations` 按 `start_index/end_index` Unicode 码点区间精确插入句末；引导一句聚焦一个网页方面、单独成句）。修复了原规则 11「声明工具时正文不要手写 [n]」把本地引用也一并禁掉的问题。
   - **划词联网提示词修正**：`RAG_ASSISTANT_WEB_PROMPT` 原先写「标注来源网址」而后端只识别 `[n]`，已改为句末 `[n]` 标注并要求通用知识补充句不挂编号；`RAG_ASSISTANT_WEB_TOOL_PROMPT` 增加单句单信息点引导以便服务端区间落准。
   - **服务端 `annotations` 准确落点与合流**：对照 DeepSeek 官方文档（`api-docs.deepseek.com/zh-cn/guides/web_tools/`），Chat Completions 的完整 `annotations` 在最后一个带 `finish_reason` 的 chunk `delta` 一次性下发、按 `content` 码点计区间；`_capture_stream_metadata` 增加按 `(url, start_index, end_index)` 幂等合并，兼容代理网关累计快照或增量分片而不丢/不重。插入从后往前进行，不与本地手写 `[1]` 的位置冲突（有本地 `[1]` + 网页 `[2]` 混合句级落点端到端单测）。
   - **底部来源卡片只列正文真引用的来源**：`_cited_sources` 改为在剥离 `SUGGESTIONS_JSON` 哨兵后的正文上筛选，追问文本里的 `[n]` 不再把正文没引用的来源误拉进卡片；同时把哨兵解析改为行首锚定 + `json.JSONDecoder().raw_decode`，修复了原正则 `[^\]]*` 在追问含 `[1]` 时截断导致丢建议的问题（顺带完成原提案 G3 的附带修复项）。
   - **前端可视化来源边界**：新增纯函数模块 `webui/js/citation-display.ts`（经 node + esbuild 在 pytest 中执行单测）；正文 `[n]` 角标按类型区分颜色（本地笔记=主题主色、网页=紫色系 `--color-link-outgoing`、结构化对象=点线下划线）并在 tooltip 显示「知识库笔记 / 网页来源 / 知识库对象」；底部来源卡片每项增加「笔记 / 网页 / 对象」徽标；代码块、行内代码、链接内的 `[n]` 不再被误转成引用按钮。点击跳转沿用原有能力：本地打开对应笔记小节/行高亮，网页新窗口打开 URL，对象打开语义工作台详情。
3. **默认模型配置 `deepseek-flash`**（负责人原话：「默认配置就是 deepseek flash」）：
   - `AppConfig` 默认 `api_base="https://api.deepseek.com"`、`model_name="deepseek-flash"`（`load_from_file` 的 `env_mappings` 兜底值同步）；`disable_thinking=True` 默认保留——官方文档确认非思考模式（`thinking: {"type": "disabled"}`）下 `deepseek_web_search` 走「模型自动判断搜索并附引用作答」，延迟更低；`max_tokens` 默认 32000 在官方 1~384K 范围内。
   - `config_handler._save_api_config` / `_test_api_config` 与 `llm_utils.test_api_connection` 缺省值统一为 `https://api.deepseek.com` + `deepseek-flash`；`index.html` 设置页 placeholder、`settings-general.ts` 保存/回填/重置默认同步。
   - **首启引导真实修复**：`onboarding.ts` 原先只把 `https://api.deepseek.com` 和 `deepseek-flash` 写进 `placeholder`（输入框 `.value` 为空），而 `_readApiForm` 空值回退却是 `api.openai.com`/`gpt-4`——新用户只填 Key 点测连必失败。现已预填输入框 `value`、默认高亮 DeepSeek 预设按钮、`_readApiForm` 回退改为 DeepSeek，并清掉 onboarding 残留的「本地加密存储」文案（改为 0600 权限文件如实描述）。
   - **不覆盖既有用户配置**：已保存在 `config.json` / `api_config.json` 里的 `api_base`/`model_name` 与 `NOTEAI_API_BASE` / `NOTEAI_MODEL_NAME` 环境变量优先级更高（有专门单测验证自定义 `gpt-4o` 不被覆盖）；首启仍保留 OpenAI 兼容与 Ollama 预设供切换。白名单命中后，全新默认配置只要填入 DeepSeek API Key 并开启「联网 AI 搜索」即可走原生 `deepseek_web_search`（有单测验证 `deepseek_web_search_available() is True`）。

### 工程配套（负责人追加「工程配套也做了」，四项已全部落地）

1. **配套 1：客户端联网延迟与超时治理（收紧预算 + 取消剩余抓取，替代两段式二次 LLM 拼接）**
   - 新增配置 `rag_web_search_timeout_seconds`（默认 **3.5s**，读取时夹取在 `[1.0, 12.0]`，非法值回退 3.5s），替代原硬编码 `_WEB_SEARCH_WAIT_SECONDS = 12`。
   - 采用**绝对 deadline**（从并行发起联网时 `time.monotonic() + budget` 计算）：本地检索耗时计入总预算，`web_future.result(timeout=max(0.0, deadline - now))` 不再在本地检索结束后额外白等（原逻辑本地检索慢时会「检索耗时 + 12s」双重叠加）。单测模拟检索耗时 1.2s、预算 1.0s、后台抓取挂起 5s，验证主流程在 `<2.0s` 内返回且触发取消。
   - **取消与 socket 超时夹取贯穿抓取链**：`chat_answer` → `_start_web_search` → `fetch_web_sources` → `search_and_fetch` / `web_search` / `fetch_page_content` 传递 `deadline` 与 `cancel_event`（`threading.Event`）。单次 `safe_get` socket `timeout` 按 `min(默认超时, 剩余预算)` 夹取（不整死锁在默认 5s/10s 上）；预算耗尽或取消时停止切换下一个搜索引擎/解析百度跳转/发起正文页请求（抛 `WebSearchBudgetExceeded(TimeoutError)`）。无论成功、超时还是异常，`finally` 都置位 `web_cancel`，主流程开始流式输出后后台页面抓取线程立即停手；因取消而停手的页面线程不再重复刷 `degrade_stats`。
   - **预算内尽量保留 snippet 证据**：搜索本身在预算内完成但正文页抓取慢时，在预算截止点返回 `snippet` 兜底的网页证据，不整批丢弃；搜索整体超时/失败才记一次 `degrade_stats["web_search"]`、写 `retrieval_debug["degraded"]` 并显示「联网搜索」降级徽章（有真实引擎异常链单测断言计数恰为 1）。
   - 未选两段式「先流式本地答案、联网回来再二次 LLM 追加」方案：该方案需调用两次 LLM（token 与费用近似翻倍）且引用编号与落库合并复杂；3.5s 预算 + 取消已把首 token 阻塞上限压到 3.5s 内（且默认关闭联网开关时阻塞为 0）。
2. **配套 2：DeepSeek 真实 `annotations` 响应验证（已用真实 API Key 实测）**
   - 用本机已配置的 DeepSeek 官方 API Key 发起真实 `stream=True`、`model="deepseek-flash"`、`thinking={"type": "disabled"}`、`tools=[{"type": "deepseek_web_search"}]` 请求（只发公开新闻提问，不含任何本地笔记内容）：
     - 共 73 个 chunk，首内容 token 约 1.34s，总耗时约 1.62s（非思考模式延迟很低）；`annotations` **只在第 72（最后）个带 `finish_reason="stop"` 的 chunk 的 `delta` 上一次性下发一次**，共 2 条 `url_citation`；`choice` 级或中间 chunk 均未出现 `annotations`——与官方文档完全一致，验证现有 `_ChatClient.stream` 从 `delta` 采集的位置正确。
     - 返回区间示例 `start_index=0, end_index=66` 与 `start_index=66, end_index=112`（对应正文总长 113 码点）：`apply_deepseek_web_annotations` 插入后精确得到 `……3700公里[1]。同日，……走向普惠应用[2]。`，两个 `[n]` 都落在句号之前，句级落点准确、2 条引用 URL 均可点。
   - 代码层 `_capture_stream_metadata` 幂等合并（按 `(url, start_index, end_index)` 去重）与「3 个 chunk 分片/累计下发 3 条 annotation 最终得 3 条引用」单测已在前一批落地；官方单次全量下发经幂等合并后仍是这 2 条，无副作用。
3. **配套 3：DeepSeek 模型支持范围核实（线上 API 实测，非只看文档）与设置页说明**
   - `GET https://api.deepseek.com/models` 实测返回模型 ID：`['deepseek-flash', 'deepseek-v4-pro']`（官方价格页脚注明 `deepseek-flash` 已升级为 DeepSeek-V4.1-Flash-1214，旧模型名仍兼容调用）。
   - 逐模型发送带 `tools=[{"type": "deepseek_web_search"}]` 的极小请求实测声明接受度（非思考与默认思考模式均测）：
     - **HTTP 200 接受**：`deepseek-flash`、`deepseek-v4-flash`、`deepseek-chat`、`deepseek-reasoner`、`deepseek-v4-flash-vision-exp`（兼容别名由 Flash 系列承接，非思考与默认思考模式均接受）。
     - **HTTP 400 拒绝**：`deepseek-v4-pro`——服务端原话：`The server-side tool calls (deepseek_web_search, deepseek_read_url) ... are unavailable for model deepseek-v4-pro. Please use deepseek-flash instead.`。
   - 据此 `_DEEPSEEK_SERVER_SEARCH_MODELS` 更新为上述 **5 个实测可用模型名**：解决了原提案指出的「`deepseek-chat` 用户静默回退爬虫」问题（有 `deepseek-chat` 走原生工具且不调用客户端抓取的集成单测）；`deepseek-v4-pro` 明确排除、自动回退客户端抓取（有单测守护）。`api_base` 带 `/v1` 后缀也按主机名 `api.deepseek.com` 正常命中。
   - 设置开关 `ragWebSearchDesc`（中英文）已写明：仅 DeepSeek 官方 API + `deepseek-flash`（含 `deepseek-chat` 等别名，不含 `deepseek-v4-pro`）走原生服务端工具，其余服务商/模型回退客户端抓取 Bing/DuckDuckGo/Baidu 网页正文；测试校验文案与代码白名单一致。
4. **配套 4：联网引用与本地引用隔离标识（徽标 + 色调 + 分节全部齐备）**
   - 底部来源卡片「网页」徽标与紫色角标/来源标题已在引用边界批次落地；本批补齐 `groupCitationsByOrigin` / `shouldShowCitationGroupHeaders`（纯函数，经 node+esbuild 在 pytest 中实测）：存在多类来源时按「知识库笔记 / 联网网页（外部来源）/ 知识库对象」分节渲染，**组内保持正文首次引用顺序且不改写后端下发的 `cite.index` 编号（G2 落地后该编号已是重编后的连续展示编号）**；只有单一来源类型时不显示冗余分组小标题。

### 验收与验证状态

- 全量测试当前 **1029 passed**（覆盖率门禁 ≥68% 实测通过）、mypy、全仓 ruff/format、前端 `tsc --noEmit` 与压缩构建全部通过。新增测试覆盖：3.5s 配置默认与夹取、绝对 deadline 不叠加等待与取消置位、预算耗尽/取消后不再发新 HTTP、socket 超时按剩余预算夹取、真实引擎失败单次降级计数、5 个实测白名单别名命中与 `deepseek-v4-pro` 排除、`deepseek-chat` 走原生工具、来源分组顺序与编号保持、分组 i18n 键中英齐全、设置文案与白名单一致。

### 原未选项的最终处置（A2 与 G2 后续也已追加落地）

- ~~A2（本地弱命中才联网 / 时效词触发）~~ **已落地（2026-12-24）**：联网开关开启后，常规问答先本地检索，`web_augment.should_supplement_web` 只在强时效词 / `gap` 题型 / 无本地可引原文 / 最高 `score` < `hyde_threshold` 时触发联网；本地命中良好时客户端零 HTTP 请求、DeepSeek 原生也不声明 `tools`（搜索词零外发）。客户端抓取改为判定后启动，3.5s 预算从抓取启动时计；原预取式绝对 deadline 测试相应调整为抓取预算测试。
- **两段式异步追加联网段落（先流式本地答案再二次 LLM 拼接）**：被 3.5s 总预算 + 取消方案替代，未采纳（避免双倍 LLM 调用成本）。
- ~~引用连续重编号 `[1..K]`（提案 G2）~~ **已落地（2026-12-24）**：展示层对最终引用子集按正文首现顺序连续重编为 `[1..K]`（详见 G2 节与 PRD §8）。

**决策栏（提案 A）**
- [x] 自定义组合已拍板并落地：设置「联网 AI 搜索」开关默认关闭治理隐私 + 句级/方面级引用标注与来源边界标识 + 默认模型 `deepseek-flash`
- [x] 工程配套 1–4 全部落地（3.5s 绝对预算与取消、真实 annotations 实测验证、线上实测模型白名单与设置说明、来源徽标/色调/分节隔离）
- [x] 追加采纳 A2（开关开启后再按弱命中/时效过滤）——已落地

## 提案 B：L1 用户画像闭环（B1 已采纳落地）

### 现状与断链证据

- 读取方：`python/sidecar/rag/chat_support.py::_load_user_profile()` 读取 `<workspace>/.ai_memory/user_profile.json` 的 `profile_md` 字段（截断 4000 字）；`RagHandler._do_rag_chat_inner` 每次提问读取，经 `_personal_context()` 拼成字符串：
  `用户画像（仅用于理解用户背景，不视为知识库证据）：\n{profile}`。
- 断点 1（无写入方）：全仓 Python、TS、设置界面中**没有任何代码写这个文件**。README 与旧 PRD 描述的「设置 → RAG 助手 → 用户画像 Markdown 编辑器」在当前 UI 不存在。
- 断点 2（槽位混用）：`RagHandler` 把画像与对话历史合并成一个 `context` 字符串，作为 `compressed_history` 传给 `answer_with_rag`，最终塞进 `RAG_CHAT_PROMPT` 的 `{history}` 占位符下；而 `prompts/yaml/rag_assistant.yaml` 在该占位符正上方写的是 **`对话历史：`**。用户画像被模型当成「对话历史」读入，且和「仅用于理解用户背景，不视为知识库证据」这一行说明混在标题之下。
- 补充：本次审计已核对画像确实会被注入（文件手动存在且非空时），并非死代码完全不执行；问题是没有维护入口、prompt 归类错误。

### 方案选项

- **方案 B1（推荐 · 轻量补全）**：
  - 设置页「知识问答」增加「用户画像（可选）」卡片：多行 Markdown textarea + 字数提示（上限 4000 字）+ 保存/清空按钮，保存只写文件、不调 LLM 提炼（延续 PRD「不自动提炼人格记忆」原则）。
  - 后端新增两个或复用一个 RPC（如 `get_user_profile` / `save_user_profile`；若走 RPC 需同步更新 Python `router.register`、Rust `ALLOWED_PYTHON_METHODS`、`api.ts`、`globals.d.ts` 并跑 `sync_rpc_whitelist.py`）。写入用 `utils/atomic_write.atomic_write_text`，权限 0600；空内容时删除或置空 `profile_md`（语义一致即可）。
  - Prompt 模板 `RAG_CHAT_PROMPT` 增加独立 `{profile_section}` 占位符（放在「参考资料」之外、`对话历史` 之前，并写明「以下用户背景只用于理解措辞与偏好，严禁作为 `[n]` 证据来源」），`answer_with_rag` 把 profile 与 history 分开传参，不再拼进 history。
  - `answer_without_retrieval` 的通用兜底问答若需要背景一致性，可同步传只读画像（可选；默认建议只在工作区 RAG 回答注入）。
- **方案 B2（彻底下线 L1）**：删除 `_load_user_profile` / `_personal_context` 的 profile 分支与相关单测，从 PRD §3/§5.1/§12.6 和 README 删除 L1 画像条目（只保留 L2 会话上下文），减少一个空转概念。适合希望产品极简、不做个性化的情况。

### 验收标准（采纳 B1 后）

- 保存画像后 `.ai_memory/user_profile.json` 存在且权限为 0600，AI 总开关关闭时不触发任何模型请求；切换工作区 A → B 时 B 不会读到 A 的画像。
- 构造画像「我是儿科医生，请少讲儿科基础常识」+ 知识库含「儿科定义」的测试用例（mock LLM 捕获 prompt）：画像出现在独立背景段落而非「对话历史」下，回答引用仍只能来自 `[n]` Notes 证据；画像内容不出现在 `citations` 列表里。
- 清空保存后，后续提问 prompt 不再包含画像段落，文件被清理或 `profile_md` 为空。

**决策栏（提案 B）**
- [x] 采纳 B1（补设置页编辑 + 独立 prompt 槽位）——已落地并全量测试通过
- [ ] 采纳 B2（彻底移除 L1）
- [ ] 暂缓（PRD 保持标注「只读预留、无 UI 入口」）

---

## 提案 C：书库单章重生成、失败重试与大纲编辑闭环（推荐闭环已落地）

### 现状与断链证据

- 后端已有完整实现且被单测覆盖：
  - `BookHandler._book_outline_save`（RPC `book_outline_save`）→ `pipeline.save_outline()`；前端封装 `window.api.bookOutlineSave` 存在。
  - `BookHandler._book_generate_chapter`（RPC `book_generate_chapter`）→ `pipeline.generate_chapter()`，走后台任务 `_start_task` 执行，防并发 `pipeline.is_running`；前端封装 `window.api.bookGenerateChapter` 存在。
- 前端断点：`webui/js/books.ts` **从不调用**上述两个方法。工具栏只有：
  - `book-outline-btn`「生成大纲」（仅在没有 `toc` 时显示：`books.ts:189`）；
  - `book-generate-btn`「开始写书/写书」（有 `toc` 即显示，调 `bookGenerateAll`）；
  - `book-cancel-btn`、`book-review-btn`、`book-chat-btn`、书签与导出按钮。
- 流水线重跑语义导致「重写不了不满意的章节」：`pipeline.generate_book()`（`python/sidecar/books/pipeline.py:446-450`）遇到 `_existing_chapter(book_dir, entry["id"])` **非空即跳过并标 `done`**。因此：
  - 已完成但用户不满意的章节，点「开始写书」永远跳过；
  - 上次生成**失败但本地留有旧版本正文**的章节（例如重新生成失败后旧文件未删，或中途异常时旧文件仍在）也会被当成已完成跳过；
  - 大纲一旦生成便无法编辑章节标题、调整顺序或重新规划（`outlineBtn` 在 `hasToc` 时直接 `display: none`）。
- 状态细节：全部章节循环完后 `manifest["status"]` 固定设为 `"review"`，`write_state` 的 `status` 为 `"failed"`（有失败章）或 `"done"`；审校弹窗 `renderReview` 只有问题列表文本和「确认发布」按钮，没有「去重写某章」动作。

### 建议方案（C-推荐：补齐「审阅—重写—再审校—发布」闭环）

1. **单章重生成入口**：
   - 位置：目录（TOC）项 hover 或章节阅读页头部加「重新生成本章」按钮；审校报告里 `chapter_id` 对应的问题项旁加「重写此章」快捷按钮。
   - 调已有 `window.api.bookGenerateChapter(bookId, chapterId)`（检查 `api.ts:335` 附近 `bookGenerateChapter` 的参数签名：`params` 是否传 `{book_id, chapter_id}` 对象——实施时先核对 `api.ts` 该条定义的 `params` 函数签名，按实际签名传参）。生成期间复用现有 `_generating` 轮询和进度条。
2. **重生成前保留旧稿（安全边界）**：
   - 选项 C1（推荐）：覆盖写新章前，把旧 `chapters/{id}.md` 复制到工作区 `.noteai/book_backups/{book_id}/{chapter_id}-{timestamp}.md`（运行时备份，不进知识库索引，也保持 `books/` 目录只放干净成品 Markdown 的约定）。审校未通过或用户不满意时可手动找回，未来再加「版本历史」UI。
   - 选项 C2：只写临时文件，生成成功后才原子替换目标章（失败保留旧稿但状态记为失败，不被下次 `generate_book` 误判完成）。
   - 推荐 C1 + C2 组合：先写临时文件验证 LLM 返回非空且结构有效，原子替换前 `shutil.copy2` 备份旧稿，任何异常保留旧稿不动。此改动只需限定在 `pipeline.generate_chapter()` 内部，不改变 RPC 接口。
3. **批量「续写 / 重试失败章节」语义修正**：
   - `generate_book` 跳过条件改为「`entry.get("status") == "done"` **且** 本地已有非空正文」。上轮失败标 `failed` 的条目即使残留旧文件也会重新生成；上轮成功已完成的章节继续跳过以节省 token。
4. **大纲编辑与重新规划**：
   - 有 `toc` 时不再完全隐藏大纲操作，提供「编辑大纲」次按钮（或点大纲标题进入编辑态）：支持编辑章节标题、增删章节、上下移动调整 `order`，保存时调 `bookOutlineSave`（后端 `pipeline.save_outline` 已做规范化）。
   - 「重新生成大纲」需二次确认，并明确说明「只改目录不删已写章节」还是「清空重写」（推荐只更新目录元数据并保留已写章节文件，冲突章节在审校中提示，避免一键毁稿）。
5. **范围选择联动（小项）**：核对新建书表单 `source_scope`（素材范围）是否已在 UI 可配置——若 `book_create` 传了默认空 scope 导致 `collect_sources` 全库取材，建议在大纲生成前提供「素材主题范围」多选（仅列 `Notes/` 主题与综述，排除 `books/` 已有隔离已保证）。实施前先核查 `books.ts` 创建表单实际字段再决定是否新增。

### 验收标准

- 已写好的第 3 章点击「重新生成本章」后，只重生成第 3 章，第 2/4 章 mtime 与内容不变，旧第 3 章备份存在，完成后自动刷新正文与审校状态。
- 上轮 `failed` 且残留旧正文的章节，执行「开始写书/续写」会重新生成；上轮 `done` 的章节跳过。
- 章节生成失败后旧正文文件仍可读、未被半写入内容覆盖；并发重复点击只启动一个任务。
- 大纲可编辑标题/增删/排序并通过 `bookOutlineSave` 落盘；全链 RPC 白名单测试与书籍单测通过，不破坏 `books/` 隔离约束。

**决策栏（提案 C）**
- [x] 采纳推荐闭环（含备份、失败重跑规则、大纲编辑）——已落地（含备份目录、失败保留原稿标 failed、顺序写回 frontmatter、移除章移入备份）
- [ ] 只做最小版：补「重新生成本章」+ 失败重跑跳过条件（不动大纲编辑）
- [ ] 暂不开发 UI，保留后端接口现状（PRD 已注明后端就绪、UI 未接入）
- [ ] 不需要单章重生成能力 → 后续整链删除 `book_generate_chapter` / `book_outline_save`

---

## 提案 D：CLI Agent 权限模式、人工批准桥与工作区安全边界（D3+D1+G5 已落地）

### 现状与本分支已做的安全修复

- 支持 4 个外部 CLI（`registry.py`）：OpenCode、Codex、Gemini、Kimi。README 已同步更正（此前误写 Claude Code 且漏 Kimi）。
- 本分支已修复（未改变默认权限策略）：
  - Gemini 原先传 `--mode autonomous`（非官方参数，会报错退出）已改为官方 `--approval-mode yolo --skip-trust`；`-m` 模型参数补齐。
  - Kimi `-m`、Codex `--model` 模型参数补齐；`model` 输入框原先 placeholder 裸键问题已修。
  - `run_cli_agent` 现在支持从 RPC 传入布尔 `skip_permissions`，但**默认仍为 `True`**，前端 `api.ts` 默认也传 `true`，UI 尚未提供开关。
- 各 Agent 当前命令与真实沙箱能力（已核对源码与官方文档）：

| Agent | 免确认参数 | 模型参数 | 工作区外写限制的真实强度 |
|---|---|---|---|
| Codex | `codex exec` 非交互模式默认就不逐个询问（官方文档）；NoteAI 固定加 `--sandbox workspace-write` | `--model` | **OS 级沙箱**（macOS Seatbelt）限制写工作区内，最稳 |
| OpenCode | `--dangerously-skip-permissions` | `-m` | 注入 `OPENCODE_CONFIG_CONTENT` `permission.external_directory = "deny"`；但 bash 工具执行 shell 命令时是否被该权限完全拦截取决于 OpenCode 版本对 bash 规则的实现（需实测验证） |
| Kimi | `-y`（yolo，自动批准常规工具，CLI 仍可能追问） | `-m` | 无 OS 沙箱；跨目录限制只靠 prompt 文字（`cli_agent.yaml` 的边界模板） |
| Gemini | `--approval-mode yolo --skip-trust` | `-m` | 无 OS 沙箱；跨目录限制只靠 prompt 文字 |

- **关键技术约束（影响方案可行性）**：
  1. `cli_agent/base.py:236` 启动子进程时 **`stdin=subprocess.DEVNULL`**！这意味着任何需要交互输入「y/n 批准本次工具调用」的 CLI 在非交互模式下根本读不到用户的回答——简单把 `skip_permissions` 改成 `False` **并不能带来一个可用的「弹窗人工确认」体验**，只会导致 CLI 自动拒绝写操作、或挂起等待输入直到用户点停止。
  2. `cli_agent_handler._run_agent` 的 `workspace_path` 来自前端参数（UI 传空串回退 `config.workspace_path`），`env.py::resolve_workspace` 只检查目录存在且是目录，**不强制要求等于当前 `config.workspace_path`**（本地桌面单用户下风险有限，但 CLI Agent 一旦被诱导可在工作区外执行任务）。
  3. `prompts/yaml/cli_agent.yaml` 的 `OPENCODE_WORKSPACE_PROMPT` 里硬编码了个人目录示例 `Notes/AI产品经理之路/01_认知重塑/术语手册.md`（对没有该目录的用户是无效示例，且把个人目录命名风格写进了通用 prompt）。因本次不改提示词文案，未动，列入此提案清理。

### 方案选项

#### 1. 权限交互层（三选一或分阶段）

- **方案 D1（短期推荐 · 默认安全提示 + OS 沙箱补强，不假装能做非交互弹窗）**：
  - 保持当前自动执行能力（因为外部 CLI 桥本质上是非交互自动化桥），但在 CLI 面板设置项中增加一个醒目的「自动批准外部工具调用」开关（默认开还是关由你定；若默认关，则需接受大部分写文件任务在非交互下会被拒，所以更合理的是**默认开 + 每次切换 agent 时的风险说明 + 仅信任 vault 下使用**）。
  - **用 macOS `sandbox-exec`（Seatbelt）给没有原生沙箱的 CLI（Kimi、Gemini、OpenCode 的子 shell）统一套上外层写沙箱**：生成临时 profile `(version 1) (allow default) (deny file-write* (subpath ...))` 白名单只允许写 `workspace`（以及 CLI 自身必要的缓存/日志临时目录，如 `~/.kimi-code`、session 目录——需实测最小豁免集），通过 `/usr/bin/sandbox-exec -f profile <cli> ...` 包裹启动。
  - 优点：把 Kimi/Gemini「只靠提示词不越界」升级为**内核强制写边界**，提示词注入也无法改写 vault 外的用户文件；`sandbox-exec` 是 macOS 系统自带，不新增依赖。
  - 注意：macOS 15/26 对 `sandbox-exec` 仍可用但属私有/弃用标记接口，需做不可用时的优雅回退（直接启动并记录 `sandbox_enforced: false` 到事件里，前端明示「本次未启用系统沙箱」）；且 `base.py` 已有测试需相应 mock。
- **方案 D2（中期 · 真正的批准桥）**：把执行通道从 `stdin=DEVNULL` 的裸 `-p` 非交互命令升级为支持权限回调的协议模式：
  - Kimi CLI 支持 `acp`（Agent Client Protocol over stdio，本地 `kimi --help` 已证实有 `acp` 子命令）或 `--output-format stream-json`；
  - 研究各 CLI 的 ACP `session/request_permission` 或 hook/SDK 权限回调接口，在 NoteAI 前端做「允许一次 / 本次会话允许该类工具 / 拒绝」审批卡片，用户在 UI 点击后通过管道回写批准响应。
  - 代价大、四家协议差异大，建议只对 ACP 支持的 agent 试点（如 Kimi），其余保留 D1 沙箱模式。
- **方案 D3（纯收紧目录，不改 OS 沙箱）**：后端强制 `workspace_path` 必须与 `config.workspace_path` 解析后一致（拒绝 RPC 传任意其它目录），并清理 OpenCode prompt 个人目录硬编码示例为通用占位（如 `Notes/主题A/子主题/示例.md`）。这是最小代码量打底项，**建议无论选 D1/D2 都做**。

#### 2. OpenCode bash 外逃实测

用一个测试 vault 让 OpenCode 执行「读取并列出 `/tmp/noteai-outside-test.txt` 是否存在（只读测试文件，先预建）」，确认 `OPENCODE_CONFIG_CONTENT` `external_directory: deny` 在 `--dangerously-skip-permissions` 下是否对 bash 工具生效。若 bash 可绕过，则外层 `sandbox-exec`（D1）必要性更高。

### 验收标准（以 D1 + D3 为例）

- 开启系统沙箱后，要求 Kimi/Gemini 创建或修改 `<工作区父目录>/outside.txt`，文件系统层面失败且 vault 外文件不存在；在工作区内 `Notes/` 创建文件成功。
- 沙箱不可用时事件流携带明确降级标识且 UI 显示警告，不静默声称「已限制在工作区」。
- `run_cli_agent` 传入不同于 `config.workspace_path` 的 `workspace_path` 时返回明确拒绝（或仅允许 `config.workspace_path` 的子目录——二选一并写入 PRD）。
- OpenCode 示例 prompt 不再含特定个人主题目录名。

**决策栏（提案 D）**
- [x] 先做 D3（目录强约束 + 清示例）＋ D1（macOS 外层写沙箱与降级提示）——已落地（D3 取「等于或位于当前工作区子目录内」规则并写入 PRD；含 SBPL 路径转义、Codex 原生沙箱不重复包、Linux/缺失时降级与前端警告）
- [ ] D3 + 保持 prompt 边界，只加 UI 风险提示（最小投入）
- [ ] 立项调研 D2（Kimi ACP 权限批准桥试点）
- [ ] 其他：____________

---

## 提案 E：RAG 冷却策略、API 配置保存体验与对话输出能力（E1/E2/E3a 已落地，E3b 不采纳，E4 维持现状）

### E1. RAG 错误冷却误伤过重（已采纳推荐方案落地）

- `RagHandler._do_rag_chat_inner` 在任何检索/LLM 异常（`chat_answer.py` 中对 `APIConfigError` 和其他 `Exception` 都调用 `cls._record_error(...)`，以及 `rag_handler.py` worker 未捕获异常）后，把 `{ts, msg}` 写入工作区级 `.noteai/rag_index/error_state.json`。
- 之后 `rag_error_cooldown_seconds`（默认 **180 秒**）内，`_check_error_reset()` 对所有会话的新问题直接返回 `[冷却] ...` 拒绝回答。一次偶发 TCP 抖动或服务端一次 500，会让整个知识库全部对话锁死 3 分钟；且冷却文件不带模型/provider 标识，改完 API Key 立刻提问也会先撞冷却（除非手动触发索引构建清掉它）。
- **推荐方案 E1**：
  - 鉴权/余额/配额类错误（401/403/insufficient_quota）才冷却 60s（这类错误立刻重试确实只会继续失败）；网络超时、连接重置、502/503 限流退避由 `_retry_with_backoff` 处理，**不再写全局冷却文件**。
  - 若保留冷却，key 加入 `api_base + model_name + 当前 api_key 哈希前 8 位`（不落完整 Key），改 Key 立即失效冷却；冷却只针对触发失败的会话或不锁只读重试。
  - 冷却响应提供「立即重试」按钮（前端发送 `force_retry: true` 跳过 `_check_error_reset` 并删除冷却文件）。

### E2. API 配置保存与连接测试解耦、允许清除 Key（已采纳推荐方案落地）

- 现状（`python/sidecar/handlers/config_handler.py::_save_api_config`）：
  - `api_key` 为空直接返回「API Key 不能为空」→ **用户在设置页无法删除已保存的 Key**（本机凭据文件一旦写入，只能换另一个有效 Key 覆盖，不能清空停用）。
  - 每次保存前强制执行 `test_api_connection`（真实调一次 LLM `"Hi"`，最多等 30s）→ 断网、公司内网拦截外网或模型服务临时故障时，用户连本地把 `model_name`、`temperature`、`max_tokens` 改一下保存都做不到；每次保存还额外烧一次模型 token。
  - `save_api_config` 本分支已移至 `slow=True` 慢池（不再堵快 worker），这是好的；下一步应把它改成纯保存（几毫秒完成）。
- **推荐方案 E2**：
  - `save_api_config` 只做格式校验（Key 非空且非掩码时长度检查、URL 格式校验）并落盘，**不在保存接口内联网测连**。设置页与首启引导的「测试连接」按钮继续调用独立的 `test_api_config`（已存在，且明确不保存），显示「测试通过 / 未测试直接保存」状态。
  - 增加清除 Key 能力：前端在输入框留空并确认后发送显式 `clear_api_key: true`（避免用户误清空掩码框时意外删 Key），后端删除 `credentials/api_key.dat`（给 `keyring_store.py` 补一个简洁 `delete_api_key()`）并把 `config.api_key` 置空保存；保留 `store_api_key` 0600 原子写。
  - 配置校验区间写清楚：`max_tokens`（默认 32000）与 `max_context_tokens`（默认 128000）关系校验（输出 `max_tokens` 不应超过上下文窗口扣除 prompt 后的余量，超出时给出提示或自动夹取说明）；环境变量 `NOTEAI_API_KEY` 只读覆盖时 UI 显示「当前由环境变量提供 Key」并禁用覆盖提示（`app_config.py` 已有环境变量优先逻辑，核对 `_get_api_config` 是否提示来源）。

### E3. 对话回答的保存/导出与周报一致性（E3a 已采纳落地，E3b 不采纳）

- 现状：README 旧文案声称「存为笔记到 `Notes/RAG对话/` 或 `wiki/`、追加到主题综述」。经代码核查，改造前 `assistant.ts` 没有「存为笔记」按钮（现已按 E3a 落地），后端也没有保存到综述的 RPC（`create_note_from_draft` 只被「周报保存为笔记」（`home.ts:487`）与笔记草稿（`note-draft.ts`）使用）。本次文档漂移修复已把 README 改为真实描述；如果你希望保留产品上的「问答回流知识库」闭环，需单独立项：
  - **方案 E3a（轻量）**：回答气泡工具栏加「存为笔记」→ 复用现有 `create_note_from_draft(title, topic, content)`，把正文（不含追问哨兵）与来源脚注（引用的 `Notes/` 路径和行号整理为文末「参考来源」列表）保存到 `Notes/知识问答/` 或用户选定主题目录；保存后提示「已保存到笔记」，是否立即重建该文件索引沿用现有 watcher 链路（避免重复手动索引）。
  - **方案 E3b（回流进综述，需慎重）**：「追加到主题综述」**不建议直接拼接进 `{topic}_综述.md`**——因为综述是由 `Notes/` 源笔记派生的物化视图，下次级联更新综述时手拼内容会被重算覆盖（违反 PRD §3「wiki 是可重建的物化视图」原则）。若希望洞见沉淀，正确方向是 E3a **先存成 `Notes/` 下的对话笔记，再正常参与综述级联与索引**，让知识闭环符合三层架构。
  - **回音壁防护（E3a 已采纳默认排除）**：保存的笔记 frontmatter 带 `type: qa_archive` 和 `origin: assistant`，`chunker` 标 `doc_kind='qa_archive'`，RAG `retriever` 默认 `include_qa_archive=False` 多层过滤排除（缓存键区分），只有显式传 `include_qa_archive=True` 才包含；也不触发 `_do_suggest_links_for_file` LLM 任务。

### E4. 会话上下文与存储边界确认（文档已按现状对齐，确认是否改行为）

- 本分支 `chat_store.py` 已实现 `.noteai/chat/chat.db`（SQLite WAL、默认保留最近 100 个对话、单条 >16KB zlib 压缩、可重命名/删除/分页加载）；重开对话恢复消息到界面（重开后漏恢复 `_chatHistory` 导致追问丢上下文的 bug 已在本分支修复）。
- 当前行为：发送给模型的历史 = 当前会话内存中最近 12 条裁剪后由后端 `_limited_history` 截取**最近 6 条**（总字符预算 `min(5000, max(400, int(max_context_tokens*0.25)))`，单条最长 1200 字符首尾压缩）+ 早期历史 jieba 主题锚点词（最多 5 个关键词附加到检索 query）。不调 LLM 做历史摘要，不写 `.ai_memory/user_profile.json`。
- 待你确认的产品小项：
  - 对话超过 100 个自动淘汰最旧对话是否太激进（重度用户可能想保留重要问答；可选「收藏/置顶对话不参与 100 条淘汰」或上限调到 200/500，SQLite 体积有压缩很小）。
  - 会话标题目前取首条用户消息前 40 字（`_derive_title`），是否加可选的「首次回答后用一次小模型调用起标题」（增加一次轻量 LLM 请求，可默认关）。

**决策栏（提案 E）**
- [x] E1（冷却分级与改 Key 失效）采纳 —— 已落地（60s 仅鉴权/配额冷却 + `fp` 绑定改 Key 失效 + 立即重试 `force_retry` 按钮）
- [x] E2（保存与测连解耦 + 显式清除 Key）采纳 —— 已落地（含环境变量只读提示、max_tokens 窗口夹取与测试凭据全局隔离）
- [x] E3a（回答存为 Notes 笔记，默认不回灌 RAG）采纳 —— 已落地
- [ ] E4（对话容量与标题策略）：负责人未指定参数，维持现状（100 对话容量与首条消息前 40 字标题均不改代码）

---

## 提案 F：PDF 与 OCR 采集是否回归范围（F2 已拍板落地，OCR 不做）

### 现状与矛盾背景

- PDF 全链路已于提交 `995da2d`（2026-10-31，`refactor(conversion): PDF 全链路移除`）主动删除：删除 `PDFConverter`、`utils/pdf_utils.py`、前端 pdf.js 资产、`PyMuPDF` 依赖与 `.pdf` 监听/导入/预览支持，测试明确断言 `.pdf` 不再支持。
- 当前实际支持格式（`modules/file_converter.py` 与各 `SUPPORTED_FORMATS`）：
  - `.docx`、`.doc`、`.pptx`、`.ppt`、`.html`、`.htm`、`.txt`（另 `.md` 直接入库）。
  - 网页 URL 下载 HTML 转 Markdown，原件 HTML 归档 `Raw/`；不含图片 OCR。
- 旧 PRD 内部自相矛盾：§5 第 108 行写「扫描型 PDF 提取失败时进入 Inbox，**不做 OCR**（已实现）」，但 §5 第 118 行与 §11.1 又写「PDF/DOCX/**图片 OCR** P0」。本次文档对齐已把正式 PRD 改成真实范围（无 PDF、无 OCR），把「未来是否支持」交到这里由你拍板。

### 方案选项

- **方案 F1（推荐默认 · 保持不支持）**：正式确认 PDF 与 OCR 为当前非目标（同 RSS、云同步）。需要读 PDF 的用户先用外部工具转 Markdown/DOCX 再导入。零新增依赖、零维护面，适合聚焦「学得快」核心闭环。
- **方案 F2（折中 · 仅文本层 PDF，不做 OCR）**：
  - 作为可选 `ingest` extra 依赖（如 `pypdf>=4` 纯 Python 轻量，或 `PyMuPDF` 若接受其许可证 AGPL/商业双许可注意——**商用闭源分发需谨慎，AGPL 的 PyMuPDF 打进 MIT 闭源 DMG 有许可证冲突风险，pypdf（BSD）或 pdfminer.six（MIT）更干净**，选依赖前先核对 License）。
  - 仅提取内嵌文本层，保留页码标记（如 `<!-- page 12 -->` 或小节页码供引用跳转）；若页面提取字符数低于阈值（如整页 <20 字，疑似扫描件），**不调用 OCR**，直接把该文件转换失败原因写清「疑似扫描版 PDF，当前版本不含 OCR」并进入统一 Inbox 转换失败项（支持忽略/重试导入）。
  - 原件仍归档 `Raw/`，预览第一期不做内置 PDF 阅读器（打开系统预览或仅看转换后 Markdown），避免重新引入重型 pdf.js 前端资产。
- **方案 F3（PDF + 图片 OCR 完整链）**：需要引入 OCR 引擎（如 `rapidocr-onnxruntime` / PaddleOCR 等，模型几十至上百 MB，中文识别精度与速度权衡大）或调多模态视觉模型 API（按页送图给 vision LLM，成本与隐私外发需提示）。与当前轻量 ONNX 栈兼容的 `rapidocr-onnxruntime` 可评估，但应作为独立里程碑立项并做黄金页准确率验收，不进当前 P0。

### 验收标准（若选 F2）

- 带文字层的 PDF 转 Markdown 正文非空、保留页码定位、原件入 `Raw/`、frontmatter 记录 `source` 与 `source_sha256`，重复导入幂等跳过。
- 扫描件（无文本层）不崩溃、不静默产出空白笔记，转换失败进 Inbox 且文案明确「疑似扫描件、不含 OCR」。
- `pypdf`/`pdfminer.six` 依赖许可证与所选 extra 在 `pyproject.toml` / README / LICENSE 说明一致；若默认不装 extra，未安装时导入 PDF 给出明确安装引导而不是 Traceback。

**决策栏（提案 F）**
- [ ] F1 保持非目标（已被 F2 决策取代）
- [x] F2 回归纯文本 PDF（依赖选定 **`pdfplumber>=0.11.0`（MIT）**，已落地：文字层/表格/分页锚点转 MD、Raw 归档、扫描件进 Inbox 失败项不做 OCR、只读 Markdown 预览）
- [ ] F3 立项评估 OCR（选引擎路线 ____）

---

## 提案 G：语义关系收口、引用编号、哨兵遮蔽与标签体验（G1 拍板保留 13 类不改代码；G2–G6 已落地）

### G1. 13 类关系定义与实际只有 9 类在产出（用户拍板：保留 13 类，不改关系总量代码约束）

> **负责人拍板结论（2026-12-24，整合消化引擎已于 2026-12-25 直接落地）**：原话「13 类关系保留 关系总量变化不需要改代码 会自动加入关系的整合消化」，随后拍板「关系整合消化直接做」。即：**不采纳 R1**（不收敛 9 类、不删 4 个 `manual` 枚举、`relation_types.py` 与 13 类数量约束保持原样），也**不按 R2 补写枚举入口代码**；「关系整合消化」引擎已落地为 `python/sidecar/semantic/relation_digest.py`（并入生效 PRD `v4.4.22` §10.3）：纯元数据驱动（源码零类型代码字符串，类型集合后续变化自动承接）、合并同块/反向重复并规范化对称边（保留跨块 `weight` 证据）、清理无效/悬空边（保留文档结构边）、持久化人工确认/驳回/挂起决策跨块重抽与合并回放（修复重抽重置人工审核状态缺陷）、按「已有 active 吸收 + 跨独立文档佐证」消化 `pending` 类型边并统一四处视图排除 `rejected`。下方 R1/R2 分析保留作评审史料，不再执行。

- 事实（已核查全仓 SQL 写入与 grep）：
  - `relation_types.py` 固定 13 类（8 类 `tier="llm"` + 4 类 `tier="manual"` + 1 类 `MENTIONED_IN`）。
  - LLM 抽取写入前 8 类；`MENTIONED_IN` 由 `store_object_relations.py` 按文档重建规则边（`source_id`=对象 id、`target_id`=文档 id、`block_id=NULL`、`confidence=1.0`；对象与文档的一对多来源块定位存在 `semantic_mentions` 表，不在 `MENTIONED_IN` 边里逐块展开）。
  - **4 个 `manual` 类型 `SAME_AS` / `COMPARES_WITH` / `CONTRADICTS` / `SUPPORTS` 在生产代码里没有任何 `INSERT` 写入入口**：`SAME_AS` 在整个 Python 代码里只出现在 `relation_types.py` 定义行（`entity_merge.py` 合并实体时直接改写已有边的端点 ID 或重算合并，不写一条 `SAME_AS` 关系边）；`update_semantic_relation_status`（`governance.py`）只能修改**已存在关系**的 `edge_status`（active/pending/rejected），不能新建一条关系。
- 冲突的规则：`AGENTS.md` §4 与 PRD §10.3 规定「关系固定 13 类，新增必须合并或删除保持总量不变」，于是这 4 类像被「配额定住」的空壳，永远占着枚举、图例筛选和下拉选项位置但出不了数据。
- 方案选项：
  - **R1（推荐 · 收敛到真实 9 类，放开数字硬约束）**：把 `RELATION_TYPES` 收敛为实际有来源的 9 类（8 LLM + `MENTIONED_IN`），同步修改 `AGENTS.md`、PRD、前端图例与查询闸门测试（删除历史死类型兼容分支，DB 里若有旧类型行做一次性迁移/忽略）；`SAME_AS` 的同义合并信息本来已由「实体合并改写 ID + 别名表 `entity_aliases`」更直接地表达，不需要额外对称边。
  - **R2（补全 4 类写入链）**：给实体合并流程写 `SAME_AS` 边（注意合并后两端 ID 合一，`source_id == target_id` 自环边没有图价值，只能用于跨库外部对齐，不推荐）；在详情面板提供「手动添加对比/冲突关系」编辑器（违背 PRD「不做人工维护关系图」的非目标原则）。综合来看 R1 更符合产品定位。
  - 另建议把 `IGNORED_DIRS` 已经清理为小写纯集合这类「规则与实现一致」原则同步到 `RELATION_TYPES`：规则只约束「不允许自由字符串泛滥」，不再硬卡「必须凑满 13 个」。

### G2. 引用编号：最终子集连续重编号 `[1..K]`（已采纳落地）

- **现状（2026-12-24 已按推荐方案落地）**：
  - 模型看到的上下文候选仍按 `context_parts` 编 `1..N`（本地在前、网页续后），保证 prompt 内编号稳定；模型答完后由 `chat_support.renumber_cited_subset(answer, citations)` 统一处理展示层编号（`answer_with_rag` 与 `answer_without_retrieval` 共用）：
    1. 先剥离 `SUGGESTIONS_JSON` 哨兵并用全量候选做 `_normalize_citations`（`【1】`→`[1]`、`[1,2]`→`[1][2]`、剔除越界 `[9]`）。
    2. 在正文中按数字 `[n]` 首次出现顺序建立 `旧编号 → 新编号(1..K)` 映射，用**单次 `re.sub` pass** 替换正文数字标记（彻底避免循环 `replace` 在旧 `[2]`→新 `[1]`、旧 `[1]`→新 `[2]` 互换场景下二次替换串号）。
    3. 按正文引用 token 首现顺序生成最终 `citations` 列表（每项 `dict` 复制后写入新 `index`，不污染入参）；`O1`/`R1` 结构化编号不参与数字重编、保持原形式。
    4. 追问建议里的数字编号用同一映射表同步替换；指向正文未引用旧编号的 `[n]` 去掉并收敛多余空白（防止错指到重编后的其他来源）；无建议时由 `_finish_chat` 用最终子集生成模板建议。
    5. 返回给前端的 `answer` 与 `citations[].index` 已经同步替换，前端 `_linkifyCitationRefs` 与来源卡片无需改动即可一一对应；原生 DeepSeek `annotations` 插入的候选编号与本地手写跳号（如本地只写 `[2]`）也在此步统一压成连续 `1..K`。
  - 与配套 4 分节的配合：底部卡片按「笔记 / 网页 / 对象」分节时保留每条重编后的 `cite.index`（组内按首现顺序递增、跨组以角标数字对应正文，不强行改成每节各自 1..k 以免与正文 `[n]` 错位）。
- 测试覆盖：编号互换防串号（`[2][1]` → `[1][2]`）、跳过未引候选连续化（`[3][1]` → `[1][2]`）、越界剔除、`O1` 保留、入参 dict 不变、追问同步映射/去旧号、哨兵内 `[n]` 不误拉来源、本地跳号 + 原生网页标注合并重编。
### G3. 流式过程中追问哨兵 `SUGGESTIONS_JSON` 短暂裸奔（已采纳扣留并落地）

- 现状：模型被要求在最后另起一行输出 `SUGGESTIONS_JSON:[...]`（`rag_assistant.yaml` 第 14 条）。后端 `RagChatChunkBatcher` 原样把所有 token 通过 `rag_chat_chunk` 推给前端 `_streamRawText` 实时渲染，直到 `rag_chat_done` 才由 `_strip_suggestions_sentinel` 剥掉哨兵。
- 用户体感：回答正文刚出完，屏幕末尾会短暂闪现 `SUGGESTIONS_JSON:[{"...` 等机器 JSON 字符（最长可能上百字，尤其模型把 JSON 写长时），几十毫秒到几百毫秒后才被替换消失，看着像程序出错漏出了内部协议。
- **推荐方案（轻量流式尾部扣留，纯代码修复但改交互观感，列此确认）**：
  - 在 `RagChatChunkBatcher` 或专门的回答流过滤器里增加「哨兵前缀识别与尾部扣留」：维护一个短 pending 缓冲，若当前未发出文本尾部是 `"SUGGESTIONS_JSON"` 的任意前缀（如 `\nSUG`、`SUGGESTIONS_JSON:` 或其后半截 JSON），先不立即发出这部分；一旦后续字符不匹配哨兵模式则立即把缓冲原样发出（正常正文几乎不受影响）；确认进入哨兵段后停止向 UI 转发，完整 JSON 仍收进最终字符串供 `_strip_suggestions_sentinel` 解析。
  - 注意与 prompt 中「正文中不得提及或解释该机制」配合：只匹配独立一行/换行后的哨兵起始，避免误伤正文讨论 `SUGGESTIONS` 的代码内容（用 `\nSUGGESTIONS_JSON:` 作为哨兵锚点最稳）。
  - 同时 `_answer_selection_lookup` 第一阶段快速解释的 prompt 目前不要求输出哨兵，只有第二阶段要求，扣留过滤器放在第二阶段链路即可，避免两段衔接处判断混乱。
  - ~~附带建议：正则 `[^\]]*` 截断含 `]` 的追问~~ **已随提案 A 引用边界修复落地**：`chat_support._strip_suggestions_sentinel` 已改为行首锚定哨兵 + `json.JSONDecoder().raw_decode` 解析完整数组，追问含 `[1]` 不再截断丢建议。流式尾部扣留也已落地（`RagChatChunkBatcher(hold_sentinel=True)`，仅第二阶段 RAG 开启，默认 False 不影响旧调用）。

### G4. 标签规则的现状与体验改进（T1 已采纳落地）

- 当前真实代码行为（PRD §12.1 与 README 已按此对齐）：
  - `utils/tag_extractor.py::extract_tags_from_filename`：只对**文件名**做 jieba 分词（不读正文内容）；英文相邻词对/单词或去停用词后的中文词，其词在工作区所有 Markdown 文件名中的出现次数需 **`count > OCCURRENCE_THRESHOLD`（常量 = 3，即至少出现在 4 个文件名里）**；再过滤泛词、大小写去重。不强制截断为 2–5 个。
  - 触发环节：文档转换（`file_converter.py:568`）与网页下载保存（`web_downloader.py:578`）会调用并写 frontmatter `tags`；**直接导入/移动进来的已有 Markdown（`folder_import.py:53`）写 `tags=[]` 不自动打标签**；`run_classify_stage` 只做主题归属不补标签。
  - 查看：`WIKI.md` 有托管全局标签区；右侧检查器「属性」Tab 只读展示 `tags` chip。原先专门的标签编辑输入框、侧栏标签面板已在瘦身中删除（`tag-input-field` 等被列入防回归黑名单——恢复标签编辑 UI 需同步调整黑名单测试）。`extract_tags_from_filename` 内部阈值 `>3` 对新工作区前 1–3 篇笔记几乎必然提取不出标签（冷启动词频永远过不了 4 篇文件名共现门槛）。
- 提案选项：
  - **T1（推荐 · 修正冷启动与编辑闭环）**：
    - 新工作区文件名总数很少（如 <20 篇）时降低或取消跨文件共现阈值（直接过滤停用词/泛词后取文件名核心词 2–5 个），或改为「文件名核心词 + 正文 jieba TF-IDF 补充候选，2–5 个上限」（正文词频更符合 PRD 原始 §12.1 设想，同时避免纯文件名太短无词可切）。
    - 纯 Markdown 导入时也执行一次确定性标签补全（已有非空 `tags` 不覆盖，只补缺失字段），保证所有入库笔记都有统一标签来源。
    - 设置 → 整理 提供「标签提取阈值（严格度）」或保持简单固定合理默认，不新增一堆旋钮；标签如需手动修改，在「属性」Tab 的 `tags` 行提供简单逗号分隔编辑框，走现有 `save_file_content` 更新 frontmatter（注意重算索引与 WIKI 同步）。
  - **T2（极简 · 维持文件名高阈值规则）**：只把「新库前 4 篇几乎无标签」的行为在文档写清楚（已写清），不加编辑 UI。

### G5. OpenCode 上下文 prompt 的个人目录示例（已落地）

`prompts/yaml/cli_agent.yaml` 的 `OPENCODE_WORKSPACE_PROMPT` 中两行硬编码 `AI产品经理之路` 示例，替换为通用结构示例（例如 `Notes/主题A/子主题B/术语手册.md` 或干脆使用运行时真实主题列表动态给一个本 vault 的实际主题示例——更聪明：`_topic_examples` 从 `Notes/` 取 1 个真实存在的相对路径填进 `{path_example}`，agent 拿到更接地气的路径示例）。推荐运行时真实路径示例（无真实文件时用通用占位），同时更新 `test_opencode_agent.py` 与 prompt 契约测试。

### G6. 链接待办在统一 Inbox 的断档（L-A 已拍板并落地）

- 代码事实（已核查 `pending_items.py` 与 git 历史）：
  - `collect_pending_items()` 当前只产出 8 种 `type`：`topic`（主题归属待确认）、`lint`、`merge_candidate`（笔记合并候选）、`entity_quality`（实体质量）、`topic_merge_candidate`（主题合并候选）、`cascade_fail`（综述失败）、`convert_fail`（转换失败）、`ingest`（未完成的入库状态）。
  - `pending_items.py` 的 `_PRIORITY` 字典里仍留有 `"link": 3, "link_batch": 3` 两个优先级键，文件 docstring 旧版也写着聚合 links，但函数里**没有任何语句 append 或 extend `type == "link"` / `"link_batch"` 的元素**（本次已把 docstring 修正为真实现状）。
  - （评审时快照，L-A 落地后已清理）前端 `webui/js/pending.ts` 曾完整保留 `item.type === 'link_batch'`（含「打开链接面板 / 全部确认」按钮）、`item.type === 'link'`（单条确认/拒绝按钮）、摘要 `['link', 'pending.typeLink']` 以及 `confirm-link` / `reject-link` / `confirm-all-links` 点击处理——这一整套链接卡片 UI 在后端数据下永远不会出现；L-A 已将其连同 `home.ts` 的 `summary.links` 死计数、`_PRIORITY` 死键与专用 CSS/locale 一并删除。
  - 链接建议当前的实际去向：后台维护任务 `_run_pending_maintenance` 调用 `pending_automation.auto_resolve_pending`，当 `pending_auto_enabled`（默认 True）开启时由 `_auto_confirm_links()` 在后台自动确认链接建议；此外语义工作台 `links`（双向链接）分类提供链接详情查看与状态操作（`get_semantic_workbench` tab=`links`、`update_semantic_relation_status` 管语义边，链接确认走 `confirm_link` / `reject_link`）。
  - PRD §7 与 README 一直写「Inbox 包含主题与链接待确认」，这与后端 `collect_pending_items` 的实际 8 类产出不符；本次 PRD §7 已改为如实描述。
- **方案选项**：
  - **L-A（推荐 · 维持自动确认，清理死 UI 分支）**：确认产品方向就是「弱打扰：真实引用型链接后台自动确认，不把链接塞进 Inbox 增加待办焦虑」。清理 `pending.ts` 中不可达的 `link`/`link_batch` 渲染分支、下拉 `link` 筛选项（注意 `link` 筛选项移除后只剩其余真实类型）与 `pending_items._PRIORITY` 里两个死键，同时保留「双向链接」工作台入口查看/驳回链接。改动集中在 `pending.ts` 与 `pending_items.py`，纯删死分支、不改变后端行为。
  - **L-B（恢复人工确认链接卡片）**：修改 `collect_pending_items()` 从 `.links.json` 读取 `status == "pending"` 的链接，按来源文档聚合为 `link_batch`（同来源多条合并成一张批量卡，避免刷屏——当初砍 Inbox 就是因为双向链接曾膨胀出上万条待办）并附带单条 `link` 或全部用 `link_batch`；同时把 `pending_auto_enabled` 的链接自动确认策略与 Inbox 展示对齐（例如**只有满足 `_SEMANTIC_SHARE_MIN` 等高质量条件的自动确认，其余进 Inbox 卡片由人一键批量确认/拒绝**，关闭 `pending_auto_enabled` 时全部进卡片）。工作量：后端聚合函数约 40 行 + 阈值策略调整 + `test_pending_items.py` 补测试；前端渲染器已经现成可直接点亮！
- 推荐：如果你希望「链接有迹可循、偶尔能审一眼」选 **L-B（批量聚合卡 + 高阈值自动确认）**；如果更在意 Inbox 干净、只留失败与合并授权选 **L-A**。

**决策栏（提案 G）**
- [x] G1：保留 13 类 + 关系整合消化直接落地（不改 `relation_types.py`；`relation_digest.py` 元数据驱动自动承接类型集合变化，`relation_decisions` 保留人工决策，自动挂载编译/重试/后台维护 + RPC `digest_semantic_relations` 与设置开关/手动按钮，新增 `test_relation_digest.py` 覆盖）
- [x] G2：引用对最终子集连续重编号 `[1..K]`（已采纳推荐并落地）
- [x] G3：流式哨兵尾部扣留 + `raw_decode` 修含 `]` 追问解析——两项均已落地
- [x] G4：标签选 T1（冷启动 <20 篇取消共现门槛上限 5 个 + 导入补空 tags 保原 YAML + 属性 Tab tags 行内编辑）
- [x] G5：OpenCode 示例改真实路径/通用占位：同意（已改为运行时真实笔记路径 + 通用占位）
- [x] G6：选 L-A（已落地：清理 `pending.ts`/`home.ts` 不可达链接卡片与计数分支、`_PRIORITY` 死键、无调用方的 `togglePendingLinksPanel` 及专用 CSS/locale；维持后台自动确认与语义工作台「双向链接」入口；`test_pending_items.py` 防回归）

---

## 提案 H：安装包对外分发、体积与跨平台（P1/P2；用户拍板短期内不对外分发，已落地包瘦身与 identifier）

### 本分支已完成的打包修复与实测结果（可信基线）

当前分支已完成并**在本机实测通过**：

- `scripts/bundle_sidecar_python.sh` 暂存自包含 Python 运行时到 `src-tauri/resources/sidecar-python/`（APFS/普通复制 → 合并 stdlib → 去 `__editable__*` finder 与 `noteai-*.dist-info` → 解引用顶层 lib 链接、不碰 `site-packages` 外部相对软链 → 删断链、裁掉 stdlib `test`/`tkinter` 等运行时不用的大目录与 pip/pytest/ruff/mypy 及非 python 脚本 → 平铺拷入 `main.py`、`sidecar/`、`config/`、`modules/`、`prompts/`、`utils/`；排除本地 `config/config.json`）。暂存目录 329MB。
- `tauri.conf.json` `bundle.resources` 为 Map：`{"resources/sidecar-python": "sidecar-python"}`，实测 `.app/Contents/Resources/` 下精确落为 `sidecar-python/`，无 `_up_` 重复源码目录。
- 开发态 `cargo tauri dev` 仍优先使用仓库 `.venv` 与源码 `python/main.py`（用编译期 `env!("CARGO_MANIFEST_DIR")` 找 `.venv`，支持全局 `CARGO_TARGET_DIR` 在仓库外的机器）；release `.app` 内使用包内 `sidecar-python/bin/python3` 与 `main.py`，`python_ok` 校验 `Python >= 3.12` 且 `import openai` 成功，不再退回缺依赖的系统裸 Python。
- 打包态 `NOTEAI_BUNDLED_RUNTIME=1`：`PROJECT_CONFIG_PATH` 改写到用户目录 `~/Library/Application Support/NoteAI/config.json`（不写 `.app` 内破坏签名/只读挂载）；`package_manager` 禁止卸载内置依赖破坏包（界面与功能开关关闭代替卸载）。
- `tauri.conf.json` 配置 `bundle.macOS.signingIdentity = "-"`、`hardenedRuntime = false`（ad-hoc 临时签名带资源封印，关闭 hardened runtime 避免第三方 `.so` 库验证失败）；默认 `bundle.targets = ["app"]` 使 `cargo tauri build` 稳定产出签名完整 `.app`。
- 新增 `scripts/smoke_sidecar_bundle.py`：在临时 HOME 和包外 cwd 下，验证模块（含 `config/sidecar/modules/utils/prompts/openai`）100% 从包内解析、原生库 `zvec`/`onnxruntime`/`jieba` 可导入、真实拉起 sidecar 子进程应答 `get_ui_config` RPC 并在 stdin EOF 后 `exit 0` 干净退出；已接入暂存脚本末尾与 release CI 双重步骤。
- 新增 `scripts/build_macos_dmg.sh`：用 `ditto` 复制 `.app` + `/Applications` 软链 + `hdiutil create -format UDZO` 直接生成 DMG，不跑 `create-dmg` 的 Finder AppleScript（解决了非交互会话 `AppleEvent -1712` 超时导致 DMG 构建失败的问题），含 `codesign` 与 `hdiutil verify`。
- 主窗口关闭改为先 `prevent_close()` 等 sidecar stdin EOF 优雅退出（800ms 后 SIGKILL 兜底）再 `app.exit(0)`，消除孤儿 Python 进程。
- 实测产物：`.app` 总 339MB，`codesign --verify --deep --strict` 通过，`Sealed Resources files=7435`；包内 sidecar 冒烟通过；DMG 约 122MB，`hdiutil verify` 校验 `VALID`。

### 尚未解决的对外分发问题（需要你的账号/证书与平台决策）

1. **对外公开下载的 Gatekeeper 拦截（最关键）**
   - 当前是 **ad-hoc（`signingIdentity = "-"`）** 签名、无 Apple Developer ID、无 notarization 公证。用户在别的 Mac 上用浏览器下载这个 DMG 时，文件带 `com.apple.quarantine` 隔离属性，macOS Gatekeeper 会拦截或提示「无法验证开发者 / 已损坏」，普通用户双击打不开（需右键打开、或执行 `xattr -dr com.apple.quarantine`，普通用户门槛高且不安全引导）。
   - 要让公网用户双击打开，**必须**有 Apple Developer 付费账号（$99/年）并完成 Developer ID Application 签名 + Apple 公证（notarytool）+ stapler 票据。
   - **注意当前配置的一个坑**：`tauri.conf.json` 里把 `signingIdentity` 写死成了 `"-"`。如果以后你在 CI 配置了正式证书但不覆盖它，正式构建仍会按 `"-"` ad-hoc 签！
   - **推荐做法（配置干净隔离）**：
     - 本地/默认保持 `signingIdentity: "-"`（开发友好，本机直接能跑）。
     - 正式 CI 发布时，通过 Tauri 内置 `TAURI_CONFIG` 环境变量（JSON 深合并到配置，无需改仓库文件）注入正式 `bundle.macOS` 配置：
       `{"bundle":{"macOS":{"signingIdentity":"<Developer ID Application: Name (TEAMID)>","hardenedRuntime":true,"entitlements":"src-tauri/entitlements.plist"}}}`。
       hardenedRuntime 打开后需要 entitlements 允许 Python/ONNX 必要权限（如 `com.apple.security.cs.allow-unsigned-executable-memory`、`com.apple.security.cs.disable-library-validation`、`com.apple.security.cs.allow-jit`——Python 解释器加载动态模块通常需 `disable-library-validation` 与 `allow-unsigned-executable-memory`，需用真实证书签名后在干净环境跑 `smoke_sidecar_bundle.py` 验证第三方 dylib 加载）。
     - `release.yml` 配 GitHub Secrets（`APPLE_CERTIFICATE` p12 base64、`APPLE_CERTIFICATE_PASSWORD`、`KEYCHAIN_PASSWORD`、`APPLE_ID`/`APPLE_PASSWORD`/`APPLE_TEAM_ID` 或 App Store Connect API Key `APPLE_API_KEY`/`APPLE_API_ISSUER`/`APPLE_API_KEY_PATH`——tauri-bundler 原生读取这些环境变量做公证，当前构建日志里的 Warn 已列出它识别的变量名）。
     - 在 release CI 中把签名身份做成「Secret 存在用正式签名公证，不存在退回 ad-hoc 仅产内部测试 artifact 且**跳过 Publish GitHub Release 步骤**」，防止无证书时误发「公网下载即拦截」的安装包。可以在 workflow 里给 `Publish GitHub Release` 加 `if: startsWith(github.ref, 'refs/tags/v') && env.HAS_APPLE_CERT == 'true'`。
   - 如果不想买 Apple 开发者证书，也可以短期在 README 明确写「本包未公证，首次请右键 → 打开」并引导用户核对 SHA-256 校验值（提供 `.sha256` 文件一并上传 Release），但用户体验和转化率较差。

2. **包体积优化（安全纯文件裁剪已落地并实测；进一步压缩手段未做）**
   - **用户范围决策**：短期内不对外分发，但可以做瘦身。本轮只做零依赖/零签名风险的安全文件裁剪与冒烟防 `.pyc` 污染，**不做** `strip -S -x` 原生符号剥离（避免 ONNX/zvec 动态库不稳定）和 uv standalone Python 更换（Homebrew framework 解释器硬编码路径属未来独立里程碑）。
   - **发现并修复的真实问题**：
     - 冒烟脚本此前不带 `-B` 运行，会把 **1,157 个 `.pyc`（11.04 MiB）+ 91 个 `__pycache__` 目录**写进暂存包并被打进 `.app`。现已加 `-B` 与 `PYTHONDONTWRITEBYTECODE=1`，并在 `bundle_sidecar_python.sh` 冒烟之后再清一次 `__pycache__`/`*.pyc`——最终 `.app` 内实测 `pyc=0`。
     - `mypy` 目录虽被删，但 mypyc 编译产生的顶层 `<hash>__mypyc.cpython-312-darwin.so`（40.73 MB 主库 + 两个较小的）与依赖 `ast_serialize`、pytest 孤儿 shim `py.py`（内部 `import _pytest`，包内已删 `_pytest`）残留。**关键教训**：第一版按 `*__mypyc*.so` 文件名匹配被冒烟当场抓住——`charset_normalizer` 与 `chardet` 也是 mypyc 编译，其 `.so` 运行时直接被 `pdfminer`/`requests` import，误删后 `pdfplumber` 无法导入！最终改为**被删开发包 `RECORD` 顶层条目与保留包 `RECORD` 顶层条目求差集**（有保留包引用的文件一律不删），并由单元测试构造双 `RECORD` 场景锁定 + 真实暂存冒烟（含 `pdfplumber`/`pdfminer`/`cmap≥100`/`jieba.lcut` 断言）双重验证。
     - 包内 `tests/` 目录（6.59 MB，保留 `numpy/testing` 等运行模块、跳过所有 `*.dist-info`）、`*.pyi`（1.84 MB，保留 `py.typed`）与 `jieba/lac_small`（12 MB，paddle 神经模型未装、项目从不调用 `enable_paddle`）。
   - **实测体积（macOS arm64 本机真实 `cargo tauri build` + `scripts/build_macos_dmg.sh`）**：
     - 暂存 `sidecar-python`：**340.78 MiB → 267.95 MiB**（357,330,602 → 280,964,311 字节，**省 72.83 MiB / -21.37%**，文件数 7,983 → 6,064）。
     - 同代码受控 `.app`（非 sidecar 部分完全相同、同样 ad-hoc 资源封印）：**353.02 MiB → 279.54 MiB**（370,166,796 → 293,120,909 文件字节，**省 73.48 MiB / -20.81%**；`du -sh` 372M → 294M）。
     - 同参数受控 DMG（同一 `hdiutil create -format UDZO -fs HFS+` 流程）：**137.59 MiB → 106.53 MiB**（144,257,781 → 111,699,168 字节，**省 31.06 MiB / -22.58%**）。
     - 与更早磁盘上旧 DMG（05:21 构建、未含 PDF 依赖，128,618,994 字节 ≈ 122.66 MiB）对比，新 DMG **111,699,168 字节（106.53 MiB）** 仍净小 **15.99 MiB（-13.0%）**——即在新增 `pdfplumber`/`pdfminer`/`pypdfium2` 的情况下包反而更小。
     - 新 DMG **106.53 MiB**，略高于提案参考目标 80–100MB 的上限（大头是 onnxruntime 61MB、zvec 原生库 26MB、jieba 主词典 25MB、numpy/lxml/PIL 及 Homebrew framework 解释器；要再压到 100MB 以下需评估 `strip` 或 standalone Python，本轮按风险边界未做）。
     - 验证：`.app` `codesign --verify --deep --strict` 通过，`Info.plist` `CFBundleIdentifier = app.noteai.desktop`；`smoke_sidecar_bundle.py` 在暂存目录与 `.app` 内运行均 `SMOKE OK`；隔离临时 HOME + `NOTEAI_BUNDLED_RUNTIME=1` 下用包内解释器实测 3 页合成 PDF → Markdown（`##` 标题、GFM 表格、`> 第 1..3 页` 锚点完整，路径断言全部来自包内，零 `.pyc` 生成）；全量 `pytest` **1130 passed**，`ruff`/`mypy`/Rust `fmt`/`clippy`/`cargo test --lib`（14 passed）全绿。
   - 历史分析快照（评审时）：大头在 `.venv` 的第三方库：fastembed/onnxruntime 原生动态库、zvec 原生库、numpy 及 stdlib。
   - 优化选项：
     - 用 **uv standalone Python**（python-build-standalone）作为基础解释器而非 Homebrew framework Python（自带可重定位设计、无 framework 绝对路径包袱，体积更小）。
     - 在 `bundle_sidecar_python.sh` 中裁剪第三方包内的 `tests`/`test` 子目录、`*.pyi`（运行时不需要 type stub，保留 `py.typed` 空标记即可，`*.pyi` 通常占好几 MB）、`examples`/`docs` 目录、`site-packages` 顶层无引用的 `bin` 残留与 `__pycache__`。裁完必须跑 `smoke_sidecar_bundle.py` 做回归（已有脚本自动兜底）。
     - 原生 `.so`/`.dylib` 在签名**之前**做 `strip -S -x`（去符号表）——macOS `codesign` 在 strip 之后执行则签名仍有效，但务必测试 `zvec` 与 `onnxruntime` 动态加载不退化，不稳定则不做。
     - 目标参考：不牺牲功能下 DMG 压到 **80–100MB**、`.app` **220–260MB** 是可期的区间（需实测，不作为拍脑袋承诺）。

3. **bundle identifier 与 Tauri 警告（已落地 `app.noteai.desktop`）**
   - `src-tauri/tauri.conf.json` 的 `identifier` 已从 `"com.noteai.app"` 改为 `"app.noteai.desktop"`；实测 `cargo tauri build` 日志中 `ends with .app ... conflicts with the application bundle extension` 警告**已消失**，产物 `Info.plist` `CFBundleIdentifier` 为 `app.noteai.desktop`。
   - 路径影响核查：`config/constants.py` 的 `SYSTEM_APP_DATA_DIR` 固定为 `~/Library/Application Support/NoteAI`（硬编码 `"NoteAI"`，不读 identifier）；Rust `src-tauri/src` 无任何 `app_data_dir()`/`config_dir()` 调用；Keychain 旧迁移服务名为固定字符串 `"NoteAI"`。因此后端 `config.json`、`api_config.json`、`credentials/`、`workspace_state.json` 位置均不变。补充如实说明：WebKit 的 `localStorage` 按应用 bundle 标识隔离，本机改用新 identifier 后首次打开时，前端纯本地外观缓存（如 localStorage 字号/布局偏好键）会从默认值重新初始化，后端配置不受影响。

4. **跨平台 Windows / Linux 支持**
   - 当前明确仅适配 macOS：
     - `sidecar.rs` 无条件 `.process_group(0)`（tokio 仅 Unix 方法，Windows 直接编译失败）；`kill_process_group` 用 `libc::kill(-pid, SIGKILL)`。
     - `hf_cache_dir()` 硬编码 `HOME/Library/Application Support/NoteAI/hf_hub`（Windows 无此目录规范）。
     - `scripts/bundle_sidecar_python.sh` 只支持 macOS（非 Darwin 直接 exit 1）。
     - `package_manager` 组件安装依赖 `uv`/pip 在线安装，在打包只读运行时已被禁用（合理）。
   - 若未来要支持 Windows/Linux（单独里程碑，不进当前承诺）：
     - 用 `dirs` crate 替代手写 `Library/Application Support`；`#[cfg(unix)]` / `#[cfg(windows)]` 分支处理进程组（Windows 用 `CREATE_NEW_PROCESS_GROUP` 标志或 job object，杀进程树用 `taskkill /PID /T /F`）。
     - Windows sidecar Python 用 python-build-standalone 解压版（Windows 不支持 symlink 权限受限，避免 symlink 改复制）；打包格式 NSIS/MSI，CI 增加 `windows-latest` 构建矩阵。
     - Linux 用 AppImage/deb，处理 glibc 版本兼容与 WebKitGTK 依赖分发说明。

**决策栏（提案 H）**（负责人 2026-12-24 拍板：短期内不对外分发，但可以做瘦身）
- [ ] 近期只做 macOS 公开分发，愿意配置 Apple Developer ID + 公证 Secrets —— **不做**（短期内不对外分发）
- [ ] 暂不买证书，公开 Release 提供 ad-hoc 包 + 右键打开说明 + `.sha256` 校验文件 —— **不做**（短期内不对外分发）
- [x] 包体积安全裁剪与 bundle identifier 修正：已落地并实测（`.app` 受控对比 353.02→279.54 MiB、DMG 137.59→106.53 MiB，identifier=`app.noteai.desktop`；DMG 未压到 100MB 以下因放弃有风险的 `strip`/换解释器，已如实说明）
- [ ] Windows / Linux 立项 —— **暂缓**（短期内不对外分发）

---

## 提案 I：大型结构与工程收敛提案（P2 · I1 阶段 1/I2 K2/I3/I5 已落地，其余暂缓）

以下属于代码结构层面的较大改造，不属于「功能和产品行为」，但它们 blast radius 大、本分支已完成高性价比的小步清理（删死代码 ~700 行、超时单源 JSON、去 Git 依赖、Prompt 入 YAML、修 bug 群），下面几项建议作为独立技术专项按里程碑推进，不要和其他大改动塞进同一批：

### I1. RPC 契约全链路 IDL / Schema 化（阶段 1 已落地，阶段 2 暂缓）

- **现状（本分支已改善一半）**：
  - 方法名集合已由 CI `sync_rpc_whitelist.py` 对账（Python `router.register` ↔ Rust `ALLOWED_PYTHON_METHODS` ↔ `api.ts`）；
  - 超时秒数已由 `config/rpc_timeouts.json` 单一事实源 + Rust `include_str!` 编译读取；
  - 但**参数与返回结构仍未跨语言校验**：`api.ts` 有 129 个手写 `params: function(...) { return {...}; }` 映射函数（驼峰转下划线全靠手写），`globals.d.ts` 手写方法签名（大量 `Promise<any>`），Python handler 内全是裸 `params.get("...")` 默认值兜底，参数传错名字时静默变 `""` 或默认值而**不报 `INVALID_PARAMS`**（`utils/error_codes.py` 已定义 `INVALID_PARAMS` 枚举，但很少被 RPC 入参校验触发）。
- **分阶段方案（推荐增量式，不要一次性重写 129 个映射）**：
  - 阶段 1（**已落地**）：`RpcRouter.register(method, fn, *, slow=False, params_model=None)` 已支持 pydantic `BaseModel` 或 `TypeAdapter`。开启后先 `model_validate` / `validate_python` 校验，失败抛 `NoteAIError(ErrorCode.INVALID_PARAMS, ...)`（`details.errors` 剥离原始 input 只保留 `loc`/`msg`/`type`，保证 JSON 可序列化）且不调用 handler；通过后把**原始 `params`** 传给 handler。多余字段策略采用 `extra="ignore"` 灰度（防误伤前端多传可选字段）；schema 集中在 `python/sidecar/rpc_schemas.py`，已接入 `save_file_content`（`content` 默认 `""` 且兼容 `frontmatter_patch`）、`move_file`（`file_path`/`target_folder` 非空）、`rag_chat`（`question` 非空白）、`book_get`、`book_chapter`、`book_outline_save`（`toc` 必须为 list）、`book_generate_chapter`（`book_id`/`chapter_id` 非空）与 `save_ui_config`（全字段可选，`{}` 通过，已知字段类型错误拒绝且不误伤 `_coerce_bool` 的字符串布尔输入）。单元测试（`test_rpc_router.py`）与真实 `rpc_client` 集成测试（`test_sidecar_contracts.py`）已覆盖「缺必填/类型错 → `INVALID_PARAMS` 且文件/配置无副作用」及 G4 `frontmatter_patch` 正常生效。
  - 阶段 2：写一份声明表（Python dataclass 或 JSON Schema），包含方法名、参数 TS 类型名与 JSON Schema、默认值、是否 `slow`、是否 `write`、是否高危限流。让 `scripts/sync_rpc_whitelist.py` 升级为「从声明生成 Rust 白名单数组 + 校验 `api.ts` 包装」；TS 端新增方法一律使用生成的类型安全包装（`params: FooInput => BarOutput`），逐步替代 `globals.d.ts` 里对应的 `any` 手写声明。
  - 保留 `api.ts` 中特殊多步逻辑（原生对话框选文件后调 RPC、分页预览 `read_preview_raw_slice` 等约十几处直调 `pyCall` 的函数）作为手写薄适配层，不强求全部塞进声明表。
- **验收**：改一处声明即可同步两侧方法名与类型；缺必填参数返回机器可读 `INVALID_PARAMS` 且前端有友好提示；CI `rpc-contract` job 保持 `--no-project` 纯 stdlib 秒级运行（若声明放 JSON/YAML，stdlib 读 JSON 不破坏此约束）。

### I2. 前端双图谱体系收敛或明确分层（K2 已落地）

- **现状**：经典关系图 `G3.ts`（1,190 行）+ `G3-layout.ts`（595 行）+ `graph-layout-params.ts`（约 14KB）与语义星云图 `semantic-graph.ts`（**2,381 行**）+ `semantic-graph-layout.ts`（550 行）并存，图内可切「关系/语义」等模式；两套都基于 `window.d3` 力导向，各自实现了缩放、拖拽、标签防重叠/密度、节点选中、布局参数 localStorage 存取与恢复、图例面板。`semantic-graph.ts` 一个文件头注释就承担渲染、布局编排、控件、缩放交互、点击导航五项职责。
- **选项**：
  - **K1（推荐 · 两视图合一画布，数据适配器分离）**：保留用户可见的「笔记关系 / 语义关系」两个数据视角（或顶部模式切换），底层共用一个 `GraphCanvas` 引擎（负责 SVG/canvas 挂载、zoom/pan、drag simulation tick、节点选中/hover 状态机、导出 SVG/PNG、主题色监听）和一套「通用布局配置 schema」（力参数、标签字号、显示密度合并存储，迁移旧 localStorage 键）。`semantic-graph-layout.ts` 里的纯几何/路径函数已有测试基础，可继续保留纯函数层。
  - **K2（轻量 · 不动视图只拆大文件 —— 已落地）**：两套视图入口保持不变，`semantic-graph.ts` 已由 2,381 行拆为：
    - `webui/js/semantic-graph-renderer.ts`：23 个导出 `interface` 模型、共享可变状态袋 `export const _sg`（34 个可变状态字段，带精确类型）、主题常量与 D3 绘制/SVG 更新/hull/label/tooltip/图例 DOM 渲染（46 个函数）；
    - `webui/js/semantic-graph-interactions.ts`：缩放/平移/拖拽、点选与详情面板、邻居展开/跳转/高亮、最短路径模式、resize 观察（30 个函数）；
    - `webui/js/semantic-graph-toolbar.ts`：scope/关系类型筛选/图例筛选面板、布局控件、导出 SVG/PNG、待确认关系面板（32 个函数）；
    - `webui/js/semantic-graph.ts`：薄协调器（**154 行**，<300 目标）：数据加载/刷新/模式启停/请求参数构建 + `window.SemanticGraphModule`（15 个方法）与 9 个 `window.semanticGraph*` 内联入口挂载。
    - 跨模块交互方式：可变状态统一读写 `_sg` 对象属性（避免 ES 模块导入绑定重绑定限制），跨模块函数用 `export function` 提升声明 + 命名导入，`interface` 用 `import type`；`window.*` 对外接口、DOM id/class/data-*、CSS 类、`window.t` 键与 localStorage 键（`semantic-graph-layout.ts` 未动）全部不变。
    - 验证：`tsc --noEmit`（strict）、`npm run build:webui:min`、`npm run stage:webui` 全过（4 模块打入同一 chunk）；Node `vm` 运行时对等冒烟确认拆分前后 `SemanticGraphModule` 键集合（15）、全局入口集合（9）、`isActive` 与 `setModeActive(false)` DOM 状态完全一致；`test_webui_assets.py` 加模块结构防回归断言，全量 pytest 通过。
    - **范围边界（如实说明）**：K2 括号中「把两套共用的拖拽/缩放辅助抽到公共模块」未强行实施——经典图 `G3.ts` 与语义图的 simulation/selection/状态封装结构不同，跨视图抽公共拖拽会改动经典图行为，超出 K2「不动视图纯拆文件」的安全边界；两视图真正共用画布引擎留待未来 K1 视口引擎合并再评估。K1 双视图合一 UI 未做（待产品确认）。

### I3. Python `answer_with_rag` 巨型函数拆分（已落地纯重构）

- 拆分前现状：`chat_answer.py` 的 `answer_with_rag` 长 **427 行**，包含对象/关系/路径/主题全景注入、编号拼装、联网结果等待、prompt 选择、流式调用与错误处理、annotations 后处理全部内联。
- **已按推荐三块纯重构落地（外部行为零变化）**：
  1. `build_rag_context_blocks(search_results, object_items, relation_items, path_items, topic_overview, *, objects_v2=True)` → 纯函数无副作用，返回 `@dataclass ContextBlocks`（`context`、各段 parts、`citations`、`context_parts`）。新增 `tests/unit/test_rag_context_blocks.py` 表驱动覆盖编号连续性、`seen_paths` 去重、`_SKIP_SOURCE_TYPES`/`_SKELETON_SOURCE_TYPES`/`_BACKGROUND_SOURCE_TYPES` 分类与 `objects_v2` 开关回退。
  2. `augment_web_evidence(...)` → 负责 `web_future` 剩余预算等待、`web_cancel` 取消通知、`[n]` 网页编号追加（起点仍 `_next_numeric_citation_index`）、`retrieval_debug` 字段与降级标记，返回 `(web_section, citations)`。
  3. `run_rag_llm_stream(...)` → 负责 prompt 选择（无证据分支 vs `RAG_CHAT_PROMPT` 正常分支含 `profile_section`）、`RagChatChunkBatcher(..., hold_sentinel=True)` 生命周期、`tools/response_meta` 传递、`APIConfigError`/通用异常 `_record_error` 与 `_fail_rag`、原生 annotations 追加与 `renumber_cited_subset` 后 `_finish_chat`。
  - 语义注入收集另抽出内部辅助 `_collect_object_and_relations` / `_collect_topic_overview`；薄编排 `answer_with_rag` 现 **113 行**（测试断言 `<150` 行防再膨胀）。
  - **mock 兼容护栏**：`retriever.retrieve` 与 `utils.llm_utils.call_llm_raw_stream` 仍在各 helper 函数体内运行时导入；对象/关系/路径/全景/`semantic_freshness` 也保持函数体内局部导入；`fetch_web_sources`/`_start_web_search`/`_note_injection_failure`/`degrade_stats`/`renumber_cited_subset` 保持 `chat_answer` 模块全局引用，全部既有 monkeypatch 点原样生效。
  - 验证：全量 `pytest` 连续跑两轮均 **1126 passed**（171.72s / 171.50s，其中固定约 100s 开销来自 `test_clear_storage_models_and_index` 重置 dense 模型后后续用例重载模型），`ruff check`/`ruff format --check`/`mypy` 全绿。纯重构未改动 `retriever.py` 或任何检索排序代码，检索指标无代码路径变化（未虚构 `rag_eval --baseline` 跑分，如实记录未跑离线检索基线对比）。

### I4. CSS 治理与 `window.*` IIFE 渐进 ESM 化、收紧 `any`

- **CSS 现状（定量）**：
  - `webui/css/` 13 个文件约 1.12 万行，其中 `layout.css` 3,824 行、`components.css` 2,872 行（两文件占 60%）。
  - 扫描 1,654 个 CSS 选择器，去掉 keyframes 与伪类拆分噪声后仍有数十个跨文件重复定义（如 `.graph-panel-header` 在 `layout.css` 与 `components.css` 多次定义、`.note-list-header` 同时在 `inspector.css:28` 和 `layout.css` 定义、`.tiptap-toolbar` 同时在 `editor.css:26` 和 `layout.css:139` 定义）。
  - `layout.css` 第 139 行附近存在把 `.graph-panel-header`、`.note-list-header`、`.tiptap-toolbar` 等多个不相关组件合并进同一逗号选择器的大规则——公共样式横切合并导致后续无法在原处改组件样式，只能在别的文件末尾追加覆盖，形成「补丁摞补丁」。
- **建议 CSS 治理方案（安全分步，不靠肉眼盲删）**：
  1. 先把跨模块公共规则收进 `base.css` 或设计 token 层；`layout.css` 只保留栅格外壳（侧栏、列表栏、正文栏、resizer、面板显隐与宽度），组件内部样式全部归还各自组件 CSS 文件（`editor.css`、`assistant.css`、`books.css`、`semantic-workbench.css` 等）。
  2. 对重复选择器按「组件归属文件 > layout.css 覆盖」原则保留单一权威定义；合并前用 `getComputedStyle` 对比脚本（在本机 Tauri/WebView 里自动打开首页、笔记、设置、语义工作台、书库、图谱、Inbox 等主要视图，抓取关键元素的计算样式快照）做前后回归对比，保证视觉零变化，而不是裸删 CSS 赌不花屏。
  3. 新增约定写进 `AGENTS.md`：组件样式只写进该组件命名的 CSS 文件；公共复用用 CSS 变量/`--*` token 而不是跨模块逗号选择器大杂烩。此整理预计可净减 1,500–2,500 行 CSS（估算区间，以实际合并 diff 为准）。
- **前端模块与类型**：
  - 当前模块用 IIFE 挂 `window.*`、`main.mjs` 用动态 import 顺序加载（打包后 esbuild 已切成 ESM chunks，入口 `main.js` 仅 26KB 未压缩，分包策略合理、首屏加载设计是对的——不要推翻 esbuild 换重型框架）。
  - `tsc strict: true` 已通过，但 `globals.d.ts` 1,472 行里手写了 318 处 `any`，其余 TS 文件有 726 处显式 `any` 标记（大量事件 payload、`getElementById` 强转、`window` 全局扩展）。建议结合 I1 的 RPC 返回类型生成，优先消掉 `api.ts` 与核心模块（`assistant.ts`、`state.ts`、`chat-history.ts`）的 `Promise<any>`，让 TS 真正检查字段拼写（如 `cite.source_kind` 这类字段若靠类型约束，P0-4 那种跳错 kind 的 bug 在编译期就能拦住一半）。

### I5. 测试覆盖薄弱面补测（已落地高价值薄弱面补测）

- 全库覆盖率基线已纳入 CI（`fail_under = 68`）。本分支 I5 落地时以 CI 同款 `pytest --cov --cov-report=term` 实测：**全量 1123 passed、总覆盖率 74.07%**（本轮补测前基线为 72.41%，CI 门禁 68% 稳定通过）。
- **本轮补测与缺陷修复实测结果（前后对比均为同机全量 `--cov`）**：
  - 补测中先发现并修复了 AI 改写链路 3 处真实缺陷（独立 commit `29a1069`）：双 frontmatter 拼接污染与空 frontmatter 写出 `---\n{}\n---`、prompt 要求输出 frontmatter 但 stream 只送 body 的不一致、前端 `readFileRaw` base64 未解码导致 diff 左栏乱码与应用后编辑器假未保存状态。
  - `_llm_rewrite_apply` 函数体行覆盖达 **100%**（越界路径、不存在文件、空参数、原子写异常保留原文件、模型 frontmatter 剥离、空/坏 YAML 不注入 `{}` 等均已覆盖）；`handlers/intel_handler.py` 整体由审计时约 10% 升至 **49.12%**（剩余未覆盖主要为 `_search_files` 过滤分支与 stream 异常分支）。
  - `utils/package_manager.py`：**22.06% → 86.03%**（新增 `tests/unit/test_package_manager.py`，`subprocess.run` 全部 mock，覆盖打包态拒绝卸载、uv/pip 两种命令组装、超时/`FileNotFoundError`/非零返回码、`requirements-lock.json` 增删与失败保留、`ensure_feature` 双检锁与缓存目录参数）。
  - `handlers/transfer_handler.py`：**16.93% → 94.18%**（新增 `tests/unit/test_transfer_handler.py`，覆盖导入复制冲突 `_1` 后缀与跳过原因、任务占用分支、转换/自动转换/重试的事件与结果记录、网页下载事件与异常、监控目录增删扫描）。
  - `config/workspace_state.py`：**22.32% → 85.71%**（新增 `tests/unit/test_workspace_state.py`，覆盖原子写备份轮换、损坏主文件回退 `.json.bak`、工作区目录删除后返回空、清除幂等与临时文件清理/权限异常映射）。
  - `python/sidecar/cli_agent/env.py`：**25.77% → 70.55%**（新增 `tests/unit/test_cli_agent_env.py`，覆盖登录 shell env 解析/过滤/缓存/超时回退、`merge_path` 去重、`lookup_api_key` 优先级与 `build_agent_env` 环境合并及 `validate_prompt` 注入防护）。
  - `files_handler.py` 越界/冲突安全补了集成用例（`test_sidecar_contracts.py` 新增同名冲突不覆盖、目标目录不存在、目录移入自身子目录拒绝）。
  - 以下提案列出的其余低覆盖模块（`utils/topic/classifier.py` 打分细节等）未在本轮强补到 100%，仍属后续可选增强；`topics_handler.py` 等本轮未新增专项测试。
- 评审时的原始低覆盖清单（历史快照，数据以以上实测为准）：
- 覆盖率报告暴露出的低覆盖集中区（不是要求立刻全补到 100%，而是优先补**容易出数据损坏/静默失败**的路径）：
  - `handlers/intel_handler.py`（10%）：`llm_rewrite_apply` 写回文件的路径权限、备份/原子替换与并发保存保护值得优先补测（用户原文被改写覆盖是高风险区！）。
  - `handlers/transfer_handler.py`（17%）、`files_handler.py`（45%）、`topics_handler.py`（39%）：导入文件、`Raw/` 归档、移动冲突、删除进废纸篓等文件副作用接口。
  - `utils/package_manager.py`（22%）：注意此模块会真实 `uv pip install/uninstall` 改 `.venv`——**测试必须 mock `subprocess.run`** 只验证命令组装、锁与失败分支，严禁在单测里真跑卸载！建议补针对 `uninstall_feature` 的 mock 测试确认在非打包环境参数正确、打包环境拒绝执行。
  - `utils/topic/classifier.py`（13%）、`cli_agent/env.py`（13%）、`config/workspace_state.py`（22%）：分类候选打分、CLI 环境变量合并（`build_agent_env` 的登录 shell PATH 探测 mock）与工作区状态切换持久化。
- 推荐复用 `tests/integration/conftest.py` 新增的 `rpc_client` fixture（真实 `SidecarServer` 起路由、线程池分发、发真实 JSON-RPC 请求）写端到端文件系统级集成测试，比纯 `SimpleNamespace` mock handler 更能抓住参数名/路由注册层 bug。

**决策栏（提案 I）**
- [x] I1 RPC 参数 pydantic 校验：已落地阶段 1（8 个高故障面方法 + `rpc_schemas.py` + `INVALID_PARAMS` 单测/集成测试）；阶段 2 全量声明表与 TS 代码生成暂缓
- [x] I2 双图谱：已做 K2 拆 `semantic-graph.ts` 为 renderer/interactions/toolbar/薄协调器四文件（154 行协调器，纯重构零行为变化）；跨经典图公共拖拽抽离与 K1 合一画布未做（见 K2 范围边界）
- [x] I3 `answer_with_rag` 纯重构拆三块：已落地（`build_rag_context_blocks`/`augment_web_evidence`/`run_rag_llm_stream` + 薄编排 113 行，保留全部 monkeypatch 点；两轮全量 1126 passed）
- [ ] I4 CSS 归位去重（带计算样式回归）/ 收紧 `api.ts` 与核心模块 `any`：选做 ______
- [x] I5 优先补测模块：已补 `llm_rewrite_apply`（行覆盖 100%，并修复改写链路真实缺陷）、`package_manager`（86.03%）、`transfer_handler`（94.18%）、`workspace_state`（85.71%）、`cli_agent/env.py`（70.55%）与 `move_file` 安全集成用例；I5 当时实测 74.07%（1123 passed），含后续 I3/K2/H 测试后终验全库 `--cov` 实测 **74.15%（1130 passed，CI `fail_under=68` 通过）**

---

## 附：本次未改产品行为而只记录在案的已知限制清单

供你在研究上述提案时对照「现在到底是什么样」：

1. **检索旋钮数量与实验开关**：`AppConfig` 有 16 个 RAG/语义相关字段，其中 `rag_semantic_expand`（默认 False）、`rag_relation_paths`（默认 False）属实验性增强，`rag_semantic_objects_v2`（默认 True）是已完成迁移的版本名残留开关；`demo_seed.py --demo-config` 会为演示打开这些增强。建议产品稳定后把 `rag_semantic_objects_v2` 固定为 True 并删除旧分支代码（代码清理项，影响 `object_context` 降级回退路径，需配测试一起删）。
2. **OpenCode prompt 示例硬编码个人主题路径**：已由 G5 修复（`OPENCODE_WORKSPACE_PROMPT` 使用 `{path_example}` 运行时真实笔记路径 + 通用占位），仅保留历史记录。
3. **组件管理设计局限**：`package_manager` 支持把 `rag` 依赖组安装到 `SYSTEM_APP_DATA_DIR/venv` 的独立 venv，但当前 sidecar 进程主解释器并不会自动把该 venv 的 `site-packages` 加进 `sys.path`——如果主环境没装 `zvec/fastembed` 而用户通过 UI 安装到了 `_APP_VENV_DIR`，`ensure_feature` 下次检测 `is_feature_available()` 仍查当前进程 `sys.path`（除非 `_app_python()` 路径恰好等于主解释器，但 `_target_python()` 优先选 `_app_python()` 去装包），存在「装到了另一个环境、当前进程仍然找不到」的逻辑裂缝。开发态默认 `uv sync --extra rag` 已把 `rag` 装进主 `.venv`（所以一般感知不到）；在打包态已禁止卸载内置依赖。若要正式支持「运行时按需安装可选依赖」，需要让 sidecar 重启并切换解释器到 app venv，或明确改成「用当前 sidecar 解释器安装 + 安装后重启 sidecar」。建议**在 PRD 把组件安装限定为开发态/非打包态高级功能，打包版依赖随包内置**（最简单可靠）。
4. **macOS 凭据明文策略**：沿用 PRD 与 AGENTS 已记录的用户决策（0600 文件存于应用目录、不用钥匙串；`keyring_store` 里保留了旧版 macOS Keychain 的一次性只读迁移，迁移成功会删除钥匙串旧条目）。该逻辑保留未动。
5. **`.env` / `NoteAI.egg-info` / 本地历史暂存目录**：`src-tauri/resources/release/`（8 月旧暂存残留，含已删的 `multi_source.py`/`pdf_utils.py` 等）和 `src-tauri/Notes/`、`src-tauri/My Paper/`（个人笔记误放源码目录）都在 `.gitignore` 中且不入库，本分支**没有删除你的本地未跟踪文件**。建议你确认不需要后自行删掉 `src-tauri/resources/release/`（已被新 `sidecar-python/` 流程取代），避免本地 `grep` 或工具扫描再次误命中旧代码。
6. **文档归档中旧内容**：`docs/archive/` 内的历史 PRD 与脚本故意保持历史原样（ruff/mypy 已排除该目录），根目录移过去的 `重构建议-2026-11-10.md` 已加「内容过时、仅供追溯」头部提示。阅读历史文档时请只当史料。
7. **语义物化失败的 Inbox 入口**：`materialize_documents` 写入实体/概念聚合页与主题语义页是 best-effort 原子替换，失败保留旧文件（各 writer 用临时文件 + replace），但当前**不会**向统一 Inbox 写入「语义物化失败、可点击重试」条目（`collect_pending_items` 8 类来源里没有这一项）。旧 PRD §10.6/§10.9.1 曾写「在统一 Inbox 记录可重试错误」，本次已改为如实描述；若希望补齐闭环，可新增一个 `semantic_materialize_fail` 类型失败队列 JSON（类似 `cascade_failures.json` 模式）接入 `pending_items.py` 并提供重试 RPC。
8. **`import_files` 先复制后抢占任务锁的顺序**：`transfer_handler._import_files` 先把文件复制进 `Raw/`（重名加 `_1`），再调 `_start_task("file_import", ...)` 判重；若已有导入任务在跑导致 `_start_task` 返回 False，接口返回 `success: False`「导入任务正在进行中」，但已复制的文件已留在 `Raw/`（后续 `auto_convert` 可能扫到）。I5 已用测试如实锁定该现状（`test_import_files_no_copied_and_busy_task_side_effect`），未改产品行为；若要改为「先占位任务再复制文件」或改提示文案，需产品确认后单独调整。

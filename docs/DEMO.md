# NoteAI 演示指南（约 5 分钟准备）

目标：打开应用就有图谱、有语义库、有可引用的问答，演示过程几乎不需要手工操作。

## 1. 准备演示工作区

先**退出 NoteAI 桌面应用**，在仓库根目录执行：

```bash
uv run python scripts/demo_seed.py --workspace ~/NoteAI-Demo --reset --demo-config --activate
```

`--pack <name>` 可选择演示数据集（默认 `tech`；pack 定义在 `scripts/demo_packs/`，可用
`uv run python scripts/demo_seed.py --check-pack --pack <name>` 校验数据完整性）。

它会自动完成：

1. 生成 18 篇主题化演示笔记（大模型技术 / 知识工程 / 智能体架构，共 6 个二级主题）及 6 篇主题综述
2. 写入 `schema.md`、`.noteai/workspace_rules.json`、`wiki/WIKI.md`
3. 调 LLM 做全库语义编译，物化 `wiki/semantic/` 下的实体/概念聚合页与主题语义页
4. 构建 RAG 向量 + 全文索引
5. 预热 Embedding / Reranker 模型，跑一次检索冒烟测试
6. 标记入库状态完成，应用启动后不会重复跑流水线

参数说明：

- `--reset`：只重建带 `.noteai/demo_workspace.json` 标记的演示工作区；普通目录不会被覆盖
- `--demo-config`：把 `scripts/demo_seed.py` 顶部 `DEMO_CONFIG` 字典里的 12 个键写入配置（打开 AI 总开关、问答、语义编译、向量 RAG、HyDE、精排、图谱扩展、关系路径、主题全景、自动入库、收件箱自动处理，并设 `rag_lightrag_mode` 为 `off`；只覆盖这 12 个键，其余配置项不动）
- `--activate`：把该工作区设为当前工作区，并写入 `onboarding_done`，启动后直接进入，不弹引导
- 需要先在应用「设置 → 模型」里配置可用 API Key（或设置环境变量 `NOTEAI_API_KEY`）；`--skip-semantic` / `--skip-index` 仅用于离线调试

## 2. 演示前自检

```bash
uv run python scripts/demo_verify.py --workspace ~/NoteAI-Demo
```

全部 `PASS`（允许少量 `WARN`）再开始演示。检查项包括：

- 工作区目录、整理规则、AI / RAG / 语义编译开关
- RAG 索引与 Notes 一致
- 语义库文档覆盖率 100%、实体/概念/关系数量达标
- 图谱节点/边数量与是否存在 ≥2 跳路径
- `wiki/semantic/` 物化页已生成
- Embedding / Reranker 模型可加载
- 端到端检索能命中期望笔记

可加 `--all-questions` 遍历全部推荐问题，或 `--skip-models` 做快速静态检查。

## 3. 演示流程（约 3 分钟）

启动应用：

```bash
# 方式一：开发态（推荐演示调试，改动代码方便）
uv run python run.py
# 或：cargo tauri dev

# 方式二：运行本机打包出的 release .app（sidecar 已随包内置，演示「真实安装包体验」）
cargo tauri build
bash scripts/build_macos_dmg.sh   # 可选：同时产出经 hdiutil verify 的 DMG 到 bundle/dmg/ 下
open "$(cargo metadata --format-version 1 --no-deps --manifest-path src-tauri/Cargo.toml | python3 -c 'import json,sys; print(json.load(sys.stdin)["target_directory"])')/release/bundle/macos/NoteAI.app"
```

> 说明：当前打包是 ad-hoc 签名（资源封印完整、内置 sidecar 已通过隔离冒烟），本机直接 `open` 编译出的 `.app` 不带来自浏览器的隔离属性；若把 DMG 拷到别的 Mac 公网分发，未做 Developer ID 公证会被 Gatekeeper 拦截（见 `documents/PRD.md` 打包与分发边界修订说明）。打包后 `.app` 内的会话历史与配置读写的是用户目录，与开发态共享同一应用数据目录，演示前注意确认当前工作区确实指向 `~/NoteAI-Demo`。

1. **首页**：知识动态 / 一键周报（语义编译刚完成，最近变化有数据）。
2. **语义工作台**：左侧栏「实体与概念」→ 切「实体 / 概念」→ 打开 `RAG`、`Transformer` 或 `知识图谱`，展示描述、来源位置、关联对象，点击来源跳回笔记。也可点「实体质量」看巡检结果（空态属于正常）。
3. **图形 → 语义图谱**：
   - 顶部视图切到「图形」，图内切到「语义」模式
   - 展示节点聚类与关系类型图例
   - 点「路径」按钮，依次点 `数据采集` 和 `重排序`（或 `Transformer` 和 `BERT`）高亮路径
   - 切一次布局（force / hierarchy / cluster / category）或调密度
   - 右上角更多 → 导出 PNG
4. **对话**：
   - 问：`RAG 的检索流水线是怎样的？`
     - 展示流式回答、`[n]` 引用点击跳到笔记对应行/小节
     - 展示检索调试徽章（HyDE / 混合检索 / 图谱扩展 / 关系证据 / 降级状态）
   - 问：`RAG 和知识图谱如何配合？`（对比/关系型，展示关系证据 R 段）
   - 问：`Agent 的记忆系统还缺什么？下一步读哪几篇？`（缺口型，展示讲解骨架 + 主题全景）
   - 也可点击回答下方的追问建议继续

推荐问题清单（`demo_seed.py` 也会打印）：

1. `RAG 的检索流水线是怎样的？`
2. `RAG 和知识图谱如何配合？`
3. `Transformer、BERT 与 GPT 的演进关系是什么？`
4. `短期记忆和长期记忆有什么区别？`
5. `Agent 的记忆系统还缺什么？下一步读哪几篇？`

## 4. 现场兜底

- **提前备份**：演示前复制整个 `~/NoteAI-Demo` 到 `~/NoteAI-Demo.bak`；如果现场改乱了，删掉工作区后用备份替换，或重新跑一次 `--reset`。
- **网络/API 不稳定**：问答最终答案需要 LLM，提前在应用「设置 → 模型」或环境变量确认 Key 可用；图谱、语义工作台、首页知识动态不依赖线上 LLM（已预编译）。
- **联网补充干扰或拖慢演示**：当前 `rag_web_search_enabled`（「**联网 AI 搜索**」）默认关闭，常规问答默认只围绕本地笔记与语义骨架，不会发出公网搜索请求。如需演示联网补充效果，到 **设置 → 知识问答** 打开「联网 AI 搜索」开关（`#settings-rag-web-search-enabled`）后单独演示一题，演示完建议关回（非 DeepSeek 原生路径开启时客户端抓取总预算默认 3.5s、超时自动取消并降级本地证据，见 `rag_web_search_timeout_seconds`）。
- **恢复原工作区**：在应用里切换回原来的工作区即可；`--activate` 会把旧的 `workspace_state.json` 备份为 `.bak`。
- **重新跑 seed 不重置**：去掉 `--reset` 会覆盖生成的笔记与标记文件；语义抽取对未修改块是幂等跳过，索引自动增量更新。

## 5. 当前 demo 边界

- 未开启 LightRAG（需额外建库与依赖），`rag_lightrag_mode` 保持 `off`
- 人工关系类型（`COMPARES_WITH` / `CONTRADICTS` / `SUPPORTS` / `SAME_AS`）目前没有自动写入入口，图谱关系边来自 LLM 抽取的 8 类 + 结构边
- 语义图谱、关系路径、对象上下文属于实验性增强，已通过 `--demo-config` 打开

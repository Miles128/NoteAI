# 文档索引

## 生效文档（当前代码与产品依据）

- [当前产品需求文档（唯一生效 PRD）](../documents/PRD.md)
- [仓库协作与架构约定（AGENTS.md）](../AGENTS.md)
- [界面设计系统（DESIGN.md，与 webui/css/variables.css 对齐）](./DESIGN.md)
- [演示环境准备与自检指南（DEMO.md）](./DEMO.md)
- [数据库结构参考模板（schema.template.md）](./schema.template.md)

## 研究与历史资料（不作为当前开发依据）

- [书籍模块历史方案（已并入主 PRD §13）](./archive/PRD-v5-books-reader.md)
- [历史方案与一次性脚本归档目录](./archive/)：归档内容只作历史追溯，其中旧脚本（如 `scripts/i18n_build.py`）不可直接对当前代码运行。

规则：除 `docs/archive/` 外不得新增名为 `PRD.md` 的第二份 PRD 文件（CI `scripts/check_prd_single_source.py` 强制）。架构与运行边界若冲突，以代码实际与 `AGENTS.md` 安全/产品边界为准，并在同一变更中同步修正 `documents/PRD.md`。

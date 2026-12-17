"""把工作区笔记写入 LightRAG 图谱索引（显式建库，对话链路只读）。

用法：
    uv sync --extra lightrag                       # 先安装可选依赖
    uv run python scripts/lightrag_ingest.py --workspace /path/to/workspace
    uv run python scripts/lightrag_ingest.py --include-wiki --limit 50

建库会用 LLM 抽取实体与关系，耗时与笔记量成正比；已处理过的相同内容会被
LightRAG 按文档哈希跳过。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))


def _collect_documents(workspace: Path, include_wiki: bool, limit: int) -> list[tuple[str, str]]:
    folders = ["Notes"]
    if include_wiki:
        folders.append("wiki")

    docs: list[tuple[str, str]] = []
    for folder in folders:
        base = workspace / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            if path.name.lower() == "readme.md":
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if not text.strip():
                continue
            docs.append((path.relative_to(workspace).as_posix(), text))
            if limit and len(docs) >= limit:
                return docs
    return docs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LightRAG 图谱索引建库")
    parser.add_argument("--workspace", default="", help="工作区路径；缺省使用当前配置")
    parser.add_argument("--include-wiki", action="store_true", help="同时收录 wiki/ 综述（默认只收 Notes/）")
    parser.add_argument("--limit", type=int, default=0, help="最多处理多少篇（0=不限）")
    args = parser.parse_args(argv)

    from config import config

    if args.workspace:
        config.workspace_path = str(Path(args.workspace).expanduser().resolve())
    workspace = Path(config.workspace_path or "")
    if not config.workspace_path or not workspace.is_dir():
        print("工作区不存在：请通过 --workspace 指定", file=sys.stderr)
        return 1

    from sidecar.rag.lightrag_engine import ingest, is_available, storage_dir

    if not is_available():
        print("未安装 lightrag-hku：先运行 uv sync --extra lightrag", file=sys.stderr)
        return 1

    documents = _collect_documents(workspace, args.include_wiki, max(0, args.limit))
    if not documents:
        print("没有可入库的 Markdown 文件", file=sys.stderr)
        return 1

    print(f"待入库 {len(documents)} 篇 → {storage_dir(config.workspace_path)}")
    done = ingest(config.workspace_path, documents)
    print(f"已提交 {done} 篇（实体抽取在后台完成，失败会记入 .noteai/lightrag 日志）")
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())

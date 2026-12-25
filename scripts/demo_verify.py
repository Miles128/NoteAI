"""演示前自检：配置、RAG 索引、语义库、图谱路径与端到端检索。

用法：
    uv run python scripts/demo_verify.py --workspace ~/NoteAI-Demo
    uv run python scripts/demo_verify.py --workspace ~/NoteAI-Demo --skip-models
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))

from config import config  # noqa: E402
from config.workspace_state import workspace_manager  # noqa: E402


def _load_marker(workspace: Path) -> dict[str, Any]:
    marker_path = workspace / ".noteai" / "demo_workspace.json"
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _load_demo_questions(workspace: Path) -> list[dict[str, Any]]:
    """优先读 demo 标记里的推荐问题（跟随 pack），缺失时回退到默认 pack。"""
    questions = _load_marker(workspace).get("questions")
    if isinstance(questions, list):
        usable = [item for item in questions if isinstance(item, dict) and str(item.get("question") or "").strip()]
        if usable:
            return usable
    from scripts.demo_seed import DEMO_QUESTIONS

    return list(DEMO_QUESTIONS)


@dataclass
class VerifyReport:
    checks: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, level: str, name: str, detail: str = "") -> None:
        self.checks.append((level, name, detail))

    def ok(self, name: str, detail: str = "") -> None:
        self.add("PASS", name, detail)

    def warn(self, name: str, detail: str = "") -> None:
        self.add("WARN", name, detail)

    def fail(self, name: str, detail: str = "") -> None:
        self.add("FAIL", name, detail)

    @property
    def failed(self) -> bool:
        return any(level == "FAIL" for level, _name, _detail in self.checks)

    def counts(self) -> dict[str, int]:
        counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
        for level, _name, _detail in self.checks:
            counts[level] = counts.get(level, 0) + 1
        return counts


def _check_workspace(workspace: Path, report: VerifyReport) -> bool:
    if not workspace.is_dir():
        report.fail("工作区", f"目录不存在：{workspace}")
        return False
    for folder in ("Notes", "wiki"):
        if not (workspace / folder).is_dir():
            report.fail("工作区目录", f"缺少 {folder}/")
            return False
    report.ok("工作区目录", str(workspace))
    pack_name = str(_load_marker(workspace).get("pack") or "")
    if pack_name:
        report.ok("演示 pack", pack_name)

    from sidecar.schema_manager import needs_schema_setup
    from sidecar.workspace_rules import needs_workspace_rules_setup

    if needs_workspace_rules_setup(str(workspace)) or needs_schema_setup(str(workspace)):
        report.fail("整理规则", "schema.md / workspace_rules.json 未配置，启动后会弹出规则向导")
    else:
        report.ok("整理规则", "schema.md 与 workspace_rules.json 已就绪")
    return True


def _check_config(report: VerifyReport) -> None:
    required = {
        "ai_enabled": "AI 总开关",
        "rag_enabled": "向量 RAG",
        "semantic_compile_enabled": "语义编译",
    }
    missing = [f"{key}（{label}）" for key, label in required.items() if not bool(getattr(config, key, False))]
    if missing:
        report.fail("配置-必需开关", "关闭： " + "、".join(missing))
    else:
        report.ok("配置-必需开关", "AI / RAG / 语义编译均已开启")

    enhanced = {
        "rag_semantic_expand": "图谱扩展召回",
        "rag_relation_paths": "关系路径",
        "rag_topic_overview": "主题全景",
    }
    disabled = [f"{key}（{label}）" for key, label in enhanced.items() if not bool(getattr(config, key, False))]
    if disabled:
        report.warn(
            "配置-图谱增强",
            "未开启：" + "、".join(disabled) + "；可运行 demo_seed.py --demo-config",
        )
    else:
        report.ok("配置-图谱增强", "图谱扩展 / 关系路径 / 主题全景均已开启")
    if str(getattr(config, "rag_lightrag_mode", "off")) != "off":
        report.warn("配置-LightRAG", f"当前模式 {config.rag_lightrag_mode}；demo 未建 LightRAG 库时建议 off")
    else:
        report.ok("配置-LightRAG", "off（不依赖额外建库）")


def _check_rag_index(workspace: Path, report: VerifyReport) -> None:
    from sidecar.rag.index import count_indexed_chunks, index_exists, schema_version_ok
    from sidecar.rag.retriever import is_index_up_to_date

    ws = str(workspace)
    if not index_exists(ws):
        report.fail("RAG 索引", "索引不存在")
        return
    if not schema_version_ok(ws):
        report.fail("RAG 索引", "索引 schema 版本过旧，需要重建")
        return
    chunks = count_indexed_chunks(ws, open_collection=False)
    if chunks <= 0:
        report.fail("RAG 索引", f"chunk 数异常：{chunks}")
        return
    if not is_index_up_to_date(ws):
        report.fail("RAG 索引", "索引与当前 Notes 不一致（文件有增删改），需要重建")
        return
    report.ok("RAG 索引", f"{chunks} chunks，manifest 与 Notes 一致")


def _max_path_depth(edges: list[dict[str, Any]]) -> int:
    """按无向图计算任一节点的最大 BFS 跳数（用于判断有没有 2 跳路径）。"""
    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if not source or not target or source == target:
            continue
        adjacency.setdefault(source, set()).add(target)
        adjacency.setdefault(target, set()).add(source)
    max_depth = 0
    for start in adjacency:
        seen = {start}
        frontier = [start]
        depth = 0
        while frontier:
            next_frontier: list[str] = []
            for node in frontier:
                for neighbor in adjacency.get(node, ()):
                    if neighbor not in seen:
                        seen.add(neighbor)
                        next_frontier.append(neighbor)
            if next_frontier:
                depth += 1
                max_depth = max(max_depth, depth)
            frontier = next_frontier
        if max_depth >= 2:
            return max_depth
    return max_depth


def _check_semantic(
    workspace: Path,
    report: VerifyReport,
    *,
    min_objects: int = 10,
    min_relations: int = 8,
) -> None:
    from sidecar.semantic.extractor import PROMPT_VERSION
    from sidecar.semantic.graph_data import get_semantic_graph_data
    from sidecar.semantic.store import SemanticStore

    from utils.note_scanner import iter_note_files

    store = SemanticStore(workspace)
    if not store.path.exists():
        report.fail("语义库", f"semantic.db 不存在：{store.path}")
        return

    note_count = len(iter_note_files(workspace))
    with store.connect() as conn:
        statuses = {
            row["status"]: int(row["count"])
            for row in conn.execute("SELECT status, COUNT(*) AS count FROM documents GROUP BY status")
        }
        document_count = sum(statuses.values())
        entity_count = int(conn.execute("SELECT COUNT(*) FROM entities WHERE status = 'active'").fetchone()[0])
        concept_count = int(conn.execute("SELECT COUNT(*) FROM concepts WHERE status = 'active'").fetchone()[0])
        relation_rows = conn.execute(
            """SELECT relation_type, edge_status, COUNT(*) AS count
               FROM relations
               WHERE relation_type != 'MENTIONED_IN'
               GROUP BY relation_type, edge_status"""
        ).fetchall()
    relation_total = sum(int(row["count"]) for row in relation_rows)
    pending_relations = sum(int(row["count"]) for row in relation_rows if row["edge_status"] == "pending")
    relation_types = sorted({row["relation_type"] for row in relation_rows if row["edge_status"] != "rejected"})

    if document_count != note_count:
        report.fail("语义库-覆盖", f"documents={document_count}，Notes 文件数={note_count}")
    else:
        report.ok("语义库-覆盖", f"{document_count}/{note_count} 篇")

    complete = statuses.get("semantic", 0)
    pending_docs = statuses.get("pending_extraction", 0) + statuses.get("parsed", 0)
    if complete < document_count or pending_docs > 0:
        report.fail(
            "语义库-抽取",
            f"语义编译未完成：complete={complete}，partial={statuses.get('partial', 0)}，"
            f"pending={pending_docs}，status={statuses}",
        )
    else:
        report.ok("语义库-抽取", f"{complete} 篇已完成 LLM 抽取")

    manifest_path = store.root / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        prompt_version = manifest.get("prompt_version")
    except (OSError, json.JSONDecodeError):
        prompt_version = None
    if prompt_version != PROMPT_VERSION:
        report.warn("语义库-提示词版本", f"manifest={prompt_version}，当前={PROMPT_VERSION}，建议重跑语义编译")
    else:
        report.ok("语义库-提示词版本", f"v{prompt_version}")

    if entity_count + concept_count < int(min_objects):
        report.fail("语义库-对象", f"实体 {entity_count} / 概念 {concept_count}，对象过少（下限 {min_objects}）")
    else:
        report.ok("语义库-对象", f"实体 {entity_count}，概念 {concept_count}")
    if relation_total < int(min_relations):
        report.fail("语义库-关系", f"类型化关系仅 {relation_total} 条，图谱会过于稀疏（下限 {min_relations}）")
    else:
        report.ok(
            "语义库-关系",
            f"{relation_total} 条，类型 {len(relation_types)} 种：{', '.join(relation_types[:8])}",
        )
    if pending_relations == 0:
        report.warn("语义库-待确认边", "没有 pending 关系（不影响演示，图谱待确认边徽章会为空）")
    else:
        report.ok("语义库-待确认边", f"{pending_relations} 条 pending 关系")

    entity_page = workspace / "wiki" / "semantic" / "实体.md"
    concept_page = workspace / "wiki" / "semantic" / "概念.md"
    topic_pages = (
        list((workspace / "wiki" / "semantic").glob("*_语义.md")) if (workspace / "wiki" / "semantic").is_dir() else []
    )
    if not entity_page.exists() or not concept_page.exists():
        report.fail("语义物化", "缺少 wiki/semantic/实体.md 或 概念.md")
    else:
        report.ok("语义物化", f"实体/概念聚合页已生成，主题语义页 {len(topic_pages)} 篇")

    try:
        graph = get_semantic_graph_data(str(workspace), scope="all", limit=80)
    except Exception as exc:
        report.fail("语义图谱数据", f"读取失败：{exc}")
        return
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    if len(nodes) < 8 or len(edges) < 5:
        report.fail("语义图谱数据", f"nodes={len(nodes)}，edges={len(edges)}，图谱过稀")
        return
    active_edges = [edge for edge in edges if not edge.get("pending")]
    depth = _max_path_depth(active_edges)
    if depth < 2:
        report.warn("语义图谱路径", f"当前仅能形成 {depth} 跳路径，路径高亮演示效果有限")
    else:
        report.ok("语义图谱路径", f"节点 {len(nodes)}，边 {len(edges)}，存在 {depth} 跳路径")
    pending_edges = sum(1 for edge in edges if edge.get("pending"))
    if pending_edges == 0 and pending_relations > 0:
        report.warn("语义图谱待确认边", "语义库存在 pending 关系，但不在当前 Top 80 图谱对象内")
    else:
        report.ok(
            "语义图谱待确认边",
            f"{pending_edges} 条 pending 边",
        )


def _check_models(report: VerifyReport) -> None:
    try:
        from sidecar.rag.embedder import encode_query

        embedding = encode_query("RAG 检索模型预热")
        if not embedding.get("dense_vec"):
            report.fail("Embedding 模型", "encode_query 未返回向量")
        else:
            report.ok("Embedding 模型", "可加载并生成向量")
    except Exception as exc:
        report.fail("Embedding 模型", f"加载失败：{exc}")
        return
    try:
        from sidecar.rag.reranker import get_reranker, score_documents

        reranker = get_reranker()
        if reranker is None:
            report.warn("重排序模型", "未加载（可能被禁用或处于降级冷却），回答仍可运行但少了精排")
        else:
            scores = score_documents(reranker, "RAG 检索", ["RAG 使用向量检索。", "知识图谱使用图数据库。"])
            report.ok("重排序模型", f"可加载（样例分数 {[round(float(s), 3) for s in scores]}）")
    except Exception as exc:
        report.warn("重排序模型", f"加载失败：{exc}")


def _check_retrieval(workspace: Path, report: VerifyReport, *, all_questions: bool) -> None:
    from sidecar.rag import degrade_stats
    from sidecar.rag.retriever import retrieve

    config.workspace_path = str(workspace)
    degrade_stats.reset()
    demo_questions = _load_demo_questions(workspace)
    questions = demo_questions if all_questions else demo_questions[:1]
    for item in questions:
        question = str(item["question"]).strip()
        try:
            payload = retrieve(question)
        except Exception as exc:
            report.fail("端到端检索", f"「{question}」检索异常：{exc}")
            continue
        results = payload.get("results") or []
        paths = [str(row.get("file_path") or "") for row in results]
        expected = list(item.get("expected_paths") or [])
        hits = [path for path in expected if path in paths]
        if not results:
            report.fail("端到端检索", f"「{question}」返回 0 条结果")
        elif expected and not hits:
            report.warn(
                "端到端检索",
                f"「{question}」命中 {len(results)} 条，但未命中期望文件 {expected[:1]}；Top: {paths[:3]}",
            )
        else:
            report.ok("端到端检索", f"「{question}」命中 {len(results)} 条，期望文件 {hits[:1]} 在结果中")
    degraded = {channel: info["count"] for channel, info in degrade_stats.snapshot().items() if info["count"]}
    if degraded:
        report.warn("降级通道", f"本次验证出现降级：{degraded}")
    else:
        report.ok("降级通道", "无降级记录")


def verify_workspace(
    workspace: str | Path,
    *,
    skip_models: bool = False,
    skip_retrieval: bool = False,
    all_questions: bool = False,
    min_objects: int = 10,
    min_relations: int = 8,
) -> VerifyReport:
    workspace_path = Path(workspace).expanduser().resolve()
    config.workspace_path = str(workspace_path)
    report = VerifyReport()
    if not _check_workspace(workspace_path, report):
        return report
    _check_config(report)
    _check_rag_index(workspace_path, report)
    _check_semantic(workspace_path, report, min_objects=min_objects, min_relations=min_relations)
    if not skip_models:
        _check_models(report)
    if not skip_retrieval:
        if skip_models:
            report.warn("端到端检索", "已随 --skip-models 跳过")
        else:
            _check_retrieval(workspace_path, report, all_questions=all_questions)
    return report


def _default_workspace() -> str:
    saved, _data = workspace_manager.load_workspace()
    return saved or config.workspace_path or ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="演示前自检")
    parser.add_argument("--workspace", default="", help="演示工作区路径（缺省用当前工作区）")
    parser.add_argument("--skip-models", action="store_true", help="跳过本地模型加载与检索")
    parser.add_argument("--skip-retrieval", action="store_true", help="跳过端到端检索")
    parser.add_argument("--all-questions", action="store_true", help="遍历全部演示问题做检索")
    parser.add_argument("--min-objects", type=int, default=10, help="语义库实体+概念数量下限（默认 10）")
    parser.add_argument("--min-relations", type=int, default=8, help="语义库类型化关系数量下限（默认 8）")
    args = parser.parse_args(argv)

    workspace = args.workspace or _default_workspace()
    if not workspace:
        print("[FAIL] 未指定工作区：请传 --workspace 或在应用中打开工作区", file=sys.stderr)
        return 1
    print(f"验证工作区：{Path(workspace).expanduser().resolve()}")
    report = verify_workspace(
        workspace,
        skip_models=args.skip_models,
        skip_retrieval=args.skip_retrieval,
        all_questions=args.all_questions,
        min_objects=args.min_objects,
        min_relations=args.min_relations,
    )
    for level, name, detail in report.checks:
        suffix = f"：{detail}" if detail else ""
        print(f"[{level}] {name}{suffix}")
    counts = report.counts()
    print(f"\n结果：{counts['PASS']} PASS，{counts['WARN']} WARN，{counts['FAIL']} FAIL")
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

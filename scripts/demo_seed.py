"""一键准备 NoteAI 演示工作区：生成笔记 → 同步 WIKI → 建 RAG 索引 → 语义编译。

用法（在仓库根目录，确保应用已配置好 API Key）：
    uv run python scripts/demo_seed.py --workspace ~/NoteAI-Demo --reset --demo-config --activate

演示前自检：
    uv run python scripts/demo_verify.py --workspace ~/NoteAI-Demo
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))

from config import config  # noqa: E402
from config.constants import PROJECT_CONFIG_PATH  # noqa: E402
from config.workspace_state import workspace_manager  # noqa: E402
from utils.atomic_write import atomic_write_text  # noqa: E402

DEMO_MARKER = ".noteai/demo_workspace.json"
DEFAULT_WORKSPACE = "~/NoteAI-Demo"

# 默认科技 pack 的向后兼容别名（新代码请用 load_pack(name)）。
from scripts.demo_packs import DEFAULT_PACK, available_packs, load_pack  # noqa: E402

_TECH_PACK = load_pack(DEFAULT_PACK)
DEMO_CONFIG: dict[str, Any] = dict(_TECH_PACK.config_overrides)
DEMO_NOTES: list[dict[str, Any]] = _TECH_PACK.notes
DEMO_SURVEYS: dict[str, str] = _TECH_PACK.surveys
DEMO_QUESTIONS: list[dict[str, Any]] = _TECH_PACK.questions


def note_rel_path(note: dict[str, Any]) -> str:
    folder = note["topic"].replace(" > ", "/")
    return f"Notes/{folder}/{note['title']}.md"


def _frontmatter(meta: dict[str, Any]) -> str:
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{dumped}\n---\n\n"


def _demo_marker_path(workspace: Path) -> Path:
    return workspace / DEMO_MARKER


def _validate_workspace_target(workspace: Path) -> None:
    if workspace == Path.home() or workspace == Path("/") or workspace == ROOT:
        raise SystemExit(f"拒绝使用该路径作为演示工作区：{workspace}")


def _prepare_workspace_dir(workspace: Path, *, reset: bool) -> dict[str, Any]:
    _validate_workspace_target(workspace)
    marker_path = _demo_marker_path(workspace)
    previous: dict[str, Any] = {}
    if marker_path.exists():
        try:
            previous = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}

    if workspace.exists() and any(workspace.iterdir()) and not previous:
        raise SystemExit(
            f"目录已存在且不是 demo 工作区，拒绝覆盖：{workspace}\n"
            "请换一个空目录，或确认是旧 demo 工作区后加 --reset 重建。"
        )

    if reset and workspace.exists():
        marker_path.unlink(missing_ok=True)
        for child in list(workspace.iterdir()):
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()

    workspace.mkdir(parents=True, exist_ok=True)
    return previous


def _remove_previous_generated(workspace: Path, previous: dict[str, Any]) -> None:
    root = workspace.resolve()
    for rel in [*(previous.get("notes") or []), *(previous.get("surveys") or [])]:
        candidate = (workspace / str(rel)).resolve()
        if root not in candidate.parents:
            continue
        # 只删除旧 demo 标记里记录、且仍位于 Notes/ 或 wiki/ 下的文件。
        rel_posix = candidate.relative_to(root).as_posix()
        if not (rel_posix.startswith("Notes/") or rel_posix.startswith("wiki/")):
            continue
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            pass


def _note_meta(note: dict[str, Any]) -> dict[str, Any]:
    from scripts.demo_packs import OPTIONAL_NOTE_META_KEYS

    meta: dict[str, Any] = {
        "title": note["title"],
        "topic": note["topic"],
        "tags": list(note["tags"]),
        "source": "手写",
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
    }
    for key in OPTIONAL_NOTE_META_KEYS:
        value = note.get(key)
        if value not in (None, "", []):
            meta[key] = value
    return meta


def write_demo_workspace(workspace: str | Path, *, reset: bool = False, pack: str = DEFAULT_PACK) -> dict[str, Any]:
    """生成（或覆盖）演示笔记、综述、schema、整理规则与 WIKI.md。"""
    demo_pack = load_pack(pack)
    workspace_path = Path(workspace).expanduser().resolve()
    previous = _prepare_workspace_dir(workspace_path, reset=reset)
    config.workspace_path = str(workspace_path)

    ok, message = config.setup_workspace_folders()
    if not ok:
        raise RuntimeError(message)

    _remove_previous_generated(workspace_path, previous)

    note_paths: list[str] = []
    for note in demo_pack.notes:
        rel = note_rel_path(note)
        full = workspace_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        meta = _note_meta(note)
        atomic_write_text(full, _frontmatter(meta) + f"# {note['title']}\n\n{note['body'].strip()}\n")
        note_paths.append(rel)

    survey_paths: list[str] = []
    for leaf, body in demo_pack.surveys.items():
        rel = f"wiki/{leaf}_综述.md"
        full = workspace_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        meta = {"topic": leaf, "type": "survey", "tags": [leaf]}
        atomic_write_text(full, _frontmatter(meta) + body.strip() + "\n")
        survey_paths.append(rel)

    from sidecar.schema_manager import save_schema_options
    from sidecar.wiki_utils import sync_wiki_with_files
    from sidecar.workspace_rules import save_workspace_rules_options

    save_schema_options(
        {"max_topic_depth": 3, "auto_update_survey": True, "survey_at_level": 2},
        str(workspace_path),
    )
    save_workspace_rules_options(
        {"max_topic_depth": 3, "auto_update_survey": True, "survey_at_level": 2},
        str(workspace_path),
    )
    sync_result = sync_wiki_with_files()

    marker = {
        "version": 1,
        "pack": demo_pack.name,
        "generated_at": datetime.now(UTC).isoformat(),
        "notes": note_paths,
        "surveys": survey_paths,
        "questions": demo_pack.questions,
    }
    marker_path = _demo_marker_path(workspace_path)
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(marker_path, json.dumps(marker, ensure_ascii=False, indent=2) + "\n")

    return {
        "workspace": str(workspace_path),
        "pack": demo_pack.name,
        "notes": len(note_paths),
        "surveys": len(survey_paths),
        "wiki": sync_result,
        "questions": demo_pack.questions,
    }


def apply_demo_config(
    config_path: str | Path | None = None,
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把 demo 增强开关写入 config.json，同时更新当前进程内存配置。"""
    changes = dict(overrides) if overrides is not None else DEMO_CONFIG
    path = Path(config_path) if config_path else Path(PROJECT_CONFIG_PATH)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    previous = {key: data.get(key) for key in changes}
    data.update(changes)
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mkdir_parents=True)
    for key, value in changes.items():
        setattr(config, key, value)
    return {"path": str(path), "changed": {k: {"before": previous[k], "after": v} for k, v in changes.items()}}


def _progress_printer(prefix: str):
    last = {"key": None}

    def _callback(current: int, total: int, message: str) -> None:
        key = (message, current == 0, current >= total)
        if key == last["key"]:
            return
        last["key"] = key
        print(f"[{prefix}] {current}/{total} {message}", flush=True)

    return _callback


def build_rag_index(workspace: str | Path) -> dict[str, Any]:
    from sidecar.rag.retriever import rebuild_index

    result = rebuild_index(
        progress_callback=_progress_printer("index"),
        force_full=True,
        workspace=str(workspace),
    )
    if not result.get("success"):
        raise RuntimeError(f"RAG 索引构建失败：{result.get('message')}")
    return result


def run_semantic_compile(workspace: str | Path) -> dict[str, Any]:
    from sidecar.semantic.compiler import compile_semantic_batch
    from sidecar.semantic.object_wiki import materialize_object_collection
    from sidecar.semantic.store import SemanticStore
    from sidecar.semantic.topic_state import materialize_topic_state
    from sidecar.semantic.wiki import materialize_topic_wiki_page
    from sidecar.wiki_utils import sync_semantic_links

    from utils.note_scanner import iter_note_files

    workspace_path = Path(workspace)
    config.workspace_path = str(workspace_path)
    store = SemanticStore(workspace_path)
    store.initialize()
    paths = sorted(iter_note_files(workspace_path))
    removed_topics = store.purge_missing_documents(keep_paths=paths)
    stats = compile_semantic_batch(workspace_path, paths, progress_cb=_progress_printer("semantic"))

    topics = set(stats.get("affected_topics") or []) | set(stats.get("topics") or []) | set(removed_topics)
    for topic in sorted(topics):
        materialize_topic_state(store, topic)
        materialize_topic_wiki_page(store, topic)
    for kind in ("entity", "concept"):
        materialize_object_collection(store, kind)
    sync_semantic_links(str(workspace_path))

    return stats


def warm_models() -> dict[str, Any]:
    from sidecar.rag.embedder import encode_query
    from sidecar.rag.reranker import get_reranker, score_documents

    encode_query("RAG 检索模型预热")
    reranker = get_reranker()
    if reranker is not None:
        score_documents(reranker, "RAG 检索模型预热", ["RAG 使用向量检索。"])
    return {"embedder": True, "reranker": reranker is not None}


def retrieval_smoke_test(workspace: str | Path, questions: Iterable[dict[str, Any]] | None = None) -> dict[str, Any]:
    from sidecar.rag.retriever import retrieve

    config.workspace_path = str(Path(workspace))
    question = list(questions or DEMO_QUESTIONS)[0]["question"]
    result = retrieve(question)
    results = result.get("results") or []
    return {
        "question": question,
        "count": len(results),
        "top_paths": [item.get("file_path") for item in results[:3]],
        "debug": result.get("retrieval_debug") or {},
    }


def mark_ingest_complete(workspace: str | Path, stats: dict[str, Any] | None = None) -> None:
    """写入完成态与文件指纹，避免应用启动后重复跑自动化流水线。"""
    from sidecar.ingest_state import (
        _save_fingerprint,
        _workspace_file_fingerprint,
        save_ingest_state,
    )

    config.workspace_path = str(Path(workspace))
    now = time.time()
    payload = {
        "status": "complete",
        "mode": "full",
        "stage": "sync",
        "started_at": now,
        "finished_at": now,
        "last_complete_at": now,
        "completed_stages": [],
        "stats": stats or {},
    }
    save_ingest_state(payload)
    _save_fingerprint(str(workspace), _workspace_file_fingerprint(str(workspace)))


def activate_workspace(workspace: str | Path) -> tuple[bool, str]:
    workspace_path = Path(workspace).expanduser().resolve()
    _saved, existing = workspace_manager.load_workspace()
    extra = {k: v for k, v in existing.items() if k not in ("workspace_path", "last_opened_at", "version")}
    extra["onboarding_done"] = True
    return workspace_manager.save_workspace(str(workspace_path), additional_data=extra)


def _print_questions(questions: Iterable[dict[str, Any]]) -> None:
    print("\n推荐演示问题：")
    for idx, item in enumerate(questions, 1):
        print(f"  {idx}. [{item.get('shape', '问答')}] {item['question']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="准备 NoteAI 演示工作区")
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE, help=f"演示工作区路径（默认 {DEFAULT_WORKSPACE}）")
    parser.add_argument(
        "--pack",
        default=DEFAULT_PACK,
        choices=available_packs(),
        help=f"演示数据集 pack（默认 {DEFAULT_PACK}）",
    )
    parser.add_argument("--check-pack", action="store_true", help="只校验 pack 数据完整性，不写工作区")
    parser.add_argument("--reset", action="store_true", help="重建已存在的 demo 工作区（仅清理带 demo 标记的目录）")
    parser.add_argument("--demo-config", action="store_true", help="写入 demo 增强配置（开启图谱扩展/关系路径）")
    parser.add_argument("--activate", action="store_true", help="把该工作区设为当前工作区并标记引导完成")
    parser.add_argument("--skip-index", action="store_true", help="跳过 RAG 索引构建（离线调试用）")
    parser.add_argument("--skip-semantic", action="store_true", help="跳过语义抽取（离线调试用）")
    parser.add_argument("--no-prewarm", action="store_true", help="跳过检索模型预热")
    args = parser.parse_args(argv)

    from scripts.demo_packs import validate_pack

    demo_pack = load_pack(args.pack)
    pack_issues = validate_pack(demo_pack)
    if pack_issues:
        for issue in pack_issues:
            print(f"[pack:{demo_pack.name}] {issue}", file=sys.stderr)
        return 1
    if args.check_pack:
        print(f"pack OK: {demo_pack.name}（{len(demo_pack.notes)} 篇笔记，{len(demo_pack.surveys)} 篇综述）")
        return 0

    workspace = Path(args.workspace).expanduser().resolve()

    if args.demo_config:
        info = apply_demo_config(overrides=demo_pack.config_overrides or DEMO_CONFIG)
        changed = ", ".join(f"{key}={item['after']}" for key, item in info["changed"].items())
        print(f"已写入 demo 配置：{info['path']}\n  {changed}")

    print(f"生成演示工作区：{workspace}（pack={demo_pack.name}）")
    written = write_demo_workspace(workspace, reset=args.reset, pack=args.pack)
    print(
        f"  Notes: {written['notes']} 篇，主题综述: {written['surveys']} 篇，WIKI: {written['wiki'].get('topics', 0)} 个主题"
    )

    semantic_stats: dict[str, Any] = {}
    if not args.skip_semantic:
        from utils.llm_utils import check_api_config

        ready, message = check_api_config()
        if not ready:
            print(f"语义抽取无法进行：{message}", file=sys.stderr)
            print("请先在应用「设置 → 模型」配置 API Key，或加 --skip-semantic 跳过语义编译。", file=sys.stderr)
            return 1
        print("开始语义全库编译（调用 LLM 抽取实体/概念/关系）…")
        semantic_stats = run_semantic_compile(workspace)
        print(
            "  语义编译完成："
            f"{semantic_stats.get('documents', 0)} 篇 / {semantic_stats.get('blocks', 0)} 块，"
            f"失败块 {semantic_stats.get('failed_blocks', 0)}，待抽取文档 {semantic_stats.get('pending_documents', 0)}"
        )
        if semantic_stats.get("pending_documents") or semantic_stats.get("failed_blocks"):
            print(f"  存在未完成抽取：{semantic_stats.get('failures', [])[:3]}", file=sys.stderr)
            return 1

    index_result: dict[str, Any] = {}
    if not args.skip_index:
        print("开始构建 RAG 索引（首次会下载/加载 Embedding 模型）…")
        index_result = build_rag_index(workspace)
        print(f"  RAG 索引完成：{index_result.get('chunk_count', 0)} chunks")

    if not args.no_prewarm and not args.skip_index:
        print("预热检索模型与重排序模型…")
        try:
            warm = warm_models()
            print(f"  Embedding 就绪，Reranker 就绪={warm['reranker']}")
        except Exception as exc:
            print(f"  模型预热失败（演示前请排查）：{exc}", file=sys.stderr)
            return 1
        smoke = retrieval_smoke_test(workspace, demo_pack.questions)
        print(f"  检索冒烟：{smoke['count']} 条结果，Top: {smoke['top_paths'][:2]}")

    mark_ingest_complete(
        workspace,
        {
            "demo_seed": True,
            "semantic_documents": semantic_stats.get("documents", 0),
            "semantic_blocks": semantic_stats.get("blocks", 0),
            "semantic_extracted_blocks": semantic_stats.get("extracted_blocks", 0),
            "indexed_files": written["notes"],
        },
    )

    if args.activate:
        ok, message = activate_workspace(workspace)
        print(f"{'已激活演示工作区' if ok else '激活失败'}：{message}")

    _print_questions(demo_pack.questions)
    print("\n下一步：")
    print(f"  uv run python scripts/demo_verify.py --workspace {workspace}")
    if not args.activate:
        print("  （应用内手动打开该工作区，或重新加 --activate 运行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""从 Notes/ 抽样生成 RAG 评测 gold set 草稿（需人工确认）。

用法：
    uv run python scripts/rag_goldset_draft.py --workspace /path/to/workspace
    uv run python scripts/rag_goldset_draft.py --limit 20 --no-llm   # 离线模板，不调 LLM

默认从 ``Notes/`` 排除 README、过短笔记后按目录分层抽样，每篇生成一个候选问题；
问题默认由 LLM 生成（提示词在 ``prompts/yaml/rag_goldset.yaml``），失败自动退回
模板问题。输出可直接用于 ``scripts/rag_eval.py``。

草稿只是起点：请逐条确认问题是否自然、expected_paths 是否命中真正该引用的笔记。
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))

DEFAULT_OUT = ROOT / "tests" / "fixtures" / "rag_eval_queries.yaml"


def _read_note(path: Path) -> tuple[dict, str]:
    from utils.text_utils import parse_frontmatter

    meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    return (meta or {}), body


def _note_title(path: Path, meta: dict) -> str:
    for key in ("title", "name"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return path.stem


_HEADING_PREFIX = re.compile(
    r"^(?:[一二三四五六七八九十百零]+[、.．]?\s*|\d+(?:\.\d+)*[、.．]?\s*|第[一二三四五六七八九十]+[章节]\s*)"
)


def _clean_heading(text: str) -> str:
    """去掉「一、」「1.」「第三章」这类纯编号前缀，编号型标题对问题没有信息量。"""
    cleaned = _HEADING_PREFIX.sub("", text).strip()
    return cleaned if len(cleaned) >= 2 else ""


def _section_hint(body: str) -> str:
    """取前几个二级标题作为小节线索（综述类、纯编号标题对问题没有帮助）。"""
    headings = [h.strip() for h in re.findall(r"^##\s+(.+)$", body, re.MULTILINE)]
    cleaned = [text for text in (_clean_heading(h) for h in headings) if text and "综述" not in text]
    return "、".join(cleaned[:3])


def template_question(title: str, section_hint: str) -> str:
    """不调 LLM 的兜底问题。"""
    if section_hint:
        return f"{title}里「{section_hint.split('、')[0]}」这部分是怎么讲的？"
    return f"{title}主要讲了哪些内容？"


def _parse_question(raw: str) -> str:
    match = re.search(r"\{[\s\S]*\}", raw or "")
    if not match:
        return ""
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return ""
    return str(data.get("question") or "").strip() if isinstance(data, dict) else ""


def llm_question(title: str, section_hint: str, body: str) -> str:
    from prompts import RAG_GOLDSET_QUESTION_PROMPT
    from utils.llm_utils import call_llm_raw

    prompt = RAG_GOLDSET_QUESTION_PROMPT.format(
        note_title=title,
        section_hint=section_hint or "（无）",
        content=body,
    )
    return _parse_question(call_llm_raw(prompt, temperature=0.3, max_tokens=200))


def _load_notes(workspace: Path, min_chars: int) -> list[dict]:
    notes_root = workspace / "Notes"
    if not notes_root.is_dir():
        return []

    notes: list[dict] = []
    for path in sorted(notes_root.rglob("*.md")):
        rel = path.relative_to(workspace).as_posix()
        if any(part.startswith(".") for part in Path(rel).parts):
            continue
        if path.name.lower() == "readme.md":
            continue
        try:
            meta, body = _read_note(path)
        except OSError:
            continue
        if len(body.strip()) < min_chars:
            continue
        notes.append({"path": path, "rel": rel, "meta": meta, "body": body})
    return notes


def sample_notes(notes: list[dict], limit: int, seed: int) -> list[dict]:
    """按所在目录分层轮转抽样，避免一次抽到同一主题。"""
    groups: dict[str, list[dict]] = {}
    for note in notes:
        groups.setdefault(str(Path(note["rel"]).parent), []).append(note)

    rng = random.Random(seed)
    keys = sorted(groups)
    for key in keys:
        rng.shuffle(groups[key])

    picked: list[dict] = []
    while len(picked) < limit and any(groups[key] for key in keys):
        for key in keys:
            if groups[key] and len(picked) < limit:
                picked.append(groups[key].pop())
    return picked


def build_cases(
    workspace: Path,
    *,
    limit: int = 25,
    seed: int = 42,
    use_llm: bool = True,
    min_chars: int = 200,
    max_chars: int = 3000,
) -> tuple[list[dict], dict]:
    """返回 (cases, stats)；cases 结构与 rag_eval.py 的 fixture 一致。"""
    notes = _load_notes(workspace, min_chars)
    selected = sample_notes(notes, max(0, limit), seed)

    cases: list[dict] = []
    stats = {"llm": 0, "template": 0, "skip": 0}
    for note in selected:
        title = _note_title(note["path"], note["meta"])
        hint = _section_hint(note["body"])
        excerpt = note["body"].strip()[:max_chars]

        question = ""
        if use_llm:
            try:
                question = llm_question(title, hint, excerpt)
            except Exception as e:
                print(f"  ! LLM 生成失败，退回模板：{note['rel']} ({e})", file=sys.stderr)
        if question:
            stats["llm"] += 1
        else:
            question = template_question(title, hint)
            stats["template"] += 1

        if not question.strip():
            stats["skip"] += 1
            continue
        cases.append(
            {
                "question": question,
                "expected_paths": [note["rel"]],
                "source": note["rel"],
            }
        )
    return cases, stats


def _write_fixture(path: Path, cases: list[dict]) -> None:
    import yaml

    from utils.atomic_write import atomic_write_text

    header = (
        "# RAG 检索评测 gold set 草稿（由 scripts/rag_goldset_draft.py 自动生成）\n"
        "# 使用前请逐条确认：问题是否自然、expected_paths 是否命中真正该引用的笔记。\n"
        "# 运行：uv run python scripts/rag_eval.py --fixture <本文件> --workspace <工作区>\n"
        "# 三模式对比：加 --lightrag-mode off|chunks|graph。\n"
    )
    body = yaml.safe_dump({"cases": cases}, allow_unicode=True, sort_keys=False, width=100)
    atomic_write_text(path, header + body, mkdir_parents=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从 Notes 抽样生成 RAG gold set 草稿")
    parser.add_argument("--workspace", default="", help="工作区路径；缺省使用当前配置")
    parser.add_argument("--limit", type=int, default=25, help="生成多少条（默认 25）")
    parser.add_argument("--seed", type=int, default=42, help="抽样随机种子")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="输出 YAML 路径")
    parser.add_argument("--no-llm", action="store_true", help="只用模板问题，不调用 LLM")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    parser.add_argument("--min-chars", type=int, default=200, help="跳过正文过短的笔记")
    parser.add_argument("--max-chars", type=int, default=3000, help="送给 LLM 的正文上限")
    args = parser.parse_args(argv)

    from config import config

    if args.workspace:
        config.workspace_path = str(Path(args.workspace).expanduser().resolve())
    workspace = Path(config.workspace_path or "")
    if not config.workspace_path or not (workspace / "Notes").is_dir():
        print("工作区缺少 Notes/ 目录：请通过 --workspace 指定", file=sys.stderr)
        return 1

    out = Path(args.out).expanduser()
    if out.exists() and not args.force:
        print(f"输出文件已存在：{out}\n如需覆盖请加 --force", file=sys.stderr)
        return 1

    cases, stats = build_cases(
        workspace,
        limit=args.limit,
        seed=args.seed,
        use_llm=not args.no_llm,
        min_chars=args.min_chars,
        max_chars=args.max_chars,
    )
    if not cases:
        print("没有抽到可用笔记（可调低 --min-chars 或检查 Notes/）", file=sys.stderr)
        return 1

    _write_fixture(out, cases)
    print(f"已生成 {len(cases)} 条 → {out}")
    print(f"LLM 问题 {stats['llm']} 条，模板兜底 {stats['template']} 条，跳过 {stats['skip']} 条")
    for case in cases[:5]:
        print(f"  - {case['question']}  ← {case['source']}")
    if len(cases) > 5:
        print(f"  ... 其余 {len(cases) - 5} 条见文件")
    print("下一步：人工改错 → uv run python scripts/rag_eval.py --fixture " + str(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import inspect


def test_build_rag_context_blocks_classification_dedup_and_numbering() -> None:
    from sidecar.rag.chat_answer import build_rag_context_blocks

    search_results = [
        {"source_type": "backlink", "content": "skip backlink"},
        {"source_type": "topic_tree", "content": "skip tree"},
        {"source_type": "lightrag_graph", "content": "graph background text"},
        {"source_type": "survey", "source_label": "主题综述", "content": "survey body"},
        {"source_type": "vector", "file_path": "", "content": "no fp no citation"},
        {"source_type": "vector", "file_path": "Notes/a.md", "file_name": "a.md", "content": "body A", "score": 0.9},
        {
            "source_type": "vector",
            "file_path": "Notes/a.md",
            "file_name": "a.md",
            "content": "dup A should skip",
            "score": 0.5,
        },
        {
            "source_type": "vector",
            "file_path": "Notes/b.md",
            "file_name": "b.md",
            "content": "body B",
            "section_title": "小节",
            "rerank_score": 0.77,
            "score": 0.2,
        },
        {"source_type": "vector", "file_path": "Notes/empty.md", "content": "   "},
    ]
    object_items = [{"content": "对象甲", "source_label": "甲", "mention_path": "Notes/o.md", "object_kind": "entity"}]
    relation_items = [
        {
            "source_name": "甲",
            "target_name": "乙",
            "relation_type": "uses",
            "relation_label": "使用",
            "evidence_text": "证据句",
            "file_path": "Notes/r.md",
            "confidence": 0.8,
        }
    ]
    path_items = [
        {
            "nodes": [{"name": "甲"}, {"name": "中"}, {"name": "乙"}],
            "hops": [{"relation_type": "r1"}, {"relation_type": "r2"}],
        }
    ]
    topic_overview = [{"topic": "主题A", "doc_count": 3, "objects": [{"name": "甲"}], "survey": "概览"}]

    blocks = build_rag_context_blocks(
        search_results,
        object_items,
        relation_items,
        path_items,
        topic_overview,
        objects_v2=True,
    )

    ctx = blocks.context
    assert "【结构化知识】" in ctx and "O1 甲" in ctx
    assert "【关系证据】" in ctx and "R1 使用" in ctx
    assert "【关系路径】" in ctx and "P1 甲 —r1→ 中 —r2→ 乙" in ctx
    assert "【主题全景】" in ctx and "主题A（3 篇）" in ctx
    assert "【图谱背景】" in ctx and "graph background text" in ctx
    assert "【讲解骨架】" in ctx and "survey body" in ctx
    assert "【可引用原文】" in ctx and "[1] a.md\nbody A" in ctx and "[2] b.md › 小节\nbody B" in ctx
    assert "skip backlink" not in ctx and "skip tree" not in ctx and "no fp no citation" not in ctx
    assert "dup A should skip" not in ctx and "Notes/empty.md" not in ctx

    numeric_cites = [c for c in blocks.citations if isinstance(c["index"], int)]
    assert [c["index"] for c in numeric_cites] == [1, 2]
    assert numeric_cites[0]["file_path"] == "Notes/a.md"
    assert numeric_cites[1]["score"] == 0.77
    other_kinds = {c["source_type"] for c in blocks.citations}
    assert other_kinds == {"object", "relation", "vector"}


def test_build_rag_context_blocks_v1_fallback_and_empty() -> None:
    from sidecar.rag.chat_answer import build_rag_context_blocks

    empty = build_rag_context_blocks([], [], [], [], [], objects_v2=True)
    assert empty.context == ""
    assert empty.citations == []
    assert empty.context_parts == []

    v1 = build_rag_context_blocks(
        [{"source_type": "vector", "file_path": "Notes/a.md", "file_name": "a.md", "content": "正文"}],
        [{"content": "旧对象内容", "source_label": "旧对象"}],
        [{"source_name": "A", "target_name": "B", "relation_type": "r"}],
        [],
        [],
        objects_v2=False,
    )
    assert "【可引用原文】" in v1.context
    assert "[1] 旧对象" in v1.context and "[2] a.md" in v1.context
    assert "【结构化知识】" not in v1.context and "【关系证据】" not in v1.context
    assert [c["index"] for c in v1.citations] == [1, 2]


def test_answer_with_rag_is_thin_orchestrator() -> None:
    from sidecar.rag.chat_answer import answer_with_rag

    lines, _ = inspect.getsourcelines(answer_with_rag)
    assert len(lines) < 150, f"answer_with_rag still too long: {len(lines)} lines"

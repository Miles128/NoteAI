"""RAG answer generation (workspace evidence vs web / no-context)."""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from pathlib import Path

from config import config
from sidecar.rag import degrade_stats, rag_config
from sidecar.rag.chat_stream import RagChatChunkBatcher
from sidecar.rag.chat_support import _load_user_profile, renumber_cited_subset
from sidecar.rag.qa_archive import filter_qa_archive
from sidecar.rag.question_shape import classify_question_shape
from sidecar.rag.web_augment import (
    apply_deepseek_web_annotations,
    build_web_evidence,
    deepseek_web_search_tools,
    fetch_web_sources,
    should_supplement_web,
)
from utils.error_handler import log_exception
from utils.logger import logger

_SKELETON_SOURCE_TYPES = frozenset({"survey"})
_SKIP_SOURCE_TYPES = frozenset({"backlink", "topic_tree"})
# 图谱召回是整段上下文，没有可点开的原文；只作为背景，不进入 [n] 编号。
_BACKGROUND_SOURCE_TYPES = frozenset({"lightrag_graph"})
# 联网搜索与本地检索并行，共享 rag_web_search_timeout_seconds（默认 3.5s）绝对预算。
_WEB_SEARCH_FALLBACK_WAIT_SECONDS = 3.5

# 指向「面」而非「点」的措辞：这类问题更适合先给主题全景。
_BROAD_QUESTION_MARKERS = (
    "哪些",
    "有什么",
    "主要",
    "核心",
    "整体",
    "全局",
    "概览",
    "全景",
    "梳理",
    "总结",
    "归纳",
    "分类",
    "清单",
    "主题",
)


def _is_broad_question(question: str, shape: str) -> bool:
    """全局性提问：讲解/缺口题型，或明显指向主题面的措辞。"""
    if shape in {"teach", "gap"}:
        return True
    text = question or ""
    return any(marker in text for marker in _BROAD_QUESTION_MARKERS)


def _shape_instructions(shape: str) -> str:
    from prompts import (
        RAG_CHAT_SHAPE_COMPARE,
        RAG_CHAT_SHAPE_DEFAULT,
        RAG_CHAT_SHAPE_DEFINE,
        RAG_CHAT_SHAPE_GAP,
        RAG_CHAT_SHAPE_TEACH,
    )

    return {
        "define": RAG_CHAT_SHAPE_DEFINE,
        "teach": RAG_CHAT_SHAPE_TEACH,
        "compare": RAG_CHAT_SHAPE_COMPARE,
        "gap": RAG_CHAT_SHAPE_GAP,
    }.get(shape, RAG_CHAT_SHAPE_DEFAULT)


def _next_numeric_citation_index(citations: list[dict], *, fallback: int) -> int:
    numeric_indexes = [int(str(c.get("index"))) for c in citations if str(c.get("index") or "").isdigit()]
    return max(numeric_indexes, default=fallback) + 1


def _start_web_search(
    question: str,
    *,
    deadline: float | None = None,
    cancel_event: threading.Event | None = None,
) -> Future:
    """用 daemon 线程并发联网搜索，避免非 daemon 线程拖住 sidecar 退出。"""
    future: Future = Future()
    fetch_kwargs: dict = {}
    if deadline is not None:
        fetch_kwargs["deadline"] = deadline
    if cancel_event is not None:
        fetch_kwargs["cancel_event"] = cancel_event

    def _run() -> None:
        try:
            future.set_result(fetch_web_sources(question, **fetch_kwargs))
        except BaseException as e:
            future.set_exception(e)

    threading.Thread(target=_run, name="rag-web-search", daemon=True).start()
    return future


def answer_without_retrieval(
    handler,
    question: str,
    compressed_history: str,
    *,
    intent: str = "general",
    answer_prefix: str = "",
) -> dict:
    cls = type(handler)
    from prompts import ASSISTANT_PERSONA_PROMPT, RAG_ASSISTANT_NO_CONTEXT_PROMPT, RAG_ASSISTANT_WEB_PROMPT
    from utils.llm_utils import APIConfigError, call_llm_raw_stream

    memory_section = f"对话历史：{compressed_history}\n\n" if compressed_history else ""
    web_results: list[dict] = []
    native_web = False
    native_meta: dict | None = None

    if intent == "web":
        native_web = rag_config.deepseek_web_search_available()
        if native_web:
            from prompts import RAG_ASSISTANT_WEB_TOOL_PROMPT

            prompt = RAG_ASSISTANT_WEB_TOOL_PROMPT.format(
                persona=ASSISTANT_PERSONA_PROMPT,
                memory_section=memory_section,
                question=question,
            )
            native_meta = {}
        else:
            from sidecar.rag.web_search import search_and_fetch

            try:
                web_results = search_and_fetch(question)
            except Exception as e:
                degrade_stats.record("web_search", e)
                log_exception("[rag/web_augment] selection web search failed", e, level="warning", logger=logger)

            web_context_parts = []
            for idx, r in enumerate(web_results, 1):
                title = r.get("title", "")
                url = r.get("url", "")
                content = (r.get("content") or r.get("snippet") or "").strip()[:1200]
                if title or content:
                    web_context_parts.append(f"[{idx}] {title}\n{url}\n{content}")

            web_context = "\n\n".join(web_context_parts) if web_context_parts else "未搜索到有效结果。"
            prompt = RAG_ASSISTANT_WEB_PROMPT.format(
                persona=ASSISTANT_PERSONA_PROMPT,
                memory_section=memory_section,
                web_context=web_context,
                question=question,
            )
    else:
        prompt = RAG_ASSISTANT_NO_CONTEXT_PROMPT.format(
            persona=ASSISTANT_PERSONA_PROMPT,
            memory_section=memory_section,
            question=question,
        )

    try:
        batcher = RagChatChunkBatcher(handler._send_response)
        try:
            if native_web:
                answer = call_llm_raw_stream(
                    prompt,
                    temperature=0.3,
                    chunk_callback=batcher.append,
                    tools=deepseek_web_search_tools(),
                    response_meta=native_meta,
                )
            else:
                answer = call_llm_raw_stream(prompt, temperature=0.3, chunk_callback=batcher.append)
        finally:
            batcher.flush()
    except APIConfigError as e:
        cls._record_error(f"LLM调用失败: {e}")
        return handler._fail_rag(str(e))
    except Exception as e:
        cls._record_error(f"LLM错误: {e}")
        return handler._fail_rag(str(e))

    citations: list[dict] = []
    if intent == "web":
        if native_web and native_meta:
            answer, citations = apply_deepseek_web_annotations(
                answer,
                native_meta.get("annotations") or [],
                start_index=1,
            )
        else:
            citations = [
                {
                    "index": i,
                    "file_path": "",
                    "file_name": result.get("title", ""),
                    "source_label": result.get("title", ""),
                    "source_type": "web",
                    "url": result.get("url", ""),
                }
                for i, result in enumerate(web_results, 1)
                if result.get("url")
            ]
    body_text, final_cites, new_suggestions = renumber_cited_subset(answer, citations if intent == "web" else [])
    return handler._finish_chat(
        question,
        body_text,
        citations=final_cites,
        answer_prefix=answer_prefix,
        suggestions=new_suggestions,
    )


def _mark_web_search_degraded(retrieval_debug: dict | None) -> None:
    if isinstance(retrieval_debug, dict):
        degraded = retrieval_debug.setdefault("degraded", [])
        if isinstance(degraded, list) and "web_search" not in degraded:
            degraded.append("web_search")


def _note_injection_failure(retrieval_debug: dict | None, channel: str, error: Exception) -> None:
    """结构化语义注入失败：计入降级统计并标记到本次检索 debug。"""
    if isinstance(retrieval_debug, dict):
        degraded = retrieval_debug.setdefault("degraded", [])
        if channel not in degraded:
            degraded.append(channel)
    degrade_stats.record(channel, error)
    log_exception(f"[rag/{channel}] injection failed", error, level="warning", logger=logger)


def answer_with_rag(
    handler,
    params,
    question: str,
    compressed_history: str,
    *,
    intent: str = "workspace",
    answer_prefix: str = "",
) -> dict:
    cls = type(handler)
    from prompts import (
        RAG_CHAT_PROFILE_SECTION,
        RAG_CHAT_PROMPT,
        RAG_CHAT_WEB_RULE_CLIENT,
        RAG_CHAT_WEB_RULE_NATIVE,
    )
    from sidecar.rag.retriever import retrieve as vector_retrieve
    from utils.llm_utils import APIConfigError, call_llm_raw_stream

    topics = params.get("topics") or None
    tags = params.get("tags") or None
    current_file = params.get("current_file") or ""

    # 联网 AI 搜索开关开启时（默认关闭）按需补联网（A2）：先检索本地证据，确认需要联网再
    # 声明 DeepSeek 原生工具或发起客户端抓取——本地命中良好时不外发搜索词、不声明联网工具。
    # 划词「问知识库」仍保持纯本地证据。
    allow_web = not params.get("selection_lookup") and rag_config.web_search_enabled()

    retrieval_debug: dict | None = None
    hyde_enabled_flag = False
    hyde_query: str | None = None
    try:
        # Session-only topic anchoring: append anchor terms from early
        # turns as extra retrieval keywords (original query kept intact).
        anchors = cls._session_topic_anchors(params.get("history"))
        retrieval_query = f"{question} {' '.join(anchors)}" if anchors else question
        include_qa = bool(params.get("include_qa_archive"))
        retrieve_kwargs: dict = {"topics": topics, "tags": tags, "current_file": current_file}
        if include_qa:
            retrieve_kwargs["include_qa_archive"] = True
        retrieval = vector_retrieve(retrieval_query, **retrieve_kwargs)
        search_results = filter_qa_archive(retrieval.get("results") or [], include_qa_archive=include_qa)
        retrieval_debug = dict(retrieval.get("retrieval_debug") or {})
        if anchors:
            retrieval_debug["anchor_terms"] = anchors
        hyde_enabled_flag = bool(retrieval_debug.get("hyde_enabled"))
        hyde_query = retrieval_debug.get("hyde_query")
    except Exception as e:
        cls._record_error(f"检索失败: {e}")
        return handler._fail_rag(f"检索失败: {e}")

    context_parts: list[str] = []
    citations: list[dict] = []
    seen_paths: set[str] = set()

    # Object-layer injection: extracted entities/concepts (with descriptions)
    # ground the answer in the knowledge base's structured objects.
    # Best-effort — a missing or broken semantic DB yields no object items.
    object_items: list[dict] = []
    try:
        from sidecar.rag.object_context import retrieve_object_context

        object_items = retrieve_object_context(config.workspace_path, question, topics=topics, tags=tags)
    except Exception as e:
        _note_injection_failure(retrieval_debug, "object_context", e)

    # 关系证据：从命中对象出发取 1 跳类型化关系（排除 MENTIONED_IN 结构边）。
    # 与对象层同属结构化语义证据，随 rag_semantic_objects_v2 一起启停。
    relation_items: list[dict] = []
    if bool(getattr(config, "rag_semantic_objects_v2", True)) and object_items:
        try:
            from sidecar.rag.relation_context import retrieve_relation_context

            relation_items = retrieve_relation_context(config.workspace_path, object_items)
        except Exception as e:
            _note_injection_failure(retrieval_debug, "relation_context", e)

    # 关系路径：从同一批焦点对象出发的 2 跳串联（A→B→C），默认关闭。
    path_items: list[dict] = []
    if bool(getattr(config, "rag_relation_paths", False)) and object_items:
        try:
            from sidecar.rag.relation_paths import retrieve_relation_paths

            path_items = retrieve_relation_paths(config.workspace_path, object_items)
        except Exception as e:
            _note_injection_failure(retrieval_debug, "relation_paths", e)

    question_shape = classify_question_shape(question)
    web_future = None
    web_deadline: float | None = None
    web_cancel: threading.Event | None = None
    native_web = False
    if allow_web and should_supplement_web(
        question,
        search_results,
        question_shape=question_shape,
        weak_score_threshold=rag_config.hyde_threshold(),
    ):
        if rag_config.deepseek_web_search_available():
            native_web = True
        else:
            web_deadline = time.monotonic() + rag_config.web_search_timeout_seconds()
            web_cancel = threading.Event()
            web_future = _start_web_search(question, deadline=web_deadline, cancel_event=web_cancel)

    # 主题全景：仅全局性提问注入，避免单点问题被主题清单淹没。
    topic_overview: list[dict] = []
    if bool(getattr(config, "rag_topic_overview", True)) and _is_broad_question(question, question_shape):
        try:
            from sidecar.semantic.communities import build_topic_overview

            topic_overview = build_topic_overview(config.workspace_path)
        except Exception as e:
            _note_injection_failure(retrieval_debug, "topic_overview", e)

    # v2：对象独立编号 O1..On，只用于定位与命名，不占用原文 [n] 编号；
    # 关闭开关则回退为旧行为（对象混入【可引用原文】）。
    object_parts: list[str] = []
    if bool(getattr(config, "rag_semantic_objects_v2", True)):
        for r in object_items:
            body = (r.get("content") or "").strip()
            if not body:
                continue
            label = r.get("source_label") or "知识库对象"
            aliases = [str(alias) for alias in (r.get("aliases") or []) if alias]
            alias_hint = f"（别名：{'、'.join(aliases)}）" if aliases else ""
            origin = r.get("mention_path") or ""
            section = r.get("section_title") or ""
            origin_hint = f"｜来源：{origin}{' · ' + section if section else ''}" if origin else ""
            index = f"O{len(object_parts) + 1}"
            object_parts.append(f"{index} {label}｜{body}{alias_hint}{origin_hint}")
            citations.append(
                {
                    "index": index,
                    "file_path": origin,
                    "file_name": Path(origin).stem if origin else "",
                    "source_label": label,
                    "section_title": section,
                    "topic": r.get("topic") or "",
                    "source_type": "object",
                    "score": r.get("score", 0),
                    "object_id": r.get("object_id") or "",
                    "object_kind": r.get("object_kind") or "",
                    "start_line": r.get("start_line"),
                    "end_line": r.get("end_line"),
                }
            )
    else:
        for r in object_items:
            body = (r.get("content") or "").strip()
            if not body:
                continue
            idx = len(context_parts) + 1
            label = r.get("source_label") or "知识库对象"
            context_parts.append(f"[{idx}] {label}\n{body}")
            citations.append(
                {
                    "index": idx,
                    "file_path": "",
                    "file_name": "",
                    "source_label": label,
                    "section_title": "",
                    "topic": r.get("topic") or "",
                    "source_type": "object",
                    "score": r.get("score", 0),
                }
            )

    # 关系证据独立编号 R1..Rn：用于串联对象、组织推理，不占用原文 [n] 编号。
    relation_parts: list[str] = []
    if bool(getattr(config, "rag_semantic_objects_v2", True)):
        for r in relation_items:
            evidence = (r.get("evidence_text") or "").strip()
            origin = r.get("file_path") or ""
            section = r.get("section_title") or ""
            origin_hint = f"｜来源：{origin}{' · ' + section if section else ''}" if origin else ""
            evidence_hint = f"｜证据：{evidence}" if evidence else ""
            index = f"R{len(relation_parts) + 1}"
            relation_parts.append(
                f"{index} {r.get('relation_label') or r.get('relation_type')}："
                f"{r.get('source_name')} → {r.get('target_name')}{evidence_hint}{origin_hint}"
            )
            citations.append(
                {
                    "index": index,
                    "file_path": origin,
                    "file_name": Path(origin).stem if origin else "",
                    "source_label": f"关系证据·{r.get('relation_label') or r.get('relation_type')}",
                    "section_title": section,
                    "topic": "",
                    "source_type": "relation",
                    "score": r.get("confidence", 0),
                    "relation_id": r.get("relation_id") or "",
                    "relation_type": r.get("relation_type") or "",
                    "start_line": r.get("start_line"),
                    "end_line": r.get("end_line"),
                }
            )

    # 关系路径独立编号 P1..Pn：2 跳串联，只用于推理，不占用 [n] 引用编号。
    path_parts: list[str] = []
    for r in path_items:
        nodes = r.get("nodes") or []
        hops = r.get("hops") or []
        if len(nodes) < 3 or len(hops) < 2:
            continue
        chain = str(nodes[0].get("name") or "")
        for hop, node in zip(hops, nodes[1:], strict=False):
            label = hop.get("relation_label") or hop.get("relation_type") or "相关"
            chain += f" —{label}→ {node.get('name') or ''}"
        evidence = "；".join(dict.fromkeys(str(hop["evidence_text"]) for hop in hops if hop.get("evidence_text")))
        origins = list(
            dict.fromkeys(
                str(hop["file_path"]) + (f" · {hop['section_title']}" if hop.get("section_title") else "")
                for hop in hops
                if hop.get("file_path")
            )
        )
        hint = f"｜证据：{evidence[:200]}" if evidence else ""
        if origins:
            hint += f"｜来源：{'；'.join(origins[:2])}"
        path_parts.append(f"P{len(path_parts) + 1} {chain}{hint}")

    overview_parts: list[str] = []
    for item in topic_overview:
        topic = str(item.get("topic") or "").strip()
        if not topic:
            continue
        names = "、".join(str(obj.get("name")) for obj in item.get("objects") or [] if obj.get("name"))
        line = f"- {topic}（{int(item.get('doc_count') or 0)} 篇）｜代表对象：{names or '暂无'}"
        survey = str(item.get("survey") or "").strip()
        if survey:
            line += f"｜综述：{survey}"
        overview_parts.append(line)

    skeleton_parts: list[str] = []
    graph_parts: list[str] = []
    for r in search_results:
        source_type = r.get("source_type")
        # Graph neighbors stay retrieval-only; surveys become a teaching
        # skeleton and must not be numbered as [n] evidence.
        if source_type in _SKIP_SOURCE_TYPES:
            continue
        body = (r.get("content") or "").strip()
        if not body:
            continue
        if source_type in _BACKGROUND_SOURCE_TYPES:
            # 图谱上下文没有可点开的原文，只能作为背景段落。
            graph_parts.append(body)
            continue
        if source_type in _SKELETON_SOURCE_TYPES:
            label = r.get("source_label") or r.get("file_name") or r.get("file_path") or "主题综述"
            skeleton_parts.append(f"{label}\n{body}")
            continue
        fp = r.get("file_path", "")
        # 没有文件路径的条目无法挂跳转，不进 [n] 编号（引用可达率）。
        if not fp:
            continue
        if fp in seen_paths:
            continue
        seen_paths.add(fp)
        label = r.get("source_label") or r.get("file_name") or fp or ""
        # 证据头带上小节路径（Khoj 的做法）：短 chunk 脱离上下文后，
        # 「文件 › 小节」能同时帮助模型定位证据与用户跳转核对。
        section = (r.get("section_title") or "").strip()
        if section and section not in label:
            label = f"{label} › {section}" if label else section
        idx = len(context_parts) + 1
        context_parts.append(f"[{idx}] {label}\n{body}")
        citations.append(
            {
                "index": idx,
                "file_path": fp,
                "file_name": r.get("file_name") or Path(fp).stem,
                "source_label": r.get("source_label") or "",
                "section_title": r.get("section_title") or "",
                "topic": r.get("topic") or "",
                "source_type": r.get("source_type") or "vector",
                "score": r.get("rerank_score", r.get("score")),
                "start_line": r.get("start_line"),
                "end_line": r.get("end_line"),
            }
        )
    sections: list[str] = []
    if object_parts:
        sections.append("【结构化知识】\n" + "\n".join(object_parts))
    if relation_parts:
        sections.append("【关系证据】\n" + "\n".join(relation_parts))
    if path_parts:
        sections.append(
            "【关系路径】（A→B→C 的 2 跳串联，只用于推理，不得写成 [n] 或 [P1] 引用）\n" + "\n".join(path_parts)
        )
    if overview_parts:
        sections.append("【主题全景】（主题级鸟瞰，只用于定位与组织，不得写成 [n] 引用）\n" + "\n".join(overview_parts))
    if graph_parts:
        sections.append("【图谱背景】（无可点开的原文，不得写成 [n] 引用）\n" + "\n\n".join(graph_parts))
    if skeleton_parts:
        sections.append("【讲解骨架】\n" + "\n\n".join(skeleton_parts))
    if context_parts:
        sections.append("【可引用原文】\n" + "\n\n".join(context_parts))
    context = "\n\n".join(sections)

    web_results: list[dict] = []
    if web_future is not None:
        remaining = (
            max(0.0, web_deadline - time.monotonic()) if web_deadline is not None else _WEB_SEARCH_FALLBACK_WAIT_SECONDS
        )
        try:
            web_results = web_future.result(timeout=remaining) or []
        except FutureTimeoutError as e:
            _mark_web_search_degraded(retrieval_debug)
            degrade_stats.record("web_search", e)
            log_exception("[rag/web_augment] web search timed out", e, level="warning", logger=logger)
        except Exception as e:
            _mark_web_search_degraded(retrieval_debug)
            degrade_stats.record("web_search", e)
            log_exception("[rag/web_augment] web search failed", e, level="warning", logger=logger)
        finally:
            # 无论拿到结果、超时还是失败，立即通知后台抓取线程停止后续请求并关闭剩余 socket。
            if web_cancel is not None:
                web_cancel.set()

    web_section = ""
    if web_results:
        next_index = _next_numeric_citation_index(citations, fallback=len(context_parts))
        web_body, web_citations = build_web_evidence(web_results, start_index=next_index)
        if web_body:
            web_section = f"【联网搜索】\n{web_body}\n\n"
            citations.extend(web_citations)
            if isinstance(retrieval_debug, dict):
                retrieval_debug["web_search_results"] = len(web_citations)
    if native_web and isinstance(retrieval_debug, dict):
        retrieval_debug["web_search_mode"] = "deepseek_native"

    # P9: emit retrieval transparency meta after retrieval, before the
    # answer stream starts.
    from sidecar.rag.semantic_freshness import semantic_freshness

    meta_data = handler._build_retrieval_meta(
        intent,
        hyde_enabled_flag,
        hyde_query,
        retrieval_debug,
        search_results,
        semantic=semantic_freshness(config.workspace_path),
    )
    handler._send_response(
        {
            "id": "event",
            "result": {
                "type": "rag_retrieval",
                "subtype": "meta",
                "session_id": str(params.get("session_id") or ""),
                "data": meta_data,
            },
        }
    )

    if not context.strip() and not web_section and not native_web:
        # No evidence at all: explicitly declare the knowledge base has no
        # directly relevant material instead of letting the model improvise
        # with an empty context (which encourages fabricated citations).
        from prompts import ASSISTANT_PERSONA_PROMPT, RAG_ASSISTANT_NO_EVIDENCE_PROMPT

        memory_section = f"对话历史：{compressed_history}\n\n" if compressed_history else ""
        prompt = RAG_ASSISTANT_NO_EVIDENCE_PROMPT.format(
            persona=ASSISTANT_PERSONA_PROMPT,
            memory_section=memory_section,
            question=question,
        )
    else:
        local_context = context.strip() or "（知识库中未检索到直接相关的原文）"
        profile = _load_user_profile(config.workspace_path) if config.workspace_path else ""
        profile_section = RAG_CHAT_PROFILE_SECTION.format(profile=profile) if profile else ""
        prompt = RAG_CHAT_PROMPT.format(
            context=local_context,
            web_section=web_section,
            profile_section=profile_section,
            history=compressed_history if compressed_history else "无历史对话",
            question=question,
            shape_instructions=_shape_instructions(question_shape),
            web_citation_rule=RAG_CHAT_WEB_RULE_NATIVE if native_web else RAG_CHAT_WEB_RULE_CLIENT,
        )

    native_meta: dict | None = {} if native_web else None
    try:
        batcher = RagChatChunkBatcher(handler._send_response, hold_sentinel=True)
        try:
            if native_web:
                answer = call_llm_raw_stream(
                    prompt,
                    temperature=0.3,
                    chunk_callback=batcher.append,
                    tools=deepseek_web_search_tools(),
                    response_meta=native_meta,
                )
            else:
                answer = call_llm_raw_stream(prompt, temperature=0.3, chunk_callback=batcher.append)
        finally:
            batcher.flush()
    except APIConfigError as e:
        cls._record_error(f"LLM调用失败: {e}")
        return handler._fail_rag(str(e))
    except Exception as e:
        cls._record_error(f"LLM错误: {e}")
        return handler._fail_rag(str(e))

    if native_web and native_meta:
        annotations = native_meta.get("annotations") or []
        if annotations:
            answer, native_citations = apply_deepseek_web_annotations(
                answer,
                annotations,
                start_index=_next_numeric_citation_index(citations, fallback=len(context_parts)),
            )
            if native_citations:
                citations.extend(native_citations)

    # 归一化引用写法、在剥离哨兵后的正文里筛出实际引用，并对最终子集连续重编为 [1..K]。
    body_text, final_cites, new_suggestions = renumber_cited_subset(answer, citations)
    return handler._finish_chat(
        question,
        body_text,
        citations=final_cites,
        answer_prefix=answer_prefix,
        suggestions=new_suggestions,
    )

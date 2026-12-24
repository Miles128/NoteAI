"""Pydantic request schemas for high-failure-surface RPC methods (I1 phase 1).

Schemas act as entry gates only: when validation passes, RpcRouter forwards the
original ``params`` dict to the handler so undeclared/extra keys are preserved.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict


def _require_non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must be a non-empty string")
    return value


NonBlankStr = Annotated[str, AfterValidator(_require_non_blank)]


class _RpcParamsModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class SaveFileContentParams(_RpcParamsModel):
    path: NonBlankStr
    content: str = ""
    frontmatter_patch: dict[str, Any] | None = None


class MoveFileParams(_RpcParamsModel):
    file_path: NonBlankStr
    target_folder: NonBlankStr


class RagChatParams(_RpcParamsModel):
    question: NonBlankStr


class BookIdParams(_RpcParamsModel):
    book_id: NonBlankStr


class BookChapterParams(_RpcParamsModel):
    book_id: NonBlankStr
    chapter_id: NonBlankStr


class BookOutlineSaveParams(_RpcParamsModel):
    book_id: NonBlankStr
    toc: list[Any]


class RelationDigestParams(_RpcParamsModel):
    dry_run: bool = False
    auto_confirm: bool | None = None


class UiConfigPatchParams(_RpcParamsModel):
    relation_digest_enabled: bool | str | int | None = None
    relation_digest_min_documents: int | None = None
    relation_digest_min_confidence: float | None = None
    auto_topic: bool | str | int | None = None
    topic_auto_assign_threshold: float | None = None
    merge_preset: str | None = None
    merge_overrides: dict[str, Any] | None = None
    font_size: str | None = None
    sidebar_font_family: str | None = None
    preview_font_family: str | None = None
    typography: dict[str, Any] | None = None
    ingest_auto_enabled: bool | str | int | None = None
    semantic_compile_enabled: bool | str | int | None = None
    ai_enabled: bool | str | int | None = None
    ai_chat_enabled: bool | str | int | None = None
    ai_writing_enabled: bool | str | int | None = None
    ai_compile_enabled: bool | str | int | None = None
    ui_hide_statusbar: bool | str | int | None = None
    ui_hide_home_stats: bool | str | int | None = None
    startup_lint_enabled: bool | str | int | None = None
    cli_agent_id: str | None = None
    rag_enabled: bool | str | int | None = None
    rag_web_search_enabled: bool | str | int | None = None
    rag_hyde_enabled: bool | str | int | None = None
    rag_hyde_threshold: float | None = None
    rag_rerank_enabled: bool | str | int | None = None
    rag_rerank_skip_score: float | None = None
    rag_dense_weight: float | None = None
    rag_top_k: int | None = None
    rag_onnx_threads: int | None = None
    locale: str | None = None
    theme_preference: str | None = None

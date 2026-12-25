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
    answer_eval_critic_enabled: bool | str | int | None = None
    answer_eval_judge_model: str | None = None
    rag_hyde_enabled: bool | str | int | None = None
    rag_hyde_threshold: float | None = None
    rag_rerank_enabled: bool | str | int | None = None
    rag_rerank_skip_score: float | None = None
    rag_dense_weight: float | None = None
    rag_top_k: int | None = None
    rag_onnx_threads: int | None = None
    locale: str | None = None
    theme_preference: str | None = None


# ---- I1 phase 2: high-risk method entry schemas ----


class FilePathParams(_RpcParamsModel):
    path: NonBlankStr


class LlmRewriteApplyParams(_RpcParamsModel):
    file_path: NonBlankStr
    rewritten_text: NonBlankStr


class ChatConversationListParams(_RpcParamsModel):
    limit: int | None = None
    offset: int | None = None


class ChatConversationGetParams(_RpcParamsModel):
    id: NonBlankStr
    limit: int | None = None
    before_seq: int | None = None


class ChatConversationIdParams(_RpcParamsModel):
    id: NonBlankStr


class ChatConversationRenameParams(_RpcParamsModel):
    id: NonBlankStr
    title: NonBlankStr


class ChatConversationPinParams(_RpcParamsModel):
    id: NonBlankStr
    pinned: bool | None = None


class ChatMessageAppendParams(_RpcParamsModel):
    role: NonBlankStr
    conversation_id: str | None = None
    content: str | None = None


class CreateNoteFromDraftParams(_RpcParamsModel):
    title: str = ""
    topic: str = ""
    content: str
    archive_qa: bool | str | int | None = None
    qa_citations: list[Any] | None = None


class ImportFilesParams(_RpcParamsModel):
    files: list[str]


class StartWebDownloadParams(_RpcParamsModel):
    urls: list[str]
    ai_assist: bool | str | int | None = None
    include_images: bool | str | int | None = None


class SaveApiConfigParams(_RpcParamsModel):
    api_key: str | None = None
    api_base: str | None = None
    model_name: str | None = None
    temperature: float | str | None = None
    max_tokens: int | str | None = None
    max_context_tokens: int | str | None = None
    disable_thinking: bool | str | int | None = None
    clear_api_key: bool | str | int | None = None


class TestApiConfigParams(_RpcParamsModel):
    api_key: str | None = None
    api_base: str | None = None
    model_name: str | None = None


class SaveUserProfileParams(_RpcParamsModel):
    profile_md: str | None = None


class ResolveTopicParams(_RpcParamsModel):
    file_path: NonBlankStr
    topic: NonBlankStr


class DeleteTopicParams(_RpcParamsModel):
    topic_name: NonBlankStr


class KeepNoteInTopicParams(_RpcParamsModel):
    file_path: NonBlankStr
    current_topic: str = ""
    suggested_topic: str = ""


class EntityAliasParams(_RpcParamsModel):
    id: NonBlankStr
    alias: NonBlankStr


class SemanticRelationStatusParams(_RpcParamsModel):
    relation_id: NonBlankStr
    status: NonBlankStr


class MergeSemanticEntitiesParams(_RpcParamsModel):
    source_id: NonBlankStr
    target_id: NonBlankStr
    confirmed: bool = False


class SemanticMaterializeRetryParams(_RpcParamsModel):
    target_kind: NonBlankStr
    target_id: str = ""


class ConversationIdParams(_RpcParamsModel):
    id: NonBlankStr

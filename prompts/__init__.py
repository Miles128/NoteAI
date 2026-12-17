"""Prompts package — YAML is the single source of truth.

All prompts live in prompts/yaml/*.yaml and are loaded via prompts/loader.py.
Constants below are resolved at import time from the YAML files.

To add a new prompt: add the key to the appropriate YAML file in prompts/yaml/.
"""

from .loader import get_prompt

CONTENT_SUMMARIZE_PROMPT = get_prompt("note_integration", "CONTENT_SUMMARIZE_PROMPT")
CONTENT_COMPRESS_PROMPT = get_prompt("note_integration", "CONTENT_COMPRESS_PROMPT")
INGEST_NOTE_COMPILE_PROMPT = get_prompt("note_compile", "INGEST_NOTE_COMPILE_PROMPT")

LLM_REWRITE_PROMPT = get_prompt("llm_rewrite", "LLM_REWRITE_PROMPT")

TOPIC_BRIEF_PROMPT = get_prompt("brief", "TOPIC_BRIEF_PROMPT")
WEEKLY_BRIEF_PROMPT = get_prompt("brief", "WEEKLY_BRIEF_PROMPT")

ASSISTANT_PERSONA_PROMPT = get_prompt("rag_assistant", "ASSISTANT_PERSONA_PROMPT")
HYDE_PROMPT = get_prompt("rag_assistant", "HYDE_PROMPT")
RAG_ASSISTANT_WEB_PROMPT = get_prompt("rag_assistant", "RAG_ASSISTANT_WEB_PROMPT")
RAG_ASSISTANT_NO_CONTEXT_PROMPT = get_prompt("rag_assistant", "RAG_ASSISTANT_NO_CONTEXT_PROMPT")
RAG_ASSISTANT_NO_EVIDENCE_PROMPT = get_prompt("rag_assistant", "RAG_ASSISTANT_NO_EVIDENCE_PROMPT")
RAG_CHAT_PROMPT = get_prompt("rag_assistant", "RAG_CHAT_PROMPT")
RAG_CHAT_SHAPE_DEFAULT = get_prompt("rag_assistant", "RAG_CHAT_SHAPE_DEFAULT")
RAG_CHAT_SHAPE_DEFINE = get_prompt("rag_assistant", "RAG_CHAT_SHAPE_DEFINE")
RAG_CHAT_SHAPE_TEACH = get_prompt("rag_assistant", "RAG_CHAT_SHAPE_TEACH")
RAG_CHAT_SHAPE_COMPARE = get_prompt("rag_assistant", "RAG_CHAT_SHAPE_COMPARE")
RAG_CHAT_SHAPE_GAP = get_prompt("rag_assistant", "RAG_CHAT_SHAPE_GAP")

CASCADE_SURVEY_NEW_PROMPT = get_prompt("cascade", "CASCADE_SURVEY_NEW_PROMPT")
CASCADE_SURVEY_UPDATE_PROMPT = get_prompt("cascade", "CASCADE_SURVEY_UPDATE_PROMPT")

GENERAL_CONTENT_TO_MARKDOWN_PROMPT = get_prompt("unified", "GENERAL_CONTENT_TO_MARKDOWN_PROMPT")
MARKDOWN_REFORMAT_PROMPT = get_prompt("unified", "MARKDOWN_REFORMAT_PROMPT")

TOPIC_SUGGESTION_PROMPT = get_prompt("topic_assignment", "TOPIC_SUGGESTION_PROMPT")

SCHEMA_FALLBACK_PROMPT = get_prompt("schema_fallback", "SCHEMA_FALLBACK_PROMPT")

CROSS_REF_LLM_PROMPT = get_prompt("link_indexer", "CROSS_REF_LLM_PROMPT")

MERGE_NOTES_PROMPT = get_prompt("merge_notes", "MERGE_NOTES_PROMPT")
CROSS_KIND_RESOLVE_PROMPT = get_prompt("cross_kind_resolve", "CROSS_KIND_RESOLVE_PROMPT")
SEMANTIC_OBJECT_NAME_RULES = get_prompt("semantic_extract", "OBJECT_NAME_RULES")
SEMANTIC_RELATION_RULES = get_prompt("semantic_extract", "RELATION_RULES")
SEMANTIC_EXTRACT_PROMPT = get_prompt("semantic_extract", "EXTRACTION_PROMPT")
SEMANTIC_BATCH_EXTRACT_PROMPT = get_prompt("semantic_extract", "BATCH_EXTRACTION_PROMPT")
SEMANTIC_REPAIR_SUFFIX = get_prompt("semantic_extract", "REPAIR_SUFFIX")

BOOK_OUTLINE_PROMPT = get_prompt("book_outline", "BOOK_OUTLINE_PROMPT")
BOOK_STYLE_PROMPT = get_prompt("book_chapter", "BOOK_STYLE_PROMPT")
BOOK_CHAPTER_PROMPT = get_prompt("book_chapter", "BOOK_CHAPTER_PROMPT")
BOOK_CHAT_PROMPT = get_prompt("book_chat", "BOOK_CHAT_PROMPT")

RAG_GOLDSET_QUESTION_PROMPT = get_prompt("rag_goldset", "RAG_GOLDSET_QUESTION_PROMPT")

__all__ = [
    "get_prompt",
    "CONTENT_SUMMARIZE_PROMPT",
    "CONTENT_COMPRESS_PROMPT",
    "INGEST_NOTE_COMPILE_PROMPT",
    "LLM_REWRITE_PROMPT",
    "ASSISTANT_PERSONA_PROMPT",
    "HYDE_PROMPT",
    "RAG_ASSISTANT_WEB_PROMPT",
    "RAG_ASSISTANT_NO_CONTEXT_PROMPT",
    "RAG_ASSISTANT_NO_EVIDENCE_PROMPT",
    "RAG_CHAT_PROMPT",
    "RAG_CHAT_SHAPE_DEFAULT",
    "RAG_CHAT_SHAPE_DEFINE",
    "RAG_CHAT_SHAPE_TEACH",
    "RAG_CHAT_SHAPE_COMPARE",
    "RAG_CHAT_SHAPE_GAP",
    "CASCADE_SURVEY_NEW_PROMPT",
    "CASCADE_SURVEY_UPDATE_PROMPT",
    "GENERAL_CONTENT_TO_MARKDOWN_PROMPT",
    "MARKDOWN_REFORMAT_PROMPT",
    "TOPIC_SUGGESTION_PROMPT",
    "CROSS_REF_LLM_PROMPT",
    "CROSS_KIND_RESOLVE_PROMPT",
    "TOPIC_BRIEF_PROMPT",
    "WEEKLY_BRIEF_PROMPT",
    "SCHEMA_FALLBACK_PROMPT",
    "MERGE_NOTES_PROMPT",
    "SEMANTIC_OBJECT_NAME_RULES",
    "SEMANTIC_RELATION_RULES",
    "SEMANTIC_EXTRACT_PROMPT",
    "SEMANTIC_BATCH_EXTRACT_PROMPT",
    "SEMANTIC_REPAIR_SUFFIX",
    "BOOK_OUTLINE_PROMPT",
    "BOOK_STYLE_PROMPT",
    "BOOK_CHAPTER_PROMPT",
    "BOOK_CHAT_PROMPT",
    "RAG_GOLDSET_QUESTION_PROMPT",
]

import contextlib
import hashlib
import json
import re
import threading
from pathlib import Path

from config import config
from config.settings import RAG_INDEX_FOLDER, WORKSPACE_APP_FOLDER
from sidecar import job_status
from sidecar.handlers.base import BaseHandler
from sidecar.rag.chat_answer import answer_with_rag, answer_without_retrieval
from sidecar.rag.chat_stream import RagChatChunkBatcher
from sidecar.rag.chat_stream import SessionGate as _SessionGate
from sidecar.rag.chat_support import (
    _build_retrieval_meta,
    _citation_quality,
    _cited_sources,
    _extractive_compress,
    _limited_history,
    _load_user_profile,
    _normalize_citations,
    _personal_context,
    _session_topic_anchors,
    _strip_suggestions_sentinel,
    _template_suggestions,
)
from sidecar.rpc_schemas import (
    ChatConversationGetParams,
    ChatConversationIdParams,
    ChatConversationListParams,
    ChatConversationPinParams,
    ChatConversationRenameParams,
    ChatMessageAppendParams,
    RagChatParams,
    SaveUserProfileParams,
)
from utils.atomic_write import atomic_write_text
from utils.error_handler import log_exception
from utils.logger import logger


class RagHandler(BaseHandler):
    _session_gates: dict[str, _SessionGate] = {}
    _session_gates_guard = threading.Lock()
    _rag_build_lock = threading.Lock()

    _strip_suggestions_sentinel = staticmethod(_strip_suggestions_sentinel)
    _session_topic_anchors = staticmethod(_session_topic_anchors)
    _template_suggestions = staticmethod(_template_suggestions)
    _limited_history = staticmethod(_limited_history)
    _load_user_profile = staticmethod(_load_user_profile)
    _personal_context = staticmethod(_personal_context)
    _citation_quality = staticmethod(_citation_quality)
    _build_retrieval_meta = staticmethod(_build_retrieval_meta)
    _cited_sources = staticmethod(_cited_sources)
    _normalize_citations = staticmethod(_normalize_citations)
    _extractive_compress = staticmethod(_extractive_compress)

    _SUGGESTIONS_SENTINEL_RE = re.compile(r"(?:^|\n)[ \t]*SUGGESTIONS_JSON:")

    @staticmethod
    def _ai_chat_disabled_message() -> str | None:
        if not config.ai_enabled:
            return "AI 功能已关闭。请在 设置 → AI 功能 中开启"
        if not config.ai_chat_enabled:
            return "AI 问答已关闭。请在 设置 → AI 功能 中开启"
        return None

    @staticmethod
    def _rag_disabled_message() -> str:
        return "向量 RAG 未启用。请在 设置 → RAG 检索 中开启「向量 RAG 检索」"

    def _maybe_run_deferred_index_check(self) -> None:
        """Run the startup-deferred RAG index freshness check before the first query."""
        server = self._server
        if not getattr(server, "_rag_index_check_pending", False):
            return
        server._rag_index_check_pending = False
        try:
            server._auto_rebuild_rag_index()
        except Exception as e:
            logger.warning(f"[rag] deferred index check failed: {e}")

    def _init_rag_index(self, params):
        if not config.ai_enabled:
            return {"success": False, "message": "AI 功能已关闭，无法构建索引"}
        if not config.rag_enabled:
            return {"success": False, "message": self._rag_disabled_message()}

        from sidecar.rag.retriever import rebuild_index

        requested_workspace = str(params.get("workspace") or "").strip()
        if requested_workspace:
            from sidecar.rag.knowledge_scope import resolve_allowed_workspace

            workspace = resolve_allowed_workspace(requested_workspace)
            if not workspace:
                return {"success": False, "message": "工作区不在允许的知识库列表中"}
        else:
            workspace = config.workspace_path

        if not self._rag_build_lock.acquire(blocking=False):
            return {"success": False, "message": "索引构建正在进行中"}

        job_id = "rag-index-progress"
        job_status.start_job(
            job_id,
            kind="rag_index",
            label="RAG index",
            message="正在扫描文件...",
            send_event=self._send_response,
        )

        def build():
            try:
                RagHandler._clear_error_reset()
                self._send_progress("rag-index-progress", 0, "正在扫描文件...")

                def progress_cb(cur, tot, msg):
                    if tot <= 0:
                        pct = 5
                    else:
                        pct = min(95, max(5, int(cur / tot * 100)))
                    self._send_progress("rag-index-progress", pct, msg)
                    # Also flush stdout explicitly in case buffering delays UI updates
                    import sys

                    sys.stdout.flush()

                result = rebuild_index(progress_callback=progress_cb, workspace=workspace)

                if result.get("success") is False:
                    job_status.fail_job(
                        job_id,
                        result.get("message", "索引构建失败"),
                        send_event=self._send_response,
                    )
                    self._send_response(
                        {
                            "id": "event",
                            "result": {
                                "type": "rag_index_built",
                                "success": False,
                                "message": result.get("message", "索引构建失败"),
                            },
                        }
                    )
                else:
                    job_status.complete_job(
                        job_id,
                        message="索引构建完成",
                        metadata={
                            "chunk_count": result.get("chunk_count", 0),
                            "file_count": result.get("file_count", 0),
                        },
                        send_event=self._send_response,
                    )
                    self._send_response(
                        {
                            "id": "event",
                            "result": {
                                "type": "rag_index_built",
                                "success": True,
                                "chunk_count": result.get("chunk_count", 0),
                                "file_count": result.get("file_count", 0),
                            },
                        }
                    )
            except Exception as e:
                job_status.fail_job(job_id, str(e), send_event=self._send_response)
                self._send_response(
                    {"id": "event", "result": {"type": "rag_index_built", "success": False, "message": str(e)}}
                )
            finally:
                self._rag_build_lock.release()

        t = threading.Thread(target=build, daemon=True)
        t.start()
        return {"success": True, "status": "started"}

    _AUTH_COOLDOWN_SECONDS = 60

    @staticmethod
    def _error_state_path():
        ws = config.workspace_path or ""
        p = Path(ws) / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER / "error_state.json"
        if ws:
            p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)

    @staticmethod
    def _is_auth_or_quota_error(msg: str) -> bool:
        """仅 HTTP 401/403、配额/余额或明确鉴权失败属于可冷却错误（排除 1401/4010ms 误匹配与本地权限错误）。"""
        text = str(msg or "")
        if re.search(r"(?<!\d)(401|403)(?!\d)", text):
            return True
        low = text.lower()
        markers = (
            "insufficient_quota",
            "insufficient balance",
            "余额不足",
            "配额不足",
            "invalid_api_key",
            "invalid api key",
            "incorrect api key",
            "api key 无效",
            "api key 错误",
            "api key 不正确",
            "unauthorized",
            "authentication failed",
            "鉴权失败",
            "认证失败",
        )
        return any(m in low for m in markers)

    @staticmethod
    def _cooldown_fingerprint() -> str:
        """绑定 api_base + model_name + api_key 摘要（不落明文 Key 或完整 Key 哈希）。"""
        key_digest = hashlib.sha256(str(config.api_key or "").encode("utf-8")).hexdigest()[:8]
        raw = f"{config.api_base or ''}|{config.model_name or ''}|{key_digest}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _check_error_reset():
        import time

        if not config.workspace_path:
            return None, False
        try:
            ep = RagHandler._error_state_path()
            data = json.loads(Path(ep).read_text(encoding="utf-8"))
            ts = float(data.get("ts", 0) or 0)
            fp = str(data.get("fp") or data.get("fingerprint") or "")
            if fp != RagHandler._cooldown_fingerprint():
                Path(ep).unlink(missing_ok=True)
                return None, False
            if time.time() - ts < RagHandler._AUTH_COOLDOWN_SECONDS:
                return data.get("msg", ""), True
            Path(ep).unlink(missing_ok=True)
        except (OSError, json.JSONDecodeError, ValueError, TypeError):
            pass
        return None, False

    @staticmethod
    def _clear_error_reset():
        if not config.workspace_path:
            return
        with contextlib.suppress(OSError):
            Path(RagHandler._error_state_path()).unlink(missing_ok=True)

    @staticmethod
    def _record_error(msg):
        """E1：网络抖动/超时/5xx/限流/检索失败不冷却；仅鉴权与配额类错误写 60s 冷却。"""
        if not config.workspace_path:
            return
        if not RagHandler._is_auth_or_quota_error(str(msg)):
            RagHandler._clear_error_reset()
            return

        import time

        with contextlib.suppress(OSError):
            payload = json.dumps(
                {
                    "ts": time.time(),
                    "msg": str(msg),
                    "fp": RagHandler._cooldown_fingerprint(),
                },
                ensure_ascii=False,
            )
            atomic_write_text(RagHandler._error_state_path(), payload)

    def _emit_rag_error(self, message: str, *, cooldown: bool = False) -> None:
        self._send_response(
            {
                "id": "event",
                "result": {"type": "rag_error", "message": message, "cooldown": bool(cooldown)},
            }
        )

    def _fail_rag(self, message: str) -> dict:
        self._emit_rag_error(message)
        return {"success": False, "message": message, "error_emitted": True}

    def _rag_chat(self, params):
        question = (params.get("question") or "").strip()
        if not question:
            return {"success": False, "message": "问题不能为空"}

        blocked = self._ai_chat_disabled_message()
        if blocked:
            return {"success": False, "message": blocked}

        if not config.rag_enabled:
            return {"success": False, "message": self._rag_disabled_message()}

        session_id = str(params.get("session_id") or "") or "_global"
        gate = self._acquire_chat_gate(session_id)
        if gate is None:
            return {"success": False, "message": "该对话正在进行中，请稍候"}

        def _worker() -> None:
            try:
                result = self._do_rag_chat_inner(params)
                if isinstance(result, dict) and not result.get("success", True):
                    if not result.get("error_emitted"):
                        self._emit_rag_error(
                            result.get("message", "请求失败"),
                            cooldown=bool(result.get("cooldown")),
                        )
            except Exception as e:
                RagHandler._record_error(str(e))
                self._emit_rag_error(str(e))
            finally:
                self._release_chat_gate(gate, session_id)

        threading.Thread(target=_worker, daemon=True).start()
        return {"success": True, "started": True}

    def _acquire_chat_gate(self, session_id: str):
        with RagHandler._session_gates_guard:
            gate = RagHandler._session_gates.setdefault(session_id, _SessionGate())
            gate.users += 1
        if gate.lock.acquire(blocking=False):
            return gate
        with RagHandler._session_gates_guard:
            gate.users -= 1
            if gate.users <= 0:
                RagHandler._session_gates.pop(session_id, None)
        return None

    def _release_chat_gate(self, gate: _SessionGate, session_id: str) -> None:
        gate.lock.release()
        with RagHandler._session_gates_guard:
            gate.users -= 1
            if gate.users <= 0:
                RagHandler._session_gates.pop(session_id, None)

    def _do_rag_chat_inner(self, params):
        self._maybe_run_deferred_index_check()

        from sidecar.rag.model_preload import ModelWarmupManager

        # 兜底触发模型预热：若启动延迟尚未开始（或用户立即提问），确保加载启动
        ModelWarmupManager.ensure_preload()

        from utils.llm_utils import APIConfigError, check_api_config

        question = params.get("question", "").strip()
        if not question:
            return {"success": False, "message": "问题不能为空"}

        workspace, err = self._require_workspace()
        if err:
            return err

        if params.get("force_retry"):
            RagHandler._clear_error_reset()
        else:
            err_msg, has_recent_error = RagHandler._check_error_reset()
            if has_recent_error:
                return {"success": False, "message": f"[冷却] {err_msg}", "cooldown": True}

        try:
            is_valid, error_msg = check_api_config()
            if not is_valid:
                return {"success": False, "message": error_msg}
        except APIConfigError as e:
            return {"success": False, "message": str(e)}

        history = self._limited_history(params.get("history"))
        # 画像不再混进 history，由 answer_with_rag 经独立 {profile_section} 槽位注入。
        context = self._personal_context("", history)
        if params.get("selection_lookup"):
            return self._answer_selection_lookup(params, question)

        # 常规对话默认走工作区证据链路（不因寒暄或宽泛措辞静默跳过检索）；
        # 联网补充是否附加由 rag_web_search_enabled 控制，划词显式 web 覆盖走联网回答。
        return self._answer_with_rag(params, question, context)

    def _answer_selection_lookup(self, params, selection: str) -> dict:
        """Stream a quick explanation first, then append evidence from the selected route."""
        from prompts import SELECTION_QUICK_EXPLAIN_PROMPT
        from utils.llm_utils import call_llm_raw_stream

        if not config.ai_writing_enabled:
            return {"success": False, "message": "AI 划词解释已关闭。请在 设置 → AI 功能 中开启"}

        current_file = params.get("current_file") or ""
        context = (params.get("selection_context") or "").strip()[:2000]
        prompt = SELECTION_QUICK_EXPLAIN_PROMPT.format(
            selection=selection,
            current_file=current_file or "未知",
            context=context or "未提供",
        )
        try:
            batcher = RagChatChunkBatcher(self._send_response)
            try:
                quick_answer = call_llm_raw_stream(prompt, temperature=0.3, chunk_callback=batcher.append)
            finally:
                batcher.flush()
        except Exception as e:
            return self._fail_rag(str(e))

        prefix = (quick_answer or "").strip()
        # 划词路由：auto 与「问知识库」默认本地补充，仅显式 selection_route == "web" 走联网补充
        requested_route = params.get("selection_route", "auto")
        if requested_route == "web":
            divider = "\n\n---\n\n### 联网补充\n\n"
            self._send_chat_chunk(divider)
            answer_prefix = f"{prefix}{divider}" if prefix else ""
            return self._answer_without_retrieval(selection, "", intent="web", answer_prefix=answer_prefix)
        divider = "\n\n---\n\n### 知识库补充\n\n"
        self._send_chat_chunk(divider)
        answer_prefix = f"{prefix}{divider}" if prefix else ""
        return self._answer_with_rag(params, selection, "", answer_prefix=answer_prefix)

    def _get_user_profile(self, params):
        workspace = self.config.workspace_path
        profile_md = self._load_user_profile(workspace) if workspace else ""
        return {"success": True, "profile_md": profile_md, "max_chars": 4000}

    def _save_user_profile(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        raw = params.get("profile_md", "")
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            return {"success": False, "message": "profile_md 必须是字符串"}
        text = raw.strip()
        if len(text) > 4000:
            return {"success": False, "message": f"用户画像最多 4000 字（当前 {len(text)} 字）"}

        profile_path = Path(workspace) / ".ai_memory" / "user_profile.json"
        try:
            if not text:
                profile_path.unlink(missing_ok=True)
                return {"success": True, "profile_md": "", "cleared": True}
            payload = json.dumps({"profile_md": text}, ensure_ascii=False, indent=2) + "\n"
            atomic_write_text(profile_path, payload, mode=0o600, mkdir_parents=True)
        except OSError as e:
            return {"success": False, "message": f"保存用户画像失败：{e}"}
        return {"success": True, "profile_md": text, "max_chars": 4000}

    def _send_chat_chunk(self, token: str) -> None:
        self._send_response(
            {
                "id": "event",
                "result": {"type": "rag_chat_chunk", "token": token},
            }
        )

    def _record_answer_trace(
        self,
        *,
        question: str,
        answer: str,
        raw_answer: str,
        citations: list,
        suggestions: list[str] | None,
        trace_ctx: dict,
    ) -> str | None:
        try:
            workspace = self.config.workspace_path
            if not workspace:
                return None
            from sidecar.rag.answer_trace import record_answer_trace

            trace = record_answer_trace(
                workspace,
                question=question,
                answer=answer,
                raw_answer=raw_answer,
                citations=citations,
                suggestions=suggestions,
                question_shape=str(trace_ctx.get("question_shape") or ""),
                intent=str(trace_ctx.get("intent") or ""),
                retrieval_debug=trace_ctx.get("retrieval_debug"),
                context_text=str(trace_ctx.get("context_text") or ""),
                critic_applied=bool(trace_ctx.get("critic_applied")),
                model=str(getattr(self.config, "model_name", "") or ""),
            )
            return str(trace.get("trace_id") or "") if isinstance(trace, dict) else None
        except Exception as e:
            log_exception("[rag] answer trace hook failed", e, level="warning", logger=logger)
            return None

    def _finish_chat(
        self,
        question: str,
        answer: str,
        citations: list | None = None,
        *,
        answer_prefix: str = "",
        suggestions: list[str] | None = None,
        trace_ctx: dict | None = None,
        raw_answer: str | None = None,
    ) -> dict:
        if suggestions is None:
            display_answer, parsed_suggestions = RagHandler._strip_suggestions_sentinel(answer)
            suggestions = parsed_suggestions
        else:
            display_answer = answer or ""
        display_answer = RagHandler._normalize_citations(display_answer, citations)
        if not suggestions and citations:
            # Model omitted the sentinel: fall back to template suggestions.
            suggestions = RagHandler._template_suggestions(citations)
        if not display_answer.strip():
            return self._fail_rag("AI 未生成回复")

        full_answer = f"{answer_prefix}{display_answer}" if answer_prefix else display_answer
        RagHandler._clear_error_reset()

        trace_id = ""
        if trace_ctx is not None:
            trace_id = (
                self._record_answer_trace(
                    question=question,
                    answer=full_answer,
                    raw_answer=raw_answer if raw_answer is not None else answer,
                    citations=citations or [],
                    suggestions=suggestions,
                    trace_ctx=trace_ctx,
                )
                or ""
            )

        self._send_response(
            {
                "id": "event",
                "result": {
                    "type": "rag_chat_done",
                    "answer": full_answer,
                    "suggestions": suggestions,
                    "citations": citations or [],
                    "citation_quality": self._citation_quality(citations),
                    "trace_id": trace_id,
                },
            }
        )
        return {"success": True, "answer": full_answer, "suggestions": suggestions, "trace_id": trace_id}

    def _answer_without_retrieval(
        self,
        question: str,
        compressed_history: str,
        *,
        intent: str = "general",
        answer_prefix: str = "",
    ) -> dict:
        return answer_without_retrieval(self, question, compressed_history, intent=intent, answer_prefix=answer_prefix)

    def _answer_with_rag(
        self,
        params,
        question: str,
        compressed_history: str,
        *,
        intent: str = "workspace",
        answer_prefix: str = "",
    ) -> dict:
        return answer_with_rag(self, params, question, compressed_history, intent=intent, answer_prefix=answer_prefix)

    def _chat_conversation_list(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar import chat_store

        return chat_store.list_conversations(workspace, params)

    def _chat_conversation_get(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar import chat_store

        return chat_store.get_conversation(workspace, params)

    def _chat_conversation_rename(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar import chat_store

        return chat_store.rename_conversation(workspace, params)

    def _chat_conversation_pin(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar import chat_store

        return chat_store.set_conversation_pinned(workspace, params)

    def _chat_conversation_delete(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar import chat_store

        return chat_store.delete_conversation(workspace, params)

    def _chat_message_append(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar import chat_store

        return chat_store.append_message(workspace, params)

    def _rag_rebuild_index(self, params):
        """Manual index update; incremental when the existing collection is healthy."""
        return self._init_rag_index(params)

    def _rag_index_status(self, params):
        if not config.rag_enabled:
            return {"success": True, "enabled": False, "built": False, "chunk_count": 0, "file_count": 0}

        workspace, err = self._require_workspace()
        if err:
            return err

        from sidecar.rag.degrade_stats import snapshot as degrade_snapshot

        degraded_stats = degrade_snapshot()

        from sidecar.ingest_pipeline import load_ingest_state
        from sidecar.rag.index import cached_manifest, count_indexed_chunks, index_exists, manifest_path

        try:
            exists = index_exists(workspace)
            chunk_count = count_indexed_chunks(workspace, allow_metadata_fallback=False)
            manifest = cached_manifest(workspace)
            files = manifest.get("files", {})
            expected_chunks = sum(len(entry.get("chunks") or []) for entry in files.values())
            file_count = len(files)
            if chunk_count < 0:
                return {
                    "success": True,
                    "enabled": True,
                    "built": False,
                    "busy": True,
                    "needs_rebuild": False,
                    "chunk_count": 0,
                    "expected_chunks": expected_chunks,
                    "file_count": file_count,
                    "is_building": True,
                }
            mtime = None
            if manifest_path(workspace).exists():
                mtime = Path(manifest_path(workspace)).stat().st_mtime

            ingest_state = load_ingest_state()
            is_building = ingest_state.get("status") == "running" and ingest_state.get("stage") in (
                "convert",
                "compile",
                "classify",
                "index",
                "crossref",
            )
            percent = 0.0
            if is_building:
                progress = ingest_state.get("progress")
                if isinstance(progress, (int, float)) and 0 <= progress <= 1:
                    percent = round(progress * 100, 1)
                else:
                    stage_progress = {
                        "convert": 16,
                        "compile": 28,
                        "classify": 45,
                        "index": 65,
                        "crossref": 70,
                    }
                    stage = ingest_state.get("stage")
                    percent = stage_progress.get(stage, 0) if isinstance(stage, str) else 0

            return {
                "success": True,
                "enabled": True,
                "built": exists and chunk_count > 0 and chunk_count == expected_chunks,
                "needs_rebuild": not (exists and chunk_count > 0 and chunk_count == expected_chunks),
                "repair_required": expected_chunks > 0 and chunk_count != expected_chunks,
                "chunk_count": chunk_count,
                "expected_chunks": expected_chunks,
                "file_count": file_count,
                "mtime": mtime,
                "is_building": is_building,
                "percent": percent,
                "stage": ingest_state.get("stage") if is_building else None,
                "degraded_stats": degraded_stats,
            }
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _answer_feedback_submit(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar.rag.answer_feedback import submit_feedback

        return submit_feedback(workspace, params)

    def _answer_feedback_list(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar.rag.answer_feedback import list_feedback

        return list_feedback(
            workspace,
            trace_id=str(params.get("trace_id") or ""),
            limit=int(params.get("limit") or 200),
        )

    def _answer_repair_propose(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar.rag.answer_repair import run_repair_proposals

        try:
            min_support = max(1, int(params.get("min_support") or 2))
            max_clusters = max(1, min(int(params.get("max_clusters") or 5), 20))
        except (TypeError, ValueError):
            return {"success": False, "message": "参数无效"}
        dry_run = bool(params.get("dry_run"))
        result = run_repair_proposals(
            workspace,
            min_support=min_support,
            max_clusters=max_clusters,
            dry_run=dry_run,
        )
        return {"success": not result["errors"], "message": "; ".join(result["errors"]), "dry_run": dry_run, **result}

    def _answer_repair_list(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar.rag.answer_repair import list_proposals

        return {"success": True, "proposals": list_proposals(workspace)}

    def _answer_repair_decide(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar.rag.answer_repair import update_proposal_status

        return update_proposal_status(
            workspace,
            str(params.get("proposal_id") or ""),
            str(params.get("status") or ""),
            str(params.get("note") or ""),
        )

    def register_routes(self, router):
        router.register("rag_rebuild_index", self._rag_rebuild_index)
        router.register("rag_chat", self._rag_chat, params_model=RagChatParams)
        router.register("rag_index_status", self._rag_index_status)
        router.register("answer_feedback_submit", self._answer_feedback_submit)
        router.register("answer_feedback_list", self._answer_feedback_list)
        router.register("answer_repair_propose", self._answer_repair_propose, slow=True)
        router.register("answer_repair_list", self._answer_repair_list)
        router.register("answer_repair_decide", self._answer_repair_decide)
        router.register("chat_conversation_list", self._chat_conversation_list, params_model=ChatConversationListParams)
        router.register("chat_conversation_get", self._chat_conversation_get, params_model=ChatConversationGetParams)
        router.register(
            "chat_conversation_rename", self._chat_conversation_rename, params_model=ChatConversationRenameParams
        )
        router.register("chat_conversation_pin", self._chat_conversation_pin, params_model=ChatConversationPinParams)
        router.register(
            "chat_conversation_delete", self._chat_conversation_delete, params_model=ChatConversationIdParams
        )
        router.register("chat_message_append", self._chat_message_append, params_model=ChatMessageAppendParams)
        router.register("get_user_profile", self._get_user_profile)
        router.register("save_user_profile", self._save_user_profile, params_model=SaveUserProfileParams)

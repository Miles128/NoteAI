"""书籍 RPC handler：书库读取（P0）、AI 写书流水线（P1/P2）与阅读问答（P3）。"""

from __future__ import annotations

import threading

from config import config
from sidecar.books import chat, export, pipeline, review, store
from sidecar.handlers.base import BaseHandler
from sidecar.rag.chat_stream import RagChatChunkBatcher
from sidecar.rag.chat_support import _cited_sources, _limited_history, _normalize_citations
from sidecar.rpc_schemas import BookChapterParams, BookIdParams, BookOutlineSaveParams
from utils.llm_utils import call_llm_raw_stream


class BookHandler(BaseHandler):
    def register_routes(self, router):
        router.register("book_list", self._book_list)
        router.register("book_get", self._book_get, params_model=BookIdParams)
        router.register("book_chapter", self._book_chapter, params_model=BookChapterParams)
        router.register("book_create", self._book_create)
        router.register("book_outline_generate", self._book_outline_generate)
        router.register("book_outline_save", self._book_outline_save, params_model=BookOutlineSaveParams)
        router.register("book_generate_all", self._book_generate_all)
        router.register("book_generate_chapter", self._book_generate_chapter, params_model=BookChapterParams)
        router.register("book_cancel_generation", self._book_cancel_generation)
        router.register("book_status", self._book_status)
        router.register("book_review", self._book_review)
        router.register("book_publish", self._book_publish)
        router.register("book_chat", self._book_chat)
        router.register("book_export_markdown", self._book_export_markdown)

    def _progress_callback(self, element_id: str):
        def _cb(progress: float, message: str) -> None:
            try:
                self._send_progress(element_id, round(float(progress) * 100, 1), message)
            except Exception:
                pass

        return _cb

    @staticmethod
    def _parse_source_scope(raw) -> dict:
        if not isinstance(raw, dict):
            return {"topics": [], "tags": [], "files": [], "use_surveys": True}

        def _list(key):
            value = raw.get(key) or []
            return [str(item).strip() for item in value if str(item).strip()] if isinstance(value, list) else []

        return {
            "topics": _list("topics"),
            "tags": _list("tags"),
            "files": _list("files"),
            "use_surveys": bool(raw.get("use_surveys", True)),
        }

    def _book_list(self, _params):
        workspace, err = self._require_workspace()
        if err:
            return err
        return {"success": True, "books": store.list_books(workspace)}

    def _book_get(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        try:
            book = store.get_book(workspace, book_id)
        except (ValueError, FileNotFoundError) as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "book": book}

    def _book_chapter(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        chapter_id = str(params.get("chapter_id") or "").strip()
        if not book_id or not chapter_id:
            return {"success": False, "message": "缺少 book_id 或 chapter_id"}
        try:
            return store.get_chapter(workspace, book_id, chapter_id)
        except (ValueError, FileNotFoundError) as exc:
            return {"success": False, "message": str(exc)}

    def _book_create(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        try:
            book = store.create_book(
                workspace,
                title=str(params.get("title") or ""),
                subtitle=str(params.get("subtitle") or ""),
                audience=str(params.get("audience") or ""),
                style=str(params.get("style") or ""),
                target_words=int(params.get("target_words") or 30000),
                source_scope=self._parse_source_scope(params.get("source_scope")),
            )
        except (ValueError, OSError) as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "book": book}

    def _book_outline_generate(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        if pipeline.is_running(book_id):
            return {"success": False, "message": "该书正在生成中"}
        element_id = f"book_outline:{book_id}"
        task_name = f"book_outline_{book_id}"
        pipeline.start_run(book_id)

        def _run():
            try:
                pipeline.generate_outline(workspace, book_id, self._progress_callback(element_id))
            except Exception as exc:
                pipeline.mark_failed(workspace, book_id, "outline", str(exc))
                raise
            finally:
                pipeline.finish_run(book_id)

        started = self._start_task(task_name, _run, kind="book", label="生成书籍大纲")
        if not started:
            pipeline.finish_run(book_id)
            return {"success": False, "message": "该书籍的大纲正在生成中"}
        return {"success": True, "started": True, "task": task_name, "element_id": element_id}

    def _book_outline_save(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        toc = params.get("toc")
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        if pipeline.is_running(book_id):
            return {"success": False, "message": "该书正在生成中，请稍后再保存大纲"}
        try:
            normalized = pipeline.save_outline(workspace, book_id, toc)
        except (ValueError, OSError, FileNotFoundError) as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "toc": normalized}

    def _book_generate_all(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        if pipeline.is_running(book_id):
            return {"success": False, "message": "该书正在生成中"}
        element_id = f"book_generate:{book_id}"
        task_name = f"book_generate_{book_id}"
        cancel_event = pipeline.start_run(book_id)

        def _run():
            try:
                return pipeline.generate_book(workspace, book_id, self._progress_callback(element_id), cancel_event)
            except Exception as exc:
                pipeline.mark_failed(workspace, book_id, "writing", str(exc))
                raise
            finally:
                pipeline.finish_run(book_id)

        started = self._start_task(task_name, _run, kind="book", label="AI 写书")
        if not started:
            pipeline.finish_run(book_id)
            return {"success": False, "message": "该书正在生成中"}
        return {"success": True, "started": True, "task": task_name, "element_id": element_id}

    def _book_generate_chapter(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        chapter_id = str(params.get("chapter_id") or "").strip()
        if not book_id or not chapter_id:
            return {"success": False, "message": "缺少 book_id 或 chapter_id"}
        if pipeline.is_running(book_id):
            return {"success": False, "message": "该书正在生成中"}
        element_id = f"book_generate:{book_id}"
        task_name = f"book_generate_{book_id}"
        cancel_event = pipeline.start_run(book_id)

        def _run():
            try:
                return pipeline.generate_chapter(workspace, book_id, chapter_id, self._progress_callback(element_id))
            except Exception as exc:
                pipeline.mark_failed(workspace, book_id, "writing", str(exc))
                raise
            finally:
                pipeline.finish_run(book_id)

        started = self._start_task(task_name, _run, kind="book", label="生成章节")
        if not started:
            pipeline.finish_run(book_id)
            return {"success": False, "message": "该书正在生成中"}
        return {"success": True, "started": True, "task": task_name, "element_id": element_id}

    def _book_cancel_generation(self, params):
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        running = pipeline.request_cancel(book_id)
        return {"success": True, "running": running}

    def _book_status(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        try:
            return {"success": True, **pipeline.get_status(workspace, book_id)}
        except (ValueError, FileNotFoundError) as exc:
            return {"success": False, "message": str(exc)}

    def _book_review(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        try:
            payload = review.build_review(workspace, book_id)
        except (ValueError, FileNotFoundError, OSError) as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, **payload}

    def _book_publish(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        if pipeline.is_running(book_id):
            return {"success": False, "message": "该书正在生成中，无法发布"}
        try:
            result = review.publish_book(workspace, book_id)
        except (ValueError, FileNotFoundError, OSError) as exc:
            return {"success": False, "message": str(exc)}
        if not result.get("success"):
            return result
        if result.get("already_published"):
            return {
                "success": True,
                "published": True,
                "already_published": True,
                "review": result.get("review") or {},
                "index_rebuild_started": False,
            }

        rebuild_started = False
        if getattr(self.config, "rag_enabled", True):
            from sidecar.rag.retriever import rebuild_index

            def _rebuild():
                rebuild_index(workspace=workspace)

            rebuild_started = self._start_task(
                f"book_reindex_{book_id}", _rebuild, kind="rag_index", label=f"重建书籍索引 {book_id}"
            )
        return {
            "success": True,
            "published": True,
            "review": result.get("review") or {},
            "index_rebuild_started": rebuild_started,
        }

    def _book_export_markdown(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}
        try:
            result = export.export_markdown(workspace, book_id)
        except (ValueError, FileNotFoundError, OSError) as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, **result}

    def _book_chat(self, params):
        question = str(params.get("question") or "").strip()
        if not question:
            return {"success": False, "message": "问题不能为空"}
        if not config.ai_enabled:
            return {"success": False, "message": "AI 功能已关闭。请在 设置 → AI 功能 中开启"}
        if not config.ai_chat_enabled:
            return {"success": False, "message": "AI 问答已关闭。请在 设置 → AI 功能 中开启"}

        workspace, err = self._require_workspace()
        if err:
            return err
        book_id = str(params.get("book_id") or "").strip()
        if not book_id:
            return {"success": False, "message": "缺少 book_id"}

        scope = str(params.get("scope") or chat.DEFAULT_SCOPE)
        if scope not in chat.SCOPES:
            scope = chat.DEFAULT_SCOPE
        if scope == "source" and not config.rag_enabled:
            return {"success": False, "message": "向量 RAG 未启用。请在 设置 → RAG 检索 中开启「向量 RAG 检索」"}

        chapter_id = str(params.get("chapter_id") or "").strip()
        session_id = str(params.get("session_id") or f"{book_id}:{chapter_id}")
        gate = chat.acquire_gate(f"{workspace}|{book_id}|{session_id}")
        if gate is None:
            return {"success": False, "message": "该书问答正在进行中，请稍候"}

        def _worker() -> None:
            try:
                payload = chat.build_payload(workspace, book_id, chapter_id, scope, question)
                history = _limited_history(params.get("history"))
                prompt = chat.build_prompt(
                    str(payload.get("book_title") or ""),
                    scope,
                    str(payload.get("context") or ""),
                    history,
                    question,
                )
                batcher = RagChatChunkBatcher(self._send_response, event_type="book_chat_chunk")
                try:
                    answer = call_llm_raw_stream(prompt, temperature=0.3, chunk_callback=batcher.append)
                finally:
                    batcher.flush()
                raw_citations = payload.get("citations") or []
                answer = _normalize_citations(answer, raw_citations)
                citations = _cited_sources(answer, raw_citations)
                self._send_response(
                    {
                        "id": "event",
                        "result": {
                            "type": "book_chat_done",
                            "answer": answer,
                            "citations": citations,
                            "scope": scope,
                            "chapters": payload.get("chapters") or [],
                        },
                    }
                )
            except Exception as exc:
                self._send_response(
                    {
                        "id": "event",
                        "result": {"type": "book_chat_error", "message": str(exc)},
                    }
                )
            finally:
                gate.release()

        threading.Thread(target=_worker, daemon=True).start()
        return {"success": True, "started": True}

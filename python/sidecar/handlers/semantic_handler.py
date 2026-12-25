"""Semantic workbench queries and explicit review actions (实体/概念层）。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from sidecar import job_status
from sidecar.handlers.base import BaseHandler
from sidecar.rpc_schemas import (
    EntityAliasParams,
    FilePathParams,
    MergeSemanticEntitiesParams,
    SemanticMaterializeRetryParams,
    SemanticRelationStatusParams,
)
from sidecar.semantic.briefs import (
    _compose_topic_brief,
    _compose_weekly_brief,
    build_change_digest,
    build_topic_change_records,
    empty_weekly_brief,
)
from sidecar.semantic.detail import list_semantic_objects
from sidecar.semantic.store import SemanticStore
from sidecar.semantic.workbench import (
    empty_overview,
    links_tab,
    note_semantic_context,
    quality_tab,
)


class SemanticHandler(BaseHandler):
    _TABS = {"overview", "concepts", "entities", "quality", "links"}
    _COMPILE_JOB_ID = "semantic-full-compile"
    # Workbench display intensity → minimum confidence for semantic objects.
    # "deep" keeps every item (including legacy rows without confidence).
    _INTENSITY_MIN_CONFIDENCE = {"light": 0.8, "standard": 0.5, "deep": 0.0}

    _compose_weekly_brief = staticmethod(_compose_weekly_brief)
    _compose_topic_brief = staticmethod(_compose_topic_brief)

    def _store(self) -> SemanticStore | None:
        workspace = self.config.workspace_path
        if not workspace:
            return None
        store = SemanticStore(workspace)
        # A workbench query must not take a schema/write lock while an ingest
        # compilation owns the database. New workspaces still get an empty
        # initialized store; existing stores are opened read-first.
        if not store.path.exists():
            store.initialize()
        return store

    @staticmethod
    def _page(params: dict) -> tuple[int, int]:
        try:
            limit = max(1, min(int(params.get("limit", 50)), 100))
            offset = max(0, int(params.get("offset", 0)))
        except (TypeError, ValueError):
            return 50, 0
        return limit, offset

    def _get_workbench(self, params):
        tab = str(params.get("tab", "overview") or "overview")
        if tab not in self._TABS:
            return {"success": False, "message": "未知语义视图"}
        intensity = str(params.get("intensity", "standard") or "standard")
        min_confidence = self._INTENSITY_MIN_CONFIDENCE.get(intensity)
        if min_confidence is None:
            min_confidence = self._INTENSITY_MIN_CONFIDENCE["standard"]
        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        if not store.path.exists():
            if tab == "overview":
                return self._overview(store)
            return {"success": True, "tab": tab, "items": [], "total": 0, "overview": empty_overview()}

        if tab == "overview":
            return self._overview(store)
        if tab == "links":
            workspace, err = self._require_workspace()
            if err:
                return err
            return links_tab(workspace, params, page=self._page(params))
        if tab == "quality":
            return quality_tab(store, params, page=self._page(params))
        return self._semantic_list(store, tab, params, min_confidence=min_confidence)

    _empty_overview = staticmethod(empty_overview)

    def _manifest_prompt_version(self, store: SemanticStore):
        """读取 manifest 中记录的抽取提示词版本（库实际使用的 PROMPT_VERSION）。"""
        manifest_path = store.root / "manifest.json"
        if not manifest_path.exists():
            return None
        try:
            import json

            return json.loads(manifest_path.read_text(encoding="utf-8")).get("prompt_version")
        except Exception:
            return None

    def _prompt_version_status(self, store: SemanticStore):
        from sidecar.semantic.extractor import PROMPT_VERSION

        manifest_version = self._manifest_prompt_version(store)
        return {
            "prompt_version": manifest_version,
            "prompt_version_latest": PROMPT_VERSION,
            "prompt_version_stale": (manifest_version is not None and manifest_version != PROMPT_VERSION),
        }

    def _overview(self, store: SemanticStore):
        source_documents = len(self._all_note_paths())
        if not store.path.exists():
            overview = self._empty_overview()
            overview["source_documents"] = source_documents
            overview["uncompiled_documents"] = source_documents
            return {
                "success": True,
                "tab": "overview",
                "overview": overview,
                "compile_job": job_status.get_job(self._COMPILE_JOB_ID),
                "items": [],
                "total": 0,
                "prompt_version_status": self._prompt_version_status(store),
            }
        tables = ("documents", "blocks", "concepts", "entities")
        with store.connect() as conn:
            overview = {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables}
            row = conn.execute("SELECT max(compiled_at) AS updated_at FROM documents").fetchone()
            overview["updated_at"] = row["updated_at"] if row else None
            statuses = {
                row["status"]: row["count"]
                for row in conn.execute("SELECT status, count(*) AS count FROM documents GROUP BY status")
            }
        overview["source_documents"] = source_documents
        overview["complete_documents"] = statuses.get("semantic", 0)
        overview["partial_documents"] = statuses.get("partial", 0)
        overview["pending_documents"] = statuses.get("pending_extraction", 0) + statuses.get("parsed", 0)
        overview["uncompiled_documents"] = max(0, source_documents - overview["documents"])
        return {
            "success": True,
            "tab": "overview",
            "overview": overview,
            "compile_job": job_status.get_job(self._COMPILE_JOB_ID),
            "items": [],
            "total": 0,
            "prompt_version_status": self._prompt_version_status(store),
        }

    def _get_changes(self, params):
        """Read-only knowledge change digest; never triggers LLM or writes."""
        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            days = max(1, min(int(params.get("days", 7) or 7), 90))
        except (TypeError, ValueError):
            days = 7
        object_kind = str(params.get("object_kind") or "").strip() or None
        if object_kind not in {None, "entity", "concept", "document"}:
            return {"success": False, "message": "未知对象类型"}
        if not store.path.exists():
            return {"success": True, "days": days, "counts": [], "items": [], "total": 0}
        limit, offset = self._page(params)
        try:
            counts = store.change_counts(days=days)
            items, total = store.recent_changes(days=days, limit=limit, offset=offset, object_kind=object_kind)
        except sqlite3.OperationalError:
            # A stale or partially initialized store must never break the
            # read-only digest; surface an empty result instead of an error.
            return {"success": True, "days": days, "counts": [], "items": [], "total": 0}
        return {"success": True, "days": days, "counts": counts, "items": items, "total": total}

    def _generate_weekly_brief(self, params):
        """One-click weekly brief for the whole knowledge base.

        LLM-generated when configured; otherwise falls back to a structured
        Markdown digest. Read-only — never writes to the store or Notes.
        """
        from prompts import WEEKLY_BRIEF_PROMPT

        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            days = max(1, min(int(params.get("days", 7) or 7), 90))
        except (TypeError, ValueError):
            days = 7
        no_changes = {
            "success": True,
            "days": days,
            "brief": empty_weekly_brief(days),
            "fallback": False,
        }
        if not store.path.exists():
            return no_changes
        try:
            counts = store.change_counts(days=days)
            items, total = store.recent_changes(days=days, limit=60)
        except sqlite3.OperationalError:
            return no_changes

        if total < 1:
            return no_changes

        counts_summary, records = build_change_digest(counts, items)
        brief, fallback = self._compose_weekly_brief(days, counts_summary, records, WEEKLY_BRIEF_PROMPT)
        return {"success": True, "days": days, "brief": brief, "fallback": fallback}

    def _get_topic_brief(self, params):
        """One-topic review brief from the change log.
        Uses the LLM when configured; otherwise falls back to a structured
        Markdown change list. Read-only — never writes to the store.
        """
        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            days = max(1, min(int(params.get("days", 7) or 7), 90))
        except (TypeError, ValueError):
            days = 7
        topic = str(params.get("topic") or "").strip()
        if not store.path.exists():
            return {"success": True, "days": days, "topics": [], "topic": "", "brief": "", "fallback": False}
        topics = store.topics_with_changes(days=days)
        if not topic:
            return {"success": True, "days": days, "topics": topics[:50], "topic": "", "brief": "", "fallback": False}
        changes = store.topic_changes(topic=topic, days=days)
        if not changes:
            return {
                "success": True,
                "days": days,
                "topics": topics[:50],
                "topic": topic,
                "brief": f"## 主题简报：{topic}\n\n过去 {days} 天该主题没有语义变化。",
                "fallback": False,
            }
        records = build_topic_change_records(changes)
        brief, fallback = self._compose_topic_brief(topic, days, records)
        return {
            "success": True,
            "days": days,
            "topics": topics[:50],
            "topic": topic,
            "brief": brief,
            "fallback": fallback,
        }

    def _all_note_paths(self) -> list[Path]:
        workspace = self.config.workspace_path
        if not workspace:
            return []
        from utils.note_scanner import iter_note_files

        # 统一走 note_scanner 扫描入口（排除点文件、点目录与 *_综述.md），
        # 与 ingest 语义编译、增量扫描的过滤规则保持一致。
        return sorted(iter_note_files(workspace), key=lambda p: str(p.relative_to(workspace)))

    def _start_full_compile(self, _params):
        return self._start_semantic_compile(_params)

    def _retry_failed_blocks(self, params):
        try:
            limit = max(1, min(int(params.get("limit", 100)), 500))
        except (TypeError, ValueError):
            limit = 100
        workspace, err = self._require_workspace()
        if err:
            return err
        store = SemanticStore(workspace)
        if not store.path.exists():
            return {"success": False, "message": "语义库不存在"}
        from sidecar.semantic.compiler import retry_failed_blocks

        return retry_failed_blocks(store, limit=limit)

    def _start_semantic_compile(self, _params):
        from config import config

        if not config.ai_enabled:
            return {"success": False, "message": "AI 功能已关闭。请在 设置 → AI 功能 中开启"}
        if not config.semantic_compile_enabled:
            return {"success": False, "message": "语义抽取已关闭。请在 设置 → AI 功能 中开启"}
        workspace, err = self._require_workspace()
        if err:
            return err
        paths = self._all_note_paths()
        started = self._start_task(
            self._COMPILE_JOB_ID,
            self._run_full_compile,
            args=(workspace, paths),
            kind="semantic_compile",
            label="全库语义编译",
        )
        if not started:
            return {
                "success": True,
                "status": "running",
                "message": "全库语义编译正在进行",
                "job": job_status.get_job(self._COMPILE_JOB_ID),
            }
        return {
            "success": True,
            "status": "started",
            "total_documents": len(paths),
            "job": job_status.get_job(self._COMPILE_JOB_ID),
        }

    def _run_full_compile(self, workspace: str, paths: list[Path]) -> None:
        from sidecar.semantic.compiler import run_full_compile

        def progress(progress_value: float, message: str, metadata: dict) -> None:
            self._send_job_update(self._COMPILE_JOB_ID, progress=progress_value, message=message, metadata=metadata)

        def done(message: str, metadata: dict) -> None:
            self._send_job_update(
                self._COMPILE_JOB_ID, progress=1, status="complete", message=message, metadata=metadata
            )

        run_full_compile(workspace, paths, progress_cb=progress, done_cb=done)

    def _get_compile_status(self, _params):
        return {
            "success": True,
            "job": job_status.get_job(self._COMPILE_JOB_ID),
            "total_documents": len(self._all_note_paths()),
        }

    def _semantic_list(self, store: SemanticStore, tab: str, params: dict, min_confidence: float | None = None):
        limit, offset = self._page(params)
        query = str(params.get("query", "") or "").strip()
        status = str(params.get("status", "active") or "active")
        return list_semantic_objects(
            store,
            tab,
            query=query,
            status=status,
            limit=limit,
            offset=offset,
            min_confidence=min_confidence,
        )

    def _get_detail(self, params):
        kind = str(params.get("kind", "") or "")
        object_id = str(params.get("id", "") or "")
        if kind not in {"concept", "entity"} or not object_id:
            return {"success": False, "message": "参数不完整"}
        store = self._store()
        if store is None or not store.path.exists():
            return {"success": False, "message": "语义数据库不存在"}
        from sidecar.semantic.detail import build_object_detail

        return build_object_detail(store, kind, object_id)

    def _get_note_semantic_context(self, params):
        path = str(params.get("path", "") or "").replace("\\", "/")
        store = self._store()
        if not path or store is None or not store.path.exists():
            return {"success": True, "entities": [], "concepts": [], "relations": []}
        return note_semantic_context(store, path)

    def _add_entity_alias(self, params):
        entity_id = str(params.get("id", "") or "")
        alias = str(params.get("alias", "") or "")
        store = self._store()
        if not entity_id or store is None or not store.path.exists():
            return {"success": False, "message": "参数不完整或语义数据库不存在"}
        try:
            item = store.add_entity_alias(entity_id, alias)
        except ValueError as exc:
            return {"success": False, "message": str(exc)}
        return {"success": item is not None, "item": item}

    def _get_topic_wiki_page(self, params):
        topic = str(params.get("topic", "") or "").strip()
        store = self._store()
        if not topic or store is None:
            return {"success": False, "message": "主题不能为空或未设置工作区"}
        from sidecar.semantic.wiki import build_topic_wiki_page

        page = build_topic_wiki_page(store, topic)
        return {
            "success": True,
            "topic": topic,
            "content": page["content"],
            "target": str(page["target"].relative_to(store.workspace)),
        }

    def _get_object_wiki_page(self, params):
        kind, object_id = str(params.get("kind", "")), str(params.get("id", ""))
        store = self._store()
        if kind not in {"entity", "concept"} or not object_id or store is None:
            return {"success": False, "message": "参数不完整"}
        from sidecar.semantic.object_wiki import build_object_page

        try:
            page = build_object_page(store, kind, object_id)
        except ValueError as exc:
            return {"success": False, "message": str(exc)}
        return {"success": True, "content": page["content"], "target": str(page["target"].relative_to(store.workspace))}

    def _publish_object_wiki_page(self, params):
        kind, object_id = str(params.get("kind", "")), str(params.get("id", ""))
        store = self._store()
        if kind not in {"entity", "concept"} or not object_id or store is None:
            return {"success": False, "message": "参数不完整"}
        from sidecar.semantic.object_wiki import materialize_object_collection

        try:
            target = materialize_object_collection(store, kind)
        except (OSError, ValueError) as exc:
            return {"success": False, "message": str(exc)}
        return {
            "success": True,
            "path": str(target.relative_to(store.workspace)),
            "aggregate": True,
        }

    def _publish_topic_wiki_page(self, params):
        topic = str(params.get("topic", "") or "").strip()
        store = self._store()
        if not topic or store is None:
            return {"success": False, "message": "主题不能为空或未设置工作区"}
        from sidecar.semantic.wiki import materialize_topic_wiki_page

        try:
            target = materialize_topic_wiki_page(store, topic)
        except OSError as exc:
            return {"success": False, "message": f"语义页发布失败：{exc}"}
        try:
            from sidecar.wiki_utils import sync_semantic_links

            wiki_links = sync_semantic_links()
        except Exception:
            wiki_links = None
        return {
            "success": True,
            "topic": topic,
            "path": str(target.relative_to(store.workspace)),
            "wiki_links": wiki_links,
        }

    def _review_entity_quality(self, params):
        issue_id = str(params.get("id", "") or "")
        status = str(params.get("status", "reviewed") or "reviewed")
        if not issue_id or status not in {"pending", "reviewed"}:
            return {"success": False, "message": "参数不完整"}
        store = self._store()
        if store is None or not store.path.exists():
            return {"success": False, "message": "语义数据库不存在"}
        from sidecar.semantic.quality import collect_quality_issues

        issue = next((item for item in collect_quality_issues(store) if item["id"] == issue_id), None)
        if issue is None:
            return {"success": False, "message": "质量问题已失效，请刷新后重试"}
        payload = json.dumps(issue, ensure_ascii=False, sort_keys=True)
        with store.connect() as conn:
            before_row = conn.execute("SELECT * FROM review_queue WHERE id = ?", (issue_id,)).fetchone()
            conn.execute(
                """INSERT INTO review_queue(id, item_kind, payload_json, reason, status, created_at)
                   VALUES(?, 'entity_quality', ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json,
                                                reason = excluded.reason, status = excluded.status""",
                (issue_id, payload, issue["reason"], status, store._now()),
            )
            SemanticStore._audit(
                conn,
                action="review_quality" if status == "reviewed" else "restore_quality",
                object_kind="entity_quality",
                object_id=issue_id,
                before=dict(before_row) if before_row else {},
                after={
                    "status": status,
                    "rule": issue["rule"],
                    "entity_id": issue["entity_id"],
                    "fingerprint": issue["fingerprint"],
                },
            )
        return {"success": True, "id": issue_id, "status": status}

    def _enqueue_entity_quality(self, params):
        issue_id = str(params.get("id", "") or "")
        store = self._store()
        if not issue_id or store is None or not store.path.exists():
            return {"success": False, "message": "参数不完整或语义数据库不存在"}
        from sidecar.semantic.quality import collect_quality_issues

        issue = next((item for item in collect_quality_issues(store) if item["id"] == issue_id), None)
        if issue is None:
            return {"success": False, "message": "质量问题已失效，请刷新后重试"}
        payload = json.dumps(issue, ensure_ascii=False, sort_keys=True)
        with store.connect() as conn:
            existing = conn.execute("SELECT * FROM review_queue WHERE id = ?", (issue_id,)).fetchone()
            conn.execute(
                """INSERT INTO review_queue(id, item_kind, payload_json, reason, status, created_at)
                   VALUES(?, 'entity_quality', ?, ?, 'pending', ?)
                   ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json,
                                                reason = excluded.reason, status = 'pending'""",
                (issue_id, payload, issue["reason"], store._now()),
            )
            SemanticStore._audit(
                conn,
                action="enqueue_quality",
                object_kind="entity_quality",
                object_id=issue_id,
                before=dict(existing) if existing else {},
                after={
                    "status": "pending",
                    "rule": issue["rule"],
                    "entity_id": issue["entity_id"],
                    "fingerprint": issue["fingerprint"],
                },
            )
        return {"success": True, "id": issue_id}

    def _enqueue_cross_kind_merges(self, params):
        """一次性把全部同名双表（实体↔概念）候选取样入队 Inbox，供人工合并。"""
        store = self._store()
        if store is None or not store.path.exists():
            return {"success": False, "message": "语义数据库不存在"}
        from sidecar.semantic.quality import collect_quality_issues

        count = 0
        for issue in collect_quality_issues(store):
            if issue["rule"] != "cross_kind_duplicate" or issue["status"] != "pending":
                continue
            payload = json.dumps(issue, ensure_ascii=False, sort_keys=True)
            with store.connect() as conn:
                conn.execute(
                    """INSERT INTO review_queue(id, item_kind, payload_json, reason, status, created_at)
                       VALUES(?, 'entity_quality', ?, ?, 'pending', ?)
                       ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json,
                                                     reason = excluded.reason, status = 'pending'""",
                    (issue["id"], payload, issue["reason"], store._now()),
                )
            count += 1
        return {"success": True, "count": count, "message": f"已将 {count} 组同名双表候选加入 Inbox"}

    def _resolve_cross_kind_merges(self, params):
        """用 LLM 批处理裁决 Inbox 中的同名双表候选并自动执行。"""
        store = self._store()
        if store is None or not store.path.exists():
            return {"success": False, "message": "语义数据库不存在"}
        from sidecar.semantic.cross_kind_resolver import resolve_cross_kind_merges

        dry_run = params.get("dry_run") is True
        return resolve_cross_kind_merges(store, dry_run=dry_run)

    def _get_entity_merge_preview(self, params):
        source_id = str(params.get("source_id", "") or "")
        target_id = str(params.get("target_id", "") or "")
        store = self._store()
        if not source_id or not target_id or source_id == target_id or store is None or not store.path.exists():
            return {"success": False, "message": "请选择两个不同的对象"}
        with store.connect() as conn:
            from sidecar.semantic.entity_merge import _KIND_ALIAS_COLUMN, _KIND_ALIASES, _locate

            source = _locate(conn, source_id)
            target = _locate(conn, target_id)
            if source is None or target is None:
                return {"success": False, "message": "对象不存在"}
            objects = {source["id"]: source, target["id"]: target}
            impact = {}
            for obj_id in (source_id, target_id):
                kind = objects[obj_id]["kind"]
                impact[obj_id] = {
                    "mentions": conn.execute(
                        "SELECT count(*) FROM semantic_mentions WHERE object_kind = ? AND object_id = ?",
                        (kind, obj_id),
                    ).fetchone()[0],
                    "aliases": [
                        row["alias"]
                        for row in conn.execute(
                            f"SELECT alias FROM {_KIND_ALIASES[kind]} WHERE {_KIND_ALIAS_COLUMN[kind]} = ? ORDER BY alias",
                            (obj_id,),
                        )
                    ],
                    "relations": conn.execute(
                        "SELECT count(*) FROM relations WHERE source_id = ? OR target_id = ?", (obj_id, obj_id)
                    ).fetchone()[0],
                }
        return {
            "success": True,
            "source": source,
            "target": target,
            "impact": impact,
            "message": "这是只读影响预览；确认前不会修改任何对象、证据或 Notes。",
        }

    def _merge_entities(self, params):
        source_id = str(params.get("source_id", "") or "")
        target_id = str(params.get("target_id", "") or "")
        if params.get("confirmed") is not True:
            return {"success": False, "message": "需要明确确认后才能合并实体"}
        store = self._store()
        if not source_id or not target_id or source_id == target_id or store is None or not store.path.exists():
            return {"success": False, "message": "请选择两个不同的实体"}
        from sidecar.semantic.entity_merge import merge_entities

        return merge_entities(store, source_id, target_id)

    def _retry_semantic_materialize(self, params):
        kind = str(params.get("target_kind") or params.get("kind") or "").strip()
        target_id = str(params.get("target_id") or params.get("id") or "").strip()
        workspace = self.config.workspace_path
        if not workspace or not kind:
            return {"success": False, "message": "参数不完整或未设置工作区"}
        from sidecar.semantic_materialize_failures import (
            clear_semantic_materialize_failure,
            find_semantic_materialize_failure,
        )

        entry = find_semantic_materialize_failure(kind, target_id, workspace=workspace)
        if entry is None:
            return {"success": False, "message": "未找到该物化失败记录"}
        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            if kind in {"entity_collection", "concept_collection"}:
                from sidecar.semantic.object_wiki import materialize_object_collection

                default_kind = "entity" if kind == "entity_collection" else "concept"
                materialize_object_collection(store, target_id or default_kind)
            elif kind == "topic":
                from sidecar.semantic.topic_state import materialize_topic_state

                materialize_topic_state(store, target_id)
            elif kind == "topic_wiki":
                from sidecar.semantic.wiki import materialize_topic_wiki_page

                materialize_topic_wiki_page(store, target_id)
            elif kind in {"relations", "inputs"}:
                from sidecar.semantic.materializer import materialize_documents

                doc_ids = {str(x) for x in entry.get("document_ids") or [] if str(x)}
                topics = {str(x) for x in entry.get("topics") or [] if str(x)}
                if not doc_ids and not topics:
                    return {"success": False, "message": "缺少可重试的文档或主题范围"}
                result = materialize_documents(store, doc_ids, affected_topics=topics)
                if result.get("failures"):
                    first = result["failures"][0]
                    return {"success": False, "message": f"重试物化仍失败：{first.get('error', '')}"}
            else:
                return {"success": False, "message": f"暂不支持重试该物化失败类型：{kind}"}
        except Exception as exc:
            return {"success": False, "message": f"重试物化失败：{exc}"}
        clear_semantic_materialize_failure(kind, target_id, workspace=workspace)
        return {"success": True, "message": "已重试物化"}

    def _dismiss_semantic_materialize_failure(self, params):
        kind = str(params.get("target_kind") or params.get("kind") or "").strip()
        target_id = str(params.get("target_id") or params.get("id") or "").strip()
        workspace = self.config.workspace_path
        if not workspace:
            return {"success": False, "message": "未设置工作区"}
        if not kind:
            return {"success": False, "message": "参数不完整"}
        from sidecar.semantic_materialize_failures import clear_semantic_materialize_failure

        clear_semantic_materialize_failure(kind, target_id, workspace=workspace)
        return {"success": True, "message": "已忽略该物化失败"}

    def register_routes(self, router):
        router.register("get_semantic_workbench", self._get_workbench)
        router.register("get_semantic_detail", self._get_detail)
        router.register("get_note_semantic_context", self._get_note_semantic_context, params_model=FilePathParams)
        router.register("get_semantic_compile_status", self._get_compile_status)
        router.register("get_semantic_changes", self._get_changes)
        router.register("get_topic_brief", self._get_topic_brief)
        router.register("generate_weekly_brief", self._generate_weekly_brief)
        router.register("start_semantic_full_compile", self._start_full_compile)
        router.register("review_semantic_entity_quality", self._review_entity_quality)
        router.register("enqueue_semantic_entity_quality", self._enqueue_entity_quality)
        router.register("enqueue_cross_kind_semantic_merges", self._enqueue_cross_kind_merges)
        router.register("resolve_cross_kind_merges", self._resolve_cross_kind_merges, slow=True)
        router.register("get_semantic_entity_merge_preview", self._get_entity_merge_preview)
        router.register("merge_semantic_entities", self._merge_entities, params_model=MergeSemanticEntitiesParams)
        router.register("add_semantic_entity_alias", self._add_entity_alias, params_model=EntityAliasParams)
        router.register("get_semantic_topic_wiki_page", self._get_topic_wiki_page)
        router.register("get_semantic_object_wiki_page", self._get_object_wiki_page)
        router.register("publish_semantic_object_wiki_page", self._publish_object_wiki_page)
        router.register("publish_semantic_topic_wiki_page", self._publish_topic_wiki_page)
        router.register("get_semantic_graph_data", self._get_semantic_graph_data)
        router.register("get_semantic_relation_types", self._get_relation_types)
        router.register("get_semantic_neighbors", self._get_semantic_neighbors)
        router.register("get_semantic_path", self._get_semantic_path)
        router.register("list_semantic_pending_relations", self._list_pending_relations)
        router.register(
            "update_semantic_relation_status", self._update_relation_status, params_model=SemanticRelationStatusParams
        )
        router.register(
            "retry_semantic_materialize", self._retry_semantic_materialize, params_model=SemanticMaterializeRetryParams
        )
        router.register(
            "dismiss_semantic_materialize_failure",
            self._dismiss_semantic_materialize_failure,
            params_model=SemanticMaterializeRetryParams,
        )
        from sidecar.rpc_schemas import RelationDigestParams

        router.register(
            "digest_semantic_relations", self._digest_relations, slow=True, params_model=RelationDigestParams
        )
        router.register("export_semantic_graph", self._export_semantic_graph)

    def _digest_relations(self, params):
        """手动触发一次关系整合消化（支持 dry_run 试算）。"""
        from config import config
        from sidecar.semantic.relation_digest import digest_relations

        params = params or {}
        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        dry_run = params.get("dry_run") is True
        raw_auto = params.get("auto_confirm")
        auto_confirm = bool(raw_auto) if raw_auto is not None else bool(config.relation_digest_enabled)
        summary = digest_relations(
            store,
            auto_confirm=auto_confirm,
            min_documents=int(config.relation_digest_min_documents),
            min_confidence=float(config.relation_digest_min_confidence),
            dry_run=dry_run,
            materialize=not dry_run,
        )
        return {"success": True, "dry_run": dry_run, "digest": summary}

    def _get_relation_types(self, _params):
        """固定 13 类语义关系定义（只读）。"""
        from sidecar.semantic.relation_types import describe_relation_types

        return {"success": True, "types": describe_relation_types()}

    def _get_semantic_neighbors(self, params):
        """一跳邻居（全部 13 类，pending 默认保留）。"""
        from sidecar.semantic.paths import get_neighbors

        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            return get_neighbors(
                store,
                object_id=str(params.get("object_id", "") or ""),
                relation_types=params.get("relation_types"),
                include_pending=bool(params.get("include_pending", True)),
                limit=params.get("limit", 100),
            )
        except Exception as e:
            return {"success": False, "message": f"邻居查询失败: {e}"}

    def _get_semantic_path(self, params):
        """两节点最短路（排除兜底与人工判定类关系）。"""
        from sidecar.semantic.paths import get_shortest_path

        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            return get_shortest_path(
                store,
                source_id=str(params.get("source_id", "") or ""),
                target_id=str(params.get("target_id", "") or ""),
                max_depth=params.get("max_depth", 5),
            )
        except Exception as e:
            return {"success": False, "message": f"路径查询失败: {e}"}

    def _list_pending_relations(self, params):
        """待确认关系列表（只读）。"""
        from sidecar.semantic.governance import list_pending_relations

        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            return list_pending_relations(
                store,
                limit=params.get("limit", 200),
                relation_types=params.get("relation_types"),
            )
        except Exception as e:
            return {"success": False, "message": f"待确认关系查询失败: {e}"}

    def _update_relation_status(self, params):
        """确认/驳回语义关系（active | rejected | pending）。"""
        from sidecar.semantic.governance import update_relation_status

        store = self._store()
        if store is None:
            return {"success": False, "message": "未设置工作区"}
        try:
            return update_relation_status(
                store,
                relation_id=str(params.get("relation_id", "") or ""),
                status=str(params.get("status", "") or ""),
            )
        except Exception as e:
            return {"success": False, "message": f"关系状态更新失败: {e}"}

    def _export_semantic_graph(self, params):
        """导出语义图谱快照（SVG 文本 / PNG base64）到工作区 graph-exports/。"""
        from sidecar.semantic.export import export_graph_snapshot

        workspace = self.config.workspace_path
        if not workspace:
            return {"success": False, "message": "工作区未设置"}
        try:
            return export_graph_snapshot(
                workspace,
                content=str(params.get("content", "") or ""),
                fmt=str(params.get("format", "svg") or "svg"),
                name=str(params.get("name", "") or ""),
            )
        except OSError as e:
            return {"success": False, "message": f"图谱导出失败: {e}"}

    def _get_semantic_graph_data(self, params):
        """语义关系星云图数据（只读）。"""
        from sidecar.semantic.graph_data import get_semantic_graph_data

        workspace = self.config.workspace_path
        try:
            return get_semantic_graph_data(
                workspace,
                scope=str(params.get("scope", "all") or "all"),
                filter_path=str(params.get("filter", "") or ""),
                limit=params.get("limit", 80),
                include_docs=bool(params.get("include_docs", False)),
                max_docs=params.get("max_docs", 60),
                center_id=str(params.get("center_id", "") or ""),
            )
        except Exception as e:
            return {"success": False, "message": f"语义图谱查询失败: {e}"}

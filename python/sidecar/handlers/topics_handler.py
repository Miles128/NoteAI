import threading
import time
from pathlib import Path

from config import config
from config.constants import ABSTRACT_FOLDER, TOPIC_SEP
from sidecar.cascade import (
    append_changelog,
    ensure_topic_folder,
)
from sidecar.handlers.base import BaseHandler
from sidecar.mixins.topics_3tier_mixin import Topics3TierMixin
from sidecar.rpc_schemas import (
    DeleteTopicParams,
    KeepNoteInTopicParams,
    ResolveTopicParams,
)
from sidecar.topics.folders import (
    delete_topic_folder as _delete_topic_folder_service,
)
from sidecar.topics.meta import build_topic_meta
from sidecar.topics.wiki_meta import (
    latest_note_mtime as _latest_note_mtime,
)
from sidecar.topics.wiki_meta import (
    parse_heading_comment as _parse_heading_comment,
)
from sidecar.topics.wiki_meta import (
    parse_topic_wiki_meta as _parse_topic_wiki_meta,
)
from sidecar.topics.wiki_meta import (
    read_topic_state as _read_topic_state,
)
from sidecar.wiki_utils import (
    create_topic as wiki_create_topic,
)
from sidecar.wiki_utils import (
    parse_wiki_headings,
    sync_wiki_with_files,
)
from utils.logger import logger
from utils.topic.assigner import (
    auto_assign_topic_for_file,
    load_pending,
    move_file_to_notes_topic_folder,
    save_pending,
    write_topic_to_file,
)
from utils.topic.manager import TopicManager
from utils.topic.stale import collect_stale_topics
from utils.wiki_store import (
    _deduplicate_files_in_wiki,
    _merge_duplicate_topics_in_wiki,
)

# 兼容 re-export：既有测试/调用方仍从本模块 import（PEP 484 冗余别名，ruff 不删）
parse_topic_wiki_meta = _parse_topic_wiki_meta
parse_heading_comment = _parse_heading_comment
read_topic_state = _read_topic_state
latest_note_mtime = _latest_note_mtime


class TopicsHandler(BaseHandler, Topics3TierMixin):
    _pending_maintenance_schedule_lock = threading.Lock()
    _pending_maintenance_last_scheduled: dict[str, float] = {}
    # 首页每分钟轮询一次 dashboard 都会请求维护；去重间隔必须大于轮询周期，
    # 否则维护任务会跟着轮询每分钟空跑一次。
    _pending_maintenance_interval_seconds = 300.0

    def _collect_stale_topics(self, workspace: str) -> list[str]:
        return collect_stale_topics(workspace)

    def _sync_wiki_with_folder_system(self, _params=None):
        try:
            return sync_wiki_with_files()
        except Exception as e:
            logger.warning(f"[topics_handler] sync WIKI with folder system failed: {e}\n")
            return {"success": False, "message": str(e)}

    def _get_topic_tree(self, params):
        return self._get_topic_tree_3tier(params)

    def _get_topic_tree_3tier(self, params):
        """三层主题树 + stale_topics（仅新增字段，既有结构不变）。"""
        result = super()._get_topic_tree_3tier(params)
        stale: list[str] = []
        workspace = config.workspace_path
        if workspace:
            try:
                stale = self._collect_stale_topics(workspace)
            except Exception as e:
                logger.warning(f"[topics_handler] stale topics scan failed: {e}\n")
        result["stale_topics"] = stale
        return result

    def _topic_meta(self, params):
        """主题可信度元数据（只读）：来源数/冲突待处理数/编译时间/是否过期。"""
        topic = str(params.get("topic") or "").strip()
        if not topic:
            return {"success": False, "message": "未指定主题"}
        workspace, err = self._require_workspace()
        if err:
            return err
        return build_topic_meta(topic, workspace)

    def _parse_wiki_headings(self):
        return parse_wiki_headings()

    def _create_topic(self, params):
        topic_name = params.get("name", "").strip()
        parent = params.get("parent", "").strip()
        if not topic_name:
            return {"success": False, "message": "主题名不能为空"}
        topic_full = TOPIC_SEP.join([parent, topic_name]) if parent else topic_name

        from sidecar.workspace_rules_validator import require_topic

        ok, err = require_topic(topic_full)
        if not ok:
            return {"success": False, "message": err}

        workspace, err = self._require_workspace()
        if err:
            return err

        result = wiki_create_topic(topic_full)
        if not result.get("success"):
            return result

        folder_result = ensure_topic_folder(topic_full)
        if folder_result.get("success"):
            append_changelog(f"创建主题: {topic_full}")

        assigned = 0
        ws = Path(workspace)
        for md_file in ws.rglob("*.md"):
            if md_file.name.startswith(".") or ABSTRACT_FOLDER in md_file.parts:
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                meta, _ = self._parse_frontmatter(text)
                if meta and meta.get("topic"):
                    continue
                result2 = auto_assign_topic_for_file(str(md_file))
                if result2 and result2.get("status") == "auto_assigned" and result2.get("topic") == topic_full:
                    assigned += 1
            except Exception:
                pass

        self._sync_wiki_with_folder_system()

        msg = f"主题「{topic_full}」创建成功"
        if assigned > 0:
            msg += f"，自动分配 {assigned} 个文件"

        return {"success": True, "message": msg, "topic": topic_full}

    def _delete_topic(self, params):
        topic_name = params.get("topic_name", "").strip()
        if not topic_name:
            return {"success": False, "message": "主题名不能为空"}
        workspace, err = self._require_workspace()
        if err:
            return err

        workspace_path = Path(workspace)
        try:
            moved_files = _delete_topic_folder_service(workspace_path, topic_name)
        except Exception as e:
            return {"success": False, "message": f"删除失败: {str(e)}"}

        try:
            sync_result = self._sync_wiki_with_folder_system()
            updated_count = sync_result.get("updated", 0) if sync_result.get("success") else 0
            return {
                "success": True,
                "message": f"已删除主题「{topic_name}」，{len(moved_files)} 个文件移至 Notes 根目录，更新 {updated_count} 个文件",
                "moved": len(moved_files),
                "updated": updated_count,
            }
        except Exception as e:
            return {"success": False, "message": f"删除失败: {str(e)}"}

    def _do_cascade_survey_update(self, topic):
        from sidecar.cascade_runner import run_cascade_survey_update

        run_cascade_survey_update(topic, send_response=self._send_response)

    def _get_all_pending(self, _params):
        workspace = config.workspace_path
        topic_options: list[str] = []
        maintenance_started = self.schedule_pending_maintenance() if workspace else False
        if workspace:
            try:
                topic_options = TopicManager.collect_topic_labels(workspace)
            except Exception:
                topic_options = []

        from sidecar.pending_items import collect_pending_items

        items = collect_pending_items(workspace)
        summary: dict[str, int] = {}
        for item in items:
            item_type = item.get("type", "other")
            summary[item_type] = summary.get(item_type, 0) + 1
        return {
            "items": items,
            "count": len(items),
            "summary": summary,
            "topic_options": topic_options,
            "auto_moved_count": 0,
            "auto_move_errors": [],
            "maintenance_started": maintenance_started,
        }

    def schedule_pending_maintenance(self, *, delay_seconds: float = 0.0) -> bool:
        """Start deduplicated Inbox maintenance without blocking snapshot reads.

        ``delay_seconds`` defers the heavy work off the startup path: dashboards
        request it 60s later so the first seconds of app life stay idle-cheap.
        """
        workspace = config.workspace_path
        if not workspace:
            return False
        root_key = str(Path(workspace).resolve())
        now = time.monotonic()
        with self._pending_maintenance_schedule_lock:
            elapsed = now - self._pending_maintenance_last_scheduled.get(root_key, float("-inf"))
            if elapsed < self._pending_maintenance_interval_seconds:
                return False
            start_task = getattr(self._server, "_start_task", None)
            if not callable(start_task):
                return False
            self._pending_maintenance_last_scheduled[root_key] = now

        def _launch() -> None:
            task_start = getattr(self._server, "_start_task", None)
            if not callable(task_start):
                return
            task_start(
                "pending_maintenance",
                self._run_pending_maintenance,
                kind="maintenance",
                label="Inbox maintenance",
            )

        if delay_seconds > 0:
            timer = threading.Timer(delay_seconds, _launch)
            timer.daemon = True
            timer.start()
        else:
            _launch()
        return True

    def _run_pending_maintenance(self) -> None:
        from sidecar.pending_automation import auto_resolve_pending
        from sidecar.pending_items import run_pending_cleanups_if_due

        workspace = config.workspace_path
        if not workspace:
            return
        cleaned = run_pending_cleanups_if_due(workspace)
        placement = self._apply_topic_placement_threshold({"skip_recent": True})
        ingest_handler = getattr(self._server, "_ingest_handler", None)
        automated = auto_resolve_pending(
            workspace,
            converter=self.file_converter,
            retry_ingest=getattr(ingest_handler, "ensure_running", None),
            send_response=self._send_response,
        )
        auto_count = sum(
            int(automated.get(key) or 0)
            for key in (
                "links",
                "topics",
                "topic_merge_resolved",
                "merge_groups",
                "lint_resolved",
                "entity_quality",
                "convert_retries",
                "cascade_retries",
                "survey_refreshes",
                "ingest_retries",
            )
        )
        if cleaned or placement.get("moved_count") or placement.get("errors") or auto_count:
            self._send_response(
                {
                    "id": "event",
                    "result": {"type": "workspace_files_changed", "source": "pending_maintenance"},
                }
            )

    def _resolve_topic(self, params):
        file_path = params.get("file_path", "")
        topic = params.get("topic", "").strip()
        if not file_path or not topic:
            return {"success": False, "message": "参数缺失"}

        from sidecar.workspace_rules_validator import require_topic

        ok, err = require_topic(topic)
        if not ok:
            return {"success": False, "message": err}

        full_path = self._resolve_path(file_path)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        full_path = Path(full_path)
        if not full_path.exists():
            return {"success": False, "message": "文件不存在"}

        result = write_topic_to_file(str(full_path), topic)
        if not result.get("success"):
            return result

        move_file_to_notes_topic_folder(str(full_path), topic)
        self._sync_wiki_with_folder_system()

        pending = load_pending()
        workspace = config.workspace_path
        try:
            rel_path = str(full_path.relative_to(workspace)) if full_path.is_relative_to(workspace) else str(full_path)
        except ValueError:
            rel_path = str(full_path)
        pending = [p for p in pending if p.get("file") != rel_path]
        save_pending(pending)

        self._start_task(f"cascade_{topic}_{full_path.stem}", self._do_cascade_survey_update, args=(topic,))

        return {"success": True, "message": f"已确认主题「{topic}」"}

    def _keep_note_in_topic(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        try:
            from sidecar.topic_placement import keep_note_in_current_topic

            return keep_note_in_current_topic(
                workspace,
                (params.get("file_path") or "").strip(),
                (params.get("current_topic") or "").strip(),
                (params.get("suggested_topic") or "").strip(),
            )
        except (OSError, ValueError) as exc:
            return {"success": False, "message": str(exc)}

    def _apply_topic_placement_threshold(self, _params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from sidecar.topic_placement import auto_move_misplaced_notes, auto_move_misplaced_notes_if_due

        try:
            if _params.get("skip_recent"):
                result = auto_move_misplaced_notes_if_due(workspace)
            else:
                result = auto_move_misplaced_notes(workspace)
        except Exception as exc:
            logger.exception("[topics_handler] auto topic placement failed")
            return {
                "success": False,
                "message": str(exc),
                "moved": [],
                "moved_count": 0,
                "errors": [{"message": str(exc)}],
            }
        moves = result.get("moved") or []
        affected_topics = {
            str(topic) for move in moves for topic in (move.get("current_topic"), move.get("suggested_topic")) if topic
        }
        for topic in affected_topics:
            self._start_task(f"cascade_topic_move_{topic}", self._do_cascade_survey_update, args=(topic,))
        result["moved_count"] = len(moves)
        return result

    def _suggest_topic_merge_names(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from utils.topic.merge import suggest_merged_topic_names

        return suggest_merged_topic_names(workspace, [str(topic) for topic in (params.get("topics") or [])])

    def _merge_similar_topics(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from utils.topic.merge import merge_topics

        result = merge_topics(
            workspace,
            [str(topic) for topic in (params.get("topics") or [])],
            str(params.get("new_topic") or "").strip(),
        )
        if result.get("success"):
            topic = result.get("new_topic")
            self._start_task(f"cascade_topic_merge_{topic}", self._do_cascade_survey_update, args=(topic,))
        return result

    def _preview_topic_merge(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        from utils.topic.merge import preview_topic_merge

        return preview_topic_merge(
            workspace,
            [str(topic) for topic in (params.get("topics") or [])],
            str(params.get("new_topic") or "").strip(),
        )

    def _merge_duplicate_topics(self, _params):
        merged = _merge_duplicate_topics_in_wiki()
        deduped = _deduplicate_files_in_wiki()
        return {"success": True, "merged_topics": merged, "deduplicated_files": deduped}

    def register_routes(self, router):
        router.register("get_topic_tree", self._get_topic_tree)
        router.register("topic_meta", self._topic_meta)
        router.register("create_topic", self._create_topic)
        router.register("delete_topic", self._delete_topic, params_model=DeleteTopicParams)
        router.register("resolve_topic", self._resolve_topic, params_model=ResolveTopicParams)
        router.register("keep_note_in_topic", self._keep_note_in_topic, params_model=KeepNoteInTopicParams)
        router.register("apply_topic_placement_threshold", self._apply_topic_placement_threshold)
        router.register("suggest_topic_merge_names", self._suggest_topic_merge_names, slow=True)
        router.register("merge_similar_topics", self._merge_similar_topics)
        router.register("preview_topic_merge", self._preview_topic_merge)
        router.register("get_all_pending", self._get_all_pending)
        router.register("merge_duplicate_topics", self._merge_duplicate_topics)

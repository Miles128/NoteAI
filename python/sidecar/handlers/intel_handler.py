from pathlib import Path

from sidecar.handlers.base import BaseHandler
from sidecar.rpc_schemas import LlmRewriteApplyParams
from utils.atomic_write import atomic_write_text


class IntelHandler(BaseHandler):
    def _llm_rewrite_stream(self, params):
        from config import config
        from utils.llm_utils import APIConfigError, rewrite_with_llm_stream

        if not config.ai_enabled:
            return {"success": False, "message": "AI 功能已关闭。请在 设置 → AI 功能 中开启"}
        if not config.ai_writing_enabled:
            return {"success": False, "message": "AI 改写已关闭。请在 设置 → AI 功能 中开启"}

        file_path = params.get("file_path", "")
        if not file_path:
            return {"success": False, "message": "未指定文件"}

        workspace, err = self._require_workspace()
        if err:
            return err

        full_path = self._resolve_path(file_path)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        full_path = Path(full_path)
        if not full_path.exists():
            return {"success": False, "message": "文件不存在"}

        try:
            content = full_path.read_text(encoding="utf-8")
            fm, body = self._parse_frontmatter(content)

            def on_chunk(token):
                self._send_response(
                    {
                        "id": "event",
                        "result": {
                            "type": "rewrite_chunk",
                            "file_path": file_path,
                            "token": token,
                        },
                    }
                )

            rewritten = rewrite_with_llm_stream(body, chunk_callback=on_chunk)

            self._send_response(
                {
                    "id": "event",
                    "result": {
                        "type": "rewrite_done",
                        "file_path": file_path,
                        "success": True,
                        "rewritten_text": rewritten,
                    },
                }
            )
            return {"success": True, "message": "改写完成"}
        except APIConfigError as e:
            self._send_response(
                {
                    "id": "event",
                    "result": {
                        "type": "rewrite_done",
                        "file_path": file_path,
                        "success": False,
                        "message": str(e),
                    },
                }
            )
            return {"success": False, "message": str(e)}
        except Exception as e:
            self._send_response(
                {
                    "id": "event",
                    "result": {
                        "type": "rewrite_done",
                        "file_path": file_path,
                        "success": False,
                        "message": f"改写失败: {str(e)}",
                    },
                }
            )
            return {"success": False, "message": f"改写失败: {str(e)}"}

    def _llm_rewrite_apply(self, params):
        file_path = params.get("file_path", "")
        rewritten_text = params.get("rewritten_text", "")
        if not file_path:
            return {"success": False, "message": "未指定文件"}
        if not rewritten_text:
            return {"success": False, "message": "无改写内容"}

        workspace, err = self._require_workspace()
        if err:
            return err

        full_path = self._resolve_path(file_path)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        full_path = Path(full_path)
        if not full_path.exists():
            return {"success": False, "message": "文件不存在"}

        try:
            original = full_path.read_text(encoding="utf-8")
            from utils.text_utils import parse_frontmatter, write_frontmatter

            fm, _ = parse_frontmatter(original)
            _, rewritten_body = parse_frontmatter(rewritten_text)
            meta = fm if isinstance(fm, dict) and fm else None
            final_text = write_frontmatter(meta, rewritten_body)
            atomic_write_text(full_path, final_text)
            return {"success": True, "message": "已保存", "content": final_text}
        except Exception as e:
            return {"success": False, "message": f"保存失败: {str(e)}"}

    def _search_files(self, params):
        query = params.get("query", "").strip()
        topic_filter = (params.get("topic") or "").strip()
        tag_filter = (params.get("tag") or "").strip()
        if not query:
            return {"success": True, "results": [], "query": "", "count": 0}

        workspace, err = self._require_workspace()
        if err:
            return err

        workspace_path = Path(workspace)
        if not workspace_path.exists():
            return {"success": False, "message": "工作区不存在"}

        from utils.fulltext_index import fulltext_index
        from utils.text_utils import parse_frontmatter as sidecar_parse_fm

        raw_results = fulltext_index.search(query)
        results = []
        for item in raw_results:
            try:
                fpath = workspace_path / item["path"]
                text = fpath.read_text(encoding="utf-8")
            except Exception:
                continue

            fm, _ = sidecar_parse_fm(text)
            fm = fm or {}
            file_topic = fm.get("topic", "")
            if isinstance(file_topic, list):
                file_topic = file_topic[0] if file_topic else ""
            file_topic = str(file_topic or "").strip()
            if topic_filter and topic_filter not in file_topic:
                continue
            raw_tags = fm.get("tags", [])
            tags: list[str] = []
            if isinstance(raw_tags, list):
                tags = [str(t).strip() for t in raw_tags if t]
            elif isinstance(raw_tags, str) and raw_tags.strip():
                tags = [raw_tags.strip()]
            if tag_filter and tag_filter not in tags:
                continue

            title = Path(item["path"]).stem
            for line in text.split("\n"):
                stripped = line.strip()
                if stripped.startswith("# ") and not stripped.startswith("## "):
                    title = stripped[2:].strip()
                    break

            results.append(
                {
                    "path": item["path"],
                    "title": title,
                    "snippet": item.get("snippet", ""),
                    "name": Path(item["path"]).name,
                    "matches": item.get("score", 0),
                    "topic": file_topic,
                    "tags": tags,
                }
            )

        return {
            "success": True,
            "results": results,
            "query": query,
            "count": len(results),
            "filters": {"topic": topic_filter, "tag": tag_filter},
        }

    def register_routes(self, router):
        router.register("llm_rewrite_stream", self._llm_rewrite_stream, slow=True)
        router.register("llm_rewrite_apply", self._llm_rewrite_apply, params_model=LlmRewriteApplyParams)
        router.register("search_files", self._search_files)

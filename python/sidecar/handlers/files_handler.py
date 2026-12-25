import base64
import importlib
import platform
import shutil
import subprocess
from pathlib import Path

from config.settings import ABSTRACT_FOLDER, NOTES_FOLDER, RAW_FOLDER
from sidecar.handlers.base import BaseHandler
from sidecar.rpc_schemas import (
    CreateNoteFromDraftParams,
    FilePathParams,
    MoveFileParams,
    SaveFileContentParams,
)
from utils.atomic_write import atomic_write_text
from utils.logger import logger
from utils.topic.assigner import sync_wiki_with_files

_MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MiB


class FilesHandler(BaseHandler):
    PREVIEW_LARGE_RAW_UTF8_THRESHOLD = 512 * 1024
    RAW_SLICE_EXTENSIONS = frozenset({".md", ".markdown", ".txt"})
    RAW_SLICE_MAX = 786_432

    def _resolved_preview_full_path(self, params):
        path = params.get("path", "")
        full_path = self._resolve_path(path)
        if not full_path:
            full_path = self._find_file_by_name(path)
        if not full_path:
            return None
        if not Path(full_path).exists():
            alt = self._find_file_by_name(path)
            if alt:
                full_path = alt
        return full_path if Path(full_path).exists() else None

    def _head_looks_utf8(self, blob: bytes) -> bool:
        if not blob:
            return True
        try:
            blob.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return True

    def _get_file_preview(self, params):
        full_path = self._resolved_preview_full_path(params)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        resolved = Path(full_path)
        ext = resolved.suffix.lower()
        if ext in self.RAW_SLICE_EXTENSIONS:
            sz = resolved.stat().st_size
            take = min(8192, sz)
            header = resolved.read_bytes()[:take] if take else b""
            if (
                not bool(params.get("force_semantic_preview"))
                and sz > self.PREVIEW_LARGE_RAW_UTF8_THRESHOLD
                and self._head_looks_utf8(header)
            ):
                return {
                    "success": True,
                    "type": "markdown" if ext != ".txt" else "text",
                    "preview_delivery": "raw_slices",
                    "file_name": resolved.name,
                    "file_size": sz,
                    "total_byte_size": sz,
                    "transport_hint": "raw_utf8",
                }

        return self.file_previewer.get_preview_data(full_path)

    def _read_preview_raw_slice(self, params):
        full_path = self._resolved_preview_full_path(params)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        resolved = Path(full_path)
        ext = resolved.suffix.lower()
        if ext not in self.RAW_SLICE_EXTENSIONS:
            return {"success": False, "message": "不支持对该类型分页读取"}

        offset = params.get("byte_offset", 0)
        byte_limit = params.get("byte_limit", 392_192)
        try:
            offset = max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        try:
            limit_req = max(1, int(byte_limit))
        except (TypeError, ValueError):
            limit_req = 392_192
        limit_req = min(limit_req, self.RAW_SLICE_MAX)

        sz = resolved.stat().st_size
        offset = min(offset, sz)
        remaining = sz - offset
        read_len = min(limit_req, remaining)
        with resolved.open("rb") as fh:
            fh.seek(offset)
            blob = fh.read(read_len)
        next_off = offset + len(blob)

        return {
            "success": True,
            "chunk_b64": base64.b64encode(blob).decode("ascii"),
            "total_byte_size": sz,
            "byte_offset_start": offset,
            "next_byte_offset": next_off,
            "done": next_off >= sz,
        }

    def _save_file_content(self, params):
        path = params.get("path", "")
        full_path = self._resolve_path(path)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        content = params.get("content", "")
        fm_patch = params.get("frontmatter_patch")
        applied_tags: list[str] | None = None
        try:
            full = Path(full_path)
            rel_path = ""
            workspace = self.config.workspace_path
            if workspace:
                try:
                    rel_path = str(full.relative_to(Path(workspace)))
                except ValueError:
                    rel_path = str(full_path)
            # Protect runtime/system directories from being overwritten by file saves.
            if rel_path:
                protected_roots = {".noteai", ".ai_memory", ".git", ".trash", "trash"}
                first_part = Path(rel_path).parts[0].lower()
                if first_part in protected_roots:
                    return {"success": False, "message": "不能保存到系统或运行时目录"}

            if fm_patch is not None:
                # 仅允许 tags 列表补丁：读磁盘最新正文合并 frontmatter，防任意 YAML/正文注入与覆盖并发编辑
                if not isinstance(fm_patch, dict) or set(fm_patch.keys()) != {"tags"}:
                    return {"success": False, "message": "frontmatter_patch 当前仅支持 tags 字段"}
                if not full.suffix.lower().endswith(".md"):
                    return {"success": False, "message": "仅 Markdown 文件支持 tags 属性更新"}
                raw_tags = fm_patch.get("tags")
                if not isinstance(raw_tags, list):
                    return {"success": False, "message": "tags 必须是字符串列表"}
                clean_tags: list[str] = []
                for item in raw_tags:
                    if not isinstance(item, str):
                        return {"success": False, "message": "tags 必须是字符串列表"}
                    t = item.strip().lstrip("#").strip()
                    if not t:
                        continue
                    if len(t) > 40 or "\n" in t or "\r" in t:
                        return {"success": False, "message": "单个标签需在 1–40 字之间且不含换行"}
                    if t not in clean_tags:
                        clean_tags.append(t)
                clean_tags = clean_tags[:20]

                from utils.text_utils import parse_frontmatter, write_frontmatter

                existing_text = full.read_text(encoding="utf-8") if full.exists() else ""
                meta, body = parse_frontmatter(existing_text)
                meta_dict = dict(meta) if isinstance(meta, dict) else {}
                meta_dict["tags"] = clean_tags
                content = write_frontmatter(meta_dict, body)
                applied_tags = clean_tags

            if len(content.encode("utf-8")) > _MAX_FILE_SIZE_BYTES:
                return {"success": False, "message": "文件内容超过最大限制"}

            atomic_write_text(full, content)
            if rel_path.lower().endswith(".md"):
                self._start_task(
                    f"suggest_links_{Path(rel_path).stem}",
                    self._do_suggest_links_for_file,
                    args=(rel_path,),
                )
            result: dict = {"success": True, "message": "文件已保存"}
            if applied_tags is not None:
                result["tags"] = applied_tags
            return result
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _do_suggest_links_for_file(self, rel_path: str) -> None:
        from utils.link_indexer import discover_cross_refs_for_file

        # 保存后走轻量启发式发现：快速产出待确认链接，不阻塞保存也不消耗 LLM；
        # 全库级 LLM 精判由后续手动交叉引用操作承担。
        discover_cross_refs_for_file(rel_path, use_llm=False)

    def _read_file_raw(self, params):
        path = params.get("path", "")
        workspace_override = str(params.get("workspace") or "").strip()
        if workspace_override:
            from sidecar.paths import resolve_path_in_workspace
            from sidecar.rag.knowledge_scope import resolve_allowed_workspace

            allowed = resolve_allowed_workspace(workspace_override)
            if not allowed:
                return {"success": False, "message": "知识库未授权"}
            full_path = resolve_path_in_workspace(allowed, path)
        else:
            full_path = self._resolve_path(path)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        try:
            full = Path(full_path)
            if full.exists() and full.stat().st_size > _MAX_FILE_SIZE_BYTES:
                return {"success": False, "message": "文件超过最大读取限制"}
            raw_bytes = full.read_bytes()
            return {
                "success": True,
                "content": base64.b64encode(raw_bytes).decode("utf-8"),
                "size": len(raw_bytes),
                "file_name": Path(full_path).name,
            }
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _reveal_in_finder(self, params):
        import shutil

        path = params.get("path", "")
        if not path:
            return {"success": False, "message": "路径不能为空"}

        resolved = self._resolve_path(path)
        if resolved is None:
            return {"success": False, "message": "路径不允许在工作区外"}
        resolved_path = Path(resolved)
        if not resolved_path.exists():
            return {"success": False, "message": "解析后的路径不存在"}

        # Reject paths with control characters or shell metacharacters that could confuse external commands.
        illegal_chars = '"&|<>%^'
        if any(ord(ch) < 32 for ch in resolved) or any(ch in resolved for ch in illegal_chars):
            return {"success": False, "message": "路径包含非法字符"}

        try:
            if platform.system() == "Darwin":
                cmd = shutil.which("open")
                if not cmd:
                    return {"success": False, "message": "系统未找到 open 命令"}
                # "--" prevents paths starting with "-" from being parsed as options.
                subprocess.Popen([cmd, "-R", "--", str(resolved_path)])
            elif platform.system() == "Windows":
                cmd = shutil.which("explorer")
                if not cmd:
                    return {"success": False, "message": "系统未找到 explorer 命令"}
                # Pass path as a separate argument; subprocess handles quoting safely.
                subprocess.Popen([cmd, "/select,", str(resolved_path)])
            else:
                cmd = shutil.which("xdg-open") or shutil.which("nautilus") or shutil.which("dolphin")
                if not cmd:
                    return {"success": False, "message": "系统未找到文件管理器命令"}
                parent = resolved_path.parent
                if not parent.exists():
                    return {"success": False, "message": "父目录不存在"}
                subprocess.Popen([cmd, str(parent)])
            return {"success": True}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _delete_file(self, params):
        path = params.get("path", "")
        if not path:
            return {"success": False, "message": "路径不能为空"}

        full_path = self._resolve_path(path)
        if not full_path:
            return {"success": False, "message": "路径无效"}
        full_path = Path(full_path)

        if not full_path.exists():
            return {"success": False, "message": "文件不存在"}

        if not full_path.is_file():
            return {"success": False, "message": "只能删除文件，不能删除目录"}

        workspace = self.config.workspace_path
        if workspace:
            ws_path = Path(workspace).resolve()
            resolved_path = full_path.resolve()
            try:
                rel = resolved_path.relative_to(ws_path)
            except ValueError:
                return {"success": False, "message": "只能删除工作区内的文件"}
            # 保护关键目录本身不被删除（虽然 is_file 已拦截目录，但保留边界校验）
            protected_roots = {NOTES_FOLDER, ABSTRACT_FOLDER, RAW_FOLDER, ".noteai", ".ai_memory"}
            if rel.parts and rel.parts[0] in protected_roots and len(rel.parts) <= 1:
                return {"success": False, "message": "不能删除工作区的核心目录"}
            if resolved_path == ws_path:
                return {"success": False, "message": "不能删除工作区根目录"}

        file_topic = None
        if full_path.suffix.lower() == ".md":
            try:
                text = full_path.read_text(encoding="utf-8")
                meta, _ = self._parse_frontmatter(text)
                if meta and isinstance(meta.get("topic"), str):
                    file_topic = meta["topic"].strip().strip("'\"")
            except Exception as e:
                logger.warning(f"[files_handler] reading file topic for deletion: {e}\n")

        try:
            send2trash = importlib.import_module("send2trash")
            send2trash.send2trash(str(full_path))

            if full_path.suffix.lower() == ".md":
                try:
                    sync_wiki_with_files()
                except Exception as e:
                    logger.warning(f"[files_handler] syncing WIKI after file deletion: {e}\n")

            if file_topic:
                self._start_task(f"cascade_update_{file_topic}", self._do_cascade_survey_update, args=(file_topic,))

            return {"success": True}
        except ImportError:
            return {
                "success": False,
                "message": "未安装 send2trash，无法安全删除文件。请运行: uv pip install send2trash",
            }
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _move_file(self, params):
        src_path = params.get("file_path", "")
        target_folder = params.get("target_folder", "")
        if not src_path or not target_folder:
            return {"success": False, "message": "源文件和目标文件夹不能为空"}

        src = self._resolve_path(src_path)
        dest_dir = self._resolve_path(target_folder)
        if not src or not dest_dir:
            return {"success": False, "message": "路径无效"}

        src = Path(src)
        dest_dir = Path(dest_dir)
        if not src.exists():
            return {"success": False, "message": "源文件不存在"}
        if not dest_dir.is_dir():
            return {"success": False, "message": "目标不是文件夹"}
        if src.resolve() == dest_dir.resolve():
            return {"success": False, "message": "不能移动到自身"}
        if src.is_dir():
            try:
                dest_dir.resolve().relative_to(src.resolve())
                return {"success": False, "message": "不能移动到子目录"}
            except ValueError:
                pass

        dest = dest_dir / src.name
        if dest.exists():
            return {"success": False, "message": "目标位置已存在同名文件"}

        try:
            shutil.move(str(src), str(dest))
            if src.suffix.lower() == ".md" or dest.suffix.lower() == ".md" or src.is_dir():
                try:
                    sync_wiki_with_files()
                except Exception as e:
                    logger.warning(f"[files_handler] syncing WIKI after move: {e}\n")
            workspace = self.config.workspace_path
            rel = str(dest.relative_to(Path(workspace))) if workspace else str(dest)
            return {"success": True, "path": rel, "message": "已移动"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _note_target_path(self, title: str, topic: str):
        from config.constants import TOPIC_SEP
        from config.settings import NOTES_FOLDER
        from sidecar.workspace_rules_validator import require_topic
        from utils.helpers import sanitize_filename

        if not title:
            return None, {"success": False, "message": "标题不能为空"}

        workspace, err = self._require_workspace()
        if err:
            return None, err

        if topic:
            ok, err = require_topic(topic)
            if not ok:
                return None, {"success": False, "message": err}

        ws = Path(workspace)
        notes_root = ws / NOTES_FOLDER
        if topic:
            parts = [p.strip() for p in topic.split(TOPIC_SEP) if p.strip()]
            target_dir = notes_root
            for part in parts:
                target_dir = target_dir / part
        else:
            target_dir = notes_root / "_未分类"

        target_dir.mkdir(parents=True, exist_ok=True)
        stem = sanitize_filename(title) or "未命名"
        candidate = target_dir / f"{stem}.md"
        if candidate.exists():
            n = 2
            while candidate.exists():
                candidate = target_dir / f"{stem}_{n}.md"
                n += 1
        return candidate, None

    def _create_note_from_draft(self, params):
        title = (params.get("title") or "").strip()
        topic = (params.get("topic") or "").strip()
        content = params.get("content")
        if content is None:
            return {"success": False, "message": "内容不能为空"}

        if params.get("archive_qa"):
            if not str(content).strip():
                return {"success": False, "message": "内容不能为空"}
            workspace, ws_err = self._require_workspace()
            if ws_err:
                return ws_err
            from sidecar.rag.qa_archive import QA_ARCHIVE_FOLDER_NAME, build_qa_archive_markdown
            from utils.helpers import sanitize_filename

            target_dir = Path(workspace) / NOTES_FOLDER / QA_ARCHIVE_FOLDER_NAME
            target_dir.mkdir(parents=True, exist_ok=True)
            stem = sanitize_filename(title or "知识问答记录") or "知识问答记录"
            candidate = target_dir / f"{stem}.md"
            n = 2
            while candidate.exists():
                candidate = target_dir / f"{stem}_{n}.md"
                n += 1
            try:
                atomic_write_text(candidate, build_qa_archive_markdown(str(content), params.get("qa_citations") or []))
            except OSError as e:
                return {"success": False, "message": f"保存问答笔记失败：{e}"}
            rel = str(candidate.relative_to(Path(workspace)))
            from sidecar.cascade import append_changelog

            append_changelog(f"保存问答笔记: {rel}")
            return {
                "success": True,
                "path": rel,
                "title": title or stem,
                "topic": "",
                "message": f"已保存到笔记 {rel}",
            }

        candidate, err = self._note_target_path(title, topic)
        if err:
            return err

        atomic_write_text(candidate, str(content))
        rel = str(candidate.relative_to(Path(self.config.workspace_path)))

        from sidecar.cascade import append_changelog

        append_changelog(f"新建笔记: {rel}" + (f"（{topic}）" if topic else ""))
        if rel.lower().endswith(".md"):
            self._start_task(
                f"suggest_links_{Path(rel).stem}",
                self._do_suggest_links_for_file,
                args=(rel,),
            )
        return {
            "success": True,
            "path": rel,
            "title": title,
            "topic": topic,
            "message": f"已创建 {rel}",
        }

    def register_routes(self, router):
        router.register("get_file_preview", self._get_file_preview, params_model=FilePathParams)
        router.register("read_preview_raw_slice", self._read_preview_raw_slice)
        router.register("save_file_content", self._save_file_content, params_model=SaveFileContentParams)
        router.register("create_note_from_draft", self._create_note_from_draft, params_model=CreateNoteFromDraftParams)
        router.register("read_file_raw", self._read_file_raw, params_model=FilePathParams)
        router.register("reveal_in_finder", self._reveal_in_finder, params_model=FilePathParams)
        router.register("delete_file", self._delete_file, params_model=FilePathParams)
        router.register("move_file", self._move_file, params_model=MoveFileParams)

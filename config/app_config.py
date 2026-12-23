import json
import logging
import os
import threading
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from utils.atomic_write import atomic_write_text
from utils.error_handler import log_exception

from .constants import (
    ABSTRACT_FOLDER,
    API_CONFIG_FILE,
    BOOKS_FOLDER,
    NOTES_FOLDER,
    PROJECT_CONFIG_PATH,
    RAG_INDEX_FOLDER,
    RAW_FOLDER,
    SYSTEM_APP_DATA_DIR,
    WORKSPACE_APP_FOLDER,
    WORKSPACE_STATE_FILE,
)
from .security import _restrict_file_permissions

_logger = logging.getLogger("NoteAI")


@dataclass
class AppConfig:
    NOTES_FOLDER: str = NOTES_FOLDER
    ABSTRACT_FOLDER: str = ABSTRACT_FOLDER
    RAW_FOLDER: str = RAW_FOLDER
    BOOKS_FOLDER: str = BOOKS_FOLDER
    WORKSPACE_APP_FOLDER: str = WORKSPACE_APP_FOLDER
    RAG_INDEX_FOLDER: str = RAG_INDEX_FOLDER

    api_key: str = ""
    api_base: str = "https://api.openai.com/v1"
    model_name: str = "gpt-4o"
    temperature: float = 0.7
    max_tokens: int = 32000
    disable_thinking: bool = True

    max_context_tokens: int = 128000

    workspace_path: str = ""
    log_path: str = str(SYSTEM_APP_DATA_DIR / "logs")

    timeout: int = 30

    theme: str = "light"
    theme_preference: str = "system"
    font_size: str = "small"
    sidebar_font_family: str = "system"
    preview_font_family: str = "system"
    typography: dict[str, Any] = field(default_factory=dict)

    auto_topic: bool = True
    # Minimum confidence used when a single LLM topic suggestion is eligible
    # for automatic filing. The model output is not calibrated, so 0.80 is a
    # conservative product default rather than a probability guarantee.
    topic_auto_assign_threshold: float = 0.80
    merge_preset: str = "balanced"
    merge_overrides: dict[str, Any] = field(default_factory=dict)
    ingest_auto_enabled: bool = True
    # 收件箱全自动：自动确认链接、按最高候选归档主题、重试转换/综述/入库失败。
    # 合并重复笔记与合并主题会删除或批量改写笔记，仍保留人工确认。
    pending_auto_enabled: bool = True
    semantic_compile_enabled: bool = True
    # AI 总开关：关闭后不再发起任何 LLM 请求，前端隐藏 AI 入口。
    ai_enabled: bool = True
    # AI 分项开关（仅在总开关开启时生效）。
    ai_chat_enabled: bool = True
    ai_writing_enabled: bool = True
    ai_compile_enabled: bool = True
    cli_agent_id: str = ""
    rag_enabled: bool = True
    rag_hyde_enabled: bool = True
    # 问答联网搜索：每次提问并行搜索公开网页，作为知识库之外的补充证据。
    rag_web_search_enabled: bool = True
    rag_hyde_threshold: float = 0.33
    rag_rerank_enabled: bool = True
    rag_rerank_skip_score: float = 0.75
    rag_dense_weight: float = 0.7
    rag_top_k: int = 5
    # 对象层 v2：结构化对象独立成「【结构化知识】」O 段，不再占用 [n] 原文编号。
    # 关闭后回退为把对象描述混入「【可引用原文】」的旧行为。
    rag_semantic_objects_v2: bool = True
    # 图谱扩展召回：用语义库一跳关系反查邻居对象所在文档，作为补充候选进候选池。
    # 默认关闭；需先编译语义库（schema 版本匹配）才会产生候选。
    rag_semantic_expand: bool = False
    # 关系路径：从命中对象出发的有界 2 跳类型化路径，只用于推理串联，不可引用。
    # 默认关闭；需先编译语义库（schema v7）才会产生路径。
    rag_relation_paths: bool = False
    # 主题全景：全局性提问时注入「主题 / 文档数 / 代表对象 / 已有综述」聚合段，
    # 确定性查询、无额外 LLM 调用；语义库缺失时自动跳过。
    rag_topic_overview: bool = True
    rag_error_cooldown_seconds: int = 180
    # ONNX 推理线程上限：0=自动（min(4, CPU 核数)），可设 2/4/8 省电优先。
    rag_onnx_threads: int = 0
    # LightRAG 可选召回：off 关闭 / chunks 仅块向量 / graph 块向量+图谱上下文。
    # 需 uv sync --extra lightrag，并用 scripts/lightrag_ingest.py 显式建库。
    rag_lightrag_mode: str = "off"
    locale: str = "zh-CN"
    # 界面精简（个性化）。
    ui_hide_statusbar: bool = False
    ui_hide_home_stats: bool = False
    # 启动时跑知识库巡检：会初始化 jieba 词典（约 80MB 常驻），默认关闭。
    startup_lint_enabled: bool = False

    def __post_init__(self):
        # Snapshot lock: only guards the __dict__ snapshot taken by
        # save_to_file/to_dict against concurrent mutation mid-iteration.
        # RLock (not Lock) because handlers legitimately hold the lock around
        # compound read-modify-write batches that call save()/save_to_file(),
        # which re-acquires it; a non-reentrant Lock would self-deadlock.
        # Plain attribute reads/writes elsewhere are atomic under CPython's
        # GIL and intentionally left unlocked.
        self._lock = threading.RLock()

    def is_workspace_set(self) -> bool:
        if not self.workspace_path:
            return False
        return Path(self.workspace_path).exists()

    def get_notes_folder(self) -> str:
        if not self.workspace_path:
            return ""
        return str(Path(self.workspace_path) / NOTES_FOLDER)

    def get_organized_folder(self) -> str:
        if not self.workspace_path:
            return ""
        return str(Path(self.workspace_path) / ABSTRACT_FOLDER)

    def get_raw_folder(self) -> str:
        if not self.workspace_path:
            return ""
        return str(Path(self.workspace_path) / RAW_FOLDER)

    def get_books_folder(self) -> str:
        if not self.workspace_path:
            return ""
        return str(Path(self.workspace_path) / BOOKS_FOLDER)

    def get_workspace_app_folder(self) -> str:
        if not self.workspace_path:
            return ""
        return str(Path(self.workspace_path) / WORKSPACE_APP_FOLDER)

    def get_rag_index_folder(self) -> str:
        if not self.workspace_path:
            return ""
        return str(Path(self.workspace_path) / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER)

    def setup_workspace_folders(self) -> tuple[bool, str]:
        if not self.workspace_path:
            return False, "工作文件夹路径未设置"

        try:
            workspace = Path(self.workspace_path)
            if not workspace.exists():
                return False, f"工作文件夹不存在: {self.workspace_path}"

            notes_folder = workspace / NOTES_FOLDER
            organized_folder = workspace / ABSTRACT_FOLDER
            raw_folder = workspace / RAW_FOLDER
            books_folder = workspace / BOOKS_FOLDER
            noteai_folder = workspace / WORKSPACE_APP_FOLDER

            notes_folder.mkdir(parents=True, exist_ok=True)
            organized_folder.mkdir(parents=True, exist_ok=True)
            raw_folder.mkdir(parents=True, exist_ok=True)
            books_folder.mkdir(parents=True, exist_ok=True)
            (noteai_folder / "logs").mkdir(parents=True, exist_ok=True)
            (noteai_folder / RAG_INDEX_FOLDER).mkdir(parents=True, exist_ok=True)

            from utils.workspace_log import migrate_legacy_logs

            migrate_legacy_logs(str(workspace))

            return True, f"工作文件夹已设置: {self.workspace_path}"
        except PermissionError:
            return False, "创建文件夹失败：没有写入权限"
        except Exception as e:
            return False, f"创建文件夹失败：{str(e)}"

    def validate_api_config(self) -> bool:
        from utils.helpers import validate_api_key

        if not validate_api_key(self.api_key):
            return False
        if not self.api_base or not self.api_base.strip():
            return False
        if not self.model_name or not self.model_name.strip():
            return False
        if not (0.0 <= self.temperature <= 2.0):
            return False
        if self.max_tokens < 100 or self.max_tokens > 128000:
            return False
        return True

    def validate_context_config(self) -> bool:
        if self.max_context_tokens < 1000 or self.max_context_tokens > 1000000:
            return False
        return True

    @classmethod
    def load_from_file(cls, config_path: str | None = None) -> "AppConfig":
        if config_path is None:
            config_path = PROJECT_CONFIG_PATH

        file_data = {}
        if os.path.exists(config_path):
            try:
                with open(config_path, encoding="utf-8") as f:
                    file_data = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError, PermissionError) as e:
                _logger.warning("加载配置失败: %s, 使用默认配置", e)
            except Exception as e:
                _logger.warning("加载配置时发生未知错误: %s, 使用默认配置", e)

        api_data = {}
        if os.path.exists(API_CONFIG_FILE):
            try:
                with open(API_CONFIG_FILE, encoding="utf-8") as f:
                    api_data = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError, PermissionError) as e:
                _logger.warning("加载API配置失败: %s", e)
            except Exception as e:
                _logger.warning("加载API配置时发生未知错误: %s", e)

        # Load the API key from NoteAI's encrypted application-data directory.
        # NOTEAI_API_KEY remains a read-only, higher-priority override below.
        try:
            from utils.keyring_store import load_api_key

            stored_key = load_api_key() or ""
        except Exception as e:
            _logger.warning("加载API key失败: %s", e)
            stored_key = ""
        if stored_key:
            api_data["api_key"] = stored_key

        workspace_default = ""
        try:
            if WORKSPACE_STATE_FILE.exists():
                state_data = json.loads(WORKSPACE_STATE_FILE.read_text(encoding="utf-8"))
                state_workspace = state_data.get("workspace_path", "")
                if state_workspace and Path(state_workspace).exists():
                    workspace_default = state_workspace
        except Exception as e:
            log_exception("[config] failed to load workspace state", e, level="debug", logger=_logger)
            workspace_default = ""

        env_mappings = {
            "api_key": ("NOTEAI_API_KEY", api_data.get("api_key", file_data.get("api_key", ""))),
            "api_base": (
                "NOTEAI_API_BASE",
                api_data.get("api_base", file_data.get("api_base", "https://api.openai.com/v1")),
            ),
            "model_name": ("NOTEAI_MODEL_NAME", api_data.get("model_name", file_data.get("model_name", "gpt-4"))),
            "temperature": ("NOTEAI_TEMPERATURE", api_data.get("temperature", file_data.get("temperature", 0.7))),
            "max_tokens": ("NOTEAI_MAX_TOKENS", api_data.get("max_tokens", file_data.get("max_tokens", 32000))),
            "max_context_tokens": (
                "NOTEAI_MAX_CONTEXT",
                api_data.get("max_context_tokens", file_data.get("max_context_tokens", 128000)),
            ),
            "workspace_path": ("NOTEAI_WORKSPACE_PATH", workspace_default),
        }

        _FLOAT_KEYS = {"temperature"}
        _INT_KEYS = {"max_tokens", "max_context_tokens"}

        def _coerce(key, raw, default):
            if key in _FLOAT_KEYS:
                try:
                    return float(raw)
                except (ValueError, TypeError):
                    return default
            if key in _INT_KEYS:
                try:
                    return int(float(raw))
                except (ValueError, TypeError):
                    return default
            return raw

        init_kwargs = {}
        for key, (env_var, config_default) in env_mappings.items():
            env_value = os.environ.get(env_var)
            # Treat empty env values as unset so config defaults are preserved.
            if env_value is not None and env_value != "":
                init_kwargs[key] = _coerce(key, env_value, config_default)
            else:
                init_kwargs[key] = config_default

        for key, value in file_data.items():
            if key == "workspace_path":
                continue
            if key not in init_kwargs or init_kwargs[key] == "":
                init_kwargs[key] = value

        valid_keys = {f.name for f in fields(cls)}
        init_kwargs = {k: v for k, v in init_kwargs.items() if k in valid_keys}

        # One-time purge: drop config.json keys that no longer map to fields,
        # so removed settings do not persist forever.
        stale_keys = set(file_data) - valid_keys
        if stale_keys and os.path.exists(config_path):
            try:
                with open(config_path, encoding="utf-8") as f:
                    data = json.load(f)
                data = {k: v for k, v in data.items() if k in valid_keys}
                atomic_write_text(config_path, json.dumps(data, ensure_ascii=False, indent=2))
                _logger.info("配置清理: 移除 %d 个失效键", len(stale_keys))
            except Exception as e:
                _logger.warning("配置清理失败: %s", e)

        return cls(**init_kwargs)

    def save_to_file(self, config_path: str | None = None) -> tuple[bool, str]:
        if not config_path:
            config_path = PROJECT_CONFIG_PATH

        # Do not mutate os.environ on save. Environment variables are an external
        # configuration source and should remain read-only for the running process.

        api_fields = {
            "api_key",
            "api_base",
            "model_name",
            "temperature",
            "max_tokens",
            "max_context_tokens",
            "disable_thinking",
        }
        runtime_fields = {"workspace_path"}
        _skip_keys = {"_lock"}

        with self._lock:
            snapshot = dict(self.__dict__)

        try:
            Path(config_path).parent.mkdir(parents=True, exist_ok=True)

            non_api_config = {
                k: v
                for k, v in snapshot.items()
                if k not in api_fields and k not in runtime_fields and k not in _skip_keys
            }

            atomic_write_text(config_path, json.dumps(non_api_config, ensure_ascii=False, indent=2))

            _logger.info("配置已保存到: %s", config_path)
        except PermissionError:
            error_msg = "保存配置失败：没有写入权限"
            _logger.error(error_msg)
            return False, error_msg
        except Exception as e:
            error_msg = f"保存配置失败：{e}"
            _logger.error(error_msg)
            return False, error_msg

        api_save_ok = True
        try:
            SYSTEM_APP_DATA_DIR.mkdir(parents=True, exist_ok=True)

            api_config = {k: v for k, v in snapshot.items() if k in api_fields}
            if "api_key" in api_config and api_config["api_key"]:
                from utils.keyring_store import store_api_key

                if not store_api_key(api_config["api_key"]):
                    raise OSError("无法写入加密凭据文件")
                api_config.pop("api_key", None)

            if api_config:
                atomic_write_text(API_CONFIG_FILE, json.dumps(api_config, ensure_ascii=False, indent=2))

                _restrict_file_permissions(API_CONFIG_FILE)
            _logger.info("API配置已保存到: %s", API_CONFIG_FILE)
        except PermissionError:
            api_save_ok = False
            _logger.error("保存API配置到系统目录失败：没有写入权限")
        except Exception as e:
            api_save_ok = False
            _logger.error("保存API配置到系统目录失败: %s", e)

        if not api_save_ok:
            return True, "主配置已保存，但API配置保存失败"
        return True, "配置保存成功"

    def save(self, config_path: str | None = None) -> tuple[bool, str]:
        return self.save_to_file(config_path)

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            d = self.__dict__.copy()
            d.pop("_lock", None)
            return d


config = AppConfig.load_from_file()

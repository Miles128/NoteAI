from pathlib import Path

from sidecar.handlers.base import BaseHandler
from sidecar.rag.rag_config import (
    DEFAULT_DENSE_WEIGHT,
    DEFAULT_HYDE_THRESHOLD,
    DEFAULT_RERANK_SKIP_SCORE,
    DEFAULT_TOP_K,
    MAX_TOP_K,
    MIN_TOP_K,
)
from utils.llm_utils import test_api_connection
from utils.logger import logger


class ConfigHandler(BaseHandler):
    def register_routes(self, router):
        router.register("get_api_config", self._get_api_config)
        router.register("save_api_config", self._save_api_config, slow=True)
        router.register("test_api_config", self._test_api_config, slow=True)
        router.register("get_ui_config", self._get_ui_config)
        router.register("save_ui_config", self._save_ui_config)
        router.register("get_project_rules", self._get_project_rules)
        router.register("save_project_rules", self._save_project_rules)
        router.register("get_workspace_rules", self._get_workspace_rules)
        router.register("save_workspace_rules", self._save_workspace_rules)
        router.register("needs_workspace_rules_setup", self._needs_workspace_rules_setup)

    def _get_api_config(self, params):
        api_key = self.config.api_key or ""
        if len(api_key) > 12:
            masked = api_key[:4] + "■■■■" + api_key[-4:]
        elif api_key:
            masked = "■■■■"
        else:
            masked = ""
        return {
            "api_key": masked,
            "api_key_configured": bool(self.config.api_key),
            "api_base": self.config.api_base,
            "model_name": self.config.model_name,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "max_context_tokens": self.config.max_context_tokens,
            "disable_thinking": self.config.disable_thinking,
        }

    def _save_api_config(self, params):
        api_key = params.get("api_key", "")
        api_base = str(params.get("api_base") or "").strip() or "https://api.deepseek.com"
        model_name = str(params.get("model_name") or "").strip() or "deepseek-flash"

        if "■■■■" in api_key:
            api_key = self.config.api_key

        if not api_key or not api_key.strip():
            return {"success": False, "message": "API Key 不能为空"}

        connected, conn_msg = test_api_connection(api_key, api_base, model_name)
        if not connected:
            return {"success": False, "message": conn_msg}

        # Apply all config changes under the config lock to keep the update atomic.
        with self.config._lock:
            self.config.api_key = api_key
            self.config.api_base = api_base
            self.config.model_name = model_name
            self.config.temperature = params.get("temperature", 0.7)
            self.config.max_tokens = params.get("max_tokens", 32000)
            self.config.max_context_tokens = params.get("max_context_tokens", 128000)
            self.config.disable_thinking = params.get("disable_thinking", True)

            save_ok, save_msg = self.config.save()
        if not save_ok:
            return {"success": False, "message": save_msg}
        return {"success": True, "message": f"配置已保存，{conn_msg}"}

    def _test_api_config(self, params):
        """仅测试 API 连通性，不落盘（首启引导 wizard / 设置页预校验用）。"""
        api_key = str(params.get("api_key") or "").strip()
        api_base = str(params.get("api_base") or "").strip() or "https://api.deepseek.com"
        model_name = str(params.get("model_name") or "").strip() or "deepseek-flash"
        if not api_key:
            return {"success": False, "connected": False, "message": "请先填写 API Key"}
        if "■■■■" in api_key:
            return {
                "success": False,
                "connected": False,
                "message": "已保存的 Key 为掩码形式，请输入完整 API Key 后测试",
            }
        try:
            connected, message = test_api_connection(api_key, api_base, model_name)
        except Exception as e:
            logger.error(f"[config_handler] test_api_config error: {e}")
            return {"success": False, "connected": False, "message": f"连接测试异常：{e}"}
        return {"success": connected, "connected": connected, "message": message}

    def _get_ui_config(self, params):
        return {
            "auto_topic": self.config.auto_topic,
            "topic_auto_assign_threshold": self.config.topic_auto_assign_threshold,
            "merge_preset": self.config.merge_preset,
            "merge_overrides": self.config.merge_overrides if isinstance(self.config.merge_overrides, dict) else {},
            "font_size": self.config.font_size,
            "sidebar_font_family": self.config.sidebar_font_family,
            "preview_font_family": self.config.preview_font_family,
            "typography": self.config.typography if isinstance(self.config.typography, dict) else {},
            "ingest_auto_enabled": self.config.ingest_auto_enabled,
            "semantic_compile_enabled": self.config.semantic_compile_enabled,
            "ai_enabled": self.config.ai_enabled,
            "ai_chat_enabled": self.config.ai_chat_enabled,
            "ai_writing_enabled": self.config.ai_writing_enabled,
            "ai_compile_enabled": self.config.ai_compile_enabled,
            "ui_hide_statusbar": self.config.ui_hide_statusbar,
            "ui_hide_home_stats": self.config.ui_hide_home_stats,
            "startup_lint_enabled": self.config.startup_lint_enabled,
            "cli_agent_id": self.config.cli_agent_id,
            "rag_enabled": self.config.rag_enabled,
            "rag_web_search_enabled": self.config.rag_web_search_enabled,
            "rag_hyde_enabled": self.config.rag_hyde_enabled,
            "rag_hyde_threshold": self.config.rag_hyde_threshold,
            "rag_rerank_enabled": self.config.rag_rerank_enabled,
            "rag_rerank_skip_score": self.config.rag_rerank_skip_score,
            "rag_dense_weight": self.config.rag_dense_weight,
            "rag_top_k": self.config.rag_top_k,
            "rag_onnx_threads": self.config.rag_onnx_threads,
            "locale": self.config.locale,
            "theme_preference": self.config.theme_preference,
        }

    @staticmethod
    def _coerce_bool(value, default: bool) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        if value is None:
            return default
        return bool(value)

    @staticmethod
    def _coerce_float(value, default: float, lo: float, hi: float) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return default
        return max(lo, min(hi, parsed))

    @staticmethod
    def _coerce_int(value, default: int, lo: int, hi: int) -> int:
        try:
            parsed = int(float(value))
        except (TypeError, ValueError):
            return default
        return max(lo, min(hi, parsed))

    def _save_ui_config(self, params):
        with self.config._lock:
            if "auto_topic" in params:
                self.config.auto_topic = self._coerce_bool(params["auto_topic"], True)
            if "topic_auto_assign_threshold" in params:
                self.config.topic_auto_assign_threshold = self._coerce_float(
                    params["topic_auto_assign_threshold"], 0.80, 0.0, 1.0
                )
            if "merge_preset" in params:
                from sidecar.duplicate_review import _MERGE_PRESETS

                preset = str(params["merge_preset"] or "").strip()
                if preset in _MERGE_PRESETS:
                    self.config.merge_preset = preset
            if "merge_overrides" in params:
                from sidecar.duplicate_review import _MERGE_PRESETS

                raw = params["merge_overrides"]
                allowed = _MERGE_PRESETS["balanced"]
                cleaned: dict[str, float] = {}
                if isinstance(raw, dict):
                    for key, value in raw.items():
                        if key not in allowed:
                            continue
                        try:
                            parsed = float(value)
                        except (TypeError, ValueError):
                            continue
                        cleaned[str(key)] = max(0.0, min(1.0, parsed))
                self.config.merge_overrides = cleaned
            if "font_size" in params:
                self.config.font_size = params["font_size"]
            if "sidebar_font_family" in params:
                self.config.sidebar_font_family = str(params["sidebar_font_family"] or "system")
            if "preview_font_family" in params:
                self.config.preview_font_family = str(params["preview_font_family"] or "system")
            if "typography" in params:
                self.config.typography = params["typography"] if isinstance(params["typography"], dict) else {}
            if "ingest_auto_enabled" in params:
                self.config.ingest_auto_enabled = bool(params["ingest_auto_enabled"])
            if "semantic_compile_enabled" in params:
                self.config.semantic_compile_enabled = bool(params["semantic_compile_enabled"])
            if "ai_enabled" in params:
                self.config.ai_enabled = bool(params["ai_enabled"])
            if "ai_chat_enabled" in params:
                self.config.ai_chat_enabled = bool(params["ai_chat_enabled"])
            if "ai_writing_enabled" in params:
                self.config.ai_writing_enabled = bool(params["ai_writing_enabled"])
            if "ai_compile_enabled" in params:
                self.config.ai_compile_enabled = bool(params["ai_compile_enabled"])
            if "ui_hide_statusbar" in params:
                self.config.ui_hide_statusbar = bool(params["ui_hide_statusbar"])
            if "ui_hide_home_stats" in params:
                self.config.ui_hide_home_stats = bool(params["ui_hide_home_stats"])
            if "startup_lint_enabled" in params:
                self.config.startup_lint_enabled = bool(params["startup_lint_enabled"])
            if "cli_agent_id" in params:
                self.config.cli_agent_id = str(params["cli_agent_id"] or "").strip()
            if "rag_enabled" in params:
                self.config.rag_enabled = bool(params["rag_enabled"])
            if "rag_web_search_enabled" in params:
                self.config.rag_web_search_enabled = self._coerce_bool(params["rag_web_search_enabled"], False)
            if "rag_hyde_enabled" in params:
                self.config.rag_hyde_enabled = self._coerce_bool(params["rag_hyde_enabled"], True)
            if "rag_hyde_threshold" in params:
                self.config.rag_hyde_threshold = self._coerce_float(
                    params["rag_hyde_threshold"], DEFAULT_HYDE_THRESHOLD, 0.0, 1.0
                )
            if "rag_rerank_enabled" in params:
                self.config.rag_rerank_enabled = self._coerce_bool(params["rag_rerank_enabled"], True)
            if "rag_rerank_skip_score" in params:
                self.config.rag_rerank_skip_score = self._coerce_float(
                    params["rag_rerank_skip_score"], DEFAULT_RERANK_SKIP_SCORE, 0.0, 1.0
                )
            if "rag_dense_weight" in params:
                self.config.rag_dense_weight = self._coerce_float(
                    params["rag_dense_weight"], DEFAULT_DENSE_WEIGHT, 0.0, 1.0
                )
            if "rag_top_k" in params:
                self.config.rag_top_k = self._coerce_int(params["rag_top_k"], DEFAULT_TOP_K, MIN_TOP_K, MAX_TOP_K)
            if "rag_onnx_threads" in params:
                self.config.rag_onnx_threads = self._coerce_int(params["rag_onnx_threads"], 0, 0, 32)
            if "locale" in params:
                loc = str(params["locale"]).strip()
                self.config.locale = "en" if loc == "en" else "zh-CN"
            if "theme_preference" in params:
                theme = str(params["theme_preference"] or "").strip()
                if theme in {"system", "light", "dark", "paper"}:
                    self.config.theme_preference = theme
            save_ok, save_msg = self.config.save()
        if not save_ok:
            return {"success": False, "message": save_msg}
        rag_keys = (
            "rag_hyde_enabled",
            "rag_hyde_threshold",
            "rag_rerank_enabled",
            "rag_rerank_skip_score",
            "rag_dense_weight",
            "rag_top_k",
            "rag_onnx_threads",
        )
        if any(k in params for k in rag_keys):
            try:
                from sidecar.rag.retriever import clear_query_cache

                clear_query_cache()
            except Exception:
                pass
            if "rag_onnx_threads" in params:
                # ONNX 线程数在模型加载时固化，改完需要重载模型才生效。
                try:
                    from sidecar.rag.embedder import reset_dense_model

                    reset_dense_model()
                except Exception:
                    pass
                try:
                    from sidecar.rag.reranker import reset_reranker

                    reset_reranker()
                except Exception:
                    pass
        return {"success": True, "message": "UI 配置已保存"}

    def _get_project_rules(self, params):
        workspace = self.config.workspace_path
        if not workspace:
            return {"success": True, "rules": ""}
        rules_path = Path(workspace) / ".ai_memory" / "project_rules.md"
        if rules_path.exists():
            try:
                return {"success": True, "rules": rules_path.read_text(encoding="utf-8")}
            except Exception as e:
                logger.error(f"[config_handler] reading project rules file: {e}")
        return {"success": True, "rules": ""}

    def _save_project_rules(self, params):
        workspace, err = self._require_workspace()
        if err:
            return err
        rules = params.get("rules", "")
        rules_path = Path(workspace) / ".ai_memory" / "project_rules.md"
        rules_path.parent.mkdir(parents=True, exist_ok=True)
        rules_path.write_text(rules, encoding="utf-8")
        return {"success": True, "message": "项目规则已保存"}

    def _get_workspace_rules(self, _params):
        from sidecar.workspace_rules import get_workspace_rules_options

        opts = get_workspace_rules_options()
        return {"success": True, **opts}

    def _save_workspace_rules(self, params):
        from sidecar.workspace_rules import save_workspace_rules_options

        options = {
            "max_topic_depth": params.get("max_topic_depth", 3),
            "auto_update_survey": params.get("auto_update_survey", True),
            "survey_at_level": params.get("survey_at_level", 2),
        }
        if not save_workspace_rules_options(options):
            return {"success": False, "message": "未设置工作区"}
        return {"success": True, "message": "整理规则已保存", "configured": True}

    def _needs_workspace_rules_setup(self, _params):
        from sidecar.workspace_rules import needs_workspace_rules_setup

        return {"success": True, "needs_setup": needs_workspace_rules_setup()}

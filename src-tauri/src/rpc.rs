use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::{Mutex as StdMutex, OnceLock};
use std::time::{Duration, Instant};

use crate::sidecar;
use crate::state::{AppState, PyRequestRef};

pub(crate) fn fail_pending_requests(state: &AppState, message: &str) {
    let mut pending = state
        .pending_requests
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let value = serde_json::json!({"success": false, "message": message});
    for (_, sender) in pending.drain() {
        let _ = sender.send(value.clone());
    }
}

static ALLOWED_PYTHON_METHODS: &[&str] = &[
    "add_semantic_entity_alias",
    "add_watched_folder",
    "answer_feedback_list",
    "answer_feedback_submit",
    "answer_repair_decide",
    "answer_repair_list",
    "answer_repair_propose",
    "apply_topic_placement_threshold",
    "auto_convert_pending",
    "backup_workspace",
    "book_cancel_generation",
    "book_chapter",
    "book_chat",
    "book_create",
    "book_export_markdown",
    "book_generate_all",
    "book_generate_chapter",
    "book_get",
    "book_list",
    "book_outline_generate",
    "book_outline_save",
    "book_publish",
    "book_review",
    "book_status",
    "cancel_ingest",
    "chat_conversation_delete",
    "chat_conversation_get",
    "chat_conversation_list",
    "chat_conversation_pin",
    "chat_conversation_rename",
    "chat_message_append",
    "check_ingest_updates",
    "clear_cli_agent_session",
    "clear_storage",
    "confirm_all_links",
    "confirm_link",
    "create_note_from_draft",
    "create_topic",
    "delete_file",
    "delete_topic",
    "digest_semantic_relations",
    "dismiss_cascade_failure",
    "dismiss_convert_failure",
    "dismiss_semantic_materialize_failure",
    "enqueue_cross_kind_semantic_merges",
    "enqueue_semantic_entity_quality",
    "ensure_ingest",
    "export_notes",
    "export_semantic_graph",
    "generate_vault_agents_md",
    "generate_weekly_brief",
    "get_all_pending",
    "get_api_config",
    "get_backlinks",
    "get_components_status",
    "get_dashboard_status",
    "get_duplicate_review",
    "get_file_preview",
    "get_graph_data",
    "get_index_health",
    "get_ingest_status",
    "get_jobs",
    "get_link_stats",
    "get_note_semantic_context",
    "get_onboarding_status",
    "get_project_rules",
    "get_semantic_changes",
    "get_semantic_compile_status",
    "get_semantic_detail",
    "get_semantic_entity_merge_preview",
    "get_semantic_graph_data",
    "get_semantic_neighbors",
    "get_semantic_object_wiki_page",
    "get_semantic_path",
    "get_semantic_relation_types",
    "get_semantic_topic_wiki_page",
    "get_semantic_workbench",
    "get_storage_usage",
    "get_topic_brief",
    "get_topic_tree",
    "get_ui_config",
    "get_user_profile",
    "get_workspace_rules",
    "get_workspace_status",
    "get_workspace_tree",
    "import_files",
    "install_component",
    "keep_note_in_topic",
    "list_cli_agents",
    "list_semantic_pending_relations",
    "list_watched_folders",
    "llm_rewrite_apply",
    "llm_rewrite_stream",
    "mark_onboarding_done",
    "merge_duplicate_notes",
    "merge_duplicate_topics",
    "merge_note_group",
    "merge_semantic_entities",
    "merge_similar_topics",
    "move_file",
    "needs_workspace_rules_setup",
    "on_file_selected",
    "preview_topic_merge",
    "publish_semantic_object_wiki_page",
    "publish_semantic_topic_wiki_page",
    "rag_chat",
    "rag_index_status",
    "rag_rebuild_index",
    "read_file_raw",
    "read_preview_raw_slice",
    "refresh_log",
    "reject_link",
    "remove_watched_folder",
    "resolve_cross_kind_merges",
    "resolve_topic",
    "restore_workspace_backup",
    "retry_all_cascade_failures",
    "retry_cascade_topic",
    "retry_convert_file",
    "retry_ingest",
    "retry_semantic_materialize",
    "reveal_in_finder",
    "review_semantic_entity_quality",
    "run_cli_agent",
    "run_kb_lint",
    "save_api_config",
    "save_file_content",
    "save_project_rules",
    "save_ui_config",
    "save_user_profile",
    "save_workspace_rules",
    "scan_merge_candidates",
    "scan_watched_folder",
    "search_files",
    "set_workspace_path",
    "start_ingest",
    "start_semantic_full_compile",
    "start_web_download",
    "stop_cli_agent",
    "suggest_topic_merge_names",
    "test_api_config",
    "topic_meta",
    "uninstall_component",
    "update_semantic_relation_status",
];

#[derive(serde::Deserialize)]
struct RpcTimeoutConfig {
    default_timeout_secs: u64,
    method_timeouts: HashMap<String, u64>,
}

static RPC_TIMEOUTS: OnceLock<RpcTimeoutConfig> = OnceLock::new();

fn timeout_config() -> &'static RpcTimeoutConfig {
    RPC_TIMEOUTS.get_or_init(|| {
        serde_json::from_str(include_str!("../../config/rpc_timeouts.json"))
            .expect("invalid config/rpc_timeouts.json")
    })
}

/// RPC ack timeout（秒）。单一事实源 config/rpc_timeouts.json；流式长任务立即 ack 走 python-event。
fn rpc_timeout_secs(method: &str) -> u64 {
    let cfg = timeout_config();
    cfg.method_timeouts
        .get(method)
        .copied()
        .unwrap_or(cfg.default_timeout_secs)
}

static ALLOWED_METHODS_SET: OnceLock<HashSet<&'static str>> = OnceLock::new();

fn is_allowed_method(method: &str) -> bool {
    ALLOWED_METHODS_SET
        .get_or_init(|| ALLOWED_PYTHON_METHODS.iter().copied().collect())
        .contains(method)
}

/// 高危 RPC：被循环调用会销毁用户数据或反复拉起子进程。
/// 常规高频方法（save_file_content/move_file 等）不在此列，避免误伤正常使用。
const DESTRUCTIVE_METHODS: &[&str] = &[
    "clear_storage",
    "restore_workspace_backup",
    "run_cli_agent",
    "delete_file",
    "delete_topic",
];

/// 滑动窗口配额：每方法 60 秒内至多 30 次。人工操作（均有确认框/RTT 间隔）
/// 远达不到该量级，只有失控循环会被拦截。
const DESTRUCTIVE_WINDOW: Duration = Duration::from_secs(60);
const DESTRUCTIVE_MAX_CALLS: usize = 30;

static DESTRUCTIVE_CALLS: OnceLock<StdMutex<HashMap<&'static str, VecDeque<Instant>>>> =
    OnceLock::new();

/// 在白名单中找到方法名并返回其静态引用；非高危方法返回 None。
fn destructive_key(method: &str) -> Option<&'static str> {
    DESTRUCTIVE_METHODS.iter().copied().find(|m| *m == method)
}

/// 滑动窗口准入（纯逻辑，可单测）：淘汰窗口外记录，未满则记入本次并返回 true。
fn window_allows(hits: &mut VecDeque<Instant>, now: Instant, max: usize, window: Duration) -> bool {
    while hits
        .front()
        .is_some_and(|t| now.duration_since(*t) >= window)
    {
        hits.pop_front();
    }
    if hits.len() >= max {
        return false;
    }
    hits.push_back(now);
    true
}

fn check_destructive_rate_limit(method: &'static str) -> bool {
    let now = Instant::now();
    let mut map = DESTRUCTIVE_CALLS
        .get_or_init(|| StdMutex::new(HashMap::new()))
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let hits = map.entry(method).or_default();
    window_allows(hits, now, DESTRUCTIVE_MAX_CALLS, DESTRUCTIVE_WINDOW)
}

fn is_pipe_broken(err: &str) -> bool {
    err.contains("Broken pipe") || err.contains("os error 32")
}

async fn ensure_sidecar(state: &AppState) -> Result<(), String> {
    if sidecar::is_sidecar_alive(state).await {
        return Ok(());
    }
    // 首次启动（setup 后台 spawn）尚未完成：等待而不是重启，
    // 避免 kill 正在启动的进程造成竞态
    if sidecar::sidecar_is_starting() {
        if sidecar::wait_for_sidecar(state, 15_000).await {
            return Ok(());
        }
        return Err("Python 后端正在启动，请稍候".into());
    }
    let app = state
        .app_handle()
        .ok_or_else(|| "Python 后端未运行".to_string())?;
    sidecar::restart_python_sidecar(&app).await?;
    if sidecar::wait_for_sidecar(state, 10_000).await {
        Ok(())
    } else {
        Err("Python 后端重启失败".into())
    }
}

async fn call_python_once(
    state: &AppState,
    method: &str,
    params: &serde_json::Value,
) -> Result<serde_json::Value, String> {
    let id = uuid::Uuid::new_v4().to_string();

    // 借用式序列化：大 payload（整篇笔记/文件列表）不再整份深拷贝
    let request = PyRequestRef {
        id: &id,
        method,
        params,
    };
    let mut json_line = serde_json::to_string(&request).map_err(|e| e.to_string())?;
    json_line.push('\n');

    let (tx, rx) = tokio::sync::oneshot::channel();
    {
        let mut pending = state
            .pending_requests
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        pending.insert(id.clone(), tx);
    }

    let write_result: Result<(), String> = {
        let mut stdin_guard = state.python_stdin.lock().await;
        match stdin_guard.as_mut() {
            Some(stdin) => {
                use tokio::io::AsyncWriteExt;
                if let Err(error) = stdin.write_all(json_line.as_bytes()).await {
                    Err(format!("Write failed: {}", error))
                } else {
                    stdin
                        .flush()
                        .await
                        .map_err(|e| format!("Flush failed: {}", e))
                }
            }
            None => Err("Python process not running".into()),
        }
    };
    if let Err(error) = write_result {
        state
            .pending_requests
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .remove(&id);
        return Err(error);
    }

    let timeout_secs = rpc_timeout_secs(method);
    match tokio::time::timeout(std::time::Duration::from_secs(timeout_secs), rx).await {
        Ok(Ok(value)) => Ok(value),
        Ok(Err(_)) => Err("Python response channel closed".into()),
        Err(_) => {
            let mut pending = state
                .pending_requests
                .lock()
                .unwrap_or_else(|e| e.into_inner());
            pending.remove(&id);
            Err("Python request timed out".into())
        }
    }
}

pub async fn call_python(
    state: &tauri::State<'_, AppState>,
    method: &str,
    params: serde_json::Value,
) -> Result<serde_json::Value, String> {
    ensure_sidecar(state.inner()).await?;

    match call_python_once(state.inner(), method, &params).await {
        Ok(v) => Ok(v),
        Err(e) if is_pipe_broken(&e) || e.contains("not running") => {
            let app = state.inner().app_handle().ok_or_else(|| e.clone())?;
            sidecar::restart_python_sidecar(&app).await?;
            if !sidecar::wait_for_sidecar(state.inner(), 10_000).await {
                return Err("Python 后端重启失败".into());
            }
            call_python_once(state.inner(), method, &params)
                .await
                .map_err(|e2| format!("Python 后端已重启，请再试一次。详情: {}", e2))
        }
        Err(e) => Err(e),
    }
}

#[tauri::command]
pub async fn py_call(
    state: tauri::State<'_, AppState>,
    method: String,
    params: serde_json::Value,
) -> Result<serde_json::Value, String> {
    if !is_allowed_method(&method) {
        return Err(format!("Method not allowed: {}", method));
    }
    // 高危方法审计 + 限流（只记方法名，params 可能含密钥，绝不打日志）。
    if let Some(key) = destructive_key(&method) {
        eprintln!("[audit] py_call destructive method={}", method);
        if !check_destructive_rate_limit(key) {
            return Err("操作过于频繁，请稍后再试".to_string());
        }
    }
    call_python(&state, &method, params).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn failing_pending_requests_notifies_and_drains_waiters() {
        let state = AppState::default();
        let (sender, mut receiver) = tokio::sync::oneshot::channel();
        state
            .pending_requests
            .lock()
            .unwrap()
            .insert("request-1".to_string(), sender);

        fail_pending_requests(&state, "sidecar stopped");

        let response = receiver.try_recv().unwrap();
        assert_eq!(response["success"], false);
        assert_eq!(response["message"], "sidecar stopped");
        assert!(state.pending_requests.lock().unwrap().is_empty());
    }

    #[test]
    fn py_response_error_dict_parses() {
        use crate::state::PyResponse;
        let line = r#"{"id":"abc","error":{"code":"NOT_FOUND","message":"文件不存在","details":{"path":"x"}}}"#;
        let resp: PyResponse = serde_json::from_str(line).expect("error dict must deserialize");
        assert_eq!(resp.id, "abc");
        assert!(resp.result.is_none());
        let err = resp.error.expect("error payload present");
        assert_eq!(err["message"], "文件不存在");
        assert_eq!(err["code"], "NOT_FOUND");
    }

    #[test]
    fn destructive_key_matches_only_listed_methods() {
        assert_eq!(destructive_key("delete_file"), Some("delete_file"));
        assert_eq!(destructive_key("run_cli_agent"), Some("run_cli_agent"));
        assert_eq!(destructive_key("clear_storage"), Some("clear_storage"));
        assert_eq!(destructive_key("get_topic_tree"), None);
        assert_eq!(destructive_key("save_file_content"), None);
        assert_eq!(destructive_key(""), None);
    }

    #[test]
    fn window_allows_up_to_max_then_rejects() {
        let mut hits = VecDeque::new();
        let now = Instant::now();
        assert!(window_allows(&mut hits, now, 2, Duration::from_secs(60)));
        assert!(window_allows(&mut hits, now, 2, Duration::from_secs(60)));
        assert!(!window_allows(&mut hits, now, 2, Duration::from_secs(60)));
        assert_eq!(hits.len(), 2);
    }

    #[test]
    fn window_allows_prunes_expired_entries() {
        let mut hits = VecDeque::new();
        let old = Instant::now() - Duration::from_secs(61);
        assert!(window_allows(&mut hits, old, 1, Duration::from_secs(60)));
        // 旧记录已过窗口，应被淘汰后重新准入。
        let now = Instant::now();
        assert!(window_allows(&mut hits, now, 1, Duration::from_secs(60)));
        assert_eq!(hits.len(), 1);
    }
}

#[cfg(test)]
mod timeout_tests {
    use super::rpc_timeout_secs;

    #[test]
    fn slow_sync_methods_have_budget_above_python_timeouts() {
        assert_eq!(rpc_timeout_secs("llm_rewrite_stream"), 210);
        assert!(rpc_timeout_secs("llm_rewrite_stream") > 120 + 60);
        assert_eq!(rpc_timeout_secs("uninstall_component"), 330);
        assert!(rpc_timeout_secs("uninstall_component") > 300);
        assert_eq!(rpc_timeout_secs("get_topic_tree"), 60);
    }
}

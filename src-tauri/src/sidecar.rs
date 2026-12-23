use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use tauri::path::BaseDirectory;
use tauri::{AppHandle, Emitter, Manager};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::Command;

use crate::state::{AppState, PyResponse};

static SIDECAR_GEN: AtomicU64 = AtomicU64::new(0);
static SIDECAR_RESTARTING: AtomicBool = AtomicBool::new(false);
pub static SIDECAR_STARTING: AtomicBool = AtomicBool::new(false);

pub fn sidecar_is_starting() -> bool {
    SIDECAR_STARTING.load(Ordering::SeqCst)
}

fn hf_cache_dir() -> PathBuf {
    if let Ok(home) = std::env::var("HOME") {
        let p = PathBuf::from(home)
            .join("Library")
            .join("Application Support")
            .join("NoteAI")
            .join("hf_hub");
        let _ = std::fs::create_dir_all(&p);
        return p;
    }
    PathBuf::from("/tmp/noteai_hf_hub")
}

pub async fn is_sidecar_alive(state: &AppState) -> bool {
    if SIDECAR_RESTARTING.load(Ordering::SeqCst) || SIDECAR_STARTING.load(Ordering::SeqCst) {
        return false;
    }
    state.python_stdin.lock().await.is_some()
}

pub async fn wait_for_sidecar(state: &AppState, max_ms: u64) -> bool {
    let steps = max_ms / 100;
    for _ in 0..steps {
        if is_sidecar_alive(state).await {
            return true;
        }
        tokio::time::sleep(std::time::Duration::from_millis(100)).await;
    }
    is_sidecar_alive(state).await
}

/// 连进程组一起杀（process_group(0) 使 sidecar 为组组长），
/// 避免 CLI Agent 等孙进程成为孤儿；随后 reap 防止僵尸累积。
pub fn kill_process_group(child: &tokio::process::Child) {
    #[cfg(unix)]
    if let Some(pid) = child.id() {
        unsafe {
            libc::kill(-(pid as i32), libc::SIGKILL);
        }
    }
}

async fn kill_and_reap(child: &mut tokio::process::Child) {
    kill_process_group(child);
    let _ = child.start_kill();
    let _ = child.wait().await;
}

/// Kill child and clear handles without notifying the UI (planned restart).
async fn stop_python_sidecar_quiet(state: &AppState) {
    crate::rpc::fail_pending_requests(state, "Python 后端正在重启，请重试");
    SIDECAR_GEN.fetch_add(1, Ordering::SeqCst);
    if let Some(mut child) = state.python_child.lock().await.take() {
        kill_and_reap(&mut child).await;
    }
    *state.python_stdin.lock().await = None;
}

/// Unexpected exit: clear handles and notify UI.
async fn on_sidecar_process_exit(app: &AppHandle, reader_gen: u64) {
    if reader_gen != SIDECAR_GEN.load(Ordering::SeqCst) {
        return;
    }
    if SIDECAR_RESTARTING.load(Ordering::SeqCst) {
        return;
    }

    let state = app.state::<AppState>();
    crate::rpc::fail_pending_requests(&state, "Python 后端意外退出，请重试");
    *state.python_stdin.lock().await = None;
    if let Some(mut child) = state.python_child.lock().await.take() {
        kill_and_reap(&mut child).await;
    }

    eprintln!("[Rust] Python sidecar exited unexpectedly");
    let _ = app.emit_to(
        "main",
        "python-event",
        serde_json::json!({
            "type": "sidecar_died",
            "message": "Python 后端意外退出，下次操作将自动恢复"
        }),
    );
}

pub async fn restart_python_sidecar(app: &AppHandle) -> Result<(), String> {
    if SIDECAR_RESTARTING.load(Ordering::SeqCst) || SIDECAR_STARTING.load(Ordering::SeqCst) {
        let state = app.state::<AppState>();
        if wait_for_sidecar(&state, 15_000).await {
            return Ok(());
        }
        return Err("Python 后端正在启动/重启，请稍候".into());
    }

    SIDECAR_RESTARTING.store(true, Ordering::SeqCst);
    let state = app.state::<AppState>();
    stop_python_sidecar_quiet(&state).await;
    tokio::time::sleep(std::time::Duration::from_millis(400)).await;

    let result = start_python_sidecar(app.clone()).await;
    SIDECAR_RESTARTING.store(false, Ordering::SeqCst);
    if result.is_ok() {
        let _ = app.emit_to(
            "main",
            "python-event",
            serde_json::json!({
                "type": "sidecar_ready",
                "message": "Python 后端已恢复"
            }),
        );
    }
    result
}

fn python_ok(candidate: &Path) -> bool {
    if !candidate.exists() {
        return false;
    }
    let Ok(output) = std::process::Command::new(candidate)
        .args([
            "-c",
            "import sys; assert sys.version_info >= (3, 12); import openai",
        ])
        .output()
    else {
        return false;
    };
    output.status.success()
}

fn push_venv_candidates(base: &Path, candidates: &mut Vec<PathBuf>) {
    let mut dir = Some(base);
    for _ in 0..10 {
        let Some(d) = dir else { break };
        candidates.push(d.join(".venv").join("bin").join("python3"));
        candidates.push(d.join(".venv").join("bin").join("python"));
        dir = d.parent();
    }
}

fn is_sidecar_runtime_script(path: &Path) -> bool {
    path.parent()
        .and_then(|p| p.file_name())
        .is_some_and(|name| name == "sidecar-python")
}

pub fn find_python() -> Result<PathBuf, String> {
    if let Ok(explicit) = std::env::var("NOTEAI_PYTHON") {
        let p = PathBuf::from(explicit);
        if python_ok(&p) {
            return Ok(p);
        }
    }

    let exe_dir = std::env::current_exe()
        .map_err(|e| e.to_string())?
        .parent()
        .ok_or("No parent dir")?
        .to_path_buf();

    let mut candidates: Vec<PathBuf> = Vec::new();
    // 开发态优先使用仓库源码 .venv（用编译期 CARGO_MANIFEST_DIR 而非 exe 相对路径，
    // 兼容全局 CARGO_TARGET_DIR 指向仓库外的场景）；发布态只用随包运行时与已配置环境。
    if cfg!(debug_assertions) {
        push_venv_candidates(Path::new(env!("CARGO_MANIFEST_DIR")), &mut candidates);
        push_venv_candidates(&exe_dir, &mut candidates);
    }

    let resources = exe_dir.join("../Resources");
    for name in ["sidecar-python/bin/python3", "sidecar-python/bin/python"] {
        candidates.push(resources.join(name));
    }

    for cmd in &["python3", "python"] {
        if let Ok(path) = which::which(cmd) {
            candidates.push(path);
        }
    }

    for candidate in candidates {
        if python_ok(&candidate) {
            return Ok(candidate);
        }
    }

    Err(
        "Bundled Python runtime not found (need Python >= 3.12 with openai installed). Run scripts/bundle_sidecar_python.sh before release build, or set NOTEAI_PYTHON.".into(),
    )
}

fn resolve_sidecar_script(app: &AppHandle) -> Result<PathBuf, String> {
    let exe_dir = std::env::current_exe()
        .map_err(|e| e.to_string())?
        .parent()
        .ok_or("No parent dir")?
        .to_path_buf();

    let mut candidates = Vec::new();
    if cfg!(debug_assertions) {
        // 开发态始终优先仓库源码 main.py，保证改 .py 后重启 sidecar 立即生效。
        candidates.push(
            PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                .join("..")
                .join("python")
                .join("main.py"),
        );
    }
    if let Ok(path) = app
        .path()
        .resolve("sidecar-python/main.py", BaseDirectory::Resource)
    {
        candidates.push(path);
    }
    candidates.push(exe_dir.join("../Resources/sidecar-python/main.py"));

    if cfg!(debug_assertions) {
        candidates.push(
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("resources/sidecar-python/main.py"),
        );
    }
    candidates.extend([
        exe_dir.join("../Resources/python/main.py"),
        exe_dir.join("..").join("python").join("main.py"),
        exe_dir.join("..").join("..").join("python").join("main.py"),
        exe_dir
            .join("..")
            .join("..")
            .join("..")
            .join("python")
            .join("main.py"),
    ]);
    if cfg!(debug_assertions) {
        candidates.push(PathBuf::from("python/main.py"));
    }

    for candidate in candidates {
        if let Ok(path) = candidate.canonicalize() {
            if path.is_file() {
                return Ok(path);
            }
        }
    }

    Err("Python sidecar main.py not found".into())
}

pub async fn start_python_sidecar(app: tauri::AppHandle) -> Result<(), String> {
    let python_path = find_python()?;

    let script_path = resolve_sidecar_script(&app)?;
    let bundled_runtime_env = if is_sidecar_runtime_script(&script_path) {
        "1"
    } else {
        "0"
    };

    let hf_cache = hf_cache_dir();
    let hf_cache_str = hf_cache.to_string_lossy().to_string();
    let reader_gen = SIDECAR_GEN.fetch_add(1, Ordering::SeqCst) + 1;

    let mut child = Command::new(&python_path)
        .arg(&script_path)
        .env(
            "HF_ENDPOINT",
            std::env::var("HF_ENDPOINT").unwrap_or_else(|_| "https://hf-mirror.com".to_string()),
        )
        .env(
            "NO_PROXY",
            std::env::var("NO_PROXY")
                .unwrap_or_else(|_| "huggingface.co,hf-mirror.com".to_string()),
        )
        .env("HF_HOME", &hf_cache_str)
        .env("HUGGINGFACE_HUB_CACHE", &hf_cache_str)
        .env("TRANSFORMERS_CACHE", &hf_cache_str)
        .env("PYTHONIOENCODING", "utf-8")
        .env("NOTEAI_BUNDLED_RUNTIME", bundled_runtime_env)
        .env("PYTHONUNBUFFERED", "1")
        .env("KMP_DUPLICATE_LIB_OK", "TRUE")
        .env("OMP_NUM_THREADS", "4")
        .env("TERM", "dumb")
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .process_group(0)
        .spawn()
        .map_err(|e| format!("Failed to start Python: {}", e))?;

    let stdin = child.stdin.take();
    let stdout = child
        .stdout
        .take()
        .ok_or("Failed to capture Python stdout")?;
    let stderr = child
        .stderr
        .take()
        .ok_or("Failed to capture Python stderr")?;

    let app_clone = app.clone();
    tokio::spawn(async move {
        let reader = BufReader::new(stdout);
        let mut lines = reader.lines();
        while let Ok(Some(line)) = lines.next_line().await {
            if let Ok(resp) = serde_json::from_str::<PyResponse>(&line) {
                if resp.id == "event" {
                    if let Some(result) = resp.result {
                        // 事件只发主窗口：预览窗口仅渲染文件内容，不需要
                        // workspace/rag/sidecar 事件（避免 N 个预览窗口 N+1 倍处理）
                        match app_clone.emit_to("main", "python-event", &result) {
                            Ok(_) => {}
                            Err(e) => eprintln!("[Rust] Failed to emit event: {}", e),
                        }
                    }
                } else {
                    let state = app_clone.state::<AppState>();
                    let mut pending = state.pending_requests.lock().unwrap();
                    if let Some(tx) = pending.remove(&resp.id) {
                        let value = if let Some(result) = resp.result {
                            result
                        } else if let Some(error) = resp.error {
                            // error 为 {"code","message","details"} dict
                            let message = error
                                .get("message")
                                .and_then(|m| m.as_str())
                                .unwrap_or("Python 后端错误")
                                .to_string();
                            serde_json::json!({"success": false, "message": message, "error": error})
                        } else {
                            serde_json::Value::Null
                        };
                        let _ = tx.send(value);
                    }
                }
            } else {
                let truncated: String = line.chars().take(200).collect();
                eprintln!("[Rust] Failed to parse Python stdout: {}", truncated);
            }
        }
        on_sidecar_process_exit(&app_clone, reader_gen).await;
    });

    tokio::spawn(async move {
        let reader = BufReader::new(stderr);
        let mut lines = reader.lines();
        while let Ok(Some(line)) = lines.next_line().await {
            eprintln!("[Python] {}", line);
        }
    });

    let state = app.state::<AppState>();
    *state.python_stdin.lock().await = stdin;
    *state.python_child.lock().await = Some(child);

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::is_sidecar_runtime_script;
    use std::path::Path;

    #[test]
    fn detects_staged_runtime_script_layout() {
        assert!(is_sidecar_runtime_script(Path::new(
            "/Applications/NoteAI.app/Contents/Resources/sidecar-python/main.py"
        )));
        assert!(!is_sidecar_runtime_script(Path::new(
            "/repo/python/main.py"
        )));
        assert!(!is_sidecar_runtime_script(Path::new(
            "/repo/src-tauri/resources/release/python/main.py"
        )));
    }
}

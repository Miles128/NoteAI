fn main() {
    // Non-bundled `cargo clippy` / `cargo test` (e.g. Linux CI) skip Tauri's
    // beforeBuildCommand, so the gitignored sidecar staging dir may not exist.
    // Ensure the empty root exists before tauri-build validates resources;
    // real release builds populate it via bundle_sidecar_python.sh first.
    let _ = std::fs::create_dir_all("resources/sidecar-python");
    tauri_build::build()
}

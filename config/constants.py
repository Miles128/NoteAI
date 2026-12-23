import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_system_app_data_dir() -> Path:
    app_name = "NoteAI"

    if sys.platform == "darwin":
        base_dir = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base_dir = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base_dir = Path.home() / ".config"

    return base_dir / app_name


SYSTEM_APP_DATA_DIR = get_system_app_data_dir()
# 随 .app 打包的运行时不能把用户设置写回应用包内（会破坏签名、且 macOS 隔离挂载只读）；
# 打包态统一写入用户 Application Support，开发态保持 config/config.json 不变。
PROJECT_CONFIG_PATH = (
    str(SYSTEM_APP_DATA_DIR / "config.json")
    if os.environ.get("NOTEAI_BUNDLED_RUNTIME") == "1"
    else str(Path(__file__).parent / "config.json")
)
WORKSPACE_STATE_FILE = SYSTEM_APP_DATA_DIR / "workspace_state.json"
API_CONFIG_FILE = SYSTEM_APP_DATA_DIR / "api_config.json"

NOTES_FOLDER = "Notes"
ABSTRACT_FOLDER = "wiki"
RAW_FOLDER = "Raw"
BOOKS_FOLDER = "books"
WORKSPACE_APP_FOLDER = ".noteai"
RAG_INDEX_FOLDER = "rag_index"

TOPIC_SEP = " > "

IGNORED_DIRS = {
    "ai",
    "noteai",
    ".noteai",
    "wiki",
    "ai wiki",
    "ai-wiki",
    "ai_wiki",
    "aiwiki",
}


def is_ignored_dir(dir_name: str) -> bool:
    if not dir_name:
        return False
    return dir_name.lower() in IGNORED_DIRS

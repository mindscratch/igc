import os
from pathlib import Path

CAPTION_MAX_CHARS = 2000
PAGE_FAILURE_LIMIT = 3  # consecutive page failures before giving up on a collection


def data_dir() -> Path:
    root = os.environ.get("IGC_DATA_DIR")
    path = Path(root).expanduser() if root else Path.home() / ".local" / "share" / "igc"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "igc.db"


def session_path() -> Path:
    return data_dir() / "session.json"

"""Shared helpers for day-wise JSON log storage under data/<folder>/<prefix>DD-MM-YYYY.json."""
import json
import os
import tempfile
from datetime import datetime
from typing import Any, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")


def parse_date_obj(value: Optional[str], fallback: Optional[datetime] = None) -> datetime:
    """Parse ISO/YYYY-MM-DD date string into datetime, falling back to local now."""
    if value:
        text = str(value).strip()
        for fmt, length in (
            ("%Y-%m-%d", 10),
            ("%d-%m-%Y", 10),
        ):
            if len(text) >= length:
                try:
                    return datetime.strptime(text[:length], fmt)
                except ValueError:
                    pass
    return fallback if fallback is not None else datetime.now()


def daily_folder(folder_name: str) -> str:
    return os.path.join(DATA_DIR, folder_name)


def daily_json_path(folder_name: str, prefix: str, dt: Optional[datetime] = None) -> str:
    """Return data/<folder_name>/<prefix>DD-MM-YYYY.json."""
    if dt is None:
        dt = datetime.now()
    return os.path.join(daily_folder(folder_name), f"{prefix}{dt.strftime('%d-%m-%Y')}.json")


def load_json_safe(path: str, default: Any) -> Any:
    if not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, TypeError):
        return default


def atomic_write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    text = json.dumps(obj, indent=2, ensure_ascii=False)
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".json_tmp_", suffix=".tmp", dir=d, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

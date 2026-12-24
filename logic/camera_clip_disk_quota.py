"""Keep on-device clip files under a size cap (default 10 GB); delete oldest first."""
import os
import threading
import time
from typing import List, Optional, Set, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIP_ROOT = os.path.join(BASE_DIR, "data", "video_clips")

_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
_LOCK = threading.Lock()


def max_local_bytes() -> int:
    gb_raw = os.environ.get("CAMERA_LOCAL_VIDEO_MAX_GB", "").strip()
    if gb_raw:
        try:
            gb = float(gb_raw)
            gb = max(0.1, min(gb, 512.0))
            return int(gb * 1024 * 1024 * 1024)
        except ValueError:
            pass
    raw_mb = os.environ.get("CAMERA_LOCAL_VIDEO_MAX_MB", "10240").strip()
    try:
        mb = float(raw_mb)
    except ValueError:
        mb = 10240.0
    mb = max(1.0, min(mb, 524_288.0))
    return int(mb * 1024 * 1024)


def clip_roots() -> List[str]:
    roots = [CLIP_ROOT]
    extra = os.environ.get("CAMERA_LOCAL_VIDEO_EXTRA_DIRS", "").strip()
    if extra:
        for part in extra.replace(";", ",").split(","):
            p = part.strip()
            if p:
                roots.append(os.path.abspath(p))
    out = []
    seen = set()
    for r in roots:
        ar = os.path.abspath(r)
        if ar not in seen:
            seen.add(ar)
            out.append(ar)
    return out


def _iter_clip_files() -> List[Tuple[str, int, float]]:
    rows = []
    for root in clip_roots():
        if not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                ext = os.path.splitext(name)[1].lower()
                if ext not in _VIDEO_EXTS:
                    continue
                path = os.path.join(dirpath, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if not st.st_size:
                    continue
                rows.append((os.path.abspath(path), int(st.st_size), float(st.st_mtime)))
    return rows


def _mark_json_missing(path: str) -> None:
    try:
        from logic.camera_videos_store import load_store, save_store
    except Exception:
        return
    ap = os.path.abspath(path)
    data = load_store()
    changed = False
    for row in data.get("clips") or []:
        lp = str(row.get("localFile") or "").strip()
        if not lp:
            continue
        if os.path.abspath(lp) != ap:
            continue
        st = str(row.get("uploadStatus") or "").lower()
        if st == "pending":
            row["uploadStatus"] = "failed"
            row["uploadError"] = "local file removed (Pi storage quota)"
        row["localFile"] = ""
        changed = True
    if changed:
        save_store(data)


def local_clip_usage_bytes() -> int:
    return sum(sz for _p, sz, _t in _iter_clip_files())


def enforce_local_video_quota(
    exempt_paths: Optional[Set[str]] = None,
) -> Tuple[int, int]:
    """
    Delete oldest clips until total size <= cap (CAMERA_LOCAL_VIDEO_MAX_GB / MAX_MB).
    Returns (files_removed, bytes_after).
    """
    max_b = max_local_bytes()
    exempt = {os.path.abspath(p) for p in (exempt_paths or set()) if p}
    min_age = max(1.0, float(os.environ.get("CAMERA_CLIP_DELETE_MIN_AGE_SEC", "4")))

    with _LOCK:
        files = _iter_clip_files()
        total = sum(sz for _p, sz, _t in files)
        if total <= max_b:
            return 0, total

        now = time.time()
        files.sort(key=lambda x: x[2])
        removed = 0
        for path, sz, mtime in files:
            if total <= max_b:
                break
            if path in exempt:
                continue
            if now - mtime < min_age:
                continue
            try:
                os.remove(path)
            except OSError:
                continue
            total -= sz
            removed += 1
            _mark_json_missing(path)

        if removed:
            if max_b >= 1024 ** 3:
                cap_s = f"{max_b / (1024 ** 3):.1f} GB"
                now_s = f"{total / (1024 ** 3):.2f} GB"
            else:
                cap_s = f"{max_b // (1024 * 1024)} MB"
                now_s = f"{max(0, total) // (1024 * 1024)} MB"
            print(
                f"[CAMERA-VIDEO] Pi local storage: deleted {removed} old clip(s); "
                f"~{now_s} / {cap_s} cap"
            )
        return removed, total
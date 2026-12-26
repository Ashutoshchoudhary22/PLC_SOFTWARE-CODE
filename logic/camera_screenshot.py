"""
Periodic camera screenshots: har N second (default 300 = 5 min) har viewing/enabled camera ka JPEG
screenshot data/saved_images/DD-MM-YYYY/<name>_DD-MM-YYYY_HH-MM-SS.jpg me save hota hai
aur background thread se Monitor PLC backend (/api/saved-images) par upload hota hai.

Disable: CAMERA_SCREENSHOT_DISABLED=1
Interval: CAMERA_SCREENSHOT_INTERVAL_SEC=300
Max disk quota: CAMERA_SCREENSHOT_MAX_GB=3 (oldest deleted first)
"""
from __future__ import annotations

import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAVED_IMAGES_DIR = os.path.join(BASE_DIR, "data", "saved_images")

_lock = threading.Lock()
_last_captured: Dict[Tuple[str, int], float] = {}


def _disabled() -> bool:
    return os.environ.get("CAMERA_SCREENSHOT_DISABLED", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


_cfg_mtime = None
_cfg_interval_cache = None


def _interval_sec() -> float:
    global _cfg_mtime, _cfg_interval_cache
    try:
        from app.camera_names_store import CAMERA_NAMES_FILE, get_screenshot_interval_sec

        if os.path.isfile(CAMERA_NAMES_FILE):
            mt = os.path.getmtime(CAMERA_NAMES_FILE)
            if mt != _cfg_mtime or _cfg_interval_cache is None:
                _cfg_mtime = mt
                _cfg_interval_cache = float(get_screenshot_interval_sec())
            return max(60.0, _cfg_interval_cache)
    except Exception:
        pass
    try:
        return max(3.0, float(os.environ.get("CAMERA_SCREENSHOT_INTERVAL_SEC", "300")))
    except ValueError:
        return 300.0


def _jpeg_quality() -> int:
    try:
        return max(40, min(95, int(os.environ.get("CAMERA_SCREENSHOT_QUALITY", "80"))))
    except ValueError:
        return 80


def _safe_slug(text: str, fallback: str = "cam") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text or "").strip()).strip("_")
    return cleaned[:40] or fallback


def _resolve_camera_info(src: str, ch: int) -> Tuple[str, str]:
    """Return (camera_channel_code, display_name)."""
    if src == "mdvr":
        ch_code = f"MDVR{ch}"
        try:
            from app.camera_names_store import get_mdvr_name

            return ch_code, get_mdvr_name(ch)
        except Exception:
            return ch_code, f"MDVR {ch}"
    ch_code = f"CH{ch}"
    try:
        from app.camera_names_store import get_bnc_name

        return ch_code, get_bnc_name(ch)
    except Exception:
        return ch_code, f"BNC {ch}"


def _encode_qimage_jpeg(image) -> Optional[bytes]:
    if image is None or image.isNull():
        return None
    try:
        from PyQt5.QtCore import QBuffer, QByteArray, QIODevice
        from PyQt5.QtGui import QImage
    except Exception:
        return None
    if not isinstance(image, QImage):
        return None
    ba = QByteArray()
    buf = QBuffer(ba)
    if not buf.open(QIODevice.WriteOnly):
        return None
    if not image.save(buf, "JPEG", _jpeg_quality()):
        return None
    raw = bytes(ba.data())
    return raw if len(raw) >= 200 else None


def _build_multipart(fields: Dict[str, str], file_field: str, filename: str, file_bytes: bytes):
    boundary = f"----HmiImg{int(time.time() * 1000)}"
    parts = []
    for k, v in fields.items():
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
        )
    parts.append(f"--{boundary}\r\n".encode("utf-8"))
    parts.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: image/jpeg\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    content_type = f"multipart/form-data; boundary={boundary}"
    return body, content_type


def _upload_image(
    jpeg_bytes: bytes,
    filename: str,
    src: str,
    ch_code: str,
    cam_name: str,
    captured_iso: str,
) -> None:
    try:
        from logic.backend_clinet import get_backend_base
        from logic.machine_identity import read_or_create_machine_id

        base = get_backend_base()
        if not base:
            return
        machine_id = read_or_create_machine_id() or "unknown"
        url = f"{base}/api/saved-images"
        fields = {
            "machineId": str(machine_id),
            "source": src,
            "cameraChannel": ch_code,
            "cameraName": cam_name,
            "capturedAt": captured_iso,
        }
        body, content_type = _build_multipart(fields, "image", filename, jpeg_bytes)
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": content_type},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception as exc:
        print(f"[SAVED-IMAGES] upload skipped ({filename}): {exc}")


def _max_quota_bytes() -> int:
    try:
        gb = float(os.environ.get("CAMERA_SCREENSHOT_MAX_GB", "3"))
    except ValueError:
        gb = 3.0
    return max(1, int(gb * 1024 * 1024 * 1024))


_quota_lock = threading.Lock()


def enforce_saved_images_quota(max_bytes: Optional[int] = None) -> int:
    """Delete oldest screenshots under SAVED_IMAGES_DIR when total exceeds max_bytes (default 3 GB)."""
    limit = _max_quota_bytes() if max_bytes is None else max(0, int(max_bytes))
    if not os.path.isdir(SAVED_IMAGES_DIR):
        return 0
    deleted = 0
    with _quota_lock:
        files = []
        total = 0
        for root, _dirs, names in os.walk(SAVED_IMAGES_DIR):
            for name in names:
                if not name.lower().endswith((".jpg", ".jpeg", ".png")):
                    continue
                fp = os.path.join(root, name)
                try:
                    st = os.stat(fp)
                except OSError:
                    continue
                files.append((st.st_mtime, fp, st.st_size))
                total += st.st_size
        if total <= limit:
            return 0
        files.sort(key=lambda item: (item[0], item[1]))
        for _mtime, fp, size in files:
            if total <= limit:
                break
            try:
                os.remove(fp)
                total -= size
                deleted += 1
            except OSError:
                pass
        # Clean up any empty date subfolders
        for root, dirs, names in os.walk(SAVED_IMAGES_DIR, topdown=False):
            if root == SAVED_IMAGES_DIR:
                continue
            if not dirs and not names:
                try:
                    os.rmdir(root)
                except OSError:
                    pass
    if deleted:
        print(f"[SAVED-IMAGES] quota cleanup: removed {deleted} oldest image(s) (limit={limit} B)")
    return deleted


def _save_and_upload_worker(
    jpeg_bytes: bytes,
    src: str,
    ch_code: str,
    cam_name: str,
    dt_local: datetime,
    captured_iso: str,
) -> None:
    date_folder = dt_local.strftime("%d-%m-%Y")
    stamp = dt_local.strftime("%d-%m-%Y_%H-%M-%S")
    slug = _safe_slug(cam_name, ch_code)
    filename = f"{slug}_{stamp}.jpg"
    folder_path = os.path.join(SAVED_IMAGES_DIR, date_folder)
    file_path = os.path.join(folder_path, filename)
    try:
        os.makedirs(folder_path, exist_ok=True)
        with open(file_path, "wb") as f:
            f.write(jpeg_bytes)
        enforce_saved_images_quota()
    except OSError as exc:
        print(f"[SAVED-IMAGES] local save failed ({file_path}): {exc}")
    _upload_image(jpeg_bytes, filename, src, ch_code, cam_name, captured_iso)


def maybe_capture_screenshot(source: str, channel: int, image) -> bool:
    """
    Non-blocking: if >= interval (default 300s / 5 min) elapsed for (source, channel),
    encode frame and save locally + upload in a background daemon thread.
    """
    if _disabled():
        return False
    src = str(source or "ahd").strip().lower() or "ahd"
    ch = int(channel)
    key = (src, ch)
    now_mono = time.monotonic()
    with _lock:
        prev = _last_captured.get(key)
        if prev is not None and (now_mono - prev) < _interval_sec():
            return False
        _last_captured[key] = now_mono

    jpeg_bytes = _encode_qimage_jpeg(image)
    if not jpeg_bytes:
        return False

    dt_local = datetime.now()
    captured_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ch_code, cam_name = _resolve_camera_info(src, ch)

    t = threading.Thread(
        target=_save_and_upload_worker,
        args=(jpeg_bytes, src, ch_code, cam_name, dt_local, captured_iso),
        daemon=True,
        name=f"cam-shot-{src}-{ch}",
    )
    t.start()
    return True

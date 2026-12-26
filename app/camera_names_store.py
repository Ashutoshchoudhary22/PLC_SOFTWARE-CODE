"""Persistent custom display names for BNC and MDVR cameras (data/camera_names.json)."""
import json
import os
import tempfile
from typing import Dict

from app.config import DATA_DIR

CAMERA_NAMES_FILE = os.path.join(DATA_DIR, "camera_names.json")


def _clean_map(raw) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        key = str(k).strip()
        if not key:
            continue
        name = str(v or "").strip()
        if name:
            out[key] = name[:48]
    return out


def _clean_enabled_map(raw) -> Dict[str, bool]:
    out: Dict[str, bool] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        key = str(k).strip()
        if not key:
            continue
        out[key] = bool(v)
    return out


DEFAULT_GPS_INTERVAL_SEC = 2
DEFAULT_SCREENSHOT_INTERVAL_MIN = 5
DEFAULT_RPM_TO_KMH_FACTOR = 1.0
DEFAULT_PRESSURE_MULTIPLIER = 1.0


def _clean_gps_interval(raw) -> int:
    try:
        val = int(round(float(raw)))
    except (TypeError, ValueError):
        return DEFAULT_GPS_INTERVAL_SEC
    return max(1, min(3600, val))


def _clean_screenshot_interval_min(raw) -> int:
    try:
        val = int(round(float(raw)))
    except (TypeError, ValueError):
        return DEFAULT_SCREENSHOT_INTERVAL_MIN
    return max(1, min(120, val))


def _clean_rpm_to_kmh_factor(raw) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_RPM_TO_KMH_FACTOR
    if val <= 0:
        return DEFAULT_RPM_TO_KMH_FACTOR
    return max(0.0001, min(1000.0, round(val, 4)))


def _clean_pressure_multiplier(raw) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_PRESSURE_MULTIPLIER
    if val <= 0:
        return DEFAULT_PRESSURE_MULTIPLIER
    return max(0.0001, min(1000.0, round(val, 4)))


def _clean_nav_labels(raw) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        key = str(k).strip()
        if not key:
            continue
        label = str(v or "").strip()
        if label:
            out[key] = label[:32]
    return out


def load_camera_names() -> Dict[str, object]:
    if not os.path.isfile(CAMERA_NAMES_FILE):
        return {
            "bnc": {},
            "mdvr": {},
            "bnc_enabled": {},
            "mdvr_enabled": {},
            "nav_labels": {},
            "gps_save_interval_sec": DEFAULT_GPS_INTERVAL_SEC,
            "screenshot_interval_min": DEFAULT_SCREENSHOT_INTERVAL_MIN,
            "rpm_to_kmh_factor": DEFAULT_RPM_TO_KMH_FACTOR,
            "pressure_multiplier": DEFAULT_PRESSURE_MULTIPLIER,
        }
    try:
        with open(CAMERA_NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {
                "bnc": {},
                "mdvr": {},
                "bnc_enabled": {},
                "mdvr_enabled": {},
                "nav_labels": {},
                "gps_save_interval_sec": DEFAULT_GPS_INTERVAL_SEC,
                "screenshot_interval_min": DEFAULT_SCREENSHOT_INTERVAL_MIN,
                "rpm_to_kmh_factor": DEFAULT_RPM_TO_KMH_FACTOR,
                "pressure_multiplier": DEFAULT_PRESSURE_MULTIPLIER,
            }
        return {
            "bnc": _clean_map(data.get("bnc")),
            "mdvr": _clean_map(data.get("mdvr")),
            "bnc_enabled": _clean_enabled_map(data.get("bnc_enabled")),
            "mdvr_enabled": _clean_enabled_map(data.get("mdvr_enabled")),
            "nav_labels": _clean_nav_labels(data.get("nav_labels")),
            "gps_save_interval_sec": _clean_gps_interval(data.get("gps_save_interval_sec")),
            "screenshot_interval_min": _clean_screenshot_interval_min(data.get("screenshot_interval_min")),
            "rpm_to_kmh_factor": _clean_rpm_to_kmh_factor(data.get("rpm_to_kmh_factor")),
            "pressure_multiplier": _clean_pressure_multiplier(data.get("pressure_multiplier")),
        }
    except (OSError, json.JSONDecodeError, TypeError):
        return {
            "bnc": {},
            "mdvr": {},
            "bnc_enabled": {},
            "mdvr_enabled": {},
            "nav_labels": {},
            "gps_save_interval_sec": DEFAULT_GPS_INTERVAL_SEC,
            "screenshot_interval_min": DEFAULT_SCREENSHOT_INTERVAL_MIN,
            "rpm_to_kmh_factor": DEFAULT_RPM_TO_KMH_FACTOR,
            "pressure_multiplier": DEFAULT_PRESSURE_MULTIPLIER,
        }


def save_camera_names(data: dict) -> Dict[str, object]:
    src = data if isinstance(data, dict) else {}
    existing = load_camera_names()
    gps_raw = src["gps_save_interval_sec"] if "gps_save_interval_sec" in src else existing.get("gps_save_interval_sec", DEFAULT_GPS_INTERVAL_SEC)
    shot_raw = src["screenshot_interval_min"] if "screenshot_interval_min" in src else existing.get("screenshot_interval_min", DEFAULT_SCREENSHOT_INTERVAL_MIN)
    rpm_raw = src["rpm_to_kmh_factor"] if "rpm_to_kmh_factor" in src else existing.get("rpm_to_kmh_factor", DEFAULT_RPM_TO_KMH_FACTOR)
    pres_raw = src["pressure_multiplier"] if "pressure_multiplier" in src else existing.get("pressure_multiplier", DEFAULT_PRESSURE_MULTIPLIER)
    nav_raw = src["nav_labels"] if "nav_labels" in src else existing.get("nav_labels", {})
    cleaned = {
        "bnc": _clean_map(src.get("bnc")),
        "mdvr": _clean_map(src.get("mdvr")),
        "bnc_enabled": _clean_enabled_map(src.get("bnc_enabled")),
        "mdvr_enabled": _clean_enabled_map(src.get("mdvr_enabled")),
        "nav_labels": _clean_nav_labels(nav_raw),
        "gps_save_interval_sec": _clean_gps_interval(gps_raw),
        "screenshot_interval_min": _clean_screenshot_interval_min(shot_raw),
        "rpm_to_kmh_factor": _clean_rpm_to_kmh_factor(rpm_raw),
        "pressure_multiplier": _clean_pressure_multiplier(pres_raw),
    }
    os.makedirs(os.path.dirname(CAMERA_NAMES_FILE), exist_ok=True)
    text = json.dumps(cleaned, indent=2, ensure_ascii=False)
    fd, tmp = tempfile.mkstemp(
        prefix=".camnames_tmp_",
        suffix=".tmp",
        dir=os.path.dirname(CAMERA_NAMES_FILE),
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, CAMERA_NAMES_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return cleaned


def get_bnc_name(cam_id: int) -> str:
    cid = str(int(cam_id))
    data = load_camera_names()
    return data["bnc"].get(cid) or f"BNC {cid}"


def get_mdvr_name(cam_id: int) -> str:
    cid = str(int(cam_id))
    data = load_camera_names()
    return data["mdvr"].get(cid) or f"MDVR {cid}"


def is_bnc_enabled(cam_id: int) -> bool:
    cid = str(int(cam_id))
    data = load_camera_names()
    return bool(data["bnc_enabled"].get(cid, True))


def is_mdvr_enabled(cam_id: int) -> bool:
    cid = str(int(cam_id))
    data = load_camera_names()
    return bool(data["mdvr_enabled"].get(cid, True))


def get_gps_save_interval_sec() -> int:
    data = load_camera_names()
    return _clean_gps_interval(data.get("gps_save_interval_sec"))


def get_screenshot_interval_min() -> int:
    data = load_camera_names()
    return _clean_screenshot_interval_min(data.get("screenshot_interval_min"))


def get_screenshot_interval_sec() -> float:
    return float(get_screenshot_interval_min() * 60)


def get_rpm_to_kmh_factor() -> float:
    data = load_camera_names()
    return _clean_rpm_to_kmh_factor(data.get("rpm_to_kmh_factor"))


def get_pressure_multiplier() -> float:
    data = load_camera_names()
    return _clean_pressure_multiplier(data.get("pressure_multiplier"))


def get_nav_label(page_name: str, default_label: str = "") -> str:
    data = load_camera_names()
    labels = data.get("nav_labels") or {}
    return str(labels.get(str(page_name).strip()) or default_label)

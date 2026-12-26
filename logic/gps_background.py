"""
Background GPS: har N second (default 2) fix read → data/gps_data/gps_latest.json + day-wise data/gps_data/gpsDD-MM-YYYY.json → production API push.

Disable: GPS_SYNC_DISABLED=1
Interval: GPS_SYNC_INTERVAL_SEC=2 (default; lower = more CPU on Pi)
"""
import json
import os
import tempfile
import threading
import time
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
GPS_DATA_DIR = os.path.join(DATA_DIR, "gps_data")
GPS_LATEST_JSON = os.path.join(GPS_DATA_DIR, "gps_latest.json")

_daily_lock = threading.Lock()
_daily_date_key = None
_daily_path = None
_daily_records = []


def get_daily_gps_path(dt=None):
    """Return day-wise GPS JSON path: data/gps_data/gpsDD-MM-YYYY.json."""
    if dt is None:
        dt = datetime.now()
    filename = f"gps{dt.strftime('%d-%m-%Y')}.json"
    return os.path.join(GPS_DATA_DIR, filename)


def _load_daily_records(path):
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("records", "points"):
                if isinstance(data.get(key), list):
                    return data[key]
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    return []


def _append_daily_gps_record(row, dt=None):
    """Append a GPS reading to the current day's JSON file (auto-rotates daily)."""
    global _daily_date_key, _daily_path, _daily_records
    if dt is None:
        dt = datetime.now()
    date_key = dt.strftime("%d-%m-%Y")
    with _daily_lock:
        if _daily_date_key != date_key or _daily_path is None:
            _daily_date_key = date_key
            _daily_path = get_daily_gps_path(dt)
            _daily_records = _load_daily_records(_daily_path)
        _daily_records.append(row)
        _atomic_write_json(_daily_path, _daily_records)


_cfg_mtime = None
_cfg_interval_cache = None


def _interval_sec():
    global _cfg_mtime, _cfg_interval_cache
    try:
        from app.camera_names_store import CAMERA_NAMES_FILE, get_gps_save_interval_sec

        if os.path.isfile(CAMERA_NAMES_FILE):
            mt = os.path.getmtime(CAMERA_NAMES_FILE)
            if mt != _cfg_mtime or _cfg_interval_cache is None:
                _cfg_mtime = mt
                _cfg_interval_cache = float(get_gps_save_interval_sec())
            return max(0.5, _cfg_interval_cache)
    except Exception:
        pass
    try:
        return max(0.5, float(os.environ.get("GPS_SYNC_INTERVAL_SEC", "2")))
    except ValueError:
        return 2.0


def _atomic_write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(obj, indent=2)
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".gps_tmp_", suffix=".tmp", dir=d, text=True)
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


def _one_tick():
    from logic.gps import get_gps_data, get_machine_id
    from logic.backend_clinet import push_gps_reading

    recorded_at = datetime.utcnow().isoformat() + "Z"
    row = {
        "recorded_at": recorded_at,
        "fix_valid": False,
        "latitude": None,
        "longitude": None,
        "timestamp": None,
        "machine_id": get_machine_id(),
        "backend": None,
    }

    data = get_gps_data()
    if data:
        row["fix_valid"] = bool(data.get("fix_valid", True))
        row["latitude"] = data.get("latitude")
        row["longitude"] = data.get("longitude")
        row["timestamp"] = data.get("timestamp")
        row["speed_kmh"] = data.get("speed_kmh")
        row["altitude"] = data.get("altitude")
        row["satellites"] = data.get("satellites")
        if data.get("status"):
            row["status"] = data.get("status")
        try:
            sync = push_gps_reading(
                get_machine_id(),
                data,
                post_api_gps=True,
                timeout=15,
            )
            row["backend"] = sync
        except Exception as e:
            row["backend"] = {"error": str(e)[:300]}
    else:
        row["backend"] = None

    _atomic_write_json(GPS_LATEST_JSON, row)
    _append_daily_gps_record(row)


def _loop():
    while True:
        try:
            _one_tick()
        except Exception as e:
            try:
                err_row = {
                    "recorded_at": datetime.utcnow().isoformat() + "Z",
                    "fix_valid": False,
                    "error": str(e)[:500],
                    "latitude": None,
                    "longitude": None,
                }
                _atomic_write_json(GPS_LATEST_JSON, err_row)
            except Exception:
                pass
            # if _gps_print_terminal:
            #     _gps_print_terminal("bg_loop", f"GPS background: {e}")
            # else:
            #     print("GPS background:", e)
        time.sleep(_interval_sec())


def start_gps_sync_background():
    """Daemon thread — HMI start par call karo."""
    os.makedirs(GPS_DATA_DIR, exist_ok=True)
    v = os.environ.get("GPS_SYNC_DISABLED", "").strip().lower()
    if v in ("1", "true", "yes", "on"):
        return
    from logic.gps import _gps_serial_port

    port = _gps_serial_port()
    if port and not os.path.exists(port):
        print(f"[GPS] Port {port} missing — background sync disabled (set GPS_SYNC_DISABLED=1 to silence)")
        return
    try:
        from logic.gps_tracker import start_gps_tracker

        start_gps_tracker()
        print("[GPS] Tracker started (gps-code NMEA parser)")
    except Exception as exc:
        print(f"[GPS] Tracker start failed: {exc}")
    t = threading.Thread(target=_loop, daemon=True, name="gps-sync")
    t.start()

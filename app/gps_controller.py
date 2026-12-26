"""QML bridge for live GPS + track (gps-code parser)."""
import json
import os
import threading
import time
from datetime import datetime

from PyQt5.QtCore import QObject, QTimer, QUrl, pyqtProperty, pyqtSignal, pyqtSlot

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GPS_LATEST_JSON = os.path.join(BASE_DIR, "data", "gps_data", "gps_latest.json")
GPS_TRACK_JSON = os.path.join(BASE_DIR, "data", "gps_data", "gps_track.json")
PLAN_VS_ACTUAL_JSON = os.path.join(BASE_DIR, "data", "gps_data", "plan_vs_actual.json")


def _short_iso(ts: str) -> str:
    if not ts:
        return "—"
    return ts.replace("T", " ").replace(".000", "").replace("Z", " UTC")[:22]


def _has_valid_coord(row) -> bool:
    if not isinstance(row, dict):
        return False
    try:
        lat = float(row.get("latitude"))
        lon = float(row.get("longitude"))
    except (TypeError, ValueError):
        return False
    return abs(lat) > 0.0001 and abs(lon) > 0.0001 and abs(lat) <= 90 and abs(lon) <= 180


def _last_valid_from_list(points):
    if not isinstance(points, list):
        return None
    for p in reversed(points):
        if _has_valid_coord(p):
            return p
    return None


class GpsController(QObject):
    fixChanged = pyqtSignal()
    mapTilesChanged = pyqtSignal()
    planChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._map_tile_rev = 0
        self._latitude = 0.0
        self._longitude = 0.0
        self._speed_kmh = 0.0
        self._altitude = 0.0
        self._satellites = 0
        self._course = 0.0
        self._fix_valid = False
        self._is_last_known = False
        self._status = "Waiting for GPS…"
        self._track_count = 0
        self._last_time = ""
        self._save_local_at = ""
        self._save_track_file_at = ""
        self._save_server_ok = False
        self._save_server_line = "Cloud: waiting…"

        # Plan vs Actual state (synced from backend in background thread)
        today_str = datetime.now().strftime("%Y-%m-%d")
        self._plan_lock = threading.Lock()
        self._plan_fetching = False
        self._pending_plan = None
        self._last_plan_fetch_ts = 0.0
        self._plan_from_date = today_str
        self._plan_to_date = today_str
        self._plan_data = self._load_plan_cache()
        self._plan_json = json.dumps(self._plan_data)
        self._plan_online = False
        self._plan_error = ""
        self._plan_fetched_at = ""
        try:
            self._plan_refresh_sec = max(
                10.0, float(os.environ.get("PLAN_VS_ACTUAL_REFRESH_SEC", "30"))
            )
        except ValueError:
            self._plan_refresh_sec = 30.0

        self._timer = QTimer(self)
        self._timer.setInterval(int(os.environ.get("GPS_UI_REFRESH_MS", "1000")))
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        # Thread-safe flag flipped by background tile downloaders; polled on Qt main thread.
        self._tiles_dirty = False
        self._map_tile_poll = QTimer(self)
        self._map_tile_poll.setInterval(350)
        self._map_tile_poll.timeout.connect(self._flush_map_tile_updates)
        self._map_tile_poll.start()
        try:
            from logic.map_tile_cache import register_tile_saved_hook

            register_tile_saved_hook(self._on_map_tile_saved)
        except Exception:
            pass
        self._refresh()
        QTimer.singleShot(1500, self._maybe_fetch_plan_vs_actual)

    def _load_plan_cache(self):
        if os.path.isfile(PLAN_VS_ACTUAL_JSON):
            try:
                with open(PLAN_VS_ACTUAL_JSON, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "hasPlan": False,
            "planDate": "",
            "assignedProjectName": "",
            "summary": {
                "plannedKm": 0,
                "actualKm": 0,
                "roadsPlanned": 0,
                "roadsCompleted": 0,
                "roadsPartial": 0,
                "roadsMissed": 0,
            },
            "plannedPolylines": [],
            "plannedRoads": [],
            "actualTrack": [],
            "message": "Waiting for plan sync…",
        }

    def _save_plan_cache(self, data):
        try:
            os.makedirs(os.path.dirname(PLAN_VS_ACTUAL_JSON), exist_ok=True)
            with open(PLAN_VS_ACTUAL_JSON, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    def _plan_fetch_worker(self):
        with self._plan_lock:
            from_d = self._plan_from_date
            to_d = self._plan_to_date
        try:
            from logic.backend_clinet import get_plan_vs_actual_for_machine
            from logic.machine_identity import read_or_create_machine_id

            mid = read_or_create_machine_id()
            if not mid:
                result = {"ok": False, "error": "machineId missing", "data": None}
            else:
                ok, code, parsed = get_plan_vs_actual_for_machine(
                    mid, from_date=from_d, to_date=to_d, timeout=8
                )
                if ok and isinstance(parsed, dict) and parsed.get("success") and isinstance(parsed.get("data"), dict):
                    data = parsed["data"]
                    if from_d == to_d == datetime.now().strftime("%Y-%m-%d"):
                        self._save_plan_cache(data)
                    result = {
                        "ok": True,
                        "error": "",
                        "data": data,
                        "fetchedAt": datetime.now().strftime("%H:%M:%S"),
                    }
                else:
                    msg = ""
                    if isinstance(parsed, dict):
                        msg = str(parsed.get("message") or parsed.get("error") or "")
                    if not msg:
                        msg = f"HTTP {code}" if code else "backend unreachable"
                    result = {"ok": False, "error": msg, "data": None}
        except Exception as exc:
            result = {"ok": False, "error": str(exc)[:100], "data": None}
        with self._plan_lock:
            self._pending_plan = result
            self._plan_fetching = False

    def _maybe_fetch_plan_vs_actual(self, force=False):
        now = time.time()
        with self._plan_lock:
            if self._plan_fetching:
                return
            if not force and (now - self._last_plan_fetch_ts) < self._plan_refresh_sec:
                return
            self._plan_fetching = True
            self._last_plan_fetch_ts = now
        threading.Thread(target=self._plan_fetch_worker, daemon=True, name="plan-vs-actual").start()

    def _drain_pending_plan(self):
        with self._plan_lock:
            pending = self._pending_plan
            self._pending_plan = None
        if pending is None:
            return
        if pending.get("ok") and isinstance(pending.get("data"), dict):
            self._plan_data = pending["data"]
            self._plan_json = json.dumps(self._plan_data)
            self._plan_online = True
            self._plan_error = ""
            self._plan_fetched_at = pending.get("fetchedAt") or ""
        else:
            self._plan_online = False
            self._plan_error = str(pending.get("error") or "offline")
        self.planChanged.emit()

    def _on_map_tile_saved(self, z, x, y):
        del z, x, y
        # Called from worker thread: never call QTimer.start() here!
        self._tiles_dirty = True

    def _flush_map_tile_updates(self):
        if self._tiles_dirty:
            self._tiles_dirty = False
            self._map_tile_rev += 1
            self.mapTilesChanged.emit()

    def _bump_map_tile_rev(self):
        self._map_tile_rev += 1
        self.mapTilesChanged.emit()

    @pyqtProperty(int, notify=mapTilesChanged)
    def mapTilesRevision(self):
        return self._map_tile_rev

    @pyqtProperty(bool, constant=True)
    def mapUsesGoogle(self):
        try:
            from logic.map_tile_cache import uses_google_maps_tiles

            return uses_google_maps_tiles()
        except Exception:
            return False

    def _refresh(self) -> None:
        self._drain_pending_plan()
        self._maybe_fetch_plan_vs_actual(force=False)
        changed = False
        try:
            from logic.gps_tracker import (
                get_cached_fix,
                get_nmea_stats,
                get_status,
                get_track_points,
                start_gps_tracker,
            )

            start_gps_tracker()
            fix = get_cached_fix()
            status = get_status()
            track = get_track_points(500)
        except Exception as exc:
            fix = None
            status = str(exc)[:80]
            track = []

        live_fix = fix if _has_valid_coord(fix) else None
        is_last_known = False
        json_row = None
        if os.path.isfile(GPS_LATEST_JSON):
            try:
                with open(GPS_LATEST_JSON, encoding="utf-8") as f:
                    json_row = json.load(f)
            except (OSError, json.JSONDecodeError):
                json_row = None

        if live_fix is None:
            if _has_valid_coord(json_row):
                fix = json_row
                is_last_known = True
            else:
                last_track_pt = _last_valid_from_list(track)
                if last_track_pt is not None:
                    fix = dict(last_track_pt)
                    fix["fix_valid"] = False
                    is_last_known = True
        else:
            fix = live_fix

        try:
            stats = get_nmea_stats()
            sats = max(
                int(stats.get("satellites") or 0),
                int(stats.get("in_view") or 0),
            )
            if sats != self._satellites:
                changed = True
            self._satellites = sats
        except Exception:
            pass

        if json_row:
            js = int(json_row.get("satellites") or 0)
            if js > self._satellites:
                self._satellites = js
                changed = True
            jst = json_row.get("status")
            if jst and jst != status:
                status = str(jst)
            rec = str(json_row.get("recorded_at") or "")
            if rec != self._save_local_at:
                self._save_local_at = rec
                changed = True
            backend = json_row.get("backend") or {}
            if isinstance(backend, dict):
                ok_srv = bool(backend.get("ok_gps") or backend.get("ok_pi"))
                if ok_srv != self._save_server_ok:
                    self._save_server_ok = ok_srv
                    changed = True
                if ok_srv:
                    srv_line = "Cloud sync: OK"
                elif backend.get("gps_status") == 404:
                    srv_line = "Cloud sync: API 404 (saved on device)"
                elif backend.get("errors"):
                    srv_line = "Cloud sync: pending (local file OK)"
                else:
                    srv_line = "Cloud sync: pending"
                if srv_line != self._save_server_line:
                    self._save_server_line = srv_line
                    changed = True

        if os.path.isfile(GPS_TRACK_JSON):
            try:
                with open(GPS_TRACK_JSON, encoding="utf-8") as f:
                    tr = json.load(f)
                upd = str(tr.get("updated_at") or "")
                if upd != self._save_track_file_at:
                    self._save_track_file_at = upd
                    changed = True
            except (OSError, json.JSONDecodeError):
                pass

        if fix and _has_valid_coord(fix):
            lat = float(fix.get("latitude") or 0)
            lon = float(fix.get("longitude") or 0)
            if lat != self._latitude or lon != self._longitude:
                changed = True
            self._latitude = lat
            self._longitude = lon
            self._speed_kmh = float(fix.get("speed_kmh") or 0)
            self._altitude = float(fix.get("altitude") or 0)
            if fix.get("satellites") is not None:
                self._satellites = int(fix.get("satellites") or 0)
            self._course = float(fix.get("course") or 0)
            fix_v = bool(fix.get("fix_valid", True)) and not is_last_known
            if (
                not is_last_known
                and not fix_v
                and abs(lat) > 0.0001
                and abs(lon) > 0.0001
                and self._satellites >= 4
            ):
                fix_v = True
            if self._fix_valid != fix_v:
                changed = True
            if self._is_last_known != is_last_known:
                changed = True
            self._fix_valid = fix_v
            self._is_last_known = is_last_known
            self._last_time = str(fix.get("timestamp") or fix.get("recorded_at") or "")
        else:
            if self._fix_valid or self._is_last_known:
                changed = True
            self._fix_valid = False
            self._is_last_known = False

        new_status = status or ("Fix OK" if self._fix_valid else "No fix")
        if new_status != self._status:
            changed = True
        self._status = new_status
        tc = len(track)
        if tc != self._track_count:
            self._track_count = tc
            changed = True

        if changed:
            self.fixChanged.emit()

    @pyqtProperty(bool, notify=fixChanged)
    def hasCoordinates(self):
        return abs(self._latitude) > 0.0001 and abs(self._longitude) > 0.0001

    @pyqtProperty(bool, notify=fixChanged)
    def fixValid(self):
        return self._fix_valid

    @pyqtProperty(bool, notify=fixChanged)
    def isLastKnown(self):
        return self._is_last_known

    @pyqtProperty(float, notify=fixChanged)
    def latitude(self):
        return self._latitude

    @pyqtProperty(float, notify=fixChanged)
    def longitude(self):
        return self._longitude

    @pyqtProperty(float, notify=fixChanged)
    def speedKmh(self):
        return self._speed_kmh

    @pyqtProperty(float, notify=fixChanged)
    def altitude(self):
        return self._altitude

    @pyqtProperty(int, notify=fixChanged)
    def satellites(self):
        return self._satellites

    @pyqtProperty(float, notify=fixChanged)
    def course(self):
        return self._course

    @pyqtProperty(str, notify=fixChanged)
    def statusText(self):
        return self._status

    @pyqtProperty(str, constant=True)
    def serialPortHint(self):
        nmea = os.environ.get("GPS_SERIAL_PORT", "/dev/ttyUSB1")
        at = os.environ.get("GPS_AT_PORT", "/dev/ttyUSB3")
        return f"NMEA {nmea} · AT {at} (Quectel GPS on ttyUSB1)"

    @pyqtProperty(str, notify=fixChanged)
    def lastTimestamp(self):
        return self._last_time

    @pyqtProperty(int, notify=fixChanged)
    def trackPointCount(self):
        return self._track_count

    @pyqtProperty(str, notify=fixChanged)
    def lastSavedAt(self):
        return _short_iso(self._save_local_at)

    @pyqtProperty(str, notify=fixChanged)
    def trackFileSavedAt(self):
        return _short_iso(self._save_track_file_at)

    @pyqtProperty(str, notify=fixChanged)
    def saveLocalLine(self):
        if not self._save_local_at:
            return "Local save: waiting for fix…"
        return (
            "Local save: data/gps_data/gps_latest.json · updated "
            + _short_iso(self._save_local_at)
        )

    @pyqtProperty(str, notify=fixChanged)
    def saveTrackLine(self):
        n = self._track_count
        if self._save_track_file_at:
            return (
                f"Route history: {n} points · gps_data/gps_track.json · "
                + _short_iso(self._save_track_file_at)
            )
        if n > 0:
            return f"Route history: {n} points (in memory, file every 10 points)"
        return "Route history: no points yet"

    @pyqtProperty(str, notify=fixChanged)
    def saveServerLine(self):
        return self._save_server_line

    @pyqtProperty(bool, notify=fixChanged)
    def saveServerOk(self):
        return self._save_server_ok

    @pyqtSlot(result=str)
    def trackPointsJson(self):
        try:
            from logic.gps_tracker import get_track_points

            return json.dumps(get_track_points(300))
        except Exception:
            return "[]"

    @pyqtSlot(result=str)
    def mapsUrl(self):
        if not self._fix_valid or abs(self._latitude) < 0.0001:
            return ""
        return (
            "https://www.openstreetmap.org/?mlat="
            f"{self._latitude:.6f}&mlon={self._longitude:.6f}#map=17/"
            f"{self._latitude:.6f}/{self._longitude:.6f}"
        )

    @pyqtSlot(int, int, int, result=str)
    def mapTileLocalUrl(self, z, x, y):
        """QML Image source via registered image://hmi-map provider (reliable on Pi)."""
        try:
            zi, xi, yi = int(z), int(x), int(y)
            return f"image://hmi-map/{zi}/{xi}/{yi}"
        except (TypeError, ValueError):
            return ""

    @pyqtSlot(int, int, int, result=bool)
    def isMapTileReady(self, z, x, y):
        """True once the real PNG/JPEG tile is downloaded and cached on disk."""
        try:
            from logic.map_tile_cache import is_tile_ready

            return bool(is_tile_ready(int(z), int(x), int(y)))
        except Exception:
            return False

    @pyqtSlot(int, int, int)
    def prefetchMapTiles(self, z, center_x, center_y):
        self.prefetchMapTilesRadius(z, center_x, center_y, 1)

    @pyqtSlot(int, int, int, int)
    def prefetchMapTilesRadius(self, z, center_x, center_y, radius):
        try:
            from logic.map_tile_cache import prefetch_tiles

            r = max(1, min(int(radius), 5))
            prefetch_tiles(int(z), int(center_x), int(center_y), radius=r)
        except Exception:
            pass

    @pyqtProperty(str, notify=planChanged)
    def planJson(self):
        return self._plan_json

    @pyqtProperty(bool, notify=planChanged)
    def hasPlan(self):
        return bool((self._plan_data or {}).get("hasPlan"))

    @pyqtProperty(bool, notify=planChanged)
    def planOnline(self):
        return bool(self._plan_online)

    @pyqtProperty(float, notify=planChanged)
    def planPlannedKm(self):
        s = (self._plan_data or {}).get("summary") or {}
        try:
            return float(s.get("plannedKm") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @pyqtProperty(float, notify=planChanged)
    def planActualKm(self):
        s = (self._plan_data or {}).get("summary") or {}
        try:
            return float(s.get("actualKm") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @pyqtProperty(str, notify=planChanged)
    def planSummaryText(self):
        d = self._plan_data or {}
        s = d.get("summary") or {}
        p_km = float(s.get("plannedKm") or 0.0)
        a_km = float(s.get("actualKm") or 0.0)
        r_done = int(s.get("roadsCompleted") or 0)
        r_tot = int(s.get("roadsPlanned") or 0)
        if not d.get("hasPlan"):
            msg = str(d.get("message") or "No daily plan")
            if a_km > 0:
                return f"{msg}  ·  Actual: {a_km:.2f} km"
            return msg
        proj = str(d.get("assignedProjectName") or "").strip()
        prefix = f"{proj}  ·  " if proj else ""
        return (
            f"{prefix}Plan: {p_km:.2f} km  ·  Actual: {a_km:.2f} km  ·  "
            f"Roads: {r_done}/{r_tot}"
        )

    @pyqtProperty(str, notify=planChanged)
    def planStatusText(self):
        if self._plan_online and self._plan_fetched_at:
            return f"Synced {self._plan_fetched_at}"
        if self._plan_error:
            has_cache = bool((self._plan_data or {}).get("planDate"))
            return f"Offline (cached)" if has_cache else f"Sync: {self._plan_error}"
        return "Syncing…"

    @pyqtSlot()
    def refreshPlanVsActual(self):
        self._maybe_fetch_plan_vs_actual(force=True)

    @pyqtProperty(str, notify=planChanged)
    def planFromDate(self):
        return self._plan_from_date

    @pyqtProperty(str, notify=planChanged)
    def planToDate(self):
        return self._plan_to_date

    @pyqtProperty(bool, notify=planChanged)
    def planIncludesToday(self):
        return self._plan_to_date >= datetime.now().strftime("%Y-%m-%d")

    @pyqtProperty(bool, notify=planChanged)
    def planFetching(self):
        with self._plan_lock:
            return bool(self._plan_fetching)

    @pyqtSlot(str, str)
    def setPlanDateRange(self, from_date, to_date):
        import re

        today_str = datetime.now().strftime("%Y-%m-%d")
        fd = str(from_date or "").strip()
        td = str(to_date or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", fd):
            fd = today_str
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", td):
            td = fd
        if fd > td:
            fd, td = td, fd
        with self._plan_lock:
            self._plan_from_date = fd
            self._plan_to_date = td
        self._maybe_fetch_plan_vs_actual(force=True)
        self.planChanged.emit()

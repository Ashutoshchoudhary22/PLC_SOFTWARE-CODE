import json
import os
import time
import threading
import urllib.error
import urllib.request
from datetime import datetime
import hardware.gpio_control as hw
from hardware.relay_io_map import relay_log
from hardware.can_sender import can_send, set_plc_suction_da0_ui, set_plc_da1_ui, set_suction_speed

# Runtime tracking (shared across all Machine instances)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_FILE = os.path.join(BASE_DIR, "data", "runtime_data", "runtime.json")
SESSIONS_FILE = os.path.join(BASE_DIR, "data", "suction_data", "suction_sessions.json")
MACHINE_INFO_FILE = os.path.join(BASE_DIR, "data", "machine_info.json")
def _production_run_log_url():
    """Node API — same base as get_backend_base() (logic.backend_clinet)."""
    from logic.backend_clinet import get_backend_base

    return f"{get_backend_base()}/api/production-run-log"

_suction_total_seconds = 0.0
_suction_start_time = None  # active litter-picker session (MCP 0x27 PB0 + PA0 air)
_pa0_fan_start_time = None  # follow-up / PA0-only suction without litter session rows
_daily_seconds = {}  # date_str "YYYY-MM-DD" -> seconds

# Per-cycle suction session log for Reports (start/stop + duration)
_suction_sessions = []  # list of dicts: {"date", "start", "stop", "duration_sec", "machine_id"}


# --- Litter = MCP2 0x27 PB0; sweeping = MCP2 0x27 PB1; suction motor = MCP1 PA0 ---
# HMI callbacks keep litter vs sweeping cards aligned when the other mode is forced off.
_sweeping_forced_off_ui = None
_litter_forced_off_ui = None
_litter_state = False
_sweeping_state = False

# State tracking for all functions
_left_extend_state = False
_left_retract_state = False
_right_extend_state = False
_right_retract_state = False
_front_up_state = False
_front_down_state = False
_rear_up_state = False
_rear_down_state = False

# CAN state tracking to avoid duplicate sends
_can_states = {
    0x01: None,  # SUCTION
    0x02: None,  # JET SPRAY
    0x03: None,  # BRUSH SPRAY
    0x04: None,  # DUMP UP
    0x05: None,  # DUMP DOWN
    0x06: None,  # GATE OPEN
    0x07: None,  # GATE CLOSE
    0x08: None,  # LEFT EXTEND
    0x09: None,  # LEFT RETRACT
    0x0A: None,  # RIGHT EXTEND
    0x0B: None,  # RIGHT RETRACT
    0x0C: None,  # REAR UP
    0x0D: None,  # REAR DOWN
    0x0E: None,  # FRONT UP
    0x0F: None,  # FRONT DOWN
    0x10: None,  # LITTER
    0x11: None,  # SWEEPING
    0x12: None,  # FCA OPEN
    0x13: None,  # FCA CLOSE
    0x14: None,  # FILTER MOTOR
    0x15: None,  # SUCTION SPEED
    0x16: None,  # EMERGENCY INPUT
    0x17: None,  # FRONT RIGHT BRUSH UP
    0x18: None,  # FRONT RIGHT BRUSH DOWN
    0x19: None,  # FRONT LEFT BRUSH MOTOR
    0x1A: None,  # FRONT RIGHT BRUSH MOTOR
    0x1B: None,  # REAR BRUSH MOTOR
}

_can_send_callback = None
_can_send_cancel_callback = None
_emergency_active = False
_emergency_shutdown = False


def is_emergency_active() -> bool:
    return bool(_emergency_active)


def can_send_allowed(state: int) -> bool:
    """While emergency latched, only OFF (0) frames may be sent."""
    if _emergency_active and not _emergency_shutdown:
        return int(state) == 0
    return True


def emergency_latch_begin() -> None:
    global _emergency_active
    _emergency_active = True


def emergency_shutdown_outputs(machine: "Machine") -> None:
    global _emergency_shutdown
    _emergency_shutdown = True
    try:
        machine.emergency_stop_all()
    finally:
        _emergency_shutdown = False


def emergency_activate(machine: "Machine") -> None:
    emergency_latch_begin()
    emergency_shutdown_outputs(machine)


def emergency_deactivate() -> None:
    global _emergency_active
    _emergency_active = False


def set_can_send_callback(callback):
    """Set the callback for sending CAN messages (for UI feedback)."""
    global _can_send_callback
    _can_send_callback = callback


def set_can_send_cancel_callback(callback):
    """Clear pending UI when CAN message was not queued (duplicate / bus full)."""
    global _can_send_cancel_callback
    _can_send_cancel_callback = callback


def _send_plc_for_hmi_cmd(cmd: int, state: int) -> None:
    """COOLMAY 0x102 from HMI32 cmd; rear 0x0C/0x0D skipped (handled in rear_brush_*)."""
    try:
        from hardware.hmi32_plc_mirror import mirror_hmi32_can_to_plc

        mirror_hmi32_can_to_plc(int(cmd), int(state))
    except Exception as exc:
        print(f"[PLC] mirror for cmd 0x{int(cmd) & 0xFF:02X} state={state}: {exc}")


def _send_can(cmd: int, state: int, force: bool = False):
    """Send CAN message and update UI feedback."""
    global _can_states, _can_send_callback, _can_send_cancel_callback
    if not can_send_allowed(state):
        if _can_send_cancel_callback:
            try:
                _can_send_cancel_callback(cmd)
            except Exception as e:
                print(f"[DEBUG] CAN UI cancel (emergency): {e}")
        return
    state_changed = force or _can_states.get(cmd) != state
  # PLC 0x102: always mirror OFF; mirror ON when command is new (momentary gates/brushes).
    if int(state) == 0:
        _send_plc_for_hmi_cmd(cmd, 0)
    elif state_changed:
        _send_plc_for_hmi_cmd(cmd, 1)
    if not state_changed:
        return
    if state_changed:
        if _can_send_callback:
            try:
                _can_send_callback(cmd, state)
            except Exception as e:
                print(f"[DEBUG] CAN UI callback error: {e}")
        send_force = force or (_can_states.get(cmd) == 1 and state == 0)
        sent = can_send(cmd, state, send_force)
        if not sent:
            if _can_send_cancel_callback:
                try:
                    _can_send_cancel_callback(cmd)
                except Exception as e:
                    print(f"[DEBUG] CAN UI cancel callback error: {e}")
            return
        try:
            from logic.socket_client import emit_can_command
            emit_can_command(cmd, state)
        except Exception:
            pass
        _can_states[cmd] = state


def _plc_front_brush_down(turn_on: bool) -> None:
    """Y001 FB DOWN — double-pulse both ON and OFF so Coolmay D800 latch never drops FB UP."""
    try:
        from hardware.coolmay_plc import send_plc_digital_output

        send_plc_digital_output("Y001", turn_on)
        time.sleep(0.03)
        send_plc_digital_output("Y001", turn_on)
    except Exception as exc:
        print(f"[PLC] Y001 {'ON' if turn_on else 'OFF'}: {exc}")


def _plc_exclusive_outputs(*, litter_on: bool) -> None:
    try:
        if litter_on:
            _plc_output_y("Y011", False)
            time.sleep(0.06)
            _plc_output_y("Y010", True)
        else:
            _plc_output_y("Y010", False)
            time.sleep(0.06)
            _plc_output_y("Y011", True)
    except Exception as exc:
        print(f"[PLC] litter/sweep exclusive: {exc}")


# Ladder D800 decode (COMPLETE LOGIC FIX): K11/K12 → M402, K13/K14 → M403.
# Y003 rung needs NC M402 — always RST opposite M before SET.
_REAR_K_RST_M403 = 0x0E  # K14
_REAR_K_SET_M402 = 0x0B  # K11
_REAR_K_RST_M402 = 0x0C  # K12
_REAR_K_SET_M403 = 0x0D  # K13


def rear_brush_stm32_enabled() -> bool:
    return os.environ.get("REAR_BRUSH_STM32", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _plc_d800_burst(k: int, *, pulses: int = 2, gap_s: float = 0.05) -> None:
    from hardware.coolmay_plc import send_plc_d800_k

    for i in range(max(1, int(pulses))):
        send_plc_d800_k(k)
        if i + 1 < pulses:
            time.sleep(gap_s)


def _plc_rear_brush_exclusive(*, up_on: bool) -> None:
    """RB UP = M402 ON (Y002 path). RB DOWN = M403 ON; M402 must be OFF first (ladder NC M402 on Y003)."""
    global _rear_up_state, _rear_down_state
    try:
        if up_on:
            if _rear_down_state:
                _plc_d800_burst(_REAR_K_RST_M403)
                time.sleep(0.12)
            _plc_d800_burst(_REAR_K_SET_M402)
        else:
            _plc_d800_burst(_REAR_K_RST_M402)
            time.sleep(0.12)
            _plc_d800_burst(_REAR_K_SET_M403)
    except Exception as exc:
        print(f"[PLC] rear brush exclusive: {exc}")


def _plc_rear_y(y_id: str, turn_on: bool) -> None:
    try:
        if y_id == "Y002":
            _plc_d800_burst(_REAR_K_RST_M402 if not turn_on else _REAR_K_SET_M402)
        elif y_id == "Y003":
            _plc_d800_burst(_REAR_K_RST_M403 if not turn_on else _REAR_K_SET_M403)
        else:
            _plc_output_y(y_id, turn_on)
    except Exception as exc:
        print(f"[PLC] {y_id} {'ON' if turn_on else 'OFF'}: {exc}")


def _plc_output_y(y_id: str, turn_on: bool) -> None:
    """PLC digital output via CAN 0x102 map; double-pulse ON/OFF with short gap for Coolmay D800 latch."""
    try:
        from hardware.coolmay_plc import send_plc_digital_output

        send_plc_digital_output(y_id, turn_on)
        time.sleep(0.025)
        send_plc_digital_output(y_id, turn_on)
    except Exception as exc:
        print(f"[PLC] {y_id} {'ON' if turn_on else 'OFF'}: {exc}")


def set_sweeping_forced_off_ui(cb):
    """Sweeper page: when litter picker turns on, force the SWEEPING card to show OFF."""
    global _sweeping_forced_off_ui
    _sweeping_forced_off_ui = cb


def set_litter_forced_off_ui(cb):
    """Sweeper page: when sweeping turns on, force LITTER PICKER card to show OFF."""
    global _litter_forced_off_ui
    _litter_forced_off_ui = cb


def _notify_sweeping_forced_off_ui():
    if _sweeping_forced_off_ui:
        try:
            _sweeping_forced_off_ui()
        except Exception:
            pass


def _notify_litter_forced_off_ui():
    if _litter_forced_off_ui:
        try:
            _litter_forced_off_ui()
        except Exception:
            pass


def _today_str():
    return datetime.now().strftime("%Y-%m-%d")


def _now_date_time():
    now = datetime.now()
    return now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S")


def _get_machine_id():
    """Load machine_id from machine_info.json; create stable auto ID if missing (see machine_identity)."""
    try:
        if os.path.exists(MACHINE_INFO_FILE):
            with open(MACHINE_INFO_FILE, "r") as f:
                data = json.load(f)
                mid = data.get("machineId") or data.get("machine_id", "") or ""
                if mid:
                    return str(mid).strip()
    except Exception:
        pass
    try:
        from logic.machine_identity import read_or_create_machine_id

        return read_or_create_machine_id()
    except Exception:
        return ""


def _load_runtime():
    """Load saved suction runtime from file."""
    global _suction_total_seconds, _daily_seconds
    try:
        if os.path.exists(RUNTIME_FILE):
            with open(RUNTIME_FILE, "r") as f:
                data = json.load(f)
                _suction_total_seconds = float(data.get("suction_total_seconds", 0))
                _daily_seconds = data.get("daily_seconds", {})
                if not isinstance(_daily_seconds, dict):
                    _daily_seconds = {}
                _daily_seconds = {k: float(v) for k, v in _daily_seconds.items()}
    except Exception:
        pass


def _save_runtime():
    """Save suction runtime to file and day-wise data/runtime_data/runtimeDD-MM-YYYY.json."""
    global _suction_total_seconds, _suction_start_time, _pa0_fan_start_time, _daily_seconds
    try:
        total = _suction_total_seconds
        if _suction_start_time is not None:
            total += time.time() - _suction_start_time
        if _pa0_fan_start_time is not None:
            total += time.time() - _pa0_fan_start_time
        data = {
            "suction_total_seconds": total,
            "daily_seconds": _daily_seconds,
        }
        os.makedirs(os.path.dirname(RUNTIME_FILE), exist_ok=True)
        with open(RUNTIME_FILE, "w") as f:
            json.dump(data, f, indent=2)
        try:
            from logic.daily_json_store import atomic_write_json, daily_json_path

            now_dt = datetime.now()
            today_iso = now_dt.strftime("%Y-%m-%d")
            day_payload = {
                "date": today_iso,
                "daily_seconds": float(_daily_seconds.get(today_iso, 0.0)),
                "suction_total_seconds": total,
            }
            atomic_write_json(daily_json_path("runtime_data", "runtime", now_dt), day_payload)
        except Exception:
            pass
    except Exception:
        pass


def _load_sessions():
    """Load per-cycle suction sessions from file."""
    global _suction_sessions
    try:
        if os.path.exists(SESSIONS_FILE):
            with open(SESSIONS_FILE, "r") as f:
                data = json.load(f)
                if isinstance(data, list):
                    _suction_sessions = data
                else:
                    _suction_sessions = []
    except Exception:
        _suction_sessions = []


def _save_sessions():
    """Persist per-cycle suction sessions to file and day-wise data/suction_data/suctionDD-MM-YYYY.json."""
    try:
        os.makedirs(os.path.dirname(SESSIONS_FILE), exist_ok=True)
        with open(SESSIONS_FILE, "w") as f:
            json.dump(_suction_sessions, f, indent=2)
        try:
            from logic.daily_json_store import atomic_write_json, daily_json_path, parse_date_obj

            grouped = {}
            for s in _suction_sessions:
                if not isinstance(s, dict):
                    continue
                dt = parse_date_obj(s.get("date"))
                key = dt.strftime("%d-%m-%Y")
                grouped.setdefault(key, (dt, []))[1].append(s)
            for dt, items in grouped.values():
                atomic_write_json(daily_json_path("suction_data", "suction", dt), items)
        except Exception:
            pass
    except Exception:
        pass


def sync_suction_sessions_to_api():
    """POST each completed, unsynced suction session to production-run-log API (one log per request) in a separate thread."""
    def _do_sync():
        global _suction_sessions
        synced_any = False
        for s in _suction_sessions:
            if s.get("synced"):
                continue
            stop_val = s.get("stop")
            if not stop_val:
                continue
            machine_id = str(s.get("machine_id") or s.get("machineId", "") or "")
            date_val = s.get("date", "")
            start_val = s.get("start", "")
            duration_sec = float(s.get("duration_sec", 0) or 0)
            if not all([machine_id, date_val, start_val]):
                continue
            total_sec = int(round(duration_sec))
            hours = total_sec // 3600
            minutes = (total_sec % 3600) // 60
            seconds = total_sec % 60
            formatted = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            payload = {
                "machine_id": machine_id,
                "date": date_val,
                "start_time": start_val,
                "stop_time": stop_val,
                "total_running_time": total_sec,
                "total_running_time_formatted": formatted,
            }
            try:
                req = urllib.request.Request(
                    _production_run_log_url(),
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if 200 <= resp.status < 300:
                        s["synced"] = True
                        synced_any = True
            except urllib.error.HTTPError as e:
                if e.fp:
                    e.read()
            except (urllib.error.URLError, Exception):
                pass
        if synced_any:
            _save_sessions()
    threading.Thread(target=_do_sync, daemon=True).start()


_load_runtime()
_load_sessions()


def save_runtime():
    """Persist runtime to file (call periodically or on shutdown)."""
    _save_runtime()
    _save_sessions()


def get_suction_runtime_seconds():
    """Total suction running time in seconds (for Reports)."""
    global _suction_total_seconds, _suction_start_time, _pa0_fan_start_time
    total = _suction_total_seconds
    if _suction_start_time is not None:
        total += time.time() - _suction_start_time
    if _pa0_fan_start_time is not None:
        total += time.time() - _pa0_fan_start_time
    return total


def get_suction_runtime_hours():
    """Total suction running time in hours (for Reports)."""
    return get_suction_runtime_seconds() / 3600.0


def get_daily_runtimes():
    """List of (date_str, seconds) sorted by date, for chart. Includes today's live total."""
    global _suction_total_seconds, _suction_start_time, _pa0_fan_start_time, _daily_seconds
    result = dict(_daily_seconds)
    today = _today_str()
    if _suction_start_time is not None:
        result[today] = result.get(today, 0) + (time.time() - _suction_start_time)
    if _pa0_fan_start_time is not None:
        result[today] = result.get(today, 0) + (time.time() - _pa0_fan_start_time)
    return sorted(result.items(), key=lambda x: x[0])


def get_suction_sessions(limit=None):
    """Return list of suction sessions for reports.

    Each entry: {"date", "start", "stop", "duration_sec", "machine_id"}
    """
    global _suction_sessions, _suction_start_time
    sessions = list(_suction_sessions)

    # If suction currently running, update the last open session's duration for display
    if _suction_start_time is not None and sessions:
        last = sessions[-1]
        if last.get("stop") is None and last.get("date") and last.get("start"):
            try:
                dt = datetime.strptime(
                    f"{last['date']} {last['start']}", "%Y-%m-%d %H:%M:%S"
                )
                last = dict(last)
                last["duration_sec"] = (datetime.now() - dt).total_seconds()
                sessions[-1] = last
            except Exception:
                pass

    if limit is not None:
        sessions = sessions[-int(limit) :]
    return sessions


def get_litter_state() -> bool:
    """Return current state of litter picker."""
    global _litter_state
    return _litter_state


def get_sweeping_state() -> bool:
    """Return current state of auto sweeping."""
    global _sweeping_state
    return _sweeping_state


def get_left_extend_state() -> bool:
    global _left_extend_state
    return _left_extend_state


def get_left_retract_state() -> bool:
    global _left_retract_state
    return _left_retract_state


def get_right_extend_state() -> bool:
    global _right_extend_state
    return _right_extend_state


def get_right_retract_state() -> bool:
    global _right_retract_state
    return _right_retract_state


def get_front_up_state() -> bool:
    global _front_up_state
    return _front_up_state


def get_front_down_state() -> bool:
    global _front_down_state
    return _front_down_state


def get_rear_up_state() -> bool:
    global _rear_up_state
    return _rear_up_state


def get_rear_down_state() -> bool:
    global _rear_down_state
    return _rear_down_state


def apply_optimistic_hmi_state(cmd: int, state: int) -> None:
    """Latch HMI get*State() as soon as the button is pressed (before the machine queue)."""
    global _litter_state, _sweeping_state
    global _left_extend_state, _left_retract_state
    global _right_extend_state, _right_retract_state
    global _front_up_state, _front_down_state
    global _rear_up_state, _rear_down_state
    on = int(state) == 1
    c = int(cmd) & 0xFF
    if c == 0x10:
        _litter_state = on
        if on:
            _sweeping_state = False
    elif c == 0x11:
        _sweeping_state = on
        if on:
            _litter_state = False
    elif c == 0x08:
        _left_extend_state = on
        if on:
            _left_retract_state = False
    elif c == 0x09:
        _left_retract_state = on
        if on:
            _left_extend_state = False
    elif c == 0x0A:
        _right_extend_state = on
        if on:
            _right_retract_state = False
    elif c == 0x0B:
        _right_retract_state = on
        if on:
            _right_extend_state = False
    elif c == 0x0E:
        _front_up_state = on
        if on:
            _front_down_state = False
    elif c == 0x0F:
        _front_down_state = on
        if on:
            _front_up_state = False
    elif c == 0x0C:
        _rear_up_state = on
        if on:
            _rear_down_state = False
    elif c == 0x0D:
        _rear_down_state = on
        if on:
            _rear_up_state = False




class Machine:
    def emergency_stop_all(self) -> None:
        """Turn off every machine output (CAN + local relays). Used for HMI emergency."""
        global _can_states
        self.force_zero_suction_pwm_hw()
        try:
            self.suction_off()
        except Exception:
            pass
        try:
            self.jet_off()
            self.spray_off()
            self.vacuum_off()
            self.filter_clean_off()
            self.auto_sweeping_off()
            self.litter_picker_off()
            self.dump_up_off()
            self.dump_down_off()
            self.dump_left_off()
            self.gate_open_off()
            self.gate_close_off()
            self.brush_down_off()
            self.brush_up_off()
            self.rear_brush_down_off()
            self.rear_brush_up_off()
            self.brush_left_left_off()
            self.brush_left_right_off()
            self.brush_right_left_off()
            self.brush_right_right_off()
        except Exception as exc:
            print(f"[DEBUG] emergency_stop_all partial error: {exc}")
        try:
            self.suction_set_da0_ui(0)
            self.suction_set_speed(0)
        except Exception:
            pass
        for cmd in (0x17, 0x18, 0x19, 0x1A, 0x1B):
            _send_can(cmd, 0, force=True)
        for cmd in range(0x39, 0x41):
            can_send(cmd, 0, force=True)
            _can_states[cmd] = 0
        for cmd in list(_can_states.keys()):
            _can_states[cmd] = 0 if cmd != 0x16 else _can_states.get(cmd)

    # ----- MCP2 @ 0x27: litter PB0, sweeping PB1 -----

    def _litter_relay_line_off(self):
        try:
            hw.interlock(hw.LITTER_ON, hw.LITTER_OFF)
        except Exception:
            pass
        try:
            hw.LITTER_ON.off()
        except Exception:
            pass

    def _litter_relay_line_on(self):
        try:
            hw.interlock(hw.LITTER_ON, hw.LITTER_OFF)
        except Exception:
            pass
        hw.LITTER_ON.on()

    def _sweep_relay_line_off(self):
        try:
            hw.interlock(hw.SWEEP_ON, hw.SWEEP_OFF)
        except Exception:
            pass
        try:
            hw.SWEEP_ON.off()
        except Exception:
            pass

    def _sweep_relay_line_on(self):
        try:
            hw.interlock(hw.SWEEP_ON, hw.SWEEP_OFF)
        except Exception:
            pass
        hw.SWEEP_ON.on()

    def _turn_off_sweeping_for_litter(self):
        """Turn sweeping relay (PB1) off when starting litter; sync SWEEPING card."""
        global _sweeping_state
        print(f"AUTO SWEEPING OFF{relay_log('SWEEP_ON')}")
        self._sweep_relay_line_off()
        _send_can(0x11, 0, force=True)
        _can_states[0x11] = 0
        _sweeping_state = False
        _notify_sweeping_forced_off_ui()

    def _stop_litter_picker_before_starting_sweeping(self):
        """Ensure litter PB0 is off before sweeping (PA0 suction left alone)."""
        global _litter_state
        if _suction_start_time is not None:
            self.litter_picker_off()
        else:
            print(f"LITTER PICKER OFF{relay_log('LITTER_ON')}")
            self._litter_relay_line_off()
            _send_can(0x10, 0, force=True)
            _can_states[0x10] = 0
            _litter_state = False

    def _accrue_pa0_fan_only_if_running(self):
        """Fold follow-up PA0-only runtime into totals before starting a litter session."""
        global _pa0_fan_start_time, _suction_total_seconds, _daily_seconds
        if _pa0_fan_start_time is None:
            return
        delta = time.time() - _pa0_fan_start_time
        _pa0_fan_start_time = None
        _suction_total_seconds += delta
        today = _today_str()
        _daily_seconds[today] = _daily_seconds.get(today, 0) + delta

    def force_zero_suction_pwm_hw(self):
        """Zero suction PWM state; force hardware suction off."""
        try:
            self.suction_set_da0_ui(0, force=True)
        except Exception:
            pass
        try:
            hw.SUCTION.off()
            su = hw.SUCTION
            if hasattr(su, "_value"):
                su._value = 0.0
        except Exception:
            pass

    # ===== LITTER PICKER (MCP 0x27 PB0 = LITTER_ON only — no PA0 suction here) =====
    def litter_picker_on(self):
        global _suction_start_time, _suction_sessions, _litter_state
        self._accrue_pa0_fan_only_if_running()
        self._turn_off_sweeping_for_litter()
        time.sleep(0.06)
        self._litter_relay_line_on()
        # force=True so repeated presses always send CAN 0x200 + PLC 0x102;
        # follow with double-pulse Y010 ON for Coolmay D800 latch reliability.
        _send_can(0x10, 1, force=True)
        _plc_output_y("Y010", True)
        _can_states[0x10] = 1
        _can_states[0x11] = 0
        _litter_state = True
        if _suction_start_time is None:
            _suction_start_time = time.time()
            date_str, time_str = _now_date_time()
            machine_id = _get_machine_id()
            _suction_sessions.append(
                {
                    "date": date_str,
                    "start": time_str,
                    "stop": None,
                    "duration_sec": 0.0,
                    "machine_id": machine_id,
                }
            )
            _save_sessions()
            try:
                from logic.socket_client import emit_suction_start
                emit_suction_start(date_str, time_str)
            except Exception:
                pass

    def litter_picker_off(self):
        global _suction_total_seconds, _suction_start_time, _daily_seconds, _suction_sessions, _litter_state
        self._litter_relay_line_off()
        _send_can(0x10, 0, force=True)
        _plc_output_y("Y010", False)
        _can_states[0x10] = 0
        _litter_state = False
        if _suction_start_time is not None:
            delta = time.time() - _suction_start_time
            _suction_total_seconds += delta
            today = _today_str()
            _daily_seconds[today] = _daily_seconds.get(today, 0) + delta
            _suction_start_time = None

            date_val = None
            start_val = None
            stop_val = None
            if _suction_sessions:
                last = _suction_sessions[-1]
                if last.get("stop") is None:
                    _, time_str = _now_date_time()
                    last["stop"] = time_str
                    last["duration_sec"] = float(last.get("duration_sec", 0.0)) + float(
                        delta
                    )
                    date_val = last.get("date")
                    start_val = last.get("start")
                    stop_val = time_str
            _save_sessions()
            if date_val and start_val and stop_val:
                try:
                    total_sec = int(round(delta))
                    hh = total_sec // 3600
                    mm = (total_sec % 3600) // 60
                    ss = total_sec % 60
                    formatted = f"{hh:02d}:{mm:02d}:{ss:02d}"
                    from logic.socket_client import emit_suction_stop
                    emit_suction_stop(date_val, start_val, stop_val, delta, formatted)
                except Exception:
                    pass
            sync_suction_sessions_to_api()
        _save_runtime()

    # ===== SUCTION MOTOR (MCP 0x26 PA0 PWM only — e.g. follow-up slider) =====
    def suction_on(self):
        global _pa0_fan_start_time
        hw.SUCTION.on()
        _send_can(0x01, 1, force=True)
        _plc_output_y("Y025", True)
        if _pa0_fan_start_time is None:
            _pa0_fan_start_time = time.time()

    def suction_set_power(self, volts: float):
        """Adjust suction PWM using 0–3.3 V-equivalent input from UI slider."""
        try:
            hw.set_suction_power(volts)
        except Exception:
            pass

    def suction_off(self):
        global _pa0_fan_start_time, _suction_total_seconds, _daily_seconds
        self.suction_set_da0_ui(0, force=True)
        hw.SUCTION.off()
        _send_can(0x01, 0, force=True)
        _plc_output_y("Y025", False)
        if _pa0_fan_start_time is not None:
            delta = time.time() - _pa0_fan_start_time
            _pa0_fan_start_time = None
            _suction_total_seconds += delta
            today = _today_str()
            _daily_seconds[today] = _daily_seconds.get(today, 0) + delta
        _save_runtime()

    def suction_set_da0_ui(self, ui: int, *, force: bool = False) -> None:
        """Slider 0–4000 → CAN 0x102 K53; DA0 on screen comes back via 0x101 telemetry."""
        set_plc_suction_da0_ui(int(ui), force=force)

    def da1_set_ui(self, ui: int, *, force: bool = False) -> None:
        """Slider 0–4000 → CAN 0x102 K54; DA1 on screen comes back via 0x103 D16."""
        set_plc_da1_ui(int(ui), force=force)

    def suction_set_speed(self, percent: int):
        """Legacy 0–100 % command; STM32 0x15 if enabled. Prefer suction_set_da0_ui for PLC."""
        set_suction_speed(percent)

    # ===== JET =====
    def jet_on(self):
        hw.JET.on()
        _send_can(0x02, 1, force=True)
        _plc_output_y("Y021", True)

    def jet_off(self):
        hw.JET.off()
        _send_can(0x02, 0, force=True)
        _plc_output_y("Y021", False)

    # ===== BRUSH SPRAY =====
    def spray_on(self):
        hw.BRUSH_SPRAY.on()
        _send_can(0x03, 1, force=True)
        _plc_output_y("Y022", True)

    def spray_off(self):
        hw.BRUSH_SPRAY.off()
        _send_can(0x03, 0, force=True)
        _plc_output_y("Y022", False)

    # ===== VACUUM SYSTEM (independent of sweeping) =====
    def vacuum_on(self):
        # print(f"VACUUM ON{relay_log('VACUUM')}")
        hw.VACUUM.on()

    def vacuum_off(self):
        # print(f"VACUUM OFF{relay_log('VACUUM')}")
        hw.VACUUM.off()

    # ===== FILTER CLEAN → PLC Y027 / Y030 / Y031 (no STM32 0x12–0x14) =====
    def _plc_filter_all_off(self) -> None:
        _plc_output_y("Y027", False)
        _plc_output_y("Y030", False)
        _plc_output_y("Y031", False)

    def filter_clean_phase_purge(self):
        """Y027 FCA OPEN on; Y030/Y031 off — 5s purge on HMI."""
        _plc_output_y("Y030", False)
        _plc_output_y("Y031", False)
        time.sleep(0.05)
        _plc_output_y("Y027", True)

    def filter_clean_phase_motor(self):
        """Y031 FILTER MOTOR on; Y027 off."""
        _plc_output_y("Y027", False)
        _plc_output_y("Y030", False)
        time.sleep(0.05)
        _plc_output_y("Y031", True)

    def filter_clean_phase_user_stopped(self):
        """Y031 off; Y030 FCA CLOSE on."""
        _plc_output_y("Y027", False)
        _plc_output_y("Y031", False)
        time.sleep(0.05)
        _plc_output_y("Y030", True)

    def filter_clean_phase_finish(self):
        """Y030 close off."""
        _plc_output_y("Y030", False)

    def filter_clean_off(self):
        """Master reset — all filter PLC outputs off."""
        self._plc_filter_all_off()

    # ===== AUTO SWEEPING (MCP2 0x27 PB1 — exclusive with litter PB0 in software) =====
    def auto_sweeping_on(self):
        global _sweeping_state
        self._stop_litter_picker_before_starting_sweeping()
        _notify_litter_forced_off_ui()
        time.sleep(0.06)
        self._sweep_relay_line_on()
        # force=True so repeated presses always send CAN 0x200 + PLC 0x102;
        # follow with double-pulse Y011 ON for Coolmay D800 latch reliability.
        _send_can(0x11, 1, force=True)
        _plc_output_y("Y011", True)
        _can_states[0x11] = 1
        _can_states[0x10] = 0
        _sweeping_state = True

    def auto_sweeping_off(self):
        global _sweeping_state
        self._sweep_relay_line_off()
        _send_can(0x11, 0, force=True)
        _plc_output_y("Y011", False)
        _can_states[0x11] = 0
        _sweeping_state = False

    # ===== DUMP MOMENTARY =====
    def dump_up_on(self):
        _plc_output_y("Y015", False)
        _can_states[0x05] = 0
        time.sleep(0.04)
        hw.DUMP_UP.on()
        _plc_output_y("Y014", True)
        _send_can(0x04, 1, force=True)

    def dump_up_off(self):
        hw.DUMP_UP.off()
        _plc_output_y("Y014", False)
        _send_can(0x04, 0, force=True)

    def dump_down_on(self):
        _plc_output_y("Y014", False)
        _can_states[0x04] = 0
        time.sleep(0.04)
        hw.DUMP_DOWN.on()
        _plc_output_y("Y015", True)
        _send_can(0x05, 1, force=True)

    def dump_down_off(self):
        hw.DUMP_DOWN.off()
        _plc_output_y("Y015", False)
        _send_can(0x05, 0, force=True)

    def dump_left_on(self):
        hw.DUMP_LEFT.on()

    def dump_left_off(self):
        hw.DUMP_LEFT.off()

    # ===== GATE MOMENTARY =====
    def gate_open_on(self):
        _plc_output_y("Y013", False)
        _can_states[0x07] = 0
        time.sleep(0.04)
        hw.GATE_OPEN.on()
        _plc_output_y("Y012", True)
        _send_can(0x06, 1, force=True)

    def gate_open_off(self):
        hw.GATE_OPEN.off()
        _plc_output_y("Y012", False)
        _send_can(0x06, 0, force=True)

    def gate_close_on(self):
        _plc_output_y("Y012", False)
        _can_states[0x06] = 0
        time.sleep(0.04)
        hw.GATE_CLOSE.on()
        _plc_output_y("Y013", True)
        _send_can(0x07, 1, force=True)

    def gate_close_off(self):
        hw.GATE_CLOSE.off()
        _plc_output_y("Y013", False)
        _send_can(0x07, 0, force=True)

    # ===== BRUSH UP / DOWN (Front) — print opposite OFF first, then commanded ON =====
    def brush_down(self):
        global _front_up_state, _front_down_state
        # print(f"BRUSH UP OFF (Front){relay_log('FRONT_UP')}")
        hw.FRONT_UP.off()
        _front_up_state = False
        _plc_front_brush_down(True)
        hw.FRONT_DOWN.on()
        _send_can(0x0F, 1, force=True)
        _can_states[0x0E] = 0
        _front_down_state = True

    def brush_up(self):
        global _front_up_state, _front_down_state
        hw.FRONT_DOWN.off()
        _front_down_state = False
        _plc_front_brush_down(False)
        time.sleep(0.05)
        hw.FRONT_UP.on()
        _send_can(0x0E, 1, force=True)
        _can_states[0x0F] = 0
        _front_up_state = True

    def brush_down_off(self):
        global _front_down_state
        # print(f"BRUSH DOWN OFF (Front){relay_log('FRONT_DOWN')}")
        hw.FRONT_DOWN.off()
        _plc_front_brush_down(False)
        _send_can(0x0F, 0, force=True)
        _front_down_state = False

    def brush_up_off(self):
        global _front_up_state
        # print(f"BRUSH UP OFF (Front){relay_log('FRONT_UP')}")
        hw.FRONT_UP.off()
        _send_can(0x0E, 0, force=True)
        _front_up_state = False

    # ===== BRUSH UP / DOWN (Rear) — PLC Y002/Y003 first, then STM32 0x200 =====
    def rear_brush_down(self):
        global _rear_up_state, _rear_down_state
        _rear_up_state = False
        _plc_rear_brush_exclusive(up_on=False)
        time.sleep(0.1)
        _rear_down_state = True
        if rear_brush_stm32_enabled():
            hw.REAR_UP.off()
            hw.REAR_DOWN.on()
            _send_can(0x0C, 0, force=True)
            _send_can(0x0D, 1, force=True)

    def rear_brush_up(self):
        global _rear_up_state, _rear_down_state
        _rear_down_state = False
        _plc_rear_brush_exclusive(up_on=True)
        time.sleep(0.1)
        _rear_up_state = True
        if rear_brush_stm32_enabled():
            hw.REAR_DOWN.off()
            hw.REAR_UP.on()
            _send_can(0x0D, 0, force=True)
            _send_can(0x0C, 1, force=True)

    def rear_brush_down_off(self):
        global _rear_down_state
        _plc_rear_y("Y003", False)
        time.sleep(0.05)
        _rear_down_state = False
        if rear_brush_stm32_enabled():
            hw.REAR_DOWN.off()
            _send_can(0x0D, 0, force=True)

    def rear_brush_up_off(self):
        global _rear_up_state
        _plc_rear_y("Y002", False)
        time.sleep(0.05)
        _rear_up_state = False
        if rear_brush_stm32_enabled():
            hw.REAR_UP.off()
            _send_can(0x0C, 0, force=True)

    # ===== LEFT EXTRACT / RETRACT — opposite OFF first (only sleep if opposite was ON), then ON =====
    def brush_left_extract_on(self):
        """One machine-queue job: retract off then extract on (PLC + CAN)."""
        global _left_extend_state, _left_retract_state
        was_retract = bool(_left_retract_state)
        hw.LEFT_RETRACT.off()
        _left_retract_state = False
        if was_retract:
            _plc_output_y("Y005", False)
            _send_can(0x09, 0, force=True)
            _can_states[0x09] = 0
            time.sleep(0.02)
        hw.LEFT_EXTEND.on()
        _plc_output_y("Y004", True)
        _send_can(0x08, 1, force=True)
        _left_extend_state = True

    def brush_left_extract_off(self):
        global _left_extend_state
        hw.LEFT_EXTEND.off()
        _plc_output_y("Y004", False)
        _send_can(0x08, 0, force=True)
        _left_extend_state = False

    def brush_left_retract_on(self):
        global _left_extend_state, _left_retract_state
        was_extend = bool(_left_extend_state)
        hw.LEFT_EXTEND.off()
        _left_extend_state = False
        if was_extend:
            _plc_output_y("Y004", False)
            _send_can(0x08, 0, force=True)
            _can_states[0x08] = 0
            time.sleep(0.02)
        hw.LEFT_RETRACT.on()
        _plc_output_y("Y005", True)
        _send_can(0x09, 1, force=True)
        _left_retract_state = True

    def brush_left_retract_off(self):
        global _left_retract_state
        hw.LEFT_RETRACT.off()
        _plc_output_y("Y005", False)
        _send_can(0x09, 0, force=True)
        _left_retract_state = False

    def brush_left_left_on(self):
        self.brush_left_extract_on()

    def brush_left_left_off(self):
        self.brush_left_extract_off()

    def brush_left_right_on(self):
        self.brush_left_retract_on()

    def brush_left_right_off(self):
        self.brush_left_retract_off()

    # ===== RIGHT EXTRACT / RETRACT — opposite OFF first (only sleep if opposite was ON), then ON =====
    def brush_right_extract_on(self):
        global _right_extend_state, _right_retract_state
        was_retract = bool(_right_retract_state)
        hw.RIGHT_RETRACT.off()
        _right_retract_state = False
        if was_retract:
            _plc_output_y("Y007", False)
            _send_can(0x0B, 0, force=True)
            _can_states[0x0B] = 0
            time.sleep(0.02)
        hw.RIGHT_EXTEND.on()
        _plc_output_y("Y006", True)
        _send_can(0x0A, 1, force=True)
        _right_extend_state = True

    def brush_right_extract_off(self):
        global _right_extend_state
        hw.RIGHT_EXTEND.off()
        _plc_output_y("Y006", False)
        _send_can(0x0A, 0, force=True)
        _right_extend_state = False

    def brush_right_retract_on(self):
        global _right_extend_state, _right_retract_state
        was_extend = bool(_right_extend_state)
        hw.RIGHT_EXTEND.off()
        _right_extend_state = False
        if was_extend:
            _plc_output_y("Y006", False)
            _send_can(0x0A, 0, force=True)
            _can_states[0x0A] = 0
            time.sleep(0.02)
        hw.RIGHT_RETRACT.on()
        _plc_output_y("Y007", True)
        _send_can(0x0B, 1, force=True)
        _right_retract_state = True

    def brush_right_retract_off(self):
        global _right_retract_state
        hw.RIGHT_RETRACT.off()
        _plc_output_y("Y007", False)
        _send_can(0x0B, 0, force=True)
        _right_retract_state = False

    def brush_right_left_on(self):
        self.brush_right_extract_on()

    def brush_right_left_off(self):
        self.brush_right_extract_off()

    def brush_right_right_on(self):
        self.brush_right_retract_on()

    def brush_right_right_off(self):
        self.brush_right_retract_off()
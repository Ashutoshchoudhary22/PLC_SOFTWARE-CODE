"""
COOLMAY CX3G PLC digital outputs over CAN (ID 0x102, 8-byte DLC, command in byte 0).
Uses the shared can0 send path from can_sender (non-blocking queue, same bus lock as HMI32).
Does not infer physical output state from successful transmission.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Callable, Dict, List

from hardware.plc_output_map import PLC_DIGITAL_OUTPUTS, command_byte_for, row_for_y, qml_output_rows
from hardware.can_sender import enqueue_can_frame, is_can_bus_ready, _get_timestamp_ms, _push_message_log

PLC_CAN_ID = 0x102
PLC_DA0_CAN_ID = int(os.environ.get("PLC_DA0_CAN_ID", "0x102"), 0)
PLC_DA1_CAN_ID = int(os.environ.get("PLC_DA1_CAN_ID", "0x102"), 0)
PLC_DLC = 8
# Suction / DA0: HMI UI 0–4000 = PLC D8050 0–4000 (0–5 V AO).
PLC_DA0_SET_CMD = int(os.environ.get("PLC_DA0_SET_CMD", "53"), 0)  # 0x35 / K53
PLC_DA0_RAW_MAX = 4000
PLC_DA0_UI_MAX = int(os.environ.get("PLC_DA0_UI_MAX", "4000"))
# DA1: same 0–4000 scale → D8051. Same CAN 0x102 as DA0 (D8442=K258), command K54 (0x36).
PLC_DA1_SET_CMD = int(os.environ.get("PLC_DA1_SET_CMD", "54"), 0)  # 0x36 / K54
PLC_DA1_RAW_MAX = 4000
PLC_DA1_UI_MAX = int(os.environ.get("PLC_DA1_UI_MAX", "4000"))

_last_da0_raw = -1
_last_da0_tx = 0.0
_da0_lock = threading.Lock()
_last_da1_raw = -1
_last_da1_tx = 0.0
_da1_lock = threading.Lock()

# Per-output last TX metadata: idle | queued | sent | failed
_tx_status: Dict[str, dict] = {}
# Last commanded ON/OFF per Y (monitor / socket — TX success, not verified on machine).
_commanded_on: Dict[str, bool] = {}
_status_lock = threading.Lock()
_result_callbacks: List[Callable[[str, bool, str, bool], None]] = []


def _default_tx_row() -> dict:
    return {
        "status": "idle",
        "last_cmd": 0,
        "last_turn_on": None,
        "last_error": "",
        "last_tx_time": "",
    }


def register_plc_tx_result_callback(callback: Callable[[str, bool, str, bool], None]) -> None:
    """callback(y_id, turn_on, message, success) — may run on CAN worker thread."""
    _result_callbacks.append(callback)


def _notify_result(y_id: str, turn_on: bool, message: str, success: bool) -> None:
    for cb in _result_callbacks:
        try:
            cb(y_id, turn_on, message, success)
        except Exception as exc:
            print(f"[PLC] result callback error: {exc}")


def _set_tx_status(y_id: str, **fields) -> None:
    with _status_lock:
        row = _tx_status.setdefault(y_id, _default_tx_row())
        row.update(fields)


def get_tx_status(y_id: str) -> dict:
    with _status_lock:
        return dict(_tx_status.get(y_id, _default_tx_row()))


def get_tx_status_text(y_id: str) -> str:
    st = get_tx_status(y_id)
    code = st.get("status", "idle")
    if code == "idle":
        return "No command sent"
    if code == "queued":
        return "Sending…"
    if code == "sent":
        cmd = st.get("last_cmd", 0)
        on = st.get("last_turn_on")
        side = "ON" if on else "OFF"
        return f"TX OK (cmd {cmd} {side}) — not verified on machine"
    if code == "failed":
        err = st.get("last_error") or "Send failed"
        return f"TX failed: {err}"
    return str(code)


def plc_can_interface_ready() -> bool:
    return is_can_bus_ready()


def plc_suction_da0_enabled() -> bool:
    return os.environ.get("PLC_SUCTION_DA0", "1").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def plc_da1_enabled() -> bool:
    return os.environ.get("PLC_DA1", "1").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def suction_ui_to_d8050(ui: int) -> int:
    """Map Operations suction slider scale (0–PLC_DA0_UI_MAX) to D8050."""
    u = max(0, min(PLC_DA0_UI_MAX, int(ui)))
    if PLC_DA0_UI_MAX <= 0:
        return 0
    return int(round(u * PLC_DA0_RAW_MAX / float(PLC_DA0_UI_MAX)))


def d8050_to_suction_ui(raw: int) -> int:
    """Inverse map for display (matches plc_telemetry)."""
    r = max(0, min(PLC_DA0_RAW_MAX, int(raw)))
    if PLC_DA0_RAW_MAX <= 0:
        return 0
    return int(round(r * PLC_DA0_UI_MAX / float(PLC_DA0_RAW_MAX)))


def suction_percent_to_d8050(percent: int) -> int:
    """Legacy 0–100 % → D8050 (STM32 path); prefer suction_ui_to_d8050 from Operations."""
    p = max(0, min(100, int(percent)))
    return suction_ui_to_d8050(int(round(p * PLC_DA0_UI_MAX / 100.0)))


def send_plc_da0_raw(raw: int, *, force: bool = False) -> bool:
    """
    Queue DA0 setpoint on CAN PLC_DA0_CAN_ID (default 0x102).
    Frame: byte0=K53, byte1=0, byte2-3=D8050 uint16 LE.
    Coolmay packs CAN as 16-bit words, so this yields D800=53, D801=D8050.
    """
    global _last_da0_raw, _last_da0_tx
    if not plc_suction_da0_enabled():
        return False

    value = max(0, min(PLC_DA0_RAW_MAX, int(raw)))
    if value == 0:
        force = True
    now = time.monotonic()
    with _da0_lock:
        if not force and _last_da0_raw == value and (now - _last_da0_tx) < 0.2:
            return True
        if (
            not force
            and _last_da0_raw >= 0
            and abs(value - _last_da0_raw) < 4
            and (now - _last_da0_tx) < 0.06
        ):
            return True
        _last_da0_raw = value
        _last_da0_tx = now

    cmd_byte = int(PLC_DA0_SET_CMD) & 0xFF
    lo = value & 0xFF
    hi = (value >> 8) & 0xFF
    # Pad byte so D800=K53 (like digital K1=0x01 0x00), D801=full D8050 word.
    payload = [cmd_byte, 0, lo, hi] + [0] * (PLC_DLC - 4)

    if not plc_can_interface_ready():
        try:
            from app.can_setup import ensure_can_link_up

            ensure_can_link_up()
        except Exception:
            pass
    if not plc_can_interface_ready():
        print("[PLC] DA0 TX skipped — CAN bus not ready")
        return False

    ui_scale = d8050_to_suction_ui(value)
    print(
        f"[PLC] queue DA0 id=0x{int(PLC_DA0_CAN_ID):03X} D8050={value} ui={ui_scale} "
        f"cmd=0x{cmd_byte:02X}"
    )
    entry = {
        "timestamp": _get_timestamp_ms(),
        "arbitration_id": int(PLC_DA0_CAN_ID),
        "data": payload,
        "type": "plc",
        "direction": "ui",
        "name": f"DA0 set ui={ui_scale} (D8050={value})",
        "da0_raw": value,
        "da0_ui": ui_scale,
        "cmd_byte": cmd_byte,
    }
    _push_message_log(entry)

    return enqueue_can_frame(int(PLC_DA0_CAN_ID), payload)


def send_plc_da0_from_suction_ui(ui: int, *, force: bool = False) -> bool:
    ui_clamped = max(0, min(PLC_DA0_UI_MAX, int(ui)))
    if ui_clamped == 0:
        force = True
    return send_plc_da0_raw(suction_ui_to_d8050(ui_clamped), force=force)


def send_plc_da0_from_suction_percent(percent: int) -> bool:
    return send_plc_da0_from_suction_ui(int(round(percent * PLC_DA0_UI_MAX / 100.0)))


def da1_ui_to_d8051(ui: int) -> int:
    u = max(0, min(PLC_DA1_UI_MAX, int(ui)))
    if PLC_DA1_UI_MAX <= 0:
        return 0
    return int(round(u * PLC_DA1_RAW_MAX / float(PLC_DA1_UI_MAX)))


def d8051_to_da1_ui(raw: int) -> int:
    r = max(0, min(PLC_DA1_RAW_MAX, int(raw)))
    if PLC_DA1_RAW_MAX <= 0:
        return 0
    return int(round(r * PLC_DA1_UI_MAX / float(PLC_DA1_RAW_MAX)))


def last_da1_raw() -> int:
    with _da1_lock:
        return int(_last_da1_raw)


def send_plc_da1_raw(raw: int, *, force: bool = False) -> bool:
    """
    Queue DA1 setpoint on CAN PLC_DA1_CAN_ID (default 0x102; D8442=K258).
    Frame: byte0=K54, byte1=0, byte2-3=D8051 uint16 LE.
    Coolmay packs CAN as 16-bit words, so this yields D800=54, D801=D8051
    if the PLC RX ID (D8442) actually accepts this frame.
    """
    global _last_da1_raw, _last_da1_tx
    if not plc_da1_enabled():
        return False

    value = max(0, min(PLC_DA1_RAW_MAX, int(raw)))
    if value == 0:
        force = True
    now = time.monotonic()
    with _da1_lock:
        if not force and _last_da1_raw == value and (now - _last_da1_tx) < 0.2:
            return True
        if (
            not force
            and _last_da1_raw >= 0
            and abs(value - _last_da1_raw) < 4
            and (now - _last_da1_tx) < 0.06
        ):
            return True
        _last_da1_raw = value
        _last_da1_tx = now

    cmd_byte = int(PLC_DA1_SET_CMD) & 0xFF
    lo = value & 0xFF
    hi = (value >> 8) & 0xFF
    payload = [cmd_byte, 0, lo, hi] + [0] * (PLC_DLC - 4)

    if not plc_can_interface_ready():
        try:
            from app.can_setup import ensure_can_link_up

            ensure_can_link_up()
        except Exception:
            pass
    if not plc_can_interface_ready():
        print("[PLC] DA1 TX skipped — CAN bus not ready")
        return False

    ui_scale = d8051_to_da1_ui(value)
    print(
        f"[PLC] queue DA1 id=0x{int(PLC_DA1_CAN_ID):03X} D8051={value} ui={ui_scale} "
        f"cmd=0x{cmd_byte:02X}"
    )
    entry = {
        "timestamp": _get_timestamp_ms(),
        "arbitration_id": int(PLC_DA1_CAN_ID),
        "data": payload,
        "type": "plc",
        "direction": "ui",
        "name": f"DA1 set ui={ui_scale} (D8051={value})",
        "da1_raw": value,
        "da1_ui": ui_scale,
        "cmd_byte": cmd_byte,
    }
    _push_message_log(entry)

    return enqueue_can_frame(int(PLC_DA1_CAN_ID), payload)


def send_plc_da1_from_ui(ui: int, *, force: bool = False) -> bool:
    ui_clamped = max(0, min(PLC_DA1_UI_MAX, int(ui)))
    if ui_clamped == 0:
        force = True
    return send_plc_da1_raw(da1_ui_to_d8051(ui_clamped), force=force)


def _plc_log(
    y_id: str,
    cmd_byte: int,
    turn_on: bool,
    *,
    direction: str = "tx",
    error: bool = False,
    error_msg: str = "",
) -> None:
    row = row_for_y(y_id)
    m = row["m"] if row else "?"
    label = f"{y_id} → {m} {'ON' if turn_on else 'OFF'}"
    data = [cmd_byte & 0xFF] + [0] * (PLC_DLC - 1)
    entry = {
        "timestamp": _get_timestamp_ms(),
        "arbitration_id": PLC_CAN_ID,
        "data": data,
        "type": "plc",
        "direction": direction,
        "y_id": y_id,
        "m_coil": m,
        "cmd_byte": cmd_byte,
        "turn_on": turn_on,
        "name": label,
    }
    if error:
        entry["error"] = True
        entry["error_msg"] = error_msg
    _push_message_log(entry)


def _on_frame_success(meta: dict) -> None:
    y_id = meta["y_id"]
    turn_on = meta["turn_on"]
    cmd_byte = meta["cmd_byte"]
    ts = _get_timestamp_ms()
    _set_tx_status(
        y_id,
        status="sent",
        last_cmd=cmd_byte,
        last_turn_on=turn_on,
        last_error="",
        last_tx_time=ts,
    )
    with _status_lock:
        _commanded_on[y_id] = bool(turn_on)
    _plc_log(y_id, cmd_byte, turn_on, direction="tx")
    msg = f"CAN 0x{PLC_CAN_ID:03X} cmd {cmd_byte} queued on bus (not verified on PLC)"
    _notify_result(y_id, turn_on, msg, True)


def _on_frame_fail(meta: dict, reason: str) -> None:
    y_id = meta["y_id"]
    turn_on = meta["turn_on"]
    cmd_byte = meta["cmd_byte"]
    _set_tx_status(y_id, status="failed", last_error=reason, last_turn_on=turn_on, last_cmd=cmd_byte)
    _plc_log(y_id, cmd_byte, turn_on, direction="tx", error=True, error_msg=reason)
    _notify_result(y_id, turn_on, reason, False)


def send_plc_d800_k(k: int) -> bool:
    """One D800 ladder key on CAN 0x102 (byte0 = K value). Used for ordered SET/RST bursts."""
    cmd_byte = int(k) & 0xFF
    payload = [cmd_byte] + [0] * (PLC_DLC - 1)
    if not plc_can_interface_ready():
        try:
            from app.can_setup import ensure_can_link_up

            ensure_can_link_up()
        except Exception:
            pass
    if not plc_can_interface_ready():
        print(f"[PLC] D800 K{cmd_byte} skipped — CAN bus not ready")
        return False
    print(f"[PLC] queue D800 K{cmd_byte} id=0x{PLC_CAN_ID:03X} byte=0x{cmd_byte:02X}")
    entry = {
        "timestamp": _get_timestamp_ms(),
        "arbitration_id": PLC_CAN_ID,
        "data": payload,
        "type": "plc",
        "direction": "ui",
        "cmd_byte": cmd_byte,
        "name": f"D800 K{cmd_byte}",
    }
    _push_message_log(entry)
    return enqueue_can_frame(PLC_CAN_ID, payload)


def send_plc_digital_output(y_id: str, turn_on: bool) -> bool:
    """
    Queue a PLC output command. Returns True if accepted for transmit (async).
  False if mapping unknown, bus not ready, or queue rejected.
    """
    y_key = (y_id or "").strip().upper()
    cmd_byte = command_byte_for(y_key, turn_on)
    if cmd_byte is None:
        _notify_result(y_key, turn_on, f"Unknown PLC output {y_id}", False)
        return False

    if not plc_can_interface_ready():
        try:
            from app.can_setup import ensure_can_link_up

            ensure_can_link_up()
        except Exception:
            pass
    if not plc_can_interface_ready():
        reason = "CAN bus not ready (can0)"
        _set_tx_status(y_key, status="failed", last_error=reason)
        _plc_log(y_key, cmd_byte, turn_on, direction="ui", error=True, error_msg=reason)
        _notify_result(y_key, turn_on, reason, False)
        return False

    meta = {"y_id": y_key, "turn_on": bool(turn_on), "cmd_byte": cmd_byte}
    payload = [cmd_byte & 0xFF] + [0] * (PLC_DLC - 1)
    _set_tx_status(y_key, status="queued", last_cmd=cmd_byte, last_turn_on=turn_on, last_error="")
    _plc_log(y_key, cmd_byte, turn_on, direction="ui")

    print(
        f"[PLC] queue TX id=0x{PLC_CAN_ID:03X} "
        f"{y_key} {'ON' if turn_on else 'OFF'} byte=0x{cmd_byte:02X}"
    )
    ok = enqueue_can_frame(
        PLC_CAN_ID,
        payload,
        on_success=lambda m=meta: _on_frame_success(m),
        on_fail=lambda reason, m=meta: _on_frame_fail(m, reason),
    )
    if not ok:
        reason = "CAN send queue full"
        _on_frame_fail(meta, reason)
        return False
    return True


def get_commanded_digital_outputs() -> Dict[str, bool]:
    """Y001… last ON/OFF sent on CAN 0x102 (for remote monitor)."""
    with _status_lock:
        return {y: bool(v) for y, v in _commanded_on.items()}


def outputs_for_qml() -> List[dict]:
    return qml_output_rows()


def output_count() -> int:
    return len(PLC_DIGITAL_OUTPUTS)
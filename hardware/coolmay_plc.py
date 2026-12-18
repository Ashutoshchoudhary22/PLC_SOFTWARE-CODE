"""
COOLMAY CX3G PLC digital outputs over CAN (ID 0x102, 8-byte DLC, command in byte 0).
Uses the shared can0 send path from can_sender (non-blocking queue, same bus lock as HMI32).
Does not infer physical output state from successful transmission.
"""

from __future__ import annotations

import threading
from typing import Callable, Dict, List

from hardware.plc_output_map import PLC_DIGITAL_OUTPUTS, command_byte_for, row_for_y, qml_output_rows
from hardware.can_sender import enqueue_can_frame, is_can_bus_ready, _get_timestamp_ms, _push_message_log

PLC_CAN_ID = 0x102
PLC_DLC = 8

# Per-output last TX metadata: idle | queued | sent | failed
_tx_status: Dict[str, dict] = {}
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


def outputs_for_qml() -> List[dict]:
    return qml_output_rows()


def output_count() -> int:
    return len(PLC_DIGITAL_OUTPUTS)
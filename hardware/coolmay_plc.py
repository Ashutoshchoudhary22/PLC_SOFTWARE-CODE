"""
COOLMAY CX3G PLC digital outputs over CAN (ID 0x102, 8-byte DLC, command in byte 0).
Uses the shared can0 send path from can_sender (non-blocking queue, same bus lock as HMI32).
Does not infer physical output state from successful transmission.

Edit PLC_DIGITAL_OUTPUTS for site labels and requires_confirm_on (motors / actuators).
"""

from __future__ import annotations

import threading
from typing import Callable, Dict, List, Optional, TypedDict

from hardware.can_sender import enqueue_can_frame, is_can_bus_ready, _get_timestamp_ms, _push_message_log

PLC_CAN_ID = 0x102
PLC_DLC = 8


class PlcOutputRow(TypedDict):
    y: str
    m: str
    on_cmd: int
    off_cmd: int
    description: str
    requires_confirm_on: bool


PLC_DIGITAL_OUTPUTS: List[PlcOutputRow] = [
    {"y": "Y001", "m": "M510", "on_cmd": 9, "off_cmd": 10, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y002", "m": "M511", "on_cmd": 11, "off_cmd": 12, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y003", "m": "M512", "on_cmd": 13, "off_cmd": 14, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y004", "m": "M513", "on_cmd": 15, "off_cmd": 16, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y005", "m": "M514", "on_cmd": 17, "off_cmd": 18, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y006", "m": "M515", "on_cmd": 19, "off_cmd": 20, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y007", "m": "M516", "on_cmd": 21, "off_cmd": 22, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y010", "m": "M517", "on_cmd": 23, "off_cmd": 24, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y011", "m": "M518", "on_cmd": 25, "off_cmd": 26, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y012", "m": "M519", "on_cmd": 27, "off_cmd": 28, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y013", "m": "M520", "on_cmd": 29, "off_cmd": 30, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y014", "m": "M521", "on_cmd": 31, "off_cmd": 32, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y015", "m": "M522", "on_cmd": 33, "off_cmd": 34, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y016", "m": "M523", "on_cmd": 35, "off_cmd": 36, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y017", "m": "M524", "on_cmd": 37, "off_cmd": 38, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y020", "m": "M525", "on_cmd": 39, "off_cmd": 40, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y021", "m": "M526", "on_cmd": 41, "off_cmd": 42, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y022", "m": "M527", "on_cmd": 43, "off_cmd": 44, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y023", "m": "M528", "on_cmd": 45, "off_cmd": 46, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y024", "m": "M529", "on_cmd": 47, "off_cmd": 48, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y025", "m": "M530", "on_cmd": 49, "off_cmd": 50, "description": "PLC output", "requires_confirm_on": True},
    {"y": "Y026", "m": "M531", "on_cmd": 51, "off_cmd": 52, "description": "PLC output", "requires_confirm_on": True},
]

_BY_Y: Dict[str, PlcOutputRow] = {row["y"]: row for row in PLC_DIGITAL_OUTPUTS}


def row_for_y(y_id: str) -> Optional[PlcOutputRow]:
    return _BY_Y.get((y_id or "").strip().upper())


def command_byte_for(y_id: str, turn_on: bool) -> Optional[int]:
    row = row_for_y(y_id)
    if not row:
        return None
    return int(row["on_cmd"] if turn_on else row["off_cmd"])


def _qml_output_rows() -> List[dict]:
    out: List[dict] = []
    for row in PLC_DIGITAL_OUTPUTS:
        out.append(
            {
                "yId": row["y"],
                "mCoil": row["m"],
                "onCmd": row["on_cmd"],
                "offCmd": row["off_cmd"],
                "description": row["description"],
                "requiresConfirmOn": 1 if row["requires_confirm_on"] else 0,
            }
        )
    return out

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
    return _qml_output_rows()


def output_count() -> int:
    return len(PLC_DIGITAL_OUTPUTS)
"""
Plate inputs F_IN01–F_IN10 (0x31–0x3A): live wire level (momentary).

- Wire to GND / active → ON (green), mapped output ON.
- Wire open → OFF (red), mapped output OFF.
- UI follows live pin state (no toggle latch).
"""

from typing import Any, Dict, Optional

from app.worker import run_machine_background
from hardware.digital_inputs import (
    PLATE_FUNCTION_BY_CMD,
    index_for_cmd,
    is_plate_toggle_cmd,
    label_for_cmd,
    pin_for_cmd,
)
from logic.machine_logic import _send_can

_last_level: Dict[int, int] = {}


def get_plate_latched_state(cmd: int) -> Optional[int]:
    """Current held wire level 0/1 for F_IN01–10 (legacy name)."""
    c = int(cmd)
    if not is_plate_toggle_cmd(c):
        return None
    return int(_last_level.get(c, 0))


def handle_plate_input_status(cmd: int, state: int, bridge: Any) -> Optional[int]:
    """Process one 0x202 F_IN update. Returns live UI level for F_IN01–10."""
    c = int(cmd)
    if not is_plate_toggle_cmd(c):
        return None

    st = 1 if int(state) else 0
    prev = int(_last_level.get(c, -1))
    if prev == st:
        return st

    _last_level[c] = st
    _on_level_change(c, st, bridge)

    idx = index_for_cmd(c) or 0
    label = label_for_cmd(c)
    pin = pin_for_cmd(c)

    try:
        bridge.plateInputChanged.emit(idx, st, label)
    except Exception:
        pass

    if st == 1:
        bridge.commandErrorOccurred.emit(
            f"Plate ON (wire held): {label} ({pin})", "warning"
        )
    else:
        bridge.commandErrorOccurred.emit(
            f"Plate OFF (wire open): {label} ({pin})", "warning"
        )

    return st


def _on_level_change(cmd: int, level_on: int, bridge: Any) -> None:
    func = PLATE_FUNCTION_BY_CMD.get(int(cmd))
    if not func:
        return

    machine = bridge.machine
    on = bool(level_on)

    if func == "emergency":
        if on:
            if not bridge.isEmergencyActive():
                bridge.emergencyStop()
        else:
            if bridge.isEmergencyActive():
                bridge.emergencyRelease()
        return

    if func == "filter_open":
        if on:
            run_machine_background("plate_filter_open", machine.filter_clean_phase_purge)
        else:
            run_machine_background("plate_filter_off", machine.filter_clean_off)
        return

    if func == "fl_brush_on":
        run_machine_background(
            "plate_fl_brush", lambda: _send_can(0x19, 1 if on else 0, force=not on)
        )
        return
    if func == "fr_brush_on":
        run_machine_background(
            "plate_fr_brush", lambda: _send_can(0x1A, 1 if on else 0, force=not on)
        )
        return
    if func in ("rl_brush_on", "rr_brush_on"):
        run_machine_background(
            "plate_rear_brush", lambda: _send_can(0x1B, 1 if on else 0, force=not on)
        )
        return

    if func == "dump_up_limit":
        if on:
            run_machine_background("plate_dump_up_lim", machine.dump_up_off)
        return
    if func == "dump_down_limit":
        if on:
            run_machine_background("plate_dump_down_lim", machine.dump_down_off)
        return
    if func == "gate_open_limit":
        if on:
            run_machine_background("plate_gate_open_lim", machine.gate_open_off)
        return
    if func == "gate_close_limit":
        if on:
            run_machine_background("plate_gate_close_lim", machine.gate_close_off)
        return
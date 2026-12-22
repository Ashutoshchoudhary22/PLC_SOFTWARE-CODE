"""Mirror HMI32 UI (CAN 0x200) to COOLMAY PLC (CAN 0x102)."""

import os
from typing import Dict

# HMI 0x0C = rear UP, but PLC Y002 OFF is also 0x0C (K12 RST M511).
# Never mirror 0x0C/0x0D — machine_logic sends Y002/Y003 on/off bytes.
_SKIP_MIRROR_CMDS = {0x0C, 0x0D}

HMI32_CMD_TO_PLC_Y: Dict[int, str] = {
    0x0F: "Y001",
    0x08: "Y004",
    0x09: "Y005",
    0x0A: "Y006",
    0x0B: "Y007",
    0x10: "Y010",
    0x11: "Y011",
    0x06: "Y012",
    0x07: "Y013",
    0x04: "Y014",
    0x05: "Y015",
    0x01: "Y025",
    0x02: "Y021",
    0x03: "Y022",
    0x12: "Y027",
    0x13: "Y030",
    0x14: "Y031",
}


def plc_mirror_enabled() -> bool:
    return os.environ.get("PLC_MIRROR_HMI32", "1").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def mirror_hmi32_can_to_plc(cmd: int, state: int) -> bool:
    if not plc_mirror_enabled():
        return False
    cmd_b = int(cmd) & 0xFF
    if cmd_b in _SKIP_MIRROR_CMDS:
        return False
    y_id = HMI32_CMD_TO_PLC_Y.get(cmd_b)
    if not y_id:
        return False
    try:
        from app.can_setup import ensure_can_link_up
        from hardware.coolmay_plc import command_byte_for, send_plc_digital_output

        ensure_can_link_up()
        on = bool(int(state))
        b = command_byte_for(y_id, on)
        print(
            f"[PLC] mirror HMI32 0x{int(cmd) & 0xFF:02X} "
            f"{'ON' if on else 'OFF'} -> {y_id} byte 0x{(b or 0):02X}"
        )
        return send_plc_digital_output(y_id, on)
    except Exception as exc:
        print(f"[PLC] mirror error: {exc}")
        return False

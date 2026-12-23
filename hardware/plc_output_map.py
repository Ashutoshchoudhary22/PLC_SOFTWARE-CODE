"""
COOLMAY CX3G digital outputs — CAN command bytes on ID 0x102 (first data byte).
Edit descriptions / requires_confirm_on for site-specific motor and actuator outputs.
"""

from typing import Dict, List, Optional, TypedDict


class PlcOutputRow(TypedDict):
    y: str
    m: str
    on_cmd: int
    off_cmd: int
    description: str
    requires_confirm_on: bool


# CAN 0x102 — first data byte (cansend can0 102#<byte>00000000000000)
# m = coil that drives Y in COMPLETE LOGIC FIX (not sequential M510–Y001).
PLC_DIGITAL_OUTPUTS: List[PlcOutputRow] = [
    {"y": "Y001", "m": "M401", "on_cmd": 0x09, "off_cmd": 0x0A, "description": "FB DOWN", "requires_confirm_on": True},
    {"y": "Y002", "m": "M402", "on_cmd": 0x0B, "off_cmd": 0x0C, "description": "RB UP", "requires_confirm_on": True},
    {"y": "Y003", "m": "M403", "on_cmd": 0x0D, "off_cmd": 0x0E, "description": "RB DOWN", "requires_confirm_on": True},
    {"y": "Y004", "m": "M500", "on_cmd": 0x0F, "off_cmd": 0x10, "description": "LB EXTRACT", "requires_confirm_on": True},
    {"y": "Y005", "m": "M501", "on_cmd": 0x11, "off_cmd": 0x12, "description": "LB RETRACT", "requires_confirm_on": True},
    {"y": "Y006", "m": "M550", "on_cmd": 0x13, "off_cmd": 0x14, "description": "RB EXTRACT", "requires_confirm_on": True},
    {"y": "Y007", "m": "M451", "on_cmd": 0x15, "off_cmd": 0x16, "description": "RB RETRACT", "requires_confirm_on": True},
    {"y": "Y010", "m": "M455", "on_cmd": 0x17, "off_cmd": 0x18, "description": "LITTER MODE", "requires_confirm_on": True},
    {"y": "Y011", "m": "M454", "on_cmd": 0x19, "off_cmd": 0x1A, "description": "SWEEP MODE", "requires_confirm_on": True},
    {"y": "Y012", "m": "M504", "on_cmd": 0x1B, "off_cmd": 0x1C, "description": "GT OP", "requires_confirm_on": True},
    {"y": "Y013", "m": "M505", "on_cmd": 0x1D, "off_cmd": 0x1E, "description": "GT CL", "requires_confirm_on": True},
    {"y": "Y014", "m": "M506", "on_cmd": 0x1F, "off_cmd": 0x20, "description": "TNK UP", "requires_confirm_on": True},
    {"y": "Y015", "m": "M507", "on_cmd": 0x21, "off_cmd": 0x22, "description": "TNK DOWN", "requires_confirm_on": True},
    {"y": "Y016", "m": "M404", "on_cmd": 0x23, "off_cmd": 0x24, "description": "FB MTR", "requires_confirm_on": True},
    {"y": "Y017", "m": "M409", "on_cmd": 0x25, "off_cmd": 0x26, "description": "RB MTR", "requires_confirm_on": True},
    {"y": "Y020", "m": "M408", "on_cmd": 0x27, "off_cmd": 0x28, "description": "RLR B MTR", "requires_confirm_on": True},
    {"y": "Y021", "m": "M508", "on_cmd": 0x29, "off_cmd": 0x2A, "description": "JET", "requires_confirm_on": False},
    {"y": "Y022", "m": "M509", "on_cmd": 0x2B, "off_cmd": 0x2C, "description": "SPRAY", "requires_confirm_on": False},
    {"y": "Y023", "m": "M510", "on_cmd": 0x2D, "off_cmd": 0x2E, "description": "FLOOD LIGHT", "requires_confirm_on": False},
    {"y": "Y024", "m": "M511", "on_cmd": 0x2F, "off_cmd": 0x30, "description": "BRUSH LIGHT", "requires_confirm_on": False},
    {"y": "Y025", "m": "M512", "on_cmd": 0x31, "off_cmd": 0x32, "description": "VAC", "requires_confirm_on": True},
    {"y": "Y026", "m": "M513", "on_cmd": 0x33, "off_cmd": 0x34, "description": "ENGINE START", "requires_confirm_on": True},
    # Filter clean on PLC (octal: no Y028/Y029; site labels Y027/Y028/Y029 → Y027/Y030/Y031)
    {"y": "Y027", "m": "M532", "on_cmd": 0x37, "off_cmd": 0x38, "description": "FCA OPEN", "requires_confirm_on": True},
    {"y": "Y030", "m": "M533", "on_cmd": 0x39, "off_cmd": 0x3A, "description": "FCA CLOSE", "requires_confirm_on": True},
    {"y": "Y031", "m": "M534", "on_cmd": 0x3B, "off_cmd": 0x3C, "description": "FILTER MOTOR", "requires_confirm_on": True},
]

_BY_Y: Dict[str, PlcOutputRow] = {row["y"]: row for row in PLC_DIGITAL_OUTPUTS}


def row_for_y(y_id: str) -> Optional[PlcOutputRow]:
    return _BY_Y.get((y_id or "").strip().upper())


def command_byte_for(y_id: str, turn_on: bool) -> Optional[int]:
    row = row_for_y(y_id)
    if not row:
        return None
    return int(row["on_cmd"] if turn_on else row["off_cmd"])


def qml_output_rows() -> List[dict]:
    """Rows for QML ListModel (camelCase keys)."""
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
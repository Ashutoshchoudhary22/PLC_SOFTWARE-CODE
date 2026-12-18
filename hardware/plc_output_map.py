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


# Y numbering matches PLC ladder coils (M510–M531).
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
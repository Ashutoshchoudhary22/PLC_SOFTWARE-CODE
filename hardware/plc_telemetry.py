"""
COOLMAY CX3G PLC telemetry on CAN (standard 11-bit, 8-byte DLC).

ID 0x105 default (env PLC_TELEMETRY_CAN_ID; was 0x101) — temperature + D200 count + DA0:

  Bytes 0–1 : AD0 as int16 LE, °C * 10   (249 → 24.9 °C)
  Bytes 2–3 : AD1 as int16 LE, °C * 10
  Bytes 4–5 : D612 — ladder MOV D200 D612 (do not overwrite with D8051 if DA1 mirrors DA0)
  Bytes 6–7 : DA0 uint16 LE (D8050, PLC 0–4000 → UI 0–4000)

  Until the PLC ladder is updated, a legacy 0x101 frame with two IEEE
  float32 LE temperatures is still accepted (D200 stays invalid).

ID 0x106 default (env PLC_AD2_CAN_ID) — AD2 is a 0–5 V input, not PT100:

  Bytes 0–1 : AD2 raw uint16 LE (D8032, 0–4095 = 0–5 V)
  Bytes 2–7 : ignored
  Volts = raw * PLC_AD2_VOLT_MAX / PLC_AD2_FULL_SCALE

ID 0x103 — D14 block (same 4 words the old RS2 D14 K4 sent):

  Bytes 0–1 : D14 uint16 LE
  Bytes 2–3 : D15 uint16 LE
  Bytes 4–5 : D16 uint16 LE  (DA1 / D8051 after ladder MOV D8051 D16)
  Bytes 6–7 : D17 uint16 LE

Verify:
  candump -t a can0,101:7FF
  candump -t a can0,103:7FF

Env:
  PLC_TELEMETRY_CAN_ID=0x105
  PLC_AD2_CAN_ID=0x106
  PLC_D14_CAN_ID=0x103
  PLC_101_WORD3=d200 | da1   (default d200 when PLC_DA1_MIRROR_DA0=1)
  PLC_D200_FROM_D14=1        (also take count from 0x103 D14 word)
  PLC_TELEM_DECODE=auto | float32_le | int32_le
  PLC_TELEM_INT32_DIVISOR=1
"""

from __future__ import annotations

import math
import os
import struct
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from hardware.d200_rpm import invalidate_d200_rpm, on_d200_count

def _parse_can_id(env_key: str, default: int) -> int:
    raw = os.environ.get(env_key, "").strip()
    if not raw:
        return default
    try:
        return int(raw, 0)
    except ValueError:
        return default


PLC_TELEMETRY_CAN_ID = _parse_can_id("PLC_TELEMETRY_CAN_ID", 0x105)
PLC_AD2_CAN_ID = _parse_can_id("PLC_AD2_CAN_ID", 0x106)
PLC_D14_CAN_ID = _parse_can_id("PLC_D14_CAN_ID", 0x103)
_STALE_AFTER_SEC = float(os.environ.get("PLC_TELEM_STALE_SEC", "5.0"))
_TEMP_X10_SCALE = 10.0

_lock = threading.Lock()
_ad0_c: Optional[float] = None
_ad1_c: Optional[float] = None
_ad2_c: Optional[float] = None
_d200_count: Optional[int] = None
_da0_raw: Optional[int] = None
_da1_raw: Optional[int] = None
_d14_words: List[int] = [0, 0, 0, 0]
_ad0_valid = False
_ad1_valid = False
_ad2_valid = False
_d200_valid = False
_da0_valid = False
_da1_valid = False
_d14_valid = False
_last_rx_mono: float = 0.0
_last_101_rx_mono: float = 0.0
_last_ad2_rx_mono: float = 0.0
_last_103_rx_mono: float = 0.0
_last_raw: List[int] = []
_last_d14_raw: List[int] = []
_callbacks: List[Callable[[], None]] = []
_last_notify_mono: float = 0.0
_last_print_mono: float = 0.0
_NOTIFY_MIN_SEC = 0.4
_PRINT_MIN_SEC = 2.0


def register_plc_telemetry_callback(cb: Callable[[], None]) -> None:
    _callbacks.append(cb)


def _notify() -> None:
    for cb in _callbacks:
        try:
            cb()
        except Exception as exc:
            print(f"[PLC] telemetry callback error: {exc}")


def _byte_order_mode() -> str:
    return os.environ.get("PLC_TELEM_BYTE_ORDER", "mitsubishi_d").strip().lower()


def _decode_mode() -> str:
    return os.environ.get("PLC_TELEM_DECODE", "auto").strip().lower()


def _int32_divisor() -> float:
    try:
        d = float(os.environ.get("PLC_TELEM_INT32_DIVISOR", "1"))
    except ValueError:
        d = 1.0
    return d if d != 0 else 1.0


def _pad8(data: List[int]) -> bytes:
    out = [int(b) & 0xFF for b in (data or [])]
    while len(out) < 8:
        out.append(0)
    return bytes(out[:8])


def _pad4(chunk: bytes) -> bytes:
    b = bytes(chunk[:4])
    if len(b) >= 4:
        return b[:4]
    return b + b"\x00" * (4 - len(b))


def _coolmay_real_float(chunk: bytes) -> float:
    """CX3G CAN buffer: LE 16-bit registers, byte-swapped per word → BE float."""
    b = _pad4(chunk)
    return struct.unpack(">f", bytes((b[1], b[0], b[3], b[2])))[0]


def _float_from_four_bytes(chunk: bytes) -> float:
    mode = _byte_order_mode()
    if len(chunk) < 4:
        raise ValueError("need 4 bytes")
    if mode in ("coolmay_real", "coolmay", "103"):
        return _coolmay_real_float(chunk)
    if mode in ("ieee_le_bytes", "le", "little"):
        return struct.unpack("<f", chunk[:4])[0]
    if mode in ("ieee_be_bytes", "be", "big"):
        return struct.unpack(">f", chunk[:4])[0]
    # mitsubishi_d: D(low), D(high) as little-endian 16-bit words
    w_lo, w_hi = struct.unpack("<HH", chunk[:4])
    return struct.unpack("<f", struct.pack("<HH", w_lo, w_hi))[0]


def _is_valid_temperature(c: float) -> bool:
    return math.isfinite(c) and -150.0 <= c <= 400.0


def _is_plausible_float_temp(c: float) -> bool:
    """Reject denormals like 01 00 00 00 → 1.4e-45; keep 0.0 and real °C."""
    if not math.isfinite(c) or c < -150.0 or c > 400.0:
        return False
    if c == 0.0:
        return True
    return abs(c) >= 0.01


def _temp_from_int32(chunk: bytes) -> Optional[float]:
    block = _pad4(chunk)
    raw_i = struct.unpack("<i", block)[0]
    temp = float(raw_i) / _int32_divisor()
    if _is_valid_temperature(temp):
        return temp
    # Compact PLC packing: value in byte0 only (e.g. 01 00 00 00 → 1 °C)
    if block[1] == block[2] == block[3] == 0 and 0 <= block[0] <= 250:
        return float(block[0]) / _int32_divisor()
    return None


def _temp_from_float_dwords(chunk: bytes) -> Optional[float]:
    try:
        temp = _float_from_four_bytes(chunk)
    except (struct.error, ValueError):
        return None
    return temp if _is_valid_temperature(temp) else None


def _decode_channel_temperature(chunk: bytes) -> Optional[float]:
    chunk = _pad4(chunk)
    mode = _decode_mode()
    raw_i = struct.unpack("<i", chunk)[0]
    raw_f = struct.unpack("<f", chunk)[0]
    int_temp = float(raw_i) / _int32_divisor()
    int_ok = _is_valid_temperature(int_temp)
    float_ok = _is_plausible_float_temp(raw_f)

    if mode in ("float32_le", "float_le"):
        return raw_f if float_ok else None
    if mode in ("int32_le", "int32", "dword_int"):
        if int_ok:
            return int_temp
        return raw_f if float_ok else None
    if mode in ("float_dwords", "float", "mitsubishi_d", "ieee_le_bytes"):
        return _temp_from_float_dwords(chunk)

    # auto: live PLC frame 00 00 00 00 01 00 CC 41 → AD0=0, AD1≈25.5 °C (IEEE float)
    if float_ok and not int_ok:
        return raw_f
    if float_ok and abs(int_temp) > 400.0:
        return raw_f
    if int_ok and not float_ok:
        return int_temp
    if float_ok:
        return raw_f
    if int_ok:
        return int_temp
    return None


def _temp_from_x10(raw_i16: int) -> Optional[float]:
    temp = float(raw_i16) / _TEMP_X10_SCALE
    return temp if _is_valid_temperature(temp) else None


def _looks_like_legacy_float_101(raw8: bytes) -> bool:
    t0 = _decode_channel_temperature(raw8[0:4])
    t1 = _decode_channel_temperature(raw8[4:8])
    return t0 is not None and t1 is not None


def decode_101_payload(
    data: List[int],
) -> Tuple[Optional[float], Optional[float], Optional[int], Optional[int]]:
    """Return AD0 °C, AD1 °C, D200 count, DA0 raw from a 0x101/0x105 frame."""
    raw = _pad8(data)
    layout = os.environ.get("PLC_TELEM_LAYOUT", "101").strip().lower()
    if layout != "101" and _looks_like_legacy_float_101(raw):
        t0 = _decode_channel_temperature(raw[0:4])
        t1 = _decode_channel_temperature(raw[4:8])
        return t0, t1, None, None
    ad0_x10, ad1_x10, d200, da0 = struct.unpack("<hhHH", raw[0:8])
    has_da0 = len(data or []) >= 8
    has_d200 = len(data or []) >= 6
    return (
        _temp_from_x10(ad0_x10),
        _temp_from_x10(ad1_x10),
        int(d200) if has_d200 else None,
        int(da0) if has_da0 else None,
    )


def _ad2_full_scale() -> float:
    try:
        scale = float(os.environ.get("PLC_AD2_FULL_SCALE", "4095"))
    except ValueError:
        scale = 4095.0
    return scale if scale > 0 else 4095.0


def _ad2_volt_max() -> float:
    try:
        volts = float(os.environ.get("PLC_AD2_VOLT_MAX", "5"))
    except ValueError:
        volts = 5.0
    return volts if volts > 0 else 5.0


def decode_ad2_payload(data: List[int]) -> Optional[float]:
    """AD2 volts from CAN 0x106 bytes 0–1 (uint16 raw, 0–4095 = 0–5 V)."""
    raw = _pad8(data)
    (counts,) = struct.unpack("<H", raw[0:2])
    counts = int(counts)
    if counts > 20000:
        return None
    return counts * _ad2_volt_max() / _ad2_full_scale()


def decode_103_payload(data: List[int]) -> Tuple[int, int, int, int]:
    """Return D14, D15, D16, D17 as uint16 values from a 0x103 frame."""
    raw = _pad8(data)
    d14, d15, d16, d17 = struct.unpack("<HHHH", raw)
    return int(d14), int(d15), int(d16), int(d17)


def decode_temperatures_from_payload(data: List[int]) -> Tuple[Optional[float], Optional[float]]:
    t0, t1, _, _ = decode_101_payload(data)
    return t0, t1


def decode_plc_103_payload(data: List[int]) -> Tuple[int, int, int, int]:
    return decode_103_payload(data)


def _mark_stale_if_needed_unlocked() -> None:
    global _ad0_valid, _ad1_valid, _ad2_valid, _d200_valid, _da0_valid, _da1_valid, _d14_valid
    now = time.monotonic()
    if _last_101_rx_mono > 0 and now - _last_101_rx_mono > _STALE_AFTER_SEC:
        _ad0_valid = False
        _ad1_valid = False
        _d200_valid = False
        _da0_valid = False
        _da1_valid = False
        invalidate_d200_rpm()
    if _last_ad2_rx_mono > 0 and now - _last_ad2_rx_mono > _STALE_AFTER_SEC:
        _ad2_valid = False
    if _last_103_rx_mono > 0 and now - _last_103_rx_mono > _STALE_AFTER_SEC:
        _d14_valid = False


def get_snapshot() -> Dict[str, object]:
    with _lock:
        _mark_stale_if_needed_unlocked()
        return {
            "ad0_c": _ad0_c,
            "ad1_c": _ad1_c,
            "ad2_c": _ad2_c,
            "d200_count": _d200_count,
            "da0_raw": _da0_raw,
            "da1_raw": _da1_raw,
            "d14": _d14_words[0],
            "d15": _d14_words[1],
            "d16": _d14_words[2],
            "d17": _d14_words[3],
            "ad0_valid": _ad0_valid,
            "ad1_valid": _ad1_valid,
            "ad2_valid": _ad2_valid,
            "d200_valid": _d200_valid,
            "da0_valid": _da0_valid,
            "da1_valid": _da1_valid,
            "d14_valid": _d14_valid,
            "last_raw": list(_last_raw),
            "last_d14_raw": list(_last_d14_raw),
            "last_rx_age_sec": (
                time.monotonic() - _last_rx_mono if _last_rx_mono > 0 else None
            ),
        }


def get_monitor_payload() -> Dict[str, object]:
    """JSON-safe PLC RX snapshot for Socket.IO / HTTP monitor."""
    snap = get_snapshot()
    out: Dict[str, object] = {
        "ad0_valid": bool(snap.get("ad0_valid")),
        "ad1_valid": bool(snap.get("ad1_valid")),
        "ad2_valid": bool(snap.get("ad2_valid")),
        "d200_valid": bool(snap.get("d200_valid")),
        "da0_valid": bool(snap.get("da0_valid")),
        "da1_valid": bool(snap.get("da1_valid")),
        "d14_valid": bool(snap.get("d14_valid")),
    }
    for key in ("ad0_c", "ad1_c", "ad2_c", "d200_count", "da0_raw", "da1_raw"):
        val = snap.get(key)
        if val is not None:
            out[key] = val
    if snap.get("d14_valid"):
        out["d14"] = int(snap.get("d14") or 0)
        out["d15"] = int(snap.get("d15") or 0)
        out["d16"] = int(snap.get("d16") or 0)
        out["d17"] = int(snap.get("d17") or 0)
    age = snap.get("last_rx_age_sec")
    if age is not None:
        out["last_rx_age_sec"] = round(float(age), 2)
    return out


def handle_can_frame(data: List[int], can_id: Optional[int] = None) -> Dict[str, object]:
    """
    Parse PLC telemetry. 0x101 updates temperature + D200; 0x103 updates D14–D17.
    Returns fields to merge into the HMI CAN log entry.
    """
    if can_id is not None and int(can_id) == int(PLC_D14_CAN_ID):
        return _handle_d14_frame(data)
    if can_id is not None and int(can_id) == int(PLC_AD2_CAN_ID):
        return _handle_ad2_frame(data)
    return _handle_101_frame(data)


def _da1_mirrors_da0() -> bool:
    return os.environ.get("PLC_DA1_MIRROR_DA0", "1").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _101_bytes45_is_d200_count() -> bool:
    """
    0x101 payload word at bytes 4–5 (D612).
    Default: D200 when DA1 is mirrored on bytes 6–7 (D8050 only).
  Override: PLC_101_WORD3=d200 | da1
    """
    mode = os.environ.get("PLC_101_WORD3", "").strip().lower()
    if mode in ("d200", "count", "d612"):
        return True
    if mode in ("da1", "d8051"):
        return False
    if _da1_mirrors_da0():
        return True
    return False


def _legacy_d612_is_d200_count(value: int) -> bool:
    """Old site hack: only value equal to PLC_D200_ON_101 (default 33) was treated as D200."""
    try:
        pin = int(os.environ.get("PLC_D200_ON_101", "33"), 0)
    except ValueError:
        pin = 33
    v = int(value)
    return v == pin or v > _DA0_RAW_MAX


def _d200_from_d14_enabled() -> bool:
    return os.environ.get("PLC_D200_FROM_D14", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _apply_101_word3(v612: int) -> Tuple[bool, bool]:
    """Update D200 and/or DA1 from 0x101 bytes 4–5. Returns (d200_changed, da1_changed)."""
    v = int(v612)
    d200_ch = False
    da1_ch = False
    global _d200_count, _d200_valid, _da1_raw, _da1_valid
    if _101_bytes45_is_d200_count():
        _d200_count = v
        _d200_valid = True
        d200_ch = True
    elif _legacy_d612_is_d200_count(v):
        _d200_count = v
        _d200_valid = True
        d200_ch = True
    elif 0 <= v <= _DA0_RAW_MAX and not _da1_mirrors_da0():
        _da1_raw = v
        _da1_valid = True
        da1_ch = True
    return d200_ch, da1_ch


def _handle_ad2_frame(data: List[int]) -> Dict[str, object]:
    global _ad2_c, _ad2_valid, _last_rx_mono, _last_ad2_rx_mono
    global _last_notify_mono, _last_print_mono

    raw8 = _pad8(data)
    t2 = decode_ad2_payload(list(raw8))
    changed = False
    with _lock:
        if t2 is not None:
            _ad2_c = float(t2)
            _ad2_valid = True
            now_rx = time.monotonic()
            _last_rx_mono = now_rx
            _last_ad2_rx_mono = now_rx
            changed = True

    now = time.monotonic()
    if changed and (now - _last_print_mono) >= _PRINT_MIN_SEC:
        _last_print_mono = now
        print(
            f"[PLC RX] id={hex(PLC_AD2_CAN_ID)} AD2={None if t2 is None else round(t2, 3)}V "
            f"valid={_ad2_valid} raw={[b for b in raw8]}"
        )
    if changed and (now - _last_notify_mono) >= _NOTIFY_MIN_SEC:
        _last_notify_mono = now
        _notify()

    log: Dict[str, object] = {
        "type": "plc_analog",
        "direction": "rx",
        "name": "AD2",
        "ad2_c": t2,
    }
    if t2 is not None:
        log["ad2_display"] = f"{t2:.2f} V"
    return log


def _handle_101_frame(data: List[int]) -> Dict[str, object]:
    global _ad0_c, _ad1_c, _d200_count, _da0_raw, _da1_raw
    global _ad0_valid, _ad1_valid, _d200_valid, _da0_valid, _da1_valid
    global _last_rx_mono, _last_101_rx_mono, _last_raw
    global _last_notify_mono, _last_print_mono

    raw8 = _pad8(data)
    if len(data or []) < 1:
        print(f"[PLC] telemetry {hex(PLC_TELEMETRY_CAN_ID)} rejected: empty payload")
        return {
            "type": "plc_analog",
            "direction": "rx",
            "error": True,
            "error_msg": "Empty payload",
        }

    t0, t1, d200, da0 = decode_101_payload(list(raw8))
    changed = False
    rpm_track_count: Optional[int] = None
    with _lock:
        _last_raw = [int(b) & 0xFF for b in raw8]
        if t0 is not None:
            _ad0_c = float(t0)
            _ad0_valid = True
            changed = True
        if t1 is not None:
            _ad1_c = float(t1)
            _ad1_valid = True
            changed = True
        if d200 is not None:
            d200_ch, da1_ch = _apply_101_word3(int(d200))
            if d200_ch or da1_ch:
                changed = True
            if _d200_valid and _d200_count is not None:
                rpm_track_count = int(_d200_count)
        if da0 is not None:
            _da0_raw = int(da0)
            _da0_valid = True
            changed = True
        if t0 is not None or t1 is not None or d200 is not None or da0 is not None:
            now_rx = time.monotonic()
            _last_rx_mono = now_rx
            _last_101_rx_mono = now_rx

    if rpm_track_count is not None:
        on_d200_count(rpm_track_count)

    now = time.monotonic()
    if changed and (now - _last_print_mono) >= _PRINT_MIN_SEC:
        _last_print_mono = now
        print(
            f"[PLC RX] id={hex(PLC_TELEMETRY_CAN_ID)} AD0={t0} AD1={t1} D200={d200} DA0={da0} "
            f"valid={_ad0_valid}/{_ad1_valid}/{_d200_valid}/{_da0_valid} raw={[b for b in raw8]}"
        )

    if changed and (now - _last_notify_mono) >= _NOTIFY_MIN_SEC:
        _last_notify_mono = now
        _notify()

    log: Dict[str, object] = {
        "type": "plc_analog",
        "direction": "rx",
        "ad0_c": t0,
        "ad1_c": t1,
    }
    if t0 is not None:
        log["ad0_display"] = f"{t0:.2f} °C"
    if t1 is not None:
        log["ad1_display"] = f"{t1:.2f} °C"
    if d200 is not None:
        v612 = int(d200)
        if _101_bytes45_is_d200_count() or _legacy_d612_is_d200_count(v612):
            log["d200_count"] = v612
            log["d200_display"] = str(v612)
        elif 0 <= v612 <= _DA0_RAW_MAX and not _da1_mirrors_da0():
            log["da1_raw"] = v612
            log["da1_display"] = _da0_format(v612)
        else:
            log["d200_count"] = v612
            log["d200_display"] = str(v612)
    if da0 is not None:
        log["da0_raw"] = da0
        log["da0_display"] = _da0_format(da0)
    if t0 is None and t1 is None and d200 is None and da0 is None:
        log["error"] = True
        log["error_msg"] = "Invalid or short PLC analog payload"
    else:
        parts = []
        if t0 is not None:
            parts.append(f"AD0={t0:.2f}°C")
        if t1 is not None:
            parts.append(f"AD1={t1:.2f}°C")
        if d200 is not None:
            v612 = int(d200)
            if _101_bytes45_is_d200_count() or _legacy_d612_is_d200_count(v612):
                parts.append(f"D200={v612}")
            elif 0 <= v612 <= _DA0_RAW_MAX and not _da1_mirrors_da0():
                parts.append(f"DA1={v612}")
            else:
                parts.append(f"D200={v612}")
        if da0 is not None:
            parts.append(f"DA0={da0}")
        log["name"] = "PLC analog " + " ".join(parts)
        log["value"] = t0 if t0 is not None else t1
    return log


def _handle_d14_frame(data: List[int]) -> Dict[str, object]:
    global _d14_words, _d14_valid, _da1_raw, _da1_valid
    global _last_rx_mono, _last_103_rx_mono, _last_d14_raw
    global _last_notify_mono, _last_print_mono

    raw8 = _pad8(data)
    if len(data or []) < 1:
        print(f"[PLC] D14 {hex(PLC_D14_CAN_ID)} rejected: empty payload")
        return {
            "type": "plc_d14",
            "direction": "rx",
            "error": True,
            "error_msg": "Empty payload",
        }

    d14, d15, d16, d17 = decode_103_payload(list(raw8))
    # D16 is DA1 only after MOV D8051 D16; skip D200 copies (D14==D16==33).
    da1_ok = 0 <= int(d16) <= _DA0_RAW_MAX and int(d16) != int(d14)
    d200_ch = False
    with _lock:
        _d14_words = [d14, d15, d16, d17]
        _d14_valid = True
        d200_notify_count: Optional[int] = None
        if _d200_from_d14_enabled():
            global _d200_count, _d200_valid
            _d200_count = int(d14)
            _d200_valid = True
            d200_ch = True
            d200_notify_count = int(d14)
        if da1_ok:
            _da1_raw = int(d16)
            _da1_valid = True
        _last_d14_raw = [int(b) & 0xFF for b in raw8]
        now_rx = time.monotonic()
        _last_rx_mono = now_rx
        _last_103_rx_mono = now_rx

    if d200_notify_count is not None:
        on_d200_count(d200_notify_count)

    now = time.monotonic()
    if (now - _last_print_mono) >= _PRINT_MIN_SEC:
        _last_print_mono = now
        print(
            f"[PLC RX] id={hex(PLC_D14_CAN_ID)} D14={d14} D15={d15} D16={d16} D17={d17} "
            f"DA1={d16} raw={[b for b in raw8]}"
        )

    if (now - _last_notify_mono) >= _NOTIFY_MIN_SEC:
        _last_notify_mono = now
        _notify()

    log: Dict[str, object] = {
        "type": "plc_d14",
        "direction": "rx",
        "d14": d14,
        "d15": d15,
        "d16": d16,
        "d17": d17,
        "name": f"PLC D14 D14={d14} D15={d15} D16={d16} D17={d17}",
        "value": d14,
    }
    if da1_ok:
        log["da1_raw"] = int(d16)
        log["da1_display"] = _da0_format(int(d16))
        log["name"] = f"PLC D14 D14={d14} D15={d15} D16={d16} D17={d17} DA1={d16}"
    if _d200_from_d14_enabled():
        log["d200_count"] = int(d14)
        log["d200_display"] = str(int(d14))
    return log


def ad0_display_text(can_ready: bool) -> str:
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _ad0_valid and _ad0_c is not None:
            return f"{_ad0_c:.2f} °C"
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


def ad1_display_text(can_ready: bool) -> str:
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _ad1_valid and _ad1_c is not None:
            return f"{_ad1_c:.2f} °C"
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


def ad2_display_text(can_ready: bool) -> str:
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _ad2_valid and _ad2_c is not None:
            return f"{_ad2_c:.2f} V"
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


_DA0_RAW_MAX = 4000
_DA0_UI_MAX = int(os.environ.get("PLC_DA0_UI_MAX", "4000"))


def _da0_ui_from_raw(raw: int) -> int:
    """Map PLC D8050 (0–4000) to HMI scale 0–4000 (1:1)."""
    r = max(0, min(_DA0_RAW_MAX, int(raw)))
    return int(round(r * _DA0_UI_MAX / float(_DA0_RAW_MAX)))


def _da0_format(raw: int) -> str:
    return str(_da0_ui_from_raw(raw))


def da0_display_text(can_ready: bool) -> str:
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _da0_valid and _da0_raw is not None:
            return _da0_format(_da0_raw)
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


def da1_display_text(can_ready: bool) -> str:
    """When PLC_DA1_MIRROR_DA0=1 (default), DA1 UI shows same 0x101 feedback as DA0."""
    if _da1_mirrors_da0():
        return da0_display_text(can_ready)
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _da1_valid and _da1_raw is not None:
            return _da0_format(_da1_raw)
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


def d200_display_text(can_ready: bool) -> str:
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _d200_valid and _d200_count is not None:
            return str(int(_d200_count))
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


def d14_display_text(can_ready: bool) -> str:
    with _lock:
        _mark_stale_if_needed_unlocked()
        if _d14_valid:
            d14, d15, d16, d17 = _d14_words
            return f"{d14}  {d15}  {d16}  {d17}"
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"

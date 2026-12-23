"""
D200 pulse counter → scaled “real” value and time-based RPM for HMI.

Count is owned by the PLC (D200 on CAN). HMI derives:
  real = count * PLC_D200_REAL_FACTOR (default 0.5969)
  rpm  = 60 / seconds_between_last_two_count_edges

If no new count for PLC_D200_RPM_IDLE_SEC (default 5 s), RPM shows 0.
Each new pulse replaces the previous interval (latest edge pair only).

Env:
  PLC_D200_REAL_FACTOR=0.5969
  PLC_D200_RPM_IDLE_SEC=5
"""

from __future__ import annotations

import os
import threading
from typing import Optional

_lock = threading.Lock()
_last_count: Optional[int] = None
_last_edge_mono: float = 0.0
_last_period_sec: float = 0.0
_rpm: float = 0.0
_rpm_valid = False
_count_valid = False
_last_count_snapshot: Optional[int] = None


def _real_factor() -> float:
    try:
        return float(os.environ.get("PLC_D200_REAL_FACTOR", "0.5969"))
    except ValueError:
        return 0.5969


def _idle_sec() -> float:
    try:
        return float(os.environ.get("PLC_D200_RPM_IDLE_SEC", "5"))
    except ValueError:
        return 5.0


def _apply_stale_unlocked(now_mono: float) -> None:
    global _rpm, _rpm_valid
    if not _rpm_valid or _last_edge_mono <= 0:
        return
    if now_mono - _last_edge_mono > _idle_sec():
        _rpm = 0.0
        _rpm_valid = False


def on_d200_count(new_count: int, now_mono: Optional[float] = None) -> None:
    """Call whenever the PLC count is refreshed (same or new value)."""
    import time

    now = time.monotonic() if now_mono is None else float(now_mono)
    c = int(new_count)
    global _last_count, _last_edge_mono, _last_period_sec, _rpm, _rpm_valid
    global _count_valid, _last_count_snapshot

    with _lock:
        _count_valid = True
        _last_count_snapshot = c
        _apply_stale_unlocked(now)

        if _last_count is None:
            _last_count = c
            _last_edge_mono = now
            return

        if c == _last_count:
            return

        if c < _last_count:
            _last_count = c
            _last_edge_mono = now
            _rpm = 0.0
            _rpm_valid = False
            _last_period_sec = 0.0
            return

        delta_counts = c - _last_count
        delta_t = now - _last_edge_mono
        if delta_t > 0 and delta_counts > 0:
            period = delta_t / float(delta_counts)
            _last_period_sec = period
            if period > _idle_sec():
                _rpm = 0.0
                _rpm_valid = False
            else:
                _rpm = 60.0 / period
                _rpm_valid = True

        _last_edge_mono = now
        _last_count = c


def invalidate_d200_rpm() -> None:
    global _last_count, _rpm, _rpm_valid, _count_valid, _last_count_snapshot
    global _last_edge_mono, _last_period_sec
    with _lock:
        _last_count = None
        _last_edge_mono = 0.0
        _last_period_sec = 0.0
        _rpm = 0.0
        _rpm_valid = False
        _count_valid = False
        _last_count_snapshot = None


def d200_real_display_text(can_ready: bool) -> str:
    import time

    with _lock:
        _apply_stale_unlocked(time.monotonic())
        if _count_valid and _last_count_snapshot is not None:
            val = float(_last_count_snapshot) * _real_factor()
            return f"{val:.2f}"
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"


def d200_rpm_display_text(can_ready: bool) -> str:
    import time

    with _lock:
        _apply_stale_unlocked(time.monotonic())
        if _rpm_valid:
            return f"{_rpm:.1f}"
        if _count_valid and _last_count_snapshot is not None:
            return "0"
    if not can_ready:
        return "CAN disconnected"
    return "Waiting for PLC data"
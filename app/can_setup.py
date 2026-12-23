"""Bring up can0 before HMI32 / PLC CAN (fixes candump 'Network is down')."""

import os
import subprocess
import sys
import time
from typing import Optional

from app.config import log

CAN_INTERFACE = os.environ.get("CAN_INTERFACE", "can0")
_last_setup_monotonic = 0.0
_SETUP_MIN_INTERVAL_SEC = 10.0
_link_up_cache_mono = 0.0
_link_up_cached = False
_LINK_UP_CACHE_SEC = 2.0


def _bitrate() -> int:
    try:
        return int(os.environ.get("CAN_BITRATE", "250000").strip())
    except (TypeError, ValueError):
        return 250000


def _run(cmd: list, *, timeout: float = 8.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _invalidate_link_up_cache() -> None:
    global _link_up_cached, _link_up_cache_mono
    _link_up_cached = False
    _link_up_cache_mono = 0.0


def can_link_is_up(ifname: Optional[str] = None) -> bool:
    global _link_up_cache_mono, _link_up_cached
    if sys.platform != "linux":
        return False
    now = time.monotonic()
    if _link_up_cached and (now - _link_up_cache_mono) < _LINK_UP_CACHE_SEC:
        return True
    iface = ifname or CAN_INTERFACE
    try:
        r = _run(["ip", "link", "show", iface], timeout=3)
        up = r.returncode == 0 and "state UP" in (r.stdout or "")
        _link_up_cached = up
        _link_up_cache_mono = now
        return up
    except Exception as exc:
        log(f"CAN: link check failed: {exc}")
        _link_up_cached = False
        _link_up_cache_mono = now
        return False


def setup_can_bus(*, force: bool = False) -> bool:
    from hardware.can_sender import reset_can_hardware, start_can_monitor

    global _last_setup_monotonic

    if sys.platform != "linux":
        log("CAN setup: skipped (not Linux)")
        start_can_monitor()
        return False

    now = time.monotonic()
    if not force and can_link_is_up() and (now - _last_setup_monotonic) < _SETUP_MIN_INTERVAL_SEC:
        start_can_monitor()
        return True

    _last_setup_monotonic = now
    _invalidate_link_up_cache()
    iface = CAN_INTERFACE
    bitrate = _bitrate()

    for cmd in (
        ["sudo", "ip", "link", "set", iface, "down"],
        ["sudo", "ip", "link", "set", iface, "type", "can", "bitrate", str(bitrate)],
        ["sudo", "ip", "link", "set", iface, "up"],
    ):
        try:
            r = _run(cmd)
            log(f"CAN: {' '.join(cmd)} -> rc={r.returncode}")
        except Exception as exc:
            log(f"CAN: {' '.join(cmd)} failed: {exc}")

    up = can_link_is_up(iface)
    if up:
        log(f"CAN: {iface} UP @ {bitrate}")
        try:
            reset_can_hardware()
        except Exception:
            pass
    else:
        log(f"CAN: {iface} still DOWN — run: sh scripts/setup_can0.sh")
    start_can_monitor()
    return up


def ensure_can_link_up() -> bool:
    if can_link_is_up():
        return True
    return setup_can_bus(force=True)
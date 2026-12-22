"""
CAN sender/receiver — shared bus singleton for machine_logic.py.
Opens can0 once on first call; degrades silently if unavailable.
Uses a message queue to handle rapid sends without overwhelming the bus.
Receives distance (0x201) and GPIO status (0x202) messages from STM32.
"""

import os
import sys
import threading
import queue
import time
import math
from datetime import datetime

try:
    import can as _can
    # Only enable CAN on Linux (socketcan is Linux-only)
    if sys.platform != "linux":
        _CAN_AVAILABLE = False
        print("[DEBUG] python-can imported but not on Linux — CAN disabled")
    else:
        _CAN_AVAILABLE = True
        print("[DEBUG] python-can imported successfully!")
except ImportError:
    _CAN_AVAILABLE = False
    print("[DEBUG] python-can NOT installed — CAN disabled")    

from app.config import can_require_response, show_error

CAN_INTERFACE = "can0"
_CAN_SENDER_BUILD = "2025-12-19-plc-rx4"
print(f"[PLC RX] can_sender build {_CAN_SENDER_BUILD}")


def _can_verbose() -> bool:
    return os.environ.get("CAN_VERBOSE", "0").strip().lower() in ("1", "true", "yes", "on")
CAN_ID = 0x200
CAN_ID_DISTANCE = 0x201
CAN_ID_GPIO_STATUS = 0x202
CAN_ID_A25_SENSOR = 0x203
CAN_ID_SUCTION_ANALOG = 0x204
CAN_ID_PA0_ANALOG = 0x205
try:
    from hardware.plc_telemetry import PLC_D14_CAN_ID, PLC_TELEMETRY_CAN_ID
except ImportError:
    PLC_TELEMETRY_CAN_ID = 0x101
    PLC_D14_CAN_ID = 0x103
_RECV_CAN_IDS = (
    CAN_ID_DISTANCE,
    CAN_ID_GPIO_STATUS,
    CAN_ID_A25_SENSOR,
    CAN_ID_SUCTION_ANALOG,
    CAN_ID_PA0_ANALOG,
    PLC_TELEMETRY_CAN_ID,
    PLC_D14_CAN_ID,
)
def _build_recv_can_filters():
    if os.environ.get("CAN_RECV_FILTERED", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return [
            {"can_id": can_id, "can_mask": 0x7FF, "extended": False}
            for can_id in _RECV_CAN_IDS
        ]
    # No kernel filters — receive all frames; filter IDs in Python (0x101 / 0x103 PLC).
    return None


_RECV_CAN_FILTERS = _build_recv_can_filters()
COMMAND_NAMES = {
    0x01: "VACUUM RELAY",     # PA7
    0x02: "JET SPRAY",        # PC5
    0x03: "BRUSH SPRAY",      # PB1
    0x04: "DUMP UP",          # PE8
    0x05: "DUMP DOWN",        # PE10
    0x06: "GATE OPEN",        # PE12
    0x07: "GATE CLOSE",       # PE14
    0x08: "LB EXTEND",        # PB10
    0x09: "LB RETRACT",       # PA6
    0x0A: "RB EXTEND",        # PC4
    0x0B: "RB RETRACT",       # PB0
    0x0C: "RB UP",            # PE7
    0x0D: "RB DOWN",          # PE9
    0x0E: "FB UP",            # PE11
    0x0F: "FB DOWN",          # PE13
    0x10: "LITTER",           # PE15
    0x11: "SWEEPING",         # PE3
    0x12: "FCA OPEN",         # PE5
    0x13: "FCA CLOSE",        # PC13
    0x14: "FILTER MOTOR",     # PC1
    0x15: "SUCTION SPEED",    # PA5 (Analog/PWM)
    0x31: "F_IN01",
    0x32: "F_IN02",
    0x33: "F_IN03",
    0x34: "F_IN04",
    0x35: "F_IN05",
    0x36: "F_IN06",
    0x37: "F_IN07",
    0x38: "F_IN08",
    0x39: "F_IN09",
    0x3A: "F_IN10",
    0x3B: "F_IN11",
    0x3C: "F_IN12",
    0x3D: "F_IN13",
    0x3E: "F_IN14",
    0x3F: "F_IN15",
    0x40: "F_IN16",
}

STM32_PIN = {
    0x01: "PA7",    # VACUUM RELAY
    0x02: "PC5",    # JET SPRAY
    0x03: "PB1",    # BRUSH SPRAY
    0x04: "PE8",    # DUMP UP
    0x05: "PE10",   # DUMP DOWN
    0x06: "PE12",   # GATE OPEN
    0x07: "PE14",   # GATE CLOSE
    0x08: "PB10",   # LB EXTEND
    0x09: "PA6",    # LB RETRACT
    0x0A: "PC4",    # RB EXTEND
    0x0B: "PB0",    # RB RETRACT    
    0x0C: "PE7",    # RB UP
    0x0D: "PE9",    # RB DOWN
    0x0E: "PE11",   # FB UP
    0x0F: "PE13",   # FB DOWN
    0x10: "PE15",   # LITTER
    0x11: "PE3",    # SWEEPING
    0x12: "PE5",    # FCA OPEN
    0x13: "PC13",   # FCA CLOSE
    0x14: "PC1",    # FILTER MOTOR
    0x15: "PA5",    # SUCTION SPEED (Analog/PWM)
    0x31: "PD7",
    0x32: "PD4",
    0x33: "PD3",
    0x34: "PA12",
    0x35: "PA15",
    0x36: "PA11",
    0x37: "PA8",
    0x38: "PC8",
    0x39: "PC9",
    0x3A: "PD14",
    0x3B: "PD12",
    0x3C: "PD10",
    0x3D: "PD15",
    0x3E: "PD13",
    0x3F: "PD11",
    0x40: "PB15",
}
_bus_send = None
_bus_recv = None
_bus_lock = threading.Lock()
_bus_io_lock = threading.Lock()  # serializes bus.send only (never hold during recv)
_msg_queue = queue.Queue()
_worker_thread = None
_worker_running = False
_receiver_thread = None
_receiver_running = False
_last_cmd = None
_last_state = None

# Real-time data storage
_distance_cm = 0
_gpio_status = {}  # cmd -> state
_suction_adc = 0  # 0-4095
_pa0_adc = 0  # 0-4095
_a25_distance = 0
_a25_raw_data = []
_a25_last_valid_raw_data = []
_a25_invalid_count = 0
_a25_has_valid_data = False  # Track if we've ever received valid data
_a25_status = "Waiting for A25 data..."
_a25_debug_info = ""  # For detailed debugging
_distance_callbacks = []
_gpio_status_callbacks = []
_send_success_callbacks = []
_send_fail_callbacks = []
_recv_bus_none_last_log = 0.0
_recv_poll_none_last_log = 0.0
_recv_heartbeat_last_log = 0.0
_recv_extended_skip_last_log = 0.0
_last_plc_ui_log_mono = 0.0
_suction_adc_callbacks = []
_pa0_adc_callbacks = []
_a25_callbacks = []
_message_log = []
_max_log_entries = 200  # Increased to show more history
_message_log_callbacks = []
_data_lock = threading.Lock()  # Add lock for thread safety


def _push_message_log(entry: dict) -> None:
    """Append to HMI32 log and notify subscribers (any thread)."""
    with _data_lock:
        _message_log.append(entry)
        if len(_message_log) > _max_log_entries:
            _message_log.pop(0)
    for callback in _message_log_callbacks:
        try:
            callback()
        except Exception as e:
            print(f"[DEBUG] message_log callback error: {e}")

def _get_timestamp_ms():
    """Get timestamp with milliseconds in HH:MM:SS.sss format."""
    now = datetime.now()
    return now.strftime("%H:%M:%S.") + f"{now.microsecond // 1000:03d}"

# Add test log entries and simulated updates if we're not on Linux
_simulated_update_count = 0

def _simulated_update_loop():
    """Simulates periodic CAN updates when CAN is not available (for testing)."""
    global _simulated_update_count, _distance_cm, _message_log, _suction_adc, _a25_distance, _a25_raw_data, _a25_last_valid_raw_data, _a25_status, _a25_debug_info, _a25_invalid_count, _a25_has_valid_data
    print("[DEBUG] Starting simulated update loop for testing")
    while True:
        time.sleep(0.2)  # 200ms
        _simulated_update_count += 1
        # Update distance
        new_dist = 50 + (_simulated_update_count % 50)
        _distance_cm = new_dist
        # Update suction ADC (simulate 0-4095)
        _suction_adc = int(2047 + 2047 * math.sin(_simulated_update_count * 0.1))
        # Update PA0 ADC (simulate 0-4095)
        _pa0_adc = int(2047 + 2047 * math.cos(_simulated_update_count * 0.15))
        # Update A25 distance (simulate 0-700 mm → 0-70 cm)
        _a25_distance = 300 + (_simulated_update_count % 70)*10  # in mm
        byte0 = 0xFF
        byte1 = (_a25_distance >> 8) & 0xFF
        byte2 = _a25_distance & 0xFF
        calculated_checksum = (byte0 + byte1 + byte2) & 0xFF
        _a25_raw_data = [byte0, byte1, byte2, calculated_checksum, byte1, byte2, 0x00, 0x00]
        _a25_last_valid_raw_data = _a25_raw_data
        _a25_has_valid_data = True
        _a25_status = "Valid data"
        last_valid_str = " ".join(f"{b:02X}" for b in _a25_last_valid_raw_data[:4])
        _a25_debug_info = f"Invalid ignored: {_a25_invalid_count} | Last valid raw: {last_valid_str}"
        # Add distance log entry
        timestamp = _get_timestamp_ms()
        _push_message_log({
            "timestamp": timestamp,
            "arbitration_id": 0x201,
            "data": [(new_dist >> 8) & 0xFF, new_dist & 0xFF],
            "type": "distance",
            "value": new_dist
        })
        # Add A25 log entry
        _push_message_log({
            "timestamp": timestamp,
            "arbitration_id": 0x203,
            "data": _a25_raw_data,
            "type": "a25",
            "value": _a25_distance,
            "raw_data": _a25_raw_data,
            "status": _a25_status
        })
        # Add suction analog log entry
        _push_message_log({
            "timestamp": timestamp,
            "arbitration_id": 0x204,
            "data": [(_suction_adc >> 8) & 0xFF, _suction_adc & 0xFF],
            "type": "suction_analog",
            "value": _suction_adc
        })
        # Add PA0 analog log entry
        _push_message_log({
            "timestamp": timestamp,
            "arbitration_id": 0x205,
            "data": [(_pa0_adc >> 8) & 0xFF, _pa0_adc & 0xFF],
            "type": "pa0_analog",
            "value": _pa0_adc
        })
        # Call distance callbacks
        for callback in _distance_callbacks:
            try:
                callback(_distance_cm)
            except Exception as e:
                print(f"[DEBUG] Simulated distance callback error: {e}")
        # Call A25 callbacks
        for callback in _a25_callbacks:
            try:
                callback(_a25_distance, _a25_last_valid_raw_data, _a25_status)
            except Exception as e:
                print(f"[DEBUG] Simulated A25 callback error: {e}")
        # Call suction ADC callbacks
        for callback in _suction_adc_callbacks:
            try:
                callback(_suction_adc)
            except Exception as e:
                print(f"[DEBUG] Simulated suction ADC callback error: {e}")
        # Call PA0 ADC callbacks
        for callback in _pa0_adc_callbacks:
            try:
                callback(_pa0_adc)
            except Exception as e:
                print(f"[DEBUG] Simulated PA0 ADC callback error: {e}")
        # Send 2 random GPIO status updates
        for i in range(2):
            cmd = 1 + (_simulated_update_count + i) % 20
            state = (_simulated_update_count + i) % 2
            _gpio_status[cmd] = state
            add_gpio_log_entry(cmd, state, direction="rx", note="Simulated 0x202")
            # Call GPIO callbacks for this cmd
            for callback in _gpio_status_callbacks:
                try:
                    callback(cmd, state)
                except Exception as e:
                    print(f"[DEBUG] Simulated GPIO callback error: {e}")
        print(f"[DEBUG] Simulated update #{_simulated_update_count}")

if sys.platform != "linux":
    test_time = _get_timestamp_ms()
    _message_log.append({
        "timestamp": test_time,
        "arbitration_id": 0x201,
        "data": [0, 50],
        "type": "distance",
        "value": 50
    })
    _message_log.append({
        "timestamp": test_time,
        "arbitration_id": 0x202,
        "data": [1, 1],
        "type": "gpio",
        "cmd": 1,
        "state": 1,
        "name": "SUCTION",
        "pin": STM32_PIN.get(1, "???")
    })
    _message_log.append({
        "timestamp": test_time,
        "arbitration_id": 0x202,
        "data": [2, 0],
        "type": "gpio",
        "cmd": 2,
        "state": 0,
        "name": "JET SPRAY",
        "pin": STM32_PIN.get(2, "???")
    })
    # Start simulated update thread
    sim_thread = threading.Thread(target=_simulated_update_loop, daemon=True)
    sim_thread.start()


def register_distance_callback(callback):
    """Register a callback for distance updates (called with distance_cm)."""
    _distance_callbacks.append(callback)


def register_gpio_status_callback(callback):
    """Register a callback for GPIO status updates (called with cmd, state)."""
    _gpio_status_callbacks.append(callback)


def register_send_success_callback(callback):
    """Register a callback when a CAN command is sent on the bus (cmd, state)."""
    _send_success_callbacks.append(callback)


def register_send_fail_callback(callback):
    """Register when a queued CAN command could not be sent (cmd, reason)."""
    _send_fail_callbacks.append(callback)


def register_message_log_callback(callback):
    """Register when the CAN message log gets a new entry (HMI32 monitor)."""
    _message_log_callbacks.append(callback)


def is_can_bus_ready() -> bool:
    """True when the shared CAN socket is already open. Does not open or reset can0."""
    if not _CAN_AVAILABLE:
        return False
    return _bus_send is not None or _bus_recv is not None


def _notify_send_fail(cmd: int, reason: str) -> None:
    for callback in _send_fail_callbacks:
        try:
            callback(cmd, reason)
        except Exception as e:
            print(f"[DEBUG] send_fail callback error: {e}")


def register_suction_adc_callback(callback):
    """Register a callback for suction analog updates (called with adc_value 0-4095)."""
    _suction_adc_callbacks.append(callback)


def register_pa0_adc_callback(callback):
    """Register a callback for PA0 analog updates (called with adc_value 0-4095)."""
    _pa0_adc_callbacks.append(callback)


def register_a25_callback(callback):
    """Register a callback for A25 sensor updates (called with distance, raw_data, status)."""
    _a25_callbacks.append(callback)


def get_current_distance():
    """Get the most recent distance reading (cm)."""
    return _distance_cm


def get_a25_distance():
    """Get the most recent A25 distance reading (cm)."""
    with _data_lock:
        return _a25_distance


def get_a25_raw_data():
    """Get the most recent valid A25 raw data bytes."""
    with _data_lock:
        return _a25_last_valid_raw_data.copy() if _a25_last_valid_raw_data else []


def get_a25_current_raw_data():
    """Get the most recent A25 raw data bytes (even invalid)."""
    with _data_lock:
        return _a25_raw_data.copy() if _a25_raw_data else []


def get_a25_status():
    """Get the A25 sensor status message."""
    with _data_lock:
        return _a25_status


def get_a25_debug_info():
    """Get detailed A25 debug information."""
    with _data_lock:
        return _a25_debug_info


def get_message_log():
    """Get the recent message log."""
    with _data_lock:
        return list(_message_log)


def _gpio_log_entry(
    cmd: int,
    state: int,
    *,
    direction: str = "tx",
    arbitration_id=None,
    error: bool = False,
    error_msg: str = "",
    note: str = "",
) -> dict:
    name = COMMAND_NAMES.get(cmd, f"CMD_0x{cmd:02X}")
    pin = STM32_PIN.get(cmd, "???")
    entry = {
        "timestamp": _get_timestamp_ms(),
        "arbitration_id": arbitration_id if arbitration_id is not None else CAN_ID,
        "data": [int(cmd), int(state)],
        "type": "gpio",
        "cmd": cmd,
        "state": state,
        "name": name,
        "pin": pin,
        "direction": direction,
    }
    if note:
        entry["note"] = note
    if error:
        entry["error"] = True
        entry["error_msg"] = error_msg
    return entry


def add_gpio_log_entry(
    cmd: int,
    state: int,
    *,
    direction: str = "tx",
    error: bool = False,
    error_msg: str = "",
    note: str = "",
) -> None:
    """Log a GPIO command for HMI32 (UI press, TX, RX, or error)."""
    arb = CAN_ID if direction in ("tx", "ui") else CAN_ID_GPIO_STATUS
    _push_message_log(
        _gpio_log_entry(
            cmd,
            state,
            direction=direction,
            arbitration_id=arb,
            error=error,
            error_msg=error_msg,
            note=note,
        )
    )

def get_gpio_state(cmd):
    """Get the current state of a specific GPIO command."""
    return _gpio_status.get(cmd, 0)


def get_suction_adc():
    """Get the most recent suction analog reading (0-4095)."""
    return _suction_adc


def get_pa0_adc():
    """Get the most recent PA0 analog reading (0-4095)."""
    return _pa0_adc


def add_error_log_entry(cmd: int, state: int, error_msg: str) -> None:
    """Add an error entry to the CAN message log from external code."""
    add_gpio_log_entry(
        cmd,
        state,
        direction="tx",
        error=True,
        error_msg=error_msg,
    )


def _reset_bus():
    """Reset the CAN bus on errors."""
    global _bus_send, _bus_recv
    with _bus_lock:
        with _bus_io_lock:
            seen = set()
            for bus in (_bus_send, _bus_recv):
                if bus is None or id(bus) in seen:
                    continue
                seen.add(id(bus))
                try:
                    bus.shutdown()
                except Exception:
                    pass
        _bus_send = None
        _bus_recv = None


def reset_can_hardware() -> None:
    """Close socketcan handles after ip link set can0 up/down."""
    _reset_bus()


def _bring_up_can_if_needed() -> None:
    try:
        from app.can_setup import can_link_is_up, ensure_can_link_up

        if not can_link_is_up():
            ensure_can_link_up()
    except Exception as exc:
        print(f"[DEBUG] CAN link bring-up skipped: {exc}")


def _pad_can_payload(data) -> list:
    out = [int(b) & 0xFF for b in (data or [])]
    while len(out) < 8:
        out.append(0)
    return out[:8]


def _dispatch_plc_telemetry_frame(data_bytes: list, can_id: int) -> dict:
    from hardware.plc_telemetry import handle_can_frame

    payload = _pad_can_payload(data_bytes)
    return handle_can_frame(payload, can_id)


def _open_can_bus(label: str, can_filters=None):
    print(f"[DEBUG] Trying to open CAN bus {CAN_INTERFACE} ({label})")
    filt = _build_recv_can_filters() if label in ("shared", "recv") else can_filters
    if label in ("shared", "recv"):
        print(f"[DEBUG] CAN recv kernel filters: {filt!r}")
        can_filters = filt
    kwargs = {
        "channel": CAN_INTERFACE,
        "interface": "socketcan",
        "receive_own_messages": False,
    }
    if can_filters is not None:
        kwargs["can_filters"] = can_filters
    bus = _can.interface.Bus(**kwargs)
    try:
        import socket

        sock = getattr(bus, "socket", None) or getattr(bus, "_socket", None)
        if sock is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
    except Exception as exc:
        print(f"[DEBUG] CAN SO_RCVBUF set skipped: {exc}")
    print(f"[DEBUG] CAN: bus opened on {CAN_INTERFACE} ({label})")
    return bus


def _get_send_bus():
    global _bus_send
    if not _CAN_AVAILABLE:
        return None
    if _bus_send is not None:
        return _bus_send
    with _bus_lock:
        if _bus_send is not None:
            return _bus_send
        _bring_up_can_if_needed()
        try:
            # Single socket for TX+RX (second socket on can0 may not receive on some boards).
            _bus_send = _open_can_bus("shared")
            _bus_recv = _bus_send
        except Exception as e:
            _handle_bus_open_error(e)
            _bus_send = None
            _bus_recv = None
    return _bus_send


def _get_recv_bus():
    """Receive on the same Bus instance as send — avoids starving RX on a second socket."""
    return _get_send_bus()


def _handle_bus_open_error(e: Exception) -> None:
    error_msg = str(e).lower()
    if "network is down" in error_msg or "no such device" in error_msg:
        err_text = (
            f"CAN network is down (device {CAN_INTERFACE}) — "
            "please bring up the CAN interface first!"
        )
    else:
        err_text = f"Cannot open CAN bus {CAN_INTERFACE} — {e}"
    print(f"ERROR: {err_text}")
    show_error(err_text, severity="error")


def _get_bus():
    """Backward-compatible alias for send bus."""
    return _get_send_bus()

def _can_receiver():
    """Worker thread to receive CAN messages from STM32."""
    global _distance_cm
    global _gpio_status
    global _suction_adc
    global _pa0_adc
    global _a25_distance
    global _a25_raw_data
    global _a25_last_valid_raw_data
    global _a25_invalid_count
    global _a25_has_valid_data
    global _a25_status
    global _a25_debug_info
    global _bus_send, _bus_recv
    global _last_plc_ui_log_mono

    # Per-thread locals (avoids UnboundLocalError vs module-level rate-limit globals)
    last_bus_none_log = 0.0
    last_poll_none_log = 0.0
    last_heartbeat_log = 0.0
    last_extended_skip_log = 0.0

    print("[DEBUG] Starting CAN receiver thread")
    print(
        f"[DEBUG] Listening for CAN IDs: "
        f"distance={hex(CAN_ID_DISTANCE)}, "
        f"gpio_status={hex(CAN_ID_GPIO_STATUS)}, "
        f"a25_sensor={hex(CAN_ID_A25_SENSOR)}, "
        f"suction_analog={hex(CAN_ID_SUCTION_ANALOG)}, "
        f"pa0_analog={hex(CAN_ID_PA0_ANALOG)}, "
        f"plc_telemetry={hex(PLC_TELEMETRY_CAN_ID)}, "
        f"plc_d14={hex(PLC_D14_CAN_ID)}"
    )

    msg_count = 0
    print(f"[PLC RX] receiver thread enter tid={threading.get_ident()} (rate-limit locals OK)")

    while _receiver_running:
        try:
            bus = _get_recv_bus()

            if bus is None:
                now = time.monotonic()
                if now - last_bus_none_log >= 5.0:
                    print("[PLC RX] can bus handle is None (can0 not open)")
                    last_bus_none_log = now
                time.sleep(0.5)
                continue

            now = time.monotonic()
            if now - last_heartbeat_log >= 30.0:
                same = _bus_send is _bus_recv
                print(
                    f"[PLC RX] heartbeat _receiver_running={_receiver_running} "
                    f"bus_open={bus is not None} shared_send_recv={same}"
                )
                last_heartbeat_log = now

            try:
                msg = bus.recv(timeout=0.1)
            except Exception as recv_exc:
                print(f"[PLC RX] bus.recv() exception: {recv_exc}")
                import traceback

                traceback.print_exc()
                raise

            if msg is None:
                if _can_verbose() and now - last_poll_none_log >= 30.0:
                    print("[PLC RX] bus.recv timeout (no frame in poll window)")
                    last_poll_none_log = now
                continue

            arb_raw = int(msg.arbitration_id)
            std_id = arb_raw & 0x7FF
            is_ext = bool(getattr(msg, "is_extended_id", False))
            dlc = int(getattr(msg, "dlc", len(msg.data)))
            data_bytes = list(msg.data)
            if std_id in (int(PLC_TELEMETRY_CAN_ID), int(PLC_D14_CAN_ID)):
                if dlc > len(data_bytes):
                    data_bytes.extend([0] * (dlc - len(data_bytes)))
                plc_meta = _dispatch_plc_telemetry_frame(data_bytes, std_id)
                msg_count += 1
                # High-rate PLC telemetry must not flood the CAN log / QML (freezes RK3588 UI).
                now_log = time.monotonic()
                if now_log - _last_plc_ui_log_mono >= 1.0:
                    _last_plc_ui_log_mono = now_log
                    print(
                        f"[PLC RX] frame received id=0x{std_id:03X} "
                        f"dlc={dlc} len={len(data_bytes)} data={_pad_can_payload(data_bytes)}"
                    )
                    log_entry = {
                        "timestamp": _get_timestamp_ms(),
                        "arbitration_id": std_id,
                        "data": _pad_can_payload(data_bytes),
                    }
                    log_entry.update(plc_meta)
                    _push_message_log(log_entry)
                continue

            if _can_verbose() and msg_count < 5:
                print(
                    f"[PLC RX] bus.recv got id_raw=0x{arb_raw:X} std=0x{std_id:03X} "
                    f"extended={is_ext} dlc={dlc} data={data_bytes}"
                )

            if is_ext:
                if now - last_extended_skip_log >= 15.0:
                    print(f"[PLC RX] skip extended frame id_raw=0x{arb_raw:X}")
                    last_extended_skip_log = now
                continue

            arb_id = std_id
            msg_count += 1
            timestamp = _get_timestamp_ms()

            log_entry = {
                "timestamp": timestamp,
                "arbitration_id": arb_id,
                "data": data_bytes,
            }

            if arb_id == CAN_ID_DISTANCE and len(data_bytes) >= 2:
                _distance_cm = (data_bytes[0] << 8) | data_bytes[1]

                log_entry["type"] = "distance"
                log_entry["value"] = _distance_cm

                for callback in _distance_callbacks:
                    try:
                        callback(_distance_cm)
                    except Exception as e:
                        print(f"[DEBUG] Distance callback error: {e}")

            elif arb_id == CAN_ID_GPIO_STATUS and len(data_bytes) >= 2:
                cmd = data_bytes[0]
                state = data_bytes[1]

                if 0x31 <= cmd <= 0x40 and _gpio_status.get(cmd) == state:
                    continue

                _gpio_status[cmd] = state

                log_entry["type"] = "gpio"
                log_entry["cmd"] = cmd
                log_entry["state"] = state
                log_entry["name"] = COMMAND_NAMES.get(cmd, f"CMD_0x{cmd:02X}")
                log_entry["pin"] = STM32_PIN.get(cmd, "???")
                log_entry["direction"] = "rx"

                for callback in _gpio_status_callbacks:
                    try:
                        callback(cmd, state)
                    except Exception as e:
                        print(f"[DEBUG] GPIO status callback error: {e}")

            elif arb_id == CAN_ID_A25_SENSOR and len(data_bytes) >= 8:
                with _data_lock:
                    byte0 = data_bytes[0]
                    byte1 = data_bytes[1]
                    byte2 = data_bytes[2]
                    byte3 = data_bytes[3]

                    calculated_checksum = (byte0 + byte1 + byte2) & 0xFF

                    if byte0 == 0xFF and calculated_checksum == byte3:
                        _a25_raw_data = list(data_bytes)
                        _a25_last_valid_raw_data = list(data_bytes)
                        _a25_distance = (byte1 << 8) | byte2
                        _a25_has_valid_data = True
                        _a25_status = "Valid data"

                        log_entry["type"] = "a25"
                        log_entry["value"] = _a25_distance
                    else:
                        _a25_invalid_count += 1
                        log_entry["type"] = "a25_error"

                        if byte0 != 0xFF:
                            log_entry["error"] = "Invalid header"
                        else:
                            log_entry["error"] = "Invalid checksum"

                        if not _a25_has_valid_data:
                            _a25_status = "Waiting for A25 data..."

                    if _a25_has_valid_data:
                        last_valid_str = " ".join(
                            f"{b:02X}" for b in _a25_last_valid_raw_data[:4]
                        )
                        _a25_debug_info = (
                            f"Invalid ignored: {_a25_invalid_count} | "
                            f"Last valid raw: {last_valid_str}"
                        )
                    else:
                        _a25_debug_info = f"Invalid ignored: {_a25_invalid_count}"

                log_entry["raw_data"] = list(data_bytes)
                log_entry["status"] = _a25_status

                for callback in _a25_callbacks:
                    try:
                        callback(_a25_distance, _a25_last_valid_raw_data, _a25_status)
                    except Exception as e:
                        print(f"[DEBUG] A25 callback error: {e}")

            elif arb_id == CAN_ID_SUCTION_ANALOG and len(data_bytes) >= 2:
                _suction_adc = (data_bytes[0] << 8) | data_bytes[1]

                log_entry["type"] = "suction_analog"
                log_entry["value"] = _suction_adc

                for callback in _suction_adc_callbacks:
                    try:
                        callback(_suction_adc)
                    except Exception as e:
                        print(f"[DEBUG] Suction ADC callback error: {e}")

            elif arb_id == CAN_ID_PA0_ANALOG and len(data_bytes) >= 2:
                _pa0_adc = (data_bytes[0] << 8) | data_bytes[1]

                log_entry["type"] = "pa0_analog"
                log_entry["value"] = _pa0_adc

                for callback in _pa0_adc_callbacks:
                    try:
                        callback(_pa0_adc)
                    except Exception as e:
                        print(f"[DEBUG] PA0 ADC callback error: {e}")

            _push_message_log(log_entry)

        except _can.CanError as e:
            print(f"[PLC RX] CAN receiver CanError: {e}")
            import traceback

            traceback.print_exc()
            _reset_bus()
            time.sleep(0.5)

        except Exception as e:
            print(f"[DEBUG] CAN receiver unexpected error: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(0.1)

    print("[PLC RX] receiver thread exit (_receiver_running=False)")

def _send_raw_frame_on_bus(arbitration_id: int, data_bytes: list, *, retries: int = 3) -> tuple:
    """Send one raw frame on the shared send bus. Returns (success, error_text)."""
    bus = _get_send_bus()
    if bus is None:
        return False, "CAN network is down"
    if len(data_bytes) < 1:
        return False, "Empty CAN payload"
    payload = [int(b) & 0xFF for b in data_bytes]
    while len(payload) < 8:
        payload.append(0)
    msg = _can.Message(
        arbitration_id=int(arbitration_id),
        data=payload[:8],
        is_extended_id=False,
    )
    for attempt in range(retries):
        try:
            with _bus_io_lock:
                bus.send(msg)
            return True, ""
        except _can.CanError as e:
            error_msg = str(e).lower()
            if "no buffer space" in error_msg or "buffer full" in error_msg:
                time.sleep(0.05 * (attempt + 1))
                continue
            if "network is down" in error_msg:
                return False, f"CAN network is down — {e}"
            return False, str(e)
    return False, "CAN buffer full after retries"


def enqueue_can_frame(
    arbitration_id: int,
    data_bytes: list,
    *,
    on_success=None,
    on_fail=None,
) -> bool:
    """Queue a raw CAN frame (e.g. PLC 0x102). Non-blocking; callbacks run on worker thread."""
    if not _CAN_AVAILABLE:
        if on_fail:
            try:
                on_fail("CAN not available (not Linux or python-can missing)")
            except Exception:
                pass
        return False
    if _msg_queue.qsize() > 20:
        if on_fail:
            try:
                on_fail("CAN send queue full")
            except Exception:
                pass
        return False
    _start_worker()
    _msg_queue.put(
        {
            "kind": "frame",
            "arb_id": int(arbitration_id),
            "data": list(data_bytes),
            "on_success": on_success,
            "on_fail": on_fail,
        }
    )
    return True


def _can_worker():
    """Worker thread to process CAN messages from the queue."""
    global _worker_running
    while _worker_running:
        try:
            # Wait for a message with a timeout to check _worker_running periodically
            msg_data = _msg_queue.get(timeout=0.1)
            if isinstance(msg_data, dict) and msg_data.get("kind") == "frame":
                arb_id = msg_data["arb_id"]
                data_bytes = msg_data["data"]
                on_success = msg_data.get("on_success")
                on_fail = msg_data.get("on_fail")
                ok, err = _send_raw_frame_on_bus(arb_id, data_bytes)
                if ok:
                    print(
                        f"[DEBUG] Raw CAN frame sent: id=0x{arb_id:03X} "
                        f"data={[hex(b) for b in data_bytes[:8]]}"
                    )
                    if on_success:
                        try:
                            on_success()
                        except Exception as e:
                            print(f"[DEBUG] raw frame on_success error: {e}")
                else:
                    print(f"ERROR: Raw CAN frame failed id=0x{arb_id:03X}: {err}")
                    if on_fail:
                        try:
                            on_fail(err or "Send failed")
                        except Exception as e:
                            print(f"[DEBUG] raw frame on_fail error: {e}")
                    if "network is down" in (err or "").lower():
                        show_error(err, severity="error")
                        _reset_bus()
                continue

            cmd, state = msg_data
            name = COMMAND_NAMES.get(cmd, f"CMD_0x{cmd:02X}")
            pin = STM32_PIN.get(cmd, "???")
            label = "ON" if state else "OFF"

            bus = _get_send_bus()
            if bus is None:
                err_msg = "CAN network is down"
                print(f"ERROR: {err_msg}, cannot send {name} {label}")
                add_gpio_log_entry(
                    cmd, state, direction="tx", error=True, error_msg=err_msg
                )
                _notify_send_fail(cmd, err_msg)
                _msg_queue.task_done()
                continue

            msg = _can.Message(
                arbitration_id=CAN_ID,
                data=[cmd, state],
                is_extended_id=False,
            )
            print(f"[DEBUG] Sending CAN msg: arbitration_id=0x{CAN_ID:03X}, data={msg.data}")
            
            success = False
            retry_count = 3
            for attempt in range(retry_count):
                try:
                    with _bus_io_lock:
                        bus.send(msg)
                    success = True
                    break
                except _can.CanError as e:
                    error_msg = str(e).lower()
                    if "no buffer space" in error_msg or "buffer full" in error_msg:
                        print(f"[DEBUG] CAN buffer full, waiting (attempt {attempt+1}/{retry_count})")
                        time.sleep(0.05 * (attempt + 1))  # Exponential backoff
                    else:
                        if "network is down" in error_msg:
                            err_text = f"CAN network is down while sending {name} {label}"
                        else:
                            err_text = f"Failed to send {name} {label} — {e}"
                        print(f"ERROR: {err_text}")
                        show_error(err_text, severity="error")
                        _reset_bus()
                        break
            
            if success:
                _gpio_status[cmd] = state
                print(
                    f"SUCCESS: {name} {label} {pin} (sent successfully) "
                    f"[cansend {CAN_INTERFACE} {CAN_ID:03X}#{cmd:02X}{state:02X}]"
                )
                add_gpio_log_entry(
                    cmd, state, direction="tx", note="Sent on CAN bus (0x200)"
                )
                for callback in _send_success_callbacks:
                    try:
                        callback(cmd, state)
                    except Exception as e:
                        print(f"[DEBUG] send_success callback error: {e}")
            else:
                _notify_send_fail(cmd, f"Failed to send {name} {label}")
                add_gpio_log_entry(
                    cmd,
                    state,
                    direction="tx",
                    error=True,
                    error_msg="Failed to send CAN message",
                )
            
        except queue.Empty:
            continue
        except Exception as e:
            print(f"[DEBUG] CAN worker error: {e}")
        finally:
            # Yield when backlog exists; longer pause only when idle (buffer protection).
            if _msg_queue.empty():
                time.sleep(0.02)
            else:
                time.sleep(0.002)
            try:
                _msg_queue.task_done()
            except Exception:
                pass


def stop_can_monitor() -> None:
    """Stop CAN worker threads and close sockets (HMI shutdown)."""
    global _worker_running, _receiver_running
    _worker_running = False
    _receiver_running = False
    reset_can_hardware()


def start_can_monitor():
    """Start the CAN receiver thread automatically (even if no messages are being sent)."""
    print("[DEBUG] start_can_monitor() called")
    # Re-open sockets so recv filters match current code after deploy.
    reset_can_hardware()
    _start_worker()


def _start_worker():
    """Start the CAN worker and receiver threads if they're not already running."""
    global _worker_thread, _worker_running, _receiver_thread, _receiver_running

    _worker_running = True
    _receiver_running = True

    # Start sender worker
    if _worker_thread is None or not _worker_thread.is_alive():
        _worker_thread = threading.Thread(target=_can_worker, daemon=True)
        _worker_thread.start()

    # Start receiver worker (restart if thread exited after stop_can_monitor)
    if _receiver_thread is None or not _receiver_thread.is_alive():
        _receiver_thread = threading.Thread(target=_can_receiver, daemon=True)
        _receiver_thread.start()
        print("[DEBUG] CAN receiver thread started")
    else:
        print("[DEBUG] CAN receiver thread already running")


def can_send(cmd: int, state: int, force: bool = False) -> bool:
    """Send [cmd, state] on CAN ID 0x200 (queued). Returns True immediately."""
    global _last_cmd, _last_state
    print(f"[DEBUG] can_send() called: cmd=0x{cmd:02X}, state={state}, force={force}")
    try:
        from logic.machine_logic import can_send_allowed

        if not can_send_allowed(int(state)):
            print(
                f"[DEBUG] can_send blocked (emergency latched): "
                f"cmd=0x{cmd:02X} state={state}"
            )
            return False
    except Exception:
        pass
    if not _CAN_AVAILABLE:
        if can_require_response():
            print(
                f"[DEBUG] CAN not available — not simulating 0x202 for "
                f"{COMMAND_NAMES.get(cmd, f'CMD_0x{cmd:02X}')} (response required)"
            )
            return False
        print(f"[DEBUG] CAN not available, simulating {COMMAND_NAMES.get(cmd, f'CMD_0x{cmd:02X}')} {'ON' if state else 'OFF'}")
        # Simulate a reply after a short delay for testing (optimistic mode only)
        def simulate_reply():
            import time
            time.sleep(0.2)  # 200ms delay to simulate STM32 processing
            _gpio_status[cmd] = state
            timestamp = _get_timestamp_ms()
            _message_log.append({
                "timestamp": timestamp,
                "arbitration_id": 0x202,
                "data": [cmd, state],
                "type": "gpio",
                "cmd": cmd,
                "state": state,
                "name": COMMAND_NAMES.get(cmd, f"CMD_0x{cmd:02X}"),
                "pin": STM32_PIN.get(cmd, "???")
            })
            if len(_message_log) > _max_log_entries:
                _message_log.pop(0)
            for callback in _gpio_status_callbacks:
                try:
                    callback(cmd, state)
                except Exception as e:
                    print(f"[DEBUG] Simulated GPIO callback error: {e}")
        threading.Thread(target=simulate_reply, daemon=True).start()
        return True
    
    # Skip duplicate consecutive messages unless force is True
    if not force and _last_cmd == cmd and _last_state == state:
        print(f"[DEBUG] Skipping duplicate CAN msg: cmd=0x{cmd:02X}, state={state}")
        return False
    
    if can_require_response() and not is_can_bus_ready():
        reason = "CAN bus not ready (can0)"
        print(
            f"[DEBUG] CAN bus not ready (can0 send/recv) — "
            f"refusing cmd=0x{cmd:02X} until 0x202 can be received"
        )
        add_gpio_log_entry(
            cmd, state, direction="ui", error=True, error_msg=reason
        )
        return False

    if _msg_queue.qsize() > 20:
        reason = "CAN send queue full"
        print(f"[DEBUG] CAN queue full, skipping msg: cmd=0x{cmd:02X}, state={state}")
        add_gpio_log_entry(
            cmd, state, direction="ui", error=True, error_msg=reason
        )
        return False
    
    _start_worker()
    _msg_queue.put((cmd, state))
    _last_cmd = cmd
    _last_state = state
    try:
        from hardware.hmi32_plc_mirror import mirror_hmi32_can_to_plc

        mirror_hmi32_can_to_plc(cmd, state)
    except Exception as exc:
        print(f"[PLC] mirror hook error: {exc}")
    return True


def set_suction_speed(percent: int) -> bool:
    """Set suction speed (0-100%) via CAN command 0x15."""
    if not _CAN_AVAILABLE:
        if can_require_response():
            print("[DEBUG] CAN not available — not simulating suction speed (response required)")
            return False
        print(f"[DEBUG] CAN not available, simulating suction speed {percent}%")
        def simulate_reply():
            import time
            time.sleep(0.2)
            timestamp = _get_timestamp_ms()
            _message_log.append({
                "timestamp": timestamp,
                "arbitration_id": 0x202,
                "data": [0x15, percent],
                "type": "gpio",
                "cmd": 0x15,
                "state": percent,
                "name": "SUCTION SPEED",
                "pin": "PA5"
            })
            if len(_message_log) > _max_log_entries:
                _message_log.pop(0)
            for callback in _gpio_status_callbacks:
                try:
                    callback(0x15, percent)
                except Exception as e:
                    print(f"[DEBUG] Simulated suction speed callback error: {e}")
        threading.Thread(target=simulate_reply, daemon=True).start()
        return True
    
    # Clamp percent to 0-100
    clamped_percent = max(0, min(100, percent))

    stm32_suction = os.environ.get("STM32_SUCTION_SPEED", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if not stm32_suction:
        return True

    _start_worker()
    _msg_queue.put((0x15, clamped_percent))
    return True


def set_plc_suction_da0_ui(ui: int, *, force: bool = False) -> bool:
    """Operations suction slider 0–4000 → PLC D8050 on CAN 0x102 (ladder must apply K53)."""
    try:
        from hardware.coolmay_plc import plc_suction_da0_enabled, send_plc_da0_from_suction_ui

        if not plc_suction_da0_enabled():
            return False
        return send_plc_da0_from_suction_ui(int(ui), force=force)
    except Exception as exc:
        print(f"[PLC] suction DA0 UI error: {exc}")
        return False


def set_plc_da1_ui(ui: int, *, force: bool = False) -> bool:
    """Operations DA1 slider 0–4000 → PLC D8051 on CAN 0x102 (ladder must apply K54)."""
    try:
        from hardware.coolmay_plc import plc_da1_enabled, send_plc_da1_from_ui

        if not plc_da1_enabled():
            return False
        return send_plc_da1_from_ui(int(ui), force=force)
    except Exception as exc:
        print(f"[PLC] DA1 UI error: {exc}")
        return False

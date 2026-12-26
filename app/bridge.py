from PyQt5.QtCore import QObject, QTimer, pyqtSlot, pyqtSignal, Qt, QDateTime, QThread, QMetaObject, Q_ARG, pyqtProperty
from PyQt5.QtCore import QAbstractListModel, QModelIndex
from PyQt5.QtQml import QQmlEngine
import json
import os
import time
from datetime import datetime

from app import machine_info_store as store
from app.config import SYNC_INTERVAL_MS, SOCKET_IO_STATE_EMIT_MS, can_require_response
from app.worker import run_background, run_machine_background
from logic.machine_logic import (
    Machine,
    get_daily_runtimes,
    get_suction_runtime_hours,
    get_suction_runtime_seconds,
    get_suction_sessions,
    sync_suction_sessions_to_api,
    set_sweeping_forced_off_ui,
    set_litter_forced_off_ui,
    get_litter_state,
    get_sweeping_state,
    get_left_extend_state,
    get_left_retract_state,
    get_right_extend_state,
    get_right_retract_state,
    get_front_up_state,
    get_front_down_state,
    get_rear_up_state,
    get_rear_down_state,
    apply_optimistic_hmi_state,
    set_can_send_callback,
    set_can_send_cancel_callback,
    emergency_activate,
    emergency_deactivate,
    emergency_latch_begin,
    emergency_shutdown_outputs,
    is_emergency_active,
)
from logic.machine_identity import read_or_create_machine_id
from hardware.can_sender import (
    add_error_log_entry,
    add_gpio_log_entry,
    get_current_distance,
    get_message_log,
    get_gpio_state,
    get_suction_adc,
    get_pa0_adc,
    get_a25_distance,
    get_a25_raw_data,
    get_a25_current_raw_data,
    get_a25_status,
    get_a25_debug_info,
    register_distance_callback,
    register_gpio_status_callback,
    register_send_success_callback,
    register_send_fail_callback,
    register_message_log_callback,
    is_can_bus_ready,
    register_suction_adc_callback,
    register_pa0_adc_callback,
    register_a25_callback,
    COMMAND_NAMES,
)
from hardware.digital_inputs import (
    cmd_for_index,
    index_for_cmd,
    is_digital_input_cmd,
    qml_rows,
)
from hardware.digital_input_poll import set_pcb_plate_polling
from hardware.coolmay_plc import (
    send_plc_digital_output,
    get_tx_status_text,
    outputs_for_qml,
    plc_can_interface_ready,
    register_plc_tx_result_callback,
)
from hardware.plc_telemetry import (
    ad0_display_text,
    ad1_display_text,
    ad2_display_text,
    da0_display_text,
    da1_display_text,
    d14_display_text,
    d200_display_text,
    get_snapshot as get_plc_telemetry_snapshot,
    get_monitor_payload as get_plc_monitor_payload,
    register_plc_telemetry_callback,
)
from hardware.d200_rpm import d200_real_display_text, d200_rpm_display_text
from hardware.plc_output_map import row_for_y

try:
    from logic.socket_client import (
        emit_state as _sock_emit_state,
        emit_can_gpio as _sock_emit_can_gpio,
        emit_a25 as _sock_emit_a25,
    )
except Exception:
    _sock_emit_state = None
    _sock_emit_can_gpio = None
    _sock_emit_a25 = None

class NotificationHistory(QAbstractListModel):
    """Model to store and manage command error notifications with timestamps."""
    
    NOTIFICATION_FILE = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data",
        "error_data",
        "error_log.json",
    )
    MAX_NOTIFICATIONS = 50
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.notifications = []
        self._load_from_file()
    
    def _load_from_file(self):
        """Load notifications from local file."""
        try:
            if os.path.exists(self.NOTIFICATION_FILE):
                with open(self.NOTIFICATION_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.notifications = data.get('notifications', [])
                    print(f"[DEBUG] Loaded {len(self.notifications)} notifications from file")
        except Exception as e:
            print(f"[ERROR] Failed to load notification history: {e}")
            self.notifications = []
    
    def _save_to_file(self):
        """Save notifications to local file."""
        try:
            os.makedirs(os.path.dirname(self.NOTIFICATION_FILE), exist_ok=True)
            with open(self.NOTIFICATION_FILE, 'w', encoding='utf-8') as f:
                json.dump({"notifications": self.notifications}, f, indent=2)
                print(f"[DEBUG] Saved {len(self.notifications)} notifications to file")
        except Exception as e:
            print(f"[ERROR] Failed to save notification history: {e}")
    
    def _append_daily_notification(self, notif: dict):
        """Append a notification to day-wise data/error_data/errorDD-MM-YYYY.json (no 50-item cap)."""
        try:
            from logic.daily_json_store import (
                atomic_write_json,
                daily_json_path,
                load_json_safe,
                parse_date_obj,
            )

            dt = parse_date_obj(notif.get("timestamp"))
            path = daily_json_path("error_data", "error", dt)
            existing = load_json_safe(path, {})
            items = existing.get("notifications") if isinstance(existing, dict) else []
            if not isinstance(items, list):
                items = []
            items.insert(0, notif)
            payload = {
                "date": dt.strftime("%d-%m-%Y"),
                "notifications": items,
            }
            atomic_write_json(path, payload)
        except Exception as e:
            print(f"[ERROR] Failed to save daily notification log: {e}")

    def add_notification(self, message: str, severity: str):
        """Add a new notification with timestamp."""
        timestamp = QDateTime.currentDateTime().toString("yyyy-MM-dd hh:mm:ss")
        self.beginInsertRows(QModelIndex(), 0, 0)
        notif = {
            "timestamp": timestamp,
            "message": message,
            "severity": severity
        }
        self.notifications.insert(0, notif)
        self.endInsertRows()
        
        # Keep max notifications and remove old ones
        if len(self.notifications) > self.MAX_NOTIFICATIONS:
            removed_count = len(self.notifications) - self.MAX_NOTIFICATIONS
            self.beginRemoveRows(QModelIndex(), self.MAX_NOTIFICATIONS, len(self.notifications) - 1)
            self.notifications = self.notifications[:self.MAX_NOTIFICATIONS]
            self.endRemoveRows()
            print(f"[DEBUG] Removed {removed_count} old notifications")
        
        # Save to file off the UI thread
        run_background("notification_save", self._save_to_file)
        run_background("notification_daily_save", lambda n=dict(notif): self._append_daily_notification(n))
    
    def rowCount(self, parent=QModelIndex()):
        return len(self.notifications)
    
    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.notifications):
            return None
        
        notif = self.notifications[index.row()]
        if role == Qt.DisplayRole or role == Qt.UserRole:
            return notif
        return None
    
    def roleNames(self):
        return {
            Qt.DisplayRole: b"display",
            Qt.UserRole: b"notification",
        }
    
    def clear_notifications(self):
        """Clear all notifications."""
        if len(self.notifications) > 0:
            self.beginResetModel()
            self.notifications.clear()
            self.endResetModel()
            run_background("notification_save", self._save_to_file)
            print("[DEBUG] Cleared all notifications")


# Button state colors
COLOR_DEFAULT = "default"
COLOR_BLUE = "blue"
COLOR_GREEN = "green"
COLOR_RED = "red"

# Primary CAN cmd/state to show pending UI as soon as the HMI button is pressed (before machine queue).
_MACHINE_CAN_UI_ARM = {
    "litter_picker_on": (0x10, 1),
    "litter_picker_off": (0x10, 0),
    "suction_on": (0x01, 1),
    "suction_off": (0x01, 0),
    "jet_on": (0x02, 1),
    "jet_off": (0x02, 0),
    "spray_on": (0x03, 1),
    "spray_off": (0x03, 0),
    "auto_sweeping_on": (0x11, 1),
    "auto_sweeping_off": (0x11, 0),
    "dump_up_on": (0x04, 1),
    "dump_up_off": (0x04, 0),
    "dump_down_on": (0x05, 1),
    "dump_down_off": (0x05, 0),
    "gate_open_on": (0x06, 1),
    "gate_open_off": (0x06, 0),
    "gate_close_on": (0x07, 1),
    "gate_close_off": (0x07, 0),
    "brush_down": (0x0F, 1),
    "brush_up": (0x0E, 1),
    "brush_down_off": (0x0F, 0),
    "brush_up_off": (0x0E, 0),
    "rear_brush_down": (0x0D, 1),
    "rear_brush_up": (0x0C, 1),
    "rear_brush_down_off": (0x0D, 0),
    "rear_brush_up_off": (0x0C, 0),
    "brush_left_left_on": (0x08, 1),
    "brush_left_left_off": (0x08, 0),
    "brush_left_right_on": (0x09, 1),
    "brush_left_right_off": (0x09, 0),
    "brush_left_extract_on": (0x08, 1),
    "brush_left_extract_off": (0x08, 0),
    "brush_left_retract_on": (0x09, 1),
    "brush_left_retract_off": (0x09, 0),
    "brush_right_left_on": (0x0A, 1),
    "brush_right_left_off": (0x0A, 0),
    "brush_right_right_on": (0x0B, 1),
    "brush_right_right_off": (0x0B, 0),
    "brush_right_extract_on": (0x0A, 1),
    "brush_right_extract_off": (0x0A, 0),
    "brush_right_retract_on": (0x0B, 1),
    "brush_right_retract_off": (0x0B, 0),
}

_REAR_BRUSH_MACHINE_ATTRS = frozenset(
    {
        "rear_brush_down",
        "rear_brush_up",
        "rear_brush_down_off",
        "rear_brush_up_off",
    }
)

# Remote monitor (dynaclean) — map CAN cmd → state key (Operations / Functions / Dumping).
_MONITOR_CMD_STATE_KEYS = {
    0x01: "suction",
    0x02: "jet",
    0x03: "spray",
    0x04: "dumpUp",
    0x05: "dumpDown",
    0x06: "gateOpen",
    0x07: "gateClose",
    0x08: "leftExtend",
    0x09: "leftRetract",
    0x0A: "rightExtend",
    0x0B: "rightRetract",
    0x0C: "rearUp",
    0x0D: "rearDown",
    0x0E: "frontUp",
    0x0F: "frontDown",
    0x10: "litter",
    0x11: "sweeping",
}

# Rear/front brush UP vs DOWN — only one ON in UI and on bus.
UP_DOWN_EXCLUSIVE = {
    0x0C: 0x0D,
    0x0D: 0x0C,
    0x0E: 0x0F,
    0x0F: 0x0E,
}


class MachineBridge(QObject):
    """Machine control + data for QML (machineBridge). Slots must live in class body for PyQt5."""

    sweepingForcedOff = pyqtSignal()
    litterForcedOff = pyqtSignal()
    litterStateChanged = pyqtSignal()
    sweepingStateChanged = pyqtSignal()
    leftExtendStateChanged = pyqtSignal()
    leftRetractStateChanged = pyqtSignal()
    rightExtendStateChanged = pyqtSignal()
    rightRetractStateChanged = pyqtSignal()
    frontUpStateChanged = pyqtSignal()
    frontDownStateChanged = pyqtSignal()
    rearUpStateChanged = pyqtSignal()
    rearDownStateChanged = pyqtSignal()
    distanceChanged = pyqtSignal()
    suctionAdcChanged = pyqtSignal(int) # # New signal for suction ADC updates
    pa0AdcChanged = pyqtSignal(int)  # PA0 water pressure ADC updates
    digitalInputStateChanged = pyqtSignal(int, int)  # index 1–16, state 0/1
    plateInputChanged = pyqtSignal(int, int, str)  # index 1–16, live wire state, label
    a25Changed = pyqtSignal()
    canMessageLogChanged = pyqtSignal()
    commandButtonColorChanged = pyqtSignal(int, str)  # cmd, color
    commandErrorOccurred = pyqtSignal(str, str)  # (message, severity: "error" / "warning")
    notificationHistoryChanged = pyqtSignal()  # Emitted when notification history updates
    machineInfoApiFinished = pyqtSignal(str, str)  # (operation: save|submit|update, result)
    machineInfoSynced = pyqtSignal()  # server pull OK (data written locally)
    machineInfoSyncFinished = pyqtSignal(bool)  # always after a pull attempt (incl. user click)
    cameraNamesChanged = pyqtSignal()
    emergencyActiveChanged = pyqtSignal()
    plcCanStatusChanged = pyqtSignal()
    plcAnalogTelemetryChanged = pyqtSignal()
    plcTxStatusChanged = pyqtSignal(str)  # y_id
    plcCommandResult = pyqtSignal(str, bool, str, bool)  # y_id, turn_on, message, success

    # Internal thread-safe signals
    _httpStateSyncFinished = pyqtSignal()
    _gpioStatusReceivedOnMain = pyqtSignal(int, int)
    _suctionAdcReceivedOnMain = pyqtSignal(int)  # New internal signal
    _pa0AdcReceivedOnMain = pyqtSignal(int)  # PA0 internal signal
    _plcResultOnMain = pyqtSignal(str, bool, str, bool)
    _plcTelemetryOnMain = pyqtSignal()

    def __init__(self):
        super().__init__()

        self.machine = Machine()
        self.notification_history = NotificationHistory(self)
        QQmlEngine.setObjectOwnership(self.notification_history, QQmlEngine.CppOwnership)

        self._sync_timer = QTimer(self)
        self._sync_timer.timeout.connect(self._schedule_api_sync)
        self._sync_timer.start(SYNC_INTERVAL_MS)
        QTimer.singleShot(2000, self._schedule_api_sync)

        self._last_state_cache = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_states)
        self._refresh_timer.start(150)

        self._http_sync_inflight = False
        self._http_sync_pending = False
        self._httpStateSyncFinished.connect(self._on_http_state_sync_finished)

        # Ensure these handlers run in the main Qt thread
        self._gpioStatusReceivedOnMain.connect(
            self.on_gpio_status_received,
            Qt.QueuedConnection,
        )
        self._suctionAdcReceivedOnMain.connect(
            self.on_suction_adc_received,
            Qt.QueuedConnection,
        )
        self._pa0AdcReceivedOnMain.connect(
            self.on_pa0_adc_received,
            Qt.QueuedConnection,
        )
        self._plcResultOnMain.connect(self._on_plc_command_result_main, Qt.QueuedConnection)
        self._plcTelemetryOnMain.connect(
            self._emit_plc_analog_telemetry,
            Qt.QueuedConnection,
        )

        self._plc_can_connected = plc_can_interface_ready()
        register_plc_tx_result_callback(self._on_plc_tx_result_threadsafe)
        register_plc_telemetry_callback(self._on_plc_telemetry_threadsafe)
        self._plc_can_timer = QTimer(self)
        self._plc_can_timer.timeout.connect(self._poll_plc_can_status)
        self._plc_can_timer.start(1500)
        self._plc_snap_cache = None
        self._camera_names_rev = 0
        self._camera_names_cache = None
        self._plc_ui_timer = QTimer(self)
        self._plc_ui_timer.timeout.connect(self._poll_plc_analog_ui)
        self._plc_ui_timer.start(400)

        # Set up callbacks from machine_logic
        set_sweeping_forced_off_ui(lambda: self._emit_in_main_thread(self.sweepingForcedOff))
        set_litter_forced_off_ui(lambda: self._emit_in_main_thread(self.litterForcedOff))

        # Set up CAN callbacks
        register_distance_callback(self._on_distance_update)
        register_gpio_status_callback(self._on_gpio_status_update)
        register_send_success_callback(self._on_can_send_success_threadsafe)
        register_send_fail_callback(self._on_can_send_failed_threadsafe)
        register_message_log_callback(self._on_message_log_updated_threadsafe)
        register_suction_adc_callback(self._on_suction_adc_update)
        register_pa0_adc_callback(self._on_pa0_adc_update)
        register_a25_callback(self._on_a25_update)

        # Button state tracking
        self._button_colors = {}
        self._pending_commands = {}
        self._pending_bus_sent = {}
        self._timeout_timers = {}
        self._trusted_ui_cmd = {}

        for cmd in COMMAND_NAMES:
            self._button_colors[cmd] = COLOR_DEFAULT
            self._pending_commands[cmd] = None
            self._pending_bus_sent[cmd] = False
            self._timeout_timers[cmd] = None
            self._trusted_ui_cmd[cmd] = None

        # Machine logic will call this when it wants to send CAN
        set_can_send_callback(self.send_can_command_with_ui_feedback)
        set_can_send_cancel_callback(self.cancel_command_ui_feedback)

        if can_require_response():
            QTimer.singleShot(800, self._sync_button_colors_from_bus)

        self._socket_state_timer = QTimer(self)
        self._socket_state_timer.timeout.connect(self._emit_socket_state_snapshot)
        self._socket_state_timer.start(SOCKET_IO_STATE_EMIT_MS)
        self._deferred_snapshot_timer = QTimer(self)
        self._deferred_snapshot_timer.setSingleShot(True)
        self._deferred_snapshot_timer.setInterval(30)
        self._deferred_snapshot_timer.timeout.connect(self._emit_socket_state_snapshot)
        QTimer.singleShot(3000, self._emit_socket_state_snapshot)

    @pyqtProperty(QAbstractListModel, constant=True)
    def notificationHistoryModel(self):
        """Stable model reference for QML ListView (do not use getNotificationHistoryModel())."""
        return self.notification_history

    def _append_error_notification(self, message: str) -> None:
        """Add error notification; no-op if model was destroyed during shutdown."""
        nh = self.notification_history
        if nh is None:
            return
        try:
            import sip

            if sip.isdeleted(nh):
                return
        except ImportError:
            pass
        try:
            nh.add_notification(message, "error")
            self.notificationHistoryChanged.emit()
        except RuntimeError:
            pass

    def _cancel_all_command_timeouts(self) -> None:
        for cmd, timer in list(self._timeout_timers.items()):
            if timer is not None:
                timer.stop()
            self._timeout_timers[cmd] = None

    def _cmd_active_for_monitor(self, cmd: int) -> bool:
        c = int(cmd) & 0xFF
        if self._button_colors.get(c) == COLOR_GREEN:
            return True
        try:
            return int(get_gpio_state(c)) == 1
        except Exception:
            return False

    def _collect_current_states(self):
        states = {
            "litter": get_litter_state(),
            "sweeping": get_sweeping_state(),
            "leftExtend": get_left_extend_state(),
            "leftRetract": get_left_retract_state(),
            "rightExtend": get_right_extend_state(),
            "rightRetract": get_right_retract_state(),
            "frontUp": get_front_up_state(),
            "frontDown": get_front_down_state(),
            "rearUp": get_rear_up_state(),
            "rearDown": get_rear_down_state(),
            "buttonColors": {f"0x{int(k):02X}": v for k, v in self._button_colors.items()},
        }
        for cmd, key in _MONITOR_CMD_STATE_KEYS.items():
            latched = bool(states.get(key))
            active = latched or self._cmd_active_for_monitor(cmd)
            states[key] = active
        return states

    def _collect_current_adc(self):
        try:
            suction = int(get_suction_adc() or 0)
        except Exception:
            suction = 0
        try:
            pa0 = int(get_pa0_adc() or 0)
        except Exception:
            pa0 = 0
        return {"suction": suction, "pa0": pa0}

    def _collect_current_distance(self):
        try:
            dist = int(get_current_distance() or 0)
        except Exception:
            dist = 0
        try:
            a25 = int(get_a25_distance() or 0)
        except Exception:
            a25 = 0
        try:
            a25_status = str(get_a25_status() or "")
        except Exception:
            a25_status = ""
        return {"cm": dist, "a25Cm": a25, "a25Status": a25_status}

    def _collect_current_runtime(self):
        return {
            "suctionSec": float(get_suction_runtime_seconds() or 0),
            "suctionHours": float(get_suction_runtime_hours() or 0),
            "daily": list(get_daily_runtimes() or []),
        }

    def _collect_current_plc(self):
        try:
            telem = get_plc_monitor_payload()
        except Exception:
            telem = {}
        return {
            "telemetry": telem,
            "canConnected": bool(self._plc_can_connected),
        }

    def _emit_socket_state_snapshot(self):
        states = self._collect_current_states()
        adc = self._collect_current_adc()
        distance = self._collect_current_distance()
        runtime = self._collect_current_runtime()
        plc = self._collect_current_plc()

        if _sock_emit_state is not None:
            try:
                from logic.socket_client import is_connected
                if is_connected():
                    _sock_emit_state(
                        states=states,
                        adc=adc,
                        distance=distance,
                        runtime=runtime,
                        plc=plc,
                    )
                    print("[DEBUG] State pushed to backend (socket)")
                    return
            except Exception as e:
                print(f"[DEBUG] socket state emit error: {e}")

        self._schedule_http_state_sync(states, adc, distance, runtime, plc)

    def _schedule_http_state_sync(self, states, adc, distance, runtime, plc=None):
        if self._http_sync_inflight:
            self._http_sync_pending = True
            return
        self._http_sync_inflight = True
        machine_id = read_or_create_machine_id()
        run_background(
            "http_state_sync",
            self._http_state_sync_worker,
            machine_id,
            states,
            adc,
            distance,
            runtime,
            plc or {},
        )

    def _http_state_sync_worker(self, machine_id, states, adc, distance, runtime, plc):
        try:
            from logic.backend_clinet import post_hmi32_state
            ok, code, body = post_hmi32_state(
                machine_id,
                states,
                adc=adc,
                distance=distance,
                runtime=runtime,
                plc=plc,
                timeout=8,
            )
            if ok:
                print("[DEBUG] HTTP state sync OK")
            else:
                print(f"[DEBUG] HTTP state sync failed: {code} {str(body)[:200]}")
        except Exception as e:
            print(f"[DEBUG] HTTP state sync error: {e}")
        finally:
            self._httpStateSyncFinished.emit()

    @pyqtSlot()
    def _on_http_state_sync_finished(self):
        self._http_sync_inflight = False
        if self._http_sync_pending:
            self._http_sync_pending = False
            self._emit_socket_state_snapshot()

    def set_button_color(self, cmd: int, color: str):
        """Set the color of a specific button."""
        cmd_i = int(cmd) & 0xFF
        if cmd_i not in self._button_colors:
            self._button_colors[cmd_i] = COLOR_DEFAULT
        old_color = self._button_colors[cmd_i]
        if old_color != color:
            print(f"[DEBUG] UI COLOR CHANGE cmd=0x{cmd_i:02X}: {old_color} -> {color}")
            self._button_colors[cmd_i] = color
            self.commandButtonColorChanged.emit(cmd_i, color)

    def _force_up_down_partner_off_ui(self, cmd: int) -> None:
        """When UP/DOWN goes ON, clear the opposite button (rear/front brushes)."""
        partner = UP_DOWN_EXCLUSIVE.get(int(cmd) & 0xFF)
        if partner is None:
            return
        pname = COMMAND_NAMES.get(partner, f"CMD 0x{partner:02X}")
        print(
            f"[DEBUG] UP/DOWN exclusive: 0x{int(cmd) & 0xFF:02X} ON -> "
            f"partner {pname} UI OFF"
        )
        self.set_button_color(partner, COLOR_DEFAULT)
        self._pending_commands[partner] = None
        self._pending_bus_sent[partner] = False
        timer = self._timeout_timers.get(partner)
        if timer:
            timer.stop()
            self._timeout_timers[partner] = None
        self._note_trusted_ui(partner, 0)

    @staticmethod
    def _color_for_gpio_state(state: int) -> str:
        return COLOR_GREEN if int(state) == 1 else COLOR_DEFAULT

    def _note_trusted_ui(self, cmd: int, state: int) -> None:
        """After 0x200 send OK — ignore conflicting 0x202 for a few seconds."""
        self._trusted_ui_cmd[cmd] = (int(state), time.monotonic())

    def _bus_gpio_conflicts_trusted_ui(self, cmd: int, bus_state: int) -> bool:
        entry = self._trusted_ui_cmd.get(cmd)
        if not entry:
            return False
        sent_state, when = entry
        if time.monotonic() - when > 5.0:
            return False
        if int(bus_state) == sent_state:
            return False
        cmd_name = COMMAND_NAMES.get(cmd, f"CMD 0x{cmd:02X}")
        print(
            f"[DEBUG] Ignoring stale 0x202 cmd=0x{cmd:02X} ({cmd_name}) "
            f"state={bus_state} (UI trust={sent_state} from recent 0x200)"
        )
        return True

    def _apply_bus_gpio_state(self, cmd: int, state: int):
        """Drive UI from CAN 0x202 when it matches recent send or no trust lock."""
        if self._bus_gpio_conflicts_trusted_ui(cmd, state):
            return
        self.set_button_color(cmd, self._color_for_gpio_state(state))

    @pyqtSlot()
    def _sync_button_colors_from_bus(self):
        if not can_require_response():
            return
        if not is_can_bus_ready():
            return
        for cmd in COMMAND_NAMES:
            if self._pending_commands.get(cmd) is not None:
                continue
            self._apply_bus_gpio_state(cmd, get_gpio_state(cmd))

    @pyqtSlot(int)
    def cancel_command_ui_feedback(self, cmd: int):
        """Revert pending UI when CAN frame was not queued."""
        self._fail_pending_command(
            cmd, "CAN command not sent", notify=False, log_error=False
        )

    def _on_message_log_updated_threadsafe(self):
        QMetaObject.invokeMethod(
            self,
            "_emit_can_message_log_changed",
            Qt.QueuedConnection,
        )

    @pyqtSlot()
    def _emit_can_message_log_changed(self):
        self.canMessageLogChanged.emit()

    def _log_can_error(self, cmd: int, state: int, reason: str) -> None:
        try:
            add_error_log_entry(cmd, int(state or 0), reason)
        except Exception as exc:
            print(f"[DEBUG] CAN log entry failed: {exc}")

    def _fail_pending_command(
        self, cmd: int, reason: str, notify: bool = True, log_error: bool = True
    ):
        if self._pending_commands.get(cmd) is None:
            return
        cmd_name = COMMAND_NAMES.get(cmd, f"CMD 0x{cmd:02X}")
        pending_state = self._pending_commands.get(cmd)
        print(f"[DEBUG] CAN pending failed cmd=0x{cmd:02X} ({cmd_name}): {reason} -> RED")
        self.set_button_color(cmd, COLOR_RED)
        if log_error:
            self._log_can_error(cmd, pending_state if pending_state is not None else 0, reason)
        self._pending_commands[cmd] = None
        self._pending_bus_sent[cmd] = False
        if self._timeout_timers.get(cmd):
            self._timeout_timers[cmd].stop()
            self._timeout_timers[cmd] = None
        if notify:
            front_brush_commands = [0x0E, 0x0F, 0x08, 0x09, 0x0A, 0x0B]
            if cmd not in front_brush_commands:
                self._append_error_notification(f"{cmd_name}: {reason}")

    def _on_can_send_failed_threadsafe(self, cmd: int, reason: str):
        QMetaObject.invokeMethod(
            self,
            "_on_can_send_failed",
            Qt.QueuedConnection,
            Q_ARG(int, cmd),
            Q_ARG(str, reason),
        )

    @pyqtSlot(int, str)
    def _on_can_send_failed(self, cmd: int, reason: str):
        self._fail_pending_command(
            cmd,
            reason or "CAN send failed",
            notify=True,
            log_error=False,
        )

    def _on_command_timeout(self, cmd: int):
        """Handle command timeout."""
        if cmd in self._pending_commands and self._pending_commands[cmd] is not None:
            expected = self._pending_commands[cmd]
            cmd_name = COMMAND_NAMES.get(cmd, f"CMD 0x{cmd:02X}")
            if self._pending_bus_sent.get(cmd):
                color = self._color_for_gpio_state(expected)
                warn = f"{cmd_name}: Sent on CAN but no 0x202 ack from STM32"
                print(
                    f"[DEBUG] CAN 0x202 timeout cmd=0x{cmd:02X} ({cmd_name}) "
                    f"but 0x200 sent OK -> {color} (no STM32 ack)"
                )
                self._log_can_error(cmd, expected, warn)
                self.set_button_color(cmd, color)
            else:
                print(f"[DEBUG] CAN reply timeout cmd=0x{cmd:02X} ({cmd_name}) -> RED")
                self.set_button_color(cmd, COLOR_RED)
                error_msg = f"{cmd_name}: CAN Network Down - No Response"
                self._log_can_error(cmd, expected, error_msg)
                front_brush_commands = [0x0E, 0x0F, 0x08, 0x09, 0x0A, 0x0B]
                if cmd not in front_brush_commands:
                    self._append_error_notification(error_msg)

            self._pending_commands[cmd] = None
            self._pending_bus_sent[cmd] = False

            if self._timeout_timers.get(cmd):
                self._timeout_timers[cmd].stop()
                self._timeout_timers[cmd] = None

    def send_can_command_with_ui_feedback(self, cmd: int, state: int):
        """
        Arm pending UI state before CAN is sent.
        Skip if the button handler already armed the same cmd/state (avoids duplicate UI + deadlock).
        """
        pending = self._pending_commands.get(cmd)
        if pending is not None and int(pending) == int(state):
            return
        if QThread.currentThread() == self.thread():
            self._arm_command_ui_feedback(cmd, state)
            return
        QMetaObject.invokeMethod(
            self,
            "_arm_command_ui_feedback",
            Qt.QueuedConnection,
            Q_ARG(int, cmd),
            Q_ARG(int, state),
        )

    def _schedule_snapshot_emit(self):
        """Coalesce and defer state snapshot off the button click paint path."""
        if not self._deferred_snapshot_timer.isActive():
            self._deferred_snapshot_timer.start()

    @pyqtSlot(int, int)
    def _arm_command_ui_feedback(self, cmd: int, state: int):
        """Mark command pending and start timeout. Runs only on main Qt thread."""
        if is_emergency_active() and int(state) != 0:
            self.commandErrorOccurred.emit(
                "Emergency active — release emergency to operate.",
                "warning",
            )
            return

        if self._timeout_timers.get(cmd):
            self._timeout_timers[cmd].stop()
            self._timeout_timers[cmd] = None

        fast_ui = not can_require_response()
        if fast_ui:
            self.set_button_color(cmd, self._color_for_gpio_state(state))
        else:
            self.set_button_color(cmd, COLOR_BLUE)
        self._pending_commands[cmd] = state
        self._pending_bus_sent[cmd] = False
        label = "ON" if state else "OFF"
        try:
            add_gpio_log_entry(
                cmd,
                state,
                direction="ui",
                note=f"HMI button {label} (pending)",
            )
        except Exception as exc:
            print(f"[DEBUG] UI CAN log entry failed: {exc}")

        try:
            timeout_ms = int(os.environ.get("CAN_UI_TIMEOUT_MS", "1500"))
        except ValueError:
            timeout_ms = 1500
        timeout_ms = max(400, min(10000, timeout_ms))
        timeout_timer = QTimer(self)
        timeout_timer.setSingleShot(True)
        timeout_timer.timeout.connect(lambda c=cmd: self._on_command_timeout(c))
        timeout_timer.start(timeout_ms)

        self._timeout_timers[cmd] = timeout_timer
        apply_optimistic_hmi_state(cmd, state)
        self._emit_output_state_signals(cmd)
        if int(state) == 1 and int(cmd) in UP_DOWN_EXCLUSIVE:
            self._force_up_down_partner_off_ui(cmd)
        self._schedule_snapshot_emit()

    @pyqtSlot(int, int)
    def _arm_plc_only_ui_feedback(self, cmd: int, state: int):
        """PLC 0x102 only (no CAN 0x200) — do not arm pending/timeout (avoids false RED on OFF)."""
        if is_emergency_active() and int(state) != 0:
            self.commandErrorOccurred.emit(
                "Emergency active — release emergency to operate.",
                "warning",
            )
            return
        if self._timeout_timers.get(cmd):
            self._timeout_timers[cmd].stop()
            self._timeout_timers[cmd] = None
        self._pending_commands[cmd] = None
        self._pending_bus_sent[cmd] = False
        self.set_button_color(cmd, self._color_for_gpio_state(state))
        apply_optimistic_hmi_state(cmd, state)
        self._emit_output_state_signals(cmd)
        if int(state) == 1 and int(cmd) in UP_DOWN_EXCLUSIVE:
            self._force_up_down_partner_off_ui(cmd)
        self._schedule_snapshot_emit()

    def _on_can_send_success_threadsafe(self, cmd: int, state: int):
        QMetaObject.invokeMethod(
            self,
            "_on_can_bus_send_ok",
            Qt.QueuedConnection,
            Q_ARG(int, cmd),
            Q_ARG(int, state),
        )

    @pyqtSlot(int, int)
    def _on_can_bus_send_ok(self, cmd: int, state: int):
        """Bus send succeeded — update UI (0x202 may still arrive later)."""
        pending = self._pending_commands.get(cmd)
        if pending is not None and pending != state:
            return
        self._pending_bus_sent[cmd] = True
        cmd_name = COMMAND_NAMES.get(cmd, f"CMD 0x{cmd:02X}")
        if state == 1:
            print(f"[DEBUG] CAN sent cmd=0x{cmd:02X} ({cmd_name}) -> GREEN (0x200 OK)")
            self.set_button_color(cmd, COLOR_GREEN)
        else:
            print(f"[DEBUG] CAN sent cmd=0x{cmd:02X} ({cmd_name}) -> DEFAULT (0x200 OK)")
            self.set_button_color(cmd, COLOR_DEFAULT)
        self._pending_commands[cmd] = None
        self._pending_bus_sent[cmd] = False
        if self._timeout_timers.get(cmd):
            self._timeout_timers[cmd].stop()
            self._timeout_timers[cmd] = None
        self._note_trusted_ui(cmd, state)
        if int(state) == 1 and int(cmd) in UP_DOWN_EXCLUSIVE:
            self._force_up_down_partner_off_ui(cmd)

    @pyqtSlot(int, int)
    def _on_can_send_success(self, cmd: int, state: int):
        """Legacy name — use _on_can_bus_send_ok."""
        self._on_can_bus_send_ok(cmd, state)

    @staticmethod
    def _ignore_rear_brush_bus_gpio(cmd: int) -> bool:
        if int(cmd) not in (0x0C, 0x0D):
            return False
        try:
            from logic.machine_logic import rear_brush_stm32_enabled

            return not rear_brush_stm32_enabled()
        except Exception:
            return True

    def on_gpio_status_received(self, cmd: int, state: int):
        """Handle GPIO status received from STM32."""
        if self._ignore_rear_brush_bus_gpio(cmd):
            return
        if is_digital_input_cmd(cmd):
            idx = index_for_cmd(cmd)
            from hardware.digital_inputs import is_plate_toggle_cmd
            from hardware.plate_input_actions import handle_plate_input_status

            display = int(state)
            if is_plate_toggle_cmd(cmd):
                latched = handle_plate_input_status(cmd, state, self)
                if latched is not None:
                    display = int(latched)
            if idx is not None:
                self.digitalInputStateChanged.emit(idx, display)
            return

        if _sock_emit_can_gpio is not None:
            try:
                _sock_emit_can_gpio(cmd, state)
            except Exception:
                pass

        # Define mutual exclusion groups
        group_litter_sweeping = [0x10, 0x11]
        group_up_down = [0x0C, 0x0D, 0x0E, 0x0F]
        group_extract_retract = [0x08, 0x09, 0x0A, 0x0B]
        
        # Front brush commands - disable wiring issue notifications for these
        front_brush_commands = [0x0E, 0x0F, 0x08, 0x09, 0x0A, 0x0B]

        if cmd in self._pending_commands and self._pending_commands[cmd] is not None:
            expected_state = self._pending_commands[cmd]
            cmd_name = COMMAND_NAMES.get(cmd, f"CMD 0x{cmd:02X}")

            if expected_state == state:
                print(
                    f"[DEBUG] CAN 0x202 confirmed cmd=0x{cmd:02X} ({cmd_name}) "
                    f"state={state} -> {self._color_for_gpio_state(state)}"
                )
                self._apply_bus_gpio_state(cmd, state)
                if int(state) == 1 and int(cmd) in UP_DOWN_EXCLUSIVE:
                    self._force_up_down_partner_off_ui(cmd)
            else:
                print(
                    f"[DEBUG] CAN 0x202 received cmd=0x{cmd:02X} ({cmd_name}) "
                    f"state={state} expected={expected_state} -> RED"
                )
                self.set_button_color(cmd, COLOR_RED)

                error_msg = f"{cmd_name}: Board/Wiring Issue - Wrong Response"
                self._log_can_error(cmd, expected_state, error_msg)
                if cmd not in front_brush_commands:
                    self._append_error_notification(error_msg)

            self._pending_commands[cmd] = None
            self._pending_bus_sent[cmd] = False

            if self._timeout_timers.get(cmd):
                self._timeout_timers[cmd].stop()
                self._timeout_timers[cmd] = None

        elif can_require_response() and is_can_bus_ready():
            cmd_name = COMMAND_NAMES.get(cmd, f"CMD 0x{cmd:02X}")
            print(
                f"[DEBUG] CAN 0x202 bus status cmd=0x{cmd:02X} ({cmd_name}) "
                f"state={state} -> {self._color_for_gpio_state(state)}"
            )
            self._apply_bus_gpio_state(cmd, state)

        else:
            # Optimistic mode: only mutual-exclusion groups follow live 0x202.
            is_in_exclusion_group = (
                cmd in group_litter_sweeping
                or cmd in group_up_down
                or cmd in group_extract_retract
            )

            if is_in_exclusion_group:
                if state == 0:
                    print(f"[DEBUG] CAN 0x202 received auto-off cmd=0x{cmd:02X} -> DEFAULT")
                else:
                    print(f"[DEBUG] CAN 0x202 received auto-on cmd=0x{cmd:02X} -> GREEN")
                self._apply_bus_gpio_state(cmd, state)
                if int(state) == 1 and int(cmd) in UP_DOWN_EXCLUSIVE:
                    self._force_up_down_partner_off_ui(cmd)
            else:
                print(f"[DEBUG] Periodic status ignored for UI color: cmd=0x{cmd:02X}, state={state}")

    @pyqtSlot(int, result=str)
    def getCommandButtonColor(self, cmd: int):
        """Get the color of a specific command button for QML."""
        return self._button_colors.get(cmd, COLOR_DEFAULT)

    def _emit_in_main_thread(self, signal):
        """Emit a signal safely from any thread."""
        QTimer.singleShot(0, signal.emit)

    def _on_distance_update(self, distance_cm):
        """Called when a new distance reading is received from STM32."""
        print(f"[DEBUG] MachineBridge: Distance update received: {distance_cm} cm")
        self._emit_in_main_thread(self.distanceChanged)

    def _on_gpio_status_update(self, cmd, state):
        """Called when a new GPIO status is received from STM32."""
        print(f"[DEBUG] MachineBridge: GPIO update received: cmd={cmd:02X}, state={state}")

        QTimer.singleShot(0, self.canMessageLogChanged.emit)
        self._gpioStatusReceivedOnMain.emit(cmd, state)

    def _on_suction_adc_update(self, adc_value):
        """Called when a new suction analog value is received from STM32."""
        print(f"[DEBUG] MachineBridge: Suction ADC update received: {adc_value}")
        QTimer.singleShot(0, self.canMessageLogChanged.emit)
        self._suctionAdcReceivedOnMain.emit(adc_value)

    def _on_pa0_adc_update(self, adc_value):
        """Called when a new PA0 analog value is received from STM32."""
        print(f"[DEBUG] MachineBridge: PA0 ADC update received: {adc_value}")
        QTimer.singleShot(0, self.canMessageLogChanged.emit)
        self._pa0AdcReceivedOnMain.emit(int(adc_value))

    def _on_a25_update(self, distance, raw_data, status):
        """Called when a new A25 sensor reading is received."""
        print(f"[DEBUG] MachineBridge: A25 update received: distance={distance}, status={status}")
        if _sock_emit_a25 is not None:
            try:
                _sock_emit_a25(distance, raw_data, status)
            except Exception:
                pass
        QTimer.singleShot(0, self.canMessageLogChanged.emit)
        self._emit_in_main_thread(self.a25Changed)

    def on_suction_adc_received(self, adc_value):
        """Handle suction ADC update on main thread."""
        print(f"[DEBUG] MachineBridge (main thread): Suction ADC={adc_value}")
        self.suctionAdcChanged.emit(adc_value)

    def on_pa0_adc_received(self, adc_value):
        """Handle PA0 ADC update on main thread."""
        print(f"[DEBUG] MachineBridge (main thread): PA0 ADC={adc_value}")
        self.pa0AdcChanged.emit(int(adc_value))

    @pyqtSlot(result=int)
    def getPa0Adc(self):
        value = int(get_pa0_adc())
        print(f"[DEBUG] MachineBridge.getPa0Adc() = {value}")
        return value

    @pyqtSlot(int, result=int)
    def getDigitalInputState(self, input_index: int):
        """F_IN01–16: live wire level (1 = wire active / to GND)."""
        cmd = cmd_for_index(int(input_index))
        if cmd is None:
            return 0
        return int(get_gpio_state(cmd))

    @pyqtSlot(result="QVariantList")
    def getDigitalInputRows(self):
        return qml_rows()

    @pyqtSlot(bool)
    def setPcbPlateInputPollingEnabled(self, enabled: bool):
        """On PCB Plate page: poll F_IN via CAN 0x200 for fast green/red updates."""
        set_pcb_plate_polling(enabled)

    def _refresh_states(self):
        snap = (
            bool(get_litter_state()),
            bool(get_sweeping_state()),
            bool(get_left_extend_state()),
            bool(get_left_retract_state()),
            bool(get_right_extend_state()),
            bool(get_right_retract_state()),
            bool(get_front_up_state()),
            bool(get_front_down_state()),
            bool(get_rear_up_state()),
            bool(get_rear_down_state()),
        )
        prev = self._last_state_cache
        if snap == prev:
            return
        self._last_state_cache = snap
        signals = (
            self.litterStateChanged,
            self.sweepingStateChanged,
            self.leftExtendStateChanged,
            self.leftRetractStateChanged,
            self.rightExtendStateChanged,
            self.rightRetractStateChanged,
            self.frontUpStateChanged,
            self.frontDownStateChanged,
            self.rearUpStateChanged,
            self.rearDownStateChanged,
        )
        for idx, sig in enumerate(signals):
            if prev is None or snap[idx] != prev[idx]:
                sig.emit()

    def _emit_output_state_signals(self, cmd: int) -> None:
        c = int(cmd) & 0xFF
        if c == 0x10:
            self.litterStateChanged.emit()
            self.sweepingStateChanged.emit()
        elif c == 0x11:
            self.sweepingStateChanged.emit()
            self.litterStateChanged.emit()
        elif c == 0x08:
            self.leftExtendStateChanged.emit()
            self.leftRetractStateChanged.emit()
        elif c == 0x09:
            self.leftRetractStateChanged.emit()
            self.leftExtendStateChanged.emit()
        elif c == 0x0A:
            self.rightExtendStateChanged.emit()
            self.rightRetractStateChanged.emit()
        elif c == 0x0B:
            self.rightRetractStateChanged.emit()
            self.rightExtendStateChanged.emit()
        elif c == 0x0E:
            self.frontUpStateChanged.emit()
            self.frontDownStateChanged.emit()
        elif c == 0x0F:
            self.frontDownStateChanged.emit()
            self.frontUpStateChanged.emit()
        elif c == 0x0C:
            self.rearUpStateChanged.emit()
            self.rearDownStateChanged.emit()
        elif c == 0x0D:
            self.rearDownStateChanged.emit()
            self.rearUpStateChanged.emit()

    @pyqtSlot(int, result=bool)
    def getGpioState(self, cmd):
        """Get the state of a specific GPIO command from HMI32."""
        return get_gpio_state(cmd) == 1

    def _run(self, label: str, fn):
        run_background(label, fn)

    def _machine(self, attr: str):
        if is_emergency_active():
            self.commandErrorOccurred.emit(
                "Emergency active — release emergency to operate.",
                "warning",
            )
            return
        arm = _MACHINE_CAN_UI_ARM.get(attr)
        if arm is not None:
            from logic.machine_logic import rear_brush_stm32_enabled

            if attr in _REAR_BRUSH_MACHINE_ATTRS and not rear_brush_stm32_enabled():
                self._arm_plc_only_ui_feedback(arm[0], arm[1])
            else:
                self._arm_command_ui_feedback(arm[0], arm[1])
        run_machine_background(attr, getattr(self.machine, attr))

    def _run_machine(self, label: str, fn):
        if is_emergency_active():
            self.commandErrorOccurred.emit(
                "Emergency active — release emergency to operate.",
                "warning",
            )
            return
        run_machine_background(label, fn)

    def _reset_ui_after_emergency_stop(self):
        for cmd in COMMAND_NAMES:
            if is_digital_input_cmd(cmd):
                continue
            self.set_button_color(cmd, COLOR_DEFAULT)
            self._pending_commands[cmd] = None
            self._pending_bus_sent[cmd] = False
            if self._timeout_timers.get(cmd):
                self._timeout_timers[cmd].stop()
                self._timeout_timers[cmd] = None
        self._emit_socket_state_snapshot()

    @pyqtSlot(result=bool)
    def isEmergencyActive(self):
        return bool(is_emergency_active())

    @pyqtSlot()
    def emergencyStop(self):
        """Latch emergency: all outputs OFF; block new ON until release."""
        emergency_latch_begin()
        self.emergencyActiveChanged.emit()

        def work():
            try:
                emergency_shutdown_outputs(self.machine)
            finally:
                QMetaObject.invokeMethod(
                    self,
                    "_after_emergency_stop",
                    Qt.QueuedConnection,
                )

        run_machine_background("emergency_stop", work)

    @pyqtSlot()
    def _after_emergency_stop(self):
        self._reset_ui_after_emergency_stop()
        self._refresh_states()
        self.emergencyActiveChanged.emit()
        self.commandErrorOccurred.emit(
            "Emergency active — all outputs OFF. Release when safe.",
            "error",
        )

    @pyqtSlot()
    def emergencyRelease(self):
        emergency_deactivate()
        self.emergencyActiveChanged.emit()

    def _machine_config_sync_worker(self, force: bool = False):
        ok = store.sync_from_api(force=force)
        self.machineInfoSyncFinished.emit(ok)
        if ok:
            self.machineInfoSynced.emit()

    def _schedule_api_sync(self, force: bool = False):
        run_background("machine_config_sync", self._machine_config_sync_worker, force)

    @pyqtSlot(bool)
    def refreshMachineInfoFromApi(self, force=False):
        """Pull machine info from Monitor PLC DB. force=True on sidebar open (skips 404 backoff)."""
        self._schedule_api_sync(bool(force))

    @pyqtSlot()
    def refreshMachineInfoFromApiNow(self):
        """QML-friendly alias: immediate pull when opening Machine Info."""
        self.refreshMachineInfoFromApi(True)

    @pyqtSlot(result=int)
    def getCurrentDistance(self):
        return get_current_distance()

    @pyqtSlot(result=int)
    def getSuctionAdc(self):
        return get_suction_adc()

    @pyqtSlot(result="QVariantList")
    def getCanMessageLog(self):
        return get_message_log()

    # ----- Litter picker -----
    @pyqtSlot()
    def litterPickerOn(self):
        self._machine("litter_picker_on")
        self._emit_in_main_thread(self.litterStateChanged)
        self._emit_in_main_thread(self.sweepingStateChanged)

    @pyqtSlot()
    def litterPickerOff(self):
        self._machine("litter_picker_off")
        self._emit_in_main_thread(self.litterStateChanged)

    @pyqtSlot(result=bool)
    def getLitterState(self):
        return get_litter_state()

    # ----- Auto sweeping -----
    @pyqtSlot()
    def autoSweepingOn(self):
        self._machine("auto_sweeping_on")
        self._emit_in_main_thread(self.sweepingStateChanged)
        self._emit_in_main_thread(self.litterStateChanged)

    @pyqtSlot()
    def autoSweepingOff(self):
        self._machine("auto_sweeping_off")
        self._emit_in_main_thread(self.sweepingStateChanged)

    @pyqtSlot(result=bool)
    def getSweepingState(self):
        return get_sweeping_state()

    @pyqtSlot(result=bool)
    def getLeftExtendState(self):
        return get_left_extend_state()

    @pyqtSlot(result=bool)
    def getLeftRetractState(self):
        return get_left_retract_state()

    @pyqtSlot(result=bool)
    def getRightExtendState(self):
        return get_right_extend_state()

    @pyqtSlot(result=bool)
    def getRightRetractState(self):
        return get_right_retract_state()

    @pyqtSlot(result=bool)
    def getFrontUpState(self):
        return get_front_up_state()

    @pyqtSlot(result=bool)
    def getFrontDownState(self):
        return get_front_down_state()

    @pyqtSlot(result=bool)
    def getRearUpState(self):
        return get_rear_up_state()

    @pyqtSlot(result=bool)
    def getRearDownState(self):
        return get_rear_down_state()

    # ----- Suction -----
    @pyqtSlot()
    def suctionOn(self):
        self._machine("suction_on")

    @pyqtSlot(float)
    def suctionSetPower(self, volts):
        self._run("suction_set_power", lambda: self.machine.suction_set_power(volts))

    @pyqtSlot(int)
    def setSuctionSpeed(self, percent):
        print(f"[DEBUG] MachineBridge.setSuctionSpeed({percent})")
        self.machine.suction_set_speed(int(percent))

    @pyqtSlot(int)
    @pyqtSlot(int, bool)
    def setPlcSuctionDa0(self, ui_value, force=False):
        """Send slider setpoint to PLC; use getPlcDa0Display() for ladder feedback."""
        print(f"[DEBUG] MachineBridge.setPlcSuctionDa0({ui_value}, force={force})")
        self.machine.suction_set_da0_ui(int(ui_value), force=bool(force))

    @pyqtSlot(int)
    @pyqtSlot(int, bool)
    def setPlcDa1(self, ui_value, force=False):
        """Send DA1 slider setpoint on CAN 0x102 K54; use getPlcDa1Display() for feedback."""
        print(f"[DEBUG] MachineBridge.setPlcDa1({ui_value}, force={force})")
        self.machine.da1_set_ui(int(ui_value), force=bool(force))

    @pyqtSlot()
    def suctionOff(self):
        self._machine("suction_off")

    # ----- Jet -----
    @pyqtSlot()
    def jetOn(self):
        self._machine("jet_on")

    @pyqtSlot()
    def jetOff(self):
        self._machine("jet_off")

    # ----- Spray -----
    @pyqtSlot()
    def sprayOn(self):
        self._machine("spray_on")

    @pyqtSlot()
    def sprayOff(self):
        self._machine("spray_off")

    # ----- Vacuum -----
    @pyqtSlot()
    def vacuumOn(self):
        self._machine("vacuum_on")

    @pyqtSlot()
    def vacuumOff(self):
        self._machine("vacuum_off")

    # ----- Filter clean (PLC Y027/Y030/Y031 only — no STM32 0x12–0x14) -----
    @pyqtSlot()
    def filterCleanPhasePurge(self):
        self._run_machine("filter_clean_phase_purge", self.machine.filter_clean_phase_purge)

    @pyqtSlot()
    def filterCleanPhaseMotor(self):
        self._run_machine("filter_clean_phase_motor", self.machine.filter_clean_phase_motor)

    @pyqtSlot()
    def filterCleanPhaseUserStopped(self):
        self._run_machine("filter_clean_phase_user_stopped", self.machine.filter_clean_phase_user_stopped)

    @pyqtSlot()
    def filterCleanPhaseFinish(self):
        self._run_machine("filter_clean_phase_finish", self.machine.filter_clean_phase_finish)

    @pyqtSlot()
    def filterCleanOff(self):
        self._run_machine("filter_clean_off", self.machine.filter_clean_off)

    # ----- Dump -----
    @pyqtSlot()
    def dumpUpOn(self):
        self._machine("dump_up_on")

    @pyqtSlot()
    def dumpUpOff(self):
        self._machine("dump_up_off")

    @pyqtSlot()
    def dumpDownOn(self):
        self._machine("dump_down_on")

    @pyqtSlot()
    def dumpDownOff(self):
        self._machine("dump_down_off")

    @pyqtSlot()
    def dumpLeftOn(self):
        self._machine("dump_left_on")

    @pyqtSlot()
    def dumpLeftOff(self):
        self._machine("dump_left_off")

    # ----- Gate -----
    @pyqtSlot()
    def gateOpenOn(self):
        self._machine("gate_open_on")

    @pyqtSlot()
    def gateOpenOff(self):
        self._machine("gate_open_off")

    @pyqtSlot()
    def gateCloseOn(self):
        self._machine("gate_close_on")

    @pyqtSlot()
    def gateCloseOff(self):
        self._machine("gate_close_off")

    # ----- Front brush -----
    @pyqtSlot()
    def brushDown(self):
        self._machine("brush_down")

    @pyqtSlot()
    def brushUp(self):
        self._machine("brush_up")

    @pyqtSlot()
    def brushDownOff(self):
        self._machine("brush_down_off")

    @pyqtSlot()
    def brushUpOff(self):
        self._machine("brush_up_off")

    # ----- Rear brush -----
    @pyqtSlot()
    def rearBrushDown(self):
        self._machine("rear_brush_down")

    @pyqtSlot()
    def rearBrushUp(self):
        self._machine("rear_brush_up")

    @pyqtSlot()
    def rearBrushDownOff(self):
        self._machine("rear_brush_down_off")

    @pyqtSlot()
    def rearBrushUpOff(self):
        self._machine("rear_brush_up_off")

    # ----- Left brush -----
    @pyqtSlot()
    def brushLeftExtractOn(self):
        self._machine("brush_left_extract_on")

    @pyqtSlot()
    def brushLeftExtractOff(self):
        self._machine("brush_left_extract_off")

    @pyqtSlot()
    def brushLeftRetractOn(self):
        self._machine("brush_left_retract_on")

    @pyqtSlot()
    def brushLeftRetractOff(self):
        self._machine("brush_left_retract_off")

    @pyqtSlot()
    def brushLeftLeftOn(self):
        self._machine("brush_left_left_on")

    @pyqtSlot()
    def brushLeftLeftOff(self):
        self._machine("brush_left_left_off")

    @pyqtSlot()
    def brushLeftRightOn(self):
        self._machine("brush_left_right_on")

    @pyqtSlot()
    def brushLeftRightOff(self):
        self._machine("brush_left_right_off")

    # ----- Right brush -----
    @pyqtSlot()
    def brushRightExtractOn(self):
        self._machine("brush_right_extract_on")

    @pyqtSlot()
    def brushRightExtractOff(self):
        self._machine("brush_right_extract_off")

    @pyqtSlot()
    def brushRightRetractOn(self):
        self._machine("brush_right_retract_on")

    @pyqtSlot()
    def brushRightRetractOff(self):
        self._machine("brush_right_retract_off")

    @pyqtSlot()
    def brushRightLeftOn(self):
        print("MachineBridge.brushRightLeftOn() CALLED!")
        self._machine("brush_right_left_on")

    @pyqtSlot()
    def brushRightLeftOff(self):
        print("MachineBridge.brushRightLeftOff() CALLED!")
        self._machine("brush_right_left_off")

    @pyqtSlot()
    def brushRightRightOn(self):
        self._machine("brush_right_right_on")

    @pyqtSlot()
    def brushRightRightOff(self):
        self._machine("brush_right_right_off")

    # ----- Reports / runtime -----
    @pyqtSlot(result=float)
    def getSuctionRuntimeHours(self):
        return get_suction_runtime_hours()

    @pyqtSlot(result=float)
    def getSuctionRuntimeSeconds(self):
        return get_suction_runtime_seconds()

    @pyqtSlot(result="QVariantList")
    def getDailyRuntimes(self):
        return get_daily_runtimes()

    @pyqtSlot(result="QVariantList")
    def getSuctionSessions(self):
        return get_suction_sessions()

    @pyqtSlot()
    def syncSuctionSessionsToApi(self):
        self._run("sync_suction_sessions", sync_suction_sessions_to_api)

    # ----- Machine info -----
    @pyqtSlot(result="QVariantMap")
    def loadMachineInfo(self):
        return store.load_local()

    @pyqtSlot(result=str)
    def getMachineId(self):
        return read_or_create_machine_id()

    @pyqtSlot(result=bool)
    def hasMachinePasswordSet(self):
        return store.has_password()

    @pyqtSlot(str, result=bool)
    def verifyMachinePassword(self, entered):
        return store.verify_password(entered)

    @pyqtSlot("QVariantMap")
    def saveMachineInfo(self, data):
        store.save_local(dict(data))

    @pyqtSlot(str, str, str, str, str, result=str)
    def submitMachineInfo(self, machine_id, client_name, location, plate, password):
        run_background(
            "submit_machine_info",
            self._submit_machine_info_worker,
            machine_id,
            client_name,
            location,
            plate,
            password,
        )
        return "pending"

    @pyqtSlot(str, str, str, str, str, result=str)
    def updateMachineInfo(self, machine_id, client_name, location, plate, password):
        run_background(
            "update_machine_info",
            self._update_machine_info_worker,
            machine_id,
            client_name,
            location,
            plate,
            password,
        )
        return "pending"

    def _save_machine_info_worker(
        self, machine_id, client_name, location, plate, password
    ):
        result = store.save_to_api(
            machine_id, client_name, location, plate, password
        )
        self.machineInfoApiFinished.emit("save", result)

    def _submit_machine_info_worker(
        self, machine_id, client_name, location, plate, password
    ):
        result = store.save_to_api(
            machine_id, client_name, location, plate, password
        )
        self.machineInfoApiFinished.emit("submit", result)

    def _update_machine_info_worker(
        self, machine_id, client_name, location, plate, password
    ):
        result = store.save_to_api(
            machine_id, client_name, location, plate, password
        )
        self.machineInfoApiFinished.emit("update", result)

    @pyqtProperty(int, notify=cameraNamesChanged)
    def cameraNamesRevision(self):
        return self._camera_names_rev

    def _get_camera_names_cached(self):
        if self._camera_names_cache is None:
            from app.camera_names_store import load_camera_names

            self._camera_names_cache = load_camera_names()
        return self._camera_names_cache

    @pyqtSlot(result=str)
    def getCameraNamesJson(self):
        return json.dumps(self._get_camera_names_cached(), ensure_ascii=False)

    @pyqtSlot(int, result=str)
    def getBncCameraName(self, cam_id: int):
        cid = str(int(cam_id))
        return self._get_camera_names_cached().get("bnc", {}).get(cid) or f"BNC {cid}"

    @pyqtSlot(int, result=str)
    def getMdvrCameraName(self, cam_id: int):
        cid = str(int(cam_id))
        return self._get_camera_names_cached().get("mdvr", {}).get(cid) or f"MDVR {cid}"

    @pyqtSlot(int, result=bool)
    def isBncCameraEnabled(self, cam_id: int):
        cid = str(int(cam_id))
        return bool(self._get_camera_names_cached().get("bnc_enabled", {}).get(cid, True))

    @pyqtSlot(int, result=bool)
    def isMdvrCameraEnabled(self, cam_id: int):
        cid = str(int(cam_id))
        return bool(self._get_camera_names_cached().get("mdvr_enabled", {}).get(cid, True))

    @pyqtSlot(result=int)
    def getGpsSaveIntervalSec(self):
        return int(self._get_camera_names_cached().get("gps_save_interval_sec", 2) or 2)

    @pyqtSlot(result=int)
    def getScreenshotIntervalMin(self):
        return int(self._get_camera_names_cached().get("screenshot_interval_min", 5) or 5)

    @pyqtSlot(result=float)
    def getRpmToKmhFactor(self):
        try:
            v = float(self._get_camera_names_cached().get("rpm_to_kmh_factor", 1.0))
            return v if v > 0 else 1.0
        except (TypeError, ValueError):
            return 1.0

    @pyqtSlot(result=float)
    def getPressureMultiplier(self):
        try:
            v = float(self._get_camera_names_cached().get("pressure_multiplier", 1.0))
            return v if v > 0 else 1.0
        except (TypeError, ValueError):
            return 1.0

    @pyqtSlot(str, str, result=str)
    def getNavLabel(self, page_name: str, default_label: str):
        key = str(page_name or "").strip()
        labels = self._get_camera_names_cached().get("nav_labels") or {}
        if isinstance(labels, dict) and labels.get(key):
            return str(labels.get(key))
        return str(default_label or "")

    @pyqtSlot(str, result=bool)
    def saveNavLabelsJson(self, labels_json: str):
        try:
            from app.camera_names_store import load_camera_names, save_camera_names

            incoming = json.loads(labels_json or "{}")
            if not isinstance(incoming, dict):
                return False
            current = load_camera_names()
            current["nav_labels"] = incoming
            saved = save_camera_names(current)
            self._camera_names_cache = saved
            self._camera_names_rev += 1
            self.cameraNamesChanged.emit()
            return True
        except Exception as exc:
            print(f"[NAV] saveNavLabelsJson failed: {exc}")
            return False

    @pyqtSlot(str, result=bool)
    def saveCameraNamesJson(self, payload_json: str):
        try:
            from app.camera_names_store import save_camera_names

            raw = json.loads(payload_json or "{}")
            saved = save_camera_names(raw)
            self._camera_names_cache = saved
            self._camera_names_rev += 1
            self.cameraNamesChanged.emit()
            try:
                from logic.socket_client import emit_camera_config

                emit_camera_config(saved)
            except Exception:
                pass
            return True
        except Exception as exc:
            print(f"[CAMERA] saveCameraNamesJson failed: {exc}")
            return False

    @pyqtSlot(str, str, str, str, str)
    def saveMachineInfoToApi(self, machine_id, client_name, location, plate, password):
        run_background(
            "save_machine_info",
            self._save_machine_info_worker,
            machine_id,
            client_name,
            location,
            plate,
            password,
        )

    @pyqtSlot(result=int)
    def getA25Distance(self):
        return get_a25_distance()

    @pyqtSlot(result="QVariantList")
    def getA25RawData(self):
        return get_a25_raw_data()

    @pyqtSlot(result=str)
    def getA25Status(self):
        return get_a25_status()

    @pyqtSlot(result=str)
    def getA25DebugInfo(self):
        return get_a25_debug_info()

    @pyqtSlot(result="QVariantList")
    def getA25CurrentRawData(self):
        return get_a25_current_raw_data()

    # ----- Notification History -----
    @pyqtSlot(result="QVariant")
    def getNotificationHistoryModel(self):
        """Return the notification history model for QML."""
        return self.notification_history
    
    @pyqtSlot()
    def clearNotificationHistory(self):
        """Clear all notifications from history."""
        self.notification_history.clear_notifications()
        self.notificationHistoryChanged.emit()

    # ----- COOLMAY PLC digital outputs (CAN 0x102) -----

    def _poll_plc_can_status(self):
        ready = plc_can_interface_ready()
        if ready != self._plc_can_connected:
            self._plc_can_connected = ready
            self.plcCanStatusChanged.emit()
            self.plcAnalogTelemetryChanged.emit()

    def _on_plc_telemetry_threadsafe(self):
        self._plcTelemetryOnMain.emit()

    def _emit_plc_analog_telemetry(self):
        self.plcAnalogTelemetryChanged.emit()

    def _poll_plc_analog_ui(self):
        snap = get_plc_telemetry_snapshot()
        key = (
            snap.get("ad0_valid"),
            snap.get("ad0_c"),
            snap.get("ad1_valid"),
            snap.get("ad1_c"),
            snap.get("ad2_valid"),
            snap.get("ad2_c"),
            snap.get("d200_valid"),
            snap.get("d200_count"),
            snap.get("da0_valid"),
            snap.get("da0_raw"),
            snap.get("d14_valid"),
            snap.get("d14"),
            snap.get("d15"),
            snap.get("d16"),
            snap.get("d17"),
        )
        if key != self._plc_snap_cache:
            self._plc_snap_cache = key
            if (
                snap.get("ad0_valid")
                or snap.get("ad1_valid")
                or snap.get("ad2_valid")
                or                 snap.get("d200_valid")
                or snap.get("da0_valid")
                or snap.get("d14_valid")
            ):
                self.plcAnalogTelemetryChanged.emit()
                self._emit_socket_state_snapshot()

    @pyqtSlot(result=bool)
    def isPlcCanConnected(self):
        return bool(self._plc_can_connected)

    def _plc_can_ready_for_analog(self) -> bool:
        # Show telemetry when either bus is open or PLC CAN was seen up recently.
        return bool(is_can_bus_ready() or self._plc_can_connected)

    @pyqtSlot(result=str)
    def getPlcAd0TemperatureDisplay(self):
        return ad0_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcAd1TemperatureDisplay(self):
        return ad1_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcAd2TemperatureDisplay(self):
        return ad2_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcAd2ScaledDisplay(self):
        raw = str(ad2_display_text(self._plc_can_ready_for_analog()) or "").strip()
        if not raw.endswith("V"):
            return raw
        num_part = raw[:-1].strip()
        try:
            val = float(num_part)
        except (TypeError, ValueError):
            return raw
        mult = self.getPressureMultiplier()
        return f"{val * mult:.2f} V"

    @pyqtSlot(result=str)
    def getPlcD200CountDisplay(self):
        return d200_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcD200RealDisplay(self):
        return d200_real_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcD200RpmDisplay(self):
        return d200_rpm_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcD200KmhDisplay(self):
        raw = str(d200_rpm_display_text(self._plc_can_ready_for_analog()) or "").strip()
        try:
            rpm = float(raw)
        except (TypeError, ValueError):
            return raw
        factor = self.getRpmToKmhFactor()
        return f"{rpm * factor:.2f}"

    @pyqtSlot(result=str)
    def getPlcDa0Display(self):
        return da0_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcDa1Display(self):
        return da1_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result=str)
    def getPlcD14Display(self):
        return d14_display_text(self._plc_can_ready_for_analog())

    @pyqtSlot(result="QVariantList")
    def getPlcDigitalOutputs(self):
        return outputs_for_qml()

    @pyqtSlot(str, result=str)
    def getPlcOutputTxStatus(self, y_id: str):
        return get_tx_status_text(y_id)

    @pyqtSlot(str, result=bool)
    def plcOutputRequiresConfirmOn(self, y_id: str):
        row = row_for_y(y_id)
        if not row:
            return True
        return bool(row.get("requires_confirm_on", True))

    def _on_plc_tx_result_threadsafe(self, y_id: str, turn_on: bool, message: str, success: bool):
        self._plcResultOnMain.emit(y_id, turn_on, message, success)

    @pyqtSlot(str, bool, str, bool)
    def _on_plc_command_result_main(self, y_id: str, turn_on: bool, message: str, success: bool):
        self.plcTxStatusChanged.emit(y_id)
        self.plcCommandResult.emit(y_id, turn_on, message, success)
        if success:
            self._emit_socket_state_snapshot()
        if not success:
            self.commandErrorOccurred.emit(message, "error")
            self.notification_history.add_notification(message, "error")
            self.notificationHistoryChanged.emit()
        else:
            self.canMessageLogChanged.emit()

    @pyqtSlot(str, bool, result=bool)
    def sendPlcDigitalOutput(self, y_id: str, turn_on: bool):
        """Queue PLC ON/OFF; does not assert physical output state."""
        from app.can_setup import ensure_can_link_up

        ensure_can_link_up()
        if turn_on and is_emergency_active():
            msg = "Emergency active — PLC outputs blocked (ON)."
            self.commandErrorOccurred.emit(msg, "warning")
            return False
        ok = send_plc_digital_output(y_id, turn_on)
        self.plcTxStatusChanged.emit((y_id or "").strip().upper())
        return ok
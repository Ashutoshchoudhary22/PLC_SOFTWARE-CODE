"""QML bridge: MDVR page start/stop and channel metadata."""
import os
import threading

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtProperty, pyqtSignal, pyqtSlot

from mdvr.network import check_mdvr_reachable, local_ipv4_hint
from mdvr.probe import (
    any_channel_probe_ok,
    channel_probe_ok,
    probe_enabled,
    reset_probe_session,
    run_all_probes_sync,
)
from mdvr.rtsp_urls import default_channel_count, mdvr_host, rtsp_url, stream_enabled, stream_index


class MdvrController(QObject):
    statusChanged = pyqtSignal(str, arguments=["message"])
    runningChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    probeChanged = pyqtSignal()
    rtspChanged = pyqtSignal()
    _workerDone = pyqtSignal()
    _workerFailed = pyqtSignal(str)
    _healthResult = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False
        self._busy = False
        self._rtsp_connected = False
        self._rtsp_status = "RTSP not connected"
        self._health_in_flight = False
        self._workerDone.connect(self._on_worker_done, Qt.QueuedConnection)
        self._workerFailed.connect(self._on_worker_failed, Qt.QueuedConnection)
        self._healthResult.connect(self._on_health_result, Qt.QueuedConnection)
        self._busy_watch = QTimer(self)
        self._busy_watch.setSingleShot(True)
        self._busy_watch.setInterval(90_000)
        self._busy_watch.timeout.connect(self._on_start_timeout)
        self._health_timer = QTimer(self)
        try:
            health_ms = max(3000, int(os.environ.get("MDVR_RTSP_HEALTH_MS", "10000")))
        except ValueError:
            health_ms = 10000
        self._health_timer.setInterval(health_ms)
        self._health_timer.timeout.connect(self._poll_rtsp_health)

    @pyqtProperty(bool, notify=runningChanged)
    def isActive(self):
        return self._running

    @pyqtProperty(bool, notify=busyChanged)
    def isBusy(self):
        return self._busy

    @pyqtProperty(bool, notify=rtspChanged)
    def rtspConnected(self):
        return self._rtsp_connected

    @pyqtProperty(str, notify=rtspChanged)
    def rtspStatus(self):
        return self._rtsp_status

    @pyqtProperty(str, constant=True)
    def mdvrHost(self):
        return mdvr_host()

    @pyqtProperty(str, constant=True)
    def streamProfile(self):
        return "substream (_1)" if stream_index() == "1" else "main (_0)"

    @pyqtProperty(int, constant=True)
    def mdvrPortCount(self):
        return default_channel_count()

    @pyqtSlot(result=int)
    def channelCount(self):
        return default_channel_count()

    @pyqtSlot(int, result=str)
    def streamUrl(self, channel_id: int) -> str:
        return rtsp_url(int(channel_id))

    @pyqtSlot(int, result=bool)
    def streamEnabled(self, channel_id: int) -> bool:
        return stream_enabled(int(channel_id))

    @pyqtSlot(int, result=bool)
    def channelProbeOk(self, channel_id: int) -> bool:
        return channel_probe_ok(int(channel_id))

    def _set_busy(self, on: bool):
        if self._busy != on:
            self._busy = on
            self.busyChanged.emit()

    def _set_running(self, on: bool):
        if self._running != on:
            self._running = on
            self.runningChanged.emit()

    def _set_rtsp_state(self, connected: bool, status: str = ""):
        connected = bool(connected)
        changed = False
        if self._rtsp_connected != connected:
            self._rtsp_connected = connected
            changed = True
        if status and self._rtsp_status != status:
            self._rtsp_status = status
            changed = True
        if changed:
            self.rtspChanged.emit()

    def _poll_rtsp_health(self):
        if not self._running or self._busy or self._health_in_flight:
            return
        self._health_in_flight = True

        def work():
            try:
                ok, err = check_mdvr_reachable(timeout_sec=2.0)
                self._healthResult.emit(bool(ok), str(err or ""))
            except Exception as exc:
                self._healthResult.emit(False, str(exc))

        threading.Thread(target=work, daemon=True, name="mdvr-health").start()

    def _on_health_result(self, ok: bool, err: str):
        self._health_in_flight = False
        if not self._running:
            return
        if ok:
            if not self._rtsp_connected:
                self._set_rtsp_state(True, f"RTSP connected ({mdvr_host()})")
                self._emit(f"RTSP reconnected ({mdvr_host()})")
        else:
            if self._rtsp_connected:
                self._set_rtsp_state(
                    False, err or f"RTSP disconnected ({mdvr_host()})"
                )
                self._emit(err or f"RTSP disconnected ({mdvr_host()})")

    def _emit(self, msg: str):
        print(f"[MDVR] {msg}")
        self.statusChanged.emit(msg)

    def _on_worker_done(self):
        self._busy_watch.stop()
        self._set_busy(False)
        self.probeChanged.emit()
        if any_channel_probe_ok() or not probe_enabled():
            self._set_running(True)
            self._set_rtsp_state(True, f"RTSP connected ({mdvr_host()})")
            if not self._health_timer.isActive():
                self._health_timer.start()
            if any_channel_probe_ok():
                self._emit("MDVR live — sub-stream preview")
            else:
                self._emit(f"RTSP connected ({mdvr_host()}) — starting channels")
            try:
                from logic.mdvr_auto_save import start_mdvr_archive_save

                ok, msg = start_mdvr_archive_save()
                if ok:
                    self._emit(f"MDVR archive: {msg}")
                else:
                    self._emit(f"MDVR archive skipped: {msg}")
            except Exception as exc:
                print(f"[MDVR-SAVE] start error: {exc}")
        else:
            self._set_running(False)
            self._health_timer.stop()
            self._set_rtsp_state(
                False,
                "RTSP reachable but no camera stream responded — check MDVR power / channels",
            )
            self._emit(
                "MDVR started but no channel responded — check Ethernet / MDVR power"
            )
            try:
                from logic.mdvr_auto_save import start_mdvr_archive_save

                if os.environ.get("MDVR_SAVE_WITHOUT_PROBE", "").strip().lower() in (
                    "1",
                    "true",
                    "yes",
                    "on",
                ):
                    ok, msg = start_mdvr_archive_save()
                    if ok:
                        self._emit(f"MDVR archive (no probe): {msg}")
                    else:
                        self._emit(f"MDVR archive failed: {msg}")
            except Exception as exc:
                print(f"[MDVR-SAVE] start error: {exc}")

    def _on_worker_failed(self, message: str):
        self._busy_watch.stop()
        self._health_timer.stop()
        self._set_busy(False)
        self._set_running(False)
        self._set_rtsp_state(False, message)
        reset_probe_session()
        ips = local_ipv4_hint()
        if ips:
            message = f"{message}\nBoard IP: {ips}"
        self._emit(message)

    def _on_start_timeout(self):
        if self._busy:
            print("[MDVR] start timed out")
            self._on_worker_failed(
                "MDVR start timed out — check Ethernet cable and ping 192.168.31.156"
            )

    @pyqtSlot()
    def startAll(self):
        if self._running or self._busy:
            return
        self._set_busy(True)
        self._set_rtsp_state(False, "Checking RTSP connection…")
        self._busy_watch.start()
        reset_probe_session()
        self._emit("Checking MDVR network…")

        def work():
            try:
                print("[MDVR] start worker")
                ok, err = check_mdvr_reachable()
                if not ok:
                    self._workerFailed.emit(err)
                    return
                self._emit("Probing MDVR channels…")
                run_all_probes_sync()
                self._workerDone.emit()
            except Exception as exc:
                print(f"[MDVR] start worker error: {exc}")
                self._workerFailed.emit(str(exc))

        threading.Thread(target=work, daemon=True, name="mdvr-probe").start()

    @pyqtSlot()
    def stopAll(self):
        try:
            from logic.mdvr_auto_save import stop_mdvr_archive_save

            stop_mdvr_archive_save()
        except Exception as exc:
            print(f"[MDVR-SAVE] stop error: {exc}")
        self._health_timer.stop()
        self._set_busy(False)
        self._set_running(False)
        self._set_rtsp_state(False, "RTSP stopped")
        reset_probe_session()
        self._emit("MDVR stopped")

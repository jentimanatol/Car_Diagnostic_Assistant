"""Toyota Diagnostic Assistant • Astra cockpit for the 2016 Corolla."""

from __future__ import annotations

import argparse
import queue
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QStackedWidget

from cockpit import Cockpit, Display
from console import Console
from instruments import app_pixmap, load_fonts
from recorder import Recorder
from telemetry import Session, Worker


class Window(QMainWindow):
    def __init__(self, port=None, settings=None):
        super().__init__()
        self.setWindowTitle("ASTRA   /   Toyota Diagnostic Assistant   •   Corolla 2016")
        self.setWindowIcon(QIcon(app_pixmap()))
        self.settings = settings if settings is not None else QSettings("Corolla", "AstraDashboard")
        self.port = port if port is not None else self.settings.value("port", "COM3", str)
        for attr in ("metric_speed", "fahrenheit", "night", "focus", "awake"):
            setattr(self, attr, self.settings.value(attr, attr == "awake", bool))
        self.worker = None
        self.recorder = None
        self.rec_error = False
        self.session = Session()
        self.demo = False
        self.state = "OFFLINE"
        self.link = ""
        self.error = ""
        self.locked = False
        self.held_awake = False
        self.awake_failed = False
        self.last_tick = time.monotonic()
        self.last_console = 0
        self.connected_at = None
        self.stack = QStackedWidget()
        self.stack.setStyleSheet("QStackedWidget { background: #050d19; }")
        self.setCentralWidget(self.stack)
        self.cockpit = Cockpit()
        self.console = Console(self)
        self.stack.addWidget(self.cockpit)
        self.stack.addWidget(self.console)
        self.cockpit.action.connect(self.action)
        self.cockpit.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.cockpit.setFocus()
        self.shortcuts = []
        for key, action in (
            ("F11", "full"),
            ("Esc", "escape"),
            ("N", "night"),
            ("C", "panel"),
            ("F", "focus"),
            ("Ctrl+D", "disconnect"),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda a=action: self.action(a))
            shortcut.setAutoRepeat(False)
            self.shortcuts.append(shortcut)
        self.update_shortcuts()
        screen = QApplication.primaryScreen().availableGeometry()
        w = max(820, min(1440, screen.width() - 64, (screen.height() - 100) * 16 // 9))
        self.resize(w, max(485, w * 9 // 16))
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(40)
        self.tick()

    def update_shortcuts(self):
        # Do not steal letters when the user types a serial port or filter.
        for i in (2, 3, 4):
            self.shortcuts[i].setEnabled(self.stack.currentWidget() == self.cockpit)

    def set_option(self, attr, value):
        setattr(self, attr, value)
        self.settings.setValue(attr, value)
        if attr in self.console.checks and self.console.checks[attr].isChecked() != value:
            self.console.checks[attr].setChecked(value)

    def remember_port(self):
        self.port = self.console.port.currentText().strip()
        self.settings.setValue("port", self.port)

    def show_cockpit(self):
        if self.worker is None:
            self.remember_port()
        self.stack.setCurrentWidget(self.cockpit)
        self.cockpit.setFocus()
        self.update_shortcuts()
        self.tick()

    def show_console(self):
        if self.locked:
            return
        self.stack.setCurrentWidget(self.console)
        self.update_shortcuts()
        self.last_console = 0
        self.tick()

    def action(self, key):
        if key == "escape":
            if self.stack.currentWidget() == self.console:
                self.show_cockpit()
            elif self.isFullScreen():
                self.toggle_fullscreen()
        elif key == "full":
            if self.stack.currentWidget() != self.cockpit:
                self.show_cockpit()
            self.toggle_fullscreen()
        elif key in ("disconnect", "cancel"):
            self.disconnect_car()
        elif self.locked:
            return
        elif key in ("panel", "setup"):
            if key == "setup":
                self.console.tabs.setCurrentIndex(0)
            self.show_console()
        elif key in ("night", "focus"):
            self.set_option(key, not getattr(self, key))
        elif key in ("demo", "vehicle"):
            self.start(key == "demo")

    def toggle_fullscreen(self):
        if self.isFullScreen():
            if getattr(self, "was_maximized", False):
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self.was_maximized = self.isMaximized()
            self.showFullScreen()

    def start(self, demo=False):
        if self.worker is not None:
            return
        self.remember_port()
        self.demo = demo
        self.session = Session()
        self.error = self.link = ""
        self.connected_at = None
        self.state = "LINKING"
        self.rec_error = False
        self.console.reset()
        self.console.update_controls(True, False)
        self.console.status.setText("Starting simulation…" if demo else "Connecting to the vehicle…")
        self.worker = Worker(self.port, demo)
        self.worker.start()
        self.tick()

    def disconnect_car(self):
        if self.worker is None:
            return
        self.state = "STOPPING"
        self.worker.stop.set()
        self.session.invalidate()
        self.locked = False
        self.console.status.setText("Disconnecting…")
        self.console.update_controls(True, False, True)
        self.stop_recording()

    def read_codes(self):
        if self.worker and self.state == "ON" and not self.locked:
            self.console.codes.setPlainText("Reading…")
            self.console.code_btn.setEnabled(False)
            self.worker.codes.set()

    def toggle_record(self):
        if self.recorder is not None:
            self.stop_recording()
            return
        worker = self.worker
        directory = QFileDialog.getExistingDirectory(
            self, "Choose recording folder", str(Path.home()), QFileDialog.Option.DontUseNativeDialog
        )
        if directory and self.state == "ON" and self.worker is worker and not self.locked:
            self.begin_recording(directory)

    def begin_recording(self, folder):
        if self.recorder or self.state != "ON":
            return
        self.rec_error = False
        self.recorder = Recorder(folder, self.demo)
        self.console.rec_info.setText(f"Opening {self.recorder.path}")
        self.console.rec_btn.setText("Stop recording")
        self.recorder.start()

    def stop_recording(self):
        if self.recorder is not None:
            self.recorder.finish()
            self.console.rec_btn.setEnabled(False)
            self.console.rec_info.setText("Finishing recording…")

    def recording_status(self):
        r = self.recorder
        if r is None:
            return
        if not r.is_alive():
            self.rec_error = bool(r.error)
            message = r.error or f"Saved {r.rows:,} readings to {r.path} and {r.database.name}"
            self.console.note(message)
            self.console.rec_info.setText(message)
            self.console.rec_btn.setText("Start CSV + SQLite recording")
            self.console.rec_btn.setEnabled(self.state == "ON")
            self.recorder = None
        elif r.ready.is_set() and not r.stopping.is_set() and self.console.isVisible():
            self.console.rec_info.setText(f"{r.source.upper()}   •   {r.rows:,} readings\n{r.path}")

    def process_events(self):
        for _ in range(384):
            if not self.worker:
                break
            try:
                kind, *args = self.worker.events.get_nowait()
            except queue.Empty:
                break
            if self.state == "STOPPING" and kind != "done":
                continue
            if kind == "sample":
                r = args[0]
                if self.session.add(r) and self.recorder is not None:
                    self.recorder.submit(r)
            elif kind == "connected":
                self.link, names = args
                self.connected_at = time.monotonic()
                self.state = "ON"
                self.error = ""
                self.console.note(self.link)
                self.console.register(names)
                self.console.update_controls(True, True)
            elif kind == "codes":
                self.console.codes.setPlainText(args[0])
                self.console.code_btn.setEnabled(True)
            elif kind == "missing":
                self.session.invalidate(args[0])
            elif kind == "lost":
                self.session.invalidate()
                self.state = "RETRYING"
                self.error = "Signal lost. Retrying the same adapter."
                self.console.status.setText(args[0])
                self.console.note(args[0])
                self.console.update_controls(True, False)
            elif kind == "error":
                self.error = args[0]
                self.console.note(self.error)
            elif kind == "log":
                self.console.note(args[0])
            elif kind == "done":
                self.worker = None
                self.state = "OFFLINE"
                self.session.invalidate()
                self.locked = False
                self.stop_recording()
                self.console.update_controls(False, False)
                if self.error and self.error.startswith("Signal lost."):
                    self.error = ""
                self.console.status.setText(
                    self.error or "Disconnected   /   Graphs and sensor table show history only"
                )
                self.console.note("Disconnected")

    def keep_awake(self, want):
        if sys.platform != "win32" or want == self.held_awake or self.awake_failed:
            return
        try:
            import ctypes

            # ES_CONTINUOUS with optional SYSTEM_REQUIRED and DISPLAY_REQUIRED.
            if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000003 if want else 0x80000000):
                raise OSError("Power request failed")
            self.held_awake = want
        except (AttributeError, OSError) as error:
            self.console.note(f"Could not change the Windows idle timer. {error}")
            self.awake_failed = True

    def tick(self):
        self.process_events()
        self.recording_status()
        now = time.monotonic()
        dt = max(0.0, now - self.last_tick)
        self.last_tick = now
        source = self.state
        running = source == "ON"
        values = self.session.dashboard(now) if running else {}
        if running:
            if self.demo:
                source = "DEMO"
            elif self.session.last_rx is None:
                source = "WAIT" if now - self.connected_at < 2 else "LOST"
            elif now - self.session.last_rx >= 1.5:
                source = "LOST"
            elif values.get("SPEED") is None:
                source = "NO SPEED"
            else:
                source = "LIVE"
            if source == "LOST":
                values = {}
            self.console.status.setText(f"{source}   /   {self.link}")
        # A missed packet is not proof that the car stopped.
        if self.demo or self.state in ("OFFLINE", "STOPPING"):
            self.locked = False
        elif values.get("SPEED") is not None:
            self.locked = values["SPEED"] > 0
        if self.locked and self.stack.currentWidget() != self.cockpit:
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, QFileDialog):
                dialog.reject()
            self.stack.setCurrentWidget(self.cockpit)
            self.update_shortcuts()
            self.cockpit.setFocus()
        in_cockpit = self.stack.currentWidget() == self.cockpit
        self.keep_awake(
            self.awake
            and in_cockpit
            and self.isVisible()
            and not self.isMinimized()
            and source in ("LIVE", "NO SPEED")
        )
        if not in_cockpit:
            if now - self.last_console > 0.16:
                self.console.refresh_data(self.session, now, values, running)
                self.last_console = now
            return
        if self.isMinimized():
            return
        elapsed = int(now - self.session.start) if running and self.session.start is not None else None
        trip = self.session.trip_km if self.session.has_distance and running else None
        recording = bool(
            self.recorder and self.recorder.ready.is_set() and not self.recorder.stopping.is_set()
        )
        clock = datetime.now().strftime("%I:%M %p").lstrip("0")
        frame = Display(
            values=values,
            source=source,
            metric=self.metric_speed,
            fahrenheit=self.fahrenheit,
            night=self.night,
            focus=self.focus,
            recording=recording,
            record_error=self.rec_error,
            elapsed=elapsed,
            trip=trip,
            clock=clock,
            full=self.isFullScreen(),
            port=self.port,
            message=self.error[:97],
            locked=self.locked,
        )
        self.cockpit.present(frame, dt)

    def closeEvent(self, event):
        self.timer.stop()
        self.keep_awake(False)
        if self.worker:
            self.worker.stop.set()
        if self.recorder:
            self.recorder.finish()
            self.recorder.join()
            if self.recorder.error:
                print(self.recorder.error, file=sys.stderr)
        if self.worker:
            self.worker.join(timeout=2)
        if self.worker is None:
            self.remember_port()
        self.settings.sync()
        event.accept()


def create_app():
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    load_fonts()
    return app


def main():
    args = argparse.ArgumentParser(description="Toyota Diagnostic Assistant • Astra")
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Start a simulated drive, no adapter needed")
    mode.add_argument("--connect", action="store_true", help="Open the vehicle connection immediately")
    args.add_argument("--port", help="Serial port, e.g. COM3. Empty string selects auto detection.")
    args.add_argument("--fullscreen", action="store_true", help="Start in full-screen cockpit mode")
    options = args.parse_args()
    app = create_app()
    window = Window(options.port)
    if options.fullscreen:
        window.showFullScreen()
    else:
        window.show()
    if options.demo or options.connect:
        QTimer.singleShot(0, lambda: window.start(options.demo))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

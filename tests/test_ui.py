"""Exercise the real Qt window with simulated inputs, including link failure."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import queue
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest

from main import Window, create_app
from telemetry import FAST, Reading, stamp


class UserInterface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.config = QSettings(str(Path(self.folder.name) / "test.ini"), QSettings.Format.IniFormat)
        self.window = Window(settings=self.config)
        self.window.resize(1024, 600)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        self.folder.cleanup()

    def until(self, test, seconds=3):
        start = time.monotonic()
        while not test() and time.monotonic() - start < seconds:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(test())

    def test_demo_controls_record_disconnect(self):
        w = self.window
        self.assertTrue(w.cockpit.car.isValid())
        self.assertFalse(w.cockpit.sky.isNull())
        w.cockpit.buttons["demo"].click()
        self.until(lambda: len(w.session.latest) == 11)
        self.assertEqual(w.cockpit.frame.source, "DEMO")
        self.assertFalse(w.locked)
        QTest.keyClick(w, Qt.Key.Key_N)
        self.assertTrue(w.night)
        QTest.keyClick(w, Qt.Key.Key_F)
        self.until(lambda: w.cockpit.frame.focus)
        w.cockpit.buttons["panel"].click()
        self.assertTrue(w.console.isVisible())
        w.console.groups[0].button(1).click()
        w.console.groups[1].button(1).click()
        w.console.tabs.setCurrentIndex(2)
        self.until(lambda: w.console.curve.xData is not None)
        w.console.tabs.setCurrentIndex(3)
        self.assertEqual(w.console.table.rowCount(), 11)
        w.console.search.setText("rpm")
        self.assertFalse(w.console.table.isRowHidden(w.console.rows["RPM"]))
        self.assertTrue(w.console.table.isRowHidden(w.console.rows["SPEED"]))
        w.console.tabs.setCurrentIndex(4)
        w.console.code_btn.click()
        self.until(lambda: "Demo mode" in w.console.codes.toPlainText())
        w.console.tabs.setCurrentIndex(5)
        w.begin_recording(self.folder.name)
        self.until(lambda: w.recorder is not None and w.recorder.rows > 0)
        w.show_cockpit()
        self.assertTrue(w.cockpit.frame.fahrenheit)
        self.assertTrue(w.cockpit.frame.metric)
        self.assertTrue(w.cockpit.frame.recording)
        w.disconnect_car()
        self.until(lambda: w.worker is None and w.recorder is None)
        self.assertEqual(w.cockpit.frame.source, "OFFLINE")
        self.assertEqual(w.cockpit.frame.values, {})
        self.assertIsNone(w.cockpit.rpm)
        self.assertTrue(w.session.history["SPEED"])
        self.assertEqual(len(list(Path(self.folder.name).glob("*.csv"))), 1)

    def test_speed_lock_loss_and_recovery(self):
        w = self.window
        w.timer.stop()
        w.show_console()
        events = queue.Queue()
        w.worker = SimpleNamespace(events=events)
        try:
            events.put(("connected", "COM3 / simulated serial", FAST))
            events.put(("sample", Reading("SPEED", 50, "km/h", stamp(), time.monotonic())))
            w.tick()
            self.assertTrue(w.locked)
            self.assertTrue(w.cockpit.isVisible())
            self.assertFalse(w.cockpit.buttons["panel"].isVisible())
            self.assertEqual(w.cockpit.frame.source, "LIVE")
            w.session.last_rx -= 2
            w.tick()
            self.assertEqual(w.cockpit.frame.source, "LOST")
            self.assertFalse(w.cockpit.frame.values)
            events.put(("missing", "SPEED"))
            events.put(("sample", Reading("RPM", 950, "rpm", stamp(), time.monotonic())))
            w.tick()
            self.assertEqual(w.cockpit.frame.source, "NO SPEED")
            self.assertTrue(w.locked)
            self.assertIsNone(w.cockpit.frame.values["SPEED"])
            events.put(("lost", "Serial adapter disconnected"))
            w.tick()
            self.assertEqual(w.cockpit.frame.source, "RETRYING")
            self.assertFalse(w.cockpit.frame.values)
            events.put(("connected", "COM3 / simulated serial", FAST))
            events.put(("sample", Reading("SPEED", 0, "km/h", stamp(), time.monotonic())))
            w.tick()
            self.assertFalse(w.locked)
            self.assertEqual(w.cockpit.frame.values["SPEED"], 0)
        finally:
            w.worker = None

    def test_resize_and_fullscreen(self):
        w = self.window
        for width, height in ((800, 480), (1366, 768), (1920, 1080), (1024, 768)):
            w.resize(width, height)
            self.app.processEvents()
            self.assertFalse(w.cockpit.grab().isNull())
        QTest.keyClick(w, Qt.Key.Key_F11)
        self.until(w.isFullScreen)
        QTest.keyClick(w, Qt.Key.Key_Escape)
        self.until(lambda: not w.isFullScreen())

"""Run with python -m unittest discover -s tests -v. No real ports are opened."""

import csv
import math
import sqlite3
import tempfile
import threading
import time
import unittest
from itertools import islice
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from recorder import Recorder
from telemetry import (
    FAST,
    Reading,
    Session,
    Worker,
    demo_values,
    pretty_time,
    read_codes,
    schedule,
    speed_units,
    temperature_units,
)


def speed(kph, t):
    return Reading("SPEED", kph, "km/h", "2026-12-25T00:00:00.000+00:00", t)


class DataTests(unittest.TestCase):
    def test_units_and_long_duration(self):
        self.assertAlmostEqual(speed_units(96.56064, False), 60)
        self.assertEqual(speed_units(96, True), 96)
        self.assertAlmostEqual(temperature_units(88, True), 190.4)
        self.assertEqual(temperature_units(88, False), 88)
        self.assertEqual(pretty_time(90061), "25:01:01")

    def test_zero_vs_stale(self):
        s = Session()
        s.add(speed(0, 10))
        self.assertEqual(s.value("SPEED", 11.49), 0)
        self.assertIsNone(s.value("SPEED", 11.5))
        for value in (math.nan, math.inf, -1, "not numeric"):
            s.add(speed(5, 12))
            self.assertFalse(s.add(speed(value, 12.1)))
            self.assertIsNone(s.value("SPEED", 12.2))

    def test_distance_skips_gaps(self):
        s = Session()
        s.add(speed(36, 0))
        s.add(speed(72, 1))
        self.assertAlmostEqual(s.trip_km, 0.015)
        s.add(speed(36, 4))
        self.assertAlmostEqual(s.trip_km, 0.015)
        s.invalidate("SPEED")
        s.add(speed(36, 4.5))
        self.assertAlmostEqual(s.trip_km, 0.015)
        s.add(speed(36, 5.5))
        self.assertAlmostEqual(s.trip_km, 0.025)
        self.assertTrue(any(math.isnan(v) for _, v in s.history["SPEED"]))
        s.invalidate()
        self.assertEqual(s.latest, {})
        self.assertIsNone(s.last_rx)
        self.assertEqual(s.last_readings["SPEED"].value, 36)

    def test_history_bound(self):
        s = Session()
        for j in range(10000):
            s.add(speed(j % 90, j / 10))
        self.assertEqual(len(s.history["SPEED"]), 1200)
        self.assertEqual(s.history["SPEED"][-1][0], 999.9)

    def test_schedule_prioritizes_speed_and_rpm_and_rotates_other_pids(self):
        names = (*FAST, "OIL_TEMP", "STATUS")
        data = list(islice(schedule(names), 84))
        self.assertEqual(data[0::3], ["SPEED"] * 28)
        self.assertEqual(data[1::3], ["RPM"] * 28)
        self.assertEqual(set(data), set(names))
        self.assertEqual(list(islice(schedule(["MAF"]), 3)), ["MAF"] * 3)
        self.assertEqual(list(islice(schedule(["RPM", "STATUS"]), 2)), ["RPM", "STATUS"])
        with self.assertRaises(RuntimeError):
            next(schedule([]))

    def test_demo_covers_a_stop_and_motion(self):
        self.assertEqual(set(demo_values(0)), set(FAST))
        self.assertEqual(demo_values(38)["SPEED"], 0)
        self.assertGreater(demo_values(10)["SPEED"], 100)
        for i in range(880):
            d = demo_values(i / 10)
            self.assertGreater(d["RPM"], 0)
            self.assertGreaterEqual(d["SPEED"], 0)
            for key in ("ENGINE_LOAD", "THROTTLE_POS"):
                self.assertTrue(0 <= d[key] <= 100)

    def test_codes_are_read_only(self):
        conn = Mock()
        conn.query.return_value = SimpleNamespace(is_null=lambda: False, value=[])
        result = read_codes(conn, {3: ["03"], 7: ["07"]}, threading.Event())
        self.assertIn("Permanent", result)
        self.assertIn("Unavailable", result)
        self.assertEqual([c.args[0] for c in conn.query.call_args_list], ["03", "07"])


class StorageTests(unittest.TestCase):
    def test_csv_matches_sqlite_across_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            for demo in (False, True):
                r = Recorder(folder, demo)
                r.start()
                for i in range(510):
                    r.submit(speed(i % 100, i * 0.1))
                r.finish()
                r.join(5)
                self.assertFalse(r.is_alive())
                self.assertFalse(r.error)
                self.assertEqual(r.rows, 510)
                with r.path.open(newline="", encoding="utf-8") as handle:
                    rows = list(csv.reader(handle))
                self.assertEqual(rows[0], ["timestamp_utc", "source", "parameter", "value", "unit"])
                db = sqlite3.connect(r.database)
                records = db.execute(
                    "SELECT timestamp_utc,source,parameter,value,unit FROM readings "
                    "WHERE session=? ORDER BY rowid",
                    (r.session,),
                ).fetchall()
                db.close()
                self.assertEqual(rows[1:], [list(x) for x in records])
                self.assertEqual(rows[1][1], "demo" if demo else "vehicle")
            self.assertEqual(len(list(Path(folder).glob("*.csv"))), 2)

    def test_storage_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            r = Recorder(Path(folder) / "missing", False)
            r.start()
            r.join(3)
            self.assertFalse(r.ready.is_set())
            self.assertTrue(r.error)


class DriverTests(unittest.TestCase):
    def test_demo_does_not_open_any_serial_port(self):
        driver = Mock()
        w = Worker("COM3", True, driver)
        try:
            w.start()
            self.assertEqual(w.events.get(timeout=2)[0], "connected")
            self.assertEqual(w.events.get(timeout=2)[0], "sample")
        finally:
            w.stop.set()
            w.join(2)
        driver.OBD.assert_not_called()

    def test_initial_failure_returns_to_offline(self):
        driver = Mock()
        driver.OBD.return_value.is_connected.return_value = False
        w = Worker("COM3", False, driver)
        w.start()
        w.join(2)
        self.assertFalse(w.is_alive())
        self.assertEqual(w.events.get_nowait()[0], "error")
        self.assertEqual(w.events.get_nowait()[0], "done")
        self.assertEqual(driver.OBD.call_count, 1)
        driver.OBD.return_value.close.assert_called_once()

    def test_recovery_uses_resolved_port_after_initial_auto(self):
        first = Mock()
        second = Mock()
        for connection in (first, second):
            connection.port_name.return_value = "COM17"
            connection.protocol_name.return_value = "Test CAN"
            connection.supported_commands = [
                SimpleNamespace(name="SPEED", command=b"010D"),
                SimpleNamespace(name="CLEAR_DTC", command=b"04"),
            ]
            connection.query.return_value = SimpleNamespace(is_null=lambda: False, value=50)
        first.is_connected.side_effect = [True, False]
        second.is_connected.return_value = True
        driver = Mock()
        driver.OBD.side_effect = [first, second]
        w = Worker("", False, driver)
        w.retry_seconds = 0.01
        seen = []
        w.start()
        try:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and seen.count("sample") < 2:
                event = w.events.get(timeout=1)
                seen.append(event[0])
                if event[0] == "connected":
                    self.assertEqual(event[2], ["SPEED"])
        finally:
            w.stop.set()
            w.join(2)
        self.assertEqual(seen[:5], ["connected", "sample", "lost", "connected", "sample"])
        self.assertEqual([c.kwargs["portstr"] for c in driver.OBD.call_args_list], [None, "COM17"])
        self.assertTrue(first.close.called and second.close.called)
        self.assertFalse(w.is_alive())

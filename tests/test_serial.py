"""Linux/macOS integration test. Exercises python-OBD over an isolated virtual serial link."""

import os
import select
import threading
import time
import unittest

from telemetry import FAST, Worker


@unittest.skipUnless(hasattr(os, "openpty"), "A pseudo-terminal is required")
class VirtualSerialTest(unittest.TestCase):
    def test_vehicle_path_through_python_obd(self):
        master, slave = os.openpty()
        port = os.ttyname(slave)
        shutdown = threading.Event()
        no_speed = threading.Event()
        commands = []
        # Standard CAN frames with representative idle values from the supplied dashboard.
        responses = {
            0x04: "61",
            0x05: "80",
            0x06: "88",
            0x07: "78",
            0x0C: "0B A8",
            0x0D: "00",
            0x0E: "88",
            0x0F: "64",
            0x10: "01 0C",
            0x11: "2D",
            0x42: "35 2A",
        }
        for base in (0x40, 0x20, 0x00):
            flags = sum(1 << (base + 32 - i) for i in responses if base < i <= base + 32)
            responses[base] = flags.to_bytes(4, "big").hex(" ").upper()

        def answer(s):
            if s.startswith("AT"):
                return {"ATZ": "ELM327 v1.5", "ATRV": "13.61V", "ATDPN": "A6"}.get(s, "OK")
            if s == "010D" and no_speed.is_set():
                return "NO DATA"
            if s.startswith("01") and len(s) == 4:
                data = responses.get(bytes.fromhex(s)[1])
                if data:
                    return f"7E8 {len(data.split()) + 2:02X} 41 {s[2:]} {data}"
            return "NO DATA"

        def serve():
            pending = b""
            while not shutdown.is_set():
                if not select.select([master], [], [], 0.1)[0]:
                    continue
                pending += os.read(master, 256)
                while b"\r" in pending:
                    line, pending = pending.split(b"\r", 1)
                    request = line.decode(errors="ignore").replace(" ", "").upper()
                    commands.append(request)
                    os.write(master, (answer(request) + "\r\r>").encode())

        simulator = threading.Thread(target=serve, daemon=True)
        simulator.start()
        worker = Worker(port)
        worker.start()
        samples = {}
        try:
            timeout = time.monotonic() + 14
            while time.monotonic() < timeout and len(samples) < len(FAST):
                event, *items = worker.events.get(timeout=8)
                if event == "sample":
                    samples[items[0].name] = items[0].value
                if event in ("lost", "error", "done"):
                    self.fail(str(items) + str(commands))
            self.assertEqual(set(samples), set(FAST))
            self.assertEqual(samples["SPEED"], 0)
            self.assertEqual(samples["RPM"], 746)
            self.assertAlmostEqual(samples["CONTROL_MODULE_VOLTAGE"], 13.61)
            self.assertAlmostEqual(samples["ENGINE_LOAD"], 38.04, places=2)
            self.assertAlmostEqual(samples["THROTTLE_POS"], 17.65, places=2)
            self.assertEqual(samples["COOLANT_TEMP"], 88)
            self.assertEqual(samples["INTAKE_TEMP"], 60)
            self.assertAlmostEqual(samples["MAF"], 2.68)
            self.assertEqual(samples["SHORT_FUEL_TRIM_1"], 6.25)
            self.assertEqual(samples["LONG_FUEL_TRIM_1"], -6.25)
            self.assertEqual(samples["TIMING_ADVANCE"], 4)
            self.assertGreater(commands.count("010D"), commands.count("0105"))
            self.assertTrue(
                all(s.startswith(("AT", "01", "0600", "0900")) or s == "\x7f\x7f" for s in commands),
                commands,
            )
            no_speed.set()
            timeout = time.monotonic() + 2
            while time.monotonic() < timeout:
                if worker.events.get(timeout=1) == ("missing", "SPEED"):
                    break
            else:
                self.fail("NO DATA was not reported")
        finally:
            worker.stop.set()
            worker.join(3)
            shutdown.set()
            simulator.join(1)
            os.close(master)
            os.close(slave)
        self.assertFalse(worker.is_alive())

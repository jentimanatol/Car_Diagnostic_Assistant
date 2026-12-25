"""Read-only OBD telemetry and a separate, deterministic demonstration source."""

from __future__ import annotations

import logging
import math
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import cycle, pairwise

LOG = logging.getLogger(__name__)

# The vehicle, recorder and diagnostic tools use the original OBD units.
# Only the cockpit converts speed, distance and temperature for presentation.
UNITS = {
    "SPEED": "km/h",
    "RPM": "rpm",
    "COOLANT_TEMP": "°C",
    "CONTROL_MODULE_VOLTAGE": "V",
    "ENGINE_LOAD": "%",
    "THROTTLE_POS": "%",
    "MAF": "g/s",
    "INTAKE_TEMP": "°C",
    "SHORT_FUEL_TRIM_1": "%",
    "LONG_FUEL_TRIM_1": "%",
    "TIMING_ADVANCE": "°",
}
FAST = tuple(UNITS)
TITLES = dict(
    zip(
        FAST,
        (
            "Vehicle speed",
            "Engine speed",
            "Coolant",
            "Module voltage",
            "Engine load",
            "Throttle",
            "Mass air flow",
            "Intake air",
            "Short fuel trim 1",
            "Long fuel trim 1",
            "Timing advance",
        ),
    )
)
LIFETIME = {name: 12.0 for name in FAST}
LIFETIME.update(SPEED=1.5, RPM=1.5, ENGINE_LOAD=5, THROTTLE_POS=5)
KM_PER_MILE = 1.609344


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def decode(value):
    if hasattr(value, "magnitude"):
        return float(value.magnitude), str(value.units)
    if isinstance(value, bool):
        return str(value), ""
    if isinstance(value, (float, int)):
        return float(value), ""
    if hasattr(value, "MIL") and hasattr(value, "__dict__"):
        return str({k: str(v) for k, v in vars(value).items()}), ""
    return str(value), ""


def speed_units(kph, metric):
    return kph if metric else kph / KM_PER_MILE


def temperature_units(celsius, fahrenheit):
    return celsius * 1.8 + 32 if fahrenheit else celsius


def pretty_time(seconds):
    hours, seconds = divmod(max(0, int(seconds)), 3600)
    mins, secs = divmod(seconds, 60)
    return f"{hours:02}:{mins:02}:{secs:02}"


@dataclass(frozen=True)
class Reading:
    name: str
    value: float | str
    unit: str
    utc: str
    at: float  # monotonic measurement time, never UI dequeue time


class Session:
    """Bounded in-memory history. A link outage breaks the distance integrator."""

    def __init__(self):
        self.latest = {}
        self.last_readings = {}  # Also keep one historical value for non-numeric sensors.
        self.history = {}
        self.start = None
        self.trip_km = 0.0
        self.has_distance = False
        self.last_rx = None

    def invalidate(self, name=None):
        if name is None:
            self.latest.clear()
            self.last_rx = None
        else:
            self.latest.pop(name, None)

    def add(self, r: Reading):
        n = r.name
        numeric = isinstance(r.value, (int, float))
        if (
            (numeric and not math.isfinite(r.value))
            or (n in FAST and not numeric)
            or (n in ("SPEED", "RPM") and r.value < 0)
        ):
            self.invalidate(n)
            return False
        if self.start is None:
            self.start = r.at
        old = self.latest.get(n)
        if old and old.at > r.at:
            return False
        if n == "SPEED":
            if old and 0 < r.at - old.at < LIFETIME["SPEED"]:
                self.trip_km += (old.value + r.value) * 0.5 * (r.at - old.at) / 3600
            self.has_distance = True
        self.latest[n] = r
        self.last_readings[n] = r
        self.last_rx = r.at if self.last_rx is None else max(self.last_rx, r.at)
        if numeric:
            if n not in self.history:
                self.history[n] = deque(maxlen=1200)
            series = self.history[n]
            if series and (not old or r.at - old.at >= LIFETIME.get(n, 120)):
                series.append((r.at - self.start, float("nan")))
            series.append((r.at - self.start, r.value))
        return True

    def value(self, name, now):
        r = self.latest.get(name)
        if r and 0 <= now - r.at < LIFETIME.get(name, 120):
            return r.value
        return None

    def dashboard(self, now):
        return {n: self.value(n, now) for n in FAST}


def schedule(names):
    """Each turn gives speed and RPM first choice, then rotates a slower PID."""
    primary = [n for n in ("SPEED", "RPM") if n in names]
    extras = [n for n in names if n not in FAST]
    slots = [
        "ENGINE_LOAD",
        "THROTTLE_POS",
        "COOLANT_TEMP",
        "CONTROL_MODULE_VOLTAGE",
        "ENGINE_LOAD",
        "THROTTLE_POS",
        "MAF",
        "INTAKE_TEMP",
        "ENGINE_LOAD",
        "THROTTLE_POS",
        "SHORT_FUEL_TRIM_1",
        "LONG_FUEL_TRIM_1",
        "TIMING_ADVANCE",
    ]
    slots = [n for n in slots if n in names]
    if extras:
        slots.append(None)
    if not primary and not slots:
        raise RuntimeError("The ECU reported no readable Mode 01 sensors.")
    other = cycle(extras)
    rotation = cycle(slots)
    while True:
        yield from primary
        if slots:
            name = next(rotation)
            yield name if name is not None else next(other)


def demo_values(t):
    """Continuous drive cycle. Interpolate with a smooth start/stop at each knot."""
    route = (
        (0, 98),
        (10, 114),
        (18, 83),
        (27, 42),
        (36, 0),
        (42, 0),
        (52, 55),
        (65, 106),
        (76, 89),
        (88, 98),
    )
    phase = t % route[-1][0]
    for (a, u), (b, v) in pairwise(route):
        if a <= phase < b:
            f = (phase - a) / (b - a)
            speed = u + (v - u) * f * f * (3 - 2 * f)
            accel = (v - u) * 6 * f * (1 - f) / (b - a)
            break
    moving = min(1, speed / 14)
    wave = math.sin(t * 0.71)
    rpm = 748 + 16.8 * speed + max(0, accel) * 325 + min(0, accel) * 49
    rpm = max(735, rpm) + 23 * wave
    load = 26 + 16 * moving + 4.2 * accel + 3.5 * wave
    return {
        "SPEED": speed,
        "RPM": rpm,
        "COOLANT_TEMP": 88 + 1.8 * math.sin(t / 14),
        "CONTROL_MODULE_VOLTAGE": 13.71 + 0.09 * math.cos(t / 5),
        "ENGINE_LOAD": max(8, load),
        "THROTTLE_POS": max(14, 16.5 + 8 * moving + 2.5 * accel + wave * 2),
        "MAF": max(2.4, rpm * load / 6300),
        "INTAKE_TEMP": 39 - moving * 8 + math.cos(t / 11),
        "SHORT_FUEL_TRIM_1": 4.6 + 1.7 * wave,
        "LONG_FUEL_TRIM_1": -6.25,
        "TIMING_ADVANCE": 6 + moving * 22 - accel * 1.4 + wave * 1.2,
    }


def read_codes(conn, commands, stop):
    """Only request the existing read-only trouble-code modes."""
    lines = []
    for mode, title in ((3, "Stored"), (7, "Pending"), (10, "Permanent")):
        if stop.is_set():
            break
        try:
            cmd = commands[mode][0]
            if cmd is None:
                raise IndexError()
            result = conn.query(cmd, force=True)
            message = (
                "No response or unsupported"
                if result.is_null()
                else str(result.value)
                if result.value
                else "No codes returned"
            )
        except (IndexError, KeyError):
            message = "Unavailable in this version of python-OBD"
        except Exception as error:
            LOG.debug("Trouble code request failed", exc_info=True)
            message = f"Unavailable ({error})"
        lines.append(f"{title}   •   {message}")
    return "\n\n".join(lines)


class Worker(threading.Thread):
    """The only thread that owns or queries the serial connection."""

    def __init__(self, port, demo=False, driver=None):
        super().__init__(daemon=True, name="Astra-OBD")
        self.port, self.demo, self.driver = port, demo, driver
        self.stop = threading.Event()
        self.codes = threading.Event()
        self.events = queue.Queue(maxsize=1024)
        self.retry_seconds = 4

    def emit(self, kind, *items):
        while not self.stop.is_set() or kind == "done":
            try:
                self.events.put((kind, *items), timeout=0.1)
                break
            except queue.Full:
                if self.stop.is_set():
                    # The UI may already be exiting. Never block shutdown.
                    if kind == "done":
                        try:
                            self.events.get_nowait()
                        except queue.Empty:
                            pass
                        continue
                    break

    def run(self):
        try:
            if self.demo:
                self.simulate()
            else:
                if self.driver is None:
                    import obd

                    self.driver = obd
                self.vehicle()
        except Exception as exc:
            LOG.debug("Acquisition thread finished after a driver error", exc_info=True)
            self.emit("error", str(exc) or type(exc).__name__)
        finally:
            self.emit("done")

    def simulate(self):
        self.emit("connected", "Simulated drive", list(FAST))
        start = time.monotonic()
        step = 0
        while not self.stop.is_set():
            if self.codes.is_set():
                self.codes.clear()
                self.emit("codes", "Demo mode  •  No simulated fault codes. No vehicle was queried.")
            now = time.monotonic()
            utc = stamp()
            for n, value in demo_values(now - start).items():
                if step % 4 == 0 or n in ("RPM", "SPEED", "THROTTLE_POS", "ENGINE_LOAD"):
                    self.emit("sample", Reading(n, value, UNITS[n], utc, now))
            step += 1
            self.stop.wait(0.10)

    def vehicle(self):
        linked = False
        port = self.port or None
        while not self.stop.is_set():
            conn = None
            try:
                conn = self.driver.OBD(portstr=port, fast=False, timeout=0.5)
                if self.stop.is_set():
                    return
                if not conn.is_connected():
                    raise RuntimeError("No ECU connection. Check the ignition, adapter and serial port.")
                cmds = {
                    cmd.name: cmd
                    for cmd in conn.supported_commands
                    if cmd.command.startswith(b"01") and not cmd.name.startswith("PIDS_")
                }
                if not cmds:
                    raise RuntimeError("The ECU reported no readable Mode 01 sensors.")
                port = conn.port_name() or port
                linked = bool(port)
                self.emit("connected", f"{port}  /  {conn.protocol_name()}", sorted(cmds))
                self.poll(conn, cmds)
            except Exception as exc:
                if self.stop.is_set():
                    return
                if not linked:
                    raise
                self.codes.clear()
                self.emit("lost", f"{exc}  Retrying {port} in {self.retry_seconds} s.")
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception as error:
                        LOG.debug("Unable to close port", exc_info=True)
                        self.emit("log", f"Adapter close error: {error}")
            if self.stop.wait(self.retry_seconds):
                break

    def poll(self, conn, cmds):
        last_ok = time.monotonic()
        last_error = -math.inf
        for n in schedule(sorted(cmds)):
            if self.stop.is_set():
                break
            if self.codes.is_set():
                self.codes.clear()
                self.emit("codes", read_codes(conn, self.driver.commands, self.stop))
                if self.stop.is_set():
                    break
            started = time.monotonic()
            try:
                result = conn.query(cmds[n])
                if result.is_null():
                    self.emit("missing", n)
                else:
                    value, unit = decode(result.value)
                    if n in FAST and (not isinstance(value, float) or not math.isfinite(value)):
                        raise ValueError("Invalid numeric response")
                    last_ok = time.monotonic()
                    self.emit("sample", Reading(n, value, unit, stamp(), last_ok))
            except Exception as exc:
                LOG.debug("Failed to read %s", n, exc_info=True)
                self.emit("missing", n)
                if started - last_error > 2:
                    self.emit("log", f"{n}  /  {exc}")
                    last_error = started
            if not conn.is_connected() or time.monotonic() - last_ok > 6:
                raise ConnectionError("Vehicle stopped responding.")
            # Bound the request rate even on a very fast adapter. No blocking UI calls.
            self.stop.wait(max(0.003, 0.040 - (time.monotonic() - started)))

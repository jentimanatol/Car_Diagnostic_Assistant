"""Asynchronous, bounded CSV and SQLite recording with the original schema."""

from __future__ import annotations

import csv
import queue
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path


class Recorder(threading.Thread):
    def __init__(self, directory, demo):
        super().__init__(name="Astra-recorder", daemon=False)
        self.source = "demo" if demo else "vehicle"
        self.session = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.path = Path(directory) / f"corolla_{self.session}.csv"
        self.database = Path(directory) / "corolla.sqlite3"
        self.pending = queue.Queue(maxsize=4096)
        self.stopping = threading.Event()
        self.ready = threading.Event()
        self.rows = 0
        self.error = ""

    def submit(self, reading):
        if self.stopping.is_set():
            return
        try:
            self.pending.put_nowait(reading)
        except queue.Full:
            self.error = "Recording stopped. Storage could not keep up with incoming samples."
            self.stopping.set()

    def finish(self):
        self.stopping.set()

    def run(self):
        db = None
        try:
            db = sqlite3.connect(self.database, timeout=2)
            db.execute(
                "CREATE TABLE IF NOT EXISTS readings(session TEXT, timestamp_utc TEXT, "
                "source TEXT, parameter TEXT, value TEXT, unit TEXT)"
            )
            db.commit()
            with self.path.open("x", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["timestamp_utc", "source", "parameter", "value", "unit"])
                stream.flush()
                self.ready.set()
                last_flush = time.monotonic()
                dirty = False
                while not self.stopping.is_set() or not self.pending.empty():
                    try:
                        r = self.pending.get(timeout=0.15)
                    except queue.Empty:
                        r = None
                    if r is not None:
                        row = (r.utc, self.source, r.name, str(r.value), r.unit)
                        db.execute(
                            "INSERT INTO readings (session,timestamp_utc,source,parameter,value,unit) "
                            "VALUES (?,?,?,?,?,?)",
                            (self.session, *row),
                        )
                        writer.writerow(row)
                        self.rows += 1
                        dirty = True
                    if dirty and time.monotonic() - last_flush >= 0.5:
                        db.commit()
                        stream.flush()
                        last_flush, dirty = time.monotonic(), False
                db.commit()
        except (OSError, sqlite3.Error, csv.Error, ValueError, TypeError) as exc:
            self.error = f"Recording stopped. {exc}"
        finally:
            self.stopping.set()
            if db is not None:
                db.close()

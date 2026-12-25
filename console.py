"""Parked controls and diagnostic tools from Toyota Diagnostic Assistant."""

from __future__ import annotations

import sys
from datetime import datetime
from math import isfinite

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from instruments import AQUA, MUTED, app_pixmap
from telemetry import FAST, TITLES, UNITS, pretty_time

STYLE = """
QWidget { font-family: "Space Grotesk"; font-size: 14px; background: #050d19; color: #e6f6ff; }
QLabel { background: transparent; }
QLabel[role="muted"] { color: #9bb6d0; }
QLabel[role="label"] { color: #8bdffb; font-size: 13px; font-weight: bold; }
QLabel[role="title"] { font-size: 22px; font-weight: bold; }
QLabel[role="number"] { font-size: 23px; font-weight: bold; color: #e4faff; }
QLabel[role="brand"] { font-size: 18px; font-weight: bold; letter-spacing: 3px; }
QFrame#card { background: #0b1a2c; border: 1px solid #1a3650; border-radius: 8px; }
QPushButton, QLineEdit, QComboBox { padding: 8px 14px; border-radius: 6px; background: #10243b;
    border: 1px solid #254460; min-height: 19px; }
QPushButton { font-weight: bold; }
QComboBox QAbstractItemView { selection-background-color: #205273; padding: 4px; }
QComboBox QLineEdit { padding: 0; border: none; }
QPushButton:checked { background: #12384d; color: #66ecff; border: 1px solid #49c7db; }
QPushButton[role="primary"] { background: #5cebff; color: #051329; border: 1px solid #5cebff; }
QPushButton[role="primary"]:hover { background: #99f5ff; }
QPushButton:hover { background: #1b3c56; border-color: #48c2da; }
QPushButton:pressed { background: #195065; }
QPushButton:disabled, QComboBox:disabled { background: #0e1b2c; border-color: #142943; color: #54718b; }
QTabWidget::pane { border: 0; border-top: 1px solid #223c54; }
QTabBar::tab { color: #91aec9; background: #050d19; padding: 10px 13px;
    margin-right: 3px; border-bottom: 2px solid #050d19; font-weight: bold; }
QTabBar::tab:selected { color: #6ff6ff; border-bottom: 2px solid #52e9ff; }
QTabBar::tab:hover { color: #edfaff; }
QPlainTextEdit, QTableWidget { background: #081525; alternate-background-color: #0c1b2e;
    border: 1px solid #1b344a; border-radius: 7px; padding: 6px; selection-background-color: #215574; }
QHeaderView::section { background: #0b1e32; color: #80cfe7; border: 0; text-align: left;
    padding: 7px; font-weight: bold; }
QCheckBox { spacing: 9px; padding: 6px 0; }
QCheckBox::indicator { width: 18px; height: 18px; }
QCheckBox::indicator:unchecked { border: 1px solid #375873; border-radius: 4px; background: #10243b; }
QCheckBox::indicator:checked { border: 4px solid #204455; border-radius: 4px; background: #61efff; width: 12px; height: 12px; }
QToolTip { background: #12263b; color: #e6f6ff; }
"""


def label(title="", role="", wrap=False):
    view = QLabel(title)
    view.setTextFormat(Qt.TextFormat.PlainText)
    view.setProperty("role", role)
    view.setWordWrap(wrap)
    return view


def button(title, action, primary=False):
    view = QPushButton(title)
    view.clicked.connect(action)
    if primary:
        view.setProperty("role", "primary")
    return view


def pair(choices, index):
    group = QButtonGroup()
    row = QHBoxLayout()
    row.setSpacing(6)
    for j, name in enumerate(choices):
        item = QPushButton(name)
        item.setCheckable(True)
        group.addButton(item, j)
        item.setChecked(index == j)
        row.addWidget(item)
    return group, row


def readonly():
    field = QPlainTextEdit()
    field.setReadOnly(True)
    return field


class Console(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.host = owner
        self.setStyleSheet(STYLE)
        self.rows = {}
        self.cards = {}
        self.groups = []
        box = QVBoxLayout(self)
        box.setContentsMargins(19, 12, 19, 10)
        box.setSpacing(7)
        bar = QHBoxLayout()
        logo = label()
        logo.setPixmap(app_pixmap(38))
        bar.addWidget(logo)
        bar.addWidget(label("ASTRA", "brand"))
        bar.addSpacing(12)
        bar.addWidget(label("Serial port", "muted"))
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.setMinimumWidth(111)
        self.port.setMaximumWidth(175)
        self.port.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.port.lineEdit().setPlaceholderText("Auto")
        self.refresh(owner.port)
        self.port.setToolTip("Enter COM3 or your actual adapter port. Clear for auto detection.")
        bar.addWidget(self.port)
        self.refresh_btn = button("Rescan", lambda: self.refresh(self.port.currentText()))
        bar.addWidget(self.refresh_btn)
        self.connect_btn = button("Connect", lambda: owner.start(False))
        self.demo_btn = button("Demo", lambda: owner.start(True))
        self.stop_btn = button("Disconnect", owner.disconnect_car)
        for b in (self.connect_btn, self.demo_btn, self.stop_btn):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(button("Cockpit   ›", owner.show_cockpit, True))
        box.addLayout(bar)
        self.status = label("Disconnected", "label", True)
        box.addWidget(self.status)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        box.addWidget(self.tabs, 1)
        self.settings()
        self.overview()
        self.graphs()
        self.sensors()
        self.diagnostics()
        self.recording()
        self.health_tab()
        self.log = readonly()
        self.log.setMaximumBlockCount(200)
        self.log.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.log.setFixedHeight(53)
        self.log.setPlaceholderText("Connection and recording events appear here.")
        box.addWidget(self.log)
        self.update_controls(False, False)

    def note(self, message):
        self.log.appendPlainText(f"{datetime.now():%H:%M:%S}    {message}")

    def refresh(self, selected):
        self.port.clear()
        try:
            from serial.tools import list_ports

            self.port.addItems([p.device for p in list_ports.comports()])
        except (ImportError, OSError):
            pass
        self.port.setEditText(selected)

    def page(self, name):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(1, 13, 1, 2)
        box.setSpacing(9)
        self.tabs.addTab(page, name)
        return box

    def settings(self):
        box = self.page("Display")
        box.addWidget(label("Cockpit settings", "title"))
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (title, options, value, attr) in enumerate(
            (
                ("Speed and trip", ["MPH  /  mi", "km/h  /  km"], self.host.metric_speed, "metric_speed"),
                ("Temperature", ["Celsius  °C", "Fahrenheit  °F"], self.host.fahrenheit, "fahrenheit"),
            )
        ):
            grid.addWidget(label(title), i, 0)
            group, row = pair(options, int(value))
            group.idClicked.connect(lambda k, a=attr: self.host.set_option(a, bool(k)))
            self.groups.append(group)
            grid.addLayout(row, i, 1)
        grid.setColumnStretch(1, 5)
        grid.setColumnMinimumWidth(2, 25)
        grid.setColumnStretch(3, 6)
        self.checks = {}
        for i, (title, attr) in enumerate(
            (
                ("Night brightness   ·   N", "night"),
                ("Focus view   ·   F", "focus"),
                ("Keep display awake in live cockpit", "awake"),
            )
        ):
            item = QCheckBox(title)
            item.setChecked(getattr(self.host, attr))
            item.toggled.connect(lambda on, a=attr: self.host.set_option(a, on))
            grid.addWidget(item, i, 3)
            self.checks[attr] = item
        if sys.platform != "win32":
            self.checks["awake"].hide()
        box.addLayout(grid)
        box.addWidget(
            label(
                "Display units only change the cockpit. Diagnostics and recordings use the original OBD units.",
                "muted",
                True,
            )
        )
        box.addStretch()
        # Check how quickly this particular serial adapter is supplying samples.
        self.timing_panel = QFrame()
        self.timing_panel.setObjectName("card")
        timing = QHBoxLayout(self.timing_panel)
        self.timing = []
        for title in ("SPEED UPDATE", "RPM UPDATE", "LATEST SAMPLE", "SENSORS SEEN"):
            column = QVBoxLayout()
            column.addWidget(label(title, "label"))
            field = label("—", "number")
            column.addWidget(field)
            self.timing.append(field)
            timing.addLayout(column)
        box.addWidget(self.timing_panel)
        self.timing_panel.hide()
        box.addStretch()
        box.addWidget(
            label(
                "F11   Full screen      •      Esc   Exit full screen or return to cockpit      •      C   Controls",
                "label",
                True,
            )
        )
        box.addWidget(
            label(
                "Set up while parked. Use the factory instruments while driving. "
                "Controls hide when the vehicle reports motion.",
                "muted",
                True,
            )
        )

    def overview(self):
        box = self.page("Dashboard")
        grid = QGridLayout()
        grid.setVerticalSpacing(6)
        box.addLayout(grid)
        for i, n in enumerate((*FAST, "SESSION")):
            card = QFrame()
            card.setObjectName("card")
            vb = QVBoxLayout(card)
            vb.setContentsMargins(15, 5, 15, 5)
            vb.setSpacing(2)
            vb.addWidget(label(TITLES.get(n, "Session time").upper(), "label"))
            self.cards[n] = label("—", "number")
            vb.addWidget(self.cards[n])
            grid.addWidget(card, i // 3, i % 3)

    def graphs(self):
        box = self.page("Live graphs")
        row = QHBoxLayout()
        self.selector = QComboBox()
        self.selector.addItems(FAST)
        row.addWidget(self.selector)
        self.graph_value = label("Select a sensor", "label")
        row.addWidget(self.graph_value)
        row.addStretch()
        box.addLayout(row)
        self.plot = pg.PlotWidget(background="#081525")
        self.plot.setLabel("bottom", "Elapsed time (s)")
        self.plot.showGrid(x=True, y=True, alpha=0.23)
        self.plot.setMenuEnabled(False)
        for axis in ("bottom", "left"):
            self.plot.getAxis(axis).setTextPen(pg.mkPen(MUTED))
        self.curve = self.plot.plot(pen=pg.mkPen(AQUA, width=2), connect="finite")
        self.selector.currentTextChanged.connect(lambda: self.plot.enableAutoRange())
        box.addWidget(self.plot, 1)

    def sensors(self):
        box = self.page("All sensors")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by parameter name")
        self.search.textChanged.connect(self.filter_rows)
        box.addWidget(self.search)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Parameter", "Last reading", "Unit", "Sample time (UTC)"])
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        box.addWidget(self.table, 1)

    def diagnostics(self):
        box = self.page("Diagnostics")
        box.addWidget(label("Trouble codes", "title"))
        box.addWidget(label("Read only. Requests briefly pause sensor polling. Use while parked.", "muted"))
        self.code_btn = button("Read stored, pending and permanent codes", self.host.read_codes)
        box.addWidget(self.code_btn)
        self.codes = readonly()
        box.addWidget(self.codes, 1)

    def recording(self):
        box = self.page("Recording")
        box.addWidget(label("Session recorder", "title"))
        box.addWidget(
            label(
                "Choose a local folder for a new CSV and the shared corolla.sqlite3 database. "
                "Each measurement includes its UTC timestamp, source and original units.",
                "muted",
                True,
            )
        )
        self.rec_btn = button("Start CSV + SQLite recording", self.host.toggle_record)
        box.addWidget(self.rec_btn)
        self.rec_info = label("No recording active", "label", True)
        self.rec_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.rec_info)
        box.addStretch()

    def health_tab(self):
        box = self.page("Engine health")
        box.addWidget(label("Engine readings", "title"))
        box.addWidget(
            label(
                "Screening only. These generic ranges depend on operating conditions. "
                "They cannot diagnose a mechanical fault.",
                "muted",
                True,
            )
        )
        self.health = label("Waiting for readings", "", True)
        box.addWidget(self.health)
        box.addStretch()

    def update_controls(self, busy, connected, stopping=False):
        for b in (self.port, self.refresh_btn):
            b.setEnabled(not busy)
        self.stop_btn.setVisible(busy)
        self.stop_btn.setEnabled(not stopping)
        for b in (self.demo_btn, self.connect_btn):
            b.setVisible(not busy)
        self.code_btn.setEnabled(connected)
        self.rec_btn.setEnabled(connected or self.host.recorder is not None)

    def reset(self):
        self.rows.clear()
        self.table.setRowCount(0)
        self.selector.clear()
        self.codes.clear()
        self.curve.clear()
        self.graph_value.setText("Waiting for readings")
        self.health.setText("Waiting for readings")

    def register(self, names):
        previous = self.selector.currentText()
        self.selector.clear()
        self.selector.addItems([n for n in FAST if n in names] + sorted(set(names) - set(FAST)))
        if previous in names:
            self.selector.setCurrentText(previous)
        for name in sorted(names):
            if name in self.rows:
                continue
            i = self.table.rowCount()
            self.rows[name] = i
            self.table.insertRow(i)
            for col, value in enumerate((name, "—", "", "")):
                self.table.setItem(i, col, QTableWidgetItem(value))
        self.filter_rows()

    def filter_rows(self):
        needle = self.search.text().casefold().strip()
        for name, i in self.rows.items():
            self.table.setRowHidden(i, needle not in name.casefold())

    def refresh_data(self, session, now, values, running):
        current = self.tabs.currentIndex()
        if current == 0:
            self.timing_panel.setVisible(self.height() >= 625)
            for name, field in zip(("SPEED", "RPM"), self.timing):
                series = session.history.get(name, ())
                rate = "—"
                if values.get(name) is not None and len(series) > 1:
                    last, first = series[-1][0], series[-1][0]
                    count = 0
                    for t, value in reversed(series):
                        if last - t > 5 or not isfinite(value):
                            break
                        count += 1
                        first = t
                    if last > first:
                        rate = f"{(count - 1) / (last - first):.1f} Hz"
                field.setText(rate)
            self.timing[2].setText("—" if session.last_rx is None else f"{now - session.last_rx:.2f} s ago")
            self.timing[3].setText(f"{len(session.latest)} / {len(self.rows)}" if self.rows else "—")
        elif current == 1:
            for name, field in self.cards.items():
                if name == "SESSION":
                    s = pretty_time(now - session.start) if running and session.start is not None else "—"
                else:
                    v = values.get(name)
                    s = "—" if v is None else f"{v:,.2f} {UNITS[name]}"
                field.setText(s)
        elif current == 2:
            name = self.selector.currentText()
            points = session.history.get(name, ())
            r = session.latest.get(name)
            unit = UNITS.get(name, r.unit if r else "")
            self.plot.setLabel("left", name.replace("_", " ") + (f" ({unit})" if unit else ""))
            if points:
                x, y = zip(*points)
                self.curve.setData(list(x), list(y), connect="finite")
                fresh = running and session.value(name, now) is not None
                self.graph_value.setText(f"{r.value:,.2f} {unit}" if fresh else "History only")
            else:
                self.curve.clear()
                self.graph_value.setText("No numeric readings")
        elif current == 3:
            historical = self.host.state == "OFFLINE"
            self.table.horizontalHeaderItem(1).setText("History only" if historical else "Last reading")
            for n, i in self.rows.items():
                r = (session.last_readings if historical else session.latest).get(n)
                if r is None or (not historical and session.value(n, now) is None):
                    items = ("—", "", "")
                else:
                    s = f"{r.value:.3f}" if isinstance(r.value, (float, int)) else str(r.value)
                    items = (s, UNITS.get(n, r.unit), r.utc[11:23])
                for j, item in enumerate(items, 1):
                    old = self.table.item(i, j)
                    if old.text() != item:
                        old.setText(item)
                        old.setToolTip(r.utc if j == 3 and r else item)
        elif current == 6:
            lines = []
            a, b = values.get("SHORT_FUEL_TRIM_1"), values.get("LONG_FUEL_TRIM_1")
            temp = values.get("COOLANT_TEMP")
            volts, rpm = values.get("CONTROL_MODULE_VOLTAGE"), values.get("RPM")
            if a is not None and b is not None:
                lines.append(
                    f"Combined fuel trim    {a + b:+.2f}%    "
                    + ("Monitor if persistent" if abs(a + b) > 10 else "Within generic ±10% range")
                )
            if temp is not None:
                lines.append(f"Coolant    {temp:.1f} °C" + ("    High reading" if temp >= 110 else ""))
            if volts is not None and rpm is not None and rpm > 400:
                lines.append(
                    f"Running voltage    {volts:.2f} V"
                    + ("    Outside generic range" if not 12.5 <= volts <= 15 else "")
                )
            self.health.setText("\n\n".join(lines) or "Waiting for readings")

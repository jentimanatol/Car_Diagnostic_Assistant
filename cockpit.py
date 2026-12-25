"""Scalable Qt dashboard. Static artwork is rasterized once per resize."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton, QWidget

from instruments import (
    AMBER,
    AQUA,
    ASSETS,
    ICE,
    MUTED,
    NONE,
    arc,
    dot,
    gradient,
    halo,
    icon,
    insignia,
    line,
    polar,
    polygon,
    speed_text,
    text,
    tint,
)
from telemetry import pretty_time, speed_units, temperature_units

SPAN = 126
START, END = -SPAN, SPAN
SCALE_RPM = 8000
SKY = "#64ccff"


@dataclass
class Display:
    values: dict = field(default_factory=dict)
    source: str = "OFFLINE"
    metric: bool = False
    fahrenheit: bool = False
    night: bool = False
    focus: bool = False
    recording: bool = False
    record_error: bool = False
    elapsed: int | None = None
    trip: float | None = None
    clock: str = ""
    full: bool = False
    port: str = "COM3"
    message: str = ""
    locked: bool = False


class Cockpit(QWidget):
    action = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("cockpit")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(780, 436)
        self.frame = Display()
        self.sky = QPixmap(str(ASSETS / "orbit.png"))
        self.car = QSvgRenderer(str(ASSETS / "sedan.svg"))
        self.buttons = {}
        self.static = None
        self.static_key = None
        self.rpm = None
        self.setMouseTracking(True)
        for key, hint in (
            ("night", "Night brightness (N)"),
            ("full", "Full screen (F11)"),
            ("panel", "Settings and diagnostic tools (C)"),
            ("vehicle", "Connect to vehicle"),
            ("demo", "Start simulation"),
            ("setup", "Choose port and display units"),
            ("cancel", "Cancel connection"),
        ):
            btn = QPushButton(self)
            btn.setAccessibleName(hint)
            btn.setToolTip(hint)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background: transparent; border: 0; border-radius: 8px; }"
                "QPushButton:hover { background: rgba(123, 224, 255, 30); }"
                "QPushButton:pressed { background: rgba(123, 224, 255, 55); }"
                "QPushButton:focus { border: 1px solid #61ebfb; }"
            )
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.clicked.connect(lambda checked=False, k=key: self.action.emit(k))
            self.buttons[key] = btn
        self.layout_controls()

    def geometry_units(self):
        s = min(self.width() / 1460, self.height() / 900)
        w = min(2070, self.width() / s)
        h = self.height() / s
        return s, w, h

    def layout_controls(self):
        s, w, h = self.geometry_units()
        shift = (self.width() - w * s) / 2
        pos = self.controls(w, h)
        for k, btn in self.buttons.items():
            btn.setVisible(k in pos)
            if k in pos:
                x, y, bw, bh = pos[k]
                btn.setGeometry(
                    round(shift + (x - bw / 2) * s), round((y - bh / 2) * s), round(bw * s), round(bh * s)
                )

    def controls(self, w, h):
        d = self.frame
        pos = {}
        if not d.locked:
            for j, key in enumerate(("panel", "full", "night")):
                pos[key] = (w - 65 - j * 59, 47, 49, 49)
        if d.source == "OFFLINE":
            pos.update(
                vehicle=(w / 2 - 266, h - 65, 306, 61),
                demo=(w / 2 + 27, h - 65, 224, 61),
                setup=(w / 2 + 294, h - 65, 248, 61),
            )
        if d.source in ("LINKING", "RETRYING"):
            pos["cancel"] = (w / 2, h - 65, 290, 58)
        if d.message:
            for key in ("vehicle", "demo", "setup", "cancel"):
                if key in pos:
                    x, _, width, _ = pos[key]
                    pos[key] = (x, h - 45, width, 54)
        return pos

    def resizeEvent(self, event):
        self.layout_controls()
        super().resizeEvent(event)

    def present(self, state: Display, dt=0.04):
        old = self.frame
        rpm = state.values.get("RPM")
        # Only the arc is eased. Every numeric value is the latest measured sample.
        before = self.rpm
        if rpm is None or self.rpm is None or abs(rpm - self.rpm) < 6:
            self.rpm = rpm
        else:
            self.rpm += (rpm - self.rpm) * (1 - math.exp(-dt / 0.085))
        self.frame = state
        if (old.locked, old.source, old.message) != (state.locked, state.source, state.message):
            self.layout_controls()
        if old != state or before != self.rpm:
            self.update()

    def paintEvent(self, event):
        s, w, h = self.geometry_units()
        scale = self.devicePixelRatioF()
        key = (self.width(), self.height(), round(scale, 3), self.frame.focus)
        if self.static_key != key:
            self.static = QPixmap(round(self.width() * scale), round(self.height() * scale))
            self.static.setDevicePixelRatio(scale)
            self.static.fill(QColor("#030814"))
            p = QPainter(self.static)
            try:
                p.setRenderHints(
                    QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                )
                p.translate((self.width() - s * w) / 2, 0)
                p.scale(s, s)
                self.background(p, w, h)
            finally:
                p.end()
            self.static_key = key
        p = QPainter(self)
        try:
            p.drawPixmap(0, 0, self.static)
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            p.translate((self.width() - s * w) / 2, 0)
            p.scale(s, s)
            self.header(p, w, h)
            self.live(p, w, h)
            self.footer(p, w, h)
            if self.frame.night:
                p.resetTransform()
                p.fillRect(self.rect(), tint("#040915", 103))
        finally:
            p.end()

    def background(self, p, w, h):
        cx, cy = w / 2, h / 2 - 27
        if not self.frame.focus:
            width = max(w, self.width() / self.geometry_units()[0])
            p.drawPixmap(QRectF(cx - width / 2, cy - 423, width, 900), self.sky, QRectF(self.sky.rect()))
            # Fade the vertical extension into the surrounding sky on taller screens.
            if h > 905:
                p.fillRect(
                    QRectF(0, cy - 424, w, 105),
                    gradient(0, cy - 424, 0, cy - 319, [(0, "#030814"), (1, tint("#030814", 0))]),
                )
                p.fillRect(
                    QRectF(0, cy + 368, w, 112),
                    gradient(0, cy + 368, 0, cy + 478, [(0, tint("#030814", 0)), (1, "#030814")]),
                )
            halo(p, cx, cy, 580, 470, "#073661", 98)
        # Flight-deck rails taper into the central instrument.
        for side in (-1, 1):
            p.save()
            p.translate(cx, 0)
            p.scale(side, 1)
            rail = gradient(175, 0, cx, 0, [(0, "#48849d"), (0.4, "#233f5b"), (1, "#122b46")])
            line(p, [(27, 89), (188, 89), (222, 74), (cx - 35, 74)], rail, 1.4)
            line(p, [(189, 89), (223, 74), (295, 74)], tint(AQUA, 130), 2)
            line(p, [(cx - 90, 74), (cx - 35, 74)], tint(AQUA, 165), 2)
            line(p, [(0, h - 119), (154, h - 119), (196, h - 139), (cx - 35, h - 139)], rail, 1.4)
            line(p, [(153, h - 119), (195, h - 139), (250, h - 139)], tint(AQUA, 155), 2)
            for j in range(3):
                x = 202 + 10 * j
                line(p, [(x, h - 126), (x + 12, h - 132)], tint(SKY, 135 - 30 * j), 2.2)
            p.restore()
        p.save()
        p.translate(cx, cy)
        self.dial_face(p)
        if not self.frame.focus:
            self.vehicle_art(p)
        p.restore()
        if not self.frame.focus:
            for i in range(4):
                self.wing(p, w, cy, i, static=True)

    def vehicle_art(self, p):
        # A stationary illustration, never a lane or proximity measurement.
        halo(p, 0, 250, 315, 95, "#005cbb", 92)
        halo(p, 0, 302, 209, 19, "#54daff", 92)
        for side in (1, -1):
            p.save()
            p.scale(side, 1)
            for j in range(7):
                width = 114 + j * 27
                y = 247 + 1.97 * j * j
                line(p, [(10, y), (width, y)], tint("#2b8aba", 68 - j * 9))
            for j in range(5):
                line(
                    p,
                    [(42 + j * 32, 238), (145 + j * 74, 332)],
                    gradient(
                        0, 238, 0, 332, [(0, tint(AQUA, 0)), (0.45, tint(SKY, 88)), (1, tint(AQUA, 0))]
                    ),
                    1.4,
                )
            bez = [(90, 241), (167, 241), (230, 260), (338, 260), (357, 250), (395, 250)]
            line(p, bez, tint("#246795", 139), 1)
            line(p, [(105, 241), (167, 241), (195, 249)], tint(AQUA, 160), 1.7)
            dot(p, 338, 260, 2, SKY)
            p.restore()
        halo(p, 0, 302, 103, 9, "#010615", 255)
        self.car.render(p, QRectF(-106, 202, 212, 110))
        for side in (1, -1):
            halo(p, side * 59, 257, 64, 21, "#ff153d", 116)
            halo(p, side * 63, 257, 85, 1.3, "#ff4469", 122)
            halo(p, side * 62, 310, 37, 6, "#fc3158", 53)

    def dial_face(self, p):
        # Base, light well, and fine concentric engraved rings.
        g = QRadialGradient(0, 0, 351)
        for offset, color in (
            (0, "#081a30"),
            (0.59, "#071323"),
            (0.72, "#071423"),
            (0.804, "#0c2239"),
            (0.87, "#061324"),
            (0.9, "#0b243a"),
            (0.92, tint("#020817", 232)),
            (1, tint("#030712", 0)),
        ):
            g.setColorAt(offset, QColor(color))
        p.setBrush(g)
        p.setPen(NONE)
        p.drawEllipse(QPointF(0, 0), 351, 351)
        halo(p, 0, -36, 211, 171, "#006c98", 50)
        arc(p, 322, -129, 129, tint("#6393bb", 97), 1)
        arc(p, 315, -127, 127, "#194364", 1)
        arc(p, 307, -128, 128, "#184260", 2)
        arc(p, 301, START, END, "#215375", 1.2)
        arc(p, 274, START, END, "#376287", 1.4)
        arc(p, 217, START, END, "#1d4b6b", 1.2)
        arc(p, 211, -116, 116, tint("#20517a", 154), 1)
        arc(p, 288, START, END, "#112c48", 19)
        for i in range(161):
            a = START + 2 * SPAN * i / 160
            major = i % 20 == 0
            c = "#ff986c" if i >= 140 else ("#c5ebff" if major else "#6486a5")
            line(
                p,
                [polar(307 if major else 314 if i % 5 == 0 else 318, a), polar(322, a)],
                tint(c, 205 if i % 5 == 0 else 122),
                2 if major else 1.3,
            )
        for j in range(80):
            a = START + 2 * SPAN * j / 80
            arc(
                p,
                288,
                a + 0.23,
                a + 2 * SPAN / 80 - 0.23,
                "#78394a" if j >= 70 else "#244363" if j % 5 else "#395d80",
                16,
            )
        for i in range(81):
            a = START + 2 * SPAN * i / 80
            length = 17 if i % 10 == 0 else 11 if i % 5 == 0 else 6
            c = "#ff9470" if i >= 70 else ("#e1f2ff" if i % 10 == 0 else "#82a5c5")
            line(p, [polar(272 - length, a), polar(272, a)], c, 3 if i % 10 == 0 else 1.7)
            if i % 10 == 0:
                text(p, *polar(236, a), str(i // 10), 27, c, bold=True)
        for side in (-1, 1):
            p.save()
            p.scale(side, 1)
            arc(p, 324, 55, 75, tint(AQUA, 127), 2.4)
            arc(p, 324, 88, 99, tint(AQUA, 93), 2.4)
            arc(p, 218, 97, 122, tint(SKY, 165), 2.5)
            arc(p, 271, 129, 148, "#23455c", 1.4)
            arc(p, 282, 129, 144, "#183d5e", 3)
            line(p, [polar(269, 128), polar(320, 128)], "#3884a1", 1.7)
            line(p, [(94, -154), (117, -154), (128, -146)], "#347492", 1.5)
            line(p, [(67, 96), (119, 96), (141, 83)], "#296185", 1.5)
            line(p, [(98, 96), (120, 96)], AQUA, 2.2)
            p.restore()
        text(p, 0, -154, "RPM × 1000", 16, "#93b7cd", bold=True, spacing=2.5)
        polygon(p, [(-7, -207), (7, -207), (0, -197)], QColor(AQUA))

    def tachometer(self, p):
        if self.rpm is None:
            return
        fraction = min(1, max(0, self.rpm / SCALE_RPM))
        angle = START + (END - START) * fraction
        head = "#ff9464" if fraction >= 0.875 else AQUA
        for width, opacity in ((47, 11), (36, 17), (27, 37), (19, 48)):
            arc(p, 288, START, angle, tint("#00cfff", opacity), width)
        arc(p, 302, START, angle, "#49e6ff", 2.7)
        arc(p, 275, START, angle, "#6bffff", 1.3)
        for i in range(math.ceil(fraction * 80)):
            a = START + 2 * SPAN * i / 80
            end = min(a + 2 * SPAN / 80 - 0.24, angle)
            if end > a + 0.24:
                t = i / max(1, fraction * 80)
                color = QColor(int(38 + 45 * t), int(129 + 125 * t), 255) if i < 70 else QColor("#ff9b71")
                arc(p, 288, a + 0.24, end, color, 16)
                arc(p, 296, a + 0.24, end, tint(ICE, 108), 2)
        p.save()
        p.rotate(angle)
        halo(p, 0, -288, 44, 69, head, 151)
        halo(p, 0, -288, 13, 50, ICE, 162)
        line(p, [(0, -322), (0, -250)], ICE, 4)
        polygon(p, [(-8, -321), (8, -321), (0, -304)], QColor(ICE))
        polygon(p, [(-4, -279), (4, -279), (0, -245)], QColor(ICE))
        p.restore()

    def wing(self, p, w, cy, index, static=False):
        """Four mirrored analog bars. Their endpoints are graphic scales only."""
        right, low = bool(index % 2), index >= 2
        side = -1 if right else 1
        outer = max(68, min(144, w * 0.060))
        x = w - outer if right else outer
        y = cy + (101 if low else -236)
        wide = min(355, w * 0.184)
        name, label, unit, symbol, limit, color = (
            ("COOLANT_TEMP", "COOLANT", "°F" if self.frame.fahrenheit else "°C", "coolant", 130, AQUA),
            ("ENGINE_LOAD", "ENGINE LOAD", "%", "engine", 100, AQUA),
            ("CONTROL_MODULE_VOLTAGE", "VOLTAGE", "V", "voltage", 18, SKY),
            ("THROTTLE_POS", "THROTTLE", "%", "throttle", 100, SKY),
        )[index]
        value = self.frame.values.get(name)
        if static:
            icon(p, symbol, x + 16 * side, y, 34, color)
            text(
                p,
                x + 49 * side,
                y,
                label,
                21,
                "#b9d6eb",
                spacing=3.3,
                bold=True,
                align="right" if right else "left",
            )
        p.save()
        p.translate(x, y + 126)
        p.scale(side, 1)
        if static:
            end = w / 2 - outer - (287 if low else 328)
            route = [(0, 15), (wide + 10, 15), (wide + 39, -14), (end, -14)]
            if end <= wide + 42:
                route = [(0, 15), (wide - 8, 15), (wide + 16, -9), (end, -9)]
            line(p, route, tint("#5f98bf", 146), 1.4)
            x1, y1 = route[-1]
            dot(p, x1, y1, 3, color)
            halo(p, x1, y1, 14, 14, color, 125)
        count = 30
        step = wide / count
        active = min(count, max(0, round((value or 0) * count / limit)))
        n = count if static else active
        if not static and active:
            halo(p, active * step * 0.55, 0, active * step * 0.89, 16, color, 45)
        for i in range(n):
            a, b = i * step, i * step + step - 2.75
            tile = [(a, 5), (b, 5), (b + 3.5, -5), (a + 3.5, -5)]
            polygon(p, tile, QColor("#223951") if static else tint(color, 162 + 93 * i / max(1, n - 1)))
        p.restore()
        if static:
            return
        if value is None:
            number = "—"
        elif name == "COOLANT_TEMP":
            number = f"{temperature_units(value, self.frame.fahrenheit):.0f}"
        elif name == "CONTROL_MODULE_VOLTAGE":
            number = f"{value:.1f}"
        else:
            number = f"{value:.0f}"
        # Keep the unit on the right side of the value on both wings.
        if right:
            uw = text(p, x, y + 78, unit, 34, color, align="right", bold=True)
            text(
                p,
                x - uw - 13,
                y + 65,
                number,
                81,
                bold=True,
                align="right",
                wide=1.08,
                max_width=wide - uw - 14,
            )
        else:
            tw = text(p, x, y + 65, number, 81, bold=True, align="left", wide=1.08, max_width=wide - 61)
            text(p, x + tw + 13, y + 78, unit, 34, color, align="left", bold=True)

    def header(self, p, w, h):
        d = self.frame
        insignia(p, 75, 43, 49)
        text(p, 117, 44, "ASTRA", 27, bold=True, align="left", spacing=5.5, wide=1.17)
        line(p, [(282, 29), (282, 57)], "#305374", 1.4)
        text(p, 302, 44, "COROLLA  /  2016", 17, MUTED, bold=True, align="left", spacing=2.1)
        key = d.source
        c = {"DEMO": AMBER, "LIVE": "#69ffe0", "OFFLINE": MUTED, "LINKING": SKY, "STOPPING": MUTED}.get(
            key, AMBER
        )
        label = {
            "DEMO": "DEMO MODE",
            "LIVE": "OBD-II   LIVE",
            "OFFLINE": "OFFLINE",
            "LINKING": "CONNECTING",
            "RETRYING": "RECONNECTING",
            "STOPPING": "STOPPING",
            "LOST": "NO SIGNAL",
            "WAIT": "WAITING FOR DATA",
            "NO SPEED": "NO SPEED DATA",
        }[key]
        tw = text(p, w / 2 + 12, 46, label, 19, c, bold=True, spacing=3.5)
        xx = w / 2 - tw / 2 - 12
        dot(p, xx, 46, 4.8, c)
        halo(p, xx, 46, 15, 15, c, 106)
        if d.recording or d.record_error:
            rt = "REC ERROR" if d.record_error else "REC"
            text(p, w / 2 + 211, 46, rt, 16, "#ff7d76", bold=True, spacing=2, align="left")
            dot(p, w / 2 + 196, 46, 4, "#ff7d76")
        time_text = d.clock or datetime.now().strftime("%I:%M %p").lstrip("0")
        text(
            p, w - 50 if d.locked else w - 241, 45, time_text, 24, ICE, bold=True, align="right", spacing=1.1
        )
        if not d.locked:
            line(p, [(w - 215, 32), (w - 215, 58)], "#305374", 1)
            for i, name in enumerate(
                ("settings", "restore" if d.full else "expand", "day" if d.night else "night")
            ):
                icon(p, name, w - 65 - 59 * i, 46, 26, "#c4def3")

    def live(self, p, w, h):
        d = self.frame
        cx, cy = w / 2, h / 2 - 27
        if not d.focus:
            for j in range(4):
                self.wing(p, w, cy, j)
        p.save()
        p.translate(cx, cy)
        self.tachometer(p)
        speed = d.values.get("SPEED")
        speed_text(p, "--" if speed is None else str(int(speed_units(speed, d.metric) + 0.5)), 0, -9)
        text(p, 0, 96, "KM/H" if d.metric else "MPH", 28, AQUA, bold=True, spacing=5)
        rpm = d.values.get("RPM")
        label = "—" if rpm is None else f"{rpm:,.0f}"
        length = text(p, -34, 163, label, 44, ICE, bold=True, wide=1.08, spacing=1)
        text(p, -34 + length / 2 + 16, 170, "RPM", 19, MUTED, spacing=2, bold=True, align="left")
        if d.focus:
            text(p, 0, 275, "FOCUS", 17, MUTED, spacing=5, bold=True)
        p.restore()

    def footer(self, p, w, h):
        d = self.frame
        if d.source in ("OFFLINE", "LINKING", "RETRYING", "STOPPING"):
            # Connection controls never cover a live instrument.
            for key, (x, y, bw, bh) in self.controls(w, h).items():
                if key not in ("setup", "demo", "vehicle", "cancel"):
                    continue
                name = {
                    "vehicle": "Connect  " + (d.port or "Auto"),
                    "demo": "Try demo",
                    "setup": "Settings & tools",
                    "cancel": "Cancel connection",
                }[key]
                accent = key == "vehicle"
                r = QRectF(x - bw / 2, y - bh / 2, bw, bh)
                p.setPen(QPen(QColor(AQUA if accent else "#346087"), 1.5))
                p.setBrush(QColor(AQUA if accent else "#0a1a2d"))
                p.drawRoundedRect(r, 8, 8)
                text(p, x, y, name, 24, "#03121e" if accent else ICE, bold=True, max_width=bw - 30)
            if d.message:
                text(p, w / 2, h - 99, d.message, 20, AMBER, max_width=1140)
            return
        if d.focus:
            return
        val = d.values
        temp = val.get("INTAKE_TEMP")
        flow = val.get("MAF")
        rows = (
            ("time", "SESSION", pretty_time(d.elapsed) if d.elapsed is not None else "—", ""),
            (
                "trip",
                "TRIP EST.",
                f"{speed_units(d.trip, d.metric):.1f}" if d.trip is not None else "—",
                "km" if d.metric else "mi",
            ),
            (
                "intake",
                "INTAKE AIR",
                f"{temperature_units(temp, d.fahrenheit):.0f}" if temp is not None else "—",
                "°F" if d.fahrenheit else "°C",
            ),
            ("air", "AIR FLOW", f"{flow:.2f}" if flow is not None else "—", "g/s"),
        )
        y = h - 67
        for j, (symbol, label, number, unit) in enumerate(rows):
            x = w * (0.079, 0.321, 0.574, 0.809)[j]
            icon(p, symbol, x, y, 39, SKY)
            text(p, x + 44, y - 20, label, 17, MUTED, bold=True, spacing=2.5, align="left")
            length = text(p, x + 44, y + 17, number, 35, ICE, bold=True, align="left", max_width=190)
            if unit:
                text(p, x + 55 + length, y + 21, unit, 22, SKY, bold=True, align="left")
        for j in (0.262, 0.5, 0.749):
            line(p, [(w * j, y - 26), (w * j, y + 26)], "#1e3b57", 1.5)

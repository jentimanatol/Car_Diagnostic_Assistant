"""Vector artwork, font loading and drawing primitives for the Astra cluster."""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parent / "assets"
ICE = "#f2fbff"
AQUA = "#54efff"
MUTED = "#a2bcd3"
AMBER = "#ffbf71"
BLUE = "#68acff"
NONE = Qt.PenStyle.NoPen
FAMILY = "Space Grotesk"


def load_fonts():
    global FAMILY
    for file in sorted(ASSETS.glob("*.ttf")):
        index = QFontDatabase.addApplicationFont(str(file))
        if index >= 0:
            FAMILY = QFontDatabase.applicationFontFamilies(index)[0]


def tint(color, alpha=255):
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def gradient(x, y, x2, y2, stops):
    g = QLinearGradient(x, y, x2, y2)
    for where, color in stops:
        g.setColorAt(where, QColor(color))
    return g


@lru_cache(256)
def face(size, bold, tracking):
    f = QFont(FAMILY)
    f.setPixelSize(size)
    if hasattr(QFont, "Tag"):
        f.setFeature(QFont.Tag("tnum"), 1)
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def text(
    p, x, y, label, size, color=ICE, *, bold=False, spacing=0, align="center", wide=1.0, max_width=9999
):
    """Place text by its visible ink bounds so different fonts share a baseline."""
    f = face(size, bold, spacing)
    label = str(label)
    rect = QFontMetricsF(f).tightBoundingRect(label)
    wide = min(wide, max_width / max(1, rect.width()))
    p.save()
    p.translate(x, y)
    p.scale(wide, 1)
    p.setFont(f)
    p.setPen(QColor(color))
    dx = {"center": rect.center().x(), "left": rect.left(), "right": rect.right()}[align]
    p.drawText(QPointF(-dx, -rect.center().y()), label)
    p.restore()
    return rect.width() * wide


def line(p, points, color, width=1, *, round_end=False):
    pen = QPen(QBrush(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap if round_end else Qt.PenCapStyle.FlatCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


def polygon(p, points, fill):
    p.setPen(NONE)
    p.setBrush(QBrush(fill))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


def halo(p, x, y, w, h, color, strength):
    p.save()
    p.translate(x, y)
    p.scale(w, h)
    g = QRadialGradient(0, 0, 1)
    for pos, factor in ((0, 1), (0.18, 0.8), (0.48, 0.35), (0.8, 0.07), (1, 0)):
        g.setColorAt(pos, tint(color, strength * factor))
    p.setBrush(g)
    p.setPen(NONE)
    p.drawEllipse(QPointF(0, 0), 1, 1)
    p.restore()


def dot(p, x, y, r, color):
    p.setPen(NONE)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(x, y), r, r)


def polar(r, angle):
    """Zero is at twelve o'clock. Positive angles go clockwise."""
    a = math.radians(angle)
    return r * math.sin(a), -r * math.cos(a)


def arc(p, r, start, end, color, width=1):
    pen = QPen(QBrush(color), width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(-r, -r, 2 * r, 2 * r), round(16 * (90 - start)), round(16 * (start - end)))


def vector(source):
    return QSvgRenderer(QByteArray(source.encode("utf-8")))


# Geometric, open-aperture numerals drawn for this instrument. No icon font.
NUMERALS = {
    "0": (
        86,
        "M27 0H59Q86 0 86 26V74Q86 100 59 100H27Q0 100 0 74V26Q0 0 27 0Z M29 16Q18 16 18 28V72Q18 84 29 84H57Q68 84 68 72V28Q68 16 57 16Z",
    ),
    "1": (47, "M0 20L30 0H47V100H28V22L0 40Z"),
    "2": (
        83,
        "M0 29V24Q0 0 24 0H58Q83 0 83 23V34Q83 56 59 58L28 61Q18 62 18 72V84H83V100H0V71Q0 48 24 46L55 43Q65 42 65 33V25Q65 16 56 16H27Q18 16 18 25V29Z",
    ),
    "3": (
        83,
        "M0 0H56Q81 0 81 22V32Q81 44 70 49Q83 53 83 66V77Q83 100 58 100H0V84H54Q65 84 65 75V67Q65 57 54 57H18V42H54Q63 42 63 33V25Q63 16 53 16H0Z",
    ),
    "4": (91, "M52 0H76V62H91V78H76V100H58V78H0V62ZM21 62H58V17Z"),
    "5": (83, "M3 0H81V16H21V39H57Q83 39 83 62V76Q83 100 57 100H0V84H54Q65 84 65 74V65Q65 55 54 55H3Z"),
    "6": (
        85,
        "M82 0V16H30Q18 16 18 28V43Q23 38 35 38H59Q85 38 85 62V76Q85 100 59 100H27Q0 100 0 74V27Q0 0 27 0Z M30 53Q18 53 18 63V73Q18 84 30 84H56Q67 84 67 73V64Q67 53 56 53Z",
    ),
    "7": (83, "M0 0H83V16L36 100H15L62 16H0Z"),
    "8": (
        86,
        "M27 0H59Q84 0 84 23V32Q84 44 73 49Q86 54 86 67V76Q86 100 59 100H27Q0 100 0 76V67Q0 54 13 49Q2 44 2 32V23Q2 0 27 0Z M30 16Q20 16 20 25V33Q20 42 30 42H56Q66 42 66 33V25Q66 16 56 16Z M29 57Q18 57 18 67V74Q18 84 29 84H57Q68 84 68 74V67Q68 57 57 57Z",
    ),
    "9": (
        85,
        "M3 100V84H55Q67 84 67 72V57Q62 62 50 62H26Q0 62 0 38V24Q0 0 26 0H58Q85 0 85 26V73Q85 100 58 100Z M55 47Q67 47 67 37V27Q67 16 55 16H29Q18 16 18 27V36Q18 47 29 47Z",
    ),
    "-": (64, "M0 43H64V57H0Z"),
}


@lru_cache(32)
def number_svg(s):
    paths, x = [], 0
    for digit in s:
        w, d = NUMERALS[digit]
        paths.append(f'<path transform="translate({x} 0)" d="{d}" fill-rule="evenodd" fill="url(#g)"/>')
        x += w + 12
    width = x - 12
    return vector(f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 100">
    <defs><linearGradient id="g" x1="0" x2="0" y1="0" y2="1">
    <stop offset="0" stop-color="#ffffff"/><stop offset=".55" stop-color="#f9fdff"/>
    <stop offset="1" stop-color="#d8f2ff"/></linearGradient></defs>{"".join(paths)}</svg>"""), width


def speed_text(p, s, x, y, height=134, limit=366):
    renderer, width = number_svg(s)
    w = min(limit, width * height / 100)
    renderer.render(p, QRectF(x - w / 2, y - height / 2, w, height))


# All icons share a 24 by 24 view box and are drawn at the screen's native scale.
ICONS = {
    "coolant": "M10 4a2 2 0 0 1 4 0v7a4 4 0 1 1-4 0Z M17 5h3M17 9h2M2 17q2-2 5 0t5 0 5 0 5 0M2 21q2-2 5 0t5 0 5 0 5 0",
    "voltage": "M2 6h20v14H2z M6 6V3h3v3m6 0V3h3v3 M5 13h4m6 0h4m-2-2v4",
    "engine": "M5 9h3l2-3h7l2 4v1l3-2v9l-3-2v3H9l-3-3H4V9z M1 9v7m0-4h3M10 3h7m-3 0v3M11 10l-1 3h4l-1 3",
    "throttle": "M3 18a10 10 0 1 1 18 0 M6 15a6.5 6.5 0 0 1 8-8 M12 15l7-8 M12 13a2 2 0 1 0 .1 0z M8 21h8",
    "time": "M12 5a8.4 8.4 0 1 1-.1 0Z M10 1.8h4M12 2v3m6 2 2-2M12 9v5l3 1",
    "trip": "M3 20 8 4M21 20 16 4M12 4v3m0 4v2m0 4v4",
    "air": "M2 8h11a3 3 0 1 0-3-3M2 12h17a3 3 0 1 0-2-5M4 16h9a3 3 0 1 1-3 3",
    "intake": "M6 5a2 2 0 0 1 4 0v8a4.5 4.5 0 1 1-4 0Z M8 10v7M14 8h7m-3-3 3 3-3 3m-4 4h7m-3-3 3 3-3 3",
    "night": "M20.7 14a9 9 0 0 1-11-11A9.3 9.3 0 1 0 20.7 14Z M16 3v6m-3-3h6",
    "day": "M12 7a5 5 0 1 1-.1 0Z M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5M18.5 18.5 20 20M4 20l1.5-1.5m13-13L20 4",
    "expand": "M3 9V3h6m6 0h6v6m0 6v6h-6M9 21H3v-6",
    "restore": "M3 9h6V3m6 0v6h6m0 6h-6v6m-6 0v-6H3",
    "settings": "M3 6h9m5 0h4M3 12h4m5 0h9M3 18h9m5 0h4M12 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 0 0-5 0ZM7 12a2.5 2.5 0 1 0 5 0 2.5 2.5 0 0 0-5 0ZM12 18a2.5 2.5 0 1 0 5 0 2.5 2.5 0 0 0-5 0Z",
    "connect": "M3 9h18v5l-3 4H6l-3-4ZM8 6V3m8 3V3M8 13h.2M12 13h.2M16 13h.2M12 18v4",
}


@lru_cache(48)
def icon_renderer(name, color):
    return vector(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{ICONS[name]}" stroke="{color}" stroke-width="1.65" '
        'stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>'
    )


def icon(p, name, x, y, size, color=AQUA):
    icon_renderer(name, color).render(p, QRectF(x - size / 2, y - size / 2, size, size))


def insignia(p, x, y, size):
    p.save()
    p.translate(x, y)
    p.scale(size / 52, size / 52)
    polygon(p, [(-25, 20), (0, -23), (0, -7), (-13, 15)], QColor(ICE))
    polygon(p, [(0, -23), (25, 20), (13, 15), (0, -7)], QColor(AQUA))
    polygon(p, [(-30, 15), (0, -1), (10, 5), (0, 5)], QColor(AQUA))
    p.restore()


def app_pixmap(size=128):
    pix = QPixmap(size, size)
    pix.fill(QColor("#060f20"))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    insignia(p, size / 2, size / 2, size * 0.8)
    p.end()
    return pix

"""100% original procedural QPainter monochrome/gold tactical vector icons.

Zero external assets, zero Unicode emojis. Renders razor-sharp 1.5px stroke
icons at 2x supersampling for High-DPI Windows displays.
"""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

ICON_NAMES: tuple[str, ...] = (
    "snowflake",
    "shield",
    "refresh",
    "bug",
    "map",
    "crosshair",
    "play",
    "pause",
    "reset",
    "theme",
    "settings",
    "check",
    "warning",
    "sliders",
    "trash",
    "download",
    "wizard",
    "eye",
    "lock",
)

DEFAULT_ICON_COLOR = "#c8d4e3"
GOLD_ICON_COLOR = "#d99a2b"
BLUE_ICON_COLOR = "#4d88c4"
GREEN_ICON_COLOR = "#3ca374"
RED_ICON_COLOR = "#c84b4b"
MUTED_ICON_COLOR = "#8592a6"

_PIXMAP_CACHE: dict[tuple[str, int, str, float], QPixmap] = {}


def _make_pen(color: QColor, stroke_width: float) -> QPen:
    pen = QPen(color, stroke_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_snowflake(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    cx, cy = 12.0, 12.0
    r = 8.2
    br = 5.0
    tw = 2.4
    for k in range(6):
        ang = math.radians(k * 60.0 - 90.0)
        dx, dy = math.cos(ang), math.sin(ang)
        p.drawLine(QPointF(cx, cy), QPointF(cx + dx * r, cy + dy * r))
        bx, by = cx + dx * br, cy + dy * br
        for side in (-1.0, 1.0):
            tang = ang + side * math.radians(45.0)
            p.drawLine(QPointF(bx, by), QPointF(bx + math.cos(tang) * tw, by + math.sin(tang) * tw))


def _draw_shield(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    path = QPainterPath()
    path.moveTo(12.0, 3.0)
    path.lineTo(19.0, 6.0)
    path.lineTo(19.0, 11.5)
    path.cubicTo(19.0, 16.0, 15.8, 19.2, 12.0, 21.0)
    path.cubicTo(8.2, 19.2, 5.0, 16.0, 5.0, 11.5)
    path.lineTo(5.0, 6.0)
    path.closeSubpath()
    p.drawPath(path)
    # Small check inside shield
    p.drawLine(QPointF(9.0, 12.0), QPointF(11.1, 14.1))
    p.drawLine(QPointF(11.1, 14.1), QPointF(15.2, 9.8))


def _draw_refresh(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    rect = QRectF(4.5, 4.5, 15.0, 15.0)
    p.drawArc(rect, 35 * 16, 285 * 16)
    # Arrowhead at top-right
    p.drawLine(QPointF(16.2, 5.0), QPointF(19.2, 5.2))
    p.drawLine(QPointF(19.2, 5.2), QPointF(18.6, 8.3))


def _draw_bug(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    # Body
    p.drawRoundedRect(QRectF(8.0, 8.0, 8.0, 10.5), 4.0, 4.0)
    # Head arc
    p.drawArc(QRectF(9.0, 5.0, 6.0, 6.0), 0, 180 * 16)
    # Antennae
    p.drawLine(QPointF(10.0, 5.5), QPointF(8.2, 3.4))
    p.drawLine(QPointF(14.0, 5.5), QPointF(15.8, 3.4))
    # Center line
    p.drawLine(QPointF(12.0, 9.5), QPointF(12.0, 18.2))
    # Legs (3 per side)
    for y in (10.5, 13.5, 16.5):
        p.drawLine(QPointF(8.0, y), QPointF(4.6, y))
        p.drawLine(QPointF(16.0, y), QPointF(19.4, y))


def _draw_map(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    path = QPainterPath()
    path.moveTo(3.5, 6.0)
    path.lineTo(9.0, 4.0)
    path.lineTo(15.0, 6.5)
    path.lineTo(20.5, 4.5)
    path.lineTo(20.5, 18.0)
    path.lineTo(15.0, 20.0)
    path.lineTo(9.0, 17.5)
    path.lineTo(3.5, 19.5)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(9.0, 4.0), QPointF(9.0, 17.5))
    p.drawLine(QPointF(15.0, 6.5), QPointF(15.0, 20.0))


def _draw_crosshair(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    p.drawEllipse(QPointF(12.0, 12.0), 6.2, 6.2)
    p.drawLine(QPointF(12.0, 3.0), QPointF(12.0, 7.2))
    p.drawLine(QPointF(12.0, 16.8), QPointF(12.0, 21.0))
    p.drawLine(QPointF(3.0, 12.0), QPointF(7.2, 12.0))
    p.drawLine(QPointF(16.8, 12.0), QPointF(21.0, 12.0))
    p.setBrush(c)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(12.0, 12.0), 1.4, 1.4)


def _draw_play(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    path = QPainterPath()
    path.moveTo(7.0, 4.8)
    path.lineTo(18.8, 12.0)
    path.lineTo(7.0, 19.2)
    path.closeSubpath()
    p.drawPath(path)


def _draw_pause(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    p.drawRoundedRect(QRectF(6.0, 5.0, 4.0, 14.0), 1.0, 1.0)
    p.drawRoundedRect(QRectF(14.0, 5.0, 4.0, 14.0), 1.0, 1.0)


def _draw_reset(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    rect = QRectF(4.5, 4.5, 15.0, 15.0)
    p.drawArc(rect, 145 * 16, -285 * 16)
    # Counter-clockwise arrow at top-left
    p.drawLine(QPointF(7.8, 5.0), QPointF(4.8, 5.2))
    p.drawLine(QPointF(4.8, 5.2), QPointF(5.4, 8.3))


def _draw_theme(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    # Split contrast circle (tactical light/dark theme toggle)
    p.drawEllipse(QPointF(12.0, 12.0), 7.5, 7.5)
    p.drawLine(QPointF(12.0, 4.5), QPointF(12.0, 19.5))
    fill = QColor(c)
    fill.setAlpha(155)
    p.setBrush(fill)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPie(QRectF(4.5, 4.5, 15.0, 15.0), -90 * 16, 180 * 16)


def _draw_settings(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    cx, cy = 12.0, 12.0
    p.drawEllipse(QPointF(cx, cy), 3.0, 3.0)
    p.drawEllipse(QPointF(cx, cy), 6.2, 6.2)
    for k in range(8):
        ang = math.radians(k * 45.0)
        dx, dy = math.cos(ang), math.sin(ang)
        p.drawLine(QPointF(cx + dx * 6.4, cy + dy * 6.4), QPointF(cx + dx * 8.6, cy + dy * 8.6))


def _draw_check(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw * 1.15))
    p.drawLine(QPointF(5.0, 12.5), QPointF(9.8, 17.3))
    p.drawLine(QPointF(9.8, 17.3), QPointF(19.2, 7.2))


def _draw_warning(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    path = QPainterPath()
    path.moveTo(12.0, 3.8)
    path.lineTo(20.5, 19.2)
    path.lineTo(3.5, 19.2)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(12.0, 9.2), QPointF(12.0, 14.0))
    p.setBrush(c)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(12.0, 16.6), 1.0, 1.0)


def _draw_sliders(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    # 3 horizontal tracks with distinct knobs
    rows = ((6.5, 9.5), (12.0, 15.5), (17.5, 11.0))
    for y, kx in rows:
        p.drawLine(QPointF(4.0, y), QPointF(kx - 2.2, y))
        p.drawLine(QPointF(kx + 2.2, y), QPointF(20.0, y))
        p.drawEllipse(QPointF(kx, y), 2.0, 2.0)


def _draw_trash(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    p.drawLine(QPointF(4.5, 6.8), QPointF(19.5, 6.8))
    p.drawRoundedRect(QRectF(9.2, 4.0, 5.6, 2.8), 1.0, 1.0)
    path = QPainterPath()
    path.moveTo(6.5, 6.8)
    path.lineTo(7.4, 19.2)
    path.lineTo(16.6, 19.2)
    path.lineTo(17.5, 6.8)
    p.drawPath(path)
    p.drawLine(QPointF(10.0, 10.2), QPointF(10.3, 16.2))
    p.drawLine(QPointF(14.0, 10.2), QPointF(13.7, 16.2))


def _draw_download(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    p.drawLine(QPointF(12.0, 4.0), QPointF(12.0, 14.8))
    p.drawLine(QPointF(8.0, 11.2), QPointF(12.0, 15.2))
    p.drawLine(QPointF(16.0, 11.2), QPointF(12.0, 15.2))
    path = QPainterPath()
    path.moveTo(4.5, 15.5)
    path.lineTo(4.5, 19.2)
    path.lineTo(19.5, 19.2)
    path.lineTo(19.5, 15.5)
    p.drawPath(path)


def _draw_wizard(p: QPainter, c: QColor, sw: float) -> None:
    # Tactical setup / compass-wand icon (clean geometric wand + 4-point spark)
    p.setPen(_make_pen(c, sw))
    p.drawLine(QPointF(4.5, 19.5), QPointF(15.2, 8.8))
    p.drawLine(QPointF(12.2, 11.8), QPointF(14.0, 13.6))
    # Crisp 4-point star at tip
    cx, cy = 17.5, 6.5
    p.drawLine(QPointF(cx, cy - 3.0), QPointF(cx, cy + 3.0))
    p.drawLine(QPointF(cx - 3.0, cy), QPointF(cx + 3.0, cy))
    # Small secondary spark
    p.drawLine(QPointF(7.5, 6.0), QPointF(7.5, 8.6))
    p.drawLine(QPointF(6.2, 7.3), QPointF(8.8, 7.3))


def _draw_eye(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    path = QPainterPath()
    path.moveTo(3.2, 12.0)
    path.cubicTo(6.5, 6.5, 17.5, 6.5, 20.8, 12.0)
    path.cubicTo(17.5, 17.5, 6.5, 17.5, 3.2, 12.0)
    p.drawPath(path)
    p.drawEllipse(QPointF(12.0, 12.0), 2.7, 2.7)


def _draw_lock(p: QPainter, c: QColor, sw: float) -> None:
    p.setPen(_make_pen(c, sw))
    p.drawRoundedRect(QRectF(5.5, 10.5, 13.0, 9.2), 1.8, 1.8)
    path = QPainterPath()
    path.moveTo(8.5, 10.5)
    path.lineTo(8.5, 7.8)
    path.arcTo(QRectF(8.5, 4.3, 7.0, 7.0), 180, -180)
    path.lineTo(15.5, 10.5)
    p.drawPath(path)
    p.setBrush(c)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(12.0, 15.0), 1.3, 1.3)


_DRAWERS: dict[str, Callable[[QPainter, QColor, float], None]] = {
    "snowflake": _draw_snowflake,
    "shield": _draw_shield,
    "refresh": _draw_refresh,
    "bug": _draw_bug,
    "map": _draw_map,
    "crosshair": _draw_crosshair,
    "play": _draw_play,
    "pause": _draw_pause,
    "reset": _draw_reset,
    "theme": _draw_theme,
    "settings": _draw_settings,
    "check": _draw_check,
    "warning": _draw_warning,
    "sliders": _draw_sliders,
    "trash": _draw_trash,
    "download": _draw_download,
    "wizard": _draw_wizard,
    "eye": _draw_eye,
    "lock": _draw_lock,
}


def get_pixmap(
    name: str,
    size: int = 16,
    color: str = DEFAULT_ICON_COLOR,
    stroke_width: float = 1.5,
) -> QPixmap:
    """Render a crisp 2x-supersampled procedural vector icon into a QPixmap."""
    key_name = str(name).strip().lower()
    if key_name not in _DRAWERS:
        raise ValueError(f"Unknown tactical icon name: {name!r}. Supported: {', '.join(ICON_NAMES)}")

    px_size = max(12, min(64, int(size)))
    col_str = str(color or DEFAULT_ICON_COLOR)
    sw = max(0.8, min(3.0, float(stroke_width)))
    cache_key = (key_name, px_size, col_str, round(sw, 2))
    cached = _PIXMAP_CACHE.get(cache_key)
    if cached is not None:
        return cached

    dpr = 2.0
    pix = QPixmap(int(round(px_size * dpr)), int(round(px_size * dpr)))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    # Draw in a normalized 24x24 virtual coordinate space
    scale = px_size / 24.0
    painter.scale(scale, scale)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _DRAWERS[key_name](painter, QColor(col_str), sw * (24.0 / max(16.0, float(px_size))))
    painter.end()

    _PIXMAP_CACHE[cache_key] = pix
    return pix


def get_icon(
    name: str,
    size: int = 16,
    color: str = DEFAULT_ICON_COLOR,
    stroke_width: float = 1.5,
) -> QIcon:
    """Return a QIcon containing both 16px and requested-size procedural vector pixmaps."""
    icon = QIcon()
    icon.addPixmap(get_pixmap(name, size=size, color=color, stroke_width=stroke_width))
    if size != 20:
        icon.addPixmap(get_pixmap(name, size=20, color=color, stroke_width=stroke_width))
    return icon


def clear_icon_cache() -> None:
    """Clear cached icon pixmaps (mainly for tests)."""
    _PIXMAP_CACHE.clear()

"""Interactive full-screen drag-box calibrator with live 5x6 grid preview."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from config import GridCalibration
from ui.win32_utils import get_client_origin_physical
from vision.grid_detector import DEFAULT_GAP_RATIO, compute_cell_rects


def logical_rect_to_physical_calibration(
    rect: QRect,
    win_origin_phys: tuple[int, int],
    dpr: float,
) -> GridCalibration:
    """Convert widget-local logical selection `rect` into Win32 physical screen pixels.

    Uses the window's physical top-left origin (`ClientToScreen(hwnd, (0, 0))`) so that
    mixed-DPI multi-monitor setups and negative monitor coordinates map with 0-pixel drift.
    """
    scale = max(1.0, float(dpr))
    ox, oy = win_origin_phys
    phys_x = ox + int(round(rect.x() * scale))
    phys_y = oy + int(round(rect.y() * scale))
    phys_w = int(round(rect.width() * scale))
    phys_h = int(round(rect.height() * scale))
    return GridCalibration(
        x=phys_x,
        y=phys_y,
        w=phys_w,
        h=phys_h,
        gap_x_ratio=DEFAULT_GAP_RATIO,
        gap_y_ratio=DEFAULT_GAP_RATIO,
    )


class GridCalibratorOverlay(QWidget):
    """Drag a box from top-left outer corner of (1,1) to bottom-right outer corner of (5,6)."""

    calibrated = Signal(object)  # emits GridCalibration in physical screen pixels
    auto_detect_requested = Signal()
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._dragging = False
        self._active = False
        self._start_pt = QPoint()
        self._end_pt = QPoint()

    def start(self) -> None:
        # Open on whichever monitor currently holds the mouse cursor (supports multi-monitor!)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self._dragging = False
        self._active = True
        self._start_pt = QPoint()
        self._end_pt = QPoint()
        self.show()
        self.raise_()
        self.activateWindow()

    def _dpr(self) -> float:
        screen = self.screen() or QGuiApplication.primaryScreen()
        return max(1.0, float(screen.devicePixelRatio())) if screen else 1.0

    def _window_origin_physical(self) -> tuple[int, int]:
        origin = get_client_origin_physical(int(self.winId()))
        if origin is not None:
            return origin
        geo = self.geometry()
        dpr = self._dpr()
        return int(round(geo.x() * dpr)), int(round(geo.y() * dpr))

    def _current_rect_logical(self) -> QRect:
        return QRect(self._start_pt, self._end_pt).normalized()

    def _cancel(self) -> None:
        was_active = self._active
        self._active = False
        self._dragging = False
        self.hide()
        if was_active:
            self.cancelled.emit()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._active:
            self._active = False
            self._dragging = False
            self.cancelled.emit()
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_pt = event.position().toPoint()
            self._end_pt = self._start_pt
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self._cancel()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            self._end_pt = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._end_pt = event.position().toPoint()
            rect = self._current_rect_logical()
            dpr = self._dpr()
            origin_phys = self._window_origin_physical()
            cal = logical_rect_to_physical_calibration(rect, origin_phys, dpr)
            if cal.w >= 120 and cal.h >= 100:
                self._active = False
                self.hide()
                self.calibrated.emit(cal)
            else:
                self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif event.key() in (Qt.Key.Key_A, Qt.Key.Key_F):
            self._active = False
            self._dragging = False
            self.hide()
            self.auto_detect_requested.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Dark semi-transparent backdrop
        painter.fillRect(self.rect(), QColor(6, 10, 22, 125))

        # Top instruction banner
        banner_w = min(820, max(240, self.width() - 40))
        banner_rect = QRectF((self.width() - banner_w) / 2.0, 22.0, banner_w, 54.0)
        painter.setPen(QPen(QColor(45, 224, 245, 220), 1.8))
        painter.setBrush(QColor(12, 18, 36, 232))
        painter.drawRoundedRect(banner_rect, 10.0, 10.0)

        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        painter.setPen(QColor(238, 246, 255))
        painter.drawText(
            banner_rect,
            Qt.AlignmentFlag.AlignCenter,
            "Выдели мышкой всю сетку 5×6 (от внешнего левого верхнего угла до правого нижнего)\n"
            "[A] Автоопределение сетки   ·   [Esc] или ПКМ — отмена",
        )

        # Live 5x6 wireframe preview while dragging
        if self._dragging or (not self._start_pt.isNull() and not self._end_pt.isNull()):
            rect = self._current_rect_logical()
            if rect.width() > 20 and rect.height() > 20:
                # Clear cutout so user sees exact game cells underneath
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                painter.fillRect(rect, Qt.GlobalColor.transparent)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

                painter.setPen(QPen(QColor(36, 245, 165), 2.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect)

                preview_cal = GridCalibration(
                    x=rect.x(),
                    y=rect.y(),
                    w=rect.width(),
                    h=rect.height(),
                    gap_x_ratio=DEFAULT_GAP_RATIO,
                    gap_y_ratio=DEFAULT_GAP_RATIO,
                )
                cell_rects = compute_cell_rects(preview_cal)
                painter.setPen(QPen(QColor(45, 224, 245, 200), 1.4))
                for cx0, cy0, cx1, cy1 in cell_rects:
                    painter.drawRect(QRectF(cx0, cy0, cx1 - cx0, cy1 - cy0))

                dpr = self._dpr()
                pw = int(round(rect.width() * dpr))
                ph = int(round(rect.height() * dpr))
                dpi_suffix = f" @{int(round(dpr * 100))}%" if abs(dpr - 1.0) > 1e-3 else ""
                info_text = f"{pw} × {ph} px (5×6){dpi_suffix}"
                painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                painter.setPen(QColor(36, 245, 165))
                painter.drawText(rect.x(), max(90, rect.y() - 8), info_text)

        painter.end()

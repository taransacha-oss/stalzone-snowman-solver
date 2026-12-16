"""Transparent click-through Tactical HUD overlay rendered directly over the 5x6 grid."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import QWidget

from config import GridCalibration
from solver.models import NUM_CELLS, BoardState, SolverResult
from ui.win32_utils import (
    OVERLAY_CHROMA_RGB,
    WDA_EXCLUDEFROMCAPTURE,
    apply_overlay_window_flags,
    get_monitor_rect_for_point,
    get_window_display_affinity,
    update_overlay_alpha,
)
from vision.grid_detector import compute_cell_rects

HEADER_PAD_LOGICAL = 52  # Logical pixels reserved above grid for the compact status bar
SIDE_PAD_LOGICAL = 18
# Legacy aliases (at 100% DPI logical == physical)
HEADER_PAD_PX = HEADER_PAD_LOGICAL
SIDE_PAD_PX = SIDE_PAD_LOGICAL
CHROMA_COLOR = QColor(*OVERLAY_CHROMA_RGB)

# Restrained Tactical PDA HUD palette (all 100% opaque to keep zero AA chroma fringe)
HUD_GOLD_PRIMARY = QColor(245, 185, 66)  # #f5b942 - #1 best move & legendaries
HUD_GOLD_OUTER = QColor(217, 154, 43)    # #d99a2b
HUD_STEEL_PRIMARY = QColor(77, 136, 196) # #4d88c4 - active status / scan / #2
HUD_STEEL_BRIGHT = QColor(116, 174, 232) # #74aee8 - high-contrast steel text
HUD_OK_GREEN = QColor(60, 163, 116)      # #3ca374 - completed board
HUD_WARN_RED = QColor(200, 75, 75)       # #c84b4b - conflict warning


def compute_overlay_geometry(
    cal: GridCalibration,
    mon_phys_rect: tuple[int, int, int, int],
    scr_log_origin: tuple[int, int],
    dpr: float,
) -> tuple[int, int, int, int, float, float]:
    """Compute Qt logical window geometry `(lx, ly, lw, lh)` and exact physical widget origin
    `(origin_phys_x, origin_phys_y)` for an overlay covering `cal` plus DPI-scaled pill padding.

    Supports arbitrary Windows DPI scales (1.0 / 1.25 / 1.5 / 2.0) and negative multi-monitor
    coordinates cleanly without clipping the header bar or drifting cell alignment.
    """
    scale = max(1.0, float(dpr))
    mon_x, mon_y, _mon_w, _mon_h = mon_phys_rect
    scr_x, scr_y = scr_log_origin

    side_pad_phys = int(round(SIDE_PAD_LOGICAL * scale))
    header_pad_phys = int(round(HEADER_PAD_LOGICAL * scale))

    phys_x = max(mon_x, cal.x - side_pad_phys)
    phys_y = max(mon_y, cal.y - header_pad_phys)
    phys_right = cal.x + cal.w + side_pad_phys
    phys_bottom = cal.y + cal.h + side_pad_phys

    rel_left = math.floor((phys_x - mon_x) / scale)
    rel_top = math.floor((phys_y - mon_y) / scale)
    rel_right = math.ceil((phys_right - mon_x) / scale)
    rel_bottom = math.ceil((phys_bottom - mon_y) / scale)

    lx = scr_x + rel_left
    ly = scr_y + rel_top
    lw = max(1, rel_right - rel_left)
    lh = max(1, rel_bottom - rel_top)

    origin_phys_x = mon_x + rel_left * scale
    origin_phys_y = mon_y + rel_top * scale
    return lx, ly, lw, lh, origin_phys_x, origin_phys_y


class LotteryOverlay(QWidget):
    """Always-on-top, click-through, capture-excluded overlay drawn over the lottery grid."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        # CRITICAL: NEVER enable WA_TranslucentBackground here; Win32 LWA_COLORKEY is used
        # so SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) succeeds cleanly on Windows 10/11.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self._win32_applied = False
        self.capture_excluded = False

        # Display state
        self._calibration: GridCalibration | None = None
        self._board: BoardState = BoardState()
        self._result: SolverResult | None = None
        self._minimal_mode: bool = False
        self._show_runner_up: bool = True
        self._show_zero_markers: bool = True
        self._overlay_opacity: float = 0.94
        self._game_mode: str = "snowman"
        self._conflict_warning: bool = False
        self._hotkeys_hint: str = "[F7] Мини  [F8] Скрыть  [F9] Сетка  [F10] Меню"
        self._enabled: bool = True
        self._lottery_visible: bool = False
        self._theme: str = "winter"

        # Cached physical origin & DPR matching current window geometry
        self._origin_phys_x: float = 0.0
        self._origin_phys_y: float = 0.0
        self._geom_dpr: float = 1.0

        # Smooth pulse animation timer (~25 FPS only while actually shown)
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(40)
        self._pulse_timer.timeout.connect(self.update)

    def _apply_win32_flags(self) -> None:
        hwnd = int(self.winId())
        ex_ok, cap_ok = apply_overlay_window_flags(hwnd, opacity=self._overlay_opacity)
        self.capture_excluded = cap_ok or (get_window_display_affinity(hwnd) == WDA_EXCLUDEFROMCAPTURE)
        self._win32_applied = ex_ok or cap_ok

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # Always re-apply Win32 flags on show so hide()->show() or screen transitions
        # never lose LWA_COLORKEY | LWA_ALPHA, WS_EX_TRANSPARENT, or WDA_EXCLUDEFROMCAPTURE.
        self._apply_win32_flags()
        if not self._pulse_timer.isActive():
            self._pulse_timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._pulse_timer.isActive():
            self._pulse_timer.stop()

    def _resolve_screen_mapping(self, cal: GridCalibration) -> tuple[tuple[int, int, int, int], tuple[int, int], float]:
        cx = cal.x + cal.w // 2
        cy = cal.y + cal.h // 2
        mon_x, mon_y, mon_w, mon_h = get_monitor_rect_for_point(cx, cy)

        matched_screen = None
        for scr in QGuiApplication.screens():
            geo = scr.geometry()
            sdpr = max(1.0, float(scr.devicePixelRatio()))
            size_match = (
                abs(round(geo.width() * sdpr) - mon_w) <= 4
                and abs(round(geo.height() * sdpr) - mon_h) <= 4
            )
            origin_match = (
                (abs(geo.x() - mon_x) <= 4 and abs(geo.y() - mon_y) <= 4)
                or (abs(round(geo.x() * sdpr) - mon_x) <= 4 and abs(round(geo.y() * sdpr) - mon_y) <= 4)
            )
            if size_match and origin_match:
                matched_screen = scr
                break

        if matched_screen is None:
            matched_screen = self.screen() or QGuiApplication.primaryScreen()

        if matched_screen is not None:
            geo = matched_screen.geometry()
            dpr = max(1.0, float(matched_screen.devicePixelRatio()))
            return (mon_x, mon_y, mon_w, mon_h), (geo.x(), geo.y()), dpr
        return (mon_x, mon_y, mon_w, mon_h), (mon_x, mon_y), 1.0

    def _dpr(self) -> float:
        screen = self.screen() or QGuiApplication.primaryScreen()
        return max(1.0, float(screen.devicePixelRatio())) if screen else 1.0

    def configure(
        self,
        minimal_mode: bool,
        show_runner_up: bool,
        show_zero_markers: bool,
        opacity: float,
        hotkeys: dict[str, str],
    ) -> None:
        self._minimal_mode = minimal_mode
        self._show_runner_up = show_runner_up
        self._show_zero_markers = show_zero_markers
        self._overlay_opacity = max(0.35, min(1.0, float(opacity)))
        if self._win32_applied or self.isVisible():
            hwnd = int(self.winId())
            if not update_overlay_alpha(hwnd, self._overlay_opacity):
                self._apply_win32_flags()
            elif get_window_display_affinity(hwnd) != WDA_EXCLUDEFROMCAPTURE:
                self._apply_win32_flags()
        f7 = hotkeys.get("toggle_minimal", "F7")
        f8 = hotkeys.get("toggle_overlay", "F8")
        f9 = hotkeys.get("calibrate", "F9")
        f10 = hotkeys.get("toggle_panel", "F10")
        self._hotkeys_hint = f"[{f7}] Мини  [{f8}] Скрыть  [{f9}] Сетка  [{f10}] Меню"
        self.update()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._sync_visibility()

    def set_game_mode(self, mode: str) -> None:
        self._game_mode = mode
        self.update()

    def set_theme(self, theme_name: str) -> None:
        self._theme = "dark" if str(theme_name).strip().lower() == "dark" else "winter"
        self.update()

    def update_state(
        self,
        calibration: GridCalibration | None,
        board: BoardState,
        result: SolverResult | None,
        lottery_visible: bool,
        conflict_warning: bool = False,
    ) -> None:
        self._calibration = calibration
        self._board = board
        self._result = result
        self._lottery_visible = lottery_visible
        self._conflict_warning = conflict_warning

        if calibration is not None:
            self._sync_geometry(calibration)

        self._sync_visibility()
        if self.isVisible():
            self.update()

    def _sync_geometry(self, cal: GridCalibration) -> None:
        mon_phys, scr_log_origin, dpr = self._resolve_screen_mapping(cal)
        lx, ly, lw, lh, origin_phys_x, origin_phys_y = compute_overlay_geometry(
            cal, mon_phys, scr_log_origin, dpr
        )
        self._origin_phys_x = origin_phys_x
        self._origin_phys_y = origin_phys_y
        self._geom_dpr = dpr

        g = self.geometry()
        if g.x() != lx or g.y() != ly or g.width() != lw or g.height() != lh:
            self.setGeometry(lx, ly, lw, lh)
            if self.isVisible():
                hwnd = int(self.winId())
                if get_window_display_affinity(hwnd) != WDA_EXCLUDEFROMCAPTURE:
                    self._apply_win32_flags()

    def _sync_visibility(self) -> None:
        should_show = self._enabled and self._lottery_visible and (self._calibration is not None)
        if should_show and not self.isVisible():
            self.show()
        elif not should_show and self.isVisible():
            self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        # Fill entire surface with chroma-key color (100% transparent & click-through on Win32)
        painter.fillRect(self.rect(), CHROMA_COLOR)
        if self._calibration is None:
            painter.end()
            return

        # Keep shape anti-aliasing OFF so strokes/edges never blend with CHROMA_COLOR(1,2,3)
        # and create dark halos; text is only painted inside opaque pills/badges.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        dpr = self._geom_dpr if self._geom_dpr > 0 else self._dpr()
        cal = self._calibration
        origin_phys_x = self._origin_phys_x
        origin_phys_y = self._origin_phys_y

        rects_phys = compute_cell_rects(cal, origin_x=0, origin_y=0)
        rects = [
            QRectF(
                (x0 - origin_phys_x) / dpr,
                (y0 - origin_phys_y) / dpr,
                (x1 - x0) / dpr,
                (y1 - y0) / dpr,
            )
            for (x0, y0, x1, y1) in rects_phys
        ]

        res = self._result
        phase = 0.5 + 0.5 * math.sin(time.monotonic() * 5.0)  # calm 0..1 pulse

        # 1. Draw compact floating tactical status bar above grid
        if (not self._minimal_mode) or self._conflict_warning or (res and res.remaining_legendaries == 0):
            grid_left = (cal.x - origin_phys_x) / dpr
            grid_top = (cal.y - origin_phys_y) / dpr
            grid_w = cal.w / dpr
            self._draw_status_pill(painter, grid_left, grid_top, grid_w, res)

        if res is None or not res.consistent:
            painter.end()
            return

        best_idx = res.best_move.index if res.best_move else -1
        runner_idx = (
            res.runner_up.index
            if (
                self._show_runner_up
                and not self._minimal_mode
                and res.runner_up is not None
                and res.best_move is not None
                and not res.best_move.is_guaranteed
                and (res.runner_up.expected_remaining_clicks - res.best_move.expected_remaining_clicks) <= 0.35
            )
            else -1
        )

        # 2. Draw cell annotations on unopened cells
        for idx in range(NUM_CELLS):
            if self._board.cells[idx].opened:
                continue

            rect = rects[idx]
            prob = res.probs[idx]
            is_best = idx == best_idx
            is_runner = idx == runner_idx
            is_guaranteed = prob >= 1.0 - 1e-6
            is_zero = prob <= 1e-6

            if is_best and res.best_move is not None:
                self._draw_best_cell(painter, rect, res.best_move, phase)
            elif is_guaranteed:
                self._draw_guaranteed_cell(painter, rect)
            elif is_runner and res.runner_up is not None:
                self._draw_runner_up_cell(painter, rect, res.runner_up.prob_yellow)
            elif not self._minimal_mode:
                if is_zero:
                    if self._show_zero_markers:
                        self._draw_zero_cell(painter, rect)
                else:
                    self._draw_prob_cell(painter, rect, prob)

        painter.end()

    def _draw_status_pill(
        self,
        painter: QPainter,
        grid_left: float,
        grid_top: float,
        grid_w: float,
        res: SolverResult | None,
    ) -> None:
        pill_h = 34.0
        pill_y = max(4.0, grid_top - pill_h - 8.0)
        pill_rect = QRectF(round(grid_left), round(pill_y), round(grid_w), pill_h)

        # All colors directly touching CHROMA_COLOR MUST be 100% opaque (alpha=255)
        mode_tag = "Турбовик ×10" if self._game_mode == "turbovik" else "Снеговик ×1"
        cost_mult = 10 if self._game_mode == "turbovik" else 1

        if self._conflict_warning or (res is not None and not res.consistent):
            accent = HUD_WARN_RED
            left_text = "НЕСОГЛАСОВАНО — убери курсор или [F10] Ручная правка / [F6] Сброс"
            right_text = mode_tag
        elif res is not None and res.remaining_legendaries == 0:
            accent = HUD_OK_GREEN
            clicks = self._board.opened_count
            left_text = f"ВСЕ 4 КЕЙСА НАЙДЕНЫ  ·  {mode_tag}"
            right_text = "Жду новую карту..." if clicks >= 28 else f"Ходов: {clicks} ({clicks * cost_mult} уг.)"
        elif res is not None:
            accent = HUD_STEEL_PRIMARY
            exp_rem = res.expected_remaining_clicks
            exp_coals = exp_rem * cost_mult
            left_text = (
                f"Кейсы: {res.found_legendaries}/4  ·  "
                f"Ходов: {self._board.opened_count}  ·  "
                f"Прогноз: ~{exp_rem:.1f} ({exp_coals:.0f} уг.)  ·  {mode_tag}"
            )
            right_text = self._hotkeys_hint
        else:
            accent = HUD_STEEL_PRIMARY
            left_text = f"Ожидание поля...  ·  {mode_tag}"
            right_text = self._hotkeys_hint

        # Crisp opaque matte dark-steel status bar (zero AA fringe against chroma-key)
        pill_bg = QColor(20, 25, 35) if self._theme == "winter" else QColor(24, 28, 36)
        painter.setBrush(pill_bg)
        painter.setPen(QPen(accent, 2.0))
        painter.drawRect(pill_rect)

        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        fm_l = QFontMetrics(font)
        font_r = QFont("Segoe UI", 8)
        fm_r = QFontMetrics(font_r)

        left_w = fm_l.horizontalAdvance(left_text)
        right_w = fm_r.horizontalAdvance(right_text)
        show_right = (left_w + right_w + 36) < grid_w

        avail_left = int(max(40.0, grid_w - 24.0 - (right_w + 16.0 if show_right else 0.0)))
        elided_left = fm_l.elidedText(left_text, Qt.TextElideMode.ElideRight, avail_left)

        painter.setFont(font)
        painter.setPen(QColor(230, 236, 245))
        painter.drawText(
            pill_rect.adjusted(12, 0, -12, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_left,
        )

        if show_right:
            painter.setFont(font_r)
            painter.setPen(QColor(133, 146, 166))
            painter.drawText(
                pill_rect.adjusted(12, 0, -12, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                right_text,
            )

    def _draw_best_cell(self, painter: QPainter, rect: QRectF, move, phase: float) -> None:
        if move.is_guaranteed:
            primary = HUD_GOLD_PRIMARY
            outer_col = HUD_GOLD_OUTER
            label = "100% КЕЙС"
            text_color = QColor(13, 17, 23)
        elif move.is_probe:
            primary = HUD_STEEL_BRIGHT
            outer_col = HUD_STEEL_PRIMARY
            label = "#1 СКАН"
            text_color = QColor(13, 17, 23)
        else:
            primary = HUD_GOLD_PRIMARY
            outer_col = HUD_GOLD_OUTER
            label = f"#1 · {int(round(move.prob_yellow * 100))}%"
            text_color = QColor(13, 17, 23)

        # Calm pulsing outer frame (keeps cell interior 100% pure chroma-transparent!)
        expand = 2.0 + 2.0 * phase
        outer_rect = rect.adjusted(-expand, -expand, expand, expand)
        painter.setPen(QPen(outer_col, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(outer_rect)

        # Crisp main border right around the cell
        painter.setPen(QPen(primary, 3.0))
        painter.drawRect(rect.adjusted(-1.0, -1.0, 1.0, 1.0))

        # Top tactical badge (compact font on narrow cells so text never overflows)
        pt_size = 8 if rect.width() < 78 else 9
        font = QFont("Segoe UI", pt_size, QFont.Weight.Bold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = min(rect.width() + 10.0, fm.horizontalAdvance(label) + 14.0)
        th = fm.height() + 5.0
        bx = max(2.0, min(self.width() - tw - 2.0, rect.center().x() - tw / 2.0))
        by = rect.top() + 5.0
        badge_rect = QRectF(round(bx), round(by), round(tw), round(th))

        painter.fillRect(badge_rect, primary)
        painter.setPen(text_color)
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, label)

    def _draw_guaranteed_cell(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(QPen(HUD_GOLD_PRIMARY, 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect.adjusted(1, 1, -1, -1))
        self._draw_bottom_pill(painter, rect, "100%", HUD_GOLD_PRIMARY, QColor(13, 17, 23), bold=True)

    def _draw_runner_up_cell(self, painter: QPainter, rect: QRectF, prob: float) -> None:
        pen = QPen(HUD_STEEL_PRIMARY, 2.0, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect.adjusted(2, 2, -2, -2))
        tag = f"#2 · {int(round(prob * 100))}%" if prob > 1e-6 else "#2 СКАН"
        self._draw_bottom_pill(painter, rect, tag, QColor(20, 28, 42), HUD_STEEL_BRIGHT, bold=True)

    def _draw_prob_cell(self, painter: QPainter, rect: QRectF, prob: float) -> None:
        pct = int(round(prob * 100))
        if prob >= 0.45:
            fg = QColor(245, 198, 96)
            bg = QColor(36, 28, 16)
        elif prob >= 0.22:
            fg = HUD_STEEL_BRIGHT
            bg = QColor(20, 29, 44)
        else:
            fg = QColor(196, 206, 222)
            bg = QColor(20, 25, 35)
        self._draw_bottom_pill(painter, rect, f"{pct}%", bg, fg, bold=(prob >= 0.35))

    def _draw_zero_cell(self, painter: QPainter, rect: QRectF) -> None:
        # Clean muted 'x' marker in the center (keeps interior transparent!)
        pen = QPen(QColor(110, 122, 142), 2.0)
        painter.setPen(pen)
        cx, cy = rect.center().x(), rect.center().y()
        d = min(rect.width(), rect.height()) * 0.13
        painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
        painter.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))

    def _draw_bottom_pill(
        self,
        painter: QPainter,
        rect: QRectF,
        text: str,
        bg_color: QColor,
        fg_color: QColor,
        bold: bool = False,
    ) -> None:
        pt_size = 7 if rect.width() < 72 else 8
        font = QFont("Segoe UI", pt_size, QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = min(rect.width() + 6.0, fm.horizontalAdvance(text) + 10.0)
        th = fm.height() + 3.0
        bx = max(2.0, min(self.width() - tw - 2.0, rect.center().x() - tw / 2.0))
        by = rect.bottom() - th - 5.0
        pill = QRectF(round(bx), round(by), round(tw), round(th))
        painter.fillRect(pill, bg_color)
        painter.setPen(fg_color)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

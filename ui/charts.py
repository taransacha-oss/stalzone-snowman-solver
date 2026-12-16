"""100% native QPainter tactical vector analytics charts (zero matplotlib dependency).

- ClicksHistogramWidget: Player clicks-per-card histogram (4..24+) overlaid with
  the theoretical Optimal Solver distribution curve (~11.35 mean) and average marker.
- RollingTrendWidget: Recent 50 cards scatter/line chart + 10-card rolling
  average curve + dashed reference lines for Ideal Solver (11.35) and Random (24.8).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from ui.themes import THEME_WINTER, get_theme_palette, normalize_theme_name

# Empirical PMF of the Optimal Snowman Solver on 5x6 (4 legendaries), mean ~ 11.35 clicks.
# Keys 4..24 (24 represents 24+ bin). Sums to 1.0.
OPTIMAL_SOLVER_PMF: dict[int, float] = {
    4: 0.001,
    5: 0.003,
    6: 0.008,
    7: 0.020,
    8: 0.045,
    9: 0.088,
    10: 0.145,
    11: 0.195,
    12: 0.190,
    13: 0.135,
    14: 0.082,
    15: 0.045,
    16: 0.023,
    17: 0.011,
    18: 0.005,
    19: 0.002,
    20: 0.001,
    21: 0.0005,
    22: 0.0003,
    23: 0.0001,
    24: 0.0001,
}

IDEAL_SOLVER_MEAN = 11.35
RANDOM_SOLVER_MEAN = 24.80


class ClicksHistogramWidget(QWidget):
    """Vector histogram of clicks per card (4..24+) overlaid with Optimal Solver curve."""

    def __init__(self, theme_name: str = THEME_WINTER, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = normalize_theme_name(theme_name)
        self._histogram: dict[int, int] = {}
        self._avg_clicks: float = 0.0
        self.setMinimumSize(320, 175)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme_name(theme_name)
        self.update()

    def set_data(self, histogram: dict[int, int], avg_clicks: float = 0.0) -> None:
        self._histogram = {int(k): max(0, int(v)) for k, v in (histogram or {}).items() if int(v) > 0}
        self._avg_clicks = float(avg_clicks) if math.isfinite(avg_clicks) else 0.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = get_theme_palette(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(p["chart_bg"]))
        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawRoundedRect(rect, 3.0, 3.0)

        # Title
        title_font = QFont("Segoe UI", 8.8, QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(p["text_primary"]))
        painter.drawText(
            QRectF(12, 6, rect.width() - 24, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "Распределение ходов за карту (4..24+)",
        )

        # Plot area
        pad_l, pad_t, pad_r, pad_b = 34.0, 32.0, 14.0, 28.0
        plot = QRectF(
            pad_l,
            pad_t,
            max(40.0, rect.width() - pad_l - pad_r),
            max(40.0, rect.height() - pad_t - pad_b),
        )

        bins = list(range(4, 25))
        counts = [0] * len(bins)
        total_cards = 0
        for k, v in self._histogram.items():
            if v <= 0:
                continue
            bk = max(4, min(24, k))
            counts[bk - 4] += v
            total_cards += v

        # Subtle horizontal gridlines
        grid_pen = QPen(QColor(p["chart_grid"]), 1.0, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        for frac in (0.25, 0.5, 0.75, 1.0):
            gy = plot.bottom() - frac * plot.height()
            painter.drawLine(QPointF(plot.left(), gy), QPointF(plot.right(), gy))

        # Crisp axes
        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))
        painter.drawLine(QPointF(plot.left(), plot.top()), QPointF(plot.left(), plot.bottom()))

        if total_cards == 0:
            self._draw_optimal_curve(
                painter,
                plot,
                bins,
                scale_total=1.0,
                y_max=max(OPTIMAL_SOLVER_PMF.values()) * 1.25,
                p=p,
                alpha=105,
            )
            painter.setFont(QFont("Segoe UI", 8.8))
            painter.setPen(QColor(p["text_muted"]))
            painter.drawText(
                plot,
                Qt.AlignmentFlag.AlignCenter,
                "Нет закрытых карт — распределение появится после 1-й карты",
            )
            painter.end()
            return

        max_bar = max(counts)
        max_opt = max(OPTIMAL_SOLVER_PMF.get(b, 0.0) * total_cards for b in bins)
        y_max = max(2.0, max(float(max_bar), max_opt) * 1.18)

        mono_font = QFont("Consolas", 7.8)
        painter.setFont(mono_font)
        painter.setPen(QColor(p["text_muted"]))
        for frac in (0.0, 0.5, 1.0):
            val = int(round(y_max * frac))
            gy = plot.bottom() - frac * plot.height()
            painter.drawText(
                QRectF(2, gy - 7, pad_l - 6, 14),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                str(val),
            )

        # Flat matte bars (clean tactical colors, no flashy gradients)
        n_bins = len(bins)
        step_w = plot.width() / n_bins
        bar_w = max(4.0, step_w * 0.68)

        for i, b in enumerate(bins):
            cnt = counts[i]
            cx = plot.left() + (i + 0.5) * step_w
            if cnt > 0:
                bh = (cnt / y_max) * plot.height()
                bar_rect = QRectF(cx - bar_w / 2.0, plot.bottom() - bh, bar_w, bh)
                if b <= 11:
                    bar_col = QColor(p["accent_emerald"])
                elif b <= 14:
                    bar_col = QColor(p["accent_blue"])
                else:
                    bar_col = QColor(p["accent_gold"])
                bar_col.setAlpha(215)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bar_col)
                painter.drawRoundedRect(bar_rect, 1.5, 1.5)

                if bh >= 10:
                    painter.setFont(mono_font)
                    painter.setPen(QColor(p["text_primary"]))
                    painter.drawText(
                        QRectF(cx - step_w * 0.6, bar_rect.top() - 14, step_w * 1.2, 13),
                        Qt.AlignmentFlag.AlignCenter,
                        str(cnt),
                    )

            if b % 2 == 0 or b == 24:
                lbl = "24+" if b == 24 else str(b)
                painter.setFont(mono_font)
                painter.setPen(QColor(p["text_secondary"]))
                painter.drawText(
                    QRectF(cx - step_w, plot.bottom() + 4, step_w * 2.0, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    lbl,
                )

        # Optimal solver theoretical curve
        self._draw_optimal_curve(
            painter, plot, bins, scale_total=float(total_cards), y_max=y_max, p=p, alpha=225
        )

        # Vertical dashed average marker
        if 4.0 <= self._avg_clicks <= 24.5:
            avg_clamped = max(4.0, min(24.0, self._avg_clicks))
            avg_x = plot.left() + ((avg_clamped - 4.0) + 0.5) * step_w
            avg_col = QColor(p["accent_emerald"])
            painter.setPen(QPen(avg_col, 1.4, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(avg_x, plot.top() + 2), QPointF(avg_x, plot.bottom()))

            avg_lbl = f"Ср. {self._avg_clicks:.2f}"
            fm = QFontMetrics(mono_font)
            tw = fm.horizontalAdvance(avg_lbl) + 10
            bx = max(plot.left() + 2, min(plot.right() - tw - 2, avg_x - tw / 2.0))
            badge = QRectF(bx, plot.top() + 2, tw, 15)
            painter.setBrush(QColor(p["bg_card"]))
            painter.setPen(QPen(avg_col, 1.0))
            painter.drawRoundedRect(badge, 2.0, 2.0)
            painter.setFont(mono_font)
            painter.setPen(avg_col)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, avg_lbl)

        self._draw_legend(painter, rect, p)
        painter.end()

    def _draw_optimal_curve(
        self,
        painter: QPainter,
        plot: QRectF,
        bins: list[int],
        scale_total: float,
        y_max: float,
        p: dict[str, str],
        alpha: int = 220,
    ) -> None:
        step_w = plot.width() / len(bins)
        pts: list[QPointF] = []
        for i, b in enumerate(bins):
            cx = plot.left() + (i + 0.5) * step_w
            ey = OPTIMAL_SOLVER_PMF.get(b, 0.0) * scale_total
            py = plot.bottom() - min(1.0, ey / y_max) * plot.height()
            pts.append(QPointF(cx, py))
        if len(pts) < 2:
            return

        path = QPainterPath(pts[0])
        for i in range(1, len(pts)):
            mid_x = (pts[i - 1].x() + pts[i].x()) * 0.5
            path.cubicTo(QPointF(mid_x, pts[i - 1].y()), QPointF(mid_x, pts[i].y()), pts[i])

        gold = QColor(p["accent_gold"])
        main_col = QColor(gold.red(), gold.green(), gold.blue(), alpha)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(main_col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)

    def _draw_legend(self, painter: QPainter, rect: QRectF, p: dict[str, str]) -> None:
        font = QFont("Segoe UI", 7.6)
        painter.setFont(font)
        rx = rect.right() - 12.0
        y = 15.0

        lbl_opt = "Солвер (11.35)"
        fm = QFontMetrics(font)
        w_opt = fm.horizontalAdvance(lbl_opt)
        painter.setPen(QColor(p["text_secondary"]))
        painter.drawText(
            QRectF(rx - w_opt, y - 7, w_opt, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            lbl_opt,
        )
        painter.setPen(QPen(QColor(p["accent_gold"]), 2.0))
        painter.drawLine(QPointF(rx - w_opt - 18, y), QPointF(rx - w_opt - 5, y))

        rx = rx - w_opt - 26
        lbl_you = "Твои карты"
        w_you = fm.horizontalAdvance(lbl_you)
        painter.setPen(QColor(p["text_secondary"]))
        painter.drawText(
            QRectF(rx - w_you, y - 7, w_you, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            lbl_you,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["accent_blue"]))
        painter.drawRoundedRect(QRectF(rx - w_you - 14, y - 4, 8, 8), 1.5, 1.5)


class RollingTrendWidget(QWidget):
    """Vector trend chart: last 50 cards + 10-card rolling average + Ideal/Random reference lines."""

    def __init__(self, theme_name: str = THEME_WINTER, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = normalize_theme_name(theme_name)
        self._recent_clicks: list[int] = []
        self._rolling_avg: list[float] = []
        self.setMinimumSize(320, 175)

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme_name(theme_name)
        self.update()

    def set_data(self, recent_clicks: list[int], rolling_avg: list[float]) -> None:
        self._recent_clicks = [int(x) for x in (recent_clicks or [])][-50:]
        self._rolling_avg = [float(x) for x in (rolling_avg or [])][-50:]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = get_theme_palette(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(p["chart_bg"]))
        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawRoundedRect(rect, 3.0, 3.0)

        painter.setFont(QFont("Segoe UI", 8.8, QFont.Weight.DemiBold))
        painter.setPen(QColor(p["text_primary"]))
        painter.drawText(
            QRectF(12, 6, rect.width() - 24, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "Динамика последних 50 карт (скользящее 10)",
        )

        pad_l, pad_t, pad_r, pad_b = 34.0, 32.0, 14.0, 26.0
        plot = QRectF(
            pad_l,
            pad_t,
            max(40.0, rect.width() - pad_l - pad_r),
            max(40.0, rect.height() - pad_t - pad_b),
        )

        y_min = 4.0
        max_data = max(self._recent_clicks) if self._recent_clicks else 25
        y_max = float(max(26, min(30, max_data + 2)))

        def map_y(val: float) -> float:
            frac = max(0.0, min(1.0, (val - y_min) / (y_max - y_min)))
            return plot.bottom() - frac * plot.height()

        mono_font = QFont("Consolas", 7.8)
        painter.setFont(mono_font)
        for y_tick in (6, 12, 18, 24):
            gy = map_y(float(y_tick))
            painter.setPen(QPen(QColor(p["chart_grid"]), 1.0, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(plot.left(), gy), QPointF(plot.right(), gy))
            painter.setPen(QColor(p["text_muted"]))
            painter.drawText(
                QRectF(2, gy - 7, pad_l - 6, 14),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                str(y_tick),
            )

        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))
        painter.drawLine(QPointF(plot.left(), plot.top()), QPointF(plot.left(), plot.bottom()))

        # Reference lines: Ideal Solver (11.35) & Random (24.8)
        y_ideal = map_y(IDEAL_SOLVER_MEAN)
        gold = QColor(p["accent_gold"])
        painter.setPen(QPen(QColor(gold.red(), gold.green(), gold.blue(), 175), 1.2, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(plot.left(), y_ideal), QPointF(plot.right(), y_ideal))
        painter.setPen(gold)
        painter.drawText(QRectF(plot.left() + 4, y_ideal - 14, 140, 13), Qt.AlignmentFlag.AlignLeft, "Идеал 11.3")

        y_rand = map_y(RANDOM_SOLVER_MEAN)
        danger = QColor(p["accent_danger"])
        painter.setPen(QPen(QColor(danger.red(), danger.green(), danger.blue(), 155), 1.1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(plot.left(), y_rand), QPointF(plot.right(), y_rand))
        painter.setPen(danger)
        painter.drawText(QRectF(plot.left() + 4, y_rand - 14, 140, 13), Qt.AlignmentFlag.AlignLeft, "Рандом 24.8")

        n = len(self._recent_clicks)
        if n == 0:
            painter.setFont(QFont("Segoe UI", 8.8))
            painter.setPen(QColor(p["text_muted"]))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, "Тренд появится после первых завершённых карт")
            painter.end()
            return

        def map_x(i: int) -> float:
            if n == 1:
                return plot.center().x()
            return plot.left() + 8.0 + (i / (n - 1)) * max(1.0, plot.width() - 16.0)

        raw_pts = [QPointF(map_x(i), map_y(float(c))) for i, c in enumerate(self._recent_clicks)]
        if len(raw_pts) >= 2:
            raw_path = QPainterPath(raw_pts[0])
            for pt in raw_pts[1:]:
                raw_path.lineTo(pt)
            sec = QColor(p["text_secondary"])
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(sec.red(), sec.green(), sec.blue(), 75), 1.1))
            painter.drawPath(raw_path)

        # Rolling average curve (clean steel-blue without neon glow blur)
        if len(self._rolling_avg) == n and n >= 1:
            roll_pts = [QPointF(map_x(i), map_y(float(v))) for i, v in enumerate(self._rolling_avg)]
            if len(roll_pts) >= 2:
                rpath = QPainterPath(roll_pts[0])
                for i in range(1, len(roll_pts)):
                    mx = (roll_pts[i - 1].x() + roll_pts[i].x()) * 0.5
                    rpath.cubicTo(QPointF(mx, roll_pts[i - 1].y()), QPointF(mx, roll_pts[i].y()), roll_pts[i])
                blue = QColor(p["accent_blue"])
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(blue, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPath(rpath)

        # Scatter dots per card
        for i, clicks in enumerate(self._recent_clicks):
            pt = raw_pts[i]
            if clicks <= 11:
                dot_col = QColor(p["accent_emerald"])
            elif clicks <= 14:
                dot_col = QColor(p["accent_blue"])
            else:
                dot_col = QColor(p["accent_gold"])
            painter.setPen(QPen(QColor(p["chart_bg"]), 1.0))
            painter.setBrush(dot_col)
            painter.drawEllipse(pt, 3.0, 3.0)

        painter.setFont(mono_font)
        painter.setPen(QColor(p["text_secondary"]))
        painter.drawText(QRectF(plot.left(), plot.bottom() + 4, 60, 16), Qt.AlignmentFlag.AlignLeft, "#1")
        if n >= 3:
            painter.drawText(
                QRectF(plot.center().x() - 30, plot.bottom() + 4, 60, 16),
                Qt.AlignmentFlag.AlignCenter,
                f"#{n // 2}",
            )
        painter.drawText(QRectF(plot.right() - 60, plot.bottom() + 4, 60, 16), Qt.AlignmentFlag.AlignRight, f"#{n}")

        lbl_font = QFont("Segoe UI", 7.6)
        painter.setFont(lbl_font)
        fm = QFontMetrics(lbl_font)
        lbl = "Скольз. среднее (10)"
        w_lbl = fm.horizontalAdvance(lbl)
        rx = rect.right() - 12.0
        painter.setPen(QColor(p["text_secondary"]))
        painter.drawText(
            QRectF(rx - w_lbl, 8, w_lbl, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            lbl,
        )
        painter.setPen(QPen(QColor(p["accent_blue"]), 2.0))
        painter.drawLine(QPointF(rx - w_lbl - 18, 15), QPointF(rx - w_lbl - 5, 15))

        painter.end()

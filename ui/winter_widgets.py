"""Original procedural QPainter winter header banner and collapsible update banner.

100% original procedural vector art — zero external or third-party assets.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.themes import THEME_WINTER, get_theme_palette, normalize_theme_name
from version import APP_VERSION


def draw_vector_snowflake(
    painter: QPainter,
    cx: float,
    cy: float,
    radius: float,
    color: QColor,
    line_width: float = 1.2,
) -> None:
    """Draw a crisp 6-point procedural geometric snowflake centered at (cx, cy)."""
    painter.save()
    pen = QPen(color, line_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    branch_r = radius * 0.62
    twig_len = radius * 0.30

    for k in range(6):
        ang = math.radians(k * 60.0 - 90.0)
        dx = math.cos(ang)
        dy = math.sin(ang)
        # Main spoke
        painter.drawLine(QPointF(cx, cy), QPointF(cx + dx * radius, cy + dy * radius))

        # Two chevron twigs per spoke
        bx = cx + dx * branch_r
        by = cy + dy * branch_r
        for side in (-1.0, 1.0):
            tang = ang + side * math.radians(42.0)
            painter.drawLine(
                QPointF(bx, by),
                QPointF(bx + math.cos(tang) * twig_len, by + math.sin(tang) * twig_len),
            )

    # Small hex crystal center
    hex_r = radius * 0.22
    poly = QPolygonF(
        [
            QPointF(cx + math.cos(math.radians(i * 60.0)) * hex_r, cy + math.sin(math.radians(i * 60.0)) * hex_r)
            for i in range(6)
        ]
    )
    painter.drawPolygon(poly)
    painter.restore()


def draw_faceted_crystal(
    painter: QPainter,
    points: list[tuple[float, float]],
    fill: QColor,
    stroke: QColor,
) -> None:
    """Draw a translucent geometric ice crystal shard."""
    painter.save()
    poly = QPolygonF([QPointF(x, y) for x, y in points])
    painter.setBrush(fill)
    painter.setPen(QPen(stroke, 1.0))
    painter.drawPolygon(poly)
    painter.restore()


class WinterHeaderBanner(QWidget):
    """Procedural STALZONE Winter header (~68px) with crystals, snowflakes, status pill & quick actions."""

    theme_toggle_requested = Signal()
    safe_mode_toggled = Signal(bool)
    check_updates_requested = Signal()
    bug_report_requested = Signal()

    def __init__(
        self,
        version: str = APP_VERSION,
        theme_name: str = THEME_WINTER,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = normalize_theme_name(theme_name)
        self._version = version.lstrip("v")
        self._overlay_enabled = True
        self._safe_manual_mode = False
        self._lottery_visible = False

        self.setFixedHeight(68)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 8, 16, 8)
        root.setSpacing(10)

        # Left emblem spacer (painted directly in paintEvent for crisp vector art)
        emblem_spacer = QWidget(self)
        emblem_spacer.setFixedSize(40, 40)
        root.addWidget(emblem_spacer)

        # Title + subtitle/status stack
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        top_line = QHBoxLayout()
        top_line.setContentsMargins(0, 0, 0, 0)
        top_line.setSpacing(8)

        self.lbl_title = QLabel("STALZONE SNOWMAN SOLVER")
        self.lbl_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        top_line.addWidget(self.lbl_title)

        self.lbl_version = QLabel(f"v{self._version}")
        self.lbl_version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_line.addWidget(self.lbl_version)

        self.lbl_status_pill = QLabel("● Оверлей активен")
        self.lbl_status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_line.addWidget(self.lbl_status_pill)
        top_line.addStretch()

        self.lbl_subtitle = QLabel("Оптимальный байесовский калькулятор · 27 405 гипотез · Пассивный режим")
        self.lbl_subtitle.setFont(QFont("Segoe UI", 8.2))

        title_col.addLayout(top_line)
        title_col.addWidget(self.lbl_subtitle)
        root.addLayout(title_col, 1)

        # Right quick action buttons
        self.btn_theme = QPushButton("❄ Зима")
        self.btn_theme.setObjectName("headerBtn")
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.setToolTip("Переключить тему оформления (Морозный STALZONE ↔ Строгий тёмный)")
        self.btn_theme.clicked.connect(self.theme_toggle_requested.emit)
        root.addWidget(self.btn_theme)

        self.btn_safe_mode = QPushButton("🛡 Безопасный режим")
        self.btn_safe_mode.setObjectName("headerBtn")
        self.btn_safe_mode.setCheckable(True)
        self.btn_safe_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_safe_mode.setToolTip(
            "Безопасный ручной режим: полностью останавливает захват экрана и скрывает оверлей"
        )
        self.btn_safe_mode.toggled.connect(self.safe_mode_toggled.emit)
        root.addWidget(self.btn_safe_mode)

        self.btn_updates = QPushButton("↻ Обновления")
        self.btn_updates.setObjectName("headerBtn")
        self.btn_updates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_updates.setToolTip("Проверить наличие новой версии на GitHub Releases")
        self.btn_updates.clicked.connect(self.check_updates_requested.emit)
        root.addWidget(self.btn_updates)

        self.btn_bug = QPushButton("⚑ Логи / Баг")
        self.btn_bug.setObjectName("headerBtn")
        self.btn_bug.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bug.setToolTip("Собрать обезличенный архив логов и открыть форму отчёта об ошибке")
        self.btn_bug.clicked.connect(self.bug_report_requested.emit)
        root.addWidget(self.btn_bug)

        self._apply_palette_styles()

    def set_version(self, version: str) -> None:
        self._version = version.lstrip("v")
        self.lbl_version.setText(f"v{self._version}")

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme_name(theme_name)
        self._apply_palette_styles()
        self.update()

    def set_status(
        self,
        overlay_enabled: bool,
        safe_manual_mode: bool,
        lottery_visible: bool = False,
    ) -> None:
        self._overlay_enabled = bool(overlay_enabled)
        self._safe_manual_mode = bool(safe_manual_mode)
        self._lottery_visible = bool(lottery_visible)

        self.btn_safe_mode.blockSignals(True)
        self.btn_safe_mode.setChecked(self._safe_manual_mode)
        self.btn_safe_mode.blockSignals(False)
        self._apply_status_pill_style()

    def _apply_palette_styles(self) -> None:
        p = get_theme_palette(self._theme)
        self.lbl_title.setStyleSheet(
            f"color: {p['text_primary']}; letter-spacing: 0.6px; background: transparent;"
        )
        self.lbl_subtitle.setStyleSheet(f"color: {p['text_secondary']}; background: transparent;")
        self.lbl_version.setStyleSheet(
            f"background-color: rgba(247, 181, 41, 38); color: {p['accent_gold_soft']}; "
            f"border: 1px solid {p['accent_gold']}; border-radius: 9px; "
            f"padding: 1px 8px; font-size: 8pt; font-weight: 700;"
        )
        self.btn_theme.setText("❄ Зима" if self._theme == THEME_WINTER else "☾ Тёмная")
        self._apply_status_pill_style()

    def _apply_status_pill_style(self) -> None:
        p = get_theme_palette(self._theme)
        if self._safe_manual_mode:
            text = "🛡 Ручной режим (без захвата)"
            fg = p["accent_gold_soft"]
            bd = p["accent_gold"]
            bg = "rgba(120, 82, 16, 110)"
        elif not self._overlay_enabled:
            text = "● Оверлей скрыт (F8)"
            fg = p["text_secondary"]
            bd = p["border"]
            bg = "rgba(30, 42, 66, 130)"
        elif self._lottery_visible:
            text = "● Лотерея обнаружена"
            fg = p["accent_emerald"]
            bd = p["accent_emerald"]
            bg = "rgba(18, 92, 68, 130)"
        else:
            text = "● Оверлей активен"
            fg = p["accent_cyan"]
            bd = p["accent_cyan"]
            bg = "rgba(18, 74, 102, 125)"

        self.lbl_status_pill.setText(text)
        self.lbl_status_pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 9px; padding: 1px 9px; font-size: 8pt; font-weight: 600;"
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        p = get_theme_palette(self._theme)
        w = float(self.width())
        h = float(self.height())

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Frost-navy / graphite background gradient
        grad = QLinearGradient(0.0, 0.0, w, h)
        grad.setColorAt(0.0, QColor(p["header_grad_left"]))
        grad.setColorAt(0.45, QColor(p["header_grad_mid"]))
        grad.setColorAt(1.0, QColor(p["header_grad_right"]))
        painter.fillRect(self.rect(), grad)

        # 2. Translucent faceted ice crystals on left and right edges
        crystal_base = QColor(p["crystal_fill"])
        is_winter = self._theme == THEME_WINTER
        alpha_fill = 28 if is_winter else 14
        alpha_stroke = 72 if is_winter else 36

        c_fill = QColor(crystal_base.red(), crystal_base.green(), crystal_base.blue(), alpha_fill)
        c_fill_alt = QColor(crystal_base.red(), crystal_base.green(), crystal_base.blue(), int(alpha_fill * 0.65))
        c_stroke = QColor(crystal_base.red(), crystal_base.green(), crystal_base.blue(), alpha_stroke)

        # Left edge shards
        draw_faceted_crystal(
            painter, [(0, 0), (42, 0), (18, 28), (0, 22)], c_fill, c_stroke
        )
        draw_faceted_crystal(
            painter, [(0, 24), (24, 34), (10, h), (0, h)], c_fill_alt, c_stroke
        )
        # Right edge shards
        draw_faceted_crystal(
            painter, [(w - 58, 0), (w, 0), (w, 34), (w - 30, 20)], c_fill, c_stroke
        )
        draw_faceted_crystal(
            painter, [(w - 34, 24), (w, 36), (w, h), (w - 64, h)], c_fill_alt, c_stroke
        )

        # 3. Procedural 6-point vector snowflakes
        sf_alpha = 78 if is_winter else 34
        sf_col = QColor(195, 240, 255, sf_alpha)
        sf_col_dim = QColor(150, 220, 255, int(sf_alpha * 0.65))
        draw_vector_snowflake(painter, w * 0.49, 18.0, 11.0, sf_col, 1.1)
        draw_vector_snowflake(painter, w * 0.56, 48.0, 7.5, sf_col_dim, 0.9)
        draw_vector_snowflake(painter, w - 24.0, 16.0, 9.5, sf_col, 1.0)
        draw_vector_snowflake(painter, 92.0, 54.0, 6.5, sf_col_dim, 0.85)

        # 4. Crisp original geometric golden-crate emblem on the left
        emblem_rect = QRectF(16.0, (h - 38.0) / 2.0, 38.0, 38.0)
        painter.setBrush(QColor(13, 25, 52))
        painter.setPen(QPen(QColor(p["accent_cyan"]), 2.0))
        painter.drawRoundedRect(emblem_rect, 8.0, 8.0)

        inner_rect = emblem_rect.adjusted(6.5, 6.5, -6.5, -6.5)
        painter.setBrush(QColor(175, 118, 22, 165))
        painter.setPen(QPen(QColor(p["accent_gold"]), 1.8, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(inner_rect, 4.0, 4.0)

        # Golden diamond star in center
        cx, cy = emblem_rect.center().x(), emblem_rect.center().y()
        diamond = QPolygonF(
            [
                QPointF(cx, cy - 6.0),
                QPointF(cx + 6.0, cy),
                QPointF(cx, cy + 6.0),
                QPointF(cx - 6.0, cy),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 228, 108))
        painter.drawPolygon(diamond)

        # 5. Subtle bottom frost glow border
        line_grad = QLinearGradient(0.0, h - 1.5, w, h - 1.5)
        accent = QColor(p["accent_cyan"])
        gold = QColor(p["accent_gold"])
        line_grad.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 190))
        line_grad.setColorAt(0.55, QColor(gold.red(), gold.green(), gold.blue(), 145))
        line_grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 150))
        painter.setPen(QPen(line_grad, 1.5))
        painter.drawLine(QPointF(0.0, h - 1.0), QPointF(w, h - 1.0))

        painter.end()


class UpdateBanner(QFrame):
    """Collapsible notification banner shown when a newer GitHub Release is available."""

    update_now_requested = Signal(object)  # UpdateInfo
    open_release_requested = Signal(str)  # html_url
    skip_version_requested = Signal(str)  # version

    def __init__(self, theme_name: str = THEME_WINTER, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = normalize_theme_name(theme_name)
        self._update_info: Any = None
        self.setVisible(False)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 8, 14, 8)
        outer.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(10)

        self.lbl_badge = QLabel("★ ОБНОВЛЕНИЕ")
        row.addWidget(self.lbl_badge)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)

        self.lbl_headline = QLabel("Доступна новая версия")
        self.lbl_headline.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        text_col.addWidget(self.lbl_headline)

        self.lbl_notes = QLabel("")
        self.lbl_notes.setWordWrap(True)
        text_col.addWidget(self.lbl_notes)
        row.addLayout(text_col, 1)

        self.btn_update = QPushButton("Обновить сейчас")
        self.btn_update.setObjectName("goldBtn")
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.clicked.connect(self._on_update_clicked)
        row.addWidget(self.btn_update)

        self.btn_github = QPushButton("Подробнее на GitHub")
        self.btn_github.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_github.clicked.connect(self._on_github_clicked)
        row.addWidget(self.btn_github)

        self.btn_skip = QPushButton("Пропустить")
        self.btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_skip.clicked.connect(self._on_skip_clicked)
        row.addWidget(self.btn_skip)

        outer.addLayout(row)

        self.prg_download = QProgressBar()
        self.prg_download.setFixedHeight(14)
        self.prg_download.setVisible(False)
        outer.addWidget(self.prg_download)

        self._apply_style()

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme_name(theme_name)
        self._apply_style()

    def _apply_style(self) -> None:
        p = get_theme_palette(self._theme)
        bg = "#13294d" if self._theme == THEME_WINTER else "#202836"
        self.setStyleSheet(
            f"UpdateBanner {{ background-color: {bg}; border-bottom: 1px solid {p['accent_gold']}; }}"
        )
        self.lbl_badge.setStyleSheet(
            f"background-color: {p['accent_gold']}; color: #161000; border-radius: 5px; "
            f"padding: 3px 8px; font-size: 8pt; font-weight: 700;"
        )
        self.lbl_headline.setStyleSheet(f"color: {p['text_primary']};")
        self.lbl_notes.setStyleSheet(f"color: {p['text_secondary']}; font-size: 8.5pt;")

    def show_update(self, info: Any) -> None:
        """Populate and reveal the banner for a discovered UpdateInfo release."""
        self._update_info = info
        ver = str(getattr(info, "version", "") or getattr(info, "tag_name", "")).lstrip("v")
        notes = str(getattr(info, "release_notes", "") or "").strip()
        preview_lines = [ln.strip() for ln in notes.splitlines() if ln.strip()]
        preview = " · ".join(preview_lines[:2])
        if len(preview) > 150:
            preview = preview[:147].rstrip() + "..."
        if not preview:
            preview = "Исправления, оптимизация и улучшения Stalzone Snowman Solver."

        self.lbl_headline.setText(f"Доступно обновление v{ver}!")
        self.lbl_notes.setText(preview)
        self.prg_download.setVisible(False)
        self.prg_download.setValue(0)
        self.btn_update.setEnabled(True)
        self.btn_update.setText("Обновить сейчас")
        self.setVisible(True)

    def set_download_progress(self, received: int, total: int) -> None:
        self.prg_download.setVisible(True)
        if total > 0:
            self.prg_download.setRange(0, 100)
            pct = max(0, min(100, int(round(received * 100.0 / total))))
            self.prg_download.setValue(pct)
            self.prg_download.setFormat(
                f"Загрузка: {pct}% ({received / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} МБ)"
            )
        else:
            self.prg_download.setRange(0, 0)

    def set_download_status(self, message: str, busy: bool = False) -> None:
        self.lbl_notes.setText(message)
        self.btn_update.setEnabled(not busy)
        self.btn_update.setText("Загрузка..." if busy else "Обновить сейчас")
        if not busy:
            self.prg_download.setVisible(False)

    def _on_update_clicked(self) -> None:
        if self._update_info is not None:
            self.update_now_requested.emit(self._update_info)

    def _on_github_clicked(self) -> None:
        if self._update_info is not None:
            url = str(getattr(self._update_info, "html_url", "") or "")
            if url:
                self.open_release_requested.emit(url)

    def _on_skip_clicked(self) -> None:
        ver = ""
        if self._update_info is not None:
            ver = str(getattr(self._update_info, "version", "") or getattr(self._update_info, "tag_name", "")).lstrip("v")
        self.setVisible(False)
        if ver:
            self.skip_version_requested.emit(ver)

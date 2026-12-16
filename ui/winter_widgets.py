"""Matte Tactical PDA header bar and collapsible update banner.

100% original procedural vector graphics — zero external assets, zero Unicode emojis.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.icons import (
    BLUE_ICON_COLOR,
    DEFAULT_ICON_COLOR,
    GOLD_ICON_COLOR,
    GREEN_ICON_COLOR,
    get_icon,
    get_pixmap,
)
from ui.themes import THEME_WINTER, get_theme_palette, get_theme_stylesheet, normalize_theme_name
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
        painter.drawLine(QPointF(cx, cy), QPointF(cx + dx * radius, cy + dy * radius))

        bx = cx + dx * branch_r
        by = cy + dy * branch_r
        for side in (-1.0, 1.0):
            tang = ang + side * math.radians(42.0)
            painter.drawLine(
                QPointF(bx, by),
                QPointF(bx + math.cos(tang) * twig_len, by + math.sin(tang) * twig_len),
            )

    hex_r = radius * 0.22
    poly = QPolygonF(
        [
            QPointF(
                cx + math.cos(math.radians(i * 60.0)) * hex_r,
                cy + math.sin(math.radians(i * 60.0)) * hex_r,
            )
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
    """Draw a translucent geometric shard (retained for compatibility)."""
    painter.save()
    poly = QPolygonF([QPointF(x, y) for x, y in points])
    painter.setBrush(fill)
    painter.setPen(QPen(stroke, 1.0))
    painter.drawPolygon(poly)
    painter.restore()


class WinterHeaderBanner(QWidget):
    """Sleek 52px matte STALZONE Tactical PDA header bar with vector icon actions."""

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

        self.setFixedHeight(52)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 6, 14, 6)
        root.setSpacing(10)

        # Left tactical emblem spacer (painted directly in paintEvent)
        emblem_spacer = QWidget(self)
        emblem_spacer.setFixedSize(30, 30)
        root.addWidget(emblem_spacer)

        # Title + compact badges row
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)

        top_line = QHBoxLayout()
        top_line.setContentsMargins(0, 0, 0, 0)
        top_line.setSpacing(8)

        self.lbl_title = QLabel("STALZONE SNOWMAN SOLVER")
        self.lbl_title.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        top_line.addWidget(self.lbl_title)

        self.lbl_version = QLabel(f"v{self._version}")
        self.lbl_version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_line.addWidget(self.lbl_version)

        self.lbl_status_pill = QLabel("Оверлей активен")
        self.lbl_status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_line.addWidget(self.lbl_status_pill)
        top_line.addStretch()

        self.lbl_subtitle = QLabel("Байесовский расчёт · 27 405 гипотез · Пассивный режим")
        self.lbl_subtitle.setFont(QFont("Segoe UI", 8.0))

        title_col.addLayout(top_line)
        title_col.addWidget(self.lbl_subtitle)
        root.addLayout(title_col, 1)

        # Right quick action buttons with crisp procedural vector icons (NO emojis)
        icon_sz = QSize(15, 15)

        self.btn_theme = QPushButton("Тема")
        self.btn_theme.setObjectName("headerBtn")
        self.btn_theme.setIconSize(icon_sz)
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.setToolTip("Переключить тему оформления (STALZONE PDA / Строгий графит)")
        self.btn_theme.clicked.connect(self.theme_toggle_requested.emit)
        root.addWidget(self.btn_theme)

        self.btn_safe_mode = QPushButton("Ручной режим")
        self.btn_safe_mode.setObjectName("headerBtn")
        self.btn_safe_mode.setIconSize(icon_sz)
        self.btn_safe_mode.setCheckable(True)
        self.btn_safe_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_safe_mode.setToolTip(
            "Безопасный ручной режим: полностью останавливает захват экрана и скрывает оверлей"
        )
        self.btn_safe_mode.toggled.connect(self.safe_mode_toggled.emit)
        root.addWidget(self.btn_safe_mode)

        self.btn_updates = QPushButton("Обновления")
        self.btn_updates.setObjectName("headerBtn")
        self.btn_updates.setIconSize(icon_sz)
        self.btn_updates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_updates.setToolTip("Проверить наличие новой версии на GitHub Releases")
        self.btn_updates.clicked.connect(self.check_updates_requested.emit)
        root.addWidget(self.btn_updates)

        self.btn_bug = QPushButton("Логи / Баг")
        self.btn_bug.setObjectName("headerBtn")
        self.btn_bug.setIconSize(icon_sz)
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
            f"color: {p['text_primary']}; letter-spacing: 0.7px; background: transparent;"
        )
        self.lbl_subtitle.setStyleSheet(f"color: {p['text_secondary']}; background: transparent;")
        self.lbl_version.setStyleSheet(
            f"background-color: {p['bg_card_alt']}; color: {p['accent_gold_soft']}; "
            f"border: 1px solid {p['border']}; border-radius: 3px; "
            f"padding: 1px 6px; font-family: 'Consolas', 'Segoe UI'; font-size: 8pt; font-weight: 700;"
        )

        self.btn_theme.setIcon(get_icon("theme", size=16, color=DEFAULT_ICON_COLOR))
        self.btn_theme.setText("PDA" if self._theme == THEME_WINTER else "Графит")
        self.btn_updates.setIcon(get_icon("refresh", size=16, color=DEFAULT_ICON_COLOR))
        self.btn_bug.setIcon(get_icon("bug", size=16, color=DEFAULT_ICON_COLOR))
        self._apply_status_pill_style()

    def _apply_status_pill_style(self) -> None:
        p = get_theme_palette(self._theme)
        if self._safe_manual_mode:
            text = "Ручной режим (без захвата)"
            fg = p["accent_gold_soft"]
            bd = p["accent_gold"]
            bg = "#211b11"
            shield_col = GOLD_ICON_COLOR
        elif not self._overlay_enabled:
            text = "Оверлей скрыт (F8)"
            fg = p["text_secondary"]
            bd = p["border"]
            bg = p["bg_card_alt"]
            shield_col = DEFAULT_ICON_COLOR
        elif self._lottery_visible:
            text = "Лотерея обнаружена"
            fg = p["accent_emerald"]
            bd = p["accent_emerald"]
            bg = "#12241c"
            shield_col = DEFAULT_ICON_COLOR
        else:
            text = "Оверлей активен"
            fg = p["accent_blue"]
            bd = p["accent_blue"]
            bg = "#131f2e"
            shield_col = DEFAULT_ICON_COLOR

        self.btn_safe_mode.setIcon(get_icon("shield", size=16, color=shield_col))
        self.lbl_status_pill.setText(text)
        self.lbl_status_pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 3px; padding: 1px 7px; font-size: 7.8pt; font-weight: 600;"
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        p = get_theme_palette(self._theme)
        w = float(self.width())
        h = float(self.height())

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Matte dark-steel surface (no neon gradients or crystal clutter)
        painter.fillRect(self.rect(), QColor(p["bg_card"]))

        # Subtle top steel hairline
        painter.setPen(QPen(QColor(p["border_hover"]), 1.0))
        painter.drawLine(QPointF(0.0, 0.5), QPointF(w, 0.5))

        # Crisp tactical PDA crate emblem on left (28x28)
        emblem_rect = QRectF(14.0, (h - 28.0) / 2.0, 28.0, 28.0)
        painter.setBrush(QColor(p["bg_deep"]))
        painter.setPen(QPen(QColor(p["border_hover"]), 1.2))
        painter.drawRoundedRect(emblem_rect, 3.0, 3.0)

        inner_rect = emblem_rect.adjusted(5.0, 5.0, -5.0, -5.0)
        painter.setBrush(QColor(38, 29, 14))
        painter.setPen(QPen(QColor(p["accent_gold"]), 1.3, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(inner_rect, 2.0, 2.0)

        cx, cy = emblem_rect.center().x(), emblem_rect.center().y()
        diamond = QPolygonF(
            [
                QPointF(cx, cy - 4.2),
                QPointF(cx + 4.2, cy),
                QPointF(cx, cy + 4.2),
                QPointF(cx - 4.2, cy),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["accent_gold"]))
        painter.drawPolygon(diamond)

        # Clean matte bottom hairline border
        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawLine(QPointF(0.0, h - 0.5), QPointF(w, h - 0.5))

        painter.end()


# Backwards-compatible alias
WinterHeaderBar = WinterHeaderBanner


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

        self.lbl_badge = QLabel("ОБНОВЛЕНИЕ")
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

        self.btn_update = QPushButton("Скачать сейчас")
        self.btn_update.setObjectName("primaryBtn")
        self.btn_update.setIcon(get_icon("download", size=15, color="#0d1117"))
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.clicked.connect(self._on_update_clicked)
        row.addWidget(self.btn_update)

        self.btn_later = QPushButton("Отложить")
        self.btn_later.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_later.clicked.connect(self._on_later_clicked)
        row.addWidget(self.btn_later)

        self.btn_github = QPushButton("GitHub")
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
        self.setStyleSheet(
            f"UpdateBanner {{ background-color: {p['bg_card_alt']}; "
            f"border-bottom: 1px solid {p['border']}; border-left: 3px solid {p['accent_gold']}; }}"
        )
        self.lbl_badge.setStyleSheet(
            f"background-color: {p['accent_gold']}; color: {p['bg_deep']}; border-radius: 2px; "
            f"padding: 2px 7px; font-size: 7.8pt; font-weight: 700;"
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

        self.lbl_headline.setText(f"Доступно обновление v{ver}")
        self.lbl_notes.setText(preview)
        self.prg_download.setVisible(False)
        self.prg_download.setValue(0)
        self.btn_update.setEnabled(True)
        self.btn_update.setText("Скачать сейчас")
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
        self.btn_update.setText("Загрузка..." if busy else "Скачать сейчас")
        if not busy:
            self.prg_download.setVisible(False)

    def _on_update_clicked(self) -> None:
        if self._update_info is not None:
            self.update_now_requested.emit(self._update_info)

    def _on_later_clicked(self) -> None:
        self.setVisible(False)

    def _on_github_clicked(self) -> None:
        if self._update_info is not None:
            url = str(getattr(self._update_info, "html_url", "") or "")
            if url:
                self.open_release_requested.emit(url)

    def _on_skip_clicked(self) -> None:
        ver = ""
        if self._update_info is not None:
            ver = str(
                getattr(self._update_info, "version", "") or getattr(self._update_info, "tag_name", "")
            ).lstrip("v")
        self.setVisible(False)
        if ver:
            self.skip_version_requested.emit(ver)


class UpdateAvailableDialog(QDialog):
    """Tactical PDA notification dialog shown when a newer GitHub Release is discovered."""

    ACTION_DOWNLOAD = "download"
    ACTION_LATER = "later"
    ACTION_SKIP = "skip"

    action_chosen = Signal(str, object)  # (action, UpdateInfo)

    def __init__(
        self,
        info: Any,
        current_version: str = APP_VERSION,
        theme_name: str = THEME_WINTER,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._info = info
        self._current_version = str(current_version).lstrip("v")
        self._new_version = str(getattr(info, "version", "") or getattr(info, "tag_name", "")).lstrip("v")
        self._theme = normalize_theme_name(theme_name)
        self._chosen_action: str = self.ACTION_LATER

        self.setWindowTitle(f"Доступно обновление v{self._new_version}")
        self.setFixedSize(560, 410)
        self.setStyleSheet(get_theme_stylesheet(self._theme))

        p = get_theme_palette(self._theme)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header block
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        ico_lbl = QLabel()
        ico_lbl.setPixmap(get_pixmap("download", size=20, color=p["accent_gold"]))
        hdr.addWidget(ico_lbl)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        self.lbl_title = QLabel("Доступна новая версия Stalzone Snowman Solver")
        self.lbl_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title_col.addWidget(self.lbl_title)

        self.lbl_version_transition = QLabel(f"v{self._current_version}  ->  v{self._new_version}")
        self.lbl_version_transition.setStyleSheet(
            f"color: {p['accent_gold_soft']}; font-family: 'Consolas', 'Segoe UI'; "
            f"font-size: 9.5pt; font-weight: 700;"
        )
        title_col.addWidget(self.lbl_version_transition)
        hdr.addLayout(title_col, 1)
        root.addLayout(hdr)

        # Scrollable release notes preview
        notes_lbl = QLabel("Что нового в обновлении:")
        notes_lbl.setStyleSheet(f"color: {p['text_secondary']}; font-size: 8.5pt; font-weight: 600;")
        root.addWidget(notes_lbl)

        notes_text = str(getattr(info, "release_notes", "") or "").strip()
        if not notes_text:
            notes_text = "Улучшения, оптимизация и исправления Stalzone Snowman Solver."
        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setPlainText(notes_text)
        self.txt_notes.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {p['bg_input']}; color: {p['text_primary']}; "
            f"border: 1px solid {p['border']}; border-radius: 3px; padding: 8px; font-size: 8.8pt; }}"
        )
        root.addWidget(self.txt_notes, 1)

        # Security / data preservation note
        sec_frame = QFrame()
        sec_frame.setObjectName("subPanel")
        sec_l = QHBoxLayout(sec_frame)
        sec_l.setContentsMargins(12, 8, 12, 8)
        sec_l.setSpacing(10)
        sec_ico = QLabel()
        sec_ico.setPixmap(get_pixmap("shield", size=16, color=GREEN_ICON_COLOR))
        sec_l.addWidget(sec_ico)
        self.lbl_security_note = QLabel(
            "Архив проверяется по контрольной сумме SHA256. Все ваши настройки, калибровки и статистика "
            "в папке data/ будут полностью сохранены."
        )
        self.lbl_security_note.setWordWrap(True)
        self.lbl_security_note.setStyleSheet(f"color: {p['text_secondary']}; font-size: 8.3pt;")
        sec_l.addWidget(self.lbl_security_note, 1)
        root.addWidget(sec_frame)

        # Action buttons row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_skip = QPushButton("Пропустить версию")
        self.btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_skip.clicked.connect(self._on_skip)
        btn_row.addWidget(self.btn_skip)

        btn_row.addStretch()

        self.btn_later = QPushButton("Отложить")
        self.btn_later.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_later.clicked.connect(self._on_later)
        btn_row.addWidget(self.btn_later)

        self.btn_download = QPushButton("Скачать сейчас")
        self.btn_download.setObjectName("primaryBtn")
        self.btn_download.setIcon(get_icon("download", size=15, color="#0d1117"))
        self.btn_download.setMinimumWidth(150)
        self.btn_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_download.clicked.connect(self._on_download)
        btn_row.addWidget(self.btn_download)

        root.addLayout(btn_row)

    @property
    def chosen_action(self) -> str:
        return self._chosen_action

    @property
    def update_info(self) -> Any:
        return self._info

    def _on_download(self) -> None:
        self._chosen_action = self.ACTION_DOWNLOAD
        self.action_chosen.emit(self.ACTION_DOWNLOAD, self._info)
        self.accept()

    def _on_later(self) -> None:
        self._chosen_action = self.ACTION_LATER
        self.action_chosen.emit(self.ACTION_LATER, self._info)
        self.reject()

    def _on_skip(self) -> None:
        self._chosen_action = self.ACTION_SKIP
        self.action_chosen.emit(self.ACTION_SKIP, self._info)
        self.accept()

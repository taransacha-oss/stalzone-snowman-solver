"""First-Run Welcome / Onboarding Dialog in STALZONE Winter style."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ui.themes import THEME_DARK, THEME_WINTER, get_theme_palette, get_theme_stylesheet, normalize_theme_name
from ui.winter_widgets import draw_faceted_crystal, draw_vector_snowflake
from version import APP_VERSION


class _OnboardingHero(QWidget):
    """Compact procedural winter banner for the top of the OnboardingDialog."""

    def __init__(self, version: str, theme_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._version = version.lstrip("v")
        self._theme = normalize_theme_name(theme_name)
        self.setFixedHeight(86)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 12)
        lay.setSpacing(3)

        self.lbl_title = QLabel(f"Добро пожаловать в STALZONE SNOWMAN SOLVER v{self._version}")
        self.lbl_title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        lay.addWidget(self.lbl_title)

        self.lbl_sub = QLabel(
            "Выберите режим работы и оформление — все настройки можно изменить в любой момент."
        )
        self.lbl_sub.setFont(QFont("Segoe UI", 9))
        lay.addWidget(self.lbl_sub)
        self._sync_colors()

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme_name(theme_name)
        self._sync_colors()
        self.update()

    def _sync_colors(self) -> None:
        p = get_theme_palette(self._theme)
        self.lbl_title.setStyleSheet(f"color: {p['text_primary']}; background: transparent;")
        self.lbl_sub.setStyleSheet(f"color: {p['text_secondary']}; background: transparent;")

    def paintEvent(self, event) -> None:  # noqa: N802
        p = get_theme_palette(self._theme)
        w, h = float(self.width()), float(self.height())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        grad = QLinearGradient(0.0, 0.0, w, h)
        grad.setColorAt(0.0, QColor(p["header_grad_left"]))
        grad.setColorAt(0.55, QColor(p["header_grad_mid"]))
        grad.setColorAt(1.0, QColor(p["header_grad_right"]))
        painter.fillRect(self.rect(), grad)

        cb = QColor(p["crystal_fill"])
        fill = QColor(cb.red(), cb.green(), cb.blue(), 26 if self._theme == THEME_WINTER else 14)
        stroke = QColor(cb.red(), cb.green(), cb.blue(), 70 if self._theme == THEME_WINTER else 35)
        draw_faceted_crystal(painter, [(w - 95, 0), (w, 0), (w, h), (w - 42, h * 0.45)], fill, stroke)
        draw_vector_snowflake(painter, w - 38.0, 26.0, 14.0, QColor(195, 240, 255, 85), 1.1)
        draw_vector_snowflake(painter, w - 82.0, 62.0, 9.0, QColor(160, 225, 255, 58), 0.9)

        painter.setPen(QPen(QColor(p["accent_cyan"]), 1.5))
        painter.drawLine(QPointF(0.0, h - 1.0), QPointF(w, h - 1.0))
        painter.end()


class OnboardingDialog(QDialog):
    """Clean 1-screen First-Run Welcome dialog for mode & theme selection."""

    def __init__(
        self,
        version: str = APP_VERSION,
        initial_theme: str = THEME_WINTER,
        initial_safe_mode: bool = False,
        hotkeys: dict[str, str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = normalize_theme_name(initial_theme)
        self._safe_mode = bool(initial_safe_mode)
        self._hotkeys = dict(
            hotkeys
            or {
                "reset_card": "F6",
                "toggle_minimal": "F7",
                "toggle_overlay": "F8",
                "calibrate": "F9",
                "toggle_panel": "F10",
            }
        )

        self.setWindowTitle("Stalzone Snowman Solver — Быстрый старт")
        self.setFixedSize(670, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 14)
        root.setSpacing(12)

        self._hero = _OnboardingHero(version, self._theme, self)
        root.addWidget(self._hero)

        body = QVBoxLayout()
        body.setContentsMargins(18, 2, 18, 0)
        body.setSpacing(12)

        # 1. Mode choice
        lbl_mode = QLabel("1. Режим работы")
        lbl_mode.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        body.addWidget(lbl_mode)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        self._mode_group = QButtonGroup(self)

        self._card_overlay, self.rad_overlay = self._make_choice_card(
            "Оверлей поверх игры (Borderless)",
            "Автоматически находит сетку 5×6, рисует подсказки прямо поверх экрана и невидим для записи.",
            checked=not self._safe_mode,
        )
        self._card_safe, self.rad_safe = self._make_choice_card(
            "Безопасный ручной калькулятор",
            "Без захвата экрана и оверлея — вы просто кликаете открытые клетки в окне программы.",
            checked=self._safe_mode,
        )
        self._mode_group.addButton(self.rad_overlay)
        self._mode_group.addButton(self.rad_safe)
        self.rad_overlay.toggled.connect(self._on_mode_changed)
        self.rad_safe.toggled.connect(self._on_mode_changed)
        mode_row.addWidget(self._card_overlay, 1)
        mode_row.addWidget(self._card_safe, 1)
        body.addLayout(mode_row)

        # 2. Theme choice
        lbl_theme = QLabel("2. Оформление интерфейса")
        lbl_theme.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        body.addWidget(lbl_theme)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(10)
        self._theme_group = QButtonGroup(self)

        self._card_winter, self.rad_winter = self._make_choice_card(
            "Морозный STALZONE",
            "Глубокий зимний фрост-нави, ледяной циан и тёплые золотые акценты легендарных кейсов.",
            checked=(self._theme == THEME_WINTER),
        )
        self._card_dark, self.rad_dark = self._make_choice_card(
            "Строгий тёмный",
            "Спокойная графитовая палитра с приглушёнными акцентами для комфортной игры ночью.",
            checked=(self._theme == THEME_DARK),
        )
        self._theme_group.addButton(self.rad_winter)
        self._theme_group.addButton(self.rad_dark)
        self.rad_winter.toggled.connect(self._on_theme_changed)
        self.rad_dark.toggled.connect(self._on_theme_changed)
        theme_row.addWidget(self._card_winter, 1)
        theme_row.addWidget(self._card_dark, 1)
        body.addLayout(theme_row)

        # 3. Safety guarantee + Hotkeys card
        info_row = QHBoxLayout()
        info_row.setSpacing(10)

        safety_card = QFrame()
        safety_card.setObjectName("metricCardCyan")
        sl = QVBoxLayout(safety_card)
        sl.setContentsMargins(12, 9, 12, 9)
        sl.setSpacing(4)
        st = QLabel("🛡 Гарантия безопасности")
        st.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        sb = QLabel(
            "• 100% пассивный советчик — ноль автокликов и макросов\n"
            "• Без чтения памяти, инжектов и хуков процесса игры\n"
            "• Открытый исходный код (лицензия MIT)"
        )
        sb.setWordWrap(True)
        sb.setStyleSheet("font-size: 8.5pt;")
        sl.addWidget(st)
        sl.addWidget(sb)
        info_row.addWidget(safety_card, 11)

        hk_card = QFrame()
        hk_card.setObjectName("metricCardGold")
        hl = QVBoxLayout(hk_card)
        hl.setContentsMargins(12, 9, 12, 9)
        hl.setSpacing(4)
        ht = QLabel("⌨ Горячие клавиши")
        ht.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        hk = self._hotkeys
        hb = QLabel(
            f"{hk.get('reset_card', 'F6')} — Сбросить карту  ·  {hk.get('toggle_minimal', 'F7')} — Мини-HUD\n"
            f"{hk.get('toggle_overlay', 'F8')} — Скрыть оверлей  ·  {hk.get('calibrate', 'F9')} — Рамка сетки\n"
            f"{hk.get('toggle_panel', 'F10')} — Открыть / свернуть панель"
        )
        hb.setWordWrap(True)
        hb.setStyleSheet("font-size: 8.5pt;")
        hl.addWidget(ht)
        hl.addWidget(hb)
        info_row.addWidget(hk_card, 10)
        body.addLayout(info_row)

        body.addStretch()

        # Footer button row
        foot = QHBoxLayout()
        foot.addStretch()
        self.btn_start = QPushButton("Начать работу")
        self.btn_start.setObjectName("primaryBtn")
        self.btn_start.setMinimumWidth(180)
        self.btn_start.setMinimumHeight(36)
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self.accept)
        foot.addWidget(self.btn_start)
        body.addLayout(foot)

        root.addLayout(body, 1)
        self._apply_theme()

    @staticmethod
    def _make_choice_card(title: str, desc: str, checked: bool) -> tuple[QFrame, QRadioButton]:
        card = QFrame()
        card.setObjectName("glassPanel")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(11, 9, 11, 9)
        lay.setSpacing(4)
        rad = QRadioButton(title)
        rad.setChecked(checked)
        rad.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        lbl = QLabel(desc)
        lbl.setWordWrap(True)
        lbl.setStyleSheet("font-size: 8.3pt; color: #9cb5d9;")
        lay.addWidget(rad)
        lay.addWidget(lbl)
        return card, rad

    @property
    def selected_safe_mode(self) -> bool:
        return self._safe_mode

    @property
    def selected_theme(self) -> str:
        return self._theme

    def _on_mode_changed(self) -> None:
        self._safe_mode = self.rad_safe.isChecked()

    def _on_theme_changed(self) -> None:
        self._theme = THEME_DARK if self.rad_dark.isChecked() else THEME_WINTER
        self._apply_theme()

    def _apply_theme(self) -> None:
        self.setStyleSheet(get_theme_stylesheet(self._theme))
        self._hero.set_theme(self._theme)

"""3-Step Interactive Auto-Setup Wizard in STALZONE Tactical PDA style.

Steps:
1. Диагностика: passive WindowFinder check, monitor/DPI, WDA_EXCLUDEFROMCAPTURE, hotkeys.
2. Сетка и режим: Overlay vs Safe Manual Mode + 1-click 5x6 auto-detection & F9 frame option.
3. Карта и оформление: Tactical PDA / Graphite theme, snowfall, map hotkeys, idle capture sleep.
"""

from __future__ import annotations

import inspect
import sys
from typing import Any

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config import DEFAULT_HOTKEYS, GridCalibration
from ui.icons import (
    BLUE_ICON_COLOR,
    DEFAULT_ICON_COLOR,
    GOLD_ICON_COLOR,
    GREEN_ICON_COLOR,
    MUTED_ICON_COLOR,
    RED_ICON_COLOR,
    get_icon,
    get_pixmap,
)
from ui.themes import (
    THEME_DARK,
    THEME_WINTER,
    get_theme_palette,
    get_theme_stylesheet,
    normalize_theme_name,
)
from ui.win32_utils import (
    WinHotkeyManager,
    get_primary_monitor_rect,
    parse_hotkey_string,
)
from version import APP_VERSION
from vision.capture import ScreenCapture
from vision.cell_classifier import CellClassifier
from vision.grid_detector import GridDetector, compute_cell_rects
from vision.window_finder import GameWindowInfo, WindowFinder

SNOWFALL_LABELS: tuple[tuple[str, str], ...] = (
    ("light", "Лёгкий (24 снежинки)"),
    ("medium", "Средний (45 снежинок)"),
    ("blizzard", "Метель (78 снежинок)"),
)


class _WizardHeader(QWidget):
    """Compact matte Tactical PDA header with 3-step breadcrumb indicator."""

    def __init__(self, version: str, theme_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._version = version.lstrip("v")
        self._theme = normalize_theme_name(theme_name)
        self._step = 0
        self.setFixedHeight(86)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 12, 20, 10)
        lay.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(10)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(20, 20)
        top_row.addWidget(self.lbl_icon)

        self.lbl_title = QLabel(f"STALZONE SNOWMAN SOLVER v{self._version} — Мастер настройки")
        self.lbl_title.setFont(QFont("Segoe UI", 11.5, QFont.Weight.Bold))
        top_row.addWidget(self.lbl_title, 1)
        lay.addLayout(top_row)

        step_row = QHBoxLayout()
        step_row.setContentsMargins(0, 0, 0, 0)
        step_row.setSpacing(8)
        self._step_labels: list[QLabel] = []
        titles = (
            "1 · Диагностика",
            "2 · Сетка и режим",
            "3 · Карта и оформление",
        )
        for i, txt in enumerate(titles):
            if i > 0:
                sep = QLabel("/")
                sep.setStyleSheet("color: #5c687a; font-weight: 600;")
                step_row.addWidget(sep)
            lbl = QLabel(txt)
            lbl.setFont(QFont("Segoe UI", 9.0, QFont.Weight.DemiBold))
            step_row.addWidget(lbl)
            self._step_labels.append(lbl)
        step_row.addStretch()
        lay.addLayout(step_row)

        self._sync_styles()

    def set_step(self, step: int) -> None:
        self._step = max(0, min(2, int(step)))
        self._sync_styles()

    def set_theme(self, theme_name: str) -> None:
        self._theme = normalize_theme_name(theme_name)
        self._sync_styles()
        self.update()

    def _sync_styles(self) -> None:
        p = get_theme_palette(self._theme)
        self.lbl_icon.setPixmap(get_pixmap("wizard", size=18, color=p["accent_gold"]))
        self.lbl_title.setStyleSheet(f"color: {p['text_primary']}; background: transparent;")
        for i, lbl in enumerate(self._step_labels):
            if i == self._step:
                lbl.setStyleSheet(
                    f"color: {p['text_primary']}; background-color: {p['bg_card_alt']}; "
                    f"border: 1px solid {p['accent_blue']}; border-radius: 3px; padding: 2px 8px;"
                )
            elif i < self._step:
                lbl.setStyleSheet(
                    f"color: {p['accent_emerald']}; background: transparent; padding: 2px 6px;"
                )
            else:
                lbl.setStyleSheet(
                    f"color: {p['text_muted']}; background: transparent; padding: 2px 6px;"
                )

    def paintEvent(self, event) -> None:  # noqa: N802
        p = get_theme_palette(self._theme)
        w, h = float(self.width()), float(self.height())
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(p["bg_card"]))
        painter.setPen(QPen(QColor(p["border"]), 1.0))
        painter.drawLine(QPointF(0.0, h - 0.5), QPointF(w, h - 0.5))
        painter.end()


class _DiagRow(QFrame):
    """Single compact diagnostic check row with vector status icon, title, and detail text."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("subPanel")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 9, 12, 9)
        row.setSpacing(10)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(18, 18)
        row.addWidget(self.lbl_icon)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)

        self.lbl_title = QLabel(title)
        self.lbl_title.setFont(QFont("Segoe UI", 9.2, QFont.Weight.Bold))
        col.addWidget(self.lbl_title)

        self.lbl_detail = QLabel("Проверка...")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setStyleSheet("color: #8592a6; font-size: 8.4pt;")
        col.addWidget(self.lbl_detail)
        row.addLayout(col, 1)

        self.lbl_badge = QLabel("...")
        self.lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_badge.setFixedWidth(96)
        row.addWidget(self.lbl_badge)

    def set_status(self, state: str, badge_text: str, detail_text: str) -> None:
        """state in ('ok', 'warn', 'error', 'info')."""
        if state == "ok":
            icon_name, col, bg = "check", GREEN_ICON_COLOR, "#12241c"
        elif state == "warn":
            icon_name, col, bg = "warning", GOLD_ICON_COLOR, "#261e11"
        elif state == "error":
            icon_name, col, bg = "warning", RED_ICON_COLOR, "#291618"
        else:
            icon_name, col, bg = "eye", BLUE_ICON_COLOR, "#142030"

        self.lbl_icon.setPixmap(get_pixmap(icon_name, size=16, color=col))
        self.lbl_detail.setText(detail_text)
        self.lbl_badge.setText(badge_text)
        self.lbl_badge.setStyleSheet(
            f"background-color: {bg}; color: {col}; border: 1px solid {col}; "
            f"border-radius: 3px; padding: 2px 6px; font-size: 7.8pt; font-weight: 700;"
        )


class OnboardingDialog(QDialog):
    """3-Step Interactive Auto-Setup Wizard for Stalzone Snowman Solver v1.1.0."""

    def __init__(
        self,
        version: str = APP_VERSION,
        initial_theme: str = THEME_WINTER,
        initial_safe_mode: bool = False,
        hotkeys: dict[str, str] | None = None,
        parent: QWidget | None = None,
        *,
        initial_snowfall_enabled: bool = True,
        initial_snowfall_intensity: str = "medium",
        initial_sleep_when_closed: bool = True,
        active_hotkey_errors: dict[str, str] | None = None,
        run_initial_diagnostics: bool = True,
    ) -> None:
        super().__init__(parent)
        self._theme = normalize_theme_name(initial_theme)
        self._safe_mode = bool(initial_safe_mode)
        self._hotkeys = dict(DEFAULT_HOTKEYS)
        if hotkeys:
            self._hotkeys.update(hotkeys)
        self._snowfall_enabled = bool(initial_snowfall_enabled)
        self._snowfall_intensity = (
            initial_snowfall_intensity
            if initial_snowfall_intensity in ("light", "medium", "blizzard")
            else "medium"
        )
        self._sleep_when_closed = bool(initial_sleep_when_closed)
        self._active_hotkey_errors = dict(active_hotkey_errors) if active_hotkey_errors is not None else None

        self._detected_calibration: GridCalibration | None = None
        self._detected_screen_size: tuple[int, int] | None = None
        self._manual_calibration_requested: bool = False
        self._last_game_window: GameWindowInfo | None = None
        self._window_finder = WindowFinder()

        self.setWindowTitle("Stalzone Snowman Solver — Мастер настройки")
        self.setFixedSize(720, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 14)
        root.setSpacing(12)

        self._hero = _WizardHeader(version, self._theme, self)
        root.addWidget(self._hero)

        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._build_step1_diagnostics())
        self.stack.addWidget(self._build_step2_grid_and_mode())
        self.stack.addWidget(self._build_step3_map_and_appearance())
        root.addWidget(self.stack, 1)

        # Navigation footer
        footer_wrap = QWidget(self)
        foot = QHBoxLayout(footer_wrap)
        foot.setContentsMargins(20, 2, 20, 0)
        foot.setSpacing(10)

        self.btn_back = QPushButton("Назад")
        self.btn_back.setMinimumWidth(100)
        self.btn_back.setMinimumHeight(34)
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self._go_prev_step)
        foot.addWidget(self.btn_back)

        self.lbl_step_hint = QLabel("Шаг 1 из 3")
        self.lbl_step_hint.setStyleSheet("color: #8592a6; font-family: 'Consolas', 'Segoe UI'; font-size: 8.5pt;")
        foot.addWidget(self.lbl_step_hint)
        foot.addStretch()

        self.btn_next = QPushButton("Далее")
        self.btn_next.setObjectName("primaryBtn")
        self.btn_next.setMinimumWidth(130)
        self.btn_next.setMinimumHeight(34)
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.clicked.connect(self._go_next_step)
        foot.addWidget(self.btn_next)

        self.btn_start = QPushButton("Завершить настройку")
        self.btn_start.setObjectName("primaryBtn")
        self.btn_start.setMinimumWidth(180)
        self.btn_start.setMinimumHeight(34)
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self._on_finish_clicked)
        foot.addWidget(self.btn_start)

        root.addWidget(footer_wrap)

        self._apply_theme()
        self.set_step(0)

        if run_initial_diagnostics:
            self.run_diagnostics()

    # ------------------------------------------------------------------
    # Step Builders
    # ------------------------------------------------------------------
    def _build_step1_diagnostics(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 4, 20, 4)
        lay.setSpacing(10)

        top_bar = QHBoxLayout()
        lbl = QLabel("Пассивная проверка системы и окружения")
        lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        top_bar.addWidget(lbl)
        top_bar.addStretch()

        self.btn_recheck = QPushButton("Проверить снова")
        self.btn_recheck.setIcon(get_icon("refresh", size=15, color=DEFAULT_ICON_COLOR))
        self.btn_recheck.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_recheck.clicked.connect(self.run_diagnostics)
        top_bar.addWidget(self.btn_recheck)
        lay.addLayout(top_bar)

        self.row_game = _DiagRow("Окно STALZONE / STALCRAFT (пассивный поиск)")
        self.row_display = _DiagRow("Монитор и масштабирование DPI")
        self.row_wda = _DiagRow("Защита от захвата OBS / WDA_EXCLUDEFROMCAPTURE")
        self.row_hotkeys = _DiagRow("Глобальные клавиши (F6–F10, Alt+M, Alt+Shift+M)")
        for r in (self.row_game, self.row_display, self.row_wda, self.row_hotkeys):
            lay.addWidget(r)

        # Compact safety note
        safety_frame = QFrame()
        safety_frame.setObjectName("metricCardCyan")
        sl = QHBoxLayout(safety_frame)
        sl.setContentsMargins(12, 9, 12, 9)
        sl.setSpacing(10)
        s_ico = QLabel()
        s_ico.setPixmap(get_pixmap("shield", size=18, color=BLUE_ICON_COLOR))
        sl.addWidget(s_ico)
        s_lbl = QLabel(
            "100% пассивный советчик: без автокликов, без чтения памяти процесса и без хуков. "
            "Все проверки выполняются через стандартные Desktop API Windows."
        )
        s_lbl.setWordWrap(True)
        s_lbl.setStyleSheet("color: #8592a6; font-size: 8.4pt;")
        sl.addWidget(s_lbl, 1)
        lay.addWidget(safety_frame)
        lay.addStretch()
        return page

    def _build_step2_grid_and_mode(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 4, 20, 4)
        lay.setSpacing(12)

        lbl_mode = QLabel("Выберите режим работы")
        lbl_mode.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lay.addWidget(lbl_mode)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        self._mode_group = QButtonGroup(self)

        self._card_overlay, self.rad_overlay = self._make_choice_card(
            "Оверлей (автораспознавание)",
            "Автоматически находит сетку 5×6, рисует подсказки поверх игры в Borderless/Windowed "
            "и скрыт от OBS и скриншотов.",
            checked=not self._safe_mode,
        )
        self._card_safe, self.rad_safe = self._make_choice_card(
            "Безопасный ручной режим (без захвата экрана)",
            "Захват экрана и оверлей полностью выключены — вы вручную отмечаете открытые клетки "
            "в окне программы.",
            checked=self._safe_mode,
        )
        self._mode_group.addButton(self.rad_overlay)
        self._mode_group.addButton(self.rad_safe)
        self.rad_overlay.toggled.connect(self._on_mode_changed)
        self.rad_safe.toggled.connect(self._on_mode_changed)
        mode_row.addWidget(self._card_overlay, 1)
        mode_row.addWidget(self._card_safe, 1)
        lay.addLayout(mode_row)

        # Calibration quick action card
        cal_card = QFrame()
        cal_card.setObjectName("glassPanel")
        cl = QVBoxLayout(cal_card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(10)

        cal_hdr = QLabel("Калибровка сетки 5×6 (для режима оверлея)")
        cal_hdr.setFont(QFont("Segoe UI", 9.6, QFont.Weight.Bold))
        cl.addWidget(cal_hdr)

        cal_desc = QLabel(
            "Откройте Лотерею Снеговика в STALZONE и нажмите автопоиск — программа найдёт сетку "
            "в один клик. Если игра сейчас закрыта, автопоиск сработает автоматически позже."
        )
        cal_desc.setWordWrap(True)
        cal_desc.setStyleSheet("color: #8592a6; font-size: 8.5pt;")
        cl.addWidget(cal_desc)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.btn_auto_grid = QPushButton("Найти сетку 5×6 автоматически")
        self.btn_auto_grid.setObjectName("goldBtn")
        self.btn_auto_grid.setIcon(get_icon("crosshair", size=15, color=GOLD_ICON_COLOR))
        self.btn_auto_grid.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto_grid.clicked.connect(self.run_grid_autodetect)
        btn_row.addWidget(self.btn_auto_grid)

        self.btn_manual_frame = QPushButton("Выделить рамкой (F9) после мастера")
        self.btn_manual_frame.setCheckable(True)
        self.btn_manual_frame.setIcon(get_icon("sliders", size=15, color=DEFAULT_ICON_COLOR))
        self.btn_manual_frame.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manual_frame.toggled.connect(self._on_manual_frame_toggled)
        btn_row.addWidget(self.btn_manual_frame)
        btn_row.addStretch()
        cl.addLayout(btn_row)

        self.lbl_grid_result = QLabel("Статус сетки: автопоиск не запускался (можно пропустить).")
        self.lbl_grid_result.setWordWrap(True)
        self.lbl_grid_result.setStyleSheet(
            "color: #8592a6; font-family: 'Consolas', 'Segoe UI'; font-size: 8.4pt; padding-top: 2px;"
        )
        cl.addWidget(self.lbl_grid_result)

        lay.addWidget(cal_card)
        lay.addStretch()
        self._sync_step2_controls()
        return page

    def _build_step3_map_and_appearance(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 4, 20, 4)
        lay.setSpacing(12)

        lbl_th = QLabel("Оформление интерфейса")
        lbl_th.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lay.addWidget(lbl_th)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(12)
        self._theme_group = QButtonGroup(self)

        self._card_winter, self.rad_winter = self._make_choice_card(
            "STALZONE PDA",
            "Матовая тёмная сталь (#0d1117), сдержанный стальной синий и золотые акценты легендарных кейсов.",
            checked=(self._theme == THEME_WINTER),
        )
        self._card_dark, self.rad_dark = self._make_choice_card(
            "Строгий графит",
            "Нейтральная графитовая палитра с пониженным контрастом для ночных сессий.",
            checked=(self._theme == THEME_DARK),
        )
        self._theme_group.addButton(self.rad_winter)
        self._theme_group.addButton(self.rad_dark)
        self.rad_winter.toggled.connect(self._on_theme_changed)
        self.rad_dark.toggled.connect(self._on_theme_changed)
        theme_row.addWidget(self._card_winter, 1)
        theme_row.addWidget(self._card_dark, 1)
        lay.addLayout(theme_row)

        # Bottom two cards: Snowfall + Optimization | Interactive Map Hotkeys
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        # Left card: Snowfall & CPU sleep
        fx_card = QFrame()
        fx_card.setObjectName("glassPanel")
        fx_l = QVBoxLayout(fx_card)
        fx_l.setContentsMargins(14, 12, 14, 12)
        fx_l.setSpacing(8)

        fx_hdr_row = QHBoxLayout()
        fx_ico = QLabel()
        fx_ico.setPixmap(get_pixmap("snowflake", size=16, color=BLUE_ICON_COLOR))
        fx_hdr_row.addWidget(fx_ico)
        fx_hdr = QLabel("Снегопад и оптимизация")
        fx_hdr.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        fx_hdr_row.addWidget(fx_hdr, 1)
        fx_l.addLayout(fx_hdr_row)

        self.chk_snowfall = QCheckBox("Новогодний снегопад в окне панели")
        self.chk_snowfall.setChecked(self._snowfall_enabled)
        self.chk_snowfall.toggled.connect(self._on_snowfall_toggled)
        fx_l.addWidget(self.chk_snowfall)

        int_row = QHBoxLayout()
        int_row.addWidget(QLabel("Интенсивность:"))
        self.cmb_snowfall_intensity = QComboBox()
        for key, label in SNOWFALL_LABELS:
            self.cmb_snowfall_intensity.addItem(label, key)
        idx = next((i for i, (k, _) in enumerate(SNOWFALL_LABELS) if k == self._snowfall_intensity), 1)
        self.cmb_snowfall_intensity.setCurrentIndex(idx)
        self.cmb_snowfall_intensity.setEnabled(self._snowfall_enabled)
        self.cmb_snowfall_intensity.currentIndexChanged.connect(self._on_snowfall_intensity_changed)
        int_row.addWidget(self.cmb_snowfall_intensity, 1)
        fx_l.addLayout(int_row)

        self.chk_sleep_closed = QCheckBox("Сон захвата, когда STALZONE закрыт или свёрнут")
        self.chk_sleep_closed.setChecked(self._sleep_when_closed)
        self.chk_sleep_closed.toggled.connect(self._on_sleep_toggled)
        fx_l.addWidget(self.chk_sleep_closed)
        fx_l.addStretch()
        bottom_row.addWidget(fx_card, 11)

        # Right card: Interactive Map Overlay Hotkeys
        map_card = QFrame()
        map_card.setObjectName("glassPanel")
        map_l = QVBoxLayout(map_card)
        map_l.setContentsMargins(14, 12, 14, 12)
        map_l.setSpacing(8)

        map_hdr_row = QHBoxLayout()
        map_ico = QLabel()
        map_ico.setPixmap(get_pixmap("map", size=16, color=GOLD_ICON_COLOR))
        map_hdr_row.addWidget(map_ico)
        map_hdr = QLabel("Интерактивная Карта Зоны")
        map_hdr.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        map_hdr_row.addWidget(map_hdr, 1)
        map_l.addLayout(map_hdr_row)

        map_sub = QLabel(
            "Оверлей stalzone.wiki/maps загружается только по нажатию хоткея (0 МБ ОЗУ до открытия)."
        )
        map_sub.setWordWrap(True)
        map_sub.setStyleSheet("color: #8592a6; font-size: 8.3pt;")
        map_l.addWidget(map_sub)

        hk_form = QFormLayout()
        hk_form.setSpacing(6)
        self.ed_hk_map = QLineEdit(self._hotkeys.get("toggle_map", "Alt+M"))
        self.ed_hk_map_ct = QLineEdit(self._hotkeys.get("toggle_map_clickthrough", "Alt+Shift+M"))
        hk_form.addRow("Показать карту:", self.ed_hk_map)
        hk_form.addRow("Сквозные клики:", self.ed_hk_map_ct)
        map_l.addLayout(hk_form)
        map_l.addStretch()
        bottom_row.addWidget(map_card, 10)

        lay.addLayout(bottom_row)
        lay.addStretch()
        return page

    @staticmethod
    def _make_choice_card(title: str, desc: str, checked: bool) -> tuple[QFrame, QRadioButton]:
        card = QFrame()
        card.setObjectName("glassPanel")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(5)
        rad = QRadioButton(title)
        rad.setChecked(checked)
        rad.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        lbl = QLabel(desc)
        lbl.setWordWrap(True)
        lbl.setStyleSheet("font-size: 8.3pt; color: #8592a6;")
        lay.addWidget(rad)
        lay.addWidget(lbl)
        return card, rad

    # ------------------------------------------------------------------
    # Live Diagnostics & Auto-Detection
    # ------------------------------------------------------------------
    def run_diagnostics(self) -> None:
        """Execute passive environment checks (WindowFinder, Monitor/DPI, WDA, Hotkeys)."""
        # 1. STALZONE WindowFinder check
        try:
            win = self._window_finder.find_game_window()
        except Exception:
            win = None
        self._last_game_window = win
        if win is None:
            self.row_game.set_status(
                "info",
                "Не запущена",
                "Окно STALZONE не обнаружено — вы можете запустить игру позже (автопоиск и сон захвата сработают сами).",
            )
        elif win.is_minimized:
            self.row_game.set_status(
                "warn",
                "Свёрнута",
                f"Найдено окно «{win.title}», но оно свёрнуто. Разверните игру для автопоиска сетки.",
            )
        elif win.window_mode == "fullscreen_suspect":
            _, _, cw, ch = win.client_rect
            self.row_game.set_status(
                "warn",
                "Fullscreen?",
                f"Найдено «{win.title}» ({cw}×{ch}), возможен эксклюзивный полноэкранный режим. "
                "Переключите игру в Borderless / Оконный без рамки для видимости оверлея.",
            )
        else:
            _, _, cw, ch = win.client_rect
            mode_ru = "Без рамки (Borderless)" if win.window_mode == "borderless" else "Оконный"
            self.row_game.set_status(
                "ok",
                "Найдено",
                f"Окно «{win.title}» · {cw}×{ch} · Режим: {mode_ru}.",
            )

        # 2. Monitor resolution & DPI
        _, _, sw, sh = get_primary_monitor_rect()
        scr = QGuiApplication.primaryScreen()
        dpr = float(scr.devicePixelRatio()) if scr is not None else 1.0
        dpi_pct = int(round(dpr * 100))
        self.row_display.set_status(
            "ok",
            f"{sw}×{sh}",
            f"Основной дисплей: {sw}×{sh} (масштаб Windows: {dpi_pct}%). Координаты и DPI поддерживаются.",
        )

        # 3. WDA_EXCLUDEFROMCAPTURE availability (Windows 10 build 19041+ / Windows 11)
        wda_ok = False
        os_desc = "Windows"
        if sys.platform == "win32":
            try:
                ver = sys.getwindowsversion()
                os_desc = f"Windows {ver.major}.{ver.minor} (build {ver.build})"
                wda_ok = int(ver.build) >= 19041
            except Exception:
                wda_ok = False
        if wda_ok:
            self.row_wda.set_status(
                "ok",
                "Доступно",
                f"{os_desc} поддерживает WDA_EXCLUDEFROMCAPTURE (0x11) — оверлей скрыт от OBS и скриншотов.",
            )
        else:
            self.row_wda.set_status(
                "warn",
                "Ограничено",
                f"{os_desc}: требуется Windows 10 2004+ (build 19041+) для скрытия оверлея от записи экрана.",
            )

        # 4. Hotkey conflict check
        if self._active_hotkey_errors is not None:
            conflicts = dict(self._active_hotkey_errors)
        else:
            conflicts = self._probe_hotkeys(self._hotkeys)

        if not conflicts:
            keys_preview = ", ".join(
                self._hotkeys.get(k, "")
                for k in ("reset_card", "toggle_minimal", "toggle_overlay", "calibrate", "toggle_panel", "toggle_map", "toggle_map_clickthrough")
                if self._hotkeys.get(k)
            )
            self.row_hotkeys.set_status(
                "ok",
                "Свободны",
                f"Все глобальные клавиши свободны: {keys_preview}.",
            )
        else:
            conflict_list = "; ".join(f"{k}: {v}" for k, v in conflicts.items())
            self.row_hotkeys.set_status(
                "warn",
                f"Конфликт ({len(conflicts)})",
                f"Часть клавиш занята другой программой: {conflict_list}. Можно изменить в Настройках.",
            )

    @staticmethod
    def _probe_hotkeys(hotkeys: dict[str, str]) -> dict[str, str]:
        """Temporarily register and immediately unregister hotkeys to detect OS conflicts."""
        mgr = WinHotkeyManager()
        try:
            mgr.register_all(hotkeys)
            return dict(mgr.last_errors)
        except Exception:
            return {}
        finally:
            mgr.unregister_all()

    def run_grid_autodetect(self) -> GridCalibration | None:
        """Run 1-click 5x6 grid detection using WindowFinder ROI if available, else full screen."""
        cap = ScreenCapture()
        try:
            win = self._window_finder.find_game_window()
            full_img, (mon_x, mon_y, mon_w, mon_h) = cap.grab_primary_screen()
            clf = CellClassifier()
            det = GridDetector(clf)

            roi_rect = win.client_rect if (win is not None and win.has_valid_client_area) else None
            # Support both roi_rect-capable and legacy detect_grid signatures gracefully
            sig = inspect.signature(det.detect_grid)
            if "roi_rect" in sig.parameters and roi_rect is not None:
                cal = det.detect_grid(full_img, screen_offset=(mon_x, mon_y), roi_rect=roi_rect)
            else:
                cal = det.detect_grid(full_img, screen_offset=(mon_x, mon_y))

            if cal is None and roi_rect is not None:
                # Fallback to full primary screen if window ROI missed
                cal = det.detect_grid(full_img, screen_offset=(mon_x, mon_y))

            if cal is None:
                self._detected_calibration = None
                self.lbl_grid_result.setText(
                    "Сетка 5×6 не найдена на экране. Откройте Лотерею Снеговика в игре и нажмите снова, "
                    "или выберите «Выделить рамкой (F9)»."
                )
                self.lbl_grid_result.setStyleSheet(
                    "color: #d99a2b; font-family: 'Consolas', 'Segoe UI'; font-size: 8.4pt; padding-top: 2px;"
                )
                return None

            local_cal = GridCalibration(
                x=cal.x - mon_x,
                y=cal.y - mon_y,
                w=cal.w,
                h=cal.h,
                gap_x_ratio=cal.gap_x_ratio,
                gap_y_ratio=cal.gap_y_ratio,
            )
            _, valid_cnt = clf.classify_board(full_img, compute_cell_rects(local_cal))
            self._detected_calibration = cal
            self._detected_screen_size = (mon_w, mon_h)
            self._manual_calibration_requested = False
            self.btn_manual_frame.blockSignals(True)
            self.btn_manual_frame.setChecked(False)
            self.btn_manual_frame.blockSignals(False)

            self.lbl_grid_result.setText(
                f"Найдено: {valid_cnt}/30 клеток, {cal.w}×{cal.h} в ({cal.x}, {cal.y}). "
                "Калибровка будет сохранена автоматически."
            )
            self.lbl_grid_result.setStyleSheet(
                "color: #3ca374; font-family: 'Consolas', 'Segoe UI'; font-size: 8.4pt; font-weight: 600; padding-top: 2px;"
            )
            return cal
        except Exception as exc:
            self.lbl_grid_result.setText(f"Ошибка автопоиска: {exc}")
            self.lbl_grid_result.setStyleSheet(
                "color: #c84b4b; font-family: 'Consolas', 'Segoe UI'; font-size: 8.4pt; padding-top: 2px;"
            )
            return None
        finally:
            cap.close_current_thread()

    # ------------------------------------------------------------------
    # Navigation & State Sync
    # ------------------------------------------------------------------
    @property
    def current_step(self) -> int:
        return int(self.stack.currentIndex())

    def set_step(self, step: int) -> None:
        clamped = max(0, min(self.stack.count() - 1, int(step)))
        self.stack.setCurrentIndex(clamped)
        self._hero.set_step(clamped)
        self.lbl_step_hint.setText(f"Шаг {clamped + 1} из {self.stack.count()}")
        self.btn_back.setVisible(clamped > 0)
        is_last = clamped == (self.stack.count() - 1)
        self.btn_next.setVisible(not is_last)
        self.btn_start.setVisible(is_last)

    def _go_prev_step(self) -> None:
        self.set_step(self.current_step - 1)

    def _go_next_step(self) -> None:
        self.set_step(self.current_step + 1)

    def _on_finish_clicked(self) -> None:
        hk_map = self.ed_hk_map.text().strip() or "Alt+M"
        hk_ct = self.ed_hk_map_ct.text().strip() or "Alt+Shift+M"
        p_map = parse_hotkey_string(hk_map)
        p_ct = parse_hotkey_string(hk_ct)
        if p_map is None or p_ct is None or p_map == p_ct:
            QMessageBox.warning(
                self,
                "Ошибка в клавишах карты",
                "Укажите корректные и несовпадающие комбинации для Карты Зоны (например Alt+M и Alt+Shift+M).",
            )
            return
        self._hotkeys["toggle_map"] = hk_map
        self._hotkeys["toggle_map_clickthrough"] = hk_ct
        self.accept()

    def _on_mode_changed(self) -> None:
        self._safe_mode = self.rad_safe.isChecked()
        self._sync_step2_controls()

    def _sync_step2_controls(self) -> None:
        overlay_mode = not self._safe_mode
        if hasattr(self, "btn_auto_grid"):
            self.btn_auto_grid.setEnabled(overlay_mode)
        if hasattr(self, "btn_manual_frame"):
            self.btn_manual_frame.setEnabled(overlay_mode)
            if not overlay_mode:
                self.btn_manual_frame.setChecked(False)

    def _on_manual_frame_toggled(self, checked: bool) -> None:
        self._manual_calibration_requested = bool(checked)
        if checked:
            self.lbl_grid_result.setText("После нажатия «Завершить» откроется рамка калибровки F9.")
            self.lbl_grid_result.setStyleSheet(
                "color: #4d88c4; font-family: 'Consolas', 'Segoe UI'; font-size: 8.4pt; padding-top: 2px;"
            )

    def _on_theme_changed(self) -> None:
        self._theme = THEME_DARK if self.rad_dark.isChecked() else THEME_WINTER
        self._apply_theme()

    def _on_snowfall_toggled(self, checked: bool) -> None:
        self._snowfall_enabled = bool(checked)
        self.cmb_snowfall_intensity.setEnabled(self._snowfall_enabled)

    def _on_snowfall_intensity_changed(self, _index: int) -> None:
        val = self.cmb_snowfall_intensity.currentData()
        if isinstance(val, str) and val in ("light", "medium", "blizzard"):
            self._snowfall_intensity = val

    def _on_sleep_toggled(self, checked: bool) -> None:
        self._sleep_when_closed = bool(checked)

    def _apply_theme(self) -> None:
        self.setStyleSheet(get_theme_stylesheet(self._theme))
        self._hero.set_theme(self._theme)

    # ------------------------------------------------------------------
    # Result Getters (backwards-compatible + v1.1.0 fields)
    # ------------------------------------------------------------------
    @property
    def selected_safe_mode(self) -> bool:
        return self._safe_mode

    @property
    def selected_theme(self) -> str:
        return self._theme

    @property
    def selected_snowfall_enabled(self) -> bool:
        return self._snowfall_enabled

    @property
    def selected_snowfall_intensity(self) -> str:
        return self._snowfall_intensity

    @property
    def selected_sleep_when_game_closed(self) -> bool:
        return self._sleep_when_closed

    @property
    def selected_hotkeys(self) -> dict[str, str]:
        res = dict(self._hotkeys)
        if hasattr(self, "ed_hk_map") and self.ed_hk_map.text().strip():
            res["toggle_map"] = self.ed_hk_map.text().strip()
        if hasattr(self, "ed_hk_map_ct") and self.ed_hk_map_ct.text().strip():
            res["toggle_map_clickthrough"] = self.ed_hk_map_ct.text().strip()
        return res

    @property
    def detected_calibration(self) -> GridCalibration | None:
        return self._detected_calibration

    @property
    def detected_screen_size(self) -> tuple[int, int] | None:
        return self._detected_screen_size

    @property
    def manual_calibration_requested(self) -> bool:
        return self._manual_calibration_requested

    def get_result(self) -> dict[str, Any]:
        """Return structured summary of all wizard choices."""
        return {
            "theme": self.selected_theme,
            "safe_manual_mode": self.selected_safe_mode,
            "snowfall_enabled": self.selected_snowfall_enabled,
            "snowfall_intensity": self.selected_snowfall_intensity,
            "sleep_when_game_closed": self.selected_sleep_when_game_closed,
            "hotkeys": self.selected_hotkeys,
            "detected_calibration": self.detected_calibration,
            "detected_screen_size": self.detected_screen_size,
            "manual_calibration_requested": self.manual_calibration_requested,
        }

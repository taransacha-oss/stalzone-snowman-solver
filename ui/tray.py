"""System tray icon and context menu for Stalzone Snowman Solver."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ui.icons import (
    BLUE_ICON_COLOR,
    DEFAULT_ICON_COLOR,
    GOLD_ICON_COLOR,
    get_icon,
)
from version import APP_NAME, APP_VERSION


def create_app_icon() -> QIcon:
    """Render a crisp original tactical PDA gold-crate vector app icon without external assets."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Matte dark-steel tile
    p.setBrush(QColor(20, 25, 35))
    p.setPen(QPen(QColor(77, 136, 196), 3.0))
    p.drawRoundedRect(4, 4, 56, 56, 8, 8)

    # Inner tactical amber-gold dashed crate frame
    pen_gold = QPen(QColor(217, 154, 43), 2.8, Qt.PenStyle.DashLine)
    p.setPen(pen_gold)
    p.setBrush(QColor(46, 34, 15))
    p.drawRoundedRect(14, 14, 36, 36, 4, 4)

    # Crisp gold diamond marker in center
    diamond = QPolygonF(
        [
            QPointF(32.0, 21.0),
            QPointF(43.0, 32.0),
            QPointF(32.0, 43.0),
            QPointF(21.0, 32.0),
        ]
    )
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(245, 185, 66))
    p.drawPolygon(diamond)
    p.end()
    return QIcon(pix)


class TrayController(QObject):
    """Manages the Windows system tray icon and quick actions."""

    toggle_overlay_requested = Signal()
    toggle_minimal_requested = Signal()
    safe_mode_toggled = Signal(bool)
    toggle_map_requested = Signal()
    map_click_through_toggled = Signal(bool)
    calibrate_requested = Signal()
    auto_detect_requested = Signal()
    reset_card_requested = Signal()
    toggle_panel_requested = Signal()
    check_updates_requested = Signal()
    mode_selected = Signal(str)
    quit_requested = Signal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip(f"{APP_NAME} v{APP_VERSION} — Лотерея Снеговика")

        self.menu = QMenu()
        self.act_panel = QAction("Панель управления / CV / Симулятор (F10)", self.menu)
        self.act_panel.setIcon(get_icon("sliders", size=16, color=DEFAULT_ICON_COLOR))
        self.act_panel.triggered.connect(lambda _checked=False: self.toggle_panel_requested.emit())
        self.menu.addAction(self.act_panel)

        self.menu.addSeparator()

        self.act_map = QAction("Карта Зоны (Alt+M)", self.menu)
        self.act_map.setIcon(get_icon("map", size=16, color=GOLD_ICON_COLOR))
        self.act_map.triggered.connect(lambda _checked=False: self.toggle_map_requested.emit())
        self.menu.addAction(self.act_map)

        self.act_map_clickthrough = QAction("Сквозные клики карты (Alt+Shift+M)", self.menu)
        self.act_map_clickthrough.setIcon(get_icon("lock", size=16, color=BLUE_ICON_COLOR))
        self.act_map_clickthrough.setCheckable(True)
        self.act_map_clickthrough.triggered.connect(
            lambda _checked=False: self.map_click_through_toggled.emit(self.act_map_clickthrough.isChecked())
        )
        self.menu.addAction(self.act_map_clickthrough)

        self.menu.addSeparator()

        self.act_safe_mode = QAction("Безопасный ручной режим (без захвата)", self.menu)
        self.act_safe_mode.setIcon(get_icon("shield", size=16, color=DEFAULT_ICON_COLOR))
        self.act_safe_mode.setCheckable(True)
        self.act_safe_mode.triggered.connect(
            lambda _checked=False: self.safe_mode_toggled.emit(self.act_safe_mode.isChecked())
        )
        self.menu.addAction(self.act_safe_mode)

        self.act_overlay = QAction("Оверлей включён (F8)", self.menu)
        self.act_overlay.setIcon(get_icon("eye", size=16, color=DEFAULT_ICON_COLOR))
        self.act_overlay.setCheckable(True)
        self.act_overlay.setChecked(True)
        self.act_overlay.triggered.connect(lambda _checked=False: self.toggle_overlay_requested.emit())
        self.menu.addAction(self.act_overlay)

        self.act_minimal = QAction("Минимальный режим HUD (F7)", self.menu)
        self.act_minimal.setCheckable(True)
        self.act_minimal.triggered.connect(lambda _checked=False: self.toggle_minimal_requested.emit())
        self.menu.addAction(self.act_minimal)

        self.menu.addSeparator()

        mode_menu = self.menu.addMenu("Режим подсчёта угольков")
        self.act_mode_auto = QAction("Автоопределение (Снеговик / Турбовик)", mode_menu)
        self.act_mode_snow = QAction("Снеговик (×1 уголёк)", mode_menu)
        self.act_mode_turbo = QAction("Турбовик (×10 угольков)", mode_menu)
        for act, key in (
            (self.act_mode_auto, "auto"),
            (self.act_mode_snow, "snowman"),
            (self.act_mode_turbo, "turbovik"),
        ):
            act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, k=key: self.mode_selected.emit(k))
            mode_menu.addAction(act)

        self.menu.addSeparator()

        self.act_calibrate = QAction("Калибровать сетку рамкой (F9)", self.menu)
        self.act_calibrate.setIcon(get_icon("crosshair", size=16, color=DEFAULT_ICON_COLOR))
        self.act_calibrate.triggered.connect(lambda _checked=False: self.calibrate_requested.emit())
        self.menu.addAction(self.act_calibrate)

        self.act_autodetect = QAction("Автопоиск сетки на экране", self.menu)
        self.act_autodetect.triggered.connect(lambda _checked=False: self.auto_detect_requested.emit())
        self.menu.addAction(self.act_autodetect)

        self.act_reset = QAction("Сбросить текущую карту (F6)", self.menu)
        self.act_reset.setIcon(get_icon("reset", size=16, color=DEFAULT_ICON_COLOR))
        self.act_reset.triggered.connect(lambda _checked=False: self.reset_card_requested.emit())
        self.menu.addAction(self.act_reset)

        self.menu.addSeparator()

        self.act_check_updates = QAction("Проверить обновления...", self.menu)
        self.act_check_updates.setIcon(get_icon("refresh", size=16, color=DEFAULT_ICON_COLOR))
        self.act_check_updates.triggered.connect(lambda _checked=False: self.check_updates_requested.emit())
        self.menu.addAction(self.act_check_updates)

        self.act_quit = QAction("Выход", self.menu)
        self.act_quit.triggered.connect(lambda _checked=False: self.quit_requested.emit())
        self.menu.addAction(self.act_quit)

        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)

    def show(self) -> None:
        self.tray.show()

    def cleanup(self) -> None:
        """Detach context menu and hide tray icon cleanly prior to QApplication teardown."""
        try:
            self.tray.hide()
            self.tray.setContextMenu(None)
        except Exception:
            pass
        try:
            self.menu.close()
            self.menu.deleteLater()
        except Exception:
            pass

    def notify(self, title: str, msg: str) -> None:
        if self.tray.isVisible():
            self.tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Information, 2600)

    def notify_warning(self, title: str, msg: str) -> None:
        if self.tray.isVisible():
            self.tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Warning, 4500)

    def sync_hotkeys(self, hotkeys: dict[str, str]) -> None:
        self.act_panel.setText(f"Панель управления / CV / Симулятор ({hotkeys.get('toggle_panel', 'F10')})")
        self.act_map.setText(f"Карта Зоны ({hotkeys.get('toggle_map', 'Alt+M')})")
        self.act_map_clickthrough.setText(
            f"Сквозные клики карты ({hotkeys.get('toggle_map_clickthrough', 'Alt+Shift+M')})"
        )
        self.act_overlay.setText(f"Оверлей включён ({hotkeys.get('toggle_overlay', 'F8')})")
        self.act_minimal.setText(f"Минимальный режим HUD ({hotkeys.get('toggle_minimal', 'F7')})")
        self.act_calibrate.setText(f"Калибровать сетку рамкой ({hotkeys.get('calibrate', 'F9')})")
        self.act_reset.setText(f"Сбросить текущую карту ({hotkeys.get('reset_card', 'F6')})")

    def sync_map_state(self, click_through: bool) -> None:
        self.act_map_clickthrough.blockSignals(True)
        self.act_map_clickthrough.setChecked(bool(click_through))
        self.act_map_clickthrough.blockSignals(False)

    def sync_state(
        self,
        overlay_enabled: bool,
        minimal_mode: bool,
        mode: str,
        safe_manual_mode: bool = False,
        map_click_through: bool | None = None,
    ) -> None:
        self.act_safe_mode.blockSignals(True)
        self.act_safe_mode.setChecked(bool(safe_manual_mode))
        self.act_safe_mode.blockSignals(False)

        if map_click_through is not None:
            self.sync_map_state(map_click_through)

        self.act_overlay.setEnabled(not safe_manual_mode)
        self.act_calibrate.setEnabled(not safe_manual_mode)
        self.act_autodetect.setEnabled(not safe_manual_mode)

        self.act_overlay.setChecked(overlay_enabled and not safe_manual_mode)
        self.act_minimal.setChecked(minimal_mode)
        self.act_mode_auto.setChecked(mode == "auto")
        self.act_mode_snow.setChecked(mode == "snowman")
        self.act_mode_turbo.setChecked(mode == "turbovik")

        if safe_manual_mode:
            status_suffix = "Безопасный ручной режим (без захвата)"
        elif overlay_enabled:
            status_suffix = "Оверлей активен"
        else:
            status_suffix = "Оверлей на паузе"
        self.tray.setToolTip(f"{APP_NAME} v{APP_VERSION} — {status_suffix}")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self.toggle_panel_requested.emit()

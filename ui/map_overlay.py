"""Frameless always-on-top interactive STALZONE map overlay (lazy QtWebEngine).

Key invariants:
- ZERO eager import or instantiation of QtWebEngineWidgets / QtWebEngineCore in module import
  or MapOverlayWindow.__init__() so app startup stays <1s and 0 extra RAM until Alt+M.
- Persistent disk WebEngine profile in config.WEB_PROFILE_DIR (cookies/cache/zoom survive unloads).
- Graceful tactical fallback panel with browser launch if QtWebEngine is unavailable.
- Win32 Ghost Mini-Map click-through (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
  and capture exclusion (WDA_EXCLUDEFROMCAPTURE) without WA_TranslucentBackground.
- Smart RAM/CPU management: freezes/mutes hidden page and auto-unloads QtWebEngine after N minutes.
"""

from __future__ import annotations

import json
import logging
import webbrowser
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizeGrip,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config import (
    DEFAULT_MAP_URL,
    VALID_MAP_PRESETS,
    WEB_PROFILE_DIR,
    AppConfig,
    validate_map_url,
)
from ui import win32_utils

log = logging.getLogger("stalzone.map_overlay")

MIN_WINDOW_W = 320
MIN_WINDOW_H = 220
MINI_MAP_W = 420
MINI_MAP_H = 340
MINI_MAP_MARGIN = 16
HEADER_HEIGHT = 30
RESIZE_EDGE_MARGIN = 5
COMPACT_HEADER_BREAKPOINT = 660

ENGINE_STATE_UNLOADED = "unloaded"
ENGINE_STATE_ACTIVE = "active"
ENGINE_STATE_SLEEPING = "sleeping"
ENGINE_STATE_FALLBACK = "fallback"

COMPACT_MAP_CSS = """
body > header,
body > footer,
.site-header,
.site-footer,
.wiki-header,
.wiki-footer,
nav.navbar,
header.navbar,
.announcement-banner {
    display: none !important;
}
html, body {
    background-color: #0d1117 !important;
}
""".strip()

_STYLE_SHEET = """
QWidget#MapOverlayRoot {
    background-color: #0d1117;
}
QFrame#MapOuterFrame {
    background-color: #0d1117;
    border: 1px solid #242e40;
    border-radius: 2px;
}
QFrame#MapHeaderBar {
    background-color: #141923;
    border-bottom: 1px solid #242e40;
}
QLabel#MapAccentBar {
    background-color: #d99a2b;
    border-radius: 1px;
}
QLabel#MapTitleLabel {
    color: #e6ecf5;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.6px;
}
QLabel#MapOpacityLabel {
    color: #8592a6;
    font-size: 10px;
    font-family: "Consolas", "Cascadia Mono", monospace;
}
QPushButton.mapHeaderBtn {
    background-color: #1a2130;
    color: #cfd8e6;
    border: 1px solid #242e40;
    border-radius: 2px;
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
    min-height: 20px;
}
QPushButton.mapHeaderBtn:hover {
    background-color: #232d42;
    border-color: #34435c;
    color: #e6ecf5;
}
QPushButton.mapHeaderBtn:pressed {
    background-color: #161d2b;
}
QPushButton.mapHeaderBtn[active="true"] {
    background-color: #1f334b;
    border-color: #4d88c4;
    color: #e6ecf5;
}
QPushButton.mapHeaderBtn[ghost="true"] {
    background-color: #3a2c14;
    border-color: #d99a2b;
    color: #f4d38a;
}
QPushButton#MapCloseBtn {
    background-color: #1a2130;
    color: #cfd8e6;
    border: 1px solid #242e40;
    border-radius: 2px;
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
    min-height: 20px;
}
QPushButton#MapCloseBtn:hover {
    background-color: #3c1f24;
    border-color: #c84b4b;
    color: #f6d5d5;
}
QSlider#MapOpacitySlider::groove:horizontal {
    height: 4px;
    background: #1f2838;
    border: 1px solid #2a364b;
    border-radius: 2px;
}
QSlider#MapOpacitySlider::sub-page:horizontal {
    background: #4d88c4;
    border-radius: 2px;
}
QSlider#MapOpacitySlider::handle:horizontal {
    background: #d99a2b;
    border: 1px solid #0d1117;
    width: 10px;
    height: 10px;
    margin: -4px 0;
    border-radius: 2px;
}
QWidget#MapFallbackPanel, QWidget#MapPlaceholderPanel {
    background-color: #0d1117;
}
QLabel#MapFallbackTitle {
    color: #e6ecf5;
    font-size: 14px;
    font-weight: 700;
}
QLabel#MapFallbackDesc {
    color: #8592a6;
    font-size: 12px;
}
QPushButton#MapFallbackOpenBtn {
    background-color: #d99a2b;
    color: #0d1117;
    border: 1px solid #e7b14d;
    border-radius: 3px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton#MapFallbackOpenBtn:hover {
    background-color: #e3a73b;
}
QPushButton#MapFallbackRetryBtn {
    background-color: #1a2130;
    color: #e6ecf5;
    border: 1px solid #2c384e;
    border-radius: 3px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#MapFallbackRetryBtn:hover {
    background-color: #232d42;
    border-color: #4d88c4;
}
"""


def compute_preset_rect(
    preset: str,
    screen_rect: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Compute logical (x, y, w, h) window rect for a named preset inside `screen_rect`.

    Presets:
    - "pda_center": 72% x 76% centered on target monitor
    - "mini_tr": 420 x 340 top-right with 16px margin
    - "mini_tl": 420 x 340 top-left with 16px margin
    """
    sx, sy, sw, sh = (int(screen_rect[0]), int(screen_rect[1]), max(MIN_WINDOW_W, int(screen_rect[2])), max(MIN_WINDOW_H, int(screen_rect[3])))
    norm = str(preset or "pda_center").strip().lower()

    if norm == "mini_tr":
        w = min(MINI_MAP_W, max(MIN_WINDOW_W, sw - MINI_MAP_MARGIN * 2))
        h = min(MINI_MAP_H, max(MIN_WINDOW_H, sh - MINI_MAP_MARGIN * 2))
        x = sx + sw - w - MINI_MAP_MARGIN
        y = sy + MINI_MAP_MARGIN
        return x, y, w, h

    if norm == "mini_tl":
        w = min(MINI_MAP_W, max(MIN_WINDOW_W, sw - MINI_MAP_MARGIN * 2))
        h = min(MINI_MAP_H, max(MIN_WINDOW_H, sh - MINI_MAP_MARGIN * 2))
        x = sx + MINI_MAP_MARGIN
        y = sy + MINI_MAP_MARGIN
        return x, y, w, h

    # Default: "pda_center"
    w = max(MIN_WINDOW_W, min(sw - 24, int(round(sw * 0.72))))
    h = max(MIN_WINDOW_H, min(sh - 24, int(round(sh * 0.76))))
    x = sx + (sw - w) // 2
    y = sy + (sh - h) // 2
    return x, y, w, h


def clamp_rect_to_bounds(
    rect: tuple[int, int, int, int],
    bounds: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Ensure a saved custom window rect stays visible inside desktop `bounds`."""
    x, y, w, h = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    bx, by, bw, bh = (int(bounds[0]), int(bounds[1]), max(MIN_WINDOW_W, int(bounds[2])), max(MIN_WINDOW_H, int(bounds[3])))
    w = max(MIN_WINDOW_W, min(w, bw))
    h = max(MIN_WINDOW_H, min(h, bh))
    max_x = bx + bw - min(w, 120)
    min_x = bx - w + min(w, 120)
    max_y = by + bh - min(h, 60)
    min_y = by
    x = max(min_x, min(x, max_x))
    y = max(min_y, min(y, max_y))
    return x, y, w, h


def _apply_capture_exclusion(hwnd: int, enabled: bool) -> bool:
    """Apply or clear WDA_EXCLUDEFROMCAPTURE via ui.win32_utils."""
    helper = getattr(win32_utils, "set_window_capture_excluded", None)
    if callable(helper):
        try:
            return bool(helper(hwnd, bool(enabled)))
        except Exception:
            return False
    flag = win32_utils.WDA_EXCLUDEFROMCAPTURE if enabled else win32_utils.WDA_NONE
    try:
        return bool(win32_utils.user32.SetWindowDisplayAffinity(hwnd, flag))
    except Exception:
        return False


def _apply_click_through_style(hwnd: int, enabled: bool, opacity: float) -> bool:
    """Toggle WS_EX_TRANSPARENT | WS_EX_NOACTIVATE on `hwnd` safely with LWA_ALPHA."""
    alpha_byte = max(76, min(255, int(round(max(0.30, min(1.0, opacity)) * 255))))
    try:
        cur_style = win32_utils._get_window_long_ptr(hwnd, win32_utils.GWL_EXSTYLE)
        if enabled:
            new_style = (
                cur_style
                | win32_utils.WS_EX_LAYERED
                | win32_utils.WS_EX_TRANSPARENT
                | win32_utils.WS_EX_NOACTIVATE
                | win32_utils.WS_EX_TOOLWINDOW
                | win32_utils.WS_EX_TOPMOST
            )
        else:
            new_style = (
                (cur_style & ~(win32_utils.WS_EX_TRANSPARENT | win32_utils.WS_EX_NOACTIVATE))
                | win32_utils.WS_EX_LAYERED
                | win32_utils.WS_EX_TOOLWINDOW
                | win32_utils.WS_EX_TOPMOST
            )
        win32_utils._set_window_long_ptr(hwnd, win32_utils.GWL_EXSTYLE, new_style)
        win32_utils.user32.SetWindowPos(
            hwnd,
            win32_utils.HWND_TOPMOST,
            0,
            0,
            0,
            0,
            win32_utils.SWP_NOMOVE
            | win32_utils.SWP_NOSIZE
            | win32_utils.SWP_NOACTIVATE
            | win32_utils.SWP_FRAMECHANGED,
        )
        # Always sync LWA_ALPHA after setting WS_EX_LAYERED so opacity=1.0 never turns alpha=0.
        win32_utils.user32.SetLayeredWindowAttributes(
            hwnd, 0, alpha_byte, win32_utils.LWA_ALPHA
        )
        return True
    except Exception:
        return False


def _delete_qt_object(obj: Any) -> None:
    """Deterministically release a Qt/PySide6 object (preventing WebEngine teardown crashes)."""
    if obj is None:
        return
    try:
        import shiboken6

        if shiboken6.isValid(obj):
            shiboken6.delete(obj)
            return
    except Exception:
        pass
    try:
        obj.deleteLater()
    except Exception:
        pass


class _MapHeaderBar(QFrame):
    """Compact 30px draggable tactical header bar for MapOverlayWindow."""

    drag_finished = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("MapHeaderBar")
        self.setFixedHeight(HEADER_HEIGHT)
        self._drag_offset: QPoint | None = None
        self._moved = False

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            if win is not None:
                self._drag_offset = event.globalPosition().toPoint() - win.frameGeometry().topLeft()
                self._moved = False
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            win = self.window()
            if win is not None:
                win.move(event.globalPosition().toPoint() - self._drag_offset)
                self._moved = True
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and event.button() == Qt.MouseButton.LeftButton:
            moved = self._moved
            self._drag_offset = None
            self._moved = False
            if moved:
                self.drag_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class MapOverlayWindow(QWidget):
    """Frameless always-on-top tactical overlay displaying the interactive STALZONE map.

    QtWebEngine is loaded lazily on first `show_map()` / `ensure_web_view()`.
    """

    settings_changed = Signal(dict)
    visibility_changed = Signal(bool)
    click_through_changed = Signal(bool)
    engine_state_changed = Signal(str)  # "unloaded" | "active" | "sleeping" | "fallback"

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        profile_dir: Path | None = None,
        force_fallback: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("MapOverlayRoot")
        self.setWindowTitle("Карта Зоны — STALZONE")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        # Never enable WA_TranslucentBackground: breaks WDA_EXCLUDEFROMCAPTURE and WebEngine GPU.
        self.setMinimumSize(MIN_WINDOW_W, MIN_WINDOW_H)
        self.setMouseTracking(True)
        self.setStyleSheet(_STYLE_SHEET)

        self._profile_dir: Path = Path(profile_dir) if profile_dir is not None else WEB_PROFILE_DIR
        self._force_fallback: bool = bool(force_fallback)

        # Settings state
        self._map_url: str = DEFAULT_MAP_URL
        self._preset: str = "pda_center"
        self._opacity: float = 0.90
        self._click_through: bool = False
        self._exclude_capture: bool = True
        self._compact_css: bool = True
        self._auto_unload_minutes: int = 5
        self._map_rect: list[int] = []
        self._clickthrough_hotkey: str = "Alt+Shift+M"

        # Runtime state
        self._engine_state: str = ENGINE_STATE_UNLOADED
        self.capture_excluded: bool = False
        self._shutting_down: bool = False
        self._programmatic_geom: bool = False
        self._geometry_initialized: bool = False
        self._resize_edges: int = 0
        self._resize_start_pos: QPoint | None = None
        self._resize_start_geom: QRect | None = None

        # Lazy WebEngine handles (strictly None until ensure_web_view())
        self._web_profile: Any = None
        self._web_page: Any = None
        self._web_view: Any = None
        self._last_error: str = ""

        # Timers
        self._auto_unload_timer = QTimer(self)
        self._auto_unload_timer.setSingleShot(True)
        self._auto_unload_timer.timeout.connect(self._on_auto_unload_timeout)

        self._save_geom_timer = QTimer(self)
        self._save_geom_timer.setSingleShot(True)
        self._save_geom_timer.setInterval(250)
        self._save_geom_timer.timeout.connect(self._commit_custom_geometry)

        self._build_ui()
        self.setWindowOpacity(self._opacity)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self._outer_frame = QFrame(self)
        self._outer_frame.setObjectName("MapOuterFrame")
        frame_layout = QVBoxLayout(self._outer_frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        frame_layout.setSpacing(0)

        # Tactical 30px header bar
        self._header_bar = _MapHeaderBar(self._outer_frame)
        self._header_bar.drag_finished.connect(self._on_user_geometry_changed)

        hdr = QHBoxLayout(self._header_bar)
        hdr.setContentsMargins(6, 2, 6, 2)
        hdr.setSpacing(4)

        self._accent_bar = QLabel(self._header_bar)
        self._accent_bar.setObjectName("MapAccentBar")
        self._accent_bar.setFixedSize(3, 14)
        hdr.addWidget(self._accent_bar)

        self._title_label = QLabel("КАРТА ЗОНЫ", self._header_bar)
        self._title_label.setObjectName("MapTitleLabel")
        hdr.addWidget(self._title_label)

        hdr.addSpacing(4)

        # Preset buttons
        self._btn_pda = self._make_header_btn("PDA", "Режим PDA по центру (72% x 76%)")
        self._btn_mini_tr = self._make_header_btn("Мини-П", "Мини-карта в правом верхнем углу")
        self._btn_mini_tl = self._make_header_btn("Мини-Л", "Мини-карта в левом верхнем углу")
        self._btn_pda.clicked.connect(lambda _c=False: self.apply_preset("pda_center"))
        self._btn_mini_tr.clicked.connect(lambda _c=False: self.apply_preset("mini_tr"))
        self._btn_mini_tl.clicked.connect(lambda _c=False: self.apply_preset("mini_tl"))
        hdr.addWidget(self._btn_pda)
        hdr.addWidget(self._btn_mini_tr)
        hdr.addWidget(self._btn_mini_tl)

        hdr.addStretch(1)

        # Opacity slider (30%..100%)
        self._opacity_slider = QSlider(Qt.Orientation.Horizontal, self._header_bar)
        self._opacity_slider.setObjectName("MapOpacitySlider")
        self._opacity_slider.setRange(30, 100)
        self._opacity_slider.setValue(int(round(self._opacity * 100)))
        self._opacity_slider.setFixedWidth(64)
        self._opacity_slider.setToolTip("Прозрачность окна карты (30%–100%)")
        self._opacity_slider.valueChanged.connect(self._on_opacity_slider_changed)
        self._opacity_slider.sliderReleased.connect(self._on_opacity_slider_committed)
        hdr.addWidget(self._opacity_slider)

        self._opacity_label = QLabel(f"{int(round(self._opacity * 100))}%", self._header_bar)
        self._opacity_label.setObjectName("MapOpacityLabel")
        self._opacity_label.setFixedWidth(30)
        hdr.addWidget(self._opacity_label)

        # Action buttons
        self._btn_clickthrough = self._make_header_btn(
            f"Сквозные ({self._clickthrough_hotkey})",
            f"Сквозные клики ({self._clickthrough_hotkey}) — мышь проходит сквозь карту в игру",
        )
        self._btn_clickthrough.clicked.connect(lambda _c=False: self.toggle_click_through())
        hdr.addWidget(self._btn_clickthrough)

        self._btn_reload = self._make_header_btn("Обновить", "Перезагрузить карту")
        self._btn_reload.clicked.connect(lambda _c=False: self.reload_map())
        hdr.addWidget(self._btn_reload)

        self._btn_home = self._make_header_btn("Домой", "Вернуться на стартовую страницу карты")
        self._btn_home.clicked.connect(lambda _c=False: self.go_home())
        hdr.addWidget(self._btn_home)

        self._btn_close = QPushButton("Закрыть", self._header_bar)
        self._btn_close.setObjectName("MapCloseBtn")
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.setToolTip("Скрыть окно карты")
        self._btn_close.clicked.connect(lambda _c=False: self.hide_map())
        hdr.addWidget(self._btn_close)

        frame_layout.addWidget(self._header_bar)

        # Content stack: 0 = placeholder (unloaded), 1 = fallback panel, 2 = WebEngineView (lazy)
        self._content_stack = QStackedWidget(self._outer_frame)
        self._content_stack.setContentsMargins(0, 0, 0, 0)

        self._placeholder_panel = self._build_placeholder_panel()
        self._fallback_panel = self._build_fallback_panel()
        self._content_stack.addWidget(self._placeholder_panel)
        self._content_stack.addWidget(self._fallback_panel)
        self._content_stack.setCurrentWidget(self._placeholder_panel)

        frame_layout.addWidget(self._content_stack, 1)
        root_layout.addWidget(self._outer_frame)

        # Corner resize grip (hidden in click-through mode)
        self._size_grip = QSizeGrip(self)
        self._size_grip.setFixedSize(14, 14)
        self._size_grip.setToolTip("Изменить размер окна карты")
        self._size_grip.raise_()

        self._sync_preset_buttons()
        self._update_header_compactness()

    def _make_header_btn(self, text: str, tooltip: str) -> QPushButton:
        btn = QPushButton(text, self._header_bar)
        btn.setProperty("class", "mapHeaderBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tooltip)
        return btn

    def _build_placeholder_panel(self) -> QWidget:
        panel = QWidget(self._outer_frame)
        panel.setObjectName("MapPlaceholderPanel")
        layout = QVBoxLayout(panel)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl = QLabel("Карта не загружена (0 МБ ОЗУ)", panel)
        lbl.setObjectName("MapFallbackDesc")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(lbl)
        return panel

    def _build_fallback_panel(self) -> QWidget:
        panel = QWidget(self._outer_frame)
        panel.setObjectName("MapFallbackPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Встроенный движок карты недоступен", panel)
        title.setObjectName("MapFallbackTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        self._fallback_desc = QLabel(
            "Модуль QtWebEngine не удалось инициализировать.\n"
            "Вы можете открыть интерактивную карту STALZONE во внешнем браузере.",
            panel,
        )
        self._fallback_desc.setObjectName("MapFallbackDesc")
        self._fallback_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._fallback_desc.setWordWrap(True)
        layout.addWidget(self._fallback_desc)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._btn_open_browser = QPushButton("Открыть stalzone.wiki/maps в браузере", panel)
        self._btn_open_browser.setObjectName("MapFallbackOpenBtn")
        self._btn_open_browser.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_open_browser.clicked.connect(lambda _c=False: self.open_in_browser())
        btn_row.addWidget(self._btn_open_browser)

        self._btn_retry_engine = QPushButton("Повторить загрузку", panel)
        self._btn_retry_engine.setObjectName("MapFallbackRetryBtn")
        self._btn_retry_engine.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_retry_engine.clicked.connect(lambda _c=False: self._retry_web_engine())
        btn_row.addWidget(self._btn_retry_engine)

        layout.addLayout(btn_row)
        return panel

    # ------------------------------------------------------------------
    # Engine State & Lazy QtWebEngine Initialization
    # ------------------------------------------------------------------
    def engine_state(self) -> str:
        """Return current engine state: 'unloaded', 'active', 'sleeping', or 'fallback'."""
        return self._engine_state

    def is_click_through(self) -> bool:
        return self._click_through

    def _set_engine_state(self, new_state: str) -> None:
        if new_state != self._engine_state:
            self._engine_state = new_state
            self.engine_state_changed.emit(new_state)

    def ensure_web_view(self) -> bool:
        """Lazily import & instantiate QtWebEngine on first map display.

        Returns True if WebEngine is ready, False if fallback panel is active.
        """
        if self._shutting_down:
            return False
        if self._web_view is not None:
            return True
        if self._force_fallback:
            self._activate_fallback("Режим резервной панели (WebEngine отключён).")
            return False

        try:
            from PySide6.QtWebEngineCore import (
                QWebEnginePage,
                QWebEngineProfile,
                QWebEngineSettings,
            )
            from PySide6.QtWebEngineWidgets import QWebEngineView

            class _MapWebPage(QWebEnginePage):
                """Custom page that keeps target=_blank links inside the map or browser."""

                def __init__(self, profile: Any, owner: MapOverlayWindow) -> None:
                    super().__init__(profile, None)
                    self._owner = owner

                def createWindow(self, _window_type: Any) -> Any:  # noqa: N802
                    # Keep navigation inside the same page instead of spawning unmanaged windows.
                    return self

            self._profile_dir.mkdir(parents=True, exist_ok=True)
            cache_dir = self._profile_dir / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)

            profile = QWebEngineProfile("stalzone_map", None)
            profile.setPersistentStoragePath(str(self._profile_dir))
            profile.setCachePath(str(cache_dir))
            profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies
            )

            page = _MapWebPage(profile, self)
            page.setBackgroundColor(QColor("#0d1117"))

            settings = page.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)

            view = QWebEngineView(self._content_stack)
            view.setPage(page)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
            page.loadFinished.connect(self._on_page_load_finished)

            self._web_profile = profile
            self._web_page = page
            self._web_view = view

            self._content_stack.addWidget(view)
            self._content_stack.setCurrentWidget(view)
            self._last_error = ""

            view.setUrl(QUrl(self._map_url))
            self._set_engine_state(ENGINE_STATE_ACTIVE)
            return True
        except Exception as exc:
            log.warning("QtWebEngine unavailable, using fallback panel: %s", exc)
            self._activate_fallback(f"Не удалось запустить встроенную карту: {exc}")
            return False

    def _activate_fallback(self, reason: str) -> None:
        self._last_error = reason
        self._fallback_desc.setText(
            f"{reason}\nВы можете открыть карту STALZONE во внешнем браузере."
        )
        self._content_stack.setCurrentWidget(self._fallback_panel)
        self._set_engine_state(ENGINE_STATE_FALLBACK)

    def _retry_web_engine(self) -> None:
        self._force_fallback = False
        self._set_engine_state(ENGINE_STATE_UNLOADED)
        self.ensure_web_view()

    def _on_page_load_finished(self, ok: bool) -> None:
        if not ok or self._web_page is None:
            return
        self._apply_compact_css_to_page()

    def _apply_compact_css_to_page(self) -> None:
        if self._web_page is None:
            return
        try:
            if self._compact_css:
                css_json = json.dumps(COMPACT_MAP_CSS)
                js = (
                    "(function(){"
                    "var id='stalzone-solver-compact-css';"
                    "var el=document.getElementById(id);"
                    "if(!el){el=document.createElement('style');el.id=id;"
                    "(document.head||document.documentElement).appendChild(el);}"
                    f"el.textContent={css_json};"
                    "})();"
                )
            else:
                js = (
                    "(function(){"
                    "var el=document.getElementById('stalzone-solver-compact-css');"
                    "if(el&&el.parentNode){el.parentNode.removeChild(el);}"
                    "})();"
                )
            self._web_page.runJavaScript(js)
        except Exception:
            pass

    def _pause_web_engine(self) -> None:
        if self._web_view is None or self._web_page is None:
            return
        try:
            self._web_page.setAudioMuted(True)
        except Exception:
            pass
        try:
            self._web_view.setVisible(False)
        except Exception:
            pass
        try:
            from PySide6.QtWebEngineCore import QWebEnginePage

            if hasattr(self._web_page, "setLifecycleState") and hasattr(
                QWebEnginePage, "LifecycleState"
            ):
                self._web_page.setLifecycleState(QWebEnginePage.LifecycleState.Frozen)
        except Exception:
            pass

    def _resume_web_engine(self) -> None:
        if self._web_view is None or self._web_page is None:
            return
        try:
            self._web_view.setVisible(True)
        except Exception:
            pass
        try:
            from PySide6.QtWebEngineCore import QWebEnginePage

            if hasattr(self._web_page, "setLifecycleState") and hasattr(
                QWebEnginePage, "LifecycleState"
            ):
                self._web_page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
        except Exception:
            pass
        try:
            self._web_page.setAudioMuted(False)
        except Exception:
            pass
        self._content_stack.setCurrentWidget(self._web_view)

    def _on_auto_unload_timeout(self) -> None:
        if not self.isVisible() and self._web_view is not None:
            log.info("Auto-unloading QtWebEngine after %d hidden minute(s)", self._auto_unload_minutes)
            self.unload_engine()

    def unload_engine(self) -> bool:
        """Destroy QWebEngineView/Page/Profile cleanly to terminate QtWebEngineProcess and free RAM.

        Persistent cookies, localStorage, and HTTP cache remain safely on disk in `WEB_PROFILE_DIR`.
        Returns True if an active/sleeping WebEngine instance was unloaded.
        """
        self._auto_unload_timer.stop()
        was_visible = self.isVisible()

        if self._web_view is None and self._web_page is None and self._web_profile is None:
            return False

        if was_visible and not self._shutting_down:
            self.hide()
            self.visibility_changed.emit(False)

        view = self._web_view
        page = self._web_page
        profile = self._web_profile
        self._web_view = None
        self._web_page = None
        self._web_profile = None

        if page is not None:
            try:
                page.loadFinished.disconnect(self._on_page_load_finished)
            except Exception:
                pass
        if view is not None:
            try:
                view.stop()
            except Exception:
                pass
            try:
                self._content_stack.removeWidget(view)
                view.hide()
                view.setParent(None)
            except Exception:
                pass

        # Strict Qt6 WebEngine teardown order: view -> page -> profile.
        _delete_qt_object(view)
        _delete_qt_object(page)
        _delete_qt_object(profile)

        self._content_stack.setCurrentWidget(self._placeholder_panel)
        self._set_engine_state(ENGINE_STATE_UNLOADED)
        return True

    def shutdown(self) -> None:
        """Stop timers and cleanly destroy WebEngine resources before QApplication exit."""
        if self._shutting_down:
            return
        self._shutting_down = True
        self._auto_unload_timer.stop()
        self._save_geom_timer.stop()
        try:
            self.hide()
        except Exception:
            pass
        self.unload_engine()
        try:
            self.close()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Public Configuration & Control API
    # ------------------------------------------------------------------
    def apply_config(self, cfg: AppConfig) -> None:
        """Synchronize overlay settings from an AppConfig instance."""
        new_url = validate_map_url(getattr(cfg, "map_url", DEFAULT_MAP_URL), DEFAULT_MAP_URL)
        url_changed = new_url != self._map_url
        self._map_url = new_url

        hotkeys = getattr(cfg, "hotkeys", None)
        if isinstance(hotkeys, dict):
            hk = str(hotkeys.get("toggle_map_clickthrough", "Alt+Shift+M")).strip()
            if hk:
                self._clickthrough_hotkey = hk

        preset = str(getattr(cfg, "map_preset", "pda_center")).strip().lower()
        if preset not in VALID_MAP_PRESETS:
            preset = "pda_center"
        self._preset = preset

        raw_rect = getattr(cfg, "map_rect", [])
        self._map_rect = list(raw_rect) if isinstance(raw_rect, list) and len(raw_rect) == 4 else []

        self.set_opacity(float(getattr(cfg, "map_opacity", 0.90)), emit_settings=False)
        self.set_exclude_capture(bool(getattr(cfg, "map_exclude_capture", True)))
        self.set_compact_css(bool(getattr(cfg, "map_compact_css", True)))
        self.set_auto_unload_minutes(int(getattr(cfg, "map_auto_unload_minutes", 5)))
        self.set_click_through(bool(getattr(cfg, "map_click_through", False)), emit_settings=False)

        if self._preset == "custom" and len(self._map_rect) == 4:
            self._apply_custom_rect(self._map_rect)
        else:
            self.apply_preset(self._preset if self._preset != "custom" else "pda_center", emit_settings=False)

        if url_changed and self._web_view is not None:
            self._web_view.setUrl(QUrl(self._map_url))

        self._update_header_compactness()

    def show_map(self) -> None:
        """Show the map overlay, lazily initializing or resuming QtWebEngine."""
        if self._shutting_down:
            return
        self._auto_unload_timer.stop()

        if not self._geometry_initialized:
            if self._preset == "custom" and len(self._map_rect) == 4:
                self._apply_custom_rect(self._map_rect)
            else:
                self.apply_preset(
                    self._preset if self._preset != "custom" else "pda_center",
                    emit_settings=False,
                )

        if self._web_view is None and self._engine_state != ENGINE_STATE_FALLBACK:
            self.ensure_web_view()
        elif self._web_view is not None:
            self._resume_web_engine()
            self._set_engine_state(ENGINE_STATE_ACTIVE)

        self._sync_chrome_for_click_through()
        self.show()
        if not self._click_through:
            self.raise_()
        self._apply_win32_flags()
        self.visibility_changed.emit(True)

    def hide_map(self) -> None:
        """Hide the map overlay, freeze/mute WebEngine, and schedule RAM auto-unload."""
        was_visible = self.isVisible()
        self.hide()

        if self._web_view is not None:
            self._pause_web_engine()
            self._set_engine_state(ENGINE_STATE_SLEEPING)
            if self._auto_unload_minutes > 0:
                self._auto_unload_timer.start(self._auto_unload_minutes * 60 * 1000)
            else:
                self._auto_unload_timer.stop()

        if was_visible:
            self.visibility_changed.emit(False)

    def toggle_visible(self) -> bool:
        """Toggle map overlay visibility and return the new visible state."""
        if self.isVisible():
            self.hide_map()
            return False
        self.show_map()
        return True

    def set_click_through(self, enabled: bool, *, emit_settings: bool = True) -> None:
        """Enable or disable Ghost Mini-Map click-through mode."""
        new_val = bool(enabled)
        changed = new_val != self._click_through
        self._click_through = new_val
        self._sync_chrome_for_click_through()
        if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
            self._apply_win32_flags()
        if changed:
            self.click_through_changed.emit(new_val)
            if emit_settings:
                self.settings_changed.emit({"map_click_through": new_val})

    def toggle_click_through(self) -> bool:
        """Toggle click-through mode and return the new state."""
        self.set_click_through(not self._click_through, emit_settings=True)
        return self._click_through

    def apply_preset(self, preset: str, *, emit_settings: bool = True) -> None:
        """Move and resize the window to one of the monitor-aware presets."""
        norm = str(preset or "pda_center").strip().lower()
        if norm == "custom" and len(self._map_rect) == 4:
            self._preset = "custom"
            self._apply_custom_rect(self._map_rect)
            self._sync_preset_buttons()
            if emit_settings:
                self.settings_changed.emit({"map_preset": "custom", "map_rect": list(self._map_rect)})
            return

        if norm not in ("pda_center", "mini_tr", "mini_tl"):
            norm = "pda_center"

        self._preset = norm
        screen_rect = self._target_screen_available_rect()
        x, y, w, h = compute_preset_rect(norm, screen_rect)
        self._set_geometry_programmatic(x, y, w, h)
        self._sync_preset_buttons()
        if emit_settings:
            self.settings_changed.emit({"map_preset": self._preset, "map_rect": [x, y, w, h]})

    def set_opacity(self, opacity: float, *, emit_settings: bool = True) -> None:
        """Clamp and apply overlay opacity in [0.30, 1.00]."""
        try:
            val = float(opacity)
        except (TypeError, ValueError):
            val = 0.90
        clamped = round(max(0.30, min(1.00, val)), 2)
        changed = abs(clamped - self._opacity) > 1e-6
        self._opacity = clamped
        self.setWindowOpacity(clamped)

        pct = int(round(clamped * 100))
        if self._opacity_slider.value() != pct:
            self._opacity_slider.blockSignals(True)
            self._opacity_slider.setValue(pct)
            self._opacity_slider.blockSignals(False)
        self._opacity_label.setText(f"{pct}%")

        if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
            self._apply_win32_flags()
        if changed and emit_settings:
            self.settings_changed.emit({"map_opacity": clamped})

    def set_url(self, url: str, *, reload_now: bool = True, emit_settings: bool = False) -> str:
        """Validate and set map URL; returns the validated URL."""
        validated = validate_map_url(url, DEFAULT_MAP_URL)
        changed = validated != self._map_url
        self._map_url = validated
        if reload_now and self._web_view is not None:
            self._web_view.setUrl(QUrl(validated))
        if changed and emit_settings:
            self.settings_changed.emit({"map_url": validated})
        return validated

    def set_exclude_capture(self, enabled: bool) -> bool:
        """Toggle WDA_EXCLUDEFROMCAPTURE so OBS/mss cannot capture the map overlay."""
        self._exclude_capture = bool(enabled)
        if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
            hwnd = int(self.winId())
            ok = _apply_capture_exclusion(hwnd, self._exclude_capture)
            if self._exclude_capture:
                self.capture_excluded = bool(
                    ok or win32_utils.get_window_display_affinity(hwnd) == win32_utils.WDA_EXCLUDEFROMCAPTURE
                )
            else:
                self.capture_excluded = False
            return ok
        self.capture_excluded = False
        return True

    def set_compact_css(self, enabled: bool) -> None:
        """Enable or disable compact wiki CSS injection."""
        self._compact_css = bool(enabled)
        self._apply_compact_css_to_page()

    def set_auto_unload_minutes(self, minutes: int) -> None:
        """Set hidden auto-unload timeout in minutes (0 = disabled, max 60)."""
        try:
            m = int(minutes)
        except (TypeError, ValueError):
            m = 5
        self._auto_unload_minutes = max(0, min(60, m))
        if self._auto_unload_minutes == 0:
            self._auto_unload_timer.stop()
        elif not self.isVisible() and self._web_view is not None:
            self._auto_unload_timer.start(self._auto_unload_minutes * 60 * 1000)

    def reload_map(self) -> None:
        """Reload the currently loaded map page."""
        if self._web_view is not None:
            self._web_view.reload()
        elif self._engine_state == ENGINE_STATE_FALLBACK:
            self._retry_web_engine()

    def go_home(self) -> None:
        """Navigate back to the configured map URL."""
        if self._web_view is not None:
            self._web_view.setUrl(QUrl(self._map_url))

    def reset_position(self) -> None:
        """Reset custom geometry back to centered PDA preset on the active monitor."""
        self._map_rect = []
        self.apply_preset("pda_center", emit_settings=True)

    def open_in_browser(self) -> bool:
        """Open the configured STALZONE map URL in the user's default browser."""
        try:
            return bool(webbrowser.open(self._map_url))
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Internal Helpers & Win32 Sync
    # ------------------------------------------------------------------
    def _target_screen_available_rect(self) -> tuple[int, int, int, int]:
        screen = None
        if self._geometry_initialized:
            screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QGuiApplication.screenAt(QCursor.pos())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is not None:
            r = screen.availableGeometry()
            return int(r.x()), int(r.y()), int(r.width()), int(r.height())
        return win32_utils.get_primary_monitor_rect()

    def _virtual_desktop_bounds(self) -> tuple[int, int, int, int]:
        screens = QGuiApplication.screens()
        if screens:
            union = QRect()
            for s in screens:
                union = union.united(s.availableGeometry())
            if union.width() > 0 and union.height() > 0:
                return int(union.x()), int(union.y()), int(union.width()), int(union.height())
        return win32_utils.get_virtual_screen_rect()

    def _apply_custom_rect(self, rect: list[int]) -> None:
        bounds = self._virtual_desktop_bounds()
        x, y, w, h = clamp_rect_to_bounds((rect[0], rect[1], rect[2], rect[3]), bounds)
        self._map_rect = [x, y, w, h]
        self._set_geometry_programmatic(x, y, w, h)

    def _set_geometry_programmatic(self, x: int, y: int, w: int, h: int) -> None:
        self._programmatic_geom = True
        try:
            self.setGeometry(int(x), int(y), int(w), int(h))
            self._geometry_initialized = True
        finally:
            self._programmatic_geom = False
        self._reposition_size_grip()
        self._update_header_compactness()

    def _sync_chrome_for_click_through(self) -> None:
        show_chrome = not self._click_through
        self._header_bar.setVisible(show_chrome)
        self._size_grip.setVisible(show_chrome)
        self._btn_clickthrough.setProperty("ghost", "true" if self._click_through else "false")
        self._btn_clickthrough.style().unpolish(self._btn_clickthrough)
        self._btn_clickthrough.style().polish(self._btn_clickthrough)

    def _sync_preset_buttons(self) -> None:
        mapping = {
            "pda_center": self._btn_pda,
            "mini_tr": self._btn_mini_tr,
            "mini_tl": self._btn_mini_tl,
        }
        for key, btn in mapping.items():
            btn.setProperty("active", "true" if self._preset == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _update_header_compactness(self) -> None:
        compact = self.width() < COMPACT_HEADER_BREAKPOINT
        if compact:
            self._title_label.setText("Зона")
            self._opacity_slider.setFixedWidth(48)
            self._opacity_label.setVisible(False)
            self._btn_clickthrough.setText("Сквоз.")
            self._btn_reload.setText("Обн.")
            self._btn_home.setText("Дом")
            self._btn_close.setText("X")
        else:
            self._title_label.setText("КАРТА ЗОНЫ")
            self._opacity_slider.setFixedWidth(68)
            self._opacity_label.setVisible(True)
            self._btn_clickthrough.setText(f"Сквозные ({self._clickthrough_hotkey})")
            self._btn_reload.setText("Обновить")
            self._btn_home.setText("Домой")
            self._btn_close.setText("Закрыть")
        self._btn_clickthrough.setToolTip(
            f"Сквозные клики ({self._clickthrough_hotkey}) — клики проходят в игру"
        )

    def _reposition_size_grip(self) -> None:
        g_w = self._size_grip.width()
        g_h = self._size_grip.height()
        self._size_grip.move(max(0, self.width() - g_w - 2), max(0, self.height() - g_h - 2))
        self._size_grip.raise_()

    def _apply_win32_flags(self) -> None:
        try:
            hwnd = int(self.winId())
        except Exception:
            return
        if not hwnd:
            return
        _apply_click_through_style(hwnd, self._click_through, self._opacity)
        ok = _apply_capture_exclusion(hwnd, self._exclude_capture)
        if self._exclude_capture:
            self.capture_excluded = bool(
                ok or win32_utils.get_window_display_affinity(hwnd) == win32_utils.WDA_EXCLUDEFROMCAPTURE
            )
        else:
            self.capture_excluded = False

    def _on_opacity_slider_changed(self, value: int) -> None:
        self.set_opacity(value / 100.0, emit_settings=False)

    def _on_opacity_slider_committed(self) -> None:
        self.settings_changed.emit({"map_opacity": self._opacity})

    def _on_user_geometry_changed(self) -> None:
        if self._programmatic_geom or self._shutting_down:
            return
        self._commit_custom_geometry()

    def _commit_custom_geometry(self) -> None:
        if self._programmatic_geom or self._shutting_down:
            return
        g = self.geometry()
        rect = [int(g.x()), int(g.y()), int(g.width()), int(g.height())]
        if rect == self._map_rect and self._preset == "custom":
            return
        self._preset = "custom"
        self._map_rect = rect
        self._sync_preset_buttons()
        self.settings_changed.emit({"map_preset": "custom", "map_rect": list(rect)})

    # ------------------------------------------------------------------
    # Qt Events (show, resize, frameless edge resize, close)
    # ------------------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._reposition_size_grip()
        self._update_header_compactness()
        self._apply_win32_flags()
        QTimer.singleShot(0, self._apply_win32_flags)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._reposition_size_grip()
        self._update_header_compactness()
        if not self._programmatic_geom and self.isVisible() and not self._shutting_down:
            self._save_geom_timer.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._shutting_down:
            event.accept()
            return
        # Closing the frameless map window hides it cleanly instead of terminating the app.
        event.ignore()
        self.hide_map()

    def _detect_resize_edges(self, pos: QPoint) -> int:
        if self._click_through:
            return 0
        m = RESIZE_EDGE_MARGIN
        edges = 0
        if pos.x() <= m:
            edges |= 1  # left
        elif pos.x() >= self.width() - m:
            edges |= 2  # right
        if pos.y() <= m:
            edges |= 4  # top
        elif pos.y() >= self.height() - m:
            edges |= 8  # bottom
        return edges

    def _cursor_for_edges(self, edges: int) -> Qt.CursorShape:
        if edges in (1 | 4, 2 | 8):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in (2 | 4, 1 | 8):
            return Qt.CursorShape.SizeBDiagCursor
        if edges in (1, 2):
            return Qt.CursorShape.SizeHorCursor
        if edges in (4, 8):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._click_through and event.button() == Qt.MouseButton.LeftButton:
            edges = self._detect_resize_edges(event.position().toPoint())
            if edges:
                self._resize_edges = edges
                self._resize_start_pos = event.globalPosition().toPoint()
                self._resize_start_geom = QRect(self.geometry())
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._resize_edges and self._resize_start_pos is not None and self._resize_start_geom is not None:
            delta = event.globalPosition().toPoint() - self._resize_start_pos
            g = QRect(self._resize_start_geom)
            if self._resize_edges & 1:
                new_left = min(g.right() - MIN_WINDOW_W + 1, g.left() + delta.x())
                g.setLeft(new_left)
            if self._resize_edges & 2:
                g.setWidth(max(MIN_WINDOW_W, self._resize_start_geom.width() + delta.x()))
            if self._resize_edges & 4:
                new_top = min(g.bottom() - MIN_WINDOW_H + 1, g.top() + delta.y())
                g.setTop(new_top)
            if self._resize_edges & 8:
                g.setHeight(max(MIN_WINDOW_H, self._resize_start_geom.height() + delta.y()))
            self.setGeometry(g)
            event.accept()
            return
        edges = self._detect_resize_edges(event.position().toPoint())
        self.setCursor(self._cursor_for_edges(edges))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._resize_edges and event.button() == Qt.MouseButton.LeftButton:
            self._resize_edges = 0
            self._resize_start_pos = None
            self._resize_start_geom = None
            self._on_user_geometry_changed()
            event.accept()
            return
        super().mouseReleaseEvent(event)

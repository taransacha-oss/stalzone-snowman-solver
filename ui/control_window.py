"""Companion Control Window: Manual Mode & CV Debugger, Rich Session Stats & Charts,
Pattern Analytics Lab, Interactive Trainer & Benchmark, Settings & Diagnostics,
and Interactive Zone Map Controller (STALZONE Tactical PDA v1.1.0).
"""

from __future__ import annotations

import csv
import os
import random
import statistics
import webbrowser
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import delete as shiboken_delete, isValid as shiboken_is_valid

from config import DATA_DIR, DEFAULT_MAP_URL, AppConfig
from diagnostics.reporter import (
    build_github_dataset_issue_url,
    export_anonymized_community_dataset,
)
from solver.benchmark import (
    StrategyReport,
    play_community_diamond,
    play_greedy_max_p,
    play_optimal,
    play_random,
)
from solver.engine import ALL_HYPOTHESES, OUTCOME_TABLE, SnowmanSolver
from solver.models import (
    COLS,
    NUM_CELLS,
    BoardState,
    CellObservation,
    Rarity,
    SolverResult,
)
from storage.analytics_store import BoardAnalyticsRecord, BoardAnalyticsStore
from storage.pattern_analyzer import (
    AdaptiveCVReport,
    analyze_boards,
    evaluate_adaptive_prior_cv,
)
from storage.stats_store import CardRecord, StatsStore, compute_detailed_stats
from ui.charts import ClicksHistogramWidget, RollingTrendWidget
from ui.icons import (
    BLUE_ICON_COLOR,
    DEFAULT_ICON_COLOR,
    GOLD_ICON_COLOR,
    GREEN_ICON_COLOR,
    MUTED_ICON_COLOR,
    get_icon,
)
from ui.replay_dialog import BoardReplayDialog
from ui.snowfall import SnowfallOverlayWidget, normalize_snowfall_intensity
from ui.themes import (
    THEME_DARK,
    THEME_WINTER,
    get_theme_palette,
    get_theme_stylesheet,
    normalize_theme_name,
)
from ui.win32_utils import parse_hotkey_string
from ui.winter_widgets import UpdateBanner, WinterHeaderBanner
from version import APP_NAME, APP_VERSION, LICENSE_NAME, REPO_URL
from vision.cell_classifier import CellClassifier, CellDebugInfo
from vision.grid_detector import GridDetector, compute_cell_rects

# Click cycle for manual override / manual mode cells:
# (opened, bg, border)
MANUAL_CYCLE: list[CellObservation] = [
    CellObservation(False, Rarity.UNKNOWN, Rarity.UNKNOWN, 1.0),
    CellObservation(True, Rarity.GRAY, Rarity.GRAY, 1.0),
    CellObservation(True, Rarity.GRAY, Rarity.YELLOW, 1.0),
    CellObservation(True, Rarity.YELLOW, Rarity.GRAY, 1.0),
    CellObservation(True, Rarity.YELLOW, Rarity.YELLOW, 1.0),
]

_SNOWFALL_ITEMS: tuple[tuple[str, str], ...] = (
    ("light", "Лёгкий"),
    ("medium", "Средний"),
    ("blizzard", "Метель"),
)

_MAP_PRESET_ITEMS: tuple[tuple[str, str], ...] = (
    ("pda_center", "PDA по центру"),
    ("mini_tr", "Мини-карта справа"),
    ("mini_tl", "Мини-карта слева"),
    ("custom", "Свой размер"),
)

_MAP_UNLOAD_ITEMS: tuple[tuple[int, str], ...] = (
    (0, "Выкл"),
    (2, "2 мин"),
    (5, "5 мин"),
    (15, "15 мин"),
)


class CellTileButton(QPushButton):
    """Clickable 5x6 tile button supporting left-click cycle and right-click reset."""

    right_clicked = Signal(int)
    left_clicked = Signal(int)

    def __init__(self, index: int) -> None:
        super().__init__()
        self.index = index
        self.setFixedSize(78, 70)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self.right_clicked.emit(self.index)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.left_clicked.emit(self.index)
            return
        super().mousePressEvent(event)


class _BenchmarkCancelled(Exception):
    """Internal sentinel raised inside progress_cb to stop a running benchmark cleanly."""


class BenchmarkThread(QThread):
    """Background Monte Carlo benchmark runner with cooperative cancellation & error reporting."""

    progress = Signal(int, int)
    finished_reports = Signal(list)
    cancelled = Signal()
    failed = Signal(str)

    def __init__(self, num_games: int) -> None:
        super().__init__()
        self.num_games = num_games

    def run(self) -> None:
        try:
            num_games = max(1, int(self.num_games))
            rng = random.Random(2026)
            hyps = [rng.randrange(len(ALL_HYPOTHESES)) for _ in range(num_games)]
            rand_rng = random.Random(2027)
            solver_opt = SnowmanSolver(use_opening_book=True)

            random_clicks: list[int] = []
            greedy_clicks: list[int] = []
            diamond_clicks: list[int] = []
            optimal_clicks: list[int] = []
            random_ms = greedy_ms = diamond_ms = optimal_ms = 0.0

            for idx, h in enumerate(hyps):
                if self.isInterruptionRequested():
                    raise _BenchmarkCancelled()

                rc, rms = play_random(h, rand_rng)
                random_clicks.append(rc)
                random_ms += rms

                gc, gms = play_greedy_max_p(h)
                greedy_clicks.append(gc)
                greedy_ms += gms

                dc, dms = play_community_diamond(h)
                diamond_clicks.append(dc)
                diamond_ms += dms

                if self.isInterruptionRequested():
                    raise _BenchmarkCancelled()

                oc, oms = play_optimal(h, solver_opt, use_cache=True)
                optimal_clicks.append(oc)
                optimal_ms += oms

                if (idx + 1) % 5 == 0 or idx + 1 == num_games:
                    self.progress.emit(idx + 1, num_games)

            if self.isInterruptionRequested():
                self.cancelled.emit()
                return

            def _summarize(name: str, arr: list[int], total_ms: float) -> StrategyReport:
                s = sorted(arr)
                total_moves = max(1, sum(arr))
                return StrategyReport(
                    name=name,
                    games=len(arr),
                    mean_clicks=statistics.mean(arr),
                    median_clicks=statistics.median(arr),
                    p90_clicks=float(np.percentile(s, 90)),
                    min_clicks=s[0],
                    max_clicks=s[-1],
                    avg_move_ms=total_ms / total_moves,
                    clicks_list=arr,
                )

            reports = [
                _summarize("Случайные клики", random_clicks, random_ms),
                _summarize("Наивный максимум %", greedy_clicks, greedy_ms),
                _summarize("Схема «Ромб» + %", diamond_clicks, diamond_ms),
                _summarize("Наш Optimal Solver (Expectimax + Exact DP)", optimal_clicks, optimal_ms),
            ]
            self.finished_reports.emit(reports)
        except _BenchmarkCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class AdaptiveCVThread(QThread):
    """Background K-fold cross-validation comparing Uniform vs Adaptive Empirical Prior."""

    progress = Signal(int, int)
    finished_report = Signal(object)
    failed = Signal(str)

    def __init__(self, records: list, alpha: float) -> None:
        super().__init__()
        self._records = list(records)
        self._alpha = float(alpha)

    def run(self) -> None:
        def _on_progress(done: int, total: int) -> None:
            if self.isInterruptionRequested():
                raise _BenchmarkCancelled()
            self.progress.emit(done, total)

        try:
            rep = evaluate_adaptive_prior_cv(
                self._records,
                alpha=self._alpha,
                progress_cb=_on_progress,
            )
            if not self.isInterruptionRequested():
                self.finished_report.emit(rep)
        except _BenchmarkCancelled:
            pass
        except Exception as exc:
            self.failed.emit(str(exc))


class AboutDialog(QDialog):
    """Clean 'О программе' dialog with version, MIT license, GitHub link, and fan disclaimer."""

    def __init__(self, theme_name: str = THEME_WINTER, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"О программе — {APP_NAME}")
        self.setFixedSize(520, 360)
        self.setStyleSheet(get_theme_stylesheet(theme_name))

        p = get_theme_palette(theme_name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        title = QLabel(f"{APP_NAME} v{APP_VERSION}")
        title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {p['text_primary']};")
        lay.addWidget(title)

        sub = QLabel(
            f"Открытый оптимальный байесовский калькулятор для мини-игры «Лотерея Снеговика».\n"
            f"Лицензия: {LICENSE_NAME} Open Source"
        )
        sub.setWordWrap(True)
        lay.addWidget(sub)

        gh_lbl = QLabel(
            f'Репозиторий GitHub: <a href="{REPO_URL}" style="color:{p["accent_gold_soft"]};">{REPO_URL}</a>'
        )
        gh_lbl.setOpenExternalLinks(True)
        lay.addWidget(gh_lbl)

        card = QFrame()
        card.setObjectName("glassPanel")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(6)
        disc_title = QLabel("Отказ от ответственности и безопасность")
        disc_title.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        disc_title.setStyleSheet(f"color: {p['accent_gold_soft']};")
        disc_body = QLabel(
            "• Неофициальная фанатская утилита с открытым исходным кодом, не связанная с EXBO / STALCRAFT / STALZONE.\n"
            "• В интерфейсе используется только оригинальная процедурная векторная графика (QPainter).\n"
            "• Программа 100% пассивна: без автокликов, без чтения памяти игры и без внедрения в процесс."
        )
        disc_body.setWordWrap(True)
        disc_body.setStyleSheet(f"color: {p['text_secondary']}; font-size: 8.6pt;")
        cl.addWidget(disc_title)
        cl.addWidget(disc_body)
        lay.addWidget(card)

        lay.addStretch()

        btn_row = QHBoxLayout()
        btn_gh = QPushButton("Открыть GitHub")
        btn_gh.clicked.connect(lambda: webbrowser.open(REPO_URL))
        btn_row.addWidget(btn_gh)
        btn_row.addStretch()
        btn_ok = QPushButton("Закрыть")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)


class ControlWindow(QMainWindow):
    """Main Tactical PDA control panel (6 tabs + subtle click-through snowfall overlay)."""

    manual_cell_override = Signal(int, object)  # (idx, CellObservation)
    reset_card_requested = Signal()
    calibrate_requested = Signal()
    auto_detect_requested = Signal()
    clear_calibration_requested = Signal()
    config_changed = Signal(object)  # emits updated AppConfig
    adaptive_prior_changed = Signal(bool, float)  # (enabled, alpha)
    theme_changed = Signal(str)
    safe_mode_changed = Signal(bool)
    snowfall_changed = Signal(bool, str)  # (enabled, intensity)
    check_updates_requested = Signal()
    update_now_requested = Signal(object)
    skip_version_requested = Signal(str)
    bug_report_requested = Signal()
    run_wizard_requested = Signal()

    # Tab 6: Interactive Zone Map signals
    toggle_map_requested = Signal()
    map_click_through_requested = Signal(bool)
    map_unload_requested = Signal()
    map_open_browser_requested = Signal()
    map_preset_requested = Signal(str)
    map_opacity_requested = Signal(float)
    map_url_requested = Signal(str)
    map_compact_css_requested = Signal(bool)
    map_exclude_capture_requested = Signal(bool)
    map_auto_unload_requested = Signal(int)
    map_reset_position_requested = Signal()

    def __init__(
        self,
        cfg: AppConfig,
        solver: SnowmanSolver,
        stats_store: StatsStore,
        icon: QIcon,
        analytics_store: BoardAnalyticsStore | None = None,
    ) -> None:
        super().__init__()
        self.cfg = cfg
        self.solver = solver
        self.stats_store = stats_store
        self.analytics_store = analytics_store if analytics_store is not None else BoardAnalyticsStore()
        self._theme = normalize_theme_name(getattr(cfg, "theme", THEME_WINTER))

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — Панель управления")
        self.setWindowIcon(icon)
        self.resize(1140, 800)

        # Manual / live view state
        self._sync_live = not bool(getattr(cfg, "safe_manual_mode", False))
        self._shutting_down = False
        self._manual_board = BoardState()
        self._last_live_board = BoardState()
        self._last_live_result: SolverResult | None = None
        self._last_live_cv_infos: list[CellDebugInfo] | None = None
        self._last_live_valid_cells: int = 0
        self._last_live_status: str = "ожидание кадра"
        self._last_cv_infos: list[CellDebugInfo] | None = None
        self._history_displayed_records: list[CardRecord] = []
        self._map_ever_activated = False

        # Trainer & background threads
        self._sim_hyp_idx: int = random.randrange(len(ALL_HYPOTHESES))
        self._sim_board = BoardState()
        self._sim_clicks = 0
        self._bench_thread: BenchmarkThread | None = None
        self._cv_thread: AdaptiveCVThread | None = None
        self._update_check_thread: QThread | None = None
        self._update_dl_thread: QThread | None = None

        # Central layout: 52px Tactical PDA Header + collapsible UpdateBanner + 6 Tabs
        central = QWidget()
        central.setObjectName("centralRoot")
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        self.header_banner = WinterHeaderBanner(version=APP_VERSION, theme_name=self._theme)
        self.header_banner.theme_toggle_requested.connect(self._on_header_theme_toggle)
        self.header_banner.safe_mode_toggled.connect(self._on_header_safe_mode_toggled)
        self.header_banner.check_updates_requested.connect(self.check_updates_requested.emit)
        self.header_banner.bug_report_requested.connect(self.bug_report_requested.emit)
        central_layout.addWidget(self.header_banner)

        self.update_banner = UpdateBanner(theme_name=self._theme)
        self.update_banner.update_now_requested.connect(self.update_now_requested.emit)
        self.update_banner.open_release_requested.connect(lambda url: webbrowser.open(url))
        self.update_banner.skip_version_requested.connect(self.skip_version_requested.emit)
        central_layout.addWidget(self.update_banner)

        tabs_wrap = QWidget()
        tabs_wrap_l = QVBoxLayout(tabs_wrap)
        tabs_wrap_l.setContentsMargins(12, 10, 12, 12)
        tabs_wrap_l.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setIconSize(QSize(15, 15))
        tabs_wrap_l.addWidget(self.tabs)
        central_layout.addWidget(tabs_wrap, 1)
        self.setCentralWidget(central)

        self._build_manual_cv_tab()
        self._build_stats_tab()
        self._build_patterns_tab()
        self._build_simulator_tab()
        self._build_settings_tab()
        self._build_map_tab()

        # Subtle click-through SnowfallOverlayWidget mounted over ControlWindow
        self.snowfall = SnowfallOverlayWidget(
            self,
            enabled=bool(getattr(cfg, "snowfall_enabled", True)),
            intensity=normalize_snowfall_intensity(getattr(cfg, "snowfall_intensity", "medium")),
        )

        self.apply_theme(self._theme)
        self.sync_header_status(
            overlay_enabled=not bool(getattr(cfg, "safe_manual_mode", False)),
            safe_manual_mode=bool(getattr(cfg, "safe_manual_mode", False)),
            lottery_visible=False,
        )
        self.sync_map_state(
            engine_state="unloaded",
            visible=False,
            click_through=bool(getattr(cfg, "map_click_through", False)),
            cfg=cfg,
        )

        self._refresh_manual_board_ui()
        self.refresh_stats()
        self.refresh_analytics()
        self._start_new_sim_card()

    def apply_theme(self, theme_name: str) -> None:
        """Apply visual theme ('winter' = STALZONE PDA or 'dark' = Строгий графит) live."""
        norm = normalize_theme_name(theme_name)
        self._theme = norm
        self.cfg.theme = norm
        self.setStyleSheet(get_theme_stylesheet(norm))
        self.header_banner.set_theme(norm)
        self.update_banner.set_theme(norm)
        if hasattr(self, "chart_histogram"):
            self.chart_histogram.set_theme(norm)
        if hasattr(self, "chart_trend"):
            self.chart_trend.set_theme(norm)
        if hasattr(self, "cmb_theme"):
            idx = 0 if norm == THEME_WINTER else 1
            self.cmb_theme.blockSignals(True)
            self.cmb_theme.setCurrentIndex(idx)
            self.cmb_theme.blockSignals(False)

    def apply_snowfall_settings(self, enabled: bool, intensity: str) -> None:
        """Update SnowfallOverlayWidget and Settings controls live."""
        norm_int = normalize_snowfall_intensity(intensity)
        self.cfg.snowfall_enabled = bool(enabled)
        self.cfg.snowfall_intensity = norm_int
        if hasattr(self, "snowfall") and shiboken_is_valid(self.snowfall):
            self.snowfall.configure(bool(enabled), norm_int)
        if hasattr(self, "chk_snowfall"):
            self.chk_snowfall.blockSignals(True)
            self.chk_snowfall.setChecked(bool(enabled))
            self.chk_snowfall.blockSignals(False)
        if hasattr(self, "cmb_snowfall_intensity"):
            self.cmb_snowfall_intensity.setEnabled(bool(enabled))
            idx = next((i for i, (k, _) in enumerate(_SNOWFALL_ITEMS) if k == norm_int), 1)
            self.cmb_snowfall_intensity.blockSignals(True)
            self.cmb_snowfall_intensity.setCurrentIndex(idx)
            self.cmb_snowfall_intensity.blockSignals(False)

    def sync_from_config(self, cfg: AppConfig) -> None:
        """Refresh all Settings and Map tab widgets from an updated AppConfig."""
        self.cfg = cfg
        self.apply_theme(cfg.theme)
        self.apply_snowfall_settings(
            bool(getattr(cfg, "snowfall_enabled", True)),
            str(getattr(cfg, "snowfall_intensity", "medium")),
        )
        self.sync_mode_combo(cfg.game_mode)
        self.sync_minimal_checkbox(cfg.minimal_mode)
        if hasattr(self, "spn_fps"):
            self.spn_fps.setValue(cfg.capture_fps)
        if hasattr(self, "sld_opacity"):
            op = int(round(cfg.overlay_opacity * 100))
            self.sld_opacity.setValue(op)
            self.lbl_opacity_val.setText(f"{op}%")
        if hasattr(self, "chk_safe_manual"):
            self.chk_safe_manual.setChecked(bool(cfg.safe_manual_mode))
        if hasattr(self, "chk_auto_hide"):
            self.chk_auto_hide.setChecked(bool(cfg.auto_hide))
        if hasattr(self, "chk_auto_detect"):
            self.chk_auto_detect.setChecked(bool(cfg.auto_detect_enabled))
        if hasattr(self, "chk_runner"):
            self.chk_runner.setChecked(bool(cfg.show_runner_up))
        if hasattr(self, "chk_zeros"):
            self.chk_zeros.setChecked(bool(cfg.show_zero_markers))
        if hasattr(self, "chk_sleep_closed"):
            self.chk_sleep_closed.setChecked(bool(getattr(cfg, "sleep_when_game_closed", True)))
        if hasattr(self, "chk_check_updates"):
            self.chk_check_updates.setChecked(bool(cfg.check_updates_on_startup))
        for key, ed in self.hk_edits.items():
            if key in cfg.hotkeys:
                ed.setText(cfg.hotkeys[key])
        self.sync_map_state(
            engine_state=getattr(self, "_last_map_engine_state", "unloaded"),
            visible=getattr(self, "_last_map_visible", False),
            click_through=bool(getattr(cfg, "map_click_through", False)),
            cfg=cfg,
        )

    def sync_header_status(
        self,
        overlay_enabled: bool,
        safe_manual_mode: bool,
        lottery_visible: bool = False,
    ) -> None:
        """Sync header status pill, safe-mode controls, and manual-tab sync checkbox."""
        self.header_banner.set_status(overlay_enabled, safe_manual_mode, lottery_visible)
        if hasattr(self, "chk_safe_manual"):
            self.chk_safe_manual.blockSignals(True)
            self.chk_safe_manual.setChecked(bool(safe_manual_mode))
            self.chk_safe_manual.blockSignals(False)
        if hasattr(self, "chk_sync_live"):
            self.chk_sync_live.setEnabled(not safe_manual_mode)
            if safe_manual_mode:
                if self._sync_live or self.chk_sync_live.isChecked():
                    self._sync_live = False
                    self.chk_sync_live.blockSignals(True)
                    self.chk_sync_live.setChecked(False)
                    self.chk_sync_live.blockSignals(False)
                self.lbl_cv_diag.setText(
                    "Безопасный ручной режим: захват экрана отключён, отмечайте клетки вручную."
                )

    def _on_header_theme_toggle(self) -> None:
        next_theme = THEME_DARK if self._theme == THEME_WINTER else THEME_WINTER
        self.apply_theme(next_theme)
        self.theme_changed.emit(next_theme)

    def _on_header_safe_mode_toggled(self, checked: bool) -> None:
        self.safe_mode_changed.emit(bool(checked))

    def stop_background_threads(self, wait_ms: int = 8000) -> None:
        """Request cooperative cancellation of any running background worker threads and wait cleanly."""
        for attr in ("_bench_thread", "_cv_thread", "_update_check_thread", "_update_dl_thread"):
            thr = getattr(self, attr, None)
            if thr is not None:
                try:
                    if shiboken_is_valid(thr) and thr.isRunning():
                        thr.requestInterruption()
                        thr.wait(wait_ms)
                except RuntimeError:
                    pass

    def stop_benchmark(self, wait_ms: int = 8000) -> None:
        """Backwards-compatible alias for stopping all background threads."""
        self.stop_background_threads(wait_ms=wait_ms)

    def shutdown(self) -> None:
        """Prepare window for application exit (stops snowfall, threads & frees C++ widgets safely)."""
        self._shutting_down = True
        if hasattr(self, "snowfall") and self.snowfall is not None:
            try:
                if shiboken_is_valid(self.snowfall):
                    self.snowfall.shutdown()
            except RuntimeError:
                pass
        self.stop_background_threads(wait_ms=8000)
        if shiboken_is_valid(self):
            self.hide()
            self.close()
            self.manual_tiles.clear()
            self.sim_tiles.clear()
            self.heatmap_labels.clear()
            self.hk_edits.clear()
            shiboken_delete(self)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if hasattr(self, "snowfall") and shiboken_is_valid(self.snowfall):
            self.snowfall.setGeometry(self.rect())
            if self.snowfall.enabled:
                self.snowfall.raise_()
        if self._sync_live:
            self._manual_board = self._last_live_board.copy()
            self._last_cv_infos = self._last_live_cv_infos
            if self._last_live_result is not None or self._last_live_valid_cells > 0:
                self.lbl_cv_diag.setText(
                    f"Live CV: {self._last_live_status}  ·  Распознано ячеек: {self._last_live_valid_cells}/30"
                )
            self._refresh_manual_board_ui(precomputed_result=self._last_live_result)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._shutting_down:
            if hasattr(self, "snowfall") and shiboken_is_valid(self.snowfall):
                self.snowfall.shutdown()
            self.stop_background_threads(wait_ms=3000)
            event.accept()
            return
        # Minimize to tray instead of quitting the overlay
        event.ignore()
        self.hide()

    # ------------------------------------------------------------------
    # TAB 1: Manual Mode & CV Debugger
    # ------------------------------------------------------------------
    def _build_manual_cv_tab(self) -> None:
        tab = QWidget()
        root = QHBoxLayout(tab)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(16)

        # Left column: 5x6 interactive grid + quick toolbar
        left = QVBoxLayout()
        left.setSpacing(10)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.chk_sync_live = QCheckBox("Синхронизация с экраном (Live)")
        self.chk_sync_live.setChecked(self._sync_live)
        self.chk_sync_live.toggled.connect(self._on_sync_toggled)
        toolbar.addWidget(self.chk_sync_live)

        toolbar.addStretch()

        btn_load_shot = QPushButton("Тест CV на скриншоте...")
        btn_load_shot.setIcon(get_icon("eye", size=15, color=DEFAULT_ICON_COLOR))
        btn_load_shot.clicked.connect(self._on_load_test_screenshot)
        toolbar.addWidget(btn_load_shot)

        btn_clear_board = QPushButton("Очистить поле")
        btn_clear_board.setIcon(get_icon("reset", size=15, color=DEFAULT_ICON_COLOR))
        btn_clear_board.clicked.connect(self._on_clear_board_clicked)
        toolbar.addWidget(btn_clear_board)

        left.addLayout(toolbar)

        hint = QLabel(
            "ЛКМ по клетке — цикл состояния: Закрыта / Пусто (обычн.) / Пусто (ЖЁЛТАЯ рамка) / "
            "КЕЙС (обычн.) / КЕЙС (ЖЁЛТАЯ рамка)  |  ПКМ — сбросить в закрытую"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8592a6; font-size: 8.4pt;")
        left.addWidget(hint)

        grid_frame = QFrame()
        grid_frame.setObjectName("glassPanel")
        grid_layout = QGridLayout(grid_frame)
        grid_layout.setContentsMargins(12, 12, 12, 12)
        grid_layout.setSpacing(6)
        self.manual_tiles: list[CellTileButton] = []
        for idx in range(NUM_CELLS):
            r, c = divmod(idx, COLS)
            btn = CellTileButton(idx)
            btn.left_clicked.connect(self._on_manual_tile_left)
            btn.right_clicked.connect(self._on_manual_tile_right)
            grid_layout.addWidget(btn, r, c)
            self.manual_tiles.append(btn)
        left.addWidget(grid_frame)

        self.lbl_cv_diag = QLabel("Статус CV: ожидание кадра (наведите на клетку или загрузите скриншот)")
        self.lbl_cv_diag.setWordWrap(True)
        self.lbl_cv_diag.setStyleSheet(
            "color: #8592a6; font-family: 'Consolas', 'Segoe UI'; font-size: 8.4pt; padding: 3px 2px;"
        )
        left.addWidget(self.lbl_cv_diag)
        left.addStretch()
        root.addLayout(left, 3)

        # Right column: Solver Recommendation & Top-6 ranked moves
        right = QVBoxLayout()
        right.setSpacing(12)
        box = QGroupBox("Рекомендация солвера")
        box_l = QVBoxLayout(box)
        box_l.setSpacing(8)

        self.lbl_best_summary = QLabel("Лучший ход: —")
        self.lbl_best_summary.setFont(QFont("Segoe UI", 11.5, QFont.Weight.Bold))
        self.lbl_best_summary.setStyleSheet("color: #d99a2b;")
        box_l.addWidget(self.lbl_best_summary)

        self.lbl_solver_meta = QLabel("Гипотез: 27 405  ·  Режим: —")
        self.lbl_solver_meta.setStyleSheet("color: #8592a6; font-family: 'Consolas', 'Segoe UI'; font-size: 8.5pt;")
        box_l.addWidget(self.lbl_solver_meta)

        self.tbl_top_moves = QTableWidget(0, 4)
        self.tbl_top_moves.setHorizontalHeaderLabels(["Клетка", "Шанс %", "Прогноз ходов", "Инфо (бит)"])
        self.tbl_top_moves.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_top_moves.verticalHeader().setVisible(False)
        self.tbl_top_moves.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        box_l.addWidget(self.tbl_top_moves)

        right.addWidget(box)

        actions_box = QGroupBox("Быстрые действия оверлея")
        act_l = QVBoxLayout(actions_box)
        act_l.setSpacing(8)
        btn_cal = QPushButton("Калибровать сетку рамкой (F9)")
        btn_cal.setObjectName("primaryBtn")
        btn_cal.setIcon(get_icon("crosshair", size=15, color="#0d1117"))
        btn_cal.clicked.connect(self.calibrate_requested.emit)
        act_l.addWidget(btn_cal)

        btn_auto = QPushButton("Автопоиск сетки на экране")
        btn_auto.setIcon(get_icon("refresh", size=15, color=DEFAULT_ICON_COLOR))
        btn_auto.clicked.connect(self.auto_detect_requested.emit)
        act_l.addWidget(btn_auto)

        btn_reset = QPushButton("Сбросить текущую карту (F6)")
        btn_reset.setIcon(get_icon("reset", size=15, color=DEFAULT_ICON_COLOR))
        btn_reset.clicked.connect(self.reset_card_requested.emit)
        act_l.addWidget(btn_reset)
        right.addWidget(actions_box)

        root.addLayout(right, 2)
        self.tabs.addTab(tab, get_icon("crosshair", size=15, color=DEFAULT_ICON_COLOR), "Ручной режим и CV")

    def _on_sync_toggled(self, checked: bool) -> None:
        self._sync_live = checked
        if checked:
            self._manual_board = self._last_live_board.copy()
            self._last_cv_infos = self._last_live_cv_infos
            if self._last_live_result is not None or self._last_live_valid_cells > 0:
                self.lbl_cv_diag.setText(
                    f"Live CV: {self._last_live_status}  ·  Распознано ячеек: {self._last_live_valid_cells}/30"
                )
            self._refresh_manual_board_ui(precomputed_result=self._last_live_result)
        else:
            self._refresh_manual_board_ui()

    def _on_clear_board_clicked(self) -> None:
        self._manual_board = BoardState()
        self._last_cv_infos = None
        if self._sync_live:
            self.reset_card_requested.emit()
        self._refresh_manual_board_ui()

    def _on_manual_tile_left(self, idx: int) -> None:
        cur = self._manual_board.cells[idx]
        cur_sig = cur.signature()
        next_idx = 0
        for i, state in enumerate(MANUAL_CYCLE):
            if state.signature() == cur_sig:
                next_idx = (i + 1) % len(MANUAL_CYCLE)
                break
        new_obs = MANUAL_CYCLE[next_idx]
        self._manual_board.cells[idx] = new_obs
        if self._sync_live:
            self.manual_cell_override.emit(idx, new_obs)
        self._refresh_manual_board_ui()

    def _on_manual_tile_right(self, idx: int) -> None:
        new_obs = CellObservation()
        self._manual_board.cells[idx] = new_obs
        if self._sync_live:
            self.manual_cell_override.emit(idx, new_obs)
        self._refresh_manual_board_ui()

    def _on_load_test_screenshot(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите скриншот Лотереи Снеговика",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp)",
        )
        if not path:
            return
        try:
            raw_bytes = np.fromfile(path, dtype=np.uint8)
            img = cv2.imdecode(raw_bytes, cv2.IMREAD_COLOR) if raw_bytes.size > 0 else None
        except OSError:
            img = None
        if img is None:
            QMessageBox.warning(self, "Ошибка", "Не удалось открыть изображение.")
            return
        det = GridDetector()
        cal = det.detect_grid(img)
        if cal is None:
            QMessageBox.warning(
                self,
                "Сетка не найдена",
                "Автодетектор не обнаружил сетку 5×6 на этом скриншоте.",
            )
            return
        clf = CellClassifier()
        rects = compute_cell_rects(cal)
        infos, valid = clf.classify_board(img, rects)
        mode = det.detect_game_mode(img, cal) or "не определён"
        self._sync_live = False
        self.chk_sync_live.blockSignals(True)
        self.chk_sync_live.setChecked(False)
        self.chk_sync_live.blockSignals(False)
        self._manual_board = BoardState(cells=[inf.observation for inf in infos])
        self._last_cv_infos = infos
        self.lbl_cv_diag.setText(
            f"Скриншот: {Path(path).name}  ·  Сетка: ({cal.x},{cal.y}) {cal.w}×{cal.h}  ·  "
            f"Валидных ячеек: {valid}/30  ·  Режим вкладки: {mode}  (наведите на клетку для HSV)"
        )
        self._refresh_manual_board_ui()

    def update_live_board(
        self,
        board: BoardState,
        result: SolverResult | None,
        valid_cells: int,
        status_msg: str,
        cv_infos: list[CellDebugInfo] | None = None,
    ) -> None:
        self._last_live_board = board.copy()
        self._last_live_result = result
        self._last_live_valid_cells = valid_cells
        self._last_live_status = status_msg
        if cv_infos is not None:
            self._last_live_cv_infos = cv_infos
        if self._sync_live and self.isVisible():
            self._manual_board = board.copy()
            self._last_cv_infos = self._last_live_cv_infos
            self.lbl_cv_diag.setText(f"Live CV: {status_msg}  ·  Распознано ячеек: {valid_cells}/30")
            self._refresh_manual_board_ui(precomputed_result=result)

    def _refresh_manual_board_ui(self, precomputed_result: SolverResult | None = None) -> None:
        res = precomputed_result if precomputed_result is not None else self.solver.solve(self._manual_board)
        self._render_grid_buttons(self.manual_tiles, self._manual_board, res, cv_infos=self._last_cv_infos)

        if not res.consistent:
            self.lbl_best_summary.setText("НЕСОГЛАСОВАНО (0 гипотез)")
            self.lbl_best_summary.setStyleSheet("color: #c84b4b;")
            self.lbl_solver_meta.setText("Проверьте цвета ячеек/рамок или нажмите «Очистить поле».")
            self.tbl_top_moves.setRowCount(0)
            return

        if res.best_move is None:
            self.lbl_best_summary.setText("Все 4 кейса найдены")
            self.lbl_best_summary.setStyleSheet("color: #3ca374;")
            self.lbl_solver_meta.setText(f"Открыто клеток: {self._manual_board.opened_count}")
            self.tbl_top_moves.setRowCount(0)
            return

        bm = res.best_move
        tag = "100% КЕЙС" if bm.is_guaranteed else ("СКАН (0%)" if bm.is_probe else f"{bm.prob_yellow*100:.1f}%")
        self.lbl_best_summary.setText(f"Лучший ход: ({bm.row + 1}, {bm.col + 1})  ·  {tag}")
        self.lbl_best_summary.setStyleSheet("color: #4d88c4;" if bm.is_probe else "color: #d99a2b;")
        self.lbl_solver_meta.setText(
            f"Гипотез: {res.num_hypotheses:,}  ·  Осталось кейсов: {res.remaining_legendaries}  ·  "
            f"Прогноз: ~{res.expected_remaining_clicks:.2f} ходов  ·  "
            f"Режим: {res.solver_mode} ({res.solve_time_ms:.1f} мс)"
        )

        top = res.ranked_moves[:6]
        self.tbl_top_moves.setRowCount(len(top))
        for r_i, mv in enumerate(top):
            self.tbl_top_moves.setItem(r_i, 0, QTableWidgetItem(f"({mv.row + 1}, {mv.col + 1})"))
            self.tbl_top_moves.setItem(r_i, 1, QTableWidgetItem(f"{mv.prob_yellow * 100:.1f}%"))
            self.tbl_top_moves.setItem(r_i, 2, QTableWidgetItem(f"{mv.expected_remaining_clicks:.2f}"))
            self.tbl_top_moves.setItem(r_i, 3, QTableWidgetItem(f"{mv.info_gain_bits:.2f}"))

    @staticmethod
    def _format_cell_tooltip(
        idx: int,
        obs: CellObservation,
        res: SolverResult | None,
        info: CellDebugInfo | None,
    ) -> str:
        r, c = divmod(idx, COLS)
        lines = [f"Клетка ({r + 1}, {c + 1})"]
        if obs.opened:
            lines.append(f"Состояние: Открыта (фон={obs.bg.value}, рамка={obs.border.value})")
        else:
            p_str = f"{res.probs[idx] * 100:.1f}%" if (res and res.consistent) else "—"
            lines.append(f"Состояние: Закрыта · Шанс кейса: {p_str}")
        if info is not None:
            h, s, v = info.bg_hsv
            ny, nr, ng = info.border_counts
            lines.append(f"CV HSV фона: H={h:.1f}, S={s:.1f}, V={v:.1f}")
            lines.append(f"CV рамка (Ж/К/С): {ny}/{nr}/{ng} · V_рамки={info.border_mean_v:.1f}")
            lines.append(
                f"CV разброс углов={info.corner_spread:.1f} · уверенность={info.observation.confidence:.2f} · "
                f"валидна={'да' if info.valid_lottery_cell else 'нет'}"
                + (" · перекрыта" if info.observation.occluded else "")
            )
        return "\n".join(lines)

    @staticmethod
    def _render_grid_buttons(
        buttons: list[CellTileButton],
        board: BoardState,
        res: SolverResult | None,
        cv_infos: list[CellDebugInfo] | None = None,
    ) -> None:
        best_idx = res.best_move.index if (res and res.best_move) else -1
        for idx, btn in enumerate(buttons):
            obs = board.cells[idx]
            r, c = divmod(idx, COLS)
            if obs.opened:
                if obs.bg == Rarity.YELLOW:
                    bg_css = "#5e4110"
                    txt = "КЕЙС"
                elif obs.bg == Rarity.RED:
                    bg_css = "#541e26"
                    txt = "Редк."
                else:
                    bg_css = "#28303d"
                    txt = "Обыч."

                if obs.border == Rarity.YELLOW:
                    bd_css = "#d99a2b"
                    txt += "\n[Жёлт.]"
                elif obs.border == Rarity.RED:
                    bd_css = "#c84b4b"
                    txt += "\n[Красн.]"
                else:
                    bd_css = "#6b778a"
                    txt += "\n[Сер.]"

                btn.setText(txt)
                btn.setStyleSheet(
                    f"background-color: {bg_css}; border: 2px dashed {bd_css}; "
                    f"border-radius: 3px; color: #e6ecf5; font-size: 8.4pt;"
                )
            else:
                prob = res.probs[idx] if (res and res.consistent) else 0.0
                if idx == best_idx and res and res.best_move:
                    if res.best_move.is_guaranteed:
                        bd, bg, fg = "#d99a2b", "#2e230f", "#f0c265"
                        txt = f"({r+1},{c+1})\n100% КЕЙС"
                    elif res.best_move.is_probe:
                        bd, bg, fg = "#4d88c4", "#152334", "#99c5f0"
                        txt = f"({r+1},{c+1})\n#1 СКАН"
                    else:
                        bd, bg, fg = "#d99a2b", "#292010", "#f0c265"
                        txt = f"({r+1},{c+1})\n#1 · {int(round(prob*100))}%"
                    btn.setStyleSheet(
                        f"background-color: {bg}; border: 2px solid {bd}; "
                        f"border-radius: 3px; color: {fg}; font-weight: 700; font-size: 8.4pt;"
                    )
                elif prob >= 1.0 - 1e-6:
                    txt = f"({r+1},{c+1})\n100%"
                    btn.setStyleSheet(
                        "background-color: #2c2210; border: 2px solid #d99a2b; "
                        "border-radius: 3px; color: #f0c265; font-weight: 700; font-size: 8.4pt;"
                    )
                elif prob <= 1e-6 and res and res.consistent:
                    txt = f"({r+1},{c+1})\n0%"
                    btn.setStyleSheet(
                        "background-color: #10151e; border: 1px solid #1f2838; "
                        "border-radius: 3px; color: #546072; font-size: 8.4pt;"
                    )
                else:
                    txt = (
                        f"({r+1},{c+1})\n{int(round(prob*100))}%"
                        if (res and res.consistent)
                        else f"({r+1},{c+1})\n?"
                    )
                    btn.setStyleSheet(
                        "background-color: #18202e; border: 1px solid #2b3850; "
                        "border-radius: 3px; color: #cfd9e8; font-size: 8.4pt;"
                    )
                btn.setText(txt)
            info = cv_infos[idx] if (cv_infos is not None and idx < len(cv_infos)) else None
            btn.setToolTip(ControlWindow._format_cell_tooltip(idx, obs, res, info))

    # ------------------------------------------------------------------
    # TAB 2: Session Stats, Rich Analytics & Native Vector Charts
    # ------------------------------------------------------------------
    def _build_stats_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        top_bar.addWidget(QLabel("Фильтр режима:"))
        self.cmb_stats_filter = QComboBox()
        self.cmb_stats_filter.addItems(["Все режимы", "Снеговик (×1)", "Турбовик (×10)"])
        self.cmb_stats_filter.currentIndexChanged.connect(self.refresh_stats)
        top_bar.addWidget(self.cmb_stats_filter)

        lbl_replay_hint = QLabel("  ·  Двойной клик по строке истории — пошаговый повтор партии")
        lbl_replay_hint.setStyleSheet("color: #8592a6; font-size: 8.3pt;")
        top_bar.addWidget(lbl_replay_hint)
        top_bar.addStretch()

        btn_export = QPushButton("Экспорт CSV...")
        btn_export.setIcon(get_icon("download", size=15, color=DEFAULT_ICON_COLOR))
        btn_export.clicked.connect(self._on_export_csv)
        top_bar.addWidget(btn_export)

        btn_clear_stats = QPushButton("Очистить статистику")
        btn_clear_stats.setIcon(get_icon("trash", size=15, color=DEFAULT_ICON_COLOR))
        btn_clear_stats.clicked.connect(self._on_clear_stats)
        top_bar.addWidget(btn_clear_stats)
        layout.addLayout(top_bar)

        # Row 1: Core economy cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        self.card_cards, self._val_cards = self._make_metric_card(
            "Закрыто карт", "0", value_color="#e6ecf5", obj_name="metricCard"
        )
        self.card_avg, self._val_avg = self._make_metric_card(
            "Среднее ходов/карта", "—", value_color="#4d88c4", obj_name="metricCardCyan"
        )
        self.card_coals, self._val_coals = self._make_metric_card(
            "Потрачено угольков", "0", value_color="#e6ecf5", obj_name="metricCard"
        )
        self.card_saved, self._val_saved = self._make_metric_card(
            "Сэкономлено vs рандом", "0 уг.", value_color="#d99a2b", obj_name="metricCardGold"
        )
        self.card_saved_diam, self._val_saved_diam = self._make_metric_card(
            "Сэкономлено vs Ромб+%", "0 уг.", value_color="#3ca374", obj_name="metricCard"
        )
        for c in (self.card_cards, self.card_avg, self.card_coals, self.card_saved, self.card_saved_diam):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        # Row 2: Detailed performance cards
        detail_row = QHBoxLayout()
        detail_row.setSpacing(10)
        self.card_luck, self._val_luck = self._make_metric_card(
            "Рейтинг удачи (Luck Index)", "—", value_color="#d99a2b", obj_name="metricCardGold", font_pt=10
        )
        self.card_accuracy, self._val_accuracy = self._make_metric_card(
            "Точность #1 / потери на отклонениях", "—", value_color="#4d88c4", obj_name="metricCardCyan", font_pt=10
        )
        self.card_streaks, self._val_streaks = self._make_metric_card(
            "Рекорды и серии ≤11 ходов", "—", value_color="#3ca374", obj_name="metricCard", font_pt=10
        )
        self.card_pace, self._val_pace = self._make_metric_card(
            "Темп фарма", "—", value_color="#e6ecf5", obj_name="metricCard", font_pt=10
        )
        for c in (self.card_luck, self.card_accuracy, self.card_streaks, self.card_pace):
            detail_row.addWidget(c)
        layout.addLayout(detail_row)

        # Row 3: Native QPainter vector charts
        charts_row = QHBoxLayout()
        charts_row.setSpacing(12)
        self.chart_histogram = ClicksHistogramWidget(theme_name=self._theme)
        self.chart_trend = RollingTrendWidget(theme_name=self._theme)
        charts_row.addWidget(self.chart_histogram, 1)
        charts_row.addWidget(self.chart_trend, 1)
        layout.addLayout(charts_row, 2)

        # Row 4: History table
        self.tbl_history = QTableWidget(0, 7)
        self.tbl_history.setHorizontalHeaderLabels(
            ["Дата / время", "Режим", "Ходов", "Угольков", "Длительность", "Источник", "Повтор"]
        )
        self.tbl_history.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_history.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_history.verticalHeader().setVisible(False)
        self.tbl_history.setAlternatingRowColors(True)
        self.tbl_history.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_history.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_history.cellDoubleClicked.connect(self._on_history_row_double_clicked)
        layout.addWidget(self.tbl_history, 2)

        self.tabs.addTab(tab, get_icon("sliders", size=15, color=DEFAULT_ICON_COLOR), "Статистика и экономия")

    @staticmethod
    def _make_metric_card(
        title: str,
        value: str,
        value_color: str = "#e6ecf5",
        obj_name: str = "metricCard",
        font_pt: int = 12,
    ) -> tuple[QFrame, QLabel]:
        f = QFrame()
        f.setObjectName(obj_name)
        l = QVBoxLayout(f)
        l.setContentsMargins(12, 8, 12, 8)
        l.setSpacing(3)
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #8592a6; font-size: 7.9pt; border: none; background: transparent;")
        lbl_v = QLabel(value)
        lbl_v.setObjectName("val")
        lbl_v.setFont(QFont("Consolas", font_pt, QFont.Weight.Bold))
        lbl_v.setStyleSheet(f"color: {value_color}; border: none; background: transparent;")
        l.addWidget(lbl_t)
        l.addWidget(lbl_v)
        return f, lbl_v

    def _find_matching_analytics_record(self, card: CardRecord) -> BoardAnalyticsRecord | None:
        for rec in reversed(self.analytics_store.records):
            if rec.timestamp == card.timestamp and rec.mode == card.mode and rec.clicks_used == card.clicks_used:
                return rec
        try:
            card_dt = datetime.strptime(card.timestamp, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            card_dt = None
        if card_dt is not None:
            best_rec: BoardAnalyticsRecord | None = None
            best_diff = 11.0
            for rec in reversed(self.analytics_store.records):
                if rec.mode != card.mode or rec.clicks_used != card.clicks_used:
                    continue
                try:
                    rec_dt = datetime.strptime(rec.timestamp, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                diff = abs((rec_dt - card_dt).total_seconds())
                if diff < best_diff:
                    best_diff = diff
                    best_rec = rec
            if best_rec is not None:
                return best_rec
        return None

    def _on_history_row_double_clicked(self, row: int, _col: int) -> None:
        if row < 0 or row >= len(self._history_displayed_records):
            return
        card = self._history_displayed_records[row]
        matched = self._find_matching_analytics_record(card)
        if matched is None:
            QMessageBox.information(
                self,
                "Повтор недоступен",
                "Для этой записи из истории нет сохранённого пошагового расклада в базе закономерностей.",
            )
            return
        dlg = BoardReplayDialog(matched, solver=self.solver, theme_name=self._theme, parent=self)
        dlg.exec()

    def refresh_stats(self) -> None:
        idx = self.cmb_stats_filter.currentIndex()
        mode_filter = None if idx == 0 else ("snowman" if idx == 1 else "turbovik")
        s = self.stats_store.summarize(mode_filter=mode_filter)
        d = compute_detailed_stats(
            self.stats_store.records,
            self.analytics_store.records,
            mode_filter=mode_filter,
        )

        self._val_cards.setText(
            f"{s.total_cards} ({s.snowman_cards}/{s.turbovik_cards}×10)" if mode_filter is None else str(s.total_cards)
        )
        self._val_avg.setText(f"{s.avg_clicks_per_card:.2f}" if s.total_cards else "—")
        self._val_coals.setText(f"{s.total_coals_spent:,}")
        self._val_saved.setText(f"{s.coals_saved_vs_random:+.0f} уг.")
        self._val_saved_diam.setText(f"{s.coals_saved_vs_diamond:+.1f} уг.")

        has_replay = any(
            r.solver_replay_clicks > 0
            for r in self.analytics_store.records
            if mode_filter is None or r.mode == mode_filter
        )
        if has_replay:
            luck_tag = "везение" if d.luck_index >= 0.15 else ("невезение" if d.luck_index <= -0.15 else "норма")
            self._val_luck.setText(f"{d.luck_index:+.2f} ({luck_tag})")
        else:
            self._val_luck.setText("—")

        has_moves = any(
            len(r.move_history) > 0
            for r in self.analytics_store.records
            if mode_filter is None or r.mode == mode_filter
        )
        if has_moves or has_replay:
            acc_pct = f"{d.follow_rate * 100:.0f}%" if has_moves else "—"
            dev_str = f"{d.deviation_extra_clicks:+.2f} х." if has_replay else "—"
            self._val_accuracy.setText(f"{acc_pct} · {dev_str}")
        else:
            self._val_accuracy.setText("—")

        if s.total_cards > 0:
            self._val_streaks.setText(
                f"Мин: {s.best_card_clicks} · Серия ≤11: {d.current_streak_le11} (макс {d.best_streak_le11})"
            )
        else:
            self._val_streaks.setText("—")

        if d.avg_duration_sec > 0.0:
            self._val_pace.setText(f"~{d.cards_per_hour:.0f} карт/ч ({d.avg_duration_sec:.0f} с)")
        else:
            self._val_pace.setText("—")

        self.chart_histogram.set_data(d.clicks_histogram, avg_clicks=s.avg_clicks_per_card)
        self.chart_trend.set_data(d.recent_clicks, d.rolling_avg)

        recs = [r for r in reversed(self.stats_store.records) if mode_filter is None or r.mode == mode_filter]
        self._history_displayed_records = recs
        self.tbl_history.setRowCount(len(recs))
        for row_i, r in enumerate(recs):
            self.tbl_history.setItem(row_i, 0, QTableWidgetItem(r.timestamp))
            self.tbl_history.setItem(
                row_i, 1, QTableWidgetItem("Турбовик ×10" if r.mode == "turbovik" else "Снеговик ×1")
            )
            self.tbl_history.setItem(row_i, 2, QTableWidgetItem(str(r.clicks_used)))
            self.tbl_history.setItem(row_i, 3, QTableWidgetItem(str(r.coals_spent)))
            self.tbl_history.setItem(row_i, 4, QTableWidgetItem(f"{r.duration_sec:.0f} с"))
            self.tbl_history.setItem(row_i, 5, QTableWidgetItem(r.source))
            has_match = self._find_matching_analytics_record(r) is not None
            rep_item = QTableWidgetItem("Повтор" if has_match else "—")
            rep_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_history.setItem(row_i, 6, rep_item)

    def _on_export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт истории в CSV", "snowman_stats.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(
                    ["timestamp", "mode", "cost_per_click", "clicks_used", "coals_spent", "duration_sec", "source"]
                )
                for r in self.stats_store.records:
                    writer.writerow(
                        [r.timestamp, r.mode, r.cost_per_click, r.clicks_used, r.coals_spent, r.duration_sec, r.source]
                    )
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка экспорта", f"Не удалось сохранить CSV:\n{exc}")
            return
        QMessageBox.information(self, "Готово", f"История сохранена в {path}")

    def _on_clear_stats(self) -> None:
        if (
            QMessageBox.question(self, "Подтверждение", "Удалить всю сохранённую статистику карточек?")
            == QMessageBox.StandardButton.Yes
        ):
            self.stats_store.clear()
            self.refresh_stats()

    # ------------------------------------------------------------------
    # TAB 3: Pattern Analytics & Empirical Prior Lab
    # ------------------------------------------------------------------
    def _build_patterns_tab(self) -> None:
        tab = QWidget()
        root = QHBoxLayout(tab)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(10)
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.lbl_pat_header = QLabel("Собрано карт: 0 (полных: 0)")
        self.lbl_pat_header.setStyleSheet(
            "color: #3ca374; font-family: 'Consolas', 'Segoe UI'; font-weight: 700; font-size: 9.5pt;"
        )
        top_row.addWidget(self.lbl_pat_header)
        top_row.addStretch()

        btn_add_shot = QPushButton("Скриншот...")
        btn_add_shot.clicked.connect(self._on_import_screenshot_to_analytics)
        top_row.addWidget(btn_add_shot)

        btn_share_gh = QPushButton("Поделиться (GitHub)")
        btn_share_gh.setObjectName("goldBtn")
        btn_share_gh.setToolTip(
            "Экспортирует строго обезличенный JSON (без дат, путей и логинов) и открывает форму на GitHub"
        )
        btn_share_gh.clicked.connect(self._on_share_community_dataset)
        top_row.addWidget(btn_share_gh)

        btn_exp_json = QPushButton("JSON")
        btn_exp_json.clicked.connect(self._on_export_analytics_json)
        top_row.addWidget(btn_exp_json)

        btn_exp_csv = QPushButton("CSV")
        btn_exp_csv.clicked.connect(self._on_export_analytics_csv)
        top_row.addWidget(btn_exp_csv)

        btn_clr_an = QPushButton("Очистить")
        btn_clr_an.clicked.connect(self._on_clear_analytics)
        top_row.addWidget(btn_clr_an)
        left.addLayout(top_row)

        hm_box = QGroupBox("Тепловая карта 5×6 частоты легендарок (норма: 13.3%)")
        hm_l = QVBoxLayout(hm_box)
        hm_grid = QGridLayout()
        hm_grid.setSpacing(6)
        self.heatmap_labels: list[QLabel] = []
        for idx in range(NUM_CELLS):
            r, c = divmod(idx, COLS)
            lbl = QLabel(f"({r+1},{c+1})\n—")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFixedSize(76, 62)
            lbl.setStyleSheet(
                "background-color: #141923; border: 1px solid #242e40; border-radius: 3px; font-size: 8.4pt;"
            )
            hm_grid.addWidget(lbl, r, c)
            self.heatmap_labels.append(lbl)
        hm_l.addLayout(hm_grid)

        self.lbl_row_col_stats = QLabel("Строки: —  |  Столбцы: —")
        self.lbl_row_col_stats.setWordWrap(True)
        self.lbl_row_col_stats.setStyleSheet(
            "color: #8592a6; font-family: 'Consolas', 'Segoe UI'; font-size: 8.3pt; padding-top: 4px;"
        )
        hm_l.addWidget(self.lbl_row_col_stats)
        left.addWidget(hm_box)

        ins_box = QGroupBox("Выводы и обнаруженные закономерности")
        ins_l = QVBoxLayout(ins_box)
        self.lbl_pat_insights = QLabel("Ожидание данных...")
        self.lbl_pat_insights.setWordWrap(True)
        self.lbl_pat_insights.setStyleSheet("color: #cfd9e8; font-size: 8.8pt;")
        ins_l.addWidget(self.lbl_pat_insights)
        left.addWidget(ins_box)
        left.addStretch()
        root.addLayout(left, 11)

        right = QVBoxLayout()
        right.setSpacing(12)
        tests_box = QGroupBox("Статистические тесты (vs идеальный ГСЧ 27 405)")
        tests_l = QVBoxLayout(tests_box)
        self.tbl_pat_tests = QTableWidget(0, 5)
        self.tbl_pat_tests.setHorizontalHeaderLabels(["Метрика", "Факт", "Норма", "z", "Вердикт"])
        self.tbl_pat_tests.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col_i in (1, 2, 3):
            self.tbl_pat_tests.horizontalHeader().setSectionResizeMode(col_i, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_pat_tests.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tbl_pat_tests.verticalHeader().setVisible(False)
        self.tbl_pat_tests.setAlternatingRowColors(True)
        self.tbl_pat_tests.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tests_l.addWidget(self.tbl_pat_tests)
        right.addWidget(tests_box, 3)

        adapt_box = QGroupBox("Адаптивный байесовский приори")
        adapt_l = QVBoxLayout(adapt_box)
        adapt_l.setSpacing(8)

        self.chk_adaptive_prior = QCheckBox(
            "Использовать собранную статистику в солвере (при ≥10 картах)"
        )
        self.chk_adaptive_prior.setChecked(self.cfg.use_adaptive_prior)
        self.chk_adaptive_prior.toggled.connect(self._on_adaptive_settings_changed)
        adapt_l.addWidget(self.chk_adaptive_prior)

        alpha_row = QHBoxLayout()
        alpha_row.addWidget(QLabel("Сила сглаживания α (больше = осторожнее):"))
        self.spn_prior_alpha = QDoubleSpinBox()
        self.spn_prior_alpha.setRange(5.0, 200.0)
        self.spn_prior_alpha.setSingleStep(5.0)
        self.spn_prior_alpha.setValue(self.cfg.adaptive_prior_alpha)
        self.spn_prior_alpha.valueChanged.connect(self._on_adaptive_settings_changed)
        alpha_row.addWidget(self.spn_prior_alpha)
        adapt_l.addLayout(alpha_row)

        cv_row = QHBoxLayout()
        self.btn_run_cv = QPushButton("Проверить кросс-валидацией (Uniform vs Adaptive)")
        self.btn_run_cv.setObjectName("primaryBtn")
        self.btn_run_cv.clicked.connect(self._on_run_adaptive_cv)
        cv_row.addWidget(self.btn_run_cv)
        adapt_l.addLayout(cv_row)

        self.prg_cv = QProgressBar()
        self.prg_cv.setValue(0)
        adapt_l.addWidget(self.prg_cv)

        self.lbl_cv_result = QLabel(
            "Кросс-валидация проверит на отложенных картах, даёт ли адаптивный приори "
            "экономию угольков по сравнению с равномерным солвером."
        )
        self.lbl_cv_result.setWordWrap(True)
        self.lbl_cv_result.setStyleSheet("color: #8592a6; font-size: 8.4pt;")
        adapt_l.addWidget(self.lbl_cv_result)

        right.addWidget(adapt_box, 2)
        root.addLayout(right, 10)
        self.tabs.addTab(tab, get_icon("eye", size=15, color=DEFAULT_ICON_COLOR), "Закономерности")

    def _on_share_community_dataset(self) -> None:
        if not self.analytics_store.records:
            QMessageBox.information(
                self,
                "База пуста",
                "Пока нет собранных завершённых раскладов. Закройте хотя бы 1 карту или добавьте скриншот.",
            )
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_path = str(DATA_DIR / f"community_boards_{ts}.json")
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить обезличенный датасет для сообщества",
            default_path,
            "JSON (*.json)",
        )
        if not path_str:
            return
        out_path = Path(path_str)
        try:
            count = export_anonymized_community_dataset(self.analytics_store.records, out_path)
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка экспорта", f"Не удалось сохранить датасет:\n{exc}")
            return
        issue_url = build_github_dataset_issue_url(count, out_path.name)
        webbrowser.open(issue_url)
        QMessageBox.information(
            self,
            "Обезличенный датасет готов",
            f"Экспортировано раскладов: {count} (без дат, путей и личных данных).\n"
            f"Файл: {out_path}\n\n"
            "В браузере открыта форма GitHub — перетащите этот JSON-файл в поле описания.",
        )

    @staticmethod
    def _heatmap_tile_style(freq: float, z: float, has_data: bool) -> str:
        if not has_data:
            return (
                "background-color: #141923; border: 1px solid #242e40; "
                "border-radius: 3px; color: #6c798c; font-size: 8.4pt;"
            )
        t = max(-1.0, min(1.0, z / 2.2))
        if t >= 0.0:
            r = int(24 + t * 145)
            g = int(30 + t * 76)
            b = int(42 - t * 24)
            bd = "#d99a2b" if z >= 1.5 else "#8c6522" if z >= 0.8 else "#34435c"
        else:
            u = -t
            r = int(24 - u * 8)
            g = int(30 + u * 22)
            b = int(42 + u * 68)
            bd = "#4d88c4" if z <= -1.5 else "#335c87" if z <= -0.8 else "#34435c"
        return (
            f"background-color: rgb({r},{g},{b}); border: 1px solid {bd}; "
            f"border-radius: 3px; color: #e6ecf5; font-weight: 600; font-size: 8.1pt;"
        )

    def refresh_analytics(self) -> None:
        rep = analyze_boards(self.analytics_store.records)
        n = rep.num_boards
        prior_tag = "АДАПТИВНЫЙ" if self.solver.has_empirical_prior else "Равномерный"
        self.lbl_pat_header.setText(
            f"Собрано карт: {n} (полных: {rep.full_reveal_boards})  ·  χ² p={rep.cell_chi2_p:.2f}  ·  Солвер: {prior_tag}"
        )

        for idx, lbl in enumerate(self.heatmap_labels):
            r, c = divmod(idx, COLS)
            if n == 0:
                lbl.setText(f"({r+1},{c+1})\n—")
                lbl.setToolTip("Нет данных")
                lbl.setStyleSheet(self._heatmap_tile_style(0.0, 0.0, False))
            else:
                cnt = rep.cell_counts[idx]
                freq = rep.cell_freqs[idx]
                z = rep.cell_z_scores[idx]
                lbl.setText(f"({r+1},{c+1})\n{freq*100:.1f}%\n{cnt}/{n} ({z:+.1f}σ)")
                lbl.setToolTip(
                    f"Клетка ({r+1},{c+1})\n"
                    f"Выпадала: {cnt} из {n} карт ({freq*100:.2f}%)\n"
                    f"Норма (равномерно): 13.33% ({n * 4 / 30:.1f})\n"
                    f"Отклонение: {(freq - 4/30)*100:+.2f}% (z = {z:+.2f}σ)"
                )
                lbl.setStyleSheet(self._heatmap_tile_style(freq, z, True))

        if n > 0:
            rows_s = "  ".join(f"R{i+1}:{v:.2f}" for i, v in enumerate(rep.row_means))
            cols_s = "  ".join(f"C{i+1}:{v:.2f}" for i, v in enumerate(rep.col_means))
            extra = ""
            if rep.solver_replay_mean_clicks > 0:
                extra = (
                    f"\nТвои ходы: {rep.player_mean_clicks:.2f} vs идеальный солвер: "
                    f"{rep.solver_replay_mean_clicks:.2f}"
                )
                if rep.solver_follow_rate > 0:
                    extra += f"  ·  Следование #1: {rep.solver_follow_rate*100:.0f}%"
            self.lbl_row_col_stats.setText(f"Строки (норма 0.80): {rows_s}\nСтолбцы (норма 0.67): {cols_s}{extra}")
        else:
            self.lbl_row_col_stats.setText("Строки (норма 0.80): —\nСтолбцы (норма 0.67): —")

        self.lbl_pat_insights.setText("\n• ".join([""] + rep.insights).lstrip("\n"))

        self.tbl_pat_tests.setRowCount(len(rep.tests))
        for i, t in enumerate(rep.tests):
            items = [
                QTableWidgetItem(t.name),
                QTableWidgetItem(f"{t.observed:.2f}"),
                QTableWidgetItem(f"{t.expected:.2f}"),
                QTableWidgetItem(f"{t.z_score:+.2f}"),
                QTableWidgetItem(t.verdict),
            ]
            tip = (
                f"{t.name}\nФакт: {t.observed:.3f} | Норма: {t.expected:.3f}\n"
                f"z = {t.z_score:+.2f}σ, p = {t.p_value:.4f}\n{t.verdict}"
            )
            for col_j, it in enumerate(items):
                it.setToolTip(tip)
                self.tbl_pat_tests.setItem(i, col_j, it)

    def _on_adaptive_settings_changed(self) -> None:
        self.adaptive_prior_changed.emit(
            self.chk_adaptive_prior.isChecked(),
            float(self.spn_prior_alpha.value()),
        )
        self.refresh_analytics()

    def _on_run_adaptive_cv(self) -> None:
        if self._cv_thread is not None and self._cv_thread.isRunning():
            self._cv_thread.requestInterruption()
            return
        recs = list(self.analytics_store.records)
        if len(recs) < 6:
            QMessageBox.information(
                self,
                "Мало данных",
                f"Сейчас собрано {len(recs)} карт. Для кросс-валидации нужно минимум 6 завершённых карт.",
            )
            return
        self.btn_run_cv.setText("Остановить проверку")
        self.prg_cv.setMaximum(len(recs))
        self.prg_cv.setValue(0)
        self.lbl_cv_result.setText("Запускаю K-fold кросс-валидацию на ваших картах...")
        self._cv_thread = AdaptiveCVThread(recs, float(self.spn_prior_alpha.value()))
        self._cv_thread.progress.connect(lambda d, t: self.prg_cv.setValue(d))
        self._cv_thread.finished_report.connect(self._on_adaptive_cv_done)
        self._cv_thread.failed.connect(self._on_adaptive_cv_failed)
        self._cv_thread.finished.connect(
            lambda: self.btn_run_cv.setText("Проверить кросс-валидацией (Uniform vs Adaptive)")
        )
        self._cv_thread.start()

    def _on_adaptive_cv_done(self, rep: AdaptiveCVReport) -> None:
        self.lbl_cv_result.setText(
            f"Проверено карт: {rep.num_boards}\n"
            f"Равномерный солвер: {rep.uniform_mean_clicks:.2f} ходов  vs  "
            f"Адаптивный приори: {rep.adaptive_mean_clicks:.2f} ходов (Δ = {rep.delta_clicks:+.2f})\n"
            f"Победы адаптивного: {rep.adaptive_wins} · Равномерного: {rep.uniform_wins} · Ничьих: {rep.ties}\n"
            f"{rep.verdict}"
        )

    def _on_adaptive_cv_failed(self, err: str) -> None:
        self.lbl_cv_result.setText(f"Ошибка кросс-валидации: {err}")

    def _on_import_screenshot_to_analytics(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Добавить завершённую карту со скриншота в базу",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp)",
        )
        if not path:
            return
        try:
            data = np.fromfile(path, dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        except OSError:
            img = None
        if img is None:
            QMessageBox.warning(self, "Ошибка", "Не удалось открыть изображение.")
            return
        det = GridDetector()
        cal = det.detect_grid(img)
        if cal is None:
            QMessageBox.warning(self, "Сетка не найдена", "Автодетектор не нашёл сетку 5×6 на скриншоте.")
            return
        clf = CellClassifier()
        infos, _ = clf.classify_board(img, compute_cell_rects(cal))
        y_idx = [i for i, inf in enumerate(infos) if inf.observation.opened and inf.observation.bg == Rarity.YELLOW]
        r_idx = [i for i, inf in enumerate(infos) if inf.observation.opened and inf.observation.bg == Rarity.RED]
        opened_cnt = sum(1 for inf in infos if inf.observation.opened)
        if len(y_idx) != 4:
            QMessageBox.warning(
                self,
                "Неполная карта",
                f"На скриншоте найдено {len(y_idx)} из 4 жёлтых кейсов. В базу добавляются только карты со всеми 4 кейсами.",
            )
            return
        mode = det.detect_game_mode(img, cal) or "snowman"
        self.analytics_store.add_board(
            yellow_indices=y_idx,
            clicks_used=min(opened_cnt, 30),
            mode=mode,
            red_indices=r_idx,
            full_reveal_seen=(opened_cnt >= 29),
            source="screenshot",
            dedupe_window_sec=0.0,
        )
        self.refresh_analytics()
        self.refresh_stats()
        QMessageBox.information(self, "Добавлено", f"Карта из {Path(path).name} добавлена в базу закономерностей.")

    def _on_export_analytics_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт базы раскладов в JSON", "snowman_boards.json", "JSON (*.json)")
        if not path:
            return
        try:
            self.analytics_store.export_json(Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(self, "Готово", f"База сохранена в {path}")

    def _on_export_analytics_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт базы раскладов в CSV", "snowman_boards.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            self.analytics_store.export_csv(Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(self, "Готово", f"База сохранена в {path}")

    def _on_clear_analytics(self) -> None:
        if (
            QMessageBox.question(self, "Подтверждение", "Очистить всю базу собранных раскладов?")
            == QMessageBox.StandardButton.Yes
        ):
            self.analytics_store.clear()
            self.adaptive_prior_changed.emit(self.chk_adaptive_prior.isChecked(), float(self.spn_prior_alpha.value()))
            self.refresh_analytics()
            self.refresh_stats()

    # ------------------------------------------------------------------
    # TAB 4: Interactive Trainer & Monte Carlo Benchmark
    # ------------------------------------------------------------------
    def _build_simulator_tab(self) -> None:
        tab = QWidget()
        root = QHBoxLayout(tab)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(16)

        sim_box = QGroupBox("Интерактивный тренажёр (без траты угольков)")
        sim_l = QVBoxLayout(sim_box)
        sim_l.setSpacing(10)

        sim_top = QHBoxLayout()
        self.lbl_sim_status = QLabel("Кейсы: 0/4  ·  Ходов: 0")
        self.lbl_sim_status.setStyleSheet(
            "color: #3ca374; font-family: 'Consolas', 'Segoe UI'; font-weight: 700;"
        )
        sim_top.addWidget(self.lbl_sim_status)
        sim_top.addStretch()

        btn_new = QPushButton("Новая карта")
        btn_new.setIcon(get_icon("reset", size=14, color=DEFAULT_ICON_COLOR))
        btn_new.clicked.connect(self._start_new_sim_card)
        sim_top.addWidget(btn_new)

        btn_step = QPushButton("Автошаг #1")
        btn_step.setObjectName("primaryBtn")
        btn_step.clicked.connect(self._sim_auto_step)
        sim_top.addWidget(btn_step)

        btn_finish = QPushButton("Пройти карту")
        btn_finish.clicked.connect(self._sim_auto_finish)
        sim_top.addWidget(btn_finish)
        sim_l.addLayout(sim_top)

        sim_grid_frame = QFrame()
        sim_grid = QGridLayout(sim_grid_frame)
        sim_grid.setSpacing(6)
        self.sim_tiles: list[CellTileButton] = []
        for idx in range(NUM_CELLS):
            r, c = divmod(idx, COLS)
            btn = CellTileButton(idx)
            btn.left_clicked.connect(self._on_sim_tile_click)
            sim_grid.addWidget(btn, r, c)
            self.sim_tiles.append(btn)
        sim_l.addWidget(sim_grid_frame)
        sim_l.addStretch()
        root.addWidget(sim_box, 3)

        bench_box = QGroupBox("Бенчмарк стратегий (Монте-Карло)")
        bench_l = QVBoxLayout(bench_box)
        bench_l.setSpacing(10)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Число партий:"))
        self.spn_games = QSpinBox()
        self.spn_games.setRange(50, 5000)
        self.spn_games.setSingleStep(100)
        self.spn_games.setValue(300)
        ctrl.addWidget(self.spn_games)

        self.btn_run_bench = QPushButton("Запустить бенчмарк")
        self.btn_run_bench.setObjectName("primaryBtn")
        self.btn_run_bench.setIcon(get_icon("play", size=14, color="#0d1117"))
        self.btn_run_bench.clicked.connect(self._on_run_benchmark)
        ctrl.addWidget(self.btn_run_bench)
        bench_l.addLayout(ctrl)

        self.prg_bench = QProgressBar()
        self.prg_bench.setValue(0)
        bench_l.addWidget(self.prg_bench)

        self.tbl_bench = QTableWidget(0, 5)
        self.tbl_bench.setHorizontalHeaderLabels(["Стратегия", "Среднее", "Медиана", "Макс", "Экономия"])
        self.tbl_bench.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_bench.verticalHeader().setVisible(False)
        self.tbl_bench.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        bench_l.addWidget(self.tbl_bench)

        lbl_note = QLabel(
            "Сравнивает 4 стратегии на одних и тех же случайных карточках 5×6.\n"
            "Солвер минимизирует ожидаемое число кликов: 27 405 гипотез, дебютная книга 0–3 хода, "
            "Expectimax, радарные ходы 0% и точный эндшпиль Беллмана."
        )
        lbl_note.setWordWrap(True)
        lbl_note.setStyleSheet("color: #8592a6; font-size: 8.4pt;")
        bench_l.addWidget(lbl_note)

        root.addWidget(bench_box, 2)
        self.tabs.addTab(tab, get_icon("play", size=15, color=DEFAULT_ICON_COLOR), "Симулятор и бенчмарк")

    def _start_new_sim_card(self) -> None:
        self._sim_hyp_idx = random.randrange(len(ALL_HYPOTHESES))
        self._sim_board = BoardState()
        self._sim_clicks = 0
        self._refresh_sim_ui()

    def _on_sim_tile_click(self, idx: int) -> None:
        if self._sim_board.is_complete or self._sim_board.cells[idx].opened:
            return
        code = int(OUTCOME_TABLE[idx, self._sim_hyp_idx])
        self._sim_board.cells[idx] = CellObservation(
            opened=True,
            bg=Rarity.YELLOW if code >= 2 else Rarity.GRAY,
            border=Rarity.YELLOW if (code & 1) else Rarity.GRAY,
        )
        self._sim_clicks += 1
        self._refresh_sim_ui()

    def _sim_auto_step(self) -> bool:
        if self._sim_board.is_complete:
            return False
        res = self.solver.solve(self._sim_board)
        if res.best_move is None:
            return False
        self._on_sim_tile_click(res.best_move.index)
        return True

    def _sim_auto_finish(self) -> None:
        for _ in range(NUM_CELLS):
            if self._sim_board.is_complete or not self._sim_auto_step():
                break

    def _refresh_sim_ui(self) -> None:
        res = self.solver.solve(self._sim_board)
        self._render_grid_buttons(self.sim_tiles, self._sim_board, res)
        if self._sim_board.is_complete:
            self.lbl_sim_status.setText(
                f"ПРОЙДЕНО за {self._sim_clicks} ходов (экономия vs рандом: {24.8 - self._sim_clicks:+.1f} уг.)"
            )
        else:
            self.lbl_sim_status.setText(
                f"Кейсы: {res.found_legendaries}/4  ·  Ходов: {self._sim_clicks}  ·  "
                f"Прогноз осталось: ~{res.expected_remaining_clicks:.1f}"
            )

    def _on_run_benchmark(self) -> None:
        if self._bench_thread is not None and self._bench_thread.isRunning():
            self._bench_thread.requestInterruption()
            self.btn_run_bench.setEnabled(False)
            self.btn_run_bench.setText("Остановка...")
            return
        n = int(self.spn_games.value())
        self.btn_run_bench.setText("Остановить")
        self.prg_bench.setMaximum(n)
        self.prg_bench.setValue(0)
        thr = BenchmarkThread(n)
        self._bench_thread = thr
        thr.progress.connect(lambda d, _t: self.prg_bench.setValue(d))
        thr.finished_reports.connect(self._on_benchmark_done)
        thr.cancelled.connect(self._on_benchmark_cancelled)
        thr.failed.connect(self._on_benchmark_failed)
        thr.finished.connect(lambda t=thr: self._cleanup_benchmark_thread(t))
        thr.start()

    def _cleanup_benchmark_thread(self, thr: BenchmarkThread) -> None:
        if self._bench_thread is thr:
            self._bench_thread = None
        thr.deleteLater()

    def _reset_bench_button(self) -> None:
        self.btn_run_bench.setEnabled(True)
        self.btn_run_bench.setText("Запустить бенчмарк")

    def _on_benchmark_cancelled(self) -> None:
        self._reset_bench_button()

    def _on_benchmark_failed(self, err: str) -> None:
        self._reset_bench_button()
        QMessageBox.warning(self, "Ошибка бенчмарка", f"Бенчмарк завершился с ошибкой:\n{err}")

    def _on_benchmark_done(self, reports: list[StrategyReport]) -> None:
        self._reset_bench_button()
        self.tbl_bench.setRowCount(len(reports))
        rand_mean = reports[0].mean_clicks if reports else 24.8
        for i, rep in enumerate(reports):
            savings = ((rand_mean - rep.mean_clicks) / rand_mean * 100.0) if rand_mean > 0 else 0.0
            self.tbl_bench.setItem(i, 0, QTableWidgetItem(rep.name))
            self.tbl_bench.setItem(i, 1, QTableWidgetItem(f"{rep.mean_clicks:.2f}"))
            self.tbl_bench.setItem(i, 2, QTableWidgetItem(f"{rep.median_clicks:.1f}"))
            self.tbl_bench.setItem(i, 3, QTableWidgetItem(str(rep.max_clicks)))
            self.tbl_bench.setItem(i, 4, QTableWidgetItem(f"-{savings:.1f}%"))

    # ------------------------------------------------------------------
    # TAB 5: Settings, Theme, Snowfall, Optimization, Hotkeys & Wizard
    # ------------------------------------------------------------------
    def _build_settings_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        top_cols = QHBoxLayout()
        top_cols.setSpacing(16)

        # Left column: Appearance, Snowfall, Optimization & Overlay
        gen_box = QGroupBox("Оформление, оптимизация и оверлей")
        form = QFormLayout(gen_box)
        form.setSpacing(9)

        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(["STALZONE PDA", "Строгий графит"])
        self.cmb_theme.setCurrentIndex(0 if self._theme == THEME_WINTER else 1)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_combo_changed)
        form.addRow("Тема интерфейса:", self.cmb_theme)

        # Snowfall settings row
        snow_row = QHBoxLayout()
        snow_row.setSpacing(8)
        self.chk_snowfall = QCheckBox("Включить")
        snow_en = bool(getattr(self.cfg, "snowfall_enabled", True))
        self.chk_snowfall.setChecked(snow_en)
        self.chk_snowfall.toggled.connect(self._on_snowfall_ui_changed)
        snow_row.addWidget(self.chk_snowfall)

        self.cmb_snowfall_intensity = QComboBox()
        for key, lbl in _SNOWFALL_ITEMS:
            self.cmb_snowfall_intensity.addItem(lbl, key)
        snow_int = normalize_snowfall_intensity(getattr(self.cfg, "snowfall_intensity", "medium"))
        snow_idx = next((i for i, (k, _) in enumerate(_SNOWFALL_ITEMS) if k == snow_int), 1)
        self.cmb_snowfall_intensity.setCurrentIndex(snow_idx)
        self.cmb_snowfall_intensity.setEnabled(snow_en)
        self.cmb_snowfall_intensity.currentIndexChanged.connect(self._on_snowfall_ui_changed)
        snow_row.addWidget(self.cmb_snowfall_intensity, 1)
        form.addRow("Новогодний снегопад:", snow_row)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(["Автоопределение (вкладка игры)", "Снеговик (×1 уголёк)", "Турбовик (×10 угольков)"])
        mode_idx = {"auto": 0, "snowman": 1, "turbovik": 2}.get(self.cfg.game_mode, 0)
        self.cmb_mode.setCurrentIndex(mode_idx)
        form.addRow("Режим подсчёта:", self.cmb_mode)

        self.spn_fps = QDoubleSpinBox()
        self.spn_fps.setRange(2.0, 10.0)
        self.spn_fps.setSingleStep(0.5)
        self.spn_fps.setValue(self.cfg.capture_fps)
        form.addRow("Частота захвата (FPS):", self.spn_fps)

        opacity_row = QHBoxLayout()
        self.sld_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sld_opacity.setRange(40, 100)
        init_op = int(round(self.cfg.overlay_opacity * 100))
        self.sld_opacity.setValue(init_op)
        self.lbl_opacity_val = QLabel(f"{init_op}%")
        self.lbl_opacity_val.setFixedWidth(44)
        self.lbl_opacity_val.setStyleSheet("font-family: 'Consolas', 'Segoe UI'; color: #8592a6;")
        self.sld_opacity.valueChanged.connect(lambda v: self.lbl_opacity_val.setText(f"{v}%"))
        opacity_row.addWidget(self.sld_opacity)
        opacity_row.addWidget(self.lbl_opacity_val)
        form.addRow("Прозрачность оверлея:", opacity_row)

        self.chk_sleep_closed = QCheckBox("Сон захвата, когда STALZONE закрыт или свёрнут (~0% CPU)")
        self.chk_sleep_closed.setChecked(bool(getattr(self.cfg, "sleep_when_game_closed", True)))
        form.addRow("Оптимизация:", self.chk_sleep_closed)

        self.chk_safe_manual = QCheckBox("Безопасный режим без захвата экрана (ручной калькулятор)")
        self.chk_safe_manual.setChecked(bool(getattr(self.cfg, "safe_manual_mode", False)))
        form.addRow("", self.chk_safe_manual)

        self.chk_auto_hide = QCheckBox("Автоскрытие оверлея, когда лотерея закрыта")
        self.chk_auto_hide.setChecked(self.cfg.auto_hide)
        form.addRow("", self.chk_auto_hide)

        self.chk_auto_detect = QCheckBox("Автопоиск сетки 5×6, если калибровка не задана")
        self.chk_auto_detect.setChecked(self.cfg.auto_detect_enabled)
        form.addRow("", self.chk_auto_detect)

        self.chk_minimal = QCheckBox("Минимальный режим HUD (только лучший ход и 100%)")
        self.chk_minimal.setChecked(self.cfg.minimal_mode)
        form.addRow("", self.chk_minimal)

        self.chk_runner = QCheckBox("Показывать альтернативный ход #2 (при близком EV)")
        self.chk_runner.setChecked(self.cfg.show_runner_up)
        form.addRow("", self.chk_runner)

        self.chk_zeros = QCheckBox("Отмечать гарантированно пустые клетки (0%)")
        self.chk_zeros.setChecked(self.cfg.show_zero_markers)
        form.addRow("", self.chk_zeros)

        self.chk_check_updates = QCheckBox("Проверять обновления на GitHub при запуске")
        self.chk_check_updates.setChecked(bool(getattr(self.cfg, "check_updates_on_startup", True)))
        form.addRow("", self.chk_check_updates)

        top_cols.addWidget(gen_box, 6)

        # Right column: Global hotkeys + Support, Wizard & Diagnostics
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        hk_box = QGroupBox("Глобальные горячие клавиши (Win32 RegisterHotKey)")
        hk_form = QFormLayout(hk_box)
        hk_form.setSpacing(8)
        self.hk_edits: dict[str, QLineEdit] = {}
        labels = [
            ("toggle_overlay", "Показать / скрыть оверлей:"),
            ("toggle_minimal", "Тактический / Минимальный HUD:"),
            ("calibrate", "Калибровка сетки рамкой:"),
            ("toggle_panel", "Открыть / свернуть панель:"),
            ("reset_card", "Сбросить текущую карту:"),
            ("toggle_map", "Карта Зоны (показать / скрыть):"),
            ("toggle_map_clickthrough", "Сквозные клики Карты Зоны:"),
        ]
        for key, label in labels:
            ed = QLineEdit(self.cfg.hotkeys.get(key, ""))
            self.hk_edits[key] = ed
            hk_form.addRow(label, ed)
        right_col.addWidget(hk_box)

        support_box = QGroupBox("Мастер настройки, обновления и диагностика")
        sup_l = QVBoxLayout(support_box)
        sup_l.setSpacing(8)

        self.btn_run_wizard = QPushButton("Пройти мастер настройки заново")
        self.btn_run_wizard.setIcon(get_icon("wizard", size=15, color=GOLD_ICON_COLOR))
        self.btn_run_wizard.clicked.connect(self.run_wizard_requested.emit)
        sup_l.addWidget(self.btn_run_wizard)

        btn_check_upd = QPushButton("Проверить обновления сейчас")
        btn_check_upd.setIcon(get_icon("refresh", size=15, color=DEFAULT_ICON_COLOR))
        btn_check_upd.clicked.connect(self.check_updates_requested.emit)
        sup_l.addWidget(btn_check_upd)

        btn_bug = QPushButton("Собрать логи / Сообщить о баге")
        btn_bug.setObjectName("goldBtn")
        btn_bug.setIcon(get_icon("bug", size=15, color=GOLD_ICON_COLOR))
        btn_bug.clicked.connect(self.bug_report_requested.emit)
        sup_l.addWidget(btn_bug)

        btn_about = QPushButton("О программе")
        btn_about.clicked.connect(self.open_about_dialog)
        sup_l.addWidget(btn_about)

        right_col.addWidget(support_box)
        right_col.addStretch()
        top_cols.addLayout(right_col, 5)
        layout.addLayout(top_cols)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_save = QPushButton("Сохранить и применить настройки")
        btn_save.setObjectName("primaryBtn")
        btn_save.setIcon(get_icon("check", size=15, color="#0d1117"))
        btn_save.clicked.connect(self._on_save_settings)
        btn_row.addWidget(btn_save)

        btn_clear_cal = QPushButton("Сбросить калибровку для этого экрана")
        btn_clear_cal.setIcon(get_icon("reset", size=15, color=DEFAULT_ICON_COLOR))
        btn_clear_cal.clicked.connect(self.clear_calibration_requested.emit)
        btn_row.addWidget(btn_clear_cal)

        btn_open_data = QPushButton("Открыть папку data/")
        btn_open_data.clicked.connect(self._on_open_data_dir)
        btn_row.addWidget(btn_open_data)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        layout.addStretch()

        scroll.setWidget(tab)
        self.tabs.addTab(scroll, get_icon("settings", size=15, color=DEFAULT_ICON_COLOR), "Настройки и хоткеи")

    # ------------------------------------------------------------------
    # TAB 6 (index 5): Interactive Zone Map (stalzone.wiki/maps)
    # ------------------------------------------------------------------
    def _build_map_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        # Top status & quick actions bar
        status_card = QFrame()
        status_card.setObjectName("glassPanel")
        sc_l = QVBoxLayout(status_card)
        sc_l.setContentsMargins(16, 14, 16, 14)
        sc_l.setSpacing(12)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)

        lbl_map_title = QLabel("Оверлей интерактивной Карты Зоны (stalzone.wiki/maps)")
        lbl_map_title.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        hdr_row.addWidget(lbl_map_title)
        hdr_row.addStretch()

        self.lbl_map_vis_status = QLabel("Скрыта")
        self.lbl_map_vis_status.setStyleSheet(
            "background-color: #1a2130; color: #8592a6; border: 1px solid #242e40; "
            "border-radius: 3px; padding: 2px 8px; font-size: 8.2pt; font-weight: 600;"
        )
        hdr_row.addWidget(self.lbl_map_vis_status)

        self.lbl_map_engine_status = QLabel("Спит / 0 МБ")
        self.lbl_map_engine_status.setStyleSheet(
            "background-color: #142030; color: #4d88c4; border: 1px solid #4d88c4; "
            "border-radius: 3px; padding: 2px 9px; font-family: 'Consolas', 'Segoe UI'; "
            "font-size: 8.2pt; font-weight: 700;"
        )
        hdr_row.addWidget(self.lbl_map_engine_status)
        sc_l.addLayout(hdr_row)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(10)

        hk_map = self.cfg.hotkeys.get("toggle_map", "Alt+M")
        hk_ct = self.cfg.hotkeys.get("toggle_map_clickthrough", "Alt+Shift+M")

        self.btn_map_toggle = QPushButton(f"Показать / скрыть карту ({hk_map})")
        self.btn_map_toggle.setObjectName("primaryBtn")
        self.btn_map_toggle.setIcon(get_icon("map", size=15, color="#0d1117"))
        self.btn_map_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_toggle.clicked.connect(self.toggle_map_requested.emit)
        actions_row.addWidget(self.btn_map_toggle)

        self.btn_map_clickthrough = QPushButton(f"Сквозные клики ({hk_ct})")
        self.btn_map_clickthrough.setCheckable(True)
        self.btn_map_clickthrough.setChecked(bool(getattr(self.cfg, "map_click_through", False)))
        self.btn_map_clickthrough.setIcon(get_icon("lock", size=15, color=DEFAULT_ICON_COLOR))
        self.btn_map_clickthrough.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_clickthrough.toggled.connect(self.map_click_through_requested.emit)
        actions_row.addWidget(self.btn_map_clickthrough)

        self.btn_map_unload = QPushButton("Освободить ОЗУ (выгрузить карту)")
        self.btn_map_unload.setIcon(get_icon("trash", size=15, color=DEFAULT_ICON_COLOR))
        self.btn_map_unload.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_unload.clicked.connect(self.map_unload_requested.emit)
        actions_row.addWidget(self.btn_map_unload)

        self.btn_map_browser = QPushButton("Открыть в браузере")
        self.btn_map_browser.setIcon(get_icon("eye", size=15, color=DEFAULT_ICON_COLOR))
        self.btn_map_browser.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_browser.clicked.connect(self.map_open_browser_requested.emit)
        actions_row.addWidget(self.btn_map_browser)
        actions_row.addStretch()
        sc_l.addLayout(actions_row)
        layout.addWidget(status_card)

        # Two-column settings grid
        cols = QHBoxLayout()
        cols.setSpacing(16)

        # Left column: Layout, Opacity & Display Flags
        layout_box = QGroupBox("Положение, пресет и прозрачность")
        lf = QFormLayout(layout_box)
        lf.setSpacing(10)

        self.cmb_map_preset = QComboBox()
        for key, lbl in _MAP_PRESET_ITEMS:
            self.cmb_map_preset.addItem(lbl, key)
        cur_preset = str(getattr(self.cfg, "map_preset", "pda_center"))
        p_idx = next((i for i, (k, _) in enumerate(_MAP_PRESET_ITEMS) if k == cur_preset), 0)
        self.cmb_map_preset.setCurrentIndex(p_idx)
        self.cmb_map_preset.currentIndexChanged.connect(self._on_map_preset_combo_changed)
        lf.addRow("Пресет окна:", self.cmb_map_preset)

        op_row = QHBoxLayout()
        self.sld_map_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sld_map_opacity.setRange(30, 100)
        init_map_op = int(round(float(getattr(self.cfg, "map_opacity", 0.90)) * 100))
        self.sld_map_opacity.setValue(max(30, min(100, init_map_op)))
        self.lbl_map_opacity_val = QLabel(f"{self.sld_map_opacity.value()}%")
        self.lbl_map_opacity_val.setFixedWidth(44)
        self.lbl_map_opacity_val.setStyleSheet("font-family: 'Consolas', 'Segoe UI'; color: #8592a6;")
        self.sld_map_opacity.valueChanged.connect(self._on_map_opacity_slider_changed)
        op_row.addWidget(self.sld_map_opacity)
        op_row.addWidget(self.lbl_map_opacity_val)
        lf.addRow("Прозрачность карты:", op_row)

        self.chk_map_compact = QCheckBox("Компактный вид (скрыть шапку сайта)")
        self.chk_map_compact.setChecked(bool(getattr(self.cfg, "map_compact_css", True)))
        self.chk_map_compact.toggled.connect(self.map_compact_css_requested.emit)
        lf.addRow("", self.chk_map_compact)

        self.chk_map_wda = QCheckBox("Скрывать карту от OBS/захвата (WDA)")
        self.chk_map_wda.setChecked(bool(getattr(self.cfg, "map_exclude_capture", True)))
        self.chk_map_wda.toggled.connect(self.map_exclude_capture_requested.emit)
        lf.addRow("", self.chk_map_wda)

        self.btn_map_reset_pos = QPushButton("Сбросить позицию окна")
        self.btn_map_reset_pos.setIcon(get_icon("reset", size=15, color=DEFAULT_ICON_COLOR))
        self.btn_map_reset_pos.clicked.connect(self.map_reset_position_requested.emit)
        lf.addRow("", self.btn_map_reset_pos)

        cols.addWidget(layout_box, 1)

        # Right column: Custom URL & RAM Auto-Unload
        mem_box = QGroupBox("Адрес карты и управление памятью (ОЗУ)")
        mf = QFormLayout(mem_box)
        mf.setSpacing(10)

        url_row = QHBoxLayout()
        url_row.setSpacing(6)
        self.ed_map_url = QLineEdit(str(getattr(self.cfg, "map_url", DEFAULT_MAP_URL)))
        self.ed_map_url.setPlaceholderText(DEFAULT_MAP_URL)
        self.ed_map_url.returnPressed.connect(self._on_map_url_apply)
        url_row.addWidget(self.ed_map_url, 1)

        self.btn_map_url_apply = QPushButton("Открыть")
        self.btn_map_url_apply.clicked.connect(self._on_map_url_apply)
        url_row.addWidget(self.btn_map_url_apply)

        self.btn_map_url_reset = QPushButton("Сбросить")
        self.btn_map_url_reset.clicked.connect(self._on_map_url_reset)
        url_row.addWidget(self.btn_map_url_reset)
        mf.addRow("URL карты:", url_row)

        self.cmb_map_auto_unload = QComboBox()
        for mins, lbl in _MAP_UNLOAD_ITEMS:
            self.cmb_map_auto_unload.addItem(lbl, mins)
        cur_unload = int(getattr(self.cfg, "map_auto_unload_minutes", 5))
        u_idx = next((i for i, (m, _) in enumerate(_MAP_UNLOAD_ITEMS) if m == cur_unload), -1)
        if u_idx < 0:
            self.cmb_map_auto_unload.addItem(f"{cur_unload} мин", cur_unload)
            u_idx = self.cmb_map_auto_unload.count() - 1
        self.cmb_map_auto_unload.setCurrentIndex(u_idx)
        self.cmb_map_auto_unload.currentIndexChanged.connect(self._on_map_auto_unload_changed)
        mf.addRow("Автовыгрузка из ОЗУ в фоне:", self.cmb_map_auto_unload)

        info_note = QLabel(
            "• Встроенный движок QtWebEngine запускается лениво — 0 МБ ОЗУ до первого нажатия Alt+M.\n"
            "• При скрытии окна рендеринг и звук замораживаются, а через выбранный таймер процесс "
            "Chromium полностью выгружается с сохранением кеша и масштаба в data/web_profile/.\n"
            "• В режиме «Сквозные клики» заголовок скрывается, а клики и прицеливание проходят сквозь карту в STALZONE."
        )
        info_note.setWordWrap(True)
        info_note.setStyleSheet("color: #8592a6; font-size: 8.4pt; padding-top: 4px;")
        mf.addRow("", info_note)

        cols.addWidget(mem_box, 1)
        layout.addLayout(cols)
        layout.addStretch()

        self._last_map_engine_state = "unloaded"
        self._last_map_visible = False
        self.tabs.addTab(tab, get_icon("map", size=15, color=GOLD_ICON_COLOR), "Карта Зоны")

    def sync_map_state(
        self,
        engine_state: str,
        visible: bool,
        click_through: bool,
        cfg: AppConfig | None = None,
    ) -> None:
        """Synchronize Tab 6 widgets with live MapOverlayWindow state & config."""
        self._last_map_engine_state = str(engine_state or "unloaded")
        self._last_map_visible = bool(visible)
        if self._last_map_engine_state == "active":
            self._map_ever_activated = True

        if self._last_map_engine_state == "active":
            badge_txt = "Активна"
            badge_col, badge_bg = "#3ca374", "#12241c"
        elif self._last_map_engine_state == "sleeping":
            badge_txt = "Спит (фон)"
            badge_col, badge_bg = "#4d88c4", "#142030"
        elif self._last_map_engine_state == "fallback":
            badge_txt = "Браузерный режим"
            badge_col, badge_bg = "#d99a2b", "#261e11"
        else:
            badge_txt = "Выгружена / 0 МБ" if self._map_ever_activated else "Спит / 0 МБ"
            badge_col, badge_bg = "#8592a6", "#1a2130"

        self.lbl_map_engine_status.setText(badge_txt)
        self.lbl_map_engine_status.setStyleSheet(
            f"background-color: {badge_bg}; color: {badge_col}; border: 1px solid {badge_col}; "
            f"border-radius: 3px; padding: 2px 9px; font-family: 'Consolas', 'Segoe UI'; "
            f"font-size: 8.2pt; font-weight: 700;"
        )

        vis_txt = "На экране (сквозная)" if (visible and click_through) else ("На экране" if visible else "Скрыта")
        self.lbl_map_vis_status.setText(vis_txt)

        self.btn_map_clickthrough.blockSignals(True)
        self.btn_map_clickthrough.setChecked(bool(click_through))
        self.btn_map_clickthrough.blockSignals(False)

        self.btn_map_unload.setEnabled(self._last_map_engine_state in ("active", "sleeping"))

        if cfg is not None:
            hk_map = cfg.hotkeys.get("toggle_map", "Alt+M")
            hk_ct = cfg.hotkeys.get("toggle_map_clickthrough", "Alt+Shift+M")
            self.btn_map_toggle.setText(f"Показать / скрыть карту ({hk_map})")
            self.btn_map_clickthrough.setText(f"Сквозные клики ({hk_ct})")

            p_idx = next((i for i, (k, _) in enumerate(_MAP_PRESET_ITEMS) if k == cfg.map_preset), 0)
            self.cmb_map_preset.blockSignals(True)
            self.cmb_map_preset.setCurrentIndex(p_idx)
            self.cmb_map_preset.blockSignals(False)

            op_pct = max(30, min(100, int(round(cfg.map_opacity * 100))))
            self.sld_map_opacity.blockSignals(True)
            self.sld_map_opacity.setValue(op_pct)
            self.sld_map_opacity.blockSignals(False)
            self.lbl_map_opacity_val.setText(f"{op_pct}%")

            if not self.ed_map_url.hasFocus():
                self.ed_map_url.setText(cfg.map_url)

            self.chk_map_compact.blockSignals(True)
            self.chk_map_compact.setChecked(bool(cfg.map_compact_css))
            self.chk_map_compact.blockSignals(False)

            self.chk_map_wda.blockSignals(True)
            self.chk_map_wda.setChecked(bool(cfg.map_exclude_capture))
            self.chk_map_wda.blockSignals(False)

            u_idx = self.cmb_map_auto_unload.findData(int(cfg.map_auto_unload_minutes))
            if u_idx >= 0:
                self.cmb_map_auto_unload.blockSignals(True)
                self.cmb_map_auto_unload.setCurrentIndex(u_idx)
                self.cmb_map_auto_unload.blockSignals(False)

    def _on_map_preset_combo_changed(self, _index: int) -> None:
        preset = self.cmb_map_preset.currentData()
        if isinstance(preset, str):
            self.map_preset_requested.emit(preset)

    def _on_map_opacity_slider_changed(self, value: int) -> None:
        self.lbl_map_opacity_val.setText(f"{value}%")
        self.map_opacity_requested.emit(value / 100.0)

    def _on_map_url_apply(self) -> None:
        self.map_url_requested.emit(self.ed_map_url.text().strip())

    def _on_map_url_reset(self) -> None:
        self.ed_map_url.setText(DEFAULT_MAP_URL)
        self.map_url_requested.emit(DEFAULT_MAP_URL)

    def _on_map_auto_unload_changed(self, _index: int) -> None:
        mins = self.cmb_map_auto_unload.currentData()
        if isinstance(mins, int):
            self.map_auto_unload_requested.emit(mins)

    # ------------------------------------------------------------------
    # Settings Handlers
    # ------------------------------------------------------------------
    def open_about_dialog(self) -> None:
        dlg = AboutDialog(theme_name=self._theme, parent=self)
        dlg.exec()

    def _on_theme_combo_changed(self, index: int) -> None:
        chosen = THEME_WINTER if index == 0 else THEME_DARK
        self.apply_theme(chosen)
        self.theme_changed.emit(chosen)

    def _on_snowfall_ui_changed(self, *_args) -> None:
        en = self.chk_snowfall.isChecked()
        intensity = str(self.cmb_snowfall_intensity.currentData() or "medium")
        self.cmb_snowfall_intensity.setEnabled(en)
        self.apply_snowfall_settings(en, intensity)
        self.snowfall_changed.emit(en, intensity)

    def _on_open_data_dir(self) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(DATA_DIR))
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось открыть папку data/:\n{exc}")

    def _on_save_settings(self) -> None:
        new_hotkeys = dict(self.cfg.hotkeys)
        seen_combos: dict[tuple[int, int], str] = {}
        invalid_msgs: list[str] = []
        for k, ed in self.hk_edits.items():
            val = ed.text().strip()
            if not val:
                invalid_msgs.append(f"• {k}: пустое значение")
                continue
            parsed = parse_hotkey_string(val)
            if parsed is None:
                invalid_msgs.append(f"• {k}: неверный формат «{val}»")
                continue
            if parsed in seen_combos:
                invalid_msgs.append(f"• {k}: «{val}» дублирует «{seen_combos[parsed]}»")
                continue
            seen_combos[parsed] = k
            new_hotkeys[k] = val

        if invalid_msgs:
            QMessageBox.warning(
                self,
                "Ошибка в горячих клавишах",
                "Исправьте некорректные или повторяющиеся горячие клавиши:\n" + "\n".join(invalid_msgs),
            )
            return

        self.cfg.theme = THEME_WINTER if self.cmb_theme.currentIndex() == 0 else THEME_DARK
        self.cfg.snowfall_enabled = self.chk_snowfall.isChecked()
        self.cfg.snowfall_intensity = normalize_snowfall_intensity(
            str(self.cmb_snowfall_intensity.currentData() or "medium")
        )
        self.cfg.sleep_when_game_closed = self.chk_sleep_closed.isChecked()
        self.cfg.game_mode = ["auto", "snowman", "turbovik"][self.cmb_mode.currentIndex()]
        self.cfg.capture_fps = float(self.spn_fps.value())
        self.cfg.overlay_opacity = self.sld_opacity.value() / 100.0
        self.cfg.safe_manual_mode = self.chk_safe_manual.isChecked()
        self.cfg.auto_hide = self.chk_auto_hide.isChecked()
        self.cfg.auto_detect_enabled = self.chk_auto_detect.isChecked()
        self.cfg.minimal_mode = self.chk_minimal.isChecked()
        self.cfg.show_runner_up = self.chk_runner.isChecked()
        self.cfg.show_zero_markers = self.chk_zeros.isChecked()
        self.cfg.check_updates_on_startup = self.chk_check_updates.isChecked()
        self.cfg.hotkeys = new_hotkeys
        self.config_changed.emit(self.cfg)

    def show_settings_apply_result(self, hotkey_errors: dict[str, str]) -> None:
        if hotkey_errors:
            details = "\n".join(f"• {action}: {reason}" for action, reason in hotkey_errors.items())
            QMessageBox.warning(
                self,
                "Настройки сохранены (конфликт клавиш)",
                "Настройки сохранены, но не удалось зарегистрировать часть глобальных клавиш:\n\n"
                f"{details}\n\n"
                "Выберите другие комбинации (например Ctrl+Shift+F8) и нажмите «Сохранить».",
            )
        else:
            QMessageBox.information(self, "Настройки сохранены", "Все параметры и горячие клавиши применены.")

    def sync_minimal_checkbox(self, minimal: bool) -> None:
        self.chk_minimal.blockSignals(True)
        self.chk_minimal.setChecked(minimal)
        self.chk_minimal.blockSignals(False)

    def sync_mode_combo(self, mode: str) -> None:
        idx = {"auto": 0, "snowman": 1, "turbovik": 2}.get(mode, 0)
        self.cmb_mode.blockSignals(True)
        self.cmb_mode.setCurrentIndex(idx)
        self.cmb_mode.blockSignals(False)

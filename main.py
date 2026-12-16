"""Stalzone Snowman Solver — Main application entry point.

Coordinates:
- Passive live screen capture worker thread with WindowFinder game-sleep & window tracking
- Transparent click-through Windows overlay (WDA_EXCLUDEFROMCAPTURE)
- Lazy interactive STALZONE Zone Map overlay (stalzone.wiki/maps, Alt+M / Alt+Shift+M)
- Interactive 5x6 drag-box calibrator
- System tray controller & global Win32 RegisterHotKey dispatcher
- Companion control panel (STALZONE Tactical PDA UI, Snowfall, Charts, Replay, Pattern Lab, Map)
- 3-Step Auto-Setup Wizard, crash log recovery, sanitized bug report bundles, and GitHub auto-updater
"""

from __future__ import annotations

import argparse
import inspect
import logging
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox
from shiboken6 import delete as shiboken_delete, isValid as shiboken_is_valid

from config import (
    ANALYTICS_PATH,
    APP_DIR,
    CONFIG_PATH,
    IS_FROZEN,
    LOGS_DIR,
    STATS_PATH,
    UPDATES_DIR,
    AppConfig,
    GridCalibration,
    load_config,
    save_config,
    validate_map_url,
)
from diagnostics.logger import find_recent_crash_log, mark_crash_log_seen, setup_logging
from diagnostics.reporter import build_github_bug_issue_url, create_diagnostic_bundle
from solver.engine import OUTCOME_TABLE, SnowmanSolver
from solver.models import BoardState, CellObservation, Rarity, SolverResult
from storage.analytics_store import BoardAnalyticsStore, MoveTrace
from storage.pattern_analyzer import build_empirical_prior_weights, yellows_to_hyp_index
from storage.stats_store import StatsStore
from ui.calibrator import GridCalibratorOverlay
from ui.control_window import ControlWindow
from ui.map_overlay import MapOverlayWindow
from ui.onboarding import OnboardingDialog
from ui.overlay import LotteryOverlay
from ui.tray import TrayController, create_app_icon
from ui.winter_widgets import UpdateAvailableDialog
from ui.win32_utils import (
    SingleInstanceGuard,
    WinHotkeyManager,
    get_monitor_rect_for_point,
    get_primary_monitor_rect,
)
from updater.github_updater import (
    UpdateInfo,
    check_latest_release,
    download_and_verify_update,
    launch_portable_updater,
)
from version import APP_NAME, APP_VERSION, GITHUB_REPO
from vision.capture import ScreenCapture
from vision.cell_classifier import CellClassifier, CellDebugInfo
from vision.grid_detector import GridDetector, compute_cell_rects
from vision.state_tracker import StateTracker
from vision.window_finder import GameWindowInfo, WindowFinder

logger = logging.getLogger("stalzone.main")

IDLE_THROTTLE_FRAMES = 12
IDLE_INTERVAL_SEC = 1.0


class UpdateCheckThread(QThread):
    """Non-blocking GitHub Releases version check thread."""

    update_found = Signal(object, bool)  # (UpdateInfo, is_manual)
    up_to_date = Signal(bool)  # (is_manual,)
    check_failed = Signal(str, bool)  # (error_msg, is_manual)

    def __init__(self, manual: bool = False, current_version: str = APP_VERSION) -> None:
        super().__init__()
        self._manual = bool(manual)
        self._current_version = current_version

    def run(self) -> None:
        if self.isInterruptionRequested():
            return
        try:
            info = check_latest_release(
                repo=GITHUB_REPO,
                current_version=self._current_version,
                timeout=6.0,
                raise_on_error=self._manual,
            )
            if self.isInterruptionRequested():
                return
            if info is not None:
                self.update_found.emit(info, self._manual)
            else:
                self.up_to_date.emit(self._manual)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.check_failed.emit(str(exc), self._manual)


class UpdateDownloadThread(QThread):
    """Background portable update zip downloader with SHA256 verification."""

    progress = Signal(int, int)
    downloaded = Signal(object, object)  # (UpdateInfo, Path)
    failed = Signal(str)

    def __init__(self, info: UpdateInfo, dest_dir: Path = UPDATES_DIR) -> None:
        super().__init__()
        self._info = info
        self._dest_dir = dest_dir

    def run(self) -> None:
        def _on_prog(rec: int, tot: int) -> None:
            if self.isInterruptionRequested():
                raise InterruptedError("Загрузка отменена")
            self.progress.emit(rec, tot)

        try:
            zip_path = download_and_verify_update(
                self._info,
                dest_dir=self._dest_dir,
                progress_cb=_on_prog,
                timeout=45.0,
            )
            if not self.isInterruptionRequested():
                self.downloaded.emit(self._info, zip_path)
        except InterruptedError:
            pass
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))


class CaptureWorker(QThread):
    """Background screen-capture + CV + solver worker (~4-5 FPS active, 1 FPS idle, ~0% CPU when game closed)."""

    state_updated = Signal(object, object, object, bool, bool, int, str, object)
    # (cal, board, solver_result, lottery_visible, conflict_warning, valid_cells, status_msg, cv_infos)
    card_completed = Signal(int, float, str)  # (clicks, duration_sec, mode)
    board_recorded = Signal(list, list, bool, int, float, str, list)
    # (yellow_indices, red_indices, full_reveal_seen, clicks, duration_sec, mode, move_history)
    full_reveal_observed = Signal(list, list)  # (yellow_indices, red_indices)
    auto_calibrated = Signal(object, int, int)  # (cal, screen_w, screen_h)
    mode_detected = Signal(str)  # "snowman" or "turbovik"

    def __init__(
        self,
        cfg: AppConfig,
        solver: SnowmanSolver,
        window_finder: WindowFinder | None = None,
    ) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._paused = bool(getattr(cfg, "safe_manual_mode", False))
        self._force_autodetect = False
        self._pending_reset = False
        self._manual_overrides: list[tuple[int, CellObservation]] = []
        self._cal_version = 0

        self._fps = max(1.5, min(12.0, cfg.capture_fps))
        self._auto_hide = cfg.auto_hide
        self._auto_detect_enabled = cfg.auto_detect_enabled
        self._sleep_when_game_closed = bool(getattr(cfg, "sleep_when_game_closed", True))
        self._game_mode_pref = cfg.game_mode
        self._detected_mode = "snowman"

        self.capture = ScreenCapture()
        self.classifier = CellClassifier()
        self.detector = GridDetector(self.classifier)
        self.solver = solver
        self.tracker = StateTracker(self.solver)
        self._window_finder = window_finder if window_finder is not None else WindowFinder()

        # Relative window tracking state (so moving windowed STALZONE drags calibration & overlay)
        self._anchor_hwnd: int | None = None
        self._anchor_rel_offset: tuple[int, int] | None = None
        self._anchor_client_size: tuple[int, int] | None = None
        self._sleeping_game_absent: bool = False

        # Query primary monitor dimensions via Win32 (avoids allocating a main-thread mss DC)
        _, _, sw, sh = get_primary_monitor_rect()
        self._screen_w = sw
        self._screen_h = sh
        self._calibration: GridCalibration | None = cfg.get_calibration(sw, sh)
        self._last_result: SolverResult | None = None
        self._last_cv_infos: list[CellDebugInfo] | None = None
        self._last_autodetect_ts = 0.0
        self._bad_cal_streak = 0
        self._idle_streak = 0
        self._prev_board: BoardState = BoardState()
        self._card_moves: list[MoveTrace] = []
        self._full_reveal_sent_for_card: bool = False

    @staticmethod
    def compute_loop_interval(fps: float, idle_streak: int) -> float:
        """Return target capture interval: 1.0s when idle >= 12 frames, else 1.0 / fps."""
        if idle_streak >= IDLE_THROTTLE_FRAMES:
            return IDLE_INTERVAL_SEC
        safe_fps = max(1.5, min(12.0, float(fps)))
        return 1.0 / safe_fps

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def detected_mode(self) -> str:
        with self._lock:
            return self._detected_mode

    def stop(self) -> None:
        self._stop_event.set()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = bool(paused)
            if not self._paused:
                self._idle_streak = 0

    def set_calibration(self, cal: GridCalibration | None) -> None:
        with self._lock:
            self._calibration = cal
            self._cal_version += 1
            self._pending_reset = True
            self._idle_streak = 0
            self._anchor_hwnd = None
            self._anchor_rel_offset = None
            self._anchor_client_size = None

    def trigger_autodetect(self) -> None:
        with self._lock:
            self._force_autodetect = True
            self._idle_streak = 0

    def request_reset(self) -> None:
        with self._lock:
            self._pending_reset = True
            self._idle_streak = 0

    def queue_manual_override(self, idx: int, obs: CellObservation) -> None:
        with self._lock:
            self._manual_overrides.append((idx, obs))

    def apply_config(self, cfg: AppConfig) -> None:
        with self._lock:
            self._fps = max(1.5, min(12.0, cfg.capture_fps))
            self._auto_hide = cfg.auto_hide
            self._auto_detect_enabled = cfg.auto_detect_enabled
            self._sleep_when_game_closed = bool(getattr(cfg, "sleep_when_game_closed", True))
            self._game_mode_pref = cfg.game_mode

    def _effective_mode(self, mode_pref: str) -> str:
        if mode_pref in ("snowman", "turbovik"):
            return mode_pref
        with self._lock:
            return self._detected_mode

    def _anchor_calibration_to_window(self, cal: GridCalibration, game_win: GameWindowInfo | None) -> None:
        """Record relative grid offset inside game_win.client_rect for seamless window-move tracking."""
        if game_win is not None and game_win.has_valid_client_area:
            if WindowFinder.is_calibration_in_client(cal, game_win.client_rect):
                self._anchor_hwnd = game_win.hwnd
                self._anchor_rel_offset = WindowFinder.compute_relative_offset(cal, game_win.client_rect)
                self._anchor_client_size = (game_win.client_rect[2], game_win.client_rect[3])
                return
        self._anchor_hwnd = None
        self._anchor_rel_offset = None
        self._anchor_client_size = None

    def _detect_grid_in_frame(
        self,
        full_img,
        screen_offset: tuple[int, int],
        game_win: GameWindowInfo | None,
    ) -> GridCalibration | None:
        """Run GridDetector restricted to game_win.client_rect ROI when available, with full-frame fallback."""
        roi = game_win.client_rect if (game_win is not None and game_win.has_valid_client_area) else None
        sig = inspect.signature(self.detector.detect_grid)
        if roi is not None and "roi_rect" in sig.parameters:
            det = self.detector.detect_grid(full_img, screen_offset=screen_offset, roi_rect=roi)
            if det is not None:
                return det
        return self.detector.detect_grid(full_img, screen_offset=screen_offset)

    def _close_thread_capture(self) -> None:
        """Close the worker thread's mss.MSS() handle cleanly to avoid GDI DC leaks."""
        close_thr = getattr(self.capture, "close_current_thread", None)
        if callable(close_thr):
            try:
                close_thr()
            except Exception:
                pass
            return
        close_fn = getattr(self.capture, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
            return
        local = getattr(self.capture, "_local", None)
        sct = getattr(local, "sct", None) if local is not None else None
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
            local.sct = None

    def run(self) -> None:
        try:
            while not self._stop_event.is_set():
                t_loop = time.monotonic()

                with self._lock:
                    paused = self._paused
                    cal = self._calibration
                    cal_ver = self._cal_version
                    fps = self._fps
                    auto_hide = self._auto_hide
                    auto_detect = self._auto_detect_enabled
                    sleep_when_closed = self._sleep_when_game_closed
                    force_auto = self._force_autodetect
                    self._force_autodetect = False
                    do_reset = self._pending_reset
                    self._pending_reset = False
                    overrides = list(self._manual_overrides)
                    self._manual_overrides.clear()
                    mode_pref = self._game_mode_pref

                if do_reset:
                    self.tracker.reset_card()
                    self._last_cv_infos = None
                    self._prev_board = BoardState()
                    self._card_moves.clear()
                    self._full_reveal_sent_for_card = False
                    self._idle_streak = 0
                    self._last_result = self.solver.solve(self.tracker.board)
                    self.state_updated.emit(
                        cal,
                        self.tracker.board.copy(),
                        self._last_result,
                        self.tracker.lottery_visible or (not auto_hide),
                        False,
                        0,
                        "Карта сброшена",
                        None,
                    )

                if overrides:
                    for idx, obs in overrides:
                        self.tracker.set_manual_cell(idx, obs)
                    self._last_result = self.solver.solve(self.tracker.board)
                    conflict = not self._last_result.consistent
                    self.state_updated.emit(
                        cal,
                        self.tracker.board.copy(),
                        self._last_result,
                        self.tracker.lottery_visible or (not auto_hide),
                        conflict,
                        30,
                        "Ручная правка (проверь согласованность!)" if conflict else "Ручная правка применена",
                        self._last_cv_infos,
                    )

                if paused:
                    self._stop_event.wait(0.15)
                    continue

                try:
                    # 0. Passive WindowFinder check: ~0% CPU sleep when STALZONE is closed or minimized
                    game_win = self._window_finder.find_game_window()
                    if sleep_when_closed and not force_auto:
                        if game_win is None or game_win.is_minimized or not game_win.has_valid_client_area:
                            if not self._sleeping_game_absent:
                                self._sleeping_game_absent = True
                                self.state_updated.emit(
                                    cal,
                                    self.tracker.board.copy(),
                                    self._last_result,
                                    False,
                                    False,
                                    0,
                                    "Сон захвата: STALZONE закрыт или свёрнут",
                                    None,
                                )
                            self._idle_streak = max(self._idle_streak + 1, IDLE_THROTTLE_FRAMES)
                            self._stop_event.wait(IDLE_INTERVAL_SEC)
                            continue
                    self._sleeping_game_absent = False

                    # Keep calibration anchored to moving windowed STALZONE automatically
                    if cal is not None and game_win is not None and game_win.has_valid_client_area:
                        if self._anchor_hwnd == game_win.hwnd and self._anchor_rel_offset is not None:
                            moved = WindowFinder.translate_calibration(
                                cal,
                                self._anchor_rel_offset,
                                game_win.client_rect,
                                prev_client_size=self._anchor_client_size,
                            )
                            if (moved.x, moved.y, moved.w, moved.h) != (cal.x, cal.y, cal.w, cal.h):
                                cal = moved
                                self._anchor_client_size = (game_win.client_rect[2], game_win.client_rect[3])
                                self._anchor_rel_offset = WindowFinder.compute_relative_offset(
                                    moved, game_win.client_rect
                                )
                                with self._lock:
                                    if self._cal_version == cal_ver:
                                        self._calibration = moved
                        elif WindowFinder.is_calibration_in_client(cal, game_win.client_rect):
                            self._anchor_calibration_to_window(cal, game_win)

                    # 1. Auto-detect grid if requested or no calibration exists yet
                    if force_auto or (cal is None and auto_detect and (t_loop - self._last_autodetect_ts) >= 1.2):
                        self._last_autodetect_ts = t_loop
                        full_img, (mon_x, mon_y, mon_w, mon_h) = self.capture.grab_primary_screen()
                        self._screen_w, self._screen_h = mon_w, mon_h
                        detected = self._detect_grid_in_frame(full_img, (mon_x, mon_y), game_win)
                        if detected is not None:
                            accepted = False
                            with self._lock:
                                if self._cal_version == cal_ver:
                                    self._calibration = detected
                                    self._cal_version += 1
                                    accepted = True
                            if accepted:
                                cal = detected
                                self._anchor_calibration_to_window(detected, game_win)
                                self._idle_streak = 0
                                self.tracker.reset_card()
                                self.auto_calibrated.emit(detected, mon_w, mon_h)
                                if mode_pref == "auto":
                                    local_cal = GridCalibration(
                                        x=detected.x - mon_x,
                                        y=detected.y - mon_y,
                                        w=detected.w,
                                        h=detected.h,
                                        gap_x_ratio=detected.gap_x_ratio,
                                        gap_y_ratio=detected.gap_y_ratio,
                                    )
                                    m_det = self.detector.detect_game_mode(full_img, local_cal)
                                    if m_det:
                                        changed = False
                                        with self._lock:
                                            if m_det != self._detected_mode:
                                                self._detected_mode = m_det
                                                changed = True
                                        if changed:
                                            self.mode_detected.emit(m_det)
                        elif force_auto:
                            self.state_updated.emit(
                                cal,
                                self.tracker.board.copy(),
                                self._last_result,
                                (self.tracker.lottery_visible if auto_hide else True) if cal is not None else False,
                                False,
                                0,
                                "Сетка 5×6 не найдена — откройте лотерею или нажмите F9",
                                self._last_cv_infos,
                            )

                    # 2. Fast cropped capture & classification when calibrated
                    if cal is not None:
                        cx = cal.x + cal.w // 2
                        cy = cal.y + cal.h // 2
                        mon_x, mon_y, mon_w, mon_h = get_monitor_rect_for_point(cx, cy)
                        pad_side = 10
                        pad_top = max(10, int(cal.h * 0.18)) if mode_pref == "auto" else 10
                        gx0 = max(mon_x, cal.x - pad_side)
                        gy0 = max(mon_y, cal.y - pad_top)
                        gx1 = min(mon_x + mon_w, cal.x + cal.w + pad_side)
                        gy1 = min(mon_y + mon_h, cal.y + cal.h + pad_side)

                        if gx1 - gx0 >= 100 and gy1 - gy0 >= 80:
                            crop = self.capture.grab_region(gx0, gy0, gx1 - gx0, gy1 - gy0)
                            cell_rects = compute_cell_rects(cal, origin_x=gx0, origin_y=gy0)
                            infos, valid_cnt = self.classifier.classify_board(crop, cell_rects)
                            self._last_cv_infos = infos

                            if mode_pref == "auto" and valid_cnt >= 22:
                                local_cal = GridCalibration(
                                    x=cal.x - gx0,
                                    y=cal.y - gy0,
                                    w=cal.w,
                                    h=cal.h,
                                    gap_x_ratio=cal.gap_x_ratio,
                                    gap_y_ratio=cal.gap_y_ratio,
                                )
                                m_det = self.detector.detect_game_mode(crop, local_cal)
                                if m_det:
                                    changed = False
                                    with self._lock:
                                        if m_det != self._detected_mode:
                                            self._detected_mode = m_det
                                            changed = True
                                    if changed:
                                        self.mode_detected.emit(m_det)

                            upd = self.tracker.process_frame(infos, valid_cnt)
                            visible = upd.lottery_visible if auto_hide else True

                            # Adaptive idle FPS tracking
                            if self.tracker.lottery_visible:
                                self._idle_streak = 0
                            else:
                                self._idle_streak += 1

                            if auto_detect and (valid_cnt < 26 or upd.conflict_warning):
                                self._bad_cal_streak += 1
                                if self._bad_cal_streak >= 8 and (t_loop - self._last_autodetect_ts) >= 2.5:
                                    self._last_autodetect_ts = t_loop
                                    full_img, (f_mx, f_my, f_mw, f_mh) = self.capture.grab_primary_screen()
                                    re_det = self._detect_grid_in_frame(full_img, (f_mx, f_my), game_win)
                                    if re_det is not None:
                                        shifted = (
                                            abs(re_det.x - cal.x) > 12
                                            or abs(re_det.y - cal.y) > 12
                                            or abs(re_det.w - cal.w) > 12
                                            or abs(re_det.h - cal.h) > 12
                                        )
                                        if shifted:
                                            re_local = GridCalibration(
                                                x=re_det.x - f_mx,
                                                y=re_det.y - f_my,
                                                w=re_det.w,
                                                h=re_det.h,
                                                gap_x_ratio=re_det.gap_x_ratio,
                                                gap_y_ratio=re_det.gap_y_ratio,
                                            )
                                            _, re_valid = self.classifier.classify_board(
                                                full_img, compute_cell_rects(re_local)
                                            )
                                            if re_valid >= max(28, valid_cnt + 4):
                                                with self._lock:
                                                    if self._cal_version == cal_ver:
                                                        self._calibration = re_det
                                                        self._cal_version += 1
                                                        cal = re_det
                                                        self._bad_cal_streak = 0
                                                        self._idle_streak = 0
                                                self._anchor_calibration_to_window(re_det, game_win)
                                                self.tracker.reset_card()
                                                self.auto_calibrated.emit(re_det, f_mw, f_mh)
                                                continue
                            else:
                                self._bad_cal_streak = 0

                            if upd.board_changed or self._last_result is None:
                                prev_res = self._last_result
                                if upd.board.opened_count < self._prev_board.opened_count:
                                    self._card_moves.clear()
                                    self._full_reveal_sent_for_card = False
                                else:
                                    newly_opened = [
                                        i
                                        for i in range(len(upd.board.cells))
                                        if upd.board.cells[i].opened and not self._prev_board.cells[i].opened
                                    ]
                                    if 1 <= len(newly_opened) <= 3:
                                        best_before = (
                                            prev_res.best_move.index
                                            if (prev_res is not None and prev_res.best_move is not None)
                                            else -1
                                        )
                                        for c_idx in newly_opened:
                                            obs = upd.board.cells[c_idx]
                                            p_before = (
                                                float(prev_res.probs[c_idx])
                                                if (prev_res is not None and prev_res.consistent)
                                                else 0.0
                                            )
                                            self._card_moves.append(
                                                MoveTrace(
                                                    step=len(self._card_moves) + 1,
                                                    cell=c_idx,
                                                    bg=obs.bg.value,
                                                    border=obs.border.value,
                                                    prob_before=round(p_before, 4),
                                                    was_solver_best=(c_idx == best_before),
                                                )
                                            )
                                self._prev_board = upd.board.copy()
                                self._last_result = self.solver.solve(upd.board)

                            if upd.completed_card_clicks is not None:
                                eff_mode = self._effective_mode(mode_pref)
                                self.card_completed.emit(
                                    upd.completed_card_clicks,
                                    upd.completed_card_duration_sec,
                                    eff_mode,
                                )
                                y_idx = [
                                    i
                                    for i, c in enumerate(upd.board.cells)
                                    if c.opened and c.bg == Rarity.YELLOW
                                ]
                                r_idx = [
                                    i
                                    for i, c in enumerate(upd.board.cells)
                                    if c.opened and c.bg == Rarity.RED
                                ]
                                full_rev = upd.board.opened_count >= 29
                                if len(y_idx) == 4:
                                    self.board_recorded.emit(
                                        y_idx,
                                        r_idx,
                                        full_rev,
                                        upd.completed_card_clicks,
                                        upd.completed_card_duration_sec,
                                        eff_mode,
                                        list(self._card_moves),
                                    )
                                    if full_rev:
                                        self._full_reveal_sent_for_card = True
                            elif (
                                upd.board.is_complete
                                and upd.board.opened_count >= 29
                                and not self._full_reveal_sent_for_card
                            ):
                                y_idx = [
                                    i
                                    for i, c in enumerate(upd.board.cells)
                                    if c.opened and c.bg == Rarity.YELLOW
                                ]
                                r_idx = [
                                    i
                                    for i, c in enumerate(upd.board.cells)
                                    if c.opened and c.bg == Rarity.RED
                                ]
                                if len(y_idx) == 4:
                                    self._full_reveal_sent_for_card = True
                                    self.full_reveal_observed.emit(y_idx, r_idx)

                            self.state_updated.emit(
                                cal,
                                upd.board,
                                self._last_result,
                                visible,
                                upd.conflict_warning,
                                upd.valid_cells_count,
                                upd.status_message,
                                infos,
                            )
                    else:
                        # No calibration yet -> count as idle for low CPU polling
                        self._idle_streak += 1
                except Exception as exc:
                    logger.warning("CaptureWorker iteration error: %s", exc)
                    self.state_updated.emit(
                        cal,
                        self.tracker.board.copy(),
                        self._last_result,
                        False,
                        False,
                        0,
                        f"Ошибка захвата: {exc}",
                        None,
                    )

                elapsed = time.monotonic() - t_loop
                target_interval = self.compute_loop_interval(fps, self._idle_streak)
                sleep_for = max(0.02, target_interval - elapsed)
                self._stop_event.wait(sleep_for)
        finally:
            self._close_thread_capture()


class AppController(QObject):
    """Top-level coordinator connecting overlay, map overlay, worker, hotkeys, tray, updater, and panel."""

    def __init__(
        self,
        app: QApplication,
        start_panel: bool = False,
        config_path: Path = CONFIG_PATH,
        stats_path: Path = STATS_PATH,
        analytics_path: Path = ANALYTICS_PATH,
        skip_onboarding: bool = False,
        check_updates: bool = True,
        logs_dir: Path = LOGS_DIR,
    ) -> None:
        super().__init__()
        self.app = app
        self._config_path = config_path
        self._logs_dir = logs_dir
        self.cfg = load_config(config_path)
        self.stats = StatsStore(stats_path)
        self.analytics = BoardAnalyticsStore(analytics_path)
        self.solver = SnowmanSolver()
        self._uniform_replay_solver = SnowmanSolver(use_opening_book=True)
        self._sync_solver_prior()
        self.icon = create_app_icon()
        self.app.setWindowIcon(self.icon)
        self.app.setQuitOnLastWindowClosed(False)

        launch_manual_cal = False

        # First-run 3-Step Auto-Setup Wizard (skipped in automated tests via skip_onboarding=True)
        if not self.cfg.onboarding_completed and not skip_onboarding:
            dlg = OnboardingDialog(
                version=APP_VERSION,
                initial_theme=self.cfg.theme,
                initial_safe_mode=self.cfg.safe_manual_mode,
                hotkeys=self.cfg.hotkeys,
                initial_snowfall_enabled=self.cfg.snowfall_enabled,
                initial_snowfall_intensity=self.cfg.snowfall_intensity,
                initial_sleep_when_closed=self.cfg.sleep_when_game_closed,
            )
            if dlg.exec() == OnboardingDialog.DialogCode.Accepted:
                self._apply_wizard_result(dlg.get_result(), persist=False)
                launch_manual_cal = dlg.manual_calibration_requested and not self.cfg.safe_manual_mode
            self.cfg.onboarding_completed = True
            save_config(self.cfg, self._config_path)
            if self.cfg.safe_manual_mode:
                start_panel = True

        self._safe_manual_mode = bool(self.cfg.safe_manual_mode)
        self._overlay_enabled = not self._safe_manual_mode
        self._active_mode = self.cfg.game_mode if self.cfg.game_mode != "auto" else "snowman"
        self._last_lottery_visible = False
        self._cleaned_up = False
        self._update_check_thread: UpdateCheckThread | None = None
        self._update_dl_thread: UpdateDownloadThread | None = None
        self._update_dialog: UpdateAvailableDialog | None = None

        # UI components
        self.overlay = LotteryOverlay()
        self.overlay.set_theme(self.cfg.theme)
        self.overlay.configure(
            minimal_mode=self.cfg.minimal_mode,
            show_runner_up=self.cfg.show_runner_up,
            show_zero_markers=self.cfg.show_zero_markers,
            opacity=self.cfg.overlay_opacity,
            hotkeys=self.cfg.hotkeys,
        )
        self.overlay.set_game_mode(self._active_mode)
        self.overlay.set_enabled(self._overlay_enabled and not self.cfg.safe_manual_mode)

        # Strictly lazy interactive STALZONE Map Overlay (0 Chromium / 0 RAM until Alt+M!)
        self.map_overlay = MapOverlayWindow()
        self.map_overlay.apply_config(self.cfg)

        self.calibrator = GridCalibratorOverlay()
        self.control_window = ControlWindow(
            self.cfg, self.solver, self.stats, self.icon, analytics_store=self.analytics
        )
        self.tray = TrayController(self.icon, parent=self)
        self.tray.sync_state(
            self._overlay_enabled,
            self.cfg.minimal_mode,
            self.cfg.game_mode,
            safe_manual_mode=self.cfg.safe_manual_mode,
            map_click_through=self.cfg.map_click_through,
        )
        self.tray.sync_hotkeys(self.cfg.hotkeys)

        # Global Win32 hotkeys (includes toggle_map & toggle_map_clickthrough)
        self.hotkeys = WinHotkeyManager(self)
        self.hotkeys.install(self.app)
        self.hotkeys.register_all(self.cfg.hotkeys)

        # Background capture worker (starts paused if safe_manual_mode is active)
        self.worker = CaptureWorker(self.cfg, self.solver)
        if self.cfg.safe_manual_mode:
            self.worker.set_paused(True)

        self._connect_signals()
        self._sync_map_ui()
        self.app.aboutToQuit.connect(self._cleanup)
        self.tray.show()
        self.worker.start()

        if self.hotkeys.last_errors:
            err_lines = "\n".join(f"{act}: {msg}" for act, msg in self.hotkeys.last_errors.items())
            self.tray.notify_warning(
                "Конфликт горячих клавиш",
                f"Часть хоткеев занята другой программой:\n{err_lines}\nИзмените их в Настройках.",
            )

        if start_panel or self.cfg.safe_manual_mode:
            self.control_window.show()
        elif not self.hotkeys.last_errors:
            hk_cal = self.cfg.hotkeys.get("calibrate", "F9")
            hk_pan = self.cfg.hotkeys.get("toggle_panel", "F10")
            hk_map = self.cfg.hotkeys.get("toggle_map", "Alt+M")
            self.tray.notify(
                f"{APP_NAME} v{APP_VERSION} запущен",
                f"Откройте Лотерею Снеговика — сетка найдётся сама.\n"
                f"[{hk_cal}] Сетка  ·  [{hk_pan}] Панель  ·  [{hk_map}] Карта Зоны",
            )

        if launch_manual_cal:
            QTimer.singleShot(250, self._start_calibration)

        # Check for unacknowledged crash logs from previous session (non-blocking)
        if not skip_onboarding:
            recent_crash = find_recent_crash_log(logs_dir=self._logs_dir)
            if recent_crash is not None:
                QTimer.singleShot(350, lambda p=recent_crash: self._prompt_recent_crash(p))

        # Startup GitHub release check (skipped in tests via check_updates=False)
        if check_updates and self.cfg.check_updates_on_startup:
            self.start_update_check(manual=False)

    def _apply_wizard_result(self, result: dict[str, Any], persist: bool = True) -> None:
        self.cfg.theme = result["theme"]
        self.cfg.safe_manual_mode = bool(result["safe_manual_mode"])
        self.cfg.snowfall_enabled = bool(result["snowfall_enabled"])
        self.cfg.snowfall_intensity = str(result["snowfall_intensity"])
        self.cfg.sleep_when_game_closed = bool(result["sleep_when_game_closed"])
        if isinstance(result.get("hotkeys"), dict):
            self.cfg.hotkeys.update(result["hotkeys"])
        det_cal = result.get("detected_calibration")
        det_size = result.get("detected_screen_size")
        if det_cal is not None and det_size is not None:
            self.cfg.set_calibration(int(det_size[0]), int(det_size[1]), det_cal)
        if persist:
            save_config(self.cfg, self._config_path)

    def _connect_signals(self) -> None:
        # Worker -> UI
        self.worker.state_updated.connect(self._on_worker_state)
        self.worker.card_completed.connect(self._on_card_completed)
        self.worker.board_recorded.connect(self._on_board_recorded)
        self.worker.full_reveal_observed.connect(self._on_full_reveal_observed)
        self.worker.auto_calibrated.connect(self._on_auto_calibrated)
        self.worker.mode_detected.connect(self._on_mode_detected)

        # Hotkeys
        self.hotkeys.hotkey_pressed.connect(self._on_hotkey)

        # Calibrator
        self.calibrator.calibrated.connect(self._on_manual_calibrated)
        self.calibrator.auto_detect_requested.connect(self._on_auto_detect_requested)
        self.calibrator.cancelled.connect(self._on_calibration_cancelled)

        # Map Overlay -> AppController
        self.map_overlay.settings_changed.connect(self._on_map_overlay_settings_changed)
        self.map_overlay.visibility_changed.connect(lambda _vis: self._sync_map_ui())
        self.map_overlay.click_through_changed.connect(lambda _ct: self._sync_map_ui())
        self.map_overlay.engine_state_changed.connect(lambda _st: self._sync_map_ui())

        # Tray
        self.tray.toggle_overlay_requested.connect(self._toggle_overlay)
        self.tray.toggle_minimal_requested.connect(self._toggle_minimal)
        self.tray.safe_mode_toggled.connect(self.set_safe_manual_mode)
        self.tray.toggle_map_requested.connect(self._toggle_map)
        self.tray.map_click_through_toggled.connect(self._set_map_click_through)
        self.tray.calibrate_requested.connect(self._start_calibration)
        self.tray.auto_detect_requested.connect(self._on_auto_detect_requested)
        self.tray.reset_card_requested.connect(self._reset_card)
        self.tray.toggle_panel_requested.connect(self._toggle_panel)
        self.tray.check_updates_requested.connect(lambda: self.start_update_check(manual=True))
        self.tray.mode_selected.connect(self._set_mode_pref)
        self.tray.quit_requested.connect(self._quit)

        # Control Window
        self.control_window.manual_cell_override.connect(self.worker.queue_manual_override)
        self.control_window.reset_card_requested.connect(self._reset_card)
        self.control_window.calibrate_requested.connect(self._start_calibration)
        self.control_window.auto_detect_requested.connect(self._on_auto_detect_requested)
        self.control_window.clear_calibration_requested.connect(self._clear_calibration)
        self.control_window.config_changed.connect(self._apply_config)
        self.control_window.adaptive_prior_changed.connect(self._on_adaptive_prior_changed)
        self.control_window.theme_changed.connect(self._on_theme_changed)
        self.control_window.safe_mode_changed.connect(self.set_safe_manual_mode)
        self.control_window.snowfall_changed.connect(self._on_snowfall_changed)
        self.control_window.check_updates_requested.connect(lambda: self.start_update_check(manual=True))
        self.control_window.update_now_requested.connect(self._on_update_now_requested)
        self.control_window.skip_version_requested.connect(self._on_skip_version_requested)
        self.control_window.bug_report_requested.connect(self._on_bug_report_requested)
        self.control_window.run_wizard_requested.connect(self._run_setup_wizard)

        # Control Window Map Tab -> MapOverlayWindow
        self.control_window.toggle_map_requested.connect(self._toggle_map)
        self.control_window.map_click_through_requested.connect(self._set_map_click_through)
        self.control_window.map_unload_requested.connect(self._unload_map_engine)
        self.control_window.map_open_browser_requested.connect(self.map_overlay.open_in_browser)
        self.control_window.map_preset_requested.connect(self._set_map_preset)
        self.control_window.map_opacity_requested.connect(self._set_map_opacity)
        self.control_window.map_url_requested.connect(self._set_map_url)
        self.control_window.map_compact_css_requested.connect(self._set_map_compact_css)
        self.control_window.map_exclude_capture_requested.connect(self._set_map_exclude_capture)
        self.control_window.map_auto_unload_requested.connect(self._set_map_auto_unload)
        self.control_window.map_reset_position_requested.connect(self._reset_map_position)

    def _on_worker_state(
        self,
        cal: GridCalibration | None,
        board: BoardState,
        res: SolverResult | None,
        visible: bool,
        conflict: bool,
        valid_cells: int,
        status_msg: str,
        cv_infos: list[CellDebugInfo] | None,
    ) -> None:
        if self.cfg.safe_manual_mode:
            return
        self._last_lottery_visible = bool(visible)
        self.overlay.update_state(cal, board, res, visible, conflict_warning=conflict)
        self.control_window.update_live_board(board, res, valid_cells, status_msg, cv_infos=cv_infos)
        self.control_window.sync_header_status(
            self._overlay_enabled, self.cfg.safe_manual_mode, lottery_visible=self._last_lottery_visible
        )

    def _replay_uniform_clicks(self, yellow_indices: list[int]) -> int:
        """Compute exact clicks the uniform solver takes on this exact 4-yellow layout."""
        hyp_idx = yellows_to_hyp_index(yellow_indices)
        if hyp_idx is None:
            return 0
        b = BoardState()
        steps = 0
        while not b.is_complete and steps < 30:
            res = self._uniform_replay_solver.solve(b, use_cache=True)
            if res.best_move is None:
                break
            c = res.best_move.index
            code = int(OUTCOME_TABLE[c, hyp_idx])
            b.cells[c] = CellObservation(
                opened=True,
                bg=Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                border=Rarity.YELLOW if (code & 1) else Rarity.GRAY,
            )
            steps += 1
        return steps

    def _sync_solver_prior(self) -> None:
        if self.cfg.use_adaptive_prior and len(self.analytics.records) >= 10:
            weights = build_empirical_prior_weights(
                self.analytics.records,
                alpha=self.cfg.adaptive_prior_alpha,
            )
            self.solver.set_prior_weights(weights)
        else:
            self.solver.set_prior_weights(None)

    def _on_adaptive_prior_changed(self, enabled: bool, alpha: float) -> None:
        self.cfg.use_adaptive_prior = bool(enabled)
        self.cfg.adaptive_prior_alpha = float(alpha)
        save_config(self.cfg, self._config_path)
        self._sync_solver_prior()

    def _on_theme_changed(self, theme_name: str) -> None:
        self.cfg.theme = theme_name
        save_config(self.cfg, self._config_path)
        self.overlay.set_theme(theme_name)

    def _on_snowfall_changed(self, enabled: bool, intensity: str) -> None:
        self.cfg.snowfall_enabled = bool(enabled)
        self.cfg.snowfall_intensity = str(intensity)
        save_config(self.cfg, self._config_path)

    def _run_setup_wizard(self) -> None:
        """Re-open the 3-step Auto-Setup Wizard from Settings tab."""
        dlg = OnboardingDialog(
            version=APP_VERSION,
            initial_theme=self.cfg.theme,
            initial_safe_mode=self.cfg.safe_manual_mode,
            hotkeys=self.cfg.hotkeys,
            parent=self.control_window if self.control_window.isVisible() else None,
            initial_snowfall_enabled=self.cfg.snowfall_enabled,
            initial_snowfall_intensity=self.cfg.snowfall_intensity,
            initial_sleep_when_closed=self.cfg.sleep_when_game_closed,
            active_hotkey_errors=self.hotkeys.last_errors,
        )
        if dlg.exec() != OnboardingDialog.DialogCode.Accepted:
            return
        res = dlg.get_result()
        self._apply_wizard_result(res, persist=False)
        det_cal = res.get("detected_calibration")
        if det_cal is not None:
            self.worker.set_calibration(det_cal)
        self._apply_config(self.cfg, show_dialog=False)
        self.control_window.sync_from_config(self.cfg)
        if res.get("manual_calibration_requested") and not self.cfg.safe_manual_mode:
            QTimer.singleShot(150, self._start_calibration)

    # ------------------------------------------------------------------
    # Interactive Zone Map Overlay Controls
    # ------------------------------------------------------------------
    def _sync_map_ui(self) -> None:
        if not shiboken_is_valid(self.map_overlay):
            return
        ct = self.map_overlay.is_click_through()
        vis = self.map_overlay.isVisible()
        state = self.map_overlay.engine_state()
        self.tray.sync_map_state(ct)
        if shiboken_is_valid(self.control_window):
            self.control_window.sync_map_state(state, vis, ct, cfg=self.cfg)

    def _on_map_overlay_settings_changed(self, partial: dict[str, Any]) -> None:
        if not isinstance(partial, dict):
            return
        changed = False
        for key in (
            "map_preset",
            "map_opacity",
            "map_click_through",
            "map_rect",
            "map_url",
            "map_compact_css",
            "map_exclude_capture",
            "map_auto_unload_minutes",
        ):
            if key in partial and hasattr(self.cfg, key):
                setattr(self.cfg, key, partial[key])
                changed = True
        if changed:
            save_config(self.cfg, self._config_path)
            self._sync_map_ui()

    def _toggle_map(self) -> None:
        self.map_overlay.toggle_visible()
        self._sync_map_ui()

    def _toggle_map_clickthrough(self) -> None:
        self.map_overlay.toggle_click_through()
        self._sync_map_ui()

    def _set_map_click_through(self, enabled: bool) -> None:
        self.cfg.map_click_through = bool(enabled)
        self.map_overlay.set_click_through(bool(enabled), emit_settings=False)
        save_config(self.cfg, self._config_path)
        self._sync_map_ui()

    def _unload_map_engine(self) -> None:
        self.map_overlay.unload_engine()
        self._sync_map_ui()

    def _set_map_preset(self, preset: str) -> None:
        self.cfg.map_preset = preset
        self.map_overlay.apply_preset(preset, emit_settings=False)
        save_config(self.cfg, self._config_path)
        self._sync_map_ui()

    def _set_map_opacity(self, opacity: float) -> None:
        clamped = max(0.30, min(1.0, float(opacity)))
        self.cfg.map_opacity = clamped
        self.map_overlay.set_opacity(clamped, emit_settings=False)
        save_config(self.cfg, self._config_path)

    def _set_map_url(self, url: str) -> None:
        clean = validate_map_url(url)
        self.cfg.map_url = clean
        self.map_overlay.set_url(clean, reload_now=True, emit_settings=False)
        save_config(self.cfg, self._config_path)
        self._sync_map_ui()

    def _set_map_compact_css(self, enabled: bool) -> None:
        self.cfg.map_compact_css = bool(enabled)
        self.map_overlay.set_compact_css(bool(enabled))
        save_config(self.cfg, self._config_path)

    def _set_map_exclude_capture(self, enabled: bool) -> None:
        self.cfg.map_exclude_capture = bool(enabled)
        self.map_overlay.set_exclude_capture(bool(enabled))
        save_config(self.cfg, self._config_path)

    def _set_map_auto_unload(self, minutes: int) -> None:
        clamped = max(0, min(60, int(minutes)))
        self.cfg.map_auto_unload_minutes = clamped
        self.map_overlay.set_auto_unload_minutes(clamped)
        save_config(self.cfg, self._config_path)

    def _reset_map_position(self) -> None:
        self.cfg.map_rect = []
        self.cfg.map_preset = "pda_center"
        self.map_overlay.reset_position()
        save_config(self.cfg, self._config_path)
        self._sync_map_ui()

    def set_safe_manual_mode(self, enabled: bool) -> None:
        """Toggle Safe Manual Mode: completely pauses screen capture and hides overlay."""
        enabled_b = bool(enabled)
        self._safe_manual_mode = enabled_b
        self.cfg.safe_manual_mode = enabled_b
        save_config(self.cfg, self._config_path)
        if enabled_b:
            self._overlay_enabled = False
            self.worker.set_paused(True)
            self.overlay.set_enabled(False)
            self.overlay.hide()
        else:
            self._overlay_enabled = True
            self.worker.set_paused(False)
            self.overlay.set_enabled(True)
        self.tray.sync_state(
            self._overlay_enabled,
            self.cfg.minimal_mode,
            self.cfg.game_mode,
            safe_manual_mode=enabled_b,
            map_click_through=self.cfg.map_click_through,
        )
        self.control_window.sync_header_status(
            self._overlay_enabled, enabled_b, lottery_visible=(False if enabled_b else self._last_lottery_visible)
        )

    def _on_board_recorded(
        self,
        yellow_indices: list[int],
        red_indices: list[int],
        full_reveal_seen: bool,
        clicks: int,
        duration_sec: float,
        mode: str,
        move_history: list[MoveTrace],
    ) -> None:
        replay_clicks = self._replay_uniform_clicks(yellow_indices)
        self.analytics.add_board(
            yellow_indices=yellow_indices,
            clicks_used=clicks,
            mode=mode,
            red_indices=red_indices,
            full_reveal_seen=full_reveal_seen,
            move_history=move_history,
            solver_replay_clicks=replay_clicks,
            duration_sec=duration_sec,
            source="live",
        )
        if self.cfg.use_adaptive_prior:
            self._sync_solver_prior()
        self.control_window.refresh_analytics()
        self.control_window.refresh_stats()

    def _on_full_reveal_observed(self, yellow_indices: list[int], red_indices: list[int]) -> None:
        if self.analytics.enrich_latest_full_reveal(yellow_indices, red_indices):
            self.control_window.refresh_analytics()

    def _on_card_completed(self, clicks: int, duration_sec: float, mode: str) -> None:
        rec = self.stats.add_card(clicks_used=clicks, mode=mode, duration_sec=duration_sec, source="live")
        self.control_window.refresh_stats()
        mode_name = "Турбовик ×10" if rec.mode == "turbovik" else "Снеговик ×1"
        saved = (24.8 - rec.clicks_used) * rec.cost_per_click
        self.tray.notify(
            f"Карточка закрыта ({mode_name})",
            f"Ходов: {rec.clicks_used} · Потрачено: {rec.coals_spent} уг. · Экономия vs рандом: ~{saved:+.0f} уг.",
        )

    def _on_auto_calibrated(self, cal: GridCalibration, sw: int, sh: int) -> None:
        self.cfg.set_calibration(sw, sh, cal)
        save_config(self.cfg, self._config_path)
        self.tray.notify(
            "Сетка 5×6 найдена автоматически",
            f"Координаты ({cal.x}, {cal.y}) {cal.w}×{cal.h} сохранены для {sw}×{sh}.",
        )

    def _on_manual_calibrated(self, cal: GridCalibration) -> None:
        _, _, sw, sh = get_primary_monitor_rect()
        self.cfg.set_calibration(sw, sh, cal)
        save_config(self.cfg, self._config_path)
        self.worker.set_calibration(cal)
        self.worker.set_paused(self.cfg.safe_manual_mode or (not self._overlay_enabled))
        self.tray.notify(
            "Калибровка сохранена",
            f"Сетка ({cal.x}, {cal.y}) {cal.w}×{cal.h} привязана к {sw}×{sh}.",
        )

    def _on_calibration_cancelled(self) -> None:
        self.worker.set_paused(self.cfg.safe_manual_mode or (not self._overlay_enabled))
        self.overlay.set_enabled(self._overlay_enabled and not self.cfg.safe_manual_mode)

    def _on_mode_detected(self, mode: str) -> None:
        if self.cfg.game_mode == "auto":
            self._active_mode = mode
            self.overlay.set_game_mode(mode)

    def _on_hotkey(self, action: str) -> None:
        if action == "toggle_overlay":
            self._toggle_overlay()
        elif action == "toggle_minimal":
            self._toggle_minimal()
        elif action == "calibrate":
            self._start_calibration()
        elif action == "toggle_panel":
            self._toggle_panel()
        elif action == "reset_card":
            self._reset_card()
        elif action == "toggle_map":
            self._toggle_map()
        elif action == "toggle_map_clickthrough":
            self._toggle_map_clickthrough()

    def _toggle_overlay(self) -> None:
        if self.cfg.safe_manual_mode:
            self.tray.notify(
                "Безопасный ручной режим",
                "Захват экрана и оверлей отключены. Выключите «Безопасный режим» в панели или трее.",
            )
            return
        self._overlay_enabled = not self._overlay_enabled
        self.overlay.set_enabled(self._overlay_enabled)
        self.worker.set_paused(not self._overlay_enabled)
        self.tray.sync_state(
            self._overlay_enabled,
            self.cfg.minimal_mode,
            self.cfg.game_mode,
            safe_manual_mode=self.cfg.safe_manual_mode,
            map_click_through=self.cfg.map_click_through,
        )
        self.control_window.sync_header_status(
            self._overlay_enabled, self.cfg.safe_manual_mode, lottery_visible=self._last_lottery_visible
        )

    def _toggle_minimal(self) -> None:
        self.cfg.minimal_mode = not self.cfg.minimal_mode
        save_config(self.cfg, self._config_path)
        self.overlay.configure(
            minimal_mode=self.cfg.minimal_mode,
            show_runner_up=self.cfg.show_runner_up,
            show_zero_markers=self.cfg.show_zero_markers,
            opacity=self.cfg.overlay_opacity,
            hotkeys=self.cfg.hotkeys,
        )
        self.tray.sync_state(
            self._overlay_enabled,
            self.cfg.minimal_mode,
            self.cfg.game_mode,
            safe_manual_mode=self.cfg.safe_manual_mode,
            map_click_through=self.cfg.map_click_through,
        )
        self.control_window.sync_minimal_checkbox(self.cfg.minimal_mode)

    def _start_calibration(self) -> None:
        if self.cfg.safe_manual_mode:
            self.tray.notify(
                "Безопасный ручной режим",
                "Калибровка недоступна в безопасном ручном режиме (захват экрана выключен).",
            )
            return
        self.worker.set_paused(True)
        self.overlay.hide()
        self.calibrator.start()

    def _on_auto_detect_requested(self) -> None:
        if self.cfg.safe_manual_mode:
            self.tray.notify(
                "Безопасный ручной режим",
                "Автопоиск отключён в безопасном ручном режиме.",
            )
            return
        self.worker.set_paused(False)
        self.worker.trigger_autodetect()

    def _clear_calibration(self) -> None:
        _, _, sw, sh = get_primary_monitor_rect()
        self.cfg.clear_calibration(sw, sh)
        save_config(self.cfg, self._config_path)
        self.worker.set_calibration(None)
        self.tray.notify("Калибровка сброшена", "Включён автопоиск сетки 5×6 (или нажмите F9).")

    def _reset_card(self) -> None:
        self.worker.request_reset()

    def _toggle_panel(self) -> None:
        if self.control_window.isVisible():
            self.control_window.hide()
        else:
            self.control_window.refresh_stats()
            self.control_window.refresh_analytics()
            self._sync_map_ui()
            self.control_window.show()
            self.control_window.raise_()
            self.control_window.activateWindow()

    def _sync_active_mode(self, mode_pref: str) -> None:
        if mode_pref in ("snowman", "turbovik"):
            self._active_mode = mode_pref
        else:
            self._active_mode = self.worker.detected_mode
        self.overlay.set_game_mode(self._active_mode)

    def _set_mode_pref(self, mode: str) -> None:
        self.cfg.game_mode = mode
        save_config(self.cfg, self._config_path)
        self.worker.apply_config(self.cfg)
        self._sync_active_mode(mode)
        self.tray.sync_state(
            self._overlay_enabled,
            self.cfg.minimal_mode,
            self.cfg.game_mode,
            safe_manual_mode=self.cfg.safe_manual_mode,
            map_click_through=self.cfg.map_click_through,
        )
        self.control_window.sync_mode_combo(mode)

    def _apply_config(self, cfg: AppConfig, show_dialog: bool = True) -> None:
        self.cfg = cfg
        save_config(cfg, self._config_path)
        self.hotkeys.register_all(cfg.hotkeys)
        self.worker.apply_config(cfg)
        self.overlay.set_theme(cfg.theme)
        self.control_window.apply_theme(cfg.theme)
        self.control_window.apply_snowfall_settings(cfg.snowfall_enabled, cfg.snowfall_intensity)
        self.map_overlay.apply_config(cfg)
        self.overlay.configure(
            minimal_mode=cfg.minimal_mode,
            show_runner_up=cfg.show_runner_up,
            show_zero_markers=cfg.show_zero_markers,
            opacity=cfg.overlay_opacity,
            hotkeys=cfg.hotkeys,
        )
        prev_safe_mode = self._safe_manual_mode
        new_safe_mode = bool(cfg.safe_manual_mode)
        self._safe_manual_mode = new_safe_mode
        if new_safe_mode:
            self._overlay_enabled = False
            self.worker.set_paused(True)
            self.overlay.set_enabled(False)
            self.overlay.hide()
        elif prev_safe_mode:
            self._overlay_enabled = True
            self.worker.set_paused(False)
            self.overlay.set_enabled(True)
        else:
            self.worker.set_paused(not self._overlay_enabled)
            self.overlay.set_enabled(self._overlay_enabled)
        self._sync_active_mode(cfg.game_mode)
        self._sync_solver_prior()
        self.tray.sync_state(
            self._overlay_enabled,
            cfg.minimal_mode,
            cfg.game_mode,
            safe_manual_mode=cfg.safe_manual_mode,
            map_click_through=cfg.map_click_through,
        )
        self.tray.sync_hotkeys(cfg.hotkeys)
        self.control_window.sync_header_status(
            self._overlay_enabled, cfg.safe_manual_mode, lottery_visible=self._last_lottery_visible
        )
        self._sync_map_ui()

        if show_dialog and self.control_window.isVisible():
            self.control_window.show_settings_apply_result(self.hotkeys.last_errors)
        elif self.hotkeys.last_errors:
            err_lines = "\n".join(f"{act}: {msg}" for act, msg in self.hotkeys.last_errors.items())
            self.tray.notify_warning("Конфликт горячих клавиш", err_lines)

    # ------------------------------------------------------------------
    # Auto-Update & Diagnostics / Crash Reporting
    # ------------------------------------------------------------------
    def start_update_check(self, manual: bool = False) -> None:
        if self._update_check_thread is not None and self._update_check_thread.isRunning():
            return
        thr = UpdateCheckThread(manual=manual, current_version=APP_VERSION)
        self._update_check_thread = thr
        self.control_window._update_check_thread = thr
        thr.update_found.connect(self._on_update_found)
        thr.up_to_date.connect(self._on_update_up_to_date)
        thr.check_failed.connect(self._on_update_check_failed)
        thr.finished.connect(lambda t=thr: self._cleanup_update_check_thread(t))
        thr.start()

    def _cleanup_update_check_thread(self, thr: UpdateCheckThread) -> None:
        if self._update_check_thread is thr:
            self._update_check_thread = None
        if shiboken_is_valid(self.control_window) and self.control_window._update_check_thread is thr:
            self.control_window._update_check_thread = None
        thr.deleteLater()

    def _on_update_found(self, info: UpdateInfo, manual: bool) -> None:
        if not manual and self.cfg.skipped_version and info.version == self.cfg.skipped_version:
            return
        self.control_window.update_banner.show_update(info)
        self.tray.notify(
            f"Доступно обновление v{info.version}",
            "Нажмите «Скачать сейчас» в окне уведомления или панели управления (F10).",
        )
        self._show_update_dialog(info)

    def _show_update_dialog(self, info: UpdateInfo) -> None:
        """Show non-blocking Tactical PDA UpdateAvailableDialog for a discovered release."""
        if self._update_dialog is not None and shiboken_is_valid(self._update_dialog):
            try:
                self._update_dialog.close()
                self._update_dialog.deleteLater()
            except RuntimeError:
                pass
            self._update_dialog = None

        parent = self.control_window if self.control_window.isVisible() else None
        dlg = UpdateAvailableDialog(
            info,
            current_version=APP_VERSION,
            theme_name=self.cfg.theme,
            parent=parent,
        )
        dlg.action_chosen.connect(self._on_update_dialog_action)
        self._update_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_update_dialog_action(self, action: str, info: UpdateInfo) -> None:
        if action == UpdateAvailableDialog.ACTION_DOWNLOAD:
            if not self.control_window.isVisible():
                self.control_window.show()
            self.control_window.raise_()
            self.control_window.activateWindow()
            self._on_update_now_requested(info)
        elif action == UpdateAvailableDialog.ACTION_SKIP:
            self.control_window.update_banner.setVisible(False)
            self._on_skip_version_requested(info.version)
        # ACTION_LATER: dismiss dialog for this session while leaving update_banner available in ControlWindow

    def _on_update_up_to_date(self, manual: bool) -> None:
        if manual:
            parent = self.control_window if self.control_window.isVisible() else None
            QMessageBox.information(
                parent,
                "Обновления",
                f"У вас уже установлена последняя версия {APP_NAME} v{APP_VERSION}.",
            )

    def _on_update_check_failed(self, err: str, manual: bool) -> None:
        if manual:
            parent = self.control_window if self.control_window.isVisible() else None
            QMessageBox.warning(
                parent,
                "Не удалось проверить обновления",
                f"Ошибка обращения к GitHub Releases:\n{err}",
            )

    def _on_skip_version_requested(self, version: str) -> None:
        self.cfg.skipped_version = version
        save_config(self.cfg, self._config_path)

    def _on_update_now_requested(self, info: UpdateInfo) -> None:
        if not info.zip_url:
            if info.html_url:
                webbrowser.open(info.html_url)
            return
        if self._update_dl_thread is not None and self._update_dl_thread.isRunning():
            return
        self.control_window.update_banner.set_download_status("Скачивание и проверка SHA256...", busy=True)
        thr = UpdateDownloadThread(info, dest_dir=UPDATES_DIR)
        self._update_dl_thread = thr
        self.control_window._update_dl_thread = thr
        thr.progress.connect(self.control_window.update_banner.set_download_progress)
        thr.downloaded.connect(self._on_update_downloaded)
        thr.failed.connect(self._on_update_download_failed)
        thr.finished.connect(lambda t=thr: self._cleanup_update_dl_thread(t))
        thr.start()

    def _cleanup_update_dl_thread(self, thr: UpdateDownloadThread) -> None:
        if self._update_dl_thread is thr:
            self._update_dl_thread = None
        if shiboken_is_valid(self.control_window) and self.control_window._update_dl_thread is thr:
            self.control_window._update_dl_thread = None
        thr.deleteLater()

    def _on_update_downloaded(self, info: UpdateInfo, zip_path: Path) -> None:
        self.control_window.update_banner.set_download_status(
            f"Архив v{info.version} проверен (SHA256 OK): {zip_path.name}", busy=False
        )
        if IS_FROZEN:
            ans = QMessageBox.question(
                self.control_window,
                f"Установить обновление v{info.version}?",
                f"Обновление v{info.version} загружено и прошло проверку SHA256.\n"
                "Приложение закроется, обновит файлы (сохранив папку data/) и перезапустится.\n\n"
                "Продолжить сейчас?",
            )
            if ans == QMessageBox.StandardButton.Yes:
                try:
                    launch_portable_updater(zip_path, APP_DIR, Path(sys.executable).name)
                    self._quit()
                except Exception as exc:
                    QMessageBox.warning(
                        self.control_window,
                        "Ошибка запуска установщика",
                        f"Не удалось запустить автообновление:\n{exc}\nАрхив сохранён в: {zip_path}",
                    )
        else:
            QMessageBox.information(
                self.control_window,
                f"Обновление v{info.version} готово",
                f"Вы запущены из исходников Python.\n"
                f"Проверенный (SHA256 OK) portable-архив сохранён в:\n{zip_path}\n\n"
                "Вы можете распаковать его или обновить репозиторий через git pull.",
            )
            try:
                os.startfile(str(zip_path.parent))
            except OSError:
                pass

    def _on_update_download_failed(self, err: str) -> None:
        self.control_window.update_banner.set_download_status(f"Ошибка загрузки: {err}", busy=False)
        QMessageBox.warning(
            self.control_window,
            "Ошибка обновления",
            f"Не удалось скачать или проверить обновление:\n{err}",
        )

    def _prompt_recent_crash(self, crash_path: Path) -> None:
        try:
            excerpt = crash_path.read_text(encoding="utf-8", errors="replace")[:900]
            mark_crash_log_seen(crash_path)
        except OSError:
            return
        ans = QMessageBox.question(
            self.control_window if self.control_window.isVisible() else None,
            "Обнаружен сбой прошлого запуска",
            f"В прошлый раз программа завершилась с ошибкой ({crash_path.name}).\n"
            "Собрать обезличенный архив логов и открыть форму отчёта об ошибке на GitHub?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._on_bug_report_requested(crash_excerpt=excerpt)

    def _on_bug_report_requested(self, crash_excerpt: str = "") -> None:
        try:
            bundle_path = create_diagnostic_bundle(
                out_dir=self._logs_dir,
                include_analytics=False,
                config_path=self._config_path,
                stats_path=self.stats.path,
                analytics_path=self.analytics.path,
                logs_dir=self._logs_dir,
            )
        except Exception as exc:
            QMessageBox.warning(
                self.control_window,
                "Ошибка сбора логов",
                f"Не удалось создать архив диагностики:\n{exc}",
            )
            return

        url = build_github_bug_issue_url(
            summary="",
            bundle_name=bundle_path.name,
            crash_excerpt=crash_excerpt,
        )
        webbrowser.open(url)
        try:
            os.startfile(str(bundle_path.parent))
        except OSError:
            pass
        QMessageBox.information(
            self.control_window,
            "Диагностический архив создан",
            f"Обезличенный архив логов (без имени пользователя и личных путей) сохранён:\n{bundle_path}\n\n"
            "В браузере открыта форма GitHub Bug Report — перетащите этот .zip файл в поле отчёта.",
        )

    def _cleanup(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        try:
            self.app.aboutToQuit.disconnect(self._cleanup)
        except Exception:
            pass
        for sig in (
            self.worker.state_updated,
            self.worker.card_completed,
            self.worker.board_recorded,
            self.worker.full_reveal_observed,
            self.worker.auto_calibrated,
            self.worker.mode_detected,
        ):
            try:
                sig.disconnect()
            except Exception:
                pass
        self.hotkeys.uninstall(self.app)
        self.hotkeys.unregister_all()
        self.worker.stop()
        self.worker.wait(2000)

        for thr in (self._update_check_thread, self._update_dl_thread):
            if thr is not None:
                try:
                    if shiboken_is_valid(thr) and thr.isRunning():
                        thr.requestInterruption()
                        thr.wait(2000)
                except RuntimeError:
                    pass

        if self._update_dialog is not None and shiboken_is_valid(self._update_dialog):
            try:
                self._update_dialog.hide()
                self._update_dialog.close()
                shiboken_delete(self._update_dialog)
            except RuntimeError:
                pass
            self._update_dialog = None
        if shiboken_is_valid(self.map_overlay):
            try:
                self.map_overlay.shutdown()
            except Exception:
                pass
            if shiboken_is_valid(self.map_overlay):
                shiboken_delete(self.map_overlay)
        if shiboken_is_valid(self.calibrator):
            self.calibrator.hide()
            self.calibrator.close()
            shiboken_delete(self.calibrator)
        if shiboken_is_valid(self.overlay):
            self.overlay.hide()
            self.overlay.close()
            shiboken_delete(self.overlay)
        self.control_window.shutdown()
        self.tray.cleanup()

    def _quit(self) -> None:
        self._cleanup()
        self.app.quit()


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION} — Optimal Overlay Solver")
    parser.add_argument("--panel", action="store_true", help="Open control panel immediately on launch")
    args = parser.parse_args()

    setup_logging(LOGS_DIR)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    guard = SingleInstanceGuard()
    if not guard.acquire():
        QMessageBox.information(
            None,
            APP_NAME,
            "Приложение уже запущено (проверьте значок в системном трее возле часов).\n"
            "Нажмите F10 для открытия панели управления.",
        )
        return 0

    try:
        _controller = AppController(app, start_panel=args.panel)
        return app.exec()
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())

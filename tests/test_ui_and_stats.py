"""Integration & regression tests for Config, StatsStore, Tactical PDA Themes, Vector Icons,
Snowfall Overlay, Charts, Replay, 3-Step Onboarding Wizard, UpdateAvailableDialog,
Win32 overlay/hotkeys, DPI mapping, 6-Tab ControlWindow, Safe Manual Mode, and AppController.
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

import mss
import numpy as np
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGroupBox,
    QLabel,
    QPushButton,
    QRadioButton,
    QWidget,
)

from config import DEFAULT_GAP_RATIO, AppConfig, GridCalibration, load_config, save_config
from main import AppController, CaptureWorker
from solver.engine import SnowmanSolver
from solver.models import NUM_CELLS, BoardState, CellObservation, Rarity
from storage.analytics_store import BoardAnalyticsRecord, BoardAnalyticsStore, MoveTrace
from storage.stats_store import StatsStore, compute_detailed_stats
from ui.calibrator import logical_rect_to_physical_calibration
from ui.charts import ClicksHistogramWidget, RollingTrendWidget
from ui.control_window import ControlWindow
from ui.icons import ICON_NAMES, get_icon, get_pixmap
from ui.onboarding import OnboardingDialog
from ui.overlay import HEADER_PAD_LOGICAL, LotteryOverlay, compute_overlay_geometry
from ui.replay_dialog import BoardReplayDialog
from ui.snowfall import SNOWFALL_PRESETS, SnowfallOverlayWidget
from ui.themes import THEME_DARK, THEME_WINTER, get_theme_palette, get_theme_stylesheet
from ui.tray import TrayController, create_app_icon
from ui.win32_utils import (
    OVERLAY_CHROMA_RGB,
    WDA_EXCLUDEFROMCAPTURE,
    SingleInstanceGuard,
    WinHotkeyManager,
    get_window_display_affinity,
    parse_hotkey_string,
)
from ui.winter_widgets import (
    UpdateAvailableDialog,
    UpdateBanner,
    WinterHeaderBanner,
    WinterHeaderBar,
)
from updater.github_updater import UpdateInfo
from vision.cell_classifier import CellDebugInfo

_APP: QApplication | None = None

FORBIDDEN_UI_EMOJIS = ("❄", "🛡", "↻", "⚑", "🗺", "⚙", "★", "⚠", "✓", "▶", "☾", "⌨", "●", "🔥", "🎯", "💎", "✨")


def _ensure_qapp() -> QApplication:
    global _APP
    inst = QApplication.instance()
    if inst is None:
        _APP = QApplication([])
        return _APP
    return inst  # type: ignore[return-value]


def _assert_zero_emojis(root: QWidget, context: str) -> None:
    """Assert zero Unicode emojis appear in buttons, tabs, headers, labels, checkboxes, or radios."""
    texts: list[tuple[str, str]] = []
    for cls in (QPushButton, QLabel, QCheckBox, QRadioButton):
        for w in root.findChildren(cls):
            txt = w.text()
            if txt:
                texts.append((cls.__name__, txt))
    for gb in root.findChildren(QGroupBox):
        if gb.title():
            texts.append(("QGroupBox", gb.title()))
    if hasattr(root, "tabs"):
        for i in range(root.tabs.count()):
            texts.append((f"Tab[{i}]", root.tabs.tabText(i)))

    for src, txt in texts:
        for ch in FORBIDDEN_UI_EMOJIS:
            if ch in txt:
                raise AssertionError(f"{context}: forbidden emoji {ch!r} found in {src}: {txt!r}")


def _assert_no_overlay_leak(cal: GridCalibration, msg: str) -> None:
    """Grab screen region with mss and assert Tactical Gold #1 badge RGB(245,185,66) did NOT leak."""
    with mss.MSS() as sct:
        grab = np.asarray(
            sct.grab({"left": cal.x, "top": cal.y, "width": cal.w, "height": cal.h})
        )[:, :, :3]
        # BGR for RGB(245, 185, 66) is (66, 185, 245)
        gold_px = int(
            np.count_nonzero(
                (np.abs(grab[:, :, 0].astype(int) - 66) <= 6)
                & (np.abs(grab[:, :, 1].astype(int) - 185) <= 6)
                & (np.abs(grab[:, :, 2].astype(int) - 245) <= 6)
            )
        )
        if gold_px != 0:
            raise AssertionError(f"{msg}: {gold_px} overlay gold pixels leaked into mss capture!")


class TestStorageConfigAndOverlay(unittest.TestCase):
    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            cfg = AppConfig()
            cfg.set_calibration(1920, 1080, GridCalibration(x=700, y=200, w=800, h=664))
            cfg.minimal_mode = True
            cfg.theme = "dark"
            cfg.safe_manual_mode = True
            cfg.snowfall_enabled = False
            cfg.snowfall_intensity = "blizzard"
            cfg.sleep_when_game_closed = False
            save_config(cfg, p)

            loaded = load_config(p)
            self.assertTrue(loaded.minimal_mode)
            self.assertEqual(loaded.theme, "dark")
            self.assertTrue(loaded.safe_manual_mode)
            self.assertFalse(loaded.snowfall_enabled)
            self.assertEqual(loaded.snowfall_intensity, "blizzard")
            self.assertFalse(loaded.sleep_when_game_closed)
            cal = loaded.get_calibration(1920, 1080)
            self.assertIsNotNone(cal)
            self.assertEqual((cal.x, cal.y, cal.w, cal.h), (700, 200, 800, 664))
            self.assertAlmostEqual(cal.gap_x_ratio, DEFAULT_GAP_RATIO, places=4)
            self.assertIsNone(loaded.get_calibration(2560, 1440))
            self.assertEqual(list(Path(td).glob("*.tmp")), [])

    def test_config_corrupt_recovery_and_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.json"
            p.write_text("{broken json", encoding="utf-8")
            loaded = load_config(p)
            self.assertEqual(loaded.game_mode, "auto")
            self.assertTrue((Path(td) / "config.json.corrupt").exists())

            p.write_text(
                json.dumps(
                    {
                        "calibrations": None,
                        "capture_fps": 999.0,
                        "overlay_opacity": -5.0,
                        "game_mode": "invalid_mode",
                        "theme": "nonexistent",
                        "hotkeys": {"toggle_overlay": "F8", "bad": 123},
                    }
                ),
                encoding="utf-8",
            )
            sanitized = load_config(p)
            self.assertEqual(sanitized.calibrations, {})
            self.assertEqual(sanitized.capture_fps, 12.0)
            self.assertEqual(sanitized.overlay_opacity, 0.35)
            self.assertEqual(sanitized.game_mode, "auto")
            self.assertEqual(sanitized.theme, "winter")
            self.assertEqual(sanitized.hotkeys["toggle_overlay"], "F8")
            self.assertEqual(sanitized.hotkeys["toggle_map"], "Alt+M")
            self.assertEqual(sanitized.hotkeys["toggle_map_clickthrough"], "Alt+Shift+M")

            cal = GridCalibration.from_dict({"x": 10, "y": 20, "w": 500, "h": 400})
            self.assertAlmostEqual(cal.gap_x_ratio, DEFAULT_GAP_RATIO, places=4)
            cal_clamped = GridCalibration.from_dict(
                {"x": 10, "y": 20, "w": 500, "h": 400, "gap_x_ratio": 9.9, "gap_y_ratio": -1.0}
            )
            self.assertEqual(cal_clamped.gap_x_ratio, 0.45)
            self.assertEqual(cal_clamped.gap_y_ratio, 0.0)

    def test_stats_store_accounting_and_corrupt_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "stats.json"
            st = StatsStore(p)
            st.add_card(clicks_used=11, mode="snowman", duration_sec=22.4)
            st.add_card(clicks_used=12, mode="turbovik", duration_sec=19.1)

            st2 = StatsStore(p)
            summary = st2.summarize()
            self.assertEqual(summary.total_cards, 2)
            self.assertEqual(summary.snowman_cards, 1)
            self.assertEqual(summary.turbovik_cards, 1)
            self.assertEqual(summary.total_coals_spent, 11 * 1 + 12 * 10)
            self.assertAlmostEqual(summary.avg_clicks_per_card, 11.5, places=3)
            self.assertGreater(summary.coals_saved_vs_random, 100.0)
            self.assertEqual(list(Path(td).glob("*.tmp")), [])

            p.write_text(
                json.dumps(
                    {
                        "records": [
                            {
                                "timestamp": "2026-12-15 10:00:00",
                                "mode": "snowman",
                                "cost_per_click": 1,
                                "clicks_used": 10,
                                "coals_spent": 10,
                            },
                            {"broken": True},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            st3 = StatsStore(p)
            self.assertEqual(len(st3.records), 1)
            self.assertEqual(st3.records[0].clicks_used, 10)

            p.write_text("{not valid json", encoding="utf-8")
            st4 = StatsStore(p)
            self.assertEqual(st4.records, [])
            self.assertTrue((Path(td) / "stats.json.corrupt").exists())

    def test_hotkey_parser_and_conflict_reporting(self) -> None:
        for hk in (
            "F6",
            "F7",
            "F8",
            "F9",
            "F10",
            "F13",
            "Alt+M",
            "Alt+Shift+M",
            "Ctrl+Shift+O",
            "Alt+F7",
            "Ctrl+NUMPAD5",
            "INS",
            "PAGEUP",
        ):
            parsed = parse_hotkey_string(hk)
            self.assertIsNotNone(parsed, f"Failed to parse {hk}")
        self.assertIsNone(parse_hotkey_string("INVALID_KEY"))
        self.assertIsNone(parse_hotkey_string("Ctrl+Alt"))
        self.assertIsNone(parse_hotkey_string("Ctrl+F8+F9"))

        _ensure_qapp()
        mgr1 = WinHotkeyManager()
        mgr2 = WinHotkeyManager()
        try:
            res1 = mgr1.register_all({"act1": "Ctrl+Alt+Shift+F11"})
            self.assertTrue(res1["act1"])
            self.assertEqual(mgr1.last_errors, {})

            res2 = mgr2.register_all(
                {
                    "conflict": "Ctrl+Alt+Shift+F11",
                    "good": "Ctrl+Alt+Shift+F12",
                    "dup": "CONTROL+ALT+SHIFT+F12",
                    "bad": "NOT_A_KEY",
                }
            )
            self.assertFalse(res2["conflict"])
            self.assertIn("conflict", mgr2.last_errors)
            self.assertTrue(res2["good"])
            self.assertFalse(res2["dup"])
            self.assertIn("dup", mgr2.last_errors)
            self.assertFalse(res2["bad"])
            self.assertIn("bad", mgr2.last_errors)
        finally:
            mgr2.unregister_all()
            mgr1.unregister_all()

    def test_single_instance_guard(self) -> None:
        name = f"Local\\StalzoneSnowmanSolver_TestMutex_{time.time_ns()}"
        g1 = SingleInstanceGuard(name)
        g2 = SingleInstanceGuard(name)
        try:
            self.assertTrue(g1.acquire())
            self.assertFalse(g1.already_running)
            self.assertFalse(g2.acquire())
            self.assertTrue(g2.already_running)
            g1.release()
            self.assertTrue(g2.acquire())
            self.assertFalse(g2.already_running)
        finally:
            g1.release()
            g2.release()

    def test_overlay_and_calibrator_high_dpi_and_negative_multimonitor(self) -> None:
        cases = [
            ((0, 0, 1920, 1080), (0, 0), 1.0, GridCalibration(x=700, y=200, w=800, h=664)),
            ((0, 0, 2560, 1440), (0, 0), 1.25, GridCalibration(x=900, y=300, w=800, h=664)),
            ((0, 0, 3840, 2160), (0, 0), 1.5, GridCalibration(x=1200, y=400, w=1200, h=996)),
            ((0, 0, 3840, 2160), (0, 0), 2.0, GridCalibration(x=1200, y=400, w=1200, h=996)),
            ((-1920, -200, 1920, 1080), (-1920, -200), 1.5, GridCalibration(x=-1500, y=100, w=620, h=514)),
            ((-2560, 0, 2560, 1440), (-1707, 0), 1.5, GridCalibration(x=-2000, y=250, w=700, h=580)),
        ]
        for mon_phys, scr_log, dpr, cal in cases:
            lx, ly, lw, lh, ox, oy = compute_overlay_geometry(cal, mon_phys, scr_log, dpr)
            if cal.x < 0:
                self.assertLess(ox, 0.0)
            grid_top_logical = (cal.y - oy) / dpr
            self.assertGreaterEqual(grid_top_logical, HEADER_PAD_LOGICAL - 0.5)
            rel_x_logical = (cal.x - ox) / dpr
            rel_y_logical = (cal.y - oy) / dpr
            reconstructed_phys_x = mon_phys[0] + ((lx - scr_log[0]) + rel_x_logical) * dpr
            reconstructed_phys_y = mon_phys[1] + ((ly - scr_log[1]) + rel_y_logical) * dpr
            self.assertAlmostEqual(reconstructed_phys_x, cal.x, places=3)
            self.assertAlmostEqual(reconstructed_phys_y, cal.y, places=3)
            self.assertGreater(lw, int(cal.w / dpr))
            self.assertGreater(lh, int(cal.h / dpr))

        cal_neg = logical_rect_to_physical_calibration(
            QRect(200, 150, 400, 332),
            win_origin_phys=(-1920, -100),
            dpr=1.5,
        )
        self.assertEqual((cal_neg.x, cal_neg.y, cal_neg.w, cal_neg.h), (-1620, 125, 600, 498))

    def test_overlay_wda_exclude_from_capture_and_paint(self) -> None:
        app = _ensure_qapp()
        overlay = LotteryOverlay()
        solver = SnowmanSolver(use_opening_book=False)
        board = BoardState()
        res = solver.solve(board, use_cache=False)
        cal = GridCalibration(x=100, y=100, w=620, h=514)

        try:
            overlay.update_state(cal, board, res, lottery_visible=True)
            app.processEvents()
            time.sleep(0.08)
            hwnd = int(overlay.winId())
            self.assertTrue(overlay.capture_excluded, "WDA_EXCLUDEFROMCAPTURE failed on this Windows host")
            self.assertEqual(get_window_display_affinity(hwnd), WDA_EXCLUDEFROMCAPTURE)
            _assert_no_overlay_leak(cal, "Initial show")

            overlay.hide()
            app.processEvents()
            overlay.show()
            app.processEvents()
            time.sleep(0.08)
            hwnd = int(overlay.winId())
            self.assertEqual(get_window_display_affinity(hwnd), WDA_EXCLUDEFROMCAPTURE)
            _assert_no_overlay_leak(cal, "After hide()->show()")

            cal2 = GridCalibration(x=160, y=130, w=660, h=546)
            overlay.update_state(cal2, board, res, lottery_visible=True)
            app.processEvents()
            time.sleep(0.08)
            hwnd = int(overlay.winId())
            self.assertEqual(get_window_display_affinity(hwnd), WDA_EXCLUDEFROMCAPTURE)
            _assert_no_overlay_leak(cal2, "After geometry change")

            overlay.configure(False, True, True, 0.65, {"toggle_overlay": "F8"})
            app.processEvents()
            time.sleep(0.05)
            self.assertEqual(get_window_display_affinity(int(overlay.winId())), WDA_EXCLUDEFROMCAPTURE)
            _assert_no_overlay_leak(cal2, "After configure(opacity=0.65)")

            overlay.configure(False, True, True, 0.94, {"toggle_overlay": "F8"})
            for th in (THEME_WINTER, THEME_DARK):
                overlay.set_theme(th)
                app.processEvents()
                pix = overlay.grab()
                self.assertGreater(pix.width(), 100)
                self.assertGreater(pix.height(), 100)
                qimg = pix.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
                ptr = qimg.constBits()
                arr = np.frombuffer(ptr, dtype=np.uint8).reshape((qimg.height(), qimg.width(), 4))
                rgb = arr[:, :, :3]
                cr, cg, cb = OVERLAY_CHROMA_RGB
                dist = (
                    np.abs(rgb[:, :, 0].astype(int) - cr)
                    + np.abs(rgb[:, :, 1].astype(int) - cg)
                    + np.abs(rgb[:, :, 2].astype(int) - cb)
                )
                near_chroma = int(np.count_nonzero((dist > 0) & (dist <= 6)))
                self.assertEqual(
                    near_chroma,
                    0,
                    f"Found {near_chroma} dark anti-aliasing fringe pixels near chroma key in theme={th}!",
                )
        finally:
            overlay.hide()
            overlay.close()
            app.processEvents()

    def test_tactical_vector_icons_render(self) -> None:
        _ensure_qapp()
        self.assertGreaterEqual(len(ICON_NAMES), 19)
        for name in ICON_NAMES:
            pix16 = get_pixmap(name, size=16)
            pix20 = get_pixmap(name, size=20, color="#d99a2b")
            ico = get_icon(name, size=16)
            self.assertFalse(pix16.isNull(), f"Null 16px pixmap for icon {name}")
            self.assertFalse(pix20.isNull(), f"Null 20px pixmap for icon {name}")
            self.assertFalse(ico.isNull(), f"Null QIcon for icon {name}")
            # Verify actual non-transparent vector ink was drawn
            img = pix16.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape((img.height(), img.width(), 4))
            ink_px = int(np.count_nonzero(arr[:, :, 3] > 20))
            self.assertGreater(ink_px, 15, f"Icon {name!r} appears blank ({ink_px} opaque pixels)")

    def test_snowfall_overlay_presets_and_auto_pause(self) -> None:
        app = _ensure_qapp()
        host = QWidget()
        host.resize(640, 420)
        snow = SnowfallOverlayWidget(host, enabled=True, intensity="medium")
        try:
            # Verify all 3 flake presets
            for key, expected_count in SNOWFALL_PRESETS.items():
                snow.set_intensity(key)
                self.assertEqual(snow.intensity, key)
                self.assertEqual(snow.flake_count, expected_count)

            # Before host is shown, timer MUST be paused (0% CPU)
            self.assertFalse(snow.is_running)

            # Showing host automatically starts timer and paints cleanly
            host.show()
            app.processEvents()
            self.assertTrue(snow.is_running)
            self.assertEqual(snow.size(), host.size())
            pix = snow.grab()
            self.assertEqual(pix.size(), host.size())

            # Hiding host automatically pauses timer (0% CPU in tray)
            host.hide()
            app.processEvents()
            self.assertFalse(snow.is_running)

            # Re-showing resumes timer; disabling hides widget & stops timer
            host.show()
            app.processEvents()
            self.assertTrue(snow.is_running)
            snow.set_enabled(False)
            app.processEvents()
            self.assertFalse(snow.is_running)
            self.assertFalse(snow.isVisible())
        finally:
            snow.shutdown()
            host.close()
            app.processEvents()

    def test_themes_header_and_update_dialogs_render(self) -> None:
        app = _ensure_qapp()
        css_winter = get_theme_stylesheet(THEME_WINTER)
        css_dark = get_theme_stylesheet(THEME_DARK)
        self.assertIn("#0d1117", css_winter)
        self.assertIn("#4d88c4", css_winter)
        self.assertIn("#d99a2b", css_winter)
        self.assertIn("#111317", css_dark)
        self.assertNotEqual(get_theme_palette(THEME_WINTER)["bg_deep"], get_theme_palette(THEME_DARK)["bg_deep"])
        self.assertIs(WinterHeaderBar, WinterHeaderBanner)

        banner = WinterHeaderBanner(version="1.1.0", theme_name=THEME_WINTER)
        upd_banner = UpdateBanner(theme_name=THEME_WINTER)
        info = UpdateInfo(
            tag_name="v1.2.0",
            version="1.2.0",
            release_notes="- Новая тактическая карта\n- Ускорение дебютной книги",
            html_url="https://github.com/taransacha-oss/stalzone-snowman-solver/releases/tag/v1.2.0",
            zip_url="https://example.com/update.zip",
            zip_name="update.zip",
            sha256_url="",
            published_at="2026-12-20T00:00:00Z",
        )
        upd_dlg_dl = UpdateAvailableDialog(info, current_version="1.1.0", theme_name=THEME_WINTER)
        upd_dlg_later = UpdateAvailableDialog(info, current_version="1.1.0", theme_name=THEME_DARK)
        upd_dlg_skip = UpdateAvailableDialog(info, current_version="1.1.0", theme_name=THEME_WINTER)
        try:
            banner.resize(980, 52)
            _assert_zero_emojis(banner, "WinterHeaderBanner")
            for th in (THEME_WINTER, THEME_DARK):
                banner.set_theme(th)
                banner.set_status(overlay_enabled=True, safe_manual_mode=False, lottery_visible=True)
                self.assertIn("Лотерея", banner.lbl_status_pill.text())
                banner.set_status(overlay_enabled=False, safe_manual_mode=True, lottery_visible=False)
                self.assertIn("Ручной", banner.lbl_status_pill.text())
                pix = banner.grab()
                self.assertEqual(pix.height(), 52)
                self.assertGreater(pix.width(), 500)

            skipped: list[str] = []
            upd_banner.skip_version_requested.connect(skipped.append)
            upd_banner.show_update(info)
            _assert_zero_emojis(upd_banner, "UpdateBanner")
            self.assertFalse(upd_banner.isHidden())
            self.assertIn("v1.2.0", upd_banner.lbl_headline.text())
            self.assertEqual(upd_banner.btn_update.text(), "Скачать сейчас")
            self.assertEqual(upd_banner.btn_later.text(), "Отложить")
            self.assertEqual(upd_banner.btn_skip.text(), "Пропустить")
            upd_banner.set_download_progress(512_000, 1_024_000)
            self.assertEqual(upd_banner.prg_download.value(), 50)
            upd_banner.btn_skip.click()
            app.processEvents()
            self.assertEqual(skipped, ["1.2.0"])
            self.assertTrue(upd_banner.isHidden())

            # Test UpdateAvailableDialog actions & rendering
            _assert_zero_emojis(upd_dlg_dl, "UpdateAvailableDialog")
            self.assertIn("v1.1.0", upd_dlg_dl.lbl_version_transition.text())
            self.assertIn("v1.2.0", upd_dlg_dl.lbl_version_transition.text())
            self.assertIn("SHA256", upd_dlg_dl.lbl_security_note.text())
            self.assertGreater(upd_dlg_dl.grab().width(), 450)

            actions: list[str] = []
            upd_dlg_dl.action_chosen.connect(lambda act, _i: actions.append(act))
            upd_dlg_later.action_chosen.connect(lambda act, _i: actions.append(act))
            upd_dlg_skip.action_chosen.connect(lambda act, _i: actions.append(act))

            upd_dlg_dl.btn_download.click()
            upd_dlg_later.btn_later.click()
            upd_dlg_skip.btn_skip.click()
            app.processEvents()
            self.assertEqual(upd_dlg_dl.chosen_action, UpdateAvailableDialog.ACTION_DOWNLOAD)
            self.assertEqual(upd_dlg_later.chosen_action, UpdateAvailableDialog.ACTION_LATER)
            self.assertEqual(upd_dlg_skip.chosen_action, UpdateAvailableDialog.ACTION_SKIP)
            self.assertEqual(
                actions,
                [
                    UpdateAvailableDialog.ACTION_DOWNLOAD,
                    UpdateAvailableDialog.ACTION_LATER,
                    UpdateAvailableDialog.ACTION_SKIP,
                ],
            )
        finally:
            banner.close()
            upd_banner.close()
            upd_dlg_dl.close()
            upd_dlg_later.close()
            upd_dlg_skip.close()
            app.processEvents()

    def test_charts_paint_empty_and_populated(self) -> None:
        app = _ensure_qapp()
        hist = ClicksHistogramWidget(theme_name=THEME_WINTER)
        trend = RollingTrendWidget(theme_name=THEME_WINTER)
        try:
            hist.resize(460, 200)
            trend.resize(460, 200)

            for th in (THEME_WINTER, THEME_DARK):
                hist.set_theme(th)
                trend.set_theme(th)
                self.assertGreater(hist.grab().width(), 400)
                self.assertGreater(trend.grab().width(), 400)

            clicks = [9, 11, 12, 10, 14, 11, 8, 13, 11, 10, 12, 15, 11, 9, 10]
            hist_dict: dict[int, int] = {}
            for c in clicks:
                hist_dict[c] = hist_dict.get(c, 0) + 1
            rolling = [sum(clicks[max(0, i - 9) : i + 1]) / min(10, i + 1) for i in range(len(clicks))]
            hist.set_data(hist_dict, avg_clicks=sum(clicks) / len(clicks))
            trend.set_data(clicks, rolling)

            for th in (THEME_WINTER, THEME_DARK):
                hist.set_theme(th)
                trend.set_theme(th)
                p1 = hist.grab()
                p2 = trend.grab()
                self.assertEqual(p1.size().width(), 460)
                self.assertEqual(p2.size().width(), 460)
            app.processEvents()
        finally:
            hist.close()
            trend.close()
            app.processEvents()

    def test_board_replay_dialog_and_3step_onboarding_wizard(self) -> None:
        app = _ensure_qapp()
        solver = SnowmanSolver(use_opening_book=True)
        rec = BoardAnalyticsRecord(
            timestamp="2026-12-15 19:00:00",
            mode="snowman",
            clicks_used=6,
            coals_spent=6,
            yellow_indices=[0, 7, 14, 21],
            red_indices=[3, 18],
            full_reveal_seen=True,
            move_history=[
                MoveTrace(step=1, cell=7, bg="yellow", border="yellow", prob_before=0.1333, was_solver_best=True),
                MoveTrace(step=2, cell=0, bg="yellow", border="yellow", prob_before=0.28, was_solver_best=False),
                MoveTrace(step=3, cell=14, bg="yellow", border="gray", prob_before=0.45, was_solver_best=True),
                MoveTrace(step=4, cell=21, bg="yellow", border="gray", prob_before=0.90, was_solver_best=True),
            ],
            solver_replay_clicks=10,
            duration_sec=18.5,
            source="live",
        )
        replay = BoardReplayDialog(rec, solver=solver, theme_name=THEME_WINTER)
        rec_zero = BoardAnalyticsRecord(
            timestamp="2026-12-15 20:05:00",
            mode="snowman",
            clicks_used=11,
            coals_spent=11,
            yellow_indices=[0, 7, 14, 21],
            red_indices=[3],
            full_reveal_seen=True,
            move_history=[],
            solver_replay_clicks=11,
            duration_sec=0.0,
            source="screenshot",
        )
        replay_zero = BoardReplayDialog(rec_zero, solver=solver, theme_name=THEME_WINTER)
        onb = OnboardingDialog(
            version="1.1.0",
            initial_theme=THEME_WINTER,
            initial_safe_mode=False,
            active_hotkey_errors={},
        )
        try:
            self.assertEqual(replay.slider.maximum(), 4)
            self.assertIn("Шаг 0 / 4", replay.lbl_step_counter.text())
            replay.set_step(2)
            self.assertIn("Шаг 2 / 4", replay.lbl_step_counter.text())
            replay.set_step(4)
            self.assertIn("Финал", replay.lbl_step_title.text())
            self.assertGreater(replay.grab().width(), 500)

            self.assertEqual(replay_zero.slider.maximum(), 0)
            for idx, tile in enumerate(replay_zero.tiles):
                self.assertNotIn("#1 СОЛВЕР", tile.text(), f"Unexpected #1 СОЛВЕР at cell {idx}")
            for y_idx in rec_zero.yellow_indices:
                self.assertIn("★ КЕЙС", replay_zero.tiles[y_idx].text())

            # 3-Step Onboarding Wizard checks
            _assert_zero_emojis(onb, "OnboardingDialog")
            self.assertEqual(onb.stack.count(), 3)
            self.assertEqual(onb.current_step, 0)
            self.assertGreater(onb.grab().width(), 600)

            onb.set_step(1)
            self.assertEqual(onb.current_step, 1)
            self.assertFalse(onb.selected_safe_mode)
            onb.rad_safe.setChecked(True)
            app.processEvents()
            self.assertTrue(onb.selected_safe_mode)
            self.assertFalse(onb.btn_auto_grid.isEnabled())

            onb.set_step(2)
            self.assertEqual(onb.current_step, 2)
            self.assertEqual(onb.selected_theme, THEME_WINTER)
            onb.rad_dark.setChecked(True)
            onb.chk_snowfall.setChecked(False)
            onb.chk_sleep_closed.setChecked(False)
            app.processEvents()
            res = onb.get_result()
            self.assertEqual(res["theme"], THEME_DARK)
            self.assertTrue(res["safe_manual_mode"])
            self.assertFalse(res["snowfall_enabled"])
            self.assertFalse(res["sleep_when_game_closed"])
            self.assertEqual(res["hotkeys"]["toggle_map"], "Alt+M")
            self.assertEqual(res["hotkeys"]["toggle_map_clickthrough"], "Alt+Shift+M")
        finally:
            replay.close()
            replay_zero.close()
            onb.close()
            app.processEvents()

    def test_control_window_6_tabs_zero_emojis_snowfall_and_shutdown(self) -> None:
        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            cfg = AppConfig()
            stats = StatsStore(Path(td) / "stats.json")
            analytics = BoardAnalyticsStore(Path(td) / "analytics.json")
            for c_used, replay_c in ((9, 10), (11, 11), (12, 11), (10, 12)):
                stats.add_card(clicks_used=c_used, mode="snowman", duration_sec=20.0)
                analytics.add_board(
                    yellow_indices=[0, 7, 14, 21],
                    clicks_used=c_used,
                    mode="snowman",
                    solver_replay_clicks=replay_c,
                    move_history=[
                        MoveTrace(step=1, cell=7, bg="yellow", border="yellow", prob_before=0.13, was_solver_best=True)
                    ],
                    dedupe_window_sec=0.0,
                )
            solver = SnowmanSolver(use_opening_book=False)
            win = ControlWindow(cfg, solver, stats, create_app_icon(), analytics_store=analytics)
            try:
                self.assertEqual(win.tabs.count(), 6)
                self.assertEqual(win.tabs.tabText(5), "Карта Зоны")
                _assert_zero_emojis(win, "ControlWindow")

                # Theme switching works cleanly
                win.apply_theme(THEME_DARK)
                self.assertEqual(win.cmb_theme.currentIndex(), 1)
                win.apply_theme(THEME_WINTER)
                self.assertEqual(win.cmb_theme.currentIndex(), 0)

                # Snowfall settings & auto-pause check
                win.apply_snowfall_settings(True, "blizzard")
                self.assertEqual(win.snowfall.flake_count, 78)
                self.assertFalse(win.snowfall.is_running)

                # Map tab state sync check
                win.sync_map_state("unloaded", visible=False, click_through=False, cfg=cfg)
                self.assertIn("0 МБ", win.lbl_map_engine_status.text())
                win.sync_map_state("active", visible=True, click_through=True, cfg=cfg)
                self.assertEqual(win.lbl_map_engine_status.text(), "Активна")
                self.assertTrue(win.btn_map_clickthrough.isChecked())

                # Detailed stats populated on Tab 2
                det = compute_detailed_stats(stats.records, analytics.records)
                self.assertGreater(det.follow_rate, 0.9)
                self.assertIn("Серия ≤11", win._val_streaks.text())

                # Live board sync + tooltip verification
                board = BoardState()
                board.cells[0] = CellObservation(opened=True, bg=Rarity.GRAY, border=Rarity.YELLOW, confidence=0.95)
                res = solver.solve(board, use_cache=False)
                infos = [
                    CellDebugInfo(
                        observation=board.cells[i],
                        bg_hsv=(22.5, 180.0, 140.0),
                        border_counts=(12, 0, 1),
                        border_mean_v=190.0,
                        corner_spread=5.2,
                        valid_lottery_cell=True,
                    )
                    for i in range(NUM_CELLS)
                ]
                win.update_live_board(board, res, 30, "Тест", cv_infos=infos)
                win.show()
                app.processEvents()
                self.assertTrue(win.snowfall.is_running)
                self.assertIn("HSV фона", win.manual_tiles[0].toolTip())
                self.assertIn("12/0/1", win.manual_tiles[0].toolTip())
                _assert_zero_emojis(win, "ControlWindow after live update")

                win.sync_mode_combo("turbovik")
                self.assertEqual(win.cmb_mode.currentIndex(), 2)

                # Safe manual mode disables Live sync checkbox and re-enables on exit
                self.assertTrue(win.chk_sync_live.isEnabled())
                win.sync_header_status(overlay_enabled=False, safe_manual_mode=True)
                self.assertFalse(win.chk_sync_live.isEnabled())
                self.assertFalse(win.chk_sync_live.isChecked())
                win.sync_header_status(overlay_enabled=True, safe_manual_mode=False)
                self.assertTrue(win.chk_sync_live.isEnabled())

                win.spn_games.setValue(50)
                win._on_run_benchmark()
                app.processEvents()
                win.shutdown()
                app.processEvents()
                self.assertTrue(win._bench_thread is None or not win._bench_thread.isRunning())
            finally:
                win.shutdown()
                app.processEvents()

    def test_tray_actions_emit_without_pyside6_type_error(self) -> None:
        """Triggering TrayController actions (including map & safe mode) must work without PySide6 TypeError."""
        app = _ensure_qapp()
        tray = TrayController(create_app_icon())
        emitted_safe: list[bool] = []
        emitted_map: list[bool] = []
        emitted_ct: list[bool] = []
        tray.safe_mode_toggled.connect(lambda val: emitted_safe.append(bool(val)))
        tray.toggle_map_requested.connect(lambda: emitted_map.append(True))
        tray.map_click_through_toggled.connect(lambda val: emitted_ct.append(bool(val)))
        try:
            self.assertFalse(tray.act_safe_mode.isChecked())
            tray.act_safe_mode.trigger()
            tray.act_safe_mode.trigger()
            tray.act_map.trigger()
            tray.act_map_clickthrough.trigger()
            tray.act_map_clickthrough.trigger()
            app.processEvents()
            self.assertEqual(emitted_safe, [True, False])
            self.assertEqual(emitted_map, [True])
            self.assertEqual(emitted_ct, [True, False])
        finally:
            tray.cleanup()
            app.processEvents()

    def test_adaptive_idle_fps_and_app_controller_lifecycle(self) -> None:
        self.assertAlmostEqual(CaptureWorker.compute_loop_interval(5.0, 0), 0.2, places=3)
        self.assertAlmostEqual(CaptureWorker.compute_loop_interval(5.0, 11), 0.2, places=3)
        self.assertAlmostEqual(CaptureWorker.compute_loop_interval(5.0, 12), 1.0, places=3)
        self.assertAlmostEqual(CaptureWorker.compute_loop_interval(5.0, 50), 1.0, places=3)

        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            ctrl = AppController(
                app,
                start_panel=False,
                config_path=Path(td) / "config.json",
                stats_path=Path(td) / "stats.json",
                analytics_path=Path(td) / "analytics.json",
                skip_onboarding=True,
                check_updates=False,
                logs_dir=Path(td) / "logs",
            )
            try:
                app.processEvents()
                # Strictly lazy map overlay: zero Chromium spawned at startup!
                self.assertEqual(ctrl.map_overlay.engine_state(), "unloaded")
                self.assertFalse(ctrl.map_overlay.isVisible())

                with ctrl.worker._lock:
                    ctrl.worker._detected_mode = "turbovik"
                ctrl._set_mode_pref("snowman")
                self.assertEqual(ctrl.overlay._game_mode, "snowman")
                self.assertEqual(ctrl.control_window.cmb_mode.currentIndex(), 1)
                ctrl._set_mode_pref("auto")
                self.assertEqual(ctrl.overlay._game_mode, "turbovik")
                self.assertEqual(ctrl.control_window.cmb_mode.currentIndex(), 0)

                ctrl.set_safe_manual_mode(True)
                self.assertTrue(ctrl.cfg.safe_manual_mode)
                self.assertTrue(ctrl.worker.is_paused)
                self.assertFalse(ctrl.overlay.isVisible())
                self.assertFalse(ctrl.tray.act_overlay.isEnabled())

                ctrl.set_safe_manual_mode(False)
                self.assertFalse(ctrl.cfg.safe_manual_mode)
                self.assertFalse(ctrl.worker.is_paused)
                self.assertTrue(ctrl.tray.act_overlay.isEnabled())

                ctrl._toggle_overlay()
                self.assertFalse(ctrl._overlay_enabled)
                self.assertTrue(ctrl.worker.is_paused)

                ctrl.cfg.capture_fps = 6.0
                ctrl._apply_config(ctrl.cfg, show_dialog=False)
                self.assertFalse(ctrl._overlay_enabled)
                self.assertTrue(ctrl.worker.is_paused)

                # Triggering safe mode & map clickthrough via Tray QAction
                ctrl.tray.act_safe_mode.trigger()
                app.processEvents()
                self.assertTrue(ctrl.cfg.safe_manual_mode)
                self.assertTrue(ctrl.worker.is_paused)
                self.assertFalse(ctrl.control_window.chk_sync_live.isEnabled())

                ctrl.tray.act_safe_mode.trigger()
                app.processEvents()
                self.assertFalse(ctrl.cfg.safe_manual_mode)
                self.assertFalse(ctrl.worker.is_paused)
                self.assertTrue(ctrl.control_window.chk_sync_live.isEnabled())

                # Update notification dialog action test (skip)
                upd_info = UpdateInfo(
                    tag_name="v1.9.9",
                    version="1.9.9",
                    release_notes="Тестовое обновление",
                    html_url="https://example.com/release",
                    zip_url="",
                    zip_name="",
                    sha256_url="",
                    published_at="2026-12-20T00:00:00Z",
                )
                ctrl._on_update_found(upd_info, manual=False)
                app.processEvents()
                self.assertIsNotNone(ctrl._update_dialog)
                ctrl._update_dialog.btn_skip.click()
                app.processEvents()
                self.assertEqual(ctrl.cfg.skipped_version, "1.9.9")
                self.assertTrue(ctrl.control_window.update_banner.isHidden())
            finally:
                ctrl._cleanup()
                app.processEvents()
                self.assertFalse(ctrl.worker.isRunning())


if __name__ == "__main__":
    unittest.main()

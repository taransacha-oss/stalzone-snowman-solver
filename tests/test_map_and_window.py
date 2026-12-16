"""Unit and integration tests for v1.1.0 version, AppConfig backward compatibility, and MapOverlayWindow."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import version
from config import (
    DATA_DIR,
    DEFAULT_HOTKEYS,
    DEFAULT_MAP_URL,
    WEB_PROFILE_DIR,
    AppConfig,
    load_config,
    save_config,
    validate_map_url,
)
from ui.map_overlay import (
    ENGINE_STATE_ACTIVE,
    ENGINE_STATE_FALLBACK,
    ENGINE_STATE_SLEEPING,
    ENGINE_STATE_UNLOADED,
    MINI_MAP_H,
    MINI_MAP_MARGIN,
    MINI_MAP_W,
    MapOverlayWindow,
    clamp_rect_to_bounds,
    compute_preset_rect,
)
from ui.win32_utils import (
    GWL_EXSTYLE,
    WDA_EXCLUDEFROMCAPTURE,
    WDA_NONE,
    WS_EX_LAYERED,
    WS_EX_NOACTIVATE,
    WS_EX_TRANSPARENT,
    _get_window_long_ptr,
    get_window_display_affinity,
)

_APP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _APP
    inst = QApplication.instance()
    if inst is None:
        _APP = QApplication([])
        return _APP
    return inst  # type: ignore[return-value]


class TestVersionAndConfigV11(unittest.TestCase):
    def test_app_version_and_paths(self) -> None:
        self.assertEqual(version.APP_VERSION, "1.1.0")
        self.assertEqual(WEB_PROFILE_DIR, DATA_DIR / "web_profile")
        self.assertEqual(DEFAULT_HOTKEYS["toggle_map"], "Alt+M")
        self.assertEqual(DEFAULT_HOTKEYS["toggle_map_clickthrough"], "Alt+Shift+M")

    def test_v10x_backward_compatibility_and_utf8_bom(self) -> None:
        """v1.0.x config.json (even with UTF-8 BOM) loads cleanly with v1.1.0 defaults & merged hotkeys."""
        legacy_payload = {
            "calibrations": {
                "1920x1080": {
                    "x": 600,
                    "y": 180,
                    "w": 740,
                    "h": 620,
                    "gap_x_ratio": 0.097,
                    "gap_y_ratio": 0.097,
                }
            },
            "hotkeys": {
                "reset_card": "F6",
                "toggle_minimal": "F7",
                "toggle_overlay": "Ctrl+F8",
                "calibrate": "F9",
                "toggle_panel": "F10",
            },
            "capture_fps": 5.0,
            "auto_hide": False,
            "theme": "dark",
            "onboarding_completed": True,
        }
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg_path.write_text(json.dumps(legacy_payload, indent=2), encoding="utf-8-sig")

            loaded = load_config(cfg_path)
            self.assertFalse((Path(td) / "config.json.corrupt").exists())

            # Preserved legacy values
            self.assertEqual(loaded.capture_fps, 5.0)
            self.assertFalse(loaded.auto_hide)
            self.assertEqual(loaded.theme, "dark")
            self.assertTrue(loaded.onboarding_completed)
            self.assertEqual(loaded.hotkeys["toggle_overlay"], "Ctrl+F8")
            cal = loaded.get_calibration(1920, 1080)
            self.assertIsNotNone(cal)
            assert cal is not None
            self.assertEqual((cal.x, cal.y, cal.w, cal.h), (600, 180, 740, 620))

            # Merged new v1.1.0 hotkeys
            self.assertEqual(loaded.hotkeys["toggle_map"], "Alt+M")
            self.assertEqual(loaded.hotkeys["toggle_map_clickthrough"], "Alt+Shift+M")

            # New v1.1.0 field defaults
            self.assertTrue(loaded.snowfall_enabled)
            self.assertEqual(loaded.snowfall_intensity, "medium")
            self.assertTrue(loaded.sleep_when_game_closed)
            self.assertEqual(loaded.map_url, DEFAULT_MAP_URL)
            self.assertEqual(loaded.map_preset, "pda_center")
            self.assertAlmostEqual(loaded.map_opacity, 0.90, places=4)
            self.assertFalse(loaded.map_click_through)
            self.assertTrue(loaded.map_exclude_capture)
            self.assertTrue(loaded.map_compact_css)
            self.assertEqual(loaded.map_auto_unload_minutes, 5)
            self.assertEqual(loaded.map_rect, [])

    def test_v11_field_validation_and_clamping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            bad_payload = {
                "snowfall_enabled": False,
                "snowfall_intensity": "hurricane",
                "sleep_when_game_closed": False,
                "map_url": "javascript:alert(1)",
                "map_preset": "invalid_preset",
                "map_opacity": 0.05,
                "map_click_through": True,
                "map_exclude_capture": False,
                "map_compact_css": False,
                "map_auto_unload_minutes": 999,
                "map_rect": [10, 20, 50, 50],  # too small -> cleared
            }
            cfg_path.write_text(json.dumps(bad_payload), encoding="utf-8")
            loaded = load_config(cfg_path)

            self.assertFalse(loaded.snowfall_enabled)
            self.assertEqual(loaded.snowfall_intensity, "medium")
            self.assertFalse(loaded.sleep_when_game_closed)
            self.assertEqual(loaded.map_url, DEFAULT_MAP_URL)
            self.assertEqual(loaded.map_preset, "pda_center")
            self.assertAlmostEqual(loaded.map_opacity, 0.30, places=4)
            self.assertTrue(loaded.map_click_through)
            self.assertFalse(loaded.map_exclude_capture)
            self.assertFalse(loaded.map_compact_css)
            self.assertEqual(loaded.map_auto_unload_minutes, 60)
            self.assertEqual(loaded.map_rect, [])

            # Test upper/lower extremes, booleans, and invalid URLs
            edge_payload = {
                "snowfall_intensity": "BLIZZARD",
                "map_url": "   ",
                "map_preset": "MINI_TR",
                "map_opacity": 5.0,
                "map_auto_unload_minutes": -10,
                "map_rect": [-1200, 100, 800, 600],
            }
            cfg_path.write_text(json.dumps(edge_payload), encoding="utf-8")
            loaded2 = load_config(cfg_path)
            self.assertEqual(loaded2.snowfall_intensity, "blizzard")
            self.assertEqual(loaded2.map_url, DEFAULT_MAP_URL)
            self.assertEqual(loaded2.map_preset, "mini_tr")
            self.assertAlmostEqual(loaded2.map_opacity, 1.00, places=4)
            self.assertEqual(loaded2.map_auto_unload_minutes, 0)
            self.assertEqual(loaded2.map_rect, [-1200, 100, 800, 600])

            # Reject bool masquerading as int/float
            bool_payload = {
                "map_opacity": True,
                "map_auto_unload_minutes": True,
                "map_rect": [True, 0, 500, 500],
            }
            cfg_path.write_text(json.dumps(bool_payload), encoding="utf-8")
            loaded3 = load_config(cfg_path)
            self.assertAlmostEqual(loaded3.map_opacity, 0.90, places=4)
            self.assertEqual(loaded3.map_auto_unload_minutes, 5)
            self.assertEqual(loaded3.map_rect, [])

    def test_validate_map_url_helper(self) -> None:
        self.assertEqual(validate_map_url("https://stalzone.wiki/maps"), "https://stalzone.wiki/maps")
        self.assertEqual(validate_map_url("  http://localhost:8080/map  "), "http://localhost:8080/map")
        self.assertEqual(validate_map_url(""), DEFAULT_MAP_URL)
        self.assertEqual(validate_map_url("ftp://example.com/map"), DEFAULT_MAP_URL)
        self.assertEqual(validate_map_url("file:///C:/Windows/win.ini"), DEFAULT_MAP_URL)
        self.assertEqual(validate_map_url("https://bad url.com/map"), DEFAULT_MAP_URL)
        self.assertEqual(validate_map_url(None), DEFAULT_MAP_URL)

    def test_v11_roundtrip_atomic_save(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg = AppConfig(
                snowfall_enabled=False,
                snowfall_intensity="light",
                sleep_when_game_closed=False,
                map_url="https://stalzone.wiki/maps?zone=bar",
                map_preset="custom",
                map_opacity=0.72,
                map_click_through=True,
                map_exclude_capture=False,
                map_compact_css=False,
                map_auto_unload_minutes=15,
                map_rect=[120, 80, 900, 640],
            )
            save_config(cfg, cfg_path)
            self.assertEqual(list(Path(td).glob("*.tmp")), [])

            loaded = load_config(cfg_path)
            self.assertFalse(loaded.snowfall_enabled)
            self.assertEqual(loaded.snowfall_intensity, "light")
            self.assertFalse(loaded.sleep_when_game_closed)
            self.assertEqual(loaded.map_url, "https://stalzone.wiki/maps?zone=bar")
            self.assertEqual(loaded.map_preset, "custom")
            self.assertAlmostEqual(loaded.map_opacity, 0.72, places=4)
            self.assertTrue(loaded.map_click_through)
            self.assertFalse(loaded.map_exclude_capture)
            self.assertFalse(loaded.map_compact_css)
            self.assertEqual(loaded.map_auto_unload_minutes, 15)
            self.assertEqual(loaded.map_rect, [120, 80, 900, 640])


class TestMapOverlayGeometryAndLazyInit(unittest.TestCase):
    def test_preset_geometry_calculations(self) -> None:
        # Standard 1920x1080 primary monitor
        x, y, w, h = compute_preset_rect("pda_center", (0, 0, 1920, 1080))
        self.assertEqual(w, round(1920 * 0.72))
        self.assertEqual(h, round(1080 * 0.76))
        self.assertEqual(x, (1920 - w) // 2)
        self.assertEqual(y, (1080 - h) // 2)

        x_tr, y_tr, w_tr, h_tr = compute_preset_rect("mini_tr", (0, 0, 1920, 1080))
        self.assertEqual((w_tr, h_tr), (MINI_MAP_W, MINI_MAP_H))
        self.assertEqual(x_tr, 1920 - MINI_MAP_W - MINI_MAP_MARGIN)
        self.assertEqual(y_tr, MINI_MAP_MARGIN)

        x_tl, y_tl, w_tl, h_tl = compute_preset_rect("mini_tl", (0, 0, 1920, 1080))
        self.assertEqual((w_tl, h_tl), (MINI_MAP_W, MINI_MAP_H))
        self.assertEqual(x_tl, MINI_MAP_MARGIN)
        self.assertEqual(y_tl, MINI_MAP_MARGIN)

        # Secondary monitor with negative left coordinate
        x2, y2, w2, h2 = compute_preset_rect("mini_tr", (-1920, 0, 1920, 1080))
        self.assertEqual((w2, h2), (MINI_MAP_W, MINI_MAP_H))
        self.assertEqual(x2, -MINI_MAP_W - MINI_MAP_MARGIN)
        self.assertEqual(y2, MINI_MAP_MARGIN)

        # Off-screen custom rect gets clamped back into virtual bounds
        cx, cy, cw, ch = clamp_rect_to_bounds((9000, -500, 500, 400), (0, 0, 1920, 1080))
        self.assertEqual((cw, ch), (500, 400))
        self.assertLessEqual(cx, 1920 - 120)
        self.assertGreaterEqual(cy, 0)

    def test_strict_lazy_import_in_fresh_process(self) -> None:
        """Importing ui.map_overlay and instantiating MapOverlayWindow must NOT load QtWebEngine."""
        code = (
            "import sys; "
            "from PySide6.QtWidgets import QApplication; "
            "from ui.map_overlay import MapOverlayWindow; "
            "assert 'PySide6.QtWebEngineWidgets' not in sys.modules; "
            "assert 'PySide6.QtWebEngineCore' not in sys.modules; "
            "app = QApplication([]); "
            "w = MapOverlayWindow(); "
            "assert w.engine_state() == 'unloaded'; "
            "assert w._web_view is None and w._web_page is None and w._web_profile is None; "
            "assert 'PySide6.QtWebEngineWidgets' not in sys.modules; "
            "assert 'PySide6.QtWebEngineCore' not in sys.modules; "
            "w.shutdown(); "
            "print('LAZY_OK')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
        self.assertIn("LAZY_OK", proc.stdout)


class TestMapOverlayWidgetBehavior(unittest.TestCase):
    def setUp(self) -> None:
        self.app = _ensure_qapp()
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.profile_dir = Path(self._tmp.name) / "web_profile"

    def tearDown(self) -> None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self._tmp.cleanup()

    def test_fallback_mode_and_no_emojis(self) -> None:
        states: list[str] = []
        win = MapOverlayWindow(profile_dir=self.profile_dir, force_fallback=True)
        try:
            win.engine_state_changed.connect(states.append)
            self.assertEqual(win.engine_state(), ENGINE_STATE_UNLOADED)
            self.assertFalse(win.unload_engine())

            # Verify zero emojis across all labels and buttons
            for widget in (*win.findChildren(QPushButton), *win.findChildren(QLabel)):
                txt = widget.text()
                for ch in txt:
                    self.assertLess(
                        ord(ch),
                        0x2600,
                        msg=f"Unexpected symbol/emoji {ch!r} in widget text {txt!r}",
                    )

            win.show_map()
            self.app.processEvents()
            self.assertEqual(win.engine_state(), ENGINE_STATE_FALLBACK)
            self.assertEqual(states, [ENGINE_STATE_FALLBACK])
            self.assertIs(win._content_stack.currentWidget(), win._fallback_panel)

            with patch("ui.map_overlay.webbrowser.open", return_value=True) as mock_open:
                self.assertTrue(win.open_in_browser())
                mock_open.assert_called_once_with(DEFAULT_MAP_URL)

            win.hide_map()
            self.app.processEvents()
            self.assertEqual(win.engine_state(), ENGINE_STATE_FALLBACK)
            self.assertFalse(win._auto_unload_timer.isActive())
        finally:
            win.shutdown()
            self.app.processEvents()

    def test_opacity_presets_clickthrough_and_wda(self) -> None:
        win = MapOverlayWindow(profile_dir=self.profile_dir, force_fallback=True)
        emitted_settings: list[dict] = []
        ct_events: list[bool] = []
        try:
            win.settings_changed.connect(emitted_settings.append)
            win.click_through_changed.connect(ct_events.append)

            # Opacity clamping
            win.set_opacity(0.10)
            self.assertAlmostEqual(win.windowOpacity(), 0.30, places=2)
            self.assertEqual(win._opacity_slider.value(), 30)

            win.set_opacity(1.50)
            self.assertAlmostEqual(win.windowOpacity(), 1.00, places=2)
            self.assertEqual(win._opacity_slider.value(), 100)

            win.set_opacity(0.82)
            self.assertAlmostEqual(win.windowOpacity(), 0.82, places=2)
            self.assertEqual(emitted_settings[-1], {"map_opacity": 0.82})

            # Presets
            win.apply_preset("mini_tr")
            self.assertEqual(win.width(), MINI_MAP_W)
            self.assertEqual(win.height(), MINI_MAP_H)
            self.assertEqual(emitted_settings[-1]["map_preset"], "mini_tr")

            win.apply_preset("mini_tl")
            self.assertEqual(win.width(), MINI_MAP_W)
            self.assertEqual(emitted_settings[-1]["map_preset"], "mini_tl")

            win.reset_position()
            self.assertEqual(emitted_settings[-1]["map_preset"], "pda_center")

            # Show and verify WDA_EXCLUDEFROMCAPTURE + click-through Win32 styles
            win.show_map()
            self.app.processEvents()
            hwnd = int(win.winId())
            self.assertEqual(get_window_display_affinity(hwnd), WDA_EXCLUDEFROMCAPTURE)
            self.assertTrue(win.capture_excluded)

            win.set_exclude_capture(False)
            self.app.processEvents()
            self.assertEqual(get_window_display_affinity(hwnd), WDA_NONE)
            self.assertFalse(win.capture_excluded)

            win.set_exclude_capture(True)
            self.app.processEvents()
            self.assertEqual(get_window_display_affinity(hwnd), WDA_EXCLUDEFROMCAPTURE)
            self.assertTrue(win.capture_excluded)

            # Click-through ON -> header & grip hidden, WS_EX_TRANSPARENT | WS_EX_NOACTIVATE set
            self.assertTrue(win.toggle_click_through())
            self.app.processEvents()
            self.assertTrue(win.is_click_through())
            self.assertFalse(win._header_bar.isVisible())
            self.assertFalse(win._size_grip.isVisible())
            ex_style = _get_window_long_ptr(hwnd, GWL_EXSTYLE)
            self.assertTrue(bool(ex_style & WS_EX_LAYERED))
            self.assertTrue(bool(ex_style & WS_EX_TRANSPARENT))
            self.assertTrue(bool(ex_style & WS_EX_NOACTIVATE))

            # Click-through OFF -> header & grip restored, WS_EX_TRANSPARENT | WS_EX_NOACTIVATE cleared
            self.assertFalse(win.toggle_click_through())
            self.app.processEvents()
            self.assertFalse(win.is_click_through())
            self.assertTrue(win._header_bar.isVisible())
            self.assertTrue(win._size_grip.isVisible())
            ex_style_off = _get_window_long_ptr(hwnd, GWL_EXSTYLE)
            self.assertFalse(bool(ex_style_off & WS_EX_TRANSPARENT))
            self.assertFalse(bool(ex_style_off & WS_EX_NOACTIVATE))
            self.assertEqual(ct_events, [True, False])
        finally:
            win.shutdown()
            self.app.processEvents()

    def test_webengine_lifecycle_sleep_unload_and_reshow(self) -> None:
        """Exercise real QtWebEngine lazy creation, hide/sleep, auto-unload timer, unload, and re-show."""
        states: list[str] = []
        vis_events: list[bool] = []
        win = MapOverlayWindow(profile_dir=self.profile_dir)
        try:
            win.engine_state_changed.connect(states.append)
            win.visibility_changed.connect(vis_events.append)

            cfg = AppConfig(
                map_url="about:blank",
                map_preset="mini_tr",
                map_opacity=0.88,
                map_exclude_capture=True,
                map_compact_css=True,
                map_auto_unload_minutes=3,
            )
            win.apply_config(cfg)
            self.assertEqual(win.engine_state(), ENGINE_STATE_UNLOADED)
            self.assertIsNone(win._web_view)

            # First show -> lazily creates WebEngine
            self.assertTrue(win.toggle_visible())
            self.app.processEvents()
            self.assertEqual(win.engine_state(), ENGINE_STATE_ACTIVE)
            self.assertIsNotNone(win._web_view)
            self.assertIsNotNone(win._web_page)
            self.assertIsNotNone(win._web_profile)
            self.assertTrue(self.profile_dir.exists())

            # Hide -> sleeps WebEngine & starts auto-unload timer
            self.assertFalse(win.toggle_visible())
            self.app.processEvents()
            self.assertEqual(win.engine_state(), ENGINE_STATE_SLEEPING)
            self.assertTrue(win._auto_unload_timer.isActive())

            # Setting auto_unload=0 stops timer
            win.set_auto_unload_minutes(0)
            self.assertFalse(win._auto_unload_timer.isActive())
            win.set_auto_unload_minutes(2)
            self.assertTrue(win._auto_unload_timer.isActive())

            # Unload frees WebEngine cleanly
            self.assertTrue(win.unload_engine())
            self.app.processEvents()
            self.assertEqual(win.engine_state(), ENGINE_STATE_UNLOADED)
            self.assertIsNone(win._web_view)
            self.assertIsNone(win._web_page)
            self.assertIsNone(win._web_profile)
            self.assertFalse(win.unload_engine())

            # Re-show after unload recreates WebEngine cleanly on the same persistent profile dir
            win.show_map()
            self.app.processEvents()
            self.assertEqual(win.engine_state(), ENGINE_STATE_ACTIVE)
            self.assertIsNotNone(win._web_view)

            # Calling unload while visible hides the window and frees WebEngine
            self.assertTrue(win.unload_engine())
            self.app.processEvents()
            self.assertFalse(win.isVisible())
            self.assertEqual(win.engine_state(), ENGINE_STATE_UNLOADED)

            self.assertEqual(
                states,
                [
                    ENGINE_STATE_ACTIVE,
                    ENGINE_STATE_SLEEPING,
                    ENGINE_STATE_UNLOADED,
                    ENGINE_STATE_ACTIVE,
                    ENGINE_STATE_UNLOADED,
                ],
            )
            self.assertEqual(vis_events, [True, False, True, False])
        finally:
            win.shutdown()
            win.shutdown()  # idempotent
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()

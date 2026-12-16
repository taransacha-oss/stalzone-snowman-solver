"""Automated CV & screen-capture tests against real STALCRAFT / Stalzone screenshots and edge cases."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from config import GridCalibration
from solver.engine import SnowmanSolver
from solver.models import BoardState, Rarity
from vision.capture import ScreenCapture
from vision.cell_classifier import CellClassifier
from vision.grid_detector import GridDetector, compute_cell_rects
from vision.window_finder import (
    GWL_EXSTYLE,
    GWL_STYLE,
    VALID_WINDOW_MODES,
    WS_CAPTION,
    WS_EX_TOPMOST,
    WS_POPUP,
    WS_THICKFRAME,
    GameWindowInfo,
    WindowFinder,
    compute_relative_grid_offset,
    translate_grid_calibration,
)

_SCREENSHOTS_ENV = os.environ.get("STALZONE_TEST_SCREENSHOTS_DIR", "").strip()
UPLOAD_DIR = Path(_SCREENSHOTS_ENV) if _SCREENSHOTS_ENV else Path("__no_local_screenshots__")
IMG_RULES = UPLOAD_DIR / "media_1797290558244_d6054e8d.jpg"
IMG_TURBOVIK = UPLOAD_DIR / "media_1797290601746_07196899.jpg"
IMG_SNOWMAN_FULL = UPLOAD_DIR / "media_1797290741151_4ca4b1f6.jpg"
IMG_TOOLTIP = UPLOAD_DIR / "media_1797290760640_5cca7b1b.jpg"

# Ground truth codes: "." = unopened, "Y/R" = Yellow bg + Red border, etc.
GT_TURBOVIK = [
    [".", "G/R", ".", ".", ".", "."],
    ["Y/R", "R/Y", "R/Y", "Y/R", "R/Y", "."],
    [".", "G/R", ".", ".", "R/R", "."],
    [".", "G/G", ".", "G/G", "G/Y", "Y/Y"],
    [".", ".", ".", ".", "G/Y", "."],
]

GT_SNOWMAN_FULL = [
    ["G/Y", "G/Y", "G/Y", "G/G", "G/G", "G/G"],
    ["Y/Y", "Y/Y", "Y/Y", "G/Y", "G/G", "G/R"],
    ["G/Y", "G/Y", "R/Y", "R/R", "G/R", "R/G"],
    ["G/G", "G/R", "R/Y", "G/R", "G/G", "G/R"],
    ["G/G", "G/Y", "Y/R", "G/Y", "G/R", "R/G"],
]


def _obs_to_code(obs) -> str:
    if not obs.opened:
        return "."
    return f"{obs.bg.value[0].upper()}/{obs.border.value[0].upper()}"


class TestVisionOnRealScreenshots(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = CellClassifier()
        self.det = GridDetector(self.clf)
        self.solver = SnowmanSolver(use_opening_book=False)

    def test_turbovik_midgame_100pct(self) -> None:
        if not IMG_TURBOVIK.exists():
            self.skipTest("Uploaded screenshot not present")
        img = cv2.imread(str(IMG_TURBOVIK))
        cal = self.det.detect_grid(img)
        self.assertIsNotNone(cal, "Failed to auto-detect grid on Turbovik screenshot")
        self.assertEqual(self.det.detect_game_mode(img, cal), "turbovik")

        infos, valid = self.clf.classify_board(img, compute_cell_rects(cal))
        self.assertEqual(valid, 30)

        for r in range(5):
            for c in range(6):
                got = _obs_to_code(infos[r * 6 + c].observation)
                self.assertEqual(got, GT_TURBOVIK[r][c], f"Mismatch at ({r+1},{c+1})")

        board = BoardState(cells=[inf.observation for inf in infos])
        res = self.solver.solve(board, use_cache=False)
        self.assertTrue(res.consistent)
        self.assertEqual(res.num_hypotheses, 1)
        self.assertEqual((res.best_move.row, res.best_move.col), (4, 5))
        self.assertAlmostEqual(res.best_move.prob_yellow, 1.0, places=6)

    def test_snowman_full_reveal_100pct(self) -> None:
        if not IMG_SNOWMAN_FULL.exists():
            self.skipTest("Uploaded screenshot not present")
        img = cv2.imread(str(IMG_SNOWMAN_FULL))
        cal = self.det.detect_grid(img)
        self.assertIsNotNone(cal, "Failed to auto-detect grid on Snowman full screenshot")

        infos, valid = self.clf.classify_board(img, compute_cell_rects(cal))
        self.assertEqual(valid, 30)

        for r in range(5):
            for c in range(6):
                got = _obs_to_code(infos[r * 6 + c].observation)
                self.assertEqual(got, GT_SNOWMAN_FULL[r][c], f"Mismatch at ({r+1},{c+1})")

        board = BoardState(cells=[inf.observation for inf in infos])
        res = self.solver.solve(board, use_cache=False)
        self.assertTrue(res.consistent)
        self.assertEqual(res.found_legendaries, 4)
        self.assertIsNone(res.best_move)

    def test_negative_non_lottery_screens_rejected(self) -> None:
        for path in (IMG_RULES, IMG_TOOLTIP):
            if not path.exists():
                continue
            img = cv2.imread(str(path))
            cal = self.det.detect_grid(img)
            self.assertIsNone(cal, f"False positive grid detected on {path.name}")

    def test_calibration_drift_tolerance_3px(self) -> None:
        """Even if manual calibration box is shifted by ±3px, all 30 cells still classify 100%."""
        if not IMG_SNOWMAN_FULL.exists():
            self.skipTest("Uploaded screenshot not present")
        img = cv2.imread(str(IMG_SNOWMAN_FULL))
        cal = self.det.detect_grid(img)
        self.assertIsNotNone(cal)

        for dx, dy in ((3, -2), (-3, 3)):
            shifted = type(cal)(
                x=cal.x + dx,
                y=cal.y + dy,
                w=cal.w,
                h=cal.h,
                gap_x_ratio=cal.gap_x_ratio,
                gap_y_ratio=cal.gap_y_ratio,
            )
            infos, valid = self.clf.classify_board(img, compute_cell_rects(shifted))
            self.assertEqual(valid, 30)
            for r in range(5):
                for c in range(6):
                    self.assertEqual(
                        _obs_to_code(infos[r * 6 + c].observation),
                        GT_SNOWMAN_FULL[r][c],
                        f"Drift ({dx},{dy}) mismatch at ({r+1},{c+1})",
                    )


class TestScreenCapture(unittest.TestCase):
    def test_context_manager_and_close_idempotent(self) -> None:
        with ScreenCapture() as cap:
            geom = cap.primary_monitor_geometry()
            self.assertEqual(len(geom), 4)
            self.assertGreater(geom[2], 0)
            self.assertGreater(geom[3], 0)
            self.assertEqual(len(cap._instances), 1)
        # Context exit must release tracked mss instances
        self.assertEqual(len(cap._instances), 0)
        # Calling close() multiple times must be safe and idempotent
        cap.close()
        cap.close_current_thread()

    def test_invalid_region_dimensions_raise(self) -> None:
        with ScreenCapture() as cap:
            for w, h in ((0, 10), (10, 0), (-5, 10), (10, -5)):
                with self.assertRaises(ValueError):
                    cap.grab_region(0, 0, w, h)

    def test_completely_out_of_bounds_raises(self) -> None:
        with ScreenCapture() as cap:
            vx, vy, vw, vh = cap.virtual_screen_geometry()
            with self.assertRaises(ValueError):
                cap.grab_region(vx + vw + 500, vy + vh + 500, 64, 64)
            with self.assertRaises(ValueError):
                cap.grab_region(vx - 500, vy - 500, 64, 64)

    def test_partially_out_of_bounds_clamps_preserving_shape(self) -> None:
        with ScreenCapture() as cap:
            vx, vy, _, _ = cap.virtual_screen_geometry()
            arr = cap.grab_region(vx - 20, vy - 15, 60, 50)
            self.assertEqual(arr.shape, (50, 60, 3))
            self.assertEqual(arr.dtype, np.uint8)
            # Out-of-bounds margins must be zero-padded
            self.assertEqual(int(arr[:15, :, :].max()), 0)
            self.assertEqual(int(arr[:, :20, :].max()), 0)

    def test_monitor_indexing_and_single_monitor_fallback(self) -> None:
        with ScreenCapture() as cap:
            vgeom = cap.virtual_screen_geometry()
            self.assertEqual(cap.monitor_geometry(0), vgeom)
            with self.assertRaises(IndexError):
                cap.monitor_geometry(99)
            with self.assertRaises(IndexError):
                cap.monitor_geometry(-1)

        # Simulate headless/single-entry monitors list containing only monitors[0]
        fake_sct = MagicMock()
        fake_sct._closed = False
        fake_sct.monitors = [{"left": 0, "top": 0, "width": 1280, "height": 720}]
        with patch("vision.capture.mss.MSS", return_value=fake_sct):
            with ScreenCapture() as cap:
                self.assertEqual(cap.primary_monitor_geometry(), (0, 0, 1280, 720))


class TestGridDetectorEdgeCases(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = CellClassifier()
        self.det = GridDetector(self.clf)

    def _embed_and_verify(
        self,
        src: np.ndarray,
        gt: list[list[str]],
        cw: int,
        ch: int,
        scale_src: float = 1.0,
        offset: tuple[int, int] | None = None,
        noise_bg: bool = False,
        hud_boxes: bool = False,
    ) -> None:
        rng = np.random.default_rng(123)
        if noise_bg:
            canvas = rng.integers(20, 180, (ch, cw, 3), dtype=np.uint8)
        else:
            canvas = np.full((ch, cw, 3), (32, 28, 25), dtype=np.uint8)
        if hud_boxes:
            for y in range(20, ch - 20, 45):
                cv2.rectangle(canvas, (20, y), (cw // 3, y + 30), (220, 220, 220), 2)
        interp = cv2.INTER_AREA if scale_src < 1.0 else cv2.INTER_CUBIC
        s = (
            src
            if abs(scale_src - 1.0) < 1e-6
            else cv2.resize(src, (int(src.shape[1] * scale_src), int(src.shape[0] * scale_src)), interpolation=interp)
        )
        sh, sw = s.shape[:2]
        ox, oy = ((cw - sw) // 2, (ch - sh) // 2) if offset is None else offset
        canvas[oy : oy + sh, ox : ox + sw] = s

        cal = self.det.detect_grid(canvas)
        self.assertIsNotNone(cal, f"Failed detect_grid on {cw}x{ch} scale={scale_src}")
        infos, valid = self.clf.classify_board(canvas, compute_cell_rects(cal))
        self.assertEqual(valid, 30)
        for r in range(5):
            for c in range(6):
                self.assertEqual(_obs_to_code(infos[r * 6 + c].observation), gt[r][c])

    def test_multi_resolution_clutter_letterbox_and_tight_crop(self) -> None:
        if not IMG_TURBOVIK.exists() or not IMG_SNOWMAN_FULL.exists():
            self.skipTest("Uploaded screenshots not present")
        turb = cv2.imread(str(IMG_TURBOVIK))
        snow = cv2.imread(str(IMG_SNOWMAN_FULL))

        # 1080p with noisy HUD clutter + left placement, 1440p, 4K, ultrawide, small 640x480
        self._embed_and_verify(turb, GT_TURBOVIK, 1920, 1080, 1.0, noise_bg=True, hud_boxes=True)
        self._embed_and_verify(turb, GT_TURBOVIK, 1920, 1080, 1.0, offset=(20, 200), noise_bg=True)
        self._embed_and_verify(turb, GT_TURBOVIK, 2560, 1440, 1.2)
        self._embed_and_verify(turb, GT_TURBOVIK, 3840, 2160, 2.0)
        self._embed_and_verify(turb, GT_TURBOVIK, 3440, 1440, 1.3)
        self._embed_and_verify(turb, GT_TURBOVIK, 640, 480, 0.6)
        # Letterboxed Snowman & 0-margin tight crop
        self._embed_and_verify(snow, GT_SNOWMAN_FULL, 1920, 1080, 0.8)
        tight = snow[27:635, 34:766]
        cal = self.det.detect_grid(tight)
        self.assertIsNotNone(cal)
        infos, valid = self.clf.classify_board(tight, compute_cell_rects(cal))
        self.assertEqual(valid, 30)
        for r in range(5):
            for c in range(6):
                self.assertEqual(_obs_to_code(infos[r * 6 + c].observation), GT_SNOWMAN_FULL[r][c])

    def test_false_positive_resistance(self) -> None:
        # Synthetic 5x6 gray/white inventory grid must NOT false-positive
        fake_inv = np.full((800, 1000, 3), (65, 65, 65), dtype=np.uint8)
        for r in range(5):
            for c in range(6):
                x0, y0 = 150 + c * 110, 100 + r * 110
                cv2.rectangle(fake_inv, (x0, y0), (x0 + 98, y0 + 98), (190, 190, 190), 2)
        self.assertIsNone(self.det.detect_grid(fake_inv))
        # Tiny image & uniform solid image
        self.assertIsNone(self.det.detect_grid(np.zeros((100, 100, 3), dtype=np.uint8)))
        self.assertIsNone(self.det.detect_grid(np.full((600, 800, 3), 50, dtype=np.uint8)))

    def test_detect_game_mode_bounds_and_snowman_swap(self) -> None:
        if not IMG_TURBOVIK.exists():
            self.skipTest("Uploaded screenshot not present")
        turb = cv2.imread(str(IMG_TURBOVIK))
        cal = self.det.detect_grid(turb)
        self.assertIsNotNone(cal)
        self.assertEqual(self.det.detect_game_mode(turb, cal), "turbovik")

        # Swap left and right tab regions -> should detect 'snowman'
        swapped = turb.copy()
        mid_x = cal.x + cal.w // 2
        half_span = int(cal.w * 0.28)
        y0, y1 = max(0, cal.y - int(cal.h * 0.16)), max(0, cal.y - int(cal.h * 0.08))
        left_copy = swapped[y0:y1, mid_x - half_span : mid_x - 4].copy()
        right_copy = swapped[y0:y1, mid_x + 4 : mid_x + half_span].copy()
        w = min(left_copy.shape[1], right_copy.shape[1])
        swapped[y0:y1, mid_x - half_span : mid_x - half_span + w] = right_copy[:, :w]
        swapped[y0:y1, mid_x + 4 : mid_x + 4 + w] = left_copy[:, :w]
        self.assertEqual(self.det.detect_game_mode(swapped, cal), "snowman")

        # Out-of-bounds / clipped top / non-blue header must safely return None
        self.assertIsNone(self.det.detect_game_mode(turb, GridCalibration(x=cal.x, y=5, w=cal.w, h=cal.h)))
        self.assertIsNone(self.det.detect_game_mode(turb, GridCalibration(x=cal.x, y=2000, w=cal.w, h=cal.h)))
        # Red/green non-UI noise above grid must return None
        non_blue = turb.copy()
        non_blue[y0:y1, mid_x - half_span : mid_x - 4] = (20, 40, 120)
        non_blue[y0:y1, mid_x + 4 : mid_x + half_span] = (20, 40, 180)
        self.assertIsNone(self.det.detect_game_mode(non_blue, cal))

    def test_compute_cell_rects_clamps_invalid_gap(self) -> None:
        cal = GridCalibration(x=10, y=20, w=600, h=500, gap_x_ratio=-0.5, gap_y_ratio=0.95)
        rects = compute_cell_rects(cal)
        self.assertEqual(len(rects), 30)
        for x0, y0, x1, y1 in rects:
            self.assertGreater(x1, x0)
            self.assertGreater(y1, y0)


class TestCellClassifierRobustness(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = CellClassifier()
        self.det = GridDetector(self.clf)

    def test_lighting_gamma_jpeg_and_small_window_100pct(self) -> None:
        if not IMG_TURBOVIK.exists() or not IMG_SNOWMAN_FULL.exists():
            self.skipTest("Uploaded screenshots not present")
        for path, gt in ((IMG_TURBOVIK, GT_TURBOVIK), (IMG_SNOWMAN_FULL, GT_SNOWMAN_FULL)):
            img = cv2.imread(str(path))
            cal = self.det.detect_grid(img)
            self.assertIsNotNone(cal)

            variants: list[tuple[str, np.ndarray, GridCalibration]] = []
            for g in (0.80, 1.25):
                lut = np.array([((i / 255.0) ** (1.0 / g)) * 255 for i in range(256)], dtype=np.uint8)
                variants.append((f"gamma={g}", cv2.LUT(img, lut), cal))
            for delta in (-15, 25):
                variants.append((f"bright={delta}", np.clip(img.astype(np.int16) + delta, 0, 255).astype(np.uint8), cal))
            _, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 60])
            variants.append(("jpeg=60", cv2.imdecode(buf, cv2.IMREAD_COLOR), cal))

            small = cv2.resize(img, (int(img.shape[1] * 0.6), int(img.shape[0] * 0.6)), interpolation=cv2.INTER_AREA)
            cal_small = GridCalibration(
                x=int(round(cal.x * 0.6)),
                y=int(round(cal.y * 0.6)),
                w=int(round(cal.w * 0.6)),
                h=int(round(cal.h * 0.6)),
                gap_x_ratio=cal.gap_x_ratio,
                gap_y_ratio=cal.gap_y_ratio,
            )
            variants.append(("scale=0.6x", small, cal_small))

            for label, v_img, v_cal in variants:
                infos, valid = self.clf.classify_board(v_img, compute_cell_rects(v_cal))
                self.assertEqual(valid, 30, f"{path.name} {label} valid={valid}")
                for r in range(5):
                    for c in range(6):
                        self.assertEqual(
                            _obs_to_code(infos[r * 6 + c].observation),
                            gt[r][c],
                            f"{path.name} {label} mismatch at ({r+1},{c+1})",
                        )

    def test_hover_highlight_preserves_classification(self) -> None:
        if not IMG_TURBOVIK.exists():
            self.skipTest("Uploaded screenshot not present")
        img = cv2.imread(str(IMG_TURBOVIK))
        cal = self.det.detect_grid(img)
        self.assertIsNotNone(cal)
        rects = compute_cell_rects(cal)

        # Test additive brightness hover (+35) and white-alpha hover (alpha=0.18)
        targets = [(0, "."), (6, "Y/R"), (7, "R/Y"), (1, "G/R")]
        for mode in ("add35", "alpha18"):
            mod = img.copy()
            for idx, _ in targets:
                x0, y0, x1, y1 = rects[idx]
                if mode == "add35":
                    mod[y0:y1, x0:x1] = np.clip(mod[y0:y1, x0:x1].astype(np.int16) + 35, 0, 255).astype(np.uint8)
                else:
                    mod[y0:y1, x0:x1] = np.clip(mod[y0:y1, x0:x1] * 0.82 + 255 * 0.18, 0, 255).astype(np.uint8)
            infos, _ = self.clf.classify_board(mod, rects)
            for idx, expected in targets:
                self.assertTrue(infos[idx].valid_lottery_cell, f"{mode} idx={idx} invalidated")
                self.assertEqual(_obs_to_code(infos[idx].observation), expected, f"{mode} idx={idx}")

    def test_partial_slate_tooltip_occlusion_rejected(self) -> None:
        if not IMG_TURBOVIK.exists():
            self.skipTest("Uploaded screenshot not present")
        img = cv2.imread(str(IMG_TURBOVIK))
        cal = self.det.detect_grid(img)
        self.assertIsNotNone(cal)
        rects = compute_cell_rects(cal)

        # Slate-gray tooltip covering left 45% or top 45% of Y/R, R/Y, and unopened cells
        for idx in (0, 6, 7):
            x0, y0, x1, y1 = rects[idx]
            for side in ("left", "top"):
                mod = img.copy()
                if side == "left":
                    mod[y0:y1, x0 : x0 + int((x1 - x0) * 0.45)] = (65, 58, 52)
                else:
                    mod[y0 : y0 + int((y1 - y0) * 0.45), x0:x1] = (65, 58, 52)
                hsv = cv2.cvtColor(mod, cv2.COLOR_BGR2HSV)
                inf = self.clf.classify_cell(hsv, x0, y0, x1, y1)
                self.assertTrue(inf.observation.occluded, f"idx={idx} {side} should be occluded")
                self.assertFalse(inf.valid_lottery_cell, f"idx={idx} {side} should be invalid")

    def test_edge_snap_when_cell_touches_image_border_and_clipped_cell(self) -> None:
        if not IMG_SNOWMAN_FULL.exists():
            self.skipTest("Uploaded screenshot not present")
        img = cv2.imread(str(IMG_SNOWMAN_FULL))
        cal = self.det.detect_grid(img)
        self.assertIsNotNone(cal)
        rects = compute_cell_rects(cal)

        # Crop tightly to each cell's exact outer dashed border so all 4 borders touch image edges (0, 0, w, h)
        hsv_full = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for idx, (r, c) in ((0, (0, 0)), (6, (1, 0)), (26, (4, 2))):
            x0, y0, x1, y1 = rects[idx]
            by1, _ = self.clf._find_bright_row(hsv_full, y0, 5, x0 + 15, x1 - 15, hsv_full.shape[0], 2)
            by2, _ = self.clf._find_bright_row(hsv_full, y1 - 2, 5, x0 + 15, x1 - 15, hsv_full.shape[0], 2)
            bx1, _ = self.clf._find_bright_col(hsv_full, x0, 5, y0 + 15, y1 - 15, hsv_full.shape[1], 2)
            bx2, _ = self.clf._find_bright_col(hsv_full, x1 - 2, 5, y0 + 15, y1 - 15, hsv_full.shape[1], 2)
            cell_crop = img[by1 : by2 + 2, bx1 : bx2 + 2]
            hsv_crop = cv2.cvtColor(cell_crop, cv2.COLOR_BGR2HSV)
            ch, cw = hsv_crop.shape[:2]
            inf = self.clf.classify_cell(hsv_crop, 0, 0, cw, ch)
            self.assertTrue(inf.valid_lottery_cell)
            self.assertEqual(_obs_to_code(inf.observation), GT_SNOWMAN_FULL[r][c])

            # Significantly clipped (>20% off-screen) must be marked occluded
            inf_clip = self.clf.classify_cell(hsv_crop, -int(cw * 0.35), 0, int(cw * 0.65), ch)
            self.assertTrue(inf_clip.observation.occluded)
            self.assertFalse(inf_clip.valid_lottery_cell)

    def test_color_filters_night_light_and_contrast_real_100pct(self) -> None:
        """±20% brightness/gamma/contrast, Night Light, and Freestyle cool preserve 60/60 accuracy."""
        if not IMG_TURBOVIK.exists() or not IMG_SNOWMAN_FULL.exists():
            self.skipTest("Uploaded screenshots not present")

        for path, gt in ((IMG_TURBOVIK, GT_TURBOVIK), (IMG_SNOWMAN_FULL, GT_SNOWMAN_FULL)):
            img = cv2.imread(str(path))
            cal = self.det.detect_grid(img)
            self.assertIsNotNone(cal)
            rects = compute_cell_rects(cal)

            variants: list[tuple[str, np.ndarray]] = []
            for g in (0.75, 1.25):
                lut = np.array([((i / 255.0) ** (1.0 / g)) * 255 for i in range(256)], dtype=np.uint8)
                variants.append((f"gamma={g}", cv2.LUT(img, lut)))
            for mult in (0.80, 1.20):
                variants.append((f"mult={mult}", np.clip(img.astype(np.float32) * mult, 0, 255).astype(np.uint8)))
            for delta in (-25, 30):
                variants.append((f"bright={delta}", np.clip(img.astype(np.int16) + delta, 0, 255).astype(np.uint8)))
            for alpha in (0.80, 1.20):
                variants.append(
                    (
                        f"contrast={alpha}",
                        np.clip((img.astype(np.float32) - 128.0) * alpha + 128.0, 0, 255).astype(np.uint8),
                    )
                )
            nl30 = img.astype(np.float32)
            nl30[:, :, 0] *= 0.78
            nl30[:, :, 1] *= 0.93
            variants.append(("night_light_30", np.clip(nl30, 0, 255).astype(np.uint8)))

            cool = img.astype(np.float32)
            cool[:, :, 2] *= 0.88
            cool[:, :, 0] *= 1.08
            variants.append(("freestyle_cool", np.clip(cool, 0, 255).astype(np.uint8)))

            for label, v_img in variants:
                infos, valid = self.clf.classify_board(v_img, rects)
                self.assertEqual(valid, 30, f"{path.name} {label} valid={valid}")
                for r in range(5):
                    for c in range(6):
                        self.assertEqual(
                            _obs_to_code(infos[r * 6 + c].observation),
                            gt[r][c],
                            f"{path.name} {label} mismatch at ({r+1},{c+1})",
                        )


def _render_synthetic_lottery_board(
    canvas_w: int = 1280,
    canvas_h: int = 800,
    grid_x: int = 320,
    grid_y: int = 130,
    pitch: int = 104,
) -> tuple[np.ndarray, GridCalibration, list[list[str]]]:
    """Render a realistic synthetic 5x6 Snowman Lottery board (runs in CI without local images)."""
    canvas = np.full((canvas_h, canvas_w, 3), (38, 30, 24), dtype=np.uint8)
    gap = int(round(pitch * 0.097))
    cell_sz = pitch - gap
    gt = [
        [".", "G/R", ".", "G/Y", "Y/Y", "."],
        ["Y/R", "R/Y", "G/G", "R/R", ".", "G/R"],
        [".", "G/G", "R/G", ".", "G/Y", "."],
        ["G/Y", ".", "Y/R", "G/R", "R/Y", "G/G"],
        [".", "G/G", ".", "G/Y", "Y/Y", "."],
    ]
    # BGR colors calibrated to real STALCRAFT lottery palette
    bg_bgr = {
        ".": (92, 46, 36),
        "G": (64, 61, 60),
        "R": (48, 42, 86),
        "Y": (36, 76, 102),
    }
    bd_bgr = {
        "G": (182, 178, 174),
        "R": (88, 76, 215),
        "Y": (48, 172, 232),
    }
    bezel_blue = (188, 104, 74)

    for r in range(5):
        for c in range(6):
            x0 = grid_x + c * pitch
            y0 = grid_y + r * pitch
            x1 = x0 + cell_sz
            y1 = y0 + cell_sz
            code = gt[r][c]
            bg_k = "." if code == "." else code[0]
            cv2.rectangle(canvas, (x0, y0), (x1, y1), bg_bgr[bg_k], -1)
            # Subtle realistic bottom glow
            for dy in range(cell_sz // 2, cell_sz):
                frac = (dy - cell_sz // 2) / max(1.0, float(cell_sz // 2))
                row_c = np.clip(np.array(bg_bgr[bg_k], dtype=np.float32) + frac * 18.0, 0, 255).astype(np.uint8)
                canvas[y0 + dy, x0 + 2 : x1 - 1] = row_c
            if code == ".":
                cv2.rectangle(canvas, (x0, y0), (x1, y1), bezel_blue, 2)
            else:
                bcol = bd_bgr[code[2]]
                # Draw dashed border along all 4 sides
                dash = 10
                for px in range(x0, x1, dash * 2):
                    cv2.line(canvas, (px, y0), (min(x1, px + dash), y0), bcol, 2)
                    cv2.line(canvas, (px, y1), (min(x1, px + dash), y1), bcol, 2)
                for py in range(y0, y1, dash * 2):
                    cv2.line(canvas, (x0, py), (x0, min(y1, py + dash)), bcol, 2)
                    cv2.line(canvas, (x1, py), (x1, min(y1, py + dash)), bcol, 2)

    cal = GridCalibration(
        x=grid_x,
        y=grid_y,
        w=5 * pitch + cell_sz,
        h=4 * pitch + cell_sz,
        gap_x_ratio=gap / float(pitch),
        gap_y_ratio=gap / float(pitch),
    )
    return canvas, cal, gt


class TestSyntheticRobustnessAndROI(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = CellClassifier()
        self.det = GridDetector(self.clf)

    def test_synthetic_gamma_contrast_night_light_and_roi_detection(self) -> None:
        """CI-safe test verifying ROI detection, screen_offset translation, and color filter robustness."""
        canvas, expected_cal, gt = _render_synthetic_lottery_board(
            canvas_w=1440, canvas_h=900, grid_x=420, grid_y=160, pitch=100
        )
        # Add distracting bright boxes outside the game window ROI
        for y in range(20, 860, 40):
            cv2.rectangle(canvas, (10, y), (300, y + 26), (210, 210, 210), 2)

        # 1. ROI detection with non-zero virtual screen offset (e.g., secondary monitor at x=1920)
        screen_off = (1920, 100)
        roi_screen = (1920 + 360, 100 + 110, 760, 620)
        cal_roi = self.det.detect_grid(canvas, screen_offset=screen_off, roi_rect=roi_screen)
        self.assertIsNotNone(cal_roi)
        self.assertAlmostEqual(cal_roi.x, expected_cal.x + screen_off[0], delta=4)
        self.assertAlmostEqual(cal_roi.y, expected_cal.y + screen_off[1], delta=4)
        self.assertAlmostEqual(cal_roi.w, expected_cal.w, delta=6)
        self.assertAlmostEqual(cal_roi.h, expected_cal.h, delta=6)

        # Convert back to image-local coordinates and classify all 30 cells
        cal_local = GridCalibration(
            x=cal_roi.x - screen_off[0],
            y=cal_roi.y - screen_off[1],
            w=cal_roi.w,
            h=cal_roi.h,
            gap_x_ratio=cal_roi.gap_x_ratio,
            gap_y_ratio=cal_roi.gap_y_ratio,
        )
        infos, valid = self.clf.classify_board(canvas, compute_cell_rects(cal_local))
        self.assertEqual(valid, 30)
        for r in range(5):
            for c in range(6):
                self.assertEqual(_obs_to_code(infos[r * 6 + c].observation), gt[r][c])

        # 2. ROI missing the board or too tiny returns None cleanly
        self.assertIsNone(self.det.detect_grid(canvas, screen_offset=(0, 0), roi_rect=(0, 0, 320, 800)))
        self.assertIsNone(self.det.detect_grid(canvas, screen_offset=(0, 0), roi_rect=(400, 150, 100, 100)))

        # 3. Full-screen detection (roi_rect=None) still works identically
        cal_full = self.det.detect_grid(canvas, roi_rect=None)
        self.assertIsNotNone(cal_full)
        self.assertAlmostEqual(cal_full.x, expected_cal.x, delta=4)
        self.assertAlmostEqual(cal_full.y, expected_cal.y, delta=4)

        # 4. Synthetic board under gamma/brightness/contrast/Night Light/Freestyle filters -> 30/30
        rects = compute_cell_rects(cal_local)
        filter_imgs: list[tuple[str, np.ndarray]] = []
        for g in (0.80, 1.20):
            lut = np.array([((i / 255.0) ** (1.0 / g)) * 255 for i in range(256)], dtype=np.uint8)
            filter_imgs.append((f"gamma={g}", cv2.LUT(canvas, lut)))
        for delta in (-20, 20):
            filter_imgs.append((f"bright={delta}", np.clip(canvas.astype(np.int16) + delta, 0, 255).astype(np.uint8)))
        for alpha in (0.80, 1.20):
            filter_imgs.append(
                (f"contrast={alpha}", np.clip((canvas.astype(np.float32) - 128.0) * alpha + 128.0, 0, 255).astype(np.uint8))
            )
        nl = canvas.astype(np.float32)
        nl[:, :, 0] *= 0.78
        nl[:, :, 1] *= 0.93
        filter_imgs.append(("night_light", np.clip(nl, 0, 255).astype(np.uint8)))
        cool = canvas.astype(np.float32)
        cool[:, :, 2] *= 0.88
        cool[:, :, 0] *= 1.08
        filter_imgs.append(("freestyle_cool", np.clip(cool, 0, 255).astype(np.uint8)))

        for label, vimg in filter_imgs:
            finfos, fvalid = self.clf.classify_board(vimg, rects)
            self.assertEqual(fvalid, 30, f"Synthetic {label} valid={fvalid}")
            for r in range(5):
                for c in range(6):
                    self.assertEqual(
                        _obs_to_code(finfos[r * 6 + c].observation),
                        gt[r][c],
                        f"Synthetic {label} mismatch at ({r+1},{c+1})",
                    )


class _FakeUser32:
    """Minimal passive user32 stub for deterministic WindowFinder unit tests."""

    def __init__(self, windows: list[dict], monitor_rect: tuple[int, int, int, int] = (0, 0, 1920, 1080)) -> None:
        self._windows = {w["hwnd"]: w for w in windows}
        self._order = [w["hwnd"] for w in windows]
        self._mon = monitor_rect

    def EnumWindows(self, cb, lparam):  # noqa: N802
        for hwnd in self._order:
            if not cb(hwnd, lparam):
                break
        return 1

    def IsWindowVisible(self, hwnd):  # noqa: N802
        return 1 if self._windows[hwnd].get("visible", True) else 0

    def IsIconic(self, hwnd):  # noqa: N802
        return 1 if self._windows[hwnd].get("minimized", False) else 0

    def GetWindowTextLengthW(self, hwnd):  # noqa: N802
        return len(self._windows[hwnd].get("title", ""))

    def GetWindowTextW(self, hwnd, buf, max_len):  # noqa: N802
        title = self._windows[hwnd].get("title", "")[: max(0, max_len - 1)]
        buf.value = title
        return len(title)

    def GetClientRect(self, hwnd, rect_ptr):  # noqa: N802
        _, _, w, h = self._windows[hwnd].get("client_rect", (0, 0, 0, 0))
        rect = rect_ptr._obj
        rect.left = 0
        rect.top = 0
        rect.right = w
        rect.bottom = h
        return 1

    def ClientToScreen(self, hwnd, pt_ptr):  # noqa: N802
        x, y, _, _ = self._windows[hwnd].get("client_rect", (0, 0, 0, 0))
        pt = pt_ptr._obj
        pt.x = x
        pt.y = y
        return 1

    def GetWindowRect(self, hwnd, rect_ptr):  # noqa: N802
        wx, wy, ww, wh = self._windows[hwnd].get(
            "window_rect", self._windows[hwnd].get("client_rect", (0, 0, 0, 0))
        )
        rect = rect_ptr._obj
        rect.left = wx
        rect.top = wy
        rect.right = wx + ww
        rect.bottom = wy + wh
        return 1

    def GetWindowLongW(self, hwnd, idx):  # noqa: N802
        if idx == GWL_STYLE:
            return self._windows[hwnd].get("style", WS_CAPTION | WS_THICKFRAME)
        if idx == GWL_EXSTYLE:
            return self._windows[hwnd].get("ex_style", 0)
        return 0

    def MonitorFromWindow(self, _hwnd, _flags):  # noqa: N802
        return 1

    def GetMonitorInfoW(self, _hmon, mi_ptr):  # noqa: N802
        mx, my, mw, mh = self._mon
        mi = mi_ptr._obj
        mi.rcMonitor.left = mx
        mi.rcMonitor.top = my
        mi.rcMonitor.right = mx + mw
        mi.rcMonitor.bottom = my + mh
        return 1

    def GetSystemMetrics(self, idx):  # noqa: N802
        return self._mon[2] if idx == 0 else self._mon[3]


class TestWindowFinder(unittest.TestCase):
    def test_ignores_own_windows_and_browsers_and_classifies_modes(self) -> None:
        fake = _FakeUser32(
            [
                {
                    "hwnd": 101,
                    "title": "Stalzone Snowman Solver v1.1.0 — Панель управления",
                    "client_rect": (100, 100, 1100, 760),
                    "style": WS_CAPTION,
                },
                {
                    "hwnd": 102,
                    "title": "Карта Зоны — STALZONE",
                    "client_rect": (200, 100, 900, 700),
                    "style": WS_POPUP,
                },
                {
                    "hwnd": 103,
                    "title": "STALZONE Wiki — Google Chrome",
                    "client_rect": (0, 0, 1920, 1040),
                    "style": WS_CAPTION,
                },
                {
                    "hwnd": 104,
                    "title": "STALZONE",
                    "client_rect": (0, 0, 1920, 1080),
                    "window_rect": (0, 0, 1920, 1080),
                    "style": WS_POPUP,
                    "ex_style": 0,
                },
            ]
        )
        wf = WindowFinder(user32_dll=fake)
        info = wf.find_game_window()
        self.assertIsNotNone(info)
        self.assertEqual(info.hwnd, 104)
        self.assertEqual(info.title, "STALZONE")
        self.assertEqual(info.client_rect, (0, 0, 1920, 1080))
        self.assertFalse(info.is_minimized)
        self.assertEqual(info.window_mode, "borderless")
        self.assertTrue(info.has_valid_client_area)

        # Fullscreen suspect (topmost popup covering entire monitor)
        fake_fs = _FakeUser32(
            [
                {
                    "hwnd": 201,
                    "title": "STALCRAFT: X",
                    "client_rect": (0, 0, 1920, 1080),
                    "window_rect": (0, 0, 1920, 1080),
                    "style": WS_POPUP,
                    "ex_style": WS_EX_TOPMOST,
                }
            ]
        )
        info_fs = WindowFinder(user32_dll=fake_fs).find_game_window()
        self.assertIsNotNone(info_fs)
        self.assertEqual(info_fs.window_mode, "fullscreen_suspect")

        # Windowed & minimized detection
        fake_win = _FakeUser32(
            [
                {
                    "hwnd": 301,
                    "title": "STALZONE",
                    "client_rect": (120, 80, 1280, 720),
                    "window_rect": (112, 50, 1296, 758),
                    "style": WS_CAPTION | WS_THICKFRAME,
                    "minimized": False,
                }
            ]
        )
        info_win = WindowFinder(user32_dll=fake_win).find_game_window()
        self.assertIsNotNone(info_win)
        self.assertEqual(info_win.window_mode, "windowed")

        fake_min = _FakeUser32(
            [
                {
                    "hwnd": 302,
                    "title": "STALZONE",
                    "client_rect": (120, 80, 1280, 720),
                    "style": WS_CAPTION,
                    "minimized": True,
                }
            ]
        )
        info_min = WindowFinder(user32_dll=fake_min).find_game_window()
        self.assertIsNotNone(info_min)
        self.assertTrue(info_min.is_minimized)
        self.assertEqual(info_min.client_rect, (0, 0, 0, 0))
        self.assertFalse(info_min.has_valid_client_area)

        # Returns None when only our own solver window exists
        fake_only_self = _FakeUser32(
            [{"hwnd": 401, "title": "Stalzone Snowman Solver", "client_rect": (0, 0, 800, 600)}]
        )
        self.assertIsNone(WindowFinder(user32_dll=fake_only_self).find_game_window())

    def test_relative_offset_and_window_move_translation(self) -> None:
        cal = GridCalibration(x=440, y=180, w=720, h=580, gap_x_ratio=0.097, gap_y_ratio=0.097)
        client1 = (120, 80, 1280, 720)
        self.assertTrue(WindowFinder.is_calibration_in_client(cal, client1))
        rel = compute_relative_grid_offset(cal, client1)
        self.assertEqual(rel, (320, 100))

        # Window moved to (400, 200) without resizing
        client2 = (400, 200, 1280, 720)
        moved = translate_grid_calibration(cal, rel, client2)
        self.assertEqual((moved.x, moved.y, moved.w, moved.h), (720, 300, 720, 580))

        # Window moved AND resized 1.5x
        client3 = (100, 50, 1920, 1080)
        scaled = translate_grid_calibration(cal, rel, client3, prev_client_size=(1280, 720))
        self.assertEqual((scaled.x, scaled.y, scaled.w, scaled.h), (580, 200, 1080, 870))

    def test_desktop_smoke_passive_query(self) -> None:
        """Smoke-test real Win32 EnumWindows on desktop: never raises, valid schema."""
        wf = WindowFinder()
        res = wf.find_game_window()
        if res is not None:
            self.assertIsInstance(res, GameWindowInfo)
            self.assertIn(res.window_mode, VALID_WINDOW_MODES)
            self.assertEqual(len(res.client_rect), 4)
            self.assertNotIn("snowman solver", res.title.lower())
            self.assertNotIn("карта зоны", res.title.lower())


if __name__ == "__main__":
    unittest.main()

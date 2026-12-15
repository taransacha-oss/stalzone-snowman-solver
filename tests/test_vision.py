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


if __name__ == "__main__":
    unittest.main()

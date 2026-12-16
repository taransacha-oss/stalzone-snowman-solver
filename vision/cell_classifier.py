"""HSV + ridge-snapping cell classifier for the 5x6 Snowman Lottery.

Empirically calibrated on real STALCRAFT / Stalzone screenshots:
- Background is sampled strictly from 3 safe inner corners (TL, TR, BL, 11-23% inset)
  so bright item icons in the center (gold coins, mandarins, energy drinks) and the
  white count badge in the bottom-right corner never cause false readings.
- Dashed borders are sampled via per-edge bright-ridge auto-snapping within ±4px of
  each nominal edge, making classification immune to ±4px calibration drift and
  achieving clean separation even on Yellow-bg + Red-border or Red-bg + Gray-border cells.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from solver.models import CellObservation, Rarity


@dataclass
class CellDebugInfo:
    """Detailed CV measurements for one cell (used by CV Debugger & tests)."""

    observation: CellObservation
    bg_hsv: tuple[float, float, float]
    border_counts: tuple[int, int, int]  # (n_yellow, n_red, n_gray) along bright ridge
    border_mean_v: float
    corner_spread: float
    valid_lottery_cell: bool


class CellClassifier:
    """Classifies each 5x6 lottery cell into Unopened or Opened(bg, border)."""

    @staticmethod
    def _hue_dist(h1: float, h2: float) -> float:
        d = abs(h1 - h2)
        return min(d, 180.0 - d)

    def classify_cell(
        self,
        hsv_img: np.ndarray,
        cx0: int,
        cy0: int,
        cx1: int,
        cy1: int,
    ) -> CellDebugInfo:
        """Classify a single cell located at `(cx0, cy0, cx1, cy1)` in `hsv_img`."""
        img_h, img_w = hsv_img.shape[:2]
        if img_w < 16 or img_h < 16:
            return CellDebugInfo(
                observation=CellObservation(opened=False, occluded=True, confidence=0.0),
                bg_hsv=(0.0, 0.0, 0.0),
                border_counts=(0, 0, 0),
                border_mean_v=0.0,
                corner_spread=999.0,
                valid_lottery_cell=False,
            )

        nom_w = int(cx1) - int(cx0)
        nom_h = int(cy1) - int(cy0)
        x0 = max(0, min(img_w - 2, int(cx0)))
        y0 = max(0, min(img_h - 2, int(cy0)))
        x1 = max(x0 + 2, min(img_w, int(cx1)))
        y1 = max(y0 + 2, min(img_h, int(cy1)))
        cw = x1 - x0
        ch = y1 - y0

        # Reject tiny cells or cells significantly clipped (>20%) outside the image bounds
        if (
            cw < 16
            or ch < 16
            or nom_w <= 0
            or nom_h <= 0
            or cw < int(nom_w * 0.80)
            or ch < int(nom_h * 0.80)
        ):
            return CellDebugInfo(
                observation=CellObservation(opened=False, occluded=True, confidence=0.0),
                bg_hsv=(0.0, 0.0, 0.0),
                border_counts=(0, 0, 0),
                border_mean_v=0.0,
                corner_spread=999.0,
                valid_lottery_cell=False,
            )

        cell_hsv = hsv_img[y0:y1, x0:x1]

        # 1. Sample 3 safe inner corners: TL, TR, BL (avoid center item icon & BR white badge)
        p1, p2 = max(2, int(cw * 0.10)), max(5, int(cw * 0.23))
        q1, q2 = max(2, int(ch * 0.10)), max(5, int(ch * 0.23))
        if p2 >= cw // 2 or q2 >= ch // 2 or p2 <= p1 or q2 <= q1:
            p1, p2 = max(1, cw // 8), max(2, cw // 4)
            q1, q2 = max(1, ch // 8), max(2, ch // 4)

        c_tl = cell_hsv[q1:q2, p1:p2].reshape(-1, 3)
        c_tr = cell_hsv[q1:q2, cw - p2 : cw - p1].reshape(-1, 3)
        c_bl = cell_hsv[ch - q2 : ch - q1, p1:p2].reshape(-1, 3)
        corners = np.concatenate([c_tl, c_tr, c_bl], axis=0)

        bg_h = float(np.median(corners[:, 0]))
        bg_s = float(np.median(corners[:, 1]))
        bg_v = float(np.median(corners[:, 2]))

        # Check geometric consistency across the 3 corners (detects partial tooltip / cursor occlusion).
        # Real tiles have a natural bottom-glow gradient (BL_v > TL_v by up to ~73),
        # while TL and TR are horizontally symmetric (|TL - TR| <= ~18 in S and V).
        med_tl = np.median(c_tl, axis=0)
        med_tr = np.median(c_tr, axis=0)
        med_bl = np.median(c_bl, axis=0)

        lr_spread = max(abs(float(med_tl[1] - med_tr[1])), abs(float(med_tl[2] - med_tr[2])))
        tb_s_spread = max(abs(float(med_tl[1] - med_bl[1])), abs(float(med_tr[1] - med_bl[1])))
        # Also compute HSV chroma (S * V / 255) spread: darkening or raising contrast inflates
        # raw S inversely with V on real tiles even while chroma stays nearly uniform, whereas
        # slate-gray tooltip occlusion creates a genuine drop in both min(S) and chroma.
        c_tl_chr = float(med_tl[1]) * float(med_tl[2]) / 255.0
        c_tr_chr = float(med_tr[1]) * float(med_tr[2]) / 255.0
        c_bl_chr = float(med_bl[1]) * float(med_bl[2]) / 255.0
        tb_c_spread = max(abs(c_tl_chr - c_bl_chr), abs(c_tr_chr - c_bl_chr))
        meds_s = [float(med_tl[1]), float(med_tr[1]), float(med_bl[1])]
        meds_v = [float(med_tl[2]), float(med_tr[2]), float(med_bl[2])]
        min_corner_s = min(meds_s)
        spread = max(max(meds_s) - min_corner_s, max(meds_v) - min(meds_v))

        hue_disagree = False
        corner_meds = (med_tl, med_tr, med_bl)
        for i in range(3):
            for j in range(i + 1, 3):
                if float(corner_meds[i][1]) >= 55.0 and float(corner_meds[j][1]) >= 55.0:
                    if self._hue_dist(float(corner_meds[i][0]), float(corner_meds[j][0])) > 28.0:
                        hue_disagree = True
                        break

        tb_s_occluded = tb_s_spread > 68.0 and (min_corner_s < 85.0 or tb_c_spread > 28.0)
        if lr_spread > 50.0 or tb_s_occluded or hue_disagree:
            return CellDebugInfo(
                observation=CellObservation(opened=False, occluded=True, confidence=0.12),
                bg_hsv=(bg_h, bg_s, bg_v),
                border_counts=(0, 0, 0),
                border_mean_v=0.0,
                corner_spread=spread,
                valid_lottery_cell=False,
            )

        # Classify background: Unopened Blue vs Opened (Yellow / Red / Gray) vs Occluded/Invalid
        looks_unopened_blue = 104.0 <= bg_h <= 138.0 and (
            (bg_s >= 72.0 and 20.0 <= bg_v <= 185.0)
            or (bg_s >= 52.0 and 95.0 <= bg_v <= 205.0)  # White-alpha hovered unopened tile
        )
        if looks_unopened_blue:
            # Verify the characteristic brighter blue bezel around real unopened lottery tiles
            # (prevents false positives on flat dark-blue backgrounds such as the Rules screen).
            bezel_v, bezel_h, bezel_s = self._measure_unopened_bezel(hsv_img, x0, y0, x1, y1, cw, ch)
            min_bezel_delta = 12.0 if bg_v >= 100.0 else 15.0
            min_bezel_s = 60.0 if bg_v >= 100.0 else 74.0
            has_blue_bezel = (
                (bezel_v - bg_v) >= min_bezel_delta
                and 102.0 <= bezel_h <= 140.0
                and bezel_s >= min_bezel_s
            )
            if has_blue_bezel or bg_s >= 88.0:
                conf = 0.95 if (has_blue_bezel and lr_spread < 28.0) else (0.76 if has_blue_bezel else 0.15)
                return CellDebugInfo(
                    observation=CellObservation(
                        opened=False,
                        bg=Rarity.UNKNOWN,
                        border=Rarity.UNKNOWN,
                        confidence=conf,
                        occluded=(not has_blue_bezel),
                    ),
                    bg_hsv=(bg_h, bg_s, bg_v),
                    border_counts=(0, 0, 0),
                    border_mean_v=bezel_v,
                    corner_spread=spread,
                    valid_lottery_cell=has_blue_bezel,
                )
            # Moderate cool saturation (72 <= S < 88) without a blue bezel can be a dark/cool-filtered
            # opened GRAY tile (e.g. -25 brightness or NVIDIA Freestyle cool tint); fall through to
            # dashed-border verification which rejects flat non-lottery UI cleanly.

        bg_rarity: Rarity | None = None
        if 8.5 <= bg_h <= 32.0 and bg_s >= 84.0 and 30.0 <= bg_v <= 232.0:
            bg_rarity = Rarity.YELLOW
        elif (bg_h <= 8.5 or bg_h >= 156.0) and bg_s >= 56.0 and 24.0 <= bg_v <= 215.0:
            bg_rarity = Rarity.RED
        elif bg_s < 84.0 and 18.0 <= bg_v <= 185.0:
            bg_rarity = Rarity.GRAY

        if bg_rarity is None:
            return CellDebugInfo(
                observation=CellObservation(opened=False, occluded=True, confidence=0.1),
                bg_hsv=(bg_h, bg_s, bg_v),
                border_counts=(0, 0, 0),
                border_mean_v=0.0,
                corner_spread=spread,
                valid_lottery_cell=False,
            )

        # 2. Sample dashed border via bright-ridge auto-snap around each of the 4 edges
        border_rarity, bd_counts, bd_mean_v, bd_conf, bright_sides = self._classify_dashed_border(
            hsv_img, x0, y0, x1, y1, cw, ch
        )

        if border_rarity == Rarity.UNKNOWN or bd_mean_v < 78.0 or bright_sides < 3:
            # Looks like an opened background color, but lacks the crisp dashed border
            # (could be non-lottery UI, tooltip, or mid-animation fade-in)
            return CellDebugInfo(
                observation=CellObservation(
                    opened=True,
                    bg=bg_rarity,
                    border=Rarity.UNKNOWN,
                    confidence=0.2,
                    occluded=True,
                ),
                bg_hsv=(bg_h, bg_s, bg_v),
                border_counts=bd_counts,
                border_mean_v=bd_mean_v,
                corner_spread=spread,
                valid_lottery_cell=False,
            )

        conf = min(0.98, bd_conf * (0.96 if lr_spread < 28.0 else 0.80))
        return CellDebugInfo(
            observation=CellObservation(
                opened=True,
                bg=bg_rarity,
                border=border_rarity,
                confidence=conf,
                occluded=False,
            ),
            bg_hsv=(bg_h, bg_s, bg_v),
            border_counts=bd_counts,
            border_mean_v=bd_mean_v,
            corner_spread=spread,
            valid_lottery_cell=True,
        )

    def _measure_unopened_bezel(
        self,
        hsv_img: np.ndarray,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        cw: int,
        ch: int,
    ) -> tuple[float, float, float]:
        """Measure median (V, H, S) of the bright outer blue bezel on an unopened tile."""
        img_h, img_w = hsv_img.shape[:2]
        strip_w = 1 if min(cw, ch) < 68 else 2
        search = max(2, min(5, int(round(min(cw, ch) * 0.042))))
        trim_x = max(4, int(cw * 0.16))
        trim_y = max(4, int(ch * 0.16))
        strips: list[np.ndarray] = []

        xa, xb = x0 + trim_x, x1 - trim_x
        if xb > xa + 4:
            by1, _ = self._find_bright_row(hsv_img, y0, search, xa, xb, img_h, strip_w)
            if by1 is not None:
                strips.append(hsv_img[by1 : min(img_h, by1 + strip_w), xa:xb].reshape(-1, 3))
            by2, _ = self._find_bright_row(hsv_img, y1 - strip_w, search, xa, xb, img_h, strip_w)
            if by2 is not None:
                strips.append(hsv_img[by2 : min(img_h, by2 + strip_w), xa:xb].reshape(-1, 3))

        ya, yb = y0 + trim_y, y1 - trim_y
        if yb > ya + 4:
            bx1, _ = self._find_bright_col(hsv_img, x0, search, ya, yb, img_w, strip_w)
            if bx1 is not None:
                strips.append(hsv_img[ya:yb, bx1 : min(img_w, bx1 + strip_w)].reshape(-1, 3))
            bx2, _ = self._find_bright_col(hsv_img, x1 - strip_w, search, ya, yb, img_w, strip_w)
            if bx2 is not None:
                strips.append(hsv_img[ya:yb, bx2 : min(img_w, bx2 + strip_w)].reshape(-1, 3))

        if not strips:
            return 0.0, 0.0, 0.0
        px = np.concatenate(strips, axis=0)
        return float(np.median(px[:, 2])), float(np.median(px[:, 0])), float(np.median(px[:, 1]))

    def _classify_dashed_border(
        self,
        hsv_img: np.ndarray,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        cw: int,
        ch: int,
    ) -> tuple[Rarity, tuple[int, int, int], float, float, int]:
        """Auto-snap onto the bright dashed border ridge on all 4 sides and classify."""
        img_h, img_w = hsv_img.shape[:2]
        strip_w = 1 if min(cw, ch) < 68 else 2
        search = max(2, min(5, int(round(min(cw, ch) * 0.042))))
        trim_x = max(4, int(cw * 0.14))
        trim_y = max(4, int(ch * 0.14))

        ridge_strips: list[np.ndarray] = []
        peak_vs: list[float] = []

        # Top edge around y0 & Bottom edge around y1 - strip_w
        xa, xb = x0 + trim_x, x1 - trim_x
        if xb > xa + 4:
            best_y, best_v = self._find_bright_row(hsv_img, y0, search, xa, xb, img_h, strip_w)
            if best_y is not None:
                y_end = min(img_h, best_y + strip_w)
                ridge_strips.append(hsv_img[best_y:y_end, xa:xb].reshape(-1, 3))
                peak_vs.append(best_v)

            best_y2, best_v2 = self._find_bright_row(
                hsv_img, y1 - strip_w, search, xa, xb, img_h, strip_w
            )
            if best_y2 is not None:
                y_end2 = min(img_h, best_y2 + strip_w)
                ridge_strips.append(hsv_img[best_y2:y_end2, xa:xb].reshape(-1, 3))
                peak_vs.append(best_v2)

        # Left edge around x0 & Right edge around x1 - strip_w
        ya, yb = y0 + trim_y, y1 - trim_y
        if yb > ya + 4:
            best_x, best_vx = self._find_bright_col(hsv_img, x0, search, ya, yb, img_w, strip_w)
            if best_x is not None:
                x_end = min(img_w, best_x + strip_w)
                ridge_strips.append(hsv_img[ya:yb, best_x:x_end].reshape(-1, 3))
                peak_vs.append(best_vx)

            best_x2, best_vx2 = self._find_bright_col(
                hsv_img, x1 - strip_w, search, ya, yb, img_w, strip_w
            )
            if best_x2 is not None:
                x_end2 = min(img_w, best_x2 + strip_w)
                ridge_strips.append(hsv_img[ya:yb, best_x2:x_end2].reshape(-1, 3))
                peak_vs.append(best_vx2)

        if not ridge_strips:
            return Rarity.UNKNOWN, (0, 0, 0), 0.0, 0.0, 0

        px = np.concatenate(ridge_strips, axis=0)
        mean_v = float(np.mean(peak_vs)) if peak_vs else 0.0
        bright_sides = sum(1 for pv in peak_vs if pv >= 74.0)

        h = px[:, 0]
        s = px[:, 1]
        v = px[:, 2]

        # Isolate crisp bright dash pixels (top 40% of ridge V, >= 86) so dimmer gaps between
        # dashes never outvote the dashes under dark gamma, JPEG, or cool/warm color filters.
        v_floor = max(86.0, float(np.percentile(v, 60)))

        # Count crisp dash pixels in each of the 3 rarity colors:
        # - Warm Night Light shifts neutral gray dashes into H=11..21 with S~52..78 while pushing
        #   true yellow dashes to S~180+. Requiring S>=84 in H=10..21 and S>=60 in golden H=22..36
        #   preserves 100% separation under both warm Night Light and cool Freestyle filters.
        is_yellow = (
            (((h >= 10) & (h <= 21) & (s >= 84)) | ((h >= 22) & (h <= 36) & (s >= 60)))
            & (v >= v_floor)
        )
        is_red = ((h <= 9) | (h >= 156)) & (s >= 64) & (v >= v_floor)
        is_gray = (
            ((s < 64) | ((h >= 11) & (h <= 21) & (s < 80)))
            & (~is_yellow)
            & (~is_red)
            & (v >= v_floor)
        )

        n_yellow = int(np.count_nonzero(is_yellow))
        n_red = int(np.count_nonzero(is_red))
        n_gray = int(np.count_nonzero(is_gray))

        total_matched = n_yellow + n_red + n_gray
        if total_matched < max(8, int(len(px) * 0.10)):
            return Rarity.UNKNOWN, (n_yellow, n_red, n_gray), mean_v, 0.0, bright_sides

        counts = [(n_yellow, Rarity.YELLOW), (n_red, Rarity.RED), (n_gray, Rarity.GRAY)]
        counts.sort(key=lambda t: t[0], reverse=True)
        winner_cnt, winner_rarity = counts[0]
        second_cnt = counts[1][0]

        # Purity ratio gives clean confidence
        purity = winner_cnt / max(1, total_matched)
        margin = (winner_cnt - second_cnt) / max(1, total_matched)
        conf = min(0.99, 0.5 * purity + 0.5 * margin)
        return winner_rarity, (n_yellow, n_red, n_gray), mean_v, conf, bright_sides

    @staticmethod
    def _find_bright_row(
        hsv_img: np.ndarray,
        y_nom: int,
        search: int,
        xa: int,
        xb: int,
        img_h: int,
        strip_w: int = 2,
    ) -> tuple[int | None, float]:
        lo = max(0, y_nom - search)
        hi = min(img_h - strip_w, y_nom + search)
        if hi < lo:
            return None, -1.0
        row_means = hsv_img[lo : hi + strip_w, xa:xb, 2].mean(axis=1)
        if strip_w == 1:
            idx = int(np.argmax(row_means))
            return lo + idx, float(row_means[idx])
        pair_means = 0.5 * (row_means[:-1] + row_means[1:])
        idx = int(np.argmax(pair_means))
        return lo + idx, float(pair_means[idx])

    @staticmethod
    def _find_bright_col(
        hsv_img: np.ndarray,
        x_nom: int,
        search: int,
        ya: int,
        yb: int,
        img_w: int,
        strip_w: int = 2,
    ) -> tuple[int | None, float]:
        lo = max(0, x_nom - search)
        hi = min(img_w - strip_w, x_nom + search)
        if hi < lo:
            return None, -1.0
        col_means = hsv_img[ya:yb, lo : hi + strip_w, 2].mean(axis=0)
        if strip_w == 1:
            idx = int(np.argmax(col_means))
            return lo + idx, float(col_means[idx])
        pair_means = 0.5 * (col_means[:-1] + col_means[1:])
        idx = int(np.argmax(pair_means))
        return lo + idx, float(pair_means[idx])

    def classify_board(
        self,
        bgr_img: np.ndarray,
        cell_rects: list[tuple[int, int, int, int]],
    ) -> tuple[list[CellDebugInfo], int]:
        """Classify all 30 cells in `bgr_img`. Returns (debug_infos, valid_cell_count)."""
        if bgr_img is None or bgr_img.size == 0 or bgr_img.ndim != 3:
            empty = CellDebugInfo(
                observation=CellObservation(opened=False, occluded=True, confidence=0.0),
                bg_hsv=(0.0, 0.0, 0.0),
                border_counts=(0, 0, 0),
                border_mean_v=0.0,
                corner_spread=999.0,
                valid_lottery_cell=False,
            )
            return [empty for _ in cell_rects], 0
        hsv = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2HSV)
        infos: list[CellDebugInfo] = []
        valid_count = 0
        for cx0, cy0, cx1, cy1 in cell_rects:
            info = self.classify_cell(hsv, cx0, cy0, cx1, cy1)
            infos.append(info)
            if info.valid_lottery_cell:
                valid_count += 1
        return infos, valid_count

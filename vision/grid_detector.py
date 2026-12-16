"""5x6 lottery grid locator, cell geometry math, and UI presence/mode detector."""

from __future__ import annotations

import cv2
import numpy as np

from config import GridCalibration
from solver.models import COLS, ROWS
from vision.cell_classifier import CellClassifier

DEFAULT_GAP_RATIO = 0.097  # gap / pitch measured from real STALCRAFT screenshots (12/124)


def compute_cell_rects(
    cal: GridCalibration,
    origin_x: int = 0,
    origin_y: int = 0,
) -> list[tuple[int, int, int, int]]:
    """Compute exact 30 `(x0, y0, x1, y1)` rects for a 5x6 grid.

    If `origin_x, origin_y` are `(0, 0)`, coordinates are in screen space.
    Pass `(crop_x0, crop_y0)` to convert to crop-local image coordinates.
    """
    gx = max(0.0, min(0.45, float(cal.gap_x_ratio)))
    gy = max(0.0, min(0.45, float(cal.gap_y_ratio)))
    pitch_x = cal.w / (COLS - gx)
    pitch_y = cal.h / (ROWS - gy)
    cell_w = pitch_x * (1.0 - gx)
    cell_h = pitch_y * (1.0 - gy)

    rects: list[tuple[int, int, int, int]] = []
    for r in range(ROWS):
        y_start = cal.y - origin_y + r * pitch_y
        cy0 = int(round(y_start))
        cy1 = int(round(y_start + cell_h))
        for c in range(COLS):
            x_start = cal.x - origin_x + c * pitch_x
            cx0 = int(round(x_start))
            cx1 = int(round(x_start + cell_w))
            rects.append((cx0, cy0, cx1, cy1))
    return rects


class GridDetector:
    """Automatic 5x6 lottery grid detector using periodic comb correlation + color verification."""

    def __init__(self, classifier: CellClassifier | None = None) -> None:
        self.classifier = classifier or CellClassifier()

    @staticmethod
    def _top_peaks_1d(resp: np.ndarray, k: int, min_dist: int) -> list[int]:
        """Extract up to `k` non-overlapping local maximum indices from a 1D score array."""
        n = len(resp)
        if n == 0:
            return []
        if n == 1:
            return [0]
        work = resp.copy()
        peaks: list[int] = []
        radius = max(1, int(min_dist))
        for _ in range(k):
            idx = int(np.argmax(work))
            if not np.isfinite(work[idx]) or work[idx] <= 0.0:
                break
            peaks.append(idx)
            lo = max(0, idx - radius)
            hi = min(n, idx + radius + 1)
            work[lo:hi] = -1e12
        return peaks

    @staticmethod
    def _comb_response_1d(
        profile: np.ndarray,
        max_start: int,
        edge_offsets: list[int],
        mid_offsets: list[int],
    ) -> np.ndarray:
        """Zero-mean periodic edge-comb correlation using fast zero-copy contiguous slices."""
        n = len(profile)
        length = max_start + 1
        resp = np.zeros(length, dtype=np.float32)
        for off in edge_offsets:
            if off + length <= n:
                resp += profile[off : off + length]
            else:
                valid = max(0, n - off)
                if valid > 0:
                    resp[:valid] += profile[off : off + valid]
                if valid < length:
                    resp[valid:] += profile[n - 1]
        neg_w = float(len(edge_offsets)) / float(max(1, len(mid_offsets)))
        for mid in mid_offsets:
            if mid + length <= n:
                resp -= neg_w * profile[mid : mid + length]
            else:
                valid = max(0, n - mid)
                if valid > 0:
                    resp[:valid] -= neg_w * profile[mid : mid + valid]
                if valid < length:
                    resp[valid:] -= neg_w * profile[n - 1]
        return resp

    @staticmethod
    def _rect_mean_from_integral(
        integral: np.ndarray,
        x0: int,
        y0: int,
        w: int,
        h: int,
    ) -> float:
        """O(1) rectangle mean from a cv2.integral image."""
        if w <= 0 or h <= 0:
            return 0.0
        x1 = x0 + w
        y1 = y0 + h
        total = (
            float(integral[y1, x1])
            - float(integral[y0, x1])
            - float(integral[y1, x0])
            + float(integral[y0, x0])
        )
        return total / float(w * h)

    def detect_grid(
        self,
        bgr_img: np.ndarray,
        screen_offset: tuple[int, int] = (0, 0),
        roi_rect: tuple[int, int, int, int] | None = None,
    ) -> GridCalibration | None:
        """Locate the 5x6 Snowman Lottery grid in `bgr_img`.

        Works on full screenshots (1080p/1440p/4K/ultrawide), small windows, letterboxed
        frames, and tightly cropped lottery windows.
        When `roi_rect=(x, y, w, h)` (in the same screen coordinate space as `screen_offset`,
        e.g. `GameWindowInfo.client_rect`) is supplied, detection crops to that ROI for
        faster, distraction-free localization while returning screen-space coordinates.
        Returns a `GridCalibration` in screen coordinates if found (>=22 valid cells), else None.
        """
        if bgr_img is None or bgr_img.ndim != 3 or bgr_img.shape[2] < 3:
            return None
        img_h, img_w = bgr_img.shape[:2]
        if img_w < 160 or img_h < 130:
            return None

        ox, oy = int(screen_offset[0]), int(screen_offset[1])
        if roi_rect is not None:
            rx, ry, rw, rh = (int(roi_rect[0]), int(roi_rect[1]), int(roi_rect[2]), int(roi_rect[3]))
            if rw < 160 or rh < 130:
                return None
            lx0 = max(0, rx - ox)
            ly0 = max(0, ry - oy)
            lx1 = min(img_w, rx + rw - ox)
            ly1 = min(img_h, ry + rh - oy)
            if (lx1 - lx0) < 160 or (ly1 - ly0) < 130:
                return None
            bgr_img = bgr_img[ly0:ly1, lx0:lx1]
            ox += lx0
            oy += ly0
            img_h, img_w = bgr_img.shape[:2]

        # Downscale for fast multi-scale comb-filter sweep (~720px max dim preserves 1080p/4K grids)
        scale = min(1.0, 720.0 / max(img_w, img_h))
        sw_t = max(1, int(round(img_w * scale)))
        sh_t = max(1, int(round(img_h * scale)))
        small = (
            bgr_img
            if scale >= 0.999
            else cv2.resize(bgr_img, (sw_t, sh_t), interpolation=cv2.INTER_AREA)
        )
        sh, sw = small.shape[:2]
        scale_x = sw / float(img_w)
        scale_y = sh / float(img_h)

        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        gray_smooth = cv2.GaussianBlur(gray, (3, 3), 0.7)
        gx_raw = np.abs(cv2.Sobel(gray_smooth, cv2.CV_32F, 1, 0, ksize=3))
        gy_raw = np.abs(cv2.Sobel(gray_smooth, cv2.CV_32F, 0, 1, ksize=3))

        # Suppress isotropic texture/noise while preserving crisp straight horizontal/vertical borders
        gx = np.maximum(0.0, gx_raw - 0.55 * gy_raw)
        gy = np.maximum(0.0, gy_raw - 0.55 * gx_raw)

        # Suppress extreme single-pixel spikes for cleaner periodic correlation
        gx_cap = float(np.percentile(gx, 98.5))
        gy_cap = float(np.percentile(gy, 98.5))
        if gx_cap > 0.0:
            gx = np.minimum(gx, gx_cap)
        if gy_cap > 0.0:
            gy = np.minimum(gy, gy_cap)

        # Mask pixels that look like valid lottery tile interiors.
        # Chromatic lottery colors (unopened blue, yellow, red) get full weight 1.0, while generic
        # slate-gray gets weight 0.45 so gray/white UI tables never outrank a real lottery grid.
        hsv_small = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        h_s, s_s, v_s = hsv_small[:, :, 0], hsv_small[:, :, 1], hsv_small[:, :, 2]
        chromatic_mask = (
            ((h_s >= 102) & (h_s <= 140) & (s_s >= 56) & (v_s >= 20) & (v_s <= 195))
            | ((h_s >= 8) & (h_s <= 32) & (s_s >= 82) & (v_s >= 30) & (v_s <= 232))
            | (((h_s <= 10) | (h_s >= 156)) & (s_s >= 54) & (v_s >= 24) & (v_s <= 215))
        )
        gray_tile_mask = (s_s < 84) & (v_s >= 18) & (v_s <= 185) & (~chromatic_mask)
        valid_tile_mask = (chromatic_mask | gray_tile_mask).astype(np.float32)
        weighted_tile_mask = chromatic_mask.astype(np.float32) + 0.45 * gray_tile_mask.astype(np.float32)

        # Dilate tile mask so Sobel edges right on tile borders survive while non-lottery UI clutter is damped
        dil_kernel = np.ones((7, 7), dtype=np.uint8)
        tile_dil = cv2.dilate(weighted_tile_mask, dil_kernel)
        gx_m = gx * (0.10 + 0.90 * tile_dil)
        gy_m = gy * (0.10 + 0.90 * tile_dil)

        # Prefix sums for O(1)-per-pixel slice means along x and y
        gx_col_cum = np.zeros((sh + 1, sw), dtype=np.float32)
        np.cumsum(gx_m, axis=0, out=gx_col_cum[1:])
        gy_row_cum = np.zeros((sh, sw + 1), dtype=np.float32)
        np.cumsum(gy_m, axis=1, out=gy_row_cum[:, 1:])

        tile_int = cv2.integral(valid_tile_mask)
        chrom_int = cv2.integral(chromatic_mask.astype(np.float32))

        # Candidate pitch range: supports small windowed grids up to tight 0-margin crops
        r_gap = DEFAULT_GAP_RATIO
        min_pitch = max(14.0, 22.0 * min(scale_x, scale_y))
        max_pitch = min(sw / (COLS - r_gap), sh / (ROWS - r_gap))
        if max_pitch < min_pitch:
            return None

        pitches: list[float] = []
        p = min_pitch
        while p < max_pitch:
            pitches.append(p)
            p *= 1.035
        pitches.append(max_pitch)

        # Precompute overlapping horizontal-band edge profiles so grids on left, center, or right
        # of widescreen / cluttered frames all stand out cleanly.
        y_profs = [gy_row_cum[:, sw] / float(sw)]
        if sw >= 180:
            band_w = max(40, int(sw * 0.36))
            for frac in (0.0, 0.22, 0.42, 0.64):
                x_lo = min(sw - band_w, int(round(sw * frac)))
                y_profs.append((gy_row_cum[:, x_lo + band_w] - gy_row_cum[:, x_lo]) / float(band_w))

        raw_candidates: list[tuple[float, float, float, float]] = []  # (score, x0, y0, pitch)

        for pitch in pitches:
            grid_w = min(sw, int(round(pitch * (COLS - r_gap))))
            grid_h = min(sh, int(round(pitch * (ROWS - r_gap))))
            max_y0 = sh - grid_h
            max_x0 = sw - grid_w
            if max_x0 < 0 or max_y0 < 0 or grid_w < 60 or grid_h < 50:
                continue

            col_offsets: list[int] = []
            col_mids: list[int] = []
            for k in range(COLS):
                col_offsets.append(int(round(k * pitch)))
                col_offsets.append(min(grid_w - 1, int(round((k + 1.0 - r_gap) * pitch))))
                col_mids.append(min(grid_w - 1, int(round((k + 0.30) * pitch))))
                col_mids.append(min(grid_w - 1, int(round((k + 0.62) * pitch))))

            row_offsets: list[int] = []
            row_mids: list[int] = []
            for k in range(ROWS):
                row_offsets.append(int(round(k * pitch)))
                row_offsets.append(min(grid_h - 1, int(round((k + 1.0 - r_gap) * pitch))))
                row_mids.append(min(grid_h - 1, int(round((k + 0.30) * pitch))))
                row_mids.append(min(grid_h - 1, int(round((k + 0.62) * pitch))))

            # Evaluate comb response across each horizontal zone and merge top y0 peaks
            y_resp_best = np.maximum.reduce(
                [self._comb_response_1d(yp, max_y0, row_offsets, row_mids) for yp in y_profs]
            )
            top_y0s = self._top_peaks_1d(y_resp_best, k=3, min_dist=max(6, int(pitch * 0.6)))
            if not top_y0s:
                continue

            inv_gh = 1.0 / float(grid_h)
            inv_gw = 1.0 / float(grid_w)
            y_refine_rad = max(3, int(round(pitch * 0.35)))
            for cand_y0 in top_y0s:
                x_prof = (gx_col_cum[cand_y0 + grid_h] - gx_col_cum[cand_y0]) * inv_gh
                x_resp = self._comb_response_1d(x_prof, max_x0, col_offsets, col_mids)
                top_x0s = self._top_peaks_1d(x_resp, k=3, min_dist=max(6, int(pitch * 0.6)))
                for cand_x0 in top_x0s:
                    tile_frac = self._rect_mean_from_integral(
                        tile_int, cand_x0, cand_y0, grid_w, grid_h
                    )
                    if tile_frac < 0.34:
                        continue

                    # Re-align y0 locally around cand_y0 inside [cand_x0 : cand_x0 + grid_w]
                    # (restricting to ±0.35*pitch prevents a bright footer/header from hijacking y0 by ±1 row!)
                    y_prof_local = (gy_row_cum[:, cand_x0 + grid_w] - gy_row_cum[:, cand_x0]) * inv_gw
                    y_resp_loc = self._comb_response_1d(y_prof_local, max_y0, row_offsets, row_mids)
                    lo_y = max(0, cand_y0 - y_refine_rad)
                    hi_y = min(max_y0, cand_y0 + y_refine_rad)
                    best_y0 = lo_y + int(np.argmax(y_resp_loc[lo_y : hi_y + 1]))
                    best_y_score = float(y_resp_loc[best_y0])
                    best_x_score = float(x_resp[cand_x0])
                    if best_y_score <= 0.0 or best_x_score <= 0.0:
                        continue

                    tile_frac = self._rect_mean_from_integral(
                        tile_int, cand_x0, best_y0, grid_w, grid_h
                    )
                    if tile_frac < 0.36:
                        continue

                    chrom_frac = self._rect_mean_from_integral(
                        chrom_int, cand_x0, best_y0, grid_w, grid_h
                    )
                    if chrom_frac < 0.04:
                        continue

                    total_score = (best_x_score + best_y_score) * (0.35 + tile_frac + 0.6 * chrom_frac)
                    raw_candidates.append(
                        (
                            total_score,
                            cand_x0 / scale_x,
                            best_y0 / scale_y,
                            pitch / scale_x,
                        )
                    )

        if not raw_candidates:
            return None

        raw_candidates.sort(key=lambda t: t[0], reverse=True)

        # NMS deduplication with horizontal-zone quota so noisy HUD clutter on one side
        # cannot crowd out the real lottery grid elsewhere on screen.
        deduped: list[tuple[float, float, float, float]] = []
        zone_counts = [0, 0, 0]
        for cand in raw_candidates:
            _, cx0, cy0, cp = cand
            center_x = cx0 + 0.5 * cp * (COLS - r_gap)
            zone = min(2, max(0, int(3.0 * center_x / max(1.0, float(img_w)))))
            if zone_counts[zone] >= 4:
                continue
            is_dup = False
            for _, kx0, ky0, kp in deduped:
                if (
                    abs(cx0 - kx0) < 0.35 * max(cp, kp)
                    and abs(cy0 - ky0) < 0.35 * max(cp, kp)
                    and abs(cp - kp) < 0.12 * max(cp, kp)
                ):
                    is_dup = True
                    break
            if not is_dup:
                deduped.append(cand)
                zone_counts[zone] += 1
                if len(deduped) >= 10:
                    break

        # Refine and verify top candidates at full resolution (converting ONLY candidate ROI to HSV!)
        best_verified: tuple[int, float, GridCalibration] | None = None
        for _, raw_x0, raw_y0, raw_pitch in deduped:
            cal_local = self._refine_full_res(bgr_img, raw_x0, raw_y0, raw_pitch)
            valid, conf_sum, valid_mask = self._score_candidate_roi(bgr_img, cal_local)
            if valid >= 22:
                # Guard against 1-row or 1-column off-by-one shift when an outer edge row/col is empty
                if valid < 30:
                    cal_local, valid, conf_sum = self._check_edge_shift(
                        bgr_img, cal_local, valid, conf_sum, valid_mask
                    )
                if best_verified is None or (valid, conf_sum) > (
                    best_verified[0],
                    best_verified[1],
                ):
                    best_verified = (valid, conf_sum, cal_local)
                if valid == 30 and conf_sum > 26.5:
                    break

        if best_verified is None:
            return None

        cal_local = best_verified[2]
        return GridCalibration(
            x=cal_local.x + ox,
            y=cal_local.y + oy,
            w=cal_local.w,
            h=cal_local.h,
            gap_x_ratio=cal_local.gap_x_ratio,
            gap_y_ratio=cal_local.gap_y_ratio,
        )

    def _score_candidate_roi(
        self,
        bgr_img: np.ndarray,
        cal_local: GridCalibration,
    ) -> tuple[int, float, list[bool]]:
        """Classify all 30 cells inside `cal_local` converting only the padded ROI to HSV."""
        img_h, img_w = bgr_img.shape[:2]
        if (
            cal_local.w < 120
            or cal_local.h < 100
            or cal_local.x < -8
            or cal_local.y < -8
            or cal_local.x + cal_local.w > img_w + 8
            or cal_local.y + cal_local.h > img_h + 8
        ):
            return 0, 0.0, [False] * (ROWS * COLS)

        pad = max(8, int(round(min(cal_local.w / COLS, cal_local.h / ROWS) * 0.08)))
        vx0 = max(0, cal_local.x - pad)
        vy0 = max(0, cal_local.y - pad)
        vx1 = min(img_w, cal_local.x + cal_local.w + pad)
        vy1 = min(img_h, cal_local.y + cal_local.h + pad)
        if vx1 - vx0 < 100 or vy1 - vy0 < 80:
            return 0, 0.0, [False] * (ROWS * COLS)

        hsv_roi = cv2.cvtColor(bgr_img[vy0:vy1, vx0:vx1], cv2.COLOR_BGR2HSV)
        rects = compute_cell_rects(cal_local, origin_x=vx0, origin_y=vy0)
        valid = 0
        chromatic = 0
        conf_sum = 0.0
        mask: list[bool] = []
        for cx0, cy0, cx1, cy1 in rects:
            info = self.classifier.classify_cell(hsv_roi, cx0, cy0, cx1, cy1)
            mask.append(info.valid_lottery_cell)
            if info.valid_lottery_cell:
                valid += 1
                conf_sum += info.observation.confidence
                obs = info.observation
                if (
                    not obs.opened
                    or obs.bg.value in ("yellow", "red")
                    or obs.border.value in ("yellow", "red")
                ):
                    chromatic += 1
        # A real 5x6 lottery board with >=22 valid cells always has >=4 chromatic cells
        # (unopened blue tiles, yellow legendaries/borders, or red items/borders).
        # Rejecting all-gray false positives prevents matching generic gray/white UI tables.
        if chromatic < 4:
            return 0, 0.0, [False] * (ROWS * COLS)
        return valid, conf_sum, mask

    def _check_edge_shift(
        self,
        bgr_img: np.ndarray,
        cal: GridCalibration,
        valid: int,
        conf_sum: float,
        valid_mask: list[bool],
    ) -> tuple[GridCalibration, int, float]:
        """If an outer row or column has mostly invalid cells, test ±1 pitch shift to snap to 30/30."""
        pitch_x = cal.w / (COLS - cal.gap_x_ratio)
        pitch_y = cal.h / (ROWS - cal.gap_y_ratio)
        shifts: list[tuple[int, int]] = []

        top_row = sum(valid_mask[0:COLS])
        bot_row = sum(valid_mask[(ROWS - 1) * COLS : ROWS * COLS])
        left_col = sum(valid_mask[r * COLS] for r in range(ROWS))
        right_col = sum(valid_mask[r * COLS + (COLS - 1)] for r in range(ROWS))

        if bot_row <= 2 and top_row >= 4:
            shifts.append((0, -int(round(pitch_y))))
        if top_row <= 2 and bot_row >= 4:
            shifts.append((0, int(round(pitch_y))))
        if right_col <= 2 and left_col >= 3:
            shifts.append((-int(round(pitch_x)), 0))
        if left_col <= 2 and right_col >= 3:
            shifts.append((int(round(pitch_x)), 0))

        best_cal, best_valid, best_conf = cal, valid, conf_sum
        for dx, dy in shifts:
            shifted = self._refine_full_res(
                bgr_img,
                float(cal.x + dx),
                float(cal.y + dy),
                0.5 * (pitch_x + pitch_y),
            )
            sv, sc, _ = self._score_candidate_roi(bgr_img, shifted)
            if (sv, sc) > (best_valid, best_conf):
                best_cal, best_valid, best_conf = shifted, sv, sc
        return best_cal, best_valid, best_conf

    @staticmethod
    def _refine_axis_1d(
        grad_1d: np.ndarray,
        approx_start: float,
        approx_pitch: float,
        count: int,
        r_gap: float,
        shift_radius: int,
    ) -> tuple[float, float]:
        """Vectorized full-resolution refinement of `(start, pitch)` along one axis."""
        n = len(grad_1d)
        best_sc = -1e12
        best_start = approx_start
        best_pitch = approx_pitch
        c_start = int(round(approx_start))
        ks = np.arange(count, dtype=np.float32)

        for dp in np.linspace(-0.04, 0.04, 17):
            p = approx_pitch * (1.0 + float(dp))
            offs = np.concatenate(
                [
                    np.rint(ks * p).astype(np.int32),
                    np.rint((ks + 1.0 - r_gap) * p).astype(np.int32),
                ]
            )
            max_off = int(offs.max())
            lo = max(0, c_start - shift_radius)
            hi = min(n - 1 - max_off, c_start + shift_radius)
            if hi < lo:
                continue
            starts = np.arange(lo, hi + 1, dtype=np.int32)
            scores = grad_1d[starts[:, None] + offs[None, :]].sum(axis=1)
            idx = int(np.argmax(scores))
            sc = float(scores[idx])
            if sc > best_sc:
                best_sc = sc
                best_start = float(starts[idx])
                best_pitch = float(p)
        return best_start, best_pitch

    @staticmethod
    def _refine_full_res(
        bgr_img: np.ndarray,
        approx_x0: float,
        approx_y0: float,
        approx_pitch: float,
    ) -> GridCalibration:
        """Fine-tune `(x0, y0, w, h)` to 1px accuracy on full-resolution Sobel edges."""
        img_h, img_w = bgr_img.shape[:2]
        r_gap = DEFAULT_GAP_RATIO
        approx_w = approx_pitch * (COLS - r_gap)
        approx_h = approx_pitch * (ROWS - r_gap)

        shift_radius = max(8, min(22, int(round(approx_pitch * 0.10))))
        pad = max(shift_radius + 4, int(round(approx_pitch * 0.15)))
        rx0 = max(0, int(round(approx_x0)) - pad)
        ry0 = max(0, int(round(approx_y0)) - pad)
        rx1 = min(img_w, int(round(approx_x0 + approx_w)) + pad)
        ry1 = min(img_h, int(round(approx_y0 + approx_h)) + pad)

        roi = cv2.cvtColor(bgr_img[ry0:ry1, rx0:rx1], cv2.COLOR_BGR2GRAY)
        gx = np.abs(cv2.Sobel(roi, cv2.CV_32F, 1, 0, ksize=3)).mean(axis=0)
        gy = np.abs(cv2.Sobel(roi, cv2.CV_32F, 0, 1, ksize=3)).mean(axis=1)

        best_x0_loc, best_px = GridDetector._refine_axis_1d(
            gx, approx_x0 - rx0, approx_pitch, COLS, r_gap, shift_radius
        )
        best_y0_loc, best_py = GridDetector._refine_axis_1d(
            gy, approx_y0 - ry0, approx_pitch, ROWS, r_gap, shift_radius
        )

        x = max(0, min(img_w - 1, int(round(rx0 + best_x0_loc))))
        y = max(0, min(img_h - 1, int(round(ry0 + best_y0_loc))))
        w = max(1, min(img_w - x, int(round(best_px * (COLS - r_gap)))))
        h = max(1, min(img_h - y, int(round(best_py * (ROWS - r_gap)))))

        return GridCalibration(
            x=x,
            y=y,
            w=w,
            h=h,
            gap_x_ratio=r_gap,
            gap_y_ratio=r_gap,
        )

    @staticmethod
    def detect_game_mode(bgr_img: np.ndarray, cal: GridCalibration) -> str | None:
        """Detect 'snowman' vs 'turbovik' from the active tab highlight above the grid.

        In the game UI, the two tabs ('СНЕГОВИК' | 'ТУРБОВИК x10') sit ~8-16% of grid
        height directly above the grid, horizontally centered; the active tab is noticeably
        brighter/bluer than the inactive tab.
        """
        if bgr_img is None or bgr_img.ndim != 3 or bgr_img.shape[2] < 3:
            return None
        if cal.w < 60 or cal.h < 50:
            return None

        img_h, img_w = bgr_img.shape[:2]
        tab_y0 = max(0, min(img_h, cal.y - int(cal.h * 0.16)))
        tab_y1 = max(0, min(img_h, cal.y - int(cal.h * 0.08)))
        if tab_y1 - tab_y0 < 8:
            return None

        mid_x = cal.x + cal.w // 2
        half_span = int(cal.w * 0.28)
        gap = max(2, int(cal.w * 0.008))

        left_x0 = max(0, min(img_w, mid_x - half_span))
        left_x1 = max(0, min(img_w, mid_x - gap))
        right_x0 = max(0, min(img_w, mid_x + gap))
        right_x1 = max(0, min(img_w, mid_x + half_span))

        left_w = left_x1 - left_x0
        right_w = right_x1 - right_x0
        if left_w < 16 or right_w < 16:
            return None
        if min(left_w, right_w) < 0.7 * max(left_w, right_w):
            return None

        left_tab = bgr_img[tab_y0:tab_y1, left_x0:left_x1]
        right_tab = bgr_img[tab_y0:tab_y1, right_x0:right_x1]
        if left_tab.size == 0 or right_tab.size == 0:
            return None

        left_hsv = cv2.cvtColor(left_tab, cv2.COLOR_BGR2HSV)
        right_hsv = cv2.cvtColor(right_tab, cv2.COLOR_BGR2HSV)

        left_v = float(left_hsv[:, :, 2].mean())
        right_v = float(right_hsv[:, :, 2].mean())
        if max(left_v, right_v) < 55.0:
            return None

        # Verify the active (brighter) tab matches the blue lottery UI tab palette
        active_hsv = right_hsv if right_v > left_v else left_hsv
        active_h = float(np.median(active_hsv[:, :, 0]))
        active_s = float(active_hsv[:, :, 1].mean())
        if not (95.0 <= active_h <= 140.0 and active_s >= 45.0):
            return None

        if abs(left_v - right_v) < 7.0:
            return None
        return "turbovik" if right_v > left_v else "snowman"

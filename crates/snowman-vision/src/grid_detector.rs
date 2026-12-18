//! 5x6 lottery grid locator, cell geometry math, and UI mode detector (`snowman` vs `turbovik`).
//!
//! 1:1 faithful port of our 60/60-verified multi-band directional comb-filter CV pipeline.

use snowman_core::{GridCalibration, Rarity, COLS, DEFAULT_GAP_RATIO, ROWS};

use crate::cell_classifier::{CellClassifier, CellDebugInfo};
use crate::image_ops::{
    dilate_7x7, gaussian_blur_3x3, median_u8, percentile_f32, sobel_3x3_abs, BgrImage,
    IntegralImage,
};

/// Compute exact 30 `(x0, y0, x1, y1)` cell rects for a 5x6 grid.
///
/// Pass `(origin_x, origin_y) = (0, 0)` for screen coordinates, or `(crop_x0, crop_y0)`
/// to convert into crop-local image coordinates.
pub fn compute_cell_rects(
    cal: &GridCalibration,
    origin_x: i32,
    origin_y: i32,
) -> Vec<(i32, i32, i32, i32)> {
    let gx = cal.gap_x_ratio.clamp(0.0, 0.45);
    let gy = cal.gap_y_ratio.clamp(0.0, 0.45);
    let pitch_x = (cal.w as f64) / ((COLS as f64) - gx);
    let pitch_y = (cal.h as f64) / ((ROWS as f64) - gy);
    let cell_w = pitch_x * (1.0 - gx);
    let cell_h = pitch_y * (1.0 - gy);

    let mut rects = Vec::with_capacity(ROWS * COLS);
    for r in 0..ROWS {
        let y_start = (cal.y - origin_y) as f64 + (r as f64) * pitch_y;
        let cy0 = y_start.round() as i32;
        let cy1 = (y_start + cell_h).round() as i32;
        for c in 0..COLS {
            let x_start = (cal.x - origin_x) as f64 + (c as f64) * pitch_x;
            let cx0 = x_start.round() as i32;
            let cx1 = (x_start + cell_w).round() as i32;
            rects.push((cx0, cy0, cx1, cy1));
        }
    }
    rects
}

/// Signs that the captured frame really shows the Snowman lottery.
///
/// A count of "valid" cells alone is not enough. An opened gray tile is matched by a deliberately
/// loose colour rule, so gray clouds crossed by the grid lines of the in-game world map can read
/// as 30 opened gray tiles. The map has no blue tiles, no loot colours and no mode tabs.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LotteryEvidence {
    /// The highlighted СНЕГОВИК / ТУРБОВИК tab right above the grid, if one is there.
    pub tab_mode: Option<&'static str>,
    /// Closed tiles: dark blue with a brighter blue bezel.
    pub blue_cells: usize,
    /// Opened tiles with a yellow or red background or border.
    pub loot_cells: usize,
}

impl LotteryEvidence {
    /// Closed tiles needed to accept a frame in which the tab strip cannot be read.
    pub const MIN_BLUE_WITHOUT_TAB: usize = 8;
    /// Coloured tiles needed next to a recognised tab.
    pub const MIN_COLOURED_WITH_TAB: usize = 4;
    /// Coloured tiles needed on an almost fully opened board without a readable tab.
    pub const MIN_COLOURED_WITHOUT_TAB: usize = 14;

    /// `cal` and `infos` must describe the same image.
    pub fn measure(bgr_img: &BgrImage, cal: &GridCalibration, infos: &[CellDebugInfo]) -> Self {
        let mut blue_cells = 0;
        let mut loot_cells = 0;
        for info in infos.iter().filter(|i| i.valid_lottery_cell) {
            let obs = info.observation;
            if !obs.opened {
                blue_cells += 1;
            } else if matches!(obs.bg, Rarity::Yellow | Rarity::Red)
                || matches!(obs.border, Rarity::Yellow | Rarity::Red)
            {
                loot_cells += 1;
            }
        }
        Self {
            tab_mode: GridDetector::detect_game_mode(bgr_img, cal),
            blue_cells,
            loot_cells,
        }
    }

    pub fn is_lottery(&self) -> bool {
        let coloured = self.blue_cells + self.loot_cells;
        self.blue_cells >= Self::MIN_BLUE_WITHOUT_TAB
            || coloured >= Self::MIN_COLOURED_WITHOUT_TAB
            || (self.tab_mode.is_some() && coloured >= Self::MIN_COLOURED_WITH_TAB)
    }
}

/// Automatic 5x6 lottery grid detector using periodic comb correlation + color verification.
#[derive(Debug, Default, Clone, Copy)]
pub struct GridDetector {
    pub classifier: CellClassifier,
}

impl GridDetector {
    pub fn new(classifier: CellClassifier) -> Self {
        Self { classifier }
    }

    fn top_peaks_1d(resp: &[f32], k: usize, min_dist: usize) -> Vec<usize> {
        let n = resp.len();
        if n == 0 {
            return Vec::new();
        }
        if n == 1 {
            return if resp[0].is_finite() && resp[0] > 0.0 {
                vec![0]
            } else {
                Vec::new()
            };
        }
        let mut work = resp.to_vec();
        let mut peaks = Vec::with_capacity(k);
        let radius = min_dist.max(1);
        for _ in 0..k {
            let mut best_i = 0usize;
            let mut best_v = f32::NEG_INFINITY;
            for (i, &v) in work.iter().enumerate() {
                if v > best_v {
                    best_v = v;
                    best_i = i;
                }
            }
            if !best_v.is_finite() || best_v <= 0.0 {
                break;
            }
            peaks.push(best_i);
            let lo = best_i.saturating_sub(radius);
            let hi = (best_i + radius + 1).min(n);
            for slot in &mut work[lo..hi] {
                *slot = -1e12;
            }
        }
        peaks
    }

    fn comb_response_1d(
        profile: &[f32],
        max_start: usize,
        edge_offsets: &[usize],
        mid_offsets: &[usize],
    ) -> Vec<f32> {
        let n = profile.len();
        let length = max_start + 1;
        let mut resp = vec![0.0f32; length];
        if n == 0 {
            return resp;
        }
        let last_val = profile[n - 1];

        for &off in edge_offsets {
            if off + length <= n {
                let src = &profile[off..off + length];
                for i in 0..length {
                    resp[i] += src[i];
                }
            } else {
                let valid = n.saturating_sub(off);
                for i in 0..valid {
                    resp[i] += profile[off + i];
                }
                for slot in &mut resp[valid..length] {
                    *slot += last_val;
                }
            }
        }

        let neg_w = (edge_offsets.len() as f32) / (mid_offsets.len().max(1) as f32);
        for &mid in mid_offsets {
            if mid + length <= n {
                let src = &profile[mid..mid + length];
                for i in 0..length {
                    resp[i] -= neg_w * src[i];
                }
            } else {
                let valid = n.saturating_sub(mid);
                for i in 0..valid {
                    resp[i] -= neg_w * profile[mid + i];
                }
                for slot in &mut resp[valid..length] {
                    *slot -= neg_w * last_val;
                }
            }
        }
        resp
    }

    /// Locate the 5x6 Snowman Lottery grid in `bgr_img`.
    ///
    /// - `screen_offset = (ox, oy)` gives the screen coordinate of `(0, 0)` of `bgr_img`.
    /// - Optional `roi_rect = Some((rx, ry, rw, rh))` (in screen coordinates) restricts search
    ///   to that ROI while returning screen-space `GridCalibration`.
    pub fn detect_grid(
        &self,
        bgr_img: &BgrImage,
        screen_offset: (i32, i32),
        roi_rect: Option<(i32, i32, i32, i32)>,
    ) -> Option<GridCalibration> {
        if bgr_img.width < 160 || bgr_img.height < 130 {
            return None;
        }

        let mut ox = screen_offset.0;
        let mut oy = screen_offset.1;
        let cropped_holder;
        let work_img: &BgrImage = if let Some((rx, ry, rw, rh)) = roi_rect {
            if rw < 160 || rh < 130 {
                return None;
            }
            let lx0 = (rx - ox).max(0) as usize;
            let ly0 = (ry - oy).max(0) as usize;
            let lx1 = ((rx + rw - ox).min(bgr_img.width as i32)).max(0) as usize;
            let ly1 = ((ry + rh - oy).min(bgr_img.height as i32)).max(0) as usize;
            if lx1.saturating_sub(lx0) < 160 || ly1.saturating_sub(ly0) < 130 {
                return None;
            }
            cropped_holder = bgr_img.crop(lx0, ly0, lx1, ly1);
            ox += lx0 as i32;
            oy += ly0 as i32;
            &cropped_holder
        } else {
            bgr_img
        };

        let img_w = work_img.width;
        let img_h = work_img.height;

        // Downscale for fast multi-scale comb-filter sweep (~720px max dim)
        let scale = (720.0 / (img_w.max(img_h) as f64)).min(1.0);
        let sw_t = ((img_w as f64) * scale).round().max(1.0) as usize;
        let sh_t = ((img_h as f64) * scale).round().max(1.0) as usize;
        let small = if scale >= 0.999 {
            work_img.clone()
        } else {
            work_img.resize_area(sw_t, sh_t)
        };
        let sw = small.width;
        let sh = small.height;
        let scale_x = (sw as f64) / (img_w as f64);
        let scale_y = (sh as f64) / (img_h as f64);

        let gray = small.to_gray_f32();
        let gray_smooth = gaussian_blur_3x3(&gray, sw, sh);
        let (gx_raw, gy_raw) = sobel_3x3_abs(&gray_smooth, sw, sh);

        let n_px = sw * sh;
        let mut gx = vec![0.0f32; n_px];
        let mut gy = vec![0.0f32; n_px];
        for i in 0..n_px {
            gx[i] = (gx_raw[i] - 0.55 * gy_raw[i]).max(0.0);
            gy[i] = (gy_raw[i] - 0.55 * gx_raw[i]).max(0.0);
        }

        let gx_cap = percentile_f32(&gx, 98.5) as f32;
        let gy_cap = percentile_f32(&gy, 98.5) as f32;
        if gx_cap > 0.0 {
            for v in &mut gx {
                if *v > gx_cap {
                    *v = gx_cap;
                }
            }
        }
        if gy_cap > 0.0 {
            for v in &mut gy {
                if *v > gy_cap {
                    *v = gy_cap;
                }
            }
        }

        // Tile color weighting mask
        let hsv_small = small.to_hsv();
        let mut chromatic_mask = vec![0.0f32; n_px];
        let mut valid_tile_mask = vec![0.0f32; n_px];
        let mut weighted_tile_mask = vec![0.0f32; n_px];

        for i in 0..n_px {
            let o = i * 3;
            let h = hsv_small.data[o];
            let s = hsv_small.data[o + 1];
            let v = hsv_small.data[o + 2];
            let is_chrom = ((102..=140).contains(&h) && s >= 56 && (20..=195).contains(&v))
                || ((8..=32).contains(&h) && s >= 82 && (30..=232).contains(&v))
                || ((h <= 10 || h >= 156) && s >= 54 && (24..=215).contains(&v));
            let is_gray = !is_chrom && s < 84 && (18..=185).contains(&v);
            if is_chrom {
                chromatic_mask[i] = 1.0;
                valid_tile_mask[i] = 1.0;
                weighted_tile_mask[i] = 1.0;
            } else if is_gray {
                valid_tile_mask[i] = 1.0;
                weighted_tile_mask[i] = 0.45;
            }
        }

        let tile_dil = dilate_7x7(&weighted_tile_mask, sw, sh);
        let mut gx_m = vec![0.0f32; n_px];
        let mut gy_m = vec![0.0f32; n_px];
        for i in 0..n_px {
            let w = 0.10 + 0.90 * tile_dil[i];
            gx_m[i] = gx[i] * w;
            gy_m[i] = gy[i] * w;
        }

        // Prefix sums: gx_col_cum[(sh+1) * sw], gy_row_cum[sh * (sw+1)]
        let mut gx_col_cum = vec![0.0f32; (sh + 1) * sw];
        for y in 0..sh {
            let prev = y * sw;
            let cur = (y + 1) * sw;
            for x in 0..sw {
                gx_col_cum[cur + x] = gx_col_cum[prev + x] + gx_m[prev + x];
            }
        }
        let gy_stride = sw + 1;
        let mut gy_row_cum = vec![0.0f32; sh * gy_stride];
        for y in 0..sh {
            let src = y * sw;
            let dst = y * gy_stride;
            let mut acc = 0.0f32;
            for x in 0..sw {
                acc += gy_m[src + x];
                gy_row_cum[dst + x + 1] = acc;
            }
        }

        let tile_int = IntegralImage::build(&valid_tile_mask, sw, sh);
        let chrom_int = IntegralImage::build(&chromatic_mask, sw, sh);

        let r_gap = DEFAULT_GAP_RATIO;
        let min_pitch = 14.0f64.max(22.0 * scale_x.min(scale_y));
        let max_pitch = ((sw as f64) / ((COLS as f64) - r_gap))
            .min((sh as f64) / ((ROWS as f64) - r_gap));
        if max_pitch < min_pitch {
            return None;
        }

        let mut pitches = Vec::new();
        let mut p = min_pitch;
        while p < max_pitch {
            pitches.push(p);
            p *= 1.035;
        }
        pitches.push(max_pitch);

        // Precompute overlapping horizontal-band edge profiles
        let mut y_profs: Vec<Vec<f32>> = Vec::with_capacity(5);
        let mut full_yp = Vec::with_capacity(sh);
        for y in 0..sh {
            full_yp.push(gy_row_cum[y * gy_stride + sw] / (sw as f32));
        }
        y_profs.push(full_yp);
        if sw >= 180 {
            let band_w = ((sw as f64) * 0.36) as usize;
            let band_w = band_w.max(40).min(sw);
            for frac in [0.0f64, 0.22, 0.42, 0.64] {
                let x_lo = (((sw as f64) * frac).round() as usize).min(sw - band_w);
                let mut yp = Vec::with_capacity(sh);
                for y in 0..sh {
                    let row = y * gy_stride;
                    yp.push((gy_row_cum[row + x_lo + band_w] - gy_row_cum[row + x_lo]) / (band_w as f32));
                }
                y_profs.push(yp);
            }
        }

        let mut raw_candidates: Vec<(f64, f64, f64, f64)> = Vec::new();
        let mut x_prof = vec![0.0f32; sw];
        let mut y_prof_local = vec![0.0f32; sh];

        for &pitch in &pitches {
            let grid_w = (((pitch * ((COLS as f64) - r_gap)).round()) as usize).min(sw);
            let grid_h = (((pitch * ((ROWS as f64) - r_gap)).round()) as usize).min(sh);
            if grid_w > sw || grid_h > sh || grid_w < 60 || grid_h < 50 {
                continue;
            }
            let max_x0 = sw - grid_w;
            let max_y0 = sh - grid_h;

            let mut col_offsets = Vec::with_capacity(COLS * 2);
            let mut col_mids = Vec::with_capacity(COLS * 2);
            for k in 0..COLS {
                let kf = k as f64;
                col_offsets.push((kf * pitch).round() as usize);
                col_offsets.push((((kf + 1.0 - r_gap) * pitch).round() as usize).min(grid_w - 1));
                col_mids.push((((kf + 0.30) * pitch).round() as usize).min(grid_w - 1));
                col_mids.push((((kf + 0.62) * pitch).round() as usize).min(grid_w - 1));
            }

            let mut row_offsets = Vec::with_capacity(ROWS * 2);
            let mut row_mids = Vec::with_capacity(ROWS * 2);
            for k in 0..ROWS {
                let kf = k as f64;
                row_offsets.push((kf * pitch).round() as usize);
                row_offsets.push((((kf + 1.0 - r_gap) * pitch).round() as usize).min(grid_h - 1));
                row_mids.push((((kf + 0.30) * pitch).round() as usize).min(grid_h - 1));
                row_mids.push((((kf + 0.62) * pitch).round() as usize).min(grid_h - 1));
            }

            let mut y_resp_best = Self::comb_response_1d(&y_profs[0], max_y0, &row_offsets, &row_mids);
            for yp in y_profs.iter().skip(1) {
                let r = Self::comb_response_1d(yp, max_y0, &row_offsets, &row_mids);
                for i in 0..y_resp_best.len() {
                    if r[i] > y_resp_best[i] {
                        y_resp_best[i] = r[i];
                    }
                }
            }

            let min_dist = ((pitch * 0.6) as usize).max(6);
            let top_y0s = Self::top_peaks_1d(&y_resp_best, 3, min_dist);
            if top_y0s.is_empty() {
                continue;
            }

            let inv_gh = 1.0 / (grid_h as f32);
            let inv_gw = 1.0 / (grid_w as f32);
            let y_refine_rad = ((pitch * 0.35).round() as usize).max(3);

            for cand_y0 in top_y0s {
                let r_hi = (cand_y0 + grid_h) * sw;
                let r_lo = cand_y0 * sw;
                for x in 0..sw {
                    x_prof[x] = (gx_col_cum[r_hi + x] - gx_col_cum[r_lo + x]) * inv_gh;
                }
                let x_resp = Self::comb_response_1d(&x_prof, max_x0, &col_offsets, &col_mids);
                let top_x0s = Self::top_peaks_1d(&x_resp, 3, min_dist);

                for cand_x0 in top_x0s {
                    let tile_frac = tile_int.rect_mean(cand_x0, cand_y0, grid_w, grid_h);
                    if tile_frac < 0.34 {
                        continue;
                    }

                    for y in 0..sh {
                        let row = y * gy_stride;
                        y_prof_local[y] =
                            (gy_row_cum[row + cand_x0 + grid_w] - gy_row_cum[row + cand_x0]) * inv_gw;
                    }
                    let y_resp_loc =
                        Self::comb_response_1d(&y_prof_local, max_y0, &row_offsets, &row_mids);
                    let lo_y = cand_y0.saturating_sub(y_refine_rad);
                    let hi_y = (cand_y0 + y_refine_rad).min(max_y0);

                    let mut best_y0 = lo_y;
                    let mut best_y_score = y_resp_loc[lo_y];
                    for y in (lo_y + 1)..=hi_y {
                        if y_resp_loc[y] > best_y_score {
                            best_y_score = y_resp_loc[y];
                            best_y0 = y;
                        }
                    }
                    let best_x_score = x_resp[cand_x0];
                    if best_y_score <= 0.0 || best_x_score <= 0.0 {
                        continue;
                    }

                    let tile_frac = tile_int.rect_mean(cand_x0, best_y0, grid_w, grid_h);
                    if tile_frac < 0.36 {
                        continue;
                    }
                    let chrom_frac = chrom_int.rect_mean(cand_x0, best_y0, grid_w, grid_h);
                    if chrom_frac < 0.04 {
                        continue;
                    }

                    let total_score = ((best_x_score + best_y_score) as f64)
                        * (0.35 + tile_frac + 0.6 * chrom_frac);
                    raw_candidates.push((
                        total_score,
                        (cand_x0 as f64) / scale_x,
                        (best_y0 as f64) / scale_y,
                        pitch / scale_x,
                    ));
                }
            }
        }

        if raw_candidates.is_empty() {
            return None;
        }
        raw_candidates.sort_by(|a, b| b.0.total_cmp(&a.0));

        // NMS deduplication with horizontal-zone quota
        let mut deduped: Vec<(f64, f64, f64, f64)> = Vec::with_capacity(10);
        let mut zone_counts = [0usize; 3];
        for cand in raw_candidates {
            let (_, cx0, cy0, cp) = cand;
            let center_x = cx0 + 0.5 * cp * ((COLS as f64) - r_gap);
            let zone = ((3.0 * center_x / (img_w as f64).max(1.0)) as isize).clamp(0, 2) as usize;
            if zone_counts[zone] >= 4 {
                continue;
            }
            let is_dup = deduped.iter().any(|&(_, kx0, ky0, kp)| {
                let mp = cp.max(kp);
                (cx0 - kx0).abs() < 0.35 * mp
                    && (cy0 - ky0).abs() < 0.35 * mp
                    && (cp - kp).abs() < 0.12 * mp
            });
            if !is_dup {
                deduped.push(cand);
                zone_counts[zone] += 1;
                if deduped.len() >= 10 {
                    break;
                }
            }
        }

        // Refine & verify top candidates at full resolution
        let mut best_verified: Option<(usize, f64, GridCalibration)> = None;
        for (_, raw_x0, raw_y0, raw_pitch) in deduped {
            let mut cal_local = Self::refine_full_res(work_img, raw_x0, raw_y0, raw_pitch);
            let (mut valid, mut conf_sum, valid_mask) =
                self.score_candidate_roi(work_img, &cal_local);
            if valid >= 22 {
                if valid < 30 {
                    let (shifted_cal, sv, sc) =
                        self.check_edge_shift(work_img, &cal_local, valid, conf_sum, &valid_mask);
                    cal_local = shifted_cal;
                    valid = sv;
                    conf_sum = sc;
                }
                let is_better = match best_verified {
                    None => true,
                    Some((bv, bc, _)) => valid > bv || (valid == bv && conf_sum > bc),
                };
                if is_better {
                    best_verified = Some((valid, conf_sum, cal_local));
                }
                if valid == 30 && conf_sum > 26.5 {
                    break;
                }
            }
        }

        let (_, _, cal_local) = best_verified?;
        Some(GridCalibration {
            x: cal_local.x + ox,
            y: cal_local.y + oy,
            w: cal_local.w,
            h: cal_local.h,
            gap_x_ratio: cal_local.gap_x_ratio,
            gap_y_ratio: cal_local.gap_y_ratio,
        })
    }

    fn score_candidate_roi(
        &self,
        bgr_img: &BgrImage,
        cal_local: &GridCalibration,
    ) -> (usize, f64, Vec<bool>) {
        let img_w = bgr_img.width as i32;
        let img_h = bgr_img.height as i32;
        if cal_local.w < 120
            || cal_local.h < 100
            || cal_local.x < -8
            || cal_local.y < -8
            || cal_local.x + cal_local.w > img_w + 8
            || cal_local.y + cal_local.h > img_h + 8
        {
            return (0, 0.0, vec![false; ROWS * COLS]);
        }

        let pad = (((cal_local.w as f64 / COLS as f64)
            .min(cal_local.h as f64 / ROWS as f64)
            * 0.08)
            .round() as i32)
            .max(8);
        let vx0 = (cal_local.x - pad).max(0) as usize;
        let vy0 = (cal_local.y - pad).max(0) as usize;
        let vx1 = (cal_local.x + cal_local.w + pad).min(img_w) as usize;
        let vy1 = (cal_local.y + cal_local.h + pad).min(img_h) as usize;
        if vx1.saturating_sub(vx0) < 100 || vy1.saturating_sub(vy0) < 80 {
            return (0, 0.0, vec![false; ROWS * COLS]);
        }

        let roi = bgr_img.crop(vx0, vy0, vx1, vy1);
        let hsv_roi = roi.to_hsv();
        let rects = compute_cell_rects(cal_local, vx0 as i32, vy0 as i32);

        let mut valid = 0usize;
        let mut chromatic = 0usize;
        let mut conf_sum = 0.0f64;
        let mut mask = Vec::with_capacity(ROWS * COLS);

        for (cx0, cy0, cx1, cy1) in rects {
            let info = self.classifier.classify_cell(&hsv_roi, cx0, cy0, cx1, cy1);
            mask.push(info.valid_lottery_cell);
            if info.valid_lottery_cell {
                valid += 1;
                conf_sum += info.observation.confidence as f64;
                let obs = info.observation;
                if !obs.opened
                    || matches!(obs.bg, Rarity::Yellow | Rarity::Red)
                    || matches!(obs.border, Rarity::Yellow | Rarity::Red)
                {
                    chromatic += 1;
                }
            }
        }

        if chromatic < 4 {
            return (0, 0.0, vec![false; ROWS * COLS]);
        }
        (valid, conf_sum, mask)
    }

    fn check_edge_shift(
        &self,
        bgr_img: &BgrImage,
        cal: &GridCalibration,
        valid: usize,
        conf_sum: f64,
        valid_mask: &[bool],
    ) -> (GridCalibration, usize, f64) {
        let pitch_x = (cal.w as f64) / ((COLS as f64) - cal.gap_x_ratio);
        let pitch_y = (cal.h as f64) / ((ROWS as f64) - cal.gap_y_ratio);
        let mut shifts: Vec<(i32, i32)> = Vec::new();

        let top_row = valid_mask[0..COLS].iter().filter(|&&b| b).count();
        let bot_row = valid_mask[(ROWS - 1) * COLS..ROWS * COLS]
            .iter()
            .filter(|&&b| b)
            .count();
        let left_col = (0..ROWS).filter(|&r| valid_mask[r * COLS]).count();
        let right_col = (0..ROWS)
            .filter(|&r| valid_mask[r * COLS + (COLS - 1)])
            .count();

        if bot_row <= 2 && top_row >= 4 {
            shifts.push((0, -(pitch_y.round() as i32)));
        }
        if top_row <= 2 && bot_row >= 4 {
            shifts.push((0, pitch_y.round() as i32));
        }
        if right_col <= 2 && left_col >= 3 {
            shifts.push((-(pitch_x.round() as i32), 0));
        }
        if left_col <= 2 && right_col >= 3 {
            shifts.push((pitch_x.round() as i32, 0));
        }

        let mut best_cal = *cal;
        let mut best_valid = valid;
        let mut best_conf = conf_sum;
        for (dx, dy) in shifts {
            let shifted = Self::refine_full_res(
                bgr_img,
                (cal.x + dx) as f64,
                (cal.y + dy) as f64,
                0.5 * (pitch_x + pitch_y),
            );
            let (sv, sc, _) = self.score_candidate_roi(bgr_img, &shifted);
            if sv > best_valid || (sv == best_valid && sc > best_conf) {
                best_cal = shifted;
                best_valid = sv;
                best_conf = sc;
            }
        }
        (best_cal, best_valid, best_conf)
    }

    fn refine_axis_1d(
        grad_1d: &[f32],
        approx_start: f64,
        approx_pitch: f64,
        count: usize,
        r_gap: f64,
        shift_radius: i32,
    ) -> (f64, f64) {
        let n = grad_1d.len() as i32;
        let mut best_sc = f64::NEG_INFINITY;
        let mut best_start = approx_start;
        let mut best_pitch = approx_pitch;
        let c_start = approx_start.round() as i32;

        let mut offs = Vec::with_capacity(count * 2);
        for step in 0..17 {
            let dp = -0.04 + 0.08 * (step as f64) / 16.0;
            let p = approx_pitch * (1.0 + dp);
            offs.clear();
            let mut max_off = 0i32;
            for k in 0..count {
                let o1 = ((k as f64) * p).round() as i32;
                let o2 = (((k as f64) + 1.0 - r_gap) * p).round() as i32;
                offs.push(o1);
                offs.push(o2);
                max_off = max_off.max(o1).max(o2);
            }
            let lo = (c_start - shift_radius).max(0);
            let hi = (n - 1 - max_off).min(c_start + shift_radius);
            if hi < lo {
                continue;
            }
            for s in lo..=hi {
                let mut sc = 0.0f64;
                for &off in &offs {
                    sc += grad_1d[(s + off) as usize] as f64;
                }
                if sc > best_sc {
                    best_sc = sc;
                    best_start = s as f64;
                    best_pitch = p;
                }
            }
        }
        (best_start, best_pitch)
    }

    fn refine_full_res(
        bgr_img: &BgrImage,
        approx_x0: f64,
        approx_y0: f64,
        approx_pitch: f64,
    ) -> GridCalibration {
        let img_w = bgr_img.width as i32;
        let img_h = bgr_img.height as i32;
        let r_gap = DEFAULT_GAP_RATIO;
        let approx_w = approx_pitch * ((COLS as f64) - r_gap);
        let approx_h = approx_pitch * ((ROWS as f64) - r_gap);

        let shift_radius = ((approx_pitch * 0.10).round() as i32).clamp(8, 22);
        let pad = (shift_radius + 4).max((approx_pitch * 0.15).round() as i32);

        let rx0 = (approx_x0.round() as i32 - pad).max(0) as usize;
        let ry0 = (approx_y0.round() as i32 - pad).max(0) as usize;
        let rx1 = ((approx_x0 + approx_w).round() as i32 + pad).min(img_w) as usize;
        let ry1 = ((approx_y0 + approx_h).round() as i32 + pad).min(img_h) as usize;

        let roi = bgr_img.crop(rx0, ry0, rx1, ry1);
        let rw = roi.width;
        let rh = roi.height;
        let gray = roi.to_gray_f32();
        let (gx_2d, gy_2d) = sobel_3x3_abs(&gray, rw, rh);

        let mut gx_1d = vec![0.0f32; rw];
        let mut gy_1d = vec![0.0f32; rh];
        let inv_rh = 1.0 / (rh.max(1) as f32);
        let inv_rw = 1.0 / (rw.max(1) as f32);

        for y in 0..rh {
            let row = y * rw;
            let mut row_sum_y = 0.0f32;
            for x in 0..rw {
                gx_1d[x] += gx_2d[row + x];
                row_sum_y += gy_2d[row + x];
            }
            gy_1d[y] = row_sum_y * inv_rw;
        }
        for v in &mut gx_1d {
            *v *= inv_rh;
        }

        let (best_x0_loc, best_px) = Self::refine_axis_1d(
            &gx_1d,
            approx_x0 - (rx0 as f64),
            approx_pitch,
            COLS,
            r_gap,
            shift_radius,
        );
        let (best_y0_loc, best_py) = Self::refine_axis_1d(
            &gy_1d,
            approx_y0 - (ry0 as f64),
            approx_pitch,
            ROWS,
            r_gap,
            shift_radius,
        );

        let x = ((rx0 as f64 + best_x0_loc).round() as i32).clamp(0, img_w - 1);
        let y = ((ry0 as f64 + best_y0_loc).round() as i32).clamp(0, img_h - 1);
        let w = ((best_px * ((COLS as f64) - r_gap)).round() as i32).clamp(1, img_w - x);
        let h = ((best_py * ((ROWS as f64) - r_gap)).round() as i32).clamp(1, img_h - y);

        GridCalibration {
            x,
            y,
            w,
            h,
            gap_x_ratio: r_gap,
            gap_y_ratio: r_gap,
        }
    }

    /// Detect `"snowman"` vs `"turbovik"` from the active tab highlight directly above the grid.
    pub fn detect_game_mode(bgr_img: &BgrImage, cal: &GridCalibration) -> Option<&'static str> {
        if bgr_img.is_empty() || cal.w < 60 || cal.h < 50 {
            return None;
        }
        let img_w = bgr_img.width as i32;
        let img_h = bgr_img.height as i32;

        let tab_y0 = (cal.y - ((cal.h as f64) * 0.16) as i32).clamp(0, img_h);
        let tab_y1 = (cal.y - ((cal.h as f64) * 0.08) as i32).clamp(0, img_h);
        if tab_y1 - tab_y0 < 8 {
            return None;
        }

        let mid_x = cal.x + cal.w / 2;
        let half_span = ((cal.w as f64) * 0.28) as i32;
        let gap = (((cal.w as f64) * 0.008) as i32).max(2);

        let left_x0 = (mid_x - half_span).clamp(0, img_w);
        let left_x1 = (mid_x - gap).clamp(0, img_w);
        let right_x0 = (mid_x + gap).clamp(0, img_w);
        let right_x1 = (mid_x + half_span).clamp(0, img_w);

        let left_w = left_x1 - left_x0;
        let right_w = right_x1 - right_x0;
        if left_w < 16 || right_w < 16 {
            return None;
        }
        if (left_w.min(right_w) as f64) < 0.7 * (left_w.max(right_w) as f64) {
            return None;
        }

        let left_tab = bgr_img.crop(left_x0 as usize, tab_y0 as usize, left_x1 as usize, tab_y1 as usize);
        let right_tab = bgr_img.crop(right_x0 as usize, tab_y0 as usize, right_x1 as usize, tab_y1 as usize);
        if left_tab.is_empty() || right_tab.is_empty() {
            return None;
        }

        let left_hsv = left_tab.to_hsv();
        let right_hsv = right_tab.to_hsv();

        let mean_v = |hsv: &crate::image_ops::HsvImage| -> f64 {
            let n = hsv.width * hsv.height;
            let sum: u64 = hsv.data.chunks_exact(3).map(|p| p[2] as u64).sum();
            (sum as f64) / (n.max(1) as f64)
        };

        let left_v = mean_v(&left_hsv);
        let right_v = mean_v(&right_hsv);
        if left_v.max(right_v) < 55.0 {
            return None;
        }

        let active_hsv = if right_v > left_v { &right_hsv } else { &left_hsv };
        let n = active_hsv.width * active_hsv.height;
        let mut hs = Vec::with_capacity(n);
        let mut sum_s = 0u64;
        for p in active_hsv.data.chunks_exact(3) {
            hs.push(p[0]);
            sum_s += p[1] as u64;
        }
        let active_h = median_u8(&hs);
        let active_s = (sum_s as f64) / (n.max(1) as f64);

        if !(95.0..=140.0).contains(&active_h) || active_s < 45.0 {
            return None;
        }
        if (left_v - right_v).abs() < 7.0 {
            return None;
        }
        Some(if right_v > left_v {
            "turbovik"
        } else {
            "snowman"
        })
    }
}

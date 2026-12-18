//! HSV + bright-ridge auto-snapping cell classifier for the 5x6 Snowman Lottery.
//!
//! 1:1 faithful port of our 60/60-verified CV pipeline:
//! - Background sampled from 3 safe inner corners (TL, TR, BL, 10–23% inset) so center
//!   item icons and the bottom-right count badge never cause false readings.
//! - Corner symmetry + chroma spread check rejects tooltip/cursor occlusion cleanly.
//! - Unopened blue tiles require characteristic brighter blue bezel (`bezel_v - bg_v`).
//! - Opened tiles auto-snap onto the bright dashed border ridge on all 4 sides within
//!   `±search` px and use hue-aware dash pixel separation (`±20%` gamma/brightness/contrast/
//!   Night Light/Freestyle resilient).

use serde::{Deserialize, Serialize};
use snowman_core::{CellObservation, Rarity};

use crate::image_ops::{median_u8, percentile_u8, BgrImage, HsvImage};

/// Detailed CV measurements for one cell (used by CV Debugger & tests).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CellDebugInfo {
    pub observation: CellObservation,
    pub bg_hsv: (f64, f64, f64),
    pub border_counts: (usize, usize, usize), // (n_yellow, n_red, n_gray)
    pub border_mean_v: f64,
    pub corner_spread: f64,
    pub valid_lottery_cell: bool,
}

impl CellDebugInfo {
    pub fn invalid_occluded(conf: f32) -> Self {
        Self {
            observation: CellObservation {
                opened: false,
                bg: Rarity::Unknown,
                border: Rarity::Unknown,
                confidence: conf,
                occluded: true,
            },
            bg_hsv: (0.0, 0.0, 0.0),
            border_counts: (0, 0, 0),
            border_mean_v: 0.0,
            corner_spread: 999.0,
            valid_lottery_cell: false,
        }
    }
}

/// Classifies each 5x6 lottery cell into Unopened or Opened(bg, border).
#[derive(Debug, Default, Clone, Copy)]
pub struct CellClassifier;

impl CellClassifier {
    pub fn new() -> Self {
        Self
    }

    #[inline]
    fn hue_dist(h1: f64, h2: f64) -> f64 {
        let d = (h1 - h2).abs();
        d.min(180.0 - d)
    }

    /// Classify a single cell located at `(cx0, cy0, cx1, cy1)` in `hsv_img`.
    pub fn classify_cell(
        &self,
        hsv_img: &HsvImage,
        cx0: i32,
        cy0: i32,
        cx1: i32,
        cy1: i32,
    ) -> CellDebugInfo {
        let img_w = hsv_img.width as i32;
        let img_h = hsv_img.height as i32;
        if img_w < 16 || img_h < 16 {
            return CellDebugInfo::invalid_occluded(0.0);
        }

        let nom_w = cx1 - cx0;
        let nom_h = cy1 - cy0;
        let x0 = cx0.clamp(0, img_w - 2);
        let y0 = cy0.clamp(0, img_h - 2);
        let x1 = cx1.clamp(x0 + 2, img_w);
        let y1 = cy1.clamp(y0 + 2, img_h);
        let cw = (x1 - x0) as usize;
        let ch = (y1 - y0) as usize;

        if cw < 16
            || ch < 16
            || nom_w <= 0
            || nom_h <= 0
            || (cw as i32) < ((nom_w as f64) * 0.80) as i32
            || (ch as i32) < ((nom_h as f64) * 0.80) as i32
        {
            return CellDebugInfo::invalid_occluded(0.0);
        }

        let ux0 = x0 as usize;
        let uy0 = y0 as usize;
        let ux1 = x1 as usize;
        let uy1 = y1 as usize;

        // 1. Sample 3 safe inner corners: TL, TR, BL
        let mut p1 = ((cw as f64) * 0.10) as usize;
        p1 = p1.max(2);
        let mut p2 = ((cw as f64) * 0.23) as usize;
        p2 = p2.max(5);
        let mut q1 = ((ch as f64) * 0.10) as usize;
        q1 = q1.max(2);
        let mut q2 = ((ch as f64) * 0.23) as usize;
        q2 = q2.max(5);
        if p2 >= cw / 2 || q2 >= ch / 2 || p2 <= p1 || q2 <= q1 {
            p1 = (cw / 8).max(1);
            p2 = (cw / 4).max(2);
            q1 = (ch / 8).max(1);
            q2 = (ch / 4).max(2);
        }

        let sample_rect_medians = |rx0: usize, ry0: usize, rx1: usize, ry1: usize, all_h: &mut Vec<u8>, all_s: &mut Vec<u8>, all_v: &mut Vec<u8>| -> (f64, f64, f64) {
            let n = (rx1 - rx0) * (ry1 - ry0);
            let mut hs = Vec::with_capacity(n);
            let mut ss = Vec::with_capacity(n);
            let mut vs = Vec::with_capacity(n);
            for y in ry0..ry1 {
                let row_off = y * hsv_img.width;
                for x in rx0..rx1 {
                    let o = (row_off + x) * 3;
                    let h = hsv_img.data[o];
                    let s = hsv_img.data[o + 1];
                    let v = hsv_img.data[o + 2];
                    hs.push(h);
                    ss.push(s);
                    vs.push(v);
                }
            }
            all_h.extend_from_slice(&hs);
            all_s.extend_from_slice(&ss);
            all_v.extend_from_slice(&vs);
            (median_u8(&hs), median_u8(&ss), median_u8(&vs))
        };

        let est_cap = (p2 - p1) * (q2 - q1) * 3;
        let mut all_h = Vec::with_capacity(est_cap);
        let mut all_s = Vec::with_capacity(est_cap);
        let mut all_v = Vec::with_capacity(est_cap);

        let med_tl = sample_rect_medians(
            ux0 + p1,
            uy0 + q1,
            ux0 + p2,
            uy0 + q2,
            &mut all_h,
            &mut all_s,
            &mut all_v,
        );
        let med_tr = sample_rect_medians(
            ux0 + cw - p2,
            uy0 + q1,
            ux0 + cw - p1,
            uy0 + q2,
            &mut all_h,
            &mut all_s,
            &mut all_v,
        );
        let med_bl = sample_rect_medians(
            ux0 + p1,
            uy0 + ch - q2,
            ux0 + p2,
            uy0 + ch - q1,
            &mut all_h,
            &mut all_s,
            &mut all_v,
        );

        let bg_h = median_u8(&all_h);
        let bg_s = median_u8(&all_s);
        let bg_v = median_u8(&all_v);

        // Geometric consistency across the 3 corners (tooltip/cursor occlusion guard)
        let lr_spread = (med_tl.1 - med_tr.1).abs().max((med_tl.2 - med_tr.2).abs());
        let tb_s_spread = (med_tl.1 - med_bl.1).abs().max((med_tr.1 - med_bl.1).abs());

        let c_tl_chr = med_tl.1 * med_tl.2 / 255.0;
        let c_tr_chr = med_tr.1 * med_tr.2 / 255.0;
        let c_bl_chr = med_bl.1 * med_bl.2 / 255.0;
        let tb_c_spread = (c_tl_chr - c_bl_chr).abs().max((c_tr_chr - c_bl_chr).abs());

        let min_s = med_tl.1.min(med_tr.1).min(med_bl.1);
        let max_s = med_tl.1.max(med_tr.1).max(med_bl.1);
        let min_v = med_tl.2.min(med_tr.2).min(med_bl.2);
        let max_v = med_tl.2.max(med_tr.2).max(med_bl.2);
        let spread = (max_s - min_s).max(max_v - min_v);

        let corner_meds = [med_tl, med_tr, med_bl];
        let mut hue_disagree = false;
        'outer: for i in 0..3 {
            for j in (i + 1)..3 {
                if corner_meds[i].1 >= 55.0
                    && corner_meds[j].1 >= 55.0
                    && Self::hue_dist(corner_meds[i].0, corner_meds[j].0) > 28.0
                {
                    hue_disagree = true;
                    break 'outer;
                }
            }
        }

        let tb_s_occluded = tb_s_spread > 68.0 && (min_s < 85.0 || tb_c_spread > 28.0);
        if lr_spread > 50.0 || tb_s_occluded || hue_disagree {
            return CellDebugInfo {
                observation: CellObservation {
                    opened: false,
                    bg: Rarity::Unknown,
                    border: Rarity::Unknown,
                    confidence: 0.12,
                    occluded: true,
                },
                bg_hsv: (bg_h, bg_s, bg_v),
                border_counts: (0, 0, 0),
                border_mean_v: 0.0,
                corner_spread: spread,
                valid_lottery_cell: false,
            };
        }

        // Classify background: Unopened Blue vs Opened (Yellow / Red / Gray)
        let looks_unopened_blue = (104.0..=138.0).contains(&bg_h)
            && ((bg_s >= 72.0 && (20.0..=185.0).contains(&bg_v))
                || (bg_s >= 52.0 && (95.0..=205.0).contains(&bg_v)));

        if looks_unopened_blue {
            let (bezel_v, bezel_h, bezel_s) =
                self.measure_unopened_bezel(hsv_img, ux0, uy0, ux1, uy1, cw, ch);
            let min_bezel_delta = if bg_v >= 100.0 { 12.0 } else { 15.0 };
            let min_bezel_s = if bg_v >= 100.0 { 60.0 } else { 74.0 };
            let has_blue_bezel = (bezel_v - bg_v) >= min_bezel_delta
                && (102.0..=140.0).contains(&bezel_h)
                && bezel_s >= min_bezel_s;

            if has_blue_bezel || bg_s >= 88.0 {
                let conf = if has_blue_bezel && lr_spread < 28.0 {
                    0.95
                } else if has_blue_bezel {
                    0.76
                } else {
                    0.15
                };
                return CellDebugInfo {
                    observation: CellObservation {
                        opened: false,
                        bg: Rarity::Unknown,
                        border: Rarity::Unknown,
                        confidence: conf,
                        occluded: !has_blue_bezel,
                    },
                    bg_hsv: (bg_h, bg_s, bg_v),
                    border_counts: (0, 0, 0),
                    border_mean_v: bezel_v,
                    corner_spread: spread,
                    valid_lottery_cell: has_blue_bezel,
                };
            }
        }

        let bg_rarity = if (8.5..=32.0).contains(&bg_h)
            && bg_s >= 84.0
            && (30.0..=232.0).contains(&bg_v)
        {
            Some(Rarity::Yellow)
        } else if (bg_h <= 8.5 || bg_h >= 156.0) && bg_s >= 56.0 && (24.0..=215.0).contains(&bg_v) {
            Some(Rarity::Red)
        } else if bg_s < 84.0 && (18.0..=185.0).contains(&bg_v) {
            Some(Rarity::Gray)
        } else {
            None
        };

        let Some(bg_rarity) = bg_rarity else {
            return CellDebugInfo {
                observation: CellObservation {
                    opened: false,
                    bg: Rarity::Unknown,
                    border: Rarity::Unknown,
                    confidence: 0.1,
                    occluded: true,
                },
                bg_hsv: (bg_h, bg_s, bg_v),
                border_counts: (0, 0, 0),
                border_mean_v: 0.0,
                corner_spread: spread,
                valid_lottery_cell: false,
            };
        };

        // 2. Sample dashed border via bright-ridge auto-snap around all 4 edges
        let (border_rarity, bd_counts, bd_mean_v, bd_conf, bright_sides) =
            self.classify_dashed_border(hsv_img, ux0, uy0, ux1, uy1, cw, ch);

        if border_rarity == Rarity::Unknown || bd_mean_v < 78.0 || bright_sides < 3 {
            return CellDebugInfo {
                observation: CellObservation {
                    opened: true,
                    bg: bg_rarity,
                    border: Rarity::Unknown,
                    confidence: 0.2,
                    occluded: true,
                },
                bg_hsv: (bg_h, bg_s, bg_v),
                border_counts: bd_counts,
                border_mean_v: bd_mean_v,
                corner_spread: spread,
                valid_lottery_cell: false,
            };
        }

        let conf = (bd_conf * if lr_spread < 28.0 { 0.96 } else { 0.80 }).min(0.98) as f32;
        CellDebugInfo {
            observation: CellObservation {
                opened: true,
                bg: bg_rarity,
                border: border_rarity,
                confidence: conf,
                occluded: false,
            },
            bg_hsv: (bg_h, bg_s, bg_v),
            border_counts: bd_counts,
            border_mean_v: bd_mean_v,
            corner_spread: spread,
            valid_lottery_cell: true,
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn measure_unopened_bezel(
        &self,
        hsv_img: &HsvImage,
        x0: usize,
        y0: usize,
        x1: usize,
        y1: usize,
        cw: usize,
        ch: usize,
    ) -> (f64, f64, f64) {
        let img_h = hsv_img.height;
        let img_w = hsv_img.width;
        let min_dim = cw.min(ch);
        let strip_w = if min_dim < 68 { 1 } else { 2 };
        let search = (((min_dim as f64) * 0.042).round() as usize).clamp(2, 5);
        let trim_x = (((cw as f64) * 0.16) as usize).max(4);
        let trim_y = (((ch as f64) * 0.16) as usize).max(4);

        let mut hs = Vec::new();
        let mut ss = Vec::new();
        let mut vs = Vec::new();

        let xa = x0 + trim_x;
        let xb = x1.saturating_sub(trim_x);
        if xb > xa + 4 {
            if let Some((by1, _)) = Self::find_bright_row(hsv_img, y0, search, xa, xb, strip_w) {
                let ye = (by1 + strip_w).min(img_h);
                Self::push_strip(hsv_img, xa, by1, xb, ye, &mut hs, &mut ss, &mut vs);
            }
            if let Some((by2, _)) =
                Self::find_bright_row(hsv_img, y1.saturating_sub(strip_w), search, xa, xb, strip_w)
            {
                let ye = (by2 + strip_w).min(img_h);
                Self::push_strip(hsv_img, xa, by2, xb, ye, &mut hs, &mut ss, &mut vs);
            }
        }

        let ya = y0 + trim_y;
        let yb = y1.saturating_sub(trim_y);
        if yb > ya + 4 {
            if let Some((bx1, _)) = Self::find_bright_col(hsv_img, x0, search, ya, yb, strip_w) {
                let xe = (bx1 + strip_w).min(img_w);
                Self::push_strip(hsv_img, bx1, ya, xe, yb, &mut hs, &mut ss, &mut vs);
            }
            if let Some((bx2, _)) =
                Self::find_bright_col(hsv_img, x1.saturating_sub(strip_w), search, ya, yb, strip_w)
            {
                let xe = (bx2 + strip_w).min(img_w);
                Self::push_strip(hsv_img, bx2, ya, xe, yb, &mut hs, &mut ss, &mut vs);
            }
        }

        if vs.is_empty() {
            return (0.0, 0.0, 0.0);
        }
        (median_u8(&vs), median_u8(&hs), median_u8(&ss))
    }

    #[allow(clippy::too_many_arguments)]
    fn classify_dashed_border(
        &self,
        hsv_img: &HsvImage,
        x0: usize,
        y0: usize,
        x1: usize,
        y1: usize,
        cw: usize,
        ch: usize,
    ) -> (Rarity, (usize, usize, usize), f64, f64, usize) {
        let img_h = hsv_img.height;
        let img_w = hsv_img.width;
        let min_dim = cw.min(ch);
        let strip_w = if min_dim < 68 { 1 } else { 2 };
        let search = (((min_dim as f64) * 0.042).round() as usize).clamp(2, 5);
        let trim_x = (((cw as f64) * 0.14) as usize).max(4);
        let trim_y = (((ch as f64) * 0.14) as usize).max(4);

        let mut hs = Vec::new();
        let mut ss = Vec::new();
        let mut vs = Vec::new();
        let mut peak_vs = Vec::with_capacity(4);

        let xa = x0 + trim_x;
        let xb = x1.saturating_sub(trim_x);
        if xb > xa + 4 {
            if let Some((by1, bv1)) = Self::find_bright_row(hsv_img, y0, search, xa, xb, strip_w) {
                let ye = (by1 + strip_w).min(img_h);
                Self::push_strip(hsv_img, xa, by1, xb, ye, &mut hs, &mut ss, &mut vs);
                peak_vs.push(bv1);
            }
            if let Some((by2, bv2)) =
                Self::find_bright_row(hsv_img, y1.saturating_sub(strip_w), search, xa, xb, strip_w)
            {
                let ye = (by2 + strip_w).min(img_h);
                Self::push_strip(hsv_img, xa, by2, xb, ye, &mut hs, &mut ss, &mut vs);
                peak_vs.push(bv2);
            }
        }

        let ya = y0 + trim_y;
        let yb = y1.saturating_sub(trim_y);
        if yb > ya + 4 {
            if let Some((bx1, bv1)) = Self::find_bright_col(hsv_img, x0, search, ya, yb, strip_w) {
                let xe = (bx1 + strip_w).min(img_w);
                Self::push_strip(hsv_img, bx1, ya, xe, yb, &mut hs, &mut ss, &mut vs);
                peak_vs.push(bv1);
            }
            if let Some((bx2, bv2)) =
                Self::find_bright_col(hsv_img, x1.saturating_sub(strip_w), search, ya, yb, strip_w)
            {
                let xe = (bx2 + strip_w).min(img_w);
                Self::push_strip(hsv_img, bx2, ya, xe, yb, &mut hs, &mut ss, &mut vs);
                peak_vs.push(bv2);
            }
        }

        if vs.is_empty() {
            return (Rarity::Unknown, (0, 0, 0), 0.0, 0.0, 0);
        }

        let mean_v = if peak_vs.is_empty() {
            0.0
        } else {
            peak_vs.iter().sum::<f64>() / (peak_vs.len() as f64)
        };
        let bright_sides = peak_vs.iter().filter(|&&pv| pv >= 74.0).count();

        let v_floor = percentile_u8(&vs, 60.0).max(86.0);

        let mut n_yellow = 0usize;
        let mut n_red = 0usize;
        let mut n_gray = 0usize;

        for i in 0..vs.len() {
            let v = vs[i] as f64;
            if v < v_floor {
                continue;
            }
            let h = hs[i];
            let s = ss[i];
            let is_y = ((10..=21).contains(&h) && s >= 84) || ((22..=36).contains(&h) && s >= 60);
            let is_r = (h <= 9 || h >= 156) && s >= 64;
            let is_g = !is_y && !is_r && (s < 64 || ((11..=21).contains(&h) && s < 80));

            if is_y {
                n_yellow += 1;
            }
            if is_r {
                n_red += 1;
            }
            if is_g {
                n_gray += 1;
            }
        }

        let total_matched = n_yellow + n_red + n_gray;
        let min_matched = (((vs.len() as f64) * 0.10) as usize).max(8);
        if total_matched < min_matched {
            return (
                Rarity::Unknown,
                (n_yellow, n_red, n_gray),
                mean_v,
                0.0,
                bright_sides,
            );
        }

        let mut counts = [
            (n_yellow, Rarity::Yellow),
            (n_red, Rarity::Red),
            (n_gray, Rarity::Gray),
        ];
        counts.sort_by(|a, b| b.0.cmp(&a.0));
        let (winner_cnt, winner_rarity) = counts[0];
        let second_cnt = counts[1].0;

        let denom = total_matched.max(1) as f64;
        let purity = (winner_cnt as f64) / denom;
        let margin = ((winner_cnt - second_cnt) as f64) / denom;
        let conf = (0.5 * purity + 0.5 * margin).min(0.99);

        (
            winner_rarity,
            (n_yellow, n_red, n_gray),
            mean_v,
            conf,
            bright_sides,
        )
    }

    #[allow(clippy::too_many_arguments)]
    fn push_strip(
        hsv_img: &HsvImage,
        x0: usize,
        y0: usize,
        x1: usize,
        y1: usize,
        hs: &mut Vec<u8>,
        ss: &mut Vec<u8>,
        vs: &mut Vec<u8>,
    ) {
        for y in y0..y1 {
            let row = y * hsv_img.width;
            for x in x0..x1 {
                let o = (row + x) * 3;
                hs.push(hsv_img.data[o]);
                ss.push(hsv_img.data[o + 1]);
                vs.push(hsv_img.data[o + 2]);
            }
        }
    }

    pub fn find_bright_row(
        hsv_img: &HsvImage,
        y_nom: usize,
        search: usize,
        xa: usize,
        xb: usize,
        strip_w: usize,
    ) -> Option<(usize, f64)> {
        if hsv_img.height < strip_w || xb <= xa {
            return None;
        }
        let lo = y_nom.saturating_sub(search);
        let hi = (y_nom + search).min(hsv_img.height - strip_w);
        if hi < lo {
            return None;
        }
        let n_rows = hi + strip_w - lo;
        let width_f = (xb - xa) as f64;
        let mut row_means = Vec::with_capacity(n_rows);
        for y in lo..(hi + strip_w) {
            let row = y * hsv_img.width;
            let mut sum = 0u64;
            for x in xa..xb {
                sum += hsv_img.data[(row + x) * 3 + 2] as u64;
            }
            row_means.push((sum as f64) / width_f);
        }

        if strip_w == 1 {
            let mut best_i = 0usize;
            let mut best_v = row_means[0];
            for (i, &v) in row_means.iter().enumerate().skip(1) {
                if v > best_v {
                    best_v = v;
                    best_i = i;
                }
            }
            return Some((lo + best_i, best_v));
        }

        let mut best_i = 0usize;
        let mut best_v = 0.5 * (row_means[0] + row_means[1]);
        for i in 1..(row_means.len() - 1) {
            let pv = 0.5 * (row_means[i] + row_means[i + 1]);
            if pv > best_v {
                best_v = pv;
                best_i = i;
            }
        }
        Some((lo + best_i, best_v))
    }

    pub fn find_bright_col(
        hsv_img: &HsvImage,
        x_nom: usize,
        search: usize,
        ya: usize,
        yb: usize,
        strip_w: usize,
    ) -> Option<(usize, f64)> {
        if hsv_img.width < strip_w || yb <= ya {
            return None;
        }
        let lo = x_nom.saturating_sub(search);
        let hi = (x_nom + search).min(hsv_img.width - strip_w);
        if hi < lo {
            return None;
        }
        let n_cols = hi + strip_w - lo;
        let height_f = (yb - ya) as f64;
        let mut col_means = vec![0.0f64; n_cols];
        for y in ya..yb {
            let row = y * hsv_img.width;
            for (ci, x) in (lo..(hi + strip_w)).enumerate() {
                col_means[ci] += hsv_img.data[(row + x) * 3 + 2] as f64;
            }
        }
        for v in &mut col_means {
            *v /= height_f;
        }

        if strip_w == 1 {
            let mut best_i = 0usize;
            let mut best_v = col_means[0];
            for (i, &v) in col_means.iter().enumerate().skip(1) {
                if v > best_v {
                    best_v = v;
                    best_i = i;
                }
            }
            return Some((lo + best_i, best_v));
        }

        let mut best_i = 0usize;
        let mut best_v = 0.5 * (col_means[0] + col_means[1]);
        for i in 1..(col_means.len() - 1) {
            let pv = 0.5 * (col_means[i] + col_means[i + 1]);
            if pv > best_v {
                best_v = pv;
                best_i = i;
            }
        }
        Some((lo + best_i, best_v))
    }

    /// Classify all 30 cells in `bgr_img`. Returns `(debug_infos, valid_cell_count)`.
    pub fn classify_board(
        &self,
        bgr_img: &BgrImage,
        cell_rects: &[(i32, i32, i32, i32)],
    ) -> (Vec<CellDebugInfo>, usize) {
        if bgr_img.is_empty() {
            return (
                vec![CellDebugInfo::invalid_occluded(0.0); cell_rects.len()],
                0,
            );
        }
        let hsv = bgr_img.to_hsv();
        let mut infos = Vec::with_capacity(cell_rects.len());
        let mut valid_count = 0usize;
        for &(cx0, cy0, cx1, cy1) in cell_rects {
            let info = self.classify_cell(&hsv, cx0, cy0, cx1, cy1);
            if info.valid_lottery_cell {
                valid_count += 1;
            }
            infos.push(info);
        }
        (infos, valid_count)
    }
}

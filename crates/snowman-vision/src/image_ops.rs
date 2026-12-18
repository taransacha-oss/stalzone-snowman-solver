//! Pure-Rust OpenCV-compatible image buffers and computer vision primitives
//! (BGR/BGRA/HSV/Gray conversion, INTER_AREA resize, 3x3 Gaussian blur, 3x3 Sobel,
//! 7x7 max dilation, integral images, and O(N) histogram median/percentile).

use std::cmp::Ordering;

/// Contiguous 3-channel BGR `u8` image (OpenCV channel order: `[B, G, R]`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BgrImage {
    pub width: usize,
    pub height: usize,
    pub data: Vec<u8>, // length == width * height * 3
}

/// Contiguous 3-channel OpenCV-scale HSV `u8` image (`H in 0..=179`, `S in 0..=255`, `V in 0..=255`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HsvImage {
    pub width: usize,
    pub height: usize,
    pub data: Vec<u8>, // length == width * height * 3
}

impl BgrImage {
    pub fn new(width: usize, height: usize, data: Vec<u8>) -> Result<Self, String> {
        let expected = width
            .checked_mul(height)
            .and_then(|n| n.checked_mul(3))
            .ok_or_else(|| "Image dimensions overflow".to_string())?;
        if data.len() != expected {
            return Err(format!(
                "Expected {expected} BGR bytes for {width}x{height}, got {}",
                data.len()
            ));
        }
        Ok(Self {
            width,
            height,
            data,
        })
    }

    pub fn filled(width: usize, height: usize, bgr: [u8; 3]) -> Self {
        let n = width * height;
        let mut data = Vec::with_capacity(n * 3);
        for _ in 0..n {
            data.extend_from_slice(&bgr);
        }
        Self {
            width,
            height,
            data,
        }
    }

    /// Construct a contiguous BGR image from top-down 4-channel BGRA bytes.
    pub fn from_bgra(width: usize, height: usize, bgra: &[u8]) -> Result<Self, String> {
        let n = width
            .checked_mul(height)
            .ok_or_else(|| "Image dimensions overflow".to_string())?;
        if bgra.len() < n * 4 {
            return Err(format!(
                "BGRA buffer too small: need {}, got {}",
                n * 4,
                bgra.len()
            ));
        }
        let mut data = vec![0u8; n * 3];
        for i in 0..n {
            let s = i * 4;
            let d = i * 3;
            data[d] = bgra[s];
            data[d + 1] = bgra[s + 1];
            data[d + 2] = bgra[s + 2];
        }
        Ok(Self {
            width,
            height,
            data,
        })
    }

    /// Construct a contiguous BGR image from contiguous RGB bytes (e.g. from `image` crate).
    pub fn from_rgb(width: usize, height: usize, rgb: &[u8]) -> Result<Self, String> {
        let n = width
            .checked_mul(height)
            .ok_or_else(|| "Image dimensions overflow".to_string())?;
        if rgb.len() < n * 3 {
            return Err("RGB buffer too small".to_string());
        }
        let mut data = vec![0u8; n * 3];
        for i in 0..n {
            let o = i * 3;
            data[o] = rgb[o + 2];
            data[o + 1] = rgb[o + 1];
            data[o + 2] = rgb[o];
        }
        Ok(Self {
            width,
            height,
            data,
        })
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        self.width == 0 || self.height == 0
    }

    #[inline]
    pub fn pixel(&self, x: usize, y: usize) -> [u8; 3] {
        let o = (y * self.width + x) * 3;
        [self.data[o], self.data[o + 1], self.data[o + 2]]
    }

    #[inline]
    pub fn set_pixel(&mut self, x: usize, y: usize, bgr: [u8; 3]) {
        let o = (y * self.width + x) * 3;
        self.data[o] = bgr[0];
        self.data[o + 1] = bgr[1];
        self.data[o + 2] = bgr[2];
    }

    /// Extract sub-rectangle `[x0..x1) x [y0..y1)`.
    pub fn crop(&self, x0: usize, y0: usize, x1: usize, y1: usize) -> Self {
        let x0 = x0.min(self.width);
        let x1 = x1.min(self.width).max(x0);
        let y0 = y0.min(self.height);
        let y1 = y1.min(self.height).max(y0);
        let w = x1 - x0;
        let h = y1 - y0;
        let mut out = vec![0u8; w * h * 3];
        let row_bytes = w * 3;
        for row in 0..h {
            let src_start = ((y0 + row) * self.width + x0) * 3;
            let dst_start = row * row_bytes;
            out[dst_start..dst_start + row_bytes]
                .copy_from_slice(&self.data[src_start..src_start + row_bytes]);
        }
        Self {
            width: w,
            height: h,
            data: out,
        }
    }

    /// OpenCV-compatible `cv2.cvtColor(BGR, COLOR_BGR2GRAY)` using BT.601 weights
    /// (`0.114*B + 0.587*G + 0.299*R`).
    pub fn to_gray_f32(&self) -> Vec<f32> {
        let n = self.width * self.height;
        let mut out = Vec::with_capacity(n);
        for chunk in self.data.chunks_exact(3) {
            let b = chunk[0] as f32;
            let g = chunk[1] as f32;
            let r = chunk[2] as f32;
            // Exact OpenCV fixed-point rounding approximation
            out.push((0.114 * b + 0.587 * g + 0.299 * r).round());
        }
        out
    }

    /// OpenCV-compatible `cv2.cvtColor(BGR, COLOR_BGR2HSV)` (`H in 0..=179`, `S in 0..=255`, `V in 0..=255`).
    pub fn to_hsv(&self) -> HsvImage {
        let n = self.width * self.height;
        let mut out = vec![0u8; n * 3];
        for (i, chunk) in self.data.chunks_exact(3).enumerate() {
            let (h, s, v) = bgr_to_hsv_opencv(chunk[0], chunk[1], chunk[2]);
            let o = i * 3;
            out[o] = h;
            out[o + 1] = s;
            out[o + 2] = v;
        }
        HsvImage {
            width: self.width,
            height: self.height,
            data: out,
        }
    }

    /// OpenCV-compatible `INTER_AREA` downscale (or bilinear upscale if target is larger).
    pub fn resize_area(&self, dst_w: usize, dst_h: usize) -> Self {
        if dst_w == 0 || dst_h == 0 || self.is_empty() {
            return Self {
                width: dst_w,
                height: dst_h,
                data: vec![0u8; dst_w * dst_h * 3],
            };
        }
        if dst_w == self.width && dst_h == self.height {
            return self.clone();
        }
        if dst_w > self.width || dst_h > self.height {
            return self.resize_bilinear(dst_w, dst_h);
        }

        let sx = (self.width as f64) / (dst_w as f64);
        let sy = (self.height as f64) / (dst_h as f64);
        let mut out = vec![0u8; dst_w * dst_h * 3];

        for dy in 0..dst_h {
            let y0f = (dy as f64) * sy;
            let y1f = ((dy + 1) as f64) * sy;
            let yi0 = (y0f.floor() as usize).min(self.height - 1);
            let yi1 = (y1f.ceil() as usize).min(self.height);

            for dx in 0..dst_w {
                let x0f = (dx as f64) * sx;
                let x1f = ((dx + 1) as f64) * sx;
                let xi0 = (x0f.floor() as usize).min(self.width - 1);
                let xi1 = (x1f.ceil() as usize).min(self.width);

                let mut sb = 0.0f64;
                let mut sg = 0.0f64;
                let mut sr = 0.0f64;
                let mut sw = 0.0f64;

                for y in yi0..yi1 {
                    let wy = (y1f.min((y + 1) as f64) - y0f.max(y as f64)).max(0.0);
                    let row_off = y * self.width;
                    for x in xi0..xi1 {
                        let wx = (x1f.min((x + 1) as f64) - x0f.max(x as f64)).max(0.0);
                        let w = wx * wy;
                        let o = (row_off + x) * 3;
                        sb += (self.data[o] as f64) * w;
                        sg += (self.data[o + 1] as f64) * w;
                        sr += (self.data[o + 2] as f64) * w;
                        sw += w;
                    }
                }
                let inv = if sw > 0.0 { 1.0 / sw } else { 0.0 };
                let d = (dy * dst_w + dx) * 3;
                out[d] = (sb * inv).round().clamp(0.0, 255.0) as u8;
                out[d + 1] = (sg * inv).round().clamp(0.0, 255.0) as u8;
                out[d + 2] = (sr * inv).round().clamp(0.0, 255.0) as u8;
            }
        }

        Self {
            width: dst_w,
            height: dst_h,
            data: out,
        }
    }

    pub fn resize_bilinear(&self, dst_w: usize, dst_h: usize) -> Self {
        let mut out = vec![0u8; dst_w * dst_h * 3];
        let sx = (self.width as f64) / (dst_w as f64);
        let sy = (self.height as f64) / (dst_h as f64);

        for dy in 0..dst_h {
            let fy = ((dy as f64 + 0.5) * sy - 0.5).clamp(0.0, (self.height - 1) as f64);
            let y0 = fy.floor() as usize;
            let y1 = (y0 + 1).min(self.height - 1);
            let wy = fy - (y0 as f64);

            for dx in 0..dst_w {
                let fx = ((dx as f64 + 0.5) * sx - 0.5).clamp(0.0, (self.width - 1) as f64);
                let x0 = fx.floor() as usize;
                let x1 = (x0 + 1).min(self.width - 1);
                let wx = fx - (x0 as f64);

                let p00 = (y0 * self.width + x0) * 3;
                let p10 = (y0 * self.width + x1) * 3;
                let p01 = (y1 * self.width + x0) * 3;
                let p11 = (y1 * self.width + x1) * 3;
                let d = (dy * dst_w + dx) * 3;

                for ch in 0..3 {
                    let top = (self.data[p00 + ch] as f64) * (1.0 - wx)
                        + (self.data[p10 + ch] as f64) * wx;
                    let bot = (self.data[p01 + ch] as f64) * (1.0 - wx)
                        + (self.data[p11 + ch] as f64) * wx;
                    let val = top * (1.0 - wy) + bot * wy;
                    out[d + ch] = val.round().clamp(0.0, 255.0) as u8;
                }
            }
        }
        Self {
            width: dst_w,
            height: dst_h,
            data: out,
        }
    }
}

/// Exact OpenCV 8-bit `BGR -> HSV` pixel conversion (`H in 0..=179`, `S in 0..=255`, `V in 0..=255`).
#[inline]
pub fn bgr_to_hsv_opencv(b: u8, g: u8, r: u8) -> (u8, u8, u8) {
    let bf = b as i32;
    let gf = g as i32;
    let rf = r as i32;
    let vmax = rf.max(gf).max(bf);
    let vmin = rf.min(gf).min(bf);
    let diff = vmax - vmin;

    let v = vmax as u8;
    if vmax == 0 || diff == 0 {
        return (0, 0, v);
    }

    // OpenCV: S = round(255 * diff / vmax)
    let s = ((diff * 255 + (vmax >> 1)) / vmax).clamp(0, 255) as u8;

    // OpenCV: H_deg in [0, 360), H = round(H_deg / 2) in 0..=179
    let h_deg = if vmax == rf {
        60.0 * ((gf - bf) as f32) / (diff as f32)
    } else if vmax == gf {
        120.0 + 60.0 * ((bf - rf) as f32) / (diff as f32)
    } else {
        240.0 + 60.0 * ((rf - gf) as f32) / (diff as f32)
    };
    let h_deg = if h_deg < 0.0 { h_deg + 360.0 } else { h_deg };
    let mut h = (h_deg * 0.5).round() as i32;
    if h >= 180 {
        h -= 180;
    }
    (h.clamp(0, 179) as u8, s, v)
}

/// Separable 3x3 Gaussian blur with `sigma = 0.7` (replicate border).
pub fn gaussian_blur_3x3(src: &[f32], w: usize, h: usize) -> Vec<f32> {
    // Normalized exp(-x^2 / (2 * 0.7^2)) for x in {-1, 0, 1}
    let k0 = (-1.0f32 / (2.0 * 0.7 * 0.7)).exp();
    let k1 = 1.0f32;
    let norm = 1.0 / (2.0 * k0 + k1);
    let w_side = k0 * norm;
    let w_mid = k1 * norm;

    let mut tmp = vec![0.0f32; w * h];
    for y in 0..h {
        let row = y * w;
        for x in 0..w {
            let xm = x.saturating_sub(1);
            let xp = (x + 1).min(w - 1);
            tmp[row + x] =
                w_side * src[row + xm] + w_mid * src[row + x] + w_side * src[row + xp];
        }
    }

    let mut out = vec![0.0f32; w * h];
    for y in 0..h {
        let ym = y.saturating_sub(1) * w;
        let yc = y * w;
        let yp = (y + 1).min(h - 1) * w;
        for x in 0..w {
            out[yc + x] = w_side * tmp[ym + x] + w_mid * tmp[yc + x] + w_side * tmp[yp + x];
        }
    }
    out
}

/// Compute `(|Sobel_x|, |Sobel_y|)` with `ksize = 3` (reflect101/clamp border).
pub fn sobel_3x3_abs(src: &[f32], w: usize, h: usize) -> (Vec<f32>, Vec<f32>) {
    let mut gx = vec![0.0f32; w * h];
    let mut gy = vec![0.0f32; w * h];
    if w < 2 || h < 2 {
        return (gx, gy);
    }

    let reflect = |idx: isize, len: usize| -> usize {
        if idx < 0 {
            (-idx).min((len - 1) as isize) as usize
        } else if (idx as usize) >= len {
            let over = idx as usize - (len - 1);
            (len - 1).saturating_sub(over)
        } else {
            idx as usize
        }
    };

    for y in 0..h {
        let ym = reflect(y as isize - 1, h) * w;
        let yc = y * w;
        let yp = reflect(y as isize + 1, h) * w;
        for x in 0..w {
            let xm = reflect(x as isize - 1, w);
            let xp = reflect(x as isize + 1, w);

            let tl = src[ym + xm];
            let tc = src[ym + x];
            let tr = src[ym + xp];
            let ml = src[yc + xm];
            let mr = src[yc + xp];
            let bl = src[yp + xm];
            let bc = src[yp + x];
            let br = src[yp + xp];

            let dx = (tr + 2.0 * mr + br) - (tl + 2.0 * ml + bl);
            let dy = (bl + 2.0 * bc + br) - (tl + 2.0 * tc + tr);
            gx[yc + x] = dx.abs();
            gy[yc + x] = dy.abs();
        }
    }

    (gx, gy)
}

/// Separable 7x7 rectangular dilation (max filter) on `f32` image.
pub fn dilate_7x7(src: &[f32], w: usize, h: usize) -> Vec<f32> {
    let mut tmp = vec![0.0f32; w * h];
    for y in 0..h {
        let row = y * w;
        for x in 0..w {
            let lo = x.saturating_sub(3);
            let hi = (x + 3).min(w - 1);
            let mut m = src[row + lo];
            for xi in (lo + 1)..=hi {
                let v = src[row + xi];
                if v > m {
                    m = v;
                }
            }
            tmp[row + x] = m;
        }
    }

    let mut out = vec![0.0f32; w * h];
    for y in 0..h {
        let lo = y.saturating_sub(3);
        let hi = (y + 3).min(h - 1);
        for x in 0..w {
            let mut m = tmp[lo * w + x];
            for yi in (lo + 1)..=hi {
                let v = tmp[yi * w + x];
                if v > m {
                    m = v;
                }
            }
            out[y * w + x] = m;
        }
    }
    out
}

/// 2D integral image of size `(h + 1) * (w + 1)` stored row-major.
pub struct IntegralImage {
    pub stride: usize, // w + 1
    pub data: Vec<f64>,
}

impl IntegralImage {
    pub fn build(src: &[f32], w: usize, h: usize) -> Self {
        let stride = w + 1;
        let mut data = vec![0.0f64; (h + 1) * stride];
        for y in 0..h {
            let mut row_acc = 0.0f64;
            let src_row = y * w;
            let prev_row = y * stride;
            let cur_row = (y + 1) * stride;
            for x in 0..w {
                row_acc += src[src_row + x] as f64;
                data[cur_row + x + 1] = data[prev_row + x + 1] + row_acc;
            }
        }
        Self { stride, data }
    }

    #[inline]
    pub fn rect_mean(&self, x0: usize, y0: usize, w: usize, h: usize) -> f64 {
        if w == 0 || h == 0 {
            return 0.0;
        }
        let x1 = x0 + w;
        let y1 = y0 + h;
        let total = self.data[y1 * self.stride + x1]
            - self.data[y0 * self.stride + x1]
            - self.data[y1 * self.stride + x0]
            + self.data[y0 * self.stride + x0];
        total / ((w * h) as f64)
    }
}

/// Linear-interpolated percentile matching `numpy.percentile(vals, pct)`.
pub fn percentile_f32(vals: &[f32], pct: f64) -> f64 {
    if vals.is_empty() {
        return 0.0;
    }
    let mut copy = vals.to_vec();
    copy.sort_by(|a, b| a.partial_cmp(b).unwrap_or(Ordering::Equal));
    let n = copy.len();
    if n == 1 {
        return copy[0] as f64;
    }
    let pos = (pct / 100.0) * ((n - 1) as f64);
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    let frac = pos - (lo as f64);
    (copy[lo] as f64) * (1.0 - frac) + (copy[hi] as f64) * frac
}

/// Exact linear-interpolated percentile over a `u8` slice via O(N + 256) counting histogram
/// (matches `numpy.percentile(u8_arr, pct)` bit-for-bit!).
pub fn percentile_u8(vals: &[u8], pct: f64) -> f64 {
    let n = vals.len();
    if n == 0 {
        return 0.0;
    }
    let mut hist = [0usize; 256];
    for &v in vals {
        hist[v as usize] += 1;
    }
    if n == 1 {
        return vals[0] as f64;
    }
    let pos = (pct / 100.0) * ((n - 1) as f64);
    let lo_rank = pos.floor() as usize;
    let hi_rank = pos.ceil() as usize;
    let frac = pos - (lo_rank as f64);

    let mut acc = 0usize;
    let mut lo_val = 0u8;
    let mut hi_val = 0u8;
    let mut found_lo = false;
    for (v, &c) in hist.iter().enumerate() {
        if c == 0 {
            continue;
        }
        acc += c;
        if !found_lo && acc > lo_rank {
            lo_val = v as u8;
            found_lo = true;
        }
        if acc > hi_rank {
            hi_val = v as u8;
            break;
        }
    }
    (lo_val as f64) * (1.0 - frac) + (hi_val as f64) * frac
}

/// Exact O(N + 256) median over a `u8` slice (matches `numpy.median(u8_arr)`).
#[inline]
pub fn median_u8(vals: &[u8]) -> f64 {
    percentile_u8(vals, 50.0)
}

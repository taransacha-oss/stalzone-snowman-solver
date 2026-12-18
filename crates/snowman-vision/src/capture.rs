//! Fast passive Win32 GDI `BitBlt` screen capture with reusable DIBSection buffer
//! (`< 1.5 ms` full screen, `< 0.5 ms` ROI; read-only, zero hooks, zero process access).

use std::ffi::c_void;
use std::ptr;

use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, ReleaseDC,
    SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ,
    SRCCOPY,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    GetSystemMetrics, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN, SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
};

use crate::image_ops::BgrImage;

/// Reusable-buffer Win32 GDI `BitBlt` screen capturer.
///
/// Reuses the compatible DC and top-down 32bpp `DIBSection` across calls of identical
/// `(width, height)` so repeated ROI captures allocate zero GDI objects and complete in `< 0.5 ms`.
pub struct ScreenCapture {
    mem_dc: HDC,
    hbmp: HBITMAP,
    old_obj: HGDIOBJ,
    bits_ptr: *const u8,
    buf_w: i32,
    buf_h: i32,
}

// ScreenCapture owns its private GDI resources and requires `&mut self` for capture.
unsafe impl Send for ScreenCapture {}

impl Default for ScreenCapture {
    fn default() -> Self {
        Self::new()
    }
}

impl Drop for ScreenCapture {
    fn drop(&mut self) {
        self.release_resources();
    }
}

impl ScreenCapture {
    pub fn new() -> Self {
        Self {
            mem_dc: ptr::null_mut(),
            hbmp: ptr::null_mut(),
            old_obj: ptr::null_mut(),
            bits_ptr: ptr::null(),
            buf_w: 0,
            buf_h: 0,
        }
    }

    pub fn release_resources(&mut self) {
        unsafe {
            if !self.mem_dc.is_null() {
                if !self.old_obj.is_null() {
                    SelectObject(self.mem_dc, self.old_obj);
                    self.old_obj = ptr::null_mut();
                }
                if !self.hbmp.is_null() {
                    DeleteObject(self.hbmp);
                    self.hbmp = ptr::null_mut();
                }
                DeleteDC(self.mem_dc);
                self.mem_dc = ptr::null_mut();
            } else if !self.hbmp.is_null() {
                DeleteObject(self.hbmp);
                self.hbmp = ptr::null_mut();
            }
        }
        self.bits_ptr = ptr::null();
        self.buf_w = 0;
        self.buf_h = 0;
    }

    /// Return `(left, top, width, height)` of the primary monitor.
    pub fn primary_monitor_geometry(&self) -> (i32, i32, i32, i32) {
        unsafe {
            let w = GetSystemMetrics(SM_CXSCREEN).max(1);
            let h = GetSystemMetrics(SM_CYSCREEN).max(1);
            (0, 0, w, h)
        }
    }

    /// Return `(left, top, width, height)` of the combined virtual desktop across all monitors.
    pub fn virtual_screen_geometry(&self) -> (i32, i32, i32, i32) {
        unsafe {
            let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
            let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
            let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN);
            let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN);
            if vw > 0 && vh > 0 {
                (vx, vy, vw, vh)
            } else {
                self.primary_monitor_geometry()
            }
        }
    }

    fn ensure_buffer(&mut self, screen_dc: HDC, w: i32, h: i32) -> Result<(), String> {
        if !self.mem_dc.is_null()
            && !self.hbmp.is_null()
            && !self.bits_ptr.is_null()
            && self.buf_w == w
            && self.buf_h == h
        {
            return Ok(());
        }

        self.release_resources();

        unsafe {
            let mem_dc = CreateCompatibleDC(screen_dc);
            if mem_dc.is_null() {
                return Err("CreateCompatibleDC failed".to_string());
            }

            let mut bmi: BITMAPINFO = std::mem::zeroed();
            bmi.bmiHeader.biSize = std::mem::size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = w;
            bmi.bmiHeader.biHeight = -h; // Top-down DIB so row 0 is top of screen
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB;

            let mut bits: *mut c_void = ptr::null_mut();
            let hbmp = CreateDIBSection(
                mem_dc,
                &bmi,
                DIB_RGB_COLORS,
                &mut bits,
                ptr::null_mut(),
                0,
            );
            if hbmp.is_null() || bits.is_null() {
                DeleteDC(mem_dc);
                return Err("CreateDIBSection failed".to_string());
            }

            let old_obj = SelectObject(mem_dc, hbmp);
            self.mem_dc = mem_dc;
            self.hbmp = hbmp;
            self.old_obj = old_obj;
            self.bits_ptr = bits as *const u8;
            self.buf_w = w;
            self.buf_h = h;
            Ok(())
        }
    }

    /// Capture an in-bounds rectangle as contiguous BGRA bytes (`w * h * 4`).
    fn bitblt_raw_bgra(&mut self, x: i32, y: i32, w: i32, h: i32) -> Result<&[u8], String> {
        unsafe {
            let screen_dc = GetDC(ptr::null_mut());
            if screen_dc.is_null() {
                return Err("GetDC(NULL) failed".to_string());
            }
            let prep = self.ensure_buffer(screen_dc, w, h);
            if let Err(e) = prep {
                ReleaseDC(ptr::null_mut(), screen_dc);
                return Err(e);
            }
            let ok = BitBlt(self.mem_dc, 0, 0, w, h, screen_dc, x, y, SRCCOPY);
            ReleaseDC(ptr::null_mut(), screen_dc);
            if ok == 0 {
                return Err(format!("BitBlt failed for ({x}, {y}, {w}, {h})"));
            }
            let byte_len = (w as usize) * (h as usize) * 4;
            Ok(std::slice::from_raw_parts(self.bits_ptr, byte_len))
        }
    }

    /// Capture screen rectangle `(x, y, w, h)` as contiguous BGR `BgrImage`.
    ///
    /// - Returns `Err` if `w <= 0`, `h <= 0`, or the rectangle lies completely outside the virtual desktop.
    /// - If partially outside the virtual desktop, safely clamps the GDI grab to the valid intersection
    ///   and places it at the exact offset in a zero-padded `(w, h)` BGR image so coordinates remain exact.
    pub fn grab_region(&mut self, x: i32, y: i32, w: i32, h: i32) -> Result<BgrImage, String> {
        if w <= 0 || h <= 0 {
            return Err(format!(
                "Capture region dimensions must be positive, got {w}x{h}"
            ));
        }

        let (vx, vy, vw, vh) = self.virtual_screen_geometry();
        let ix0 = x.max(vx);
        let iy0 = y.max(vy);
        let ix1 = (x + w).min(vx + vw);
        let iy1 = (y + h).min(vy + vh);
        if ix1 <= ix0 || iy1 <= iy0 {
            return Err(format!(
                "Capture region ({x}, {y}, {w}, {h}) lies outside virtual screen ({vx}, {vy}, {vw}, {vh})"
            ));
        }

        let cw = ix1 - ix0;
        let ch = iy1 - iy0;
        let bgra = self.bitblt_raw_bgra(ix0, iy0, cw, ch)?;

        if ix0 == x && iy0 == y && cw == w && ch == h {
            return BgrImage::from_bgra(w as usize, h as usize, bgra);
        }

        // Partially out-of-bounds: place valid sub-rect into zero-padded (w, h) BGR image
        let uw = w as usize;
        let uh = h as usize;
        let ucw = cw as usize;
        let uch = ch as usize;
        let off_x = (ix0 - x) as usize;
        let off_y = (iy0 - y) as usize;
        let mut out = vec![0u8; uw * uh * 3];
        for row in 0..uch {
            let src_row = row * ucw * 4;
            let dst_row = ((off_y + row) * uw + off_x) * 3;
            for col in 0..ucw {
                let s = src_row + col * 4;
                let d = dst_row + col * 3;
                out[d] = bgra[s];
                out[d + 1] = bgra[s + 1];
                out[d + 2] = bgra[s + 2];
            }
        }
        BgrImage::new(uw, uh, out)
    }

    /// Capture screen rectangle `(x, y, w, h)` as contiguous BGRA bytes (`w * h * 4`).
    pub fn grab_region_bgra(&mut self, x: i32, y: i32, w: i32, h: i32) -> Result<Vec<u8>, String> {
        if w <= 0 || h <= 0 {
            return Err(format!(
                "Capture region dimensions must be positive, got {w}x{h}"
            ));
        }
        let (vx, vy, vw, vh) = self.virtual_screen_geometry();
        let ix0 = x.max(vx);
        let iy0 = y.max(vy);
        let ix1 = (x + w).min(vx + vw);
        let iy1 = (y + h).min(vy + vh);
        if ix1 <= ix0 || iy1 <= iy0 {
            return Err(format!(
                "Capture region ({x}, {y}, {w}, {h}) lies outside virtual screen ({vx}, {vy}, {vw}, {vh})"
            ));
        }
        let cw = ix1 - ix0;
        let ch = iy1 - iy0;
        let bgra = self.bitblt_raw_bgra(ix0, iy0, cw, ch)?;
        if ix0 == x && iy0 == y && cw == w && ch == h {
            return Ok(bgra.to_vec());
        }
        let uw = w as usize;
        let uh = h as usize;
        let ucw = cw as usize;
        let uch = ch as usize;
        let off_x = (ix0 - x) as usize;
        let off_y = (iy0 - y) as usize;
        let mut out = vec![0u8; uw * uh * 4];
        for row in 0..uch {
            let src_start = row * ucw * 4;
            let dst_start = ((off_y + row) * uw + off_x) * 4;
            out[dst_start..dst_start + ucw * 4]
                .copy_from_slice(&bgra[src_start..src_start + ucw * 4]);
        }
        Ok(out)
    }

    /// Capture the full primary monitor and return `(BgrImage, (left, top, w, h))`.
    pub fn grab_primary_screen(&mut self) -> Result<(BgrImage, (i32, i32, i32, i32)), String> {
        let geom = self.primary_monitor_geometry();
        let img = self.grab_region(geom.0, geom.1, geom.2, geom.3)?;
        Ok((img, geom))
    }
}

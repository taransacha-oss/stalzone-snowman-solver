//! Passive Win32 window, layered attribute, display affinity, DPI, and monitor helpers.
//!
//! Strictly uses standard documented Windows desktop APIs only.

use std::ffi::c_void;
use std::mem::size_of;
use std::ptr::{null, null_mut};

use windows_sys::Win32::Foundation::{HWND, POINT, RECT};
use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, GetMonitorInfoW,
    MonitorFromPoint, ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB,
    DIB_RGB_COLORS, MONITORINFO, MONITOR_DEFAULTTONEAREST, MONITOR_DEFAULTTOPRIMARY, SRCCOPY,
};
use windows_sys::Win32::UI::HiDpi::GetDpiForWindow;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    GetSystemMetrics, GetWindowDisplayAffinity, GetWindowLongPtrW, SetLayeredWindowAttributes,
    SetWindowDisplayAffinity, SetWindowLongPtrW, SetWindowPos, GWL_EXSTYLE, HWND_TOPMOST,
    LWA_ALPHA, LWA_COLORKEY, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN, SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SWP_FRAMECHANGED, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE,
    WDA_EXCLUDEFROMCAPTURE, WDA_NONE, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST, WS_EX_TRANSPARENT,
};

/// Rare near-black chroma key color RGB(1, 2, 3) used for LWA_COLORKEY transparency.
/// Using LWA_COLORKEY | LWA_ALPHA (rather than UpdateLayeredWindow) allows Windows DWM
/// to honor SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) reliably on Windows 10/11.
pub const OVERLAY_CHROMA_RGB: (u8, u8, u8) = (1, 2, 3);

/// Win32 COLORREF (0x00BBGGRR) for RGB(1, 2, 3).
pub const OVERLAY_CHROMA_COLORREF: u32 = (OVERLAY_CHROMA_RGB.0 as u32)
    | ((OVERLAY_CHROMA_RGB.1 as u32) << 8)
    | ((OVERLAY_CHROMA_RGB.2 as u32) << 16);

/// Win32 WDA_NONE constant (0x00).
pub const DISPLAY_AFFINITY_NONE: u32 = WDA_NONE;

/// Win32 WDA_EXCLUDEFROMCAPTURE constant (0x11).
pub const DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE: u32 = WDA_EXCLUDEFROMCAPTURE;

/// Encode a Rust &str into a NUL-terminated UTF-16 vector for Win32 `*W` APIs.
pub fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

/// Convert float opacity [0.30..=1.0] into Win32 layered alpha byte.
pub fn opacity_to_alpha(opacity: f32, min_alpha: u8) -> u8 {
    let clamped = if opacity.is_finite() {
        opacity.clamp(0.0, 1.0)
    } else {
        0.94
    };
    let byte = (clamped * 255.0).round() as i32;
    byte.clamp(min_alpha as i32, 255) as u8
}

/// Apply click-through, color-key transparent, topmost, non-activating, and
/// `WDA_EXCLUDEFROMCAPTURE` flags to an overlay `HWND`.
///
/// Returns `(layered_ok, exclude_from_capture_ok)`.
pub fn apply_overlay_window_flags(hwnd_raw: isize, opacity: f32) -> (bool, bool) {
    if hwnd_raw == 0 {
        return (false, false);
    }
    let hwnd = hwnd_raw as HWND;
    let alpha = opacity_to_alpha(opacity, 80);

    unsafe {
        let cur_style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        let new_style = cur_style
            | (WS_EX_LAYERED
                | WS_EX_TRANSPARENT
                | WS_EX_NOACTIVATE
                | WS_EX_TOOLWINDOW
                | WS_EX_TOPMOST) as isize;
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_style);
        SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        );
        let layered_ok = SetLayeredWindowAttributes(
            hwnd,
            OVERLAY_CHROMA_COLORREF,
            alpha,
            LWA_COLORKEY | LWA_ALPHA,
        ) != 0;
        let cap_ok = SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE) != 0;
        (layered_ok, cap_ok)
    }
}

/// Update uniform alpha on a color-keyed lottery overlay window.
pub fn update_overlay_alpha(hwnd_raw: isize, opacity: f32) -> bool {
    if hwnd_raw == 0 {
        return false;
    }
    let hwnd = hwnd_raw as HWND;
    let alpha = opacity_to_alpha(opacity, 80);
    unsafe {
        SetLayeredWindowAttributes(
            hwnd,
            OVERLAY_CHROMA_COLORREF,
            alpha,
            LWA_COLORKEY | LWA_ALPHA,
        ) != 0
    }
}

/// Apply uniform `WS_EX_LAYERED` + `LWA_ALPHA` opacity to a standard window (e.g., Map Overlay).
pub fn set_window_layered_opacity(hwnd_raw: isize, opacity: f32) -> bool {
    if hwnd_raw == 0 {
        return false;
    }
    let hwnd = hwnd_raw as HWND;
    let alpha = opacity_to_alpha(opacity, 76); // ~30% min
    unsafe {
        let cur_style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        if (cur_style & (WS_EX_LAYERED as isize)) == 0 {
            SetWindowLongPtrW(hwnd, GWL_EXSTYLE, cur_style | (WS_EX_LAYERED as isize));
            SetWindowPos(
                hwnd,
                null_mut(),
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            );
        }
        SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA) != 0
    }
}

/// Toggle Ghost click-through (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`) on a window (e.g., Map Overlay).
pub fn set_window_click_through(hwnd_raw: isize, enabled: bool) -> bool {
    if hwnd_raw == 0 {
        return false;
    }
    let hwnd = hwnd_raw as HWND;
    unsafe {
        let cur_style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        let mask = (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE) as isize;
        let new_style = if enabled {
            cur_style | (WS_EX_LAYERED as isize) | mask
        } else {
            cur_style & !mask
        };
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_style);
        SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        ) != 0
    }
}

/// Enable or disable `WDA_EXCLUDEFROMCAPTURE` on a window.
pub fn set_window_exclude_from_capture(hwnd_raw: isize, exclude: bool) -> bool {
    if hwnd_raw == 0 {
        return false;
    }
    let hwnd = hwnd_raw as HWND;
    let flag = if exclude {
        WDA_EXCLUDEFROMCAPTURE
    } else {
        WDA_NONE
    };
    unsafe { SetWindowDisplayAffinity(hwnd, flag) != 0 }
}

/// Query current Win32 `GetWindowDisplayAffinity` value for `hwnd` (returns `0` on failure).
pub fn get_window_display_affinity(hwnd_raw: isize) -> u32 {
    if hwnd_raw == 0 {
        return WDA_NONE;
    }
    let hwnd = hwnd_raw as HWND;
    let mut affinity: u32 = 0;
    unsafe {
        if GetWindowDisplayAffinity(hwnd, &mut affinity) != 0 {
            affinity
        } else {
            WDA_NONE
        }
    }
}

/// Return the DPI for `hwnd`, falling back to 96 if unavailable.
pub fn get_window_dpi(hwnd_raw: isize) -> u32 {
    if hwnd_raw == 0 {
        return 96;
    }
    let dpi = unsafe { GetDpiForWindow(hwnd_raw as HWND) };
    if dpi == 0 {
        96
    } else {
        dpi
    }
}

/// Return physical `(left, top, width, height)` of the primary monitor.
pub fn get_primary_monitor_rect() -> (i32, i32, i32, i32) {
    unsafe {
        let hmon = MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY);
        if !hmon.is_null() {
            let mut info = MONITORINFO {
                cbSize: size_of::<MONITORINFO>() as u32,
                rcMonitor: RECT {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                },
                rcWork: RECT {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                },
                dwFlags: 0,
            };
            if GetMonitorInfoW(hmon, &mut info) != 0 {
                let r = info.rcMonitor;
                return (r.left, r.top, (r.right - r.left).max(1), (r.bottom - r.top).max(1));
            }
        }
        let w = GetSystemMetrics(SM_CXSCREEN).max(1);
        let h = GetSystemMetrics(SM_CYSCREEN).max(1);
        (0, 0, w, h)
    }
}

/// Return physical `(left, top, width, height)` of the monitor nearest to `(phys_x, phys_y)`.
pub fn get_monitor_rect_for_point(phys_x: i32, phys_y: i32) -> (i32, i32, i32, i32) {
    unsafe {
        let hmon = MonitorFromPoint(POINT { x: phys_x, y: phys_y }, MONITOR_DEFAULTTONEAREST);
        if !hmon.is_null() {
            let mut info = MONITORINFO {
                cbSize: size_of::<MONITORINFO>() as u32,
                rcMonitor: RECT {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                },
                rcWork: RECT {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                },
                dwFlags: 0,
            };
            if GetMonitorInfoW(hmon, &mut info) != 0 {
                let r = info.rcMonitor;
                return (r.left, r.top, (r.right - r.left).max(1), (r.bottom - r.top).max(1));
            }
        }
    }
    get_primary_monitor_rect()
}

/// Return physical `(left, top, width, height)` of the entire virtual desktop.
pub fn get_virtual_screen_rect() -> (i32, i32, i32, i32) {
    unsafe {
        let x = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let y = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let w = GetSystemMetrics(SM_CXVIRTUALSCREEN);
        let h = GetSystemMetrics(SM_CYVIRTUALSCREEN);
        if w > 0 && h > 0 {
            return (x, y, w, h);
        }
    }
    get_primary_monitor_rect()
}

/// Passive GDI `BitBlt` screen capture of `(x, y, w, h)` returning packed top-down BGRA bytes.
/// Used internally for WDA_EXCLUDEFROMCAPTURE zero-leak verification tests.
pub fn capture_screen_rect_bgra(x: i32, y: i32, w: i32, h: i32) -> Option<Vec<u8>> {
    if w <= 0 || h <= 0 {
        return None;
    }
    unsafe {
        let screen_dc = GetDC(null_mut());
        if screen_dc.is_null() {
            return None;
        }
        let mem_dc = CreateCompatibleDC(screen_dc);
        if mem_dc.is_null() {
            ReleaseDC(null_mut(), screen_dc);
            return None;
        }

        let mut bmi: BITMAPINFO = std::mem::zeroed();
        bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
        bmi.bmiHeader.biWidth = w;
        bmi.bmiHeader.biHeight = -h; // top-down
        bmi.bmiHeader.biPlanes = 1;
        bmi.bmiHeader.biBitCount = 32;
        bmi.bmiHeader.biCompression = BI_RGB;

        let mut bits: *mut c_void = null_mut();
        let hbm = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
        if hbm.is_null() || bits.is_null() {
            DeleteDC(mem_dc);
            ReleaseDC(null_mut(), screen_dc);
            return None;
        }

        let old_obj = SelectObject(mem_dc, hbm);
        let ok = BitBlt(mem_dc, 0, 0, w, h, screen_dc, x, y, SRCCOPY) != 0;
        let result = if ok {
            let len = (w as usize) * (h as usize) * 4;
            let slice = std::slice::from_raw_parts(bits as *const u8, len);
            Some(slice.to_vec())
        } else {
            None
        };

        SelectObject(mem_dc, old_obj);
        DeleteObject(hbm);
        DeleteDC(mem_dc);
        ReleaseDC(null_mut(), screen_dc);
        let _ = null::<u8>();
        result
    }
}

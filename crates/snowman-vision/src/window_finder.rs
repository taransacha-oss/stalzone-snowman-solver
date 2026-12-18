//! Passive Win32 game window locator for STALZONE / STALCRAFT.
//!
//! Strictly uses standard read-only desktop window geometry APIs from `user32.dll`:
//! - `EnumWindows`, `GetWindowTextLengthW`, `GetWindowTextW`
//! - `IsWindowVisible`, `IsIconic`
//! - `GetClientRect`, `ClientToScreen`, `GetWindowRect`, `GetWindowLongW`
//! - `MonitorFromWindow`, `GetMonitorInfoW`, `GetSystemMetrics`
//!
//! Never opens game processes, never inspects process memory, and never installs hooks.

use std::ffi::c_void;

use serde::{Deserialize, Serialize};
use snowman_core::GridCalibration;
use windows_sys::Win32::Foundation::{BOOL, HWND, LPARAM, POINT, RECT};
use windows_sys::Win32::Graphics::Gdi::{
    GetMonitorInfoW, MonitorFromWindow, HMONITOR, MONITORINFO, MONITOR_DEFAULTTONEAREST,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetClientRect, GetSystemMetrics, GetWindowLongW, GetWindowRect,
    GetWindowTextLengthW, GetWindowTextW, IsIconic, IsWindowVisible, GWL_EXSTYLE, GWL_STYLE,
    SM_CXSCREEN, SM_CYSCREEN, WS_CAPTION, WS_EX_TOPMOST, WS_POPUP, WS_THICKFRAME,
};

pub const DEFAULT_TITLE_KEYWORDS: &[&str] = &["STALZONE", "STALCRAFT"];

pub const OWN_WINDOW_SUBSTRINGS: &[&str] = &[
    "skhron",
    "схрон",
    "stalzone master",
    "snowman solver",
    "stalzone snowman",
    "карта зоны",
];

pub const NON_GAME_SUBSTRINGS: &[&str] = &[
    "google chrome",
    "microsoft edge",
    "mozilla firefox",
    "opera",
    "brave",
    "yandex",
    "visual studio code",
    "powershell",
    "command prompt",
    "cmd.exe",
    "antigravity",
];

pub const VALID_WINDOW_MODES: &[&str] = &["borderless", "windowed", "fullscreen_suspect"];

/// Passive snapshot of a detected game window's geometry and display mode.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct GameWindowInfo {
    pub hwnd: isize,
    pub title: String,
    pub client_rect: (i32, i32, i32, i32), // (x, y, w, h) in physical screen pixels
    pub is_minimized: bool,
    pub window_mode: String, // "borderless" | "windowed" | "fullscreen_suspect"
}

impl GameWindowInfo {
    /// True if the window is not minimized and has a usable client area.
    pub fn has_valid_client_area(&self) -> bool {
        !self.is_minimized && self.client_rect.2 >= 200 && self.client_rect.3 >= 150
    }
}

/// Passive read-only Win32 window query abstraction (allows mock injection in unit tests).
pub trait Win32WindowApi {
    fn enum_windows(&self) -> Vec<isize>;
    fn is_window_visible(&self, hwnd: isize) -> bool;
    fn is_iconic(&self, hwnd: isize) -> bool;
    fn get_window_title(&self, hwnd: isize) -> String;
    fn get_client_rect_screen(&self, hwnd: isize) -> (i32, i32, i32, i32);
    fn get_window_rect_screen(&self, hwnd: isize) -> (i32, i32, i32, i32);
    fn get_window_style(&self, hwnd: isize) -> u32;
    fn get_window_ex_style(&self, hwnd: isize) -> u32;
    fn get_monitor_rect(&self, hwnd: isize) -> (i32, i32, i32, i32);
}

#[derive(Debug, Default, Clone, Copy)]
pub struct RealWin32Api;

unsafe extern "system" fn enum_windows_trampoline(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let list = &mut *(lparam as *mut Vec<isize>);
    list.push(hwnd as isize);
    1
}

impl Win32WindowApi for RealWin32Api {
    fn enum_windows(&self) -> Vec<isize> {
        let mut hwnds: Vec<isize> = Vec::with_capacity(128);
        unsafe {
            EnumWindows(
                Some(enum_windows_trampoline),
                (&mut hwnds as *mut Vec<isize>) as LPARAM,
            );
        }
        hwnds
    }

    fn is_window_visible(&self, hwnd: isize) -> bool {
        unsafe { IsWindowVisible(hwnd as *mut c_void) != 0 }
    }

    fn is_iconic(&self, hwnd: isize) -> bool {
        unsafe { IsIconic(hwnd as *mut c_void) != 0 }
    }

    fn get_window_title(&self, hwnd: isize) -> String {
        unsafe {
            let len = GetWindowTextLengthW(hwnd as *mut c_void);
            if len <= 0 {
                return String::new();
            }
            let mut buf = vec![0u16; (len as usize) + 1];
            let copied = GetWindowTextW(hwnd as *mut c_void, buf.as_mut_ptr(), buf.len() as i32);
            if copied <= 0 {
                return String::new();
            }
            String::from_utf16_lossy(&buf[..copied as usize])
                .trim()
                .to_string()
        }
    }

    fn get_client_rect_screen(&self, hwnd: isize) -> (i32, i32, i32, i32) {
        unsafe {
            let mut rc = RECT {
                left: 0,
                top: 0,
                right: 0,
                bottom: 0,
            };
            if GetClientRect(hwnd as *mut c_void, &mut rc) == 0 {
                return (0, 0, 0, 0);
            }
            let mut pt = POINT { x: 0, y: 0 };
            if windows_sys::Win32::Graphics::Gdi::ClientToScreen(hwnd as *mut c_void, &mut pt) == 0
            {
                return (0, 0, 0, 0);
            }
            let w = (rc.right - rc.left).max(0);
            let h = (rc.bottom - rc.top).max(0);
            (pt.x, pt.y, w, h)
        }
    }

    fn get_window_rect_screen(&self, hwnd: isize) -> (i32, i32, i32, i32) {
        unsafe {
            let mut rc = RECT {
                left: 0,
                top: 0,
                right: 0,
                bottom: 0,
            };
            if GetWindowRect(hwnd as *mut c_void, &mut rc) == 0 {
                return (0, 0, 0, 0);
            }
            let w = (rc.right - rc.left).max(0);
            let h = (rc.bottom - rc.top).max(0);
            (rc.left, rc.top, w, h)
        }
    }

    fn get_window_style(&self, hwnd: isize) -> u32 {
        unsafe { GetWindowLongW(hwnd as *mut c_void, GWL_STYLE) as u32 }
    }

    fn get_window_ex_style(&self, hwnd: isize) -> u32 {
        unsafe { GetWindowLongW(hwnd as *mut c_void, GWL_EXSTYLE) as u32 }
    }

    fn get_monitor_rect(&self, hwnd: isize) -> (i32, i32, i32, i32) {
        unsafe {
            let hmon: HMONITOR =
                MonitorFromWindow(hwnd as *mut c_void, MONITOR_DEFAULTTONEAREST);
            if !hmon.is_null() {
                let mut mi: MONITORINFO = std::mem::zeroed();
                mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
                if GetMonitorInfoW(hmon, &mut mi) != 0 {
                    let r = mi.rcMonitor;
                    let mw = r.right - r.left;
                    let mh = r.bottom - r.top;
                    if mw > 0 && mh > 0 {
                        return (r.left, r.top, mw, mh);
                    }
                }
            }
            let mw = GetSystemMetrics(SM_CXSCREEN).max(1);
            let mh = GetSystemMetrics(SM_CYSCREEN).max(1);
            (0, 0, mw, mh)
        }
    }
}

/// Passive Win32 top-level window finder for STALZONE / STALCRAFT.
pub struct WindowFinder<A: Win32WindowApi = RealWin32Api> {
    api: A,
    ignored_substrings: Vec<String>,
}

impl Default for WindowFinder<RealWin32Api> {
    fn default() -> Self {
        Self::new()
    }
}

impl WindowFinder<RealWin32Api> {
    pub fn new() -> Self {
        Self::with_api(RealWin32Api)
    }
}

impl<A: Win32WindowApi> WindowFinder<A> {
    pub fn with_api(api: A) -> Self {
        let ignored_substrings = OWN_WINDOW_SUBSTRINGS
            .iter()
            .chain(NON_GAME_SUBSTRINGS.iter())
            .map(|s| s.to_lowercase())
            .collect();
        Self {
            api,
            ignored_substrings,
        }
    }

    pub fn with_ignored_substrings(api: A, ignored: &[&str]) -> Self {
        let ignored_substrings = ignored
            .iter()
            .filter(|s| !s.is_empty())
            .map(|s| s.to_lowercase())
            .collect();
        Self {
            api,
            ignored_substrings,
        }
    }

    fn is_ignored_title(&self, title: &str) -> bool {
        let low = title.to_lowercase();
        self.ignored_substrings.iter().any(|bad| low.contains(bad))
    }

    /// Classify window mode into `"borderless"`, `"windowed"`, or `"fullscreen_suspect"`.
    pub fn classify_window_mode(
        style: u32,
        ex_style: u32,
        window_rect: (i32, i32, i32, i32),
        client_rect: (i32, i32, i32, i32),
        monitor_rect: (i32, i32, i32, i32),
        is_minimized: bool,
    ) -> &'static str {
        let has_caption = (style & WS_CAPTION) == WS_CAPTION;
        let has_thick_frame = (style & WS_THICKFRAME) != 0;
        let is_popup = (style & WS_POPUP) != 0;
        let is_topmost = (ex_style & WS_EX_TOPMOST) != 0;

        if is_minimized {
            return if has_caption || has_thick_frame {
                "windowed"
            } else {
                "borderless"
            };
        }

        if has_caption {
            return "windowed";
        }

        let (wx, wy, ww, wh) = window_rect;
        let (cx, cy, cw, ch) = client_rect;
        let (mx, my, mw, mh) = monitor_rect;
        let tol = 2;

        let covers_monitor = mw > 0
            && mh > 0
            && wx <= mx + tol
            && wy <= my + tol
            && (wx + ww) >= (mx + mw - tol)
            && (wy + wh) >= (my + mh - tol);
        let client_covers_monitor = mw > 0
            && mh > 0
            && cx <= mx + tol
            && cy <= my + tol
            && (cx + cw) >= (mx + mw - tol)
            && (cy + ch) >= (my + mh - tol);

        if covers_monitor && client_covers_monitor {
            if is_topmost && is_popup && !has_thick_frame {
                return "fullscreen_suspect";
            }
            return "borderless";
        }
        "windowed"
    }

    /// Return the best matching STALZONE / STALCRAFT top-level window, or `None`.
    pub fn find_game_window(&self) -> Option<GameWindowInfo> {
        self.find_game_window_with_keywords(DEFAULT_TITLE_KEYWORDS)
    }

    pub fn find_game_window_with_keywords(&self, title_keywords: &[&str]) -> Option<GameWindowInfo> {
        let keywords: Vec<String> = title_keywords
            .iter()
            .map(|k| k.trim().to_lowercase())
            .filter(|k| !k.is_empty())
            .collect();
        if keywords.is_empty() {
            return None;
        }

        let mut candidates: Vec<((u8, u8, u8, i64), GameWindowInfo)> = Vec::new();
        for hwnd in self.api.enum_windows() {
            if !self.api.is_window_visible(hwnd) {
                continue;
            }
            let title = self.api.get_window_title(hwnd);
            if title.is_empty() || self.is_ignored_title(&title) {
                continue;
            }
            let low_title = title.to_lowercase();
            if !keywords.iter().any(|kw| low_title.contains(kw)) {
                continue;
            }

            let is_min = self.api.is_iconic(hwnd);
            let (client_rect, window_rect) = if is_min {
                ((0, 0, 0, 0), (0, 0, 0, 0))
            } else {
                (
                    self.api.get_client_rect_screen(hwnd),
                    self.api.get_window_rect_screen(hwnd),
                )
            };

            let style = self.api.get_window_style(hwnd);
            let ex_style = self.api.get_window_ex_style(hwnd);
            let mon_rect = self.api.get_monitor_rect(hwnd);
            let mode = Self::classify_window_mode(
                style,
                ex_style,
                window_rect,
                client_rect,
                mon_rect,
                is_min,
            );

            let info = GameWindowInfo {
                hwnd,
                title,
                client_rect,
                is_minimized: is_min,
                window_mode: mode.to_string(),
            };
            let area = (client_rect.2 as i64) * (client_rect.3 as i64);
            let exact_or_prefix = if keywords
                .iter()
                .any(|kw| low_title == *kw || low_title.starts_with(kw))
            {
                1u8
            } else {
                0u8
            };
            let usable = if info.has_valid_client_area() { 1u8 } else { 0u8 };
            let not_min = if is_min { 0u8 } else { 1u8 };
            candidates.push(((usable, not_min, exact_or_prefix, area), info));
        }

        candidates.sort_by(|a, b| b.0.cmp(&a.0));
        candidates.into_iter().next().map(|(_, info)| info)
    }

    /// Refresh geometry/state for a known `hwnd` if it is still visible and valid.
    pub fn get_window_info(&self, hwnd: isize) -> Option<GameWindowInfo> {
        if hwnd == 0 || !self.api.is_window_visible(hwnd) {
            return None;
        }
        let title = self.api.get_window_title(hwnd);
        if title.is_empty() || self.is_ignored_title(&title) {
            return None;
        }
        let is_min = self.api.is_iconic(hwnd);
        let (client_rect, window_rect) = if is_min {
            ((0, 0, 0, 0), (0, 0, 0, 0))
        } else {
            (
                self.api.get_client_rect_screen(hwnd),
                self.api.get_window_rect_screen(hwnd),
            )
        };
        let style = self.api.get_window_style(hwnd);
        let ex_style = self.api.get_window_ex_style(hwnd);
        let mon_rect = self.api.get_monitor_rect(hwnd);
        let mode = Self::classify_window_mode(
            style,
            ex_style,
            window_rect,
            client_rect,
            mon_rect,
            is_min,
        );
        Some(GameWindowInfo {
            hwnd,
            title,
            client_rect,
            is_minimized: is_min,
            window_mode: mode.to_string(),
        })
    }

    /// Return True if `cal` lies inside `client_rect` within `tolerance` pixels.
    pub fn is_calibration_in_client(
        cal: &GridCalibration,
        client_rect: (i32, i32, i32, i32),
        tolerance: i32,
    ) -> bool {
        let (cx, cy, cw, ch) = client_rect;
        if cw <= 0 || ch <= 0 {
            return false;
        }
        let tol = tolerance.max(0);
        cal.x >= cx - tol
            && cal.y >= cy - tol
            && (cal.x + cal.w) <= (cx + cw + tol)
            && (cal.y + cal.h) <= (cy + ch + tol)
    }

    /// Compute `(dx, dy)` offset of `cal`'s top-left corner inside `client_rect`.
    pub fn compute_relative_offset(
        cal: &GridCalibration,
        client_rect: (i32, i32, i32, i32),
    ) -> (i32, i32) {
        (cal.x - client_rect.0, cal.y - client_rect.1)
    }

    /// Translate a calibration to a moved (or resized) game `client_rect`.
    pub fn translate_calibration(
        cal: &GridCalibration,
        rel_offset: (i32, i32),
        client_rect: (i32, i32, i32, i32),
        prev_client_size: Option<(i32, i32)>,
    ) -> GridCalibration {
        let (cx, cy, cw, ch) = client_rect;
        let (dx, dy) = rel_offset;

        if let Some((prev_w, prev_h)) = prev_client_size {
            if prev_w > 0 && prev_h > 0 && cw > 0 && ch > 0 && (cw != prev_w || ch != prev_h) {
                let sx = (cw as f64) / (prev_w as f64);
                let sy = (ch as f64) / (prev_h as f64);
                let new_x = ((cx as f64) + (dx as f64) * sx).round() as i32;
                let new_y = ((cy as f64) + (dy as f64) * sy).round() as i32;
                let new_w = ((cal.w as f64) * sx).round().max(120.0) as i32;
                let new_h = ((cal.h as f64) * sy).round().max(100.0) as i32;
                return GridCalibration {
                    x: new_x,
                    y: new_y,
                    w: new_w,
                    h: new_h,
                    gap_x_ratio: cal.gap_x_ratio,
                    gap_y_ratio: cal.gap_y_ratio,
                };
            }
        }

        GridCalibration {
            x: cx + dx,
            y: cy + dy,
            w: cal.w,
            h: cal.h,
            gap_x_ratio: cal.gap_x_ratio,
            gap_y_ratio: cal.gap_y_ratio,
        }
    }
}

pub fn compute_relative_grid_offset(
    cal: &GridCalibration,
    client_rect: (i32, i32, i32, i32),
) -> (i32, i32) {
    WindowFinder::<RealWin32Api>::compute_relative_offset(cal, client_rect)
}

pub fn translate_grid_calibration(
    cal: &GridCalibration,
    rel_offset: (i32, i32),
    client_rect: (i32, i32, i32, i32),
    prev_client_size: Option<(i32, i32)>,
) -> GridCalibration {
    WindowFinder::<RealWin32Api>::translate_calibration(
        cal,
        rel_offset,
        client_rect,
        prev_client_size,
    )
}

//! Pure Native Win32 GDI / Layered Click-Through Tactical HUD Overlay.
//!
//! - Uses `WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`
//! - Uses `SetLayeredWindowAttributes(hwnd, RGB(1,2,3), alpha, LWA_COLORKEY | LWA_ALPHA)`
//! - Uses `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` (`0x11`)
//! - Double-buffered `CreateDIBSection` + 100% opaque fills & non-antialiased text over opaque badges
//!   (0 chroma AA fringe, 0 leaked pixels in GDI/DXGI capture)
//! - Zero animation timers — repaints ONLY when board/config state changes (0% CPU/GPU idle!).

use std::ffi::c_void;
use std::mem::size_of;
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::thread::{self, JoinHandle};

use serde::{Deserialize, Serialize};
use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    BeginPaint, BitBlt, CreateCompatibleDC, CreateDIBSection, CreateFontW, DeleteDC, DeleteObject,
    DrawTextW, EndPaint, InvalidateRect, SelectObject, SetBkMode, SetTextColor, UpdateWindow,
    BITMAPINFO, BITMAPINFOHEADER, BI_RGB, CLIP_DEFAULT_PRECIS, DEFAULT_CHARSET, DEFAULT_PITCH,
    DIB_RGB_COLORS, DT_CENTER, DT_LEFT, DT_NOPREFIX, DT_SINGLELINE, DT_VCENTER, FF_SWISS, FW_BOLD,
    FW_SEMIBOLD, NONANTIALIASED_QUALITY, OUT_DEFAULT_PRECIS, PAINTSTRUCT, SRCCOPY, TRANSPARENT,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetMessageW, GetWindowLongPtrW,
    PostMessageW, PostQuitMessage, RegisterClassExW, SetWindowLongPtrW, SetWindowPos, ShowWindow,
    TranslateMessage, UnregisterClassW, CREATESTRUCTW, CS_HREDRAW, CS_VREDRAW, GWLP_USERDATA,
    HWND_TOPMOST, MSG, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SW_HIDE, SW_SHOWNOACTIVATE, WM_APP,
    WM_DESTROY, WM_ERASEBKGND, WM_NCCREATE, WM_PAINT, WNDCLASSEXW, WS_EX_LAYERED, WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};

use crate::win32_helpers::{
    apply_overlay_window_flags, get_monitor_rect_for_point, get_window_display_affinity,
    get_window_dpi, to_wide, update_overlay_alpha, DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE,
    OVERLAY_CHROMA_RGB,
};

const WM_APP_SYNC_STATE: u32 = WM_APP + 20;
const WM_APP_SHUTDOWN: u32 = WM_APP + 21;

const HEADER_PAD_LOGICAL: f64 = 48.0;
const SIDE_PAD_LOGICAL: f64 = 16.0;

// DIB 32-bit pixel format (0x00RRGGBB in little-endian u32)
#[inline]
const fn dib_rgb(r: u8, g: u8, b: u8) -> u32 {
    ((r as u32) << 16) | ((g as u32) << 8) | (b as u32)
}

#[inline]
const fn colorref(r: u8, g: u8, b: u8) -> u32 {
    (r as u32) | ((g as u32) << 8) | ((b as u32) << 16)
}

const CHROMA_DIB: u32 = dib_rgb(
    OVERLAY_CHROMA_RGB.0,
    OVERLAY_CHROMA_RGB.1,
    OVERLAY_CHROMA_RGB.2,
);

// Restrained Tactical PDA HUD palette (100% opaque)
const COL_SURFACE: u32 = dib_rgb(20, 25, 35); // #141923
const COL_SURFACE_DARK: u32 = dib_rgb(13, 17, 23); // #0d1117
const COL_BORDER: u32 = dib_rgb(42, 56, 78); // #2a384e
const COL_GOLD_BRIGHT: u32 = dib_rgb(245, 185, 66); // #f5b942 (#1 best move)
const COL_GOLD_DEEP: u32 = dib_rgb(217, 154, 43); // #d99a2b
const COL_STEEL_PRIMARY: u32 = dib_rgb(77, 136, 196); // #4d88c4 (#2/#3 & status)
const COL_STEEL_BRIGHT: u32 = dib_rgb(116, 174, 232); // #74aee8
const COL_OK_GREEN: u32 = dib_rgb(60, 163, 116); // #3ca374
const COL_WARN_RED: u32 = dib_rgb(200, 75, 75); // #c84b4b
const COL_MUTED_ZERO: u32 = dib_rgb(92, 106, 126); // #5c6a7e

const TXT_LIGHT: u32 = colorref(230, 236, 245); // #e6ecf5
const TXT_MUTED: u32 = colorref(138, 152, 172); // #8a98ac
const TXT_GOLD: u32 = colorref(245, 185, 66); // #f5b942
const TXT_STEEL: u32 = colorref(116, 174, 232); // #74aee8
const TXT_GREEN: u32 = colorref(94, 204, 152); // #5ecc98
const TXT_RED: u32 = colorref(235, 110, 110); // #eb6e6e

static CLASS_COUNTER: AtomicUsize = AtomicUsize::new(1);

/// Saved 5x6 lottery grid bounding box in physical screen coordinates.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct OverlayGridRect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
    #[serde(default = "default_gap_ratio")]
    pub gap_x_ratio: f64,
    #[serde(default = "default_gap_ratio")]
    pub gap_y_ratio: f64,
}

fn default_gap_ratio() -> f64 {
    0.097
}

/// Top solver move recommendation rendered on the overlay.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OverlayRecommendation {
    pub cell: usize,
    pub prob_yellow: f64,
    pub expected_remaining: f64,
    pub score: f64,
}

/// Complete immutable snapshot of what the lottery overlay should draw.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OverlayState {
    pub calibration: Option<OverlayGridRect>,
    pub visible: bool,
    pub enabled: bool,
    pub minimal_mode: bool,
    pub show_runner_up: bool,
    pub show_zero_markers: bool,
    pub opacity: f32,
    pub game_mode: String,
    pub theme: String,
    pub conflict_warning: bool,
    pub closed_cells_mask: u32,
    pub yellow_cells_mask: u32,
    pub red_cells_mask: u32,
    pub zero_prob_mask: u32,
    pub yellows_found: u8,
    pub clicks_made: u8,
    pub expected_total_clicks: f64,
    pub recommendations: Vec<OverlayRecommendation>,
    pub hotkeys_hint: String,
}

impl Default for OverlayState {
    fn default() -> Self {
        Self {
            calibration: None,
            visible: false,
            enabled: true,
            minimal_mode: false,
            show_runner_up: true,
            show_zero_markers: true,
            opacity: 0.94,
            game_mode: "snowman".to_string(),
            theme: "winter".to_string(),
            conflict_warning: false,
            closed_cells_mask: 0x3FFF_FFFF,
            yellow_cells_mask: 0,
            red_cells_mask: 0,
            zero_prob_mask: 0,
            yellows_found: 0,
            clicks_made: 0,
            expected_total_clicks: 0.0,
            recommendations: Vec::new(),
            hotkeys_hint: "[F7] Мини  [F8] Скрыть  [F9] Сетка  [F10] Меню".to_string(),
        }
    }
}

/// Compute 30 cell rectangles `(x, y, w, h)` in physical screen pixels for a 5x6 grid.
pub fn compute_cell_rects(cal: &OverlayGridRect) -> [(i32, i32, i32, i32); 30] {
    let cols = 6.0_f64;
    let rows = 5.0_f64;
    let gx = cal.gap_x_ratio.clamp(0.0, 0.45);
    let gy = cal.gap_y_ratio.clamp(0.0, 0.45);

    let pitch_x = (cal.w as f64) / (cols - gx);
    let pitch_y = (cal.h as f64) / (rows - gy);
    let cell_w = (pitch_x * (1.0 - gx)).max(4.0);
    let cell_h = (pitch_y * (1.0 - gy)).max(4.0);

    let mut out = [(0, 0, 0, 0); 30];
    for r in 0..5 {
        for c in 0..6 {
            let cx = cal.x as f64 + (c as f64) * pitch_x;
            let cy = cal.y as f64 + (r as f64) * pitch_y;
            out[r * 6 + c] = (
                cx.round() as i32,
                cy.round() as i32,
                cell_w.round() as i32,
                cell_h.round() as i32,
            );
        }
    }
    out
}

/// Shared state read by the Win32 overlay window procedure.
struct SharedOverlayData {
    state: OverlayState,
    origin_x: i32,
    origin_y: i32,
    width: i32,
    height: i32,
    shown: bool,
    last_opacity: f32,
}

/// Handle to the native Win32 click-through `LotteryOverlay` running on its own GUI thread.
pub struct LotteryOverlay {
    hwnd_raw: isize,
    shared: Arc<Mutex<SharedOverlayData>>,
    join_handle: Option<JoinHandle<()>>,
}

impl LotteryOverlay {
    /// Spawn the dedicated Win32 overlay GUI thread and create the hidden layered window.
    pub fn spawn() -> Self {
        let shared = Arc::new(Mutex::new(SharedOverlayData {
            state: OverlayState::default(),
            origin_x: 0,
            origin_y: 0,
            width: 320,
            height: 240,
            shown: false,
            last_opacity: 0.94,
        }));

        let shared_bg = Arc::clone(&shared);
        let (ready_tx, ready_rx) = mpsc::channel::<isize>();

        let join_handle = thread::Builder::new()
            .name("stalzone-lottery-overlay".to_string())
            .spawn(move || {
                run_overlay_thread(shared_bg, ready_tx);
            })
            .expect("failed to spawn lottery overlay thread");

        let hwnd_raw = ready_rx.recv().unwrap_or(0);
        Self {
            hwnd_raw,
            shared,
            join_handle: Some(join_handle),
        }
    }

    /// Underlying Win32 `HWND` as `isize`.
    pub fn hwnd(&self) -> isize {
        self.hwnd_raw
    }

    /// Query the live Win32 display affinity (`WDA_EXCLUDEFROMCAPTURE == 0x11`).
    pub fn display_affinity(&self) -> u32 {
        get_window_display_affinity(self.hwnd_raw)
    }

    /// Returns `true` iff `GetWindowDisplayAffinity(hwnd) == WDA_EXCLUDEFROMCAPTURE`.
    pub fn is_capture_excluded(&self) -> bool {
        self.display_affinity() == DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE
    }

    /// Update the overlay state and trigger a single repaint only if state actually changed.
    pub fn update(&self, new_state: OverlayState) {
        let changed = if let Ok(mut guard) = self.shared.lock() {
            if guard.state == new_state {
                false
            } else {
                guard.state = new_state;
                true
            }
        } else {
            false
        };

        if changed && self.hwnd_raw != 0 {
            unsafe {
                PostMessageW(self.hwnd_raw as HWND, WM_APP_SYNC_STATE, 0, 0);
            }
        }
    }

    /// Force a synchronous round-trip repaint/visibility sync (useful in tests or immediate hide).
    pub fn sync_now(&self) {
        if self.hwnd_raw != 0 {
            unsafe {
                PostMessageW(self.hwnd_raw as HWND, WM_APP_SYNC_STATE, 1, 0);
            }
        }
    }

    /// Cleanly destroy the Win32 window and join the overlay thread.
    pub fn shutdown(&mut self) {
        if let Some(handle) = self.join_handle.take() {
            if self.hwnd_raw != 0 {
                unsafe {
                    PostMessageW(self.hwnd_raw as HWND, WM_APP_SHUTDOWN, 0, 0);
                }
            }
            let _ = handle.join();
            self.hwnd_raw = 0;
        }
    }
}

impl Drop for LotteryOverlay {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn run_overlay_thread(shared: Arc<Mutex<SharedOverlayData>>, ready_tx: mpsc::Sender<isize>) {
    unsafe {
        let hinstance = GetModuleHandleW(null());
        let id = CLASS_COUNTER.fetch_add(1, Ordering::Relaxed);
        let class_name = to_wide(&format!("StalzoneMasterOverlayClass_{}", id));
        let window_title = to_wide("Stalzone Master HUD Overlay");

        let wc = WNDCLASSEXW {
            cbSize: size_of::<WNDCLASSEXW>() as u32,
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(overlay_wnd_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinstance,
            hIcon: null_mut(),
            hCursor: null_mut(),
            hbrBackground: null_mut(),
            lpszMenuName: null(),
            lpszClassName: class_name.as_ptr(),
            hIconSm: null_mut(),
        };
        RegisterClassExW(&wc);

        let user_ptr = Arc::into_raw(shared) as *mut c_void;
        let ex_style = WS_EX_TOPMOST
            | WS_EX_TOOLWINDOW
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_NOACTIVATE;

        let hwnd = CreateWindowExW(
            ex_style,
            class_name.as_ptr(),
            window_title.as_ptr(),
            WS_POPUP,
            0,
            0,
            320,
            240,
            null_mut(),
            null_mut(),
            hinstance,
            user_ptr,
        );

        if hwnd.is_null() {
            let _ = Arc::from_raw(user_ptr as *const Mutex<SharedOverlayData>);
            let _ = ready_tx.send(0);
            UnregisterClassW(class_name.as_ptr(), hinstance);
            return;
        }

        apply_overlay_window_flags(hwnd as isize, 0.94);
        let _ = ready_tx.send(hwnd as isize);

        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }

        UnregisterClassW(class_name.as_ptr(), hinstance);
    }
}

unsafe extern "system" fn overlay_wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_NCCREATE => {
            let cs = &*(lparam as *const CREATESTRUCTW);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, cs.lpCreateParams as isize);
            1
        }
        WM_ERASEBKGND => 1,
        WM_APP_SYNC_STATE => {
            sync_overlay_window(hwnd);
            0
        }
        WM_APP_SHUTDOWN => {
            DestroyWindow(hwnd);
            0
        }
        WM_PAINT => {
            paint_overlay_window(hwnd);
            0
        }
        WM_DESTROY => {
            let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const Mutex<SharedOverlayData>;
            if !ptr.is_null() {
                SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
                let _ = Arc::from_raw(ptr);
            }
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

unsafe fn sync_overlay_window(hwnd: HWND) {
    let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const Mutex<SharedOverlayData>;
    if ptr.is_null() {
        return;
    }
    let mutex = &*ptr;
    let Ok(mut data) = mutex.lock() else {
        return;
    };

    let should_show = data.state.enabled
        && data.state.visible
        && data
            .state
            .calibration
            .map(|c| c.w >= 120 && c.h >= 100)
            .unwrap_or(false);

    if !should_show {
        if data.shown {
            ShowWindow(hwnd, SW_HIDE);
            data.shown = false;
        }
        return;
    }

    let cal = data.state.calibration.unwrap();
    let cx = cal.x + cal.w / 2;
    let cy = cal.y + cal.h / 2;
    let (mon_x, mon_y, _mon_w, _mon_h) = get_monitor_rect_for_point(cx, cy);
    let dpi_scale = (get_window_dpi(hwnd as isize) as f64 / 96.0).max(1.0);

    let side_pad = (SIDE_PAD_LOGICAL * dpi_scale).round() as i32;
    let header_pad = (HEADER_PAD_LOGICAL * dpi_scale).round() as i32;

    let ox = (cal.x - side_pad).max(mon_x);
    let oy = (cal.y - header_pad).max(mon_y);
    let right = cal.x + cal.w + side_pad;
    let bottom = cal.y + cal.h + side_pad;
    let w = (right - ox).max(64);
    let h = (bottom - oy).max(64);

    let geom_changed = data.origin_x != ox
        || data.origin_y != oy
        || data.width != w
        || data.height != h;

    data.origin_x = ox;
    data.origin_y = oy;
    data.width = w;
    data.height = h;

    let opacity = data.state.opacity.clamp(0.35, 1.0);
    let opacity_changed = (data.last_opacity - opacity).abs() > 0.004;
    data.last_opacity = opacity;

    let was_shown = data.shown;
    data.shown = true;
    drop(data);

    if geom_changed {
        SetWindowPos(hwnd, HWND_TOPMOST, ox, oy, w, h, SWP_NOACTIVATE);
    }
    if !was_shown {
        ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        apply_overlay_window_flags(hwnd as isize, opacity);
        SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        );
    } else if opacity_changed
        || get_window_display_affinity(hwnd as isize) != DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE
    {
        if !update_overlay_alpha(hwnd as isize, opacity)
            || get_window_display_affinity(hwnd as isize) != DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE
        {
            apply_overlay_window_flags(hwnd as isize, opacity);
        }
    }

    InvalidateRect(hwnd, null(), 0);
    UpdateWindow(hwnd);
}

unsafe fn paint_overlay_window(hwnd: HWND) {
    let mut ps: PAINTSTRUCT = std::mem::zeroed();
    let hdc = BeginPaint(hwnd, &mut ps);
    if hdc.is_null() {
        return;
    }

    let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const Mutex<SharedOverlayData>;
    let snapshot = if !ptr.is_null() {
        (&*ptr).lock().ok().map(|g| {
            (
                g.state.clone(),
                g.origin_x,
                g.origin_y,
                g.width,
                g.height,
            )
        })
    } else {
        None
    };

    let Some((state, ox, oy, w, h)) = snapshot else {
        EndPaint(hwnd, &ps);
        return;
    };

    if w <= 0 || h <= 0 {
        EndPaint(hwnd, &ps);
        return;
    }

    let mem_dc = CreateCompatibleDC(hdc);
    if mem_dc.is_null() {
        EndPaint(hwnd, &ps);
        return;
    }

    let mut bmi: BITMAPINFO = std::mem::zeroed();
    bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
    bmi.bmiHeader.biWidth = w;
    bmi.bmiHeader.biHeight = -h; // top-down DIB
    bmi.bmiHeader.biPlanes = 1;
    bmi.bmiHeader.biBitCount = 32;
    bmi.bmiHeader.biCompression = BI_RGB;

    let mut bits_ptr: *mut c_void = null_mut();
    let hbm = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &mut bits_ptr, null_mut(), 0);
    if hbm.is_null() || bits_ptr.is_null() {
        DeleteDC(mem_dc);
        EndPaint(hwnd, &ps);
        return;
    }

    let old_bmp = SelectObject(mem_dc, hbm);
    let pixels = std::slice::from_raw_parts_mut(bits_ptr as *mut u32, (w as usize) * (h as usize));
    pixels.fill(CHROMA_DIB);

    let dpi_scale = (get_window_dpi(hwnd as isize) as f64 / 96.0).max(1.0);
    let mut canvas = DibCanvas {
        pixels,
        w,
        h,
    };

    let mut text_cmds: Vec<TextCmd> = Vec::with_capacity(16);

    if let Some(cal) = state.calibration {
        let grid_x = cal.x - ox;
        let grid_y = cal.y - oy;
        let cell_rects = compute_cell_rects(&cal);

        // 1. Compact HUD Header Bar above the 5x6 grid
        let bar_h = (32.0 * dpi_scale).round() as i32;
        let bar_y = (grid_y - bar_h - (6.0 * dpi_scale).round() as i32).max(2);
        let bar_x = grid_x.max(2);
        let bar_w = cal.w.min(w - bar_x - 2).max(120);

        let is_dark = state.theme.eq_ignore_ascii_case("dark");
        let surface_col = if is_dark { COL_SURFACE_DARK } else { COL_SURFACE };

        let (accent_col, status_txt_col, status_label) = if state.conflict_warning {
            (COL_WARN_RED, TXT_RED, "КОНФЛИКТ СОСТОЯНИЯ")
        } else if state.yellows_found >= 4 {
            (COL_OK_GREEN, TXT_GREEN, "4/4 КАРТА ЗАКРЫТА")
        } else if state.game_mode == "turbovik" {
            (COL_GOLD_DEEP, TXT_GOLD, "ТУРБОВИК x10")
        } else {
            (COL_STEEL_PRIMARY, TXT_STEEL, "СНЕГОВИК x1")
        };

        canvas.fill_rect(bar_x, bar_y, bar_w, bar_h, surface_col);
        canvas.stroke_rect(bar_x, bar_y, bar_w, bar_h, 1, COL_BORDER);
        // Left accent stripe
        canvas.fill_rect(bar_x, bar_y, (4.0 * dpi_scale).round() as i32, bar_h, accent_col);

        let ev_part = if state.expected_total_clicks > 0.1 {
            format!(" | EV {:.1}", state.expected_total_clicks)
        } else {
            String::new()
        };
        let left_text = format!(
            " {}  |  {}/4  |  Клик {}{}",
            status_label, state.yellows_found, state.clicks_made, ev_part
        );
        text_cmds.push(TextCmd {
            rect: RECT {
                left: bar_x + (8.0 * dpi_scale).round() as i32,
                top: bar_y,
                right: bar_x + bar_w - (8.0 * dpi_scale).round() as i32,
                bottom: bar_y + bar_h,
            },
            text: left_text,
            color: status_txt_col,
            align: DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            bold: true,
            font_px: (13.0 * dpi_scale).round() as i32,
        });

        if !state.minimal_mode && bar_w >= (440.0 * dpi_scale).round() as i32 {
            text_cmds.push(TextCmd {
                rect: RECT {
                    left: bar_x + bar_w / 2,
                    top: bar_y,
                    right: bar_x + bar_w - (10.0 * dpi_scale).round() as i32,
                    bottom: bar_y + bar_h,
                },
                text: state.hotkeys_hint.clone(),
                color: TXT_MUTED,
                align: DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
                bold: false,
                font_px: (11.0 * dpi_scale).round() as i32,
            });
        }

        // 2. Zero-probability muted markers (closed cells with 0% chance)
        if !state.minimal_mode && state.show_zero_markers && state.yellows_found < 4 {
            for (idx, &(sx, sy, cw, ch)) in cell_rects.iter().enumerate() {
                let bit = 1u32 << idx;
                if (state.closed_cells_mask & bit) != 0 && (state.zero_prob_mask & bit) != 0 {
                    let lx = sx - ox;
                    let ly = sy - oy;
                    let cx = lx + cw / 2;
                    let cy = ly + ch / 2;
                    let arm = (6.0 * dpi_scale).round() as i32;
                    canvas.draw_cross(cx, cy, arm, 2, COL_MUTED_ZERO);
                }
            }
        }

        // 3. Top-3 Recommendations (#1 amber-gold, #2/#3 steel-blue)
        if state.yellows_found < 4 {
            for (rank, rec) in state.recommendations.iter().take(3).enumerate() {
                if rec.cell >= 30 {
                    continue;
                }
                if rank > 0 && (state.minimal_mode || !state.show_runner_up) {
                    break;
                }
                let (sx, sy, cw, ch) = cell_rects[rec.cell];
                let lx = sx - ox;
                let ly = sy - oy;

                let (outer_col, inner_col, badge_txt_col, thickness, bracket_len) = if rank == 0 {
                    (
                        COL_GOLD_BRIGHT,
                        COL_GOLD_DEEP,
                        TXT_GOLD,
                        (3.0 * dpi_scale).round() as i32,
                        (cw.min(ch) / 4).max(10),
                    )
                } else {
                    (
                        COL_STEEL_PRIMARY,
                        COL_STEEL_BRIGHT,
                        TXT_STEEL,
                        (2.0 * dpi_scale).round() as i32,
                        (cw.min(ch) / 5).max(8),
                    )
                };

                if rank == 0 {
                    // Crisp tactical double frame + corner brackets for #1 best move
                    canvas.stroke_rect(lx + 1, ly + 1, cw - 2, ch - 2, 1, inner_col);
                    canvas.draw_corner_brackets(lx, ly, cw, ch, bracket_len, thickness, outer_col);
                } else {
                    canvas.draw_corner_brackets(lx, ly, cw, ch, bracket_len, thickness, outer_col);
                }

                // Opaque badge pill inside the cell (top-center)
                let pill_w = (cw - 8).min((74.0 * dpi_scale).round() as i32).max(40);
                let pill_h = (20.0 * dpi_scale).round() as i32;
                let pill_x = lx + (cw - pill_w) / 2;
                let pill_y = ly + (4.0 * dpi_scale).round() as i32;

                canvas.fill_rect(pill_x, pill_y, pill_w, pill_h, surface_col);
                canvas.stroke_rect(pill_x, pill_y, pill_w, pill_h, 1, outer_col);

                let pct = (rec.prob_yellow * 100.0).round() as i32;
                let badge = format!("#{} {}%", rank + 1, pct);
                text_cmds.push(TextCmd {
                    rect: RECT {
                        left: pill_x,
                        top: pill_y,
                        right: pill_x + pill_w,
                        bottom: pill_y + pill_h,
                    },
                    text: badge,
                    color: if rank == 0 { badge_txt_col } else { TXT_LIGHT },
                    align: DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
                    bold: rank == 0,
                    font_px: (if rank == 0 { 12.0 } else { 11.0 } * dpi_scale).round() as i32,
                });
            }
        }
    }

    // Draw crisp NONANTIALIASED text over opaque pills (zero chroma AA fringe!)
    SetBkMode(mem_dc, TRANSPARENT as i32);
    let font_face = to_wide("Segoe UI");
    for cmd in &text_cmds {
        let weight = if cmd.bold { FW_BOLD } else { FW_SEMIBOLD };
        let hfont = CreateFontW(
            -cmd.font_px.max(10),
            0,
            0,
            0,
            weight as i32,
            0,
            0,
            0,
            DEFAULT_CHARSET as u32,
            OUT_DEFAULT_PRECIS as u32,
            CLIP_DEFAULT_PRECIS as u32,
            NONANTIALIASED_QUALITY as u32,
            (DEFAULT_PITCH | FF_SWISS) as u32,
            font_face.as_ptr(),
        );
        if !hfont.is_null() {
            let old_font = SelectObject(mem_dc, hfont);
            SetTextColor(mem_dc, cmd.color);
            let wide = to_wide(&cmd.text);
            let mut r = cmd.rect;
            DrawTextW(mem_dc, wide.as_ptr(), (wide.len() - 1) as i32, &mut r, cmd.align);
            SelectObject(mem_dc, old_font);
            DeleteObject(hfont);
        }
    }

    BitBlt(hdc, 0, 0, w, h, mem_dc, 0, 0, SRCCOPY);

    SelectObject(mem_dc, old_bmp);
    DeleteObject(hbm);
    DeleteDC(mem_dc);
    EndPaint(hwnd, &ps);
}

struct TextCmd {
    rect: RECT,
    text: String,
    color: u32,
    align: u32,
    bold: bool,
    font_px: i32,
}

struct DibCanvas<'a> {
    pixels: &'a mut [u32],
    w: i32,
    h: i32,
}

impl<'a> DibCanvas<'a> {
    #[inline]
    fn set_px(&mut self, x: i32, y: i32, col: u32) {
        if x >= 0 && y >= 0 && x < self.w && y < self.h {
            self.pixels[(y as usize) * (self.w as usize) + (x as usize)] = col;
        }
    }

    fn fill_rect(&mut self, x: i32, y: i32, w: i32, h: i32, col: u32) {
        let x0 = x.max(0);
        let y0 = y.max(0);
        let x1 = (x + w).min(self.w);
        let y1 = (y + h).min(self.h);
        if x0 >= x1 || y0 >= y1 {
            return;
        }
        let stride = self.w as usize;
        for py in y0..y1 {
            let row = (py as usize) * stride;
            self.pixels[row + (x0 as usize)..row + (x1 as usize)].fill(col);
        }
    }

    fn stroke_rect(&mut self, x: i32, y: i32, w: i32, h: i32, t: i32, col: u32) {
        let t = t.max(1);
        self.fill_rect(x, y, w, t, col);
        self.fill_rect(x, y + h - t, w, t, col);
        self.fill_rect(x, y, t, h, col);
        self.fill_rect(x + w - t, y, t, h, col);
    }

    #[allow(clippy::too_many_arguments)]
    fn draw_corner_brackets(
        &mut self,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        len: i32,
        t: i32,
        col: u32,
    ) {
        let len = len.min(w / 2).min(h / 2).max(2);
        let t = t.max(1);
        // Top-left
        self.fill_rect(x, y, len, t, col);
        self.fill_rect(x, y, t, len, col);
        // Top-right
        self.fill_rect(x + w - len, y, len, t, col);
        self.fill_rect(x + w - t, y, t, len, col);
        // Bottom-left
        self.fill_rect(x, y + h - t, len, t, col);
        self.fill_rect(x, y + h - len, t, len, col);
        // Bottom-right
        self.fill_rect(x + w - len, y + h - t, len, t, col);
        self.fill_rect(x + w - t, y + h - len, t, len, col);
    }

    fn draw_cross(&mut self, cx: i32, cy: i32, arm: i32, thickness: i32, col: u32) {
        let half = (thickness / 2).max(0);
        for d in -arm..=arm {
            for dy in -half..=half {
                for dx in -half..=half {
                    self.set_px(cx + d + dx, cy + d + dy, col);
                    self.set_px(cx + d + dx, cy - d + dy, col);
                }
            }
        }
    }
}

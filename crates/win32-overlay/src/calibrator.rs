//! Interactive translucent Win32 drag-box 5x6 grid calibrator (`F9`).
//!
//! Opens a fullscreen virtual-desktop translucent Win32 overlay with a crosshair cursor.
//! Dragging a rectangle previews the 5x6 cells live; releasing confirms, Esc/RMB cancels.

use app_i18n::tr;
use std::ffi::c_void;
use std::mem::size_of;
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::thread;

use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    BeginPaint, BitBlt, CreateCompatibleDC, CreateDIBSection, CreateFontW, DeleteDC, DeleteObject,
    DrawTextW, EndPaint, InvalidateRect, SelectObject, SetBkMode, SetTextColor, BITMAPINFO,
    BITMAPINFOHEADER, BI_RGB, CLIP_DEFAULT_PRECIS, DEFAULT_CHARSET, DEFAULT_PITCH, DIB_RGB_COLORS,
    DT_CENTER, DT_NOPREFIX, DT_SINGLELINE, DT_VCENTER, FF_SWISS, FW_BOLD, NONANTIALIASED_QUALITY,
    OUT_DEFAULT_PRECIS, PAINTSTRUCT, SRCCOPY, TRANSPARENT,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    ReleaseCapture, SetCapture, VK_ESCAPE, VK_RETURN,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetMessageW,
    GetWindowLongPtrW, LoadCursorW, PostQuitMessage, RegisterClassExW, SetCursor,
    SetLayeredWindowAttributes, SetWindowLongPtrW, ShowWindow, TranslateMessage, UnregisterClassW,
    CREATESTRUCTW, CS_HREDRAW, CS_VREDRAW, GWLP_USERDATA, IDC_CROSS, LWA_ALPHA, MSG, SW_SHOW,
    WM_DESTROY, WM_ERASEBKGND, WM_KEYDOWN, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE, WM_NCCREATE,
    WM_PAINT, WM_RBUTTONDOWN, WM_SETCURSOR, WNDCLASSEXW, WS_EX_LAYERED, WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST, WS_POPUP, WS_VISIBLE,
};

use crate::lottery_overlay::{compute_cell_rects, OverlayGridRect};
use crate::win32_helpers::{get_virtual_screen_rect, to_wide};

static CALIBRATOR_ACTIVE: AtomicBool = AtomicBool::new(false);
static CAL_CLASS_COUNTER: AtomicUsize = AtomicUsize::new(1);

const MIN_CAL_W: i32 = 120;
const MIN_CAL_H: i32 = 100;

struct CalibratorState {
    vx: i32,
    vy: i32,
    vw: i32,
    vh: i32,
    dragging: bool,
    start_x: i32,
    start_y: i32,
    cur_x: i32,
    cur_y: i32,
    result: Option<OverlayGridRect>,
}

/// Returns `true` if the interactive calibrator window is currently open.
pub fn is_calibrator_active() -> bool {
    CALIBRATOR_ACTIVE.load(Ordering::SeqCst)
}

/// Launch the interactive translucent 5x6 Win32 drag-box calibrator on a background thread.
///
/// Calls `on_done(Some(rect))` on confirmation or `on_done(None)` on cancel.
/// Returns `false` if a calibrator session is already active.
pub fn start_calibrator<F>(on_done: F) -> bool
where
    F: FnOnce(Option<OverlayGridRect>) + Send + 'static,
{
    if CALIBRATOR_ACTIVE
        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
        .is_err()
    {
        return false;
    }

    thread::Builder::new()
        .name("stalzone-calibrator".to_string())
        .spawn(move || {
            let result = run_calibrator_modal();
            CALIBRATOR_ACTIVE.store(false, Ordering::SeqCst);
            on_done(result);
        })
        .is_ok()
}

fn run_calibrator_modal() -> Option<OverlayGridRect> {
    unsafe {
        let (vx, vy, vw, vh) = get_virtual_screen_rect();
        let hinstance = GetModuleHandleW(null());
        let id = CAL_CLASS_COUNTER.fetch_add(1, Ordering::Relaxed);
        let class_name = to_wide(&format!("SkhronCalibrator_{}", id));
        let title = to_wide("Skhron: grid calibration");

        let cursor = LoadCursorW(null_mut(), IDC_CROSS);
        let wc = WNDCLASSEXW {
            cbSize: size_of::<WNDCLASSEXW>() as u32,
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(calibrator_wnd_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinstance,
            hIcon: null_mut(),
            hCursor: cursor,
            hbrBackground: null_mut(),
            lpszMenuName: null(),
            lpszClassName: class_name.as_ptr(),
            hIconSm: null_mut(),
        };
        RegisterClassExW(&wc);

        let state = Box::new(CalibratorState {
            vx,
            vy,
            vw,
            vh,
            dragging: false,
            start_x: 0,
            start_y: 0,
            cur_x: 0,
            cur_y: 0,
            result: None,
        });
        let state_ptr = Box::into_raw(state);

        let hwnd = CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED,
            class_name.as_ptr(),
            title.as_ptr(),
            WS_POPUP | WS_VISIBLE,
            vx,
            vy,
            vw,
            vh,
            null_mut(),
            null_mut(),
            hinstance,
            state_ptr as *mut c_void,
        );

        if hwnd.is_null() {
            let _ = Box::from_raw(state_ptr);
            UnregisterClassW(class_name.as_ptr(), hinstance);
            return None;
        }

        SetLayeredWindowAttributes(hwnd, 0, 145, LWA_ALPHA);
        ShowWindow(hwnd, SW_SHOW);

        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }

        let final_state = Box::from_raw(state_ptr);
        UnregisterClassW(class_name.as_ptr(), hinstance);
        final_state.result
    }
}

#[inline]
fn lparam_xy(lparam: LPARAM) -> (i32, i32) {
    let x = (lparam as i16) as i32;
    let y = ((lparam >> 16) as i16) as i32;
    (x, y)
}

unsafe extern "system" fn calibrator_wnd_proc(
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
        WM_SETCURSOR => {
            let cursor = LoadCursorW(null_mut(), IDC_CROSS);
            if !cursor.is_null() {
                SetCursor(cursor);
            }
            1
        }
        WM_LBUTTONDOWN => {
            let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut CalibratorState;
            if !ptr.is_null() {
                let st = &mut *ptr;
                let (x, y) = lparam_xy(lparam);
                st.dragging = true;
                st.start_x = x;
                st.start_y = y;
                st.cur_x = x;
                st.cur_y = y;
                SetCapture(hwnd);
                InvalidateRect(hwnd, null(), 0);
            }
            0
        }
        WM_MOUSEMOVE => {
            let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut CalibratorState;
            if !ptr.is_null() {
                let st = &mut *ptr;
                if st.dragging {
                    let (x, y) = lparam_xy(lparam);
                    st.cur_x = x;
                    st.cur_y = y;
                    InvalidateRect(hwnd, null(), 0);
                }
            }
            0
        }
        WM_LBUTTONUP => {
            let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut CalibratorState;
            if !ptr.is_null() {
                let st = &mut *ptr;
                if st.dragging {
                    ReleaseCapture();
                    st.dragging = false;
                    let (x, y) = lparam_xy(lparam);
                    st.cur_x = x;
                    st.cur_y = y;
                    let rx = st.start_x.min(st.cur_x);
                    let ry = st.start_y.min(st.cur_y);
                    let rw = (st.start_x - st.cur_x).abs();
                    let rh = (st.start_y - st.cur_y).abs();
                    if rw >= MIN_CAL_W && rh >= MIN_CAL_H {
                        st.result = Some(OverlayGridRect {
                            x: st.vx + rx,
                            y: st.vy + ry,
                            w: rw,
                            h: rh,
                            gap_x_ratio: 0.097,
                            gap_y_ratio: 0.097,
                        });
                        DestroyWindow(hwnd);
                    } else {
                        InvalidateRect(hwnd, null(), 0);
                    }
                }
            }
            0
        }
        WM_RBUTTONDOWN => {
            DestroyWindow(hwnd);
            0
        }
        WM_KEYDOWN => {
            let vk = wparam as u16;
            if vk == VK_ESCAPE {
                DestroyWindow(hwnd);
            } else if vk == VK_RETURN {
                let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut CalibratorState;
                if !ptr.is_null() {
                    let st = &mut *ptr;
                    let rx = st.start_x.min(st.cur_x);
                    let ry = st.start_y.min(st.cur_y);
                    let rw = (st.start_x - st.cur_x).abs();
                    let rh = (st.start_y - st.cur_y).abs();
                    if rw >= MIN_CAL_W && rh >= MIN_CAL_H {
                        st.result = Some(OverlayGridRect {
                            x: st.vx + rx,
                            y: st.vy + ry,
                            w: rw,
                            h: rh,
                            gap_x_ratio: 0.097,
                            gap_y_ratio: 0.097,
                        });
                        DestroyWindow(hwnd);
                    }
                }
            }
            0
        }
        WM_PAINT => {
            paint_calibrator(hwnd);
            0
        }
        WM_DESTROY => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

unsafe fn paint_calibrator(hwnd: HWND) {
    let mut ps: PAINTSTRUCT = std::mem::zeroed();
    let hdc = BeginPaint(hwnd, &mut ps);
    if hdc.is_null() {
        return;
    }
    let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const CalibratorState;
    if ptr.is_null() {
        EndPaint(hwnd, &ps);
        return;
    }
    let st = &*ptr;
    let w = st.vw;
    let h = st.vh;

    let mem_dc = CreateCompatibleDC(hdc);
    if mem_dc.is_null() {
        EndPaint(hwnd, &ps);
        return;
    }

    let mut bmi: BITMAPINFO = std::mem::zeroed();
    bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
    bmi.bmiHeader.biWidth = w;
    bmi.bmiHeader.biHeight = -h;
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
    pixels.fill(0x000D_1117); // #0d1117 dark backdrop

    let fill_rect = |px: &mut [u32], x: i32, y: i32, rw: i32, rh: i32, col: u32| {
        let x0 = x.max(0);
        let y0 = y.max(0);
        let x1 = (x + rw).min(w);
        let y1 = (y + rh).min(h);
        if x0 >= x1 || y0 >= y1 {
            return;
        }
        let stride = w as usize;
        for py in y0..y1 {
            let row = (py as usize) * stride;
            px[row + (x0 as usize)..row + (x1 as usize)].fill(col);
        }
    };

    let stroke_rect = |px: &mut [u32], x: i32, y: i32, rw: i32, rh: i32, t: i32, col: u32| {
        fill_rect(px, x, y, rw, t, col);
        fill_rect(px, x, y + rh - t, rw, t, col);
        fill_rect(px, x, y, t, rh, col);
        fill_rect(px, x + rw - t, y, t, rh, col);
    };

    // Draw top instruction banner
    let banner_w = 640.min(w - 40);
    let banner_h = 40;
    let banner_x = (w - banner_w) / 2;
    let banner_y = 24;
    fill_rect(pixels, banner_x, banner_y, banner_w, banner_h, 0x0014_1923);
    stroke_rect(pixels, banner_x, banner_y, banner_w, banner_h, 1, 0x004D_88C4);

    let rx = st.start_x.min(st.cur_x);
    let ry = st.start_y.min(st.cur_y);
    let rw = (st.start_x - st.cur_x).abs();
    let rh = (st.start_y - st.cur_y).abs();

    let mut dim_label: Option<(RECT, String)> = None;
    if rw > 10 && rh > 10 {
        // Lighten interior slightly
        fill_rect(pixels, rx, ry, rw, rh, 0x001E_2838);
        let valid = rw >= MIN_CAL_W && rh >= MIN_CAL_H;
        let border_col = if valid { 0x00F5_B942 } else { 0x00C8_4B4B };
        stroke_rect(pixels, rx, ry, rw, rh, 2, border_col);

        if valid {
            let preview_cal = OverlayGridRect {
                x: rx,
                y: ry,
                w: rw,
                h: rh,
                gap_x_ratio: 0.097,
                gap_y_ratio: 0.097,
            };
            for &(cx, cy, cw, ch) in &compute_cell_rects(&preview_cal) {
                stroke_rect(pixels, cx, cy, cw, ch, 1, 0x004D_88C4);
            }
        }

        let pill_y = (ry - 26).max(banner_y + banner_h + 6);
        fill_rect(pixels, rx, pill_y, 160, 22, 0x0014_1923);
        stroke_rect(pixels, rx, pill_y, 160, 22, 1, border_col);
        dim_label = Some((
            RECT {
                left: rx,
                top: pill_y,
                right: rx + 160,
                bottom: pill_y + 22,
            },
            format!("{} x {} px", rw, rh),
        ));
    }

    // Draw banner & dimension text
    SetBkMode(mem_dc, TRANSPARENT as i32);
    let face = to_wide("Segoe UI");
    let hfont = CreateFontW(
        -15,
        0,
        0,
        0,
        FW_BOLD as i32,
        0,
        0,
        0,
        DEFAULT_CHARSET as u32,
        OUT_DEFAULT_PRECIS as u32,
        CLIP_DEFAULT_PRECIS as u32,
        NONANTIALIASED_QUALITY as u32,
        (DEFAULT_PITCH | FF_SWISS) as u32,
        face.as_ptr(),
    );
    if !hfont.is_null() {
        let old_f = SelectObject(mem_dc, hfont);
        SetTextColor(mem_dc, 0x00F5_ECE6); // light text
        let msg = to_wide(tr(
            "Обведи поле 5 на 6 мышью. Esc отменит",
            "Drag a box around the 5 by 6 grid. Esc cancels",
            "Обведи поле 5 на 6 мишею. Esc скасує",
        ));
        let mut r = RECT {
            left: banner_x,
            top: banner_y,
            right: banner_x + banner_w,
            bottom: banner_y + banner_h,
        };
        DrawTextW(
            mem_dc,
            msg.as_ptr(),
            (msg.len() - 1) as i32,
            &mut r,
            DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
        );

        if let Some((mut dr, label)) = dim_label {
            SetTextColor(mem_dc, 0x0042_B9F5); // COLORREF for RGB(245, 185, 66)
            let wlabel = to_wide(&label);
            DrawTextW(
                mem_dc,
                wlabel.as_ptr(),
                (wlabel.len() - 1) as i32,
                &mut dr,
                DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            );
        }

        SelectObject(mem_dc, old_f);
        DeleteObject(hfont);
    }

    BitBlt(hdc, 0, 0, w, h, mem_dc, 0, 0, SRCCOPY);
    SelectObject(mem_dc, old_bmp);
    DeleteObject(hbm);
    DeleteDC(mem_dc);
    EndPaint(hwnd, &ps);
}

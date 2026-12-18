//! Native passive Win32 overlay, calibrator, global hotkeys, and single-instance mutex crate
//! for **Stalzone Master v2.0.0**.
//!
//! Strictly uses standard documented Windows desktop APIs only.

pub mod calibrator;
pub mod hotkeys;
pub mod lottery_overlay;
pub mod single_instance;
pub mod win32_helpers;

pub use calibrator::{is_calibrator_active, start_calibrator};
pub use hotkeys::{check_hotkey_conflicts, parse_hotkey_string, HotkeyCheckResult, WinHotkeyManager};
pub use lottery_overlay::{
    compute_cell_rects, LotteryOverlay, OverlayGridRect, OverlayRecommendation, OverlayState,
};
pub use single_instance::{SingleInstanceGuard, DEFAULT_MUTEX_NAME};
pub use win32_helpers::{
    apply_overlay_window_flags, capture_screen_rect_bgra, get_monitor_rect_for_point,
    get_primary_monitor_rect, get_virtual_screen_rect, get_window_display_affinity,
    get_window_dpi, set_window_click_through, set_window_exclude_from_capture,
    set_window_layered_opacity, update_overlay_alpha, DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE,
    DISPLAY_AFFINITY_NONE, OVERLAY_CHROMA_COLORREF, OVERLAY_CHROMA_RGB,
};

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use std::time::Duration;

    #[test]
    fn test_parse_hotkey_string_valid_and_invalid() {
        let (mods, vk) = parse_hotkey_string("F8").expect("F8 valid");
        assert_eq!(vk, 0x77);
        assert_ne!(mods, 0);

        let (mods_m, vk_m) = parse_hotkey_string("Alt+Shift+M").expect("Alt+Shift+M valid");
        assert_eq!(vk_m, b'M' as u32);
        assert_eq!(mods_m & 0x0001, 0x0001); // MOD_ALT
        assert_eq!(mods_m & 0x0004, 0x0004); // MOD_SHIFT

        assert!(parse_hotkey_string("Ctrl+F8+F9").is_none());
        assert!(parse_hotkey_string("").is_none());
        assert!(parse_hotkey_string("InvalidKeyName").is_none());
    }

    #[test]
    fn test_single_instance_mutex_blocks_second_and_releases_cleanly() {
        let mutex_name = format!(
            "Local\\StalzoneMaster_TestMutex_{}",
            std::process::id()
        );
        {
            let first = SingleInstanceGuard::acquire(&mutex_name);
            assert!(first.is_primary(), "first guard must acquire lock");
            assert!(!first.already_running());

            let second = SingleInstanceGuard::acquire(&mutex_name);
            assert!(!second.is_primary(), "second guard must detect duplicate");
            assert!(second.already_running());
        }
        // After first guard is dropped, a new guard must succeed again.
        let third = SingleInstanceGuard::acquire(&mutex_name);
        assert!(third.is_primary(), "mutex must be released cleanly on drop");
    }

    #[test]
    fn test_hotkey_manager_register_and_teardown() {
        let mgr = WinHotkeyManager::start(|_action| {});
        let mut bindings = HashMap::new();
        // Use uncommon high-F combos for CI/desktop conflict safety
        bindings.insert("test_a".to_string(), "Ctrl+Alt+Shift+F21".to_string());
        bindings.insert("test_b".to_string(), "Ctrl+Alt+Shift+F22".to_string());
        bindings.insert("test_dup".to_string(), "Ctrl+Alt+Shift+F21".to_string());
        bindings.insert("test_bad".to_string(), "Bogus+Key".to_string());

        let results = mgr.register_all(bindings);
        let by_action: HashMap<String, HotkeyCheckResult> = results
            .into_iter()
            .map(|r| (r.action.clone(), r))
            .collect();

        assert!(by_action["test_a"].ok, "test_a should register cleanly");
        assert!(by_action["test_b"].ok, "test_b should register cleanly");
        assert!(!by_action["test_dup"].ok, "duplicate combo must be rejected");
        assert!(!by_action["test_bad"].ok, "invalid syntax must be rejected");

        mgr.unregister_all();
        assert!(mgr.diagnostics().is_empty());
        drop(mgr);
    }

    #[test]
    fn test_live_overlay_wda_exclude_from_capture_and_zero_leak_gdi_capture() {
        let mut overlay = LotteryOverlay::spawn();
        let hwnd = overlay.hwnd();
        assert_ne!(hwnd, 0, "overlay HWND must be created");

        // Verify WDA_EXCLUDEFROMCAPTURE == 0x11 immediately on created window
        assert_eq!(
            overlay.display_affinity(),
            DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE,
            "overlay must have WDA_EXCLUDEFROMCAPTURE (0x11)"
        );
        assert_eq!(DISPLAY_AFFINITY_EXCLUDE_FROM_CAPTURE, 0x11);

        // Capture baseline desktop pixels BEFORE showing the overlay at a known rect
        let test_cal = OverlayGridRect {
            x: 120,
            y: 120,
            w: 300,
            h: 250,
            gap_x_ratio: 0.097,
            gap_y_ratio: 0.097,
        };
        let cap_x = test_cal.x;
        let cap_y = test_cal.y - 44;
        let cap_w = test_cal.w;
        let cap_h = 44 + test_cal.h;

        let baseline = capture_screen_rect_bgra(cap_x, cap_y, cap_w, cap_h);

        // Show overlay with bright gold #1 recommendation & HUD header
        let state = OverlayState {
            calibration: Some(test_cal),
            visible: true,
            enabled: true,
            opacity: 1.0,
            yellows_found: 1,
            clicks_made: 3,
            expected_total_clicks: 11.2,
            recommendations: vec![
                OverlayRecommendation {
                    cell: 0,
                    prob_yellow: 0.42,
                    expected_remaining: 8.2,
                    score: 1.0,
                },
                OverlayRecommendation {
                    cell: 7,
                    prob_yellow: 0.28,
                    expected_remaining: 8.5,
                    score: 0.8,
                },
            ],
            ..OverlayState::default()
        };
        overlay.update(state);
        // Allow DWM & overlay message loop to process WM_APP_SYNC_STATE + WM_PAINT
        std::thread::sleep(Duration::from_millis(120));

        // Re-verify WDA_EXCLUDEFROMCAPTURE == 0x11 while visible
        assert_eq!(
            overlay.display_affinity(),
            0x11,
            "visible overlay must preserve WDA_EXCLUDEFROMCAPTURE (0x11)"
        );

        // Capture desktop pixels WHILE overlay is visible:
        // None of the overlay's signature #1 gold pixels (245, 185, 66) may leak into capture!
        if let (Some(before), Some(during)) =
            (baseline, capture_screen_rect_bgra(cap_x, cap_y, cap_w, cap_h))
        {
            assert_eq!(before.len(), during.len());
            let mut leaked_gold = 0usize;
            for (b_px, d_px) in before.chunks_exact(4).zip(during.chunks_exact(4)) {
                // Check if a pixel turned into our exact overlay gold (B=66, G=185, R=245)
                // when it was NOT gold before.
                let was_gold = b_px[0] == 66 && b_px[1] == 185 && b_px[2] == 245;
                let now_gold = d_px[0] == 66 && d_px[1] == 185 && d_px[2] == 245;
                if now_gold && !was_gold {
                    leaked_gold += 1;
                }
            }
            assert_eq!(
                leaked_gold, 0,
                "WDA_EXCLUDEFROMCAPTURE overlay must leak 0 gold pixels into GDI screen capture"
            );
        }

        // Clean teardown must exit promptly
        overlay.shutdown();
        assert_eq!(overlay.hwnd(), 0);
    }

    #[test]
    fn test_compute_cell_rects_geometry() {
        let cal = OverlayGridRect {
            x: 100,
            y: 200,
            w: 600,
            h: 500,
            gap_x_ratio: 0.097,
            gap_y_ratio: 0.097,
        };
        let rects = compute_cell_rects(&cal);
        assert_eq!(rects.len(), 30);
        assert_eq!(rects[0].0, 100);
        assert_eq!(rects[0].1, 200);
        // Rightmost cell end should match cal.x + cal.w closely
        let last_col = rects[5];
        assert!((last_col.0 + last_col.2 - (cal.x + cal.w)).abs() <= 2);
        let last_row = rects[29];
        assert!((last_row.1 + last_row.3 - (cal.y + cal.h)).abs() <= 2);
    }
}

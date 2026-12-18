//! Lazy secondary Tauri WebView2 Zone Map overlay (`label = "map_overlay"`).
//!
//! - Created ONLY on first `Alt+M` / `map_toggle` (0 MB RAM until opened!)
//! - Persistent WebView2 profile in `data/web_profile/`
//! - Presets (`pda_center`, `mini_tr`, `mini_tl`, `custom`)
//! - Win32 layered opacity (`30..100%`), Ghost click-through (`Alt+Shift+M`), `WDA_EXCLUDEFROMCAPTURE`
//! - Compact CSS injection for clean tactical map viewport
//! - Automatic RAM unload timer (`map_auto_unload_minutes`) destroying the WebView2 window after hide.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use url::Url;
use win32_overlay::{
    get_primary_monitor_rect, set_window_click_through, set_window_exclude_from_capture,
    set_window_layered_opacity,
};

use crate::config::{validate_map_url, AppConfig};

pub const MAP_WINDOW_LABEL: &str = "map_overlay";

const COMPACT_MAP_CSS_JS: &str = r#"
(function() {
  if (document.getElementById('sz-master-compact-css')) return;
  const style = document.createElement('style');
  style.id = 'sz-master-compact-css';
  style.textContent = `
    header, footer, nav[aria-label="Footer"], .cookie-banner, [class*="ad-banner"] {
      display: none !important;
    }
    html, body {
      overflow: hidden !important;
      background: #0d1117 !important;
    }
  `;
  (document.head || document.documentElement).appendChild(style);
})();
"#;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapOverlayState {
    pub visible: bool,
    pub loaded: bool,
    pub click_through: bool,
    pub preset: String,
    pub opacity: f64,
    pub url: String,
    pub compact_css: bool,
    pub exclude_capture: bool,
    pub auto_unload_minutes: u32,
    pub idle_seconds: u64,
}

#[derive(Debug, Default)]
pub struct MapRuntimeTracker {
    pub visible: bool,
    pub hidden_since: Option<Instant>,
}

pub fn compute_preset_rect(preset: &str, custom_rect: &[i32]) -> (i32, i32, i32, i32) {
    let (mx, my, mw, mh) = get_primary_monitor_rect();
    match preset {
        "mini_tr" => {
            let w = ((mw as f64) * 0.32).round().clamp(340.0, 720.0) as i32;
            let h = ((mh as f64) * 0.36).round().clamp(260.0, 560.0) as i32;
            (mx + mw - w - 18, my + 18, w, h)
        }
        "mini_tl" => {
            let w = ((mw as f64) * 0.32).round().clamp(340.0, 720.0) as i32;
            let h = ((mh as f64) * 0.36).round().clamp(260.0, 560.0) as i32;
            (mx + 18, my + 18, w, h)
        }
        "custom" if custom_rect.len() == 4 => (
            custom_rect[0],
            custom_rect[1],
            custom_rect[2].max(240),
            custom_rect[3].max(180),
        ),
        _ => {
            // pda_center
            let w = ((mw as f64) * 0.78).round().clamp(720.0, 1680.0) as i32;
            let h = ((mh as f64) * 0.80).round().clamp(520.0, 1120.0) as i32;
            (mx + (mw - w) / 2, my + (mh - h) / 2, w, h)
        }
    }
}

pub fn get_map_state(
    app: &AppHandle,
    cfg: &AppConfig,
    tracker: &Mutex<MapRuntimeTracker>,
) -> MapOverlayState {
    let loaded = app.get_webview_window(MAP_WINDOW_LABEL).is_some();
    let (visible, idle_seconds) = if loaded {
        tracker
            .lock()
            .map(|g| {
                let idle = if g.visible {
                    0
                } else {
                    g.hidden_since.map(|t| t.elapsed().as_secs()).unwrap_or(0)
                };
                (g.visible, idle)
            })
            .unwrap_or((false, 0))
    } else {
        (false, 0)
    };
    MapOverlayState {
        visible,
        loaded,
        click_through: cfg.map_click_through,
        preset: cfg.map_preset.clone(),
        opacity: cfg.map_opacity,
        url: cfg.map_url.clone(),
        compact_css: cfg.map_compact_css,
        exclude_capture: cfg.map_exclude_capture,
        auto_unload_minutes: cfg.map_auto_unload_minutes,
        idle_seconds,
    }
}

fn emit_map_state(app: &AppHandle, state: &MapOverlayState) {
    if let Some(main_win) = app.get_webview_window("main") {
        let _ = main_win.emit("map:state", state);
    }
}

fn apply_win32_styles(win: &WebviewWindow, cfg: &AppConfig) {
    if let Ok(hwnd) = win.hwnd() {
        let raw = hwnd.0 as isize;
        let _ = set_window_layered_opacity(raw, cfg.map_opacity as f32);
        let _ = set_window_click_through(raw, cfg.map_click_through);
        let _ = set_window_exclude_from_capture(raw, cfg.map_exclude_capture);
    }
    if cfg.map_compact_css {
        let _ = win.eval(COMPACT_MAP_CSS_JS);
    }
}

/// Ensure the lazy `map_overlay` WebView2 window exists (creating it only on first use).
pub fn ensure_map_window(
    app: &AppHandle,
    cfg: &AppConfig,
    web_profile_dir: &PathBuf,
) -> Result<WebviewWindow, String> {
    if let Some(win) = app.get_webview_window(MAP_WINDOW_LABEL) {
        return Ok(win);
    }

    let safe_url = validate_map_url(&cfg.map_url);
    let parsed = Url::parse(&safe_url).map_err(|e| format!("Invalid map URL: {}", e))?;
    let (x, y, w, h) = compute_preset_rect(&cfg.map_preset, &cfg.map_rect);

    let mut builder = WebviewWindowBuilder::new(app, MAP_WINDOW_LABEL, WebviewUrl::External(parsed))
        .title("Карта Зоны — STALZONE Master")
        .decorations(true)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(true)
        .visible(false)
        .data_directory(web_profile_dir.clone());

    if cfg.map_compact_css {
        builder = builder.initialization_script(COMPACT_MAP_CSS_JS);
    }

    let win = builder
        .build()
        .map_err(|e| format!("Failed to create map_overlay window: {}", e))?;

    let _ = win.set_position(PhysicalPosition::new(x, y));
    let _ = win.set_size(PhysicalSize::new(w as u32, h as u32));
    apply_win32_styles(&win, cfg);
    Ok(win)
}

/// Show or hide the Zone Map overlay (creating it lazily on first show).
pub fn toggle_map_overlay(
    app: &AppHandle,
    cfg: &AppConfig,
    web_profile_dir: &PathBuf,
    tracker: &Mutex<MapRuntimeTracker>,
    force_visible: Option<bool>,
) -> Result<MapOverlayState, String> {
    let currently_visible = app.get_webview_window(MAP_WINDOW_LABEL).is_some()
        && tracker.lock().map(|g| g.visible).unwrap_or(false);
    let target_visible = force_visible.unwrap_or(!currently_visible);

    if target_visible {
        let win = ensure_map_window(app, cfg, web_profile_dir)?;
        apply_win32_styles(&win, cfg);
        let _ = win.show();
        if !cfg.map_click_through {
            let _ = win.set_focus();
        }
        if let Ok(mut g) = tracker.lock() {
            g.visible = true;
            g.hidden_since = None;
        }
    } else if let Some(win) = app.get_webview_window(MAP_WINDOW_LABEL) {
        let _ = win.hide();
        if let Ok(mut g) = tracker.lock() {
            g.visible = false;
            g.hidden_since = Some(Instant::now());
        }
    } else if let Ok(mut g) = tracker.lock() {
        g.visible = false;
        g.hidden_since = None;
    }

    let state = get_map_state(app, cfg, tracker);
    emit_map_state(app, &state);
    Ok(state)
}

/// Apply updated config (opacity, click-through, WDA, preset, URL) to a live `map_overlay` window.
pub fn sync_map_window_styles(
    app: &AppHandle,
    cfg: &AppConfig,
    tracker: &Mutex<MapRuntimeTracker>,
    reposition: bool,
    navigate: bool,
) -> MapOverlayState {
    if let Some(win) = app.get_webview_window(MAP_WINDOW_LABEL) {
        if reposition {
            let (x, y, w, h) = compute_preset_rect(&cfg.map_preset, &cfg.map_rect);
            let _ = win.set_position(PhysicalPosition::new(x, y));
            let _ = win.set_size(PhysicalSize::new(w as u32, h as u32));
        }
        if navigate {
            let safe_url = validate_map_url(&cfg.map_url);
            if let Ok(parsed) = Url::parse(&safe_url) {
                let _ = win.navigate(parsed);
            }
        }
        apply_win32_styles(&win, cfg);
    }
    let state = get_map_state(app, cfg, tracker);
    emit_map_state(app, &state);
    state
}

/// Destroy the `map_overlay` WebView2 window to immediately reclaim all WebView2 RAM.
pub fn unload_map_engine(
    app: &AppHandle,
    cfg: &AppConfig,
    tracker: &Mutex<MapRuntimeTracker>,
) -> MapOverlayState {
    if let Some(win) = app.get_webview_window(MAP_WINDOW_LABEL) {
        let _ = win.destroy();
    }
    if let Ok(mut g) = tracker.lock() {
        g.visible = false;
        g.hidden_since = None;
    }
    let state = get_map_state(app, cfg, tracker);
    emit_map_state(app, &state);
    state
}

/// Spawn a lightweight background watcher that destroys hidden `map_overlay` after `map_auto_unload_minutes`.
pub fn spawn_map_auto_unload_watcher(
    app: AppHandle,
    config: Arc<Mutex<AppConfig>>,
    tracker: Arc<Mutex<MapRuntimeTracker>>,
) {
    std::thread::Builder::new()
        .name("stalzone-map-reaper".to_string())
        .spawn(move || loop {
            std::thread::sleep(Duration::from_secs(15));
            let (auto_mins, cfg_snap) = match config.lock() {
                Ok(c) => (c.map_auto_unload_minutes, c.clone()),
                Err(_) => continue,
            };
            if auto_mins == 0 {
                continue;
            }
            let should_unload = tracker
                .lock()
                .ok()
                .and_then(|g| {
                    if !g.visible {
                        g.hidden_since
                            .map(|t| t.elapsed() >= Duration::from_secs((auto_mins as u64) * 60))
                    } else {
                        None
                    }
                })
                .unwrap_or(false);

            if should_unload && app.get_webview_window(MAP_WINDOW_LABEL).is_some() {
                unload_map_engine(&app, &cfg_snap, &tracker);
            }
        })
        .ok();
}

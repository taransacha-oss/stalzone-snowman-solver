//! Skhron: an unofficial fan companion for STALZONE, the Tauri host application.
//!
//! - Ultra-Light Tray: destroys the `main` WebView2 window on close/minimize to tray (~12-22 MB RAM)
//!   while keeping native Win32 Tray, `CaptureWorker`, `LotteryOverlay`, and `WinHotkeyManager` alive.
//! - Lazy `map_overlay` WebView2 window created only on first `Alt+M` with automatic RAM reaper.
//! - 100% passive Win32 compliance: zero process memory access, zero low-level input hooks, zero input injection.

pub mod asset_cache;
pub mod capture_worker;
pub mod commands;
pub mod config;
pub mod diagnostics;
pub mod map_overlay;
pub mod memory;
pub mod updater;

use std::path::PathBuf;
use std::sync::{Arc, Mutex, RwLock};
use std::time::Instant;

use app_i18n::tr;
use snowman_core::{BoardAnalyticsStore, SnowmanSolver, StatsStore};
use stalzone_db::DatabaseStore;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent, Wry};
use win32_overlay::{LotteryOverlay, SingleInstanceGuard, WinHotkeyManager};

use crate::asset_cache::AssetCache;
use crate::capture_worker::CaptureWorker;
use crate::config::{load_config, save_config, AppConfig, AppPaths, APP_NAME};
use crate::map_overlay::{
    spawn_map_auto_unload_watcher, sync_map_window_styles, toggle_map_overlay, MapRuntimeTracker,
};
use crate::updater::check_latest_release_default;

pub struct AppState {
    pub paths: AppPaths,
    pub config: Arc<Mutex<AppConfig>>,
    pub solver: Arc<SnowmanSolver>,
    pub stats: Arc<Mutex<StatsStore>>,
    pub analytics: Arc<Mutex<BoardAnalyticsStore>>,
    pub overlay: Arc<Mutex<LotteryOverlay>>,
    pub capture_worker: Arc<Mutex<CaptureWorker>>,
    pub hotkeys: Arc<Mutex<WinHotkeyManager>>,
    pub db: Arc<RwLock<Option<DatabaseStore>>>,
    pub db_load_ms: Arc<Mutex<f64>>,
    pub map_tracker: Arc<Mutex<MapRuntimeTracker>>,
    pub last_route: Arc<Mutex<String>>,
    _single_instance: SingleInstanceGuard,
}

/// Opens the database of the chosen server with texts in the chosen language.
/// Gives `None` when the file is missing or damaged, and the time it took in milliseconds.
pub fn load_database(paths: &AppPaths, cfg: &AppConfig) -> (Option<DatabaseStore>, f64) {
    let started = Instant::now();
    let store = DatabaseStore::load_localized(paths.database_path(cfg.realm()), cfg.text_prefs()).ok();
    (store, started.elapsed().as_secs_f64() * 1000.0)
}

/// Show existing `main` window OR recreate it cleanly in Ultra-Light Tray mode (~150 ms).
pub fn show_or_recreate_main_window(app: &AppHandle, route: Option<&str>) {
    let target_route = {
        let state = app.state::<AppState>();
        let mut r = state.last_route.lock().unwrap();
        if let Some(new_r) = route {
            *r = new_r.to_string();
        }
        r.clone()
    };

    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
        if let Some(r) = route {
            let _ = win.emit("nav:open_route", r);
        }
        return;
    }

    let url_path = if target_route.is_empty() || target_route == "snowman" {
        PathBuf::from("index.html")
    } else {
        PathBuf::from(format!("index.html?route={}", target_route))
    };

    let builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::App(url_path))
        .title(APP_NAME)
        .inner_size(1280.0, 780.0)
        .min_inner_size(960.0, 640.0)
        .resizable(true)
        .center()
        .visible(true);

    let win_res = if let Some(icon) = app.default_window_icon() {
        builder.icon(icon.clone()).and_then(|b| b.build())
    } else {
        builder.build()
    };

    if let Ok(win) = win_res {
        let _ = win.set_focus();
        if !target_route.is_empty() {
            let win_clone = win.clone();
            let route_clone = target_route;
            std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(220));
                let _ = win_clone.emit("nav:open_route", route_clone);
            });
        }
    }
}

/// Collapse the `main` window to tray (destroying WebView2 when `ultra_light_tray == true`).
pub fn hide_or_destroy_main_window(app: &AppHandle) {
    let ultra_light = app
        .state::<AppState>()
        .config
        .lock()
        .map(|c| c.ultra_light_tray)
        .unwrap_or(true);

    if let Some(win) = app.get_webview_window("main") {
        if ultra_light {
            let _ = win.destroy();
        } else {
            let _ = win.hide();
        }
    }
}

fn handle_hotkey_action(app: &AppHandle, action: &str) {
    let state = app.state::<AppState>();
    match action {
        "reset_card" => {
            if let Ok(w) = state.capture_worker.lock() {
                let _ = w.reset_board();
            }
        }
        "toggle_minimal" => {
            {
                let mut cfg = state.config.lock().unwrap();
                cfg.minimal_mode = !cfg.minimal_mode;
                let _ = save_config(&cfg, &state.paths.config_path);
            }
            if let Ok(w) = state.capture_worker.lock() {
                w.sync_overlay_from_config();
            }
        }
        "toggle_overlay" => {
            if let Ok(w) = state.capture_worker.lock() {
                let _ = w.toggle_paused();
            }
        }
        "calibrate" => {
            let worker_arc = Arc::clone(&state.capture_worker);
            win32_overlay::start_calibrator(move |rect_opt| {
                if let Some(rect) = rect_opt {
                    if let Ok(w) = worker_arc.lock() {
                        w.apply_manual_calibration(rect);
                    }
                }
            });
        }
        "toggle_panel" => {
            if let Some(win) = app.get_webview_window("main") {
                let visible = win.is_visible().unwrap_or(false);
                if visible {
                    hide_or_destroy_main_window(app);
                } else {
                    show_or_recreate_main_window(app, None);
                }
            } else {
                show_or_recreate_main_window(app, None);
            }
        }
        "toggle_map" => {
            let cfg = state.config.lock().unwrap().clone();
            let _ = toggle_map_overlay(
                app,
                &cfg,
                &state.paths.web_profile_dir,
                &state.map_tracker,
                None,
            );
        }
        "toggle_map_clickthrough" => {
            let cfg = {
                let mut g = state.config.lock().unwrap();
                g.map_click_through = !g.map_click_through;
                let _ = save_config(&g, &state.paths.config_path);
                g.clone()
            };
            sync_map_window_styles(app, &cfg, &state.map_tracker, false, false);
        }
        _ => {}
    }
}

const TRAY_ID: &str = "skhron-tray";

fn build_tray_menu(app: &AppHandle) -> tauri::Result<Menu<Wry>> {
    let item = |id: &str, text: &str| MenuItem::with_id(app, id, text, true, None::<&str>);
    Menu::with_items(
        app,
        &[
            &item("tray_panel", tr("Открыть", "Open", "Відкрити"))?,
            &item("tray_map", tr("Карта Зоны", "Zone map", "Мапа Зони"))?,
            &item(
                "tray_map_ct",
                tr("Клики сквозь карту", "Click through the map", "Кліки крізь мапу"),
            )?,
            &PredefinedMenuItem::separator(app)?,
            &item("tray_pause", tr("Пауза подсказок", "Pause hints", "Пауза підказок"))?,
            &item(
                "tray_safe",
                tr("Чтение экрана: вкл/выкл", "Screen reading: on/off", "Читання екрана: увімк/вимк"),
            )?,
            &PredefinedMenuItem::separator(app)?,
            &item(
                "tray_update",
                tr("Проверить обновления", "Check for updates", "Перевірити оновлення"),
            )?,
            &item("tray_quit", tr("Выход", "Quit", "Вихід"))?,
        ],
    )
}

/// Rewrites the tray menu after the language changes.
pub fn refresh_tray_menu(app: &AppHandle) {
    if let (Some(tray), Ok(menu)) = (app.tray_by_id(TRAY_ID), build_tray_menu(app)) {
        let _ = tray.set_menu(Some(menu));
    }
}

fn setup_tray(app: &AppHandle) -> tauri::Result<()> {
    let menu = build_tray_menu(app)?;

    let mut tray_builder = TrayIconBuilder::with_id(TRAY_ID)
        .tooltip(APP_NAME)
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "tray_panel" => off_main_thread(app, |app| show_or_recreate_main_window(app, None)),
            "tray_map" => off_main_thread(app, |app| handle_hotkey_action(app, "toggle_map")),
            "tray_map_ct" => {
                off_main_thread(app, |app| handle_hotkey_action(app, "toggle_map_clickthrough"))
            }
            "tray_pause" => handle_hotkey_action(app, "toggle_overlay"),
            "tray_safe" => {
                let state = app.state::<AppState>();
                let next_safe = !state.config.lock().unwrap().safe_manual_mode;
                if let Ok(w) = state.capture_worker.lock() {
                    let _ = w.set_safe_mode(next_safe);
                };
            }
            "tray_update" => {
                off_main_thread(app, |app| {
                    show_or_recreate_main_window(app, Some("settings"));
                    let res = check_latest_release_default();
                    if let Some(info) = res.update {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.emit("update:available", &info);
                        }
                    }
                });
            }
            "tray_quit" => {
                shutdown_services(app);
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                off_main_thread(tray.app_handle(), |app| show_or_recreate_main_window(app, None));
            }
        });

    if let Some(icon) = app.default_window_icon() {
        tray_builder = tray_builder.icon(icon.clone());
    }

    tray_builder.build(app)?;
    Ok(())
}

/// Creating a window inside a tray handler blocks the event loop the window needs on Windows,
/// so everything that may open one runs on its own thread.
fn off_main_thread(app: &AppHandle, action: impl FnOnce(&AppHandle) + Send + 'static) {
    let app = app.clone();
    std::thread::spawn(move || action(&app));
}

fn shutdown_services(app: &AppHandle) {
    let state = app.state::<AppState>();
    if let Ok(mut w) = state.capture_worker.lock() {
        w.shutdown();
    };
    if let Ok(mut ov) = state.overlay.lock() {
        ov.shutdown();
    };
    if let Ok(mut hk) = state.hotkeys.lock() {
        hk.shutdown();
    };
}

pub fn run() {
    // Keeps a second copy from starting next to the first one.
    let single_instance = SingleInstanceGuard::acquire_default();
    if single_instance.already_running() {
        return;
    }

    let paths = AppPaths::resolve();
    let cfg = load_config(&paths.config_path);
    app_i18n::set_lang(cfg.lang());

    let book_opt = paths.opening_book_path.is_file().then_some(paths.opening_book_path.as_path());
    let solver = Arc::new(SnowmanSolver::new(book_opt, true));
    let stats = Arc::new(Mutex::new(StatsStore::open(&paths.stats_path)));
    let analytics = Arc::new(Mutex::new(BoardAnalyticsStore::open(&paths.analytics_path)));

    let (loaded_db, db_load_ms) = load_database(&paths, &cfg);
    let assets = AssetCache::start(paths.icon_cache_dir.clone());

    let app_res = tauri::Builder::default()
        .register_asynchronous_uri_scheme_protocol(asset_cache::SCHEME, move |_ctx, request, responder| {
            assets.handle(request.uri().path(), responder);
        })
        .setup(move |app| {
            let handle = app.handle().clone();
            let config_arc = Arc::new(Mutex::new(cfg.clone()));
            let overlay_arc = Arc::new(Mutex::new(LotteryOverlay::spawn()));
            let map_tracker = Arc::new(Mutex::new(MapRuntimeTracker::default()));

            let capture_worker = CaptureWorker::spawn(
                handle.clone(),
                paths.clone(),
                Arc::clone(&config_arc),
                Arc::clone(&solver),
                Arc::clone(&stats),
                Arc::clone(&analytics),
                Arc::clone(&overlay_arc),
            );
            let worker_arc = Arc::new(Mutex::new(capture_worker));

            // Dedicated Win32 global hotkey pump (`RegisterHotKey`)
            let hk_app = handle.clone();
            let hk_mgr = WinHotkeyManager::start(move |action| {
                handle_hotkey_action(&hk_app, action);
            });
            let _ = hk_mgr.register_all(cfg.hotkeys.clone());
            let hk_arc = Arc::new(Mutex::new(hk_mgr));

            // Background RAM auto-unload watcher for lazy `map_overlay`
            spawn_map_auto_unload_watcher(
                handle.clone(),
                Arc::clone(&config_arc),
                Arc::clone(&map_tracker),
            );

            app.manage(AppState {
                paths: paths.clone(),
                config: Arc::clone(&config_arc),
                solver: Arc::clone(&solver),
                stats: Arc::clone(&stats),
                analytics: Arc::clone(&analytics),
                overlay: Arc::clone(&overlay_arc),
                capture_worker: Arc::clone(&worker_arc),
                hotkeys: Arc::clone(&hk_arc),
                db: Arc::new(RwLock::new(loaded_db)),
                db_load_ms: Arc::new(Mutex::new(db_load_ms)),
                map_tracker: Arc::clone(&map_tracker),
                last_route: Arc::new(Mutex::new("snowman".to_string())),
                _single_instance: single_instance,
            });

            setup_tray(&handle)?;

            // Non-blocking startup update check
            if cfg.check_updates_on_startup {
                let upd_app = handle.clone();
                let skipped = cfg.skipped_version.clone();
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_secs(3));
                    let res = check_latest_release_default();
                    if let Some(info) = res.update {
                        if !skipped.eq_ignore_ascii_case(&info.latest_version) {
                            if let Some(win) = upd_app.get_webview_window("main") {
                                let _ = win.emit("update:available", &info);
                            }
                        }
                    }
                });
            }

            Ok(())
        })
        .on_window_event(|window, event| {
            let label = window.label();
            if label == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    hide_or_destroy_main_window(window.app_handle());
                }
            } else if label == crate::map_overlay::MAP_WINDOW_LABEL {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    let _ = window.hide();
                    let state = window.app_handle().state::<AppState>();
                    if let Ok(mut g) = state.map_tracker.lock() {
                        g.visible = false;
                        g.hidden_since = Some(Instant::now());
                    };
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            // System
            commands::get_app_info,
            commands::get_config,
            commands::save_config,
            commands::run_diagnostics,
            commands::check_updates,
            commands::download_update,
            commands::apply_update,
            commands::create_bug_report,
            commands::get_memory_stats,
            commands::open_external_url,
            // Snowman
            commands::snowman_solve,
            commands::snowman_get_live_state,
            commands::snowman_reset_board,
            commands::snowman_set_paused,
            commands::snowman_trigger_autodetect,
            commands::snowman_start_calibrator,
            commands::snowman_get_stats,
            commands::snowman_clear_stats,
            commands::snowman_export_stats_csv,
            commands::snowman_get_patterns,
            commands::snowman_set_game_mode,
            commands::snowman_set_safe_mode,
            // EXBO DB & Calculators
            commands::db_get_meta,
            commands::db_sync_from_github,
            commands::db_search_items,
            commands::db_get_item,
            commands::db_list_categories,
            commands::calc_build,
            commands::list_saved_builds,
            commands::save_build,
            commands::delete_build,
            commands::calc_ttk,
            commands::calc_modules,
            commands::get_compatible_attachments,
            commands::calc_barter_tree,
            commands::list_barter_targets,
            commands::list_hideout_recipes,
            commands::calc_upgrade,
            commands::calc_sensitivity,
            commands::format_pda_text,
            commands::calc_battlepass,
            commands::calc_arsenal,
            commands::calc_donate,
            commands::list_tier_lists,
            commands::save_tier_list,
            commands::delete_tier_list,
            commands::exbo_api_auction,
            commands::exbo_api_character,
            // Map
            commands::map_toggle,
            commands::map_set_click_through,
            commands::map_apply_preset,
            commands::map_set_opacity,
            commands::map_set_url,
            commands::map_unload_engine,
            commands::map_get_state,
        ])
        .build(tauri::generate_context!());

    if let Ok(app) = app_res {
        app.run(|app_handle, event| match event {
            RunEvent::ExitRequested { api, code, .. } => {
                // Keep pure Rust tray + overlay + capture worker + hotkeys alive when
                // all WebView2 windows are destroyed in Ultra-Light Tray mode!
                if code.is_none() {
                    api.prevent_exit();
                }
            }
            RunEvent::Exit => {
                shutdown_services(app_handle);
            }
            _ => {}
        });
    }
}

#[cfg(test)]
mod tests {
    use crate::config::{load_config, save_config, validate_map_url, AppConfig};
    use crate::diagnostics::{build_github_bug_issue_url, sanitize_text};
    use crate::updater::{is_newer_version, parse_semver, parse_sha256sums};

    #[test]
    fn test_old_config_with_bom_keeps_its_values() {
        let dir = std::env::temp_dir().join(format!("sz_cfg_test_{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("config.json");

        // An old config with a UTF-8 BOM and without the newer fields
        let legacy_json = "\u{FEFF}{\"capture_fps\": 6.0, \"theme\": \"dark\", \"map_opacity\": 0.85, \"game_mode\": \"turbovik\"}";
        std::fs::write(&path, legacy_json).unwrap();

        let loaded = load_config(&path);
        assert_eq!(loaded.capture_fps, 6.0);
        assert_eq!(loaded.theme, "dark");
        assert_eq!(loaded.map_opacity, 0.85);
        assert_eq!(loaded.game_mode, "turbovik");
        assert!(loaded.ultra_light_tray);
        assert!(!loaded.sidebar_collapsed);
        assert_eq!(loaded.exbo_api_token, "");
        assert!(loaded.hotkeys.contains_key("toggle_map"));

        save_config(&loaded, &path).unwrap();
        let reloaded = load_config(&path);
        assert_eq!(loaded, reloaded);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_validate_map_url_rejects_bad_schemes() {
        assert_eq!(
            validate_map_url("https://stalzone.wiki/maps"),
            "https://stalzone.wiki/maps"
        );
        assert_eq!(
            validate_map_url("javascript:alert(1)"),
            crate::config::DEFAULT_MAP_URL
        );
        assert_eq!(
            validate_map_url("file:///C:/Windows/win.ini"),
            crate::config::DEFAULT_MAP_URL
        );
    }

    #[test]
    fn test_updater_semver_and_sha256sums() {
        assert_eq!(parse_semver("v2.0.1"), Some((2, 0, 1)));
        assert_eq!(parse_semver("2.0"), Some((2, 0, 0)));
        assert!(is_newer_version("2.0.1", "2.0.0"));
        assert!(!is_newer_version("2.0.0", "2.0.0"));
        assert!(!is_newer_version("1.1.0", "2.0.0"));

        let sums = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  Skhron-v1.0.1-win64.zip\n";
        assert_eq!(
            parse_sha256sums(sums, "Skhron-v1.0.1-win64.zip").as_deref(),
            Some("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
        );
    }

    #[test]
    fn test_diagnostics_sanitizes_tokens_and_builds_issue_url() {
        let raw = "{\n  \"exbo_api_token\": \"secret_token_12345\",\n  \"ok\": true\n}";
        let clean = sanitize_text(raw);
        assert!(!clean.contains("secret_token_12345"));
        assert!(clean.contains("<REDACTED>"));

        let url = build_github_bug_issue_url("Test crash", "diag.zip");
        assert!(url.starts_with(crate::config::ISSUES_URL));
        assert!(url.contains(concat!("version=v", env!("CARGO_PKG_VERSION"))));
    }

    #[test]
    fn test_default_app_config_valid() {
        let mut cfg = AppConfig::default();
        cfg.capture_fps = 999.0;
        cfg.map_opacity = -1.0;
        cfg.sanitize();
        assert_eq!(cfg.capture_fps, 12.0);
        assert_eq!(cfg.map_opacity, 0.30);
    }
}

//! Persistent application configuration and the directory layout.
//!
//! - UTF-8 BOM stripping on read
//! - Atomic write (temp file + flush + sync_all + rename)
//! - Portable `APP_DIR/data` with `%LOCALAPPDATA%\Skhron\data` fallback

use std::collections::HashMap;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

use app_i18n::Lang;
use serde::{Deserialize, Serialize};
use stalzone_db::{Realm, TextPrefs};
use win32_overlay::OverlayGridRect;

pub const APP_NAME: &str = "Skhron";
pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
pub const GITHUB_REPO: &str = "taransacha-oss/skhron";
pub const RELEASES_URL: &str = "https://github.com/taransacha-oss/skhron/releases";
pub const ISSUES_URL: &str = "https://github.com/taransacha-oss/skhron/issues/new";
pub const DEFAULT_MAP_URL: &str = "https://stalzone.wiki/maps";
const DEFAULT_MAP_URL_EN: &str = "https://stalzone.wiki/en/maps";
pub const DEFAULT_GAP_RATIO: f64 = 0.097;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct GridCalibrationConfig {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
    #[serde(default = "default_gap_ratio")]
    pub gap_x_ratio: f64,
    #[serde(default = "default_gap_ratio")]
    pub gap_y_ratio: f64,
}

impl From<OverlayGridRect> for GridCalibrationConfig {
    fn from(r: OverlayGridRect) -> Self {
        Self {
            x: r.x,
            y: r.y,
            w: r.w,
            h: r.h,
            gap_x_ratio: clamp_f64(r.gap_x_ratio, DEFAULT_GAP_RATIO, 0.0, 0.45),
            gap_y_ratio: clamp_f64(r.gap_y_ratio, DEFAULT_GAP_RATIO, 0.0, 0.45),
        }
    }
}

impl From<&GridCalibrationConfig> for OverlayGridRect {
    fn from(c: &GridCalibrationConfig) -> Self {
        Self {
            x: c.x,
            y: c.y,
            w: c.w,
            h: c.h,
            gap_x_ratio: clamp_f64(c.gap_x_ratio, DEFAULT_GAP_RATIO, 0.0, 0.45),
            gap_y_ratio: clamp_f64(c.gap_y_ratio, DEFAULT_GAP_RATIO, 0.0, 0.45),
        }
    }
}

fn default_gap_ratio() -> f64 {
    DEFAULT_GAP_RATIO
}

pub fn default_hotkeys() -> HashMap<String, String> {
    let mut m = HashMap::new();
    m.insert("reset_card".to_string(), "F6".to_string());
    m.insert("toggle_minimal".to_string(), "F7".to_string());
    m.insert("toggle_overlay".to_string(), "F8".to_string());
    m.insert("calibrate".to_string(), "F9".to_string());
    m.insert("toggle_panel".to_string(), "F10".to_string());
    m.insert("toggle_map".to_string(), "Alt+M".to_string());
    m.insert(
        "toggle_map_clickthrough".to_string(),
        "Alt+Shift+M".to_string(),
    );
    m
}

fn default_capture_fps() -> f64 {
    4.5
}
fn default_true() -> bool {
    true
}
fn default_overlay_opacity() -> f64 {
    0.94
}
fn default_game_mode() -> String {
    "auto".to_string()
}
fn default_adaptive_alpha() -> f64 {
    30.0
}
fn default_theme() -> String {
    "winter".to_string()
}
fn default_snowfall_intensity() -> String {
    "medium".to_string()
}
fn default_map_url() -> String {
    DEFAULT_MAP_URL.to_string()
}
fn default_map_preset() -> String {
    "pda_center".to_string()
}
fn default_map_opacity() -> f64 {
    0.90
}
fn default_map_auto_unload() -> u32 {
    5
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct AppConfig {
    /// `ru` or `eu`: which game servers the item data belongs to.
    pub server: String,
    /// Interface language: `ru`, `en` or `uk`.
    pub language: String,
    /// Language of item names: `auto`, `ru` or `en`. The game itself has no Ukrainian names.
    pub item_names: String,
    pub calibrations: HashMap<String, GridCalibrationConfig>,
    pub hotkeys: HashMap<String, String>,
    pub capture_fps: f64,
    pub auto_hide: bool,
    pub auto_detect_enabled: bool,
    pub minimal_mode: bool,
    pub overlay_opacity: f64,
    pub game_mode: String,
    pub show_runner_up: bool,
    pub show_zero_markers: bool,
    pub sound_alerts: bool,
    pub use_adaptive_prior: bool,
    pub adaptive_prior_alpha: f64,
    pub theme: String,
    pub safe_manual_mode: bool,
    pub check_updates_on_startup: bool,
    pub skipped_version: String,
    pub onboarding_completed: bool,
    pub snowfall_enabled: bool,
    pub snowfall_intensity: String,
    pub sleep_when_game_closed: bool,
    pub map_url: String,
    pub map_preset: String,
    pub map_opacity: f64,
    pub map_click_through: bool,
    pub map_exclude_capture: bool,
    pub map_compact_css: bool,
    pub map_auto_unload_minutes: u32,
    pub map_rect: Vec<i32>,
    // v2.0.0 fields
    pub ultra_light_tray: bool,
    pub sidebar_collapsed: bool,
    pub exbo_api_token: String,
    pub last_db_sync: String,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            server: "ru".to_string(),
            language: "ru".to_string(),
            item_names: "auto".to_string(),
            calibrations: HashMap::new(),
            hotkeys: default_hotkeys(),
            capture_fps: default_capture_fps(),
            auto_hide: default_true(),
            auto_detect_enabled: default_true(),
            minimal_mode: false,
            overlay_opacity: default_overlay_opacity(),
            game_mode: default_game_mode(),
            show_runner_up: default_true(),
            show_zero_markers: default_true(),
            sound_alerts: false,
            use_adaptive_prior: false,
            adaptive_prior_alpha: default_adaptive_alpha(),
            theme: default_theme(),
            // Reading the screen is the player's own decision, so a fresh install does not do it.
            safe_manual_mode: true,
            check_updates_on_startup: default_true(),
            skipped_version: String::new(),
            onboarding_completed: false,
            snowfall_enabled: default_true(),
            snowfall_intensity: default_snowfall_intensity(),
            sleep_when_game_closed: default_true(),
            map_url: default_map_url(),
            map_preset: default_map_preset(),
            map_opacity: default_map_opacity(),
            map_click_through: false,
            map_exclude_capture: false,
            map_compact_css: default_true(),
            map_auto_unload_minutes: default_map_auto_unload(),
            map_rect: Vec::new(),
            ultra_light_tray: default_true(),
            sidebar_collapsed: false,
            exbo_api_token: String::new(),
            last_db_sync: String::new(),
        }
    }
}

impl AppConfig {
    /// Normalize & clamp all fields after deserializing untrusted or legacy JSON.
    pub fn sanitize(&mut self) {
        if !matches!(self.server.as_str(), "ru" | "eu") {
            self.server = "ru".to_string();
        }
        self.language = self.lang().code().to_string();
        if !matches!(self.item_names.as_str(), "auto" | "ru" | "en") {
            self.item_names = "auto".to_string();
        }
        let defaults = default_hotkeys();
        for (k, v) in defaults {
            match self.hotkeys.get(&k) {
                Some(existing) if !existing.trim().is_empty() => {}
                _ => {
                    self.hotkeys.insert(k, v);
                }
            }
        }
        for cal in self.calibrations.values_mut() {
            cal.gap_x_ratio = clamp_f64(cal.gap_x_ratio, DEFAULT_GAP_RATIO, 0.0, 0.45);
            cal.gap_y_ratio = clamp_f64(cal.gap_y_ratio, DEFAULT_GAP_RATIO, 0.0, 0.45);
        }
        self.capture_fps = clamp_f64(self.capture_fps, 4.5, 1.5, 12.0);
        self.overlay_opacity = clamp_f64(self.overlay_opacity, 0.94, 0.35, 1.0);
        if !matches!(self.game_mode.as_str(), "auto" | "snowman" | "turbovik") {
            self.game_mode = "auto".to_string();
        }
        self.adaptive_prior_alpha = clamp_f64(self.adaptive_prior_alpha, 30.0, 5.0, 200.0);
        self.theme = self.theme.trim().to_ascii_lowercase();
        if !matches!(self.theme.as_str(), "winter" | "dark") {
            self.theme = "winter".to_string();
        }
        self.snowfall_intensity = self.snowfall_intensity.trim().to_ascii_lowercase();
        if !matches!(
            self.snowfall_intensity.as_str(),
            "light" | "medium" | "blizzard"
        ) {
            self.snowfall_intensity = "medium".to_string();
        }
        self.skipped_version = self.skipped_version.trim().chars().take(32).collect();
        self.map_url = validate_map_url(&self.map_url);
        self.map_preset = self.map_preset.trim().to_ascii_lowercase();
        if !matches!(
            self.map_preset.as_str(),
            "pda_center" | "mini_tr" | "mini_tl" | "custom"
        ) {
            self.map_preset = "pda_center".to_string();
        }
        self.map_opacity = clamp_f64(self.map_opacity, 0.90, 0.30, 1.0);
        self.map_auto_unload_minutes = self.map_auto_unload_minutes.min(60);
        self.map_rect = validate_map_rect(&self.map_rect);
    }

    pub fn lang(&self) -> Lang {
        Lang::from_code(&self.language)
    }

    pub fn realm(&self) -> Realm {
        if self.server == "eu" {
            Realm::Global
        } else {
            Realm::Ru
        }
    }

    /// Address of the map site in the interface language. The site has no Ukrainian version.
    pub fn map_page(&self) -> String {
        let url = validate_map_url(&self.map_url);
        if url == DEFAULT_MAP_URL && self.lang() == Lang::En {
            return DEFAULT_MAP_URL_EN.to_string();
        }
        url
    }

    /// How item texts are shown. Players see the names their own game client shows.
    pub fn text_prefs(&self) -> TextPrefs {
        let labels = self.lang();
        let english_names = match self.item_names.as_str() {
            "ru" => false,
            "en" => true,
            _ => match labels {
                Lang::Ru => false,
                Lang::En => true,
                Lang::Uk => self.realm() == Realm::Global,
            },
        };
        TextPrefs { labels, english_names }
    }

    pub fn get_calibration(&self, screen_w: i32, screen_h: i32) -> Option<OverlayGridRect> {
        let key = format!("{}x{}", screen_w, screen_h);
        let cal = self.calibrations.get(&key)?;
        if cal.w >= 120 && cal.h >= 100 {
            Some(OverlayGridRect::from(cal))
        } else {
            None
        }
    }

    pub fn set_calibration(&mut self, screen_w: i32, screen_h: i32, rect: OverlayGridRect) {
        let key = format!("{}x{}", screen_w, screen_h);
        self.calibrations.insert(key, GridCalibrationConfig::from(rect));
    }
}

pub fn validate_map_url(raw: &str) -> String {
    let url = raw.trim();
    if url.is_empty() || url.len() > 2048 {
        return DEFAULT_MAP_URL.to_string();
    }
    if url.chars().any(|c| c.is_whitespace() || (c as u32) < 32) {
        return DEFAULT_MAP_URL.to_string();
    }
    let lower = url.to_ascii_lowercase();
    if !(lower.starts_with("https://") || lower.starts_with("http://")) {
        return DEFAULT_MAP_URL.to_string();
    }
    let rest = if lower.starts_with("https://") {
        &url[8..]
    } else {
        &url[7..]
    };
    let host = rest.split('/').next().unwrap_or("");
    if host.is_empty() || !host.contains('.') && host != "localhost" && !host.starts_with("localhost:") {
        return DEFAULT_MAP_URL.to_string();
    }
    url.to_string()
}

fn validate_map_rect(rect: &[i32]) -> Vec<i32> {
    if rect.len() != 4 {
        return Vec::new();
    }
    let (x, y, w, h) = (rect[0], rect[1], rect[2], rect[3]);
    if !(-16384..=16384).contains(&x) || !(-16384..=16384).contains(&y) {
        return Vec::new();
    }
    if !(240..=8192).contains(&w) || !(180..=8192).contains(&h) {
        return Vec::new();
    }
    vec![x, y, w, h]
}

fn clamp_f64(val: f64, default: f64, lo: f64, hi: f64) -> f64 {
    if !val.is_finite() {
        return default;
    }
    val.clamp(lo, hi)
}

/// Resolved directory layout of the app.
#[derive(Debug, Clone)]
pub struct AppPaths {
    pub app_dir: PathBuf,
    pub data_dir: PathBuf,
    pub logs_dir: PathBuf,
    pub updates_dir: PathBuf,
    pub web_profile_dir: PathBuf,
    pub icon_cache_dir: PathBuf,
    pub config_path: PathBuf,
    pub stats_path: PathBuf,
    pub analytics_path: PathBuf,
    pub saved_builds_path: PathBuf,
    pub tier_lists_path: PathBuf,
    pub opening_book_path: PathBuf,
}

impl AppPaths {
    /// Resolve portable `APP_DIR/data` (or workspace `data/` during dev) with `%LOCALAPPDATA%\Skhron\data` fallback.
    pub fn resolve() -> Self {
        let exe_dir = std::env::current_exe()
            .ok()
            .and_then(|p| p.parent().map(|d| d.to_path_buf()))
            .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));

        // Detect dev cargo layout (`.../target/<profile>` or `.../target/<triple>/<profile>`)
        let app_dir = detect_app_root(&exe_dir);
        let preferred_data = app_dir.join("data");
        let data_dir = if is_dir_writable(&preferred_data) {
            preferred_data
        } else {
            let local_base = std::env::var_os("LOCALAPPDATA")
                .map(PathBuf::from)
                .unwrap_or_else(|| PathBuf::from("."));
            let fallback = local_base.join(APP_NAME).join("data");
            let _ = fs::create_dir_all(&fallback);
            fallback
        };

        let logs_dir = data_dir.join("logs");
        let updates_dir = data_dir.join("updates");
        let web_profile_dir = data_dir.join("web_profile");
        let icon_cache_dir = data_dir.join("icon_cache");
        let _ = fs::create_dir_all(&logs_dir);

        restore_bundled_asset(&data_dir, &app_dir, "opening_book.json", BUNDLED_OPENING_BOOK);
        for (realm, bytes) in BUNDLED_DATABASES {
            restore_bundled_asset(&data_dir, &app_dir, realm.file_name(), bytes);
        }
        let opening_book_path = find_asset_file(&data_dir, &app_dir, "opening_book.json");

        Self {
            config_path: data_dir.join("config.json"),
            stats_path: data_dir.join("stats.json"),
            analytics_path: data_dir.join("board_analytics.json"),
            saved_builds_path: data_dir.join("saved_builds.json"),
            tier_lists_path: data_dir.join("tier_lists.json"),
            app_dir,
            data_dir,
            logs_dir,
            updates_dir,
            web_profile_dir,
            icon_cache_dir,
            opening_book_path,
        }
    }

    /// Where the item database of one server is stored.
    pub fn database_path(&self, realm: Realm) -> PathBuf {
        find_asset_file(&self.data_dir, &self.app_dir, realm.file_name())
    }
}

fn detect_app_root(exe_dir: &Path) -> PathBuf {
    // If exe sits next to a `data` directory, use exe_dir (portable release layout).
    if exe_dir.join("data").is_dir() {
        return exe_dir.to_path_buf();
    }
    // Check ancestors for cargo dev workspace layout (`target/...` -> workspace root with `data/`).
    let mut cur = Some(exe_dir);
    for _ in 0..5 {
        if let Some(dir) = cur {
            if dir.join("data").join("opening_book.json").is_file() {
                return dir.to_path_buf();
            }
            cur = dir.parent();
        }
    }
    exe_dir.to_path_buf()
}

fn find_asset_file(data_dir: &Path, app_dir: &Path, filename: &str) -> PathBuf {
    let in_data = data_dir.join(filename);
    if in_data.is_file() {
        return in_data;
    }
    let in_app_data = app_dir.join("data").join(filename);
    if in_app_data.is_file() {
        return in_app_data;
    }
    in_data
}

/// Runtime snapshots compiled into the binary, so the app works even when `data/` lacks them.
const BUNDLED_DATABASES: [(Realm, &[u8]); 2] = [
    (Realm::Ru, include_bytes!("../../data/exbo_db_ru.zst")),
    (Realm::Global, include_bytes!("../../data/exbo_db_global.zst")),
];
const BUNDLED_OPENING_BOOK: &[u8] = include_bytes!("../../data/opening_book.json");

/// Write a bundled snapshot into `data_dir` when no copy exists in either data location.
/// Never overwrites an existing file (a newer synced snapshot or the user's own book stays).
fn restore_bundled_asset(data_dir: &Path, app_dir: &Path, filename: &str, bytes: &[u8]) -> bool {
    if data_dir.join(filename).is_file() || app_dir.join("data").join(filename).is_file() {
        return false;
    }
    atomic_write_bytes(&data_dir.join(filename), bytes).is_ok()
}

fn is_dir_writable(dir: &Path) -> bool {
    if fs::create_dir_all(dir).is_err() {
        return false;
    }
    let probe = dir.join(format!(".write_probe_{}.tmp", std::process::id()));
    match File::create(&probe) {
        Ok(mut f) => {
            let ok = f.write_all(b"ok").is_ok();
            drop(f);
            let _ = fs::remove_file(&probe);
            ok
        }
        Err(_) => false,
    }
}

/// Strip UTF-8 BOM (`\u{FEFF}`) if present.
pub fn strip_utf8_bom(s: &str) -> &str {
    s.strip_prefix('\u{FEFF}').unwrap_or(s)
}

/// Atomic UTF-8 text write via sibling temp file + flush + `sync_all` + rename.
pub fn atomic_write_text(path: &Path, content: &str) -> std::io::Result<()> {
    atomic_write_bytes(path, content.as_bytes())
}

/// Atomic binary write via sibling temp file + flush + `sync_all` + rename.
pub fn atomic_write_bytes(path: &Path, content: &[u8]) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp_name = format!(
        ".{}.{}.tmp",
        path.file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("file"),
        std::process::id()
    );
    let tmp_path = path.with_file_name(tmp_name);
    {
        let mut f = File::create(&tmp_path)?;
        f.write_all(content)?;
        f.flush()?;
        let _ = f.sync_all();
    }
    if let Err(err) = fs::rename(&tmp_path, path) {
        // On Windows, fallback if target exists and rename hit sharing edge case
        let _ = fs::copy(&tmp_path, path)?;
        let _ = fs::remove_file(&tmp_path);
        let _ = err;
    }
    Ok(())
}

/// Load `config.json` with UTF-8 BOM stripping and corrupt-file recovery.
pub fn load_config(path: &Path) -> AppConfig {
    if !path.is_file() {
        let cfg = AppConfig::default();
        let _ = save_config(&cfg, path);
        return cfg;
    }
    match fs::read_to_string(path) {
        Ok(raw) => {
            let clean = strip_utf8_bom(&raw);
            match serde_json::from_str::<AppConfig>(clean) {
                Ok(mut cfg) => {
                    // A config from before the first-start questions: ask about the server, the
                    // language and screen reading instead of assuming the old answers.
                    if !clean.contains("\"server\"") {
                        cfg.onboarding_completed = false;
                        cfg.safe_manual_mode = true;
                        cfg.map_exclude_capture = false;
                    }
                    cfg.sanitize();
                    cfg
                }
                Err(_) => {
                    let backup = path.with_extension("json.corrupt");
                    let _ = fs::rename(path, backup);
                    let cfg = AppConfig::default();
                    let _ = save_config(&cfg, path);
                    cfg
                }
            }
        }
        Err(_) => AppConfig::default(),
    }
}

/// Persist `AppConfig` atomically as pretty JSON.
pub fn save_config(cfg: &AppConfig, path: &Path) -> std::io::Result<()> {
    let mut clean = cfg.clone();
    clean.sanitize();
    let json = serde_json::to_string_pretty(&clean)
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
    atomic_write_text(path, &json)
}

#[cfg(test)]
mod bundled_asset_tests {
    use super::*;

    fn temp_root(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("skhron_config_{}_{}", tag, std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("data")).unwrap();
        dir
    }

    #[test]
    fn restores_both_databases_when_data_is_empty() {
        let root = temp_root("restore");
        let data = root.join("data");
        for (realm, bytes) in BUNDLED_DATABASES {
            assert!(restore_bundled_asset(&data, &root, realm.file_name(), bytes));
            let store = stalzone_db::DatabaseStore::load_from_file(&data.join(realm.file_name()));
            assert_eq!(store.unwrap().meta().realm, realm);
        }
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn names_follow_the_server_for_ukrainian() {
        let mut cfg = AppConfig { language: "uk".into(), ..Default::default() };
        assert!(!cfg.text_prefs().english_names);
        cfg.server = "eu".into();
        assert!(cfg.text_prefs().english_names);
        cfg.item_names = "ru".into();
        assert!(!cfg.text_prefs().english_names);
        cfg.language = "klingon".into();
        cfg.sanitize();
        assert_eq!(cfg.language, "ru");
    }

    #[test]
    fn old_config_goes_through_first_start_again() {
        let root = temp_root("old_config");
        let path = root.join("config.json");
        fs::write(&path, br#"{"onboarding_completed":true,"safe_manual_mode":false,"theme":"dark"}"#).unwrap();
        let cfg = load_config(&path);
        assert!(!cfg.onboarding_completed && cfg.safe_manual_mode);
        assert_eq!(cfg.theme, "dark");
        fs::write(&path, br#"{"server":"eu","onboarding_completed":true,"safe_manual_mode":false}"#).unwrap();
        let cfg = load_config(&path);
        assert!(cfg.onboarding_completed && !cfg.safe_manual_mode);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn never_overwrites_existing_snapshot() {
        let root = temp_root("keep");
        let data = root.join("data");
        fs::write(data.join("opening_book.json"), b"{\"user\":true}").unwrap();
        assert!(!restore_bundled_asset(&data, &root, "opening_book.json", BUNDLED_OPENING_BOOK));
        assert_eq!(fs::read(data.join("opening_book.json")).unwrap(), b"{\"user\":true}");
        let _ = fs::remove_dir_all(&root);
    }
}

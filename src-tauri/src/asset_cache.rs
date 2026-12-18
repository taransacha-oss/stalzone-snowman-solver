//! Local disk cache for item icons, served to the UI as `http://szcache.localhost/...`.
//!
//! The first request downloads a picture, every later one reads it from `data/`, so the screens stay
//! fast and work offline. Only one fixed host can be reached and only whitelisted path shapes pass.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::http::{header, Response, StatusCode};
use tauri::UriSchemeResponder;

use stalzone_db::{Realm, USER_AGENT};

pub const SCHEME: &str = "szcache";
const SCHEME_ORIGIN: &str = "http://szcache.localhost";
const WORKERS: usize = 8;
const MAX_ASSET_BYTES: usize = 8 * 1024 * 1024;

/// Address the UI loads an EXBO icon from, for example `/ru/icons/weapon/pistol/abcd.png`.
pub fn icon_url(realm: Realm, icon_path: &str) -> String {
    let path = icon_path.trim();
    if path.is_empty() || path.starts_with("http://") || path.starts_with("https://") {
        return path.to_string();
    }
    format!("{SCHEME_ORIGIN}/{}/{}", realm.folder(), path.trim_start_matches('/'))
}

#[derive(Debug, PartialEq)]
struct Asset {
    source: String,
    file: PathBuf,
}

fn is_name(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

/// Maps a request path to its source and cache file. Anything unexpected gives `None`.
fn resolve(path: &str, icon_dir: &Path) -> Option<Asset> {
    if path.len() > 200 {
        return None;
    }
    let mut parts = path.strip_prefix('/')?.split('/');
    let folder = parts.next()?;
    let realm = Realm::ALL.into_iter().find(|r| r.folder() == folder)?;
    if parts.next()? != "icons" {
        return None;
    }
    let rest: Vec<&str> = parts.collect();
    let (file_name, folders) = rest.split_last()?;
    if !folders.iter().all(|f| is_name(f)) || !is_name(file_name.strip_suffix(".png")?) {
        return None;
    }
    let icon_path = format!("/icons/{}", rest.join("/"));
    Some(Asset {
        source: stalzone_db::icon_url(realm, &icon_path),
        file: folders.iter().fold(icon_dir.join(folder), |p, f| p.join(f)).join(file_name),
    })
}

/// Guards against saving a captive-portal page or an error text as a picture.
fn is_png(bytes: &[u8]) -> bool {
    bytes.starts_with(b"\x89PNG")
}

fn store(file: &Path, bytes: &[u8]) -> std::io::Result<()> {
    static SEQ: AtomicU64 = AtomicU64::new(0);
    if let Some(dir) = file.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = file.with_extension(format!("{}.tmp", SEQ.fetch_add(1, Ordering::Relaxed)));
    fs::write(&tmp, bytes)?;
    fs::rename(&tmp, file).inspect_err(|_| {
        let _ = fs::remove_file(&tmp);
    })
}

fn load(asset: &Asset, client: &reqwest::blocking::Client) -> Result<Vec<u8>, StatusCode> {
    if let Ok(bytes) = fs::read(&asset.file) {
        if is_png(&bytes) {
            return Ok(bytes);
        }
    }
    let resp = client.get(&asset.source).send().map_err(|_| StatusCode::BAD_GATEWAY)?;
    if !resp.status().is_success() {
        return Err(StatusCode::NOT_FOUND);
    }
    let bytes = resp.bytes().map_err(|_| StatusCode::BAD_GATEWAY)?.to_vec();
    if bytes.len() > MAX_ASSET_BYTES || !is_png(&bytes) {
        return Err(StatusCode::BAD_GATEWAY);
    }
    // A full or read-only disk must not hide the picture that was just downloaded.
    let _ = store(&asset.file, &bytes);
    Ok(bytes)
}

fn respond(responder: UriSchemeResponder, result: Result<Vec<u8>, StatusCode>) {
    let builder = Response::builder().header(header::ACCESS_CONTROL_ALLOW_ORIGIN, "*");
    let response = match result {
        Ok(bytes) => builder
            .header(header::CONTENT_TYPE, "image/png")
            .header(header::CACHE_CONTROL, "public, max-age=604800")
            .body(bytes),
        Err(status) => builder
            .status(status)
            .header(header::CACHE_CONTROL, "no-store")
            .body(Vec::new()),
    };
    if let Ok(r) = response {
        responder.respond(r);
    }
}

type Job = (Asset, UriSchemeResponder);

/// Worker pool that answers `szcache` requests without blocking the UI thread.
pub struct AssetCache {
    icon_dir: PathBuf,
    jobs: Mutex<Sender<Job>>,
}

impl AssetCache {
    pub fn start(icon_dir: PathBuf) -> Self {
        let (tx, rx) = channel::<Job>();
        let rx = Arc::new(Mutex::new(rx));
        let client = reqwest::blocking::Client::builder()
            .timeout(Duration::from_secs(20))
            .user_agent(USER_AGENT)
            .build()
            .ok();

        for i in 0..WORKERS {
            let rx = Arc::clone(&rx);
            let client = client.clone();
            let _ = std::thread::Builder::new()
                .name(format!("skhron-assets-{i}"))
                .spawn(move || loop {
                    let job = match rx.lock() {
                        Ok(rx) => rx.recv(),
                        Err(_) => return,
                    };
                    let Ok((asset, responder)) = job else { return };
                    let result = match &client {
                        Some(c) => load(&asset, c),
                        None => Err(StatusCode::BAD_GATEWAY),
                    };
                    respond(responder, result);
                });
        }

        Self { icon_dir, jobs: Mutex::new(tx) }
    }

    pub fn handle(&self, path: &str, responder: UriSchemeResponder) {
        let Some(asset) = resolve(path, &self.icon_dir) else {
            return respond(responder, Err(StatusCode::NOT_FOUND));
        };
        if let Ok(jobs) = self.jobs.lock() {
            let _ = jobs.send((asset, responder));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn check(path: &str) -> Option<Asset> {
        resolve(path, Path::new("icons"))
    }

    #[test]
    fn test_icon_url_points_to_local_cache() {
        assert_eq!(
            icon_url(Realm::Ru, "/icons/weapon/assault_rifle/6wr5j.png"),
            "http://szcache.localhost/ru/icons/weapon/assault_rifle/6wr5j.png"
        );
        assert_eq!(icon_url(Realm::Ru, ""), "");
    }

    #[test]
    fn test_each_server_has_its_own_icons() {
        let ru = check("/ru/icons/weapon/pistol/6wr5j.png").unwrap();
        assert!(ru.source.ends_with("/main/ru/icons/weapon/pistol/6wr5j.png"));
        let eu = check("/global/icons/weapon/pistol/6wr5j.png").unwrap();
        assert!(eu.source.ends_with("/main/global/icons/weapon/pistol/6wr5j.png"));
        assert_eq!(eu.file, Path::new("icons").join("global").join("weapon").join("pistol").join("6wr5j.png"));
        assert_ne!(ru.file, eu.file);
    }

    #[test]
    fn test_resolve_rejects_everything_else() {
        for path in [
            "/ru/icons/../config.json",
            "/ru/icons/..%2f..%2fconfig.png",
            "/ru/icons/a/../../b.png",
            "/ru/icons/a\\b.png",
            "/ru/icons/C:/b.png",
            "/ru/icons/a.b/c.png",
            "/ru/icons/x.exe",
            "/ru/icons/.png",
            "/ru/items/a.png",
            "/xx/icons/a.png",
            "/icons/weapon/a.png",
            "/../icons/a.png",
            "/ru/icons",
            "/config.json",
            "/",
            "",
        ] {
            assert_eq!(check(path), None, "{path}");
        }
    }
}

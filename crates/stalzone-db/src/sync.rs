use crate::compiler::{compile_from_tar_gz, write_snapshot};
use crate::schema::{DbMeta, EXBO_RAW_RU_BASE, EXBO_REPO_NAME, EXBO_REPO_OWNER, EXBO_TARBALL_URL};
use crate::{DbError, Result};
use reqwest::blocking::Client;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

const USER_AGENT: &str = "StalzoneMaster/2.0.0 (+https://github.com/taransacha-oss/stalzone-master)";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SyncResult {
    pub updated: bool,
    pub previous_sha: String,
    pub latest_sha: String,
    pub snapshot_bytes: u64,
    pub elapsed_ms: u64,
    pub meta: Option<DbMeta>,
    pub message: String,
}

/// Build the official GitHub raw URL for an EXBO item icon.
pub fn icon_url(icon_path: &str) -> String {
    let trimmed = icon_path.trim();
    if trimmed.is_empty() {
        return String::new();
    }
    if trimmed.starts_with("http://") || trimmed.starts_with("https://") {
        return trimmed.to_string();
    }
    if trimmed.starts_with('/') {
        format!("{EXBO_RAW_RU_BASE}{trimmed}")
    } else {
        format!("{EXBO_RAW_RU_BASE}/{trimmed}")
    }
}

/// Sanitize icon_path into a safe relative path inside `cache_dir` and download if missing.
pub fn cache_icon<P: AsRef<Path>>(icon_path: &str, cache_dir: P) -> Result<PathBuf> {
    let clean = icon_path
        .trim()
        .trim_start_matches('/')
        .replace("..", "")
        .replace('\\', "/");
    if clean.is_empty() {
        return Err(DbError::InvalidInput("Empty icon_path".into()));
    }
    let target = cache_dir.as_ref().join(&clean);
    if target.exists() {
        return Ok(target);
    }
    let url = icon_url(icon_path);
    let client = build_client(Duration::from_secs(20))?;
    let resp = client.get(&url).send()?.error_for_status()?;
    let bytes = resp.bytes()?;

    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp = target.with_extension("png.tmp");
    {
        let mut f = File::create(&tmp)?;
        f.write_all(&bytes)?;
        f.flush()?;
    }
    if target.exists() {
        let _ = fs::remove_file(&target);
    }
    fs::rename(&tmp, &target)?;
    Ok(target)
}

/// Query GitHub API for the latest commit SHA on `EXBO-Studio/stalzone-database` `main`.
pub fn fetch_latest_commit_sha() -> Result<String> {
    let client = build_client(Duration::from_secs(15))?;
    let url = format!(
        "https://api.github.com/repos/{EXBO_REPO_OWNER}/{EXBO_REPO_NAME}/commits/main"
    );
    let resp = client
        .get(&url)
        .header("Accept", "application/vnd.github+json")
        .send()?
        .error_for_status()?;
    let val: Value = resp.json()?;
    let sha = val
        .get("sha")
        .and_then(|v| v.as_str())
        .ok_or_else(|| DbError::Parse("GitHub commit response missing sha".into()))?;
    Ok(sha.to_string())
}

/// Check GitHub for newer EXBO database commits; if newer (or `force`), download tarball,
/// compile compact snapshot, and atomically replace `snapshot_path`.
pub fn sync_from_github<P: AsRef<Path>>(
    snapshot_path: P,
    current_sha: Option<&str>,
    force: bool,
) -> Result<SyncResult> {
    let start = Instant::now();
    let prev_sha = current_sha.unwrap_or_default().to_string();
    let latest_sha = fetch_latest_commit_sha()?;

    if !force && !prev_sha.is_empty() && prev_sha == latest_sha && snapshot_path.as_ref().exists() {
        let size = fs::metadata(snapshot_path.as_ref())
            .map(|m| m.len())
            .unwrap_or(0);
        return Ok(SyncResult {
            updated: false,
            previous_sha: prev_sha,
            latest_sha,
            snapshot_bytes: size,
            elapsed_ms: start.elapsed().as_millis() as u64,
            meta: None,
            message: "База EXBO уже актуальна".into(),
        });
    }

    let client = build_client(Duration::from_secs(180))?;
    let resp = client.get(EXBO_TARBALL_URL).send()?.error_for_status()?;
    let db = compile_from_tar_gz(resp, latest_sha.clone())?;
    let snapshot_bytes = write_snapshot(&db, snapshot_path.as_ref(), 19)?;

    Ok(SyncResult {
        updated: true,
        previous_sha: prev_sha,
        latest_sha,
        snapshot_bytes,
        elapsed_ms: start.elapsed().as_millis() as u64,
        meta: Some(db.meta),
        message: "База EXBO успешно обновлена".into(),
    })
}

fn build_client(timeout: Duration) -> Result<Client> {
    Ok(Client::builder()
        .user_agent(USER_AGENT)
        .timeout(timeout)
        .build()?)
}

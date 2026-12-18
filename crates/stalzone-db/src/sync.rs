use crate::compiler::compile_from_tar_gz;
use crate::schema::{
    ExboDatabase, Realm, EXBO_RAW_BASE, EXBO_REPO_NAME, EXBO_REPO_OWNER, EXBO_TARBALL_URL,
};
use crate::{DbError, Result};
use reqwest::blocking::Client;
use serde_json::Value;
use std::time::Duration;

pub const USER_AGENT: &str = concat!("Skhron/", env!("CARGO_PKG_VERSION"));

/// Address of an item icon in the EXBO repository.
pub fn icon_url(realm: Realm, icon_path: &str) -> String {
    let path = icon_path.trim().trim_start_matches('/');
    if path.is_empty() {
        return String::new();
    }
    format!("{EXBO_RAW_BASE}/{}/{path}", realm.folder())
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

/// Downloads the EXBO database and compiles it for every realm.
pub fn download_databases() -> Result<Vec<ExboDatabase>> {
    let sha = fetch_latest_commit_sha()?;
    // The archive is about 150 MB.
    let client = build_client(Duration::from_secs(1200))?;
    let resp = client.get(EXBO_TARBALL_URL).send()?.error_for_status()?;
    compile_from_tar_gz(resp, sha)
}

fn build_client(timeout: Duration) -> Result<Client> {
    Ok(Client::builder()
        .user_agent(USER_AGENT)
        .timeout(timeout)
        .build()?)
}

//! Native Rust GitHub Releases updater with SemVer comparison, streaming download progress,
//! SHA256SUMS.txt verification, and UTF-8 BOM PowerShell portable swap preserving `data/`.

use std::fs::{self, File};
use std::io::{Read, Write};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::config::{APP_VERSION, GITHUB_REPO};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const DETACHED_PROCESS: u32 = 0x0000_0008;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateInfo {
    pub current_version: String,
    pub latest_version: String,
    pub release_url: String,
    pub download_url: String,
    pub sha256_url: String,
    pub release_notes: String,
    pub published_at: String,
    pub size_bytes: u64,
    #[serde(default)]
    pub zip_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateCheckResult {
    pub current_version: String,
    pub update_available: bool,
    pub update: Option<UpdateInfo>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateProgressEvent {
    pub downloaded_bytes: u64,
    pub total_bytes: u64,
    pub percent: f64,
    pub stage: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DownloadedUpdate {
    pub zip_path: String,
    pub sha256: String,
    pub verified: bool,
    pub version: String,
}

/// Parse semantic version like `"v2.0.1"`, `"2.1"`, `"2.0.0-beta.1"` into `(major, minor, patch)`.
pub fn parse_semver(raw: &str) -> Option<(u64, u64, u64)> {
    let trimmed = raw.trim().trim_start_matches(['v', 'V']);
    let core = trimmed.split(['-', '+']).next()?.trim();
    if core.is_empty() {
        return None;
    }
    let mut parts = core.split('.');
    let major: u64 = parts.next()?.parse().ok()?;
    let minor: u64 = match parts.next() {
        Some(p) => p.parse().ok()?,
        None => 0,
    };
    let patch: u64 = match parts.next() {
        Some(p) => p.parse().ok()?,
        None => 0,
    };
    if parts.next().is_some() {
        return None;
    }
    Some((major, minor, patch))
}

pub fn is_newer_version(latest: &str, current: &str) -> bool {
    match (parse_semver(latest), parse_semver(current)) {
        (Some(l), Some(c)) => l > c,
        _ => false,
    }
}

#[derive(Deserialize)]
struct GhRelease {
    tag_name: Option<String>,
    body: Option<String>,
    html_url: Option<String>,
    published_at: Option<String>,
    draft: Option<bool>,
    prerelease: Option<bool>,
    assets: Option<Vec<GhAsset>>,
}

#[derive(Deserialize)]
struct GhAsset {
    name: Option<String>,
    browser_download_url: Option<String>,
    size: Option<u64>,
}

fn pick_release_assets(assets: &[GhAsset]) -> (String, String, u64, String) {
    let mut zip_candidates: Vec<(i32, String, String, u64)> = Vec::new();
    let mut sha256_url = String::new();

    for asset in assets {
        let name = asset.name.as_deref().unwrap_or("").trim();
        let url = asset.browser_download_url.as_deref().unwrap_or("").trim();
        if name.is_empty() || url.is_empty() {
            continue;
        }
        let lower = name.to_ascii_lowercase();
        if lower.ends_with(".zip") {
            let mut score = 0;
            if lower.contains("win64") || lower.contains("win") {
                score += 2;
            }
            if lower.contains("stalzone") || lower.contains("master") {
                score += 1;
            }
            zip_candidates.push((score, url.to_string(), name.to_string(), asset.size.unwrap_or(0)));
        } else if lower == "sha256sums.txt"
            || (lower.contains("sha256") && lower.ends_with(".txt"))
        {
            if sha256_url.is_empty() || lower == "sha256sums.txt" {
                sha256_url = url.to_string();
            }
        }
    }

    zip_candidates.sort_by(|a, b| b.0.cmp(&a.0));
    if let Some((_, url, name, size)) = zip_candidates.into_iter().next() {
        (url, name, size, sha256_url)
    } else {
        (String::new(), String::new(), 0, sha256_url)
    }
}

/// Query GitHub Releases API for a strictly newer non-draft, non-prerelease version.
pub fn check_latest_release(repo: &str, current_version: &str) -> UpdateCheckResult {
    let api_url = format!("https://api.github.com/repos/{}/releases/latest", repo);
    let client = match reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(8))
        .user_agent(format!("StalzoneMaster/{}", current_version))
        .build()
    {
        Ok(c) => c,
        Err(e) => {
            return UpdateCheckResult {
                current_version: current_version.to_string(),
                update_available: false,
                update: None,
                error: Some(format!("HTTP client error: {}", e)),
            };
        }
    };

    let resp = match client
        .get(&api_url)
        .header("Accept", "application/vnd.github+json")
        .send()
    {
        Ok(r) => r,
        Err(e) => {
            return UpdateCheckResult {
                current_version: current_version.to_string(),
                update_available: false,
                update: None,
                error: Some(format!("Network error: {}", e)),
            };
        }
    };

    if !resp.status().is_success() {
        return UpdateCheckResult {
            current_version: current_version.to_string(),
            update_available: false,
            update: None,
            error: Some(format!("GitHub API status {}", resp.status())),
        };
    }

    let rel: GhRelease = match resp.json() {
        Ok(r) => r,
        Err(e) => {
            return UpdateCheckResult {
                current_version: current_version.to_string(),
                update_available: false,
                update: None,
                error: Some(format!("JSON parse error: {}", e)),
            };
        }
    };

    if rel.draft.unwrap_or(false) || rel.prerelease.unwrap_or(false) {
        return UpdateCheckResult {
            current_version: current_version.to_string(),
            update_available: false,
            update: None,
            error: None,
        };
    }

    let tag_name = rel.tag_name.unwrap_or_default().trim().to_string();
    let version = tag_name.trim_start_matches(['v', 'V']).trim().to_string();
    if tag_name.is_empty() || !is_newer_version(&version, current_version) {
        return UpdateCheckResult {
            current_version: current_version.to_string(),
            update_available: false,
            update: None,
            error: None,
        };
    }

    let assets = rel.assets.unwrap_or_default();
    let (zip_url, zip_name, size_bytes, sha256_url) = pick_release_assets(&assets);

    UpdateCheckResult {
        current_version: current_version.to_string(),
        update_available: true,
        update: Some(UpdateInfo {
            current_version: current_version.to_string(),
            latest_version: version,
            release_url: rel.html_url.unwrap_or_default().trim().to_string(),
            download_url: zip_url,
            sha256_url,
            release_notes: rel.body.unwrap_or_default().trim().to_string(),
            published_at: rel.published_at.unwrap_or_default().trim().to_string(),
            size_bytes,
            zip_name,
        }),
        error: None,
    }
}

pub fn check_latest_release_default() -> UpdateCheckResult {
    check_latest_release(GITHUB_REPO, APP_VERSION)
}

/// Parse `SHA256SUMS.txt` lines (`<64-hex>  <filename>`) for `target_filename`.
pub fn parse_sha256sums(text: &str, target_filename: &str) -> Option<String> {
    let target_base = Path::new(target_filename)
        .file_name()?
        .to_str()?
        .to_ascii_lowercase();
    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed.len() < 66 {
            continue;
        }
        let Some((digest, rest)) = trimmed.split_once(char::is_whitespace) else {
            continue;
        };
        if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) {
            continue;
        }
        let fname = rest.trim().trim_start_matches('*').trim();
        let fname_base = Path::new(fname)
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or(fname)
            .to_ascii_lowercase();
        if fname_base == target_base || fname.eq_ignore_ascii_case(target_filename) {
            return Some(digest.to_ascii_lowercase());
        }
    }
    None
}

pub fn compute_file_sha256(path: &Path) -> Result<String, String> {
    let mut f = File::open(path).map_err(|e| format!("open failed: {}", e))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    loop {
        let n = f.read(&mut buf).map_err(|e| format!("read failed: {}", e))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    let digest = hasher.finalize();
    Ok(digest.iter().map(|b| format!("{:02x}", b)).collect())
}

fn validate_http_url(url: &str, label: &str) -> Result<(), String> {
    let u = url.trim();
    if !(u.starts_with("https://") || u.starts_with("http://")) {
        return Err(format!("Invalid {} URL", label));
    }
    Ok(())
}

/// Download the portable release zip with streaming progress and verify `SHA256SUMS.txt` if present.
pub fn download_and_verify_update<F>(
    info: &UpdateInfo,
    dest_dir: &Path,
    mut on_progress: F,
) -> Result<DownloadedUpdate, String>
where
    F: FnMut(UpdateProgressEvent),
{
    validate_http_url(&info.download_url, "update zip")?;
    fs::create_dir_all(dest_dir).map_err(|e| format!("create updates dir failed: {}", e))?;

    let derived_from_url = info
        .download_url
        .rsplit('/')
        .next()
        .unwrap_or("")
        .split('?')
        .next()
        .unwrap_or("");
    let raw_name = if !info.zip_name.trim().is_empty() {
        info.zip_name.clone()
    } else if derived_from_url.ends_with(".zip") {
        derived_from_url.to_string()
    } else {
        format!("StalzoneMaster-v{}-win64.zip", info.latest_version)
    };
    let safe_name = Path::new(&raw_name)
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("update.zip")
        .to_string();

    let final_path = dest_dir.join(&safe_name);
    let part_path = dest_dir.join(format!("{}.part", safe_name));

    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(120))
        .user_agent(format!("StalzoneMaster/{}", APP_VERSION))
        .build()
        .map_err(|e| format!("HTTP client error: {}", e))?;

    let mut resp = client
        .get(&info.download_url)
        .send()
        .map_err(|e| format!("Download failed: {}", e))?;
    if !resp.status().is_success() {
        return Err(format!("Download HTTP status {}", resp.status()));
    }

    let total = resp.content_length().unwrap_or(info.size_bytes);
    let mut downloaded: u64 = 0;

    let write_res = (|| -> Result<(), String> {
        let mut out = File::create(&part_path).map_err(|e| format!("create part file: {}", e))?;
        let mut buf = [0u8; 65536];
        loop {
            let n = resp.read(&mut buf).map_err(|e| format!("stream read: {}", e))?;
            if n == 0 {
                break;
            }
            out.write_all(&buf[..n])
                .map_err(|e| format!("write part file: {}", e))?;
            downloaded += n as u64;
            let pct = if total > 0 {
                ((downloaded as f64 / total as f64) * 100.0).min(100.0)
            } else {
                0.0
            };
            on_progress(UpdateProgressEvent {
                downloaded_bytes: downloaded,
                total_bytes: total,
                percent: pct,
                stage: "downloading".to_string(),
                message: None,
            });
        }
        out.flush().map_err(|e| format!("flush part: {}", e))?;
        Ok(())
    })();

    if let Err(e) = write_res {
        let _ = fs::remove_file(&part_path);
        return Err(e);
    }

    on_progress(UpdateProgressEvent {
        downloaded_bytes: downloaded,
        total_bytes: total,
        percent: 100.0,
        stage: "verifying".to_string(),
        message: Some("Проверка контрольной суммы SHA256...".to_string()),
    });

    let actual_sha = match compute_file_sha256(&part_path) {
        Ok(s) => s,
        Err(e) => {
            let _ = fs::remove_file(&part_path);
            return Err(e);
        }
    };

    let mut verified = false;
    if !info.sha256_url.trim().is_empty() {
        if let Err(e) = validate_http_url(&info.sha256_url, "SHA256SUMS") {
            let _ = fs::remove_file(&part_path);
            return Err(e);
        }
        let sums_text = client
            .get(&info.sha256_url)
            .send()
            .and_then(|r| r.text())
            .map_err(|e| {
                let _ = fs::remove_file(&part_path);
                format!("Failed to download SHA256SUMS.txt: {}", e)
            })?;

        let Some(expected) = parse_sha256sums(&sums_text, &safe_name) else {
            let _ = fs::remove_file(&part_path);
            return Err(format!(
                "SHA256SUMS.txt does not contain an entry for {}",
                safe_name
            ));
        };
        if actual_sha != expected {
            let _ = fs::remove_file(&part_path);
            return Err(format!(
                "SHA256 mismatch for {}: expected {}, got {}",
                safe_name, expected, actual_sha
            ));
        }
        verified = true;
    }

    let _ = fs::remove_file(&final_path);
    fs::rename(&part_path, &final_path).map_err(|e| {
        let _ = fs::remove_file(&part_path);
        format!("finalize zip failed: {}", e)
    })?;

    on_progress(UpdateProgressEvent {
        downloaded_bytes: downloaded,
        total_bytes: total,
        percent: 100.0,
        stage: "ready".to_string(),
        message: Some("Обновление проверено и готово к установке".to_string()),
    });

    Ok(DownloadedUpdate {
        zip_path: final_path.to_string_lossy().to_string(),
        sha256: actual_sha,
        verified,
        version: info.latest_version.clone(),
    })
}

fn ps_quote(val: &str) -> String {
    format!("'{}'", val.replace('\'', "''"))
}

/// Generate a UTF-8 BOM PowerShell script that waits for `current_pid`, extracts the update zip
/// preserving `data/` (while updating `data/exbo_db.zst` and `data/opening_book.json` if included),
/// removes legacy `_internal/`, and relaunches `StalzoneMaster.exe`.
pub fn build_portable_updater_script(
    zip_path: &Path,
    app_dir: &Path,
    exe_name: &str,
    current_pid: u32,
) -> String {
    let zip_str = ps_quote(&zip_path.to_string_lossy());
    let app_str = ps_quote(&app_dir.to_string_lossy());
    let exe_str = ps_quote(exe_name);

    [
        "$ErrorActionPreference = 'Stop'",
        &format!("$ZipPath = {}", zip_str),
        &format!("$AppDir = {}", app_str),
        &format!("$ExeName = {}", exe_str),
        &format!("$TargetPid = {}", current_pid),
        "",
        "for ($i = 0; $i -lt 100; $i++) {",
        "    if ($TargetPid -le 0) { break }",
        "    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue",
        "    if (-not $proc) { break }",
        "    Start-Sleep -Milliseconds 300",
        "}",
        "Start-Sleep -Milliseconds 400",
        "",
        "$StagingDir = Join-Path $AppDir '_update_staging'",
        "if (Test-Path -LiteralPath $StagingDir) {",
        "    Remove-Item -LiteralPath $StagingDir -Recurse -Force",
        "}",
        "Add-Type -AssemblyName System.IO.Compression.FileSystem",
        "[System.IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $StagingDir)",
        "",
        "$TopDirs = @(Get-ChildItem -LiteralPath $StagingDir -Directory)",
        "$TopFiles = @(Get-ChildItem -LiteralPath $StagingDir -File)",
        "if ($TopDirs.Count -eq 1 -and $TopFiles.Count -eq 0) {",
        "    $SourceRoot = $TopDirs[0].FullName",
        "} else {",
        "    $SourceRoot = $StagingDir",
        "}",
        "",
        "$OldInternal = Join-Path $AppDir '_internal'",
        "if (Test-Path -LiteralPath $OldInternal) {",
        "    Remove-Item -LiteralPath $OldInternal -Recurse -Force -ErrorAction SilentlyContinue",
        "}",
        "",
        "Get-ChildItem -LiteralPath $SourceRoot -Force | ForEach-Object {",
        "    if ($_.Name -ieq 'data') {",
        "        $DstData = Join-Path $AppDir 'data'",
        "        New-Item -ItemType Directory -Force -Path $DstData | Out-Null",
        "        foreach ($asset in @('exbo_db.zst', 'opening_book.json')) {",
        "            $SrcAsset = Join-Path $_.FullName $asset",
        "            if (Test-Path -LiteralPath $SrcAsset) {",
        "                Copy-Item -LiteralPath $SrcAsset -Destination (Join-Path $DstData $asset) -Force",
        "            }",
        "        }",
        "        return",
        "    }",
        "    Copy-Item -LiteralPath $_.FullName -Destination $AppDir -Recurse -Force",
        "}",
        "",
        "Remove-Item -LiteralPath $StagingDir -Recurse -Force -ErrorAction SilentlyContinue",
        "$ExePath = Join-Path $AppDir $ExeName",
        "if (Test-Path -LiteralPath $ExePath) {",
        "    Start-Process -FilePath $ExePath -WorkingDirectory $AppDir",
        "}",
        "",
    ]
    .join("\r\n")
}

/// Write UTF-8 BOM `apply_update.ps1` and launch it detached so the app can exit cleanly.
pub fn launch_portable_updater(zip_path: &Path, app_dir: &Path) -> Result<PathBuf, String> {
    let pid = std::process::id();
    let script = build_portable_updater_script(zip_path, app_dir, "StalzoneMaster.exe", pid);
    let script_dir = zip_path.parent().unwrap_or(app_dir);
    fs::create_dir_all(script_dir).map_err(|e| format!("create script dir: {}", e))?;
    let script_path = script_dir.join("apply_update.ps1");

    // UTF-8 with BOM so Windows PowerShell 5.1 reads Cyrillic paths cleanly
    let mut bytes = Vec::with_capacity(script.len() + 3);
    bytes.extend_from_slice(&[0xEF, 0xBB, 0xBF]);
    bytes.extend_from_slice(script.as_bytes());
    fs::write(&script_path, &bytes).map_err(|e| format!("write updater script: {}", e))?;

    Command::new("powershell.exe")
        .args([
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
        ])
        .arg(&script_path)
        .creation_flags(CREATE_NO_WINDOW | DETACHED_PROCESS)
        .spawn()
        .map_err(|e| format!("launch updater script: {}", e))?;

    Ok(script_path)
}

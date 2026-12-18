//! Sanitized diagnostic `.zip` bundle generator, PII stripper, and GitHub Issue URL builder.

use std::fs::{self, File};
use std::io::Write;
use std::path::PathBuf;

use chrono::Utc;
use serde::{Deserialize, Serialize};
use zip::write::SimpleFileOptions;
use zip::ZipWriter;

use crate::config::{AppPaths, APP_NAME, APP_VERSION, ISSUES_URL};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BugReportResult {
    pub bundle_path: String,
    pub bundle_name: String,
    pub issue_url: String,
    pub files_included: Vec<String>,
}

/// Strip usernames, absolute user profile paths, and API tokens before writing any diagnostic file.
pub fn sanitize_text(input: &str) -> String {
    let mut out = input.to_string();

    // Redact current Windows username / profile path if present in environment
    if let Ok(user_profile) = std::env::var("USERPROFILE") {
        if !user_profile.is_empty() {
            out = replace_case_insensitive(&out, &user_profile, "<USERPROFILE>");
            let fwd = user_profile.replace('\\', "/");
            out = replace_case_insensitive(&out, &fwd, "<USERPROFILE>");
        }
    }
    if let Ok(username) = std::env::var("USERNAME") {
        if username.len() >= 3 {
            let win_pat = format!("\\Users\\{}", username);
            let fwd_pat = format!("/Users/{}", username);
            out = replace_case_insensitive(&out, &win_pat, "\\Users\\<USER>");
            out = replace_case_insensitive(&out, &fwd_pat, "/Users/<USER>");
        }
    }

    // Redact JSON `"exbo_api_token": "..."` values
    let mut sanitized_lines = Vec::new();
    for line in out.lines() {
        if line.contains("exbo_api_token") || line.to_ascii_lowercase().contains("authorization") {
            if let Some(colon) = line.find(':') {
                let prefix = &line[..=colon];
                sanitized_lines.push(format!("{} \"<REDACTED>\",", prefix));
                continue;
            }
        }
        sanitized_lines.push(line.to_string());
    }
    sanitized_lines.join("\n")
}

fn replace_case_insensitive(haystack: &str, needle: &str, replacement: &str) -> String {
    if needle.is_empty() {
        return haystack.to_string();
    }
    let lower_h = haystack.to_ascii_lowercase();
    let lower_n = needle.to_ascii_lowercase();
    let mut result = String::with_capacity(haystack.len());
    let mut start = 0;
    while let Some(pos) = lower_h[start..].find(&lower_n) {
        let abs = start + pos;
        result.push_str(&haystack[start..abs]);
        result.push_str(replacement);
        start = abs + needle.len();
    }
    result.push_str(&haystack[start..]);
    result
}

/// Create a sanitized `.zip` diagnostic bundle in `data/logs/` and return the pre-filled GitHub Issue URL.
pub fn create_diagnostic_bundle(
    paths: &AppPaths,
    summary: &str,
    include_analytics: bool,
) -> Result<BugReportResult, String> {
    fs::create_dir_all(&paths.logs_dir).map_err(|e| format!("create logs dir: {}", e))?;
    let ts = Utc::now().format("%Y%m%d_%H%M%S").to_string();
    let bundle_name = format!("diagnostic_bundle_v{}_{}.zip", APP_VERSION, ts);
    let bundle_path: PathBuf = paths.logs_dir.join(&bundle_name);

    let file = File::create(&bundle_path).map_err(|e| format!("create zip: {}", e))?;
    let mut zip = ZipWriter::new(file);
    let opts = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    let mut files_included = Vec::new();

    // 1. system_info.json
    let (_, _, sw, sh) = win32_overlay::get_primary_monitor_rect();
    let sys_info = serde_json::json!({
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "os": std::env::consts::OS,
        "arch": std::env::consts::ARCH,
        "screen_geometry": format!("{}x{}", sw, sh),
        "timestamp_utc": Utc::now().to_rfc3339(),
    });
    zip.start_file("system_info.json", opts)
        .map_err(|e| format!("zip system_info: {}", e))?;
    zip.write_all(sanitize_text(&serde_json::to_string_pretty(&sys_info).unwrap_or_default()).as_bytes())
        .map_err(|e| format!("write system_info: {}", e))?;
    files_included.push("system_info.json".to_string());

    // 2. Sanitized config.json
    if paths.config_path.is_file() {
        if let Ok(raw) = fs::read_to_string(&paths.config_path) {
            let clean = sanitize_text(&raw);
            if zip.start_file("config.json", opts).is_ok() {
                let _ = zip.write_all(clean.as_bytes());
                files_included.push("config.json".to_string());
            }
        }
    }

    // 3. Recent log files in data/logs/
    if let Ok(entries) = fs::read_dir(&paths.logs_dir) {
        let mut logs: Vec<PathBuf> = entries
            .flatten()
            .map(|e| e.path())
            .filter(|p| {
                p.is_file()
                    && p.extension()
                        .and_then(|e| e.to_str())
                        .map(|e| e.eq_ignore_ascii_case("log"))
                        .unwrap_or(false)
            })
            .collect();
        logs.sort();
        for lp in logs.into_iter().take(5) {
            if let (Some(name), Ok(raw)) = (
                lp.file_name().and_then(|n| n.to_str()),
                fs::read_to_string(&lp),
            ) {
                let clean = sanitize_text(&raw);
                if zip.start_file(format!("logs/{}", name), opts).is_ok() {
                    let _ = zip.write_all(clean.as_bytes());
                    files_included.push(format!("logs/{}", name));
                }
            }
        }
    }

    // 4. Optional anonymized stats/analytics summary
    if include_analytics && paths.stats_path.is_file() {
        if let Ok(raw) = fs::read_to_string(&paths.stats_path) {
            let clean = sanitize_text(&raw);
            if zip.start_file("stats_sanitized.json", opts).is_ok() {
                let _ = zip.write_all(clean.as_bytes());
                files_included.push("stats_sanitized.json".to_string());
            }
        }
    }

    zip.finish().map_err(|e| format!("finish zip: {}", e))?;

    let issue_url = build_github_bug_issue_url(summary, &bundle_name);
    Ok(BugReportResult {
        bundle_path: bundle_path.to_string_lossy().to_string(),
        bundle_name,
        issue_url,
        files_included,
    })
}

pub fn build_github_bug_issue_url(summary: &str, bundle_name: &str) -> String {
    let clean_summary = sanitize_text(summary).trim().to_string();
    let title = if clean_summary.is_empty() {
        format!("[Bug] v{}: ", APP_VERSION)
    } else {
        format!("[Bug] {}", clean_summary)
    };
    let clean_bundle = sanitize_text(bundle_name).trim().to_string();
    format!(
        "{}?template=bug_report.yml&title={}&version=v{}&os=Windows-x64&bundle={}",
        ISSUES_URL,
        url_encode(&title),
        APP_VERSION,
        url_encode(&clean_bundle)
    )
}

fn url_encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char);
            }
            b' ' => out.push('+'),
            _ => out.push_str(&format!("%{:02X}", b)),
        }
    }
    out
}

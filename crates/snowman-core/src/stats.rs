//! Persistent session statistics and coal savings tracking (v1.1.0 JSON backward-compatible).

use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::analytics::BoardAnalyticsRecord;

pub const RANDOM_BASELINE_CLICKS: f64 = 24.8; // Exact analytical expectation: 4 * 31 / 5
pub const DIAMOND_BASELINE_CLICKS: f64 = 12.69; // Empirically measured optimal Bayesian Diamond baseline
pub const OPTIMAL_SOLVER_BASELINE_CLICKS: f64 = 11.35; // Optimal exact-DP solver expected clicks

static TMP_COUNTER: AtomicU64 = AtomicU64::new(0);

/// Format current UTC wall-clock timestamp as `"YYYY-MM-DD HH:MM:SS"` (zero OS deps).
pub fn now_timestamp() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = secs.div_euclid(86_400);
    let sod = secs.rem_euclid(86_400);
    let hour = sod / 3600;
    let min = (sod % 3600) / 60;
    let sec = sod % 60;

    // Howard Hinnant's civil_from_days algorithm (exact Gregorian calendar)
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64; // [0, 146096]
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365; // [0, 399]
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100); // [0, 365]
    let mp = (5 * doy + 2) / 153; // [0, 11]
    let d = doy - (153 * mp + 2) / 5 + 1; // [1, 31]
    let m = if mp < 10 { mp + 3 } else { mp - 9 }; // [1, 12]
    let year = y + if m <= 2 { 1 } else { 0 };
    format!("{year:04}-{m:02}-{d:02} {hour:02}:{min:02}:{sec:02}")
}

/// Write UTF-8 text atomically via temp file + `sync_all` + `fs::rename`.
pub fn atomic_write_text(path: &Path, content: &str) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("Failed to create dir {}: {e}", parent.display()))?;
        }
    }
    let stem = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("file");
    let pid = std::process::id();
    let seq = TMP_COUNTER.fetch_add(1, Ordering::Relaxed);
    let tmp_name = format!(".{stem}_{pid}_{seq}.tmp");
    let tmp_path = match path.parent() {
        Some(p) if !p.as_os_str().is_empty() => p.join(tmp_name),
        _ => PathBuf::from(tmp_name),
    };

    let write_res = (|| -> Result<(), String> {
        let mut f = fs::File::create(&tmp_path)
            .map_err(|e| format!("Failed to create temp file {}: {e}", tmp_path.display()))?;
        f.write_all(content.as_bytes())
            .map_err(|e| format!("Failed to write temp file {}: {e}", tmp_path.display()))?;
        f.sync_all()
            .map_err(|e| format!("Failed to sync temp file {}: {e}", tmp_path.display()))?;
        Ok(())
    })();

    if let Err(e) = write_res {
        let _ = fs::remove_file(&tmp_path);
        return Err(e);
    }

    if let Err(e) = fs::rename(&tmp_path, path) {
        let _ = fs::remove_file(&tmp_path);
        return Err(format!(
            "Failed to replace {} with {}: {e}",
            path.display(),
            tmp_path.display()
        ));
    }
    Ok(())
}

/// Best-effort backup of a corrupt JSON file before recovering to defaults.
pub fn backup_corrupt_file(path: &Path) {
    if !path.exists() {
        return;
    }
    let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
        return;
    };
    let backup = path.with_file_name(format!("{name}.corrupt"));
    let _ = fs::rename(path, backup);
}

/// Single completed lottery card record.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CardRecord {
    pub timestamp: String,
    pub mode: String, // "snowman" | "turbovik"
    pub cost_per_click: usize,
    pub clicks_used: usize,
    pub coals_spent: usize,
    #[serde(default)]
    pub duration_sec: f64,
    #[serde(default = "default_source")]
    pub source: String, // "live" | "manual"
}

fn default_source() -> String {
    "live".to_string()
}

impl CardRecord {
    pub fn from_json_value(raw: &Value) -> Result<Self, String> {
        let obj = raw
            .as_object()
            .ok_or_else(|| "CardRecord entry must be an object".to_string())?;
        let timestamp = obj
            .get("timestamp")
            .and_then(|v| v.as_str())
            .ok_or_else(|| "Missing timestamp".to_string())?
            .to_string();
        let mode_raw = obj.get("mode").and_then(|v| v.as_str()).unwrap_or("snowman");
        let mode = if mode_raw == "turbovik" {
            "turbovik".to_string()
        } else {
            "snowman".to_string()
        };
        let default_cost = if mode == "turbovik" { 10 } else { 1 };
        let cost_per_click = obj
            .get("cost_per_click")
            .and_then(|v| v.as_i64())
            .map(|v| v.max(1) as usize)
            .unwrap_or(default_cost);
        let clicks_used = obj
            .get("clicks_used")
            .and_then(|v| v.as_i64())
            .ok_or_else(|| "Missing clicks_used".to_string())?
            .max(1) as usize;
        let coals_spent = obj
            .get("coals_spent")
            .and_then(|v| v.as_i64())
            .map(|v| v.max(0) as usize)
            .unwrap_or(clicks_used * cost_per_click);
        let dur_raw = obj
            .get("duration_sec")
            .and_then(|v| v.as_f64())
            .unwrap_or(0.0);
        let duration_sec = if dur_raw.is_finite() {
            dur_raw.max(0.0)
        } else {
            0.0
        };
        let source = obj
            .get("source")
            .and_then(|v| v.as_str())
            .unwrap_or("live")
            .to_string();

        Ok(Self {
            timestamp,
            mode,
            cost_per_click,
            clicks_used,
            coals_spent,
            duration_sec,
            source,
        })
    }
}

/// Aggregated performance metrics.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, Default)]
pub struct StatsSummary {
    pub total_cards: usize,
    pub snowman_cards: usize,
    pub turbovik_cards: usize,
    pub total_clicks: usize,
    pub total_coals_spent: usize,
    pub avg_clicks_per_card: f64,
    pub best_card_clicks: usize,
    pub worst_card_clicks: usize,
    pub coals_saved_vs_random: f64,
    pub coals_saved_vs_diamond: f64,
}

/// Rich chart-ready performance metrics combining session stats and board analytics.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, Default)]
pub struct DetailedStats {
    pub clicks_histogram: BTreeMap<usize, usize>,
    pub recent_clicks: Vec<usize>,
    pub rolling_avg: Vec<f64>,
    pub luck_index: f64,
    pub deviation_extra_clicks: f64,
    pub follow_rate: f64,
    pub current_streak_le11: usize,
    pub best_streak_le11: usize,
    pub avg_duration_sec: f64,
    pub cards_per_hour: f64,
}

/// Compute histogram, rolling trend, luck index, deviation cost, streaks, and farm pace.
pub fn compute_detailed_stats(
    stats_records: &[CardRecord],
    analytics_records: &[BoardAnalyticsRecord],
    mode_filter: Option<&str>,
) -> DetailedStats {
    let s_items: Vec<&CardRecord> = stats_records
        .iter()
        .filter(|r| mode_filter.is_none_or(|m| r.mode == m))
        .collect();
    let a_items: Vec<&BoardAnalyticsRecord> = analytics_records
        .iter()
        .filter(|r| mode_filter.is_none_or(|m| r.mode == m))
        .collect();

    let mut clicks_histogram: BTreeMap<usize, usize> = BTreeMap::new();
    let mut cur_streak = 0usize;
    let mut best_streak = 0usize;
    let mut positive_durations: Vec<f64> = Vec::new();

    for rec in &s_items {
        let c = rec.clicks_used;
        *clicks_histogram.entry(c).or_insert(0) += 1;
        if c <= 11 {
            cur_streak += 1;
            if cur_streak > best_streak {
                best_streak = cur_streak;
            }
        } else {
            cur_streak = 0;
        }
        if rec.duration_sec > 0.0 && rec.duration_sec.is_finite() {
            positive_durations.push(rec.duration_sec);
        }
    }

    let start_idx = s_items.len().saturating_sub(50);
    let recent_clicks: Vec<usize> = s_items[start_idx..].iter().map(|r| r.clicks_used).collect();
    let mut rolling_avg = Vec::with_capacity(recent_clicks.len());
    let mut running_sum = 0usize;
    for (idx, &val) in recent_clicks.iter().enumerate() {
        running_sum += val;
        let window_len = if idx >= 10 {
            running_sum -= recent_clicks[idx - 10];
            10
        } else {
            idx + 1
        };
        rolling_avg.push((running_sum as f64) / (window_len as f64));
    }

    let avg_duration_sec = if positive_durations.is_empty() {
        0.0
    } else {
        positive_durations.iter().sum::<f64>() / (positive_durations.len() as f64)
    };
    let cards_per_hour = if avg_duration_sec > 0.0 {
        3600.0 / avg_duration_sec
    } else {
        0.0
    };

    let matched_replays: Vec<&&BoardAnalyticsRecord> = a_items
        .iter()
        .filter(|r| r.solver_replay_clicks > 0)
        .collect();
    let (luck_index, deviation_extra_clicks) = if matched_replays.is_empty() {
        (0.0, 0.0)
    } else {
        let n = matched_replays.len() as f64;
        let mean_replay = matched_replays
            .iter()
            .map(|r| r.solver_replay_clicks as f64)
            .sum::<f64>()
            / n;
        let dev = matched_replays
            .iter()
            .map(|r| (r.clicks_used as f64) - (r.solver_replay_clicks as f64))
            .sum::<f64>()
            / n;
        (OPTIMAL_SOLVER_BASELINE_CLICKS - mean_replay, dev)
    };

    let mut total_moves = 0usize;
    let mut followed_moves = 0usize;
    for rec in &a_items {
        for mv in &rec.move_history {
            total_moves += 1;
            if mv.was_solver_best {
                followed_moves += 1;
            }
        }
    }
    let follow_rate = if total_moves > 0 {
        (followed_moves as f64) / (total_moves as f64)
    } else {
        0.0
    };

    DetailedStats {
        clicks_histogram,
        recent_clicks,
        rolling_avg,
        luck_index,
        deviation_extra_clicks,
        follow_rate,
        current_streak_le11: cur_streak,
        best_streak_le11: best_streak,
        avg_duration_sec,
        cards_per_hour,
    }
}

#[derive(Serialize)]
struct StatsFilePayload<'a> {
    records: &'a [CardRecord],
}

/// JSON-backed store for closed lottery cards.
#[derive(Debug, Clone)]
pub struct StatsStore {
    pub path: PathBuf,
    pub records: Vec<CardRecord>,
}

impl StatsStore {
    pub fn open(path: impl Into<PathBuf>) -> Self {
        let mut store = Self {
            path: path.into(),
            records: Vec::new(),
        };
        store.load();
        store
    }

    pub fn load(&mut self) {
        if let Some(parent) = self.path.parent() {
            if !parent.as_os_str().is_empty() {
                let _ = fs::create_dir_all(parent);
            }
        }
        if !self.path.exists() {
            self.records.clear();
            return;
        }
        let Ok(raw_text) = fs::read_to_string(&self.path) else {
            backup_corrupt_file(&self.path);
            self.records.clear();
            return;
        };
        let trimmed = raw_text.strip_prefix('\u{feff}').unwrap_or(&raw_text);
        let Ok(raw_json) = serde_json::from_str::<Value>(trimmed) else {
            backup_corrupt_file(&self.path);
            self.records.clear();
            return;
        };

        let raw_items = if let Some(arr) = raw_json.as_array() {
            arr
        } else if let Some(arr) = raw_json.get("records").and_then(|v| v.as_array()) {
            arr
        } else {
            backup_corrupt_file(&self.path);
            self.records.clear();
            return;
        };

        let mut parsed = Vec::with_capacity(raw_items.len());
        for item in raw_items {
            if let Ok(rec) = CardRecord::from_json_value(item) {
                parsed.push(rec);
            }
        }
        self.records = parsed;
    }

    pub fn save(&self) -> Result<(), String> {
        let payload = StatsFilePayload {
            records: &self.records,
        };
        let content = serde_json::to_string_pretty(&payload)
            .map_err(|e| format!("Failed to serialize stats: {e}"))?;
        atomic_write_text(&self.path, &content)
    }

    pub fn add_card(
        &mut self,
        clicks_used: usize,
        mode: &str,
        duration_sec: f64,
        source: &str,
    ) -> Result<CardRecord, String> {
        let mode_norm = if mode == "turbovik" {
            "turbovik"
        } else {
            "snowman"
        };
        let cost = if mode_norm == "turbovik" { 10 } else { 1 };
        let clicks_clean = clicks_used.max(1);
        let dur_clean = if duration_sec.is_finite() {
            ((duration_sec * 10.0).round() / 10.0).max(0.0)
        } else {
            0.0
        };
        let rec = CardRecord {
            timestamp: now_timestamp(),
            mode: mode_norm.to_string(),
            cost_per_click: cost,
            clicks_used: clicks_clean,
            coals_spent: clicks_clean * cost,
            duration_sec: dur_clean,
            source: source.to_string(),
        };
        self.records.push(rec.clone());
        self.save()?;
        Ok(rec)
    }

    pub fn clear(&mut self) -> Result<(), String> {
        self.records.clear();
        self.save()
    }

    pub fn summarize(&self, mode_filter: Option<&str>) -> StatsSummary {
        let items: Vec<&CardRecord> = self
            .records
            .iter()
            .filter(|r| mode_filter.is_none_or(|m| r.mode == m))
            .collect();
        if items.is_empty() {
            return StatsSummary::default();
        }
        let total_clicks: usize = items.iter().map(|r| r.clicks_used).sum();
        let total_coals: usize = items.iter().map(|r| r.coals_spent).sum();
        let saved_random: f64 = items
            .iter()
            .map(|r| (RANDOM_BASELINE_CLICKS - r.clicks_used as f64) * (r.cost_per_click as f64))
            .sum();
        let saved_diamond: f64 = items
            .iter()
            .map(|r| (DIAMOND_BASELINE_CLICKS - r.clicks_used as f64) * (r.cost_per_click as f64))
            .sum();

        StatsSummary {
            total_cards: items.len(),
            snowman_cards: items.iter().filter(|r| r.mode == "snowman").count(),
            turbovik_cards: items.iter().filter(|r| r.mode == "turbovik").count(),
            total_clicks,
            total_coals_spent: total_coals,
            avg_clicks_per_card: (total_clicks as f64) / (items.len() as f64),
            best_card_clicks: items.iter().map(|r| r.clicks_used).min().unwrap_or(0),
            worst_card_clicks: items.iter().map(|r| r.clicks_used).max().unwrap_or(0),
            coals_saved_vs_random: saved_random,
            coals_saved_vs_diamond: saved_diamond,
        }
    }
}

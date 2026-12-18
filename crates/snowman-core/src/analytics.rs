//! Persistent full-board analytics dataset for Snowman Lottery pattern discovery
//! (100% backward-compatible with v1.1.0 `data/board_analytics.json`).

use std::collections::BTreeSet;
use std::fmt::Write as FmtWrite;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Instant;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::models::{COLS, NUM_CELLS, NUM_LEGENDARIES};
use crate::stats::{atomic_write_text, backup_corrupt_file, now_timestamp};

/// One observed cell opening during a card.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct MoveTrace {
    pub step: usize,
    pub cell: usize,
    pub bg: String,     // "yellow" | "red" | "gray"
    pub border: String, // "yellow" | "red" | "gray"
    #[serde(default)]
    pub prob_before: f64,
    #[serde(default)]
    pub was_solver_best: bool,
}

impl MoveTrace {
    pub fn from_json_value(raw: &Value) -> Result<Self, String> {
        let obj = raw
            .as_object()
            .ok_or_else(|| "MoveTrace must be an object".to_string())?;
        let step = obj
            .get("step")
            .and_then(|v| v.as_i64())
            .unwrap_or(1)
            .max(1) as usize;
        let cell = obj
            .get("cell")
            .and_then(|v| v.as_i64())
            .unwrap_or(0)
            .clamp(0, (NUM_CELLS - 1) as i64) as usize;
        let bg = obj
            .get("bg")
            .and_then(|v| v.as_str())
            .unwrap_or("gray")
            .to_string();
        let border = obj
            .get("border")
            .and_then(|v| v.as_str())
            .unwrap_or("gray")
            .to_string();
        let prob_before = obj
            .get("prob_before")
            .and_then(|v| v.as_f64())
            .filter(|v| v.is_finite())
            .unwrap_or(0.0);
        let was_solver_best = obj
            .get("was_solver_best")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);

        Ok(Self {
            step,
            cell,
            bg,
            border,
            prob_before,
            was_solver_best,
        })
    }
}

/// Complete record of one Snowman / Turbovik x10 lottery board.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BoardAnalyticsRecord {
    pub timestamp: String,
    pub mode: String, // "snowman" | "turbovik"
    pub clicks_used: usize,
    pub coals_spent: usize,
    pub yellow_indices: Vec<usize>, // Sorted, length 4, unique in 0..30
    #[serde(default)]
    pub red_indices: Vec<usize>,
    #[serde(default)]
    pub full_reveal_seen: bool,
    #[serde(default)]
    pub move_history: Vec<MoveTrace>,
    #[serde(default)]
    pub solver_replay_clicks: usize,
    #[serde(default)]
    pub duration_sec: f64,
    #[serde(default = "default_source")]
    pub source: String,
}

fn default_source() -> String {
    "live".to_string()
}

impl BoardAnalyticsRecord {
    pub fn from_json_value(raw: &Value) -> Result<Self, String> {
        let obj = raw
            .as_object()
            .ok_or_else(|| "BoardAnalyticsRecord must be an object".to_string())?;
        let y_arr = obj
            .get("yellow_indices")
            .and_then(|v| v.as_array())
            .ok_or_else(|| "yellow_indices must be an array".to_string())?;

        let mut y_set = BTreeSet::new();
        for item in y_arr {
            if let Some(i) = item.as_i64() {
                if (0..NUM_CELLS as i64).contains(&i) {
                    y_set.insert(i as usize);
                }
            }
        }
        if y_set.len() != NUM_LEGENDARIES {
            return Err(format!(
                "Expected {NUM_LEGENDARIES} unique yellow indices, got {}",
                y_set.len()
            ));
        }
        let yellow_indices: Vec<usize> = y_set.iter().copied().collect();

        let mut r_set = BTreeSet::new();
        if let Some(r_arr) = obj.get("red_indices").and_then(|v| v.as_array()) {
            for item in r_arr {
                if let Some(i) = item.as_i64() {
                    if (0..NUM_CELLS as i64).contains(&i) && !y_set.contains(&(i as usize)) {
                        r_set.insert(i as usize);
                    }
                }
            }
        }
        let red_indices: Vec<usize> = r_set.into_iter().collect();

        let mut move_history = Vec::new();
        if let Some(m_arr) = obj.get("move_history").and_then(|v| v.as_array()) {
            for item in m_arr {
                if let Ok(mv) = MoveTrace::from_json_value(item) {
                    move_history.push(mv);
                }
            }
        }

        let mode = if obj.get("mode").and_then(|v| v.as_str()) == Some("turbovik") {
            "turbovik".to_string()
        } else {
            "snowman".to_string()
        };
        let clicks = obj
            .get("clicks_used")
            .and_then(|v| v.as_i64())
            .unwrap_or(NUM_LEGENDARIES as i64)
            .clamp(NUM_LEGENDARIES as i64, NUM_CELLS as i64) as usize;
        let cost = if mode == "turbovik" { 10 } else { 1 };
        let coals_raw = obj
            .get("coals_spent")
            .and_then(|v| v.as_i64())
            .unwrap_or((clicks * cost) as i64);
        let coals_spent = if coals_raw <= 0 {
            clicks * cost
        } else {
            coals_raw as usize
        };

        let timestamp = obj
            .get("timestamp")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let full_reveal_seen = obj
            .get("full_reveal_seen")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let solver_replay_clicks = obj
            .get("solver_replay_clicks")
            .and_then(|v| v.as_i64())
            .unwrap_or(0)
            .clamp(0, NUM_CELLS as i64) as usize;
        let duration_sec = obj
            .get("duration_sec")
            .and_then(|v| v.as_f64())
            .filter(|v| v.is_finite())
            .unwrap_or(0.0)
            .max(0.0);
        let source = obj
            .get("source")
            .and_then(|v| v.as_str())
            .unwrap_or("live")
            .to_string();

        Ok(Self {
            timestamp,
            mode,
            clicks_used: clicks,
            coals_spent,
            yellow_indices,
            red_indices,
            full_reveal_seen,
            move_history,
            solver_replay_clicks,
            duration_sec,
            source,
        })
    }
}

#[derive(Serialize)]
struct AnalyticsFilePayload<'a> {
    version: u32,
    records: &'a [BoardAnalyticsRecord],
}

#[derive(Serialize)]
struct AnalyticsExportPayload<'a> {
    version: u32,
    count: usize,
    records: &'a [BoardAnalyticsRecord],
}

fn csv_escape(s: &str) -> String {
    if s.contains([',', '"', '\n', '\r']) {
        format!("\"{}\"", s.replace('"', "\"\""))
    } else {
        s.to_string()
    }
}

/// Crash-safe JSON store for full Snowman Lottery board layouts & move histories.
#[derive(Debug, Clone)]
pub struct BoardAnalyticsStore {
    pub path: PathBuf,
    pub records: Vec<BoardAnalyticsRecord>,
    last_added_at: Option<Instant>,
}

impl BoardAnalyticsStore {
    pub fn open(path: impl Into<PathBuf>) -> Self {
        let mut store = Self {
            path: path.into(),
            records: Vec::new(),
            last_added_at: None,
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

        let raw_list = if let Some(arr) = raw_json.as_array() {
            arr
        } else if let Some(arr) = raw_json.get("records").and_then(|v| v.as_array()) {
            arr
        } else {
            backup_corrupt_file(&self.path);
            self.records.clear();
            return;
        };

        let mut loaded = Vec::with_capacity(raw_list.len());
        for item in raw_list {
            if let Ok(rec) = BoardAnalyticsRecord::from_json_value(item) {
                loaded.push(rec);
            }
        }
        self.records = loaded;
    }

    pub fn save(&self) -> Result<(), String> {
        let payload = AnalyticsFilePayload {
            version: 1,
            records: &self.records,
        };
        let content = serde_json::to_string_pretty(&payload)
            .map_err(|e| format!("Failed to serialize analytics: {e}"))?;
        atomic_write_text(&self.path, &content)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_board(
        &mut self,
        yellow_indices: &[usize],
        clicks_used: usize,
        mode: &str,
        red_indices: Option<&[usize]>,
        full_reveal_seen: bool,
        move_history: Vec<MoveTrace>,
        solver_replay_clicks: usize,
        duration_sec: f64,
        source: &str,
        dedupe_window_sec: f64,
    ) -> Result<Option<BoardAnalyticsRecord>, String> {
        let mut y_set = BTreeSet::new();
        for &i in yellow_indices {
            if i < NUM_CELLS {
                y_set.insert(i);
            }
        }
        if y_set.len() != NUM_LEGENDARIES {
            return Ok(None);
        }
        let yellows: Vec<usize> = y_set.iter().copied().collect();

        let mut r_set = BTreeSet::new();
        if let Some(r_in) = red_indices {
            for &i in r_in {
                if i < NUM_CELLS && !y_set.contains(&i) {
                    r_set.insert(i);
                }
            }
        }
        let reds: Vec<usize> = r_set.into_iter().collect();

        let now = Instant::now();
        if let Some(last_at) = self.last_added_at {
            if dedupe_window_sec > 0.0
                && now.duration_since(last_at).as_secs_f64() <= dedupe_window_sec
            {
                if let Some(latest) = self.records.last_mut() {
                    if latest.yellow_indices == yellows && latest.source == source {
                        if full_reveal_seen && !latest.full_reveal_seen {
                            latest.red_indices = reds;
                            latest.full_reveal_seen = true;
                            let cloned = latest.clone();
                            self.save()?;
                            return Ok(Some(cloned));
                        }
                        return Ok(Some(latest.clone()));
                    }
                }
            }
        }

        let mode_norm = if mode == "turbovik" {
            "turbovik"
        } else {
            "snowman"
        };
        let cost = if mode_norm == "turbovik" { 10 } else { 1 };
        let clicks = clicks_used.clamp(NUM_LEGENDARIES, NUM_CELLS);
        let dur_clean = if duration_sec.is_finite() {
            ((duration_sec * 10.0).round() / 10.0).max(0.0)
        } else {
            0.0
        };

        let rec = BoardAnalyticsRecord {
            timestamp: now_timestamp(),
            mode: mode_norm.to_string(),
            clicks_used: clicks,
            coals_spent: clicks * cost,
            yellow_indices: yellows,
            red_indices: reds,
            full_reveal_seen,
            move_history,
            solver_replay_clicks: solver_replay_clicks.min(NUM_CELLS),
            duration_sec: dur_clean,
            source: source.to_string(),
        };
        self.records.push(rec.clone());
        self.last_added_at = Some(now);
        self.save()?;
        Ok(Some(rec))
    }

    /// Attach full-reveal red cell indices to the most recently recorded card if yellows match.
    pub fn enrich_latest_full_reveal(
        &mut self,
        yellow_indices: &[usize],
        red_indices: &[usize],
    ) -> Result<bool, String> {
        let mut y_set = BTreeSet::new();
        for &i in yellow_indices {
            if i < NUM_CELLS {
                y_set.insert(i);
            }
        }
        let yellows: Vec<usize> = y_set.iter().copied().collect();
        let Some(latest) = self.records.last_mut() else {
            return Ok(false);
        };
        if latest.yellow_indices != yellows || latest.full_reveal_seen {
            return Ok(false);
        }
        let mut r_set = BTreeSet::new();
        for &i in red_indices {
            if i < NUM_CELLS && !y_set.contains(&i) {
                r_set.insert(i);
            }
        }
        latest.red_indices = r_set.into_iter().collect();
        latest.full_reveal_seen = true;
        self.save()?;
        Ok(true)
    }

    pub fn clear(&mut self) -> Result<(), String> {
        self.records.clear();
        self.last_added_at = None;
        self.save()
    }

    pub fn export_json(&self, out_path: &Path) -> Result<(), String> {
        let payload = AnalyticsExportPayload {
            version: 1,
            count: self.records.len(),
            records: &self.records,
        };
        let content = serde_json::to_string_pretty(&payload)
            .map_err(|e| format!("Failed to serialize export JSON: {e}"))?;
        atomic_write_text(out_path, &content)
    }

    /// Render UTF-8 BOM CSV text matching v1.1.0 columns.
    pub fn to_csv_string(&self) -> String {
        let mut out = String::with_capacity(self.records.len() * 120 + 128);
        out.push('\u{feff}');
        out.push_str(
            "timestamp,mode,clicks_used,coals_spent,solver_replay_clicks,yellow_coords,yellow_indices,red_count,full_reveal_seen,duration_sec,source\r\n",
        );
        for r in &self.records {
            let coords = r
                .yellow_indices
                .iter()
                .map(|&i| format!("({},{})", i / COLS + 1, i % COLS + 1))
                .collect::<Vec<_>>()
                .join(" ");
            let indices = r
                .yellow_indices
                .iter()
                .map(|i| i.to_string())
                .collect::<Vec<_>>()
                .join(";");
            let red_count = if r.full_reveal_seen {
                r.red_indices.len().to_string()
            } else {
                String::new()
            };
            let _ = writeln!(
                out,
                "{},{},{},{},{},{},{},{},{},{},{}\r",
                csv_escape(&r.timestamp),
                csv_escape(&r.mode),
                r.clicks_used,
                r.coals_spent,
                r.solver_replay_clicks,
                csv_escape(&coords),
                csv_escape(&indices),
                red_count,
                if r.full_reveal_seen { "True" } else { "False" },
                r.duration_sec,
                csv_escape(&r.source),
            );
        }
        out
    }

    pub fn export_csv(&self, out_path: &Path) -> Result<(), String> {
        atomic_write_text(out_path, &self.to_csv_string())
    }
}

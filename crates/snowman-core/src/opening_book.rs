//! Opening book loader & 4-way dihedral symmetry lookup compatible with `data/opening_book.json`.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::models::{BoardState, Rarity, NUM_CELLS};
use crate::tables::tables;

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct OpeningBookEntry {
    pub best_move: usize,
    pub expected_clicks: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub runner_up: Option<usize>,
}

#[derive(Debug, Clone, Default)]
pub struct OpeningBook {
    pub entries: HashMap<String, OpeningBookEntry>,
    pub max_depth: usize,
}

fn parse_book_key_indices(key: &str) -> Option<HashSet<usize>> {
    if key.is_empty() {
        return Some(HashSet::new());
    }
    let mut indices = HashSet::new();
    for part in key.split('|') {
        let mut it = part.split(':');
        let idx_s = it.next()?;
        let bg_s = it.next()?;
        let bd_s = it.next()?;
        if it.next().is_some() {
            return None;
        }
        let idx: usize = idx_s.parse().ok()?;
        let bg_y: u8 = bg_s.parse().ok()?;
        let bd_y: u8 = bd_s.parse().ok()?;
        if idx >= NUM_CELLS || bg_y > 1 || bd_y > 1 {
            return None;
        }
        if !indices.insert(idx) {
            return None;
        }
    }
    Some(indices)
}

fn parse_non_bool_usize(v: &Value) -> Option<usize> {
    if v.is_boolean() {
        return None;
    }
    v.as_u64().and_then(|n| usize::try_from(n).ok())
}

fn parse_non_bool_f64(v: &Value) -> Option<f64> {
    if v.is_boolean() {
        return None;
    }
    v.as_f64()
}

impl OpeningBook {
    pub fn empty() -> Self {
        Self::default()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    /// Load and validate `data/opening_book.json`, stripping UTF-8 BOM if present.
    pub fn load_from_path(path: &Path) -> Result<Self, String> {
        let raw = fs::read_to_string(path)
            .map_err(|e| format!("Failed to read opening book {}: {e}", path.display()))?;
        Self::load_from_str(&raw)
    }

    /// Parse opening book JSON string (UTF-8 BOM safe).
    pub fn load_from_str(content: &str) -> Result<Self, String> {
        let trimmed = content.strip_prefix('\u{feff}').unwrap_or(content);
        let parsed: Value =
            serde_json::from_str(trimmed).map_err(|e| format!("Invalid opening book JSON: {e}"))?;
        let obj = parsed
            .as_object()
            .ok_or_else(|| "Opening book root must be a JSON object".to_string())?;

        let mut cleaned = HashMap::with_capacity(obj.len());
        let mut max_depth = 0usize;

        for (key, val) in obj {
            let Some(entry_obj) = val.as_object() else {
                continue;
            };
            let Some(opened_indices) = parse_book_key_indices(key) else {
                continue;
            };
            let Some(bm) = entry_obj.get("best_move").and_then(parse_non_bool_usize) else {
                continue;
            };
            if bm >= NUM_CELLS || opened_indices.contains(&bm) {
                continue;
            }
            let Some(ec) = entry_obj
                .get("expected_clicks")
                .and_then(parse_non_bool_f64)
            else {
                continue;
            };
            if !ec.is_finite() || ec <= 0.0 {
                continue;
            }
            let runner_up = entry_obj
                .get("runner_up")
                .and_then(parse_non_bool_usize)
                .filter(|&ru| ru < NUM_CELLS && ru != bm && !opened_indices.contains(&ru));

            cleaned.insert(
                key.clone(),
                OpeningBookEntry {
                    best_move: bm,
                    expected_clicks: ec,
                    runner_up,
                },
            );
            if opened_indices.len() > max_depth {
                max_depth = opened_indices.len();
            }
        }

        Ok(Self {
            entries: cleaned,
            max_depth,
        })
    }

    /// Look up `board` under all 4 dihedral symmetries, returning `(best_move, expected_clicks, runner_up)`
    /// mapped back into `board`'s coordinate frame.
    pub fn lookup(&self, board: &BoardState) -> Option<(usize, f64, Option<usize>)> {
        if self.entries.is_empty() {
            return None;
        }
        let opened_count = board.opened_count();
        if opened_count > self.max_depth.max(2) {
            return None;
        }

        // Fast path for empty board
        if opened_count == 0 {
            let entry = self.entries.get("")?;
            if entry.best_move >= NUM_CELLS || !entry.expected_clicks.is_finite() || entry.expected_clicks <= 0.0 {
                return None;
            }
            return Some((entry.best_move, entry.expected_clicks, entry.runner_up));
        }

        let tbl = tables();
        let mut parts: Vec<(usize, u8, u8)> = Vec::with_capacity(opened_count);
        let mut key_buf = String::with_capacity(opened_count * 7);

        for perm in &tbl.symmetry_maps {
            parts.clear();
            for (orig_idx, obs) in board.cells.iter().enumerate() {
                if obs.opened {
                    let t_idx = perm[orig_idx];
                    let bg_y = if obs.bg == Rarity::Yellow { 1 } else { 0 };
                    let bd_y = if obs.border == Rarity::Yellow { 1 } else { 0 };
                    parts.push((t_idx, bg_y, bd_y));
                }
            }
            parts.sort_unstable();

            key_buf.clear();
            for (i, &(t_idx, bg_y, bd_y)) in parts.iter().enumerate() {
                if i > 0 {
                    key_buf.push('|');
                }
                use std::fmt::Write;
                let _ = write!(key_buf, "{t_idx}:{bg_y}:{bd_y}");
            }

            if let Some(entry) = self.entries.get(&key_buf) {
                if entry.best_move >= NUM_CELLS
                    || !entry.expected_clicks.is_finite()
                    || entry.expected_clicks <= 0.0
                {
                    continue;
                }
                // Symmetry maps are involutions: perm[perm[i]] == i
                let orig_move = perm[entry.best_move];
                if board.cells[orig_move].opened {
                    continue;
                }
                let orig_ru = entry.runner_up.and_then(|raw_ru| {
                    if raw_ru < NUM_CELLS {
                        let cand_ru = perm[raw_ru];
                        if cand_ru != orig_move && !board.cells[cand_ru].opened {
                            return Some(cand_ru);
                        }
                    }
                    None
                });
                return Some((orig_move, entry.expected_clicks, orig_ru));
            }
        }
        None
    }
}

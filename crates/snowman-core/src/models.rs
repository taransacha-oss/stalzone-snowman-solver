//! Core domain models for the 5x6 Snowman / Turbovik x10 lottery.

use serde::{Deserialize, Serialize};

pub const ROWS: usize = 5;
pub const COLS: usize = 6;
pub const NUM_CELLS: usize = ROWS * COLS; // 30
pub const NUM_LEGENDARIES: usize = 4;
pub const NUM_HYPOTHESES: usize = 27_405; // C(30, 4)
pub const DEFAULT_GAP_RATIO: f64 = 0.097;

/// Item / border rarity levels in Snowman Lottery.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum Rarity {
    #[default]
    Unknown,
    Gray,
    Red,
    Yellow,
}

impl Rarity {
    #[inline]
    pub fn is_yellow(self) -> bool {
        self == Rarity::Yellow
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Rarity::Unknown => "unknown",
            Rarity::Gray => "gray",
            Rarity::Red => "red",
            Rarity::Yellow => "yellow",
        }
    }

    pub fn from_str_lossy(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "yellow" => Rarity::Yellow,
            "red" => Rarity::Red,
            "gray" => Rarity::Gray,
            _ => Rarity::Unknown,
        }
    }
}

/// Observed state of a single board cell.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct CellObservation {
    #[serde(default)]
    pub opened: bool,
    #[serde(default)]
    pub bg: Rarity,
    #[serde(default)]
    pub border: Rarity,
    #[serde(default = "default_confidence")]
    pub confidence: f32,
    #[serde(default)]
    pub occluded: bool,
}

fn default_confidence() -> f32 {
    1.0
}

impl Default for CellObservation {
    fn default() -> Self {
        Self {
            opened: false,
            bg: Rarity::Unknown,
            border: Rarity::Unknown,
            confidence: 1.0,
            occluded: false,
        }
    }
}

impl CellObservation {
    pub fn unopened() -> Self {
        Self::default()
    }

    pub fn opened(bg: Rarity, border: Rarity) -> Self {
        Self {
            opened: true,
            bg,
            border,
            confidence: 1.0,
            occluded: false,
        }
    }

    pub fn opened_with_conf(bg: Rarity, border: Rarity, confidence: f32) -> Self {
        Self {
            opened: true,
            bg,
            border,
            confidence,
            occluded: false,
        }
    }

    /// Minimal solver-equivalent state: `(opened, bg_is_yellow, border_is_yellow)`.
    #[inline]
    pub fn signature(self) -> (bool, bool, bool) {
        if !self.opened {
            (false, false, false)
        } else {
            (true, self.bg == Rarity::Yellow, self.border == Rarity::Yellow)
        }
    }

    /// Compact 1-byte solver key representation:
    /// 0 = unopened, 4..=7 = opened with 2-bit outcome code `(bg_y << 1) | bd_y`.
    #[inline]
    pub fn signature_code(self) -> u8 {
        if !self.opened {
            0
        } else {
            4 | (if self.bg == Rarity::Yellow { 2 } else { 0 })
                | (if self.border == Rarity::Yellow { 1 } else { 0 })
        }
    }
}

/// Full 5x6 lottery board state.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BoardState {
    pub cells: Vec<CellObservation>,
}

impl Default for BoardState {
    fn default() -> Self {
        Self::new()
    }
}

impl BoardState {
    pub fn new() -> Self {
        Self {
            cells: vec![CellObservation::default(); NUM_CELLS],
        }
    }

    pub fn from_cells(cells: Vec<CellObservation>) -> Result<Self, String> {
        if cells.len() != NUM_CELLS {
            return Err(format!("Expected {NUM_CELLS} cells, got {}", cells.len()));
        }
        Ok(Self { cells })
    }

    #[inline]
    pub fn cell(&self, row: usize, col: usize) -> CellObservation {
        self.cells[row * COLS + col]
    }

    #[inline]
    pub fn set_cell(&mut self, row: usize, col: usize, obs: CellObservation) {
        self.cells[row * COLS + col] = obs;
    }

    #[inline]
    pub fn opened_count(&self) -> usize {
        self.cells.iter().filter(|c| c.opened).count()
    }

    #[inline]
    pub fn found_legendaries(&self) -> usize {
        self.cells
            .iter()
            .filter(|c| c.opened && c.bg == Rarity::Yellow)
            .count()
    }

    #[inline]
    pub fn is_complete(&self) -> bool {
        self.found_legendaries() >= NUM_LEGENDARIES
    }

    /// Hashable canonical key for caching solver results.
    pub fn solver_key(&self) -> [u8; NUM_CELLS] {
        let mut key = [0u8; NUM_CELLS];
        for (i, c) in self.cells.iter().enumerate().take(NUM_CELLS) {
            key[i] = c.signature_code();
        }
        key
    }

    /// Sorted list of yellow opened cell indices.
    pub fn yellow_indices(&self) -> Vec<usize> {
        self.cells
            .iter()
            .enumerate()
            .filter(|(_, c)| c.opened && c.bg == Rarity::Yellow)
            .map(|(i, _)| i)
            .collect()
    }

    /// Sorted list of red opened cell indices.
    pub fn red_indices(&self) -> Vec<usize> {
        self.cells
            .iter()
            .enumerate()
            .filter(|(_, c)| c.opened && c.bg == Rarity::Red)
            .map(|(i, _)| i)
            .collect()
    }
}

/// Scored candidate cell recommended by the solver.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct MoveCandidate {
    pub index: usize,
    pub row: usize,
    pub col: usize,
    pub prob_yellow: f64,
    pub expected_remaining_clicks: f64,
    pub info_gain_bits: f64,
    pub is_probe: bool,
    pub is_guaranteed: bool,
}

/// Complete solver output for the current board state.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SolverResult {
    pub consistent: bool,
    pub num_hypotheses: usize,
    pub found_legendaries: usize,
    pub remaining_legendaries: usize,
    pub probs: Vec<f64>,
    pub best_move: Option<MoveCandidate>,
    pub runner_up: Option<MoveCandidate>,
    pub ranked_moves: Vec<MoveCandidate>,
    pub expected_remaining_clicks: f64,
    pub solver_mode: String,
    pub solve_time_ms: f64,
}

/// Saved bounding box for the 5x6 lottery grid in screen coordinates.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct GridCalibration {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
    #[serde(default = "default_gap_ratio")]
    pub gap_x_ratio: f64,
    #[serde(default = "default_gap_ratio")]
    pub gap_y_ratio: f64,
}

fn default_gap_ratio() -> f64 {
    DEFAULT_GAP_RATIO
}

impl GridCalibration {
    pub fn new(x: i32, y: i32, w: i32, h: i32) -> Self {
        Self {
            x,
            y,
            w,
            h,
            gap_x_ratio: DEFAULT_GAP_RATIO,
            gap_y_ratio: DEFAULT_GAP_RATIO,
        }
    }

    pub fn with_gaps(x: i32, y: i32, w: i32, h: i32, gap_x_ratio: f64, gap_y_ratio: f64) -> Self {
        Self {
            x,
            y,
            w,
            h,
            gap_x_ratio: gap_x_ratio.clamp(0.0, 0.45),
            gap_y_ratio: gap_y_ratio.clamp(0.0, 0.45),
        }
    }
}

#[inline]
pub fn idx_to_rc(index: usize) -> (usize, usize) {
    (index / COLS, index % COLS)
}

#[inline]
pub fn rc_to_idx(row: usize, col: usize) -> usize {
    row * COLS + col
}

pub fn orthogonal_neighbors(index: usize) -> Vec<usize> {
    let (r, c) = idx_to_rc(index);
    let mut out = Vec::with_capacity(4);
    if r > 0 {
        out.push((r - 1) * COLS + c);
    }
    if r + 1 < ROWS {
        out.push((r + 1) * COLS + c);
    }
    if c > 0 {
        out.push(r * COLS + (c - 1));
    }
    if c + 1 < COLS {
        out.push(r * COLS + (c + 1));
    }
    out
}

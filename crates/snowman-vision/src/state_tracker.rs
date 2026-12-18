//! Monotonic temporal board state tracker with debounce, anti-tooltip occlusion guard,
//! logical consistency guard, full 4/4 reveal detection, game-mode tracking, and automatic
//! card-completion / new-card lifecycle tracking.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Instant;

use serde::{Deserialize, Serialize};
use snowman_core::{BoardState, CellObservation, Rarity, SnowmanSolver, NUM_CELLS, NUM_LEGENDARIES};

use crate::cell_classifier::CellDebugInfo;
use crate::grid_detector::LotteryEvidence;

/// Output produced by `StateTracker` on every captured frame.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct TrackerUpdate {
    pub lottery_visible: bool,
    pub board: BoardState,
    pub board_changed: bool,
    pub conflict_warning: bool,
    pub completed_card_clicks: Option<usize>,
    pub completed_card_duration_sec: f64,
    pub full_reveal_detected: bool,
    pub detected_game_mode: Option<String>,
    pub valid_cells_count: usize,
    pub status_message: String,
}

/// Maintains a clean, flicker-free `BoardState` across noisy live screen frames.
pub struct StateTracker {
    solver: Arc<SnowmanSolver>,
    pub debounce_frames: usize,
    pub min_valid_cells_visible: usize,
    pub hide_after_missing_frames: usize,
    pub conflict_recovery_frames: usize,
    /// Consecutive lottery frames needed before the overlay appears in live capture.
    pub show_after_frames: usize,

    pub board: BoardState,
    pub lottery_visible: bool,
    pub detected_game_mode: Option<String>,

    present_streak: usize,
    missing_streak: usize,
    reset_streak: usize,
    small_reset_streak: usize,
    conflict_streak: usize,

    recovery_key: Option<[u8; NUM_CELLS]>,
    recovery_streak: usize,

    pending: HashMap<usize, ((bool, bool, bool), usize, CellObservation)>,

    card_started_at: Instant,
    card_logged: bool,
    full_reveal_reported: bool,
    observed_from_fresh_or_inprogress: bool,
    has_inprogress_commit: bool,
    last_inprogress_opened: usize,
    last_inprogress_found: usize,

    mode_candidate: Option<String>,
    mode_streak: usize,
}

impl StateTracker {
    pub fn new(solver: Arc<SnowmanSolver>) -> Self {
        Self::with_params(solver, 2, 21, 4, 4)
    }

    pub fn with_params(
        solver: Arc<SnowmanSolver>,
        debounce_frames: usize,
        min_valid_cells_visible: usize,
        hide_after_missing_frames: usize,
        conflict_recovery_frames: usize,
    ) -> Self {
        Self {
            solver,
            debounce_frames: debounce_frames.max(1),
            min_valid_cells_visible,
            hide_after_missing_frames: hide_after_missing_frames.max(1),
            conflict_recovery_frames: conflict_recovery_frames.max(2),
            show_after_frames: 2,
            board: BoardState::new(),
            lottery_visible: false,
            detected_game_mode: None,
            present_streak: 0,
            missing_streak: 0,
            reset_streak: 0,
            small_reset_streak: 0,
            conflict_streak: 0,
            recovery_key: None,
            recovery_streak: 0,
            pending: HashMap::new(),
            card_started_at: Instant::now(),
            card_logged: false,
            full_reveal_reported: false,
            observed_from_fresh_or_inprogress: false,
            has_inprogress_commit: false,
            last_inprogress_opened: 0,
            last_inprogress_found: 0,
            mode_candidate: None,
            mode_streak: 0,
        }
    }

    /// Manually or automatically start tracking a fresh card.
    pub fn reset_card(&mut self) {
        self.board = BoardState::new();
        self.pending.clear();
        self.reset_streak = 0;
        self.small_reset_streak = 0;
        self.conflict_streak = 0;
        self.recovery_key = None;
        self.recovery_streak = 0;
        self.card_started_at = Instant::now();
        self.card_logged = false;
        self.full_reveal_reported = false;
        self.observed_from_fresh_or_inprogress = true;
        self.has_inprogress_commit = false;
        self.last_inprogress_opened = 0;
        self.last_inprogress_found = 0;
    }

    /// Update auto-detected game mode (`"snowman"` / `"turbovik"`) with 2-frame debounce.
    pub fn observe_game_mode(&mut self, mode: Option<&str>) {
        let Some(m) = mode else {
            return;
        };
        let norm = if m == "turbovik" { "turbovik" } else { "snowman" };
        if self.mode_candidate.as_deref() == Some(norm) {
            self.mode_streak += 1;
        } else {
            self.mode_candidate = Some(norm.to_string());
            self.mode_streak = 1;
        }
        if self.mode_streak >= self.debounce_frames {
            self.detected_game_mode = Some(norm.to_string());
        }
    }

    /// Allow manual override of any cell from the Control Window.
    pub fn set_manual_cell(&mut self, idx: usize, obs: CellObservation) -> Result<(), String> {
        if idx >= NUM_CELLS {
            return Err(format!("Cell index {idx} out of range 0..{}", NUM_CELLS - 1));
        }
        self.board.cells[idx] = obs;
        self.pending.remove(&idx);
        self.conflict_streak = 0;
        self.recovery_key = None;
        self.recovery_streak = 0;
        self.reset_streak = 0;
        self.small_reset_streak = 0;
        if !self.board.is_complete() {
            self.observed_from_fresh_or_inprogress = true;
            self.last_inprogress_opened = self.board.opened_count();
            self.last_inprogress_found = self.board.found_legendaries();
            if self.board.opened_count() > 0 {
                self.has_inprogress_commit = true;
            }
        }
        Ok(())
    }

    fn is_board_consistent(&self, board: &BoardState) -> bool {
        if board.found_legendaries() > NUM_LEGENDARIES {
            return false;
        }
        !self.solver.filter_hypotheses(board).is_empty()
    }

    fn build_live_recovery_board(&self, cell_infos: &[CellDebugInfo]) -> BoardState {
        let mut recovered = self.board.clone();
        for (i, info) in cell_infos.iter().enumerate() {
            let obs = info.observation;
            if !info.valid_lottery_cell || obs.occluded {
                continue;
            }
            if obs.opened && obs.confidence >= 0.62 {
                recovered.cells[i] = obs;
            } else if !obs.opened && obs.confidence >= 0.72 {
                recovered.cells[i] = CellObservation {
                    opened: false,
                    bg: Rarity::Unknown,
                    border: Rarity::Unknown,
                    confidence: obs.confidence,
                    occluded: false,
                };
            }
        }
        recovered
    }

    fn check_full_reveal_flag(&mut self) -> bool {
        if self.board.is_complete()
            && self.board.opened_count() == NUM_CELLS
            && !self.full_reveal_reported
        {
            self.full_reveal_reported = true;
            true
        } else {
            false
        }
    }

    /// Register a frame without the lottery. `weight` is how strongly it counts towards hiding.
    ///
    /// The tracked board is kept: closing the lottery to look at the map must not change it.
    fn note_missing_frame(&mut self, valid_count: usize, weight: usize) -> TrackerUpdate {
        self.present_streak = 0;
        self.missing_streak += weight;
        if self.missing_streak >= self.hide_after_missing_frames {
            self.lottery_visible = false;
            self.pending.clear();
            self.reset_streak = 0;
            self.small_reset_streak = 0;
            self.recovery_key = None;
            self.recovery_streak = 0;
        }
        self.unchanged_update(valid_count, "Окно лотереи скрыто")
    }

    fn unchanged_update(&self, valid_count: usize, status: &str) -> TrackerUpdate {
        TrackerUpdate {
            lottery_visible: self.lottery_visible,
            board: self.board.clone(),
            board_changed: false,
            conflict_warning: false,
            completed_card_clicks: None,
            completed_card_duration_sec: 0.0,
            full_reveal_detected: false,
            detected_game_mode: self.detected_game_mode.clone(),
            valid_cells_count: valid_count,
            status_message: status.to_string(),
        }
    }

    /// Consume one live frame, but only if it really shows the lottery.
    ///
    /// A frame that merely resembles a 5x6 grid (the world map, an inventory) is treated as
    /// "lottery closed": it neither shows the overlay nor touches the tracked board.
    pub fn process_live_frame(
        &mut self,
        cell_infos: &[CellDebugInfo],
        valid_count: usize,
        evidence: &LotteryEvidence,
    ) -> TrackerUpdate {
        if valid_count >= self.min_valid_cells_visible {
            if !evidence.is_lottery() {
                // Something else fills the area, so hide in half the usual number of frames.
                return self.note_missing_frame(valid_count, 2);
            }
            self.present_streak += 1;
            if !self.lottery_visible && self.present_streak < self.show_after_frames {
                return self.unchanged_update(valid_count, "Проверка окна лотереи...");
            }
        }
        self.process_frame_with_mode(cell_infos, valid_count, evidence.tab_mode)
    }

    /// Consume one classified frame (30 cells) and emit a stabilized `TrackerUpdate`.
    pub fn process_frame(
        &mut self,
        cell_infos: &[CellDebugInfo],
        valid_count: usize,
    ) -> TrackerUpdate {
        self.process_frame_with_mode(cell_infos, valid_count, None)
    }

    /// Consume one classified frame + optional detected tab mode (`"snowman"` | `"turbovik"`).
    pub fn process_frame_with_mode(
        &mut self,
        cell_infos: &[CellDebugInfo],
        valid_count: usize,
        frame_mode: Option<&str>,
    ) -> TrackerUpdate {
        if cell_infos.len() != NUM_CELLS {
            return TrackerUpdate {
                lottery_visible: self.lottery_visible,
                board: self.board.clone(),
                board_changed: false,
                conflict_warning: false,
                completed_card_clicks: None,
                completed_card_duration_sec: 0.0,
                full_reveal_detected: false,
                detected_game_mode: self.detected_game_mode.clone(),
                valid_cells_count: valid_count,
                status_message: "Некорректное число ячеек".to_string(),
            };
        }

        // 1. Presence / Auto-hide check
        if valid_count < self.min_valid_cells_visible {
            return self.note_missing_frame(valid_count, 1);
        }

        self.missing_streak = 0;
        self.lottery_visible = true;
        self.observe_game_mode(frame_mode);

        // 2. Detect card reset (new lottery card opened or mode tab switched)
        let mut reverted_clean = 0usize;
        let mut reverted_strong = 0usize;
        let mut clean_unopened_now = 0usize;
        let mut clean_opened_now = 0usize;
        let mut clean_yellows_now = 0usize;

        for (i, info) in cell_infos.iter().enumerate() {
            let obs = info.observation;
            if !info.valid_lottery_cell || obs.occluded {
                continue;
            }
            if !obs.opened && obs.confidence >= 0.72 {
                clean_unopened_now += 1;
                if self.board.cells[i].opened {
                    reverted_clean += 1;
                    if obs.confidence >= 0.78 {
                        reverted_strong += 1;
                    }
                }
            } else if obs.opened && obs.confidence >= 0.48 {
                clean_opened_now += 1;
                if obs.bg == Rarity::Yellow {
                    clean_yellows_now += 1;
                }
            }
        }

        let cur_opened = self.board.opened_count();
        let is_reset_frame = reverted_clean >= 4
            || (self.board.is_complete() && cur_opened >= 4 && reverted_clean >= 3)
            || (cur_opened >= 25 && clean_unopened_now >= 12)
            || (cur_opened >= 28 && clean_unopened_now >= 6);
        let is_small_reset = cur_opened > 0
            && cur_opened < 4
            && reverted_strong == cur_opened
            && clean_opened_now == 0;

        if is_reset_frame {
            self.reset_streak += 1;
            self.small_reset_streak = 0;
            if self.reset_streak >= self.debounce_frames {
                self.reset_card();
                let mut seed_board = BoardState::new();
                for (i, info) in cell_infos.iter().enumerate() {
                    let obs = info.observation;
                    if info.valid_lottery_cell
                        && obs.opened
                        && !obs.occluded
                        && obs.confidence >= 0.65
                    {
                        seed_board.cells[i] = obs;
                    }
                }
                if seed_board.opened_count() > 0 && self.is_board_consistent(&seed_board) {
                    self.board = seed_board;
                    if !self.board.is_complete() {
                        self.last_inprogress_opened = self.board.opened_count();
                        self.last_inprogress_found = self.board.found_legendaries();
                        self.has_inprogress_commit = true;
                    }
                }
                let full_rev = self.check_full_reveal_flag();
                return TrackerUpdate {
                    lottery_visible: true,
                    board: self.board.clone(),
                    board_changed: true,
                    conflict_warning: false,
                    completed_card_clicks: None,
                    completed_card_duration_sec: 0.0,
                    full_reveal_detected: full_rev,
                    detected_game_mode: self.detected_game_mode.clone(),
                    valid_cells_count: valid_count,
                    status_message: "Новая карточка обнаружена".to_string(),
                };
            }
            return TrackerUpdate {
                lottery_visible: true,
                board: self.board.clone(),
                board_changed: false,
                conflict_warning: false,
                completed_card_clicks: None,
                completed_card_duration_sec: 0.0,
                full_reveal_detected: false,
                detected_game_mode: self.detected_game_mode.clone(),
                valid_cells_count: valid_count,
                status_message: "Переход на новую карту...".to_string(),
            };
        } else {
            self.reset_streak = 0;
        }

        if is_small_reset {
            self.small_reset_streak += 1;
            if self.small_reset_streak >= (self.debounce_frames + 1).max(3) {
                self.reset_card();
                return TrackerUpdate {
                    lottery_visible: true,
                    board: self.board.clone(),
                    board_changed: true,
                    conflict_warning: false,
                    completed_card_clicks: None,
                    completed_card_duration_sec: 0.0,
                    full_reveal_detected: false,
                    detected_game_mode: self.detected_game_mode.clone(),
                    valid_cells_count: valid_count,
                    status_message: "Новая карточка обнаружена".to_string(),
                };
            }
        } else {
            self.small_reset_streak = 0;
        }

        // First visible frame is ALREADY completely revealed: display without falsely logging clicks
        if !self.observed_from_fresh_or_inprogress
            && self.board.opened_count() == 0
            && (clean_opened_now >= NUM_CELLS
                || (clean_yellows_now >= NUM_LEGENDARIES && clean_opened_now >= 18))
        {
            for (i, info) in cell_infos.iter().enumerate() {
                let obs = info.observation;
                if info.valid_lottery_cell
                    && obs.opened
                    && !obs.occluded
                    && obs.confidence >= 0.48
                {
                    self.board.cells[i] = obs;
                }
            }
            self.card_logged = true;
            let full_rev = self.check_full_reveal_flag();
            return TrackerUpdate {
                lottery_visible: true,
                board: self.board.clone(),
                board_changed: true,
                conflict_warning: false,
                completed_card_clicks: None,
                completed_card_duration_sec: 0.0,
                full_reveal_detected: full_rev,
                detected_game_mode: self.detected_game_mode.clone(),
                valid_cells_count: valid_count,
                status_message: "Карта уже полностью открыта".to_string(),
            };
        }

        if clean_opened_now < NUM_CELLS && clean_yellows_now < NUM_LEGENDARIES {
            self.observed_from_fresh_or_inprogress = true;
        }

        // 3. Monotonic per-cell debounce update (anti-tooltip & anti-flicker)
        let mut candidate_board = self.board.clone();
        let mut proposed_changes = 0usize;
        let mut cosmetic_changed = false;
        let reclassify_frames = (self.debounce_frames * 2).max(4);

        for (i, info) in cell_infos.iter().enumerate() {
            let obs = info.observation;
            let cur = self.board.cells[i];

            if !info.valid_lottery_cell || obs.occluded || obs.confidence < 0.48 {
                continue;
            }
            if !obs.opened {
                continue;
            }

            if cur.opened && cur.signature() == obs.signature() {
                if (cur.bg != obs.bg || cur.border != obs.border) && obs.confidence > cur.confidence
                {
                    candidate_board.cells[i] = obs;
                    cosmetic_changed = true;
                }
                self.pending.remove(&i);
                continue;
            }

            let sig = obs.signature();
            let streak = match self.pending.get(&i) {
                Some(&(prev_sig, prev_streak, _)) if prev_sig == sig => prev_streak + 1,
                _ => 1,
            };
            self.pending.insert(i, (sig, streak, obs));

            if !cur.opened {
                if streak >= self.debounce_frames {
                    candidate_board.cells[i] = obs;
                    proposed_changes += 1;
                }
            } else if (streak >= self.debounce_frames && obs.confidence >= cur.confidence + 0.12)
                || (streak >= reclassify_frames
                    && obs.confidence >= 0.72
                    && obs.confidence >= cur.confidence - 0.05)
            {
                candidate_board.cells[i] = obs;
                proposed_changes += 1;
            }
        }

        if proposed_changes == 0 {
            if cosmetic_changed {
                self.board = candidate_board;
            }
            return TrackerUpdate {
                lottery_visible: true,
                board: self.board.clone(),
                board_changed: false,
                conflict_warning: self.conflict_streak >= 6,
                completed_card_clicks: None,
                completed_card_duration_sec: 0.0,
                full_reveal_detected: false,
                detected_game_mode: self.detected_game_mode.clone(),
                valid_cells_count: valid_count,
                status_message: "Стабильно".to_string(),
            };
        }

        // 4. Logical consistency guard + automatic conflict recovery
        let mut recovered_from_conflict = false;
        if !self.is_board_consistent(&candidate_board) {
            self.conflict_streak += 1;
            let live_board = self.build_live_recovery_board(cell_infos);
            let live_key = live_board.solver_key();
            if live_key != self.board.solver_key() && self.is_board_consistent(&live_board) {
                if self.recovery_key == Some(live_key) {
                    self.recovery_streak += 1;
                } else {
                    self.recovery_key = Some(live_key);
                    self.recovery_streak = 1;
                }

                if self.conflict_streak >= self.conflict_recovery_frames
                    && self.recovery_streak >= self.debounce_frames.max(2)
                {
                    candidate_board = live_board;
                    recovered_from_conflict = true;
                    self.pending.clear();
                    self.recovery_key = None;
                    self.recovery_streak = 0;
                }
            } else {
                self.recovery_key = None;
                self.recovery_streak = 0;
            }

            if !recovered_from_conflict {
                return TrackerUpdate {
                    lottery_visible: true,
                    board: self.board.clone(),
                    board_changed: false,
                    conflict_warning: self.conflict_streak >= 6,
                    completed_card_clicks: None,
                    completed_card_duration_sec: 0.0,
                    full_reveal_detected: false,
                    detected_game_mode: self.detected_game_mode.clone(),
                    valid_cells_count: valid_count,
                    status_message: "Проверка согласованности кадра...".to_string(),
                };
            }
        }

        // Commit validated changes
        let prev_opened = self.board.opened_count();
        let prev_found = self.board.found_legendaries();
        if prev_found < NUM_LEGENDARIES && prev_opened < NUM_CELLS {
            self.last_inprogress_opened = prev_opened;
            self.last_inprogress_found = prev_found;
            if prev_opened > 0 {
                self.has_inprogress_commit = true;
            }
        }

        self.board = candidate_board;
        self.conflict_streak = 0;
        self.recovery_key = None;
        self.recovery_streak = 0;
        if !self.board.is_complete() && self.board.opened_count() < NUM_CELLS {
            self.last_inprogress_opened = self.board.opened_count();
            self.last_inprogress_found = self.board.found_legendaries();
            if self.board.opened_count() > 0 {
                self.has_inprogress_commit = true;
            }
        }

        // 5. Detect card completion and compute exact clicks spent (accounting for auto-reveal)
        let mut completed_clicks: Option<usize> = None;
        let mut completed_dur = 0.0;
        if self.board.is_complete() && !self.card_logged && self.observed_from_fresh_or_inprogress {
            let new_opened = self.board.opened_count();
            let needed = NUM_LEGENDARIES.saturating_sub(self.last_inprogress_found).max(1);
            let delta_opened = new_opened.saturating_sub(self.last_inprogress_opened);

            if !self.has_inprogress_commit && self.last_inprogress_opened == 0 && new_opened >= 28 {
                completed_clicks = None;
            } else if self.last_inprogress_found < NUM_LEGENDARIES
                && new_opened >= 28
                && clean_unopened_now == 0
                && ((new_opened == NUM_CELLS && delta_opened > needed)
                    || delta_opened >= needed + 2)
            {
                completed_clicks = Some((self.last_inprogress_opened + needed).min(NUM_CELLS));
            } else {
                completed_clicks = Some(new_opened);
            }

            if completed_clicks.is_some() {
                completed_dur = self.card_started_at.elapsed().as_secs_f64().max(0.0);
            }
            self.card_logged = true;
        }

        let full_rev = self.check_full_reveal_flag();
        let status = if self.board.is_complete() {
            "Карта завершена!"
        } else if recovered_from_conflict {
            "Состояние восстановлено"
        } else {
            "Обновлено"
        };

        TrackerUpdate {
            lottery_visible: true,
            board: self.board.clone(),
            board_changed: true,
            conflict_warning: false,
            completed_card_clicks: completed_clicks,
            completed_card_duration_sec: completed_dur,
            full_reveal_detected: full_rev,
            detected_game_mode: self.detected_game_mode.clone(),
            valid_cells_count: valid_count,
            status_message: status.to_string(),
        }
    }
}

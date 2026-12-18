//! Background Snowman CV capture worker, solver bridge, and native Win32 overlay synchronizer.
//!
//! - When `sleep_when_game_closed == true` and STALZONE is closed or minimized (and no manual
//!   1-shot autodetect is pending): skips screen capture completely (~0.0% CPU!).
//! - When visible: ROI capture inside game window, relative window-move tracking, auto-realign,
//!   monotonic `StateTracker`, Bayesian `SnowmanSolver`, live `LotteryOverlay` updates, and
//!   `snowman:state` Tauri events (emitted ONLY when the `main` WebView2 window exists!).

use app_i18n::{tr, trf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use snowman_core::{
    orthogonal_neighbors, tables, BoardAnalyticsStore, BoardState, CellObservation,
    GridCalibration, MoveTrace, Rarity, SnowmanSolver, SolverResult, StatsStore, NUM_CELLS,
    NUM_LEGENDARIES,
};
use snowman_vision::{
    compute_cell_rects, compute_relative_grid_offset, translate_grid_calibration, CellClassifier,
    GridDetector, LotteryEvidence, ScreenCapture, StateTracker, WindowFinder,
};
use tauri::{AppHandle, Emitter, Manager};
use win32_overlay::{LotteryOverlay, OverlayGridRect, OverlayRecommendation, OverlayState};

use crate::config::{save_config, AppConfig, AppPaths};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiMoveRecommendation {
    pub cell: usize,
    pub row: usize,
    pub col: usize,
    pub expected_clicks: f64,
    pub p_yellow: f64,
    pub p_green: f64,
    pub p_blue: f64,
    pub info_gain: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiSolveResult {
    pub cells: Vec<String>,
    pub hypotheses_count: usize,
    pub expected_remaining_clicks: f64,
    pub recommendations: Vec<UiMoveRecommendation>,
    pub cell_probs: Vec<f64>,
    pub method: String,
    pub solve_time_ms: f64,
    pub is_complete: bool,
    pub is_consistent: bool,
    pub yellows_found: usize,
    pub clicks_made: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiSnowmanLiveState {
    pub board: Vec<String>,
    pub solve: UiSolveResult,
    pub paused: bool,
    pub safe_manual_mode: bool,
    pub game_mode: String,
    pub detected_mode: String,
    pub cv_status: String,
    pub cv_fps: f64,
    pub game_window_found: bool,
    pub calibrated: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub conflict_message: Option<String>,
}

/// Convert core `BoardState` into UI 30-cell strings (`"unknown" | "blue" | "green" | "yellow"`).
pub fn board_to_ui_cells(board: &BoardState) -> Vec<String> {
    board
        .cells
        .iter()
        .map(|c| {
            if !c.opened {
                "unknown".to_string()
            } else if c.bg == Rarity::Yellow {
                "yellow".to_string()
            } else if c.border == Rarity::Yellow {
                "green".to_string()
            } else {
                "blue".to_string()
            }
        })
        .collect()
}

/// Convert UI 30-cell strings (`"unknown" | "blue" | "green" | "yellow"`) into `BoardState`.
pub fn ui_cells_to_board(cells: &[String]) -> BoardState {
    let mut board = BoardState::new();
    let mut yellow_mask = 0u32;
    for (idx, s) in cells.iter().enumerate().take(NUM_CELLS) {
        if s.eq_ignore_ascii_case("yellow") {
            yellow_mask |= 1u32 << idx;
        }
    }
    for (idx, s) in cells.iter().enumerate().take(NUM_CELLS) {
        board.cells[idx] = match s.to_ascii_lowercase().as_str() {
            "yellow" => {
                // If an orthogonally adjacent manual cell is also yellow, mark border as yellow
                // so the observation stays logically consistent with the exact outcome table.
                let has_adj_yellow = orthogonal_neighbors(idx)
                    .iter()
                    .any(|&n| ((yellow_mask >> n) & 1) != 0);
                CellObservation::opened(
                    Rarity::Yellow,
                    if has_adj_yellow {
                        Rarity::Yellow
                    } else {
                        Rarity::Gray
                    },
                )
            }
            "green" => CellObservation::opened(Rarity::Gray, Rarity::Yellow),
            "blue" | "gray" | "red" => CellObservation::opened(Rarity::Gray, Rarity::Gray),
            _ => CellObservation::unopened(),
        };
    }
    board
}

fn normalize_method_name(solver_mode: &str) -> String {
    let low = solver_mode.to_ascii_lowercase();
    if low.contains("book") {
        "opening_book".to_string()
    } else if low.contains("exact") || low.contains("dp") {
        "exact_dp".to_string()
    } else if low.contains("forced") || low.contains("complete") || low.contains("done") {
        "forced".to_string()
    } else {
        "expectimax".to_string()
    }
}

/// Map core `SolverResult` into exact frontend `UiSolveResult` (computing exact `p_green`/`p_blue`).
pub fn solve_to_ui_result(
    solver: &SnowmanSolver,
    board: &BoardState,
    res: &SolverResult,
) -> UiSolveResult {
    let active = if res.consistent && !board.is_complete() {
        solver.filter_hypotheses(board)
    } else {
        Vec::new()
    };
    let tbl = tables();
    let m = active.len();

    let mut recommendations = Vec::with_capacity(res.ranked_moves.len().min(6));
    for mv in res.ranked_moves.iter().take(6) {
        let (p_yellow, p_green, p_blue) = if m > 0 {
            let row = tbl.outcome_row(mv.index);
            let mut c_y = 0usize;
            let mut c_g = 0usize;
            let mut c_b = 0usize;
            for &h in &active {
                match row[h as usize] {
                    2 | 3 => c_y += 1,
                    1 => c_g += 1,
                    _ => c_b += 1,
                }
            }
            let inv = 1.0 / (m as f64);
            ((c_y as f64) * inv, (c_g as f64) * inv, (c_b as f64) * inv)
        } else {
            let py = mv.prob_yellow.clamp(0.0, 1.0);
            (py, 0.0, (1.0 - py).max(0.0))
        };

        let reason = if mv.is_guaranteed {
            Some(tr("Точно приз", "A sure prize", "Точно приз").to_string())
        } else if mv.is_probe {
            Some(tr("Разведка: больше всего подскажет о поле", "Scouting: tells the most about the board", "Розвідка: найбільше підкаже про поле").to_string())
        } else {
            None
        };

        recommendations.push(UiMoveRecommendation {
            cell: mv.index,
            row: mv.row,
            col: mv.col,
            expected_clicks: mv.expected_remaining_clicks,
            p_yellow,
            p_green,
            p_blue,
            info_gain: mv.info_gain_bits,
            reason,
        });
    }

    UiSolveResult {
        cells: board_to_ui_cells(board),
        hypotheses_count: res.num_hypotheses,
        expected_remaining_clicks: res.expected_remaining_clicks,
        recommendations,
        cell_probs: res.probs.clone(),
        method: normalize_method_name(&res.solver_mode),
        solve_time_ms: res.solve_time_ms,
        is_complete: board.is_complete(),
        is_consistent: res.consistent,
        yellows_found: board.found_legendaries(),
        clicks_made: board.opened_count(),
    }
}

pub fn build_overlay_state(
    cfg: &AppConfig,
    cal: Option<GridCalibration>,
    board: &BoardState,
    res: &SolverResult,
    visible: bool,
    paused: bool,
    detected_mode: &str,
    conflict_warning: bool,
) -> OverlayState {
    let mut closed_mask = 0u32;
    let mut yellow_mask = 0u32;
    let mut red_mask = 0u32;
    let mut zero_mask = 0u32;

    for (idx, cell) in board.cells.iter().enumerate().take(NUM_CELLS) {
        let bit = 1u32 << idx;
        if !cell.opened {
            closed_mask |= bit;
            if res.probs.get(idx).copied().unwrap_or(0.0) <= 1e-9 {
                zero_mask |= bit;
            }
        } else if cell.bg == Rarity::Yellow {
            yellow_mask |= bit;
        } else if cell.bg == Rarity::Red {
            red_mask |= bit;
        }
    }

    let recs = res
        .ranked_moves
        .iter()
        .take(3)
        .map(|mv| OverlayRecommendation {
            cell: mv.index,
            prob_yellow: mv.prob_yellow,
            expected_remaining: mv.expected_remaining_clicks,
            score: mv.info_gain_bits,
        })
        .collect();

    let f7 = cfg
        .hotkeys
        .get("toggle_minimal")
        .map(|s| s.as_str())
        .unwrap_or("F7");
    let f8 = cfg
        .hotkeys
        .get("toggle_overlay")
        .map(|s| s.as_str())
        .unwrap_or("F8");
    let f9 = cfg
        .hotkeys
        .get("calibrate")
        .map(|s| s.as_str())
        .unwrap_or("F9");
    let f10 = cfg
        .hotkeys
        .get("toggle_panel")
        .map(|s| s.as_str())
        .unwrap_or("F10");

    OverlayState {
        calibration: cal.map(|c| OverlayGridRect {
            x: c.x,
            y: c.y,
            w: c.w,
            h: c.h,
            gap_x_ratio: c.gap_x_ratio,
            gap_y_ratio: c.gap_y_ratio,
        }),
        visible: visible && !paused,
        enabled: !paused,
        minimal_mode: cfg.minimal_mode,
        show_runner_up: cfg.show_runner_up,
        show_zero_markers: cfg.show_zero_markers,
        opacity: cfg.overlay_opacity as f32,
        game_mode: detected_mode.to_string(),
        theme: cfg.theme.clone(),
        conflict_warning,
        closed_cells_mask: closed_mask,
        yellow_cells_mask: yellow_mask,
        red_cells_mask: red_mask,
        zero_prob_mask: zero_mask,
        yellows_found: board.found_legendaries() as u8,
        clicks_made: board.opened_count() as u8,
        expected_total_clicks: (board.opened_count() as f64) + res.expected_remaining_clicks,
        recommendations: recs,
        hotkeys_hint: trf!(
            "{} вид    {} пауза    {} поле    {} меню",
            "{} view    {} pause    {} grid    {} menu",
            "{} вигляд    {} пауза    {} поле    {} меню",
            f7,
            f8,
            f9,
            f10
        ),
    }
}

struct LiveShared {
    board: BoardState,
    solver_result: SolverResult,
    ui_state: UiSnowmanLiveState,
    calibration: Option<GridCalibration>,
    rel_window_offset: Option<(i32, i32)>,
    paused: bool,
    lottery_visible: bool,
    capture_sleeping: bool,
    autodetect_pending: bool,
    reset_pending: bool,
    move_trace: Vec<MoveTrace>,
    /// The board on the screen was marked by the player, not read from the game.
    marked_by_hand: bool,
}

/// Keeps the list of opened cells in step with the board, in the order they were opened.
/// `advice` is what the solver said about the previous board.
fn trace_moves(
    trace: &mut Vec<MoveTrace>,
    old: &BoardState,
    new: &BoardState,
    advice: &SolverResult,
) {
    trace.retain(|m| new.cells[m.cell].opened);
    for (cell, obs) in new.cells.iter().enumerate().filter(|(_, c)| c.opened) {
        let (bg, border) = (obs.bg.as_str().to_string(), obs.border.as_str().to_string());
        if let Some(known) = trace.iter_mut().find(|m| m.cell == cell) {
            known.bg = bg;
            known.border = border;
        } else if !old.cells[cell].opened {
            trace.push(MoveTrace {
                step: 0,
                cell,
                bg,
                border,
                prob_before: advice.probs.get(cell).copied().unwrap_or(0.0),
                was_solver_best: advice.best_move.as_ref().is_some_and(|m| m.index == cell),
            });
        }
    }
    for (i, m) in trace.iter_mut().enumerate() {
        m.step = i + 1;
    }
}

/// When the last prize is found the game may show the whole card at once.
/// Only the cells the player paid for stay in the list.
fn trim_to_clicks(trace: &mut Vec<MoveTrace>, known_before: usize, clicks: usize) {
    if trace.len() <= clicks || known_before > clicks {
        return;
    }
    let last_prizes: Vec<MoveTrace> = trace
        .drain(known_before..)
        .filter(|m| m.bg == Rarity::Yellow.as_str())
        .collect();
    trace.extend(last_prizes);
    trace.truncate(clicks);
    for (i, m) in trace.iter_mut().enumerate() {
        m.step = i + 1;
    }
}

/// Managed background CV + Solver + Overlay worker.
pub struct CaptureWorker {
    shared: Arc<Mutex<LiveShared>>,
    solver: Arc<SnowmanSolver>,
    overlay: Arc<Mutex<LotteryOverlay>>,
    config: Arc<Mutex<AppConfig>>,
    stats: Arc<Mutex<StatsStore>>,
    analytics: Arc<Mutex<BoardAnalyticsStore>>,
    paths: AppPaths,
    app: AppHandle,
    stop_flag: Arc<AtomicBool>,
    join_handle: Option<JoinHandle<()>>,
}

impl CaptureWorker {
    #[allow(clippy::too_many_arguments)]
    pub fn spawn(
        app: AppHandle,
        paths: AppPaths,
        config: Arc<Mutex<AppConfig>>,
        solver: Arc<SnowmanSolver>,
        stats: Arc<Mutex<StatsStore>>,
        analytics: Arc<Mutex<BoardAnalyticsStore>>,
        overlay: Arc<Mutex<LotteryOverlay>>,
    ) -> Self {
        let initial_board = BoardState::new();
        let initial_solve = solver.solve(&initial_board, true);
        let initial_ui_solve = solve_to_ui_result(&solver, &initial_board, &initial_solve);

        let (cfg_snap, initial_cal) = {
            let cfg = config.lock().unwrap();
            let (_, _, sw, sh) = win32_overlay::get_primary_monitor_rect();
            let cal = cfg.get_calibration(sw, sh).map(|r| GridCalibration {
                x: r.x,
                y: r.y,
                w: r.w,
                h: r.h,
                gap_x_ratio: r.gap_x_ratio,
                gap_y_ratio: r.gap_y_ratio,
            });
            (cfg.clone(), cal)
        };

        let detected_mode = if cfg_snap.game_mode == "turbovik" {
            "turbovik".to_string()
        } else {
            "snowman".to_string()
        };

        let ui_state = UiSnowmanLiveState {
            board: board_to_ui_cells(&initial_board),
            solve: initial_ui_solve,
            paused: false,
            safe_manual_mode: cfg_snap.safe_manual_mode,
            game_mode: cfg_snap.game_mode.clone(),
            detected_mode,
            cv_status: if cfg_snap.safe_manual_mode {
                "manual".to_string()
            } else if initial_cal.is_some() {
                "sleeping".to_string()
            } else {
                "uncalibrated".to_string()
            },
            cv_fps: 0.0,
            game_window_found: false,
            calibrated: initial_cal.is_some(),
            conflict_message: None,
        };

        let shared = Arc::new(Mutex::new(LiveShared {
            board: initial_board,
            solver_result: initial_solve,
            ui_state,
            calibration: initial_cal,
            rel_window_offset: None,
            paused: false,
            lottery_visible: false,
            capture_sleeping: true,
            autodetect_pending: false,
            reset_pending: false,
            move_trace: Vec::new(),
            marked_by_hand: false,
        }));

        let stop_flag = Arc::new(AtomicBool::new(false));

        let w_shared = Arc::clone(&shared);
        let w_solver = Arc::clone(&solver);
        let w_overlay = Arc::clone(&overlay);
        let w_config = Arc::clone(&config);
        let w_stats = Arc::clone(&stats);
        let w_analytics = Arc::clone(&analytics);
        let w_paths = paths.clone();
        let w_app = app.clone();
        let w_stop = Arc::clone(&stop_flag);

        let join_handle = thread::Builder::new()
            .name("skhron-capture-worker".to_string())
            .spawn(move || {
                capture_loop(
                    w_app,
                    w_paths,
                    w_config,
                    w_solver,
                    w_stats,
                    w_analytics,
                    w_overlay,
                    w_shared,
                    w_stop,
                );
            })
            .ok();

        Self {
            shared,
            solver,
            overlay,
            config,
            stats,
            analytics,
            paths,
            app,
            stop_flag,
            join_handle,
        }
    }

    pub fn is_sleeping(&self) -> bool {
        self.shared
            .lock()
            .map(|g| g.capture_sleeping)
            .unwrap_or(true)
    }

    pub fn get_live_state(&self) -> UiSnowmanLiveState {
        self.shared.lock().unwrap().ui_state.clone()
    }

    pub fn solve_manual(&self, cells: &[String], use_adaptive_prior: Option<bool>) -> UiSolveResult {
        if let Some(use_prior) = use_adaptive_prior {
            if use_prior {
                if let Ok(a_guard) = self.analytics.lock() {
                    let alpha = self
                        .config
                        .lock()
                        .map(|c| c.adaptive_prior_alpha)
                        .unwrap_or(30.0);
                    let weights = snowman_core::PatternAnalyzer::build_prior(
                        &a_guard.records,
                        alpha,
                        true,
                    );
                    let _ = self.solver.set_prior_weights(Some(weights));
                }
            } else {
                let _ = self.solver.set_prior_weights(None);
            }
        }

        let board = ui_cells_to_board(cells);
        let res = self.solver.solve(&board, true);
        let ui_res = solve_to_ui_result(&self.solver, &board, &res);

        let (live_snap, ov_state) = {
            let mut guard = self.shared.lock().unwrap();
            let g = &mut *guard;
            trace_moves(&mut g.move_trace, &g.board, &board, &g.solver_result);
            g.marked_by_hand = true;
            g.board = board.clone();
            g.solver_result = res.clone();
            g.ui_state.board = ui_res.cells.clone();
            g.ui_state.solve = ui_res.clone();
            let cfg = self.config.lock().unwrap();
            let ov = build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                !res.consistent,
            );
            (g.ui_state.clone(), ov)
        };

        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
        emit_if_main_exists(&self.app, &live_snap);
        ui_res
    }

    /// Puts a card the player marked by hand into the statistics once all its prizes are found.
    /// A board the game cannot produce is a marking mistake and stays out.
    fn save_marked_card(&self) {
        let (board, moves, mode) = {
            let mut g = self.shared.lock().unwrap();
            let finished = g.board.found_legendaries() == NUM_LEGENDARIES && g.solver_result.consistent;
            if !g.marked_by_hand || !finished {
                return;
            }
            g.marked_by_hand = false;
            (
                g.board.clone(),
                std::mem::take(&mut g.move_trace),
                g.ui_state.detected_mode.clone(),
            )
        };
        let clicks = board.opened_count();
        if let Ok(mut st) = self.stats.lock() {
            let _ = st.add_card(clicks, &mode, 0.0, "manual");
        }
        if let Ok(mut an) = self.analytics.lock() {
            let _ = an.add_board(
                &board.yellow_indices(),
                clicks,
                &mode,
                Some(&board.red_indices()),
                false,
                moves,
                0,
                0.0,
                "manual",
                0.0,
            );
        }
    }

    pub fn reset_board(&self) -> UiSnowmanLiveState {
        self.save_marked_card();
        let board = BoardState::new();
        let res = self.solver.solve(&board, true);
        let ui_res = solve_to_ui_result(&self.solver, &board, &res);

        let (live_snap, ov_state) = {
            let mut g = self.shared.lock().unwrap();
            g.board = board;
            g.solver_result = res;
            g.reset_pending = true;
            g.move_trace.clear();
            g.marked_by_hand = false;
            g.ui_state.board = ui_res.cells.clone();
            g.ui_state.solve = ui_res;
            g.ui_state.conflict_message = None;
            let cfg = self.config.lock().unwrap();
            let ov = build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                false,
            );
            (g.ui_state.clone(), ov)
        };

        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
        emit_if_main_exists(&self.app, &live_snap);
        live_snap
    }

    pub fn set_paused(&self, paused: bool) -> UiSnowmanLiveState {
        let (live_snap, ov_state) = {
            let mut g = self.shared.lock().unwrap();
            g.paused = paused;
            g.ui_state.paused = paused;
            if paused {
                g.capture_sleeping = true;
                g.ui_state.cv_status = "sleeping".to_string();
                g.ui_state.cv_fps = 0.0;
            }
            let cfg = self.config.lock().unwrap();
            let ov = build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                g.ui_state.conflict_message.is_some(),
            );
            (g.ui_state.clone(), ov)
        };

        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
        emit_if_main_exists(&self.app, &live_snap);
        live_snap
    }

    pub fn toggle_paused(&self) -> UiSnowmanLiveState {
        let cur = self.shared.lock().map(|g| g.paused).unwrap_or(false);
        self.set_paused(!cur)
    }

    pub fn set_game_mode(&self, mode: &str) -> UiSnowmanLiveState {
        let clean = match mode {
            "snowman" | "turbovik" => mode.to_string(),
            _ => "auto".to_string(),
        };
        {
            let mut cfg = self.config.lock().unwrap();
            cfg.game_mode = clean.clone();
            let _ = save_config(&cfg, &self.paths.config_path);
        }
        let (live_snap, ov_state) = {
            let mut g = self.shared.lock().unwrap();
            g.ui_state.game_mode = clean.clone();
            if clean == "snowman" || clean == "turbovik" {
                g.ui_state.detected_mode = clean;
            }
            let cfg = self.config.lock().unwrap();
            let ov = build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                g.ui_state.conflict_message.is_some(),
            );
            (g.ui_state.clone(), ov)
        };
        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
        emit_if_main_exists(&self.app, &live_snap);
        live_snap
    }

    pub fn set_safe_mode(&self, enabled: bool) -> UiSnowmanLiveState {
        {
            let mut cfg = self.config.lock().unwrap();
            cfg.safe_manual_mode = enabled;
            let _ = save_config(&cfg, &self.paths.config_path);
        }
        let (live_snap, ov_state) = {
            let mut g = self.shared.lock().unwrap();
            g.ui_state.safe_manual_mode = enabled;
            if enabled {
                g.capture_sleeping = true;
                g.lottery_visible = false;
                g.ui_state.cv_status = "manual".to_string();
                g.ui_state.cv_fps = 0.0;
            }
            let cfg = self.config.lock().unwrap();
            let ov = build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                g.ui_state.conflict_message.is_some(),
            );
            (g.ui_state.clone(), ov)
        };
        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
        emit_if_main_exists(&self.app, &live_snap);
        live_snap
    }

    /// Perform an immediate 1-shot autodetect of the 5x6 lottery grid on the game window or desktop.
    pub fn trigger_autodetect(&self) -> (bool, String) {
        let mut cap = ScreenCapture::new();
        let finder = WindowFinder::new();
        let detector = GridDetector::default();

        let game = finder.find_game_window();
        let (cap_x, cap_y, cap_w, cap_h) = match &game {
            Some(gw) if gw.has_valid_client_area() => gw.client_rect,
            _ => cap.primary_monitor_geometry(),
        };

        let img = match cap.grab_region(cap_x, cap_y, cap_w, cap_h) {
            Ok(i) => i,
            Err(e) => return (false, trf!("Не получилось прочитать экран: {}", "Could not read the screen: {}", "Не вдалося прочитати екран: {}", e)),
        };

        let Some(cal) = detector.detect_grid(&img, (cap_x, cap_y), None) else {
            return (
                false,
                tr(
                    "Поле не найдено. Открой снеговика в игре и попробуй ещё раз",
                    "The grid was not found. Open the snowman in the game and try again",
                    "Поле не знайдено. Відкрий сніговика в грі й спробуй ще раз",
                )
                .to_string(),
            );
        };

        let rel = game
            .as_ref()
            .filter(|gw| gw.has_valid_client_area())
            .map(|gw| compute_relative_grid_offset(&cal, gw.client_rect));

        self.apply_calibration_internal(cal, rel);
        (
            true,
            tr("Поле найдено", "The grid is found", "Поле знайдено").to_string(),
        )
    }

    /// Persist & activate a manual `F9` calibration rectangle.
    pub fn apply_manual_calibration(&self, rect: OverlayGridRect) {
        let cal = GridCalibration {
            x: rect.x,
            y: rect.y,
            w: rect.w,
            h: rect.h,
            gap_x_ratio: rect.gap_x_ratio,
            gap_y_ratio: rect.gap_y_ratio,
        };
        let finder = WindowFinder::new();
        let rel = finder
            .find_game_window()
            .filter(|gw| gw.has_valid_client_area())
            .map(|gw| compute_relative_grid_offset(&cal, gw.client_rect));

        self.apply_calibration_internal(cal, rel);
    }

    fn apply_calibration_internal(&self, cal: GridCalibration, rel_offset: Option<(i32, i32)>) {
        let (_, _, sw, sh) = win32_overlay::get_primary_monitor_rect();
        {
            let mut cfg = self.config.lock().unwrap();
            cfg.set_calibration(
                sw,
                sh,
                OverlayGridRect {
                    x: cal.x,
                    y: cal.y,
                    w: cal.w,
                    h: cal.h,
                    gap_x_ratio: cal.gap_x_ratio,
                    gap_y_ratio: cal.gap_y_ratio,
                },
            );
            let _ = save_config(&cfg, &self.paths.config_path);
        }

        let (live_snap, ov_state) = {
            let mut g = self.shared.lock().unwrap();
            g.calibration = Some(cal);
            g.rel_window_offset = rel_offset;
            g.ui_state.calibrated = true;
            let cfg = self.config.lock().unwrap();
            let ov = build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                g.ui_state.conflict_message.is_some(),
            );
            (g.ui_state.clone(), ov)
        };

        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
        emit_if_main_exists(&self.app, &live_snap);
    }

    /// Push latest `AppConfig` visual changes (`minimal_mode`, `opacity`, `theme`, etc.) to overlay.
    pub fn sync_overlay_from_config(&self) {
        let ov_state = {
            let g = self.shared.lock().unwrap();
            let cfg = self.config.lock().unwrap();
            build_overlay_state(
                &cfg,
                g.calibration,
                &g.board,
                &g.solver_result,
                g.lottery_visible,
                g.paused,
                &g.ui_state.detected_mode,
                g.ui_state.conflict_message.is_some(),
            )
        };
        if let Ok(ov) = self.overlay.lock() {
            ov.update(ov_state);
        }
    }

    pub fn shutdown(&mut self) {
        self.stop_flag.store(true, Ordering::SeqCst);
        if let Some(handle) = self.join_handle.take() {
            let _ = handle.join();
        }
    }
}

impl Drop for CaptureWorker {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn emit_if_main_exists(app: &AppHandle, state: &UiSnowmanLiveState) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.emit("snowman:state", state);
    }
}

#[allow(clippy::too_many_arguments)]
fn capture_loop(
    app: AppHandle,
    paths: AppPaths,
    config: Arc<Mutex<AppConfig>>,
    solver: Arc<SnowmanSolver>,
    stats: Arc<Mutex<StatsStore>>,
    analytics: Arc<Mutex<BoardAnalyticsStore>>,
    overlay: Arc<Mutex<LotteryOverlay>>,
    shared: Arc<Mutex<LiveShared>>,
    stop_flag: Arc<AtomicBool>,
) {
    let finder = WindowFinder::new();
    let mut capture = ScreenCapture::new();
    let detector = GridDetector::default();
    let classifier = CellClassifier::new();
    let mut tracker = StateTracker::new(Arc::clone(&solver));

    let mut last_autodetect_attempt = Instant::now() - Duration::from_secs(10);
    let mut last_tick = Instant::now();
    let mut smoothed_fps = 0.0_f64;

    while !stop_flag.load(Ordering::SeqCst) {
        let cfg = config.lock().unwrap().clone();
        let (paused, reset_req, autodetect_req) = {
            let mut g = shared.lock().unwrap();
            let r = g.reset_pending;
            g.reset_pending = false;
            let a = g.autodetect_pending;
            g.autodetect_pending = false;
            (g.paused, r, a)
        };

        if reset_req {
            tracker.reset_card();
        }

        // Safe Manual Mode or Paused -> 0% CPU sleep
        if cfg.safe_manual_mode || paused {
            let changed = {
                let mut g = shared.lock().unwrap();
                let new_status = if cfg.safe_manual_mode {
                    "manual"
                } else {
                    "sleeping"
                };
                let diff = !g.capture_sleeping
                    || g.ui_state.cv_status != new_status
                    || g.lottery_visible;
                g.capture_sleeping = true;
                g.lottery_visible = false;
                g.ui_state.cv_status = new_status.to_string();
                g.ui_state.cv_fps = 0.0;
                diff
            };
            if changed {
                let (live_snap, ov_state) = {
                    let g = shared.lock().unwrap();
                    let ov = build_overlay_state(
                        &cfg,
                        g.calibration,
                        &g.board,
                        &g.solver_result,
                        false,
                        paused,
                        &g.ui_state.detected_mode,
                        false,
                    );
                    (g.ui_state.clone(), ov)
                };
                if let Ok(ov) = overlay.lock() {
                    ov.update(ov_state);
                }
                emit_if_main_exists(&app, &live_snap);
            }
            thread::sleep(Duration::from_millis(250));
            continue;
        }

        // Locate STALZONE / STALCRAFT window passively
        let game_win = finder.find_game_window();
        let game_visible = game_win
            .as_ref()
            .map(|gw| gw.has_valid_client_area())
            .unwrap_or(false);

        if cfg.sleep_when_game_closed && !game_visible && !autodetect_req {
            let changed = {
                let mut g = shared.lock().unwrap();
                let diff = !g.capture_sleeping
                    || g.ui_state.game_window_found
                    || g.lottery_visible
                    || g.ui_state.cv_status != "sleeping";
                g.capture_sleeping = true;
                g.lottery_visible = false;
                g.ui_state.game_window_found = false;
                g.ui_state.cv_status = "sleeping".to_string();
                g.ui_state.cv_fps = 0.0;
                diff
            };
            if changed {
                let (live_snap, ov_state) = {
                    let g = shared.lock().unwrap();
                    let ov = build_overlay_state(
                        &cfg,
                        g.calibration,
                        &g.board,
                        &g.solver_result,
                        false,
                        paused,
                        &g.ui_state.detected_mode,
                        false,
                    );
                    (g.ui_state.clone(), ov)
                };
                if let Ok(ov) = overlay.lock() {
                    ov.update(ov_state);
                }
                emit_if_main_exists(&app, &live_snap);
            }
            thread::sleep(Duration::from_millis(500));
            continue;
        }

        // Active frame interval based on capture_fps
        let target_period = Duration::from_secs_f64(1.0 / cfg.capture_fps.clamp(1.5, 12.0));
        let dt = last_tick.elapsed().as_secs_f64().max(0.001);
        last_tick = Instant::now();
        let inst_fps = (1.0 / dt).min(30.0);
        smoothed_fps = if smoothed_fps <= 0.1 {
            inst_fps
        } else {
            smoothed_fps * 0.75 + inst_fps * 0.25
        };

        // Resolve calibration (with relative window-move tracking)
        let mut cal_opt = {
            let mut g = shared.lock().unwrap();
            if let (Some(cal), Some(rel), Some(gw)) =
                (g.calibration, g.rel_window_offset, game_win.as_ref())
            {
                if gw.has_valid_client_area() {
                    let translated = translate_grid_calibration(&cal, rel, gw.client_rect, None);
                    g.calibration = Some(translated);
                }
            }
            g.calibration
        };

        // Periodic auto-detect if uncalibrated
        if cal_opt.is_none()
            && cfg.auto_detect_enabled
            && (autodetect_req || last_autodetect_attempt.elapsed() >= Duration::from_secs(2))
        {
            last_autodetect_attempt = Instant::now();
            let (rx, ry, rw, rh) = match &game_win {
                Some(gw) if gw.has_valid_client_area() => gw.client_rect,
                _ => capture.primary_monitor_geometry(),
            };
            if let Ok(img) = capture.grab_region(rx, ry, rw, rh) {
                // Never save a calibration taken from something that only looks like the board.
                let found = detector.detect_grid(&img, (rx, ry), None).filter(|found| {
                    let local = GridCalibration {
                        x: found.x - rx,
                        y: found.y - ry,
                        ..*found
                    };
                    let (infos, _) =
                        classifier.classify_board(&img, &compute_cell_rects(&local, 0, 0));
                    LotteryEvidence::measure(&img, &local, &infos).is_lottery()
                });
                if let Some(found) = found {
                    let rel = game_win
                        .as_ref()
                        .filter(|gw| gw.has_valid_client_area())
                        .map(|gw| compute_relative_grid_offset(&found, gw.client_rect));
                    cal_opt = Some(found);
                    let (_, _, sw, sh) = win32_overlay::get_primary_monitor_rect();
                    {
                        let mut c = config.lock().unwrap();
                        c.set_calibration(
                            sw,
                            sh,
                            OverlayGridRect {
                                x: found.x,
                                y: found.y,
                                w: found.w,
                                h: found.h,
                                gap_x_ratio: found.gap_x_ratio,
                                gap_y_ratio: found.gap_y_ratio,
                            },
                        );
                        let _ = save_config(&c, &paths.config_path);
                    }
                    let mut g = shared.lock().unwrap();
                    g.calibration = Some(found);
                    g.rel_window_offset = rel;
                    g.ui_state.calibrated = true;
                }
            }
        }

        let Some(cal) = cal_opt else {
            let mut g = shared.lock().unwrap();
            g.capture_sleeping = false;
            g.ui_state.game_window_found = game_visible;
            g.ui_state.calibrated = false;
            g.ui_state.cv_status = "uncalibrated".to_string();
            g.ui_state.cv_fps = smoothed_fps;
            drop(g);
            thread::sleep(target_period);
            continue;
        };

        // Capture tight ROI covering the 5x6 grid + mode tab strip above it
        let tab_margin = ((cal.h as f64) * 0.20).round() as i32;
        let pad = 12;
        let roi_x = cal.x - pad;
        let roi_y = cal.y - tab_margin.max(pad);
        let roi_w = cal.w + pad * 2;
        let roi_h = cal.h + tab_margin.max(pad) + pad;

        if let Ok(img) = capture.grab_region(roi_x, roi_y, roi_w, roi_h) {
            let rects = compute_cell_rects(&cal, roi_x, roi_y);
            let (infos, valid_count) = classifier.classify_board(&img, &rects);

            let local_cal = GridCalibration {
                x: cal.x - roi_x,
                y: cal.y - roi_y,
                w: cal.w,
                h: cal.h,
                gap_x_ratio: cal.gap_x_ratio,
                gap_y_ratio: cal.gap_y_ratio,
            };
            let evidence = LotteryEvidence::measure(&img, &local_cal, &infos);
            let update = tracker.process_live_frame(&infos, valid_count, &evidence);

            let effective_mode = match cfg.game_mode.as_str() {
                "snowman" => "snowman".to_string(),
                "turbovik" => "turbovik".to_string(),
                _ => update
                    .detected_game_mode
                    .clone()
                    .unwrap_or_else(|| "snowman".to_string()),
            };

            {
                let mut guard = shared.lock().unwrap();
                let g = &mut *guard;
                g.marked_by_hand = false;
                if g.board.is_complete() && !update.board.is_complete() {
                    // The next card: nothing on it belongs to the previous one.
                    g.move_trace.clear();
                    g.board = BoardState::new();
                }
                let known = g.move_trace.len();
                trace_moves(&mut g.move_trace, &g.board, &update.board, &g.solver_result);
                if let Some(clicks) = update.completed_card_clicks {
                    trim_to_clicks(&mut g.move_trace, known, clicks);
                }
            }

            // Persist completed card to StatsStore & BoardAnalyticsStore
            if let Some(clicks_used) = update.completed_card_clicks {
                if let Ok(mut st) = stats.lock() {
                    let _ = st.add_card(
                        clicks_used,
                        &effective_mode,
                        update.completed_card_duration_sec,
                        "live",
                    );
                }
                let yellows = update.board.yellow_indices();
                let reds = update.board.red_indices();
                let trace = {
                    let mut g = shared.lock().unwrap();
                    std::mem::take(&mut g.move_trace)
                };
                if yellows.len() == 4 {
                    if let Ok(mut an) = analytics.lock() {
                        let _ = an.add_board(
                            &yellows,
                            clicks_used,
                            &effective_mode,
                            Some(&reds),
                            update.full_reveal_detected,
                            trace,
                            0,
                            update.completed_card_duration_sec,
                            "live",
                            8.0,
                        );
                    }
                }
            }

            let solve_res = solver.solve(&update.board, true);
            let ui_solve = solve_to_ui_result(&solver, &update.board, &solve_res);
            let show_overlay = if cfg.auto_hide {
                update.lottery_visible
            } else {
                true
            };

            let (live_snap, ov_state, should_emit) = {
                let mut g = shared.lock().unwrap();
                let prev_visible = g.lottery_visible;
                let prev_status = g.ui_state.cv_status.clone();
                let prev_found = g.ui_state.game_window_found;

                g.capture_sleeping = false;
                g.lottery_visible = show_overlay;
                g.board = update.board.clone();
                g.solver_result = solve_res.clone();
                g.ui_state.board = ui_solve.cells.clone();
                g.ui_state.solve = ui_solve;
                g.ui_state.game_window_found = game_visible;
                g.ui_state.calibrated = true;
                g.ui_state.detected_mode = effective_mode.clone();
                g.ui_state.cv_fps = smoothed_fps;
                g.ui_state.cv_status = if update.conflict_warning {
                    "conflict".to_string()
                } else {
                    "active".to_string()
                };
                g.ui_state.conflict_message = if update.conflict_warning {
                    Some(
                        tr(
                            "Поле прочитано с ошибкой, проверяю ещё раз",
                            "The board was misread, checking again",
                            "Поле прочитано з помилкою, перевіряю ще раз",
                        )
                        .to_string(),
                    )
                } else {
                    None
                };

                let ov = build_overlay_state(
                    &cfg,
                    Some(cal),
                    &g.board,
                    &g.solver_result,
                    show_overlay,
                    paused,
                    &effective_mode,
                    update.conflict_warning,
                );
                let changed = update.board_changed
                    || prev_visible != show_overlay
                    || prev_status != g.ui_state.cv_status
                    || prev_found != game_visible;
                (g.ui_state.clone(), ov, changed)
            };

            if let Ok(ov) = overlay.lock() {
                ov.update(ov_state);
            }
            if should_emit {
                emit_if_main_exists(&app, &live_snap);
            }
        }

        let spent = last_tick.elapsed();
        if spent < target_period {
            thread::sleep(target_period - spent);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cells(marks: &[(usize, &str)]) -> BoardState {
        let mut ui = vec!["unknown".to_string(); NUM_CELLS];
        for (i, state) in marks {
            ui[*i] = state.to_string();
        }
        ui_cells_to_board(&ui)
    }

    #[test]
    fn test_moves_are_kept_in_the_order_they_were_opened() {
        let solver = SnowmanSolver::new(None, false);
        let boards = [
            cells(&[]),
            cells(&[(14, "blue")]),
            cells(&[(14, "blue"), (3, "yellow")]),
            cells(&[(14, "green"), (3, "yellow"), (4, "blue")]),
            // The player took one mark back.
            cells(&[(14, "green"), (4, "blue")]),
        ];
        let mut trace = Vec::new();
        for pair in boards.windows(2) {
            let advice = solver.solve(&pair[0], true);
            trace_moves(&mut trace, &pair[0], &pair[1], &advice);
            assert_eq!(trace.len(), pair[1].opened_count());
        }
        let seen: Vec<_> = trace.iter().map(|m| (m.step, m.cell, m.border.as_str())).collect();
        assert_eq!(seen, [(1, 14, "yellow"), (2, 4, "gray")]);
    }

    #[test]
    fn test_revealed_cells_are_not_counted_as_moves() {
        let solver = SnowmanSolver::new(None, false);
        let before = cells(&[(0, "yellow"), (7, "yellow"), (20, "yellow"), (2, "blue")]);
        let mut all: Vec<(usize, &str)> = (0..NUM_CELLS).map(|i| (i, "blue")).collect();
        for i in [0, 7, 20, 29] {
            all[i].1 = "yellow";
        }
        let after = cells(&all);
        let mut trace = Vec::new();
        let advice = solver.solve(&before, true);
        trace_moves(&mut trace, &BoardState::new(), &before, &advice);
        let known = trace.len();
        trace_moves(&mut trace, &before, &after, &advice);
        trim_to_clicks(&mut trace, known, 5);
        assert_eq!(trace.len(), 5);
        assert_eq!((trace[4].step, trace[4].cell), (5, 29));
    }
}

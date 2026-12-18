//! Parallel Monte Carlo simulator & benchmark comparing Snowman Lottery strategies (`rayon`).

use std::path::Path;
use std::time::Instant;

use rand::rngs::StdRng;
use rand::seq::SliceRandom;
use rand::{Rng, SeedableRng};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::models::{
    rc_to_idx, BoardState, CellObservation, Rarity, NUM_CELLS, NUM_HYPOTHESES, NUM_LEGENDARIES,
};
use crate::opening_book::OpeningBook;
use crate::solver::SnowmanSolver;
use crate::tables::tables;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StrategyReport {
    pub name: String,
    pub games: usize,
    pub mean_clicks: f64,
    pub median_clicks: f64,
    pub p90_clicks: f64,
    pub min_clicks: usize,
    pub max_clicks: usize,
    pub avg_move_ms: f64,
    pub clicks_list: Vec<usize>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BenchmarkResult {
    pub games: usize,
    pub seed: u64,
    pub elapsed_ms: f64,
    pub reports: Vec<StrategyReport>,
}

#[inline]
fn apply_click(board: &mut BoardState, cell_idx: usize, hyp_idx: usize) -> u8 {
    let code = tables().outcome_row(cell_idx)[hyp_idx];
    board.cells[cell_idx] = CellObservation::opened(
        if code >= 2 { Rarity::Yellow } else { Rarity::Gray },
        if (code & 1) != 0 { Rarity::Yellow } else { Rarity::Gray },
    );
    code
}

pub fn play_random(hyp_idx: usize, rng: &mut StdRng) -> (usize, f64) {
    let t0 = Instant::now();
    let tbl = tables();
    let mask = tbl.all_hypotheses[hyp_idx];
    let mut order: [usize; NUM_CELLS] = std::array::from_fn(|i| i);
    order.shuffle(rng);
    let mut found = 0usize;
    for (step_i, &c) in order.iter().enumerate() {
        if ((mask >> c) & 1) != 0 {
            found += 1;
            if found == NUM_LEGENDARIES {
                return (step_i + 1, t0.elapsed().as_secs_f64() * 1000.0);
            }
        }
    }
    (NUM_CELLS, t0.elapsed().as_secs_f64() * 1000.0)
}

fn marginals_from_active(active: &[u32]) -> [f64; NUM_CELLS] {
    let hyps = &tables().all_hypotheses;
    let mut counts = [0u32; NUM_CELLS];
    for &h in active {
        let mut m = hyps[h as usize];
        while m != 0 {
            counts[m.trailing_zeros() as usize] += 1;
            m &= m - 1;
        }
    }
    let inv = 1.0 / (active.len().max(1) as f64);
    let mut probs = [0.0f64; NUM_CELLS];
    for c in 0..NUM_CELLS {
        probs[c] = (counts[c] as f64) * inv;
    }
    probs
}

pub fn play_greedy_max_p(hyp_idx: usize) -> (usize, f64) {
    let t0 = Instant::now();
    let tbl = tables();
    let mut board = BoardState::new();
    let mut active: Vec<u32> = (0..NUM_HYPOTHESES as u32).collect();
    let mut clicks = 0usize;
    while !board.is_complete() {
        let probs = marginals_from_active(&active);
        let mut best_c = 0usize;
        let mut best_p = -1.0f64;
        for c in 0..NUM_CELLS {
            if !board.cells[c].opened && probs[c] > best_p {
                best_p = probs[c];
                best_c = c;
            }
        }
        let code = apply_click(&mut board, best_c, hyp_idx);
        let row = tbl.outcome_row(best_c);
        active.retain(|&h| row[h as usize] == code);
        clicks += 1;
    }
    (clicks, t0.elapsed().as_secs_f64() * 1000.0)
}

pub fn play_community_diamond(hyp_idx: usize) -> (usize, f64) {
    let t0 = Instant::now();
    let tbl = tables();
    let diamond_order = [
        rc_to_idx(1, 1),
        rc_to_idx(1, 4),
        rc_to_idx(3, 1),
        rc_to_idx(3, 4),
    ];
    let mut board = BoardState::new();
    let mut active: Vec<u32> = (0..NUM_HYPOTHESES as u32).collect();
    let mut clicks = 0usize;

    while !board.is_complete() {
        let probs = marginals_from_active(&active);
        let forced = (0..NUM_CELLS).find(|&c| !board.cells[c].opened && probs[c] >= 1.0 - 1e-9);
        let mv = if let Some(fc) = forced {
            fc
        } else {
            let mut best_c = 0usize;
            let mut best_p = -1.0f64;
            for c in 0..NUM_CELLS {
                if !board.cells[c].opened && probs[c] > best_p {
                    best_p = probs[c];
                    best_c = c;
                }
            }
            let diamond_next = diamond_order
                .iter()
                .copied()
                .find(|&c| !board.cells[c].opened && probs[c] > 0.0);
            if best_p >= 0.25 || diamond_next.is_none() {
                best_c
            } else {
                diamond_next.unwrap()
            }
        };
        let code = apply_click(&mut board, mv, hyp_idx);
        let row = tbl.outcome_row(mv);
        active.retain(|&h| row[h as usize] == code);
        clicks += 1;
    }
    (clicks, t0.elapsed().as_secs_f64() * 1000.0)
}

/// Replay a single hypothesis with `solver`, returning `(clicks_used, total_solve_ms)`.
pub fn play_optimal(hyp_idx: usize, solver: &SnowmanSolver, use_cache: bool) -> (usize, f64) {
    let mut board = BoardState::new();
    let mut clicks = 0usize;
    let mut total_ms = 0.0f64;
    while !board.is_complete() {
        let res = solver.solve(&board, use_cache);
        total_ms += res.solve_time_ms;
        let Some(mv) = res.best_move else {
            break;
        };
        apply_click(&mut board, mv.index, hyp_idx);
        clicks += 1;
    }
    (clicks, total_ms)
}

fn percentile_sorted(sorted: &[usize], pct: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    if sorted.len() == 1 {
        return sorted[0] as f64;
    }
    let pos = (pct / 100.0) * ((sorted.len() - 1) as f64);
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    let frac = pos - (lo as f64);
    (sorted[lo] as f64) * (1.0 - frac) + (sorted[hi] as f64) * frac
}

fn summarize(name: &str, clicks: Vec<usize>, total_ms: f64) -> StrategyReport {
    let mut s = clicks.clone();
    s.sort_unstable();
    let games = clicks.len();
    let total_moves: usize = clicks.iter().sum();
    let mean_clicks = if games > 0 {
        (total_moves as f64) / (games as f64)
    } else {
        0.0
    };
    let median_clicks = percentile_sorted(&s, 50.0);
    let p90_clicks = percentile_sorted(&s, 90.0);
    let min_clicks = *s.first().unwrap_or(&0);
    let max_clicks = *s.last().unwrap_or(&0);
    let avg_move_ms = total_ms / (total_moves.max(1) as f64);

    StrategyReport {
        name: name.to_string(),
        games,
        mean_clicks,
        median_clicks,
        p90_clicks,
        min_clicks,
        max_clicks,
        avg_move_ms,
        clicks_list: clicks,
    }
}

/// Run all 4 strategies in parallel (`rayon`) on the exact same `num_games` sampled lottery boards.
pub fn run_benchmark(
    num_games: usize,
    seed: u64,
    opening_book_path: Option<&Path>,
    use_opening_book: bool,
) -> Result<BenchmarkResult, String> {
    if num_games == 0 {
        return Err("num_games must be >= 1".to_string());
    }
    let book = if use_opening_book {
        opening_book_path
            .and_then(|p| OpeningBook::load_from_path(p).ok())
            .unwrap_or_default()
    } else {
        OpeningBook::empty()
    };
    Ok(run_benchmark_with_book(num_games, seed, &book, use_opening_book))
}

pub fn run_benchmark_with_book(
    num_games: usize,
    seed: u64,
    book: &OpeningBook,
    use_opening_book: bool,
) -> BenchmarkResult {
    let t0 = Instant::now();
    // Ensure global tables are initialized before parallel fan-out
    let _ = tables();

    let mut rng = StdRng::seed_from_u64(seed);
    let hyps: Vec<usize> = (0..num_games)
        .map(|_| rng.gen_range(0..NUM_HYPOTHESES))
        .collect();

    // 1. Random
    let random_res: Vec<(usize, f64)> = hyps
        .par_iter()
        .enumerate()
        .map(|(i, &h)| {
            let mut r = StdRng::seed_from_u64(seed.wrapping_add(1).wrapping_add((i as u64) * 31));
            play_random(h, &mut r)
        })
        .collect();

    // 2. Greedy Max-P
    let greedy_res: Vec<(usize, f64)> = hyps.par_iter().map(|&h| play_greedy_max_p(h)).collect();

    // 3. Community Diamond
    let diamond_res: Vec<(usize, f64)> = hyps
        .par_iter()
        .map(|&h| play_community_diamond(h))
        .collect();

    // 4. Optimal Solver (per-thread SnowmanSolver with shared book clone to avoid mutex contention)
    let opt_res: Vec<(usize, f64)> = hyps
        .par_iter()
        .map_init(
            || SnowmanSolver::with_book(book.clone(), use_opening_book),
            |solver, &h| play_optimal(h, solver, true),
        )
        .collect();

    let split = |v: Vec<(usize, f64)>| -> (Vec<usize>, f64) {
        let mut clicks = Vec::with_capacity(v.len());
        let mut ms = 0.0;
        for (c, t) in v {
            clicks.push(c);
            ms += t;
        }
        (clicks, ms)
    };

    let (rc, rms) = split(random_res);
    let (gc, gms) = split(greedy_res);
    let (dc, dms) = split(diamond_res);
    let (oc, oms) = split(opt_res);

    let reports = vec![
        summarize("Случайные клики", rc, rms),
        summarize("Наивный максимум %", gc, gms),
        summarize("Схема «Ромб» + %", dc, dms),
        summarize("Наш Optimal Solver (3-ply + Exact DP)", oc, oms),
    ];

    BenchmarkResult {
        games: num_games,
        seed,
        elapsed_ms: t0.elapsed().as_secs_f64() * 1000.0,
        reports,
    }
}

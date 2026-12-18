//! `snowman-core`: Pure-Rust Bayesian + Expectimax + Exact Bellman DP solver,
//! session statistics, board analytics, statistical pattern analyzer, and parallel benchmark
//! for the 5x6 Snowman / Turbovik x10 lottery.

pub mod analytics;
pub mod benchmark;
pub mod models;
pub mod opening_book;
pub mod patterns;
pub mod solver;
pub mod stats;
pub mod tables;

pub use analytics::{BoardAnalyticsRecord, BoardAnalyticsStore, MoveTrace};
pub use benchmark::{
    play_community_diamond, play_greedy_max_p, play_optimal, play_random, run_benchmark,
    run_benchmark_with_book, BenchmarkResult, StrategyReport,
};
pub use models::{
    idx_to_rc, orthogonal_neighbors, rc_to_idx, BoardState, CellObservation, GridCalibration,
    MoveCandidate, Rarity, SolverResult, COLS, DEFAULT_GAP_RATIO, NUM_CELLS, NUM_HYPOTHESES,
    NUM_LEGENDARIES, ROWS,
};
pub use opening_book::{OpeningBook, OpeningBookEntry};
pub use patterns::{
    analyze_boards, board_adj_pairs, board_mean_manhattan, build_empirical_prior_weights,
    evaluate_adaptive_prior_cv, yellows_to_hyp_index, AdaptiveCVReport, PatternAnalyzer,
    PatternReport, PatternTestResult,
};
pub use solver::{SnowmanSolver, SolverConfig};
pub use stats::{
    atomic_write_text, backup_corrupt_file, compute_detailed_stats, CardRecord, DetailedStats,
    StatsStore, StatsSummary, DIAMOND_BASELINE_CLICKS, OPTIMAL_SOLVER_BASELINE_CLICKS,
    RANDOM_BASELINE_CLICKS,
};
pub use tables::{tables, NullMoments, SolverTables, DEFAULT_VALUE_WEIGHTS};

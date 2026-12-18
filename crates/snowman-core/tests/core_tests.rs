use std::path::PathBuf;
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use snowman_core::{
    analyze_boards, build_empirical_prior_weights, compute_detailed_stats,
    evaluate_adaptive_prior_cv, play_optimal, rc_to_idx, run_benchmark_with_book, tables,
    yellows_to_hyp_index, BoardAnalyticsRecord, BoardAnalyticsStore, BoardState, CellObservation,
    MoveTrace, OpeningBook, Rarity, SnowmanSolver, SolverConfig, StatsStore, NUM_CELLS,
    NUM_HYPOTHESES, NUM_LEGENDARIES,
};

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .to_path_buf()
}

fn temp_dir_unique(tag: &str) -> PathBuf {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("stalzone_core_{tag}_{}_{nanos}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

#[test]
fn test_combinatorial_tables_27405() {
    let tbl = tables();
    assert_eq!(tbl.all_hypotheses.len(), NUM_HYPOTHESES);
    assert_eq!(tbl.all_hypotheses.len(), 27_405);
    assert_eq!(tbl.outcome_table.len(), NUM_CELLS * NUM_HYPOTHESES);
    assert_eq!(tbl.hyp_mask_to_index.len(), NUM_HYPOTHESES);
    assert_eq!(tbl.ortho_edges.len(), 49);

    // Every hypothesis must have popcount == 4
    for &mask in &tbl.all_hypotheses {
        assert_eq!(mask.count_ones(), NUM_LEGENDARIES as u32);
    }

    // Marginal yellow count for every cell must be exact C(29, 3) = 3654
    for c in 0..NUM_CELLS {
        let yellows = tbl.outcome_row(c).iter().filter(|&&v| v >= 2).count();
        assert_eq!(yellows, 3654, "cell {c} yellow count mismatch");
    }

    // All 4 symmetry maps are involutions
    for sym in &tbl.symmetry_maps {
        for i in 0..NUM_CELLS {
            assert_eq!(sym[sym[i]], i);
        }
    }

    // Exact null moments sanity
    let (mu_adj, _) = tbl.null_moments.adj_pairs;
    // E[adjacent pairs] = 49 * C(28,2) / C(30,4) = 49 * 378 / 27405 = 0.675862...
    assert!((mu_adj - (49.0 * 378.0 / 27405.0)).abs() < 1e-6);
}

#[test]
fn test_opening_book_depth0_to_3_all_4_symmetries_and_bom() {
    let book_path = repo_root().join("data").join("opening_book.json");
    assert!(book_path.exists(), "opening_book.json must exist at {}", book_path.display());

    let raw = std::fs::read_to_string(&book_path).unwrap();
    let with_bom = format!("\u{feff}{raw}");
    let book = OpeningBook::load_from_str(&with_bom).unwrap();
    assert!(book.len() >= 70, "Expected ~77 entries, got {}", book.len());
    assert_eq!(book.max_depth, 3);

    let solver = SnowmanSolver::with_book(book.clone(), true);

    // Depth 0
    let b0 = BoardState::new();
    let res0 = solver.solve(&b0, false);
    assert!(res0.consistent);
    assert_eq!(res0.solver_mode, "opening_book");
    assert_eq!(res0.num_hypotheses, 27_405);
    assert_eq!(res0.best_move.unwrap().index, 7);
    assert_eq!(res0.runner_up.unwrap().index, 10);

    // Depth 1..3 under all 4 symmetries
    let tbl = tables();
    let test_keys = ["7:0:0", "0:1:1|7:1:1", "19:0:1|20:1:1|22:1:0"];
    for key in test_keys {
        let expected_entry = book.entries.get(key).expect("key missing in book");
        for sym in &tbl.symmetry_maps {
            let mut board = BoardState::new();
            for part in key.split('|') {
                let mut it = part.split(':');
                let idx: usize = it.next().unwrap().parse().unwrap();
                let bg_y: u8 = it.next().unwrap().parse().unwrap();
                let bd_y: u8 = it.next().unwrap().parse().unwrap();
                let mapped = sym[idx];
                board.cells[mapped] = CellObservation::opened(
                    if bg_y == 1 { Rarity::Yellow } else { Rarity::Gray },
                    if bd_y == 1 { Rarity::Yellow } else { Rarity::Gray },
                );
            }
            let res = solver.solve(&board, false);
            assert!(res.consistent);
            assert_eq!(res.solver_mode, "opening_book", "key={key}");
            let bm = res.best_move.unwrap().index;
            assert!(!board.cells[bm].opened);
            // Must equal one of the symmetric images (or exact image if unique)
            assert_eq!(bm, sym[expected_entry.best_move], "symmetry mismatch on key={key}");
            assert!((res.expected_remaining_clicks - expected_entry.expected_clicks).abs() < 1e-6);
        }
    }
}

#[test]
fn test_opening_book_latency_and_exact_endgame_vs_lookahead() {
    let book_path = repo_root().join("data").join("opening_book.json");
    let solver = SnowmanSolver::new(Some(&book_path), true);

    // Warm up tables
    let _ = solver.solve(&BoardState::new(), false);

    // Depth 0 timing (uncached!)
    let t0 = Instant::now();
    for _ in 0..200 {
        let r = solver.solve(&BoardState::new(), false);
        assert_eq!(r.solver_mode, "opening_book");
    }
    let avg_d0_ms = (t0.elapsed().as_secs_f64() * 1000.0) / 200.0;
    println!("Depth-0 uncached opening book avg: {avg_d0_ms:.4} ms");

    // Depth 1 timing (uncached!)
    let mut b1 = BoardState::new();
    b1.cells[7] = CellObservation::opened(Rarity::Gray, Rarity::Yellow);
    let t1 = Instant::now();
    for _ in 0..100 {
        let r = solver.solve(&b1, false);
        assert_eq!(r.solver_mode, "opening_book");
    }
    let avg_d1_ms = (t1.elapsed().as_secs_f64() * 1000.0) / 100.0;
    println!("Depth-1 uncached opening book avg: {avg_d1_ms:.4} ms");
    #[cfg(not(debug_assertions))]
    {
        assert!(avg_d0_ms < 1.0, "Depth-0 book too slow: {avg_d0_ms:.4} ms");
        assert!(avg_d1_ms < 2.0, "Depth-1 book too slow: {avg_d1_ms:.4} ms");
    }

    // Exact endgame test (k_rem == 1): construct a board with 3 yellows found and a small hypothesis set
    let mut b_end = BoardState::new();
    // Place 3 yellows at (0,0)=0, (0,5)=5, (4,0)=24; 4th yellow is unknown, mark (3,5)=23 as gray/yellow -> neighbors are 17, 22, 29
    b_end.cells[0] = CellObservation::opened(Rarity::Yellow, Rarity::Gray);
    b_end.cells[5] = CellObservation::opened(Rarity::Yellow, Rarity::Gray);
    b_end.cells[24] = CellObservation::opened(Rarity::Yellow, Rarity::Gray);
    b_end.cells[23] = CellObservation::opened(Rarity::Gray, Rarity::Yellow);
    let r_end = solver.solve(&b_end, false);
    assert!(r_end.consistent);
    assert_eq!(r_end.remaining_legendaries, 1);
    assert_eq!(r_end.num_hypotheses, 3); // 17, 22, or 29
    assert_eq!(r_end.solver_mode, "exact_endgame");
    assert!(r_end.expected_remaining_clicks <= 2.0 + 1e-6);

    // Forced 100% move test (Turbovik real ground-truth board from screenshot!)
    let mut b_forced = BoardState::new();
    let gt = [
        [".", "G/R", ".", ".", ".", "."],
        ["Y/R", "R/Y", "R/Y", "Y/R", "R/Y", "."],
        [".", "G/R", ".", ".", "R/R", "."],
        [".", "G/G", ".", "G/G", "G/Y", "Y/Y"],
        [".", ".", ".", ".", "G/Y", "."],
    ];
    for (r, row) in gt.iter().enumerate() {
        for (c, &code) in row.iter().enumerate() {
            if code != "." {
                let bg = match code.as_bytes()[0] {
                    b'Y' => Rarity::Yellow,
                    b'R' => Rarity::Red,
                    _ => Rarity::Gray,
                };
                let bd = match code.as_bytes()[2] {
                    b'Y' => Rarity::Yellow,
                    b'R' => Rarity::Red,
                    _ => Rarity::Gray,
                };
                b_forced.set_cell(r, c, CellObservation::opened(bg, bd));
            }
        }
    }
    let r_f = solver.solve(&b_forced, false);
    assert!(r_f.consistent);
    assert_eq!(r_f.num_hypotheses, 1);
    assert_eq!(r_f.solver_mode, "forced");
    let bm = r_f.best_move.unwrap();
    assert_eq!((bm.row, bm.col), (4, 5));
    assert!((bm.prob_yellow - 1.0).abs() < 1e-9);
    assert!(bm.is_guaranteed);
}

#[test]
fn test_selective_3ply_and_inconsistent_and_complete_states() {
    let solver = SnowmanSolver::new(None, false);

    // Inconsistent: 5 yellows
    let mut b_inc = BoardState::new();
    for i in 0..5 {
        b_inc.cells[i] = CellObservation::opened(Rarity::Yellow, Rarity::Yellow);
    }
    let r_inc = solver.solve(&b_inc, false);
    assert!(!r_inc.consistent);
    assert_eq!(r_inc.solver_mode, "inconsistent");
    assert!(r_inc.best_move.is_none());

    // Complete: 4 yellows
    let mut b_comp = BoardState::new();
    for &i in &[0usize, 5, 24, 29] {
        b_comp.cells[i] = CellObservation::opened(Rarity::Yellow, Rarity::Gray);
    }
    let r_comp = solver.solve(&b_comp, false);
    assert!(r_comp.consistent);
    assert_eq!(r_comp.solver_mode, "complete");
    assert_eq!(r_comp.remaining_legendaries, 0);
    assert!(r_comp.best_move.is_none());

    // Midgame state hitting selective 3-ply (|S| <= 600 and > exact_limit)
    let mut b_mid = BoardState::new();
    b_mid.cells[7] = CellObservation::opened(Rarity::Yellow, Rarity::Gray);
    b_mid.cells[10] = CellObservation::opened(Rarity::Gray, Rarity::Yellow);
    b_mid.cells[19] = CellObservation::opened(Rarity::Gray, Rarity::Gray);
    let r_mid = solver.solve(&b_mid, false);
    assert!(r_mid.consistent);
    assert!(r_mid.num_hypotheses > 22 && r_mid.num_hypotheses <= 600);
    assert_eq!(r_mid.solver_mode, "lookahead_3ply");
    assert!(r_mid.best_move.is_some());

    // Compare against 2-ply config on same state
    let mut cfg2 = SolverConfig::default();
    cfg2.use_3ply_selective = false;
    let solver_2ply = SnowmanSolver::with_config(cfg2, None, false);
    let r_2 = solver_2ply.solve(&b_mid, false);
    assert_eq!(r_2.solver_mode, "lookahead_2ply");
    assert!(r_2.best_move.is_some());
}

#[test]
fn test_adaptive_empirical_prior_exact_and_2ply() {
    let solver = SnowmanSolver::new(None, false);
    let mut records = Vec::new();
    for _ in 0..40 {
        records.push(BoardAnalyticsRecord {
            timestamp: "2026-12-17 00:00:00".into(),
            mode: "snowman".into(),
            clicks_used: 10,
            coals_spent: 10,
            yellow_indices: vec![0, 1, 2, 3],
            red_indices: vec![],
            full_reveal_seen: false,
            move_history: vec![],
            solver_replay_clicks: 10,
            duration_sec: 15.0,
            source: "live".into(),
        });
    }
    let prior = build_empirical_prior_weights(&records, 20.0, true);
    assert_eq!(prior.len(), NUM_HYPOTHESES);
    let sum: f64 = prior.iter().sum();
    assert!((sum - 1.0).abs() < 1e-9);
    assert!(prior.iter().all(|&w| w > 0.0 && w.is_finite()));

    solver.set_prior_weights(Some(prior)).unwrap();
    assert!(solver.has_empirical_prior());

    // Empty board -> adaptive_2ply
    let r0 = solver.solve(&BoardState::new(), false);
    assert!(r0.consistent);
    assert_eq!(r0.solver_mode, "adaptive_2ply");
    // Top cells 0..3 should have significantly higher posterior than bottom cells
    assert!(r0.probs[0] > r0.probs[29] * 1.5);

    // Small endgame -> adaptive_exact (cell 23 has yellow border -> 4th yellow in {17, 22, 29}, m=3!)
    let mut b_end = BoardState::new();
    b_end.cells[0] = CellObservation::opened(Rarity::Yellow, Rarity::Yellow);
    b_end.cells[1] = CellObservation::opened(Rarity::Yellow, Rarity::Yellow);
    b_end.cells[2] = CellObservation::opened(Rarity::Yellow, Rarity::Yellow);
    b_end.cells[23] = CellObservation::opened(Rarity::Gray, Rarity::Yellow);
    let r_end = solver.solve(&b_end, false);
    assert!(r_end.consistent);
    assert_eq!(r_end.num_hypotheses, 3);
    assert_eq!(r_end.solver_mode, "adaptive_exact");
    assert!(r_end.best_move.is_some());
}

#[test]
fn test_v110_stats_and_analytics_bom_compat_and_csv() {
    let stats_src = repo_root().join("data").join("stats.json");
    let analytics_src = repo_root().join("data").join("board_analytics.json");

    // Copy real v1.1.0 files with UTF-8 BOM prepended into a temp dir and verify 100% load + roundtrip
    let tmp = temp_dir_unique("v110_compat");
    let stats_bom_path = tmp.join("stats_bom.json");
    let analytics_bom_path = tmp.join("board_analytics_bom.json");

    if stats_src.exists() {
        let raw_s = std::fs::read_to_string(&stats_src).unwrap();
        std::fs::write(&stats_bom_path, format!("\u{feff}{raw_s}")).unwrap();
        let store = StatsStore::open(&stats_bom_path);
        assert!(!store.records.is_empty());
        let summary = store.summarize(None);
        assert_eq!(summary.total_cards, store.records.len());
        assert!(summary.avg_clicks_per_card > 0.0);
    }

    if analytics_src.exists() {
        let raw_a = std::fs::read_to_string(&analytics_src).unwrap();
        std::fs::write(&analytics_bom_path, format!("\u{feff}{raw_a}")).unwrap();
        let mut astore = BoardAnalyticsStore::open(&analytics_bom_path);
        assert!(!astore.records.is_empty());
        assert!(astore.records.iter().all(|r| r.yellow_indices.len() == 4));

        // Verify CSV export + BOM
        let csv_path = tmp.join("export.csv");
        astore.export_csv(&csv_path).unwrap();
        let csv_text = std::fs::read_to_string(&csv_path).unwrap();
        assert!(csv_text.starts_with('\u{feff}'));
        assert!(csv_text.contains("timestamp,mode,clicks_used,coals_spent"));

        // Verify DetailedStats & PatternAnalyzer
        let sstore = StatsStore::open(&stats_bom_path);
        let det = compute_detailed_stats(&sstore.records, &astore.records, None);
        assert!(!det.clicks_histogram.is_empty());
        assert!(det.best_streak_le11 >= 1);
        assert!(det.cards_per_hour > 0.0);

        let report = analyze_boards(&astore.records);
        assert_eq!(report.num_boards, astore.records.len());
        assert_eq!(report.cell_counts.len(), NUM_CELLS);
        assert_eq!(report.cell_z_scores.len(), NUM_CELLS);
        assert_eq!(report.row_means.len(), 5);
        assert_eq!(report.col_means.len(), 6);
        assert!(!report.tests.is_empty());

        // Atomic write & reload
        let new_rec = astore
            .add_board(
                &[0, 5, 24, 29],
                11,
                "snowman",
                Some(&[1, 2]),
                true,
                vec![MoveTrace {
                    step: 1,
                    cell: 7,
                    bg: "gray".into(),
                    border: "gray".into(),
                    prob_before: 0.1333,
                    was_solver_best: true,
                }],
                11,
                18.4,
                "manual",
                0.0,
            )
            .unwrap()
            .unwrap();
        assert_eq!(new_rec.yellow_indices, vec![0, 5, 24, 29]);
        let reloaded = BoardAnalyticsStore::open(&analytics_bom_path);
        assert_eq!(reloaded.records.len(), astore.records.len());
    }

    let _ = std::fs::remove_dir_all(&tmp);
}

#[test]
fn test_pattern_analyzer_cv_and_hyp_index() {
    let h = yellows_to_hyp_index(&[0, 1, 2, 3]).unwrap();
    assert_eq!(h, 0);

    let solver = SnowmanSolver::new(None, false);
    let mut records = Vec::new();
    let layouts = [
        vec![0, 1, 6, 7],
        vec![0, 2, 6, 8],
        vec![1, 2, 7, 8],
        vec![0, 1, 2, 6],
        vec![0, 1, 7, 8],
        vec![1, 6, 7, 8],
        vec![0, 1, 2, 7],
        vec![0, 6, 7, 8],
    ];
    for y in layouts {
        let h_idx = yellows_to_hyp_index(&y).unwrap();
        let (replay_c, _) = play_optimal(h_idx, &solver, true);
        records.push(BoardAnalyticsRecord {
            timestamp: "2026-12-17 00:00:00".into(),
            mode: "snowman".into(),
            clicks_used: replay_c,
            coals_spent: replay_c,
            yellow_indices: y,
            red_indices: vec![],
            full_reveal_seen: false,
            move_history: vec![],
            solver_replay_clicks: replay_c,
            duration_sec: 12.0,
            source: "live".into(),
        });
    }

    let cv = evaluate_adaptive_prior_cv(&records, 20.0, 4, None);
    assert_eq!(cv.num_boards, 8);
    assert!(cv.uniform_mean_clicks > 4.0);
    assert!(cv.adaptive_mean_clicks > 4.0);
    assert_eq!(cv.adaptive_wins + cv.uniform_wins + cv.ties, 8);
}

#[test]
fn test_benchmark_300_games_holdout_accuracy_and_speed() {
    let book_path = repo_root().join("data").join("opening_book.json");
    let book = OpeningBook::load_from_path(&book_path).unwrap();

    // Run 300-game holdout in release mode, 40 games in debug mode to keep debug tests snappy
    #[cfg(not(debug_assertions))]
    let num_games = 300usize;
    #[cfg(debug_assertions)]
    let num_games = 40usize;

    let res = run_benchmark_with_book(num_games, 2026, &book, true);
    assert_eq!(res.reports.len(), 4);

    let rand_rep = &res.reports[0];
    let greedy_rep = &res.reports[1];
    let diamond_rep = &res.reports[2];
    let opt_rep = &res.reports[3];

    println!(
        "Benchmark ({num_games} games, wall {:.1} ms):\n  Random:  mean={:.3} ({:.3} ms/mv)\n  Greedy:  mean={:.3} ({:.3} ms/mv)\n  Diamond: mean={:.3} ({:.3} ms/mv)\n  Optimal: mean={:.3}, med={:.1}, p90={:.1}, min={}, max={}, avg_move_ms={:.4}",
        res.elapsed_ms,
        rand_rep.mean_clicks,
        rand_rep.avg_move_ms,
        greedy_rep.mean_clicks,
        greedy_rep.avg_move_ms,
        diamond_rep.mean_clicks,
        diamond_rep.avg_move_ms,
        opt_rep.mean_clicks,
        opt_rep.median_clicks,
        opt_rep.p90_clicks,
        opt_rep.min_clicks,
        opt_rep.max_clicks,
        opt_rep.avg_move_ms,
    );

    assert!(opt_rep.mean_clicks < diamond_rep.mean_clicks);
    assert!(opt_rep.mean_clicks < greedy_rep.mean_clicks);
    assert!(opt_rep.mean_clicks < rand_rep.mean_clicks);

    // Also measure single-threaded real-gameplay move latency on 60 games (zero rayon cache contention!)
    #[cfg(not(debug_assertions))]
    {
        let st_solver = SnowmanSolver::with_book(book.clone(), true);
        let mut st_moves = 0usize;
        let mut st_ms = 0.0f64;
        for h_idx in (0..60).map(|i| (i * 457) % NUM_HYPOTHESES) {
            let (c, ms) = play_optimal(h_idx, &st_solver, true);
            st_moves += c;
            st_ms += ms;
        }
        let st_avg_ms = st_ms / (st_moves as f64);
        println!(
            "Single-thread gameplay (60 games, {st_moves} moves): avg_move_ms={st_avg_ms:.4} ms/move"
        );
        assert!(
            opt_rep.mean_clicks < 11.50,
            "300-game holdout mean clicks {:.3} >= 11.50",
            opt_rep.mean_clicks
        );
        assert!(
            st_avg_ms < 3.0,
            "Single-thread release avg move time {:.4} ms >= 3.0 ms/move",
            st_avg_ms
        );
    }

    // Verify all public structs serialize cleanly to JSON for Tauri IPC
    let json_str = serde_json::to_string(&res).unwrap();
    assert!(json_str.contains("mean_clicks"));
    assert_eq!(rc_to_idx(1, 1), 7);
}

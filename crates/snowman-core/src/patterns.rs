//! Statistical pattern analyzer & empirical Bayesian prior builder for Snowman Lottery.

use std::collections::HashSet;

use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::analytics::BoardAnalyticsRecord;
use crate::models::{
    idx_to_rc, BoardState, CellObservation, Rarity, COLS, NUM_CELLS, NUM_HYPOTHESES,
    NUM_LEGENDARIES, ROWS,
};
use crate::opening_book::OpeningBook;
use crate::solver::SnowmanSolver;
use crate::tables::{is_corner, is_edge, is_interior, tables};

/// Complementary error function `erfc(x)` (Abramowitz & Stegun 7.1.26, max error < 1.5e-7).
fn erfc(x: f64) -> f64 {
    let ax = x.abs();
    let t = 1.0 / (1.0 + 0.3275911 * ax);
    let poly = t
        * (0.254829592
            + t * (-0.284496736
                + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))));
    let r = poly * (-ax * ax).exp();
    if x >= 0.0 {
        r
    } else {
        2.0 - r
    }
}

fn norm_sf_two_sided(z: f64) -> f64 {
    erfc(z.abs() / std::f64::consts::SQRT_2)
}

fn chi2_sf(chi2_stat: f64, df: usize) -> f64 {
    if df == 0 || chi2_stat <= 0.0 {
        return 1.0;
    }
    let k = df as f64;
    let z = ((chi2_stat / k).cbrt() - (1.0 - 2.0 / (9.0 * k))) / (2.0 / (9.0 * k)).sqrt();
    0.5 * erfc(z / std::f64::consts::SQRT_2)
}

/// Map 4 unique yellow indices to exact index in `all_hypotheses` (`0..27405`).
pub fn yellows_to_hyp_index(yellow_indices: &[usize]) -> Option<usize> {
    if yellow_indices.len() != NUM_LEGENDARIES {
        return None;
    }
    let mut mask = 0u32;
    for &c in yellow_indices {
        if c >= NUM_CELLS {
            return None;
        }
        mask |= 1u32 << c;
    }
    tables().hyp_mask_to_index.get(&mask).copied()
}

pub fn board_adj_pairs(yellow_indices: &[usize]) -> usize {
    let mut mask = 0u32;
    for &i in yellow_indices {
        if i < NUM_CELLS {
            mask |= 1u32 << i;
        }
    }
    tables()
        .ortho_edges
        .iter()
        .filter(|&&(u, v)| ((mask >> u) & 1) != 0 && ((mask >> v) & 1) != 0)
        .count()
}

pub fn board_mean_manhattan(yellow_indices: &[usize]) -> f64 {
    let mut total = 0usize;
    let mut pairs = 0usize;
    for i in 0..yellow_indices.len() {
        let (r1, c1) = idx_to_rc(yellow_indices[i]);
        for j in (i + 1)..yellow_indices.len() {
            let (r2, c2) = idx_to_rc(yellow_indices[j]);
            total += r1.abs_diff(r2) + c1.abs_diff(c2);
            pairs += 1;
        }
    }
    (total as f64) / (pairs.max(1) as f64)
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PatternTestResult {
    pub name: String,
    pub observed: f64,
    pub expected: f64,
    pub z_score: f64,
    pub p_value: f64,
    pub verdict: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PatternReport {
    pub num_boards: usize,
    pub full_reveal_boards: usize,
    pub cell_counts: Vec<usize>,
    pub cell_freqs: Vec<f64>,
    pub cell_z_scores: Vec<f64>,
    pub cell_chi2: f64,
    pub cell_chi2_p: f64,
    pub row_means: Vec<f64>,
    pub col_means: Vec<f64>,
    pub tests: Vec<PatternTestResult>,
    pub red_count_min: usize,
    pub red_count_max: usize,
    pub red_count_mean: f64,
    pub player_mean_clicks: f64,
    pub solver_replay_mean_clicks: f64,
    pub solver_follow_rate: f64,
    pub insights: Vec<String>,
    pub recommend_adaptive_prior: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AdaptiveCVReport {
    pub num_boards: usize,
    pub uniform_mean_clicks: f64,
    pub adaptive_mean_clicks: f64,
    pub delta_clicks: f64,
    pub adaptive_wins: usize,
    pub uniform_wins: usize,
    pub ties: usize,
    pub verdict: String,
}

pub struct PatternAnalyzer;

impl PatternAnalyzer {
    pub fn analyze(records: &[BoardAnalyticsRecord]) -> PatternReport {
        analyze_boards(records)
    }

    pub fn build_prior(
        records: &[BoardAnalyticsRecord],
        alpha: f64,
        include_adjacency: bool,
    ) -> Vec<f64> {
        build_empirical_prior_weights(records, alpha, include_adjacency)
    }

    pub fn cross_validate(
        records: &[BoardAnalyticsRecord],
        alpha: f64,
        folds: usize,
        opening_book: Option<&OpeningBook>,
    ) -> AdaptiveCVReport {
        evaluate_adaptive_prior_cv(records, alpha, folds, opening_book)
    }
}

/// Compute exact spatial, clustering, sequential, and solver efficiency analytics.
pub fn analyze_boards(records: &[BoardAnalyticsRecord]) -> PatternReport {
    let n = records.len();
    let p0 = (NUM_LEGENDARIES as f64) / (NUM_CELLS as f64);

    if n == 0 {
        return PatternReport {
            num_boards: 0,
            full_reveal_boards: 0,
            cell_counts: vec![0; NUM_CELLS],
            cell_freqs: vec![0.0; NUM_CELLS],
            cell_z_scores: vec![0.0; NUM_CELLS],
            cell_chi2: 0.0,
            cell_chi2_p: 1.0,
            row_means: vec![0.0; ROWS],
            col_means: vec![0.0; COLS],
            tests: Vec::new(),
            red_count_min: 0,
            red_count_max: 0,
            red_count_mean: 0.0,
            player_mean_clicks: 0.0,
            solver_replay_mean_clicks: 0.0,
            solver_follow_rate: 0.0,
            insights: vec![
                "Пока не собрано ни одной завершённой карточки. Закрой хотя бы 5–10 карт в игре (или импортируй скриншоты), чтобы увидеть тепловую карту и статистику закономерностей.".to_string(),
            ],
            recommend_adaptive_prior: false,
        };
    }

    let tbl = tables();
    let mut cell_counts = vec![0usize; NUM_CELLS];
    let mut adj_list = Vec::with_capacity(n);
    let mut dist_list = Vec::with_capacity(n);
    let mut corner_list = Vec::with_capacity(n);
    let mut edge_list = Vec::with_capacity(n);
    let mut interior_list = Vec::with_capacity(n);
    let mut repeat_list = Vec::with_capacity(n.saturating_sub(1));
    let mut red_counts = Vec::new();

    let mut row_totals = [0usize; ROWS];
    let mut col_totals = [0usize; COLS];
    let mut total_moves_tracked = 0usize;
    let mut total_moves_followed = 0usize;
    let mut replay_vals = Vec::new();

    let mut prev_y: Option<HashSet<usize>> = None;
    for rec in records {
        let y_set: HashSet<usize> = rec.yellow_indices.iter().copied().collect();
        for &idx in &rec.yellow_indices {
            if idx < NUM_CELLS {
                cell_counts[idx] += 1;
                let (r, c) = idx_to_rc(idx);
                row_totals[r] += 1;
                col_totals[c] += 1;
            }
        }
        adj_list.push(board_adj_pairs(&rec.yellow_indices) as f64);
        dist_list.push(board_mean_manhattan(&rec.yellow_indices));
        corner_list.push(
            rec.yellow_indices
                .iter()
                .filter(|&&i| is_corner(i))
                .count() as f64,
        );
        edge_list.push(rec.yellow_indices.iter().filter(|&&i| is_edge(i)).count() as f64);
        interior_list.push(
            rec.yellow_indices
                .iter()
                .filter(|&&i| is_interior(i))
                .count() as f64,
        );

        if let Some(ref py) = prev_y {
            repeat_list.push(y_set.intersection(py).count() as f64);
        }
        prev_y = Some(y_set);

        if rec.full_reveal_seen {
            red_counts.push(rec.red_indices.len());
        }
        if rec.solver_replay_clicks > 0 {
            replay_vals.push(rec.solver_replay_clicks);
        }
        for mv in &rec.move_history {
            total_moves_tracked += 1;
            if mv.was_solver_best {
                total_moves_followed += 1;
            }
        }
    }

    let nf = n as f64;
    let cell_freqs: Vec<f64> = cell_counts.iter().map(|&c| (c as f64) / nf).collect();
    let se_cell = (p0 * (1.0 - p0) / nf).sqrt();
    let cell_z: Vec<f64> = cell_freqs.iter().map(|&f| (f - p0) / se_cell).collect();

    let exp_cell = nf * p0;
    let raw_chi2: f64 = cell_counts
        .iter()
        .map(|&c| {
            let d = (c as f64) - exp_cell;
            (d * d) / exp_cell
        })
        .sum();
    let cell_chi2 = raw_chi2 * (((NUM_CELLS - 1) as f64) / ((NUM_CELLS - NUM_LEGENDARIES) as f64));
    let cell_chi2_p = chi2_sf(cell_chi2, NUM_CELLS - 1);

    let row_means: Vec<f64> = row_totals.iter().map(|&rt| (rt as f64) / nf).collect();
    let col_means: Vec<f64> = col_totals.iter().map(|&ct| (ct as f64) / nf).collect();

    let make_test = |name: &str,
                     values: &[f64],
                     (mu, sigma): (f64, f64),
                     pos_lbl: &str,
                     neg_lbl: &str|
     -> PatternTestResult {
        let obs = values.iter().sum::<f64>() / (values.len() as f64);
        let z = if sigma > 0.0 {
            (obs - mu) / (sigma / (values.len() as f64).sqrt())
        } else {
            0.0
        };
        let pv = norm_sf_two_sided(z);
        let verdict = if values.len() < 10 {
            "Мало карт (нужно ≥10)".to_string()
        } else if pv < 0.05 {
            format!("Значимо: {} (p={pv:.3})", if z > 0.0 { pos_lbl } else { neg_lbl })
        } else if pv < 0.15 {
            format!("Слабый тренд: {}", if z > 0.0 { pos_lbl } else { neg_lbl })
        } else {
            "В норме (равномерно)".to_string()
        };
        PatternTestResult {
            name: name.to_string(),
            observed: obs,
            expected: mu,
            z_score: z,
            p_value: pv,
            verdict,
        }
    };

    let has_adj_list: Vec<f64> = adj_list
        .iter()
        .map(|&a| if a > 0.0 { 1.0 } else { 0.0 })
        .collect();
    let m = tbl.null_moments;

    let mut tests = vec![
        make_test(
            "Смежные пары жёлтых / карта",
            &adj_list,
            m.adj_pairs,
            "кластеризация (липнут)",
            "отталкивание (разбегаются)",
        ),
        make_test(
            "Доля карт с касанием жёлтых",
            &has_adj_list,
            m.has_adj,
            "чаще рядом",
            "реже рядом",
        ),
        make_test(
            "Средняя дистанция между кейсами",
            &dist_list,
            m.mean_dist,
            "раскиданы шире",
            "сбиваются в кучу",
        ),
        make_test(
            "Кейсы в углах (4 клетки)",
            &corner_list,
            m.corners,
            "чаще в углах",
            "реже в углах",
        ),
        make_test(
            "Кейсы на краях (14 клеток)",
            &edge_list,
            m.edges,
            "чаще по краям",
            "реже по краям",
        ),
        make_test(
            "Кейсы в центре (12 клеток)",
            &interior_list,
            m.interior,
            "чаще в центре",
            "реже в центре",
        ),
    ];

    if !repeat_list.is_empty() {
        let obs_rep = repeat_list.iter().sum::<f64>() / (repeat_list.len() as f64);
        let mu_rep = 4.0 * 4.0 / 30.0;
        let var_rep = 4.0 * (4.0 / 30.0) * (26.0 / 30.0) * (26.0 / 29.0);
        let z_rep = (obs_rep - mu_rep) / (var_rep / (repeat_list.len() as f64)).sqrt();
        let p_rep = norm_sf_two_sided(z_rep);
        let v_rep = if repeat_list.len() < 10 {
            "Мало пар карт (нужно ≥10)".to_string()
        } else if p_rep < 0.05 {
            format!(
                "{} (p={p_rep:.3})",
                if z_rep > 0.0 {
                    "Повторяются чаще нормы"
                } else {
                    "Анти-повтор между картами"
                }
            )
        } else {
            "Независимые карты (норма)".to_string()
        };
        tests.push(PatternTestResult {
            name: "Повторы позиций подряд".to_string(),
            observed: obs_rep,
            expected: mu_rep,
            z_score: z_rep,
            p_value: p_rep,
            verdict: v_rep,
        });
    }

    let mut insights = Vec::new();
    if n < 15 {
        insights.push(format!(
            "Собрано {n} карт — для статистически надёжных выводов рекомендуется накопить 30+ карт (для тонких сдвигов по отдельным клеткам — 80+ карт)."
        ));
    } else {
        if cell_chi2_p < 0.05 {
            let mut order: Vec<usize> = (0..NUM_CELLS).collect();
            order.sort_by(|&a, &b| cell_z[b].total_cmp(&cell_z[a]));
            let hot_s = order
                .iter()
                .take(3)
                .map(|&i| format!("({},{}) {:.1}%", i / COLS + 1, i % COLS + 1, cell_freqs[i] * 100.0))
                .collect::<Vec<_>>()
                .join(", ");
            insights.push(format!(
                "Обнаружена статистическая неравномерность сетки (χ²={cell_chi2:.1}, p={cell_chi2_p:.3})! Самые частые клетки: {hot_s}."
            ));
        } else {
            insights.push(format!(
                "Распределение по 30 клеткам пока согласуется с честным равномерным ГСЧ (χ²={cell_chi2:.1}, p={cell_chi2_p:.2})."
            ));
        }
        for st in tests.iter().filter(|t| t.p_value < 0.05) {
            insights.push(format!(
                "{}: {:.2} vs норма {:.2} — {}.",
                st.name, st.observed, st.expected, st.verdict
            ));
        }
    }

    let (r_min, r_max, r_mean) = if !red_counts.is_empty() {
        let rmin = *red_counts.iter().min().unwrap_or(&0);
        let rmax = *red_counts.iter().max().unwrap_or(&0);
        let rmean =
            (red_counts.iter().sum::<usize>() as f64) / (red_counts.len() as f64);
        if red_counts.len() >= 5 && rmin == rmax {
            insights.push(format!(
                "Число красных предметов на полном раскрытии строго фиксировано: ровно {rmin} на карте."
            ));
        } else {
            insights.push(format!(
                "Красных предметов на карте ({} полных карт): от {rmin} до {rmax} (среднее {rmean:.1}).",
                red_counts.len()
            ));
        }
        (rmin, rmax, rmean)
    } else {
        (0, 0, 0.0)
    };

    let player_mean =
        records.iter().map(|r| r.clicks_used as f64).sum::<f64>() / nf;
    let replay_mean = if replay_vals.is_empty() {
        0.0
    } else {
        (replay_vals.iter().sum::<usize>() as f64) / (replay_vals.len() as f64)
    };
    let follow_rate = if total_moves_tracked > 0 {
        (total_moves_followed as f64) / (total_moves_tracked as f64)
    } else {
        0.0
    };

    if !replay_vals.is_empty() && player_mean > replay_mean + 0.3 {
        insights.push(format!(
            "На собранных картах ты тратил в среднем {player_mean:.2} ходов, а строгое следование солверу дало бы {replay_mean:.2} (потенциал экономии ещё {:.2} ходов/карта).",
            player_mean - replay_mean
        ));
    }

    let recommend_adaptive_prior = n >= 30
        && (cell_chi2_p < 0.05 || tests.iter().take(6).any(|t| t.p_value < 0.05));

    PatternReport {
        num_boards: n,
        full_reveal_boards: red_counts.len(),
        cell_counts,
        cell_freqs,
        cell_z_scores: cell_z,
        cell_chi2,
        cell_chi2_p,
        row_means,
        col_means,
        tests,
        red_count_min: r_min,
        red_count_max: r_max,
        red_count_mean: r_mean,
        player_mean_clicks: player_mean,
        solver_replay_mean_clicks: replay_mean,
        solver_follow_rate: follow_rate,
        insights,
        recommend_adaptive_prior,
    }
}

/// Build a smoothly shrunk empirical prior distribution over all 27,405 hypotheses.
pub fn build_empirical_prior_weights(
    records: &[BoardAnalyticsRecord],
    alpha: f64,
    include_adjacency: bool,
) -> Vec<f64> {
    if records.is_empty() {
        return vec![1.0 / (NUM_HYPOTHESES as f64); NUM_HYPOTHESES];
    }

    let tbl = tables();
    let n = records.len() as f64;
    let p0 = (NUM_LEGENDARIES as f64) / (NUM_CELLS as f64);
    let alpha = alpha.max(5.0);

    let mut counts = [0.0f64; NUM_CELLS];
    let mut adj_sum = 0.0f64;
    for rec in records {
        for &idx in &rec.yellow_indices {
            if idx < NUM_CELLS {
                counts[idx] += 1.0;
            }
        }
        if include_adjacency {
            adj_sum += board_adj_pairs(&rec.yellow_indices) as f64;
        }
    }

    let mut cell_log_w = [0.0f64; NUM_CELLS];
    for c in 0..NUM_CELLS {
        let smoothed_p = (counts[c] + alpha * p0) / (n + alpha);
        cell_log_w[c] = (smoothed_p / p0).clamp(0.25, 4.0).ln();
    }

    let adj_log_factor = if include_adjacency {
        let mu_adj = tbl.null_moments.adj_pairs.0;
        let smoothed_adj = (adj_sum + alpha * mu_adj) / (n + alpha);
        (smoothed_adj / mu_adj).clamp(0.5, 2.0).ln()
    } else {
        0.0
    };

    let mut log_weights = Vec::with_capacity(NUM_HYPOTHESES);
    let mut max_lw = f64::NEG_INFINITY;
    for (h, &mask) in tbl.all_hypotheses.iter().enumerate() {
        let mut m = mask;
        let mut lw = 0.0;
        while m != 0 {
            lw += cell_log_w[m.trailing_zeros() as usize];
            m &= m - 1;
        }
        if include_adjacency {
            lw += adj_log_factor * (tbl.hyp_adj_pairs[h] as f64);
        }
        if lw > max_lw {
            max_lw = lw;
        }
        log_weights.push(lw);
    }

    let mut weights = Vec::with_capacity(NUM_HYPOTHESES);
    let mut sum_w = 0.0;
    for lw in log_weights {
        let w = (lw - max_lw).exp();
        sum_w += w;
        weights.push(w);
    }
    let inv = 1.0 / sum_w;
    for w in &mut weights {
        *w *= inv;
    }
    weights
}

fn play_hyp_with_solver(solver: &SnowmanSolver, hyp_idx: usize) -> usize {
    let tbl = tables();
    let mut board = BoardState::new();
    let mut steps = 0usize;
    while !board.is_complete() {
        let res = solver.solve(&board, true);
        let Some(mv) = res.best_move else {
            break;
        };
        let code = tbl.outcome_row(mv.index)[hyp_idx];
        board.cells[mv.index] = CellObservation::opened(
            if code >= 2 { Rarity::Yellow } else { Rarity::Gray },
            if (code & 1) != 0 { Rarity::Yellow } else { Rarity::Gray },
        );
        steps += 1;
    }
    steps
}

/// K-fold out-of-sample cross-validation: Uniform Solver vs Adaptive Empirical Prior Solver.
pub fn evaluate_adaptive_prior_cv(
    records: &[BoardAnalyticsRecord],
    alpha: f64,
    folds: usize,
    opening_book: Option<&OpeningBook>,
) -> AdaptiveCVReport {
    let valid_pairs: Vec<(&BoardAnalyticsRecord, usize)> = records
        .iter()
        .filter_map(|r| yellows_to_hyp_index(&r.yellow_indices).map(|h| (r, h)))
        .collect();

    let n = valid_pairs.len();
    if n < 6 {
        return AdaptiveCVReport {
            num_boards: n,
            uniform_mean_clicks: 0.0,
            adaptive_mean_clicks: 0.0,
            delta_clicks: 0.0,
            adaptive_wins: 0,
            uniform_wins: 0,
            ties: 0,
            verdict: "Нужно минимум 6 собранных карт для кросс-валидации.".to_string(),
        };
    }

    let k_folds = folds.clamp(2, n);
    let uniform_solver = match opening_book {
        Some(book) => SnowmanSolver::with_book(book.clone(), true),
        None => SnowmanSolver::new(None, false),
    };

    let fold_results: Vec<(Vec<usize>, Vec<usize>, usize, usize, usize)> = (0..k_folds)
        .into_par_iter()
        .map(|fold| {
            let mut train_recs = Vec::with_capacity(n);
            let mut test_hyps = Vec::new();
            for (i, &(rec, h_idx)) in valid_pairs.iter().enumerate() {
                if i % k_folds == fold {
                    test_hyps.push(h_idx);
                } else {
                    train_recs.push(rec.clone());
                }
            }
            let prior_w = build_empirical_prior_weights(&train_recs, alpha, true);
            let adaptive_solver = SnowmanSolver::new(None, false);
            let _ = adaptive_solver.set_prior_weights(Some(prior_w));

            let mut u_clicks = Vec::with_capacity(test_hyps.len());
            let mut a_clicks = Vec::with_capacity(test_hyps.len());
            let mut a_wins = 0usize;
            let mut u_wins = 0usize;
            let mut ties = 0usize;

            for h_idx in test_hyps {
                let uc = play_hyp_with_solver(&uniform_solver, h_idx);
                let ac = play_hyp_with_solver(&adaptive_solver, h_idx);
                u_clicks.push(uc);
                a_clicks.push(ac);
                if ac < uc {
                    a_wins += 1;
                } else if uc < ac {
                    u_wins += 1;
                } else {
                    ties += 1;
                }
            }
            (u_clicks, a_clicks, a_wins, u_wins, ties)
        })
        .collect();

    let mut u_sum = 0usize;
    let mut a_sum = 0usize;
    let mut a_wins = 0usize;
    let mut u_wins = 0usize;
    let mut ties = 0usize;
    for (uc, ac, aw, uw, t) in fold_results {
        u_sum += uc.into_iter().sum::<usize>();
        a_sum += ac.into_iter().sum::<usize>();
        a_wins += aw;
        u_wins += uw;
        ties += t;
    }

    let u_mean = (u_sum as f64) / (n as f64);
    let a_mean = (a_sum as f64) / (n as f64);
    let delta = a_mean - u_mean;

    let verdict = if delta <= -0.15 && n >= 20 {
        format!(
            "Адаптивный приори ВЫГОДНЕЕ на {:.2} ходов/карта! Рекомендуется включить.",
            -delta
        )
    } else if delta < 0.0 {
        format!(
            "Лёгкий плюс ({:.2} ходов/карта), но выборка мала — собери больше карт для уверенности.",
            -delta
        )
    } else {
        format!("Равномерный солвер лучше или равен (Δ={delta:+.2}) — поле пока похоже на честный ГСЧ.")
    };

    AdaptiveCVReport {
        num_boards: n,
        uniform_mean_clicks: u_mean,
        adaptive_mean_clicks: a_mean,
        delta_clicks: delta,
        adaptive_wins: a_wins,
        uniform_wins: u_wins,
        ties,
        verdict,
    }
}

"""Statistical pattern analyzer & empirical Bayesian prior builder for Snowman Lottery.

Compares collected real game boards against the EXACT uniform null distribution
over all C(30, 4) = 27,405 boards (`ALL_HYPOTHESES`) to detect:
- Spatial hotspots / coldspots across the 5x6 grid (per-cell z-scores & Chi-square)
- Row / column biases and Corner vs Edge vs Interior biases
- Clustering vs anti-clustering (orthogonal adjacent yellow pairs & mean Manhattan distance)
- Back-to-back card position repeat bias (PRNG / anti-repeat check)
- Red item count distribution on full reveals
- Empirical prior weight construction + honest out-of-sample cross-validation!
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from solver.engine import ALL_HYPOTHESES, IS_YELLOW_TABLE, OUTCOME_TABLE
from solver.models import (
    COLS,
    NUM_CELLS,
    NUM_LEGENDARIES,
    ROWS,
    BoardState,
    CellObservation,
    Rarity,
    idx_to_rc,
)
from storage.analytics_store import BoardAnalyticsRecord

# Zone cell sets on 5x6 grid
CORNER_INDICES = frozenset({0, COLS - 1, (ROWS - 1) * COLS, NUM_CELLS - 1})
INTERIOR_INDICES = frozenset(
    r * COLS + c for r in range(1, ROWS - 1) for c in range(1, COLS - 1)
)
EDGE_INDICES = frozenset(range(NUM_CELLS)) - CORNER_INDICES - INTERIOR_INDICES

# All 49 undirected orthogonal edges on the 5x6 grid
ORTHO_EDGES: tuple[tuple[int, int], ...] = tuple(
    [(r * COLS + c, r * COLS + (c + 1)) for r in range(ROWS) for c in range(COLS - 1)]
    + [(r * COLS + c, (r + 1) * COLS + c) for r in range(ROWS - 1) for c in range(COLS)]
)


def _compute_exact_null_tables() -> tuple[np.ndarray, np.ndarray, dict[str, tuple[float, float]]]:
    """Precompute exact per-hypothesis adjacent pair counts, Manhattan distances, and null moments."""
    n_h = len(ALL_HYPOTHESES)
    # Orthogonal adjacent pairs per hypothesis (exact vector of length 27,405)
    adj_pairs = np.zeros(n_h, dtype=np.uint8)
    for u, v in ORTHO_EDGES:
        adj_pairs += IS_YELLOW_TABLE[u] & IS_YELLOW_TABLE[v]

    # Exact coordinates (4 cells per hypothesis) for mean pairwise Manhattan distance
    # Compute vectorized from IS_YELLOW_TABLE
    h_idx_arr, c_idx_arr = np.nonzero(IS_YELLOW_TABLE.T)  # sorted by hypothesis
    cells_4 = c_idx_arr.reshape(n_h, NUM_LEGENDARIES)
    rows_4 = cells_4 // COLS
    cols_4 = cells_4 % COLS

    dist_sum = np.zeros(n_h, dtype=np.float32)
    for i in range(NUM_LEGENDARIES):
        for j in range(i + 1, NUM_LEGENDARIES):
            dist_sum += np.abs(rows_4[:, i] - rows_4[:, j]) + np.abs(cols_4[:, i] - cols_4[:, j])
    mean_dist = dist_sum / 6.0  # C(4, 2) = 6 pairs

    # Zone counts per hypothesis
    corner_cnt = IS_YELLOW_TABLE[list(CORNER_INDICES)].sum(axis=0).astype(np.float64)
    edge_cnt = IS_YELLOW_TABLE[list(EDGE_INDICES)].sum(axis=0).astype(np.float64)
    interior_cnt = IS_YELLOW_TABLE[list(INTERIOR_INDICES)].sum(axis=0).astype(np.float64)
    has_adj = (adj_pairs > 0).astype(np.float64)

    moments = {
        "adj_pairs": (float(adj_pairs.mean()), float(adj_pairs.std())),
        "has_adj": (float(has_adj.mean()), float(has_adj.std())),
        "mean_dist": (float(mean_dist.mean()), float(mean_dist.std())),
        "corners": (float(corner_cnt.mean()), float(corner_cnt.std())),
        "edges": (float(edge_cnt.mean()), float(edge_cnt.std())),
        "interior": (float(interior_cnt.mean()), float(interior_cnt.std())),
    }
    return adj_pairs, mean_dist, moments


HYP_ADJ_PAIRS, HYP_MEAN_DIST, NULL_MOMENTS = _compute_exact_null_tables()
# Fast bitmask -> hypothesis index lookup for exact replay/lookup
HYP_MASK_TO_INDEX: dict[int, int] = {int(mask): idx for idx, mask in enumerate(ALL_HYPOTHESES)}


def yellows_to_hyp_index(yellow_indices: list[int]) -> int | None:
    """Map 4 unique yellow indices to exact index in ALL_HYPOTHESES."""
    if len(yellow_indices) != NUM_LEGENDARIES:
        return None
    mask = 0
    for c in yellow_indices:
        mask |= 1 << int(c)
    return HYP_MASK_TO_INDEX.get(mask)


def board_adj_pairs(yellow_indices: list[int]) -> int:
    y_set = set(yellow_indices)
    return sum(1 for u, v in ORTHO_EDGES if u in y_set and v in y_set)


def board_mean_manhattan(yellow_indices: list[int]) -> float:
    coords = [idx_to_rc(i) for i in yellow_indices]
    total = 0
    pairs = 0
    for i in range(len(coords)):
        for j in range(i + 1, len(coords)):
            total += abs(coords[i][0] - coords[j][0]) + abs(coords[i][1] - coords[j][1])
            pairs += 1
    return total / max(1, pairs)


def _norm_sf_two_sided(z: float) -> float:
    """Two-sided p-value from standard normal z-score using math.erfc."""
    return float(math.erfc(abs(z) / math.sqrt(2.0)))


def _chi2_sf(chi2_stat: float, df: int) -> float:
    """Accurate upper-tail Chi-square p-value via Wilson-Hilferty cube-root approximation."""
    if df <= 0 or chi2_stat <= 0.0:
        return 1.0
    k = float(df)
    z = ((chi2_stat / k) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * k))) / math.sqrt(2.0 / (9.0 * k))
    # One-sided upper tail P(Z > z)
    return 0.5 * math.erfc(z / math.sqrt(2.0))


@dataclass
class PatternTestResult:
    """One statistical hypothesis test vs the exact uniform null."""

    name: str
    observed: float
    expected: float
    z_score: float
    p_value: float
    verdict: str  # Short human-readable Russian summary


@dataclass
class PatternReport:
    """Full statistical report across all collected lottery boards."""

    num_boards: int
    full_reveal_boards: int
    cell_counts: list[int]  # length 30
    cell_freqs: list[float]  # length 30 (0.0 .. 1.0)
    cell_z_scores: list[float]  # length 30
    cell_chi2: float
    cell_chi2_p: float
    row_means: list[float]  # length 5 (uniform = 0.80)
    col_means: list[float]  # length 6 (uniform = 0.667)
    tests: list[PatternTestResult]
    red_count_min: int
    red_count_max: int
    red_count_mean: float
    player_mean_clicks: float
    solver_replay_mean_clicks: float
    solver_follow_rate: float  # % of tracked moves matching solver #1
    insights: list[str]
    recommend_adaptive_prior: bool


@dataclass
class AdaptiveCVReport:
    """Honest out-of-sample cross-validation comparing Uniform vs Adaptive Prior Solver."""

    num_boards: int
    uniform_mean_clicks: float
    adaptive_mean_clicks: float
    delta_clicks: float  # negative means Adaptive saved clicks!
    adaptive_wins: int
    uniform_wins: int
    ties: int
    verdict: str


def analyze_boards(records: list[BoardAnalyticsRecord]) -> PatternReport:
    """Compute exact spatial, clustering, sequential, and solver efficiency analytics."""
    n = len(records)
    cell_counts = [0] * NUM_CELLS
    p0 = NUM_LEGENDARIES / NUM_CELLS  # 4/30 = 0.13333...

    if n == 0:
        return PatternReport(
            num_boards=0,
            full_reveal_boards=0,
            cell_counts=cell_counts,
            cell_freqs=[0.0] * NUM_CELLS,
            cell_z_scores=[0.0] * NUM_CELLS,
            cell_chi2=0.0,
            cell_chi2_p=1.0,
            row_means=[0.0] * ROWS,
            col_means=[0.0] * COLS,
            tests=[],
            red_count_min=0,
            red_count_max=0,
            red_count_mean=0.0,
            player_mean_clicks=0.0,
            solver_replay_mean_clicks=0.0,
            solver_follow_rate=0.0,
            insights=[
                "Пока не собрано ни одной завершённой карточки. Закрой хотя бы 5–10 карт в игре "
                "(или импортируй скриншоты), чтобы увидеть тепловую карту и статистику закономерностей."
            ],
            recommend_adaptive_prior=False,
        )

    adj_list: list[int] = []
    dist_list: list[float] = []
    corner_list: list[int] = []
    edge_list: list[int] = []
    interior_list: list[int] = []
    repeat_list: list[int] = []
    red_counts: list[int] = []

    row_totals = [0] * ROWS
    col_totals = [0] * COLS

    total_moves_tracked = 0
    total_moves_followed = 0
    replay_vals: list[int] = []

    prev_y_set: set[int] | None = None
    for rec in records:
        y_set = set(rec.yellow_indices)
        for idx in rec.yellow_indices:
            cell_counts[idx] += 1
            r, c = idx_to_rc(idx)
            row_totals[r] += 1
            col_totals[c] += 1

        adj_list.append(board_adj_pairs(rec.yellow_indices))
        dist_list.append(board_mean_manhattan(rec.yellow_indices))
        corner_list.append(sum(1 for i in rec.yellow_indices if i in CORNER_INDICES))
        edge_list.append(sum(1 for i in rec.yellow_indices if i in EDGE_INDICES))
        interior_list.append(sum(1 for i in rec.yellow_indices if i in INTERIOR_INDICES))

        if prev_y_set is not None:
            repeat_list.append(len(y_set & prev_y_set))
        prev_y_set = y_set

        if rec.full_reveal_seen:
            red_counts.append(len(rec.red_indices))

        if rec.solver_replay_clicks > 0:
            replay_vals.append(rec.solver_replay_clicks)

        for mv in rec.move_history:
            total_moves_tracked += 1
            if mv.was_solver_best:
                total_moves_followed += 1

    cell_freqs = [c / n for c in cell_counts]
    se_cell = math.sqrt(p0 * (1.0 - p0) / n)
    cell_z = [(f - p0) / se_cell for f in cell_freqs]

    # Goodness-of-fit Chi-square across 30 cells (adjusted for fixed sum=4/board via exact variance scale)
    # Note: because each board draws 4 cells without replacement, Var(count_i) = n * p0 * (1 - p0),
    # and the multinomial-hypergeometric corrected Pearson statistic is ((N_cells - 1) / (N_cells - 4)) * sum((O-E)^2 / E)
    exp_cell = n * p0
    raw_chi2 = sum(((c - exp_cell) ** 2) / exp_cell for c in cell_counts)
    cell_chi2 = raw_chi2 * ((NUM_CELLS - 1.0) / (NUM_CELLS - NUM_LEGENDARIES))
    cell_chi2_p = _chi2_sf(cell_chi2, NUM_CELLS - 1)

    row_means = [rt / n for rt in row_totals]
    col_means = [ct / n for ct in col_totals]

    def _make_test(name: str, values: list[float] | list[int], moment_key: str, pos_lbl: str, neg_lbl: str) -> PatternTestResult:
        obs = sum(values) / len(values)
        mu, sigma = NULL_MOMENTS[moment_key]
        z = (obs - mu) / (sigma / math.sqrt(len(values))) if sigma > 0 else 0.0
        pv = _norm_sf_two_sided(z)
        if len(values) < 10:
            verdict = "Мало карт (нужно ≥10)"
        elif pv < 0.05:
            verdict = f"⚠ Значимо: {pos_lbl if z > 0 else neg_lbl} (p={pv:.3f})"
        elif pv < 0.15:
            verdict = f"Слабый тренд: {pos_lbl if z > 0 else neg_lbl}"
        else:
            verdict = "В норме (равномерно)"
        return PatternTestResult(name=name, observed=obs, expected=mu, z_score=z, p_value=pv, verdict=verdict)

    tests: list[PatternTestResult] = [
        _make_test("Смежные пары жёлтых / карта", adj_list, "adj_pairs", "кластеризация (липнут)", "отталкивание (разбегаются)"),
        _make_test("Доля карт с касанием жёлтых", [1.0 if a > 0 else 0.0 for a in adj_list], "has_adj", "чаще рядом", "реже рядом"),
        _make_test("Средняя дистанция между кейсами", dist_list, "mean_dist", "раскиданы шире", "сбиваются в кучу"),
        _make_test("Кейсы в углах (4 клетки)", corner_list, "corners", "чаще в углах", "реже в углах"),
        _make_test("Кейсы на краях (14 клеток)", edge_list, "edges", "чаще по краям", "реже по краям"),
        _make_test("Кейсы в центре (12 клеток)", interior_list, "interior", "чаще в центре", "реже в центре"),
    ]

    # Sequential back-to-back repeat test (Hypergeometric(30, 4, 4))
    if len(repeat_list) >= 1:
        obs_rep = sum(repeat_list) / len(repeat_list)
        mu_rep = 4.0 * 4.0 / 30.0  # 0.5333
        # Exact Hypergeometric variance: 4 * (4/30) * (26/30) * (26/29) = 0.41418
        var_rep = 4.0 * (4.0 / 30.0) * (26.0 / 30.0) * (26.0 / 29.0)
        z_rep = (obs_rep - mu_rep) / math.sqrt(var_rep / len(repeat_list))
        p_rep = _norm_sf_two_sided(z_rep)
        if len(repeat_list) < 10:
            v_rep = "Мало пар карт (нужно ≥10)"
        elif p_rep < 0.05:
            v_rep = f"⚠ {'Повторяются чаще нормы' if z_rep > 0 else 'Анти-повтор между картами'} (p={p_rep:.3f})"
        else:
            v_rep = "Независимые карты (норма)"
        tests.append(
            PatternTestResult(
                name="Повторы позиций подряд",
                observed=obs_rep,
                expected=mu_rep,
                z_score=z_rep,
                p_value=p_rep,
                verdict=v_rep,
            )
        )

    # Human-readable insights
    insights: list[str] = []
    if n < 15:
        insights.append(
            f"Собрано {n} карт — для статистически надёжных выводов рекомендуется накопить 30+ карт "
            f"(для тонких сдвигов по отдельным клеткам — 80+ карт)."
        )
    else:
        if cell_chi2_p < 0.05:
            hot = sorted(range(NUM_CELLS), key=lambda i: cell_z[i], reverse=True)[:3]
            hot_s = ", ".join(f"({i//COLS+1},{i%COLS+1}) {cell_freqs[i]*100:.1f}%" for i in hot)
            insights.append(
                f"⚠ Обнаружена статистическая неравномерность сетки (χ²={cell_chi2:.1f}, p={cell_chi2_p:.3f})! "
                f"Самые частые клетки: {hot_s}."
            )
        else:
            insights.append(
                f"Распределение по 30 клеткам пока согласуется с честным равномерным ГСЧ "
                f"(χ²={cell_chi2:.1f}, p={cell_chi2_p:.2f})."
            )

        sig_tests = [t for t in tests if t.p_value < 0.05]
        for st in sig_tests:
            insights.append(f"{st.name}: {st.observed:.2f} vs норма {st.expected:.2f} — {st.verdict}.")

    if red_counts:
        r_min, r_max, r_mean = min(red_counts), max(red_counts), sum(red_counts) / len(red_counts)
        if len(red_counts) >= 5 and r_min == r_max:
            insights.append(f"Число красных предметов на полном раскрытии строго фиксировано: ровно {r_min} на карте.")
        else:
            insights.append(f"Красных предметов на карте ({len(red_counts)} полных карт): от {r_min} до {r_max} (среднее {r_mean:.1f}).")
    else:
        r_min, r_max, r_mean = 0, 0, 0.0

    player_mean = sum(r.clicks_used for r in records) / n
    replay_mean = (sum(replay_vals) / len(replay_vals)) if replay_vals else 0.0
    follow_rate = (total_moves_followed / total_moves_tracked) if total_moves_tracked > 0 else 0.0

    if replay_vals and player_mean > replay_mean + 0.3:
        insights.append(
            f"На собранных картах ты тратил в среднем {player_mean:.2f} ходов, а строгое следование солверу "
            f"дало бы {replay_mean:.2f} (потенциал экономии ещё {player_mean - replay_mean:.2f} ходов/карта)."
        )

    recommend_adaptive = bool(n >= 30 and (cell_chi2_p < 0.05 or any(t.p_value < 0.05 for t in tests[:6])))

    return PatternReport(
        num_boards=n,
        full_reveal_boards=len(red_counts),
        cell_counts=cell_counts,
        cell_freqs=cell_freqs,
        cell_z_scores=cell_z,
        cell_chi2=cell_chi2,
        cell_chi2_p=cell_chi2_p,
        row_means=row_means,
        col_means=col_means,
        tests=tests,
        red_count_min=r_min,
        red_count_max=r_max,
        red_count_mean=r_mean,
        player_mean_clicks=player_mean,
        solver_replay_mean_clicks=replay_mean,
        solver_follow_rate=follow_rate,
        insights=insights,
        recommend_adaptive_prior=recommend_adaptive,
    )


def build_empirical_prior_weights(
    records: list[BoardAnalyticsRecord],
    alpha: float = 30.0,
    include_adjacency: bool = True,
) -> np.ndarray:
    """Build a smoothly shrunk empirical prior distribution over all 27,405 hypotheses.

    - `alpha`: Dirichlet/Laplace pseudo-count toward uniform (larger = more conservative).
    - Guarantees strictly positive normalized float64 weights summing to 1.0.
    """
    n_h = len(ALL_HYPOTHESES)
    if not records:
        return np.full(n_h, 1.0 / n_h, dtype=np.float64)

    n = float(len(records))
    p0 = NUM_LEGENDARIES / NUM_CELLS
    alpha = max(5.0, float(alpha))

    counts = np.zeros(NUM_CELLS, dtype=np.float64)
    adj_sum = 0.0
    for rec in records:
        for idx in rec.yellow_indices:
            counts[idx] += 1.0
        if include_adjacency:
            adj_sum += board_adj_pairs(rec.yellow_indices)

    # Smoothed per-cell relative probability ratios (mean ~ 1.0)
    smoothed_p = (counts + alpha * p0) / (n + alpha)
    cell_log_w = np.log(np.clip(smoothed_p / p0, 0.25, 4.0))

    # Sum log-weights of the 4 cells in each of the 27,405 hypotheses (fast matrix-vector product!)
    log_weights = cell_log_w @ IS_YELLOW_TABLE.astype(np.float64)

    if include_adjacency:
        mu_adj = NULL_MOMENTS["adj_pairs"][0]
        smoothed_adj = (adj_sum + alpha * mu_adj) / (n + alpha)
        adj_ratio = max(0.5, min(2.0, smoothed_adj / mu_adj))
        log_weights += math.log(adj_ratio) * HYP_ADJ_PAIRS.astype(np.float64)

    # Numerically stable softmax / normalization
    log_weights -= float(np.max(log_weights))
    weights = np.exp(log_weights)
    weights /= float(weights.sum())
    return weights


def evaluate_adaptive_prior_cv(
    records: list[BoardAnalyticsRecord],
    alpha: float = 30.0,
    folds: int = 5,
    progress_cb=None,
) -> AdaptiveCVReport:
    """K-fold out-of-sample cross-validation: Uniform Solver vs Adaptive Empirical Prior Solver."""
    from solver.engine import SnowmanSolver

    valid_pairs: list[tuple[BoardAnalyticsRecord, int]] = []
    for rec in records:
        h_idx = yellows_to_hyp_index(rec.yellow_indices)
        if h_idx is not None:
            valid_pairs.append((rec, h_idx))

    n = len(valid_pairs)
    if n < 6:
        return AdaptiveCVReport(
            num_boards=n,
            uniform_mean_clicks=0.0,
            adaptive_mean_clicks=0.0,
            delta_clicks=0.0,
            adaptive_wins=0,
            uniform_wins=0,
            ties=0,
            verdict="Нужно минимум 6 собранных карт для кросс-валидации.",
        )

    k_folds = min(max(2, folds), n)
    uniform_solver = SnowmanSolver(use_opening_book=True)

    u_clicks_all: list[int] = []
    a_clicks_all: list[int] = []
    a_wins = 0
    u_wins = 0
    ties = 0
    done = 0

    def _play_one(solver_inst: SnowmanSolver, hyp_idx: int) -> int:
        b = BoardState()
        steps = 0
        while not b.is_complete:
            res = solver_inst.solve(b, use_cache=True)
            assert res.best_move is not None
            c = res.best_move.index
            code = int(OUTCOME_TABLE[c, hyp_idx])
            b.cells[c] = CellObservation(
                opened=True,
                bg=Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                border=Rarity.YELLOW if (code & 1) else Rarity.GRAY,
            )
            steps += 1
        return steps

    for fold in range(k_folds):
        test_items = [valid_pairs[i] for i in range(n) if i % k_folds == fold]
        train_recs = [valid_pairs[i][0] for i in range(n) if i % k_folds != fold]
        prior_w = build_empirical_prior_weights(train_recs, alpha=alpha)
        adaptive_solver = SnowmanSolver(use_opening_book=False, prior_weights=prior_w)

        for _, hyp_idx in test_items:
            uc = _play_one(uniform_solver, hyp_idx)
            ac = _play_one(adaptive_solver, hyp_idx)
            u_clicks_all.append(uc)
            a_clicks_all.append(ac)
            if ac < uc:
                a_wins += 1
            elif uc < ac:
                u_wins += 1
            else:
                ties += 1
            done += 1
            if progress_cb:
                progress_cb(done, n)

    u_mean = sum(u_clicks_all) / n
    a_mean = sum(a_clicks_all) / n
    delta = a_mean - u_mean
    if delta <= -0.15 and n >= 20:
        verdict = f"✓ Адаптивный приори ВЫГОДНЕЕ на {-delta:.2f} ходов/карта! Рекомендуется включить."
    elif delta < 0:
        verdict = f"Лёгкий плюс ({-delta:.2f} ходов/карта), но выборка мала — собери больше карт для уверенности."
    else:
        verdict = f"Равномерный солвер лучше или равен (Δ={delta:+.2f}) — поле пока похоже на честный ГСЧ."

    return AdaptiveCVReport(
        num_boards=n,
        uniform_mean_clicks=u_mean,
        adaptive_mean_clicks=a_mean,
        delta_clicks=delta,
        adaptive_wins=a_wins,
        uniform_wins=u_wins,
        ties=ties,
        verdict=verdict,
    )

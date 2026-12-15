"""Monte Carlo simulator & benchmark comparing Snowman Lottery strategies.

Strategies compared:
1. Random: uniform random unopened cell.
2. Greedy Max-P: always opens the unopened cell with highest exact marginal P(Yellow).
3. Community Diamond: opens (2,2) -> (2,5) -> (4,2) -> (4,5) [0-indexed: (1,1),(1,4),(3,1),(3,4)],
   chasing adjacent yellows when a yellow border appears, else greedy highest-P.
4. Optimal Solver (Ours): exact Bayesian 27,405 belief filter + 2-ply Expectimax +
   Exact Bellman Endgame DP + Opening Book.
"""

from __future__ import annotations

import argparse
import random
import statistics
import time
from dataclasses import dataclass

import numpy as np

from solver.engine import ALL_HYPOTHESES, ALL_INDICES, IS_YELLOW_TABLE, OUTCOME_TABLE, SnowmanSolver
from solver.models import (
    NUM_CELLS,
    NUM_LEGENDARIES,
    BoardState,
    CellObservation,
    Rarity,
    rc_to_idx,
)


@dataclass
class StrategyReport:
    name: str
    games: int
    mean_clicks: float
    median_clicks: float
    p90_clicks: float
    min_clicks: int
    max_clicks: int
    avg_move_ms: float
    clicks_list: list[int]


def _apply_click(board: BoardState, cell_idx: int, hyp_idx: int) -> int:
    code = int(OUTCOME_TABLE[cell_idx, hyp_idx])
    board.cells[cell_idx] = CellObservation(
        opened=True,
        bg=Rarity.YELLOW if code >= 2 else Rarity.GRAY,
        border=Rarity.YELLOW if (code & 1) else Rarity.GRAY,
    )
    return code


def play_random(hyp_idx: int, rng: random.Random) -> tuple[int, float]:
    t0 = time.perf_counter()
    order = list(range(NUM_CELLS))
    rng.shuffle(order)
    found = 0
    for step, c in enumerate(order, start=1):
        if IS_YELLOW_TABLE[c, hyp_idx]:
            found += 1
            if found == NUM_LEGENDARIES:
                return step, (time.perf_counter() - t0) * 1000.0
    return NUM_CELLS, (time.perf_counter() - t0) * 1000.0


def play_greedy_max_p(hyp_idx: int, solver: SnowmanSolver | None = None) -> tuple[int, float]:
    del solver  # Uses exact incremental hypothesis filtering on OUTCOME_TABLE
    t0 = time.perf_counter()
    board = BoardState()
    active = ALL_INDICES
    clicks = 0
    while not board.is_complete:
        probs = IS_YELLOW_TABLE[:, active].mean(axis=1)
        best_c = -1
        best_p = -1.0
        for c in range(NUM_CELLS):
            if not board.cells[c].opened and probs[c] > best_p:
                best_p = float(probs[c])
                best_c = c
        code = _apply_click(board, best_c, hyp_idx)
        active = active[OUTCOME_TABLE[best_c, active] == code]
        clicks += 1
    return clicks, (time.perf_counter() - t0) * 1000.0


DIAMOND_ORDER = [
    rc_to_idx(1, 1),  # (2,2)
    rc_to_idx(1, 4),  # (2,5)
    rc_to_idx(3, 1),  # (4,2)
    rc_to_idx(3, 4),  # (4,5)
]


def play_community_diamond(hyp_idx: int, solver: SnowmanSolver | None = None) -> tuple[int, float]:
    """Popular community 'Diamond' opening (2,2)-(2,5)-(4,2)-(4,5) + Bayesian max-P follow-up."""
    del solver  # Uses exact incremental hypothesis filtering on OUTCOME_TABLE
    t0 = time.perf_counter()
    board = BoardState()
    active = ALL_INDICES
    clicks = 0
    while not board.is_complete:
        probs = IS_YELLOW_TABLE[:, active].mean(axis=1)

        # First take any 100% guaranteed cell
        forced = [c for c in range(NUM_CELLS) if not board.cells[c].opened and probs[c] >= 1.0 - 1e-9]
        if forced:
            move = forced[0]
        else:
            # Check if any cell has high prob (>= 0.25 from yellow border) -> chase it; else continue diamond
            best_c = -1
            best_p = -1.0
            for c in range(NUM_CELLS):
                if not board.cells[c].opened and probs[c] > best_p:
                    best_p = float(probs[c])
                    best_c = c
            diamond_next = [c for c in DIAMOND_ORDER if not board.cells[c].opened and probs[c] > 0]
            if best_p >= 0.25 or not diamond_next:
                move = best_c
            else:
                move = diamond_next[0]
        code = _apply_click(board, move, hyp_idx)
        active = active[OUTCOME_TABLE[move, active] == code]
        clicks += 1
    return clicks, (time.perf_counter() - t0) * 1000.0


def play_optimal(hyp_idx: int, solver: SnowmanSolver, use_cache: bool = True) -> tuple[int, float]:
    board = BoardState()
    clicks = 0
    total_ms = 0.0
    while not board.is_complete:
        res = solver.solve(board, use_cache=use_cache)
        total_ms += res.solve_time_ms
        assert res.best_move is not None
        _apply_click(board, res.best_move.index, hyp_idx)
        clicks += 1
    return clicks, total_ms


def run_benchmark(
    num_games: int = 1000,
    seed: int = 2026,
    use_opening_book: bool = True,
    progress_cb=None,
) -> list[StrategyReport]:
    """Run all 4 strategies on the exact same `num_games` sampled lottery boards."""
    if num_games <= 0:
        raise ValueError(f"num_games must be >= 1, got {num_games}")

    rng = random.Random(seed)
    hyps = [rng.randrange(len(ALL_HYPOTHESES)) for _ in range(num_games)]
    rand_rng = random.Random(seed + 1)

    solver_opt = SnowmanSolver(use_opening_book=use_opening_book)

    random_clicks: list[int] = []
    greedy_clicks: list[int] = []
    diamond_clicks: list[int] = []
    optimal_clicks: list[int] = []

    random_ms_total = 0.0
    greedy_ms_total = 0.0
    diamond_ms_total = 0.0
    optimal_ms_total = 0.0

    for idx, h in enumerate(hyps):
        rc, rms = play_random(h, rand_rng)
        random_clicks.append(rc)
        random_ms_total += rms

        gc, gms = play_greedy_max_p(h)
        greedy_clicks.append(gc)
        greedy_ms_total += gms

        dc, dms = play_community_diamond(h)
        diamond_clicks.append(dc)
        diamond_ms_total += dms

        oc, oms = play_optimal(h, solver_opt, use_cache=True)
        optimal_clicks.append(oc)
        optimal_ms_total += oms

        if progress_cb and ((idx + 1) % 25 == 0 or idx + 1 == num_games):
            progress_cb(idx + 1, num_games)

    def _summarize(name: str, arr: list[int], total_ms: float) -> StrategyReport:
        s = sorted(arr)
        total_moves = max(1, sum(arr))
        return StrategyReport(
            name=name,
            games=len(arr),
            mean_clicks=statistics.mean(arr),
            median_clicks=statistics.median(arr),
            p90_clicks=float(np.percentile(s, 90)),
            min_clicks=s[0],
            max_clicks=s[-1],
            avg_move_ms=total_ms / total_moves,
            clicks_list=arr,
        )

    return [
        _summarize("Случайные клики", random_clicks, random_ms_total),
        _summarize("Наивный максимум %", greedy_clicks, greedy_ms_total),
        _summarize("Схема «Ромб» + %", diamond_clicks, diamond_ms_total),
        _summarize("Наш Optimal Solver (2-ply + Exact DP)", optimal_clicks, optimal_ms_total),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Snowman Lottery strategies")
    parser.add_argument("--games", type=int, default=1000, help="Number of simulated boards")
    parser.add_argument("--seed", type=int, default=2026, help="Random seed")
    args = parser.parse_args()

    t0 = time.perf_counter()
    reports = run_benchmark(num_games=args.games, seed=args.seed)
    elapsed = time.perf_counter() - t0

    print(f"\nBenchmark on {args.games} identical 5x6 Snowman Lottery boards ({elapsed:.1f}s):")
    print(f"{'Strategy':<40} {'Mean':>7} {'Med':>6} {'P90':>5} {'Min':>4} {'Max':>4} {'ms/mv':>7}")
    print("-" * 80)
    rand_mean = reports[0].mean_clicks
    for rep in reports:
        savings = (rand_mean - rep.mean_clicks) / rand_mean * 100.0
        print(
            f"{rep.name:<40} {rep.mean_clicks:>7.3f} {rep.median_clicks:>6.1f} "
            f"{rep.p90_clicks:>5.0f} {rep.min_clicks:>4d} {rep.max_clicks:>4d} "
            f"{rep.avg_move_ms:>7.2f}  (-{savings:.1f}% vs random)"
        )


if __name__ == "__main__":
    main()

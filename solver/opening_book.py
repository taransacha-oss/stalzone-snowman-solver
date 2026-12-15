"""Deterministic precomputed opening book generator for the 5x6 Snowman Lottery.

Evaluates:
- Depth 0: Empty board (Move 0)
- Depth 1: All 4 outcomes of Move 0 (Move 1)
- Depth 2: All consistent outcomes of Move 1 under each Depth-1 branch (Move 2),
  deduplicated by 4-way dihedral board symmetry (up to 21 canonical entries total).

Uses wide-beam 2-ply Expectimax (zero sampling noise) to choose optimal moves,
calibrates bottom-up Bellman-consistent expected remaining clicks for every branch,
validates that no opened cell is ever recommended, and persists instant (<10ms)
opening lookup into `data/opening_book.json`.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import numpy as np

from config import OPENING_BOOK_PATH
from solver.engine import ALL_HYPOTHESES, OUTCOME_TABLE, SYMMETRY_MAPS, SnowmanSolver
from solver.models import NUM_CELLS, BoardState, CellObservation, Rarity


def _apply_click(board: BoardState, cell_idx: int, hyp_idx: int) -> None:
    code = int(OUTCOME_TABLE[cell_idx, hyp_idx])
    board.cells[cell_idx] = CellObservation(
        opened=True,
        bg=Rarity.YELLOW if code >= 2 else Rarity.GRAY,
        border=Rarity.YELLOW if (code & 1) else Rarity.GRAY,
    )


def _board_from_observations(obs_list: list[tuple[int, int, int]]) -> BoardState:
    board = BoardState()
    for idx, bg_y, bd_y in obs_list:
        board.cells[idx] = CellObservation(
            opened=True,
            bg=Rarity.YELLOW if bg_y else Rarity.GRAY,
            border=Rarity.YELLOW if bd_y else Rarity.GRAY,
        )
    return board


def _canonicalize_observations(
    obs_list: list[tuple[int, int, int]],
) -> tuple[str, list[int]]:
    """Return the lexicographically smallest 4-way dihedral symmetry key and its perm."""
    best_key: str | None = None
    best_perm: list[int] = SYMMETRY_MAPS[0]
    for perm in SYMMETRY_MAPS:
        parts = sorted((perm[idx], bg_y, bd_y) for idx, bg_y, bd_y in obs_list)
        key = "|".join(f"{i}:{b}:{d}" for i, b, d in parts)
        if best_key is None or key < best_key:
            best_key = key
            best_perm = perm
    assert best_key is not None
    return best_key, best_perm


def _calibrate_state_expected_clicks(
    obs_list: list[tuple[int, int, int]],
    matching: np.ndarray,
    next_move: int,
    solver: SnowmanSolver,
    num_games: int,
    rng: random.Random,
) -> float:
    """Estimate actual remaining clicks from `obs_list` when playing `next_move` first."""
    if len(matching) == 0:
        return 0.0
    sample_count = min(num_games, len(matching))
    sampled = [int(matching[i]) for i in rng.sample(range(len(matching)), sample_count)]

    total_rem_clicks = 0
    for hyp_idx in sampled:
        b = _board_from_observations(obs_list)
        _apply_click(b, next_move, hyp_idx)
        rem_clicks = 1
        while not b.is_complete:
            res = solver.solve(b, use_cache=True)
            assert res.best_move is not None
            _apply_click(b, res.best_move.index, hyp_idx)
            rem_clicks += 1
        total_rem_clicks += rem_clicks
    return total_rem_clicks / float(sample_count)


def _validate_book(book: dict[str, dict[str, float | int]]) -> None:
    """Assert every entry is well-formed, positive/finite, and never recommends an opened cell."""
    for key, entry in book.items():
        opened: set[int] = set()
        if key:
            for part in key.split("|"):
                idx_s, bg_s, bd_s = part.split(":")
                idx = int(idx_s)
                if not (0 <= idx < NUM_CELLS) or int(bg_s) not in (0, 1) or int(bd_s) not in (0, 1):
                    raise ValueError(f"Invalid opening book key: {key!r}")
                if idx in opened:
                    raise ValueError(f"Duplicate cell {idx} in opening book key: {key!r}")
                opened.add(idx)
        bm = int(entry["best_move"])
        ec = float(entry["expected_clicks"])
        if not (0 <= bm < NUM_CELLS):
            raise ValueError(f"Move {bm} out of bounds for key {key!r}")
        if bm in opened:
            raise ValueError(f"Move {bm} is already opened in key {key!r}")
        if not math.isfinite(ec) or ec <= 0.0:
            raise ValueError(f"Invalid expected_clicks {ec} for key {key!r}")


def build_opening_book(
    out_path: Path = OPENING_BOOK_PATH,
    calibration_games_per_branch: int = 100,
    seed: int = 2026,
    max_depth: int = 2,
) -> dict[str, dict[str, float | int]]:
    """Build and persist deterministic opening book for Depth 0, Depth 1, and Depth 2."""
    wide_solver = SnowmanSolver(use_opening_book=False)
    # Use extra-wide beam during offline book build for maximum accuracy
    wide_solver.PLY2_TOP_K = 16

    runtime_solver = SnowmanSolver(use_opening_book=False)
    rng = random.Random(seed)
    total_hyps = float(len(ALL_HYPOTHESES))

    # Depth 0: Empty board (canonicalize m0 to top-left symmetry representative)
    res0 = wide_solver.solve(BoardState(), use_cache=False)
    assert res0.best_move is not None
    raw_m0 = int(res0.best_move.index)
    m0 = min(perm[raw_m0] for perm in SYMMETRY_MAPS)

    # Depth 1: All 4 outcomes of Move 0
    depth1_moves: dict[int, tuple[int, float, np.ndarray]] = {}
    for code0 in (0, 1, 2, 3):
        bg0 = 1 if code0 >= 2 else 0
        bd0 = 1 if (code0 & 1) else 0
        matching0 = np.flatnonzero(OUTCOME_TABLE[m0] == code0)
        if len(matching0) == 0:
            continue
        b1 = _board_from_observations([(m0, bg0, bd0)])
        res1 = wide_solver.solve(b1, use_cache=False)
        if res1.best_move is None:
            continue
        m1 = int(res1.best_move.index)
        assert m1 != m0
        depth1_moves[code0] = (m1, float(res1.expected_remaining_clicks), matching0)

    depth2_entries: dict[str, dict[str, float | int]] = {}
    depth1_expected: dict[int, float] = {}

    if max_depth >= 2:
        # Depth 2: All consistent outcomes of Move 1 under each Depth-1 branch,
        # deduplicated by 4-way dihedral symmetry.
        for code0, (m1, _raw1, matching0) in depth1_moves.items():
            bg0 = 1 if code0 >= 2 else 0
            bd0 = 1 if (code0 & 1) else 0
            m0_count = float(len(matching0))
            exp1 = 1.0

            for code1 in (0, 1, 2, 3):
                bg1 = 1 if code1 >= 2 else 0
                bd1 = 1 if (code1 & 1) else 0
                matching1 = matching0[OUTCOME_TABLE[m1, matching0] == code1]
                if len(matching1) == 0:
                    continue

                obs2 = [(m0, bg0, bd0), (m1, bg1, bd1)]
                canon_key2, canon_perm2 = _canonicalize_observations(obs2)

                if canon_key2 in depth2_entries:
                    est2_rounded = float(depth2_entries[canon_key2]["expected_clicks"])
                else:
                    b2 = _board_from_observations(obs2)
                    res2 = wide_solver.solve(b2, use_cache=False)
                    assert res2.best_move is not None
                    m2 = int(res2.best_move.index)
                    assert m2 not in (m0, m1)
                    if calibration_games_per_branch > 0:
                        est2 = _calibrate_state_expected_clicks(
                            obs2, matching1, m2, runtime_solver, calibration_games_per_branch, rng
                        )
                    else:
                        est2 = float(res2.expected_remaining_clicks)
                    est2_rounded = round(est2, 3)
                    canon_m2 = canon_perm2[m2]
                    depth2_entries[canon_key2] = {
                        "best_move": canon_m2,
                        "expected_clicks": est2_rounded,
                    }

                p_code1 = float(len(matching1)) / m0_count
                exp1 += p_code1 * est2_rounded

            depth1_expected[code0] = round(exp1, 3)
    else:
        for code0, (m1, raw1, matching0) in depth1_moves.items():
            bg0 = 1 if code0 >= 2 else 0
            bd0 = 1 if (code0 & 1) else 0
            if calibration_games_per_branch > 0:
                est1 = _calibrate_state_expected_clicks(
                    [(m0, bg0, bd0)],
                    matching0,
                    m1,
                    runtime_solver,
                    calibration_games_per_branch,
                    rng,
                )
            else:
                est1 = raw1
            depth1_expected[code0] = round(est1, 3)

    # Bottom-up Bellman-consistent Depth 0 expected clicks
    exp0 = 1.0
    for code0, (_, _, matching0) in depth1_moves.items():
        p_code0 = float(len(matching0)) / total_hyps
        exp0 += p_code0 * depth1_expected[code0]

    book: dict[str, dict[str, float | int]] = {
        "": {
            "best_move": m0,
            "expected_clicks": round(exp0, 3),
        }
    }
    for code0, (m1, _, _) in depth1_moves.items():
        bg0 = 1 if code0 >= 2 else 0
        bd0 = 1 if (code0 & 1) else 0
        book[f"{m0}:{bg0}:{bd0}"] = {
            "best_move": m1,
            "expected_clicks": depth1_expected[code0],
        }
    for key2 in sorted(depth2_entries):
        book[key2] = depth2_entries[key2]

    _validate_book(book)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(book, indent=2) + "\n", encoding="utf-8")
    return book


if __name__ == "__main__":
    result = build_opening_book()
    print(f"Generated opening book ({len(result)} entries):", json.dumps(result, indent=2))

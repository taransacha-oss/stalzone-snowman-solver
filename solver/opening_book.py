"""Deterministic precomputed opening book generator for the 5x6 Snowman Lottery.

Evaluates:
- Depth 0: Empty board (Move 0)
- Depth 1: All 4 outcomes of Move 0 (Move 1)
- Depth 2: All consistent outcomes of Move 1 under each Depth-1 branch (Move 2)
- Depth 3: All consistent outcomes of Move 2 under each canonical Depth-2 branch (Move 3),
  deduplicated by 4-way dihedral board symmetry (~80 canonical entries total, compact JSON).

Uses wide-beam Expectimax (zero sampling noise) to choose optimal moves and runner-ups,
calibrates bottom-up Bellman-consistent expected remaining clicks for every branch,
validates that no opened cell is ever recommended, and persists instant (<2ms)
opening lookup into `data/opening_book.json`.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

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


def _matching_from_observations(obs_list: list[tuple[int, int, int]]) -> np.ndarray:
    """Return all hypothesis indices consistent with `obs_list`."""
    active: np.ndarray | None = None
    for idx, bg_y, bd_y in obs_list:
        code = (2 if bg_y else 0) | (1 if bd_y else 0)
        if active is None:
            active = np.flatnonzero(OUTCOME_TABLE[idx] == code).astype(np.int32)
        else:
            active = active[OUTCOME_TABLE[idx, active] == code]
        if len(active) == 0:
            return active
    if active is None:
        return np.arange(len(ALL_HYPOTHESES), dtype=np.int32)
    return active


def _canonicalize_observations(
    obs_list: list[tuple[int, int, int]],
) -> tuple[str, list[int], list[tuple[int, int, int]]]:
    """Return `(canon_key, canon_perm, canon_obs)` for the smallest 4-way dihedral symmetry."""
    best_key: str | None = None
    best_perm: list[int] = SYMMETRY_MAPS[0]
    best_parts: list[tuple[int, int, int]] = []
    for perm in SYMMETRY_MAPS:
        parts = sorted((perm[idx], bg_y, bd_y) for idx, bg_y, bd_y in obs_list)
        key = "|".join(f"{i}:{b}:{d}" for i, b, d in parts)
        if best_key is None or key < best_key:
            best_key = key
            best_perm = perm
            best_parts = parts
    assert best_key is not None
    return best_key, best_perm, best_parts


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


def _make_entry(
    best_move: int,
    expected_clicks: float,
    runner_up: int | None = None,
    opened: set[int] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "best_move": int(best_move),
        "expected_clicks": round(float(expected_clicks), 3),
    }
    if (
        runner_up is not None
        and 0 <= int(runner_up) < NUM_CELLS
        and int(runner_up) != int(best_move)
        and (opened is None or int(runner_up) not in opened)
    ):
        entry["runner_up"] = int(runner_up)
    return entry


def _validate_book(book: dict[str, dict[str, Any]]) -> None:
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
        if "runner_up" in entry:
            ru = int(entry["runner_up"])
            if not (0 <= ru < NUM_CELLS) or ru == bm or ru in opened:
                raise ValueError(f"Invalid runner_up {ru} for key {key!r}")


def build_opening_book(
    out_path: Path = OPENING_BOOK_PATH,
    calibration_games_per_branch: int = 80,
    seed: int = 2026,
    max_depth: int = 3,
) -> dict[str, dict[str, Any]]:
    """Build and persist deterministic opening book for Depths 0..`max_depth` (default 0..3)."""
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
    best_perm0 = min(SYMMETRY_MAPS, key=lambda p: p[raw_m0])
    m0 = best_perm0[raw_m0]
    ru0 = best_perm0[int(res0.runner_up.index)] if res0.runner_up is not None else None

    # Depth 1: All 4 outcomes of Move 0
    depth1_moves: dict[int, tuple[int, int | None, float, np.ndarray]] = {}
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
        ru1 = int(res1.runner_up.index) if res1.runner_up is not None else None
        assert m1 != m0
        depth1_moves[code0] = (m1, ru1, float(res1.expected_remaining_clicks), matching0)

    depth2_entries: dict[str, dict[str, Any]] = {}
    depth2_meta: dict[str, tuple[list[tuple[int, int, int]], int, int | None, np.ndarray]] = {}
    depth3_entries: dict[str, dict[str, Any]] = {}
    depth1_expected: dict[int, float] = {}

    if max_depth >= 2:
        # Depth 2: Discover all canonical Depth-2 states and choose optimal Move 2
        d1_to_d2_branches: dict[int, list[tuple[str, float]]] = {}
        for code0, (m1, _ru1, _raw1, matching0) in depth1_moves.items():
            bg0 = 1 if code0 >= 2 else 0
            bd0 = 1 if (code0 & 1) else 0
            m0_count = float(len(matching0))
            branches: list[tuple[str, float]] = []

            for code1 in (0, 1, 2, 3):
                bg1 = 1 if code1 >= 2 else 0
                bd1 = 1 if (code1 & 1) else 0
                matching1 = matching0[OUTCOME_TABLE[m1, matching0] == code1]
                if len(matching1) == 0:
                    continue

                obs2 = [(m0, bg0, bd0), (m1, bg1, bd1)]
                canon_key2, canon_perm2, canon_obs2 = _canonicalize_observations(obs2)
                p_code1 = float(len(matching1)) / m0_count
                branches.append((canon_key2, p_code1))

                if canon_key2 not in depth2_meta:
                    b2 = _board_from_observations(obs2)
                    res2 = wide_solver.solve(b2, use_cache=False)
                    assert res2.best_move is not None
                    m2 = int(res2.best_move.index)
                    ru2 = int(res2.runner_up.index) if res2.runner_up is not None else None
                    assert m2 not in (m0, m1)
                    canon_m2 = canon_perm2[m2]
                    canon_ru2 = canon_perm2[ru2] if ru2 is not None else None
                    canon_matching2 = _matching_from_observations(canon_obs2)
                    depth2_meta[canon_key2] = (canon_obs2, canon_m2, canon_ru2, canon_matching2)

                    if max_depth == 2:
                        if res2.solver_mode in ("exact_endgame", "forced"):
                            est2 = float(res2.expected_remaining_clicks)
                        elif calibration_games_per_branch > 0:
                            est2 = _calibrate_state_expected_clicks(
                                obs2, matching1, m2, runtime_solver, calibration_games_per_branch, rng
                            )
                        else:
                            est2 = float(res2.expected_remaining_clicks)
                        opened2 = {i for i, _, _ in canon_obs2}
                        depth2_entries[canon_key2] = _make_entry(
                            canon_m2, est2, runner_up=canon_ru2, opened=opened2
                        )

            d1_to_d2_branches[code0] = branches

        if max_depth >= 3:
            # Depth 3: All consistent outcomes of Move 2 under each canonical Depth-2 branch,
            # deduplicated by 4-way dihedral symmetry, then rolled up bottom-up into Depth 2.
            for canon_key2 in sorted(depth2_meta):
                canon_obs2, canon_m2, canon_ru2, canon_matching2 = depth2_meta[canon_key2]
                m2_count = float(len(canon_matching2))
                exp2 = 1.0

                for code2 in (0, 1, 2, 3):
                    bg2 = 1 if code2 >= 2 else 0
                    bd2 = 1 if (code2 & 1) else 0
                    matching2 = canon_matching2[OUTCOME_TABLE[canon_m2, canon_matching2] == code2]
                    if len(matching2) == 0:
                        continue

                    obs3 = canon_obs2 + [(canon_m2, bg2, bd2)]
                    canon_key3, canon_perm3, canon_obs3 = _canonicalize_observations(obs3)

                    if canon_key3 in depth3_entries:
                        est3_rounded = float(depth3_entries[canon_key3]["expected_clicks"])
                    else:
                        b3 = _board_from_observations(obs3)
                        res3 = wide_solver.solve(b3, use_cache=False)
                        if res3.best_move is None:
                            est3_rounded = 0.0
                        else:
                            m3 = int(res3.best_move.index)
                            ru3 = int(res3.runner_up.index) if res3.runner_up is not None else None
                            opened3_raw = {i for i, _, _ in obs3}
                            assert m3 not in opened3_raw
                            if res3.solver_mode in ("exact_endgame", "forced"):
                                est3 = float(res3.expected_remaining_clicks)
                            elif calibration_games_per_branch > 0:
                                est3 = _calibrate_state_expected_clicks(
                                    obs3,
                                    matching2,
                                    m3,
                                    runtime_solver,
                                    calibration_games_per_branch,
                                    rng,
                                )
                            else:
                                est3 = float(res3.expected_remaining_clicks)
                            est3_rounded = round(est3, 3)
                            canon_m3 = canon_perm3[m3]
                            canon_ru3 = canon_perm3[ru3] if ru3 is not None else None
                            opened3 = {i for i, _, _ in canon_obs3}
                            depth3_entries[canon_key3] = _make_entry(
                                canon_m3, est3_rounded, runner_up=canon_ru3, opened=opened3
                            )

                    p_code2 = float(len(matching2)) / m2_count
                    exp2 += p_code2 * est3_rounded

                opened2 = {i for i, _, _ in canon_obs2}
                depth2_entries[canon_key2] = _make_entry(
                    canon_m2, exp2, runner_up=canon_ru2, opened=opened2
                )

        # Roll up Bellman-consistent Depth 1 expected clicks from Depth 2
        for code0, branches in d1_to_d2_branches.items():
            exp1 = 1.0
            for canon_key2, p_code1 in branches:
                exp1 += p_code1 * float(depth2_entries[canon_key2]["expected_clicks"])
            depth1_expected[code0] = round(exp1, 3)
    else:
        for code0, (m1, _ru1, raw1, matching0) in depth1_moves.items():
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
    for code0, (_, _, _, matching0) in depth1_moves.items():
        p_code0 = float(len(matching0)) / total_hyps
        exp0 += p_code0 * depth1_expected[code0]

    book: dict[str, dict[str, Any]] = {
        "": _make_entry(m0, exp0, runner_up=ru0, opened=set()),
    }
    for code0, (m1, ru1, _, _) in depth1_moves.items():
        bg0 = 1 if code0 >= 2 else 0
        bd0 = 1 if (code0 & 1) else 0
        book[f"{m0}:{bg0}:{bd0}"] = _make_entry(
            m1, depth1_expected[code0], runner_up=ru1, opened={m0}
        )
    for key2 in sorted(depth2_entries):
        book[key2] = depth2_entries[key2]
    for key3 in sorted(depth3_entries):
        book[key3] = depth3_entries[key3]

    _validate_book(book)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Compact single-line-per-entry JSON keeps file small (~6 KB) and fast to parse (< 1ms)
    lines = ["{"]
    items = list(book.items())
    for i, (k, v) in enumerate(items):
        comma = "," if i + 1 < len(items) else ""
        lines.append(f"  {json.dumps(k)}: {json.dumps(v, separators=(', ', ': '))}{comma}")
    lines.append("}")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return book


if __name__ == "__main__":
    result = build_opening_book()
    print(f"Generated opening book ({len(result)} entries) at {OPENING_BOOK_PATH}")

"""Automated unit tests for the SnowmanSolver mathematical engine."""

from __future__ import annotations

import dataclasses
import json
import random
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from config import OPENING_BOOK_PATH
from solver.benchmark import run_benchmark
from solver.engine import (
    _LB_TABLE,
    _NODE_LB_TABLE,
    ALL_HYPOTHESES,
    OUTCOME_TABLE,
    SYMMETRY_MAPS,
    SnowmanSolver,
)
from solver.models import (
    NUM_CELLS,
    NUM_LEGENDARIES,
    BoardState,
    CellObservation,
    Rarity,
    rc_to_idx,
)


class TestSnowmanSolver(unittest.TestCase):
    def setUp(self) -> None:
        self.solver = SnowmanSolver(use_opening_book=False)

    def test_total_hypotheses_exact(self) -> None:
        self.assertEqual(len(ALL_HYPOTHESES), 27405)

    def test_empty_board_exact_prior(self) -> None:
        res = self.solver.solve(BoardState(), use_cache=False)
        self.assertTrue(res.consistent)
        self.assertEqual(res.num_hypotheses, 27405)
        self.assertIsNotNone(res.best_move)
        for p in res.probs:
            self.assertAlmostEqual(p, 4.0 / 30.0, places=5)
        # Optimal opening must be an interior 4-neighbor cell (rows 1..3, cols 1..4)
        bm = res.best_move
        self.assertIn(bm.row, (1, 2, 3))
        self.assertIn(bm.col, (1, 2, 3, 4))

    def test_real_turbovik_screenshot_position(self) -> None:
        """Exact position from user's Turbovik x10 screenshot: cell (5,6) must be 100%."""
        board = BoardState()
        # 0-indexed (r, c, bg, border)
        opened = [
            (0, 1, Rarity.GRAY, Rarity.RED),
            (1, 0, Rarity.YELLOW, Rarity.RED),
            (1, 1, Rarity.RED, Rarity.YELLOW),
            (1, 2, Rarity.RED, Rarity.YELLOW),
            (1, 3, Rarity.YELLOW, Rarity.RED),
            (1, 4, Rarity.RED, Rarity.YELLOW),
            (2, 1, Rarity.GRAY, Rarity.RED),
            (2, 4, Rarity.RED, Rarity.RED),
            (3, 1, Rarity.GRAY, Rarity.GRAY),
            (3, 3, Rarity.GRAY, Rarity.GRAY),
            (3, 4, Rarity.GRAY, Rarity.YELLOW),
            (3, 5, Rarity.YELLOW, Rarity.YELLOW),
            (4, 4, Rarity.GRAY, Rarity.YELLOW),
        ]
        for r, c, bg, bd in opened:
            board.set_cell(r, c, CellObservation(opened=True, bg=bg, border=bd))

        res = self.solver.solve(board, use_cache=False)
        self.assertTrue(res.consistent)
        self.assertEqual(res.num_hypotheses, 1)
        self.assertEqual(res.found_legendaries, 3)
        self.assertIsNotNone(res.best_move)
        self.assertEqual((res.best_move.row, res.best_move.col), (4, 5))  # (5,6) 1-indexed
        self.assertAlmostEqual(res.best_move.prob_yellow, 1.0, places=6)
        self.assertTrue(res.best_move.is_guaranteed)

    def test_red_gray_equivalence_theorem(self) -> None:
        """Swapping RED <-> GRAY on both background and border must yield identical solver results."""
        b_red = BoardState()
        b_gray = BoardState()
        # Consistent board: (2,2) is YELLOW, so its neighbor (1,2) has YELLOW border;
        # (1,1) is non-yellow with non-yellow border; (3,4) is non-yellow with non-yellow border.
        coords = [(1, 1, False, False), (1, 2, False, True), (2, 2, True, False), (3, 4, False, False)]
        for r, c, bg_y, bd_y in coords:
            b_red.set_cell(
                r,
                c,
                CellObservation(
                    True,
                    Rarity.YELLOW if bg_y else Rarity.RED,
                    Rarity.YELLOW if bd_y else Rarity.RED,
                ),
            )
            b_gray.set_cell(
                r,
                c,
                CellObservation(
                    True,
                    Rarity.YELLOW if bg_y else Rarity.GRAY,
                    Rarity.YELLOW if bd_y else Rarity.GRAY,
                ),
            )
        r1 = self.solver.solve(b_red, use_cache=False)
        r2 = self.solver.solve(b_gray, use_cache=False)
        self.assertTrue(r1.consistent)
        self.assertTrue(r2.consistent)
        self.assertEqual(r1.num_hypotheses, r2.num_hypotheses)
        self.assertEqual(r1.best_move.index, r2.best_move.index)
        for p1, p2 in zip(r1.probs, r2.probs):
            self.assertAlmostEqual(p1, p2, places=8)

    def test_inconsistent_board_detection(self) -> None:
        """Cell (1,1) has YELLOW border, yet both its neighbors (1,2) and (2,1) are non-yellow."""
        b = BoardState()
        b.set_cell(0, 0, CellObservation(True, Rarity.GRAY, Rarity.YELLOW))
        b.set_cell(0, 1, CellObservation(True, Rarity.GRAY, Rarity.GRAY))
        b.set_cell(1, 0, CellObservation(True, Rarity.GRAY, Rarity.GRAY))
        res = self.solver.solve(b, use_cache=False)
        self.assertFalse(res.consistent)
        self.assertEqual(res.num_hypotheses, 0)
        self.assertIsNone(res.best_move)

    def test_zero_prob_radar_probe_allowed(self) -> None:
        """Verify solver recommends a P=0% radar probe on a real mid-game board."""
        b = BoardState()
        opened = [
            (0, 4, Rarity.GRAY, Rarity.GRAY),
            (1, 1, Rarity.GRAY, Rarity.GRAY),
            (1, 3, Rarity.YELLOW, Rarity.GRAY),
            (1, 4, Rarity.GRAY, Rarity.YELLOW),
            (2, 0, Rarity.YELLOW, Rarity.GRAY),
            (2, 4, Rarity.GRAY, Rarity.GRAY),
            (3, 0, Rarity.GRAY, Rarity.YELLOW),
            (3, 1, Rarity.GRAY, Rarity.YELLOW),
            (3, 2, Rarity.GRAY, Rarity.GRAY),
            (4, 1, Rarity.YELLOW, Rarity.GRAY),
            (4, 4, Rarity.GRAY, Rarity.GRAY),
        ]
        for r, c, bg, bd in opened:
            b.set_cell(r, c, CellObservation(True, bg, bd))

        res = self.solver.solve(b, use_cache=False)
        self.assertTrue(res.consistent)
        self.assertIsNotNone(res.best_move)
        self.assertTrue(res.best_move.is_probe)
        self.assertEqual(res.best_move.prob_yellow, 0.0)
        self.assertEqual(res.best_move.index, rc_to_idx(0, 1))

    def test_opening_book_instant_and_symmetric(self) -> None:
        """Verify precomputed opening_book.json resolves Move 0 and symmetric Move 1 quickly."""
        book_solver = SnowmanSolver(use_opening_book=True)
        res0 = book_solver.solve(BoardState(), use_cache=False)
        self.assertEqual(res0.solver_mode, "opening_book")
        self.assertEqual(res0.best_move.index, rc_to_idx(1, 1))
        self.assertLess(res0.solve_time_ms, 40.0)

        # Test mirrored opening at (3, 4) — symmetric to (1, 1) via 180-deg rotation!
        b_sym = BoardState()
        b_sym.set_cell(3, 4, CellObservation(True, Rarity.GRAY, Rarity.GRAY))
        res1 = book_solver.solve(b_sym, use_cache=False)
        self.assertEqual(res1.solver_mode, "opening_book")
        self.assertIsNotNone(res1.best_move)
        self.assertLess(res1.solve_time_ms, 40.0)

    def test_full_game_simulation_correctness_and_speed(self) -> None:
        """Simulate 25 random games to completion; ensure valid completion and fast solving."""
        rng = random.Random(12345)
        total_clicks = 0
        max_move_ms = 0.0
        for _ in range(25):
            h = rng.randrange(len(ALL_HYPOTHESES))
            b = BoardState()
            clicks = 0
            while not b.is_complete:
                res = self.solver.solve(b, use_cache=False)
                self.assertTrue(res.consistent)
                self.assertIsNotNone(res.best_move)
                max_move_ms = max(max_move_ms, res.solve_time_ms)
                c = res.best_move.index
                self.assertFalse(b.cells[c].opened)
                code = int(OUTCOME_TABLE[c, h])
                b.cells[c] = CellObservation(
                    True,
                    Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                    Rarity.YELLOW if (code & 1) else Rarity.GRAY,
                )
                clicks += 1
                self.assertLessEqual(clicks, NUM_CELLS)
            total_clicks += clicks
        mean_clicks = total_clicks / 25.0
        self.assertLess(mean_clicks, 13.0)
        self.assertLess(max_move_ms, 500.0)

    def test_lower_bound_tables_strictly_admissible(self) -> None:
        """Verify precomputed _LB_TABLE and _NODE_LB_TABLE never overestimate any 4-way split."""
        for k in range(1, NUM_LEGENDARIES + 1):
            for m in range(2, 17):
                max_y = 1 if k == 1 else m
                for y in range(0, max_y + 1):
                    rem = m - y
                    for a in range(rem + 1):
                        b = rem - a
                        if a == m or b == m:
                            continue
                        for c in range(y + 1):
                            d = y - c
                            rhs_sum = (
                                m
                                + a * _LB_TABLE[k][a]
                                + b * _LB_TABLE[k][b]
                                + c * _LB_TABLE[k - 1][c]
                                + d * _LB_TABLE[k - 1][d]
                            )
                            self.assertLessEqual(m * _LB_TABLE[k][m], rhs_sum + 1e-9)
                            for ym in range(y, m + 1):
                                self.assertLessEqual(
                                    _NODE_LB_TABLE[k][m][ym], rhs_sum / m + 1e-9
                                )

    def test_exact_bellman_matches_unpruned_dp(self) -> None:
        """Exact DP with alpha-beta pruning & lb_memo must match unpruned exact Bellman DP."""

        def unpruned_dp(state_mask, k_rem, avail_cells, buckets, memo):
            if k_rem <= 0:
                return 0.0
            m = state_mask.bit_count()
            if m == 1:
                return float(k_rem)
            if k_rem == 1 and m == 2:
                return 1.5
            key = (state_mask, k_rem)
            if key in memo:
                return memo[key]
            forced = [c for c in avail_cells if (state_mask & buckets[c][4]) == state_mask]
            if len(forced) >= k_rem:
                memo[key] = float(k_rem)
                return float(k_rem)
            iter_cells = forced if forced else avail_cells
            inv_m = 1.0 / m
            best_v = 1e9
            for c in iter_cells:
                b0, b1, b2, b3, _ = buckets[c]
                s0, s1, s2, s3 = state_mask & b0, state_mask & b1, state_mask & b2, state_mask & b3
                if (s0 != 0) + (s1 != 0) + (s2 != 0) + (s3 != 0) <= 1 and not forced:
                    continue
                next_avail = [u for u in avail_cells if u != c]
                acc = 1.0
                for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                    if not sub_s:
                        continue
                    cnt = sub_s.bit_count()
                    nk = k_rem - dk
                    if nk <= 0:
                        continue
                    if cnt == 1:
                        acc += (cnt * inv_m) * float(nk)
                    elif nk == 1 and cnt == 2:
                        acc += (cnt * inv_m) * 1.5
                    else:
                        acc += (cnt * inv_m) * unpruned_dp(sub_s, nk, next_avail, buckets, memo)
                if acc < best_v:
                    best_v = acc
            memo[key] = best_v
            return best_v

        rng = random.Random(777)
        checked_endgames = 0
        for _ in range(15):
            h = rng.randrange(len(ALL_HYPOTHESES))
            b = BoardState()
            while not b.is_complete:
                res = self.solver.solve(b, use_cache=False)
                if res.solver_mode == "exact_endgame" and res.num_hypotheses <= 14:
                    active = self.solver.filter_hypotheses(b)
                    local_out = OUTCOME_TABLE[:, active]
                    unopened = [i for i, obs in enumerate(b.cells) if not obs.opened]
                    full_mask, buckets = self.solver._build_bitmask_buckets(local_out, unopened)
                    v_true = unpruned_dp(full_mask, res.remaining_legendaries, unopened, buckets, {})
                    self.assertAlmostEqual(
                        res.best_move.expected_remaining_clicks, v_true, places=6
                    )
                    # Verify ranked_moves is monotonically non-decreasing
                    for a, nxt in zip(res.ranked_moves, res.ranked_moves[1:]):
                        self.assertLessEqual(
                            a.expected_remaining_clicks, nxt.expected_remaining_clicks + 1e-6
                        )
                    checked_endgames += 1
                c = res.best_move.index
                code = int(OUTCOME_TABLE[c, h])
                b.cells[c] = CellObservation(
                    True,
                    Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                    Rarity.YELLOW if (code & 1) else Rarity.GRAY,
                )
        self.assertGreaterEqual(checked_endgames, 8)

    def test_budget_exhaustion_falls_back_cleanly(self) -> None:
        """Exhausting EXACT_NODE_BUDGET must fall back to 2-ply, never corrupt exact_endgame."""
        # Construct an endgame state with ~12-20 hypotheses and k_rem == 2
        b = BoardState()
        h = 100
        rng = random.Random(99)
        order = list(range(NUM_CELLS))
        rng.shuffle(order)
        for c in order:
            active = self.solver.filter_hypotheses(b)
            k_rem = NUM_LEGENDARIES - b.found_legendaries
            if 10 <= len(active) <= 24 and k_rem >= 1:
                break
            code = int(OUTCOME_TABLE[c, h])
            if code >= 2 and b.found_legendaries >= 3:
                continue
            b.cells[c] = CellObservation(
                True,
                Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                Rarity.YELLOW if (code & 1) else Rarity.GRAY,
            )

        tiny_solver = SnowmanSolver(use_opening_book=False)
        tiny_solver.EXACT_NODE_BUDGET = 3
        res = tiny_solver.solve(b, use_cache=False)
        self.assertTrue(res.consistent)
        self.assertIsNotNone(res.best_move)
        self.assertFalse(b.cells[res.best_move.index].opened)
        # Must NOT claim exact_endgame when budget ran out
        self.assertIn(res.solver_mode, ("lookahead_2ply", "forced"))

    def test_opening_book_all_4_symmetries_bellman_and_corruption_guard(self) -> None:
        """All 4 dihedral symmetries map Move 1 accurately, book is Bellman-consistent, bad entries ignored."""
        book_solver = SnowmanSolver(use_opening_book=True)
        book = book_solver.opening_book
        self.assertIn("", book)
        m0 = int(book[""]["best_move"])

        # Verify Bellman consistency of data/opening_book.json: E[""] == 1 + sum P(code) * E[m0:code]
        total_hyps = float(len(ALL_HYPOTHESES))
        expected_from_branches = 1.0
        for code in (0, 1, 2, 3):
            bg_y = 1 if code >= 2 else 0
            bd_y = 1 if (code & 1) else 0
            key = f"{m0}:{bg_y}:{bd_y}"
            self.assertIn(key, book)
            p_code = float(np.count_nonzero(OUTCOME_TABLE[m0] == code)) / total_hyps
            expected_from_branches += p_code * float(book[key]["expected_clicks"])
        self.assertAlmostEqual(float(book[""]["expected_clicks"]), expected_from_branches, places=2)

        # Verify ALL 4 dihedral symmetries for ALL 4 Move 1 outcomes
        for perm in SYMMETRY_MAPS:
            sym_m0 = perm[m0]
            for code in (0, 1, 2, 3):
                bg_y = 1 if code >= 2 else 0
                bd_y = 1 if (code & 1) else 0
                b = BoardState()
                b.cells[sym_m0] = CellObservation(
                    True,
                    Rarity.YELLOW if bg_y else Rarity.GRAY,
                    Rarity.YELLOW if bd_y else Rarity.GRAY,
                )
                res = book_solver.solve(b, use_cache=False)
                self.assertEqual(res.solver_mode, "opening_book")
                self.assertIsNotNone(res.best_move)
                expected_move = perm[int(book[f"{m0}:{bg_y}:{bd_y}"]["best_move"])]
                self.assertEqual(res.best_move.index, expected_move)
                self.assertFalse(b.cells[res.best_move.index].opened)
                # ranked_moves must be monotonically non-decreasing
                for a, nxt in zip(res.ranked_moves, res.ranked_moves[1:]):
                    self.assertLessEqual(
                        a.expected_remaining_clicks, nxt.expected_remaining_clicks + 1e-6
                    )

        # Verify corrupt opening-book entries are safely rejected
        with tempfile.TemporaryDirectory() as td:
            bad_path = Path(td) / "bad_book.json"
            bad_path.write_text(
                json.dumps(
                    {
                        "": {"best_move": 99, "expected_clicks": 10.0},  # out of range
                        "7:0:0": {"best_move": 7, "expected_clicks": 9.0},  # already opened!
                        "7:0:1": {"best_move": 8, "expected_clicks": -1.0},  # negative
                        "bad_key": {"best_move": 1, "expected_clicks": 10.0},  # malformed key
                    }
                ),
                encoding="utf-8",
            )
            bad_solver = SnowmanSolver(opening_book_path=bad_path, use_opening_book=True)
            self.assertEqual(bad_solver.opening_book, {})
            # Even if mutated directly in memory to recommend an opened cell, _lookup_opening_book rejects it
            bad_solver.opening_book["7:0:0"] = {"best_move": 7, "expected_clicks": 9.0}
            b7 = BoardState()
            b7.cells[7] = CellObservation(True, Rarity.GRAY, Rarity.GRAY)
            self.assertIsNone(bad_solver._lookup_opening_book(b7))

    def test_result_cache_isolation_and_config_invalidation(self) -> None:
        """Cached SolverResult must not be corruptible by callers and must respect config changes."""
        s = SnowmanSolver(use_opening_book=True)
        b = BoardState()
        r1 = s.solve(b, use_cache=True)
        self.assertEqual(r1.solver_mode, "opening_book")
        self.assertIsNotNone(r1.best_move)

        # MoveCandidate must be immutable
        with self.assertRaises(dataclasses.FrozenInstanceError):
            r1.best_move.index = 0  # type: ignore[misc]

        # Mutating returned lists must NOT corrupt cache
        orig_p0 = r1.probs[0]
        orig_len = len(r1.ranked_moves)
        r1.probs[0] = -999.0
        r1.ranked_moves.clear()

        r2 = s.solve(b, use_cache=True)
        self.assertAlmostEqual(r2.probs[0], orig_p0, places=8)
        self.assertEqual(len(r2.ranked_moves), orig_len)
        self.assertIsNot(r1, r2)

        # Disabling opening book must NOT return stale opening_book result from cache
        s.use_opening_book = False
        r3 = s.solve(b, use_cache=True)
        self.assertEqual(r3.solver_mode, "lookahead_2ply")

        # Reloading opening book clears cache cleanly
        s.use_opening_book = True
        s.load_opening_book(OPENING_BOOK_PATH)
        r4 = s.solve(b, use_cache=True)
        self.assertEqual(r4.solver_mode, "opening_book")

    def test_complete_overcomplete_and_inconsistent_4_yellows(self) -> None:
        """Complete 4-yellow board is valid; 5 yellows or contradictory border on 4 yellows is inconsistent."""
        # 1. Valid complete board from hypothesis 0: yellows at (0,0), (0,1), (0,2), (0,3)
        b_ok = BoardState()
        for c in (0, 1, 2, 3):
            b_ok.cells[c] = CellObservation(True, Rarity.YELLOW, Rarity.YELLOW)
        r_ok = self.solver.solve(b_ok, use_cache=False)
        self.assertTrue(r_ok.consistent)
        self.assertEqual(r_ok.num_hypotheses, 1)
        self.assertEqual(r_ok.solver_mode, "complete")
        self.assertEqual(r_ok.remaining_legendaries, 0)
        self.assertIsNone(r_ok.best_move)
        self.assertEqual(sum(r_ok.probs), 4.0)

        # 2. Overcomplete: 5 yellows opened -> MUST be inconsistent!
        b_five = b_ok.copy()
        b_five.cells[10] = CellObservation(True, Rarity.YELLOW, Rarity.GRAY)
        r_five = self.solver.solve(b_five, use_cache=False)
        self.assertFalse(r_five.consistent)
        self.assertEqual(r_five.num_hypotheses, 0)
        self.assertEqual(r_five.solver_mode, "inconsistent")
        self.assertIsNone(r_five.best_move)

        # 3. 4 yellows opened, but (1,0) is adjacent to yellow (0,0) yet has GRAY border -> inconsistent!
        b_bad_border = b_ok.copy()
        b_bad_border.cells[6] = CellObservation(True, Rarity.GRAY, Rarity.GRAY)
        r_bad = self.solver.solve(b_bad_border, use_cache=False)
        self.assertFalse(r_bad.consistent)
        self.assertEqual(r_bad.num_hypotheses, 0)
        self.assertEqual(r_bad.solver_mode, "inconsistent")

    def test_probs_exact_invariants_across_states(self) -> None:
        """Exact marginal probs must satisfy opened=0/1, 0<=p<=1, and sum(probs)==4.0."""
        b = BoardState()
        h = 5432
        for _ in range(12):
            res = self.solver.solve(b, use_cache=False)
            self.assertTrue(res.consistent)
            self.assertEqual(len(res.probs), NUM_CELLS)
            self.assertAlmostEqual(sum(res.probs), float(NUM_LEGENDARIES), places=9)
            for idx, (obs, p) in enumerate(zip(b.cells, res.probs)):
                self.assertGreaterEqual(p, 0.0)
                self.assertLessEqual(p, 1.0)
                if obs.opened:
                    self.assertEqual(p, 1.0 if obs.bg == Rarity.YELLOW else 0.0)
            if res.best_move is None:
                break
            c = res.best_move.index
            code = int(OUTCOME_TABLE[c, h])
            b.cells[c] = CellObservation(
                True,
                Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                Rarity.YELLOW if (code & 1) else Rarity.GRAY,
            )

    def test_2ply_unrefined_cannot_overtake_refined(self) -> None:
        """Unrefined 1-ply tail candidates must never beat 2-ply evaluated candidates."""
        b = BoardState()
        b.set_cell(1, 1, CellObservation(True, Rarity.GRAY, Rarity.GRAY))
        res = self.solver.solve(b, use_cache=False)
        self.assertEqual(res.solver_mode, "lookahead_2ply")
        self.assertIsNotNone(res.best_move)
        # Verify monotonic non-decreasing expected_remaining_clicks
        for a, nxt in zip(res.ranked_moves, res.ranked_moves[1:]):
            self.assertLessEqual(a.expected_remaining_clicks, nxt.expected_remaining_clicks + 1e-6)
        # Verify best_move is inside the top PLY2_TOP_K 1-ply candidates
        active = self.solver.filter_hypotheses(b)
        local_out = OUTCOME_TABLE[:, active]
        cands, _ = self.solver._informative_from_local(local_out, 1 << rc_to_idx(1, 1))
        ply1 = self.solver._quick_score_local(local_out, cands, NUM_LEGENDARIES)
        top_k_set = {c for _, c, _ in ply1[: self.solver.PLY2_TOP_K]}
        self.assertIn(res.best_move.index, top_k_set)

    def test_benchmark_fair_and_validated(self) -> None:
        """Benchmark validates inputs, measures real timings for all 4 strategies, and runs cleanly."""
        with self.assertRaises(ValueError):
            run_benchmark(num_games=0)
        reports = run_benchmark(num_games=10, seed=42)
        self.assertEqual(len(reports), 4)
        for rep in reports:
            self.assertEqual(rep.games, 10)
            self.assertGreater(rep.avg_move_ms, 0.0)
            self.assertGreaterEqual(rep.p90_clicks, rep.median_clicks)
            self.assertLessEqual(rep.min_clicks, rep.max_clicks)
        # Optimal solver beats random by a wide margin
        self.assertLess(reports[3].mean_clicks, reports[0].mean_clicks - 5.0)

    def test_concurrent_cache_and_book_reload_thread_safety(self) -> None:
        """Concurrent solve(), clear_cache(), and load_opening_book() must never raise KeyError/race."""
        shared = SnowmanSolver(use_opening_book=True)
        boards: list[BoardState] = [BoardState()]
        for c in (rc_to_idx(1, 1), rc_to_idx(1, 4), rc_to_idx(3, 1), rc_to_idx(3, 4)):
            b = BoardState()
            b.cells[c] = CellObservation(True, Rarity.GRAY, Rarity.GRAY)
            boards.append(b)
            b2 = BoardState()
            b2.cells[c] = CellObservation(True, Rarity.GRAY, Rarity.YELLOW)
            boards.append(b2)
        # Also include a complete board
        b_done = BoardState()
        for c in (0, 1, 2, 3):
            b_done.cells[c] = CellObservation(True, Rarity.YELLOW, Rarity.YELLOW)
        boards.append(b_done)

        errors: list[BaseException] = []
        stop_ev = threading.Event()

        def solver_worker(tid: int) -> None:
            try:
                for i in range(150):
                    b = boards[(tid + i) % len(boards)]
                    res = shared.solve(b, use_cache=True)
                    if not res.consistent:
                        raise AssertionError("Expected consistent board")
                    # Mutate returned list to ensure cache clones stay isolated across threads
                    res.probs[0] = -1.0
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def cache_churn_worker() -> None:
            try:
                i = 0
                while not stop_ev.is_set():
                    if i % 5 == 0:
                        shared.load_opening_book(OPENING_BOOK_PATH)
                    else:
                        shared.clear_cache()
                    i += 1
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        churn = threading.Thread(target=cache_churn_worker, daemon=True)
        workers = [threading.Thread(target=solver_worker, args=(t,)) for t in range(4)]
        churn.start()
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        stop_ev.set()
        churn.join(timeout=2.0)

        self.assertEqual(errors, [], f"Concurrent solver raised: {errors!r}")

    def test_depth2_opening_book_symmetry_bellman_and_speed(self) -> None:
        """Depth 0, 1, 2, and 3 opening book resolves under all 4 dihedral symmetries in <2ms and is Bellman-consistent."""
        t_load0 = time.perf_counter()
        book_solver = SnowmanSolver(use_opening_book=True)
        load_ms = (time.perf_counter() - t_load0) * 1000.0
        self.assertLess(load_ms, 50.0)

        book = book_solver.opening_book
        self.assertIn("", book)
        self.assertEqual(book_solver._opening_book_max_depth, 3)
        self.assertGreaterEqual(len(book), 50)
        self.assertLessEqual(len(book), 100)

        m0 = int(book[""]["best_move"])
        depth2_checked = 0
        depth3_checked = 0
        lookup_times_ms: list[float] = []

        # Depth 0 instant lookup (< 2ms)
        t0 = time.perf_counter()
        hit0 = book_solver._lookup_opening_book(BoardState())
        dt0_ms = (time.perf_counter() - t0) * 1000.0
        self.assertIsNotNone(hit0)
        lookup_times_ms.append(dt0_ms)
        self.assertLess(dt0_ms, 5.0)

        for code0 in (0, 1, 2, 3):
            bg0 = 1 if code0 >= 2 else 0
            bd0 = 1 if (code0 & 1) else 0
            key1 = f"{m0}:{bg0}:{bd0}"
            self.assertIn(key1, book)
            m1 = int(book[key1]["best_move"])
            self.assertNotEqual(m1, m0)

            matching0 = np.flatnonzero(OUTCOME_TABLE[m0] == code0)
            m0_count = float(len(matching0))
            expected_from_d2 = 1.0

            for code1 in (0, 1, 2, 3):
                bg1 = 1 if code1 >= 2 else 0
                bd1 = 1 if (code1 & 1) else 0
                matching1 = matching0[OUTCOME_TABLE[m1, matching0] == code1]
                if len(matching1) == 0:
                    continue

                # Check all 4 dihedral symmetries for this Depth-2 position
                ref_exp2: float | None = None
                m2_id: int | None = None
                for perm_idx, perm in enumerate(SYMMETRY_MAPS):
                    sym_m0 = perm[m0]
                    sym_m1 = perm[m1]
                    b2 = BoardState()
                    b2.cells[sym_m0] = CellObservation(
                        True,
                        Rarity.YELLOW if bg0 else Rarity.GRAY,
                        Rarity.YELLOW if bd0 else Rarity.GRAY,
                    )
                    b2.cells[sym_m1] = CellObservation(
                        True,
                        Rarity.YELLOW if bg1 else Rarity.GRAY,
                        Rarity.YELLOW if bd1 else Rarity.GRAY,
                    )

                    t_lk = time.perf_counter()
                    hit2 = book_solver._lookup_opening_book(b2)
                    dt_lk_ms = (time.perf_counter() - t_lk) * 1000.0
                    self.assertIsNotNone(
                        hit2, f"Missing Depth-2 book entry for ({sym_m0},{code0}) ({sym_m1},{code1})"
                    )
                    lookup_times_ms.append(dt_lk_ms)
                    self.assertLess(dt_lk_ms, 10.0)

                    res2 = book_solver.solve(b2, use_cache=False)
                    self.assertEqual(res2.solver_mode, "opening_book")
                    self.assertIsNotNone(res2.best_move)
                    self.assertFalse(b2.cells[res2.best_move.index].opened)
                    if perm_idx == 0:
                        m2_id = res2.best_move.index
                    if ref_exp2 is None:
                        ref_exp2 = res2.expected_remaining_clicks
                    else:
                        self.assertAlmostEqual(res2.expected_remaining_clicks, ref_exp2, places=6)

                assert ref_exp2 is not None and m2_id is not None
                expected_from_d2 += (float(len(matching1)) / m0_count) * ref_exp2
                depth2_checked += 1

                # Check Depth-3 children & Bellman consistency against Depth 2 across all 4 symmetries
                m1_count = float(len(matching1))
                expected_from_d3 = 1.0
                for code2 in (0, 1, 2, 3):
                    bg2 = 1 if code2 >= 2 else 0
                    bd2 = 1 if (code2 & 1) else 0
                    matching2 = matching1[OUTCOME_TABLE[m2_id, matching1] == code2]
                    if len(matching2) == 0:
                        continue

                    ref_exp3: float | None = None
                    for perm in SYMMETRY_MAPS:
                        sym_m0 = perm[m0]
                        sym_m1 = perm[m1]
                        sym_m2 = perm[m2_id]
                        b3 = BoardState()
                        b3.cells[sym_m0] = CellObservation(
                            True,
                            Rarity.YELLOW if bg0 else Rarity.GRAY,
                            Rarity.YELLOW if bd0 else Rarity.GRAY,
                        )
                        b3.cells[sym_m1] = CellObservation(
                            True,
                            Rarity.YELLOW if bg1 else Rarity.GRAY,
                            Rarity.YELLOW if bd1 else Rarity.GRAY,
                        )
                        b3.cells[sym_m2] = CellObservation(
                            True,
                            Rarity.YELLOW if bg2 else Rarity.GRAY,
                            Rarity.YELLOW if bd2 else Rarity.GRAY,
                        )

                        t_lk3 = time.perf_counter()
                        hit3 = book_solver._lookup_opening_book(b3)
                        dt_lk3_ms = (time.perf_counter() - t_lk3) * 1000.0
                        self.assertIsNotNone(
                            hit3,
                            f"Missing Depth-3 book entry for ({sym_m0},{code0}) ({sym_m1},{code1}) ({sym_m2},{code2})",
                        )
                        lookup_times_ms.append(dt_lk3_ms)
                        self.assertLess(dt_lk3_ms, 10.0)

                        res3 = book_solver.solve(b3, use_cache=False)
                        self.assertEqual(res3.solver_mode, "opening_book")
                        self.assertIsNotNone(res3.best_move)
                        self.assertFalse(b3.cells[res3.best_move.index].opened)
                        for a, nxt in zip(res3.ranked_moves, res3.ranked_moves[1:]):
                            self.assertLessEqual(
                                a.expected_remaining_clicks, nxt.expected_remaining_clicks + 1e-6
                            )
                        if ref_exp3 is None:
                            ref_exp3 = res3.expected_remaining_clicks
                        else:
                            self.assertAlmostEqual(res3.expected_remaining_clicks, ref_exp3, places=6)

                    assert ref_exp3 is not None
                    expected_from_d3 += (float(len(matching2)) / m1_count) * ref_exp3
                    depth3_checked += 1

                # Verify Bellman consistency between Depth 2 and Depth 3
                self.assertAlmostEqual(ref_exp2, expected_from_d3, places=2)

            # Verify Bellman consistency between Depth 1 and Depth 2
            self.assertAlmostEqual(float(book[key1]["expected_clicks"]), expected_from_d2, places=2)

        self.assertGreaterEqual(depth2_checked, 10)
        self.assertGreaterEqual(depth3_checked, 40)
        p95_lookup_ms = float(np.percentile(lookup_times_ms, 95))
        self.assertLess(p95_lookup_ms, 2.0, f"Depth 0-3 p95 lookup {p95_lookup_ms:.3f}ms >= 2ms")

    def test_selective_3ply_midgame_and_endgame_consistency(self) -> None:
        """Selective 3-ply triggers cleanly on midgame states (EXACT_LIMIT < |S| <= 600) and stays monotonic."""
        # Find a deterministic midgame board with 120 <= |S| <= 500 and k_rem >= 2
        s_probe = SnowmanSolver(use_opening_book=True)
        mid_board: BoardState | None = None
        for h in (42, 137, 500, 1234, 2026):
            b = BoardState()
            for _ in range(10):
                res = s_probe.solve(b, use_cache=False)
                if 100 <= res.num_hypotheses <= 550 and res.remaining_legendaries >= 2:
                    mid_board = b.copy()
                    break
                if res.best_move is None:
                    break
                c = res.best_move.index
                code = int(OUTCOME_TABLE[c, h])
                b.cells[c] = CellObservation(
                    True,
                    Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                    Rarity.YELLOW if (code & 1) else Rarity.GRAY,
                )
            if mid_board is not None:
                break
        self.assertIsNotNone(mid_board, "Failed to construct midgame state in (100..550)")
        assert mid_board is not None

        s = SnowmanSolver(use_opening_book=False)
        self.assertEqual(s.EXACT_LIMIT_K2, 38)
        self.assertEqual(s.EXACT_LIMIT_K3, 22)

        s.USE_3PLY_SELECTIVE = True
        r3 = s.solve(mid_board, use_cache=True)
        self.assertTrue(r3.consistent)
        self.assertEqual(r3.solver_mode, "lookahead_3ply")
        self.assertIsNotNone(r3.best_move)
        self.assertFalse(mid_board.cells[r3.best_move.index].opened)
        self.assertAlmostEqual(sum(r3.probs), float(NUM_LEGENDARIES), places=8)
        for a, nxt in zip(r3.ranked_moves, r3.ranked_moves[1:]):
            self.assertLessEqual(a.expected_remaining_clicks, nxt.expected_remaining_clicks + 1e-6)

        # Switching USE_3PLY_SELECTIVE off must invalidate cache and switch to lookahead_2ply
        s.USE_3PLY_SELECTIVE = False
        r2 = s.solve(mid_board, use_cache=True)
        self.assertEqual(r2.solver_mode, "lookahead_2ply")
        self.assertIsNotNone(r2.best_move)
        self.assertFalse(mid_board.cells[r2.best_move.index].opened)
        for p3, p2 in zip(r3.probs, r2.probs):
            self.assertAlmostEqual(p3, p2, places=8)

    def test_exact_weighted_endgame_matches_uniform_dp(self) -> None:
        """Exact weighted Bellman DP under uniform weights must match exact uniform DP."""
        s_uniform = SnowmanSolver(use_opening_book=False)
        s_weighted = SnowmanSolver(
            use_opening_book=False,
            prior_weights=np.ones(len(ALL_HYPOTHESES), dtype=np.float64),
        )
        rng = random.Random(31415)
        checked = 0
        for _ in range(12):
            h = rng.randrange(len(ALL_HYPOTHESES))
            b = BoardState()
            while not b.is_complete:
                ru = s_uniform.solve(b, use_cache=False)
                if ru.solver_mode == "exact_endgame" and (
                    ru.num_hypotheses <= s_weighted.EXACT_WEIGHTED_LIMIT
                    or ru.remaining_legendaries == 1
                ):
                    rw = s_weighted.solve(b, use_cache=False)
                    self.assertEqual(rw.solver_mode, "adaptive_exact")
                    self.assertIsNotNone(rw.best_move)
                    self.assertAlmostEqual(
                        rw.best_move.expected_remaining_clicks,
                        ru.best_move.expected_remaining_clicks,
                        places=6,
                    )
                    if ru.runner_up is not None and rw.runner_up is not None:
                        self.assertAlmostEqual(
                            rw.runner_up.expected_remaining_clicks,
                            ru.runner_up.expected_remaining_clicks,
                            places=5,
                        )
                    checked += 1
                c = ru.best_move.index
                code = int(OUTCOME_TABLE[c, h])
                b.cells[c] = CellObservation(
                    True,
                    Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                    Rarity.YELLOW if (code & 1) else Rarity.GRAY,
                )
        self.assertGreaterEqual(checked, 15)

    def test_exact_weighted_endgame_skewed_dp_beats_naive_and_falls_back(self) -> None:
        """Under skewed weights, adaptive_exact matches unpruned weighted DP and beats uniform/naive moves."""
        # 1. Construct a k_rem == 1 endgame with m >= 5 remaining candidates, then place 96% weight
        # on ONE hypothesis whose yellow cell is NOT the uniform-optimal radar/split move.
        b_skew = BoardState()
        # Open 3 yellows at (0,0)=0, (0,2)=2, (0,4)=4 with non-yellow borders (no adjacent yellows)
        # and mark their neighbors so only bottom-row isolated cells remain possible.
        fixed_yellows = (0, 2, 4)
        # Pick a hypothesis containing (0, 2, 4) and cell 24=(4,0)
        cand_hyps = [
            idx
            for idx in range(len(ALL_HYPOTHESES))
            if (int(ALL_HYPOTHESES[idx]) & ((1 << 0) | (1 << 2) | (1 << 4)))
            == ((1 << 0) | (1 << 2) | (1 << 4))
        ]
        # Build board by revealing (0, 2, 4) and rows 1..2 as non-yellow using a hypothesis with 4th yellow at 29=(4,5)
        h_target = next(i for i in cand_hyps if (int(ALL_HYPOTHESES[i]) >> 29) & 1)
        for c in (0, 2, 4, 1, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17):
            code = int(OUTCOME_TABLE[c, h_target])
            b_skew.cells[c] = CellObservation(
                True,
                Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                Rarity.YELLOW if (code & 1) else Rarity.GRAY,
            )

        active = self.solver.filter_hypotheses(b_skew)
        self.assertGreaterEqual(len(active), 6)
        self.assertIn(h_target, active)

        # Uniform optimal move on rows 3..4 prefers an interior radar cell (e.g. row 3/4 with 3 neighbors),
        # NOT corner cell 29=(4,5)!
        res_u = self.solver.solve(b_skew, use_cache=False)
        self.assertEqual(res_u.solver_mode, "exact_endgame")
        self.assertIsNotNone(res_u.best_move)
        self.assertNotEqual(res_u.best_move.index, 29)

        # Put 96% posterior weight on h_target (4th yellow at corner 29=(4,5))
        skew_prior = np.full(len(ALL_HYPOTHESES), 1e-4, dtype=np.float64)
        skew_prior[h_target] = 1.0
        s_skew = SnowmanSolver(use_opening_book=False, prior_weights=skew_prior)
        res_w = s_skew.solve(b_skew, use_cache=False)
        self.assertEqual(res_w.solver_mode, "adaptive_exact")
        self.assertIsNotNone(res_w.best_move)
        # Exact weighted solver must immediately pick corner 29=(4,5) with E[clicks] ~ 1.04!
        self.assertEqual(res_w.best_move.index, 29)
        self.assertLess(res_w.best_move.expected_remaining_clicks, 1.15)
        # Verify it strictly beats the uniform-optimal move evaluated under the same skewed prior
        uniform_move_idx = res_u.best_move.index
        uniform_cand_in_w = next(m for m in res_w.ranked_moves if m.index == uniform_move_idx)
        self.assertLess(
            res_w.best_move.expected_remaining_clicks,
            uniform_cand_in_w.expected_remaining_clicks - 0.5,
        )

        # 2. Verify exact parity against unpruned weighted Bellman DP under arbitrary lognormal weights
        def unpruned_weighted_dp(state_mask, k_rem, avail_cells, buckets, weights, memo):
            if k_rem <= 0:
                return 0.0
            if state_mask.bit_count() == 1:
                return float(k_rem)
            key = (state_mask, k_rem)
            if key in memo:
                return memo[key]
            tot = 0.0
            x = state_mask
            while x:
                lsb = x & -x
                tot += weights[lsb.bit_length() - 1]
                x ^= lsb
            forced = [c for c in avail_cells if (state_mask & buckets[c][4]) == state_mask]
            if len(forced) >= k_rem:
                memo[key] = float(k_rem)
                return float(k_rem)
            iter_cells = forced if forced else avail_cells
            best_v = 1e9
            for c in iter_cells:
                b0, b1, b2, b3, _ = buckets[c]
                s0, s1, s2, s3 = state_mask & b0, state_mask & b1, state_mask & b2, state_mask & b3
                if (s0 != 0) + (s1 != 0) + (s2 != 0) + (s3 != 0) <= 1 and not forced:
                    continue
                next_avail = [u for u in avail_cells if u != c]
                acc = 1.0
                for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                    if not sub_s:
                        continue
                    w_sub = 0.0
                    xx = sub_s
                    while xx:
                        lsb = xx & -xx
                        w_sub += weights[lsb.bit_length() - 1]
                        xx ^= lsb
                    nk = k_rem - dk
                    if nk <= 0:
                        continue
                    acc += (w_sub / tot) * unpruned_weighted_dp(
                        sub_s, nk, next_avail, buckets, weights, memo
                    )
                if acc < best_v:
                    best_v = acc
            memo[key] = best_v
            return best_v

        np_rng = np.random.default_rng(2026)
        rand_w = np_rng.lognormal(mean=0.0, sigma=2.0, size=len(ALL_HYPOTHESES))
        s_rand = SnowmanSolver(use_opening_book=False, prior_weights=rand_w)
        rng = random.Random(2026)
        verified_dp = 0
        for _ in range(8):
            h = rng.randrange(len(ALL_HYPOTHESES))
            b = BoardState()
            while not b.is_complete:
                rw = s_rand.solve(b, use_cache=False)
                if rw.solver_mode == "adaptive_exact" and rw.num_hypotheses <= 12:
                    act = s_rand.filter_hypotheses(b)
                    local_out = OUTCOME_TABLE[:, act]
                    lw = rand_w[act]
                    lw = lw / lw.sum()
                    unopened = [i for i, obs in enumerate(b.cells) if not obs.opened]
                    full_mask, buckets = s_rand._build_bitmask_buckets(local_out, unopened)
                    v_true = unpruned_weighted_dp(
                        full_mask, rw.remaining_legendaries, unopened, buckets, lw.tolist(), {}
                    )
                    self.assertAlmostEqual(
                        rw.best_move.expected_remaining_clicks, v_true, places=6
                    )
                    verified_dp += 1
                c = rw.best_move.index
                code = int(OUTCOME_TABLE[c, h])
                b.cells[c] = CellObservation(
                    True,
                    Rarity.YELLOW if code >= 2 else Rarity.GRAY,
                    Rarity.YELLOW if (code & 1) else Rarity.GRAY,
                )
        self.assertGreaterEqual(verified_dp, 8)

        # 3. Exhausting EXACT_NODE_BUDGET under weighted prior falls back cleanly to adaptive_2ply
        s_tiny = SnowmanSolver(use_opening_book=False, prior_weights=skew_prior)
        s_tiny.EXACT_NODE_BUDGET = 2
        res_fb = s_tiny.solve(b_skew, use_cache=False)
        self.assertTrue(res_fb.consistent)
        self.assertIsNotNone(res_fb.best_move)
        self.assertEqual(res_fb.solver_mode, "adaptive_2ply")


if __name__ == "__main__":
    unittest.main()

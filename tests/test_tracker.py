"""Unit tests for StateTracker: debounce, anti-tooltip occlusion, consistency guard, card lifecycle."""

from __future__ import annotations

import unittest

from solver.engine import SnowmanSolver
from solver.models import NUM_CELLS, CellObservation, Rarity, rc_to_idx
from vision.cell_classifier import CellDebugInfo
from vision.state_tracker import StateTracker


def _make_info(
    opened: bool = False,
    bg: Rarity = Rarity.UNKNOWN,
    border: Rarity = Rarity.UNKNOWN,
    conf: float = 0.95,
    occluded: bool = False,
    valid: bool = True,
) -> CellDebugInfo:
    return CellDebugInfo(
        observation=CellObservation(opened=opened, bg=bg, border=border, confidence=conf, occluded=occluded),
        bg_hsv=(0.0, 0.0, 0.0),
        border_counts=(0, 0, 0),
        border_mean_v=150.0,
        corner_spread=5.0,
        valid_lottery_cell=valid,
    )


def _fresh_frame() -> list[CellDebugInfo]:
    return [_make_info(opened=False) for _ in range(NUM_CELLS)]


def _make_consistent_frame(
    yellows: list[tuple[int, int]],
    opened_indices: set[int],
) -> list[CellDebugInfo]:
    """Build a mathematically consistent frame with exact orthogonal yellow borders."""
    yellow_set = {rc_to_idx(r, c) for r, c in yellows}
    frame = _fresh_frame()
    for idx in opened_indices:
        r, c = divmod(idx, 6)
        is_y = idx in yellow_set
        has_y_nb = any(
            0 <= r + dr < 5 and 0 <= c + dc < 6 and rc_to_idx(r + dr, c + dc) in yellow_set
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))
        )
        frame[idx] = _make_info(
            True,
            Rarity.YELLOW if is_y else Rarity.GRAY,
            Rarity.YELLOW if has_y_nb else Rarity.GRAY,
        )
    return frame


class TestStateTracker(unittest.TestCase):
    def setUp(self) -> None:
        self.solver = SnowmanSolver(use_opening_book=False)
        self.tracker = StateTracker(self.solver, debounce_frames=2)

    def test_debounce_requires_two_frames(self) -> None:
        f = _fresh_frame()
        f[rc_to_idx(1, 1)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        # Frame 1: not yet committed
        u1 = self.tracker.process_frame(f, 30)
        self.assertTrue(u1.lottery_visible)
        self.assertFalse(u1.board_changed)
        self.assertFalse(u1.board.cell(1, 1).opened)
        # Frame 2: committed!
        u2 = self.tracker.process_frame(f, 30)
        self.assertTrue(u2.board_changed)
        self.assertTrue(u2.board.cell(1, 1).opened)

    def test_tooltip_occlusion_preserves_opened_cells(self) -> None:
        f = _fresh_frame()
        for r, c in [(1, 1), (1, 2), (2, 2)]:
            f[rc_to_idx(r, c)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        self.tracker.process_frame(f, 30)
        self.tracker.process_frame(f, 30)
        self.assertEqual(self.tracker.board.opened_count, 3)

        # Now simulate a hover tooltip occluding 5 cells (including all 3 opened cells!)
        f_occ = _fresh_frame()
        for idx in (rc_to_idx(1, 1), rc_to_idx(1, 2), rc_to_idx(2, 2), rc_to_idx(2, 3), rc_to_idx(3, 3)):
            f_occ[idx] = _make_info(opened=False, conf=0.1, occluded=True, valid=False)
        upd = self.tracker.process_frame(f_occ, 25)
        self.assertTrue(upd.lottery_visible)
        # Previously opened cells MUST remain preserved!
        self.assertEqual(upd.board.opened_count, 3)
        self.assertTrue(upd.board.cell(1, 1).opened)
        self.assertTrue(upd.board.cell(1, 2).opened)
        self.assertTrue(upd.board.cell(2, 2).opened)

    def test_auto_reveal_counts_actual_clicks_not_30(self) -> None:
        # Simulate player opening 9 cells (including 3 yellows), then clicking the 4th yellow
        # which immediately auto-reveals all 30 cells on screen.
        yellows = [(0, 0), (0, 2), (0, 4), (4, 5)]
        opened_9 = {rc_to_idx(r, c) for r, c in [(0, 0), (0, 2), (0, 4), (2, 0), (2, 2), (2, 4), (4, 0), (4, 2), (4, 4)]}
        f = _make_consistent_frame(yellows, opened_9)
        self.tracker.process_frame(f, 30)
        self.tracker.process_frame(f, 30)
        self.assertEqual(self.tracker.board.opened_count, 9)
        self.assertEqual(self.tracker.board.found_legendaries, 3)

        # Next click hits 4th yellow at (4,5) -> game auto-reveals all 30 cells!
        f_win = _make_consistent_frame(yellows, set(range(NUM_CELLS)))
        self.tracker.process_frame(f_win, 30)
        upd = self.tracker.process_frame(f_win, 30)
        self.assertEqual(upd.completed_card_clicks, 10)  # 9 + 1 = 10 actual clicks, NOT 30!
        self.assertTrue(self.solver.solve(upd.board, use_cache=False).consistent)

    def test_new_card_reset_and_auto_hide(self) -> None:
        f = _fresh_frame()
        for c in range(5):
            f[rc_to_idx(2, c)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        self.tracker.process_frame(f, 30)
        self.tracker.process_frame(f, 30)
        self.assertEqual(self.tracker.board.opened_count, 5)

        # New empty card appears (5 previously opened cells cleanly turn back to unopened blue)
        fresh = _fresh_frame()
        self.tracker.process_frame(fresh, 30)
        upd = self.tracker.process_frame(fresh, 30)
        self.assertTrue(upd.board_changed)
        self.assertEqual(upd.board.opened_count, 0)

        # Player closes lottery menu -> valid_count drops to 0 for 4 frames -> auto-hide!
        empty_infos = [_make_info(opened=False, occluded=True, valid=False) for _ in range(NUM_CELLS)]
        for _ in range(4):
            upd = self.tracker.process_frame(empty_infos, 0)
        self.assertFalse(upd.lottery_visible)

    def test_conflict_recovery_unsticks_misclassified_opened_cell(self) -> None:
        # Frames 1-2: cell (0,0) misclassified as G/G with high confidence 0.88 and locked
        f_bad = _fresh_frame()
        f_bad[rc_to_idx(0, 0)] = _make_info(True, Rarity.GRAY, Rarity.GRAY, conf=0.88)
        self.tracker.process_frame(f_bad, 30)
        u2 = self.tracker.process_frame(f_bad, 30)
        self.assertTrue(u2.board.cell(0, 0).opened)
        self.assertEqual(u2.board.cell(0, 0).border, Rarity.GRAY)

        # Now (0,1) opens as YELLOW (contradicting (0,0)=G/G!), and (0,0) reads cleanly as G/Y (0.90)
        f_true = _fresh_frame()
        f_true[rc_to_idx(0, 0)] = _make_info(True, Rarity.GRAY, Rarity.YELLOW, conf=0.90)
        f_true[rc_to_idx(0, 1)] = _make_info(True, Rarity.YELLOW, Rarity.GRAY, conf=0.95)

        recovered = None
        for _ in range(8):
            upd = self.tracker.process_frame(f_true, 30)
            if upd.board_changed and upd.board.cell(0, 1).opened:
                recovered = upd
                break

        self.assertIsNotNone(recovered, "Tracker remained permanently deadlocked after misread cell!")
        self.assertFalse(recovered.conflict_warning)
        self.assertEqual(recovered.board.cell(0, 0).border, Rarity.YELLOW)
        self.assertEqual(recovered.board.cell(0, 1).bg, Rarity.YELLOW)

    def test_conflict_recovery_unsticks_false_opened_cell(self) -> None:
        # Frames 1-2: unopened cell (0,0) was falsely locked as opened G/G
        f_bad = _fresh_frame()
        f_bad[rc_to_idx(0, 0)] = _make_info(True, Rarity.GRAY, Rarity.GRAY, conf=0.85)
        self.tracker.process_frame(f_bad, 30)
        self.tracker.process_frame(f_bad, 30)
        self.assertTrue(self.tracker.board.cell(0, 0).opened)

        # Now (0,0) is cleanly unopened blue AND (0,1) is YELLOW (mathematically contradicts (0,0)=G/G!)
        f_true = _fresh_frame()
        f_true[rc_to_idx(0, 1)] = _make_info(True, Rarity.YELLOW, Rarity.GRAY, conf=0.95)

        recovered = None
        for _ in range(8):
            upd = self.tracker.process_frame(f_true, 30)
            if upd.board_changed and upd.board.cell(0, 1).opened:
                recovered = upd
                break

        self.assertIsNotNone(recovered, "Tracker failed to recover from a falsely opened cell!")
        self.assertFalse(recovered.board.cell(0, 0).opened)
        self.assertTrue(recovered.board.cell(0, 1).opened)
        self.assertEqual(recovered.board.cell(0, 1).bg, Rarity.YELLOW)

    def test_sustained_reclassification_self_heals_without_conflict(self) -> None:
        # (1,1) locked as G/G (0.85), then consistently reads G/Y (0.88, < 0.85 + 0.12)
        f1 = _fresh_frame()
        f1[rc_to_idx(1, 1)] = _make_info(True, Rarity.GRAY, Rarity.GRAY, conf=0.85)
        self.tracker.process_frame(f1, 30)
        self.tracker.process_frame(f1, 30)
        self.assertEqual(self.tracker.board.cell(1, 1).border, Rarity.GRAY)

        f2 = _fresh_frame()
        f2[rc_to_idx(1, 1)] = _make_info(True, Rarity.GRAY, Rarity.YELLOW, conf=0.88)
        for _ in range(4):
            upd = self.tracker.process_frame(f2, 30)
        self.assertEqual(upd.board.cell(1, 1).border, Rarity.YELLOW)

    def test_five_yellows_rejected_as_impossible(self) -> None:
        f = _fresh_frame()
        for r, c in [(0, 0), (0, 2), (0, 4), (2, 0), (2, 2)]:
            f[rc_to_idx(r, c)] = _make_info(True, Rarity.YELLOW, Rarity.GRAY)
        self.tracker.process_frame(f, 30)
        u2 = self.tracker.process_frame(f, 30)
        self.assertFalse(u2.board_changed)
        self.assertEqual(u2.board.found_legendaries, 0)

    def test_direct_fourth_yellow_without_auto_reveal_does_not_false_reset(self) -> None:
        # Player opens 7 cells (3 yellows), then directly opens 8th cell (4th yellow) WITHOUT auto-reveal
        f = _fresh_frame()
        for r, c in [(0, 0), (0, 2), (0, 4)]:
            f[rc_to_idx(r, c)] = _make_info(True, Rarity.YELLOW, Rarity.GRAY)
        for r, c in [(2, 0), (2, 2), (2, 4), (4, 0)]:
            f[rc_to_idx(r, c)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        self.tracker.process_frame(f, 30)
        self.tracker.process_frame(f, 30)

        f[rc_to_idx(4, 5)] = _make_info(True, Rarity.YELLOW, Rarity.GRAY)
        self.tracker.process_frame(f, 30)
        u_done = self.tracker.process_frame(f, 30)
        self.assertEqual(u_done.completed_card_clicks, 8)
        self.assertTrue(u_done.board.is_complete)

        # Staying on the same 8-opened completed card (22 cells unopened!) must NOT false-reset!
        for _ in range(5):
            u_stay = self.tracker.process_frame(f, 30)
            self.assertTrue(u_stay.board.is_complete)
            self.assertEqual(u_stay.board.opened_count, 8)
            self.assertIsNone(u_stay.completed_card_clicks)

        # Genuinely switching to a fresh card DOES reset cleanly
        fresh = _fresh_frame()
        self.tracker.process_frame(fresh, 30)
        u_reset = self.tracker.process_frame(fresh, 30)
        self.assertTrue(u_reset.board_changed)
        self.assertEqual(u_reset.board.opened_count, 0)

    def test_late_game_28_29_30_clicks_exact_accounting(self) -> None:
        # Scenario A: 28 opened (3 yellows) -> 29 opened (3 yellows) -> 30 opened (4th yellow) == 30 clicks!
        yellows = [(0, 0), (0, 2), (0, 4), (4, 5)]
        yellow_set = {rc_to_idx(r, c) for r, c in yellows}
        non_yellows = [i for i in range(NUM_CELLS) if i not in yellow_set]

        def make_board_frame(opened_indices: set[int]) -> list[CellDebugInfo]:
            # Compute mathematically exact borders for the 4 yellows
            frame = _fresh_frame()
            for idx in opened_indices:
                r, c = divmod(idx, 6)
                is_y = idx in yellow_set
                has_y_nb = any(
                    0 <= r + dr < 5 and 0 <= c + dc < 6 and rc_to_idx(r + dr, c + dc) in yellow_set
                    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))
                )
                frame[idx] = _make_info(
                    True,
                    Rarity.YELLOW if is_y else Rarity.GRAY,
                    Rarity.YELLOW if has_y_nb else Rarity.GRAY,
                )
            return frame

        # Step 1: 28 opened (3 yellows + 25 non-yellows)
        opened_28 = {rc_to_idx(*p) for p in yellows[:3]} | set(non_yellows[:25])
        f28 = make_board_frame(opened_28)
        self.tracker.process_frame(f28, 30)
        self.tracker.process_frame(f28, 30)
        self.assertEqual(self.tracker.board.opened_count, 28)

        # Step 2: 29 opened (3 yellows + 26 non-yellows)
        opened_29 = opened_28 | {non_yellows[25]}
        f29 = make_board_frame(opened_29)
        self.tracker.process_frame(f29, 30)
        self.tracker.process_frame(f29, 30)
        self.assertEqual(self.tracker.board.opened_count, 29)

        # Step 3: 30 opened (4th yellow on the 30th click!) -> MUST report 30, NOT 28!
        opened_30 = set(range(NUM_CELLS))
        f30 = make_board_frame(opened_30)
        self.tracker.process_frame(f30, 30)
        u30 = self.tracker.process_frame(f30, 30)
        self.assertEqual(u30.completed_card_clicks, 30)

        # Scenario B: 25 opened (3 yellows) -> fast clicks 2 non-yellows + 1 yellow (28 opened, 2 still unopened!)
        t2 = StateTracker(self.solver, debounce_frames=2)
        opened_25 = {rc_to_idx(*p) for p in yellows[:3]} | set(non_yellows[:22])
        f25 = make_board_frame(opened_25)
        t2.process_frame(f25, 30)
        t2.process_frame(f25, 30)

        opened_28_win = opened_25 | {non_yellows[22], non_yellows[23], rc_to_idx(*yellows[3])}
        f28_win = make_board_frame(opened_28_win)
        t2.process_frame(f28_win, 30)
        u28_win = t2.process_frame(f28_win, 30)
        self.assertEqual(u28_win.completed_card_clicks, 28)

    def test_mid_card_start_fast_two_yellows_and_startup_occluded_complete(self) -> None:
        yellows = [(0, 0), (0, 2), (0, 4), (4, 5)]

        # 1. Start on an already-completed card with 3 cells occluded (27 opened, 4 yellows) -> NO bogus log!
        t_done = StateTracker(self.solver, debounce_frames=2)
        f_comp = _make_consistent_frame(yellows, set(range(NUM_CELLS)))
        for idx in (1, 2, 3):
            f_comp[idx] = _make_info(False, conf=0.1, occluded=True, valid=False)
        u1 = t_done.process_frame(f_comp, 27)
        self.assertIsNone(u1.completed_card_clicks)
        u2 = t_done.process_frame(f_comp, 27)
        self.assertIsNone(u2.completed_card_clicks)

        # 2. Fast opening 2 yellows in one burst + auto-reveal (10 opened, 2 found -> 30 opened, 4 found == 12 clicks)
        t_fast = StateTracker(self.solver, debounce_frames=2)
        opened_10 = {
            rc_to_idx(r, c)
            for r, c in [(0, 0), (0, 2), (2, 0), (2, 2), (2, 4), (3, 0), (3, 2), (3, 4), (4, 0), (4, 2)]
        }
        f10 = _make_consistent_frame(yellows, opened_10)
        t_fast.process_frame(f10, 30)
        t_fast.process_frame(f10, 30)

        f_all = _make_consistent_frame(yellows, set(range(NUM_CELLS)))
        t_fast.process_frame(f_all, 30)
        u_win = t_fast.process_frame(f_all, 30)
        self.assertEqual(u_win.completed_card_clicks, 12)
        self.assertTrue(self.solver.solve(u_win.board, use_cache=False).consistent)

    def test_inconsistent_four_yellow_board_rejected_and_recovered(self) -> None:
        # Cross-module contract: StateTracker must reject inconsistent 4-yellow completion frames
        # (matching SnowmanSolver.solve()) instead of locking a broken board as complete.
        yellows = [(0, 0), (0, 2), (0, 4), (4, 5)]
        opened_9 = {
            rc_to_idx(r, c)
            for r, c in [(0, 0), (0, 2), (0, 4), (2, 0), (2, 2), (2, 4), (4, 0), (4, 2), (4, 4)]
        }
        f9 = _make_consistent_frame(yellows, opened_9)
        self.tracker.process_frame(f9, 30)
        self.tracker.process_frame(f9, 30)
        self.assertEqual(self.tracker.board.opened_count, 9)

        # Transient inconsistent auto-reveal frame: (0,1) wrongly reads G/G despite neighboring (0,0) & (0,2) yellows
        f_bad_win = _make_consistent_frame(yellows, set(range(NUM_CELLS)))
        f_bad_win[rc_to_idx(0, 1)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        self.tracker.process_frame(f_bad_win, 30)
        u_rej = self.tracker.process_frame(f_bad_win, 30)
        self.assertFalse(u_rej.board_changed)
        self.assertFalse(u_rej.board.is_complete)
        self.assertIsNone(u_rej.completed_card_clicks)

        # Once the clean, consistent auto-reveal frame arrives, tracker commits and solver agrees!
        f_good_win = _make_consistent_frame(yellows, set(range(NUM_CELLS)))
        u_ok1 = self.tracker.process_frame(f_good_win, 30)
        u_ok2 = self.tracker.process_frame(f_good_win, 30)
        logged = [u.completed_card_clicks for u in (u_ok1, u_ok2) if u.completed_card_clicks is not None]
        self.assertEqual(logged, [10])
        self.assertTrue(u_ok2.board.is_complete)
        self.assertEqual(u_ok2.board.opened_count, NUM_CELLS)
        res = self.solver.solve(u_ok2.board, use_cache=False)
        self.assertTrue(res.consistent)
        self.assertEqual(res.solver_mode, "complete")

    def test_small_card_tab_switch_reset_hide_clears_pending_and_manual_bounds(self) -> None:
        # Open 2 cells
        f2 = _fresh_frame()
        f2[rc_to_idx(1, 1)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        f2[rc_to_idx(1, 2)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        self.tracker.process_frame(f2, 30)
        self.tracker.process_frame(f2, 30)
        self.assertEqual(self.tracker.board.opened_count, 2)

        # Clean switch to empty tab (all 2 cells cleanly unopened blue for 3 frames) -> resets cleanly!
        fresh = _fresh_frame()
        for _ in range(3):
            upd = self.tracker.process_frame(fresh, 30)
        self.assertEqual(upd.board.opened_count, 0)

        # Start 1-frame pending open, then hide lottery for 4 frames -> pending must clear!
        f_one = _fresh_frame()
        f_one[rc_to_idx(2, 2)] = _make_info(True, Rarity.GRAY, Rarity.GRAY)
        self.tracker.process_frame(f_one, 30)
        self.assertFalse(self.tracker.board.cell(2, 2).opened)

        empty_infos = [_make_info(False, occluded=True, valid=False) for _ in range(NUM_CELLS)]
        for _ in range(4):
            self.tracker.process_frame(empty_infos, 0)
        self.assertFalse(self.tracker.lottery_visible)

        # Single glitch frame upon reappearing must NOT immediately commit (requires full 2 frames again)
        u_back = self.tracker.process_frame(f_one, 30)
        self.assertFalse(u_back.board.cell(2, 2).opened)

        # Manual cell bounds guard
        with self.assertRaises(IndexError):
            self.tracker.set_manual_cell(-1, CellObservation(opened=True, bg=Rarity.GRAY, border=Rarity.GRAY))
        with self.assertRaises(IndexError):
            self.tracker.set_manual_cell(NUM_CELLS, CellObservation(opened=True, bg=Rarity.GRAY, border=Rarity.GRAY))


if __name__ == "__main__":
    unittest.main()

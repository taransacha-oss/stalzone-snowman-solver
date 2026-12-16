"""Unit and integration tests for BoardAnalyticsStore, PatternAnalyzer, and Adaptive Prior Solver."""

from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

from config import AppConfig
from solver.engine import ALL_HYPOTHESES, SnowmanSolver
from solver.models import NUM_CELLS, BoardState, CellObservation, Rarity
from storage.analytics_store import BoardAnalyticsRecord, BoardAnalyticsStore, MoveTrace
from storage.pattern_analyzer import (
    NULL_MOMENTS,
    analyze_boards,
    build_empirical_prior_weights,
    evaluate_adaptive_prior_cv,
    yellows_to_hyp_index,
)
from storage.stats_store import StatsStore
from ui.control_window import ControlWindow
from ui.tray import create_app_icon

_APP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _APP
    inst = QApplication.instance()
    if inst is None:
        _APP = QApplication([])
        return _APP
    return inst  # type: ignore[return-value]


class TestAnalyticsAndAdaptivePrior(unittest.TestCase):
    def test_exact_null_moments(self) -> None:
        # Exact analytical expectations on 5x6 with 4 yellows:
        # 49 orthogonal edges * (4*3)/(30*29) = 49 * 12 / 870 = 0.67586207
        self.assertAlmostEqual(NULL_MOMENTS["adj_pairs"][0], 49.0 * 12.0 / 870.0, places=5)
        self.assertAlmostEqual(NULL_MOMENTS["corners"][0], 4.0 * 4.0 / 30.0, places=5)
        self.assertAlmostEqual(NULL_MOMENTS["edges"][0], 14.0 * 4.0 / 30.0, places=5)
        self.assertAlmostEqual(NULL_MOMENTS["interior"][0], 12.0 * 4.0 / 30.0, places=5)

    def test_store_roundtrip_enrich_dedupe_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "analytics.json"
            st = BoardAnalyticsStore(p)

            # Invalid yellow count rejected
            self.assertIsNone(st.add_board([0, 1, 2], clicks_used=10))

            rec = st.add_board(
                yellow_indices=[29, 6, 9, 23],
                clicks_used=12,
                mode="turbovik",
                red_indices=[7, 8],
                full_reveal_seen=False,
                move_history=[MoveTrace(step=1, cell=7, bg="red", border="yellow", prob_before=0.1333, was_solver_best=True)],
                solver_replay_clicks=11,
                duration_sec=18.5,
                source="live",
            )
            self.assertIsNotNone(rec)
            self.assertEqual(rec.yellow_indices, [6, 9, 23, 29])
            self.assertEqual(rec.coals_spent, 120)

            # Duplicate save within 15s deduplicates and enriches full reveal
            rec2 = st.add_board(
                yellow_indices=[6, 9, 23, 29],
                clicks_used=12,
                mode="turbovik",
                red_indices=[7, 8, 10, 16, 22],
                full_reveal_seen=True,
                source="live",
            )
            self.assertEqual(len(st.records), 1)
            self.assertTrue(rec2.full_reveal_seen)
            self.assertEqual(rec2.red_indices, [7, 8, 10, 16, 22])

            # Reload from disk
            st2 = BoardAnalyticsStore(p)
            self.assertEqual(len(st2.records), 1)
            self.assertEqual(st2.records[0].yellow_indices, [6, 9, 23, 29])
            self.assertEqual(st2.records[0].move_history[0].was_solver_best, True)

            # Export JSON & CSV
            j_out = Path(td) / "export.json"
            c_out = Path(td) / "export.csv"
            st2.export_json(j_out)
            st2.export_csv(c_out)
            self.assertTrue(j_out.exists() and j_out.stat().st_size > 50)
            self.assertTrue(c_out.exists() and "yellow_coords" in c_out.read_text(encoding="utf-8-sig"))

            # Corrupt recovery
            p.write_text("{bad json", encoding="utf-8")
            st3 = BoardAnalyticsStore(p)
            self.assertEqual(len(st3.records), 0)
            self.assertTrue(p.with_name(p.name + ".corrupt").exists())

    def test_pattern_analyzer_detects_biased_generator(self) -> None:
        rng = random.Random(99)
        # Create 45 strongly top-row biased boards (top row cells 0..5 occur ~4x more often)
        recs: list[BoardAnalyticsRecord] = []
        pool_weights = [4.5 if i < 6 else 1.0 for i in range(NUM_CELLS)]
        for _ in range(45):
            chosen: set[int] = set()
            while len(chosen) < 4:
                chosen.add(rng.choices(range(NUM_CELLS), weights=pool_weights, k=1)[0])
            recs.append(
                BoardAnalyticsRecord(
                    timestamp="2026-12-15 21:00:00",
                    mode="snowman",
                    clicks_used=11,
                    coals_spent=11,
                    yellow_indices=sorted(chosen),
                    red_indices=[i for i in range(30) if i not in chosen][:5],
                    full_reveal_seen=True,
                )
            )

        rep = analyze_boards(recs)
        self.assertEqual(rep.num_boards, 45)
        self.assertEqual(rep.full_reveal_boards, 45)
        self.assertLess(rep.cell_chi2_p, 0.05)
        self.assertTrue(rep.recommend_adaptive_prior)
        self.assertGreater(rep.row_means[0], 1.4)  # far above 0.80 uniform expectation
        self.assertEqual(rep.red_count_min, 5)
        self.assertEqual(rep.red_count_max, 5)

    def test_solver_empirical_prior_weights_and_cv_improvement(self) -> None:
        # Build biased dataset where 4 yellows always sit in the left half (cols 0..2, 15 cells)
        rng = random.Random(2026)
        left_cells = [r * 6 + c for r in range(5) for c in range(3)]
        recs: list[BoardAnalyticsRecord] = []
        for _ in range(18):
            ys = sorted(rng.sample(left_cells, 4))
            recs.append(
                BoardAnalyticsRecord(
                    timestamp="2026-12-15 21:00:00",
                    mode="snowman",
                    clicks_used=11,
                    coals_spent=11,
                    yellow_indices=ys,
                )
            )

        weights = build_empirical_prior_weights(recs, alpha=10.0)
        self.assertEqual(weights.shape, (len(ALL_HYPOTHESES),))
        self.assertAlmostEqual(float(weights.sum()), 1.0, places=9)
        self.assertGreater(float(weights.min()), 0.0)

        solver = SnowmanSolver(use_opening_book=True)
        # Validate bad weights rejected
        with self.assertRaises(ValueError):
            solver.set_prior_weights(np.zeros(10))
        with self.assertRaises(ValueError):
            bad = np.ones(len(ALL_HYPOTHESES))
            bad[0] = 0.0
            solver.set_prior_weights(bad)

        # Install empirical prior -> empty board probs must shift strongly to left half and sum to 4.0
        res_u = solver.solve(BoardState(), use_cache=True)
        self.assertEqual(res_u.solver_mode, "opening_book")

        solver.set_prior_weights(weights)
        self.assertTrue(solver.has_empirical_prior)
        res_a = solver.solve(BoardState(), use_cache=True)
        self.assertEqual(res_a.solver_mode, "adaptive_2ply")
        self.assertAlmostEqual(sum(res_a.probs), 4.0, places=5)
        left_prob_sum = sum(res_a.probs[i] for i in left_cells)
        self.assertGreater(left_prob_sum, 3.0)  # vs 2.0 uniform!
        # Optimal move under left-half bias must be inside the left half!
        self.assertIn(res_a.best_move.col, (0, 1, 2))

        # Clearing prior restores exact uniform solver cleanly (cache invalidated)
        solver.set_prior_weights(None)
        self.assertFalse(solver.has_empirical_prior)
        res_u2 = solver.solve(BoardState(), use_cache=True)
        self.assertEqual(res_u2.solver_mode, "opening_book")
        self.assertAlmostEqual(res_u2.probs[0], 4.0 / 30.0, places=5)

        # Out-of-sample K-fold CV on the strongly biased boards must show clear savings!
        cv = evaluate_adaptive_prior_cv(recs, alpha=10.0, folds=3)
        self.assertEqual(cv.num_boards, 18)
        self.assertLess(cv.adaptive_mean_clicks, cv.uniform_mean_clicks)

    def test_pattern_lab_ui_tab_renders_and_shuts_down(self) -> None:
        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            cfg = AppConfig()
            solver = SnowmanSolver(use_opening_book=True)
            stats = StatsStore(Path(td) / "stats.json")
            analytics = BoardAnalyticsStore(Path(td) / "analytics.json")
            analytics.add_board([6, 7, 8, 26], clicks_used=11, red_indices=[14, 15, 17, 20, 29], full_reveal_seen=True)

            win = ControlWindow(cfg, solver, stats, create_app_icon(), analytics_store=analytics)
            self.assertEqual(win.tabs.count(), 6)
            self.assertEqual(len(win.heatmap_labels), NUM_CELLS)
            win.tabs.setCurrentIndex(2)
            win.refresh_analytics()
            app.processEvents()
            self.assertIn("Собрано карт: 1", win.lbl_pat_header.text())
            self.assertIn("100.0%", win.heatmap_labels[6].text())
            win.shutdown()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()

"""Exact vectorized Bayesian + Expectimax solver for the 5x6 Snowman Lottery.

Mathematical foundation:
- There are C(30, 4) = 27,405 possible placements of the 4 Yellow (Legendary) cells.
- Under exchangeable placement of (Yellow, Red, Gray), Red vs Gray carries zero
  additional information about Yellow locations beyond "not Yellow".
- Each cell c partitions any active belief set S into at most 4 subsets based on
  the 2-bit observation (is_yellow(c), has_yellow_orthogonal_neighbor(c)).
- Three-tier solver:
    1. Precomputed opening book (instant <1ms for opening states).
    2. Exact memoized Bellman Expectimax with branch-and-bound pruning for |S| <= EXACT_LIMIT
       (or whenever remaining_legendaries == 1).
    3. 2-ply exact Expectimax over top candidate cells with calibrated value heuristic
       for larger mid-game states (15-50ms).
"""

from __future__ import annotations

import itertools
import json
import math
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from config import OPENING_BOOK_PATH
from solver.models import (
    COLS,
    NUM_CELLS,
    NUM_LEGENDARIES,
    ROWS,
    BoardState,
    MoveCandidate,
    Rarity,
    SolverResult,
    idx_to_rc,
    orthogonal_neighbors,
)


def _build_tables() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build exact 27,405 hypothesis bitmasks and (30, 27405) uint8 outcome lookup table."""
    hyps = np.empty(27405, dtype=np.uint32)
    i = 0
    for a, b, c, d in itertools.combinations(range(NUM_CELLS), NUM_LEGENDARIES):
        hyps[i] = (1 << a) | (1 << b) | (1 << c) | (1 << d)
        i += 1

    cell_bits = np.array([1 << c for c in range(NUM_CELLS)], dtype=np.uint32)
    adj_masks = np.zeros(NUM_CELLS, dtype=np.uint32)
    for c in range(NUM_CELLS):
        mask = 0
        for n in orthogonal_neighbors(c):
            mask |= 1 << n
        adj_masks[c] = mask

    # outcome[c, h] in {0, 1, 2, 3}:
    #   bit 1 (value 2): cell c is yellow in hypothesis h
    #   bit 0 (value 1): cell c has at least one yellow orthogonal neighbor in h
    is_y = ((hyps[None, :] & cell_bits[:, None]) != 0).astype(np.uint8)
    adj_y = ((hyps[None, :] & adj_masks[:, None]) != 0).astype(np.uint8)
    outcome_table = (is_y << 1) | adj_y  # shape (30, 27405), uint8 (~822 KB)
    return hyps, cell_bits, adj_masks, outcome_table, is_y


ALL_HYPOTHESES, CELL_BITS, ADJ_MASKS, OUTCOME_TABLE, IS_YELLOW_TABLE = _build_tables()
ALL_INDICES = np.arange(len(ALL_HYPOTHESES), dtype=np.int32)
# Exact integer counts up to 2^24 >> 27,405; enables ~0.17ms BLAS marginal probs on large belief sets
_IS_YELLOW_F32 = np.ascontiguousarray(IS_YELLOW_TABLE, dtype=np.float32)

_LB_MAX_M = 48
_CV_MAX_M = 2048
_DEFAULT_VALUE_WEIGHTS: tuple[float, float, float] = (0.62, 0.14, 0.35)


def _build_cv_tables(value_weights: tuple[float, float, float]) -> list[np.ndarray]:
    """Build lookup tables `cv[k][cnt] = cnt * V_hat(cnt, k)` for O(1) vectorized 1-ply scoring."""
    w_log, w_klog, w_const = value_weights
    cnts = np.arange(_CV_MAX_M + 1, dtype=np.float64)
    safe_cnts = np.maximum(cnts, 1.0)
    log2_cnts = np.log2(safe_cnts)
    tables: list[np.ndarray] = [np.zeros(_CV_MAX_M + 1, dtype=np.float64)]
    for k in range(1, NUM_LEGENDARIES + 1):
        v = float(k) + w_log * log2_cnts + w_klog * (k * log2_cnts * 0.1) + w_const
        cv = cnts * v
        cv[0] = 0.0
        cv[1] = float(k)
        if k == 1:
            cv[2] = 3.0  # 2 * 1.5
        tables.append(cv)
    return tables


_DEFAULT_CV_TABLES = _build_cv_tables(_DEFAULT_VALUE_WEIGHTS)


def _build_lower_bound_tables() -> tuple[list[list[float]], list[list[list[float]]]]:
    """Precompute provably admissible info-theoretic lower bounds on E[remaining clicks].

    For any belief set S of size m with k remaining legendaries (1 <= k <= 4):
    - Every click costs +1 per hypothesis (total +m) and partitions S into 4 disjoint
      subsets (s0, s1) staying at k and (s2, s3) dropping to k-1.
    - When k == 1, at most 1 hypothesis can hit yellow (|s2| + |s3| <= 1) because all
      hypotheses in S are distinct 4-subsets agreeing on the 3 already-opened yellows.
    - T_SUM[k][m] is the exact DP minimum sum of clicks over all feasible 4-way partitions,
      and NODE_LB_TABLE[k][m][y_max] additionally enforces |s2| + |s3| <= y_max.
    """
    t_sum = [[0] * (_LB_MAX_M + 1) for _ in range(NUM_LEGENDARIES + 1)]
    best_pair = [[0] * (_LB_MAX_M + 1) for _ in range(NUM_LEGENDARIES + 1)]
    best_pair_strict = [[0] * (_LB_MAX_M + 1) for _ in range(NUM_LEGENDARIES + 1)]

    # k == 1: at most 1 hypothesis hits yellow (y in {0, 1})
    t_sum[1][1] = 1
    for m in range(2, _LB_MAX_M + 1):
        best = 10**9
        # y == 1: a + b == m - 1
        for a in range(m):
            b = (m - 1) - a
            v = m + t_sum[1][a] + t_sum[1][b]
            if v < best:
                best = v
        # y == 0: strict non-trivial split a + b == m, 1 <= a < m
        for a in range(1, m):
            b = m - a
            v = m + t_sum[1][a] + t_sum[1][b]
            if v < best:
                best = v
        t_sum[1][m] = best

    for n in range(_LB_MAX_M + 1):
        best_pair[1][n] = min(t_sum[1][a] + t_sum[1][n - a] for a in range(n + 1))
        if n >= 2:
            best_pair_strict[1][n] = min(t_sum[1][a] + t_sum[1][n - a] for a in range(1, n))

    for k in range(2, NUM_LEGENDARIES + 1):
        t_sum[k][1] = k
        best_pair[k][1] = k
        for m in range(2, _LB_MAX_M + 1):
            strict_k = min(t_sum[k][a] + t_sum[k][m - a] for a in range(1, m))
            best_pair_strict[k][m] = strict_k
            best = m + strict_k  # y == 0
            for y in range(1, m + 1):
                v = m + best_pair[k][m - y] + best_pair[k - 1][y]
                if v < best:
                    best = v
            t_sum[k][m] = best
            best_pair[k][m] = min(t_sum[k][a] + t_sum[k][m - a] for a in range(m + 1))

    lb_table: list[list[float]] = [
        [0.0] + [t_sum[k][m] / m for m in range(1, _LB_MAX_M + 1)]
        for k in range(NUM_LEGENDARIES + 1)
    ]

    node_lb_table: list[list[list[float]]] = [
        [[0.0] * (m + 1) for m in range(_LB_MAX_M + 1)]
        for _ in range(NUM_LEGENDARIES + 1)
    ]
    for k in range(1, NUM_LEGENDARIES + 1):
        for m in range(1, _LB_MAX_M + 1):
            if m == 1:
                node_lb_table[k][m] = [float(k)] * (m + 1)
                continue
            cur_best = m + best_pair_strict[k][m]
            node_lb_table[k][m][0] = cur_best / m
            max_allowed_y = 1 if k == 1 else m
            for ym in range(1, m + 1):
                if ym <= max_allowed_y:
                    v = m + best_pair[k][m - ym] + best_pair[k - 1][ym]
                    if v < cur_best:
                        cur_best = v
                node_lb_table[k][m][ym] = cur_best / m

    return lb_table, node_lb_table


_LB_TABLE, _NODE_LB_TABLE = _build_lower_bound_tables()


def _canonical_symmetry_maps() -> list[list[int]]:
    """4 dihedral symmetries of the 5x6 rectangle (identity, flipH, flipV, rot180)."""
    maps: list[list[int]] = []
    for flip_r in (False, True):
        for flip_c in (False, True):
            perm = []
            for r in range(ROWS):
                nr = (ROWS - 1 - r) if flip_r else r
                for c in range(COLS):
                    nc = (COLS - 1 - c) if flip_c else c
                    perm.append(nr * COLS + nc)
            maps.append(perm)
    return maps


SYMMETRY_MAPS = _canonical_symmetry_maps()


def _parse_book_key_indices(key: str) -> set[int] | None:
    """Validate an opening-book key and return the set of opened cell indices, or None."""
    if key == "":
        return set()
    indices: set[int] = set()
    for part in key.split("|"):
        tokens = part.split(":")
        if len(tokens) != 3:
            return None
        try:
            idx = int(tokens[0])
            bg_y = int(tokens[1])
            bd_y = int(tokens[2])
        except ValueError:
            return None
        if not (0 <= idx < NUM_CELLS) or bg_y not in (0, 1) or bd_y not in (0, 1):
            return None
        if idx in indices:
            return None
        indices.add(idx)
    return indices


def _build_chunk_sum_tables(vals: list[float]) -> Callable[[int], float]:
    """Build O(1) 8-bit chunk lookup tables for sum of values over any bitmask."""
    tables: list[list[float]] = []
    n = len(vals)
    for start in range(0, n, 8):
        chunk = vals[start : start + 8]
        size = 1 << len(chunk)
        tbl = [0.0] * size
        for bit_i, v in enumerate(chunk):
            step = 1 << bit_i
            for idx in range(step):
                tbl[idx | step] = tbl[idx] + v
        tables.append(tbl)

    num_t = len(tables)
    if num_t == 0:
        return lambda _s: 0.0
    if num_t == 1:
        t0 = tables[0]
        return lambda s: t0[s]
    if num_t == 2:
        t0, t1 = tables
        return lambda s: t0[s & 0xFF] + t1[s >> 8]
    if num_t == 3:
        t0, t1, t2 = tables
        return lambda s: t0[s & 0xFF] + t1[(s >> 8) & 0xFF] + t2[s >> 16]
    if num_t == 4:
        t0, t1, t2, t3 = tables
        return lambda s: t0[s & 0xFF] + t1[(s >> 8) & 0xFF] + t2[(s >> 16) & 0xFF] + t3[s >> 24]

    def _sum_general(s: int) -> float:
        acc = 0.0
        for tbl in tables:
            acc += tbl[s & 0xFF]
            s >>= 8
            if not s:
                break
        return acc

    return _sum_general


def _weighted_tree_lb(
    state_mask: int,
    m: int,
    k_rem: int,
    total_w: float,
    inv_w: float,
    w_by_bit: dict[int, float],
) -> float:
    """Provably admissible weighted tree-capacity lower bound on E[remaining clicks].

    Requires bits of `state_mask` to be ordered in descending order of hypothesis weight
    (bit 0 = largest weight), so `x & -x` yields the largest remaining weight in O(1).
    At most N(k, d) hypotheses can finish in exactly d clicks:
      k=1: N(1,1)=1, N(1,2)=2, N(1,3)=4, N(1,4)=8, N(1,5)=16
      k=2: N(2,2)=2, N(2,3)=8, N(2,4)=24
      k=3: N(3,3)=4, N(3,4)=24
      k=4: N(4,4)=8, N(4,5)=64
    Pairing descending weights with ascending depths minimizes sum(w_i * d_i) by
    the rearrangement inequality.
    """
    if k_rem <= 0:
        return 0.0
    if m <= 1:
        return float(k_rem)

    x = state_mask
    if k_rem == 1:
        w1 = w_by_bit[x & -x]
        if m <= 3:
            return 2.0 - w1 * inv_w
        x &= x - 1
        w23 = w_by_bit[x & -x]
        x &= x - 1
        w23 += w_by_bit[x & -x]
        if m <= 7:
            return 3.0 - (2.0 * w1 + w23) * inv_w
        x &= x - 1
        w47 = 0.0
        for _ in range(4):
            w47 += w_by_bit[x & -x]
            x &= x - 1
        if m <= 15:
            return 4.0 - (3.0 * w1 + 2.0 * w23 + w47) * inv_w
        w815 = 0.0
        for _ in range(8):
            w815 += w_by_bit[x & -x]
            x &= x - 1
        return 5.0 - (4.0 * w1 + 3.0 * w23 + 2.0 * w47 + w815) * inv_w

    if k_rem == 2:
        if m <= 2:
            return 2.0
        w12 = w_by_bit[x & -x]
        x &= x - 1
        w12 += w_by_bit[x & -x]
        if m <= 10:
            return 3.0 - w12 * inv_w
        x &= x - 1
        w310 = 0.0
        for _ in range(8):
            w310 += w_by_bit[x & -x]
            x &= x - 1
        return 4.0 - (2.0 * w12 + w310) * inv_w

    if k_rem == 3:
        if m <= 4:
            return 3.0
        w14 = 0.0
        for _ in range(4):
            w14 += w_by_bit[x & -x]
            x &= x - 1
        return 4.0 - w14 * inv_w

    if m <= 8:
        return float(k_rem)
    w18 = 0.0
    for _ in range(8):
        w18 += w_by_bit[x & -x]
        x &= x - 1
    return float(k_rem) + 1.0 - w18 * inv_w


class SnowmanSolver:
    """Optimal Bayesian + Lookahead solver for the 5x6 Snowman Lottery."""

    EXACT_LIMIT_K1 = 30    # Exact Bellman DP when 1 legendary remains (|S| <= 30 always!)
    EXACT_LIMIT_K2 = 38    # Exact Bellman DP threshold when k_rem == 2
    EXACT_LIMIT_K3 = 22    # Exact Bellman DP threshold when k_rem >= 3
    EXACT_WEIGHTED_LIMIT = 24  # Exact weighted Bellman DP threshold under empirical prior
    EXACT_NODE_BUDGET = 3500
    EXACT_LARGE_M_BUDGET = 450  # Tighter budget for extended 25..38 exact states so hard nodes bail fast
    PLY2_TOP_K = 7         # Candidate width at ply 1 when evaluating 2-ply lookahead
    USE_3PLY_SELECTIVE = True
    PLY3_MAX_HYPS = 600    # Enable selective 3-ply for EXACT_LIMIT < |S| <= PLY3_MAX_HYPS
    PLY3_TOP_K = 4         # Top ply-1 candidates refined with selective 3-ply lookahead
    PLY3_PLY2_K = 3        # Top ply-2 candidates expanded per ply-1 branch

    def __init__(
        self,
        opening_book_path: Path | None = OPENING_BOOK_PATH,
        use_opening_book: bool = True,
        value_weights: tuple[float, float, float] | None = None,
        prior_weights: np.ndarray | None = None,
    ) -> None:
        # Fast O(1) calibrated value function:
        # V_hat(m, k_rem) = k_rem + w_log * log2(m) + w_klog * (k_rem * log2(m) * 0.1) + w_const * (m > 1)
        self.value_weights = value_weights or _DEFAULT_VALUE_WEIGHTS
        self._cv_tables_weights = self.value_weights
        self._cv_tables = (
            _DEFAULT_CV_TABLES
            if self.value_weights == _DEFAULT_VALUE_WEIGHTS
            else _build_cv_tables(self.value_weights)
        )
        self.use_opening_book = use_opening_book
        self.opening_book: dict[str, dict[str, Any]] = {}
        self._opening_book_version: int = 0
        self._opening_book_max_depth: int = 0
        self._prior_weights: np.ndarray | None = None
        self._prior_version: int = 0
        self._cache_lock = threading.Lock()
        self._result_cache: dict[tuple[Any, ...], SolverResult] = {}
        if use_opening_book and opening_book_path and opening_book_path.exists():
            self.load_opening_book(opening_book_path)
        if prior_weights is not None:
            self.set_prior_weights(prior_weights)

    def set_prior_weights(self, weights: np.ndarray | None) -> None:
        """Install (or clear with None) a normalized empirical prior over all 27,405 hypotheses."""
        normalized: np.ndarray | None = None
        if weights is not None:
            arr = np.asarray(weights, dtype=np.float64)
            if arr.shape != (len(ALL_HYPOTHESES),):
                raise ValueError(f"Expected prior_weights shape ({len(ALL_HYPOTHESES)},), got {arr.shape}")
            if not np.all(np.isfinite(arr)) or float(arr.min()) <= 0.0:
                raise ValueError("prior_weights must be strictly positive and finite")
            total = float(arr.sum())
            if total <= 0.0:
                raise ValueError("prior_weights sum must be positive")
            normalized = np.ascontiguousarray(arr / total, dtype=np.float64)
        with self._cache_lock:
            self._prior_weights = normalized
            self._prior_version += 1
            self._result_cache.clear()

    @property
    def has_empirical_prior(self) -> bool:
        with self._cache_lock:
            return self._prior_weights is not None

    def clear_cache(self) -> None:
        """Clear cached solver results."""
        with self._cache_lock:
            self._result_cache.clear()

    def load_opening_book(self, path: Path) -> None:
        cleaned: dict[str, dict[str, Any]] = {}
        max_depth = 0
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                for key, entry in raw.items():
                    if not isinstance(key, str) or not isinstance(entry, dict):
                        continue
                    opened_indices = _parse_book_key_indices(key)
                    if opened_indices is None:
                        continue
                    bm = entry.get("best_move")
                    ec = entry.get("expected_clicks")
                    if isinstance(bm, bool) or not isinstance(bm, int):
                        continue
                    if not (0 <= bm < NUM_CELLS) or bm in opened_indices:
                        continue
                    if isinstance(ec, bool) or not isinstance(ec, (int, float)):
                        continue
                    ec_f = float(ec)
                    if not math.isfinite(ec_f) or ec_f <= 0.0:
                        continue
                    item: dict[str, Any] = {"best_move": bm, "expected_clicks": ec_f}
                    ru = entry.get("runner_up")
                    if (
                        not isinstance(ru, bool)
                        and isinstance(ru, int)
                        and 0 <= ru < NUM_CELLS
                        and ru != bm
                        and ru not in opened_indices
                    ):
                        item["runner_up"] = ru
                    cleaned[key] = item
                    if len(opened_indices) > max_depth:
                        max_depth = len(opened_indices)
        except Exception:
            cleaned = {}
            max_depth = 0
        with self._cache_lock:
            self.opening_book = cleaned
            self._opening_book_max_depth = max_depth
            self._opening_book_version += 1
            self._result_cache.clear()

    def filter_hypotheses(self, board: BoardState) -> np.ndarray:
        """Return indices into ALL_HYPOTHESES consistent with all opened cells."""
        active: np.ndarray | None = None
        for idx, obs in enumerate(board.cells):
            if not obs.opened:
                continue
            expected_outcome = (2 if obs.bg == Rarity.YELLOW else 0) | (
                1 if obs.border == Rarity.YELLOW else 0
            )
            if active is None:
                active = np.flatnonzero(OUTCOME_TABLE[idx] == expected_outcome).astype(np.int32)
            else:
                active = active[OUTCOME_TABLE[idx, active] == expected_outcome]
            if len(active) == 0:
                return active
        if active is None:
            return ALL_INDICES.copy()
        return active

    def _get_cv_tables(self) -> list[np.ndarray]:
        if self._cv_tables_weights != self.value_weights:
            self._cv_tables = _build_cv_tables(self.value_weights)
            self._cv_tables_weights = self.value_weights
        return self._cv_tables

    def _fast_leaf_value(self, m: int, k_rem: int) -> float:
        """O(1) calibrated value function V_hat(m, k_rem)."""
        if k_rem <= 0:
            return 0.0
        if m <= 1:
            return float(k_rem)
        if k_rem == 1 and m == 2:
            return 1.5
        w_log, w_klog, w_const = self.value_weights
        log2_m = math.log2(m)
        return float(k_rem) + w_log * log2_m + w_klog * (k_rem * log2_m * 0.1) + w_const

    def _exact_limit_for(self, k_rem: int) -> int:
        if k_rem <= 1:
            return self.EXACT_LIMIT_K1
        if k_rem == 2:
            return self.EXACT_LIMIT_K2
        return self.EXACT_LIMIT_K3

    def _informative_from_local(
        self,
        local_out: np.ndarray,
        opened_mask: int,
    ) -> tuple[list[int], list[int]]:
        """Using pre-sliced (30, M) uint8 `local_out`, return (informative_cands, forced_100)."""
        unopened = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
        if not unopened:
            return [], []
        sub = local_out[unopened]
        mins = sub.min(axis=1)
        maxs = sub.max(axis=1)
        forced = [unopened[i] for i in range(len(unopened)) if int(mins[i]) >= 2]
        if forced:
            return forced, forced
        informative = [unopened[i] for i in range(len(unopened)) if int(mins[i]) != int(maxs[i])]
        return (informative if informative else unopened[:1]), []

    def _quick_score_local(
        self,
        local_out: np.ndarray,
        candidates: list[int],
        k_rem: int,
        sub_out: np.ndarray | None = None,
    ) -> list[tuple[float, int, float]]:
        """Fully vectorized 1-ply scoring directly on pre-sliced (30, M) or (K, M) array."""
        sub = local_out[candidates] if sub_out is None else sub_out
        m = sub.shape[1]
        inv_m = 1.0 / m
        k_len = len(candidates)

        c0 = np.count_nonzero(sub == 0, axis=1)
        c1 = np.count_nonzero(sub == 1, axis=1)
        c2 = np.count_nonzero(sub == 2, axis=1)
        c3 = m - c0 - c1 - c2

        w_log, w_klog, w_const = self.value_weights
        scored: list[tuple[float, int, float]] = []
        for i in range(k_len):
            exp_val = 0.0
            entropy = 0.0
            for code, cnt_raw in ((0, c0[i]), (1, c1[i]), (2, c2[i]), (3, c3[i])):
                cnt = int(cnt_raw)
                if cnt == 0:
                    continue
                p = cnt * inv_m
                entropy -= p * math.log2(p)
                next_k = k_rem - (1 if code >= 2 else 0)
                if next_k <= 0:
                    continue
                if cnt == 1:
                    val = float(next_k)
                elif next_k == 1 and cnt == 2:
                    val = 1.5
                else:
                    lg = math.log2(cnt)
                    val = float(next_k) + w_log * lg + w_klog * (next_k * lg * 0.1) + w_const
                exp_val += p * val
            scored.append((1.0 + exp_val, candidates[i], entropy))

        scored.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        return scored

    def _build_bitmask_buckets(
        self,
        local_out: np.ndarray,
        unopened: list[int],
    ) -> tuple[int, dict[int, tuple[int, int, int, int, int]]]:
        """Convert (30, M) outcomes into pure Python int bitmasks for O(1) POPCNT DP.

        Returns (full_mask, buckets_by_cell) where each entry is (b0, b1, b2, b3, b_yellow).
        """
        m = local_out.shape[1]
        full_mask = (1 << m) - 1
        buckets: dict[int, tuple[int, int, int, int, int]] = {}
        for c in unopened:
            row = local_out[c].tolist()
            b0 = 0
            b1 = 0
            b2 = 0
            b3 = 0
            bit = 1
            for code in row:
                if code == 0:
                    b0 |= bit
                elif code == 1:
                    b1 |= bit
                elif code == 2:
                    b2 |= bit
                else:
                    b3 |= bit
                bit <<= 1
            buckets[c] = (b0, b1, b2, b3, b2 | b3)
        return full_mask, buckets

    def _exact_bellman_bits(
        self,
        state_mask: int,
        k_rem: int,
        avail_cells: list[int],
        buckets: dict[int, tuple[int, int, int, int, int]],
        memo: dict[tuple[int, int], float],
        lb_memo: dict[tuple[int, int], float],
        budget: list[int],
        alpha: float = 1e9,
    ) -> tuple[float, bool]:
        """Exact pure-Python bitmask Bellman Expectimax with admissible alpha-beta pruning.

        Returns `(value, is_exact)`. When `is_exact` is True:
        - If `value < alpha - 1e-8`, `value` is the exact optimal expected remaining clicks.
        - Otherwise, the exact optimum is proven `>= alpha`.
        When `is_exact` is False, the node budget was exhausted; callers must NOT treat
        `value` as exact or cache it.
        """
        if k_rem <= 0:
            return 0.0, True
        m = state_mask.bit_count()
        if m == 1:
            return float(k_rem), True
        if k_rem == 1 and m == 2:
            return 1.5, True

        key = (state_mask, k_rem)
        cached = memo.get(key)
        if cached is not None:
            return cached, True
        cached_lb = lb_memo.get(key)
        if cached_lb is not None and cached_lb >= alpha - 1e-9:
            return alpha, True

        base_lb = _LB_TABLE[k_rem][m] if m <= _LB_MAX_M else float(k_rem)
        if base_lb >= alpha - 1e-9:
            return alpha, True

        budget[0] -= 1
        if budget[0] <= 0:
            return self._fast_leaf_value(m, k_rem), False

        # Partition avail_cells into forced 100% vs general candidates & find max yellow hits
        forced: list[int] = []
        y_max = 0
        for c in avail_cells:
            yc = (state_mask & buckets[c][4]).bit_count()
            if yc == m:
                forced.append(c)
            if yc > y_max:
                y_max = yc

        if len(forced) >= k_rem:
            val = float(k_rem)
            memo[key] = val
            return val, True

        inv_m = 1.0 / m
        if m <= _LB_MAX_M:
            node_lb = _NODE_LB_TABLE[k_rem][m][min(y_max, m)]
        else:
            node_lb = float(k_rem) + (m - y_max) * inv_m

        if node_lb >= alpha - 1e-9:
            if cached_lb is None or node_lb > cached_lb:
                lb_memo[key] = node_lb
            return alpha, True

        iter_cells = forced if forced else avail_cells
        cv_tables = self._get_cv_tables()
        cv_k = cv_tables[k_rem]
        cv_km1 = cv_tables[k_rem - 1]
        scored_cands: list[tuple[float, int, int, int, int, int]] = []
        seen_parts: set[tuple[int, int, int, int]] = set()

        for c in iter_cells:
            b0, b1, b2, b3, _ = buckets[c]
            s0 = state_mask & b0
            s1 = state_mask & b1
            s2 = state_mask & b2
            s3 = state_mask & b3
            non_zero = (s0 != 0) + (s1 != 0) + (s2 != 0) + (s3 != 0)
            if non_zero <= 1 and not forced:
                continue

            # Exact canonical partition deduplication: (s0, s1) share dk=0; (s2, s3) share dk=1
            part_key = (
                s0 if s0 <= s1 else s1,
                s1 if s0 <= s1 else s0,
                s2 if s2 <= s3 else s3,
                s3 if s2 <= s3 else s2,
            )
            if part_key in seen_parts:
                continue
            seen_parts.add(part_key)

            c0 = s0.bit_count()
            c1 = s1.bit_count()
            c2 = s2.bit_count()
            c3 = s3.bit_count()
            est = 1.0 + (float(cv_k[c0]) + float(cv_k[c1]) + float(cv_km1[c2]) + float(cv_km1[c3])) * inv_m
            scored_cands.append((est, c, s0, s1, s2, s3))

        if not scored_cands:
            return self._fast_leaf_value(m, k_rem), False

        scored_cands.sort(key=lambda t: (t[0], t[1]))
        best_val = alpha

        for _, c, s0, s1, s2, s3 in scored_cands:
            children: list[tuple[int, int, int, float]] = []
            total_lb = 1.0
            for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                if not sub_s:
                    continue
                cnt = sub_s.bit_count()
                nk = k_rem - dk
                if nk <= 0:
                    lb = 0.0
                elif cnt == 1:
                    lb = float(nk)
                elif nk == 1 and cnt == 2:
                    lb = 1.5
                else:
                    ck = (sub_s, nk)
                    c_exact = memo.get(ck)
                    if c_exact is not None:
                        lb = c_exact
                    else:
                        lb = _LB_TABLE[nk][cnt] if cnt <= _LB_MAX_M else float(nk)
                        c_lb = lb_memo.get(ck)
                        if c_lb is not None and c_lb > lb:
                            lb = c_lb
                children.append((sub_s, cnt, nk, lb))
                total_lb += (cnt * inv_m) * lb

            if total_lb >= best_val - 1e-9:
                continue

            # Evaluate largest branches first to trigger alpha-beta cutoffs earliest
            children.sort(key=lambda x: -x[1])
            next_avail = [u for u in avail_cells if u != c]
            accum = 1.0
            rem_lb = total_lb - 1.0
            pruned = False
            for sub_s, cnt, nk, lb in children:
                p = cnt * inv_m
                rem_lb -= p * lb
                if nk <= 0:
                    continue
                if cnt == 1:
                    accum += p * float(nk)
                elif nk == 1 and cnt == 2:
                    accum += p * 1.5
                else:
                    child_alpha = (best_val - accum - rem_lb) / p + 1e-9
                    if child_alpha <= lb - 1e-9:
                        pruned = True
                        break
                    child_val, child_ok = self._exact_bellman_bits(
                        sub_s, nk, next_avail, buckets, memo, lb_memo, budget, alpha=child_alpha
                    )
                    if not child_ok:
                        return self._fast_leaf_value(m, k_rem), False
                    accum += p * child_val
                if accum + rem_lb >= best_val - 1e-9:
                    pruned = True
                    break

            if not pruned and accum < best_val - 1e-9:
                best_val = accum
                if best_val <= node_lb + 1e-9:
                    break  # Achieved theoretical lower bound: provably optimal

        if best_val < alpha - 1e-8:
            memo[key] = best_val
        else:
            if cached_lb is None or alpha > cached_lb:
                lb_memo[key] = alpha
        return best_val, True

    def _solve_exact_root(
        self,
        local_out: np.ndarray,
        candidates: list[int],
        forced: list[int],
        opened_mask: int,
        k_rem: int,
    ) -> tuple[list[tuple[float, int, float]], bool]:
        """Evaluate root candidates via exact bitmask Bellman DP.

        Guarantees BOTH `best_move` (#1) and `runner_up` (#2) are 100% exact by
        pruning only candidates strictly worse than `second_best`. Returns
        `(scored_list, completed_exact)`. If the node budget is exhausted before
        completion, returns `([], False)` so the caller falls back cleanly.
        """
        m = local_out.shape[1]
        inv_m = 1.0 / m
        unopened = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
        full_mask, buckets = self._build_bitmask_buckets(local_out, unopened)
        quick = self._quick_score_local(local_out, candidates, k_rem)
        memo: dict[tuple[int, int], float] = {}
        lb_memo: dict[tuple[int, int], float] = {}
        root_budget = (
            min(self.EXACT_NODE_BUDGET, self.EXACT_LARGE_M_BUDGET)
            if m > 24
            else self.EXACT_NODE_BUDGET
        )
        budget = [root_budget]

        exact_scored: list[tuple[float, int, float]] = []
        pruned_scored: list[tuple[float, int, float]] = []
        part_cache: dict[tuple[int, int, int, int], tuple[float, bool]] = {}

        best1 = 1e9
        best2 = 1e9
        exact_count = 0
        root_alpha = 1e9

        def _record_exact(val: float, c_idx: int, entropy: float) -> None:
            nonlocal best1, best2, exact_count, root_alpha
            exact_scored.append((val, c_idx, entropy))
            exact_count += 1
            if val < best1:
                best2 = best1
                best1 = val
            elif val < best2:
                best2 = val
            if exact_count >= 2:
                root_alpha = best2 + 1e-6

        for _, c, ent in quick:
            b0, b1, b2, b3, _ = buckets[c]
            s0 = full_mask & b0
            s1 = full_mask & b1
            s2 = full_mask & b2
            s3 = full_mask & b3
            non_empty = (s0 != 0) + (s1 != 0) + (s2 != 0) + (s3 != 0)
            if non_empty <= 1 and not forced:
                continue

            part_key = (
                s0 if s0 <= s1 else s1,
                s1 if s0 <= s1 else s0,
                s2 if s2 <= s3 else s3,
                s3 if s2 <= s3 else s2,
            )
            cached_part = part_cache.get(part_key)
            if cached_part is not None:
                p_val, was_pruned = cached_part
                if not was_pruned:
                    _record_exact(p_val, c, ent)
                    continue
                if p_val >= root_alpha - 1e-9:
                    pruned_scored.append((p_val, c, ent))
                    continue

            children: list[tuple[int, int, int, float]] = []
            total_lb = 1.0
            for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                if not sub_s:
                    continue
                cnt = sub_s.bit_count()
                nk = k_rem - dk
                if nk <= 0:
                    lb = 0.0
                elif cnt == 1:
                    lb = float(nk)
                elif nk == 1 and cnt == 2:
                    lb = 1.5
                else:
                    ck = (sub_s, nk)
                    c_exact = memo.get(ck)
                    if c_exact is not None:
                        lb = c_exact
                    else:
                        lb = _LB_TABLE[nk][cnt] if cnt <= _LB_MAX_M else float(nk)
                        c_lb = lb_memo.get(ck)
                        if c_lb is not None and c_lb > lb:
                            lb = c_lb
                children.append((sub_s, cnt, nk, lb))
                total_lb += (cnt * inv_m) * lb

            if total_lb >= root_alpha - 1e-9:
                lb_val = max(total_lb, root_alpha)
                part_cache[part_key] = (lb_val, True)
                pruned_scored.append((lb_val, c, ent))
                continue

            children.sort(key=lambda x: -x[1])
            next_avail = [u for u in unopened if u != c]
            acc = 1.0
            rem_lb = total_lb - 1.0
            pruned = False
            for sub_s, cnt, nk, lb in children:
                p = cnt * inv_m
                rem_lb -= p * lb
                if nk <= 0:
                    continue
                if cnt == 1:
                    acc += p * float(nk)
                elif nk == 1 and cnt == 2:
                    acc += p * 1.5
                else:
                    child_alpha = (root_alpha - acc - rem_lb) / p + 1e-9
                    if child_alpha <= lb - 1e-9:
                        pruned = True
                        break
                    child_val, child_ok = self._exact_bellman_bits(
                        sub_s, nk, next_avail, buckets, memo, lb_memo, budget, alpha=child_alpha
                    )
                    if not child_ok:
                        return [], False
                    acc += p * child_val
                if acc + rem_lb >= root_alpha - 1e-9:
                    pruned = True
                    break

            if pruned:
                lb_val = max(acc + rem_lb, root_alpha)
                part_cache[part_key] = (lb_val, True)
                pruned_scored.append((lb_val, c, ent))
            else:
                part_cache[part_key] = (acc, False)
                _record_exact(acc, c, ent)

        if not exact_scored:
            return [], False
        combined = exact_scored + pruned_scored
        combined.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        return combined, True

    def _evaluate_2ply(
        self,
        local_out: np.ndarray,
        candidates: list[int],
        opened_mask: int,
        k_rem: int,
    ) -> list[tuple[float, int, float]]:
        """Fast 2-ply vectorized Expectimax (~8-35ms) with instant bitmask exact switch."""
        m = local_out.shape[1]
        inv_m = 1.0 / m

        ply1_quick = self._quick_score_local(local_out, candidates, k_rem)
        top_cands = ply1_quick[: self.PLY2_TOP_K]
        unopened_all = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
        unopened_out = local_out[unopened_all]
        unopened_pos = {u: idx for idx, u in enumerate(unopened_all)}
        num_u = len(unopened_all)

        refined: list[tuple[float, int, float]] = []
        for _, c, entropy in top_cands:
            c_pos = unopened_pos.get(c, -1)
            out = unopened_out[c_pos] if c_pos >= 0 else local_out[c]
            keep_rows = [i for i in range(num_u) if i != c_pos]
            sub_unopened = [unopened_all[i] for i in keep_rows]
            exp_val = 0.0
            for code in (0, 1, 2, 3):
                sub_idx = np.flatnonzero(out == code)
                cnt = len(sub_idx)
                if cnt == 0:
                    continue
                p = cnt * inv_m
                next_k = k_rem - (1 if code >= 2 else 0)
                if next_k <= 0:
                    continue
                if cnt == 1:
                    exp_val += p * float(next_k)
                    continue
                if next_k == 1 and cnt == 2:
                    exp_val += p * 1.5
                    continue
                child_val: float | None = None
                if cnt <= 12:
                    sub_local = local_out[:, sub_idx]
                    full_s, sub_buckets = self._build_bitmask_buckets(sub_local, sub_unopened)
                    sub_memo: dict[tuple[int, int], float] = {}
                    sub_lb_memo: dict[tuple[int, int], float] = {}
                    sub_budget = [250]
                    val, ok = self._exact_bellman_bits(
                        full_s, next_k, sub_unopened, sub_buckets, sub_memo, sub_lb_memo, sub_budget
                    )
                    if ok:
                        child_val = val
                if child_val is None:
                    sub_u = unopened_out[:, sub_idx]
                    sub_mins = sub_u.min(axis=1)
                    sub_forced_pos = [
                        i for i in range(num_u) if i != c_pos and int(sub_mins[i]) >= 2
                    ]
                    if len(sub_forced_pos) >= next_k:
                        child_val = float(next_k)
                    else:
                        if sub_forced_pos:
                            ply2_pos = sub_forced_pos
                        else:
                            sub_maxs = sub_u.max(axis=1)
                            ply2_pos = [
                                i
                                for i in range(num_u)
                                if i != c_pos and int(sub_mins[i]) != int(sub_maxs[i])
                            ] or [keep_rows[0]]
                        ply2_cands = [unopened_all[i] for i in ply2_pos]
                        ply2_scores = self._quick_score_local(
                            local_out, ply2_cands, next_k, sub_out=sub_u[ply2_pos]
                        )
                        child_val = ply2_scores[0][0]
                exp_val += p * child_val
            refined.append((1.0 + exp_val, c, entropy))

        refined.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        refined_set = {c for _, c, _ in refined}
        floor_unrefined = (refined[-1][0] + 0.01) if refined else 0.0
        tail: list[tuple[float, int, float]] = []
        for val, c, ent in ply1_quick:
            if c not in refined_set:
                tail.append((max(val, floor_unrefined), c, ent))
        return refined + tail

    @staticmethod
    def _quick_leaf_vals_vec(
        sub: np.ndarray,
        k_rem: int,
        cv_tables: list[np.ndarray],
    ) -> np.ndarray:
        """Vectorized 1-ply expected clicks for every row in `sub` (shape K x m, m <= _CV_MAX_M)."""
        m = sub.shape[1]
        c0 = np.count_nonzero(sub == 0, axis=1)
        c1 = np.count_nonzero(sub == 1, axis=1)
        c2 = np.count_nonzero(sub == 2, axis=1)
        c3 = m - c0 - c1 - c2
        cv_k = cv_tables[k_rem]
        cv_km1 = cv_tables[k_rem - 1]
        return 1.0 + (cv_k[c0] + cv_k[c1] + cv_km1[c2] + cv_km1[c3]) * (1.0 / m)

    def _evaluate_3ply_selective(
        self,
        local_out: np.ndarray,
        candidates: list[int],
        opened_mask: int,
        k_rem: int,
    ) -> list[tuple[float, int, float]]:
        """Selective 3-ply Expectimax over top-4 candidates for midgame states (|S| <= PLY3_MAX_HYPS).

        Evaluates the top `PLY3_TOP_K` ply-1 moves by expanding each outcome through top
        `PLY3_PLY2_K` ply-2 moves into vectorized ply-3 leaves, seamlessly transitioning into
        exact bitmask Bellman DP on compact endgame children.
        """
        m = local_out.shape[1]
        inv_m = 1.0 / m
        cv_tables = self._get_cv_tables()

        ply1_quick = self._quick_score_local(local_out, candidates, k_rem)
        top_cands = ply1_quick[: self.PLY3_TOP_K]

        unopened_all = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
        unopened_out = local_out[unopened_all]
        unopened_pos = {u: idx for idx, u in enumerate(unopened_all)}
        num_u = len(unopened_all)

        exact_cache: dict[tuple[bytes, int], float] = {}
        ply2_cache: dict[tuple[bytes, int], float] = {}

        refined: list[tuple[float, int, float]] = []
        for _, c1, entropy in top_cands:
            c1_pos = unopened_pos.get(c1, -1)
            out1 = unopened_out[c1_pos] if c1_pos >= 0 else local_out[c1]
            keep1 = [i for i in range(num_u) if i != c1_pos]
            u1_rows = unopened_out[keep1]
            unopened1 = [unopened_all[i] for i in keep1]
            n_k1_rows = len(keep1)
            exp1 = 0.0

            for code1 in (0, 1, 2, 3):
                sub1_idx = np.flatnonzero(out1 == code1)
                cnt1 = len(sub1_idx)
                if cnt1 == 0:
                    continue
                p1 = cnt1 * inv_m
                nk1 = k_rem - (1 if code1 >= 2 else 0)
                if nk1 <= 0:
                    continue
                if cnt1 == 1:
                    exp1 += p1 * float(nk1)
                    continue
                if nk1 == 1 and cnt1 == 2:
                    exp1 += p1 * 1.5
                    continue

                # Seamless exact endgame switch for compact depth-1 children
                exact_cap = 12 if nk1 == 1 else 10
                if cnt1 <= min(exact_cap, self._exact_limit_for(nk1)):
                    ckey = (sub1_idx.tobytes(), nk1)
                    cached_ex = exact_cache.get(ckey)
                    if cached_ex is not None:
                        exp1 += p1 * cached_ex
                        continue
                    sub_local = local_out[:, sub1_idx]
                    full_s, sub_buckets = self._build_bitmask_buckets(sub_local, unopened1)
                    val, ok = self._exact_bellman_bits(
                        full_s, nk1, unopened1, sub_buckets, {}, {}, [140]
                    )
                    if ok:
                        exact_cache[ckey] = val
                        exp1 += p1 * val
                        continue

                p2_key = (sub1_idx.tobytes(), nk1)
                cached_p2 = ply2_cache.get(p2_key)
                if cached_p2 is not None:
                    exp1 += p1 * cached_p2
                    continue

                # Ply 2: rank informative candidates in sub1 and expand top PLY3_PLY2_K
                sub1_u = u1_rows[:, sub1_idx]
                mins1 = sub1_u.min(axis=1)
                forced1_pos = [i for i in range(n_k1_rows) if int(mins1[i]) >= 2]
                if len(forced1_pos) >= nk1:
                    child1_val = float(nk1)
                    ply2_cache[p2_key] = child1_val
                    exp1 += p1 * child1_val
                    continue

                if forced1_pos:
                    cand2_pos = forced1_pos
                else:
                    maxs1 = sub1_u.max(axis=1)
                    cand2_pos = [i for i in range(n_k1_rows) if int(mins1[i]) != int(maxs1[i])]
                    if not cand2_pos:
                        cand2_pos = [0]

                if cnt1 <= _CV_MAX_M:
                    q2_vals = self._quick_leaf_vals_vec(sub1_u[cand2_pos], nk1, cv_tables)
                    if len(cand2_pos) <= self.PLY3_PLY2_K:
                        top2_pos = cand2_pos
                    else:
                        part = np.argpartition(q2_vals, self.PLY3_PLY2_K)[: self.PLY3_PLY2_K]
                        top2_pos = [cand2_pos[int(i)] for i in part]
                else:
                    c2_list = [unopened1[i] for i in cand2_pos]
                    q2 = self._quick_score_local(local_out, c2_list, nk1, sub_out=sub1_u[cand2_pos])
                    u1_to_pos = {u: idx for idx, u in enumerate(unopened1)}
                    top2_pos = [u1_to_pos[c] for _, c, _ in q2[: self.PLY3_PLY2_K]]

                best_v2 = 1e9
                inv_cnt1 = 1.0 / cnt1
                for p2_local in top2_pos:
                    out2 = sub1_u[p2_local]
                    branches2: list[tuple[int, int, np.ndarray]] = []
                    rem_lb2 = 0.0
                    for code2 in (0, 1, 2, 3):
                        rel2 = np.flatnonzero(out2 == code2)
                        cnt2 = len(rel2)
                        if cnt2 == 0:
                            continue
                        nk2 = nk1 - (1 if code2 >= 2 else 0)
                        if nk2 <= 0:
                            continue
                        branches2.append((cnt2, nk2, rel2))
                        rem_lb2 += (cnt2 * inv_cnt1) * float(nk2)
                    if 1.0 + rem_lb2 >= best_v2 - 1e-9:
                        continue
                    # Largest probability branches first for earliest admissible alpha-beta cutoffs
                    branches2.sort(key=lambda b: -b[0])
                    exp2 = 0.0
                    pruned2 = False
                    for cnt2, nk2, rel2 in branches2:
                        p2 = cnt2 * inv_cnt1
                        rem_lb2 -= p2 * float(nk2)
                        if cnt2 == 1:
                            exp2 += p2 * float(nk2)
                        elif nk2 == 1 and cnt2 == 2:
                            exp2 += p2 * 1.5
                        else:
                            sub2_u = sub1_u[:, rel2]
                            if cnt2 <= _CV_MAX_M:
                                cnt_0 = np.count_nonzero(sub2_u == 0, axis=1)
                                cnt_1 = np.count_nonzero(sub2_u == 1, axis=1)
                                cnt_2 = np.count_nonzero(sub2_u == 2, axis=1)
                                cnt_3 = cnt2 - cnt_0 - cnt_1 - cnt_2
                                is_forced = (cnt_0 + cnt_1) == 0
                                is_forced[p2_local] = False
                                if int(np.count_nonzero(is_forced)) >= nk2:
                                    child2_val = float(nk2)
                                else:
                                    cv_k = cv_tables[nk2]
                                    cv_km1 = cv_tables[nk2 - 1]
                                    vals3 = 1.0 + (
                                        cv_k[cnt_0] + cv_k[cnt_1] + cv_km1[cnt_2] + cv_km1[cnt_3]
                                    ) * (1.0 / cnt2)
                                    vals3[p2_local] = 1e9
                                    child2_val = float(vals3.min())
                            else:
                                row_mask = np.ones(n_k1_rows, dtype=bool)
                                row_mask[p2_local] = False
                                sub3 = sub2_u[row_mask]
                                c3_list = [i for i in range(sub3.shape[0])]
                                child2_val = self._quick_score_local(
                                    local_out, c3_list, nk2, sub_out=sub3
                                )[0][0]
                            exp2 += p2 * child2_val
                        if 1.0 + exp2 + rem_lb2 >= best_v2 - 1e-9:
                            pruned2 = True
                            break
                    if not pruned2:
                        v2 = 1.0 + exp2
                        if v2 < best_v2:
                            best_v2 = v2

                ply2_cache[p2_key] = best_v2
                exp1 += p1 * best_v2

            refined.append((1.0 + exp1, c1, entropy))

        refined.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        refined_set = {c for _, c, _ in refined}
        floor_unrefined = (refined[-1][0] + 0.01) if refined else 0.0
        tail: list[tuple[float, int, float]] = []
        for val, c, ent in ply1_quick:
            if c not in refined_set:
                tail.append((max(val, floor_unrefined), c, ent))
        return refined + tail

    def _lookup_opening_book_entry(
        self,
        board: BoardState,
        book_snapshot: tuple[bool, dict[str, dict[str, Any]], int] | None = None,
    ) -> tuple[int, float, int | None] | None:
        """Check opening book using 4-way dihedral board symmetry, returning (move, exp, runner_up)."""
        if book_snapshot is None:
            with self._cache_lock:
                use_book = self.use_opening_book
                book = self.opening_book
                max_depth = self._opening_book_max_depth
        else:
            use_book, book, max_depth = book_snapshot

        if not use_book or not book:
            return None
        if board.opened_count > max(max_depth, 2):
            return None

        for perm in SYMMETRY_MAPS:
            parts = []
            for orig_idx, obs in enumerate(board.cells):
                if obs.opened:
                    t_idx = perm[orig_idx]
                    bg_y = 1 if obs.bg == Rarity.YELLOW else 0
                    bd_y = 1 if obs.border == Rarity.YELLOW else 0
                    parts.append((t_idx, bg_y, bd_y))
            parts.sort()
            key = "|".join(f"{i}:{b}:{d}" for i, b, d in parts)
            entry = book.get(key)
            if not isinstance(entry, dict):
                continue
            raw_move = entry.get("best_move")
            raw_clicks = entry.get("expected_clicks")
            if isinstance(raw_move, bool) or not isinstance(raw_move, int):
                continue
            if not (0 <= raw_move < NUM_CELLS):
                continue
            if isinstance(raw_clicks, bool) or not isinstance(raw_clicks, (int, float)):
                continue
            exp_clicks = float(raw_clicks)
            if not math.isfinite(exp_clicks) or exp_clicks <= 0.0:
                continue
            orig_move = perm[raw_move]
            if board.cells[orig_move].opened:
                continue
            orig_ru: int | None = None
            raw_ru = entry.get("runner_up")
            if not isinstance(raw_ru, bool) and isinstance(raw_ru, int) and 0 <= raw_ru < NUM_CELLS:
                cand_ru = perm[raw_ru]
                if cand_ru != orig_move and not board.cells[cand_ru].opened:
                    orig_ru = cand_ru
            return orig_move, exp_clicks, orig_ru
        return None

    def _lookup_opening_book(
        self,
        board: BoardState,
        book_snapshot: tuple[bool, dict[str, dict[str, Any]], int] | None = None,
    ) -> tuple[int, float] | None:
        """Check opening book using 4-way dihedral board symmetry."""
        hit = self._lookup_opening_book_entry(board, book_snapshot)
        if hit is None:
            return None
        return hit[0], hit[1]

    def _weighted_leaf_value(self, sub_w: np.ndarray, k_rem: int) -> float:
        """Calibrated value estimate using Shannon entropy of posterior weights `sub_w`."""
        if k_rem <= 0:
            return 0.0
        m = len(sub_w)
        if m <= 1:
            return float(k_rem)
        total = float(sub_w.sum())
        if total <= 0.0:
            return float(k_rem)
        p = sub_w / total
        if k_rem == 1 and m == 2:
            return 1.0 + (1.0 - float(p.max()))
        nz = p[p > 0.0]
        h_bits = float(-np.sum(nz * np.log2(nz)))
        w_log, w_klog, w_const = self.value_weights
        return float(k_rem) + w_log * h_bits + w_klog * (k_rem * h_bits * 0.1) + w_const

    def _quick_score_weighted(
        self,
        local_out: np.ndarray,
        local_w: np.ndarray,
        candidates: list[int],
        k_rem: int,
        local_neg_wlogw: np.ndarray | None = None,
        sub_out: np.ndarray | None = None,
    ) -> list[tuple[float, int, float]]:
        """Fast zero-copy weighted 1-ply scoring using exact H(w_B) = (sum(-w log2 w))/P + log2(P)."""
        if local_neg_wlogw is None:
            local_neg_wlogw = -local_w * np.log2(np.maximum(local_w, 1e-300))

        w_log, w_klog, w_const = self.value_weights
        bincount = np.bincount
        log2 = math.log2
        scored: list[tuple[float, int, float]] = []

        for i, cand in enumerate(candidates):
            row = local_out[cand] if sub_out is None else sub_out[i]
            p_bins = bincount(row, weights=local_w, minlength=4)
            l_bins = bincount(row, weights=local_neg_wlogw, minlength=4)
            c_bins = bincount(row, minlength=4)

            exp_val = 0.0
            entropy = 0.0
            for code in (0, 1, 2, 3):
                cnt = int(c_bins[code])
                if cnt == 0:
                    continue
                p = float(p_bins[code])
                if p <= 0.0:
                    continue
                lg_p = log2(p)
                entropy -= p * lg_p
                next_k = k_rem - (1 if code >= 2 else 0)
                if next_k <= 0:
                    continue
                if cnt == 1:
                    val = float(next_k)
                else:
                    # Exact Shannon entropy of normalized weights inside this bucket!
                    h_bits = max(0.0, float(l_bins[code]) / p + lg_p)
                    val = float(next_k) + w_log * h_bits + w_klog * (next_k * h_bits * 0.1) + w_const
                exp_val += p * val
            scored.append((1.0 + exp_val, cand, entropy))
        scored.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        return scored

    def _exact_bellman_weighted_bits(
        self,
        state_mask: int,
        k_rem: int,
        avail_cells: list[int],
        buckets: dict[int, tuple[int, int, int, int, int]],
        mask_sum_w: Callable[[int], float],
        w_by_bit: dict[int, float],
        mask_sum_l: Callable[[int], float],
        memo: dict[tuple[int, int], float],
        lb_memo: dict[tuple[int, int], float],
        budget: list[int],
        alpha: float = 1e9,
    ) -> tuple[float, bool]:
        """Exact pure-Python bitmask weighted Bellman Expectimax with alpha-beta pruning.

        Uses exact weighted split probabilities `p = sum(w[sub]) / sum(w[S])` and provably
        admissible weighted tree-capacity lower bounds. Returns `(value, is_exact)`.
        """
        if k_rem <= 0:
            return 0.0, True
        m = state_mask.bit_count()
        if m == 1:
            return float(k_rem), True
        total_w = mask_sum_w(state_mask)
        if total_w <= 0.0:
            return float(k_rem), True
        inv_w = 1.0 / total_w
        if k_rem == 1 and m == 2:
            return 2.0 - w_by_bit[state_mask & -state_mask] * inv_w, True

        key = (state_mask, k_rem)
        cached = memo.get(key)
        if cached is not None:
            return cached, True
        cached_lb = lb_memo.get(key)
        if cached_lb is not None and cached_lb >= alpha - 1e-9:
            return alpha, True

        base_lb = _weighted_tree_lb(state_mask, m, k_rem, total_w, inv_w, w_by_bit)
        if base_lb >= alpha - 1e-9:
            return alpha, True

        budget[0] -= 1
        if budget[0] <= 0:
            return float(k_rem), False

        forced: list[int] = []
        max_y_w = 0.0
        for c in avail_cells:
            ymask = state_mask & buckets[c][4]
            if ymask == state_mask:
                forced.append(c)
                max_y_w = total_w
            elif ymask:
                yw = mask_sum_w(ymask)
                if yw > max_y_w:
                    max_y_w = yw

        if len(forced) >= k_rem:
            val = float(k_rem)
            memo[key] = val
            return val, True

        node_lb = float(k_rem) + (total_w - max_y_w) * inv_w
        if node_lb < base_lb:
            node_lb = base_lb
        if node_lb >= alpha - 1e-9:
            if cached_lb is None or node_lb > cached_lb:
                lb_memo[key] = node_lb
            return alpha, True

        iter_cells = forced if forced else avail_cells
        w_log, w_klog, w_const = self.value_weights
        scored_cands: list[tuple[float, int, int, int, int, int]] = []
        seen_parts: set[tuple[int, int, int, int]] = set()

        for c in iter_cells:
            b0, b1, b2, b3, _ = buckets[c]
            s0 = state_mask & b0
            s1 = state_mask & b1
            s2 = state_mask & b2
            s3 = state_mask & b3
            non_zero = (s0 != 0) + (s1 != 0) + (s2 != 0) + (s3 != 0)
            if non_zero <= 1 and not forced:
                continue

            part_key = (
                s0 if s0 <= s1 else s1,
                s1 if s0 <= s1 else s0,
                s2 if s2 <= s3 else s3,
                s3 if s2 <= s3 else s2,
            )
            if part_key in seen_parts:
                continue
            seen_parts.add(part_key)

            est = 1.0
            for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                if not sub_s:
                    continue
                w_sub = mask_sum_w(sub_s)
                if w_sub <= 0.0:
                    continue
                p = w_sub * inv_w
                nk = k_rem - dk
                if nk <= 0:
                    continue
                cnt = sub_s.bit_count()
                if cnt == 1:
                    est += p * float(nk)
                elif nk == 1 and cnt == 2:
                    est += p * (2.0 - w_by_bit[sub_s & -sub_s] / w_sub)
                else:
                    h_bits = max(0.0, mask_sum_l(sub_s) / w_sub + math.log2(w_sub))
                    est += p * (
                        float(nk) + w_log * h_bits + w_klog * (nk * h_bits * 0.1) + w_const
                    )
            scored_cands.append((est, c, s0, s1, s2, s3))

        if not scored_cands:
            return float(k_rem), False

        scored_cands.sort(key=lambda t: (t[0], t[1]))
        best_val = alpha

        for _, c, s0, s1, s2, s3 in scored_cands:
            children: list[tuple[int, int, float, int, float]] = []
            total_lb = 1.0
            for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                if not sub_s:
                    continue
                w_sub = mask_sum_w(sub_s)
                if w_sub <= 0.0:
                    continue
                p = w_sub * inv_w
                cnt = sub_s.bit_count()
                nk = k_rem - dk
                if nk <= 0:
                    lb = 0.0
                elif cnt == 1:
                    lb = float(nk)
                elif nk == 1 and cnt == 2:
                    lb = 2.0 - w_by_bit[sub_s & -sub_s] / w_sub
                else:
                    ck = (sub_s, nk)
                    c_exact = memo.get(ck)
                    if c_exact is not None:
                        lb = c_exact
                    else:
                        lb = _weighted_tree_lb(sub_s, cnt, nk, w_sub, 1.0 / w_sub, w_by_bit)
                        c_lb = lb_memo.get(ck)
                        if c_lb is not None and c_lb > lb:
                            lb = c_lb
                children.append((sub_s, cnt, p, nk, lb))
                total_lb += p * lb

            if total_lb >= best_val - 1e-9:
                continue

            # Evaluate largest probability mass branches first for earliest alpha-beta cutoffs
            children.sort(key=lambda x: -x[2])
            next_avail = [u for u in avail_cells if u != c]
            accum = 1.0
            rem_lb = total_lb - 1.0
            pruned = False
            for sub_s, cnt, p, nk, lb in children:
                rem_lb -= p * lb
                if nk <= 0:
                    continue
                if cnt == 1:
                    accum += p * float(nk)
                elif nk == 1 and cnt == 2:
                    accum += p * lb
                else:
                    child_alpha = (best_val - accum - rem_lb) / p + 1e-9
                    if child_alpha <= lb - 1e-9:
                        pruned = True
                        break
                    child_val, child_ok = self._exact_bellman_weighted_bits(
                        sub_s,
                        nk,
                        next_avail,
                        buckets,
                        mask_sum_w,
                        w_by_bit,
                        mask_sum_l,
                        memo,
                        lb_memo,
                        budget,
                        alpha=child_alpha,
                    )
                    if not child_ok:
                        return float(k_rem), False
                    accum += p * child_val
                if accum + rem_lb >= best_val - 1e-9:
                    pruned = True
                    break

            if not pruned and accum < best_val - 1e-9:
                best_val = accum
                if best_val <= node_lb + 1e-9:
                    break

        if best_val < alpha - 1e-8:
            memo[key] = best_val
        else:
            if cached_lb is None or alpha > cached_lb:
                lb_memo[key] = alpha
        return best_val, True

    def _solve_exact_weighted_root(
        self,
        local_out: np.ndarray,
        local_w: np.ndarray,
        candidates: list[int],
        forced: list[int],
        opened_mask: int,
        k_rem: int,
        local_neg_wlogw: np.ndarray | None = None,
    ) -> tuple[list[tuple[float, int, float]], bool]:
        """Evaluate root candidates via exact weighted bitmask Bellman DP.

        Guarantees BOTH `best_move` (#1) and `runner_up` (#2) are 100% exact under `local_w`.
        Returns `(scored_list, completed_exact)`, falling back cleanly on node budget exhaustion.
        """
        if local_neg_wlogw is None:
            local_neg_wlogw = -local_w * np.log2(np.maximum(local_w, 1e-300))

        # Order hypotheses in descending weight so bit 0 is heaviest (enables O(1) tree LB)
        order = np.argsort(-local_w, kind="mergesort")
        sorted_out = local_out[:, order]
        sorted_w = local_w[order]
        sorted_l = local_neg_wlogw[order]

        unopened = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
        full_mask, buckets = self._build_bitmask_buckets(sorted_out, unopened)
        w_list = [float(x) for x in sorted_w.tolist()]
        l_list = [float(x) for x in sorted_l.tolist()]
        mask_sum_w = _build_chunk_sum_tables(w_list)
        w_by_bit = {1 << i: w_list[i] for i in range(len(w_list))}
        mask_sum_l = _build_chunk_sum_tables(l_list)

        total_w = mask_sum_w(full_mask)
        if total_w <= 0.0:
            return [], False
        inv_w = 1.0 / total_w

        quick = self._quick_score_weighted(
            sorted_out, sorted_w, candidates, k_rem, local_neg_wlogw=sorted_l
        )
        memo: dict[tuple[int, int], float] = {}
        lb_memo: dict[tuple[int, int], float] = {}
        budget = [self.EXACT_NODE_BUDGET]

        exact_scored: list[tuple[float, int, float]] = []
        pruned_scored: list[tuple[float, int, float]] = []
        part_cache: dict[tuple[int, int, int, int], tuple[float, bool]] = {}

        best1 = 1e9
        best2 = 1e9
        exact_count = 0
        root_alpha = 1e9

        def _record_exact(val: float, c_idx: int, entropy: float) -> None:
            nonlocal best1, best2, exact_count, root_alpha
            exact_scored.append((val, c_idx, entropy))
            exact_count += 1
            if val < best1:
                best2 = best1
                best1 = val
            elif val < best2:
                best2 = val
            if exact_count >= 2:
                root_alpha = best2 + 1e-6

        for _, c, ent in quick:
            b0, b1, b2, b3, _ = buckets[c]
            s0 = full_mask & b0
            s1 = full_mask & b1
            s2 = full_mask & b2
            s3 = full_mask & b3
            non_empty = (s0 != 0) + (s1 != 0) + (s2 != 0) + (s3 != 0)
            if non_empty <= 1 and not forced:
                continue

            part_key = (
                s0 if s0 <= s1 else s1,
                s1 if s0 <= s1 else s0,
                s2 if s2 <= s3 else s3,
                s3 if s2 <= s3 else s2,
            )
            cached_part = part_cache.get(part_key)
            if cached_part is not None:
                p_val, was_pruned = cached_part
                if not was_pruned:
                    _record_exact(p_val, c, ent)
                    continue
                if p_val >= root_alpha - 1e-9:
                    pruned_scored.append((p_val, c, ent))
                    continue

            children: list[tuple[int, int, float, int, float]] = []
            total_lb = 1.0
            for sub_s, dk in ((s0, 0), (s1, 0), (s2, 1), (s3, 1)):
                if not sub_s:
                    continue
                w_sub = mask_sum_w(sub_s)
                if w_sub <= 0.0:
                    continue
                p = w_sub * inv_w
                cnt = sub_s.bit_count()
                nk = k_rem - dk
                if nk <= 0:
                    lb = 0.0
                elif cnt == 1:
                    lb = float(nk)
                elif nk == 1 and cnt == 2:
                    lb = 2.0 - w_by_bit[sub_s & -sub_s] / w_sub
                else:
                    ck = (sub_s, nk)
                    c_exact = memo.get(ck)
                    if c_exact is not None:
                        lb = c_exact
                    else:
                        lb = _weighted_tree_lb(sub_s, cnt, nk, w_sub, 1.0 / w_sub, w_by_bit)
                        c_lb = lb_memo.get(ck)
                        if c_lb is not None and c_lb > lb:
                            lb = c_lb
                children.append((sub_s, cnt, p, nk, lb))
                total_lb += p * lb

            if total_lb >= root_alpha - 1e-9:
                lb_val = max(total_lb, root_alpha)
                part_cache[part_key] = (lb_val, True)
                pruned_scored.append((lb_val, c, ent))
                continue

            children.sort(key=lambda x: -x[2])
            next_avail = [u for u in unopened if u != c]
            acc = 1.0
            rem_lb = total_lb - 1.0
            pruned = False
            for sub_s, cnt, p, nk, lb in children:
                rem_lb -= p * lb
                if nk <= 0:
                    continue
                if cnt == 1:
                    acc += p * float(nk)
                elif nk == 1 and cnt == 2:
                    acc += p * lb
                else:
                    child_alpha = (root_alpha - acc - rem_lb) / p + 1e-9
                    if child_alpha <= lb - 1e-9:
                        pruned = True
                        break
                    child_val, child_ok = self._exact_bellman_weighted_bits(
                        sub_s,
                        nk,
                        next_avail,
                        buckets,
                        mask_sum_w,
                        w_by_bit,
                        mask_sum_l,
                        memo,
                        lb_memo,
                        budget,
                        alpha=child_alpha,
                    )
                    if not child_ok:
                        return [], False
                    acc += p * child_val
                if acc + rem_lb >= root_alpha - 1e-9:
                    pruned = True
                    break

            if pruned:
                lb_val = max(acc + rem_lb, root_alpha)
                part_cache[part_key] = (lb_val, True)
                pruned_scored.append((lb_val, c, ent))
            else:
                part_cache[part_key] = (acc, False)
                _record_exact(acc, c, ent)

        if not exact_scored:
            return [], False
        combined = exact_scored + pruned_scored
        combined.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        return combined, True

    def _evaluate_2ply_weighted(
        self,
        local_out: np.ndarray,
        local_w: np.ndarray,
        candidates: list[int],
        opened_mask: int,
        k_rem: int,
        local_neg_wlogw: np.ndarray | None = None,
    ) -> list[tuple[float, int, float]]:
        """Weighted 2-ply Expectimax under an empirical prior (precomputed entropy sums)."""
        if local_neg_wlogw is None:
            local_neg_wlogw = -local_w * np.log2(np.maximum(local_w, 1e-300))

        ply1_quick = self._quick_score_weighted(
            local_out, local_w, candidates, k_rem, local_neg_wlogw=local_neg_wlogw
        )
        top_cands = ply1_quick[: self.PLY2_TOP_K]
        unopened_all = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
        unopened_out = local_out[unopened_all]  # Slice unopened rows once instead of per-branch
        unopened_pos = {u: idx for idx, u in enumerate(unopened_all)}
        num_u = len(unopened_all)

        refined: list[tuple[float, int, float]] = []
        for _, c, entropy in top_cands:
            c_pos = unopened_pos.get(c, -1)
            out = unopened_out[c_pos] if c_pos >= 0 else local_out[c]
            keep_rows = [i for i in range(num_u) if i != c_pos]
            sub_unopened = [unopened_all[i] for i in keep_rows]
            exp_val = 0.0
            for code in (0, 1, 2, 3):
                sub_idx = np.flatnonzero(out == code)
                cnt = len(sub_idx)
                if cnt == 0:
                    continue
                sub_w_raw = local_w[sub_idx]
                p = float(sub_w_raw.sum())
                if p <= 0.0:
                    continue
                next_k = k_rem - (1 if code >= 2 else 0)
                if next_k <= 0:
                    continue
                if cnt == 1:
                    exp_val += p * float(next_k)
                    continue
                inv_p = 1.0 / p
                sub_w = sub_w_raw * inv_p
                if next_k == 1 and cnt == 2:
                    exp_val += p * (2.0 - float(sub_w.max()))
                    continue
                # Reuse precomputed local_neg_wlogw: -q log2 q = (-w log2 w + w log2 p) / p
                sub_neg_wlogw = (local_neg_wlogw[sub_idx] + sub_w_raw * math.log2(p)) * inv_p
                child_val: float | None = None
                if cnt <= 12:
                    sub_order = np.argsort(-sub_w, kind="mergesort")
                    sub_sorted_out = local_out[:, sub_idx[sub_order]]
                    full_s, sub_buckets = self._build_bitmask_buckets(
                        sub_sorted_out, sub_unopened
                    )
                    sub_w_list = [float(x) for x in sub_w[sub_order].tolist()]
                    sub_l_list = [float(x) for x in sub_neg_wlogw[sub_order].tolist()]
                    sub_w_by_bit = {1 << i: sub_w_list[i] for i in range(len(sub_w_list))}
                    sub_budget = [250]
                    val, ok = self._exact_bellman_weighted_bits(
                        full_s,
                        next_k,
                        sub_unopened,
                        sub_buckets,
                        _build_chunk_sum_tables(sub_w_list),
                        sub_w_by_bit,
                        _build_chunk_sum_tables(sub_l_list),
                        {},
                        {},
                        sub_budget,
                    )
                    if ok:
                        child_val = val
                if child_val is None:
                    sub_u = unopened_out[:, sub_idx]
                    sub_mins = sub_u.min(axis=1)
                    sub_forced_pos = [
                        i for i in range(num_u) if i != c_pos and int(sub_mins[i]) >= 2
                    ]
                    if len(sub_forced_pos) >= next_k:
                        child_val = float(next_k)
                    else:
                        if sub_forced_pos:
                            ply2_pos = sub_forced_pos
                        else:
                            sub_maxs = sub_u.max(axis=1)
                            ply2_pos = [
                                i
                                for i in range(num_u)
                                if i != c_pos and int(sub_mins[i]) != int(sub_maxs[i])
                            ] or [keep_rows[0]]
                        ply2_cands = [unopened_all[i] for i in ply2_pos]
                        ply2_scores = self._quick_score_weighted(
                            local_out,
                            sub_w,
                            ply2_cands,
                            next_k,
                            local_neg_wlogw=sub_neg_wlogw,
                            sub_out=sub_u[ply2_pos],
                        )
                        child_val = ply2_scores[0][0]
                exp_val += p * child_val
            refined.append((1.0 + exp_val, c, entropy))

        refined.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
        refined_set = {c for _, c, _ in refined}
        floor_unrefined = (refined[-1][0] + 0.01) if refined else 0.0
        tail = [(max(val, floor_unrefined), c, ent) for val, c, ent in ply1_quick if c not in refined_set]
        return refined + tail

    def _cache_key(
        self,
        board: BoardState,
        use_book: bool,
        book_version: int,
        prior_version: int,
    ) -> tuple[Any, ...]:
        return (
            board.solver_key(),
            use_book,
            book_version,
            prior_version,
            self.value_weights,
            self.EXACT_LIMIT_K1,
            self.EXACT_LIMIT_K2,
            self.EXACT_LIMIT_K3,
            self.EXACT_WEIGHTED_LIMIT,
            self.EXACT_NODE_BUDGET,
            self.PLY2_TOP_K,
            self.USE_3PLY_SELECTIVE,
            self.PLY3_MAX_HYPS,
            self.PLY3_TOP_K,
            self.PLY3_PLY2_K,
        )

    def _store_cache(
        self,
        cache_key: tuple[Any, ...],
        book_version: int,
        prior_version: int,
        res: SolverResult,
    ) -> None:
        with self._cache_lock:
            if self._opening_book_version != book_version or self._prior_version != prior_version:
                return
            if len(self._result_cache) >= 1024:
                self._result_cache.clear()
            self._result_cache[cache_key] = res

    def solve(self, board: BoardState, use_cache: bool = True) -> SolverResult:
        """Compute exact marginal probabilities and optimal next click for `board`."""
        if len(board.cells) != NUM_CELLS:
            raise ValueError(f"Expected {NUM_CELLS} cells, got {len(board.cells)}")

        t0 = time.perf_counter()
        with self._cache_lock:
            use_book = self.use_opening_book
            book = self.opening_book
            book_max_depth = self._opening_book_max_depth
            book_version = self._opening_book_version
            prior_w = self._prior_weights
            prior_version = self._prior_version
            cache_key = self._cache_key(board, use_book, book_version, prior_version)
            cached = self._result_cache.get(cache_key) if use_cache else None
        if cached is not None:
            return cached.copy(solve_time_ms=(time.perf_counter() - t0) * 1000.0)

        found = board.found_legendaries
        k_rem = max(0, NUM_LEGENDARIES - found)

        opened_count = board.opened_count
        book_hit_entry = (
            self._lookup_opening_book_entry(board, (use_book, book, book_max_depth))
            if prior_w is None
            else None
        )

        # Ultra-fast Depth-0 opening book path (< 0.1ms): exact uniform prior without scanning 27,405 cols
        if opened_count == 0 and prior_w is None and book_hit_entry is not None:
            best_idx, exp_clicks, ru_idx = book_hit_entry
            p_uniform = float(NUM_LEGENDARIES) / float(NUM_CELLS)
            probs = [p_uniform] * NUM_CELLS
            c_bins = np.bincount(OUTCOME_TABLE[best_idx], minlength=4)
            inv_tot = 1.0 / float(len(ALL_HYPOTHESES))
            best_ent = 0.0
            for cnt_raw in c_bins:
                cnt = int(cnt_raw)
                if cnt > 0:
                    p = cnt * inv_tot
                    best_ent -= p * math.log2(p)
            scored_list: list[tuple[float, int, float]] = [(exp_clicks, best_idx, best_ent)]
            if ru_idx is not None and ru_idx != best_idx:
                scored_list.append((exp_clicks + 0.01, ru_idx, best_ent))
            for idx in range(NUM_CELLS):
                if idx != best_idx and idx != ru_idx:
                    scored_list.append((exp_clicks + 0.05, idx, 0.0))
            ranked_moves = [
                MoveCandidate(
                    index=c_idx,
                    row=idx_to_rc(c_idx)[0],
                    col=idx_to_rc(c_idx)[1],
                    prob_yellow=p_uniform,
                    expected_remaining_clicks=exp_val,
                    info_gain_bits=info_bits,
                    is_probe=False,
                    is_guaranteed=False,
                )
                for exp_val, c_idx, info_bits in scored_list
            ]
            res = SolverResult(
                consistent=True,
                num_hypotheses=len(ALL_HYPOTHESES),
                found_legendaries=0,
                remaining_legendaries=NUM_LEGENDARIES,
                probs=probs,
                best_move=ranked_moves[0],
                runner_up=ranked_moves[1] if len(ranked_moves) > 1 else None,
                ranked_moves=ranked_moves,
                expected_remaining_clicks=exp_clicks,
                solver_mode="opening_book",
                solve_time_ms=(time.perf_counter() - t0) * 1000.0,
            )
            if use_cache:
                self._store_cache(cache_key, book_version, prior_version, res)
            return res.copy()

        active = self.filter_hypotheses(board)
        m = len(active)
        if m == 0 or found > NUM_LEGENDARIES:
            probs = [1.0 if (c.opened and c.bg == Rarity.YELLOW) else 0.0 for c in board.cells]
            return SolverResult(
                consistent=False,
                num_hypotheses=0,
                found_legendaries=found,
                remaining_legendaries=k_rem,
                probs=probs,
                best_move=None,
                runner_up=None,
                ranked_moves=[],
                expected_remaining_clicks=0.0,
                solver_mode="inconsistent",
                solve_time_ms=(time.perf_counter() - t0) * 1000.0,
            )

        if k_rem == 0:
            probs = [1.0 if (c.opened and c.bg == Rarity.YELLOW) else 0.0 for c in board.cells]
            res = SolverResult(
                consistent=True,
                num_hypotheses=m,
                found_legendaries=found,
                remaining_legendaries=0,
                probs=probs,
                best_move=None,
                runner_up=None,
                ranked_moves=[],
                expected_remaining_clicks=0.0,
                solver_mode="complete",
                solve_time_ms=(time.perf_counter() - t0) * 1000.0,
            )
            if use_cache:
                self._store_cache(cache_key, book_version, prior_version, res)
            return res.copy()

        opened_mask = 0
        for idx, obs in enumerate(board.cells):
            if obs.opened:
                opened_mask |= 1 << idx

        # Ultra-fast opening-book path for Depths 1..3 (< 1ms): compute exact marginals via BLAS
        # without slicing the full (30, m) outcome table when m is large.
        _book_resolved = False
        if prior_w is None and book_hit_entry is not None and m > 2500:
            mask_f32 = np.zeros(len(ALL_HYPOTHESES), dtype=np.float32)
            mask_f32[active] = 1.0
            raw_probs = (_IS_YELLOW_F32 @ mask_f32).astype(np.float64) * (1.0 / float(m))
            probs = [float(raw_probs[i]) for i in range(NUM_CELLS)]
            unopened_book = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
            forced_book = [c for c in unopened_book if raw_probs[c] >= 1.0 - 1e-9]
            best_idx, exp_clicks, ru_idx = book_hit_entry
            if not forced_book or (best_idx in forced_book and len(forced_book) < k_rem):
                solver_mode = "opening_book"
                eval_set = [best_idx] + ([ru_idx] if (ru_idx is not None and ru_idx != best_idx) else [])
                mini_sub = OUTCOME_TABLE[eval_set][:, active]
                mini_quick = self._quick_score_local(OUTCOME_TABLE, eval_set, k_rem, sub_out=mini_sub)
                mini_map = {c: (val, ent) for val, c, ent in mini_quick}
                best_q, best_ent = mini_map[best_idx]
                scored_list = [(exp_clicks, best_idx, best_ent)]
                seen_set = {best_idx}
                ru_floor = exp_clicks + 0.02
                if ru_idx is not None and ru_idx in mini_map:
                    ru_q, ru_ent = mini_map[ru_idx]
                    ru_val = exp_clicks + max(0.005, ru_q - best_q)
                    scored_list.append((ru_val, ru_idx, ru_ent))
                    seen_set.add(ru_idx)
                    ru_floor = ru_val + 0.02
                rest = [c for c in unopened_book if c not in seen_set]
                rest.sort(key=lambda c: (-round(probs[c], 6), c))
                for rank_i, c in enumerate(rest):
                    scored_list.append((ru_floor + 0.001 * rank_i, c, 0.0))
                _book_resolved = True

        if not _book_resolved:
            local_out = OUTCOME_TABLE if m == len(ALL_HYPOTHESES) else OUTCOME_TABLE[:, active]
            local_w: np.ndarray | None = None
            if prior_w is not None:
                w_sub = prior_w if m == len(ALL_HYPOTHESES) else prior_w[active]
                w_sum = float(w_sub.sum())
                if w_sum > 0.0:
                    local_w = w_sub / w_sum
                    raw_probs = (local_out >= 2).astype(np.float64) @ local_w
                else:
                    raw_probs = (local_out >= 2).mean(axis=1)
            else:
                raw_probs = (local_out >= 2).mean(axis=1)
            probs = [float(raw_probs[i]) for i in range(NUM_CELLS)]

            if local_w is None and book_hit_entry is not None:
                unopened_book = [c for c in range(NUM_CELLS) if ((opened_mask >> c) & 1) == 0]
                forced_book = [c for c in unopened_book if raw_probs[c] >= 1.0 - 1e-9]
                best_idx, exp_clicks, ru_idx = book_hit_entry
                if not forced_book or (best_idx in forced_book and len(forced_book) < k_rem):
                    solver_mode = "opening_book"
                    candidates, _ = self._informative_from_local(local_out, opened_mask)
                    quick = self._quick_score_local(local_out, candidates, k_rem)
                    quick_map = {c: (val, ent) for val, c, ent in quick}
                    best_quick_val, best_ent = quick_map.get(best_idx, (quick[0][0], 0.0))
                    others = [
                        (exp_clicks + max(0.0, val - best_quick_val), c, ent)
                        for val, c, ent in quick
                        if c != best_idx
                    ]
                    others.sort(key=lambda t: (round(t[0], 6), -round(t[2], 6), t[1]))
                    scored_list = [(exp_clicks, best_idx, best_ent)] + others
                    _book_resolved = True

        if not _book_resolved:
            candidates, forced = self._informative_from_local(local_out, opened_mask)

            if local_w is not None:
                if len(forced) >= k_rem:
                    solver_mode = "forced"
                    scored_list = [(float(k_rem), c, 0.0) for c in forced]
                else:
                    local_neg_wlogw = -local_w * np.log2(np.maximum(local_w, 1e-300))
                    if m <= self.EXACT_WEIGHTED_LIMIT or k_rem == 1:
                        exact_list, exact_ok = self._solve_exact_weighted_root(
                            local_out,
                            local_w,
                            candidates,
                            forced,
                            opened_mask,
                            k_rem,
                            local_neg_wlogw=local_neg_wlogw,
                        )
                        if exact_ok:
                            solver_mode = "adaptive_exact"
                            scored_list = exact_list
                        else:
                            solver_mode = "adaptive_2ply"
                            scored_list = self._evaluate_2ply_weighted(
                                local_out,
                                local_w,
                                candidates,
                                opened_mask,
                                k_rem,
                                local_neg_wlogw=local_neg_wlogw,
                            )
                    else:
                        solver_mode = "adaptive_2ply"
                        scored_list = self._evaluate_2ply_weighted(
                            local_out,
                            local_w,
                            candidates,
                            opened_mask,
                            k_rem,
                            local_neg_wlogw=local_neg_wlogw,
                        )
            elif len(forced) >= k_rem:
                solver_mode = "forced"
                scored_list = [(float(k_rem), c, 0.0) for c in forced]
            elif m <= self._exact_limit_for(k_rem):
                exact_list, exact_ok = self._solve_exact_root(
                    local_out, candidates, forced, opened_mask, k_rem
                )
                if exact_ok:
                    solver_mode = "exact_endgame"
                    scored_list = exact_list
                else:
                    solver_mode = "lookahead_2ply"
                    scored_list = self._evaluate_2ply(local_out, candidates, opened_mask, k_rem)
            elif self.USE_3PLY_SELECTIVE and m <= self.PLY3_MAX_HYPS:
                solver_mode = "lookahead_3ply"
                scored_list = self._evaluate_3ply_selective(local_out, candidates, opened_mask, k_rem)
            else:
                solver_mode = "lookahead_2ply"
                scored_list = self._evaluate_2ply(local_out, candidates, opened_mask, k_rem)

        ranked_moves: list[MoveCandidate] = []
        for exp_val, c_idx, info_bits in scored_list:
            r, col = idx_to_rc(c_idx)
            p_y = probs[c_idx]
            ranked_moves.append(
                MoveCandidate(
                    index=c_idx,
                    row=r,
                    col=col,
                    prob_yellow=p_y,
                    expected_remaining_clicks=exp_val,
                    info_gain_bits=info_bits,
                    is_probe=(p_y <= 1e-9),
                    is_guaranteed=(p_y >= 1.0 - 1e-9),
                )
            )

        best_move = ranked_moves[0] if ranked_moves else None
        runner_up = ranked_moves[1] if len(ranked_moves) > 1 else None
        res = SolverResult(
            consistent=True,
            num_hypotheses=m,
            found_legendaries=found,
            remaining_legendaries=k_rem,
            probs=probs,
            best_move=best_move,
            runner_up=runner_up,
            ranked_moves=ranked_moves,
            expected_remaining_clicks=best_move.expected_remaining_clicks if best_move else 0.0,
            solver_mode=solver_mode,
            solve_time_ms=(time.perf_counter() - t0) * 1000.0,
        )

        if use_cache:
            self._store_cache(cache_key, book_version, prior_version, res)
        return res.copy()

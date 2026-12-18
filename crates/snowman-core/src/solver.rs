//! Exact Bayesian + Expectimax + Bitmask Bellman DP solver for the 5x6 Snowman Lottery.
//!
//! Three-tier architecture:
//! 1. Canonical 4-way dihedral Opening Book (Depths 0..3, `< 0.05 ms`).
//! 2. Exact memoized `u64` bitmask Bellman Expectimax with admissible alpha-beta pruning
//!    (`EXACT_LIMIT_K1=30`, `EXACT_LIMIT_K2=38`, `EXACT_LIMIT_K3=22`, `EXACT_WEIGHTED_LIMIT=24`).
//! 3. Selective 3-ply Expectimax (`|S| <= 600`) and 2-ply Expectimax with calibrated value heuristic.

use std::collections::{HashMap, HashSet};
use std::hash::{BuildHasherDefault, Hasher};
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use crate::models::{
    idx_to_rc, BoardState, MoveCandidate, Rarity, SolverResult, NUM_CELLS, NUM_HYPOTHESES,
    NUM_LEGENDARIES,
};
use crate::opening_book::OpeningBook;
use crate::tables::{build_cv_tables, tables, CV_MAX_M, DEFAULT_VALUE_WEIGHTS, LB_MAX_M};

/// Minimal fast FxHasher for internal DP transposition tables (`u64` / `(u64, u64, u64, u64)` keys).
#[derive(Default)]
struct FxHasher {
    hash: u64,
}

impl Hasher for FxHasher {
    #[inline]
    fn finish(&self) -> u64 {
        self.hash
    }

    #[inline]
    fn write(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.hash = (self.hash.rotate_left(5) ^ (b as u64)).wrapping_mul(0x517cc1b727220a95);
        }
    }

    #[inline]
    fn write_u64(&mut self, i: u64) {
        self.hash = (self.hash.rotate_left(5) ^ i).wrapping_mul(0x517cc1b727220a95);
    }

    #[inline]
    fn write_usize(&mut self, i: usize) {
        self.write_u64(i as u64);
    }
}

type FxHashMap<K, V> = HashMap<K, V, BuildHasherDefault<FxHasher>>;
type FxHashSet<K> = HashSet<K, BuildHasherDefault<FxHasher>>;

#[inline]
fn dp_key(state_mask: u64, k_rem: usize) -> u64 {
    state_mask | ((k_rem as u64) << 56)
}

#[inline]
fn round6(v: f64) -> i64 {
    (v * 1_000_000.0).round() as i64
}

#[inline]
fn cmp_scored(a: &(f64, usize, f64), b: &(f64, usize, f64)) -> std::cmp::Ordering {
    round6(a.0)
        .cmp(&round6(b.0))
        .then_with(|| round6(b.2).cmp(&round6(a.2)))
        .then_with(|| a.1.cmp(&b.1))
}

#[inline]
fn canonical_part_key(s0: u64, s1: u64, s2: u64, s3: u64) -> (u64, u64, u64, u64) {
    let (a0, a1) = if s0 <= s1 { (s0, s1) } else { (s1, s0) };
    let (a2, a3) = if s2 <= s3 { (s2, s3) } else { (s3, s2) };
    (a0, a1, a2, a3)
}

/// 8-bit chunk lookup tables for O(1) weighted sums over any `u64` bitmask (up to 32 bits).
struct ChunkSumTable {
    tables: Vec<[f64; 256]>,
}

impl ChunkSumTable {
    fn build(vals: &[f64]) -> Self {
        let mut tables = Vec::with_capacity(vals.len().div_ceil(8));
        for chunk in vals.chunks(8) {
            let mut tbl = [0.0f64; 256];
            for (bit_i, &v) in chunk.iter().enumerate() {
                let step = 1usize << bit_i;
                for idx in 0..step {
                    tbl[idx | step] = tbl[idx] + v;
                }
            }
            tables.push(tbl);
        }
        Self { tables }
    }

    #[inline]
    fn sum(&self, mut mask: u64) -> f64 {
        let mut acc = 0.0;
        for tbl in &self.tables {
            if mask == 0 {
                break;
            }
            acc += tbl[(mask & 0xFF) as usize];
            mask >>= 8;
        }
        acc
    }
}

/// Provably admissible weighted tree-capacity lower bound on E[remaining clicks].
/// Requires bits of `state_mask` ordered in descending hypothesis weight (bit 0 = largest).
#[inline]
fn weighted_tree_lb(
    state_mask: u64,
    m: usize,
    k_rem: usize,
    inv_w: f64,
    w_list: &[f64],
) -> f64 {
    if k_rem == 0 {
        return 0.0;
    }
    if m <= 1 {
        return k_rem as f64;
    }

    let mut x = state_mask;
    if k_rem == 1 {
        let w1 = w_list[x.trailing_zeros() as usize];
        if m <= 3 {
            return 2.0 - w1 * inv_w;
        }
        x &= x - 1;
        let mut w23 = w_list[x.trailing_zeros() as usize];
        x &= x - 1;
        w23 += w_list[x.trailing_zeros() as usize];
        if m <= 7 {
            return 3.0 - (2.0 * w1 + w23) * inv_w;
        }
        x &= x - 1;
        let mut w47 = 0.0;
        for _ in 0..4 {
            w47 += w_list[x.trailing_zeros() as usize];
            x &= x - 1;
        }
        if m <= 15 {
            return 4.0 - (3.0 * w1 + 2.0 * w23 + w47) * inv_w;
        }
        let mut w815 = 0.0;
        for _ in 0..8 {
            w815 += w_list[x.trailing_zeros() as usize];
            x &= x - 1;
        }
        return 5.0 - (4.0 * w1 + 3.0 * w23 + 2.0 * w47 + w815) * inv_w;
    }

    if k_rem == 2 {
        if m <= 2 {
            return 2.0;
        }
        let mut w12 = w_list[x.trailing_zeros() as usize];
        x &= x - 1;
        w12 += w_list[x.trailing_zeros() as usize];
        if m <= 10 {
            return 3.0 - w12 * inv_w;
        }
        x &= x - 1;
        let mut w310 = 0.0;
        for _ in 0..8 {
            w310 += w_list[x.trailing_zeros() as usize];
            x &= x - 1;
        }
        return 4.0 - (2.0 * w12 + w310) * inv_w;
    }

    if k_rem == 3 {
        if m <= 4 {
            return 3.0;
        }
        let mut w14 = 0.0;
        for _ in 0..4 {
            w14 += w_list[x.trailing_zeros() as usize];
            x &= x - 1;
        }
        return 4.0 - w14 * inv_w;
    }

    if m <= 8 {
        return k_rem as f64;
    }
    let mut w18 = 0.0;
    for _ in 0..8 {
        w18 += w_list[x.trailing_zeros() as usize];
        x &= x - 1;
    }
    (k_rem as f64) + 1.0 - w18 * inv_w
}

/// Solver tuning parameters (matches Python `SnowmanSolver` defaults).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SolverConfig {
    pub value_weights: (f64, f64, f64),
    pub exact_limit_k1: usize,
    pub exact_limit_k2: usize,
    pub exact_limit_k3: usize,
    pub exact_weighted_limit: usize,
    pub exact_node_budget: i32,
    pub exact_large_m_budget: i32,
    pub ply2_top_k: usize,
    pub use_3ply_selective: bool,
    pub ply3_max_hyps: usize,
    pub ply3_top_k: usize,
    pub ply3_ply2_k: usize,
}

impl Default for SolverConfig {
    fn default() -> Self {
        Self {
            value_weights: DEFAULT_VALUE_WEIGHTS,
            exact_limit_k1: 30,
            exact_limit_k2: 38,
            exact_limit_k3: 22,
            exact_weighted_limit: 24,
            exact_node_budget: 3500,
            exact_large_m_budget: 450,
            ply2_top_k: 7,
            use_3ply_selective: true,
            ply3_max_hyps: 600,
            ply3_top_k: 4,
            ply3_ply2_k: 3,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
struct CacheKey {
    board_key: [u8; NUM_CELLS],
    use_book: bool,
    book_version: u64,
    prior_version: u64,
}

struct SolverInner {
    use_opening_book: bool,
    opening_book: Arc<OpeningBook>,
    opening_book_version: u64,
    prior_weights: Option<Arc<Vec<f64>>>,
    prior_version: u64,
    result_cache: HashMap<CacheKey, SolverResult>,
}

/// Optimal Bayesian + Expectimax + Exact Bellman DP solver for the 5x6 Snowman Lottery.
/// Thread-safe (`Send + Sync`).
pub struct SnowmanSolver {
    config: SolverConfig,
    cv_tables: [Vec<f64>; NUM_LEGENDARIES + 1],
    inner: Mutex<SolverInner>,
}

impl Default for SnowmanSolver {
    fn default() -> Self {
        Self::new(None, false)
    }
}

impl SnowmanSolver {
    pub const EXACT_LIMIT_K1: usize = 30;
    pub const EXACT_LIMIT_K2: usize = 38;
    pub const EXACT_LIMIT_K3: usize = 22;
    pub const EXACT_WEIGHTED_LIMIT: usize = 24;
    pub const EXACT_NODE_BUDGET: i32 = 3500;
    pub const EXACT_LARGE_M_BUDGET: i32 = 450;
    pub const PLY2_TOP_K: usize = 7;
    pub const USE_3PLY_SELECTIVE: bool = true;
    pub const PLY3_MAX_HYPS: usize = 600;
    pub const PLY3_TOP_K: usize = 4;
    pub const PLY3_PLY2_K: usize = 3;

    pub fn new(opening_book_path: Option<&Path>, use_opening_book: bool) -> Self {
        Self::with_config(SolverConfig::default(), opening_book_path, use_opening_book)
    }

    pub fn with_book(book: OpeningBook, use_opening_book: bool) -> Self {
        let solver = Self::with_config(SolverConfig::default(), None, use_opening_book);
        {
            let mut guard = solver.inner.lock().unwrap();
            guard.opening_book = Arc::new(book);
            guard.opening_book_version = 1;
        }
        solver
    }

    pub fn with_config(
        config: SolverConfig,
        opening_book_path: Option<&Path>,
        use_opening_book: bool,
    ) -> Self {
        let tbl = tables();
        let cv_tables = if config.value_weights == DEFAULT_VALUE_WEIGHTS {
            tbl.default_cv_tables.clone()
        } else {
            build_cv_tables(config.value_weights)
        };

        let book = if use_opening_book {
            opening_book_path
                .and_then(|p| OpeningBook::load_from_path(p).ok())
                .unwrap_or_default()
        } else {
            OpeningBook::empty()
        };

        Self {
            config,
            cv_tables,
            inner: Mutex::new(SolverInner {
                use_opening_book,
                opening_book: Arc::new(book),
                opening_book_version: 0,
                prior_weights: None,
                prior_version: 0,
                result_cache: HashMap::new(),
            }),
        }
    }

    pub fn config(&self) -> SolverConfig {
        self.config
    }

    pub fn set_use_opening_book(&self, enabled: bool) {
        let mut guard = self.inner.lock().unwrap();
        if guard.use_opening_book != enabled {
            guard.use_opening_book = enabled;
            guard.result_cache.clear();
        }
    }

    pub fn load_opening_book(&self, path: &Path) -> Result<usize, String> {
        let book = OpeningBook::load_from_path(path)?;
        let len = book.len();
        let mut guard = self.inner.lock().unwrap();
        guard.opening_book = Arc::new(book);
        guard.opening_book_version += 1;
        guard.result_cache.clear();
        Ok(len)
    }

    pub fn load_opening_book_str(&self, content: &str) -> Result<usize, String> {
        let book = OpeningBook::load_from_str(content)?;
        let len = book.len();
        let mut guard = self.inner.lock().unwrap();
        guard.opening_book = Arc::new(book);
        guard.opening_book_version += 1;
        guard.result_cache.clear();
        Ok(len)
    }

    pub fn opening_book_len(&self) -> usize {
        self.inner.lock().unwrap().opening_book.len()
    }

    /// Install (or clear with `None`) a normalized empirical prior over all 27,405 hypotheses.
    pub fn set_prior_weights(&self, weights: Option<Vec<f64>>) -> Result<(), String> {
        let normalized = match weights {
            None => None,
            Some(arr) => {
                if arr.len() != NUM_HYPOTHESES {
                    return Err(format!(
                        "Expected prior_weights len {NUM_HYPOTHESES}, got {}",
                        arr.len()
                    ));
                }
                let mut total = 0.0f64;
                for &w in &arr {
                    if !w.is_finite() || w <= 0.0 {
                        return Err("prior_weights must be strictly positive and finite".into());
                    }
                    total += w;
                }
                if total <= 0.0 {
                    return Err("prior_weights sum must be positive".into());
                }
                let inv = 1.0 / total;
                Some(Arc::new(arr.into_iter().map(|w| w * inv).collect()))
            }
        };

        let mut guard = self.inner.lock().unwrap();
        guard.prior_weights = normalized;
        guard.prior_version += 1;
        guard.result_cache.clear();
        Ok(())
    }

    pub fn has_empirical_prior(&self) -> bool {
        self.inner.lock().unwrap().prior_weights.is_some()
    }

    pub fn clear_cache(&self) {
        self.inner.lock().unwrap().result_cache.clear();
    }

    /// Return indices into `all_hypotheses` (`0..27405`) consistent with all opened cells.
    pub fn filter_hypotheses(&self, board: &BoardState) -> Vec<u32> {
        let tbl = tables();
        let mut active: Option<Vec<u32>> = None;

        for (idx, obs) in board.cells.iter().enumerate() {
            if !obs.opened {
                continue;
            }
            let expected: u8 =
                (if obs.bg == Rarity::Yellow { 2 } else { 0 })
                    | (if obs.border == Rarity::Yellow { 1 } else { 0 });
            let row = tbl.outcome_row(idx);
            match &mut active {
                None => {
                    let mut v = Vec::with_capacity(8192);
                    for (h, &code) in row.iter().enumerate() {
                        if code == expected {
                            v.push(h as u32);
                        }
                    }
                    if v.is_empty() {
                        return v;
                    }
                    active = Some(v);
                }
                Some(v) => {
                    v.retain(|&h| row[h as usize] == expected);
                    if v.is_empty() {
                        return Vec::new();
                    }
                }
            }
        }

        match active {
            Some(v) => v,
            None => (0..NUM_HYPOTHESES as u32).collect(),
        }
    }

    #[inline]
    fn fast_leaf_value(&self, m: usize, k_rem: usize) -> f64 {
        if k_rem == 0 {
            return 0.0;
        }
        if m <= 1 {
            return k_rem as f64;
        }
        if k_rem == 1 && m == 2 {
            return 1.5;
        }
        let (w_log, w_klog, w_const) = self.config.value_weights;
        let kf = k_rem as f64;
        let lg = (m as f64).log2();
        kf + w_log * lg + w_klog * (kf * lg * 0.1) + w_const
    }

    #[inline]
    fn exact_limit_for(&self, k_rem: usize) -> usize {
        if k_rem <= 1 {
            self.config.exact_limit_k1
        } else if k_rem == 2 {
            self.config.exact_limit_k2
        } else {
            self.config.exact_limit_k3
        }
    }

    /// Build flat `(30, m)` outcome matrix ONLY for unopened cells (skips already-opened rows!).
    fn slice_local_outcomes(active: &[u32], opened_mask: u32) -> Vec<u8> {
        let tbl = tables();
        let m = active.len();
        if m == NUM_HYPOTHESES {
            return tbl.outcome_table.clone();
        }
        let mut out = vec![0u8; NUM_CELLS * m];
        for c in 0..NUM_CELLS {
            if ((opened_mask >> c) & 1) != 0 {
                continue;
            }
            let src = tbl.outcome_row(c);
            let dst = &mut out[c * m..(c + 1) * m];
            for (i, &h) in active.iter().enumerate() {
                dst[i] = src[h as usize];
            }
        }
        out
    }

    /// Ultra-fast exact marginal yellow probabilities using 4 set bits per hypothesis (`4 * m` ops!).
    fn compute_marginals_uniform(active: &[u32]) -> [f64; NUM_CELLS] {
        let tbl = tables();
        let m = active.len();
        if m == NUM_HYPOTHESES {
            return [NUM_LEGENDARIES as f64 / NUM_CELLS as f64; NUM_CELLS];
        }
        let mut counts = [0u32; NUM_CELLS];
        let hyps = &tbl.all_hypotheses;
        for &h in active {
            let mut mask = hyps[h as usize];
            while mask != 0 {
                counts[mask.trailing_zeros() as usize] += 1;
                mask &= mask - 1;
            }
        }
        let inv_m = 1.0 / (m as f64);
        let mut probs = [0.0f64; NUM_CELLS];
        for c in 0..NUM_CELLS {
            probs[c] = (counts[c] as f64) * inv_m;
        }
        probs
    }

    /// Ultra-fast exact weighted marginal yellow probabilities using 4 set bits per hypothesis.
    fn compute_marginals_weighted(active: &[u32], local_w: &[f64]) -> [f64; NUM_CELLS] {
        let tbl = tables();
        let hyps = &tbl.all_hypotheses;
        let mut probs = [0.0f64; NUM_CELLS];
        for (&h, &w) in active.iter().zip(local_w.iter()) {
            let mut mask = hyps[h as usize];
            while mask != 0 {
                probs[mask.trailing_zeros() as usize] += w;
                mask &= mask - 1;
            }
        }
        probs
    }

    fn informative_from_local(
        local_out: &[u8],
        m: usize,
        opened_mask: u32,
    ) -> (Vec<usize>, Vec<usize>) {
        let mut unopened = Vec::with_capacity(NUM_CELLS);
        for c in 0..NUM_CELLS {
            if ((opened_mask >> c) & 1) == 0 {
                unopened.push(c);
            }
        }
        if unopened.is_empty() {
            return (Vec::new(), Vec::new());
        }

        let mut forced = Vec::new();
        let mut informative = Vec::new();
        for &c in &unopened {
            let row = &local_out[c * m..(c + 1) * m];
            let mut mn = 3u8;
            let mut mx = 0u8;
            for &v in row {
                if v < mn {
                    mn = v;
                }
                if v > mx {
                    mx = v;
                }
                if mn == 0 && mx == 3 {
                    break;
                }
            }
            if mn >= 2 {
                forced.push(c);
            }
            if mn != mx {
                informative.push(c);
            }
        }
        if !forced.is_empty() {
            return (forced.clone(), forced);
        }
        if informative.is_empty() {
            return (vec![unopened[0]], Vec::new());
        }
        (informative, Vec::new())
    }

    fn quick_score_rows(
        &self,
        local_out: &[u8],
        m: usize,
        candidates: &[usize],
        k_rem: usize,
    ) -> Vec<(f64, usize, f64)> {
        let inv_m = 1.0 / (m as f64);
        let (w_log, w_klog, w_const) = self.config.value_weights;
        let mut scored = Vec::with_capacity(candidates.len());

        for &c in candidates {
            let row = &local_out[c * m..(c + 1) * m];
            let mut counts = [0usize; 4];
            for &code in row {
                counts[(code & 3) as usize] += 1;
            }

            let mut exp_val = 0.0;
            let mut entropy = 0.0;
            for code in 0..4 {
                let cnt = counts[code];
                if cnt == 0 {
                    continue;
                }
                let p = (cnt as f64) * inv_m;
                entropy -= p * p.log2();
                let next_k = k_rem.saturating_sub(if code >= 2 { 1 } else { 0 });
                if next_k == 0 {
                    continue;
                }
                let val = if cnt == 1 {
                    next_k as f64
                } else if next_k == 1 && cnt == 2 {
                    1.5
                } else {
                    let kf = next_k as f64;
                    let lg = (cnt as f64).log2();
                    kf + w_log * lg + w_klog * (kf * lg * 0.1) + w_const
                };
                exp_val += p * val;
            }
            scored.push((1.0 + exp_val, c, entropy));
        }
        scored.sort_by(cmp_scored);
        scored
    }

    /// Build `u64` bitmask buckets `(b0, b1, b2, b3, b_yellow)` per cell for `m <= 64`.
    fn build_bitmask_buckets(
        local_out: &[u8],
        m: usize,
        unopened: &[usize],
    ) -> (u64, [(u64, u64, u64, u64, u64); NUM_CELLS]) {
        debug_assert!(m <= 64);
        let full_mask = if m == 64 { u64::MAX } else { (1u64 << m) - 1 };
        let mut buckets = [(0u64, 0u64, 0u64, 0u64, 0u64); NUM_CELLS];
        for &c in unopened {
            let row = &local_out[c * m..(c + 1) * m];
            let mut b0 = 0u64;
            let mut b1 = 0u64;
            let mut b2 = 0u64;
            let mut b3 = 0u64;
            for (i, &code) in row.iter().enumerate() {
                let bit = 1u64 << i;
                match code {
                    0 => b0 |= bit,
                    1 => b1 |= bit,
                    2 => b2 |= bit,
                    _ => b3 |= bit,
                }
            }
            buckets[c] = (b0, b1, b2, b3, b2 | b3);
        }
        (full_mask, buckets)
    }

    #[allow(clippy::too_many_arguments)]
    fn exact_bellman_bits(
        &self,
        state_mask: u64,
        k_rem: usize,
        avail_cells: &[usize],
        buckets: &[(u64, u64, u64, u64, u64); NUM_CELLS],
        memo: &mut FxHashMap<u64, f64>,
        lb_memo: &mut FxHashMap<u64, f64>,
        budget: &mut i32,
        alpha: f64,
    ) -> (f64, bool) {
        if k_rem == 0 {
            return (0.0, true);
        }
        let m = state_mask.count_ones() as usize;
        if m == 1 {
            return (k_rem as f64, true);
        }
        if k_rem == 1 && m == 2 {
            return (1.5, true);
        }

        let key = dp_key(state_mask, k_rem);
        if let Some(&cached) = memo.get(&key) {
            return (cached, true);
        }
        let cached_lb = lb_memo.get(&key).copied();
        if let Some(clb) = cached_lb {
            if clb >= alpha - 1e-9 {
                return (alpha, true);
            }
        }

        let tbl = tables();
        let base_lb = if m <= LB_MAX_M {
            tbl.lb_table[k_rem][m]
        } else {
            k_rem as f64
        };
        if base_lb >= alpha - 1e-9 {
            return (alpha, true);
        }

        *budget -= 1;
        if *budget <= 0 {
            return (self.fast_leaf_value(m, k_rem), false);
        }

        let mut forced = [0usize; NUM_CELLS];
        let mut n_forced = 0usize;
        let mut y_max = 0usize;
        for &c in avail_cells {
            let yc = (state_mask & buckets[c].4).count_ones() as usize;
            if yc == m {
                forced[n_forced] = c;
                n_forced += 1;
            }
            if yc > y_max {
                y_max = yc;
            }
        }

        if n_forced >= k_rem {
            let val = k_rem as f64;
            memo.insert(key, val);
            return (val, true);
        }

        let inv_m = 1.0 / (m as f64);
        let node_lb = if m <= LB_MAX_M {
            tbl.node_lb_table[k_rem][m][y_max.min(m)]
        } else {
            (k_rem as f64) + ((m - y_max) as f64) * inv_m
        };
        if node_lb >= alpha - 1e-9 {
            if cached_lb.is_none_or(|clb| node_lb > clb) {
                lb_memo.insert(key, node_lb);
            }
            return (alpha, true);
        }

        let iter_cells: &[usize] = if n_forced > 0 {
            &forced[..n_forced]
        } else {
            avail_cells
        };
        let cv_k = &self.cv_tables[k_rem];
        let cv_km1 = &self.cv_tables[k_rem - 1];

        let mut scored_cands: Vec<(f64, usize, u64, u64, u64, u64)> =
            Vec::with_capacity(iter_cells.len());
        let mut seen_parts: FxHashSet<(u64, u64, u64, u64)> = FxHashSet::default();

        for &c in iter_cells {
            let (b0, b1, b2, b3, _) = buckets[c];
            let s0 = state_mask & b0;
            let s1 = state_mask & b1;
            let s2 = state_mask & b2;
            let s3 = state_mask & b3;
            let non_zero =
                (s0 != 0) as u8 + (s1 != 0) as u8 + (s2 != 0) as u8 + (s3 != 0) as u8;
            if non_zero <= 1 && n_forced == 0 {
                continue;
            }

            let pk = canonical_part_key(s0, s1, s2, s3);
            if !seen_parts.insert(pk) {
                continue;
            }

            let c0 = s0.count_ones() as usize;
            let c1 = s1.count_ones() as usize;
            let c2 = s2.count_ones() as usize;
            let c3 = s3.count_ones() as usize;
            let est = 1.0 + (cv_k[c0] + cv_k[c1] + cv_km1[c2] + cv_km1[c3]) * inv_m;
            scored_cands.push((est, c, s0, s1, s2, s3));
        }

        if scored_cands.is_empty() {
            return (self.fast_leaf_value(m, k_rem), false);
        }

        scored_cands.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
        let mut best_val = alpha;

        let mut next_avail_buf = [0usize; NUM_CELLS];

        for &(_, c, s0, s1, s2, s3) in &scored_cands {
            let mut children: [(u64, usize, usize, f64); 4] = [(0, 0, 0, 0.0); 4];
            let mut n_ch = 0usize;
            let mut total_lb = 1.0;

            for (sub_s, dk) in [(s0, 0usize), (s1, 0), (s2, 1), (s3, 1)] {
                if sub_s == 0 {
                    continue;
                }
                let cnt = sub_s.count_ones() as usize;
                let nk = k_rem.saturating_sub(dk);
                let lb = if nk == 0 {
                    0.0
                } else if cnt == 1 {
                    nk as f64
                } else if nk == 1 && cnt == 2 {
                    1.5
                } else {
                    let ck = dp_key(sub_s, nk);
                    if let Some(&ce) = memo.get(&ck) {
                        ce
                    } else {
                        let mut l = if cnt <= LB_MAX_M {
                            tbl.lb_table[nk][cnt]
                        } else {
                            nk as f64
                        };
                        if let Some(&clb) = lb_memo.get(&ck) {
                            if clb > l {
                                l = clb;
                            }
                        }
                        l
                    }
                };
                children[n_ch] = (sub_s, cnt, nk, lb);
                n_ch += 1;
                total_lb += ((cnt as f64) * inv_m) * lb;
            }

            if total_lb >= best_val - 1e-9 {
                continue;
            }

            // Sort children descending by cnt
            let ch_slice = &mut children[..n_ch];
            ch_slice.sort_by(|a, b| b.1.cmp(&a.1));

            let mut n_next = 0usize;
            for &u in avail_cells {
                if u != c {
                    next_avail_buf[n_next] = u;
                    n_next += 1;
                }
            }

            let mut accum = 1.0;
            let mut rem_lb = total_lb - 1.0;
            let mut pruned = false;

            for &(sub_s, cnt, nk, lb) in ch_slice.iter() {
                let p = (cnt as f64) * inv_m;
                rem_lb -= p * lb;
                if nk == 0 {
                    continue;
                }
                if cnt == 1 {
                    accum += p * (nk as f64);
                } else if nk == 1 && cnt == 2 {
                    accum += p * 1.5;
                } else {
                    let child_alpha = (best_val - accum - rem_lb) / p + 1e-9;
                    if child_alpha <= lb - 1e-9 {
                        pruned = true;
                        break;
                    }
                    let (child_val, child_ok) = self.exact_bellman_bits(
                        sub_s,
                        nk,
                        &next_avail_buf[..n_next],
                        buckets,
                        memo,
                        lb_memo,
                        budget,
                        child_alpha,
                    );
                    if !child_ok {
                        return (self.fast_leaf_value(m, k_rem), false);
                    }
                    accum += p * child_val;
                }
                if accum + rem_lb >= best_val - 1e-9 {
                    pruned = true;
                    break;
                }
            }

            if !pruned && accum < best_val - 1e-9 {
                best_val = accum;
                if best_val <= node_lb + 1e-9 {
                    break;
                }
            }
        }

        if best_val < alpha - 1e-8 {
            memo.insert(key, best_val);
        } else if cached_lb.is_none_or(|clb| alpha > clb) {
            lb_memo.insert(key, alpha);
        }
        (best_val, true)
    }

    fn solve_exact_root(
        &self,
        local_out: &[u8],
        m: usize,
        candidates: &[usize],
        forced: &[usize],
        opened_mask: u32,
        k_rem: usize,
    ) -> (Vec<(f64, usize, f64)>, bool) {
        let inv_m = 1.0 / (m as f64);
        let unopened: Vec<usize> = (0..NUM_CELLS)
            .filter(|&c| ((opened_mask >> c) & 1) == 0)
            .collect();
        let (full_mask, buckets) = Self::build_bitmask_buckets(local_out, m, &unopened);
        let quick = self.quick_score_rows(local_out, m, candidates, k_rem);

        let mut memo: FxHashMap<u64, f64> = FxHashMap::default();
        let mut lb_memo: FxHashMap<u64, f64> = FxHashMap::default();
        let mut budget = if m > 24 {
            self.config.exact_node_budget.min(self.config.exact_large_m_budget)
        } else {
            self.config.exact_node_budget
        };

        let mut exact_scored: Vec<(f64, usize, f64)> = Vec::new();
        let mut pruned_scored: Vec<(f64, usize, f64)> = Vec::new();
        let mut part_cache: FxHashMap<(u64, u64, u64, u64), (f64, bool)> = FxHashMap::default();

        let mut best1 = 1e9f64;
        let mut best2 = 1e9f64;
        let mut exact_count = 0usize;
        let mut root_alpha = 1e9f64;

        let tbl = tables();
        let mut next_avail_buf = [0usize; NUM_CELLS];

        for &(_, c, ent) in &quick {
            let (b0, b1, b2, b3, _) = buckets[c];
            let s0 = full_mask & b0;
            let s1 = full_mask & b1;
            let s2 = full_mask & b2;
            let s3 = full_mask & b3;
            let non_empty =
                (s0 != 0) as u8 + (s1 != 0) as u8 + (s2 != 0) as u8 + (s3 != 0) as u8;
            if non_empty <= 1 && forced.is_empty() {
                continue;
            }

            let pk = canonical_part_key(s0, s1, s2, s3);
            if let Some(&(p_val, was_pruned)) = part_cache.get(&pk) {
                if !was_pruned {
                    exact_scored.push((p_val, c, ent));
                    exact_count += 1;
                    if p_val < best1 {
                        best2 = best1;
                        best1 = p_val;
                    } else if p_val < best2 {
                        best2 = p_val;
                    }
                    if exact_count >= 2 {
                        root_alpha = best2 + 1e-6;
                    }
                    continue;
                }
                if p_val >= root_alpha - 1e-9 {
                    pruned_scored.push((p_val, c, ent));
                    continue;
                }
            }

            let mut children: [(u64, usize, usize, f64); 4] = [(0, 0, 0, 0.0); 4];
            let mut n_ch = 0usize;
            let mut total_lb = 1.0;

            for (sub_s, dk) in [(s0, 0usize), (s1, 0), (s2, 1), (s3, 1)] {
                if sub_s == 0 {
                    continue;
                }
                let cnt = sub_s.count_ones() as usize;
                let nk = k_rem.saturating_sub(dk);
                let lb = if nk == 0 {
                    0.0
                } else if cnt == 1 {
                    nk as f64
                } else if nk == 1 && cnt == 2 {
                    1.5
                } else {
                    let ck = dp_key(sub_s, nk);
                    if let Some(&ce) = memo.get(&ck) {
                        ce
                    } else {
                        let mut l = if cnt <= LB_MAX_M {
                            tbl.lb_table[nk][cnt]
                        } else {
                            nk as f64
                        };
                        if let Some(&clb) = lb_memo.get(&ck) {
                            if clb > l {
                                l = clb;
                            }
                        }
                        l
                    }
                };
                children[n_ch] = (sub_s, cnt, nk, lb);
                n_ch += 1;
                total_lb += ((cnt as f64) * inv_m) * lb;
            }

            if total_lb >= root_alpha - 1e-9 {
                let lb_val = total_lb.max(root_alpha);
                part_cache.insert(pk, (lb_val, true));
                pruned_scored.push((lb_val, c, ent));
                continue;
            }

            let ch_slice = &mut children[..n_ch];
            ch_slice.sort_by(|a, b| b.1.cmp(&a.1));

            let mut n_next = 0usize;
            for &u in &unopened {
                if u != c {
                    next_avail_buf[n_next] = u;
                    n_next += 1;
                }
            }

            let mut acc = 1.0;
            let mut rem_lb = total_lb - 1.0;
            let mut pruned = false;

            for &(sub_s, cnt, nk, lb) in ch_slice.iter() {
                let p = (cnt as f64) * inv_m;
                rem_lb -= p * lb;
                if nk == 0 {
                    continue;
                }
                if cnt == 1 {
                    acc += p * (nk as f64);
                } else if nk == 1 && cnt == 2 {
                    acc += p * 1.5;
                } else {
                    let child_alpha = (root_alpha - acc - rem_lb) / p + 1e-9;
                    if child_alpha <= lb - 1e-9 {
                        pruned = true;
                        break;
                    }
                    let (child_val, child_ok) = self.exact_bellman_bits(
                        sub_s,
                        nk,
                        &next_avail_buf[..n_next],
                        &buckets,
                        &mut memo,
                        &mut lb_memo,
                        &mut budget,
                        child_alpha,
                    );
                    if !child_ok {
                        return (Vec::new(), false);
                    }
                    acc += p * child_val;
                }
                if acc + rem_lb >= root_alpha - 1e-9 {
                    pruned = true;
                    break;
                }
            }

            if pruned {
                let lb_val = (acc + rem_lb).max(root_alpha);
                part_cache.insert(pk, (lb_val, true));
                pruned_scored.push((lb_val, c, ent));
            } else {
                part_cache.insert(pk, (acc, false));
                exact_scored.push((acc, c, ent));
                exact_count += 1;
                if acc < best1 {
                    best2 = best1;
                    best1 = acc;
                } else if acc < best2 {
                    best2 = acc;
                }
                if exact_count >= 2 {
                    root_alpha = best2 + 1e-6;
                }
            }
        }

        if exact_scored.is_empty() {
            return (Vec::new(), false);
        }
        exact_scored.extend(pruned_scored);
        exact_scored.sort_by(cmp_scored);
        (exact_scored, true)
    }

    fn evaluate_2ply(
        &self,
        local_out: &[u8],
        m: usize,
        candidates: &[usize],
        opened_mask: u32,
        k_rem: usize,
    ) -> Vec<(f64, usize, f64)> {
        let inv_m = 1.0 / (m as f64);
        let ply1_quick = self.quick_score_rows(local_out, m, candidates, k_rem);
        let top_k = self.config.ply2_top_k.min(ply1_quick.len());

        let unopened_all: Vec<usize> = (0..NUM_CELLS)
            .filter(|&c| ((opened_mask >> c) & 1) == 0)
            .collect();

        let mut refined = Vec::with_capacity(top_k);
        let mut sub_idx: Vec<usize> = Vec::with_capacity(m);
        let mut sub_unopened_buf = [0usize; NUM_CELLS];

        for &(_, c, entropy) in &ply1_quick[..top_k] {
            let row_c = &local_out[c * m..(c + 1) * m];
            let mut n_sub_u = 0usize;
            for &u in &unopened_all {
                if u != c {
                    sub_unopened_buf[n_sub_u] = u;
                    n_sub_u += 1;
                }
            }
            let sub_unopened = &sub_unopened_buf[..n_sub_u];
            let mut exp_val = 0.0;

            for code in 0u8..4 {
                sub_idx.clear();
                for (i, &v) in row_c.iter().enumerate() {
                    if v == code {
                        sub_idx.push(i);
                    }
                }
                let cnt = sub_idx.len();
                if cnt == 0 {
                    continue;
                }
                let p = (cnt as f64) * inv_m;
                let next_k = k_rem.saturating_sub(if code >= 2 { 1 } else { 0 });
                if next_k == 0 {
                    continue;
                }
                if cnt == 1 {
                    exp_val += p * (next_k as f64);
                    continue;
                }
                if next_k == 1 && cnt == 2 {
                    exp_val += p * 1.5;
                    continue;
                }

                let mut child_val: Option<f64> = None;
                if cnt <= 12 {
                    let mut buckets = [(0u64, 0u64, 0u64, 0u64, 0u64); NUM_CELLS];
                    let full_s = (1u64 << cnt) - 1;
                    for &u in sub_unopened {
                        let src = &local_out[u * m..(u + 1) * m];
                        let mut b0 = 0u64;
                        let mut b1 = 0u64;
                        let mut b2 = 0u64;
                        let mut b3 = 0u64;
                        for (j, &idx) in sub_idx.iter().enumerate() {
                            let bit = 1u64 << j;
                            match src[idx] {
                                0 => b0 |= bit,
                                1 => b1 |= bit,
                                2 => b2 |= bit,
                                _ => b3 |= bit,
                            }
                        }
                        buckets[u] = (b0, b1, b2, b3, b2 | b3);
                    }
                    let mut sub_memo = FxHashMap::default();
                    let mut sub_lb_memo = FxHashMap::default();
                    let mut sub_budget = 250;
                    let (val, ok) = self.exact_bellman_bits(
                        full_s,
                        next_k,
                        sub_unopened,
                        &buckets,
                        &mut sub_memo,
                        &mut sub_lb_memo,
                        &mut sub_budget,
                        1e9,
                    );
                    if ok {
                        child_val = Some(val);
                    }
                }

                let cv = if let Some(v) = child_val {
                    v
                } else {
                    self.best_1ply_over_subset(local_out, m, &sub_idx, sub_unopened, usize::MAX, next_k)
                };
                exp_val += p * cv;
            }
            refined.push((1.0 + exp_val, c, entropy));
        }

        refined.sort_by(cmp_scored);
        let floor_unrefined = refined.last().map_or(0.0, |t| t.0 + 0.01);
        let mut out = refined;
        let mut in_refined = [false; NUM_CELLS];
        for &(_, c, _) in &out {
            in_refined[c] = true;
        }
        for &(val, c, ent) in &ply1_quick {
            if !in_refined[c] {
                out.push((val.max(floor_unrefined), c, ent));
            }
        }
        out
    }

    /// Evaluate the best 1-ply expected value on a subset of columns `sub_idx` without copying the full matrix.
    fn best_1ply_over_subset(
        &self,
        local_out: &[u8],
        m: usize,
        sub_idx: &[usize],
        cands: &[usize],
        skip_cell: usize,
        k_rem: usize,
    ) -> f64 {
        let cnt = sub_idx.len();
        let inv_cnt = 1.0 / (cnt as f64);
        let (w_log, w_klog, w_const) = self.config.value_weights;
        let use_cv = cnt <= CV_MAX_M;
        let cv_k = &self.cv_tables[k_rem];
        let cv_km1 = &self.cv_tables[k_rem - 1];

        let mut forced_count = 0usize;
        let mut best_forced = f64::INFINITY;
        let mut best_any = f64::INFINITY;

        for &u in cands {
            if u == skip_cell {
                continue;
            }
            let row = &local_out[u * m..(u + 1) * m];
            let mut counts = [0usize; 4];
            for &idx in sub_idx {
                counts[(row[idx] & 3) as usize] += 1;
            }
            let is_forced = counts[0] == 0 && counts[1] == 0;
            if is_forced {
                forced_count += 1;
                if forced_count >= k_rem {
                    return k_rem as f64;
                }
            }
            let non_zero = (counts[0] != 0) as u8
                + (counts[1] != 0) as u8
                + (counts[2] != 0) as u8
                + (counts[3] != 0) as u8;
            if non_zero <= 1 && !is_forced {
                continue;
            }

            let val = if use_cv {
                1.0 + (cv_k[counts[0]] + cv_k[counts[1]] + cv_km1[counts[2]] + cv_km1[counts[3]])
                    * inv_cnt
            } else {
                let mut exp = 0.0;
                for code in 0..4 {
                    let c_bin = counts[code];
                    if c_bin == 0 {
                        continue;
                    }
                    let nk = k_rem.saturating_sub(if code >= 2 { 1 } else { 0 });
                    if nk == 0 {
                        continue;
                    }
                    let v = if c_bin == 1 {
                        nk as f64
                    } else if nk == 1 && c_bin == 2 {
                        1.5
                    } else {
                        let kf = nk as f64;
                        let lg = (c_bin as f64).log2();
                        kf + w_log * lg + w_klog * (kf * lg * 0.1) + w_const
                    };
                    exp += ((c_bin as f64) * inv_cnt) * v;
                }
                1.0 + exp
            };

            if is_forced {
                if val < best_forced {
                    best_forced = val;
                }
            } else if val < best_any {
                best_any = val;
            }
        }

        if forced_count > 0 {
            best_forced
        } else if best_any.is_finite() {
            best_any
        } else {
            1.0 + self.fast_leaf_value(cnt, k_rem)
        }
    }

    fn evaluate_3ply_selective(
        &self,
        local_out: &[u8],
        m: usize,
        candidates: &[usize],
        opened_mask: u32,
        k_rem: usize,
    ) -> Vec<(f64, usize, f64)> {
        let inv_m = 1.0 / (m as f64);
        let ply1_quick = self.quick_score_rows(local_out, m, candidates, k_rem);
        let top_k = self.config.ply3_top_k.min(ply1_quick.len());

        let unopened_all: Vec<usize> = (0..NUM_CELLS)
            .filter(|&c| ((opened_mask >> c) & 1) == 0)
            .collect();

        let mut exact_cache: FxHashMap<(u64, u64, usize), f64> = FxHashMap::default();
        let mut ply2_cache: FxHashMap<(u64, u64, usize), f64> = FxHashMap::default();
        let mut refined = Vec::with_capacity(top_k);

        let mut sub1_idx: Vec<usize> = Vec::with_capacity(m);
        let mut sub2_rel: Vec<usize> = Vec::with_capacity(m);
        let mut unopened1_buf = [0usize; NUM_CELLS];
        // Compact L1-resident matrix for `sub1` (max 30 * 600 = 18 KB!)
        let mut compact_sub1: Vec<u8> = Vec::with_capacity(NUM_CELLS * m.min(600));

        for &(_, c1, entropy) in &ply1_quick[..top_k] {
            let row1 = &local_out[c1 * m..(c1 + 1) * m];
            let mut n_u1 = 0usize;
            for &u in &unopened_all {
                if u != c1 {
                    unopened1_buf[n_u1] = u;
                    n_u1 += 1;
                }
            }
            let unopened1 = &unopened1_buf[..n_u1];
            let mut exp1 = 0.0;

            for code1 in 0u8..4 {
                sub1_idx.clear();
                let mut h1 = 0xcbf29ce484222325u64;
                let mut h2 = 0x9e3779b97f4a7c15u64;
                for (i, &v) in row1.iter().enumerate() {
                    if v == code1 {
                        sub1_idx.push(i);
                        h1 = (h1 ^ (i as u64)).wrapping_mul(0x100000001b3);
                        h2 = h2.wrapping_add(((i as u64).wrapping_mul(0x517cc1b727220a95)).rotate_left(13));
                    }
                }
                let cnt1 = sub1_idx.len();
                if cnt1 == 0 {
                    continue;
                }
                let p1 = (cnt1 as f64) * inv_m;
                let nk1 = k_rem.saturating_sub(if code1 >= 2 { 1 } else { 0 });
                if nk1 == 0 {
                    continue;
                }
                if cnt1 == 1 {
                    exp1 += p1 * (nk1 as f64);
                    continue;
                }
                if nk1 == 1 && cnt1 == 2 {
                    exp1 += p1 * 1.5;
                    continue;
                }

                let cache_k = (h1 ^ ((cnt1 as u64) << 48), h2, nk1);

                let exact_cap = if nk1 == 1 { 12 } else { 10 };
                if cnt1 <= exact_cap.min(self.exact_limit_for(nk1)) {
                    if let Some(&cached_ex) = exact_cache.get(&cache_k) {
                        exp1 += p1 * cached_ex;
                        continue;
                    }
                    let mut sub_buckets = [(0u64, 0u64, 0u64, 0u64, 0u64); NUM_CELLS];
                    let full_s = (1u64 << cnt1) - 1;
                    for &u in unopened1 {
                        let src = &local_out[u * m..(u + 1) * m];
                        let mut b0 = 0u64;
                        let mut b1 = 0u64;
                        let mut b2 = 0u64;
                        let mut b3 = 0u64;
                        for (j, &idx) in sub1_idx.iter().enumerate() {
                            let bit = 1u64 << j;
                            match src[idx] {
                                0 => b0 |= bit,
                                1 => b1 |= bit,
                                2 => b2 |= bit,
                                _ => b3 |= bit,
                            }
                        }
                        sub_buckets[u] = (b0, b1, b2, b3, b2 | b3);
                    }
                    let mut sub_memo = FxHashMap::default();
                    let mut sub_lb_memo = FxHashMap::default();
                    let mut sub_budget = 140;
                    let (val, ok) = self.exact_bellman_bits(
                        full_s,
                        nk1,
                        unopened1,
                        &sub_buckets,
                        &mut sub_memo,
                        &mut sub_lb_memo,
                        &mut sub_budget,
                        1e9,
                    );
                    if ok {
                        exact_cache.insert(cache_k, val);
                        exp1 += p1 * val;
                        continue;
                    }
                }

                if let Some(&cached_p2) = ply2_cache.get(&cache_k) {
                    exp1 += p1 * cached_p2;
                    continue;
                }

                // Pack sub1 rows contiguously into L1 cache (n_u1 * cnt1 bytes) & score ply-2 in one pass
                compact_sub1.resize(n_u1 * cnt1, 0);
                let inv_cnt1 = 1.0 / (cnt1 as f64);
                let cv_k1 = &self.cv_tables[nk1];
                let cv_k1m1 = &self.cv_tables[nk1 - 1];
                let mut forced1_pos = [0usize; NUM_CELLS];
                let mut n_forced1 = 0usize;
                let mut cand2_scored: [(f64, usize); NUM_CELLS] = [(0.0, 0); NUM_CELLS];
                let mut n_cand2 = 0usize;

                for (pos, &u) in unopened1.iter().enumerate() {
                    let src = &local_out[u * m..(u + 1) * m];
                    let dst = &mut compact_sub1[pos * cnt1..(pos + 1) * cnt1];
                    let mut counts = [0usize; 4];
                    for (j, &idx) in sub1_idx.iter().enumerate() {
                        let code = src[idx];
                        dst[j] = code;
                        counts[(code & 3) as usize] += 1;
                    }
                    let is_forced = counts[0] == 0 && counts[1] == 0;
                    if is_forced {
                        forced1_pos[n_forced1] = pos;
                        n_forced1 += 1;
                    }
                    let non_zero = (counts[0] != 0) as u8
                        + (counts[1] != 0) as u8
                        + (counts[2] != 0) as u8
                        + (counts[3] != 0) as u8;
                    if non_zero > 1 || is_forced {
                        let est = 1.0
                            + (cv_k1[counts[0]]
                                + cv_k1[counts[1]]
                                + cv_k1m1[counts[2]]
                                + cv_k1m1[counts[3]])
                                * inv_cnt1;
                        cand2_scored[n_cand2] = (est, pos);
                        n_cand2 += 1;
                    }
                }

                if n_forced1 >= nk1 {
                    let v = nk1 as f64;
                    ply2_cache.insert(cache_k, v);
                    exp1 += p1 * v;
                    continue;
                }

                if n_forced1 > 0 {
                    let mut write = 0usize;
                    for r in 0..n_cand2 {
                        if forced1_pos[..n_forced1].contains(&cand2_scored[r].1) {
                            cand2_scored[write] = cand2_scored[r];
                            write += 1;
                        }
                    }
                    n_cand2 = write;
                }
                if n_cand2 == 0 {
                    cand2_scored[0] = (0.0, 0);
                    n_cand2 = 1;
                }
                let cand2_slice = &mut cand2_scored[..n_cand2];
                cand2_slice.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
                let top2_len = self.config.ply3_ply2_k.min(n_cand2);

                let mut best_v2 = 1e9f64;
                for &(_, p2_pos) in &cand2_slice[..top2_len] {
                    let row2 = &compact_sub1[p2_pos * cnt1..(p2_pos + 1) * cnt1];
                    let mut counts2 = [0usize; 4];
                    for &code in row2 {
                        counts2[(code & 3) as usize] += 1;
                    }
                    let mut branches2: [(usize, usize, u8); 4] = [(0, 0, 0); 4];
                    let mut n_b2 = 0usize;
                    let mut rem_lb2 = 0.0;
                    for code2 in 0u8..4 {
                        let cnt2 = counts2[code2 as usize];
                        if cnt2 == 0 {
                            continue;
                        }
                        let nk2 = nk1.saturating_sub(if code2 >= 2 { 1 } else { 0 });
                        if nk2 == 0 {
                            continue;
                        }
                        branches2[n_b2] = (cnt2, nk2, code2);
                        n_b2 += 1;
                        rem_lb2 += ((cnt2 as f64) * inv_cnt1) * (nk2 as f64);
                    }
                    if 1.0 + rem_lb2 >= best_v2 - 1e-9 {
                        continue;
                    }
                    let b2_slice = &mut branches2[..n_b2];
                    b2_slice.sort_by(|a, b| b.0.cmp(&a.0));

                    let mut exp2 = 0.0;
                    let mut pruned2 = false;

                    for &(cnt2, nk2, code2) in b2_slice.iter() {
                        let p2 = (cnt2 as f64) * inv_cnt1;
                        rem_lb2 -= p2 * (nk2 as f64);
                        if cnt2 == 1 {
                            exp2 += p2 * (nk2 as f64);
                        } else if nk2 == 1 && cnt2 == 2 {
                            exp2 += p2 * 1.5;
                        } else {
                            sub2_rel.clear();
                            for (j, &v) in row2.iter().enumerate() {
                                if v == code2 {
                                    sub2_rel.push(j);
                                }
                            }
                            // Ultra-fast ply-3 leaf scan directly on L1-hot `compact_sub1`!
                            let cv_k2 = &self.cv_tables[nk2];
                            let cv_k2m1 = &self.cv_tables[nk2 - 1];
                            let inv_cnt2 = 1.0 / (cnt2 as f64);
                            let mut forced2 = 0usize;
                            let mut min_sum = f64::INFINITY;
                            for p3 in 0..n_u1 {
                                if p3 == p2_pos {
                                    continue;
                                }
                                let r3 = &compact_sub1[p3 * cnt1..(p3 + 1) * cnt1];
                                let mut c3 = [0usize; 4];
                                for &j in &sub2_rel {
                                    c3[(r3[j] & 3) as usize] += 1;
                                }
                                if c3[0] == 0 && c3[1] == 0 {
                                    forced2 += 1;
                                    if forced2 >= nk2 {
                                        min_sum = -1.0; // Signal forced exact nk2
                                        break;
                                    }
                                }
                                let s = cv_k2[c3[0]] + cv_k2[c3[1]] + cv_k2m1[c3[2]] + cv_k2m1[c3[3]];
                                if s < min_sum {
                                    min_sum = s;
                                }
                            }
                            let child2_val = if min_sum < 0.0 {
                                nk2 as f64
                            } else {
                                1.0 + min_sum * inv_cnt2
                            };
                            exp2 += p2 * child2_val;
                        }
                        if 1.0 + exp2 + rem_lb2 >= best_v2 - 1e-9 {
                            pruned2 = true;
                            break;
                        }
                    }
                    if !pruned2 {
                        let v2 = 1.0 + exp2;
                        if v2 < best_v2 {
                            best_v2 = v2;
                        }
                    }
                }

                ply2_cache.insert(cache_k, best_v2);
                exp1 += p1 * best_v2;
            }
            refined.push((1.0 + exp1, c1, entropy));
        }

        refined.sort_by(cmp_scored);
        let floor_unrefined = refined.last().map_or(0.0, |t| t.0 + 0.01);
        let mut out = refined;
        let mut in_refined = [false; NUM_CELLS];
        for &(_, c, _) in &out {
            in_refined[c] = true;
        }
        for &(val, c, ent) in &ply1_quick {
            if !in_refined[c] {
                out.push((val.max(floor_unrefined), c, ent));
            }
        }
        out
    }

    fn quick_score_weighted(
        &self,
        local_out: &[u8],
        m: usize,
        local_w: &[f64],
        local_neg_wlogw: &[f64],
        candidates: &[usize],
        k_rem: usize,
    ) -> Vec<(f64, usize, f64)> {
        let (w_log, w_klog, w_const) = self.config.value_weights;
        let mut scored = Vec::with_capacity(candidates.len());

        for &cand in candidates {
            let row = &local_out[cand * m..(cand + 1) * m];
            let mut p_bins = [0.0f64; 4];
            let mut l_bins = [0.0f64; 4];
            let mut c_bins = [0usize; 4];

            for i in 0..m {
                let code = (row[i] & 3) as usize;
                c_bins[code] += 1;
                p_bins[code] += local_w[i];
                l_bins[code] += local_neg_wlogw[i];
            }

            let mut exp_val = 0.0;
            let mut entropy = 0.0;
            for code in 0..4 {
                let cnt = c_bins[code];
                if cnt == 0 {
                    continue;
                }
                let p = p_bins[code];
                if p <= 0.0 {
                    continue;
                }
                let lg_p = p.log2();
                entropy -= p * lg_p;
                let next_k = k_rem.saturating_sub(if code >= 2 { 1 } else { 0 });
                if next_k == 0 {
                    continue;
                }
                let val = if cnt == 1 {
                    next_k as f64
                } else {
                    let h_bits = (l_bins[code] / p + lg_p).max(0.0);
                    let kf = next_k as f64;
                    kf + w_log * h_bits + w_klog * (kf * h_bits * 0.1) + w_const
                };
                exp_val += p * val;
            }
            scored.push((1.0 + exp_val, cand, entropy));
        }

        scored.sort_by(cmp_scored);
        scored
    }

    #[allow(clippy::too_many_arguments)]
    fn exact_bellman_weighted_bits(
        &self,
        state_mask: u64,
        k_rem: usize,
        avail_cells: &[usize],
        buckets: &[(u64, u64, u64, u64, u64); NUM_CELLS],
        sum_w: &ChunkSumTable,
        w_list: &[f64],
        sum_l: &ChunkSumTable,
        memo: &mut FxHashMap<u64, f64>,
        lb_memo: &mut FxHashMap<u64, f64>,
        budget: &mut i32,
        alpha: f64,
    ) -> (f64, bool) {
        if k_rem == 0 {
            return (0.0, true);
        }
        let m = state_mask.count_ones() as usize;
        if m == 1 {
            return (k_rem as f64, true);
        }
        let total_w = sum_w.sum(state_mask);
        if total_w <= 0.0 {
            return (k_rem as f64, true);
        }
        let inv_w = 1.0 / total_w;
        if k_rem == 1 && m == 2 {
            return (2.0 - w_list[state_mask.trailing_zeros() as usize] * inv_w, true);
        }

        let key = dp_key(state_mask, k_rem);
        if let Some(&cached) = memo.get(&key) {
            return (cached, true);
        }
        let cached_lb = lb_memo.get(&key).copied();
        if let Some(clb) = cached_lb {
            if clb >= alpha - 1e-9 {
                return (alpha, true);
            }
        }

        let base_lb = weighted_tree_lb(state_mask, m, k_rem, inv_w, w_list);
        if base_lb >= alpha - 1e-9 {
            return (alpha, true);
        }

        *budget -= 1;
        if *budget <= 0 {
            return (k_rem as f64, false);
        }

        let mut forced = [0usize; NUM_CELLS];
        let mut n_forced = 0usize;
        let mut max_y_w = 0.0f64;
        for &c in avail_cells {
            let ymask = state_mask & buckets[c].4;
            if ymask == state_mask {
                forced[n_forced] = c;
                n_forced += 1;
                max_y_w = total_w;
            } else if ymask != 0 {
                let yw = sum_w.sum(ymask);
                if yw > max_y_w {
                    max_y_w = yw;
                }
            }
        }

        if n_forced >= k_rem {
            let val = k_rem as f64;
            memo.insert(key, val);
            return (val, true);
        }

        let node_lb = ((k_rem as f64) + (total_w - max_y_w) * inv_w).max(base_lb);
        if node_lb >= alpha - 1e-9 {
            if cached_lb.is_none_or(|clb| node_lb > clb) {
                lb_memo.insert(key, node_lb);
            }
            return (alpha, true);
        }

        let iter_cells: &[usize] = if n_forced > 0 {
            &forced[..n_forced]
        } else {
            avail_cells
        };
        let (w_log, w_klog, w_const) = self.config.value_weights;
        let mut scored_cands: Vec<(f64, usize, u64, u64, u64, u64)> =
            Vec::with_capacity(iter_cells.len());
        let mut seen_parts: FxHashSet<(u64, u64, u64, u64)> = FxHashSet::default();

        for &c in iter_cells {
            let (b0, b1, b2, b3, _) = buckets[c];
            let s0 = state_mask & b0;
            let s1 = state_mask & b1;
            let s2 = state_mask & b2;
            let s3 = state_mask & b3;
            let non_zero =
                (s0 != 0) as u8 + (s1 != 0) as u8 + (s2 != 0) as u8 + (s3 != 0) as u8;
            if non_zero <= 1 && n_forced == 0 {
                continue;
            }
            let pk = canonical_part_key(s0, s1, s2, s3);
            if !seen_parts.insert(pk) {
                continue;
            }

            let mut est = 1.0;
            for (sub_s, dk) in [(s0, 0usize), (s1, 0), (s2, 1), (s3, 1)] {
                if sub_s == 0 {
                    continue;
                }
                let w_sub = sum_w.sum(sub_s);
                if w_sub <= 0.0 {
                    continue;
                }
                let p = w_sub * inv_w;
                let nk = k_rem.saturating_sub(dk);
                if nk == 0 {
                    continue;
                }
                let cnt = sub_s.count_ones() as usize;
                if cnt == 1 {
                    est += p * (nk as f64);
                } else if nk == 1 && cnt == 2 {
                    est += p * (2.0 - w_list[sub_s.trailing_zeros() as usize] / w_sub);
                } else {
                    let h_bits = (sum_l.sum(sub_s) / w_sub + w_sub.log2()).max(0.0);
                    let kf = nk as f64;
                    est += p * (kf + w_log * h_bits + w_klog * (kf * h_bits * 0.1) + w_const);
                }
            }
            scored_cands.push((est, c, s0, s1, s2, s3));
        }

        if scored_cands.is_empty() {
            return (k_rem as f64, false);
        }
        scored_cands.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
        let mut best_val = alpha;
        let mut next_avail_buf = [0usize; NUM_CELLS];

        for &(_, c, s0, s1, s2, s3) in &scored_cands {
            let mut children: [(u64, usize, f64, usize, f64); 4] = [(0, 0, 0.0, 0, 0.0); 4];
            let mut n_ch = 0usize;
            let mut total_lb = 1.0;

            for (sub_s, dk) in [(s0, 0usize), (s1, 0), (s2, 1), (s3, 1)] {
                if sub_s == 0 {
                    continue;
                }
                let w_sub = sum_w.sum(sub_s);
                if w_sub <= 0.0 {
                    continue;
                }
                let p = w_sub * inv_w;
                let cnt = sub_s.count_ones() as usize;
                let nk = k_rem.saturating_sub(dk);
                let lb = if nk == 0 {
                    0.0
                } else if cnt == 1 {
                    nk as f64
                } else if nk == 1 && cnt == 2 {
                    2.0 - w_list[sub_s.trailing_zeros() as usize] / w_sub
                } else {
                    let ck = dp_key(sub_s, nk);
                    if let Some(&ce) = memo.get(&ck) {
                        ce
                    } else {
                        let mut l = weighted_tree_lb(sub_s, cnt, nk, 1.0 / w_sub, w_list);
                        if let Some(&clb) = lb_memo.get(&ck) {
                            if clb > l {
                                l = clb;
                            }
                        }
                        l
                    }
                };
                children[n_ch] = (sub_s, cnt, p, nk, lb);
                n_ch += 1;
                total_lb += p * lb;
            }

            if total_lb >= best_val - 1e-9 {
                continue;
            }

            let ch_slice = &mut children[..n_ch];
            ch_slice.sort_by(|a, b| b.2.total_cmp(&a.2));

            let mut n_next = 0usize;
            for &u in avail_cells {
                if u != c {
                    next_avail_buf[n_next] = u;
                    n_next += 1;
                }
            }

            let mut accum = 1.0;
            let mut rem_lb = total_lb - 1.0;
            let mut pruned = false;

            for &(sub_s, cnt, p, nk, lb) in ch_slice.iter() {
                rem_lb -= p * lb;
                if nk == 0 {
                    continue;
                }
                if cnt == 1 {
                    accum += p * (nk as f64);
                } else if nk == 1 && cnt == 2 {
                    accum += p * lb;
                } else {
                    let child_alpha = (best_val - accum - rem_lb) / p + 1e-9;
                    if child_alpha <= lb - 1e-9 {
                        pruned = true;
                        break;
                    }
                    let (child_val, child_ok) = self.exact_bellman_weighted_bits(
                        sub_s,
                        nk,
                        &next_avail_buf[..n_next],
                        buckets,
                        sum_w,
                        w_list,
                        sum_l,
                        memo,
                        lb_memo,
                        budget,
                        child_alpha,
                    );
                    if !child_ok {
                        return (k_rem as f64, false);
                    }
                    accum += p * child_val;
                }
                if accum + rem_lb >= best_val - 1e-9 {
                    pruned = true;
                    break;
                }
            }

            if !pruned && accum < best_val - 1e-9 {
                best_val = accum;
                if best_val <= node_lb + 1e-9 {
                    break;
                }
            }
        }

        if best_val < alpha - 1e-8 {
            memo.insert(key, best_val);
        } else if cached_lb.is_none_or(|clb| alpha > clb) {
            lb_memo.insert(key, alpha);
        }
        (best_val, true)
    }

    #[allow(clippy::too_many_arguments)]
    fn solve_exact_weighted_root(
        &self,
        local_out: &[u8],
        m: usize,
        local_w: &[f64],
        local_neg_wlogw: &[f64],
        candidates: &[usize],
        forced: &[usize],
        opened_mask: u32,
        k_rem: usize,
    ) -> (Vec<(f64, usize, f64)>, bool) {
        let mut order: Vec<usize> = (0..m).collect();
        order.sort_by(|&a, &b| local_w[b].total_cmp(&local_w[a]).then_with(|| a.cmp(&b)));

        let mut sorted_out = vec![0u8; NUM_CELLS * m];
        for c in 0..NUM_CELLS {
            let src = &local_out[c * m..(c + 1) * m];
            let dst = &mut sorted_out[c * m..(c + 1) * m];
            for (i, &oi) in order.iter().enumerate() {
                dst[i] = src[oi];
            }
        }
        let sorted_w: Vec<f64> = order.iter().map(|&i| local_w[i]).collect();
        let sorted_l: Vec<f64> = order.iter().map(|&i| local_neg_wlogw[i]).collect();

        let unopened: Vec<usize> = (0..NUM_CELLS)
            .filter(|&c| ((opened_mask >> c) & 1) == 0)
            .collect();
        let (full_mask, buckets) = Self::build_bitmask_buckets(&sorted_out, m, &unopened);
        let sum_w = ChunkSumTable::build(&sorted_w);
        let sum_l = ChunkSumTable::build(&sorted_l);
        let total_w = sum_w.sum(full_mask);
        if total_w <= 0.0 {
            return (Vec::new(), false);
        }
        let inv_w = 1.0 / total_w;

        let quick =
            self.quick_score_weighted(&sorted_out, m, &sorted_w, &sorted_l, candidates, k_rem);
        let mut memo = FxHashMap::default();
        let mut lb_memo = FxHashMap::default();
        let mut budget = self.config.exact_node_budget;

        let mut exact_scored: Vec<(f64, usize, f64)> = Vec::new();
        let mut pruned_scored: Vec<(f64, usize, f64)> = Vec::new();
        let mut part_cache: FxHashMap<(u64, u64, u64, u64), (f64, bool)> = FxHashMap::default();

        let mut best1 = 1e9f64;
        let mut best2 = 1e9f64;
        let mut exact_count = 0usize;
        let mut root_alpha = 1e9f64;
        let mut next_avail_buf = [0usize; NUM_CELLS];

        for &(_, c, ent) in &quick {
            let (b0, b1, b2, b3, _) = buckets[c];
            let s0 = full_mask & b0;
            let s1 = full_mask & b1;
            let s2 = full_mask & b2;
            let s3 = full_mask & b3;
            let non_empty =
                (s0 != 0) as u8 + (s1 != 0) as u8 + (s2 != 0) as u8 + (s3 != 0) as u8;
            if non_empty <= 1 && forced.is_empty() {
                continue;
            }
            let pk = canonical_part_key(s0, s1, s2, s3);
            if let Some(&(p_val, was_pruned)) = part_cache.get(&pk) {
                if !was_pruned {
                    exact_scored.push((p_val, c, ent));
                    exact_count += 1;
                    if p_val < best1 {
                        best2 = best1;
                        best1 = p_val;
                    } else if p_val < best2 {
                        best2 = p_val;
                    }
                    if exact_count >= 2 {
                        root_alpha = best2 + 1e-6;
                    }
                    continue;
                }
                if p_val >= root_alpha - 1e-9 {
                    pruned_scored.push((p_val, c, ent));
                    continue;
                }
            }

            let mut children: [(u64, usize, f64, usize, f64); 4] = [(0, 0, 0.0, 0, 0.0); 4];
            let mut n_ch = 0usize;
            let mut total_lb = 1.0;

            for (sub_s, dk) in [(s0, 0usize), (s1, 0), (s2, 1), (s3, 1)] {
                if sub_s == 0 {
                    continue;
                }
                let w_sub = sum_w.sum(sub_s);
                if w_sub <= 0.0 {
                    continue;
                }
                let p = w_sub * inv_w;
                let cnt = sub_s.count_ones() as usize;
                let nk = k_rem.saturating_sub(dk);
                let lb = if nk == 0 {
                    0.0
                } else if cnt == 1 {
                    nk as f64
                } else if nk == 1 && cnt == 2 {
                    2.0 - sorted_w[sub_s.trailing_zeros() as usize] / w_sub
                } else {
                    let ck = dp_key(sub_s, nk);
                    if let Some(&ce) = memo.get(&ck) {
                        ce
                    } else {
                        let mut l = weighted_tree_lb(sub_s, cnt, nk, 1.0 / w_sub, &sorted_w);
                        if let Some(&clb) = lb_memo.get(&ck) {
                            if clb > l {
                                l = clb;
                            }
                        }
                        l
                    }
                };
                children[n_ch] = (sub_s, cnt, p, nk, lb);
                n_ch += 1;
                total_lb += p * lb;
            }

            if total_lb >= root_alpha - 1e-9 {
                let lb_val = total_lb.max(root_alpha);
                part_cache.insert(pk, (lb_val, true));
                pruned_scored.push((lb_val, c, ent));
                continue;
            }

            let ch_slice = &mut children[..n_ch];
            ch_slice.sort_by(|a, b| b.2.total_cmp(&a.2));

            let mut n_next = 0usize;
            for &u in &unopened {
                if u != c {
                    next_avail_buf[n_next] = u;
                    n_next += 1;
                }
            }

            let mut acc = 1.0;
            let mut rem_lb = total_lb - 1.0;
            let mut pruned = false;

            for &(sub_s, cnt, p, nk, lb) in ch_slice.iter() {
                rem_lb -= p * lb;
                if nk == 0 {
                    continue;
                }
                if cnt == 1 {
                    acc += p * (nk as f64);
                } else if nk == 1 && cnt == 2 {
                    acc += p * lb;
                } else {
                    let child_alpha = (root_alpha - acc - rem_lb) / p + 1e-9;
                    if child_alpha <= lb - 1e-9 {
                        pruned = true;
                        break;
                    }
                    let (child_val, child_ok) = self.exact_bellman_weighted_bits(
                        sub_s,
                        nk,
                        &next_avail_buf[..n_next],
                        &buckets,
                        &sum_w,
                        &sorted_w,
                        &sum_l,
                        &mut memo,
                        &mut lb_memo,
                        &mut budget,
                        child_alpha,
                    );
                    if !child_ok {
                        return (Vec::new(), false);
                    }
                    acc += p * child_val;
                }
                if acc + rem_lb >= root_alpha - 1e-9 {
                    pruned = true;
                    break;
                }
            }

            if pruned {
                let lb_val = (acc + rem_lb).max(root_alpha);
                part_cache.insert(pk, (lb_val, true));
                pruned_scored.push((lb_val, c, ent));
            } else {
                part_cache.insert(pk, (acc, false));
                exact_scored.push((acc, c, ent));
                exact_count += 1;
                if acc < best1 {
                    best2 = best1;
                    best1 = acc;
                } else if acc < best2 {
                    best2 = acc;
                }
                if exact_count >= 2 {
                    root_alpha = best2 + 1e-6;
                }
            }
        }

        if exact_scored.is_empty() {
            return (Vec::new(), false);
        }
        exact_scored.extend(pruned_scored);
        exact_scored.sort_by(cmp_scored);
        (exact_scored, true)
    }

    #[allow(clippy::too_many_arguments)]
    fn evaluate_2ply_weighted(
        &self,
        local_out: &[u8],
        m: usize,
        local_w: &[f64],
        local_neg_wlogw: &[f64],
        candidates: &[usize],
        opened_mask: u32,
        k_rem: usize,
    ) -> Vec<(f64, usize, f64)> {
        let ply1_quick =
            self.quick_score_weighted(local_out, m, local_w, local_neg_wlogw, candidates, k_rem);
        let top_k = self.config.ply2_top_k.min(ply1_quick.len());
        let unopened_all: Vec<usize> = (0..NUM_CELLS)
            .filter(|&c| ((opened_mask >> c) & 1) == 0)
            .collect();

        let (w_log, w_klog, w_const) = self.config.value_weights;
        let mut refined = Vec::with_capacity(top_k);
        let mut sub_idx: Vec<usize> = Vec::with_capacity(m);

        for &(_, c, entropy) in &ply1_quick[..top_k] {
            let row_c = &local_out[c * m..(c + 1) * m];
            let sub_unopened: Vec<usize> = unopened_all.iter().copied().filter(|&u| u != c).collect();
            let mut exp_val = 0.0;

            for code in 0u8..4 {
                sub_idx.clear();
                let mut p = 0.0;
                for (i, &v) in row_c.iter().enumerate() {
                    if v == code {
                        sub_idx.push(i);
                        p += local_w[i];
                    }
                }
                let cnt = sub_idx.len();
                if cnt == 0 || p <= 0.0 {
                    continue;
                }
                let next_k = k_rem.saturating_sub(if code >= 2 { 1 } else { 0 });
                if next_k == 0 {
                    continue;
                }
                if cnt == 1 {
                    exp_val += p * (next_k as f64);
                    continue;
                }
                let inv_p = 1.0 / p;
                let mut sub_w: Vec<f64> = Vec::with_capacity(cnt);
                let mut max_sw = 0.0f64;
                for &idx in &sub_idx {
                    let sw = local_w[idx] * inv_p;
                    if sw > max_sw {
                        max_sw = sw;
                    }
                    sub_w.push(sw);
                }
                if next_k == 1 && cnt == 2 {
                    exp_val += p * (2.0 - max_sw);
                    continue;
                }
                let lg_p = p.log2();
                let sub_neg_wlogw: Vec<f64> = sub_idx
                    .iter()
                    .map(|&idx| (local_neg_wlogw[idx] + local_w[idx] * lg_p) * inv_p)
                    .collect();

                let mut child_val: Option<f64> = None;
                if cnt <= 12 {
                    let mut sub_order: Vec<usize> = (0..cnt).collect();
                    sub_order
                        .sort_by(|&a, &b| sub_w[b].total_cmp(&sub_w[a]).then_with(|| a.cmp(&b)));
                    let mut sub_sorted_out = vec![0u8; NUM_CELLS * cnt];
                    for &u in &sub_unopened {
                        let src = &local_out[u * m..(u + 1) * m];
                        let dst = &mut sub_sorted_out[u * cnt..(u + 1) * cnt];
                        for (j, &oj) in sub_order.iter().enumerate() {
                            dst[j] = src[sub_idx[oj]];
                        }
                    }
                    let sub_w_sorted: Vec<f64> = sub_order.iter().map(|&j| sub_w[j]).collect();
                    let sub_l_sorted: Vec<f64> =
                        sub_order.iter().map(|&j| sub_neg_wlogw[j]).collect();
                    let (full_s, sub_buckets) =
                        Self::build_bitmask_buckets(&sub_sorted_out, cnt, &sub_unopened);
                    let sum_w = ChunkSumTable::build(&sub_w_sorted);
                    let sum_l = ChunkSumTable::build(&sub_l_sorted);
                    let mut sub_memo = FxHashMap::default();
                    let mut sub_lb_memo = FxHashMap::default();
                    let mut sub_budget = 250;
                    let (val, ok) = self.exact_bellman_weighted_bits(
                        full_s,
                        next_k,
                        &sub_unopened,
                        &sub_buckets,
                        &sum_w,
                        &sub_w_sorted,
                        &sum_l,
                        &mut sub_memo,
                        &mut sub_lb_memo,
                        &mut sub_budget,
                        1e9,
                    );
                    if ok {
                        child_val = Some(val);
                    }
                }

                let cv = if let Some(v) = child_val {
                    v
                } else {
                    // Best weighted 1-ply directly over `sub_idx`
                    let mut forced_cnt = 0usize;
                    let mut best_forced = f64::INFINITY;
                    let mut best_any = f64::INFINITY;
                    for &u in &sub_unopened {
                        let row = &local_out[u * m..(u + 1) * m];
                        let mut p_bins = [0.0f64; 4];
                        let mut l_bins = [0.0f64; 4];
                        let mut c_bins = [0usize; 4];
                        for (j, &idx) in sub_idx.iter().enumerate() {
                            let cc = (row[idx] & 3) as usize;
                            c_bins[cc] += 1;
                            p_bins[cc] += sub_w[j];
                            l_bins[cc] += sub_neg_wlogw[j];
                        }
                        let is_forced = c_bins[0] == 0 && c_bins[1] == 0;
                        if is_forced {
                            forced_cnt += 1;
                            if forced_cnt >= next_k {
                                best_forced = next_k as f64;
                                break;
                            }
                        }
                        let non_zero = (c_bins[0] != 0) as u8
                            + (c_bins[1] != 0) as u8
                            + (c_bins[2] != 0) as u8
                            + (c_bins[3] != 0) as u8;
                        if non_zero <= 1 && !is_forced {
                            continue;
                        }
                        let mut ev = 0.0;
                        for cc in 0..4 {
                            if c_bins[cc] == 0 || p_bins[cc] <= 0.0 {
                                continue;
                            }
                            let nk2 = next_k.saturating_sub(if cc >= 2 { 1 } else { 0 });
                            if nk2 == 0 {
                                continue;
                            }
                            let val = if c_bins[cc] == 1 {
                                nk2 as f64
                            } else {
                                let pb = p_bins[cc];
                                let h_bits = (l_bins[cc] / pb + pb.log2()).max(0.0);
                                let kf = nk2 as f64;
                                kf + w_log * h_bits + w_klog * (kf * h_bits * 0.1) + w_const
                            };
                            ev += p_bins[cc] * val;
                        }
                        let v = 1.0 + ev;
                        if is_forced {
                            if v < best_forced {
                                best_forced = v;
                            }
                        } else if v < best_any {
                            best_any = v;
                        }
                    }
                    if forced_cnt > 0 {
                        best_forced
                    } else if best_any.is_finite() {
                        best_any
                    } else {
                        next_k as f64
                    }
                };
                exp_val += p * cv;
            }
            refined.push((1.0 + exp_val, c, entropy));
        }

        refined.sort_by(cmp_scored);
        let floor_unrefined = refined.last().map_or(0.0, |t| t.0 + 0.01);
        let mut out = refined;
        let mut in_refined = [false; NUM_CELLS];
        for &(_, c, _) in &out {
            in_refined[c] = true;
        }
        for &(val, c, ent) in &ply1_quick {
            if !in_refined[c] {
                out.push((val.max(floor_unrefined), c, ent));
            }
        }
        out
    }

    fn store_cache(&self, cache_key: CacheKey, book_ver: u64, prior_ver: u64, res: SolverResult) {
        let mut guard = self.inner.lock().unwrap();
        if guard.opening_book_version != book_ver || guard.prior_version != prior_ver {
            return;
        }
        if guard.result_cache.len() >= 1024 {
            guard.result_cache.clear();
        }
        guard.result_cache.insert(cache_key, res);
    }

    /// Compute exact marginal probabilities and optimal next click for `board`.
    pub fn solve(&self, board: &BoardState, use_cache: bool) -> SolverResult {
        assert_eq!(
            board.cells.len(),
            NUM_CELLS,
            "Expected {NUM_CELLS} cells, got {}",
            board.cells.len()
        );
        let t0 = Instant::now();

        let (use_book, book, book_ver, prior_w, prior_ver, cache_key, cached) = {
            let guard = self.inner.lock().unwrap();
            let ck = CacheKey {
                board_key: board.solver_key(),
                use_book: guard.use_opening_book,
                book_version: guard.opening_book_version,
                prior_version: guard.prior_version,
            };
            let hit = if use_cache {
                guard.result_cache.get(&ck).cloned()
            } else {
                None
            };
            (
                guard.use_opening_book,
                Arc::clone(&guard.opening_book),
                guard.opening_book_version,
                guard.prior_weights.clone(),
                guard.prior_version,
                ck,
                hit,
            )
        };

        if let Some(mut res) = cached {
            res.solve_time_ms = t0.elapsed().as_secs_f64() * 1000.0;
            return res;
        }

        let found = board.found_legendaries();
        let k_rem = NUM_LEGENDARIES.saturating_sub(found);
        let opened_count = board.opened_count();

        let book_hit = if use_book && prior_w.is_none() {
            book.lookup(board)
        } else {
            None
        };

        // Ultra-fast Depth-0 opening book path (< 0.005 ms, O(1) precomputed entropy)
        if opened_count == 0 && prior_w.is_none() {
            if let Some((best_idx, exp_clicks, ru_idx)) = book_hit {
                let tbl = tables();
                let p_uniform = (NUM_LEGENDARIES as f64) / (NUM_CELLS as f64);
                let probs = vec![p_uniform; NUM_CELLS];
                let best_ent = tbl.depth0_entropy[best_idx];
                let mut scored_list = Vec::with_capacity(NUM_CELLS);
                scored_list.push((exp_clicks, best_idx, best_ent));
                if let Some(ru) = ru_idx {
                    if ru != best_idx {
                        scored_list.push((exp_clicks + 0.01, ru, best_ent));
                    }
                }
                for idx in 0..NUM_CELLS {
                    if idx != best_idx && Some(idx) != ru_idx {
                        scored_list.push((exp_clicks + 0.05, idx, 0.0));
                    }
                }
                let ranked_moves: Vec<MoveCandidate> = scored_list
                    .into_iter()
                    .map(|(exp_val, c_idx, info_bits)| {
                        let (row, col) = idx_to_rc(c_idx);
                        MoveCandidate {
                            index: c_idx,
                            row,
                            col,
                            prob_yellow: p_uniform,
                            expected_remaining_clicks: exp_val,
                            info_gain_bits: info_bits,
                            is_probe: false,
                            is_guaranteed: false,
                        }
                    })
                    .collect();

                let res = SolverResult {
                    consistent: true,
                    num_hypotheses: NUM_HYPOTHESES,
                    found_legendaries: 0,
                    remaining_legendaries: NUM_LEGENDARIES,
                    probs,
                    best_move: ranked_moves.first().copied(),
                    runner_up: ranked_moves.get(1).copied(),
                    ranked_moves,
                    expected_remaining_clicks: exp_clicks,
                    solver_mode: "opening_book".to_string(),
                    solve_time_ms: t0.elapsed().as_secs_f64() * 1000.0,
                };
                if use_cache {
                    self.store_cache(cache_key, book_ver, prior_ver, res.clone());
                }
                return res;
            }
        }

        let active = self.filter_hypotheses(board);
        let m = active.len();
        if m == 0 || found > NUM_LEGENDARIES {
            let probs = board
                .cells
                .iter()
                .map(|c| {
                    if c.opened && c.bg == Rarity::Yellow {
                        1.0
                    } else {
                        0.0
                    }
                })
                .collect();
            return SolverResult {
                consistent: false,
                num_hypotheses: 0,
                found_legendaries: found,
                remaining_legendaries: k_rem,
                probs,
                best_move: None,
                runner_up: None,
                ranked_moves: Vec::new(),
                expected_remaining_clicks: 0.0,
                solver_mode: "inconsistent".to_string(),
                solve_time_ms: t0.elapsed().as_secs_f64() * 1000.0,
            };
        }

        if k_rem == 0 {
            let probs = board
                .cells
                .iter()
                .map(|c| {
                    if c.opened && c.bg == Rarity::Yellow {
                        1.0
                    } else {
                        0.0
                    }
                })
                .collect();
            let res = SolverResult {
                consistent: true,
                num_hypotheses: m,
                found_legendaries: found,
                remaining_legendaries: 0,
                probs,
                best_move: None,
                runner_up: None,
                ranked_moves: Vec::new(),
                expected_remaining_clicks: 0.0,
                solver_mode: "complete".to_string(),
                solve_time_ms: t0.elapsed().as_secs_f64() * 1000.0,
            };
            if use_cache {
                self.store_cache(cache_key, book_ver, prior_ver, res.clone());
            }
            return res;
        }

        let mut opened_mask = 0u32;
        for (idx, obs) in board.cells.iter().enumerate() {
            if obs.opened {
                opened_mask |= 1u32 << idx;
            }
        }

        // Ultra-fast opening-book path for Depths 1..3 (< 0.05 ms!) using 4-bit marginal pass
        if prior_w.is_none() {
            if let Some((best_idx, exp_clicks, ru_idx)) = book_hit {
                let probs_arr = Self::compute_marginals_uniform(&active);
                let unopened_book: Vec<usize> = (0..NUM_CELLS)
                    .filter(|&c| ((opened_mask >> c) & 1) == 0)
                    .collect();
                let forced_book: Vec<usize> = unopened_book
                    .iter()
                    .copied()
                    .filter(|&c| probs_arr[c] >= 1.0 - 1e-9)
                    .collect();

                if forced_book.is_empty()
                    || (forced_book.contains(&best_idx) && forced_book.len() < k_rem)
                {
                    let tbl = tables();
                    let inv_m = 1.0 / (m as f64);
                    let score_one = |cell_idx: usize| -> (f64, f64) {
                        let row = tbl.outcome_row(cell_idx);
                        let mut counts = [0usize; 4];
                        for &h in &active {
                            counts[(row[h as usize] & 3) as usize] += 1;
                        }
                        let mut ev = 0.0;
                        let mut ent = 0.0;
                        for code in 0..4 {
                            let cnt = counts[code];
                            if cnt == 0 {
                                continue;
                            }
                            let p = (cnt as f64) * inv_m;
                            ent -= p * p.log2();
                            let nk = k_rem.saturating_sub(if code >= 2 { 1 } else { 0 });
                            if nk > 0 {
                                ev += p * self.fast_leaf_value(cnt, nk);
                            }
                        }
                        (1.0 + ev, ent)
                    };

                    let (best_q, best_ent) = score_one(best_idx);
                    let mut scored_list = Vec::with_capacity(unopened_book.len());
                    scored_list.push((exp_clicks, best_idx, best_ent));
                    let mut seen = [false; NUM_CELLS];
                    seen[best_idx] = true;
                    let mut ru_floor = exp_clicks + 0.02;

                    if let Some(ru) = ru_idx {
                        if ru != best_idx && !seen[ru] {
                            let (ru_q, ru_ent) = score_one(ru);
                            let ru_val = exp_clicks + (ru_q - best_q).max(0.005);
                            scored_list.push((ru_val, ru, ru_ent));
                            seen[ru] = true;
                            ru_floor = ru_val + 0.02;
                        }
                    }

                    let mut rest: Vec<usize> = unopened_book
                        .into_iter()
                        .filter(|&c| !seen[c])
                        .collect();
                    rest.sort_by(|&a, &b| {
                        round6(probs_arr[b])
                            .cmp(&round6(probs_arr[a]))
                            .then_with(|| a.cmp(&b))
                    });
                    for (rank_i, c) in rest.into_iter().enumerate() {
                        scored_list.push((ru_floor + 0.001 * (rank_i as f64), c, 0.0));
                    }

                    let probs = probs_arr.to_vec();
                    let ranked_moves = Self::build_ranked_moves(scored_list, &probs);
                    let res = SolverResult {
                        consistent: true,
                        num_hypotheses: m,
                        found_legendaries: found,
                        remaining_legendaries: k_rem,
                        probs,
                        best_move: ranked_moves.first().copied(),
                        runner_up: ranked_moves.get(1).copied(),
                        ranked_moves,
                        expected_remaining_clicks: exp_clicks,
                        solver_mode: "opening_book".to_string(),
                        solve_time_ms: t0.elapsed().as_secs_f64() * 1000.0,
                    };
                    if use_cache {
                        self.store_cache(cache_key, book_ver, prior_ver, res.clone());
                    }
                    return res;
                }
            }
        }

        // General solver path: slice local outcomes (unopened cells only!) & compute marginals
        let local_out = Self::slice_local_outcomes(&active, opened_mask);
        let (probs_arr, local_w_opt) = if let Some(ref pw) = prior_w {
            let mut w_sub = Vec::with_capacity(m);
            let mut w_sum = 0.0;
            for &h in &active {
                let w = pw[h as usize];
                w_sub.push(w);
                w_sum += w;
            }
            if w_sum > 0.0 {
                let inv_ws = 1.0 / w_sum;
                for w in &mut w_sub {
                    *w *= inv_ws;
                }
                let p = Self::compute_marginals_weighted(&active, &w_sub);
                (p, Some(w_sub))
            } else {
                (Self::compute_marginals_uniform(&active), None)
            }
        } else {
            (Self::compute_marginals_uniform(&active), None)
        };

        let (candidates, forced) = Self::informative_from_local(&local_out, m, opened_mask);

        let (solver_mode, scored_list) = if let Some(ref local_w) = local_w_opt {
            if forced.len() >= k_rem {
                let list = forced.iter().map(|&c| (k_rem as f64, c, 0.0)).collect();
                ("forced", list)
            } else {
                let local_neg_wlogw: Vec<f64> = local_w
                    .iter()
                    .map(|&w| -w * w.max(1e-300).log2())
                    .collect();
                if m <= self.config.exact_weighted_limit || k_rem == 1 {
                    let (exact_list, exact_ok) = self.solve_exact_weighted_root(
                        &local_out,
                        m,
                        local_w,
                        &local_neg_wlogw,
                        &candidates,
                        &forced,
                        opened_mask,
                        k_rem,
                    );
                    if exact_ok {
                        ("adaptive_exact", exact_list)
                    } else {
                        let list = self.evaluate_2ply_weighted(
                            &local_out,
                            m,
                            local_w,
                            &local_neg_wlogw,
                            &candidates,
                            opened_mask,
                            k_rem,
                        );
                        ("adaptive_2ply", list)
                    }
                } else {
                    let list = self.evaluate_2ply_weighted(
                        &local_out,
                        m,
                        local_w,
                        &local_neg_wlogw,
                        &candidates,
                        opened_mask,
                        k_rem,
                    );
                    ("adaptive_2ply", list)
                }
            }
        } else if forced.len() >= k_rem {
            let list = forced.iter().map(|&c| (k_rem as f64, c, 0.0)).collect();
            ("forced", list)
        } else if m <= self.exact_limit_for(k_rem) {
            let (exact_list, exact_ok) =
                self.solve_exact_root(&local_out, m, &candidates, &forced, opened_mask, k_rem);
            if exact_ok {
                ("exact_endgame", exact_list)
            } else {
                let list = self.evaluate_2ply(&local_out, m, &candidates, opened_mask, k_rem);
                ("lookahead_2ply", list)
            }
        } else if self.config.use_3ply_selective && m <= self.config.ply3_max_hyps {
            let list =
                self.evaluate_3ply_selective(&local_out, m, &candidates, opened_mask, k_rem);
            ("lookahead_3ply", list)
        } else {
            let list = self.evaluate_2ply(&local_out, m, &candidates, opened_mask, k_rem);
            ("lookahead_2ply", list)
        };

        let probs = probs_arr.to_vec();
        let ranked_moves = Self::build_ranked_moves(scored_list, &probs);
        let best_move = ranked_moves.first().copied();
        let runner_up = ranked_moves.get(1).copied();
        let expected_remaining_clicks = best_move.map_or(0.0, |mv| mv.expected_remaining_clicks);

        let res = SolverResult {
            consistent: true,
            num_hypotheses: m,
            found_legendaries: found,
            remaining_legendaries: k_rem,
            probs,
            best_move,
            runner_up,
            ranked_moves,
            expected_remaining_clicks,
            solver_mode: solver_mode.to_string(),
            solve_time_ms: t0.elapsed().as_secs_f64() * 1000.0,
        };

        if use_cache {
            self.store_cache(cache_key, book_ver, prior_ver, res.clone());
        }
        res
    }

    fn build_ranked_moves(scored_list: Vec<(f64, usize, f64)>, probs: &[f64]) -> Vec<MoveCandidate> {
        scored_list
            .into_iter()
            .map(|(exp_val, c_idx, info_bits)| {
                let (row, col) = idx_to_rc(c_idx);
                let p_y = probs[c_idx];
                MoveCandidate {
                    index: c_idx,
                    row,
                    col,
                    prob_yellow: p_y,
                    expected_remaining_clicks: exp_val,
                    info_gain_bits: info_bits,
                    is_probe: p_y <= 1e-9,
                    is_guaranteed: p_y >= 1.0 - 1e-9,
                }
            })
            .collect()
    }
}

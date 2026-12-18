//! Precomputed exact combinatorial tables for all C(30, 4) = 27,405 Snowman Lottery hypotheses.

use std::collections::HashMap;
use std::sync::OnceLock;

use crate::models::{
    idx_to_rc, orthogonal_neighbors, COLS, NUM_CELLS, NUM_HYPOTHESES, NUM_LEGENDARIES, ROWS,
};

pub const LB_MAX_M: usize = 48;
pub const CV_MAX_M: usize = 2048;
pub const DEFAULT_VALUE_WEIGHTS: (f64, f64, f64) = (0.62, 0.14, 0.35);

#[derive(Debug, Clone, Copy)]
pub struct NullMoments {
    pub adj_pairs: (f64, f64),
    pub has_adj: (f64, f64),
    pub mean_dist: (f64, f64),
    pub corners: (f64, f64),
    pub edges: (f64, f64),
    pub interior: (f64, f64),
}

pub struct SolverTables {
    /// All 27,405 4-cell bitmasks in lexicographical combination order.
    pub all_hypotheses: Vec<u32>,
    /// Bitmask `1 << c` for each cell `c in 0..30`.
    pub cell_bits: [u32; NUM_CELLS],
    /// Orthogonal neighbor bitmask for each cell `c in 0..30`.
    pub adj_masks: [u32; NUM_CELLS],
    /// Flat `(30, 27405)` row-major outcome table: `outcome_table[c * NUM_HYPOTHESES + h]` in `0..=3`.
    /// Bit 1 (2): cell `c` is yellow in hypothesis `h`.
    /// Bit 0 (1): cell `c` has at least one yellow orthogonal neighbor in hypothesis `h`.
    pub outcome_table: Vec<u8>,
    /// Precomputed Depth-0 Shannon entropy (bits) for each of the 30 cells on an empty board.
    pub depth0_entropy: [f64; NUM_CELLS],
    /// 4 dihedral symmetries of the 5x6 rectangle (identity, flipH, flipV, rot180).
    pub symmetry_maps: [[usize; NUM_CELLS]; 4],
    /// Provably admissible info-theoretic lower bound `lb_table[k_rem][m]`.
    pub lb_table: [[f64; LB_MAX_M + 1]; NUM_LEGENDARIES + 1],
    /// Tighter lower bound `node_lb_table[k_rem][m][y_max]` given max yellow hits `y_max`.
    pub node_lb_table: Vec<Vec<Vec<f64>>>,
    /// Default calibrated `cv[k][cnt] = cnt * V_hat(cnt, k)` tables for `cnt in 0..=2048`.
    pub default_cv_tables: [Vec<f64>; NUM_LEGENDARIES + 1],
    /// Map from 4-bit hypothesis mask to exact index `0..27405`.
    pub hyp_mask_to_index: HashMap<u32, usize>,
    /// All 49 undirected orthogonal edges on the 5x6 grid.
    pub ortho_edges: Vec<(usize, usize)>,
    /// Orthogonal adjacent yellow pairs per hypothesis (length 27,405).
    pub hyp_adj_pairs: Vec<u8>,
    /// Mean pairwise Manhattan distance between the 4 yellows per hypothesis (length 27,405).
    pub hyp_mean_dist: Vec<f32>,
    /// Exact null moments over all 27,405 hypotheses.
    pub null_moments: NullMoments,
}

static TABLES: OnceLock<SolverTables> = OnceLock::new();

#[inline]
pub fn tables() -> &'static SolverTables {
    TABLES.get_or_init(SolverTables::build)
}

pub fn build_cv_tables(value_weights: (f64, f64, f64)) -> [Vec<f64>; NUM_LEGENDARIES + 1] {
    let (w_log, w_klog, w_const) = value_weights;
    let mut result: [Vec<f64>; NUM_LEGENDARIES + 1] = std::array::from_fn(|_| vec![0.0; CV_MAX_M + 1]);
    for k in 1..=NUM_LEGENDARIES {
        let kf = k as f64;
        let tbl = &mut result[k];
        tbl[0] = 0.0;
        tbl[1] = kf;
        for cnt in 2..=CV_MAX_M {
            if k == 1 && cnt == 2 {
                tbl[cnt] = 3.0; // 2 * 1.5
            } else {
                let cf = cnt as f64;
                let lg = cf.log2();
                let v = kf + w_log * lg + w_klog * (kf * lg * 0.1) + w_const;
                tbl[cnt] = cf * v;
            }
        }
    }
    result
}

pub fn is_corner(idx: usize) -> bool {
    matches!(idx, 0 | 5 | 24 | 29)
}

pub fn is_interior(idx: usize) -> bool {
    let (r, c) = idx_to_rc(idx);
    r >= 1 && r < ROWS - 1 && c >= 1 && c < COLS - 1
}

pub fn is_edge(idx: usize) -> bool {
    !is_corner(idx) && !is_interior(idx)
}

fn mean_and_std(vals: &[f64]) -> (f64, f64) {
    let n = vals.len() as f64;
    if n <= 0.0 {
        return (0.0, 0.0);
    }
    let mean = vals.iter().sum::<f64>() / n;
    let var = vals.iter().map(|&x| (x - mean) * (x - mean)).sum::<f64>() / n;
    (mean, var.sqrt())
}

impl SolverTables {
    fn build() -> Self {
        let mut all_hypotheses = Vec::with_capacity(NUM_HYPOTHESES);
        let mut hyp_mask_to_index = HashMap::with_capacity(NUM_HYPOTHESES * 2);
        let mut idx = 0usize;
        for a in 0..NUM_CELLS {
            for b in (a + 1)..NUM_CELLS {
                for c in (b + 1)..NUM_CELLS {
                    for d in (c + 1)..NUM_CELLS {
                        let mask: u32 = (1 << a) | (1 << b) | (1 << c) | (1 << d);
                        all_hypotheses.push(mask);
                        hyp_mask_to_index.insert(mask, idx);
                        idx += 1;
                    }
                }
            }
        }
        debug_assert_eq!(all_hypotheses.len(), NUM_HYPOTHESES);

        let mut cell_bits = [0u32; NUM_CELLS];
        let mut adj_masks = [0u32; NUM_CELLS];
        for c in 0..NUM_CELLS {
            cell_bits[c] = 1u32 << c;
            let mut m = 0u32;
            for n in orthogonal_neighbors(c) {
                m |= 1u32 << n;
            }
            adj_masks[c] = m;
        }

        let mut outcome_table = vec![0u8; NUM_CELLS * NUM_HYPOTHESES];
        let mut depth0_entropy = [0.0f64; NUM_CELLS];
        let inv_tot = 1.0 / (NUM_HYPOTHESES as f64);
        for c in 0..NUM_CELLS {
            let cb = cell_bits[c];
            let am = adj_masks[c];
            let row_slice = &mut outcome_table[c * NUM_HYPOTHESES..(c + 1) * NUM_HYPOTHESES];
            let mut bins = [0usize; 4];
            for (h, &mask) in all_hypotheses.iter().enumerate() {
                let is_y = if (mask & cb) != 0 { 2u8 } else { 0u8 };
                let adj_y = if (mask & am) != 0 { 1u8 } else { 0u8 };
                let code = is_y | adj_y;
                row_slice[h] = code;
                bins[code as usize] += 1;
            }
            let mut ent = 0.0;
            for &cnt in &bins {
                if cnt > 0 {
                    let p = (cnt as f64) * inv_tot;
                    ent -= p * p.log2();
                }
            }
            depth0_entropy[c] = ent;
        }

        // 4 dihedral symmetries of 5x6 rectangle
        let mut symmetry_maps = [[0usize; NUM_CELLS]; 4];
        let mut si = 0usize;
        for flip_r in [false, true] {
            for flip_c in [false, true] {
                for r in 0..ROWS {
                    let nr = if flip_r { ROWS - 1 - r } else { r };
                    for c in 0..COLS {
                        let nc = if flip_c { COLS - 1 - c } else { c };
                        symmetry_maps[si][r * COLS + c] = nr * COLS + nc;
                    }
                }
                si += 1;
            }
        }

        // Provably admissible lower bound tables
        let (lb_table, node_lb_table) = Self::build_lower_bound_tables();
        let default_cv_tables = build_cv_tables(DEFAULT_VALUE_WEIGHTS);

        // 49 undirected orthogonal edges
        let mut ortho_edges = Vec::with_capacity(49);
        for r in 0..ROWS {
            for c in 0..(COLS - 1) {
                ortho_edges.push((r * COLS + c, r * COLS + c + 1));
            }
        }
        for r in 0..(ROWS - 1) {
            for c in 0..COLS {
                ortho_edges.push((r * COLS + c, (r + 1) * COLS + c));
            }
        }

        // Exact per-hypothesis null statistics
        let mut hyp_adj_pairs = Vec::with_capacity(NUM_HYPOTHESES);
        let mut hyp_mean_dist = Vec::with_capacity(NUM_HYPOTHESES);
        let mut adj_f = Vec::with_capacity(NUM_HYPOTHESES);
        let mut has_adj_f = Vec::with_capacity(NUM_HYPOTHESES);
        let mut dist_f = Vec::with_capacity(NUM_HYPOTHESES);
        let mut corner_f = Vec::with_capacity(NUM_HYPOTHESES);
        let mut edge_f = Vec::with_capacity(NUM_HYPOTHESES);
        let mut interior_f = Vec::with_capacity(NUM_HYPOTHESES);

        let mut corner_mask = 0u32;
        let mut edge_mask = 0u32;
        let mut interior_mask = 0u32;
        for c in 0..NUM_CELLS {
            if is_corner(c) {
                corner_mask |= 1 << c;
            } else if is_interior(c) {
                interior_mask |= 1 << c;
            } else {
                edge_mask |= 1 << c;
            }
        }

        for &mask in &all_hypotheses {
            let mut pairs = 0u8;
            for &(u, v) in &ortho_edges {
                if ((mask >> u) & 1) != 0 && ((mask >> v) & 1) != 0 {
                    pairs += 1;
                }
            }
            hyp_adj_pairs.push(pairs);
            adj_f.push(pairs as f64);
            has_adj_f.push(if pairs > 0 { 1.0 } else { 0.0 });

            let mut cells = [0usize; 4];
            let mut m_tmp = mask;
            for slot in &mut cells {
                let tz = m_tmp.trailing_zeros() as usize;
                *slot = tz;
                m_tmp &= m_tmp - 1;
            }
            let mut dsum = 0usize;
            for i in 0..4 {
                let (r1, c1) = idx_to_rc(cells[i]);
                for j in (i + 1)..4 {
                    let (r2, c2) = idx_to_rc(cells[j]);
                    dsum += r1.abs_diff(r2) + c1.abs_diff(c2);
                }
            }
            let md = (dsum as f64) / 6.0;
            hyp_mean_dist.push(md as f32);
            dist_f.push(md);

            corner_f.push((mask & corner_mask).count_ones() as f64);
            edge_f.push((mask & edge_mask).count_ones() as f64);
            interior_f.push((mask & interior_mask).count_ones() as f64);
        }

        let null_moments = NullMoments {
            adj_pairs: mean_and_std(&adj_f),
            has_adj: mean_and_std(&has_adj_f),
            mean_dist: mean_and_std(&dist_f),
            corners: mean_and_std(&corner_f),
            edges: mean_and_std(&edge_f),
            interior: mean_and_std(&interior_f),
        };

        Self {
            all_hypotheses,
            cell_bits,
            adj_masks,
            outcome_table,
            depth0_entropy,
            symmetry_maps,
            lb_table,
            node_lb_table,
            default_cv_tables,
            hyp_mask_to_index,
            ortho_edges,
            hyp_adj_pairs,
            hyp_mean_dist,
            null_moments,
        }
    }

    fn build_lower_bound_tables() -> ([[f64; LB_MAX_M + 1]; NUM_LEGENDARIES + 1], Vec<Vec<Vec<f64>>>) {
        let mut t_sum = [[0usize; LB_MAX_M + 1]; NUM_LEGENDARIES + 1];
        let mut best_pair = [[0usize; LB_MAX_M + 1]; NUM_LEGENDARIES + 1];
        let mut best_pair_strict = [[0usize; LB_MAX_M + 1]; NUM_LEGENDARIES + 1];

        t_sum[1][1] = 1;
        for m in 2..=LB_MAX_M {
            let mut best = 1_000_000_000usize;
            for a in 0..m {
                let b = (m - 1) - a;
                let v = m + t_sum[1][a] + t_sum[1][b];
                if v < best {
                    best = v;
                }
            }
            for a in 1..m {
                let b = m - a;
                let v = m + t_sum[1][a] + t_sum[1][b];
                if v < best {
                    best = v;
                }
            }
            t_sum[1][m] = best;
        }

        for n in 0..=LB_MAX_M {
            best_pair[1][n] = (0..=n)
                .map(|a| t_sum[1][a] + t_sum[1][n - a])
                .min()
                .unwrap_or(0);
            if n >= 2 {
                best_pair_strict[1][n] = (1..n)
                    .map(|a| t_sum[1][a] + t_sum[1][n - a])
                    .min()
                    .unwrap_or(0);
            }
        }

        for k in 2..=NUM_LEGENDARIES {
            t_sum[k][1] = k;
            best_pair[k][1] = k;
            for m in 2..=LB_MAX_M {
                let strict_k = (1..m)
                    .map(|a| t_sum[k][a] + t_sum[k][m - a])
                    .min()
                    .unwrap_or(0);
                best_pair_strict[k][m] = strict_k;
                let mut best = m + strict_k;
                for y in 1..=m {
                    let v = m + best_pair[k][m - y] + best_pair[k - 1][y];
                    if v < best {
                        best = v;
                    }
                }
                t_sum[k][m] = best;
                best_pair[k][m] = (0..=m)
                    .map(|a| t_sum[k][a] + t_sum[k][m - a])
                    .min()
                    .unwrap_or(0);
            }
        }

        let mut lb_table = [[0.0f64; LB_MAX_M + 1]; NUM_LEGENDARIES + 1];
        for k in 0..=NUM_LEGENDARIES {
            for m in 1..=LB_MAX_M {
                lb_table[k][m] = (t_sum[k][m] as f64) / (m as f64);
            }
        }

        let mut node_lb_table = vec![Vec::new(); NUM_LEGENDARIES + 1];
        for k in 0..=NUM_LEGENDARIES {
            let mut for_k = Vec::with_capacity(LB_MAX_M + 1);
            for m in 0..=LB_MAX_M {
                for_k.push(vec![0.0f64; m + 1]);
            }
            node_lb_table[k] = for_k;
        }

        for k in 1..=NUM_LEGENDARIES {
            for m in 1..=LB_MAX_M {
                if m == 1 {
                    for slot in &mut node_lb_table[k][m] {
                        *slot = k as f64;
                    }
                    continue;
                }
                let mut cur_best = m + best_pair_strict[k][m];
                node_lb_table[k][m][0] = (cur_best as f64) / (m as f64);
                let max_allowed_y = if k == 1 { 1 } else { m };
                for ym in 1..=m {
                    if ym <= max_allowed_y {
                        let v = m + best_pair[k][m - ym] + best_pair[k - 1][ym];
                        if v < cur_best {
                            cur_best = v;
                        }
                    }
                    node_lb_table[k][m][ym] = (cur_best as f64) / (m as f64);
                }
            }
        }

        (lb_table, node_lb_table)
    }

    #[inline]
    pub fn outcome_row(&self, cell: usize) -> &[u8] {
        let start = cell * NUM_HYPOTHESES;
        &self.outcome_table[start..start + NUM_HYPOTHESES]
    }
}

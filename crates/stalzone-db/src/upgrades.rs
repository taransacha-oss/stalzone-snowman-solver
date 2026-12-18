use crate::{DbError, Result};
use app_i18n::tr;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UpgradeKind {
    Gear,
    Artefact,
}

impl Default for UpgradeKind {
    fn default() -> Self {
        Self::Gear
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UpgradeTier {
    Newbie,
    Stalker,
    Veteran,
    Master,
    Legend,
}

impl Default for UpgradeTier {
    fn default() -> Self {
        Self::Master
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpgradeInput {
    #[serde(default)]
    pub kind: UpgradeKind,
    #[serde(default)]
    pub tier: UpgradeTier,
    pub from_level: u8,
    pub to_level: u8,
    /// Unit price of one tool (or catalyst for artefacts), in rubles.
    #[serde(default = "default_tool_price")]
    pub tool_price: f64,
    /// Unit price of one spare part (or energy unit for artefacts), in rubles.
    #[serde(default = "default_spare_price")]
    pub spare_part_price: f64,
    /// Whether spare parts / stabilizers are applied per attempt.
    #[serde(default = "default_true")]
    pub use_spare_parts: bool,
}

fn default_tool_price() -> f64 {
    12_000.0
}

fn default_spare_price() -> f64 {
    25_000.0
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpgradeLevelStep {
    pub from_level: u8,
    pub to_level: u8,
    pub base_chance_pct: f64,
    pub pity_attempts: u32,
    pub tools_per_attempt: u32,
    pub spares_per_attempt: u32,
    pub fee_per_attempt: f64,
    pub expected_attempts: f64,
    pub p90_attempts: u32,
    pub expected_cost: f64,
    pub p90_cost: f64,
    pub max_guaranteed_cost: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpgradeResult {
    pub kind: UpgradeKind,
    pub tier: UpgradeTier,
    pub from_level: u8,
    pub to_level: u8,
    pub expected_attempts: f64,
    pub p50_attempts: u32,
    pub p90_attempts: u32,
    pub max_guaranteed_attempts: u32,
    pub expected_tools: f64,
    pub expected_spares: f64,
    pub expected_fee: f64,
    pub expected_total_cost: f64,
    pub p90_total_cost: f64,
    pub max_guaranteed_cost: f64,
    pub steps: Vec<UpgradeLevelStep>,
}

/// STALZONE gear upgrade table for levels +1..=+15: (base_chance, pity_cap, tools, spares, fee_rub)
const GEAR_TABLE: [(f64, u32, u32, u32, f64); 15] = [
    (0.85, 2, 1, 0, 1_500.0),   // +0 -> +1
    (0.75, 2, 1, 0, 2_000.0),   // +1 -> +2
    (0.65, 3, 1, 0, 2_500.0),   // +2 -> +3
    (0.55, 3, 1, 0, 3_500.0),   // +3 -> +4
    (0.45, 4, 1, 1, 5_000.0),   // +4 -> +5
    (0.35, 5, 2, 1, 6_500.0),   // +5 -> +6
    (0.28, 6, 2, 1, 8_000.0),   // +6 -> +7
    (0.22, 8, 2, 1, 10_000.0),  // +7 -> +8
    (0.18, 10, 3, 2, 12_500.0), // +8 -> +9
    (0.14, 14, 3, 2, 15_000.0), // +9 -> +10
    (0.10, 20, 4, 3, 20_000.0), // +10 -> +11
    (0.08, 25, 4, 3, 25_000.0), // +11 -> +12
    (0.06, 35, 5, 4, 30_000.0), // +12 -> +13
    (0.045, 45, 6, 5, 38_000.0), // +13 -> +14
    (0.03, 60, 7, 6, 48_000.0), // +14 -> +15
];

/// STALZONE artefact upgrade table for levels +1..=+15: (base_chance, pity_cap, catalysts, energy_units, fee_rub)
const ARTEFACT_TABLE: [(f64, u32, u32, u32, f64); 15] = [
    (0.90, 2, 0, 1, 1_000.0),
    (0.80, 2, 0, 1, 1_500.0),
    (0.70, 3, 0, 2, 2_000.0),
    (0.60, 3, 0, 2, 2_500.0),
    (0.50, 4, 1, 3, 3_500.0),
    (0.40, 5, 1, 3, 4_500.0),
    (0.32, 6, 1, 4, 6_000.0),
    (0.25, 8, 1, 5, 7_500.0),
    (0.20, 10, 2, 6, 9_500.0),
    (0.16, 12, 2, 7, 12_000.0),
    (0.12, 16, 2, 9, 15_000.0),
    (0.09, 22, 3, 11, 19_000.0),
    (0.07, 28, 3, 13, 24_000.0),
    (0.05, 36, 4, 16, 30_000.0),
    (0.035, 48, 5, 20, 38_000.0),
];

fn tier_fee_multiplier(tier: UpgradeTier) -> f64 {
    match tier {
        UpgradeTier::Newbie => 0.35,
        UpgradeTier::Stalker => 0.55,
        UpgradeTier::Veteran => 0.80,
        UpgradeTier::Master => 1.00,
        UpgradeTier::Legend => 1.25,
    }
}

/// Exact PMF of attempts for a single level with per-attempt success probability `p` and hard pity `cap`.
/// Index `k` (`1..=cap`) stores P(attempts == k).
fn level_pmf(p: f64, cap: u32) -> Vec<f64> {
    let cap = cap.max(1) as usize;
    let p = p.clamp(1e-6, 1.0);
    let mut pmf = vec![0.0f64; cap + 1];
    let mut survive = 1.0f64;
    for k in 1..cap {
        let prob = survive * p;
        pmf[k] = prob;
        survive *= 1.0 - p;
    }
    pmf[cap] = survive;
    pmf
}

fn pmf_expected(pmf: &[f64]) -> f64 {
    pmf.iter()
        .enumerate()
        .map(|(k, &pr)| (k as f64) * pr)
        .sum()
}

fn pmf_quantile(pmf: &[f64], q: f64) -> u32 {
    let mut cdf = 0.0f64;
    for (k, &pr) in pmf.iter().enumerate() {
        cdf += pr;
        if cdf + 1e-12 >= q {
            return k as u32;
        }
    }
    (pmf.len().saturating_sub(1)) as u32
}

fn convolve(a: &[f64], b: &[f64]) -> Vec<f64> {
    let mut out = vec![0.0f64; a.len() + b.len() - 1];
    for (i, &pa) in a.iter().enumerate() {
        if pa <= 0.0 {
            continue;
        }
        for (j, &pb) in b.iter().enumerate() {
            if pb > 0.0 {
                out[i + j] += pa * pb;
            }
        }
    }
    out
}

pub fn calc_upgrade(input: &UpgradeInput) -> Result<UpgradeResult> {
    let from = input.from_level.min(15);
    let to = input.to_level.min(15);
    if to <= from {
        return Err(DbError::InvalidInput(
            tr(
                "Нужный уровень должен быть выше текущего",
                "The target level must be above the current one",
                "Потрібний рівень має бути вищим за поточний",
            )
            .into(),
        ));
    }

    let table = match input.kind {
        UpgradeKind::Gear => &GEAR_TABLE,
        UpgradeKind::Artefact => &ARTEFACT_TABLE,
    };
    let fee_mult = tier_fee_multiplier(input.tier);
    let tool_price = input.tool_price.max(0.0);
    let spare_price = input.spare_part_price.max(0.0);

    let mut steps = Vec::with_capacity((to - from) as usize);
    let mut total_pmf = vec![1.0f64];
    let mut expected_attempts = 0.0;
    let mut max_guaranteed_attempts = 0u32;
    let mut expected_tools = 0.0;
    let mut expected_spares = 0.0;
    let mut expected_fee = 0.0;
    let mut expected_total_cost = 0.0;
    let mut max_guaranteed_cost = 0.0;

    // Track cost-weighted average per attempt for accurate total p90 cost
    for lvl in from..to {
        let (base_p, pity, tools, base_spares, base_fee) = table[lvl as usize];
        let spares = if input.use_spare_parts { base_spares } else { 0 };
        // Using spare parts/catalysts slightly boosts effective success stability in STALZONE
        let eff_p = if input.use_spare_parts && base_spares > 0 {
            (base_p * 1.15).min(1.0)
        } else {
            base_p
        };
        let fee = (base_fee * fee_mult).round();
        let cost_per_attempt =
            (tools as f64) * tool_price + (spares as f64) * spare_price + fee;

        let pmf = level_pmf(eff_p, pity);
        let exp_att = pmf_expected(&pmf);
        let p90_att = pmf_quantile(&pmf, 0.90);

        total_pmf = convolve(&total_pmf, &pmf);

        expected_attempts += exp_att;
        max_guaranteed_attempts += pity;
        expected_tools += exp_att * (tools as f64);
        expected_spares += exp_att * (spares as f64);
        expected_fee += exp_att * fee;
        expected_total_cost += exp_att * cost_per_attempt;
        max_guaranteed_cost += (pity as f64) * cost_per_attempt;

        steps.push(UpgradeLevelStep {
            from_level: lvl,
            to_level: lvl + 1,
            base_chance_pct: eff_p * 100.0,
            pity_attempts: pity,
            tools_per_attempt: tools,
            spares_per_attempt: spares,
            fee_per_attempt: fee,
            expected_attempts: exp_att,
            p90_attempts: p90_att,
            expected_cost: exp_att * cost_per_attempt,
            p90_cost: (p90_att as f64) * cost_per_attempt,
            max_guaranteed_cost: (pity as f64) * cost_per_attempt,
        });
    }

    let p50_attempts = pmf_quantile(&total_pmf, 0.50);
    let p90_attempts = pmf_quantile(&total_pmf, 0.90);
    let avg_cost_per_attempt = if expected_attempts > 0.0 {
        expected_total_cost / expected_attempts
    } else {
        0.0
    };
    let p90_total_cost = ((p90_attempts as f64) * avg_cost_per_attempt).min(max_guaranteed_cost);

    Ok(UpgradeResult {
        kind: input.kind,
        tier: input.tier,
        from_level: from,
        to_level: to,
        expected_attempts,
        p50_attempts,
        p90_attempts,
        max_guaranteed_attempts,
        expected_tools,
        expected_spares,
        expected_fee,
        expected_total_cost,
        p90_total_cost,
        max_guaranteed_cost,
        steps,
    })
}

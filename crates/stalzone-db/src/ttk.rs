use crate::store::DatabaseStore;
use crate::{DbError, Result};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum HitZone {
    Head,
    Body,
    Limbs,
    Mixed {
        head_ratio: f32,
        body_ratio: f32,
        limbs_ratio: f32,
    },
}

impl Default for HitZone {
    fn default() -> Self {
        Self::Body
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TtkInput {
    pub weapon_id: String,
    #[serde(default)]
    pub weapon_upgrade: u8,
    #[serde(default)]
    pub bullet_id: Option<String>,
    #[serde(default)]
    pub target_bullet_resistance: f32,
    #[serde(default)]
    pub target_armor_id: Option<String>,
    #[serde(default)]
    pub target_armor_upgrade: u8,
    #[serde(default)]
    pub target_vitality_pct: f32,
    #[serde(default)]
    pub target_base_hp: Option<f32>,
    #[serde(default)]
    pub plate_id: Option<String>,
    #[serde(default)]
    pub custom_plate_armor: Option<f32>,
    #[serde(default)]
    pub custom_plate_absorption: Option<f32>,
    #[serde(default)]
    pub hit_zone: HitZone,
    #[serde(default = "default_distance")]
    pub distance: f32,
    #[serde(default)]
    pub max_curve_distance: Option<f32>,
}

fn default_distance() -> f32 {
    10.0
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TtkPoint {
    pub distance_m: f32,
    pub raw_damage: f32,
    pub effective_damage: f32,
    pub btk: u32,
    pub ttk_ms: f32,
    pub dps: f32,
    pub reloads: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TtkResult {
    pub weapon_id: String,
    pub weapon_name_ru: String,
    pub weapon_upgrade: u8,
    pub bullet_name_ru: Option<String>,
    pub target_hp: f32,
    pub target_bullet_resistance: f32,
    pub effective_bullet_resistance: f32,
    pub target_ehp: f32,
    pub rate_of_fire: f32,
    pub clip_size: u32,
    pub reload_time: f32,
    pub start_damage: f32,
    pub end_damage: f32,
    pub damage_decrease_start: f32,
    pub damage_decrease_end: f32,
    pub max_distance: f32,
    pub piercing_total: f32,
    pub plate_armor: f32,
    pub plate_absorption: f32,
    pub at_distance: TtkPoint,
    pub curve: Vec<TtkPoint>,
}

pub fn calc_ttk(store: &DatabaseStore, input: &TtkInput) -> Result<TtkResult> {
    let item = store
        .get_item(&input.weapon_id)
        .ok_or_else(|| DbError::NotFound(format!("Weapon not found: {}", input.weapon_id)))?;
    let w = item.weapon.as_ref().ok_or_else(|| {
        DbError::InvalidInput(format!("Item {} is not a weapon", input.weapon_id))
    })?;

    let w_upg = input.weapon_upgrade.min(15) as usize;
    let base_start = if w.upgrade_start_damage[w_upg] > 0.0 {
        w.upgrade_start_damage[w_upg]
    } else {
        w.start_damage
    };
    let base_end = if w.upgrade_end_damage[w_upg] > 0.0 {
        w.upgrade_end_damage[w_upg]
    } else if w.end_damage > 0.0 {
        w.end_damage
    } else {
        base_start
    };

    // Optional bullet modifiers
    let mut bullet_name_ru = None;
    let mut dmg_mult = 1.0f32;
    let mut dist_mult = 1.0f32;
    let mut bullet_piercing = 0.0f32;
    let mut bullet_plate_pen = 0.0f32;
    let mut bullet_plate_dmg_pct = 0.0f32;
    let mut bullet_limbs_pct = 0.0f32;
    let mut pellets = w.pellets.max(1);

    if let Some(ref bid) = input.bullet_id {
        if !bid.trim().is_empty() {
            if let Some(bitem) = store.get_item(bid) {
                bullet_name_ru = Some(bitem.name_ru.clone());
                if let Some(ref b) = bitem.bullet {
                    dmg_mult = (1.0 + b.damage_modifier_pct / 100.0).max(0.05);
                    dist_mult = (1.0 + b.distance_modifier_pct / 100.0).max(0.1);
                    bullet_piercing = b.piercing;
                    bullet_plate_pen = b.plate_penetrating;
                    bullet_plate_dmg_pct = b.armor_plate_damage_pct;
                    bullet_limbs_pct = b.limbs_damage_modifier_pct;
                    if b.pellets > 1 {
                        pellets = b.pellets;
                    }
                }
            }
        }
    }

    // Target bullet resistance (explicit or resolved from armor_id)
    let mut target_br = input.target_bullet_resistance.max(0.0);
    if target_br == 0.0 {
        if let Some(ref aid) = input.target_armor_id {
            if let Some(aitem) = store.get_item(aid) {
                if let Some(ref armor) = aitem.armor {
                    let a_upg = input.target_armor_upgrade.min(15) as usize;
                    target_br = if armor.upgrade_bullet_resistance[a_upg] > 0.0 {
                        armor.upgrade_bullet_resistance[a_upg]
                    } else {
                        armor.bullet_resistance
                    };
                }
            }
        }
    }

    let base_hp = input.target_base_hp.unwrap_or(100.0).max(1.0);
    let target_hp = base_hp * (1.0 + input.target_vitality_pct / 100.0).max(0.1);

    let piercing_total = (w.piercing + bullet_piercing).clamp(0.0, 99.0);
    let effective_br = (target_br * (1.0 - piercing_total / 100.0)).max(0.0);
    let target_ehp = target_hp * (100.0 + target_br) / 100.0;

    // Armor plate parameters
    let mut plate_armor = input.custom_plate_armor.unwrap_or(0.0).max(0.0);
    let mut plate_absorption = input.custom_plate_absorption.unwrap_or(0.0).clamp(0.0, 95.0);
    if plate_armor == 0.0 {
        if let Some(ref pid) = input.plate_id {
            if !pid.trim().is_empty() {
                if let Some(pitem) = store.get_item(pid) {
                    if let Some(ref p) = pitem.plate {
                        plate_armor = p.armor;
                        plate_absorption = p.damage_absorption.clamp(0.0, 95.0);
                    }
                }
            }
        }
    }

    let head_mult = if w.head_multiplier > 0.0 {
        w.head_multiplier
    } else {
        1.25
    };
    let limbs_mult = (if w.limbs_multiplier > 0.0 {
        w.limbs_multiplier
    } else {
        0.8
    }) * (1.0 + bullet_limbs_pct / 100.0).max(0.1);

    let (zone_mult, plate_applies_ratio) = match input.hit_zone {
        HitZone::Head => (head_mult, 0.0f32),
        HitZone::Body => (1.0f32, 1.0f32),
        HitZone::Limbs => (limbs_mult, 0.0f32),
        HitZone::Mixed {
            head_ratio,
            body_ratio,
            limbs_ratio,
        } => {
            let h = head_ratio.max(0.0);
            let b = body_ratio.max(0.0);
            let l = limbs_ratio.max(0.0);
            let sum = (h + b + l).max(1e-6);
            let zm = (h * head_mult + b * 1.0 + l * limbs_mult) / sum;
            (zm, b / sum)
        }
    };

    let start_damage = base_start * dmg_mult;
    let end_damage = base_end * dmg_mult;
    let d_start = w.damage_decrease_start * dist_mult;
    let d_end = w.damage_decrease_end * dist_mult;
    let max_dist = (w.max_distance * dist_mult).max(10.0);
    let rof = w.rate_of_fire.max(1.0);
    let clip_size = w.clip_size.max(1);
    let reload_time = if w.reload_time > 0.0 {
        w.reload_time
    } else {
        2.5
    };
    let plate_pen_total = (w.plate_penetrating + bullet_plate_pen).clamp(0.0, 100.0);
    let plate_dmg_mult =
        w.armor_plate_damage_multiplier.max(0.1) * (1.0 + bullet_plate_dmg_pct / 100.0).max(0.1);

    let eval_at = |dist: f32| -> TtkPoint {
        let raw_per_pellet = piecewise_damage(dist, start_damage, end_damage, d_start, d_end, max_dist);
        let raw_total = raw_per_pellet * (pellets as f32);
        if raw_total <= 1e-4 {
            return TtkPoint {
                distance_m: dist,
                raw_damage: 0.0,
                effective_damage: 0.0,
                btk: 0,
                ttk_ms: 0.0,
                dps: 0.0,
                reloads: 0,
            };
        }

        let mitigation = 100.0 / (100.0 + effective_br);
        let base_shot_dmg = raw_total * zone_mult * mitigation;

        let btk = simulate_btk(
            target_hp,
            base_shot_dmg,
            raw_total * plate_dmg_mult,
            plate_armor,
            plate_absorption,
            plate_pen_total,
            plate_applies_ratio,
        );
        let reloads = if btk > clip_size {
            (btk - 1) / clip_size
        } else {
            0
        };
        let dt_ms = 60_000.0 / rof;
        let ttk_ms = (btk.saturating_sub(1) as f32) * dt_ms + (reloads as f32) * reload_time * 1000.0;
        let dps = base_shot_dmg * (rof / 60.0);

        TtkPoint {
            distance_m: dist,
            raw_damage: raw_total,
            effective_damage: base_shot_dmg,
            btk,
            ttk_ms,
            dps,
            reloads,
        }
    };

    let at_distance = eval_at(input.distance.max(0.0));

    let curve_max = input
        .max_curve_distance
        .unwrap_or_else(|| max_dist.min(150.0))
        .clamp(5.0, 300.0);
    let mut curve = Vec::new();
    let mut d = 0.0f32;
    while d <= curve_max + 1e-3 {
        curve.push(eval_at(d));
        d += 5.0;
    }

    Ok(TtkResult {
        weapon_id: item.id.clone(),
        weapon_name_ru: item.name_ru.clone(),
        weapon_upgrade: w_upg as u8,
        bullet_name_ru,
        target_hp,
        target_bullet_resistance: target_br,
        effective_bullet_resistance: effective_br,
        target_ehp,
        rate_of_fire: rof,
        clip_size,
        reload_time,
        start_damage,
        end_damage,
        damage_decrease_start: d_start,
        damage_decrease_end: d_end,
        max_distance: max_dist,
        piercing_total,
        plate_armor,
        plate_absorption,
        at_distance,
        curve,
    })
}

pub fn piecewise_damage(
    distance: f32,
    start_damage: f32,
    end_damage: f32,
    decrease_start: f32,
    decrease_end: f32,
    max_distance: f32,
) -> f32 {
    if distance > max_distance {
        return 0.0;
    }
    if distance <= decrease_start || decrease_end <= decrease_start {
        return start_damage;
    }
    if distance >= decrease_end {
        return end_damage;
    }
    let t = (distance - decrease_start) / (decrease_end - decrease_start);
    start_damage + (end_damage - start_damage) * t
}

fn simulate_btk(
    target_hp: f32,
    shot_dmg: f32,
    plate_wear_per_shot: f32,
    plate_armor: f32,
    plate_absorption: f32,
    plate_pen: f32,
    plate_ratio: f32,
) -> u32 {
    if shot_dmg <= 1e-5 {
        return 0;
    }
    if plate_armor <= 0.0 || plate_absorption <= 0.0 || plate_ratio <= 0.0 {
        return (target_hp / shot_dmg).ceil().max(1.0) as u32;
    }

    let eff_abs = ((plate_absorption - plate_pen).clamp(0.0, 95.0) / 100.0) * plate_ratio;
    let mut hp = target_hp;
    let mut plate = plate_armor;
    let mut shots = 0u32;

    while hp > 1e-4 && shots < 500 {
        shots += 1;
        if plate > 0.0 {
            let dmg_to_hp = shot_dmg * (1.0 - eff_abs);
            hp -= dmg_to_hp;
            plate = (plate - plate_wear_per_shot * plate_ratio).max(0.0);
        } else {
            hp -= shot_dmg;
        }
    }
    shots
}

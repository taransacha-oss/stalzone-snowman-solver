use crate::schema::RangeStat;
use crate::store::DatabaseStore;
use crate::Result;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ArtefactSlotInput {
    pub item_id: String,
    /// Quality percentage `0.0..=150.0` (0 = min roll, 100 = max common roll, 150 = legendary cap).
    pub quality_pct: f32,
    /// Artefact upgrade level `0..=15`.
    pub upgrade: u8,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct BuildInput {
    pub armor_id: Option<String>,
    pub armor_upgrade: u8,
    pub container_id: Option<String>,
    pub artefacts: Vec<ArtefactSlotInput>,
    #[serde(default)]
    pub base_hp: Option<f32>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ContaminationChannel {
    pub key: String,
    pub label_ru: String,
    pub raw_positive: f32,
    pub after_protection: f32,
    pub counter_reduction: f32,
    pub net: f32,
    pub threshold: f32,
    pub overloaded: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArtefactSlotBreakdown {
    pub item_id: String,
    pub name_ru: String,
    pub quality_pct: f32,
    pub upgrade: u8,
    pub stats: Vec<ResolvedStat>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ResolvedStat {
    pub key: String,
    pub name_ru: String,
    pub value: f32,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct BuildTotals {
    pub base_hp: f32,
    pub health_bonus_pct: f32,
    pub total_hp: f32,
    pub bullet_resistance: f32,
    pub effective_hp: f32,
    pub speed_modifier: f32,
    pub sprint_speed_modifier: f32,
    pub stamina_bonus: f32,
    pub stamina_regen: f32,
    pub regeneration: f32,
    pub heal_efficiency: f32,
    pub periodic_heal: f32,
    pub carry_weight: f32,
    pub stopping_protection: f32,
    pub bleeding_protection: f32,
    pub bleeding_accumulation: f32,
    pub tear_protection: f32,
    pub explosion_protection: f32,
    pub electro_protection: f32,
    pub burn_protection: f32,
    pub chem_protection: f32,
    pub radiation_protection: f32,
    pub thermal_protection: f32,
    pub bio_protection: f32,
    pub psy_protection: f32,
    pub reaction_burn: f32,
    pub reaction_electro: f32,
    pub reaction_chem: f32,
    pub reaction_tear: f32,
    pub total_weight: f32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BuildCalcResult {
    pub armor_name_ru: Option<String>,
    pub armor_upgrade: u8,
    pub container_name_ru: Option<String>,
    pub container_slots: u8,
    pub container_effectiveness: f32,
    pub container_inner_protection: f32,
    pub totals: BuildTotals,
    pub contaminations: Vec<ContaminationChannel>,
    pub slots: Vec<ArtefactSlotBreakdown>,
    pub warnings: Vec<String>,
    pub is_safe: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StatDelta {
    pub key: String,
    pub label_ru: String,
    pub value_a: f32,
    pub value_b: f32,
    pub delta: f32,
    pub delta_pct: f32,
    pub higher_is_better: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BuildCompareResult {
    pub build_a: BuildCalcResult,
    pub build_b: BuildCalcResult,
    pub deltas: Vec<StatDelta>,
}

fn is_contamination_key(key: &str) -> bool {
    matches!(
        key,
        "stalker.artefact_properties.factor.radiation_accumulation"
            | "stalker.artefact_properties.factor.biological_accumulation"
            | "stalker.artefact_properties.factor.psycho_accumulation"
            | "stalker.artefact_properties.factor.thermal_accumulation"
            | "stalker.artefact_properties.factor.frost_accumulation"
    )
}

/// Interpolate an artefact stat range using STALZONE quality (`0..=150%`) and upgrade (`0..=15`).
pub fn interpolate_artefact_stat(stat: &RangeStat, quality_pct: f32, upgrade: u8) -> f32 {
    let q = quality_pct.clamp(0.0, 150.0);
    let upg = upgrade.min(15) as f32;

    // Positive contamination (harmful) scales gently across quality, without punitive +30% upgrade jump
    if is_contamination_key(&stat.key) && stat.max > 0.0 && stat.min >= 0.0 {
        let base = if q <= 100.0 {
            stat.min + (stat.max - stat.min) * (q / 100.0)
        } else {
            stat.max * (1.0 + 0.002 * (q - 100.0))
        };
        return base * (1.0 + 0.01 * upg);
    }

    // Beneficial stats (and negative counter-contamination stats):
    // 0% -> min, 100% -> max, 100%..150% -> linear scaling up to 1.5x max; upgrade adds +2%/lvl (+30% at +15).
    let base = if q <= 100.0 {
        stat.min + (stat.max - stat.min) * (q / 100.0)
    } else {
        stat.max * (q / 100.0)
    };
    base * (1.0 + 0.02 * upg)
}

pub fn calc_build(store: &DatabaseStore, input: &BuildInput) -> Result<BuildCalcResult> {
    let base_hp = input.base_hp.unwrap_or(100.0).max(1.0);
    let armor_upgrade = input.armor_upgrade.min(15);

    let mut totals = BuildTotals {
        base_hp,
        ..Default::default()
    };
    let mut warnings = Vec::new();

    // 1. Armor contribution
    let mut armor_name_ru = None;
    if let Some(ref aid) = input.armor_id {
        if !aid.trim().is_empty() {
            if let Some(item) = store.get_item(aid) {
                armor_name_ru = Some(item.name_ru.clone());
                totals.total_weight += item.weight;
                if let Some(ref a) = item.armor {
                    let br = a.upgrade_bullet_resistance[armor_upgrade as usize];
                    totals.bullet_resistance += if br > 0.0 { br } else { a.bullet_resistance };
                    totals.tear_protection += a.tear_protection;
                    totals.explosion_protection += a.explosion_protection;
                    totals.electro_protection += a.electro_protection;
                    totals.burn_protection += a.burn_protection;
                    totals.chem_protection += a.chem_protection;
                    totals.radiation_protection += a.radiation_protection;
                    totals.thermal_protection += a.thermal_protection;
                    totals.bio_protection += a.bio_protection;
                    totals.psy_protection += a.psy_protection;
                    totals.bleeding_protection += a.bleeding_protection;
                    totals.speed_modifier += a.speed_modifier;
                    totals.stamina_bonus += a.stamina_bonus;
                    totals.stamina_regen += a.stamina_regen;
                    totals.carry_weight += a.carry_weight;
                    totals.stopping_protection += a.stopping_protection;
                    totals.regeneration += a.regeneration;
                    totals.periodic_heal += a.periodic_heal;
                }
            }
        }
    }

    // 2. Container / backpack contribution
    let mut container_name_ru = None;
    let mut container_slots: u8 = 6;
    let mut effectiveness: f32 = 100.0;
    let mut inner_protection: f32 = 0.0;
    let mut limits = [0.0f32; 5]; // rad, bio, psy, thermal, frost
    let mut passive_contam = [0.0f32; 5];

    if let Some(ref cid) = input.container_id {
        if !cid.trim().is_empty() {
            if let Some(item) = store.get_item(cid) {
                container_name_ru = Some(item.name_ru.clone());
                totals.total_weight += item.weight;
                if let Some(ref c) = item.container {
                    container_slots = c.slots;
                    effectiveness = if c.effectiveness > 0.0 {
                        c.effectiveness
                    } else {
                        100.0
                    };
                    inner_protection = c.inner_protection.clamp(0.0, 100.0);
                    limits = [
                        c.radiation_limit,
                        c.bio_limit,
                        c.psy_limit,
                        c.thermal_limit,
                        c.frost_limit,
                    ];
                    for ps in &c.passive_stats {
                        match ps.key.as_str() {
                            "stalker.artefact_properties.factor.radiation_accumulation" => {
                                passive_contam[0] += ps.value
                            }
                            "stalker.artefact_properties.factor.biological_accumulation" => {
                                passive_contam[1] += ps.value
                            }
                            "stalker.artefact_properties.factor.psycho_accumulation" => {
                                passive_contam[2] += ps.value
                            }
                            "stalker.artefact_properties.factor.thermal_accumulation" => {
                                passive_contam[3] += ps.value
                            }
                            "stalker.artefact_properties.factor.frost_accumulation" => {
                                passive_contam[4] += ps.value
                            }
                            _ => apply_stat_to_totals(&mut totals, &ps.key, ps.value),
                        }
                    }
                }
            }
        }
    }

    if input.artefacts.len() > container_slots as usize {
        warnings.push(format!(
            "Выбрано {} артефактов, но вместимость контейнера — {}",
            input.artefacts.len(),
            container_slots
        ));
    }

    let eff_mult = effectiveness / 100.0;
    let prot_mult = 1.0 - (inner_protection / 100.0);

    let mut raw_pos = [0.0f32; 5];
    let mut counter_neg = [0.0f32; 5];
    let mut slots_out = Vec::with_capacity(input.artefacts.len());

    // 3. Artefacts
    for slot in &input.artefacts {
        let Some(item) = store.get_item(&slot.item_id) else {
            continue;
        };
        totals.total_weight += item.weight;
        let q = slot.quality_pct.clamp(0.0, 150.0);
        let upg = slot.upgrade.min(15);

        let mut resolved = Vec::new();
        if let Some(ref art) = item.artefact {
            for rs in &art.stats {
                let raw_val = interpolate_artefact_stat(rs, q, upg);
                if let Some(cidx) = contam_index(&rs.key) {
                    if raw_val > 0.0 {
                        raw_pos[cidx] += raw_val;
                        resolved.push(ResolvedStat {
                            key: rs.key.clone(),
                            name_ru: rs.name_ru.clone(),
                            value: raw_val * prot_mult,
                        });
                    } else {
                        let scaled = raw_val * eff_mult;
                        counter_neg[cidx] += scaled;
                        resolved.push(ResolvedStat {
                            key: rs.key.clone(),
                            name_ru: rs.name_ru.clone(),
                            value: scaled,
                        });
                    }
                } else {
                    let effective = raw_val * eff_mult;
                    apply_stat_to_totals(&mut totals, &rs.key, effective);
                    resolved.push(ResolvedStat {
                        key: rs.key.clone(),
                        name_ru: rs.name_ru.clone(),
                        value: effective,
                    });
                }
            }
        }

        slots_out.push(ArtefactSlotBreakdown {
            item_id: item.id.clone(),
            name_ru: item.name_ru.clone(),
            quality_pct: q,
            upgrade: upg,
            stats: resolved,
        });
    }

    // 4. Final HP & EHP
    totals.total_hp = totals.base_hp * (1.0 + totals.health_bonus_pct / 100.0).max(0.1);
    let br_factor = (100.0 + totals.bullet_resistance).max(1.0) / 100.0;
    totals.effective_hp = totals.total_hp * br_factor;

    // 5. Contamination balance across all 5 channels
    let meta_channels = [
        ("radiation", "Радиация"),
        ("bio", "Биозаражение"),
        ("psy", "Пси-излучение"),
        ("thermal", "Температура"),
        ("frost", "Холод"),
    ];
    let mut contaminations = Vec::with_capacity(5);
    for (idx, (key, label)) in meta_channels.iter().enumerate() {
        let after_prot = raw_pos[idx] * prot_mult + passive_contam[idx].max(0.0);
        let counter = counter_neg[idx] + passive_contam[idx].min(0.0);
        let net = (after_prot + counter).max(0.0);
        let limit = limits[idx];
        let overloaded = net > limit + 0.05;
        if overloaded {
            warnings.push(format!(
                "Превышен порог «{label}»: {:.2} > {:.2} (перегруз {:.2})",
                net,
                limit,
                net - limit
            ));
        }
        contaminations.push(ContaminationChannel {
            key: (*key).to_string(),
            label_ru: (*label).to_string(),
            raw_positive: raw_pos[idx],
            after_protection: after_prot,
            counter_reduction: counter,
            net,
            threshold: limit,
            overloaded,
        });
    }

    let is_safe = warnings.is_empty();

    Ok(BuildCalcResult {
        armor_name_ru,
        armor_upgrade,
        container_name_ru,
        container_slots,
        container_effectiveness: effectiveness,
        container_inner_protection: inner_protection,
        totals,
        contaminations,
        slots: slots_out,
        warnings,
        is_safe,
    })
}

pub fn compare_builds(
    store: &DatabaseStore,
    input_a: &BuildInput,
    input_b: &BuildInput,
) -> Result<BuildCompareResult> {
    let build_a = calc_build(store, input_a)?;
    let build_b = calc_build(store, input_b)?;
    let a = &build_a.totals;
    let b = &build_b.totals;

    let metrics: Vec<(&str, &str, f32, f32, bool)> = vec![
        ("effective_hp", "Приведённое ХП (EHP)", a.effective_hp, b.effective_hp, true),
        ("bullet_resistance", "Пулестойкость", a.bullet_resistance, b.bullet_resistance, true),
        ("health_bonus_pct", "Живучесть (%)", a.health_bonus_pct, b.health_bonus_pct, true),
        ("total_hp", "Здоровье (HP)", a.total_hp, b.total_hp, true),
        ("speed_modifier", "Скорость (%)", a.speed_modifier, b.speed_modifier, true),
        ("sprint_speed_modifier", "Скорость бега (%)", a.sprint_speed_modifier, b.sprint_speed_modifier, true),
        ("stamina_bonus", "Выносливость (%)", a.stamina_bonus, b.stamina_bonus, true),
        ("stamina_regen", "Восст. выносливости (%)", a.stamina_regen, b.stamina_regen, true),
        ("regeneration", "Регенерация (%)", a.regeneration, b.regeneration, true),
        ("heal_efficiency", "Эффект. лечения (%)", a.heal_efficiency, b.heal_efficiency, true),
        ("periodic_heal", "Периодич. лечение (%)", a.periodic_heal, b.periodic_heal, true),
        ("carry_weight", "Переносимый вес (кг)", a.carry_weight, b.carry_weight, true),
        ("stopping_protection", "Стойкость (%)", a.stopping_protection, b.stopping_protection, true),
        ("bleeding_protection", "Защита от кровотеч. (%)", a.bleeding_protection, b.bleeding_protection, true),
        ("total_weight", "Общий вес (кг)", a.total_weight, b.total_weight, false),
    ];

    let deltas = metrics
        .into_iter()
        .map(|(key, label, va, vb, hib)| {
            let delta = vb - va;
            let delta_pct = if va.abs() > 1e-4 {
                (delta / va.abs()) * 100.0
            } else {
                0.0
            };
            StatDelta {
                key: key.to_string(),
                label_ru: label.to_string(),
                value_a: va,
                value_b: vb,
                delta,
                delta_pct,
                higher_is_better: hib,
            }
        })
        .collect();

    Ok(BuildCompareResult {
        build_a,
        build_b,
        deltas,
    })
}

fn contam_index(key: &str) -> Option<usize> {
    match key {
        "stalker.artefact_properties.factor.radiation_accumulation" => Some(0),
        "stalker.artefact_properties.factor.biological_accumulation" => Some(1),
        "stalker.artefact_properties.factor.psycho_accumulation" => Some(2),
        "stalker.artefact_properties.factor.thermal_accumulation" => Some(3),
        "stalker.artefact_properties.factor.frost_accumulation" => Some(4),
        _ => None,
    }
}

fn apply_stat_to_totals(t: &mut BuildTotals, key: &str, v: f32) {
    match key {
        "stalker.artefact_properties.factor.health_bonus" => t.health_bonus_pct += v,
        "stalker.artefact_properties.factor.bullet_dmg_factor" => t.bullet_resistance += v,
        "stalker.artefact_properties.factor.speed_modifier" => t.speed_modifier += v,
        "stalker.artefact_properties.factor.sprint_speed_modifier" => t.sprint_speed_modifier += v,
        "stalker.artefact_properties.factor.stamina_bonus" => t.stamina_bonus += v,
        "stalker.artefact_properties.factor.stamina_regeneration_bonus" => t.stamina_regen += v,
        "stalker.artefact_properties.factor.regeneration_bonus" => t.regeneration += v,
        "stalker.artefact_properties.factor.heal_efficiency" => t.heal_efficiency += v,
        "stalker.artefact_properties.factor.artefakt_heal" => t.periodic_heal += v,
        "stalker.artefact_properties.factor.max_weight_bonus" => t.carry_weight += v,
        "stalker.artefact_properties.factor.stopping_protection" => t.stopping_protection += v,
        "stalker.artefact_properties.factor.bleeding_protection" => t.bleeding_protection += v,
        "stalker.artefact_properties.factor.bleeding_accumulation" => t.bleeding_accumulation += v,
        "stalker.artefact_properties.factor.tear_dmg_factor" => t.tear_protection += v,
        "stalker.artefact_properties.factor.explosion_dmg_factor" => t.explosion_protection += v,
        "stalker.artefact_properties.factor.electra_dmg_factor" => t.electro_protection += v,
        "stalker.artefact_properties.factor.burn_dmg_factor" => t.burn_protection += v,
        "stalker.artefact_properties.factor.chemical_burn_dmg_factor" => t.chem_protection += v,
        "stalker.artefact_properties.factor.radiation_protection" => t.radiation_protection += v,
        "stalker.artefact_properties.factor.thermal_protection" => t.thermal_protection += v,
        "stalker.artefact_properties.factor.biological_protection" => t.bio_protection += v,
        "stalker.artefact_properties.factor.psycho_protection" => t.psy_protection += v,
        "stalker.artefact_properties.factor.reaction_to_burn" => t.reaction_burn += v,
        "stalker.artefact_properties.factor.reaction_to_electroshock" => t.reaction_electro += v,
        "stalker.artefact_properties.factor.reaction_to_chemical_burn" => t.reaction_chem += v,
        "stalker.artefact_properties.factor.reaction_to_tear" => t.reaction_tear += v,
        _ => {}
    }
}

use crate::catalog::group_label;
use crate::schema::NumericStat;
use crate::search::normalize_text;
use crate::store::DatabaseStore;
use crate::{DbError, Result};
use app_i18n::tr;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CompatibleAttachment {
    pub id: String,
    pub name: String,
    pub name_alt: String,
    pub slot_category: String,
    pub slot_name: String,
    pub rank: String,
    pub icon_path: String,
    pub weight: f32,
    pub modifiers: Vec<NumericStat>,
    pub clip_size_override: Option<u32>,
    pub reload_time_override: Option<f32>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModuleStatComparison {
    pub key: String,
    pub label: String,
    pub unit: String,
    pub base_value: f32,
    pub modified_value: f32,
    pub delta: f32,
    pub delta_pct: f32,
    pub higher_is_better: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModulesCalcResult {
    pub weapon_id: String,
    pub weapon_name: String,
    pub applied_attachments: Vec<CompatibleAttachment>,
    pub stats: Vec<ModuleStatComparison>,
}

pub fn get_compatible_attachments(
    store: &DatabaseStore,
    weapon_id: &str,
) -> Result<Vec<CompatibleAttachment>> {
    let weapon = store
        .get_item(weapon_id)
        .ok_or_else(|| DbError::NotFound(format!("Weapon not found: {weapon_id}")))?;
    if weapon.weapon.is_none() {
        return Err(DbError::InvalidInput(format!(
            "Item {weapon_id} is not a weapon"
        )));
    }

    let w_key = weapon.name_key.as_str();
    let w_norm = normalize_text(&weapon.name);

    let mut out = Vec::new();
    for item in &store.database().items {
        let Some(ref att) = item.attachment else {
            continue;
        };
        let key_match = !w_key.is_empty() && att.compatible_weapon_keys.iter().any(|k| k == w_key);
        let name_match = !key_match
            && !w_norm.is_empty()
            && att
                .compatible_weapon_names
                .iter()
                .any(|n| normalize_text(n) == w_norm);

        if key_match || name_match {
            out.push(CompatibleAttachment {
                id: item.id.clone(),
                name: item.name.clone(),
                name_alt: item.name_alt.clone(),
                slot_category: att.slot_category.clone(),
                slot_name: group_label(&item.group).to_string(),
                rank: item.rank.clone(),
                icon_path: item.icon_path.clone(),
                weight: item.weight,
                modifiers: att.modifiers.clone(),
                clip_size_override: att.clip_size_override,
                reload_time_override: att.reload_time_override,
            });
        }
    }

    out.sort_by(|a, b| {
        a.slot_category
            .cmp(&b.slot_category)
            .then_with(|| a.name.cmp(&b.name))
    });
    Ok(out)
}

pub fn calc_modules(
    store: &DatabaseStore,
    weapon_id: &str,
    attachment_ids: &[String],
) -> Result<ModulesCalcResult> {
    let weapon = store
        .get_item(weapon_id)
        .ok_or_else(|| DbError::NotFound(format!("Weapon not found: {weapon_id}")))?;
    let w = weapon
        .weapon
        .as_ref()
        .ok_or_else(|| DbError::InvalidInput(format!("Item {weapon_id} is not a weapon")))?;

    let mut recoil_pct = 0.0f32;
    let mut hrecoil_pct = 0.0f32;
    let mut recoil_gain_pct = 0.0f32;
    let mut spread_pct = 0.0f32;
    let mut hip_spread_pct = 0.0f32;
    let mut aim_switch_pct = 0.0f32;
    let mut draw_time_pct = 0.0f32;
    let mut reload_mod_add = 0.0f32;
    let mut speed_add = 0.0f32;
    let mut aim_speed_add = 0.0f32;
    let mut stab_add = 0.0f32;
    let mut extra_weight = 0.0f32;
    let mut clip_override: Option<u32> = None;
    let mut reload_override: Option<f32> = None;

    let mut applied = Vec::new();

    for aid in attachment_ids {
        let Some(item) = store.get_item(aid) else {
            continue;
        };
        let Some(ref att) = item.attachment else {
            continue;
        };
        extra_weight += item.weight;
        if let Some(c) = att.clip_size_override {
            clip_override = Some(c);
        }
        if let Some(r) = att.reload_time_override {
            reload_override = Some(r);
        }
        for m in &att.modifiers {
            match m.key.as_str() {
                "weapon.stat_factor.recoil" => recoil_pct += m.value,
                "weapon.stat_factor.horizontal_recoil" => hrecoil_pct += m.value,
                "weapon.stat_factor.recoil_gain" => recoil_gain_pct += m.value,
                "weapon.stat_factor.spread" => spread_pct += m.value,
                "weapon.stat_factor.hip_spread" => hip_spread_pct += m.value,
                "weapon.stat_factor.aim_switch_time" => aim_switch_pct += m.value,
                "weapon.stat_factor.draw_time" => draw_time_pct += m.value,
                "weapon.stat_factor.reload_modifier" => reload_mod_add += m.value,
                "weapon.stat_factor.equipped_speed_modifier"
                | "stalker.artefact_properties.factor.speed_modifier" => speed_add += m.value,
                "weapon.stat_factor.aiming_speed_modifier" => aim_speed_add += m.value,
                "weapon.stat_factor.shoot_factor_decrement" => stab_add += m.value,
                _ => {}
            }
        }
        applied.push(CompatibleAttachment {
            id: item.id.clone(),
            name: item.name.clone(),
            name_alt: item.name_alt.clone(),
            slot_category: att.slot_category.clone(),
            slot_name: group_label(&item.group).to_string(),
            rank: item.rank.clone(),
            icon_path: item.icon_path.clone(),
            weight: item.weight,
            modifiers: att.modifiers.clone(),
            clip_size_override: att.clip_size_override,
            reload_time_override: att.reload_time_override,
        });
    }

    let apply_pct = |base: f32, pct: f32| -> f32 { (base * (1.0 + pct / 100.0)).max(0.0) };

    let base_hrecoil = (w.horizontal_recoil_min.abs() + w.horizontal_recoil_max.abs()) * 0.5;
    let mod_hrecoil = apply_pct(base_hrecoil, hrecoil_pct);

    let base_ergo = if w.reload_modifier > 0.0 {
        w.reload_modifier
    } else {
        100.0
    };
    let mod_ergo = (base_ergo + reload_mod_add).max(10.0);
    let base_reload = w.reload_time;
    let mod_reload = reload_override.unwrap_or(base_reload) * (base_ergo / mod_ergo);

    let base_clip = w.clip_size as f32;
    let mod_clip = clip_override.unwrap_or(w.clip_size) as f32;

    let rows: Vec<(&str, &str, &str, f32, f32, bool)> = vec![
        ("recoil", tr("Вертикальная отдача", "Vertical recoil", "Вертикальна віддача"), "°", w.recoil, apply_pct(w.recoil, recoil_pct), false),
        ("horizontal_recoil", tr("Горизонтальная отдача", "Horizontal recoil", "Горизонтальна віддача"), "°", base_hrecoil, mod_hrecoil, false),
        ("recoil_gain", tr("Нарастание отдачи", "Recoil buildup", "Наростання віддачі"), "%", w.recoil_gain, apply_pct(w.recoil_gain, recoil_gain_pct), false),
        ("spread", tr("Разброс", "Spread", "Розкид"), "°", w.spread, apply_pct(w.spread, spread_pct), false),
        ("hip_spread", tr("Разброс от бедра", "Hip-fire spread", "Розкид від стегна"), "°", w.hip_spread, apply_pct(w.hip_spread, hip_spread_pct), false),
        ("aim_switch", tr("Прицеливание", "Aiming time", "Прицілювання"), tr("с", "s", "с"), w.aim_switch, apply_pct(w.aim_switch, aim_switch_pct), false),
        ("draw_time", tr("Доставание", "Draw time", "Діставання"), tr("с", "s", "с"), w.draw_time, apply_pct(w.draw_time, draw_time_pct), false),
        ("reload_time", tr("Перезарядка", "Reload", "Перезаряджання"), tr("с", "s", "с"), base_reload, mod_reload, false),
        ("clip_size", tr("Объём магазина", "Magazine size", "Об'єм магазину"), tr("шт", "pcs", "шт"), base_clip, mod_clip, true),
        ("stabilization", tr("Стабилизация", "Stabilization", "Стабілізація"), "%", w.stabilization, w.stabilization + stab_add, true),
        ("speed_modifier", tr("Скорость передвижения", "Movement speed", "Швидкість пересування"), "%", w.speed_modifier, w.speed_modifier + speed_add, true),
        ("aiming_speed_modifier", tr("Скорость в прицеле", "Speed while aiming", "Швидкість у прицілі"), "%", w.aiming_speed_modifier, w.aiming_speed_modifier + aim_speed_add, true),
        ("weight", tr("Вес", "Weight", "Вага"), tr("кг", "kg", "кг"), weapon.weight, weapon.weight + extra_weight, false),
    ];

    let stats = rows
        .into_iter()
        .map(|(key, label, unit, base, modified, hib)| {
            let delta = modified - base;
            let delta_pct = if base.abs() > 1e-4 {
                (delta / base.abs()) * 100.0
            } else {
                0.0
            };
            ModuleStatComparison {
                key: key.to_string(),
                label: label.to_string(),
                unit: unit.to_string(),
                base_value: base,
                modified_value: modified,
                delta,
                delta_pct,
                higher_is_better: hib,
            }
        })
        .collect();

    Ok(ModulesCalcResult {
        weapon_id: weapon.id.clone(),
        weapon_name: weapon.name.clone(),
        applied_attachments: applied,
        stats,
    })
}

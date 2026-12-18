//! Player-facing catalogue: which section and group every item belongs to.
//!
//! EXBO files keep a third of all items in one `other` folder. The "Class" line of an item,
//! its tooltip marks and the recipes that ask for it tell what the item really is.

use crate::schema::ItemRecord;
use crate::store::DatabaseStore;
use app_i18n::tr;
use std::collections::BTreeMap;

/// Catalogue filters start with this sign, so `@gear` (with plates) differs from the EXBO folder `armor`.
pub const CATALOG_PREFIX: char = '@';

type Names = (&'static str, &'static str, &'static str, &'static str);

/// Sections in the order players look for them: id, Russian, English, Ukrainian.
const SECTIONS: &[Names] = &[
    ("weapon", "Оружие", "Weapons", "Зброя"),
    ("gear", "Броня", "Armor", "Броня"),
    ("artefact", "Артефакты", "Artifacts", "Артефакти"),
    ("storage", "Контейнеры и рюкзаки", "Containers and backpacks", "Контейнери та рюкзаки"),
    ("mods", "Обвесы и модули", "Attachments and modules", "Обваси та модулі"),
    ("ammo", "Патроны и гранаты", "Ammo and grenades", "Набої та гранати"),
    ("supply", "Медицина и еда", "Medicine and food", "Медицина та їжа"),
    ("resource", "Ресурсы", "Resources", "Ресурси"),
    ("device", "Устройства", "Devices", "Пристрої"),
    ("hideout", "Убежище", "Hideout", "Сховище"),
    ("cosmetic", "Косметика", "Cosmetics", "Косметика"),
    ("other", "Прочее", "Other", "Інше"),
];

/// Groups inside sections, in display order.
const GROUPS: &[Names] = &[
    ("weapon/assault_rifle", "Автоматы", "Assault rifles", "Автомати"),
    ("weapon/machine_gun", "Пулемёты", "Machine guns", "Кулемети"),
    ("weapon/submachine_gun", "Пистолеты-пулемёты", "Submachine guns", "Пістолети-кулемети"),
    ("weapon/sniper_rifle", "Снайперские винтовки", "Sniper rifles", "Снайперські гвинтівки"),
    ("weapon/shotgun_rifle", "Дробовики и ружья", "Shotguns and rifles", "Дробовики та рушниці"),
    ("weapon/pistol", "Пистолеты", "Pistols", "Пістолети"),
    ("weapon/melee", "Ближний бой", "Melee", "Ближній бій"),
    ("weapon/heavy", "Прочее вооружение", "Other weapons", "Інше озброєння"),
    ("gear/combat", "Боевая", "Combat", "Бойова"),
    ("gear/combined", "Комбинированная", "Combo", "Комбінована"),
    ("gear/scientist", "Научная", "Scientist", "Наукова"),
    ("gear/clothes", "Одежда", "Clothing", "Одяг"),
    ("gear/device", "Бронеустройства", "Armor devices", "Бронепристрої"),
    ("gear/plate", "Бронепластины", "Armor plates", "Бронепластини"),
    ("artefact/gravity", "Гравитационные", "Gravitational", "Гравітаційні"),
    ("artefact/thermal", "Термические", "Thermal", "Термічні"),
    ("artefact/electrophysical", "Электрофизические", "Electrophysical", "Електрофізичні"),
    ("artefact/biochemical", "Биохимические", "Biochemical", "Біохімічні"),
    ("artefact/other_arts", "Прочие", "Other", "Інші"),
    ("storage/container", "Контейнеры", "Containers", "Контейнери"),
    ("storage/backpack", "Рюкзаки и сумки", "Backpacks and pouches", "Рюкзаки та сумки"),
    ("mods/collimator_sights", "Прицелы", "Sights", "Приціли"),
    ("mods/barrel", "Надульники и глушители", "Muzzles and silencers", "Надульники та глушники"),
    ("mods/mag", "Магазины", "Magazines", "Магазини"),
    ("mods/forend", "Цевья и крепления", "Handguards and brackets", "Цівки та кріплення"),
    ("mods/handgrips", "Рукоятки", "Grips", "Руків'я"),
    ("mods/pistol_handle", "Пистолетные рукояти", "Pistol grips", "Пістолетні руків'я"),
    ("mods/accessory", "Аксессуары", "Accessories", "Аксесуари"),
    ("mods/other", "Прочие обвесы", "Other attachments", "Інші обваси"),
    ("mods/module", "Модули", "Modules", "Модулі"),
    ("ammo/bullet", "Патроны", "Rounds", "Набої"),
    ("ammo/grenade", "Гранаты", "Grenades", "Гранати"),
    ("ammo/crate", "Сумки и ящики", "Pouches and crates", "Сумки та ящики"),
    ("supply/medicine", "Медикаменты", "Medicine", "Медикаменти"),
    ("supply/food", "Еда", "Food", "Їжа"),
    ("supply/drink", "Напитки", "Drinks", "Напої"),
    ("resource/material", "Для обмена и крафта", "For barter and crafting", "Для обміну та крафту"),
    ("resource/part", "Части снаряжения", "Gear parts", "Частини спорядження"),
    ("resource/energy", "Топливо и энергия", "Fuel and energy", "Паливо та енергія"),
    ("device/device", "Детекторы и приборы", "Detectors and tools", "Детектори та прилади"),
    ("hideout/furniture", "Мебель", "Furniture", "Меблі"),
    ("cosmetic/skin", "Облики персонажа", "Character looks", "Вигляд персонажа"),
    ("cosmetic/weapon_style", "Облики оружия", "Weapon styles", "Вигляд зброї"),
    ("cosmetic/weapon_motif", "Мотивы оружия", "Weapon motifs", "Мотиви зброї"),
    ("cosmetic/armor_style", "Облики брони", "Armor styles", "Вигляд броні"),
    ("cosmetic/armor_motif", "Мотивы брони", "Armor motifs", "Мотиви броні"),
    ("cosmetic/melee", "Ножи", "Knives", "Ножі"),
    ("cosmetic/backpack", "Рюкзаки и контейнеры", "Backpacks and containers", "Рюкзаки та контейнери"),
    ("other/other", "Прочее", "Other", "Інше"),
];

/// What the compiler knows about an item before recipes are read.
pub(crate) struct ItemTraits<'a> {
    /// EXBO folder, for example `weapon/pistol`.
    pub category: &'a str,
    /// Last part of the "Class" key, for example `weapon_motif`.
    pub class: &'a str,
    pub name_ru: &'a str,
    pub is_pouch: bool,
    pub is_plate: bool,
    pub is_furniture: bool,
    pub has_energy: bool,
}

const FALLBACK_GROUP: &str = "other/other";

pub(crate) fn group_of(t: &ItemTraits) -> String {
    let cosmetic = match t.class {
        "skins" => "cosmetic/skin",
        "weapon_style" | "weapon_motif" | "armor_style" | "armor_motif" => {
            return format!("cosmetic/{}", t.class)
        }
        "melee_style" | "melee_motif" => "cosmetic/melee",
        "backpack_style" | "backpack_motif" => "cosmetic/backpack",
        _ => "",
    };
    if !cosmetic.is_empty() {
        return cosmetic.to_string();
    }

    let (top, sub) = t.category.split_once('/').unwrap_or((t.category, ""));
    let group = match top {
        "weapon" => format!("weapon/{sub}"),
        "armor" => format!("gear/{sub}"),
        "artefact" => format!("artefact/{sub}"),
        "attachment" => format!("mods/{sub}"),
        "weapon_modules" => "mods/module".into(),
        "containers" => "storage/container".into(),
        "backpacks" => "storage/backpack".into(),
        "bullet" if t.is_pouch => "ammo/crate".into(),
        "bullet" => "ammo/bullet".into(),
        "grenade" => "ammo/grenade".into(),
        "medicine" => "supply/medicine".into(),
        "supply" => format!("supply/{sub}"),
        "device" => "device/device".into(),
        _ if t.is_furniture => "hideout/furniture".into(),
        _ if t.is_plate => "gear/plate".into(),
        _ if t.class == "misc" => "ammo/crate".into(),
        _ if t.name_ru.starts_with("Часть ") => "resource/part".into(),
        _ if t.has_energy => "resource/energy".into(),
        "misc" => "resource/material".into(),
        _ => FALLBACK_GROUP.into(),
    };
    if GROUPS.iter().any(|g| g.0 == group) {
        group
    } else {
        // A folder EXBO may add later still lands in its own section.
        let section = group.split('/').next().unwrap_or("other");
        GROUPS
            .iter()
            .rev()
            .find(|g| g.0.starts_with(&format!("{section}/")))
            .map_or(FALLBACK_GROUP, |g| g.0)
            .to_string()
    }
}

/// Items without a class of their own are resources when some recipe asks for them.
pub(crate) fn refine_group(item: &mut ItemRecord, used_in_recipes: bool) {
    if used_in_recipes && item.group == FALLBACK_GROUP {
        item.group = "resource/material".into();
    }
}

fn label(table: &'static [Names], id: &str) -> &'static str {
    table
        .iter()
        .find(|n| n.0 == id)
        .map_or("", |n| tr(n.1, n.2, n.3))
}

pub fn group_label(group: &str) -> &'static str {
    label(GROUPS, group)
}

pub fn section_label(section: &str) -> &'static str {
    label(SECTIONS, section)
}

pub fn rank_label(rank: &str) -> &'static str {
    match rank {
        "RANK_NEWBIE" => tr("Новичок", "Newbie", "Новачок"),
        "RANK_STALKER" => tr("Сталкер", "Stalker", "Сталкер"),
        "RANK_VETERAN" => tr("Ветеран", "Veteran", "Ветеран"),
        "RANK_MASTER" => tr("Мастер", "Master", "Майстер"),
        "RANK_LEGEND" => tr("Легенда", "Legend", "Легенда"),
        "QUEST_ITEM" => tr("Квестовый", "Quest", "Квестовий"),
        _ => tr("Без ранга", "No rank", "Без рангу"),
    }
}

#[derive(Debug, Clone)]
pub struct CatalogEntry {
    /// Ready filter for `search_items`.
    pub id: String,
    pub label: &'static str,
    pub count: usize,
    pub groups: Vec<CatalogEntry>,
}

/// Sections with their groups; empty ones are left out.
pub fn catalog(store: &DatabaseStore) -> Vec<CatalogEntry> {
    let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
    for item in &store.database().items {
        *counts.entry(item.group.as_str()).or_default() += 1;
    }
    SECTIONS
        .iter()
        .filter_map(|section| {
            let groups: Vec<CatalogEntry> = GROUPS
                .iter()
                .filter(|g| g.0.split('/').next() == Some(section.0))
                .filter_map(|g| {
                    counts.get(g.0).map(|&count| CatalogEntry {
                        id: format!("{CATALOG_PREFIX}{}", g.0),
                        label: tr(g.1, g.2, g.3),
                        count,
                        groups: Vec::new(),
                    })
                })
                .collect();
            let count = groups.iter().map(|g| g.count).sum();
            (count > 0).then(|| CatalogEntry {
                id: format!("{CATALOG_PREFIX}{}", section.0),
                label: section_label(section.0),
                count,
                groups,
            })
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn traits<'a>(category: &'a str, class: &'a str, name_ru: &'a str) -> ItemTraits<'a> {
        ItemTraits {
            category,
            class,
            name_ru,
            is_pouch: false,
            is_plate: false,
            is_furniture: false,
            has_energy: false,
        }
    }

    #[test]
    fn class_beats_the_folder() {
        assert_eq!(group_of(&traits("other", "weapon_motif", "Мотив")), "cosmetic/weapon_motif");
        assert_eq!(group_of(&traits("other", "undefined", "Фикус")), "other/other");
        assert_eq!(group_of(&traits("misc", "undefined", "Часть MG3")), "resource/part");
        let chair = ItemTraits { is_furniture: true, ..traits("other", "undefined", "Стул") };
        assert_eq!(group_of(&chair), "hideout/furniture");
    }

    #[test]
    fn unknown_folder_stays_in_its_section() {
        assert_eq!(group_of(&traits("weapon/laser", "laser", "Лазер")), "weapon/heavy");
        assert_eq!(group_of(&traits("brand_new", "undefined", "Нечто")), "other/other");
    }

    #[test]
    fn every_group_has_a_section() {
        for g in GROUPS {
            let section = g.0.split('/').next().unwrap();
            assert!(!section_label(section).is_empty(), "{}", g.0);
        }
    }
}

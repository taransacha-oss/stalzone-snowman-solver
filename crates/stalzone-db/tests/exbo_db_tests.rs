use stalzone_db::*;
use std::path::PathBuf;
use std::sync::OnceLock;
use std::time::Instant;

fn snapshot_path(realm: Realm) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../data")
        .join(realm.file_name())
}

fn open(realm: Realm) -> DatabaseStore {
    let path = snapshot_path(realm);
    DatabaseStore::load_from_file(&path)
        .unwrap_or_else(|e| panic!("Failed to load {}: {e}", path.display()))
}

fn db() -> &'static DatabaseStore {
    static STORE: OnceLock<DatabaseStore> = OnceLock::new();
    STORE.get_or_init(|| open(Realm::Ru))
}

fn global_db() -> &'static DatabaseStore {
    static STORE: OnceLock<DatabaseStore> = OnceLock::new();
    STORE.get_or_init(|| open(Realm::Global))
}

// ---------------------------------------------------------------------------
// 1. Snapshot Integrity & Performance Tests
// ---------------------------------------------------------------------------

#[test]
fn test_snapshot_exists_size_and_load_speed() {
    let path = snapshot_path(Realm::Ru);
    let size_bytes = std::fs::metadata(&path).unwrap().len();
    assert!(
        size_bytes > 100_000 && size_bytes < 10 * 1024 * 1024,
        "Unexpected snapshot size: {size_bytes} bytes"
    );

    // Warm OS page cache & allocator once, then measure best of 3 loads
    let _ = DatabaseStore::load_from_file(&path).unwrap();
    let mut best_deser = f64::INFINITY;
    let mut best_total = f64::INFINITY;
    let mut loaded_opt = None;
    for _ in 0..3 {
        let t0 = Instant::now();
        let raw_db = read_snapshot(&path).unwrap();
        let t_deser = t0.elapsed().as_secs_f64() * 1000.0;
        let loaded = DatabaseStore::from_database(raw_db);
        let t_tot = t0.elapsed().as_secs_f64() * 1000.0;
        best_deser = best_deser.min(t_deser);
        best_total = best_total.min(t_tot);
        loaded_opt = Some(loaded);
    }
    let loaded = loaded_opt.unwrap();
    println!(
        "Snapshot metrics: size={} bytes ({:.2} MiB), deserialize={:.2} ms, total_load+index={:.2} ms, items={}",
        size_bytes,
        size_bytes as f64 / (1024.0 * 1024.0),
        best_deser,
        best_total,
        loaded.meta().item_count
    );

    let m = loaded.meta();
    assert!(m.item_count >= 2000, "Expected >2000 items, got {}", m.item_count);
    assert_eq!(m.barter_settlement_count, 14, "Expected 14 barter settlements");
    assert!(m.barter_recipe_count > 1000);
    assert!(m.hideout_recipe_count > 100);
    assert!(m.weapon_count > 250);
    assert!(m.armor_count > 100);
    assert!(m.artefact_count > 80);
    assert!(m.container_count >= 50);
    assert!(m.attachment_count > 200);
    assert!(m.bullet_count > 100);

    // Keep assertion CI-safe under VM load while reporting exact load time
    let budget_ms = if cfg!(debug_assertions) { 500.0 } else { 150.0 };
    assert!(
        best_total < budget_ms,
        "Snapshot load took {best_total:.2} ms (budget {budget_ms:.1} ms)"
    );
}

#[test]
fn test_weapon_and_armor_upgrade_variants_parsed_accurately() {
    let store = db();

    let rifle = store.get_item("0r2g1").expect("9A-91 weapon 0r2g1 must exist");
    let w = rifle.weapon.as_ref().expect("weapon data");
    assert!(w.start_damage > 20.0);
    assert!(
        w.upgrade_start_damage[15] > w.upgrade_start_damage[0],
        "+15 weapon damage must exceed +0 damage"
    );
    assert!(w.upgrade_end_damage[15] > w.upgrade_end_damage[0]);

    let armor = store.get_item("0rn7d").expect("Vanguard armor 0rn7d must exist");
    let a = armor.armor.as_ref().expect("armor data");
    assert!(a.bullet_resistance > 200.0);
    assert!(
        a.upgrade_bullet_resistance[15] > a.upgrade_bullet_resistance[0] + 50.0,
        "Armor +15 total bullet resistance ({}) must exceed +0 ({}) by >50 (not gold delta!)",
        a.upgrade_bullet_resistance[15],
        a.upgrade_bullet_resistance[0]
    );
}

#[test]
fn test_both_realms_have_their_own_items() {
    let (ru, global) = (db(), global_db());
    assert_eq!(ru.meta().realm, Realm::Ru);
    assert_eq!(global.meta().realm, Realm::Global);
    // The modified Colt Walker exists only outside the Russian servers.
    assert!(ru.get_item("5lndo").is_none());
    assert!(global.get_item("5lndo").is_some());
    let only_ru = ru
        .database()
        .items
        .iter()
        .filter(|i| global.get_item(&i.id).is_none())
        .count();
    assert!(only_ru > 10, "expected Russian-only items, got {only_ru}");
}

#[test]
fn test_catalog_sorts_every_item_into_a_named_group() {
    let sections = catalog(db());
    assert_eq!(sections[0].id, "@weapon");
    let total: usize = sections.iter().map(|s| s.count).sum();
    assert_eq!(total, db().meta().item_count);
    for section in &sections {
        for group in std::iter::once(section).chain(&section.groups) {
            assert!(!group.label.is_empty() && group.label != group.id, "{}", group.id);
            assert!(!db().search_items("", Some(&group.id), None, 5).is_empty(), "{}", group.id);
        }
    }
    let other = sections.iter().find(|s| s.id == "@other").map_or(0, |s| s.count);
    assert!(other * 20 < total, "too many unsorted items: {other} of {total}");
    // Plates are in the armor section, but not among suits that a build can use.
    let suits = db().search_items("", Some("armor"), None, 500);
    assert!(suits.iter().all(|h| h.top_category == "armor"));
}

#[test]
fn test_level_stats_follow_the_game_tables() {
    let store = db();
    let damage = |id: &str, level: usize| {
        let item = store.get_item(id).unwrap();
        let key = "core.tooltip.stat_name.damage_type.direct";
        item.level_stats.iter().find(|s| s.key == key).unwrap().max[level]
    };
    assert!((damage("0r2g1", 15) / damage("0r2g1", 0) - 1.25).abs() < 0.001);

    // The formula for artefacts gives the same numbers as the tables EXBO publishes.
    let mut checked = 0;
    for item in store.database().items.iter().filter(|i| i.is_artefact()) {
        for stat in item.range_stats.iter().filter(|s| s.tone != Tone::Neutral) {
            for level in [0u8, 7, 15] {
                let table = item.level_stats.iter().find(|s| s.key == stat.key);
                let (min, max) = match table {
                    Some(t) => (t.min[level as usize], t.max[level as usize]),
                    None => (stat.min, stat.max),
                };
                let best = if min.abs() > max.abs() { min } else { max };
                let ours = interpolate_artefact_stat(stat, 100.0, level);
                assert!(
                    (ours - best).abs() <= best.abs() * 0.002 + 1e-3,
                    "{} {} +{level}: {ours} instead of {best}",
                    item.name,
                    stat.name
                );
                checked += 1;
            }
        }
    }
    assert!(checked > 600, "only {checked} values checked");
}

#[test]
fn test_item_card_follows_level_and_quality() {
    let store = db();
    let value = |id: &str, key: &str, level, quality| {
        let item = store.get_item(id).unwrap();
        let line = stats_at(item, level, quality).into_iter().find(|s| s.key == key);
        line.map(|l| (l.value, l.changed)).unwrap()
    };
    // 5rg1 = "Проклятая роза": its bullet resistance grows with quality, its radiation does not.
    let resistance = "stalker.artefact_properties.factor.bullet_dmg_factor";
    let (plain, changed) = value("5rg1", resistance, 0, 100.0);
    assert!(plain.starts_with('+') && !plain.contains(';') && !changed, "{plain}");
    let (best, changed) = value("5rg1", resistance, 15, 175.0);
    assert!(changed && best != plain);
    let radiation = "stalker.artefact_properties.factor.radiation_accumulation";
    assert_eq!(value("5rg1", radiation, 15, 175.0), value("5rg1", radiation, 0, 100.0));

    let damage = "core.tooltip.stat_name.damage_type.direct";
    assert!(!value("0r2g1", damage, 0, 100.0).1 && value("0r2g1", damage, 15, 100.0).1);
    let ammo = store.get_item("okp24").unwrap();
    assert!(!is_upgradable(ammo) && is_upgradable(store.get_item("5rg1").unwrap()));
}

#[test]
fn test_item_sources_come_from_recipes() {
    let store = db();
    // 9A-91 style goods have a barter deal, ammo is crafted on the workbench.
    let deal = &store.database().barter_settlements[0].recipes[0].item_id;
    let bought = item_sources(store, deal);
    assert!(!bought.barter.is_empty() && !bought.barter[0].places.is_empty());
    let ammo = item_sources(store, "okp24");
    assert_eq!(ammo.crafts[0].bench, "Верстак");
    assert!(!ammo.crafts[0].ingredients.is_empty());
    let material = &ammo.crafts[0].ingredients[0].item_id;
    assert!(item_sources(store, material).craft_uses.contains(&"okp24".to_string()));
}

#[test]
fn test_texts_follow_language_settings() {
    let path = snapshot_path(Realm::Global);
    let load = |labels, english_names| {
        DatabaseStore::load_localized(&path, TextPrefs { labels, english_names }).unwrap()
    };
    let weapon = |s: &DatabaseStore| s.get_item("0r2g1").unwrap().clone();
    let stat = |i: &ItemRecord| {
        let key = "weapon.tooltip.weapon.info.rate_of_fire";
        let s = i.numeric_stats.iter().find(|s| s.key == key).unwrap();
        (s.name.clone(), s.formatted.clone())
    };
    let en = weapon(&load(app_i18n::Lang::En, true));
    assert_eq!(stat(&en).0, "Rate of fire");
    assert!(stat(&en).1.ends_with("shots/min"));
    let uk = weapon(&load(app_i18n::Lang::Uk, true));
    assert_eq!(stat(&uk).0, "Скорострільність");
    assert_eq!(uk.name, en.name);

    // Every label the app can show has a Ukrainian text.
    let ru = load(app_i18n::Lang::Ru, false);
    let mut missing = std::collections::BTreeSet::new();
    for item in &ru.database().items {
        let names = item
            .numeric_stats
            .iter()
            .map(|s| &s.name)
            .chain(item.range_stats.iter().map(|s| &s.name))
            .chain(item.key_values.iter().map(|s| &s.name));
        missing.extend(names.filter(|n| !n.is_empty() && !has_uk_label(n)).cloned());
    }
    assert!(missing.is_empty(), "no Ukrainian text for {missing:?}");
}

// ---------------------------------------------------------------------------
// 2. Instant Fuzzy Search Tests
// ---------------------------------------------------------------------------

#[test]
fn test_search_speed_sub_millisecond() {
    let store = db();
    // Warm up
    let _ = store.search_items("авангард", None, None, 20);

    let queries = ["авангард", "осколок", "ак-15", "берлога", "5.45", "призма", "0r2g1", "scar"];
    let t0 = Instant::now();
    let rounds = 20;
    for _ in 0..rounds {
        for q in &queries {
            let hits = store.search_items(q, None, None, 25);
            assert!(!hits.is_empty(), "Expected hits for query {q}");
        }
    }
    let avg_ms = t0.elapsed().as_secs_f64() * 1000.0 / (rounds * queries.len()) as f64;
    println!("Search speed: avg={avg_ms:.3} ms/query across {} items", store.meta().item_count);
    let budget_ms = if cfg!(debug_assertions) { 15.0 } else { 1.0 };
    assert!(
        avg_ms < budget_ms,
        "Average search took {avg_ms:.3} ms (budget {budget_ms:.1} ms)"
    );
}

#[test]
fn test_search_yo_normalization_and_case_insensitivity() {
    assert_eq!(normalize_text("«Ёжик»"), normalize_text("ежик"));
    assert_eq!(normalize_text("Бронекостюм «Авангард»"), "бронекостюм авангард");

    let store = db();
    let a = store.search_items("АВАНГАРД", None, None, 5);
    let b = store.search_items("авангард", None, None, 5);
    assert!(!a.is_empty());
    assert_eq!(a[0].id, b[0].id);
}

#[test]
fn test_search_exact_id_and_english_name() {
    let store = db();
    let by_id = store.search_items("0r2g1", None, None, 5);
    assert_eq!(by_id[0].id, "0r2g1");

    let by_alt = store.search_items("Vanguard", Some("armor"), None, 10);
    assert!(by_alt.iter().any(|h| h.id == "0rn7d"));
}

#[test]
fn test_search_category_and_rank_filters() {
    let store = db();
    let master_weapons = store.search_items("", Some("weapon"), Some("RANK_MASTER"), 50);
    assert!(!master_weapons.is_empty());
    for hit in &master_weapons {
        assert_eq!(hit.top_category, "weapon");
        assert_eq!(hit.rank, "RANK_MASTER");
    }

    let subcat = store.search_items("", Some("armor/combat"), None, 50);
    assert!(!subcat.is_empty());
    for hit in &subcat {
        assert_eq!(hit.category, "armor/combat");
    }
}

// ---------------------------------------------------------------------------
// 3. Artifact Builds Calculator & Compare Tests
// ---------------------------------------------------------------------------

#[test]
fn test_build_armor_upgrade_increases_ehp() {
    let store = db();
    let b0 = calc_build(
        store,
        &BuildInput {
            armor_id: Some("0rn7d".into()),
            armor_upgrade: 0,
            ..Default::default()
        },
    )
    .unwrap();
    let b15 = calc_build(
        store,
        &BuildInput {
            armor_id: Some("0rn7d".into()),
            armor_upgrade: 15,
            ..Default::default()
        },
    )
    .unwrap();

    assert!(b15.totals.bullet_resistance > b0.totals.bullet_resistance);
    assert!(b15.totals.effective_hp > b0.totals.effective_hp);
    assert!((b0.totals.effective_hp - 100.0 * (100.0 + b0.totals.bullet_resistance) / 100.0).abs() < 0.01);
}

fn range_stat(min: f32, max: f32, tone: Tone) -> RangeStat {
    RangeStat {
        key: "stalker.artefact_properties.factor.health_bonus".into(),
        name: String::new(),
        name_alt: String::new(),
        min,
        max,
        formatted: String::new(),
        formatted_alt: String::new(),
        tone,
    }
}

#[test]
fn test_artefact_benefits_grow_with_quality_and_level() {
    let stat = range_stat(1.615, 1.9, Tone::Good);
    let at = |quality, level| interpolate_artefact_stat(&stat, quality, level);
    assert!((at(85.0, 0) - 1.615).abs() < 1e-4);
    assert!((at(100.0, 0) - 1.9).abs() < 1e-4);
    assert!((at(150.0, 0) - 2.85).abs() < 1e-4);
    assert!((at(150.0, 15) - 2.85 * 1.30).abs() < 1e-4);
    // Unique artefacts go up to 190%; nothing in the game rolls above that or below 85%.
    assert!((at(190.0, 0) - 1.9 * 1.9).abs() < 1e-4);
    assert_eq!(at(190.0, 0), at(250.0, 0));
    assert_eq!(at(85.0, 0), at(0.0, 0));

    // A reduction is a benefit too: its best value is the lower end of the range.
    let cooling = range_stat(-81.6, -69.36, Tone::Good);
    assert!((interpolate_artefact_stat(&cooling, 100.0, 0) + 81.6).abs() < 1e-3);
}

#[test]
fn test_artefact_harm_stops_at_common_quality() {
    let radiation = range_stat(21.25, 25.0, Tone::Bad);
    assert!((interpolate_artefact_stat(&radiation, 85.0, 0) - 21.25).abs() < 1e-3);
    assert_eq!(interpolate_artefact_stat(&radiation, 100.0, 0), 25.0);
    assert_eq!(interpolate_artefact_stat(&radiation, 175.0, 15), 25.0);
}

#[test]
fn test_build_container_protection_and_overload_warning() {
    let store = db();
    // 5rwq = Осколок (gives +biological_accumulation ~42.5..50)
    // 9y4q = Кокон (3 slots, ~89.5% inner protection)
    let safe_or_low = calc_build(
        store,
        &BuildInput {
            armor_id: Some("0rn7d".into()),
            armor_upgrade: 10,
            container_id: Some("9y4q".into()),
            artefacts: vec![ArtefactSlotInput {
                item_id: "5rwq".into(),
                quality_pct: 100.0,
                upgrade: 15,
            }],
            base_hp: None,
        },
    )
    .unwrap();

    let bio = safe_or_low
        .contaminations
        .iter()
        .find(|c| c.key == "bio")
        .unwrap();
    assert!(bio.raw_positive > 40.0);
    assert!(
        bio.after_protection < bio.raw_positive * 0.25,
        "Container inner protection must sharply reduce bio accumulation"
    );
    assert!(safe_or_low.totals.health_bonus_pct > 0.0);

    // Overload: 4 artefacts in a 3-slot container with 0% protection (no container) triggers overload
    let overloaded = calc_build(
        store,
        &BuildInput {
            armor_id: None,
            armor_upgrade: 0,
            container_id: None,
            artefacts: vec![
                ArtefactSlotInput {
                    item_id: "5rwq".into(),
                    quality_pct: 120.0,
                    upgrade: 15,
                },
                ArtefactSlotInput {
                    item_id: "5rwq".into(),
                    quality_pct: 120.0,
                    upgrade: 15,
                },
            ],
            base_hp: None,
        },
    )
    .unwrap();
    assert!(!overloaded.is_safe);
    assert!(!overloaded.warnings.is_empty());
}

#[test]
fn test_build_slot_overflow_warning() {
    let store = db();
    // 9y4q has 3 slots
    let res = calc_build(
        store,
        &BuildInput {
            armor_id: None,
            armor_upgrade: 0,
            container_id: Some("9y4q".into()),
            artefacts: vec![
                ArtefactSlotInput { item_id: "5rwq".into(), quality_pct: 100.0, upgrade: 0 };
                4
            ],
            base_hp: None,
        },
    )
    .unwrap();
    assert!(res.warnings.iter().any(|w| w.contains("влезет")));
}

// ---------------------------------------------------------------------------
// 4. TTK / BTK Calculator Tests
// ---------------------------------------------------------------------------

#[test]
fn test_piecewise_damage_falloff_math() {
    assert!((piecewise_damage(0.0, 40.0, 20.0, 15.0, 55.0, 120.0) - 40.0).abs() < 1e-4);
    assert!((piecewise_damage(15.0, 40.0, 20.0, 15.0, 55.0, 120.0) - 40.0).abs() < 1e-4);
    assert!((piecewise_damage(35.0, 40.0, 20.0, 15.0, 55.0, 120.0) - 30.0).abs() < 1e-4);
    assert!((piecewise_damage(55.0, 40.0, 20.0, 15.0, 55.0, 120.0) - 20.0).abs() < 1e-4);
    assert!((piecewise_damage(120.0, 40.0, 20.0, 15.0, 55.0, 120.0) - 20.0).abs() < 1e-4);
    assert_eq!(piecewise_damage(125.0, 40.0, 20.0, 15.0, 55.0, 120.0), 0.0);
}

#[test]
fn test_ttk_upgrade_and_piercing_and_hitzones() {
    let store = db();
    let base_input = TtkInput {
        weapon_id: "0r2g1".into(),
        weapon_upgrade: 0,
        bullet_id: None,
        target_bullet_resistance: 250.0,
        target_armor_id: None,
        target_armor_upgrade: 0,
        target_vitality_pct: 10.0,
        target_base_hp: None,
        plate_id: None,
        custom_plate_armor: None,
        custom_plate_absorption: None,
        hit_zone: HitZone::Body,
        distance: 10.0,
        max_curve_distance: Some(100.0),
    };

    let r0 = calc_ttk(store, &base_input).unwrap();
    let r15 = calc_ttk(
        store,
        &TtkInput {
            weapon_upgrade: 15,
            ..base_input.clone()
        },
    )
    .unwrap();
    assert!(r15.at_distance.btk <= r0.at_distance.btk);
    assert!(r15.at_distance.ttk_ms < r0.at_distance.ttk_ms);
    assert_eq!(r0.curve.len(), 21); // 0..=100 step 5

    let head = calc_ttk(
        store,
        &TtkInput {
            hit_zone: HitZone::Head,
            ..base_input.clone()
        },
    )
    .unwrap();
    let limbs = calc_ttk(
        store,
        &TtkInput {
            hit_zone: HitZone::Limbs,
            ..base_input.clone()
        },
    )
    .unwrap();
    assert!(head.at_distance.ttk_ms < r0.at_distance.ttk_ms);
    assert!(limbs.at_distance.ttk_ms > r0.at_distance.ttk_ms);

    // AP bullet (vdjd = 5.45 СБП, piercing = 20%) lowers effective BR & TTK
    let ap = calc_ttk(
        store,
        &TtkInput {
            bullet_id: Some("vdjd".into()),
            ..base_input
        },
    )
    .unwrap();
    assert!(ap.effective_bullet_resistance < r0.effective_bullet_resistance);
    assert!(ap.at_distance.btk < r0.at_distance.btk);
}

#[test]
fn test_ttk_reload_and_armor_plate() {
    let store = db();
    // 0r2g1 has clip_size 20; against very tanky target + armor plate, BTK > 20 -> requires reload!
    let no_plate = calc_ttk(
        store,
        &TtkInput {
            weapon_id: "0r2g1".into(),
            weapon_upgrade: 0,
            bullet_id: None,
            target_bullet_resistance: 450.0,
            target_armor_id: None,
            target_armor_upgrade: 0,
            target_vitality_pct: 30.0,
            target_base_hp: None,
            plate_id: None,
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: HitZone::Body,
            distance: 65.0,
            max_curve_distance: Some(70.0),
        },
    )
    .unwrap();
    assert!(no_plate.at_distance.btk > no_plate.clip_size);
    assert!(no_plate.at_distance.reloads >= 1);

    let with_plate = calc_ttk(
        store,
        &TtkInput {
            weapon_id: "0r2g1".into(),
            weapon_upgrade: 0,
            bullet_id: None,
            target_bullet_resistance: 250.0,
            target_armor_id: None,
            target_armor_upgrade: 0,
            target_vitality_pct: 0.0,
            target_base_hp: None,
            plate_id: Some("0ngy".into()),
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: HitZone::Body,
            distance: 10.0,
            max_curve_distance: Some(50.0),
        },
    )
    .unwrap();
    let without_plate = calc_ttk(
        store,
        &TtkInput {
            weapon_id: "0r2g1".into(),
            weapon_upgrade: 0,
            bullet_id: None,
            target_bullet_resistance: 250.0,
            target_armor_id: None,
            target_armor_upgrade: 0,
            target_vitality_pct: 0.0,
            target_base_hp: None,
            plate_id: None,
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: HitZone::Body,
            distance: 10.0,
            max_curve_distance: Some(50.0),
        },
    )
    .unwrap();
    assert!(with_plate.plate_armor > 0.0);
    assert!(with_plate.at_distance.btk > without_plate.at_distance.btk);
}

#[test]
fn test_ttk_mixed_hit_zone() {
    let store = db();
    let res = calc_ttk(
        store,
        &TtkInput {
            weapon_id: "0r2g1".into(),
            weapon_upgrade: 5,
            bullet_id: None,
            target_bullet_resistance: 200.0,
            target_armor_id: None,
            target_armor_upgrade: 0,
            target_vitality_pct: 0.0,
            target_base_hp: None,
            plate_id: None,
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: HitZone::Mixed {
                head_ratio: 0.3,
                body_ratio: 0.5,
                limbs_ratio: 0.2,
            },
            distance: 20.0,
            max_curve_distance: Some(40.0),
        },
    )
    .unwrap();
    assert!(res.at_distance.btk > 0);
    assert!(res.at_distance.dps > 0.0);
}

// ---------------------------------------------------------------------------
// 5. Weapon Modules Calculator Tests
// ---------------------------------------------------------------------------

#[test]
fn test_compatible_attachments_and_stat_deltas() {
    let store = db();
    // Pick an assault rifle that has compatible attachments (e.g. AK/SCAR/FAL)
    let mut picked_weapon: Option<(String, Vec<CompatibleAttachment>)> = None;
    for item in &store.database().items {
        if item.category == "weapon/assault_rifle" {
            let atts = get_compatible_attachments(store, &item.id).unwrap();
            if atts.len() >= 5 {
                picked_weapon = Some((item.id.clone(), atts));
                break;
            }
        }
    }
    let (wid, atts) = picked_weapon.expect("Must find assault rifle with >=5 compatible attachments");

    // Pick first attachment that has a recoil or spread modifier
    let chosen_ids: Vec<String> = atts
        .iter()
        .filter(|a| !a.modifiers.is_empty())
        .take(2)
        .map(|a| a.id.clone())
        .collect();
    assert!(!chosen_ids.is_empty());

    let res = calc_modules(store, &wid, &chosen_ids).unwrap();
    assert_eq!(res.applied_attachments.len(), chosen_ids.len());
    let weight_stat = res.stats.iter().find(|s| s.key == "weight").unwrap();
    assert!(weight_stat.delta > 0.0, "Attachments must add weight");
}

#[test]
fn test_modules_unknown_weapon_errors() {
    let err = get_compatible_attachments(db(), "nonexistent_weapon_xyz");
    assert!(err.is_err());
}

// ---------------------------------------------------------------------------
// 6. Barter Tree & Hideout Tests
// ---------------------------------------------------------------------------

#[test]
fn test_barter_targets_and_recursive_owned_pruning() {
    let store = db();
    let targets = list_barter_targets(store, None, None);
    assert!(targets.len() > 500);

    // Find a multi-tier barter item whose offer 0 requires another craftable barter item
    let mut multi_tier: Option<(String, String, String)> = None; // (target_id, settlement_id, prereq_id)
    for t in &targets {
        if let Ok(res) = calc_barter_tree(
            store,
            &BarterTreeInput {
                target_item_id: t.item_id.clone(),
                settlement_id: Some(t.settlement_id.clone()),
                offer_index: 0,
                owned_item_ids: vec![],
                quantity: 1,
            },
        ) {
            if let Some(child) = res.tree.children.iter().find(|c| !c.is_leaf && !c.children.is_empty()) {
                multi_tier = Some((t.item_id.clone(), t.settlement_id.clone(), child.item_id.clone()));
                break;
            }
        }
    }

    let (target_id, settlement_id, prereq_id) =
        multi_tier.expect("Must find multi-tier barter recipe in EXBO DB");

    let full = calc_barter_tree(
        store,
        &BarterTreeInput {
            target_item_id: target_id.clone(),
            settlement_id: Some(settlement_id.clone()),
            offer_index: 0,
            owned_item_ids: vec![],
            quantity: 1,
        },
    )
    .unwrap();

    let pruned = calc_barter_tree(
        store,
        &BarterTreeInput {
            target_item_id: target_id,
            settlement_id: Some(settlement_id),
            offer_index: 0,
            owned_item_ids: vec![prereq_id.clone()],
            quantity: 1,
        },
    )
    .unwrap();

    let pruned_child = pruned
        .tree
        .children
        .iter()
        .find(|c| c.item_id == prereq_id)
        .unwrap();
    assert!(pruned_child.owned);
    assert!(pruned_child.children.is_empty());

    let full_total_items: u32 = full.shopping_list.iter().map(|e| e.amount).sum();
    let pruned_total_items: u32 = pruned.shopping_list.iter().map(|e| e.amount).sum();
    assert!(
        pruned_total_items < full_total_items || pruned.total_money < full.total_money,
        "Owned-item pruning must reduce required materials or currency"
    );
}

#[test]
fn test_hideout_recipes_and_material_scaling() {
    let store = db();
    let recipes = list_hideout_recipes(store, Some("workbench"), None, 20);
    assert!(!recipes.is_empty());

    let m1 = calc_hideout_materials(store, recipes[0].index, 1).unwrap();
    let m5 = calc_hideout_materials(store, recipes[0].index, 5).unwrap();
    assert!((m5.total_energy - m1.total_energy * 5.0).abs() < 1e-3);
    assert_eq!(m5.total_ingredients[0].amount, m1.total_ingredients[0].amount * 5);
}

// ---------------------------------------------------------------------------
// 7. Upgrade Calculator Tests
// ---------------------------------------------------------------------------

#[test]
fn test_upgrade_gear_and_artefact_pity_math() {
    let gear = calc_upgrade(&UpgradeInput {
        kind: UpgradeKind::Gear,
        tier: UpgradeTier::Master,
        from_level: 0,
        to_level: 15,
        tool_price: 15_000.0,
        spare_part_price: 30_000.0,
        use_spare_parts: true,
    })
    .unwrap();
    assert_eq!(gear.steps.len(), 15);
    assert!(gear.expected_attempts > 15.0);
    assert!(gear.p50_attempts <= gear.p90_attempts);
    assert!(gear.p90_attempts <= gear.max_guaranteed_attempts);
    assert!(gear.expected_total_cost <= gear.p90_total_cost);
    assert!(gear.p90_total_cost <= gear.max_guaranteed_cost);

    let art = calc_upgrade(&UpgradeInput {
        kind: UpgradeKind::Artefact,
        tier: UpgradeTier::Veteran,
        from_level: 5,
        to_level: 15,
        tool_price: 10_000.0,
        spare_part_price: 5_000.0,
        use_spare_parts: true,
    })
    .unwrap();
    assert_eq!(art.steps.len(), 10);
    assert!(art.expected_attempts <= art.max_guaranteed_attempts as f64);

    assert!(calc_upgrade(&UpgradeInput {
        kind: UpgradeKind::Gear,
        tier: UpgradeTier::Master,
        from_level: 10,
        to_level: 10,
        tool_price: 1000.0,
        spare_part_price: 1000.0,
        use_spare_parts: false,
    })
    .is_err());
}

// ---------------------------------------------------------------------------
// 8. Utilities Tests (Sensitivity, PDA, BP, Arsenal, Donate, Tier Lists)
// ---------------------------------------------------------------------------

#[test]
fn test_sensitivity_bidirectional_identity_and_cm360() {
    let r1 = calc_sensitivity(&SensitivityInput {
        from_game: SensitivityGame::Stalzone,
        to_game: SensitivityGame::Cs2,
        sensitivity: 1.0,
        dpi: 800.0,
        target_dpi: None,
    })
    .unwrap();
    assert!((r1.cm_per_360 - r1.in_per_360 * 2.54).abs() < 1e-9);
    assert_eq!(r1.all_games.len(), 6);

    let r2 = calc_sensitivity(&SensitivityInput {
        from_game: SensitivityGame::Cs2,
        to_game: SensitivityGame::Valorant,
        sensitivity: r1.converted_sensitivity,
        dpi: 800.0,
        target_dpi: Some(1600.0),
    })
    .unwrap();

    let back = calc_sensitivity(&SensitivityInput {
        from_game: SensitivityGame::Valorant,
        to_game: SensitivityGame::Stalzone,
        sensitivity: r2.converted_sensitivity,
        dpi: 1600.0,
        target_dpi: Some(800.0),
    })
    .unwrap();
    assert!((back.converted_sensitivity - 1.0).abs() < 1e-9);
    assert!((back.cm_per_360 - r1.cm_per_360).abs() < 1e-9);
}

#[test]
fn test_sensitivity_invalid_inputs_rejected() {
    assert!(calc_sensitivity(&SensitivityInput {
        from_game: SensitivityGame::Cs2,
        to_game: SensitivityGame::Stalzone,
        sensitivity: 0.0,
        dpi: 800.0,
        target_dpi: None,
    })
    .is_err());
}

#[test]
fn test_pda_text_formatter_tags_and_gradient() {
    let parsed = format_pda_text(&PdaFormatInput {
        text: "Привет <color=#F5B942>Сталкер</color> <#4D88C4>Зоны</color>!".into(),
        default_color_hex: None,
        gradient: None,
    });
    assert_eq!(parsed.plain_text, "Привет Сталкер Зоны!");
    assert_eq!(parsed.segments.len(), 5);
    assert_eq!(parsed.segments[1].color_hex, "#F5B942");
    assert_eq!(parsed.segments[3].color_hex, "#4D88C4");
    assert!(!parsed.presets.is_empty());

    let grad = format_pda_text(&PdaFormatInput {
        text: "ЗОНА".into(),
        default_color_hex: None,
        gradient: Some(["#FF0000".into(), "#0000FF".into()]),
    });
    assert_eq!(grad.segments.len(), 4);
    assert_eq!(grad.segments[0].color_hex, "#FF0000");
    assert_eq!(grad.segments[3].color_hex, "#0000FF");
    assert!(grad.raw_pda_text.contains("<color=#FF0000>З</color>"));
}

#[test]
fn test_battlepass_calculator() {
    let free_ok = calc_battlepass(&BattlepassInput {
        current_level: 100,
        target_level: 200,
        current_points: 500,
        points_per_level: 1000,
        daily_points: 2000,
        weekly_points: 7000,
        days_remaining: 40,
        level_buyout_price_rub: 150.0,
    });
    assert!(free_ok.achievable_free);
    assert_eq!(free_ok.missing_levels, 0);
    assert_eq!(free_ok.buyout_cost_rub, 0.0);

    let deficit = calc_battlepass(&BattlepassInput {
        current_level: 10,
        target_level: 500,
        current_points: 0,
        points_per_level: 1000,
        daily_points: 1000,
        weekly_points: 3000,
        days_remaining: 10,
        level_buyout_price_rub: 100.0,
    });
    assert!(!deficit.achievable_free);
    assert!(deficit.missing_levels > 400);
    assert!(deficit.buyout_cost_rub > 40_000.0);
}

#[test]
fn test_arsenal_and_donate_calculators() {
    let ars = calc_arsenal(&ArsenalInput {
        current_reputation: 1000.0,
        target_reputation: 6000.0,
        items: vec![
            ArsenalItemInput { name: "Дорогой".into(), reputation_per_unit: 50.0, price_rub: 100_000.0 },
            ArsenalItemInput { name: "Выгодный".into(), reputation_per_unit: 100.0, price_rub: 80_000.0 },
        ],
    });
    assert_eq!(ars.best_item_name.as_deref(), Some("Выгодный"));
    assert_eq!(ars.ranked_items[0].units_needed, 50);

    let don = calc_donate(&DonateInput {
        budget_stalcoins: 2000.0,
        auction_tax_pct: 5.0,
        real_rub_per_100_sc: 100.0,
        lots: vec![
            DonateLotInput { name: "Лот A".into(), cost_stalcoins: 500.0, auction_price_rub: 1_000_000.0 },
            DonateLotInput { name: "Лот B".into(), cost_stalcoins: 500.0, auction_price_rub: 1_500_000.0 },
        ],
    });
    assert_eq!(don.best_lot_name.as_deref(), Some("Лот B"));
    assert!((don.ranked_lots[0].net_auction_rub - 1_425_000.0).abs() < 1.0);
    assert_eq!(don.ranked_lots[0].max_units_for_budget, 4);
}

#[test]
fn test_tier_lists_store_crud() {
    let tmp = std::env::temp_dir().join("stalzone_test_tier_lists.json");
    let _ = std::fs::remove_file(&tmp);

    let saved = save_tier_list(
        &tmp,
        TierList {
            id: "tl_1".into(),
            title: "Мета автоматы".into(),
            category: "weapon/assault_rifle".into(),
            rows: vec![TierRow {
                label: "S".into(),
                color: "#F5B942".into(),
                item_ids: vec!["0r2g1".into()],
            }],
            updated_at_unix: 0,
        },
    )
    .unwrap();
    assert_eq!(saved.len(), 1);
    assert_eq!(saved[0].rows[0].item_ids, vec!["0r2g1"]);

    let after = delete_tier_list(&tmp, "tl_1").unwrap();
    assert!(after.is_empty());
    let _ = std::fs::remove_file(&tmp);
}

// ---------------------------------------------------------------------------
// 9. EXBO Public API Graceful Fallback & Sync URL Tests
// ---------------------------------------------------------------------------

#[test]
fn test_exbo_api_needs_token_graceful_fallback() {
    match fetch_auction("ru", "0r2g1", "", 10) {
        AuctionResponse::NeedsApiToken { message } => assert!(!message.is_empty()),
        other => panic!("Expected NeedsApiToken, got {other:?}"),
    }
    match fetch_character("ru", "StalkerTest", "   ") {
        CharacterResponse::NeedsApiToken { message } => assert!(!message.is_empty()),
        other => panic!("Expected NeedsApiToken, got {other:?}"),
    }
}

#[test]
fn test_icon_url_builder() {
    assert_eq!(
        icon_url(Realm::Ru, "/icons/weapon/assault_rifle/0r2g1.png"),
        "https://raw.githubusercontent.com/EXBO-Studio/stalzone-database/main/ru/icons/weapon/assault_rifle/0r2g1.png"
    );
    assert_eq!(
        icon_url(Realm::Global, "icons/other/qyvk.png"),
        "https://raw.githubusercontent.com/EXBO-Studio/stalzone-database/main/global/icons/other/qyvk.png"
    );
    assert_eq!(icon_url(Realm::Ru, ""), "");
}

// ---------------------------------------------------------------------------
// 10. Edge-Case & Regression Tests (35+ total)
// ---------------------------------------------------------------------------

#[test]
fn test_snapshot_invalid_magic_rejected() {
    let err = read_snapshot_bytes(b"NOT_A_VALID_SNAPSHOT");
    assert!(err.is_err());
}

#[test]
fn test_container_passive_contamination_applied() {
    let store = db();
    // 0nok = Вязанка (passive frost accumulation = 20, frost_limit = 0)
    let res = calc_build(
        store,
        &BuildInput {
            container_id: Some("0nok".into()),
            ..Default::default()
        },
    )
    .unwrap();
    let frost = res.contaminations.iter().find(|c| c.key == "frost").unwrap();
    assert!(frost.after_protection >= 19.0, "Expected passive frost from 0nok");
    assert!(frost.overloaded);
}

#[test]
fn test_build_counter_artefact_reduces_contamination() {
    let store = db();
    // Find an artefact with negative radiation_accumulation (counter-art)
    let counter_art = store
        .database()
        .items
        .iter()
        .find(|it| {
            it.is_artefact()
                && it.range_stats.iter().any(|s| {
                    s.key == "stalker.artefact_properties.factor.radiation_accumulation"
                        && s.max < 0.0
                })
        })
        .expect("Must find counter-radiation artefact in EXBO DB");

    // Find a positive-radiation artefact
    let rad_art = store
        .database()
        .items
        .iter()
        .find(|it| {
            it.is_artefact()
                && it.range_stats.iter().any(|s| {
                    s.key == "stalker.artefact_properties.factor.radiation_accumulation"
                        && s.max > 0.0
                })
        })
        .expect("Must find positive-radiation artefact in EXBO DB");

    let without_counter = calc_build(
        store,
        &BuildInput {
            container_id: Some("9y4q".into()),
            artefacts: vec![ArtefactSlotInput {
                item_id: rad_art.id.clone(),
                quality_pct: 100.0,
                upgrade: 0,
            }],
            ..Default::default()
        },
    )
    .unwrap();

    let with_counter = calc_build(
        store,
        &BuildInput {
            container_id: Some("9y4q".into()),
            artefacts: vec![
                ArtefactSlotInput {
                    item_id: rad_art.id.clone(),
                    quality_pct: 100.0,
                    upgrade: 0,
                },
                ArtefactSlotInput {
                    item_id: counter_art.id.clone(),
                    quality_pct: 100.0,
                    upgrade: 0,
                },
            ],
            ..Default::default()
        },
    )
    .unwrap();

    let r0 = without_counter.contaminations.iter().find(|c| c.key == "radiation").unwrap();
    let r1 = with_counter.contaminations.iter().find(|c| c.key == "radiation").unwrap();
    assert!(r1.counter_reduction < 0.0);
    assert!(r1.net <= r0.net);
}

#[test]
fn test_search_empty_query_prioritizes_higher_ranks() {
    let store = db();
    let hits = store.search_items("", Some("weapon"), None, 10);
    assert_eq!(hits.len(), 10);
    assert!(
        hits[0].rank == "RANK_LEGEND" || hits[0].rank == "RANK_MASTER",
        "Expected top rank first, got {}",
        hits[0].rank
    );
}

#[test]
fn test_search_subsequence_fuzzy_matching() {
    let store = db();
    let hits = store.search_items("авнгрд", Some("armor"), None, 10);
    assert!(
        hits.iter().any(|h| h.id == "0rn7d"),
        "Fuzzy subsequence 'авнгрд' should find Авангард"
    );
}

#[test]
fn test_ttk_out_of_range_and_armor_id_lookup() {
    let store = db();
    let res = calc_ttk(
        store,
        &TtkInput {
            weapon_id: "0r2g1".into(),
            weapon_upgrade: 0,
            bullet_id: None,
            target_bullet_resistance: 0.0,
            target_armor_id: Some("0rn7d".into()),
            target_armor_upgrade: 15,
            target_vitality_pct: 0.0,
            target_base_hp: None,
            plate_id: None,
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: HitZone::Body,
            distance: 500.0,
            max_curve_distance: Some(50.0),
        },
    )
    .unwrap();
    assert!(res.target_bullet_resistance > 300.0);
    assert_eq!(res.at_distance.raw_damage, 0.0);
    assert_eq!(res.at_distance.btk, 0);
}

#[test]
fn test_barter_filter_by_settlement_and_query() {
    let store = db();
    let bar_items = list_barter_targets(store, Some("settlement_0"), None);
    assert!(!bar_items.is_empty());
    assert!(bar_items.iter().all(|b| b.settlement_id == "settlement_0"));

    let filtered = list_barter_targets(store, None, Some("АК"));
    assert!(!filtered.is_empty());
}

#[test]
fn test_hideout_query_filter() {
    let store = db();
    let ammo = list_hideout_recipes(store, None, Some("Боеприпасы"), 10);
    assert!(!ammo.is_empty());
}

#[test]
fn test_upgrade_without_spare_parts() {
    let no_spares = calc_upgrade(&UpgradeInput {
        kind: UpgradeKind::Gear,
        tier: UpgradeTier::Stalker,
        from_level: 4,
        to_level: 10,
        tool_price: 5_000.0,
        spare_part_price: 20_000.0,
        use_spare_parts: false,
    })
    .unwrap();
    assert_eq!(no_spares.expected_spares, 0.0);
    assert!(no_spares.expected_attempts > 6.0);
}

#[test]
fn test_pda_nested_color_tags_and_named_colors() {
    let res = format_pda_text(&PdaFormatInput {
        text: "<color=red>A<color=gold>B</color>C</color>".into(),
        default_color_hex: Some("#FFFFFF".into()),
        gradient: None,
    });
    assert_eq!(res.plain_text, "ABC");
    assert_eq!(res.segments.len(), 3);
    assert_eq!(res.segments[0].color_hex, "#E04F5F");
    assert_eq!(res.segments[1].color_hex, "#F5B942");
    assert_eq!(res.segments[2].color_hex, "#E04F5F");
}

#[test]
fn test_barter_unknown_item_returns_error() {
    let err = calc_barter_tree(
        db(),
        &BarterTreeInput {
            target_item_id: "does_not_exist_999".into(),
            ..Default::default()
        },
    );
    assert!(err.is_err());
}

#[test]
fn test_ttk_non_weapon_returns_error() {
    let err = calc_ttk(
        db(),
        &TtkInput {
            weapon_id: "0rn7d".into(),
            weapon_upgrade: 0,
            bullet_id: None,
            target_bullet_resistance: 100.0,
            target_armor_id: None,
            target_armor_upgrade: 0,
            target_vitality_pct: 0.0,
            target_base_hp: None,
            plate_id: None,
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: HitZone::Body,
            distance: 10.0,
            max_curve_distance: None,
        },
    );
    assert!(err.is_err());
}


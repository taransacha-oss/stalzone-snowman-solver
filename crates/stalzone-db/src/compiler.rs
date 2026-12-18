use crate::schema::*;
use crate::{DbError, Result};
use flate2::read::GzDecoder;
use serde_json::Value;
use std::collections::{BTreeMap, HashMap};
use std::fs::File;
use std::io::{BufWriter, Read, Write};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};
use tar::Archive;

/// Snapshot file magic header to validate binary format & schema version.
const SNAPSHOT_MAGIC: &[u8; 8] = b"SZDB0001";

#[derive(Debug, Default)]
struct RawVariant {
    weapon_start_damage: Option<f32>,
    weapon_end_damage: Option<f32>,
    armor_bullet_resistance: Option<f32>,
}

/// Compile an `ExboDatabase` directly from an official EXBO `.tar.gz` stream.
pub fn compile_from_tar_gz<R: Read>(reader: R, commit_sha: String) -> Result<ExboDatabase> {
    let gz = GzDecoder::new(reader);
    let mut archive = Archive::new(gz);

    let mut listing_bytes: Option<Vec<u8>> = None;
    let mut barter_bytes: Option<Vec<u8>> = None;
    let mut hideout_bytes: Option<Vec<u8>> = None;
    let mut stats_bytes: Option<Vec<u8>> = None;
    let mut item_files: HashMap<String, Vec<u8>> = HashMap::new();
    let mut variants: HashMap<String, HashMap<u8, RawVariant>> = HashMap::new();

    for entry_res in archive.entries()? {
        let mut entry = entry_res?;
        if !entry.header().entry_type().is_file() {
            continue;
        }
        let path_cow = entry.path()?;
        let path_str = path_cow.to_string_lossy().replace('\\', "/");

        // Strip top-level tarball prefix (e.g. "stalzone-database-main/")
        let rel = match path_str.find("/ru/") {
            Some(idx) => &path_str[idx + 1..], // "ru/..."
            None => continue,
        };

        if !rel.ends_with(".json") {
            continue;
        }

        if rel == "ru/listing.json" {
            let mut buf = Vec::new();
            entry.read_to_end(&mut buf)?;
            listing_bytes = Some(buf);
        } else if rel == "ru/barter_recipes.json" {
            let mut buf = Vec::new();
            entry.read_to_end(&mut buf)?;
            barter_bytes = Some(buf);
        } else if rel == "ru/hideout_recipes.json" {
            let mut buf = Vec::new();
            entry.read_to_end(&mut buf)?;
            hideout_bytes = Some(buf);
        } else if rel == "ru/stats.json" {
            let mut buf = Vec::new();
            entry.read_to_end(&mut buf)?;
            stats_bytes = Some(buf);
        } else if let Some(after_ru) = rel.strip_prefix("ru") {
            // e.g. "/items/weapon/assault_rifle/0r2g1.json" or "/items/.../_variants/0r2g1/15.json"
            if let Some(var_idx) = after_ru.find("/_variants/") {
                let tail = &after_ru[var_idx + "/_variants/".len()..];
                let mut parts = tail.split('/');
                if let (Some(item_id), Some(lvl_file)) = (parts.next(), parts.next()) {
                    if let Some(lvl_str) = lvl_file.strip_suffix(".json") {
                        if let Ok(lvl) = lvl_str.parse::<u8>() {
                            if (1..=15).contains(&lvl) {
                                let mut buf = Vec::new();
                                entry.read_to_end(&mut buf)?;
                                if let Ok(val) = serde_json::from_slice::<Value>(&buf) {
                                    let rv = extract_variant_stats(&val);
                                    variants
                                        .entry(item_id.to_string())
                                        .or_default()
                                        .insert(lvl, rv);
                                }
                            }
                        }
                    }
                }
            } else if after_ru.starts_with("/items/") {
                let mut buf = Vec::new();
                entry.read_to_end(&mut buf)?;
                item_files.insert(after_ru.to_string(), buf);
            }
        }
    }

    let listing_raw = listing_bytes.ok_or_else(|| {
        DbError::Parse("Missing ru/listing.json in EXBO database tarball".into())
    })?;
    let listing: Vec<Value> = serde_json::from_slice(&listing_raw)?;

    let mut items = Vec::with_capacity(listing.len());
    let mut seen_ids: HashMap<String, usize> = HashMap::with_capacity(listing.len());

    for entry in &listing {
        let data_path = entry
            .get("data")
            .and_then(|v| v.as_str())
            .unwrap_or_default();
        let icon_path = entry
            .get("icon")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();

        if let Some(raw_bytes) = item_files.get(data_path) {
            if let Ok(item_val) = serde_json::from_slice::<Value>(raw_bytes) {
                let mut rec = parse_item_record(&item_val, icon_path, entry);
                if let Some(var_map) = variants.get(&rec.id) {
                    apply_variants(&mut rec, var_map);
                }
                if !rec.id.is_empty() && !seen_ids.contains_key(&rec.id) {
                    seen_ids.insert(rec.id.clone(), items.len());
                    items.push(rec);
                }
            }
        }
    }

    // Also include any item JSON present under ru/items/ that wasn't in listing.json
    // (for example, barter/hideout prerequisite materials or quest items).
    let mut extra_paths: Vec<&String> = item_files.keys().collect();
    extra_paths.sort();
    for data_path in extra_paths {
        if let Some(raw_bytes) = item_files.get(data_path) {
            if let Ok(item_val) = serde_json::from_slice::<Value>(raw_bytes) {
                let id = item_val
                    .get("id")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default();
                if id.is_empty() || seen_ids.contains_key(id) {
                    continue;
                }
                let icon_path = data_path
                    .replacen("/items/", "/icons/", 1)
                    .replacen(".json", ".png", 1);
                let mut rec = parse_item_record(&item_val, icon_path, &Value::Null);
                if let Some(var_map) = variants.get(&rec.id) {
                    apply_variants(&mut rec, var_map);
                }
                seen_ids.insert(rec.id.clone(), items.len());
                items.push(rec);
            }
        }
    }

    // Sort items deterministically by rank priority then Russian name then ID
    items.sort_by(|a, b| a.name_ru.cmp(&b.name_ru).then_with(|| a.id.cmp(&b.id)));

    let barter_settlements = if let Some(raw) = barter_bytes {
        parse_barter_settlements(&raw)?
    } else {
        Vec::new()
    };

    let (hideout_perks, hideout_recipes) = if let Some(raw) = hideout_bytes {
        parse_hideout(&raw)?
    } else {
        (Vec::new(), Vec::new())
    };

    let profile_stats = if let Some(raw) = stats_bytes {
        parse_profile_stats(&raw)?
    } else {
        Vec::new()
    };

    let built_at_unix = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);

    let weapon_count = items.iter().filter(|i| i.weapon.is_some()).count();
    let armor_count = items.iter().filter(|i| i.armor.is_some()).count();
    let artefact_count = items.iter().filter(|i| i.artefact.is_some()).count();
    let container_count = items.iter().filter(|i| i.container.is_some()).count();
    let attachment_count = items.iter().filter(|i| i.attachment.is_some()).count();
    let bullet_count = items.iter().filter(|i| i.bullet.is_some()).count();
    let barter_recipe_count = barter_settlements.iter().map(|s| s.recipes.len()).sum();

    let meta = DbMeta {
        schema_version: DB_SCHEMA_VERSION,
        source_repo: format!("{EXBO_REPO_OWNER}/{EXBO_REPO_NAME}"),
        commit_sha,
        built_at_unix,
        item_count: items.len(),
        weapon_count,
        armor_count,
        artefact_count,
        container_count,
        attachment_count,
        bullet_count,
        barter_settlement_count: barter_settlements.len(),
        barter_recipe_count,
        hideout_recipe_count: hideout_recipes.len(),
    };

    Ok(ExboDatabase {
        meta,
        items,
        barter_settlements,
        hideout_perks,
        hideout_recipes,
        profile_stats,
    })
}

/// Write an `ExboDatabase` to a zstd-compressed bincode snapshot atomically.
pub fn write_snapshot<P: AsRef<Path>>(db: &ExboDatabase, path: P, zstd_level: i32) -> Result<u64> {
    let path = path.as_ref();
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)?;
        }
    }
    let raw = bincode::serialize(db)?;
    let raw_len = raw.len() as u32;
    let compressed = zstd::bulk::compress(&raw, zstd_level)?;
    let tmp_path = path.with_extension("zst.tmp");
    {
        let file = File::create(&tmp_path)?;
        let mut writer = BufWriter::new(file);
        writer.write_all(SNAPSHOT_MAGIC)?;
        writer.write_all(&raw_len.to_le_bytes())?;
        writer.write_all(&compressed)?;
        writer.flush()?;
        writer.get_ref().sync_all()?;
    }
    if path.exists() {
        std::fs::remove_file(path)?;
    }
    std::fs::rename(&tmp_path, path)?;
    Ok(std::fs::metadata(path)?.len())
}

/// Read an `ExboDatabase` from a zstd-compressed bincode snapshot file.
pub fn read_snapshot<P: AsRef<Path>>(path: P) -> Result<ExboDatabase> {
    let bytes = std::fs::read(path)?;
    read_snapshot_bytes(&bytes)
}

/// Read an `ExboDatabase` from an in-memory byte slice.
pub fn read_snapshot_bytes(bytes: &[u8]) -> Result<ExboDatabase> {
    if bytes.len() < 12 || &bytes[..8] != SNAPSHOT_MAGIC {
        return Err(DbError::InvalidSnapshot(
            "Snapshot magic header mismatch".into(),
        ));
    }
    let raw_len = u32::from_le_bytes([bytes[8], bytes[9], bytes[10], bytes[11]]) as usize;
    let decompressed = if raw_len > 0 && raw_len <= 128 * 1024 * 1024 {
        zstd::bulk::decompress(&bytes[12..], raw_len)?
    } else {
        zstd::stream::decode_all(&bytes[8..])?
    };
    let db: ExboDatabase = bincode::deserialize(&decompressed)?;
    if db.meta.schema_version != DB_SCHEMA_VERSION {
        return Err(DbError::InvalidSnapshot(format!(
            "Unsupported snapshot schema version {}",
            db.meta.schema_version
        )));
    }
    Ok(db)
}

fn extract_translation(val: &Value) -> (String, String, String) {
    let key = val
        .get("key")
        .and_then(|v| v.as_str())
        .unwrap_or_default()
        .to_string();
    if let Some(lines) = val.get("lines").and_then(|v| v.as_object()) {
        let ru = lines
            .get("ru")
            .and_then(|v| v.as_str())
            .or_else(|| lines.get("en").and_then(|v| v.as_str()))
            .unwrap_or_default()
            .to_string();
        let en = lines
            .get("en")
            .and_then(|v| v.as_str())
            .or_else(|| lines.get("ru").and_then(|v| v.as_str()))
            .unwrap_or_default()
            .to_string();
        (key, ru, en)
    } else if let Some(text) = val.get("text").and_then(|v| v.as_str()) {
        (key, text.to_string(), text.to_string())
    } else {
        (key, String::new(), String::new())
    }
}

fn formatted_ru(el: &Value) -> String {
    el.get("formatted")
        .and_then(|f| f.get("value"))
        .and_then(|v| v.get("ru").or_else(|| v.get("en")))
        .and_then(|v| v.as_str())
        .unwrap_or_default()
        .to_string()
}

fn rank_label_ru(rank: &str) -> String {
    match rank {
        "RANK_NEWBIE" => "Новичок",
        "RANK_STALKER" => "Сталкер",
        "RANK_VETERAN" => "Ветеран",
        "RANK_MASTER" => "Мастер",
        "RANK_LEGEND" => "Легенда",
        "QUEST_ITEM" => "Квестовый",
        _ => "Обычный",
    }
    .to_string()
}

fn extract_variant_stats(val: &Value) -> RawVariant {
    let mut rv = RawVariant::default();
    let Some(blocks) = val.get("infoBlocks").and_then(|v| v.as_array()) else {
        return rv;
    };
    for block in blocks {
        let btype = block.get("type").and_then(|v| v.as_str()).unwrap_or("");
        if btype == "damage" {
            rv.weapon_start_damage = block
                .get("startDamage")
                .and_then(|v| v.as_f64())
                .map(|v| v as f32);
            rv.weapon_end_damage = block
                .get("endDamage")
                .and_then(|v| v.as_f64())
                .map(|v| v as f32);
        } else if btype == "list" {
            if let Some(els) = block.get("elements").and_then(|v| v.as_array()) {
                for el in els {
                    if el.get("type").and_then(|v| v.as_str()) == Some("numeric") {
                        let key = el
                            .get("name")
                            .and_then(|n| n.get("key"))
                            .and_then(|k| k.as_str())
                            .unwrap_or("");
                        // CRITICAL: Take FIRST occurrence (total bullet resistance in block 4),
                        // NOT the second gold upgrade-delta occurrence in block 5!
                        if key == "stalker.artefact_properties.factor.bullet_dmg_factor"
                            && rv.armor_bullet_resistance.is_none()
                        {
                            rv.armor_bullet_resistance =
                                el.get("value").and_then(|v| v.as_f64()).map(|v| v as f32);
                        }
                    }
                }
            }
        }
    }
    rv
}

fn apply_variants(rec: &mut ItemRecord, var_map: &HashMap<u8, RawVariant>) {
    if let Some(ref mut w) = rec.weapon {
        w.upgrade_start_damage[0] = w.start_damage;
        w.upgrade_end_damage[0] = w.end_damage;
        for lvl in 1..=15usize {
            if let Some(rv) = var_map.get(&(lvl as u8)) {
                w.upgrade_start_damage[lvl] = rv.weapon_start_damage.unwrap_or(w.start_damage);
                w.upgrade_end_damage[lvl] = rv.weapon_end_damage.unwrap_or(w.end_damage);
            } else {
                w.upgrade_start_damage[lvl] = w.upgrade_start_damage[lvl - 1];
                w.upgrade_end_damage[lvl] = w.upgrade_end_damage[lvl - 1];
            }
        }
    }
    if let Some(ref mut a) = rec.armor {
        a.upgrade_bullet_resistance[0] = a.bullet_resistance;
        for lvl in 1..=15usize {
            if let Some(rv) = var_map.get(&(lvl as u8)) {
                a.upgrade_bullet_resistance[lvl] =
                    rv.armor_bullet_resistance.unwrap_or(a.bullet_resistance);
            } else {
                a.upgrade_bullet_resistance[lvl] = a.upgrade_bullet_resistance[lvl - 1];
            }
        }
    }
}

fn parse_item_record(val: &Value, icon_path: String, listing_entry: &Value) -> ItemRecord {
    let id = val
        .get("id")
        .and_then(|v| v.as_str())
        .unwrap_or_default()
        .to_string();
    let category = val
        .get("category")
        .and_then(|v| v.as_str())
        .unwrap_or("other")
        .to_string();
    let top_category = category.split('/').next().unwrap_or("other").to_string();

    let (name_key, name_ru, name_en) = val
        .get("name")
        .or_else(|| listing_entry.get("name"))
        .map(extract_translation)
        .unwrap_or_default();

    let rank = val
        .get("color")
        .or_else(|| listing_entry.get("color"))
        .and_then(|v| v.as_str())
        .unwrap_or("DEFAULT")
        .to_string();
    let rank_ru = rank_label_ru(&rank);

    let status = val
        .get("status")
        .or_else(|| listing_entry.get("status"))
        .and_then(|s| s.get("state"))
        .and_then(|v| v.as_str())
        .unwrap_or("NONE")
        .to_string();

    let mut weight = 0.0f32;
    let mut base_price = 0.0f32;
    let mut description_ru = String::new();
    let mut description_en = String::new();
    let mut key_values = Vec::new();
    let mut numeric_stats = Vec::new();
    let mut range_stats = Vec::new();

    let is_weapon = top_category == "weapon";
    let is_armor = top_category == "armor";
    let is_artefact = top_category == "artefact";
    let is_container = top_category == "containers" || top_category == "backpacks";
    let is_attachment = top_category == "attachment";
    let is_bullet = top_category == "bullet";

    let mut weapon = if is_weapon {
        Some(WeaponData::default())
    } else {
        None
    };
    let mut armor = if is_armor {
        Some(ArmorData::default())
    } else {
        None
    };
    let mut artefact = if is_artefact {
        Some(ArtefactData::default())
    } else {
        None
    };
    let mut container = if is_container {
        Some(ContainerData {
            is_backpack: top_category == "backpacks",
            effectiveness: 100.0,
            ..Default::default()
        })
    } else {
        None
    };
    let mut attachment = if is_attachment {
        Some(AttachmentData {
            slot_category: category
                .split('/')
                .nth(1)
                .unwrap_or("other")
                .to_string(),
            ..Default::default()
        })
    } else {
        None
    };
    let mut bullet = if is_bullet {
        Some(BulletData {
            pellets: 1,
            ..Default::default()
        })
    } else {
        None
    };
    let mut plate: Option<ArmorPlateData> = None;

    let mut seen_numeric_keys: HashMap<String, bool> = HashMap::new();
    let mut free_texts_ru: Vec<(String, String)> = Vec::new();

    if let Some(blocks) = val.get("infoBlocks").and_then(|v| v.as_array()) {
        for block in blocks {
            parse_info_block(
                block,
                &mut weight,
                &mut base_price,
                &mut key_values,
                &mut numeric_stats,
                &mut range_stats,
                &mut seen_numeric_keys,
                &mut free_texts_ru,
                &mut weapon,
                &mut armor,
                &mut artefact,
                &mut container,
                &mut attachment,
                &mut bullet,
                &mut plate,
            );
        }
    }

    // Assign description from the longest free text block (ignoring short container tags)
    if let Some((ru, en)) = free_texts_ru.iter().max_by_key(|(ru, _)| ru.len()) {
        description_ru = ru.clone();
        if description_ru.is_empty() {
            description_en = en.clone();
        }
    }
    if let Some(ref mut c) = container {
        if let Some((ru, _)) = free_texts_ru.first() {
            if ru.len() < 80 {
                c.size_class_ru = ru.clone();
            }
        }
    }
    if let Some(ref mut a) = armor {
        let short_texts: Vec<&String> = free_texts_ru
            .iter()
            .filter(|(ru, _)| ru.len() < 80)
            .map(|(ru, _)| ru)
            .collect();
        if let Some(t0) = short_texts.first() {
            a.compatible_containers_ru = (*t0).clone();
        }
        if let Some(t1) = short_texts.get(1) {
            a.compatible_backpacks_ru = (*t1).clone();
        }
        for lvl in 0..16 {
            a.upgrade_bullet_resistance[lvl] = a.bullet_resistance;
        }
    }
    if let Some(ref mut w) = weapon {
        if w.end_damage == 0.0 && w.start_damage > 0.0 {
            w.end_damage = w.start_damage;
        }
        for lvl in 0..16 {
            w.upgrade_start_damage[lvl] = w.start_damage;
            w.upgrade_end_damage[lvl] = w.end_damage;
        }
    }

    ItemRecord {
        id,
        category,
        top_category,
        name_key,
        name_ru,
        name_en,
        rank,
        rank_ru,
        status,
        icon_path,
        weight,
        base_price,
        description_ru,
        description_en,
        key_values,
        numeric_stats,
        range_stats,
        weapon,
        armor,
        artefact,
        container,
        attachment,
        bullet,
        plate,
    }
}

#[allow(clippy::too_many_arguments)]
fn parse_info_block(
    block: &Value,
    weight: &mut f32,
    base_price: &mut f32,
    key_values: &mut Vec<KeyValueStat>,
    numeric_stats: &mut Vec<NumericStat>,
    range_stats: &mut Vec<RangeStat>,
    seen_numeric_keys: &mut HashMap<String, bool>,
    free_texts_ru: &mut Vec<(String, String)>,
    weapon: &mut Option<WeaponData>,
    armor: &mut Option<ArmorData>,
    artefact: &mut Option<ArtefactData>,
    container: &mut Option<ContainerData>,
    attachment: &mut Option<AttachmentData>,
    bullet: &mut Option<BulletData>,
    plate: &mut Option<ArmorPlateData>,
) {
    let btype = block.get("type").and_then(|v| v.as_str()).unwrap_or("");
    match btype {
        "grouped" => {
            // Prefer detailed list (contains every compact stat plus falloff/multipliers)
            let sub_blocks = block
                .get("detailed")
                .and_then(|v| v.as_array())
                .filter(|a| !a.is_empty())
                .or_else(|| block.get("compact").and_then(|v| v.as_array()));
            if let Some(arr) = sub_blocks {
                for sub in arr {
                    parse_info_block(
                        sub,
                        weight,
                        base_price,
                        key_values,
                        numeric_stats,
                        range_stats,
                        seen_numeric_keys,
                        free_texts_ru,
                        weapon,
                        armor,
                        artefact,
                        container,
                        attachment,
                        bullet,
                        plate,
                    );
                }
            }
        }
        "damage" => {
            if let Some(ref mut w) = weapon {
                if let Some(v) = block.get("startDamage").and_then(|v| v.as_f64()) {
                    w.start_damage = v as f32;
                }
                if let Some(v) = block.get("endDamage").and_then(|v| v.as_f64()) {
                    w.end_damage = v as f32;
                }
                if let Some(v) = block.get("damageDecreaseStart").and_then(|v| v.as_f64()) {
                    w.damage_decrease_start = v as f32;
                }
                if let Some(v) = block.get("damageDecreaseEnd").and_then(|v| v.as_f64()) {
                    w.damage_decrease_end = v as f32;
                }
                if let Some(v) = block.get("maxDistance").and_then(|v| v.as_f64()) {
                    w.max_distance = v as f32;
                }
            }
        }
        "text" => {
            if let Some(txt) = block.get("text") {
                let (_, ru, en) = extract_translation(txt);
                let trimmed = ru.trim();
                if !trimmed.is_empty() {
                    free_texts_ru.push((trimmed.to_string(), en.trim().to_string()));
                }
            }
        }
        "list" => {
            let block_title_ru = block
                .get("title")
                .map(extract_translation)
                .map(|(_, ru, _)| ru)
                .unwrap_or_default();
            let Some(elements) = block.get("elements").and_then(|v| v.as_array()) else {
                return;
            };
            for el in elements {
                let etype = el.get("type").and_then(|v| v.as_str()).unwrap_or("");
                match etype {
                    "key-value" => {
                        let (k_key, k_ru, _) =
                            el.get("key").map(extract_translation).unwrap_or_default();
                        let (v_key, v_ru, _) =
                            el.get("value").map(extract_translation).unwrap_or_default();

                        if let Some(ref mut w) = weapon {
                            match k_key.as_str() {
                                "weapon.tooltip.weapon.info.weapon_type" => {
                                    w.weapon_type = v_ru.clone();
                                }
                                "weapon.tooltip.weapon.info.ammo_type" => {
                                    w.ammo_type_key = v_key.clone();
                                    w.ammo_type_ru = v_ru.clone();
                                }
                                "weapon.tooltip.weapon.info.silencer" => {
                                    w.silenced = v_key.ends_with(".yes");
                                }
                                _ => {}
                            }
                        }
                        if let Some(ref mut a) = armor {
                            if k_key == "stalker.tooltip.armor_artefact.stat_name.hitbox_size" {
                                a.hitbox_size = v_ru.clone();
                            }
                        }
                        if let Some(ref mut art) = artefact {
                            match k_key.as_str() {
                                "core.tooltip.info.category" => art.artefact_class_ru = v_ru.clone(),
                                "stalker.tooltip.artefact.info.freshness" => {
                                    art.freshness = v_ru.clone()
                                }
                                _ => {}
                            }
                        }
                        if let Some(ref mut att) = attachment {
                            if k_key == "core.tooltip.info.category" {
                                att.slot_name_ru = v_ru.clone();
                            }
                        }
                        if let Some(ref mut b) = bullet {
                            if k_key == "customitem.lore.command.info.usages_left" {
                                b.is_pouch = true;
                            }
                        }

                        if !matches!(
                            k_key.as_str(),
                            "core.tooltip.info.rank" | "core.tooltip.info.category"
                        ) {
                            key_values.push(KeyValueStat {
                                key: k_key,
                                name_ru: k_ru,
                                value_key: v_key,
                                value_ru: v_ru,
                            });
                        }
                    }
                    "numeric" => {
                        let (n_key, n_ru, _) =
                            el.get("name").map(extract_translation).unwrap_or_default();
                        let val_f = el.get("value").and_then(|v| v.as_f64()).unwrap_or(0.0) as f32;
                        let fmt = formatted_ru(el);

                        if n_key == "core.tooltip.info.weight" {
                            *weight = val_f;
                        } else if n_key == "core.tooltip.info.base_price" {
                            *base_price = val_f;
                        }

                        let first_time = !seen_numeric_keys.contains_key(&n_key);
                        seen_numeric_keys.insert(n_key.clone(), true);

                        if let Some(ref mut w) = weapon {
                            apply_weapon_numeric(w, &n_key, val_f);
                        }
                        if let Some(ref mut a) = armor {
                            if first_time {
                                apply_armor_numeric(a, &n_key, val_f);
                            }
                        }
                        if let Some(ref mut c) = container {
                            apply_container_numeric(c, &n_key, &n_ru, val_f, &fmt);
                        }
                        if let Some(ref mut att) = attachment {
                            apply_attachment_numeric(att, &n_key, &n_ru, val_f, &fmt);
                        }
                        if let Some(ref mut b) = bullet {
                            apply_bullet_numeric(b, &n_key, val_f);
                        }
                        if n_key.starts_with("stalker.tooltip.armor_plate.stat_name.") {
                            let p = plate.get_or_insert_with(ArmorPlateData::default);
                            match n_key.as_str() {
                                "stalker.tooltip.armor_plate.stat_name.armor" => p.armor = val_f,
                                "stalker.tooltip.armor_plate.stat_name.damage_absorption" => {
                                    p.damage_absorption = val_f
                                }
                                "stalker.tooltip.armor_plate.stat_name.durability" => {
                                    p.durability = val_f
                                }
                                _ => {}
                            }
                        }

                        if first_time
                            && !matches!(
                                n_key.as_str(),
                                "core.tooltip.info.weight"
                                    | "core.tooltip.info.durability"
                                    | "core.tooltip.info.max_durability"
                                    | "stalker.tooltip.artefact.info.durability"
                                    | "stalker.tooltip.artefact.info.max_durability"
                            )
                        {
                            numeric_stats.push(NumericStat {
                                key: n_key,
                                name_ru: n_ru,
                                value: val_f,
                                formatted_ru: fmt,
                            });
                        }
                    }
                    "range" => {
                        let (n_key, n_ru, _) =
                            el.get("name").map(extract_translation).unwrap_or_default();
                        let min_v = el.get("min").and_then(|v| v.as_f64()).unwrap_or(0.0) as f32;
                        let max_v = el.get("max").and_then(|v| v.as_f64()).unwrap_or(0.0) as f32;
                        let fmt = formatted_ru(el);

                        if let Some(ref mut w) = weapon {
                            if n_key == "weapon.tooltip.weapon.info.horizontal_recoil" {
                                w.horizontal_recoil_min = min_v;
                                w.horizontal_recoil_max = max_v;
                            }
                        }
                        let rs = RangeStat {
                            key: n_key,
                            name_ru: n_ru,
                            min: min_v,
                            max: max_v,
                            formatted_ru: fmt,
                        };
                        if let Some(ref mut art) = artefact {
                            art.stats.push(rs.clone());
                        }
                        range_stats.push(rs);
                    }
                    "threshold" => {
                        let (n_key, _, _) =
                            el.get("name").map(extract_translation).unwrap_or_default();
                        let limit = el.get("limit").and_then(|v| v.as_f64()).unwrap_or(0.0) as f32;
                        if let Some(ref mut c) = container {
                            match n_key.as_str() {
                                "stalker.artefact_properties.factor.radiation_accumulation" => {
                                    c.radiation_limit = limit.abs();
                                }
                                "stalker.artefact_properties.factor.biological_accumulation" => {
                                    c.bio_limit = limit.abs();
                                }
                                "stalker.artefact_properties.factor.psycho_accumulation" => {
                                    c.psy_limit = limit.abs();
                                }
                                "stalker.artefact_properties.factor.thermal_accumulation" => {
                                    c.thermal_limit = limit.abs();
                                }
                                "stalker.artefact_properties.factor.frost_accumulation" => {
                                    c.frost_limit = limit.abs();
                                }
                                _ => {}
                            }
                        }
                    }
                    "item" => {
                        let (i_key, i_ru, _) =
                            el.get("name").map(extract_translation).unwrap_or_default();
                        if let Some(ref mut att) = attachment {
                            // "Подходит для" compatibility list
                            if block_title_ru.is_empty()
                                || block_title_ru.contains("Подходит")
                                || block_title_ru.contains("Совместим")
                            {
                                if !i_key.is_empty() {
                                    att.compatible_weapon_keys.push(i_key);
                                } else if !i_ru.is_empty() {
                                    att.compatible_weapon_names_ru.push(i_ru);
                                }
                            }
                        }
                        if let Some(ref mut b) = bullet {
                            if block_title_ru.is_empty() {
                                b.is_pouch = true;
                            }
                        }
                    }
                    "text" => {
                        if let Some(txt) = el.get("text") {
                            let (t_key, t_ru, _) = extract_translation(txt);
                            if let Some(ref mut b) = bullet {
                                if t_key.starts_with("weapon.tooltip.bullet.bullet_type.") {
                                    b.bullet_type_ru = t_ru;
                                } else if t_key == "item.info.command_item.content" {
                                    b.is_pouch = true;
                                }
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
        _ => {}
    }
}

fn apply_weapon_numeric(w: &mut WeaponData, key: &str, v: f32) {
    match key {
        "core.tooltip.stat_name.damage_type.direct" => {
            if w.start_damage == 0.0 {
                w.start_damage = v;
            }
        }
        "weapon.tooltip.weapon.info.damage_distant" => {
            if w.end_damage == 0.0 {
                w.end_damage = v;
            }
        }
        "weapon.tooltip.weapon.info.distance" => w.max_distance = v,
        "weapon.tooltip.weapon.info.damage_decrease_start" => w.damage_decrease_start = v,
        "weapon.tooltip.weapon.info.damage_decrease_end" => w.damage_decrease_end = v,
        "weapon.tooltip.weapon.info.rate_of_fire" => w.rate_of_fire = v,
        "weapon.tooltip.weapon.info.clip_size" => w.clip_size = v.round().max(1.0) as u32,
        "weapon.tooltip.magazine.info.reload_time" => w.reload_time = v,
        "weapon.tooltip.magazine.info.reload_time_tactical" => w.reload_time_tactical = v,
        "weapon.stat_factor.reload_modifier" => w.reload_modifier = v,
        "weapon.tooltip.weapon.info.head_damage_multiplier" => w.head_multiplier = v,
        "weapon.tooltip.weapon.info.limbs_damage_multiplier" => w.limbs_multiplier = v,
        "weapon.tooltip.weapon.info.mobs_damage_multiplier" => w.mobs_multiplier = v,
        "weapon.tooltip.weapon.info.armor_plate_damage_multiplier" => {
            w.armor_plate_damage_multiplier = v
        }
        "weapon.tooltip.weapon.info.piercing" => w.piercing = v,
        "weapon.tooltip.weapon.info.plate_penetrating" => w.plate_penetrating = v,
        "weapon.tooltip.weapon.info.spread" => w.spread = v,
        "weapon.tooltip.weapon.info.hip_spread" => w.hip_spread = v,
        "weapon.tooltip.weapon.info.recoil" => w.recoil = v,
        "weapon.tooltip.weapon.info.recoil_gain" => w.recoil_gain = v,
        "weapon.tooltip.weapon.info.recoil_gain_start" => w.recoil_gain_start = v,
        "weapon.tooltip.weapon.info.first_shot_recoil_multiplier" => {
            w.first_shot_recoil_multiplier = v
        }
        "weapon.tooltip.weapon.info.draw_time" => w.draw_time = v,
        "weapon.tooltip.weapon.info.aim_switch" => w.aim_switch = v,
        "stalker.artefact_properties.factor.speed_modifier" => w.speed_modifier = v,
        "weapon.stat_factor.aiming_speed_modifier" => w.aiming_speed_modifier = v,
        "weapon.stat_factor.shoot_factor_decrement" => w.stabilization = v,
        "weapon.tooltip.weapon.info.overheat_limit" => w.overheat_limit = v.round().max(0.0) as u32,
        "weapon.tooltip.bullet.info.num_bullets" => w.pellets = v.round().max(1.0) as u32,
        _ => {}
    }
}

fn apply_armor_numeric(a: &mut ArmorData, key: &str, v: f32) {
    match key {
        "stalker.artefact_properties.factor.bullet_dmg_factor" => a.bullet_resistance = v,
        "stalker.artefact_properties.factor.tear_dmg_factor" => a.tear_protection = v,
        "stalker.artefact_properties.factor.explosion_dmg_factor" => a.explosion_protection = v,
        "stalker.artefact_properties.factor.electra_dmg_factor" => a.electro_protection = v,
        "stalker.artefact_properties.factor.burn_dmg_factor" => a.burn_protection = v,
        "stalker.artefact_properties.factor.chemical_burn_dmg_factor" => a.chem_protection = v,
        "stalker.artefact_properties.factor.radiation_protection" => a.radiation_protection = v,
        "stalker.artefact_properties.factor.thermal_protection" => a.thermal_protection = v,
        "stalker.artefact_properties.factor.biological_protection" => a.bio_protection = v,
        "stalker.artefact_properties.factor.psycho_protection" => a.psy_protection = v,
        "stalker.artefact_properties.factor.bleeding_protection" => a.bleeding_protection = v,
        "stalker.artefact_properties.factor.speed_modifier" => a.speed_modifier = v,
        "stalker.artefact_properties.factor.stamina_bonus" => a.stamina_bonus = v,
        "stalker.artefact_properties.factor.stamina_regeneration_bonus" => a.stamina_regen = v,
        "stalker.artefact_properties.factor.max_weight_bonus" => a.carry_weight = v,
        "stalker.artefact_properties.factor.stopping_protection" => a.stopping_protection = v,
        "stalker.artefact_properties.factor.regeneration_bonus" => a.regeneration = v,
        "stalker.artefact_properties.factor.artefakt_heal" => a.periodic_heal = v,
        _ => {}
    }
}

fn apply_container_numeric(c: &mut ContainerData, key: &str, name_ru: &str, v: f32, fmt: &str) {
    match key {
        "stalker.tooltip.backpack.stat_name.inner_protection" => c.inner_protection = v,
        "stalker.tooltip.backpack.stat_name.effectiveness" => c.effectiveness = v,
        "stalker.tooltip.backpack.info.size" => c.slots = v.round().clamp(0.0, 20.0) as u8,
        k if k.starts_with("stalker.artefact_properties.factor.") => {
            c.passive_stats.push(NumericStat {
                key: k.to_string(),
                name_ru: name_ru.to_string(),
                value: v,
                formatted_ru: fmt.to_string(),
            });
        }
        _ => {}
    }
}

fn apply_attachment_numeric(att: &mut AttachmentData, key: &str, name_ru: &str, v: f32, fmt: &str) {
    match key {
        "weapon.tooltip.weapon.info.clip_size" | "weapon.tooltip.magazine.info.clip_size" => {
            att.clip_size_override = Some(v.round().max(1.0) as u32);
        }
        "weapon.tooltip.magazine.info.reload_time" => {
            att.reload_time_override = Some(v);
        }
        k if k.starts_with("weapon.stat_factor.")
            || k == "stalker.artefact_properties.factor.speed_modifier" =>
        {
            att.modifiers.push(NumericStat {
                key: k.to_string(),
                name_ru: name_ru.to_string(),
                value: v,
                formatted_ru: fmt.to_string(),
            });
        }
        _ => {}
    }
}

fn apply_bullet_numeric(b: &mut BulletData, key: &str, v: f32) {
    match key {
        "weapon.tooltip.bullet.stat_name.damage" => b.damage_modifier_pct = v,
        "weapon.tooltip.bullet.stat_name.distance" => b.distance_modifier_pct = v,
        "weapon.tooltip.bullet.stat_name.piercing" => b.piercing = v,
        "weapon.tooltip.bullet.stat_name.plate_penetrating" => b.plate_penetrating = v,
        "weapon.stat_factor.armor_plate_damage" => b.armor_plate_damage_pct = v,
        "weapon.tooltip.bullet.stat_name.bleeding" => b.bleeding = v,
        "weapon.tooltip.bullet.stat_name.stopping_power" => b.stopping_power = v,
        "weapon.tooltip.bullet.stat_name.combustion" => b.combustion = v,
        "weapon.tooltip.bullet.stat_name.spread" => b.spread_modifier_pct = v,
        "weapon.stat_factor.recoil" => b.recoil_modifier_pct = v,
        "weapon.stat_factor.horizontal_recoil" => b.horizontal_recoil_modifier_pct = v,
        "weapon.stat_factor.limbs_damage_modifier" => b.limbs_damage_modifier_pct = v,
        "weapon.stat_factor.mobs_damage_multiplier" => b.mobs_damage_modifier_pct = v,
        "weapon.tooltip.bullet.info.num_bullets" => b.pellets = v.round().max(1.0) as u32,
        _ => {}
    }
}

fn parse_barter_settlements(raw: &[u8]) -> Result<Vec<BarterSettlement>> {
    let arr: Vec<Value> = serde_json::from_slice(raw)?;
    let mut out = Vec::with_capacity(arr.len());
    for (idx, s) in arr.iter().enumerate() {
        let (key, title_ru, title_en) = s
            .get("settlementTitle")
            .map(extract_translation)
            .unwrap_or_default();
        let mut recipes = Vec::new();
        if let Some(recs) = s.get("recipes").and_then(|v| v.as_array()) {
            for r in recs {
                let level = r
                    .get("settlementRequiredLevel")
                    .and_then(|v| v.as_u64())
                    .unwrap_or(1) as u32;
                let item_id = r
                    .get("item")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default()
                    .to_string();
                let mut offers = Vec::new();
                if let Some(offs) = r.get("offers").and_then(|v| v.as_array()) {
                    for o in offs {
                        let currency = o
                            .get("currency")
                            .and_then(|v| v.as_str())
                            .unwrap_or("money")
                            .to_string();
                        let cost = o.get("cost").and_then(|v| v.as_u64()).unwrap_or(0);
                        let mut reqs = Vec::new();
                        if let Some(req_arr) = o.get("requiredItems").and_then(|v| v.as_array()) {
                            for rq in req_arr {
                                let rid = rq
                                    .get("item")
                                    .and_then(|v| v.as_str())
                                    .unwrap_or_default()
                                    .to_string();
                                let amt = rq.get("amount").and_then(|v| v.as_u64()).unwrap_or(1)
                                    as u32;
                                if !rid.is_empty() {
                                    reqs.push(ItemAmount {
                                        item_id: rid,
                                        amount: amt,
                                    });
                                }
                            }
                        }
                        offers.push(BarterOffer {
                            currency,
                            cost,
                            required_items: reqs,
                        });
                    }
                }
                if !item_id.is_empty() {
                    recipes.push(BarterRecipe {
                        settlement_required_level: level,
                        item_id,
                        offers,
                    });
                }
            }
        }
        out.push(BarterSettlement {
            id: format!("settlement_{idx}"),
            key,
            title_ru,
            title_en,
            recipes,
        });
    }
    Ok(out)
}

fn parse_hideout(raw: &[u8]) -> Result<(Vec<HideoutPerk>, Vec<HideoutRecipe>)> {
    let val: Value = serde_json::from_slice(raw)?;
    let mut perks = Vec::new();
    if let Some(arr) = val.get("perks").and_then(|v| v.as_array()) {
        for p in arr {
            let id = p
                .get("id")
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();
            let (_, name_ru, name_en) = p.get("name").map(extract_translation).unwrap_or_default();
            let (_, desc_ru, desc_en) = p.get("desc").map(extract_translation).unwrap_or_default();
            if !id.is_empty() {
                perks.push(HideoutPerk {
                    id,
                    name_ru,
                    name_en,
                    desc_ru,
                    desc_en,
                });
            }
        }
    }

    let mut recipes = Vec::new();
    if let Some(arr) = val.get("recipes").and_then(|v| v.as_array()) {
        for r in arr {
            let bench = r
                .get("bench")
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();
            let (_, category_ru, category_en) = r
                .get("category")
                .map(extract_translation)
                .unwrap_or_default();
            let (_, subcategory_ru, subcategory_en) = r
                .get("subcategory")
                .map(extract_translation)
                .unwrap_or_default();
            let energy = r.get("energy").and_then(|v| v.as_f64()).unwrap_or(0.0) as f32;

            let parse_amounts = |field: &str| -> Vec<ItemAmount> {
                r.get(field)
                    .and_then(|v| v.as_array())
                    .map(|a| {
                        a.iter()
                            .filter_map(|x| {
                                let item_id = x.get("item")?.as_str()?.to_string();
                                let amount = x.get("amount")?.as_u64()? as u32;
                                Some(ItemAmount { item_id, amount })
                            })
                            .collect()
                    })
                    .unwrap_or_default()
            };

            let result = parse_amounts("result");
            let ingredients = parse_amounts("ingredients");

            let mut required_perks = BTreeMap::new();
            let mut required_features = Vec::new();
            if let Some(req) = r.get("requirements") {
                if let Some(pmap) = req.get("perks").and_then(|v| v.as_object()) {
                    for (k, v) in pmap {
                        if let Some(lvl) = v.as_u64() {
                            required_perks.insert(k.clone(), lvl as u32);
                        }
                    }
                }
                if let Some(farr) = req.get("features").and_then(|v| v.as_array()) {
                    for f in farr {
                        if let Some(s) = f.as_str() {
                            required_features.push(s.to_string());
                        }
                    }
                }
            }

            recipes.push(HideoutRecipe {
                bench,
                category_ru,
                category_en,
                subcategory_ru,
                subcategory_en,
                result,
                ingredients,
                energy,
                required_perks,
                required_features,
            });
        }
    }

    Ok((perks, recipes))
}

fn parse_profile_stats(raw: &[u8]) -> Result<Vec<ProfileStatDef>> {
    let arr: Vec<Value> = serde_json::from_slice(raw)?;
    let mut out = Vec::with_capacity(arr.len());
    for s in arr {
        let id = s
            .get("id")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let category = s
            .get("category")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let stat_type = s
            .get("type")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let (_, name_ru, name_en) = s.get("name").map(extract_translation).unwrap_or_default();
        if !id.is_empty() {
            out.push(ProfileStatDef {
                id,
                category,
                stat_type,
                name_ru,
                name_en,
            });
        }
    }
    Ok(out)
}

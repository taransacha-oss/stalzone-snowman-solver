use crate::builds::BuildInput;
use crate::compiler::{read_snapshot, read_snapshot_bytes};
use crate::schema::{CategoryCount, DbMeta, ExboDatabase, ItemRecord};
use crate::search::{normalize_text, SearchHit, SearchIndex};
use crate::Result;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};
use std::fs::{self, File};
use std::io::Write;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone)]
pub struct DatabaseStore {
    db: ExboDatabase,
    search: SearchIndex,
    id_to_idx: HashMap<String, usize>,
    name_key_to_idx: HashMap<String, usize>,
    name_ru_norm_to_idx: HashMap<String, usize>,
    categories: Vec<CategoryCount>,
}

impl DatabaseStore {
    pub fn from_database(db: ExboDatabase) -> Self {
        let search = SearchIndex::build(&db);
        let mut id_to_idx = HashMap::with_capacity(db.items.len());
        let mut name_key_to_idx = HashMap::with_capacity(db.items.len());
        let mut cat_counts: BTreeMap<String, usize> = BTreeMap::new();

        for (idx, item) in db.items.iter().enumerate() {
            id_to_idx.insert(item.id.clone(), idx);
            if !item.name_key.is_empty() {
                name_key_to_idx.entry(item.name_key.clone()).or_insert(idx);
            }
            *cat_counts.entry(item.category.clone()).or_insert(0) += 1;
        }

        let categories = cat_counts
            .into_iter()
            .map(|(category, count)| {
                let top_category = category.split('/').next().unwrap_or("other").to_string();
                let label_ru = category_label_ru(&category).to_string();
                CategoryCount {
                    category,
                    top_category,
                    label_ru,
                    count,
                }
            })
            .collect();

        Self {
            db,
            search,
            id_to_idx,
            name_key_to_idx,
            name_ru_norm_to_idx: HashMap::new(),
            categories,
        }
    }

    pub fn load_from_file<P: AsRef<Path>>(path: P) -> Result<Self> {
        let db = read_snapshot(path)?;
        Ok(Self::from_database(db))
    }

    pub fn load_from_bytes(bytes: &[u8]) -> Result<Self> {
        let db = read_snapshot_bytes(bytes)?;
        Ok(Self::from_database(db))
    }

    pub fn database(&self) -> &ExboDatabase {
        &self.db
    }

    pub fn meta(&self) -> &DbMeta {
        &self.db.meta
    }

    pub fn get_item(&self, id: &str) -> Option<&ItemRecord> {
        self.id_to_idx.get(id).map(|&idx| &self.db.items[idx])
    }

    pub fn get_item_by_name_key(&self, key: &str) -> Option<&ItemRecord> {
        self.name_key_to_idx
            .get(key)
            .map(|&idx| &self.db.items[idx])
    }

    pub fn get_item_by_norm_name(&self, name: &str) -> Option<&ItemRecord> {
        let norm = normalize_text(name);
        if let Some(&idx) = self.name_ru_norm_to_idx.get(&norm) {
            return Some(&self.db.items[idx]);
        }
        self.db
            .items
            .iter()
            .find(|item| normalize_text(&item.name_ru) == norm)
    }

    pub fn search_items(
        &self,
        query: &str,
        category_filter: Option<&str>,
        rank_filter: Option<&str>,
        limit: usize,
    ) -> Vec<SearchHit> {
        self.search
            .search(&self.db, query, category_filter, rank_filter, limit)
    }

    pub fn list_categories(&self) -> &[CategoryCount] {
        &self.categories
    }
}

pub fn category_label_ru(cat: &str) -> &'static str {
    match cat {
        "weapon/assault_rifle" => "Автоматы",
        "weapon/sniper_rifle" => "Снайперские винтовки",
        "weapon/submachine_gun" => "Пистолеты-пулемёты",
        "weapon/shotgun_rifle" => "Дробовики",
        "weapon/machine_gun" => "Пулемёты",
        "weapon/pistol" => "Пистолеты",
        "weapon/melee" => "Ближний бой",
        "weapon/device" => "Устройства",
        "weapon/heavy" => "Тяжёлое оружие",
        "armor/combat" => "Боевые костюмы",
        "armor/combined" => "Комбинированные костюмы",
        "armor/scientist" => "Научные костюмы",
        "armor/clothes" => "Одежда",
        "armor/device" => "Бронеустройства",
        "artefact/electrophysical" => "Электрофизические артефакты",
        "artefact/thermal" => "Термические артефакты",
        "artefact/gravity" => "Гравитационные артефакты",
        "artefact/biochemical" => "Биохимические артефакты",
        "artefact/other_arts" => "Прочие артефакты",
        "containers" => "Контейнеры",
        "backpacks" => "Рюкзаки",
        "bullet" => "Патроны",
        "grenade" => "Гранаты",
        "attachment/barrel" => "Надульники и глушители",
        "attachment/collimator_sights" => "Прицелы",
        "attachment/mag" => "Магазины",
        "attachment/handgrips" => "Рукоятки",
        "attachment/forend" => "Цевья",
        "attachment/accessory" => "ЛЦУ и тактические блоки",
        "attachment/butt" => "Приклады",
        "attachment/other" => "Прочие обвесы",
        "supply/medicine" => "Медицина",
        "supply/food" => "Еда",
        "supply/drink" => "Напитки",
        "misc" => "Разное",
        "other" => "Прочее",
        _ => "Предметы",
    }
}

// ---------------------------------------------------------------------------
// Persistent JSON helpers (UTF-8 BOM safe + atomic temp/fsync/rename)
// ---------------------------------------------------------------------------

pub fn read_json_bom_safe<T: for<'de> Deserialize<'de>>(path: &Path) -> Result<Option<T>> {
    if !path.exists() {
        return Ok(None);
    }
    let raw = fs::read_to_string(path)?;
    let stripped = raw.strip_prefix('\u{feff}').unwrap_or(&raw).trim();
    if stripped.is_empty() {
        return Ok(None);
    }
    let val = serde_json::from_str(stripped)?;
    Ok(Some(val))
}

pub fn write_json_atomic<T: Serialize>(path: &Path, value: &T) -> Result<()> {
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            fs::create_dir_all(parent)?;
        }
    }
    let payload = serde_json::to_string_pretty(value)?;
    let tmp_path = path.with_extension("json.tmp");
    {
        let mut f = File::create(&tmp_path)?;
        f.write_all(payload.as_bytes())?;
        f.flush()?;
        f.sync_all()?;
    }
    if path.exists() {
        fs::remove_file(path)?;
    }
    fs::rename(&tmp_path, path)?;
    Ok(())
}

fn now_unix() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

// ---------------------------------------------------------------------------
// Saved Artifact Builds Store (`data/saved_builds.json`)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SavedBuild {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub notes: String,
    pub input: BuildInput,
    #[serde(default)]
    pub updated_at_unix: u64,
}

pub fn list_saved_builds<P: AsRef<Path>>(path: P) -> Result<Vec<SavedBuild>> {
    Ok(read_json_bom_safe::<Vec<SavedBuild>>(path.as_ref())?.unwrap_or_default())
}

pub fn save_build<P: AsRef<Path>>(path: P, mut build: SavedBuild) -> Result<Vec<SavedBuild>> {
    let mut all = list_saved_builds(&path)?;
    let now = now_unix();
    if build.id.trim().is_empty() {
        build.id = format!("build_{now}_{}", all.len() + 1);
    }
    build.updated_at_unix = now;
    if let Some(existing) = all.iter_mut().find(|b| b.id == build.id) {
        *existing = build;
    } else {
        all.push(build);
    }
    write_json_atomic(path.as_ref(), &all)?;
    Ok(all)
}

pub fn delete_build<P: AsRef<Path>>(path: P, build_id: &str) -> Result<Vec<SavedBuild>> {
    let mut all = list_saved_builds(&path)?;
    all.retain(|b| b.id != build_id);
    write_json_atomic(path.as_ref(), &all)?;
    Ok(all)
}

// ---------------------------------------------------------------------------
// Saved Tier Lists Store (`data/tier_lists.json`)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TierRow {
    pub label: String,
    pub color: String,
    pub item_ids: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TierList {
    pub id: String,
    pub title: String,
    #[serde(default)]
    pub category: String,
    pub rows: Vec<TierRow>,
    #[serde(default)]
    pub updated_at_unix: u64,
}

pub fn list_tier_lists<P: AsRef<Path>>(path: P) -> Result<Vec<TierList>> {
    Ok(read_json_bom_safe::<Vec<TierList>>(path.as_ref())?.unwrap_or_default())
}

pub fn save_tier_list<P: AsRef<Path>>(path: P, mut list: TierList) -> Result<Vec<TierList>> {
    let mut all = list_tier_lists(&path)?;
    let now = now_unix();
    if list.id.trim().is_empty() {
        list.id = format!("tier_{now}_{}", all.len() + 1);
    }
    list.updated_at_unix = now;
    if let Some(existing) = all.iter_mut().find(|t| t.id == list.id) {
        *existing = list;
    } else {
        all.push(list);
    }
    write_json_atomic(path.as_ref(), &all)?;
    Ok(all)
}

pub fn delete_tier_list<P: AsRef<Path>>(path: P, list_id: &str) -> Result<Vec<TierList>> {
    let mut all = list_tier_lists(&path)?;
    all.retain(|t| t.id != list_id);
    write_json_atomic(path.as_ref(), &all)?;
    Ok(all)
}

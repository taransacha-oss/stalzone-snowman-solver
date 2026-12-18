use crate::builds::BuildInput;
use crate::compiler::read_snapshot;
use crate::localize::{localize, TextPrefs};
use crate::schema::{DbMeta, ExboDatabase, ItemRecord};
use crate::search::{SearchHit, SearchIndex};
use crate::Result;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs::{self, File};
use std::io::Write;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone)]
pub struct DatabaseStore {
    db: ExboDatabase,
    search: SearchIndex,
    id_to_idx: HashMap<String, usize>,
}

impl DatabaseStore {
    /// Opens a compiled database as it is in the file: Russian texts first.
    pub fn from_database(db: ExboDatabase) -> Self {
        Self::localized(db, TextPrefs::default())
    }

    pub fn localized(mut db: ExboDatabase, prefs: TextPrefs) -> Self {
        localize(&mut db, prefs);
        let search = SearchIndex::build(&db);
        let id_to_idx = db
            .items
            .iter()
            .enumerate()
            .map(|(idx, item)| (item.id.clone(), idx))
            .collect();
        Self {
            db,
            search,
            id_to_idx,
        }
    }

    pub fn load_from_file<P: AsRef<Path>>(path: P) -> Result<Self> {
        Ok(Self::from_database(read_snapshot(path)?))
    }

    pub fn load_localized<P: AsRef<Path>>(path: P, prefs: TextPrefs) -> Result<Self> {
        Ok(Self::localized(read_snapshot(path)?, prefs))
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

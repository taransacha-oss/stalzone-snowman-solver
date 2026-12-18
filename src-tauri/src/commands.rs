//! Typed Tauri v2 IPC commands matching `src/lib/ipc.ts` & `src/types/ipc.ts` 100%.

use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::os::windows::process::CommandExt;

use app_i18n::{tr, trf};
use serde::{Deserialize, Serialize};
use snowman_core::{compute_detailed_stats, PatternAnalyzer};
use snowman_vision::WindowFinder;
use stalzone_db::{
    calc_barter_tree as db_calc_barter, calc_build as db_calc_build, calc_modules as db_calc_modules,
    calc_sensitivity as db_calc_sensitivity, calc_ttk as db_calc_ttk, calc_upgrade as db_calc_upgrade,
    catalog, download_databases, fetch_auction, fetch_character,
    get_compatible_attachments as db_compat_att, group_label, is_tradable, is_upgradable,
    item_sources, list_barter_targets as db_list_barter, list_hideout_recipes as db_list_hideout,
    stats_at, write_snapshot, ArtefactSlotInput, AuctionResponse, BarterTreeInput,
    BuildInput as DbBuildInput, CatalogEntry, CharacterResponse, DatabaseStore, HitZone, ItemAmount,
    ItemRecord, SensitivityGame, SensitivityInput, Tone, TtkInput as DbTtkInput, UpgradeInput,
    UpgradeKind, UpgradeTier, MAX_QUALITY_PCT, MIN_QUALITY_PCT,
};
use tauri::{AppHandle, Emitter, Manager, State};

use crate::asset_cache::icon_url;
use crate::capture_worker::{UiSnowmanLiveState, UiSolveResult};
use crate::config::{
    atomic_write_text, save_config as persist_config, strip_utf8_bom, validate_map_url, AppConfig,
    APP_NAME, APP_VERSION, GITHUB_REPO,
};
use crate::diagnostics::create_diagnostic_bundle;
use crate::map_overlay::{
    get_map_state, sync_map_window_styles, toggle_map_overlay, unload_map_engine, MapOverlayState,
    MAP_WINDOW_LABEL,
};
use crate::memory::query_current_process_memory;
use crate::updater::{
    check_latest_release_default, download_and_verify_update, launch_portable_updater, UpdateInfo,
};
use crate::{load_database, refresh_tray_menu, AppState};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;

// ---------------------------------------------------------------------------
// DTOs matching `src/types/ipc.ts` 1:1
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppInfoDto {
    pub name: String,
    pub version: String,
    pub repo: String,
    pub is_tauri: bool,
    pub data_dir: String,
    pub db_items_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiagnosticCheckDto {
    pub id: String,
    pub label: String,
    pub status: String,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiagnosticsResultDto {
    pub checks: Vec<DiagnosticCheckDto>,
    pub game_window_found: bool,
    pub game_window_title: String,
    pub dpi_scale: f64,
    pub wda_supported: bool,
    pub hotkey_conflicts: Vec<String>,
    pub app_ram_mb: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MemoryStatsDto {
    pub process_rss_mb: f64,
    pub map_engine_loaded: bool,
    pub db_loaded_ms: f64,
    pub capture_sleeping: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BugReportDto {
    pub zip_path: String,
    pub issue_url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AutodetectDto {
    pub detected: bool,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CalibratorStartDto {
    pub started: bool,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiMoveHistoryEntry {
    pub step: usize,
    pub cell: usize,
    pub result: String,
    pub recommended_cell: usize,
    pub ev_before: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiCardRecord {
    pub timestamp: String,
    pub mode: String,
    pub cost_per_click: usize,
    pub clicks_used: usize,
    pub coals_spent: usize,
    pub duration_sec: f64,
    pub source: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub yellow_cells: Option<Vec<usize>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub move_history: Option<Vec<UiMoveHistoryEntry>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiDetailedStats {
    pub clicks_histogram: BTreeMap<String, usize>,
    pub recent_clicks: Vec<usize>,
    pub rolling_avg: Vec<f64>,
    pub luck_index: f64,
    pub deviation_extra_clicks: f64,
    pub follow_rate: f64,
    pub current_streak_le11: usize,
    pub best_streak_le11: usize,
    pub avg_duration_sec: f64,
    pub cards_per_hour: f64,
}

/// What the opened cells gave. Every opened cell is one reward.
#[derive(Debug, Default, Clone, PartialEq, Serialize, Deserialize)]
pub struct UiDropStats {
    pub total: usize,
    pub yellow: usize,
    pub green: usize,
    pub blue: usize,
    /// Cells of cards that were finished without a colour for each move.
    pub unknown: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiStatsResponse {
    pub summary: snowman_core::StatsSummary,
    pub detailed: UiDetailedStats,
    pub drops: UiDropStats,
    pub history: Vec<UiCardRecord>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiZoneRates {
    pub corners: f64,
    pub edges: f64,
    pub center: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiPatternAnalysis {
    pub sample_size: usize,
    pub cell_frequencies: Vec<f64>,
    pub cell_z_scores: Vec<f64>,
    pub chi2_stat: f64,
    pub chi2_p_value: f64,
    pub clustering_score: f64,
    pub zone_rates: UiZoneRates,
    pub consecutive_repeat_rate: f64,
    pub kfold_uniform_ev: f64,
    pub kfold_adaptive_ev: f64,
    pub verdict: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiDbMeta {
    pub items_count: usize,
    pub barter_settlements: usize,
    pub hideout_recipes: usize,
    pub commit_sha: String,
    pub synced_at: String,
    pub load_time_ms: f64,
    pub snapshot_size_kb: u64,
    /// `ru` or `global`: the part of the EXBO database in use.
    pub realm: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiCategoryEntry {
    pub id: String,
    pub label: String,
    pub count: usize,
    pub groups: Vec<UiCategoryEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiItemStat {
    pub key: String,
    pub label: String,
    pub value: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub numeric: Option<f32>,
    /// `good`, `bad` or `neutral`, the way the game paints it.
    pub tone: String,
    pub changed: bool,
}

/// An item mentioned by a recipe.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiItemRef {
    pub item_id: String,
    pub name: String,
    pub rank: String,
    pub icon_url: String,
    pub amount: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBarterOffer {
    pub money: u64,
    pub trade_coins: u64,
    pub items: Vec<UiItemRef>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBarterSource {
    pub places: Vec<String>,
    pub level: u32,
    pub offers: Vec<UiBarterOffer>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiCraftSource {
    pub bench: String,
    pub amount: u32,
    pub skills: Vec<String>,
    pub energy: f32,
    pub items: Vec<UiItemRef>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiItemSummary {
    pub id: String,
    pub name: String,
    pub category: String,
    pub category_label: String,
    pub rank: String,
    pub icon_url: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub weight: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub primary_metric: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiItemDetail {
    pub id: String,
    pub name: String,
    pub category: String,
    pub category_label: String,
    pub rank: String,
    pub icon_url: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub weight: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub primary_metric: Option<String>,
    pub description: String,
    pub stats: Vec<UiItemStat>,
    pub upgradable: bool,
    pub has_quality: bool,
    /// Can be sold at the auction or handed to another player.
    pub tradable: bool,
    /// Found in anomalies with a detector.
    pub from_anomaly: bool,
    pub barter: Vec<UiBarterSource>,
    pub crafts: Vec<UiCraftSource>,
    pub used_in_barter: Vec<UiItemRef>,
    pub used_in_crafts: Vec<UiItemRef>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiArtifactSlotInput {
    pub item_id: String,
    pub quality_pct: f32,
    pub upgrade: u8,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBuildInput {
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub armor_id: Option<String>,
    #[serde(default)]
    pub armor_upgrade: u8,
    #[serde(default)]
    pub container_id: Option<String>,
    #[serde(default)]
    pub artifacts: Vec<UiArtifactSlotInput>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiContaminationMetric {
    pub key: String,
    pub label: String,
    pub value: f32,
    pub protection: f32,
    pub threshold: f32,
    pub overloaded: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBuildCalcResult {
    pub ehp: f32,
    pub hp: f32,
    pub bullet_resistance: f32,
    pub vitality: f32,
    pub speed_pct: f32,
    pub stamina_regen: f32,
    pub healing_effectiveness: f32,
    pub carry_weight: f32,
    pub reaction_burn: f32,
    pub reaction_laceration: f32,
    pub container_slots: u8,
    pub container_effectiveness: f32,
    pub container_inner_protection: f32,
    pub contaminations: Vec<UiContaminationMetric>,
    pub warnings: Vec<String>,
    pub stat_breakdown: HashMap<String, f32>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiSavedBuild {
    pub id: String,
    pub name: String,
    pub updated_at: String,
    pub input: UiBuildInput,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary_ehp: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary_br: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary_speed: Option<f32>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiTtkInput {
    pub weapon_id: String,
    #[serde(default)]
    pub weapon_upgrade: u8,
    #[serde(default)]
    pub bullet_id: Option<String>,
    #[serde(default)]
    pub target_bullet_res: f32,
    #[serde(default)]
    pub target_vitality: f32,
    #[serde(default = "default_target_hp")]
    pub target_hp: f32,
    #[serde(default = "default_hit_zone")]
    pub hit_zone: String,
    #[serde(default = "default_max_dist")]
    pub max_distance: f32,
}

fn default_target_hp() -> f32 {
    100.0
}
fn default_hit_zone() -> String {
    "body".to_string()
}
fn default_max_dist() -> f32 {
    100.0
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiTtkPoint {
    pub distance: f32,
    pub damage_per_shot: f32,
    pub btk: u32,
    pub ttk_ms: f32,
    pub dps: f32,
    pub needs_reload: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiTtkResult {
    pub weapon_name: String,
    pub bullet_name: String,
    pub rate_of_fire: f32,
    pub clip_size: u32,
    pub reload_time: f32,
    pub head_mult: f32,
    pub points: Vec<UiTtkPoint>,
    pub point_10m: UiTtkPoint,
    pub point_35m: UiTtkPoint,
    pub point_75m: UiTtkPoint,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiAttachmentItem {
    pub id: String,
    pub name: String,
    pub slot: String,
    pub rank: String,
    pub icon_url: String,
    /// Ready to show, for example "Отдача -14%".
    pub effects: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiModuleStat {
    pub key: String,
    pub label: String,
    pub unit: String,
    pub base: f32,
    pub modified: f32,
    pub delta: f32,
    pub delta_pct: f32,
    pub higher_is_better: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiModuleCalcResult {
    pub weapon_name: String,
    pub stats: Vec<UiModuleStat>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBarterTarget {
    pub item_id: String,
    pub name: String,
    pub rank: String,
    pub category: String,
    pub settlement: String,
    pub settlement_level: u32,
    pub icon_url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBarterTreeNode {
    pub item_id: String,
    pub name: String,
    pub rank: String,
    pub icon_url: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub settlement: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub settlement_level: Option<u32>,
    pub quantity: u32,
    pub owned: bool,
    pub money: u64,
    pub trade_coins: u64,
    pub children: Vec<UiBarterTreeNode>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiShoppingItem {
    pub item_id: String,
    pub name: String,
    pub rank: String,
    pub icon_url: String,
    pub quantity: u32,
    pub category: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiSettlementReq {
    pub name: String,
    pub level: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiBarterTreeResult {
    pub root: UiBarterTreeNode,
    pub total_money: u64,
    pub total_trade_coins: u64,
    pub shopping_list: Vec<UiShoppingItem>,
    pub settlements_required: Vec<UiSettlementReq>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiHideoutIngredient {
    pub name: String,
    pub rank: String,
    pub quantity: u32,
    pub icon_url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiHideoutRecipe {
    pub id: String,
    pub name: String,
    pub station: String,
    pub level: u32,
    pub result_item: String,
    pub result_rank: String,
    pub result_qty: u32,
    pub energy_cost: f32,
    pub icon_url: String,
    pub ingredients: Vec<UiHideoutIngredient>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiUpgradeStep {
    pub level: u8,
    pub base_chance_pct: f64,
    pub pity_cap: u32,
    pub expected_tries: f64,
    pub expected_cost: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiUpgradeCalcResult {
    pub from_level: u8,
    pub to_level: u8,
    pub kind: String,
    pub expected_attempts: f64,
    pub p90_attempts: u32,
    pub guaranteed_max_attempts: u32,
    pub expected_tools: f64,
    pub expected_parts: f64,
    pub expected_cost: f64,
    pub p90_cost: f64,
    pub steps: Vec<UiUpgradeStep>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiSensitivityResult {
    pub stalzone_sens: f64,
    pub cm_per_360: f64,
    pub in_per_360: f64,
    pub conversions: HashMap<String, f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiPdaSegmentInput {
    pub text: String,
    #[serde(default)]
    pub color: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiPdaFormatResult {
    pub raw_tagged: String,
    pub plain_text: String,
    pub char_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiEconomyRow {
    pub label: String,
    pub value: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub accent: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiEconomyResult {
    pub kind: String,
    pub headline_value: String,
    pub headline_label: String,
    pub rows: Vec<UiEconomyRow>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiTierList {
    pub id: String,
    pub name: String,
    pub updated_at: String,
    pub tiers: HashMap<String, Vec<UiItemSummary>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiAuctionLot {
    pub item_id: String,
    pub item_name: String,
    pub start_price: u64,
    pub buyout_price: u64,
    pub amount: u64,
    pub end_time: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiExboAuctionResult {
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
    pub lots: Vec<UiAuctionLot>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiCharacterProfile {
    pub name: String,
    pub faction: String,
    pub clan: String,
    pub playtime_hours: f64,
    pub kd: f64,
    pub kills: u64,
    pub deaths: u64,
    pub last_login: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiExboCharacterResult {
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub profile: Option<UiCharacterProfile>,
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Number with spaces between thousands: 1840000 gives "1 840 000".
fn grouped(value: f64) -> String {
    let digits = format!("{:.0}", value.abs());
    let mut out = String::new();
    for (i, ch) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push('\u{a0}');
        }
        out.push(ch);
    }
    if value < 0.0 && digits != "0" {
        out.insert(0, '-');
    }
    out
}

/// One plain sentence about whether prizes prefer some cells.
fn pattern_verdict(boards: usize, p_value: f64, z_scores: &[f64]) -> String {
    if boards < 15 {
        return trf!(
            "Пока мало карт: {} из 15.",
            "Not enough cards yet: {} of 15.",
            "Поки мало карток: {} з 15.",
            boards
        );
    }
    if p_value >= 0.05 {
        return tr(
            "Призы выпадают случайно, любимых ячеек нет.",
            "Prizes are random, no cell is special.",
            "Призи випадають випадково, улюблених клітинок немає.",
        )
        .to_string();
    }
    let mut order: Vec<usize> = (0..z_scores.len()).collect();
    order.sort_by(|&a, &b| z_scores[b].total_cmp(&z_scores[a]));
    let hot: Vec<String> = order
        .iter()
        .take(3)
        .map(|&i| format!("{}{}", (b'A' + (i % 6) as u8) as char, i / 6 + 1))
        .collect();
    trf!(
        "Чаще всего призы в {}.",
        "Prizes land most often in {}.",
        "Найчастіше призи в {}.",
        hot.join(", ")
    )
}

fn normalize_rank_short(raw: &str) -> String {
    let up = raw.trim().to_ascii_uppercase();
    match up.as_str() {
        "RANK_NEWBIE" | "NEWBIE" => "NEWBIE".to_string(),
        "RANK_STALKER" | "STALKER" => "STALKER".to_string(),
        "RANK_VETERAN" | "VETERAN" => "VETERAN".to_string(),
        "RANK_MASTER" | "MASTER" => "MASTER".to_string(),
        "RANK_LEGEND" | "LEGEND" => "LEGEND".to_string(),
        other => other.trim_start_matches("RANK_").to_string(),
    }
}

fn weight_text(weight: f32) -> String {
    trf!("{} кг", "{} kg", "{} кг", decimal(weight))
}

/// Number with the decimal separator of the interface language, without extra zeros.
fn decimal(value: f32) -> String {
    let text = format!("{value:.2}");
    let text = text.trim_end_matches('0').trim_end_matches('.');
    match app_i18n::lang() {
        app_i18n::Lang::En => text.to_string(),
        _ => text.replace('.', ","),
    }
}

fn primary_metric_for(item: &ItemRecord) -> Option<String> {
    if let Some(w) = &item.weapon {
        return Some(trf!(
            "Урон {}, темп {:.0}",
            "Damage {}, rate {:.0}",
            "Шкода {}, темп {:.0}",
            decimal(w.start_damage),
            w.rate_of_fire
        ));
    }
    if let Some(a) = &item.armor {
        return Some(trf!(
            "Пулестойкость {}, {}",
            "Bullet resistance {}, {}",
            "Кулестійкість {}, {}",
            decimal(a.bullet_resistance),
            weight_text(item.weight)
        ));
    }
    if let Some(c) = &item.container {
        return Some(trf!(
            "Слотов {}, защита {}%",
            "Slots {}, protection {}%",
            "Слотів {}, захист {}%",
            c.slots,
            decimal(c.inner_protection)
        ));
    }
    (item.weight > 0.0).then(|| weight_text(item.weight))
}

fn item_to_summary(store: &DatabaseStore, item: &ItemRecord) -> UiItemSummary {
    UiItemSummary {
        id: item.id.clone(),
        name: item.name.clone(),
        category: item.category.clone(),
        category_label: group_label(&item.group).to_string(),
        rank: normalize_rank_short(&item.rank),
        icon_url: icon_url(store.meta().realm, &item.icon_path),
        weight: if item.weight > 0.0 { Some(item.weight) } else { None },
        primary_metric: primary_metric_for(item),
    }
}

fn item_ref(store: &DatabaseStore, id: &str, amount: u32) -> Option<UiItemRef> {
    let item = store.get_item(id)?;
    Some(UiItemRef {
        item_id: item.id.clone(),
        name: item.name.clone(),
        rank: normalize_rank_short(&item.rank),
        icon_url: icon_url(store.meta().realm, &item.icon_path),
        amount,
    })
}

/// Splits a price into roubles and trade coins.
fn split_currency(currency: &str, cost: u64) -> (u64, u64) {
    if currency == "money" {
        (cost, 0)
    } else {
        (0, cost)
    }
}

fn item_to_detail(store: &DatabaseStore, item: &ItemRecord, level: u8, quality: f32) -> UiItemDetail {
    let summary = item_to_summary(store, item);
    let refs = |list: &[ItemAmount]| -> Vec<UiItemRef> {
        list.iter().filter_map(|x| item_ref(store, &x.item_id, x.amount)).collect()
    };
    let used = |ids: &[String]| -> Vec<UiItemRef> {
        ids.iter().filter_map(|id| item_ref(store, id, 1)).collect()
    };
    let sources = item_sources(store, &item.id);
    let stats = stats_at(item, level, quality)
        .into_iter()
        .map(|s| UiItemStat {
            key: s.key,
            label: s.name,
            value: s.value,
            numeric: s.number,
            tone: match s.tone {
                Tone::Good => "good",
                Tone::Bad => "bad",
                Tone::Neutral => "neutral",
            }
            .to_string(),
            changed: s.changed,
        })
        .collect();

    UiItemDetail {
        id: summary.id,
        name: summary.name,
        category: summary.category,
        category_label: summary.category_label,
        rank: summary.rank,
        icon_url: summary.icon_url,
        weight: summary.weight,
        primary_metric: summary.primary_metric,
        description: item.description.clone(),
        stats,
        upgradable: is_upgradable(item),
        has_quality: item.is_artefact(),
        tradable: is_tradable(&item.status),
        from_anomaly: item.is_artefact(),
        barter: sources
            .barter
            .iter()
            .map(|b| UiBarterSource {
                places: b.places.clone(),
                level: b.required_level,
                offers: b
                    .offers
                    .iter()
                    .map(|o| {
                        let (money, trade_coins) = split_currency(&o.currency, o.cost);
                        UiBarterOffer { money, trade_coins, items: refs(&o.required_items) }
                    })
                    .collect(),
            })
            .collect(),
        crafts: sources
            .crafts
            .iter()
            .map(|c| UiCraftSource {
                bench: c.bench.to_string(),
                amount: c.amount,
                skills: c.perks.iter().map(|(name, level)| format!("{name} {level}")).collect(),
                energy: c.energy,
                items: refs(&c.ingredients),
            })
            .collect(),
        used_in_barter: used(&sources.barter_uses),
        used_in_crafts: used(&sources.craft_uses),
    }
}

fn with_db<T, F>(state: &AppState, f: F) -> Result<T, String>
where
    F: FnOnce(&DatabaseStore) -> Result<T, String>,
{
    let guard = state
        .db
        .read()
        .map_err(|_| "DB lock poisoned".to_string())?;
    let Some(ref store) = *guard else {
        return Err(tr(
            "База предметов не загружена. Обнови её в настройках",
            "The item database is not loaded. Update it in settings",
            "База предметів не завантажена. Онови її в налаштуваннях",
        )
        .to_string());
    };
    f(store)
}

/// Opens the database of the chosen server in the chosen language.
fn reload_database(state: &AppState, config: &AppConfig) -> Result<(), String> {
    let (store, ms) = load_database(&state.paths, config);
    *state.db.write().map_err(|e| e.to_string())? = store;
    *state.db_load_ms.lock().unwrap() = ms;
    Ok(())
}

fn build_db_meta(state: &AppState, store: &DatabaseStore) -> UiDbMeta {
    let m = store.meta();
    let load_ms = *state.db_load_ms.lock().unwrap();
    let snap_kb = fs::metadata(state.paths.database_path(m.realm))
        .map(|md| md.len() / 1024)
        .unwrap_or(0);
    let synced_at = {
        let cfg = state.config.lock().unwrap();
        if !cfg.last_db_sync.is_empty() {
            cfg.last_db_sync.clone()
        } else {
            chrono::DateTime::from_timestamp(m.built_at_unix as i64, 0)
                .map(|dt| dt.format("%Y-%m-%d %H:%M UTC").to_string())
                .unwrap_or_default()
        }
    };
    UiDbMeta {
        items_count: m.item_count,
        barter_settlements: m.barter_settlement_count,
        hideout_recipes: m.hideout_recipe_count,
        commit_sha: m.commit_sha.chars().take(10).collect(),
        synced_at,
        load_time_ms: (load_ms * 10.0).round() / 10.0,
        snapshot_size_kb: snap_kb,
        realm: m.realm.folder().to_string(),
    }
}

// ---------------------------------------------------------------------------
// 1. System Commands
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn get_app_info(state: State<'_, AppState>) -> AppInfoDto {
    let db_items_count = state
        .db
        .read()
        .ok()
        .and_then(|g| g.as_ref().map(|s| s.meta().item_count))
        .unwrap_or(0);
    AppInfoDto {
        name: APP_NAME.to_string(),
        version: APP_VERSION.to_string(),
        repo: GITHUB_REPO.to_string(),
        is_tauri: true,
        data_dir: state.paths.data_dir.to_string_lossy().to_string(),
        db_items_count,
    }
}

#[tauri::command]
pub fn get_config(state: State<'_, AppState>) -> AppConfig {
    state.config.lock().unwrap().clone()
}

#[tauri::command]
pub fn save_config(
    app: AppHandle,
    state: State<'_, AppState>,
    mut config: AppConfig,
) -> Result<AppConfig, String> {
    config.sanitize();

    let (hotkeys_changed, map_changed, url_changed, preset_changed, texts_changed, lang_changed) = {
        let mut guard = state.config.lock().unwrap();
        let hk_diff = guard.hotkeys != config.hotkeys;
        let lang_diff = guard.language != config.language;
        let texts_diff =
            guard.realm() != config.realm() || guard.text_prefs() != config.text_prefs();
        let url_diff = guard.map_url != config.map_url;
        let preset_diff = guard.map_preset != config.map_preset;
        let map_diff = url_diff
            || preset_diff
            || (guard.map_opacity - config.map_opacity).abs() > 0.004
            || guard.map_click_through != config.map_click_through
            || guard.map_exclude_capture != config.map_exclude_capture
            || guard.map_compact_css != config.map_compact_css;
        // Preserve calibrations if frontend omitted them (frontend AppConfig doesn't send calibrations)
        if config.calibrations.is_empty() && !guard.calibrations.is_empty() {
            config.calibrations = guard.calibrations.clone();
        }
        if config.map_rect.is_empty() && !guard.map_rect.is_empty() {
            config.map_rect = guard.map_rect.clone();
        }
        *guard = config.clone();
        (hk_diff, map_diff, url_diff, preset_diff, texts_diff, lang_diff)
    };

    persist_config(&config, &state.paths.config_path)
        .map_err(|e| {
            trf!(
                "Настройки не сохранились: {}",
                "Settings were not saved: {}",
                "Налаштування не збереглися: {}",
                e
            )
        })?;

    if hotkeys_changed {
        if let Ok(hk) = state.hotkeys.lock() {
            let _ = hk.register_all(config.hotkeys.clone());
        }
    }
    if lang_changed {
        app_i18n::set_lang(config.lang());
        refresh_tray_menu(&app);
        // The title of the map window is set when it is created.
        unload_map_engine(&app, &config, &state.map_tracker);
    }
    if texts_changed {
        reload_database(&state, &config)?;
    }
    if map_changed {
        sync_map_window_styles(&app, &config, &state.map_tracker, preset_changed, url_changed);
    }
    if let Ok(worker) = state.capture_worker.lock() {
        worker.sync_overlay_from_config();
    }

    Ok(config)
}

#[tauri::command]
pub fn run_diagnostics(app: AppHandle, state: State<'_, AppState>) -> DiagnosticsResultDto {
    let finder = WindowFinder::new();
    let game = finder.find_game_window();
    let game_found = game.is_some();
    let game_title = game
        .as_ref()
        .map(|g| g.title.clone())
        .unwrap_or_else(|| tr("Не найдено", "Not found", "Не знайдено").to_string());

    let (wda_supported, overlay_dpi) = state
        .overlay
        .lock()
        .map(|ov| {
            let wda = ov.is_capture_excluded();
            let dpi = win32_overlay::get_window_dpi(ov.hwnd()) as f64 / 96.0;
            (wda, dpi)
        })
        .unwrap_or((false, 1.0));

    let hk_results = state
        .hotkeys
        .lock()
        .map(|hk| hk.diagnostics())
        .unwrap_or_default();
    let hotkey_conflicts: Vec<String> = hk_results
        .iter()
        .filter(|r| !r.ok)
        .map(|r| {
            r.error
                .clone()
                .unwrap_or_else(|| format!("{} ({})", r.action, r.binding))
        })
        .collect();

    let main_loaded = app.get_webview_window("main").is_some();
    let map_loaded = app.get_webview_window(MAP_WINDOW_LABEL).is_some();
    let ultra_light = state.config.lock().map(|c| c.ultra_light_tray).unwrap_or(true);
    let mem = query_current_process_memory(main_loaded, map_loaded, ultra_light);

    let db_count = state
        .db
        .read()
        .ok()
        .and_then(|g| g.as_ref().map(|s| s.meta().item_count))
        .unwrap_or(0);

    let checks = vec![
        DiagnosticCheckDto {
            id: "game_window".to_string(),
            label: tr("Игра", "Game", "Гра").to_string(),
            status: if game_found { "ok" } else { "warn" }.to_string(),
            detail: if let Some(ref g) = game {
                format!("{}, {}×{}", g.title, g.client_rect.2, g.client_rect.3)
            } else {
                tr("Не запущена", "Not running", "Не запущена").to_string()
            },
        },
        DiagnosticCheckDto {
            id: "wda".to_string(),
            label: tr("Подсказки не мешают чтению поля", "Hints do not cover the board", "Підказки не заважають читати поле").to_string(),
            status: if wda_supported { "ok" } else { "warn" }.to_string(),
            detail: if wda_supported {
                tr("Программа не видит своих меток", "The app does not see its own marks", "Програма не бачить своїх міток").to_string()
            } else {
                tr("Старая Windows: метки могут сбивать чтение поля", "Old Windows: marks may confuse board reading", "Стара Windows: мітки можуть збивати читання поля").to_string()
            },
        },
        DiagnosticCheckDto {
            id: "hotkeys".to_string(),
            label: tr("Горячие клавиши", "Hotkeys", "Гарячі клавіші").to_string(),
            status: if hotkey_conflicts.is_empty() { "ok" } else { "warn" }.to_string(),
            detail: if hotkey_conflicts.is_empty() {
                tr("Все работают", "All work", "Усі працюють").to_string()
            } else {
                hotkey_conflicts.join("; ")
            },
        },
        DiagnosticCheckDto {
            id: "dpi".to_string(),
            label: tr("Масштаб экрана", "Screen scale", "Масштаб екрана").to_string(),
            status: "ok".to_string(),
            detail: format!("{:.0}%", overlay_dpi * 100.0),
        },
        DiagnosticCheckDto {
            id: "exbo_db".to_string(),
            label: tr("База предметов", "Item database", "База предметів").to_string(),
            status: if db_count > 0 { "ok" } else { "warn" }.to_string(),
            detail: if db_count > 0 {
                trf!("Предметов: {}", "Items: {}", "Предметів: {}", grouped(db_count as f64))
            } else {
                tr("Не найдена. Обнови её в настройках", "Not found. Update it in settings", "Не знайдена. Онови її в налаштуваннях").to_string()
            },
        },
    ];

    DiagnosticsResultDto {
        checks,
        game_window_found: game_found,
        game_window_title: game_title,
        dpi_scale: (overlay_dpi * 100.0).round() / 100.0,
        wda_supported,
        hotkey_conflicts,
        app_ram_mb: mem.working_set_mb,
    }
}

#[tauri::command]
pub async fn check_updates() -> Result<Option<UpdateInfo>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let res = check_latest_release_default();
        match res.error {
            Some(e) => Err(trf!(
                "Не получилось проверить обновления: {}",
                "Could not check for updates: {}",
                "Не вдалося перевірити оновлення: {}",
                e
            )),
            None => Ok(res.update),
        }
    })
    .await
    .map_err(|e| format!("task join error: {}", e))?
}

#[tauri::command]
pub async fn download_update(
    app: AppHandle,
    state: State<'_, AppState>,
    info: UpdateInfo,
) -> Result<String, String> {
    let dest_dir = state.paths.updates_dir.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let dl = download_and_verify_update(&info, &dest_dir, |progress| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.emit("update:progress", &progress);
            }
        })?;
        Ok(dl.zip_path)
    })
    .await
    .map_err(|e| format!("task join error: {}", e))?
}

#[tauri::command]
pub fn apply_update(
    app: AppHandle,
    state: State<'_, AppState>,
    archive_path: String,
) -> Result<bool, String> {
    let zip = PathBuf::from(&archive_path);
    if !zip.is_file() {
        return Err(trf!(
            "Файл обновления не найден: {}",
            "Update file not found: {}",
            "Файл оновлення не знайдено: {}",
            archive_path
        ));
    }
    launch_portable_updater(&zip, &state.paths.app_dir)?;
    // Gracefully exit after launching detached PowerShell updater
    let app_clone = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(250));
        app_clone.exit(0);
    });
    Ok(true)
}

#[tauri::command]
pub fn create_bug_report(
    state: State<'_, AppState>,
    description: String,
) -> Result<BugReportDto, String> {
    let res = create_diagnostic_bundle(&state.paths, &description, false)?;
    Ok(BugReportDto {
        zip_path: res.bundle_path,
        issue_url: res.issue_url,
    })
}

#[tauri::command]
pub fn get_memory_stats(app: AppHandle, state: State<'_, AppState>) -> MemoryStatsDto {
    let main_loaded = app.get_webview_window("main").is_some();
    let map_loaded = app.get_webview_window(MAP_WINDOW_LABEL).is_some();
    let ultra_light = state.config.lock().map(|c| c.ultra_light_tray).unwrap_or(true);
    let mem = query_current_process_memory(main_loaded, map_loaded, ultra_light);
    let db_loaded_ms = *state.db_load_ms.lock().unwrap();
    let capture_sleeping = state
        .capture_worker
        .lock()
        .map(|w| w.is_sleeping())
        .unwrap_or(true);
    MemoryStatsDto {
        process_rss_mb: mem.working_set_mb,
        map_engine_loaded: map_loaded,
        db_loaded_ms: (db_loaded_ms * 10.0).round() / 10.0,
        capture_sleeping,
    }
}

#[tauri::command]
pub fn open_external_url(url: String) -> Result<(), String> {
    let trimmed = url.trim();
    if !(trimmed.starts_with("https://") || trimmed.starts_with("http://")) {
        return Err(tr("Ссылка должна начинаться с https://", "The link must start with https://", "Посилання має починатися з https://").to_string());
    }
    Command::new("cmd")
        .args(["/C", "start", "", trimmed])
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
        .map_err(|e| trf!("Ссылка не открылась: {}", "The link did not open: {}", "Посилання не відкрилося: {}", e))?;
    Ok(())
}

// ---------------------------------------------------------------------------
// 2. Snowman Solver, Vision, Stats & Patterns Commands
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn snowman_solve(
    state: State<'_, AppState>,
    cells: Vec<String>,
    use_adaptive_prior: Option<bool>,
) -> Result<UiSolveResult, String> {
    let worker = state.capture_worker.lock().unwrap();
    Ok(worker.solve_manual(&cells, use_adaptive_prior))
}

#[tauri::command]
pub fn snowman_get_live_state(state: State<'_, AppState>) -> UiSnowmanLiveState {
    state.capture_worker.lock().unwrap().get_live_state()
}

#[tauri::command]
pub fn snowman_reset_board(state: State<'_, AppState>) -> UiSnowmanLiveState {
    state.capture_worker.lock().unwrap().reset_board()
}

#[tauri::command]
pub fn snowman_set_paused(state: State<'_, AppState>, paused: bool) -> UiSnowmanLiveState {
    state.capture_worker.lock().unwrap().set_paused(paused)
}

#[tauri::command]
pub async fn snowman_trigger_autodetect(state: State<'_, AppState>) -> Result<AutodetectDto, String> {
    let worker_arc = state.capture_worker.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let worker = worker_arc.lock().unwrap();
        let (detected, message) = worker.trigger_autodetect();
        AutodetectDto { detected, message }
    })
    .await
    .map_err(|e| format!("autodetect task error: {}", e))
}

#[tauri::command]
pub fn snowman_start_calibrator(state: State<'_, AppState>) -> CalibratorStartDto {
    let worker_arc = state.capture_worker.clone();
    let started = win32_overlay::start_calibrator(move |rect_opt| {
        if let Some(rect) = rect_opt {
            if let Ok(worker) = worker_arc.lock() {
                worker.apply_manual_calibration(rect);
            }
        }
    });
    if started {
        CalibratorStartDto {
            started: true,
            message: tr(
                "Обведи поле снеговика мышью",
                "Drag a box around the snowman grid",
                "Обведи поле сніговика мишею",
            )
            .to_string(),
        }
    } else {
        CalibratorStartDto {
            started: false,
            message: tr("Окно выбора поля уже открыто", "The grid window is already open", "Вікно вибору поля вже відкрите").to_string(),
        }
    }
}

#[tauri::command]
pub fn snowman_get_stats(
    state: State<'_, AppState>,
    mode_filter: Option<String>,
) -> UiStatsResponse {
    let mf = mode_filter
        .as_deref()
        .filter(|s| *s == "snowman" || *s == "turbovik");

    let stats_guard = state.stats.lock().unwrap();
    let analytics_guard = state.analytics.lock().unwrap();

    let summary = stats_guard.summarize(mf);
    let detailed_raw = compute_detailed_stats(&stats_guard.records, &analytics_guard.records, mf);

    let clicks_histogram: BTreeMap<String, usize> = detailed_raw
        .clicks_histogram
        .into_iter()
        .map(|(k, v)| (k.to_string(), v))
        .collect();

    let detailed = UiDetailedStats {
        clicks_histogram,
        recent_clicks: detailed_raw.recent_clicks,
        rolling_avg: detailed_raw.rolling_avg,
        luck_index: detailed_raw.luck_index,
        deviation_extra_clicks: detailed_raw.deviation_extra_clicks,
        follow_rate: detailed_raw.follow_rate * 100.0,
        current_streak_le11: detailed_raw.current_streak_le11,
        best_streak_le11: detailed_raw.best_streak_le11,
        avg_duration_sec: detailed_raw.avg_duration_sec,
        cards_per_hour: detailed_raw.cards_per_hour,
    };

    // Pair stats history with matching board analytics for step-by-step replay
    let mut analytics_by_ts: HashMap<&str, &snowman_core::BoardAnalyticsRecord> = HashMap::new();
    for rec in &analytics_guard.records {
        analytics_by_ts.insert(rec.timestamp.as_str(), rec);
    }

    let history: Vec<UiCardRecord> = stats_guard
        .records
        .iter()
        .rev()
        .filter(|r| mf.is_none_or(|m| r.mode == m))
        .take(200)
        .map(|r| {
            let matched = analytics_by_ts.get(r.timestamp.as_str()).copied();
            let yellow_cells = matched.map(|a| a.yellow_indices.clone());
            let move_history = matched.and_then(|a| {
                if a.move_history.is_empty() {
                    None
                } else {
                    Some(
                        a.move_history
                            .iter()
                            .map(|mv| {
                                UiMoveHistoryEntry {
                                    step: mv.step,
                                    cell: mv.cell,
                                    result: move_result(mv).to_string(),
                                    recommended_cell: mv.cell,
                                    ev_before: mv.prob_before,
                                }
                            })
                            .collect(),
                    )
                }
            });
            UiCardRecord {
                timestamp: r.timestamp.clone(),
                mode: r.mode.clone(),
                cost_per_click: r.cost_per_click,
                clicks_used: r.clicks_used,
                coals_spent: r.coals_spent,
                duration_sec: r.duration_sec,
                source: r.source.clone(),
                yellow_cells,
                move_history,
            }
        })
        .collect();

    let drops = count_drops(
        stats_guard.records.iter().filter(|r| mf.is_none_or(|m| r.mode == m)).map(|r| {
            let moves = analytics_by_ts.get(r.timestamp.as_str()).map(|a| a.move_history.as_slice());
            (r.clicks_used, moves.unwrap_or_default())
        }),
    );

    UiStatsResponse {
        summary,
        detailed,
        drops,
        history,
    }
}

/// Result of one opened cell the way the interface names it.
fn move_result(mv: &snowman_core::MoveTrace) -> &'static str {
    if mv.bg == "yellow" {
        "yellow"
    } else if mv.border == "yellow" {
        "green"
    } else {
        "blue"
    }
}

/// Sums the rewards over finished cards: opened cells of each card and the moves known for it.
fn count_drops<'a>(
    cards: impl Iterator<Item = (usize, &'a [snowman_core::MoveTrace])>,
) -> UiDropStats {
    let mut out = UiDropStats::default();
    for (clicks, moves) in cards {
        out.total += clicks;
        // A finished card always has its four prizes open, even when the moves are unknown.
        let yellow = clicks.min(4);
        let rest = clicks - yellow;
        out.yellow += yellow;
        if moves.len() == clicks {
            let green = moves.iter().filter(|m| move_result(m) == "green").count().min(rest);
            out.green += green;
            out.blue += rest - green;
        } else {
            out.unknown += rest;
        }
    }
    out
}

#[tauri::command]
pub fn snowman_clear_stats(state: State<'_, AppState>) -> Result<bool, String> {
    state.stats.lock().unwrap().clear()?;
    state.analytics.lock().unwrap().clear()?;
    Ok(true)
}

#[tauri::command]
pub fn snowman_export_stats_csv(state: State<'_, AppState>) -> String {
    let stats = state.stats.lock().unwrap();
    let mut out = String::from("timestamp,mode,clicks,coals,duration_sec,source\n");
    for r in &stats.records {
        out.push_str(&format!(
            "{},{},{},{},{:.1},{}\n",
            r.timestamp, r.mode, r.clicks_used, r.coals_spent, r.duration_sec, r.source
        ));
    }
    out
}

#[tauri::command]
pub fn snowman_get_patterns(state: State<'_, AppState>) -> UiPatternAnalysis {
    let analytics = state.analytics.lock().unwrap();
    let report = PatternAnalyzer::analyze(&analytics.records);

    let mut corner_rate = 0.1333;
    let mut edge_rate = 0.1333;
    let mut center_rate = 0.1333;
    let mut clustering = 0.0;
    let mut repeat_rate = 0.0;

    if report.cell_freqs.len() == 30 {
        let corners = [0, 5, 24, 29];
        corner_rate = corners.iter().map(|&i| report.cell_freqs[i]).sum::<f64>() / 4.0;
        let mut edge_sum = 0.0;
        let mut edge_n = 0.0;
        let mut center_sum = 0.0;
        let mut center_n = 0.0;
        for i in 0..30 {
            if corners.contains(&i) {
                continue;
            }
            let r = i / 6;
            let c = i % 6;
            if r == 0 || r == 4 || c == 0 || c == 5 {
                edge_sum += report.cell_freqs[i];
                edge_n += 1.0;
            } else {
                center_sum += report.cell_freqs[i];
                center_n += 1.0;
            }
        }
        if edge_n > 0.0 {
            edge_rate = edge_sum / edge_n;
        }
        if center_n > 0.0 {
            center_rate = center_sum / center_n;
        }
    }

    for t in &report.tests {
        let low = t.name.to_ascii_lowercase();
        if low.contains("смеж") || low.contains("adj") || low.contains("кластер") {
            clustering = t.z_score;
        } else if low.contains("повтор") || low.contains("repeat") {
            repeat_rate = t.observed;
        }
    }

    let (kf_u, kf_a) = if analytics.records.len() >= 25 {
        let alpha = state
            .config
            .lock()
            .map(|c| c.adaptive_prior_alpha)
            .unwrap_or(30.0);
        let cv = PatternAnalyzer::cross_validate(&analytics.records, alpha, 5, None);
        (cv.uniform_mean_clicks, cv.adaptive_mean_clicks)
    } else {
        (11.35, 11.35)
    };

    let verdict = pattern_verdict(report.num_boards, report.cell_chi2_p, &report.cell_z_scores);

    UiPatternAnalysis {
        sample_size: report.num_boards,
        cell_frequencies: report.cell_freqs,
        cell_z_scores: report.cell_z_scores,
        chi2_stat: report.cell_chi2,
        chi2_p_value: report.cell_chi2_p,
        clustering_score: clustering,
        zone_rates: UiZoneRates {
            corners: corner_rate,
            edges: edge_rate,
            center: center_rate,
        },
        consecutive_repeat_rate: repeat_rate,
        kfold_uniform_ev: kf_u,
        kfold_adaptive_ev: kf_a,
        verdict,
    }
}

#[tauri::command]
pub fn snowman_set_game_mode(state: State<'_, AppState>, mode: String) -> UiSnowmanLiveState {
    state.capture_worker.lock().unwrap().set_game_mode(&mode)
}

#[tauri::command]
pub fn snowman_set_safe_mode(state: State<'_, AppState>, enabled: bool) -> UiSnowmanLiveState {
    state.capture_worker.lock().unwrap().set_safe_mode(enabled)
}

// ---------------------------------------------------------------------------
// 3. EXBO Database & Native Calculators Commands
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn db_get_meta(state: State<'_, AppState>) -> Result<UiDbMeta, String> {
    with_db(&state, |store| Ok(build_db_meta(&state, store)))
}

#[tauri::command]
pub async fn db_sync_from_github(app: AppHandle) -> Result<UiDbMeta, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<AppState>();
        let failed = |e: String| {
            trf!(
                "База предметов не обновилась: {}",
                "The item database was not updated: {}",
                "База предметів не оновилася: {}",
                e
            )
        };
        for db in download_databases().map_err(|e| failed(e.to_string()))? {
            let path = state.paths.data_dir.join(db.meta.realm.file_name());
            write_snapshot(&db, &path, 19).map_err(|e| failed(e.to_string()))?;
        }
        let cfg = {
            let mut cfg = state.config.lock().unwrap();
            cfg.last_db_sync = chrono::Utc::now().format("%Y-%m-%d %H:%M UTC").to_string();
            let _ = persist_config(&cfg, &state.paths.config_path);
            cfg.clone()
        };
        reload_database(&state, &cfg)?;
        with_db(&state, |store| Ok(build_db_meta(&state, store)))
    })
    .await
    .map_err(|e| format!("db sync join error: {}", e))?
}

#[tauri::command]
pub fn db_search_items(
    state: State<'_, AppState>,
    query: String,
    category: Option<String>,
    rank: Option<String>,
    limit: Option<usize>,
) -> Result<Vec<UiItemSummary>, String> {
    let cat_filter = category.as_deref().filter(|c| !c.is_empty() && *c != "all");
    let rank_filter = rank.as_deref().filter(|r| !r.is_empty() && *r != "all");
    let lim = limit.unwrap_or(60).clamp(1, 500);

    with_db(&state, |store| {
        let hits = store.search_items(&query, cat_filter, rank_filter, lim);
        let out = hits
            .into_iter()
            .filter_map(|h| store.get_item(&h.id).map(|item| item_to_summary(store, item)))
            .collect();
        Ok(out)
    })
}

#[tauri::command]
pub fn db_get_item(
    state: State<'_, AppState>,
    id: String,
    level: Option<u8>,
    quality: Option<f32>,
) -> Result<Option<UiItemDetail>, String> {
    let level = level.unwrap_or(0).min(15);
    let quality = quality.unwrap_or(100.0).clamp(MIN_QUALITY_PCT, MAX_QUALITY_PCT);
    with_db(&state, |store| {
        Ok(store.get_item(&id).map(|item| item_to_detail(store, item, level, quality)))
    })
}

#[tauri::command]
pub fn db_list_categories(state: State<'_, AppState>) -> Result<Vec<UiCategoryEntry>, String> {
    fn to_ui(entry: CatalogEntry) -> UiCategoryEntry {
        UiCategoryEntry {
            id: entry.id,
            label: entry.label.to_string(),
            count: entry.count,
            groups: entry.groups.into_iter().map(to_ui).collect(),
        }
    }
    with_db(&state, |store| Ok(catalog(store).into_iter().map(to_ui).collect()))
}

fn to_db_build_input(input: &UiBuildInput) -> DbBuildInput {
    DbBuildInput {
        armor_id: input.armor_id.clone().filter(|s| !s.is_empty()),
        armor_upgrade: input.armor_upgrade.min(15),
        container_id: input.container_id.clone().filter(|s| !s.is_empty()),
        artefacts: input
            .artifacts
            .iter()
            .filter(|a| !a.item_id.is_empty())
            .map(|a| ArtefactSlotInput {
                item_id: a.item_id.clone(),
                quality_pct: a.quality_pct.clamp(MIN_QUALITY_PCT, MAX_QUALITY_PCT),
                upgrade: a.upgrade.min(15),
            })
            .collect(),
        base_hp: None,
    }
}

#[tauri::command]
pub fn calc_build(
    state: State<'_, AppState>,
    input: UiBuildInput,
) -> Result<UiBuildCalcResult, String> {
    with_db(&state, |store| {
        let db_in = to_db_build_input(&input);
        let res = db_calc_build(store, &db_in).map_err(|e| e.to_string())?;

        let contaminations = res
            .contaminations
            .into_iter()
            .map(|c| {
                let key = match c.key.as_str() {
                    "bio" | "biological" | "biological_infection" => "bio",
                    "psy" | "psycho" | "psycho_infection" => "psy",
                    "thermal" | "temperature" | "thermal_infection" => "thermal",
                    "frost" | "cold" | "frost_infection" => "frost",
                    _ => "radiation",
                };
                UiContaminationMetric {
                    key: key.to_string(),
                    label: c.label,
                    value: c.net,
                    protection: c.raw_positive - c.after_protection,
                    threshold: c.threshold,
                    overloaded: c.overloaded,
                }
            })
            .collect();

        let t = &res.totals;
        let mut breakdown = HashMap::new();
        breakdown.insert("ehp".to_string(), t.effective_hp);
        breakdown.insert("hp".to_string(), t.total_hp);
        breakdown.insert("bullet_resistance".to_string(), t.bullet_resistance);
        breakdown.insert("vitality".to_string(), t.health_bonus_pct);
        breakdown.insert("speed".to_string(), t.speed_modifier);
        breakdown.insert("stamina_regen".to_string(), t.stamina_regen);
        breakdown.insert("healing_effectiveness".to_string(), t.heal_efficiency);
        breakdown.insert("carry_weight".to_string(), t.carry_weight);
        breakdown.insert("regeneration".to_string(), t.regeneration);
        breakdown.insert("explosion_protection".to_string(), t.explosion_protection);
        breakdown.insert("bleeding_protection".to_string(), t.bleeding_protection);

        Ok(UiBuildCalcResult {
            ehp: t.effective_hp,
            hp: t.total_hp,
            bullet_resistance: t.bullet_resistance,
            vitality: t.health_bonus_pct,
            speed_pct: t.speed_modifier,
            stamina_regen: t.stamina_regen,
            healing_effectiveness: t.heal_efficiency,
            carry_weight: t.carry_weight,
            reaction_burn: t.reaction_burn,
            reaction_laceration: t.reaction_tear,
            container_slots: res.container_slots,
            container_effectiveness: res.container_effectiveness,
            container_inner_protection: res.container_inner_protection,
            contaminations,
            warnings: res.warnings,
            stat_breakdown: breakdown,
        })
    })
}

fn load_ui_saved_builds(path: &PathBuf) -> Vec<UiSavedBuild> {
    let Ok(raw) = fs::read_to_string(path) else {
        return Vec::new();
    };
    serde_json::from_str(strip_utf8_bom(&raw)).unwrap_or_default()
}

fn save_ui_saved_builds(path: &PathBuf, items: &[UiSavedBuild]) -> Result<(), String> {
    let json = serde_json::to_string_pretty(items).map_err(|e| e.to_string())?;
    atomic_write_text(path, &json).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn list_saved_builds(state: State<'_, AppState>) -> Vec<UiSavedBuild> {
    load_ui_saved_builds(&state.paths.saved_builds_path)
}

#[tauri::command]
pub fn save_build(
    state: State<'_, AppState>,
    name: String,
    input: UiBuildInput,
) -> Result<UiSavedBuild, String> {
    let calc_opt = calc_build(state.clone(), input.clone()).ok();
    let mut list = load_ui_saved_builds(&state.paths.saved_builds_path);
    let now_ts = chrono::Local::now().format("%Y-%m-%d %H:%M").to_string();
    let id = format!(
        "bld_{}",
        chrono::Utc::now().timestamp_millis()
    );
    let item = UiSavedBuild {
        id,
        name: if name.trim().is_empty() {
            tr("Новая сборка", "New build", "Нова збірка").to_string()
        } else {
            name.trim().to_string()
        },
        updated_at: now_ts,
        input,
        summary_ehp: calc_opt.as_ref().map(|c| c.ehp),
        summary_br: calc_opt.as_ref().map(|c| c.bullet_resistance),
        summary_speed: calc_opt.as_ref().map(|c| c.speed_pct),
    };
    list.insert(0, item.clone());
    save_ui_saved_builds(&state.paths.saved_builds_path, &list)?;
    Ok(item)
}

#[tauri::command]
pub fn delete_build(state: State<'_, AppState>, id: String) -> Result<bool, String> {
    let mut list = load_ui_saved_builds(&state.paths.saved_builds_path);
    let before = list.len();
    list.retain(|b| b.id != id);
    save_ui_saved_builds(&state.paths.saved_builds_path, &list)?;
    Ok(list.len() < before)
}

#[tauri::command]
pub fn calc_ttk(state: State<'_, AppState>, input: UiTtkInput) -> Result<UiTtkResult, String> {
    with_db(&state, |store| {
        let hz = match input.hit_zone.as_str() {
            "head" => HitZone::Head,
            "limbs" => HitZone::Limbs,
            _ => HitZone::Body,
        };
        let db_in = DbTtkInput {
            weapon_id: input.weapon_id.clone(),
            weapon_upgrade: input.weapon_upgrade.min(15),
            bullet_id: input.bullet_id.clone().filter(|s| !s.is_empty()),
            target_bullet_resistance: input.target_bullet_res,
            target_armor_id: None,
            target_armor_upgrade: 0,
            target_vitality_pct: input.target_vitality,
            target_base_hp: Some(input.target_hp.max(1.0)),
            plate_id: None,
            custom_plate_armor: None,
            custom_plate_absorption: None,
            hit_zone: hz,
            distance: 10.0,
            max_curve_distance: Some(input.max_distance.clamp(25.0, 250.0)),
        };

        let res = db_calc_ttk(store, &db_in).map_err(|e| e.to_string())?;
        let head_mult = store
            .get_item(&input.weapon_id)
            .and_then(|i| i.weapon.as_ref().map(|w| w.head_multiplier))
            .unwrap_or(1.25);

        let map_pt = |p: &stalzone_db::TtkPoint| UiTtkPoint {
            distance: p.distance_m,
            damage_per_shot: p.effective_damage,
            btk: p.btk,
            ttk_ms: p.ttk_ms,
            dps: p.dps,
            needs_reload: p.reloads > 0,
        };

        let points: Vec<UiTtkPoint> = res.curve.iter().map(map_pt).collect();
        let nearest = |target_d: f32| -> UiTtkPoint {
            points
                .iter()
                .min_by(|a, b| {
                    (a.distance - target_d)
                        .abs()
                        .partial_cmp(&(b.distance - target_d).abs())
                        .unwrap_or(std::cmp::Ordering::Equal)
                })
                .cloned()
                .unwrap_or_else(|| map_pt(&res.at_distance))
        };

        Ok(UiTtkResult {
            weapon_name: res.weapon_name,
            bullet_name: res
                .bullet_name
                .unwrap_or_else(|| tr("Обычный патрон", "Standard round", "Звичайний набій").to_string()),
            rate_of_fire: res.rate_of_fire,
            clip_size: res.clip_size,
            reload_time: res.reload_time,
            head_mult,
            point_10m: nearest(10.0),
            point_35m: nearest(35.0),
            point_75m: nearest(75.0),
            points,
        })
    })
}

#[tauri::command]
pub fn get_compatible_attachments(
    state: State<'_, AppState>,
    weapon_id: String,
) -> Result<Vec<UiAttachmentItem>, String> {
    with_db(&state, |store| {
        let list = db_compat_att(store, &weapon_id).map_err(|e| e.to_string())?;
        Ok(list
            .into_iter()
            .map(|a| {
                let mut effects: Vec<String> = a
                    .modifiers
                    .into_iter()
                    .filter(|m| m.value != 0.0)
                    .map(|m| format!("{} {}", m.name, m.formatted))
                    .collect();
                if let Some(size) = a.clip_size_override {
                    effects.insert(0, trf!("Магазин {}", "Magazine {}", "Магазин {}", size));
                }
                UiAttachmentItem {
                    id: a.id,
                    name: a.name,
                    slot: if a.slot_name.is_empty() {
                        a.slot_category
                    } else {
                        a.slot_name
                    },
                    rank: normalize_rank_short(&a.rank),
                    icon_url: icon_url(store.meta().realm, &a.icon_path),
                    effects,
                }
            })
            .collect())
    })
}

#[tauri::command]
pub fn calc_modules(
    state: State<'_, AppState>,
    weapon_id: String,
    attachment_ids: Vec<String>,
) -> Result<UiModuleCalcResult, String> {
    with_db(&state, |store| {
        let res = db_calc_modules(store, &weapon_id, &attachment_ids)
            .map_err(|e| e.to_string())?;
        Ok(UiModuleCalcResult {
            weapon_name: res.weapon_name,
            stats: res
                .stats
                .into_iter()
                .map(|s| UiModuleStat {
                    key: s.key,
                    label: s.label,
                    unit: s.unit,
                    base: s.base_value,
                    modified: s.modified_value,
                    delta: s.delta,
                    delta_pct: s.delta_pct,
                    higher_is_better: s.higher_is_better,
                })
                .collect(),
        })
    })
}

#[tauri::command]
pub fn list_barter_targets(
    state: State<'_, AppState>,
    settlement: Option<String>,
) -> Result<Vec<UiBarterTarget>, String> {
    let s_filter = settlement.as_deref().filter(|s| !s.is_empty() && *s != "all");
    with_db(&state, |store| {
        let list = db_list_barter(store, s_filter, None);
        Ok(list
            .into_iter()
            .map(|t| UiBarterTarget {
                item_id: t.item_id,
                name: t.name,
                rank: normalize_rank_short(&t.rank),
                category: t.category,
                settlement: t.settlement_title,
                settlement_level: t.settlement_required_level,
                icon_url: icon_url(store.meta().realm, &t.icon_path),
            })
            .collect())
    })
}

fn map_barter_node(store: &DatabaseStore, n: &stalzone_db::BarterTreeNode) -> UiBarterTreeNode {
    let (money, trade_coins) =
        n.currency.as_deref().map_or((0, 0), |currency| split_currency(currency, n.cost));
    UiBarterTreeNode {
        item_id: n.item_id.clone(),
        name: n.name.clone(),
        rank: normalize_rank_short(&n.rank),
        icon_url: icon_url(store.meta().realm, &n.icon_path),
        settlement: n.settlement_title.clone(),
        settlement_level: if n.settlement_required_level > 0 {
            Some(n.settlement_required_level)
        } else {
            None
        },
        quantity: n.amount,
        owned: n.owned,
        money,
        trade_coins,
        children: n.children.iter().map(|c| map_barter_node(store, c)).collect(),
    }
}

#[tauri::command]
pub fn calc_barter_tree(
    state: State<'_, AppState>,
    target_id: String,
    owned_item_ids: Vec<String>,
) -> Result<UiBarterTreeResult, String> {
    with_db(&state, |store| {
        let input = BarterTreeInput {
            target_item_id: target_id,
            settlement_id: None,
            offer_index: 0,
            owned_item_ids,
            quantity: 1,
        };
        let res = db_calc_barter(store, &input).map_err(|e| e.to_string())?;
        let shopping_list = res
            .shopping_list
            .into_iter()
            .map(|s| {
                let cat = store
                    .get_item(&s.item_id)
                    .map(|i| group_label(&i.group).to_string())
                    .unwrap_or_default();
                UiShoppingItem {
                    rank: normalize_rank_short(&s.rank),
                    item_id: s.item_id,
                    name: s.name,
                    icon_url: icon_url(store.meta().realm, &s.icon_path),
                    quantity: s.amount,
                    category: cat,
                }
            })
            .collect();
        let settlements_required = res
            .settlements_required
            .into_iter()
            .map(|sr| UiSettlementReq {
                name: sr.title,
                level: sr.required_level,
            })
            .collect();
        Ok(UiBarterTreeResult {
            root: map_barter_node(store, &res.tree),
            total_money: res.total_money,
            total_trade_coins: res.total_trade_coins,
            shopping_list,
            settlements_required,
        })
    })
}

#[tauri::command]
pub fn list_hideout_recipes(state: State<'_, AppState>) -> Result<Vec<UiHideoutRecipe>, String> {
    with_db(&state, |store| {
        let list = db_list_hideout(store, None, None, usize::MAX);
        Ok(list
            .into_iter()
            .map(|r| {
                let first_res = r.results.first();
                let res_name = first_res
                    .map(|x| x.name.clone())
                    .unwrap_or_else(|| trf!("Рецепт {}", "Recipe {}", "Рецепт {}", r.index));
                let res_icon = first_res.map(|x| icon_url(store.meta().realm, &x.icon_path)).unwrap_or_default();
                let res_qty = first_res.map(|x| x.amount).unwrap_or(1);
                let lvl = r.required_perks.values().copied().max().unwrap_or(1);
                UiHideoutRecipe {
                    id: format!("hideout_{}", r.index),
                    name: res_name.clone(),
                    station: if r.bench.is_empty() {
                        r.category
                    } else {
                        r.bench
                    },
                    level: lvl,
                    result_item: res_name,
                    result_rank: first_res.map(|x| normalize_rank_short(&x.rank)).unwrap_or_default(),
                    result_qty: res_qty,
                    energy_cost: r.energy,
                    icon_url: res_icon,
                    ingredients: r
                        .ingredients
                        .into_iter()
                        .map(|i| UiHideoutIngredient {
                            rank: normalize_rank_short(&i.rank),
                            name: i.name,
                            quantity: i.amount,
                            icon_url: icon_url(store.meta().realm, &i.icon_path),
                        })
                        .collect(),
                }
            })
            .collect())
    })
}

#[tauri::command]
pub fn calc_upgrade(
    from_level: u8,
    to_level: u8,
    kind: String,
    tool_price: f64,
    part_price: f64,
) -> Result<UiUpgradeCalcResult, String> {
    let uk = if kind.eq_ignore_ascii_case("artifact") || kind.eq_ignore_ascii_case("artefact") {
        UpgradeKind::Artefact
    } else {
        UpgradeKind::Gear
    };
    let input = UpgradeInput {
        kind: uk,
        tier: UpgradeTier::Master,
        from_level: from_level.min(14),
        to_level: to_level.clamp(1, 15),
        tool_price: tool_price.max(0.0),
        spare_part_price: part_price.max(0.0),
        use_spare_parts: true,
    };
    let res = db_calc_upgrade(&input).map_err(|e| e.to_string())?;
    Ok(UiUpgradeCalcResult {
        from_level: res.from_level,
        to_level: res.to_level,
        kind: if uk == UpgradeKind::Artefact {
            "artifact".to_string()
        } else {
            "gear".to_string()
        },
        expected_attempts: res.expected_attempts,
        p90_attempts: res.p90_attempts,
        guaranteed_max_attempts: res.max_guaranteed_attempts,
        expected_tools: res.expected_tools,
        expected_parts: res.expected_spares,
        expected_cost: res.expected_total_cost,
        p90_cost: res.p90_total_cost,
        steps: res
            .steps
            .into_iter()
            .map(|s| UiUpgradeStep {
                level: s.to_level,
                base_chance_pct: s.base_chance_pct,
                pity_cap: s.pity_attempts,
                expected_tries: s.expected_attempts,
                expected_cost: s.expected_cost,
            })
            .collect(),
    })
}

#[tauri::command]
pub fn calc_sensitivity(
    game: String,
    sens: f64,
    dpi: f64,
) -> Result<UiSensitivityResult, String> {
    let from_game = match game.trim().to_ascii_lowercase().as_str() {
        "cs2" | "csgo" => SensitivityGame::Cs2,
        "valorant" | "val" => SensitivityGame::Valorant,
        "apex" => SensitivityGame::Apex,
        "warzone" | "cod" => SensitivityGame::Warzone,
        "overwatch" | "ow2" | "ow" => SensitivityGame::Overwatch,
        _ => SensitivityGame::Stalzone,
    };
    let res = db_calc_sensitivity(&SensitivityInput {
        from_game,
        to_game: SensitivityGame::Stalzone,
        sensitivity: sens,
        dpi,
        target_dpi: Some(dpi),
    })
    .map_err(|e| e.to_string())?;

    let mut conversions = HashMap::new();
    let mut stalzone_sens = res.converted_sensitivity;
    for g in res.all_games {
        let key = match g.game {
            SensitivityGame::Stalzone => {
                stalzone_sens = g.sensitivity;
                "stalzone"
            }
            SensitivityGame::Cs2 => "cs2",
            SensitivityGame::Valorant => "valorant",
            SensitivityGame::Apex => "apex",
            SensitivityGame::Warzone => "warzone",
            SensitivityGame::Overwatch => "overwatch",
        };
        conversions.insert(key.to_string(), (g.sensitivity * 10000.0).round() / 10000.0);
    }

    Ok(UiSensitivityResult {
        stalzone_sens: (stalzone_sens * 10000.0).round() / 10000.0,
        cm_per_360: (res.cm_per_360 * 100.0).round() / 100.0,
        in_per_360: (res.in_per_360 * 100.0).round() / 100.0,
        conversions,
    })
}

#[tauri::command]
pub fn format_pda_text(segments: Vec<UiPdaSegmentInput>) -> UiPdaFormatResult {
    let mut raw_tagged = String::new();
    let mut plain_text = String::new();
    for seg in &segments {
        plain_text.push_str(&seg.text);
        if let Some(ref col) = seg.color {
            let trimmed = col.trim();
            if !trimmed.is_empty() {
                raw_tagged.push_str(&format!("<color={}>{}</color>", trimmed, seg.text));
                continue;
            }
        }
        raw_tagged.push_str(&seg.text);
    }
    UiPdaFormatResult {
        char_count: plain_text.chars().count(),
        raw_tagged,
        plain_text,
    }
}

#[tauri::command]
pub fn calc_battlepass(params: HashMap<String, f64>) -> UiEconomyResult {
    let current_lvl = params.get("current_level").copied().unwrap_or(1.0).max(0.0);
    let target_lvl = params
        .get("target_level")
        .copied()
        .unwrap_or(500.0)
        .max(current_lvl);
    let pts_per_lvl = params.get("points_per_level").copied().unwrap_or(1000.0).max(1.0);
    let daily_pts = params.get("daily_points").copied().unwrap_or(4500.0).max(1.0);
    let days_left = params.get("days_left").copied().unwrap_or(45.0).max(1.0);

    let levels_needed = (target_lvl - current_lvl).max(0.0);
    let total_points = levels_needed * pts_per_lvl;
    let days_needed = (total_points / daily_pts).ceil();
    let on_track = days_needed <= days_left;

    UiEconomyResult {
        kind: "battlepass".to_string(),
        headline_value: trf!("{:.0} дн.", "{:.0} days", "{:.0} дн.", days_needed),
        headline_label: if on_track {
            tr("Успеешь до конца сезона", "You will make it before the season ends", "Встигнеш до кінця сезону").to_string()
        } else {
            tr("Не успеешь: набирай больше очков в день", "Not enough: earn more points a day", "Не встигнеш: набирай більше очок на день").to_string()
        },
        rows: vec![
            UiEconomyRow {
                label: tr("Осталось уровней", "Levels left", "Залишилося рівнів").to_string(),
                value: format!("{:.0}", levels_needed),
                accent: None,
            },
            UiEconomyRow {
                label: tr("Нужно очков", "Points needed", "Потрібно очок").to_string(),
                value: grouped(total_points),
                accent: Some("gold".to_string()),
            },
            UiEconomyRow {
                label: tr("Чтобы успеть, в день", "Per day to make it", "Щоб устигнути, на день").to_string(),
                value: grouped((total_points / days_left).ceil()),
                accent: Some(if on_track { "ok" } else { "danger" }.to_string()),
            },
            UiEconomyRow {
                label: tr("Уровень к концу сезона", "Level by the season end", "Рівень на кінець сезону").to_string(),
                value: format!("{:.0}", current_lvl + (daily_pts * days_left) / pts_per_lvl),
                accent: Some("ok".to_string()),
            },
        ],
    }
}

#[tauri::command]
pub fn calc_arsenal(params: HashMap<String, f64>) -> UiEconomyResult {
    let current_rep = params.get("current_rep").copied().unwrap_or(0.0).max(0.0);
    let target_rep = params
        .get("target_rep")
        .copied()
        .unwrap_or(10000.0)
        .max(current_rep);
    let rep_per_item = params.get("rep_per_item").copied().unwrap_or(250.0).max(1.0);
    let item_price = params.get("item_price").copied().unwrap_or(180000.0).max(0.0);

    let rep_needed = (target_rep - current_rep).max(0.0);
    let items_needed = (rep_needed / rep_per_item).ceil();
    let total_cost = items_needed * item_price;
    let rub_per_rep = item_price / rep_per_item;

    UiEconomyResult {
        kind: "arsenal".to_string(),
        headline_value: format!("{} ₽", grouped(total_cost)),
        headline_label: trf!(
            "За {} репутации Арсенала",
            "For {} Arsenal reputation",
            "За {} репутації Арсеналу",
            grouped(rep_needed)
        ),
        rows: vec![
            UiEconomyRow {
                label: tr("Нужно репутации", "Reputation needed", "Потрібно репутації").to_string(),
                value: grouped(rep_needed),
                accent: None,
            },
            UiEconomyRow {
                label: tr("Сдать предметов", "Items to hand in", "Здати предметів").to_string(),
                value: grouped(items_needed),
                accent: Some("gold".to_string()),
            },
            UiEconomyRow {
                label: tr("Цена единицы репутации", "Price of one reputation point", "Ціна одиниці репутації").to_string(),
                value: format!("{} ₽", grouped(rub_per_rep)),
                accent: Some(if rub_per_rep <= 900.0 { "ok" } else { "danger" }.to_string()),
            },
        ],
    }
}

#[tauri::command]
pub fn calc_donate(params: HashMap<String, f64>) -> UiEconomyResult {
    let sc_cost = params.get("stalcoins").copied().unwrap_or(1000.0).max(1.0);
    let auction_price = params.get("auction_price").copied().unwrap_or(3500000.0).max(0.0);
    let tax_pct = params.get("auction_tax_pct").copied().unwrap_or(5.0).clamp(0.0, 50.0);
    let bonus_pct = params.get("bonus_pct").copied().unwrap_or(0.0).clamp(0.0, 100.0);

    let net_rub = auction_price * (1.0 - tax_pct / 100.0);
    let effective_sc = sc_cost / (1.0 + bonus_pct / 100.0);
    let rub_per_sc = net_rub / effective_sc;

    UiEconomyResult {
        kind: "donate".to_string(),
        headline_value: format!("{} ₽", grouped(rub_per_sc)),
        headline_label: tr("За 1 STALCOIN после комиссии", "For 1 STALCOIN after the fee", "За 1 STALCOIN після комісії").to_string(),
        rows: vec![
            UiEconomyRow {
                label: tr("Получишь", "You get", "Отримаєш").to_string(),
                value: format!("{} ₽", grouped(net_rub)),
                accent: Some("ok".to_string()),
            },
            UiEconomyRow {
                label: tr("Комиссия аукциона", "Auction fee", "Комісія аукціону").to_string(),
                value: format!("{} ₽", grouped(auction_price - net_rub)),
                accent: Some("danger".to_string()),
            },
            UiEconomyRow {
                label: tr("За 1 000 SC", "For 1,000 SC", "За 1 000 SC").to_string(),
                value: format!("{} ₽", grouped(rub_per_sc * 1000.0)),
                accent: Some("gold".to_string()),
            },
        ],
    }
}

fn load_ui_tier_lists(path: &PathBuf) -> Vec<UiTierList> {
    let Ok(raw) = fs::read_to_string(path) else {
        return Vec::new();
    };
    serde_json::from_str(strip_utf8_bom(&raw)).unwrap_or_default()
}

fn save_ui_tier_lists(path: &PathBuf, list: &[UiTierList]) -> Result<(), String> {
    let json = serde_json::to_string_pretty(list).map_err(|e| e.to_string())?;
    atomic_write_text(path, &json).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn list_tier_lists(state: State<'_, AppState>) -> Vec<UiTierList> {
    load_ui_tier_lists(&state.paths.tier_lists_path)
}

#[tauri::command]
pub fn save_tier_list(
    state: State<'_, AppState>,
    mut tier_list: UiTierList,
) -> Result<UiTierList, String> {
    let mut list = load_ui_tier_lists(&state.paths.tier_lists_path);
    tier_list.updated_at = chrono::Local::now().format("%Y-%m-%d %H:%M").to_string();
    if let Some(pos) = list.iter().position(|t| t.id == tier_list.id) {
        list[pos] = tier_list.clone();
    } else {
        list.insert(0, tier_list.clone());
    }
    save_ui_tier_lists(&state.paths.tier_lists_path, &list)?;
    Ok(tier_list)
}

#[tauri::command]
pub fn delete_tier_list(state: State<'_, AppState>, id: String) -> Result<bool, String> {
    let mut list = load_ui_tier_lists(&state.paths.tier_lists_path);
    let before = list.len();
    list.retain(|t| t.id != id);
    save_ui_tier_lists(&state.paths.tier_lists_path, &list)?;
    Ok(list.len() < before)
}

/// EXBO API key and the region to ask: the given one or the server from settings.
fn api_access(state: &AppState, region: Option<String>) -> (String, String) {
    let cfg = state.config.lock().unwrap();
    (cfg.exbo_api_token.clone(), region.unwrap_or_else(|| cfg.server.clone()))
}

#[tauri::command]
pub async fn exbo_api_auction(
    state: State<'_, AppState>,
    item_id: String,
    region: Option<String>,
) -> Result<UiExboAuctionResult, String> {
    let (token, reg) = api_access(&state, region);
    let item_name = state
        .db
        .read()
        .ok()
        .and_then(|g| g.as_ref().and_then(|s| s.get_item(&item_id).map(|i| i.name.clone())))
        .unwrap_or_else(|| item_id.clone());

    tauri::async_runtime::spawn_blocking(move || match fetch_auction(&reg, &item_id, &token, 20) {
        AuctionResponse::NeedsApiToken { message } => UiExboAuctionResult {
            status: "needs_api_token".to_string(),
            message: Some(message),
            lots: Vec::new(),
        },
        AuctionResponse::Error { message } => UiExboAuctionResult {
            status: "error".to_string(),
            message: Some(message),
            lots: Vec::new(),
        },
        AuctionResponse::Ok { lots, .. } => UiExboAuctionResult {
            status: "ok".to_string(),
            message: None,
            lots: lots
                .into_iter()
                .map(|l| UiAuctionLot {
                    item_id: l.item_id,
                    item_name: item_name.clone(),
                    start_price: l.start_price,
                    buyout_price: l.buyout_price,
                    amount: l.amount,
                    end_time: l.end_time,
                })
                .collect(),
        },
    })
    .await
    .map_err(|e| format!("auction task error: {}", e))
}

#[tauri::command]
pub async fn exbo_api_character(
    state: State<'_, AppState>,
    name: String,
    region: Option<String>,
) -> Result<UiExboCharacterResult, String> {
    let (token, reg) = api_access(&state, region);

    tauri::async_runtime::spawn_blocking(move || match fetch_character(&reg, &name, &token) {
        CharacterResponse::NeedsApiToken { message } => UiExboCharacterResult {
            status: "needs_api_token".to_string(),
            message: Some(message),
            profile: None,
        },
        CharacterResponse::Error { message } => UiExboCharacterResult {
            status: "error".to_string(),
            message: Some(message),
            profile: None,
        },
        CharacterResponse::Ok {
            name,
            alliance,
            clan_name,
            last_login,
            stats,
            ..
        } => {
            let mut kills = 0u64;
            let mut deaths = 0u64;
            let mut playtime_hours = 0.0f64;
            for st in &stats {
                let low = st.id.to_ascii_lowercase();
                if low.contains("kil") && !low.contains("npc") && !low.contains("mut") {
                    kills = st.value.parse().unwrap_or(kills);
                } else if low.contains("dea") {
                    deaths = st.value.parse().unwrap_or(deaths);
                } else if low.contains("pla-tim") || low.contains("playtime") {
                    let ms: f64 = st.value.parse().unwrap_or(0.0);
                    playtime_hours = (ms / 3_600_000.0 * 10.0).round() / 10.0;
                }
            }
            let kd = if deaths > 0 {
                ((kills as f64 / deaths as f64) * 100.0).round() / 100.0
            } else {
                kills as f64
            };
            UiExboCharacterResult {
                status: "ok".to_string(),
                message: None,
                profile: Some(UiCharacterProfile {
                    name,
                    faction: alliance.unwrap_or_else(|| "—".to_string()),
                    clan: clan_name.unwrap_or_else(|| tr("Без клана", "No clan", "Без клану").to_string()),
                    playtime_hours,
                    kd,
                    kills,
                    deaths,
                    last_login: last_login.unwrap_or_else(|| "—".to_string()),
                }),
            }
        }
    })
    .await
    .map_err(|e| format!("character task error: {}", e))
}

// ---------------------------------------------------------------------------
// 4. Map Overlay Controller Commands
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn map_get_state(app: AppHandle, state: State<'_, AppState>) -> MapOverlayState {
    let cfg = state.config.lock().unwrap().clone();
    get_map_state(&app, &cfg, &state.map_tracker)
}

// Off the main thread: building a WebView2 window inside a synchronous command can deadlock.
#[tauri::command(async)]
pub fn map_toggle(app: AppHandle, state: State<'_, AppState>) -> Result<MapOverlayState, String> {
    let cfg = state.config.lock().unwrap().clone();
    toggle_map_overlay(&app, &cfg, &state.paths.web_profile_dir, &state.map_tracker, None)
}

#[tauri::command]
pub fn map_set_click_through(
    app: AppHandle,
    state: State<'_, AppState>,
    enabled: bool,
) -> Result<MapOverlayState, String> {
    let cfg = {
        let mut g = state.config.lock().unwrap();
        g.map_click_through = enabled;
        let _ = persist_config(&g, &state.paths.config_path);
        g.clone()
    };
    Ok(sync_map_window_styles(&app, &cfg, &state.map_tracker, false, false))
}

#[tauri::command]
pub fn map_apply_preset(
    app: AppHandle,
    state: State<'_, AppState>,
    preset: String,
) -> Result<MapOverlayState, String> {
    let clean = match preset.trim().to_ascii_lowercase().as_str() {
        "mini_tr" => "mini_tr",
        "mini_tl" => "mini_tl",
        "custom" => "custom",
        _ => "pda_center",
    };
    let cfg = {
        let mut g = state.config.lock().unwrap();
        g.map_preset = clean.to_string();
        let _ = persist_config(&g, &state.paths.config_path);
        g.clone()
    };
    Ok(sync_map_window_styles(&app, &cfg, &state.map_tracker, true, false))
}

#[tauri::command]
pub fn map_set_opacity(
    app: AppHandle,
    state: State<'_, AppState>,
    opacity: f64,
) -> Result<MapOverlayState, String> {
    let clamped = if opacity.is_finite() {
        opacity.clamp(0.30, 1.0)
    } else {
        0.90
    };
    let cfg = {
        let mut g = state.config.lock().unwrap();
        g.map_opacity = clamped;
        let _ = persist_config(&g, &state.paths.config_path);
        g.clone()
    };
    Ok(sync_map_window_styles(&app, &cfg, &state.map_tracker, false, false))
}

#[tauri::command]
pub fn map_set_url(
    app: AppHandle,
    state: State<'_, AppState>,
    url: String,
) -> Result<MapOverlayState, String> {
    let safe = validate_map_url(&url);
    let cfg = {
        let mut g = state.config.lock().unwrap();
        g.map_url = safe;
        let _ = persist_config(&g, &state.paths.config_path);
        g.clone()
    };
    Ok(sync_map_window_styles(&app, &cfg, &state.map_tracker, false, true))
}

#[tauri::command]
pub fn map_unload_engine(app: AppHandle, state: State<'_, AppState>) -> MapOverlayState {
    let cfg = state.config.lock().unwrap().clone();
    unload_map_engine(&app, &cfg, &state.map_tracker)
}

#[cfg(test)]
mod text_tests {
    use super::*;

    #[test]
    fn numbers_are_grouped_by_thousands() {
        assert_eq!(grouped(0.0), "0");
        assert_eq!(grouped(950.4), "950");
        assert_eq!(grouped(1_840_000.0), "1\u{a0}840\u{a0}000");
        assert_eq!(grouped(-12_500.0), "-12\u{a0}500");
    }

    #[test]
    fn every_opened_cell_counts_as_one_drop() {
        let mv = |bg: &str, border: &str| snowman_core::MoveTrace {
            step: 0,
            cell: 0,
            bg: bg.to_string(),
            border: border.to_string(),
            prob_before: 0.0,
            was_solver_best: false,
        };
        let tracked = vec![
            mv("gray", "gray"),
            mv("gray", "yellow"),
            mv("yellow", "gray"),
            mv("yellow", "gray"),
            mv("gray", "gray"),
            mv("yellow", "gray"),
            mv("yellow", "gray"),
        ];
        let drops = count_drops([(7, tracked.as_slice()), (10, &[][..])].into_iter());
        assert_eq!(
            drops,
            UiDropStats { total: 17, yellow: 8, green: 1, blue: 2, unknown: 6 }
        );
    }

    #[test]
    fn verdict_names_cells_only_when_the_skew_is_real() {
        let mut z = vec![0.0; 30];
        z[8] = 4.0; // third column, second row
        z[0] = 3.0;
        z[29] = 2.0;
        assert!(pattern_verdict(10, 0.001, &z).contains("мало карт"));
        assert!(pattern_verdict(60, 0.4, &z).contains("случайно"));
        assert_eq!(pattern_verdict(60, 0.01, &z), "Чаще всего призы в C2, A1, F5.");
    }
}

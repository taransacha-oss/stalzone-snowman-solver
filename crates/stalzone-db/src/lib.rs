pub mod barter;
pub mod builds;
pub mod compiler;
pub mod exbo_api;
pub mod modules;
pub mod schema;
pub mod search;
pub mod store;
pub mod sync;
pub mod ttk;
pub mod upgrades;
pub mod utilities;

use thiserror::Error;

#[derive(Debug, Error)]
pub enum DbError {
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("Binary serialization error: {0}")]
    Bincode(#[from] bincode::Error),
    #[error("HTTP error: {0}")]
    Http(#[from] reqwest::Error),
    #[error("Parse error: {0}")]
    Parse(String),
    #[error("Invalid snapshot: {0}")]
    InvalidSnapshot(String),
    #[error("Not found: {0}")]
    NotFound(String),
    #[error("Invalid input: {0}")]
    InvalidInput(String),
}

pub type Result<T> = std::result::Result<T, DbError>;

pub use barter::{
    calc_barter_tree, calc_hideout_materials, list_barter_targets, list_hideout_recipes,
    BarterOfferView, BarterTargetSummary, BarterTreeInput, BarterTreeNode, BarterTreeResult,
    HideoutMaterialsResult, HideoutRecipeView, SettlementRequirement, ShoppingListEntry,
};
pub use builds::{
    calc_build, compare_builds, interpolate_artefact_stat, ArtefactSlotBreakdown,
    ArtefactSlotInput, BuildCalcResult, BuildCompareResult, BuildInput, BuildTotals,
    ContaminationChannel, ResolvedStat, StatDelta,
};
pub use compiler::{compile_from_tar_gz, read_snapshot, read_snapshot_bytes, write_snapshot};
pub use exbo_api::{
    fetch_auction, fetch_character, AuctionLot, AuctionPricePoint, AuctionResponse,
    CharacterResponse, CharacterStatEntry,
};
pub use modules::{
    calc_modules, get_compatible_attachments, CompatibleAttachment, ModuleStatComparison,
    ModulesCalcResult,
};
pub use schema::*;
pub use search::{normalize_text, SearchHit, SearchIndex};
pub use store::{
    category_label_ru, delete_build, delete_tier_list, list_saved_builds, list_tier_lists,
    save_build, save_tier_list, DatabaseStore, SavedBuild, TierList, TierRow,
};
pub use sync::{cache_icon, fetch_latest_commit_sha, icon_url, sync_from_github, SyncResult};
pub use ttk::{calc_ttk, piecewise_damage, HitZone, TtkInput, TtkPoint, TtkResult};
pub use upgrades::{
    calc_upgrade, UpgradeInput, UpgradeKind, UpgradeLevelStep, UpgradeResult, UpgradeTier,
};
pub use utilities::{
    calc_arsenal, calc_battlepass, calc_donate, calc_sensitivity, default_pda_presets,
    format_pda_text, ArsenalInput, ArsenalItemEval, ArsenalItemInput, ArsenalResult,
    BattlepassInput, BattlepassResult, ConvertedGameSens, DonateInput, DonateLotEval,
    DonateLotInput, DonateResult, PdaColorPreset, PdaFormatInput, PdaFormatResult, PdaTextSegment,
    SensitivityGame, SensitivityInput, SensitivityResult,
};

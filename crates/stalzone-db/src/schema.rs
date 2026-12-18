//! What a database snapshot holds.
//!
//! Texts come in pairs: the main field (`name`) is Russian in a snapshot file and `*_alt` is English.
//! `DatabaseStore` puts the language the user reads into the main field when it opens a snapshot.

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const EXBO_REPO_OWNER: &str = "EXBO-Studio";
pub const EXBO_REPO_NAME: &str = "stalzone-database";
pub const EXBO_TARBALL_URL: &str =
    "https://codeload.github.com/EXBO-Studio/stalzone-database/tar.gz/refs/heads/main";
pub const EXBO_RAW_BASE: &str =
    "https://raw.githubusercontent.com/EXBO-Studio/stalzone-database/main";
/// v2 added both realms, English texts, catalogue groups and values for upgrade levels.
pub const DB_SCHEMA_VERSION: u32 = 2;

/// EXBO publishes one database for the Russian servers and one for the rest of the world.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
pub enum Realm {
    #[default]
    Ru,
    Global,
}

impl Realm {
    pub const ALL: [Realm; 2] = [Realm::Ru, Realm::Global];

    /// Folder name in the EXBO repository.
    pub fn folder(self) -> &'static str {
        match self {
            Realm::Ru => "ru",
            Realm::Global => "global",
        }
    }

    /// Name of the compiled database next to the app.
    pub fn file_name(self) -> &'static str {
        match self {
            Realm::Ru => "exbo_db_ru.zst",
            Realm::Global => "exbo_db_global.zst",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ExboDatabase {
    pub meta: DbMeta,
    pub items: Vec<ItemRecord>,
    pub barter_settlements: Vec<BarterSettlement>,
    pub hideout_perks: Vec<HideoutPerk>,
    pub hideout_recipes: Vec<HideoutRecipe>,
    pub profile_stats: Vec<ProfileStatDef>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DbMeta {
    pub schema_version: u32,
    pub realm: Realm,
    pub source_repo: String,
    pub commit_sha: String,
    pub built_at_unix: u64,
    pub item_count: usize,
    pub weapon_count: usize,
    pub armor_count: usize,
    pub artefact_count: usize,
    pub container_count: usize,
    pub attachment_count: usize,
    pub bullet_count: usize,
    pub barter_settlement_count: usize,
    pub barter_recipe_count: usize,
    pub hideout_recipe_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ItemRecord {
    pub id: String,
    pub category: String,
    pub top_category: String,
    pub name_key: String,
    pub name: String,
    pub name_alt: String,
    pub rank: String,
    pub status: String,
    pub icon_path: String,
    pub weight: f32,
    pub base_price: f32,
    pub description: String,
    pub description_alt: String,
    /// Catalogue group, for example `weapon/pistol` (see `catalog.rs`).
    pub group: String,
    pub key_values: Vec<KeyValueStat>,
    pub numeric_stats: Vec<NumericStat>,
    pub range_stats: Vec<RangeStat>,
    /// Stats that change with the upgrade level. Empty for items that cannot be upgraded.
    pub level_stats: Vec<LevelStat>,
    pub weapon: Option<WeaponData>,
    pub armor: Option<ArmorData>,
    pub container: Option<ContainerData>,
    pub attachment: Option<AttachmentData>,
    pub bullet: Option<BulletData>,
    pub plate: Option<ArmorPlateData>,
}

impl ItemRecord {
    pub fn is_artefact(&self) -> bool {
        self.top_category == "artefact"
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KeyValueStat {
    pub key: String,
    pub name: String,
    pub name_alt: String,
    pub value_key: String,
    pub value: String,
    pub value_alt: String,
}

/// How the game paints a stat: green for a benefit, red for a harm.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
pub enum Tone {
    #[default]
    Neutral,
    Good,
    Bad,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NumericStat {
    pub key: String,
    pub name: String,
    pub name_alt: String,
    pub value: f32,
    pub formatted: String,
    pub formatted_alt: String,
    pub tone: Tone,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RangeStat {
    pub key: String,
    pub name: String,
    pub name_alt: String,
    pub min: f32,
    pub max: f32,
    pub formatted: String,
    pub formatted_alt: String,
    pub tone: Tone,
}

/// Values of one stat for +0..=+15. A plain number keeps the same value in `min` and `max`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LevelStat {
    pub key: String,
    pub min: [f32; 16],
    pub max: [f32; 16],
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WeaponData {
    pub ammo_type_key: String,
    pub start_damage: f32,
    pub end_damage: f32,
    pub damage_decrease_start: f32,
    pub damage_decrease_end: f32,
    pub max_distance: f32,
    /// Exact start_damage for upgrade levels +0..=+15 (from EXBO _variants)
    pub upgrade_start_damage: [f32; 16],
    /// Exact end_damage for upgrade levels +0..=+15 (from EXBO _variants)
    pub upgrade_end_damage: [f32; 16],
    pub rate_of_fire: f32,
    pub clip_size: u32,
    pub reload_time: f32,
    pub reload_time_tactical: f32,
    pub reload_modifier: f32,
    pub head_multiplier: f32,
    pub limbs_multiplier: f32,
    pub mobs_multiplier: f32,
    pub armor_plate_damage_multiplier: f32,
    pub piercing: f32,
    pub plate_penetrating: f32,
    pub spread: f32,
    pub hip_spread: f32,
    pub recoil: f32,
    pub horizontal_recoil_min: f32,
    pub horizontal_recoil_max: f32,
    pub recoil_gain: f32,
    pub recoil_gain_start: f32,
    pub first_shot_recoil_multiplier: f32,
    pub draw_time: f32,
    pub aim_switch: f32,
    pub speed_modifier: f32,
    pub aiming_speed_modifier: f32,
    pub stabilization: f32,
    pub overheat_limit: u32,
    pub silenced: bool,
    pub pellets: u32,
}

impl Default for WeaponData {
    fn default() -> Self {
        Self {
            ammo_type_key: String::new(),
            start_damage: 0.0,
            end_damage: 0.0,
            damage_decrease_start: 0.0,
            damage_decrease_end: 0.0,
            max_distance: 100.0,
            upgrade_start_damage: [0.0; 16],
            upgrade_end_damage: [0.0; 16],
            rate_of_fire: 600.0,
            clip_size: 30,
            reload_time: 2.5,
            reload_time_tactical: 2.0,
            reload_modifier: 100.0,
            head_multiplier: 1.25,
            limbs_multiplier: 0.8,
            mobs_multiplier: 1.0,
            armor_plate_damage_multiplier: 1.0,
            piercing: 0.0,
            plate_penetrating: 0.0,
            spread: 0.0,
            hip_spread: 0.0,
            recoil: 0.0,
            horizontal_recoil_min: 0.0,
            horizontal_recoil_max: 0.0,
            recoil_gain: 0.0,
            recoil_gain_start: 0.0,
            first_shot_recoil_multiplier: 1.0,
            draw_time: 0.8,
            aim_switch: 0.2,
            speed_modifier: 0.0,
            aiming_speed_modifier: 0.0,
            stabilization: 0.0,
            overheat_limit: 0,
            silenced: false,
            pellets: 1,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArmorData {
    pub bullet_resistance: f32,
    /// Exact bullet_dmg_factor for upgrade levels +0..=+15 (from EXBO _variants)
    pub upgrade_bullet_resistance: [f32; 16],
    pub tear_protection: f32,
    pub explosion_protection: f32,
    pub electro_protection: f32,
    pub burn_protection: f32,
    pub chem_protection: f32,
    pub radiation_protection: f32,
    pub thermal_protection: f32,
    pub bio_protection: f32,
    pub psy_protection: f32,
    pub bleeding_protection: f32,
    pub speed_modifier: f32,
    pub stamina_bonus: f32,
    pub stamina_regen: f32,
    pub carry_weight: f32,
    pub stopping_protection: f32,
    pub regeneration: f32,
    pub periodic_heal: f32,
}

impl Default for ArmorData {
    fn default() -> Self {
        Self {
            bullet_resistance: 0.0,
            upgrade_bullet_resistance: [0.0; 16],
            tear_protection: 0.0,
            explosion_protection: 0.0,
            electro_protection: 0.0,
            burn_protection: 0.0,
            chem_protection: 0.0,
            radiation_protection: 0.0,
            thermal_protection: 0.0,
            bio_protection: 0.0,
            psy_protection: 0.0,
            bleeding_protection: 0.0,
            speed_modifier: 0.0,
            stamina_bonus: 0.0,
            stamina_regen: 0.0,
            carry_weight: 0.0,
            stopping_protection: 0.0,
            regeneration: 0.0,
            periodic_heal: 0.0,
        }
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ContainerData {
    pub is_backpack: bool,
    pub slots: u8,
    pub inner_protection: f32,
    pub effectiveness: f32,
    pub radiation_limit: f32,
    pub bio_limit: f32,
    pub psy_limit: f32,
    pub thermal_limit: f32,
    pub frost_limit: f32,
    pub passive_stats: Vec<NumericStat>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct AttachmentData {
    pub slot_category: String,
    pub modifiers: Vec<NumericStat>,
    pub compatible_weapon_keys: Vec<String>,
    pub compatible_weapon_names: Vec<String>,
    pub clip_size_override: Option<u32>,
    pub reload_time_override: Option<f32>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct BulletData {
    pub damage_modifier_pct: f32,
    pub distance_modifier_pct: f32,
    pub piercing: f32,
    pub plate_penetrating: f32,
    pub armor_plate_damage_pct: f32,
    pub bleeding: f32,
    pub stopping_power: f32,
    pub combustion: f32,
    pub spread_modifier_pct: f32,
    pub recoil_modifier_pct: f32,
    pub horizontal_recoil_modifier_pct: f32,
    pub limbs_damage_modifier_pct: f32,
    pub mobs_damage_modifier_pct: f32,
    pub pellets: u32,
    pub is_pouch: bool,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ArmorPlateData {
    pub armor: f32,
    pub damage_absorption: f32,
    pub durability: f32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterSettlement {
    pub id: String,
    pub key: String,
    pub title: String,
    pub title_alt: String,
    pub recipes: Vec<BarterRecipe>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterRecipe {
    pub settlement_required_level: u32,
    pub item_id: String,
    pub offers: Vec<BarterOffer>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterOffer {
    pub currency: String,
    pub cost: u64,
    pub required_items: Vec<ItemAmount>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ItemAmount {
    pub item_id: String,
    pub amount: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HideoutPerk {
    pub id: String,
    pub name: String,
    pub name_alt: String,
    pub desc: String,
    pub desc_alt: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HideoutRecipe {
    pub bench: String,
    pub category: String,
    pub category_alt: String,
    pub subcategory: String,
    pub subcategory_alt: String,
    pub result: Vec<ItemAmount>,
    pub ingredients: Vec<ItemAmount>,
    pub energy: f32,
    pub required_perks: BTreeMap<String, u32>,
    pub required_features: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProfileStatDef {
    pub id: String,
    pub category: String,
    pub stat_type: String,
    pub name: String,
    pub name_alt: String,
}

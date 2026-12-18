use crate::schema::{BarterOffer, BarterRecipe, BarterSettlement};
use crate::search::normalize_text;
use crate::store::DatabaseStore;
use crate::{DbError, Result};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap, HashSet};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterTargetSummary {
    pub item_id: String,
    pub name_ru: String,
    pub name_en: String,
    pub category: String,
    pub rank: String,
    pub rank_ru: String,
    pub icon_path: String,
    pub settlement_id: String,
    pub settlement_title_ru: String,
    pub settlement_required_level: u32,
    pub offer_count: usize,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct BarterTreeInput {
    pub target_item_id: String,
    #[serde(default)]
    pub settlement_id: Option<String>,
    #[serde(default)]
    pub offer_index: usize,
    #[serde(default)]
    pub owned_item_ids: Vec<String>,
    #[serde(default = "default_qty")]
    pub quantity: u32,
}

fn default_qty() -> u32 {
    1
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterTreeNode {
    pub item_id: String,
    pub name_ru: String,
    pub icon_path: String,
    pub rank: String,
    pub amount: u32,
    pub owned: bool,
    pub is_leaf: bool,
    pub settlement_title_ru: Option<String>,
    pub settlement_required_level: u32,
    pub currency: Option<String>,
    pub cost: u64,
    pub children: Vec<BarterTreeNode>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ShoppingListEntry {
    pub item_id: String,
    pub name_ru: String,
    pub icon_path: String,
    pub rank: String,
    pub amount: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SettlementRequirement {
    pub settlement_id: String,
    pub title_ru: String,
    pub required_level: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterOfferView {
    pub index: usize,
    pub currency: String,
    pub cost: u64,
    pub required_items: Vec<ShoppingListEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarterTreeResult {
    pub target_item_id: String,
    pub target_name_ru: String,
    pub settlement_id: String,
    pub settlement_title_ru: String,
    pub selected_offer_index: usize,
    pub available_offers: Vec<BarterOfferView>,
    pub tree: BarterTreeNode,
    pub total_money: u64,
    pub total_trade_coins: u64,
    pub settlements_required: Vec<SettlementRequirement>,
    pub shopping_list: Vec<ShoppingListEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HideoutRecipeView {
    pub index: usize,
    pub bench: String,
    pub category_ru: String,
    pub subcategory_ru: String,
    pub energy: f32,
    pub required_perks: BTreeMap<String, u32>,
    pub required_features: Vec<String>,
    pub results: Vec<ShoppingListEntry>,
    pub ingredients: Vec<ShoppingListEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HideoutMaterialsResult {
    pub recipe: HideoutRecipeView,
    pub count: u32,
    pub total_energy: f32,
    pub total_ingredients: Vec<ShoppingListEntry>,
}

pub fn list_barter_targets(
    store: &DatabaseStore,
    settlement_id: Option<&str>,
    query: Option<&str>,
) -> Vec<BarterTargetSummary> {
    let q_norm = query.map(normalize_text).unwrap_or_default();
    let mut out = Vec::new();

    for settlement in &store.database().barter_settlements {
        if let Some(sid) = settlement_id {
            if !sid.is_empty() && sid != "all" && settlement.id != sid {
                continue;
            }
        }
        for recipe in &settlement.recipes {
            let item = store.get_item(&recipe.item_id);
            let name_ru = item
                .map(|i| i.name_ru.clone())
                .unwrap_or_else(|| recipe.item_id.clone());
            let name_en = item
                .map(|i| i.name_en.clone())
                .unwrap_or_else(|| recipe.item_id.clone());

            if !q_norm.is_empty() {
                let n_ru = normalize_text(&name_ru);
                let n_en = normalize_text(&name_en);
                if !n_ru.contains(&q_norm)
                    && !n_en.contains(&q_norm)
                    && !recipe.item_id.eq_ignore_ascii_case(&q_norm)
                {
                    continue;
                }
            }

            out.push(BarterTargetSummary {
                item_id: recipe.item_id.clone(),
                name_ru,
                name_en,
                category: item.map(|i| i.category.clone()).unwrap_or_default(),
                rank: item
                    .map(|i| i.rank.clone())
                    .unwrap_or_else(|| "DEFAULT".into()),
                rank_ru: item.map(|i| i.rank_ru.clone()).unwrap_or_default(),
                icon_path: item.map(|i| i.icon_path.clone()).unwrap_or_default(),
                settlement_id: settlement.id.clone(),
                settlement_title_ru: settlement.title_ru.clone(),
                settlement_required_level: recipe.settlement_required_level,
                offer_count: recipe.offers.len(),
            });
        }
    }
    out
}

pub fn calc_barter_tree(store: &DatabaseStore, input: &BarterTreeInput) -> Result<BarterTreeResult> {
    let db = store.database();
    // Build fast index: item_id -> Vec<(&BarterSettlement, &BarterRecipe)>
    let mut recipe_index: HashMap<&str, Vec<(&BarterSettlement, &BarterRecipe)>> = HashMap::new();
    for s in &db.barter_settlements {
        for r in &s.recipes {
            recipe_index.entry(r.item_id.as_str()).or_default().push((s, r));
        }
    }

    let candidates = recipe_index
        .get(input.target_item_id.as_str())
        .ok_or_else(|| {
            DbError::NotFound(format!(
                "No barter recipe found for item {}",
                input.target_item_id
            ))
        })?;

    let (root_settlement, root_recipe) = if let Some(ref sid) = input.settlement_id {
        candidates
            .iter()
            .find(|(s, _)| s.id == *sid)
            .copied()
            .unwrap_or(candidates[0])
    } else {
        candidates[0]
    };

    if root_recipe.offers.is_empty() {
        return Err(DbError::Parse(format!(
            "Barter recipe for {} has no offers",
            input.target_item_id
        )));
    }

    let selected_offer_index = input.offer_index.min(root_recipe.offers.len() - 1);
    let available_offers = root_recipe
        .offers
        .iter()
        .enumerate()
        .map(|(idx, o)| offer_to_view(store, idx, o))
        .collect();

    let owned_set: HashSet<&str> = input.owned_item_ids.iter().map(|s| s.as_str()).collect();
    let qty = input.quantity.max(1);

    let mut total_money = 0u64;
    let mut total_trade_coins = 0u64;
    let mut settlements_req: BTreeMap<String, (String, u32)> = BTreeMap::new();
    let mut leaf_totals: HashMap<String, u32> = HashMap::new();
    let mut visited: HashSet<String> = HashSet::new();

    let tree = resolve_node(
        store,
        &recipe_index,
        &input.target_item_id,
        qty,
        Some((root_settlement, root_recipe, selected_offer_index)),
        &owned_set,
        &mut visited,
        0,
        &mut total_money,
        &mut total_trade_coins,
        &mut settlements_req,
        &mut leaf_totals,
    );

    let mut shopping_list: Vec<ShoppingListEntry> = leaf_totals
        .into_iter()
        .map(|(item_id, amount)| make_entry(store, &item_id, amount))
        .collect();
    shopping_list.sort_by(|a, b| b.amount.cmp(&a.amount).then_with(|| a.name_ru.cmp(&b.name_ru)));

    let settlements_required = settlements_req
        .into_iter()
        .map(|(settlement_id, (title_ru, required_level))| SettlementRequirement {
            settlement_id,
            title_ru,
            required_level,
        })
        .collect();

    let target_name_ru = store
        .get_item(&input.target_item_id)
        .map(|i| i.name_ru.clone())
        .unwrap_or_else(|| input.target_item_id.clone());

    Ok(BarterTreeResult {
        target_item_id: input.target_item_id.clone(),
        target_name_ru,
        settlement_id: root_settlement.id.clone(),
        settlement_title_ru: root_settlement.title_ru.clone(),
        selected_offer_index,
        available_offers,
        tree,
        total_money,
        total_trade_coins,
        settlements_required,
        shopping_list,
    })
}

#[allow(clippy::too_many_arguments)]
fn resolve_node(
    store: &DatabaseStore,
    recipe_index: &HashMap<&str, Vec<(&BarterSettlement, &BarterRecipe)>>,
    item_id: &str,
    amount: u32,
    forced_root: Option<(&BarterSettlement, &BarterRecipe, usize)>,
    owned_set: &HashSet<&str>,
    visited: &mut HashSet<String>,
    depth: usize,
    total_money: &mut u64,
    total_trade_coins: &mut u64,
    settlements_req: &mut BTreeMap<String, (String, u32)>,
    leaf_totals: &mut HashMap<String, u32>,
) -> BarterTreeNode {
    let item = store.get_item(item_id);
    let name_ru = item
        .map(|i| i.name_ru.clone())
        .unwrap_or_else(|| item_id.to_string());
    let icon_path = item.map(|i| i.icon_path.clone()).unwrap_or_default();
    let rank = item
        .map(|i| i.rank.clone())
        .unwrap_or_else(|| "DEFAULT".into());

    // Prune already-owned prerequisite branches (never prune depth 0 target itself)
    if depth > 0 && owned_set.contains(item_id) {
        return BarterTreeNode {
            item_id: item_id.to_string(),
            name_ru,
            icon_path,
            rank,
            amount,
            owned: true,
            is_leaf: true,
            settlement_title_ru: None,
            settlement_required_level: 0,
            currency: None,
            cost: 0,
            children: Vec::new(),
        };
    }

    let picked: Option<(&BarterSettlement, &BarterRecipe, usize)> = if let Some(fr) = forced_root {
        Some(fr)
    } else if depth < 14 && !visited.contains(item_id) {
        recipe_index
            .get(item_id)
            .and_then(|cands| cands.first())
            .filter(|(_, r)| !r.offers.is_empty())
            .map(|&(s, r)| (s, r, 0usize))
    } else {
        None
    };

    let Some((settlement, recipe, offer_idx)) = picked else {
        *leaf_totals.entry(item_id.to_string()).or_insert(0) += amount;
        return BarterTreeNode {
            item_id: item_id.to_string(),
            name_ru,
            icon_path,
            rank,
            amount,
            owned: false,
            is_leaf: true,
            settlement_title_ru: None,
            settlement_required_level: 0,
            currency: None,
            cost: 0,
            children: Vec::new(),
        };
    };

    let offer = &recipe.offers[offer_idx.min(recipe.offers.len() - 1)];
    let scaled_cost = offer.cost.saturating_mul(amount as u64);
    if offer.currency == "sleeves" {
        *total_trade_coins = total_trade_coins.saturating_add(scaled_cost);
    } else {
        *total_money = total_money.saturating_add(scaled_cost);
    }

    settlements_req
        .entry(settlement.id.clone())
        .and_modify(|(_, lvl)| *lvl = (*lvl).max(recipe.settlement_required_level))
        .or_insert_with(|| (settlement.title_ru.clone(), recipe.settlement_required_level));

    visited.insert(item_id.to_string());
    let mut children = Vec::with_capacity(offer.required_items.len());
    for req in &offer.required_items {
        let child_amt = req.amount.saturating_mul(amount);
        let child = resolve_node(
            store,
            recipe_index,
            &req.item_id,
            child_amt,
            None,
            owned_set,
            visited,
            depth + 1,
            total_money,
            total_trade_coins,
            settlements_req,
            leaf_totals,
        );
        children.push(child);
    }
    visited.remove(item_id);

    BarterTreeNode {
        item_id: item_id.to_string(),
        name_ru,
        icon_path,
        rank,
        amount,
        owned: false,
        is_leaf: false,
        settlement_title_ru: Some(settlement.title_ru.clone()),
        settlement_required_level: recipe.settlement_required_level,
        currency: Some(offer.currency.clone()),
        cost: scaled_cost,
        children,
    }
}

fn offer_to_view(store: &DatabaseStore, index: usize, offer: &BarterOffer) -> BarterOfferView {
    let required_items = offer
        .required_items
        .iter()
        .map(|req| make_entry(store, &req.item_id, req.amount))
        .collect();
    BarterOfferView {
        index,
        currency: offer.currency.clone(),
        cost: offer.cost,
        required_items,
    }
}

fn make_entry(store: &DatabaseStore, item_id: &str, amount: u32) -> ShoppingListEntry {
    let item = store.get_item(item_id);
    ShoppingListEntry {
        item_id: item_id.to_string(),
        name_ru: item
            .map(|i| i.name_ru.clone())
            .unwrap_or_else(|| item_id.to_string()),
        icon_path: item.map(|i| i.icon_path.clone()).unwrap_or_default(),
        rank: item
            .map(|i| i.rank.clone())
            .unwrap_or_else(|| "DEFAULT".into()),
        amount,
    }
}

pub fn list_hideout_recipes(
    store: &DatabaseStore,
    bench: Option<&str>,
    query: Option<&str>,
    limit: usize,
) -> Vec<HideoutRecipeView> {
    let limit = limit.clamp(1, 500);
    let q_norm = query.map(normalize_text).unwrap_or_default();
    let bench_norm = bench
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty() && s != "all");

    let mut out = Vec::new();
    for (index, r) in store.database().hideout_recipes.iter().enumerate() {
        if let Some(ref b) = bench_norm {
            if r.bench.to_ascii_lowercase() != *b {
                continue;
            }
        }
        let results: Vec<ShoppingListEntry> = r
            .result
            .iter()
            .map(|x| make_entry(store, &x.item_id, x.amount))
            .collect();
        let ingredients: Vec<ShoppingListEntry> = r
            .ingredients
            .iter()
            .map(|x| make_entry(store, &x.item_id, x.amount))
            .collect();

        if !q_norm.is_empty() {
            let matches_res = results
                .iter()
                .any(|e| normalize_text(&e.name_ru).contains(&q_norm));
            let matches_cat = normalize_text(&r.category_ru).contains(&q_norm)
                || normalize_text(&r.subcategory_ru).contains(&q_norm);
            if !matches_res && !matches_cat {
                continue;
            }
        }

        out.push(HideoutRecipeView {
            index,
            bench: r.bench.clone(),
            category_ru: r.category_ru.clone(),
            subcategory_ru: r.subcategory_ru.clone(),
            energy: r.energy,
            required_perks: r.required_perks.clone(),
            required_features: r.required_features.clone(),
            results,
            ingredients,
        });
        if out.len() >= limit {
            break;
        }
    }
    out
}

pub fn calc_hideout_materials(
    store: &DatabaseStore,
    recipe_index: usize,
    count: u32,
) -> Result<HideoutMaterialsResult> {
    let r = store
        .database()
        .hideout_recipes
        .get(recipe_index)
        .ok_or_else(|| DbError::NotFound(format!("Hideout recipe index {recipe_index} not found")))?;
    let count = count.max(1);
    let results = r
        .result
        .iter()
        .map(|x| make_entry(store, &x.item_id, x.amount))
        .collect();
    let ingredients = r
        .ingredients
        .iter()
        .map(|x| make_entry(store, &x.item_id, x.amount))
        .collect();
    let total_ingredients = r
        .ingredients
        .iter()
        .map(|x| make_entry(store, &x.item_id, x.amount.saturating_mul(count)))
        .collect();

    Ok(HideoutMaterialsResult {
        recipe: HideoutRecipeView {
            index: recipe_index,
            bench: r.bench.clone(),
            category_ru: r.category_ru.clone(),
            subcategory_ru: r.subcategory_ru.clone(),
            energy: r.energy,
            required_perks: r.required_perks.clone(),
            required_features: r.required_features.clone(),
            results,
            ingredients,
        },
        count,
        total_energy: r.energy * (count as f32),
        total_ingredients,
    })
}

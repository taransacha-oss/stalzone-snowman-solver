//! Where an item comes from and what it is needed for, taken from the game's own recipes.

use crate::schema::{BarterOffer, ItemAmount};
use crate::store::DatabaseStore;
use app_i18n::tr;

#[derive(Debug, Clone)]
pub struct BarterSource {
    /// Several factions may give the same deal.
    pub places: Vec<String>,
    pub required_level: u32,
    pub offers: Vec<BarterOffer>,
}

#[derive(Debug, Clone)]
pub struct CraftSource {
    pub bench: &'static str,
    pub amount: u32,
    /// Hideout skill and its level.
    pub perks: Vec<(String, u32)>,
    pub energy: f32,
    pub ingredients: Vec<ItemAmount>,
}

#[derive(Debug, Clone, Default)]
pub struct ItemSources {
    pub barter: Vec<BarterSource>,
    pub crafts: Vec<CraftSource>,
    /// Items that some barter deal gives for this one.
    pub barter_uses: Vec<String>,
    /// Items crafted from this one in the hideout.
    pub craft_uses: Vec<String>,
}

pub fn bench_label(bench: &str) -> &'static str {
    match bench {
        "workbench" => tr("Верстак", "Workbench", "Верстат"),
        "laboratory_table" => tr("Лабораторный стол", "Laboratory table", "Лабораторний стіл"),
        "kitchen_table" => tr("Кухонный стол", "Kitchen table", "Кухонний стіл"),
        _ => tr("Убежище", "Hideout", "Сховище"),
    }
}

/// Items that bind to the character when received cannot be sold or handed over.
pub fn is_tradable(status: &str) -> bool {
    !status.ends_with("_ON_GET")
}

fn same_offers(a: &[BarterOffer], b: &[BarterOffer]) -> bool {
    a.len() == b.len()
        && a.iter().zip(b).all(|(x, y)| {
            x.currency == y.currency
                && x.cost == y.cost
                && x.required_items.len() == y.required_items.len()
                && x.required_items
                    .iter()
                    .zip(&y.required_items)
                    .all(|(i, j)| i.item_id == j.item_id && i.amount == j.amount)
        })
}

pub fn item_sources(store: &DatabaseStore, item_id: &str) -> ItemSources {
    let db = store.database();
    let mut out = ItemSources::default();
    let push_once = |list: &mut Vec<String>, id: &str| {
        if !list.iter().any(|x| x == id) {
            list.push(id.to_string());
        }
    };

    for settlement in &db.barter_settlements {
        for recipe in &settlement.recipes {
            if recipe.item_id == item_id {
                let same = out.barter.iter_mut().find(|s| {
                    s.required_level == recipe.settlement_required_level
                        && same_offers(&s.offers, &recipe.offers)
                });
                match same {
                    Some(s) if s.places.contains(&settlement.title) => {}
                    Some(s) => s.places.push(settlement.title.clone()),
                    None => out.barter.push(BarterSource {
                        places: vec![settlement.title.clone()],
                        required_level: recipe.settlement_required_level,
                        offers: recipe.offers.clone(),
                    }),
                }
            }
            let needs = |o: &BarterOffer| o.required_items.iter().any(|x| x.item_id == item_id);
            if recipe.offers.iter().any(needs) {
                push_once(&mut out.barter_uses, &recipe.item_id);
            }
        }
    }

    for recipe in &db.hideout_recipes {
        if let Some(made) = recipe.result.iter().find(|x| x.item_id == item_id) {
            out.crafts.push(CraftSource {
                bench: bench_label(&recipe.bench),
                amount: made.amount,
                perks: recipe
                    .required_perks
                    .iter()
                    .map(|(id, level)| {
                        let perk = db.hideout_perks.iter().find(|p| p.id == *id);
                        (perk.map_or_else(|| id.clone(), |p| p.name.clone()), *level)
                    })
                    .collect(),
                energy: recipe.energy,
                ingredients: recipe.ingredients.clone(),
            });
        }
        if recipe.ingredients.iter().any(|x| x.item_id == item_id) {
            for made in &recipe.result {
                push_once(&mut out.craft_uses, &made.item_id);
            }
        }
    }
    out
}

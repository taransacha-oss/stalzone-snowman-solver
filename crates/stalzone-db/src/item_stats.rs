//! Item stats for a chosen upgrade level and artefact quality, formatted the way the game shows them.

use crate::builds::interpolate_artefact_stat;
use crate::localize::reformat;
use crate::schema::{ItemRecord, RangeStat, Tone};

/// Shown in the header of an item card, or meaningless outside the game.
const HIDDEN_KEYS: [&str; 4] = [
    "core.tooltip.info.category",
    "core.tooltip.info.rank",
    "core.quality.common",
    "stalker.tooltip.artefact.info.freshness",
];

#[derive(Debug, Clone, PartialEq)]
pub struct StatLine {
    pub key: String,
    pub name: String,
    pub value: String,
    /// The same value as a number, for comparing items.
    pub number: Option<f32>,
    pub tone: Tone,
    /// Differs from the same item at +0 (and at 100% quality for an artefact).
    pub changed: bool,
}

/// Weapons, armor and artefacts go up to +15, everything else stays as it is.
pub fn is_upgradable(item: &ItemRecord) -> bool {
    !item.level_stats.is_empty()
}

pub fn stats_at(item: &ItemRecord, level: u8, quality_pct: f32) -> Vec<StatLine> {
    let mut out: Vec<StatLine> = Vec::new();
    for stat in &item.numeric_stats {
        let value = number_at(item, &stat.key, level).unwrap_or(stat.value);
        let text = if value == stat.value {
            stat.formatted.clone()
        } else {
            reformat(&stat.formatted, &[value])
        };
        out.push(StatLine {
            key: stat.key.clone(),
            name: stat.name.clone(),
            changed: text != stat.formatted,
            // "0/30" is an empty magazine or container in the game: only its size matters here.
            value: text.strip_prefix("0/").map(str::to_string).unwrap_or(text),
            number: Some(value),
            tone: stat.tone,
        });
    }
    for stat in &item.range_stats {
        let (value, number) = range_at(item, stat, level, quality_pct);
        out.push(StatLine {
            key: stat.key.clone(),
            name: stat.name.clone(),
            changed: value != range_at(item, stat, 0, 100.0).0,
            value,
            number: Some(number),
            tone: stat.tone,
        });
    }
    for pair in &item.key_values {
        if !pair.value.is_empty() && !HIDDEN_KEYS.contains(&pair.key.as_str()) {
            out.push(StatLine {
                key: pair.key.clone(),
                name: pair.name.clone(),
                value: pair.value.clone(),
                number: None,
                tone: Tone::Neutral,
                changed: false,
            });
        }
    }
    out
}

fn number_at(item: &ItemRecord, key: &str, level: u8) -> Option<f32> {
    let stat = item.level_stats.iter().find(|s| s.key == key)?;
    Some(stat.max[level.min(15) as usize])
}

fn range_at(item: &ItemRecord, stat: &RangeStat, level: u8, quality_pct: f32) -> (String, f32) {
    if item.is_artefact() && stat.tone != Tone::Neutral {
        let one = stat.formatted.trim_matches(['[', ']']);
        let one = one.split(';').next().unwrap_or(one).trim();
        let value = interpolate_artefact_stat(stat, quality_pct, level);
        return (reformat(one, &[value]), value);
    }
    match item.level_stats.iter().find(|s| s.key == stat.key) {
        Some(s) => {
            let i = level.min(15) as usize;
            (reformat(&stat.formatted, &[s.min[i], s.max[i]]), s.max[i])
        }
        None => (stat.formatted.clone(), stat.max),
    }
}

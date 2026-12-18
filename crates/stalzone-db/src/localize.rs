//! Puts the language the user reads into the main text fields of a loaded database.
//!
//! EXBO ships Russian and English texts. Ukrainian stat labels come from `labels_uk.tsv`;
//! item names have no Ukrainian version in the game, so they stay Russian or English.

use crate::schema::{ExboDatabase, KeyValueStat, NumericStat, RangeStat};
use app_i18n::Lang;
use std::collections::HashMap;
use std::mem::swap;
use std::sync::OnceLock;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct TextPrefs {
    /// Language of stat labels, units and settlements.
    pub labels: Lang,
    /// Item names and descriptions in English instead of Russian.
    pub english_names: bool,
}

fn uk_labels() -> &'static HashMap<&'static str, &'static str> {
    static MAP: OnceLock<HashMap<&'static str, &'static str>> = OnceLock::new();
    MAP.get_or_init(|| {
        include_str!("labels_uk.tsv")
            .lines()
            .filter_map(|line| line.split_once('\t'))
            .collect()
    })
}

/// Ukrainian label, or the Russian one when the dictionary has no entry yet.
pub fn uk_label(ru: &str) -> String {
    uk_labels().get(ru.trim()).copied().unwrap_or(ru).to_string()
}

pub fn has_uk_label(ru: &str) -> bool {
    uk_labels().contains_key(ru.trim())
}

fn uk_units(text: &str) -> String {
    let mut out = text
        .replace("выстр/мин", "постр/хв")
        .replace("уд/мин", "уд/хв")
        .replace(" мин", " хв")
        .replace(" ед", " од");
    if let Some(hours) = out.strip_suffix(" ч") {
        out = format!("{hours} год");
    }
    out
}

/// Descriptions carry the game's own marks: `\\n` and `@@` for a new line, `§6` or `§#EEEEEE` for a color.
fn plain_text(text: &str) -> String {
    let text = text.replace("\\n", "\n").replace("@@", "\n");
    let mut parts = text.split('§');
    let mut out = parts.next().unwrap_or_default().to_string();
    for part in parts {
        let code = if part.starts_with('#') { 7 } else { 1 };
        out.extend(part.chars().skip(code));
    }
    let lines: Vec<&str> = out.lines().map(str::trim).collect();
    let mut clean = lines.join("\n");
    while clean.contains("\n\n\n") {
        clean = clean.replace("\n\n\n", "\n\n");
    }
    clean.trim().to_string()
}

/// The game writes "33.8 unit(s)"; the bare number reads better.
fn en_units(text: &str) -> String {
    text.replace(" unit(s)", "")
}

struct Labels(Lang);

impl Labels {
    fn name(&self, main: &mut String, alt: &mut String) {
        match self.0 {
            Lang::Ru => {}
            Lang::En => swap(main, alt),
            Lang::Uk => *main = uk_label(main),
        }
    }

    fn formatted(&self, main: &mut String, alt: &mut String) {
        match self.0 {
            Lang::Ru => {}
            Lang::En => {
                swap(main, alt);
                *main = en_units(main);
            }
            Lang::Uk => *main = uk_units(main),
        }
    }

    fn numeric(&self, s: &mut NumericStat) {
        self.name(&mut s.name, &mut s.name_alt);
        self.formatted(&mut s.formatted, &mut s.formatted_alt);
    }

    fn range(&self, s: &mut RangeStat) {
        self.name(&mut s.name, &mut s.name_alt);
        self.formatted(&mut s.formatted, &mut s.formatted_alt);
    }

    fn key_value(&self, s: &mut KeyValueStat) {
        self.name(&mut s.name, &mut s.name_alt);
        self.name(&mut s.value, &mut s.value_alt);
    }
}

pub fn localize(db: &mut ExboDatabase, prefs: TextPrefs) {
    let labels = Labels(prefs.labels);
    for item in &mut db.items {
        if prefs.english_names {
            swap(&mut item.name, &mut item.name_alt);
            swap(&mut item.description, &mut item.description_alt);
        }
        item.description = plain_text(&item.description);
        if prefs.labels == Lang::Ru {
            continue;
        }
        item.key_values.iter_mut().for_each(|s| labels.key_value(s));
        item.numeric_stats.iter_mut().for_each(|s| labels.numeric(s));
        item.range_stats.iter_mut().for_each(|s| labels.range(s));
        if let Some(a) = &mut item.attachment {
            a.modifiers.iter_mut().for_each(|s| labels.numeric(s));
        }
        if let Some(c) = &mut item.container {
            c.passive_stats.iter_mut().for_each(|s| labels.numeric(s));
        }
    }
    for s in &mut db.barter_settlements {
        labels.name(&mut s.title, &mut s.title_alt);
    }
    for p in &mut db.hideout_perks {
        labels.name(&mut p.name, &mut p.name_alt);
    }
    for r in &mut db.hideout_recipes {
        labels.name(&mut r.category, &mut r.category_alt);
        labels.name(&mut r.subcategory, &mut r.subcategory_alt);
    }
}

/// Puts new numbers into a ready text: `33,9 ед` with 42.375 gives `42,38 ед`.
/// Sign, decimal separator and units stay as they were. A template without a separator
/// gets the one of the interface language.
pub fn reformat(template: &str, values: &[f32]) -> String {
    let comma = match template.find(['.', ',']) {
        Some(i) => template[i..].starts_with(','),
        None => app_i18n::lang() != Lang::En,
    };
    let mut values = values.iter();
    let mut out = String::with_capacity(template.len());
    let mut rest = template;
    while let Some(start) = rest.find(|c: char| c.is_ascii_digit()) {
        let len = rest[start..]
            .char_indices()
            .find(|&(i, c)| {
                let separator = (c == ',' || c == '.')
                    && rest[start + i + 1..].starts_with(|n: char| n.is_ascii_digit());
                !c.is_ascii_digit() && !separator
            })
            .map_or(rest.len() - start, |(i, _)| i);
        let number = &rest[start..start + len];
        let mut prefix = &rest[..start];
        match values.next() {
            Some(&v) => {
                let plus = prefix.ends_with('+');
                prefix = prefix.trim_end_matches(['+', '-']);
                out.push_str(prefix);
                let mut text = format!("{v:.2}");
                if text.contains('.') {
                    text.truncate(text.trim_end_matches('0').trim_end_matches('.').len());
                }
                if plus && v >= 0.0 {
                    out.push('+');
                }
                out.push_str(&if comma { text.replace('.', ",") } else { text });
            }
            None => {
                out.push_str(prefix);
                out.push_str(number);
            }
        }
        rest = &rest[start + len..];
    }
    out.push_str(rest);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn new_numbers_keep_sign_separator_and_units() {
        assert_eq!(reformat("33,9 ед", &[42.375]), "42,38 ед");
        assert_eq!(reformat("33.9", &[42.0]), "42");
        assert_eq!(reformat("+11,6%", &[20.3]), "+20,3%");
        assert_eq!(reformat("[-25,6; -21,76]", &[-33.28, -28.288]), "[-33,28; -28,29]");
        assert_eq!(reformat("10 м", &[16.75]), "16,75 м");
        assert_eq!(reformat("247", &[302.29]), "302,29");
    }

    #[test]
    fn descriptions_lose_the_marks_of_the_game() {
        assert_eq!(plain_text("Раз.\\n\\n\\nДва. @@§2Предмет для бартера"), "Раз.\n\nДва.\nПредмет для бартера");
        assert_eq!(plain_text("§#EEEEEEСхрон §6тут"), "Схрон тут");
    }

    #[test]
    fn ukrainian_units_and_labels() {
        assert_eq!(uk_units("800 выстр/мин"), "800 постр/хв");
        assert_eq!(uk_units("6 ч"), "6 год");
        assert_eq!(uk_label("Урон"), "Шкода");
        assert_eq!(uk_label("Чего нет в словаре"), "Чего нет в словаре");
    }
}

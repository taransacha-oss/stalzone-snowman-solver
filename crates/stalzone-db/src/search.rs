use crate::schema::{ExboDatabase, ItemRecord};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SearchHit {
    pub id: String,
    pub name_ru: String,
    pub name_en: String,
    pub category: String,
    pub top_category: String,
    pub rank: String,
    pub rank_ru: String,
    pub icon_path: String,
    pub weight: f32,
    pub score: i32,
}

#[derive(Debug, Clone)]
struct SearchEntry {
    index: usize,
    id_norm: String,
    name_ru_norm: String,
    name_en_norm: String,
    name_ru_mask: u64,
    name_en_mask: u64,
    category_norm: String,
    top_category_norm: String,
    rank_norm: String,
    rank_ru_norm: String,
    rank_priority: i32,
}

#[derive(Debug, Clone)]
pub struct SearchIndex {
    entries: Vec<SearchEntry>,
}

#[inline]
fn char_bitmask(s: &str) -> u64 {
    let mut mask = 0u64;
    for ch in s.chars() {
        let b = match ch {
            'a'..='z' => (ch as u32) - ('a' as u32),
            '0'..='9' => 26 + (ch as u32) - ('0' as u32),
            'а'..='я' => 36 + ((ch as u32) - ('а' as u32)) % 28,
            _ => continue,
        };
        mask |= 1u64 << (b & 63);
    }
    mask
}

/// Normalize Russian/English text: lowercase, `ё -> е`, strip guillemets/quotes, collapse whitespace.
pub fn normalize_text(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut prev_space = true;
    for ch in input.chars() {
        let mapped = match ch {
            'Ё' | 'ё' => 'е',
            '«' | '»' | '"' | '\'' | '`' => ' ',
            c if c.is_whitespace() => ' ',
            c => {
                // Fast ASCII lowercase or Unicode lowercase
                if c.is_ascii() {
                    c.to_ascii_lowercase()
                } else {
                    for lc in c.to_lowercase() {
                        if lc == 'ё' {
                            out.push('е');
                        } else {
                            out.push(lc);
                        }
                    }
                    prev_space = false;
                    continue;
                }
            }
        };
        if mapped == ' ' {
            if !prev_space {
                out.push(' ');
                prev_space = true;
            }
        } else {
            out.push(mapped);
            prev_space = false;
        }
    }
    if out.ends_with(' ') {
        out.pop();
    }
    out
}

fn rank_priority(rank: &str) -> i32 {
    match rank {
        "RANK_LEGEND" => 6,
        "RANK_MASTER" => 5,
        "RANK_VETERAN" => 4,
        "RANK_STALKER" => 3,
        "RANK_NEWBIE" => 2,
        "QUEST_ITEM" => 1,
        _ => 0,
    }
}

impl SearchIndex {
    pub fn build(db: &ExboDatabase) -> Self {
        let entries = db
            .items
            .iter()
            .enumerate()
            .map(|(index, item)| {
                let name_ru_norm = normalize_text(&item.name_ru);
                let name_en_norm = normalize_text(&item.name_en);
                let name_ru_mask = char_bitmask(&name_ru_norm);
                let name_en_mask = char_bitmask(&name_en_norm);
                SearchEntry {
                    index,
                    id_norm: item.id.to_ascii_lowercase(),
                    name_ru_norm,
                    name_en_norm,
                    name_ru_mask,
                    name_en_mask,
                    category_norm: item.category.to_ascii_lowercase(),
                    top_category_norm: item.top_category.to_ascii_lowercase(),
                    rank_norm: item.rank.to_ascii_lowercase(),
                    rank_ru_norm: normalize_text(&item.rank_ru),
                    rank_priority: rank_priority(&item.rank),
                }
            })
            .collect();
        Self { entries }
    }

    pub fn search(
        &self,
        db: &ExboDatabase,
        query: &str,
        category_filter: Option<&str>,
        rank_filter: Option<&str>,
        limit: usize,
    ) -> Vec<SearchHit> {
        let limit = limit.clamp(1, 500);
        let q_norm = normalize_text(query);
        let cat_norm = category_filter
            .map(|s| s.trim().to_ascii_lowercase())
            .filter(|s| !s.is_empty() && s != "all");
        let rank_norm = rank_filter
            .map(|s| s.trim().to_ascii_lowercase())
            .filter(|s| !s.is_empty() && s != "all");

        let tokens: Vec<(&str, u64)> = q_norm
            .split_whitespace()
            .map(|t| (t, char_bitmask(t)))
            .collect();

        let mut scored: Vec<(i32, i32, usize)> = Vec::with_capacity(64);

        for entry in &self.entries {
            if let Some(ref cf) = cat_norm {
                let matches_cat = if cf.contains('/') {
                    entry.category_norm == *cf || entry.category_norm.starts_with(cf.as_str())
                } else {
                    entry.top_category_norm == *cf || entry.category_norm.starts_with(cf.as_str())
                };
                if !matches_cat {
                    continue;
                }
            }

            if let Some(ref rf) = rank_norm {
                if entry.rank_norm != *rf && entry.rank_ru_norm != *rf {
                    continue;
                }
            }

            if tokens.is_empty() {
                scored.push((entry.rank_priority * 10, entry.rank_priority, entry.index));
                continue;
            }

            let score = score_entry(entry, &q_norm, &tokens);
            if score > 0 {
                scored.push((score, entry.rank_priority, entry.index));
            }
        }

        scored.sort_unstable_by(|a, b| {
            b.0.cmp(&a.0)
                .then_with(|| b.1.cmp(&a.1))
                .then_with(|| a.2.cmp(&b.2))
        });
        scored.truncate(limit);

        scored
            .into_iter()
            .map(|(score, _, idx)| to_hit(&db.items[idx], score))
            .collect()
    }
}

fn to_hit(item: &ItemRecord, score: i32) -> SearchHit {
    SearchHit {
        id: item.id.clone(),
        name_ru: item.name_ru.clone(),
        name_en: item.name_en.clone(),
        category: item.category.clone(),
        top_category: item.top_category.clone(),
        rank: item.rank.clone(),
        rank_ru: item.rank_ru.clone(),
        icon_path: item.icon_path.clone(),
        weight: item.weight,
        score,
    }
}

#[inline]
fn score_entry(entry: &SearchEntry, q_norm: &str, tokens: &[(&str, u64)]) -> i32 {
    if entry.id_norm == q_norm {
        return 1000;
    }
    if entry.name_ru_norm == q_norm || entry.name_en_norm == q_norm {
        return 950 + entry.rank_priority;
    }

    let mut total = 0i32;
    for &(tok, tok_mask) in tokens {
        let mut best_tok = 0i32;

        if (entry.name_ru_mask & tok_mask) == tok_mask {
            best_tok = best_tok.max(score_field(&entry.name_ru_norm, tok, 0));
        }
        if best_tok < 800 && (entry.name_en_mask & tok_mask) == tok_mask {
            best_tok = best_tok.max(score_field(&entry.name_en_norm, tok, -10));
        }
        if best_tok == 0 && entry.id_norm.starts_with(tok) {
            best_tok = 680;
        }
        if best_tok == 0 && (entry.category_norm.contains(tok) || entry.rank_ru_norm.starts_with(tok))
        {
            best_tok = 400;
        }

        if best_tok == 0 {
            return 0;
        }
        total += best_tok;
    }

    if entry.name_ru_norm.starts_with(q_norm) || entry.name_en_norm.starts_with(q_norm) {
        total += 150;
    }
    total + entry.rank_priority * 2
}

fn score_field(field: &str, token: &str, penalty: i32) -> i32 {
    if field.is_empty() {
        return 0;
    }
    if field == token {
        return (880 + penalty).max(1);
    }
    if field.starts_with(token) {
        return (800 + penalty).max(1);
    }
    if let Some(pos) = field.find(token) {
        // Word boundary bonus
        let word_start = field[..pos].ends_with(|c: char| !c.is_alphanumeric());
        let base = if word_start { 720 } else { 600 };
        let pos_pen = (pos.min(40) as i32) * 2;
        return (base - pos_pen + penalty).max(1);
    }
    // Fuzzy subsequence match for typos / abbreviations (e.g. "ак15", "сбп", "брг")
    if token.chars().count() >= 2 {
        if let Some(gaps) = subsequence_gaps(field, token) {
            return (340 - (gaps.min(80) as i32) * 3 + penalty).max(10);
        }
    }
    0
}

fn subsequence_gaps(haystack: &str, needle: &str) -> Option<usize> {
    let mut n_iter = needle.chars();
    let mut cur = n_iter.next()?;
    let mut gaps = 0usize;
    let mut matched_first = false;
    for ch in haystack.chars() {
        if ch == cur {
            matched_first = true;
            match n_iter.next() {
                Some(next) => cur = next,
                None => return Some(gaps),
            }
        } else if matched_first {
            gaps += 1;
        }
    }
    None
}

use crate::{DbError, Result};
use app_i18n::tr;
use serde::{Deserialize, Serialize};

// ---------------------------------------------------------------------------
// 1. Sensitivity Converter
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SensitivityGame {
    Stalzone,
    Cs2,
    Valorant,
    Apex,
    Warzone,
    Overwatch,
}

impl Default for SensitivityGame {
    fn default() -> Self {
        Self::Stalzone
    }
}

impl SensitivityGame {
    pub fn yaw_deg(self) -> f64 {
        match self {
            Self::Stalzone => 0.04,
            Self::Cs2 => 0.022,
            Self::Valorant => 0.07,
            Self::Apex => 0.022,
            Self::Warzone => 0.0066,
            Self::Overwatch => 0.0066,
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Stalzone => "STALZONE",
            Self::Cs2 => "CS2",
            Self::Valorant => "Valorant",
            Self::Apex => "Apex Legends",
            Self::Warzone => "Call of Duty: Warzone",
            Self::Overwatch => "Overwatch 2",
        }
    }

    pub fn all() -> [Self; 6] {
        [
            Self::Stalzone,
            Self::Cs2,
            Self::Valorant,
            Self::Apex,
            Self::Warzone,
            Self::Overwatch,
        ]
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SensitivityInput {
    pub from_game: SensitivityGame,
    pub to_game: SensitivityGame,
    pub sensitivity: f64,
    pub dpi: f64,
    #[serde(default)]
    pub target_dpi: Option<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConvertedGameSens {
    pub game: SensitivityGame,
    pub label: String,
    pub sensitivity: f64,
    pub edpi: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SensitivityResult {
    pub from_game: SensitivityGame,
    pub to_game: SensitivityGame,
    pub input_dpi: f64,
    pub target_dpi: f64,
    pub converted_sensitivity: f64,
    pub cm_per_360: f64,
    pub in_per_360: f64,
    pub all_games: Vec<ConvertedGameSens>,
}

pub fn calc_sensitivity(input: &SensitivityInput) -> Result<SensitivityResult> {
    if !input.sensitivity.is_finite() || input.sensitivity <= 0.0 {
        return Err(DbError::InvalidInput(
            tr("Чувствительность должна быть больше нуля", "Sensitivity must be above zero", "Чутливість має бути більшою за нуль").into(),
        ));
    }
    if !input.dpi.is_finite() || input.dpi <= 0.0 {
        return Err(DbError::InvalidInput(
            tr("DPI должен быть больше нуля", "DPI must be above zero", "DPI має бути більшим за нуль").into(),
        ));
    }
    let target_dpi = input.target_dpi.unwrap_or(input.dpi);
    if !target_dpi.is_finite() || target_dpi <= 0.0 {
        return Err(DbError::InvalidInput(
            tr("DPI должен быть больше нуля", "DPI must be above zero", "DPI має бути більшим за нуль").into(),
        ));
    }

    let deg_per_inch = input.dpi * input.sensitivity * input.from_game.yaw_deg();
    let in_per_360 = 360.0 / deg_per_inch;
    let cm_per_360 = in_per_360 * 2.54;

    let convert_to = |g: SensitivityGame| -> f64 { 360.0 / (in_per_360 * target_dpi * g.yaw_deg()) };
    let converted_sensitivity = convert_to(input.to_game);

    let all_games = SensitivityGame::all()
        .into_iter()
        .map(|g| {
            let s = convert_to(g);
            ConvertedGameSens {
                game: g,
                label: g.label().to_string(),
                sensitivity: s,
                edpi: s * target_dpi,
            }
        })
        .collect();

    Ok(SensitivityResult {
        from_game: input.from_game,
        to_game: input.to_game,
        input_dpi: input.dpi,
        target_dpi,
        converted_sensitivity,
        cm_per_360,
        in_per_360,
        all_games,
    })
}

// ---------------------------------------------------------------------------
// 2. PDA Text Color Formatter
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PdaTextSegment {
    pub text: String,
    pub color_hex: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PdaColorPreset {
    pub id: String,
    pub label: String,
    pub color_hex: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct PdaFormatInput {
    pub text: String,
    #[serde(default)]
    pub default_color_hex: Option<String>,
    /// Optional two hex colors `[start, end]` to apply a linear gradient across plain text.
    #[serde(default)]
    pub gradient: Option<[String; 2]>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PdaFormatResult {
    pub raw_pda_text: String,
    pub plain_text: String,
    pub segments: Vec<PdaTextSegment>,
    pub presets: Vec<PdaColorPreset>,
    pub char_count: usize,
    pub raw_length: usize,
}

pub fn default_pda_presets() -> Vec<PdaColorPreset> {
    vec![
        PdaColorPreset { id: "default".into(), label: "Стандартный".into(), color_hex: "#E6ECF5".into() },
        PdaColorPreset { id: "legend".into(), label: "Легендарный".into(), color_hex: "#F5B942".into() },
        PdaColorPreset { id: "master".into(), label: "Мастерский".into(), color_hex: "#E04F5F".into() },
        PdaColorPreset { id: "veteran".into(), label: "Ветеранский".into(), color_hex: "#B85CE6".into() },
        PdaColorPreset { id: "stalker".into(), label: "Сталкерский".into(), color_hex: "#4D88C4".into() },
        PdaColorPreset { id: "newbie".into(), label: "Новичковый".into(), color_hex: "#3CA374".into() },
        PdaColorPreset { id: "amber".into(), label: "КПК Янтарь".into(), color_hex: "#D99A2B".into() },
        PdaColorPreset { id: "muted".into(), label: "Серый".into(), color_hex: "#8592A6".into() },
    ]
}

pub fn format_pda_text(input: &PdaFormatInput) -> PdaFormatResult {
    let default_color = normalize_hex(
        input
            .default_color_hex
            .as_deref()
            .unwrap_or("#E6ECF5"),
    )
    .unwrap_or_else(|| "#E6ECF5".to_string());

    if let Some([ref start_hex, ref end_hex]) = input.gradient {
        if let (Some(c0), Some(c1)) = (parse_hex_rgb(start_hex), parse_hex_rgb(end_hex)) {
            let plain = strip_pda_tags(&input.text);
            let chars: Vec<char> = plain.chars().collect();
            let n = chars.len();
            let mut segments = Vec::with_capacity(n);
            let mut raw = String::new();
            for (i, ch) in chars.iter().enumerate() {
                let t = if n > 1 {
                    i as f32 / (n - 1) as f32
                } else {
                    0.0
                };
                let r = (c0.0 as f32 + (c1.0 as f32 - c0.0 as f32) * t).round() as u8;
                let g = (c0.1 as f32 + (c1.1 as f32 - c0.1 as f32) * t).round() as u8;
                let b = (c0.2 as f32 + (c1.2 as f32 - c0.2 as f32) * t).round() as u8;
                let hex = format!("#{r:02X}{g:02X}{b:02X}");
                let s = ch.to_string();
                if ch.is_whitespace() {
                    raw.push(*ch);
                } else {
                    raw.push_str(&format!("<color={hex}>{ch}</color>"));
                }
                segments.push(PdaTextSegment {
                    text: s,
                    color_hex: hex,
                });
            }
            return PdaFormatResult {
                raw_length: raw.chars().count(),
                char_count: n,
                raw_pda_text: raw,
                plain_text: plain,
                segments,
                presets: default_pda_presets(),
            };
        }
    }

    let segments = parse_pda_segments(&input.text, &default_color);
    let plain_text: String = segments.iter().map(|s| s.text.as_str()).collect();
    let char_count = plain_text.chars().count();
    let raw_pda_text = input.text.clone();
    let raw_length = raw_pda_text.chars().count();

    PdaFormatResult {
        raw_pda_text,
        plain_text,
        segments,
        presets: default_pda_presets(),
        char_count,
        raw_length,
    }
}

fn parse_pda_segments(input: &str, default_color: &str) -> Vec<PdaTextSegment> {
    let mut stack: Vec<String> = vec![default_color.to_string()];
    let mut segments: Vec<PdaTextSegment> = Vec::new();
    let mut buf = String::new();

    let flush = |buf: &mut String, color: &str, segments: &mut Vec<PdaTextSegment>| {
        if !buf.is_empty() {
            segments.push(PdaTextSegment {
                text: std::mem::take(buf),
                color_hex: color.to_string(),
            });
        }
    };

    let bytes = input.as_bytes();
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i] == b'<' {
            if let Some(rel_end) = input[i..].find('>') {
                let tag = &input[i + 1..i + rel_end];
                let tag_trim = tag.trim();
                let tag_lower = tag_trim.to_ascii_lowercase();

                if tag_lower == "/color" || tag_lower == "/" {
                    let cur = stack.last().cloned().unwrap_or_else(|| default_color.to_string());
                    flush(&mut buf, &cur, &mut segments);
                    if stack.len() > 1 {
                        stack.pop();
                    }
                    i += rel_end + 1;
                    continue;
                } else if let Some(rest) = tag_lower.strip_prefix("color=") {
                    if let Some(hex) = resolve_color_token(rest) {
                        let cur = stack.last().cloned().unwrap_or_else(|| default_color.to_string());
                        flush(&mut buf, &cur, &mut segments);
                        stack.push(hex);
                        i += rel_end + 1;
                        continue;
                    }
                } else if tag_trim.starts_with('#') {
                    if let Some(hex) = normalize_hex(tag_trim) {
                        let cur = stack.last().cloned().unwrap_or_else(|| default_color.to_string());
                        flush(&mut buf, &cur, &mut segments);
                        stack.push(hex);
                        i += rel_end + 1;
                        continue;
                    }
                }
            }
        }
        let ch = input[i..].chars().next().unwrap();
        buf.push(ch);
        i += ch.len_utf8();
    }

    let cur = stack.last().cloned().unwrap_or_else(|| default_color.to_string());
    flush(&mut buf, &cur, &mut segments);
    segments
}

fn strip_pda_tags(input: &str) -> String {
    parse_pda_segments(input, "#E6ECF5")
        .into_iter()
        .map(|s| s.text)
        .collect()
}

fn resolve_color_token(token: &str) -> Option<String> {
    let t = token.trim().trim_matches('"').trim_matches('\'');
    match t {
        "red" => Some("#E04F5F".into()),
        "green" => Some("#3CA374".into()),
        "blue" => Some("#4D88C4".into()),
        "yellow" | "gold" => Some("#F5B942".into()),
        "orange" | "amber" => Some("#D99A2B".into()),
        "purple" | "violet" => Some("#B85CE6".into()),
        "white" => Some("#FFFFFF".into()),
        "gray" | "grey" => Some("#8592A6".into()),
        _ => normalize_hex(t),
    }
}

fn normalize_hex(s: &str) -> Option<String> {
    let raw = s.trim().trim_start_matches('#');
    if raw.len() == 6 && raw.chars().all(|c| c.is_ascii_hexdigit()) {
        Some(format!("#{}", raw.to_ascii_uppercase()))
    } else if raw.len() == 3 && raw.chars().all(|c| c.is_ascii_hexdigit()) {
        let mut out = String::from("#");
        for c in raw.chars() {
            let u = c.to_ascii_uppercase();
            out.push(u);
            out.push(u);
        }
        Some(out)
    } else {
        None
    }
}

fn parse_hex_rgb(s: &str) -> Option<(u8, u8, u8)> {
    let hex = normalize_hex(s)?;
    let r = u8::from_str_radix(&hex[1..3], 16).ok()?;
    let g = u8::from_str_radix(&hex[3..5], 16).ok()?;
    let b = u8::from_str_radix(&hex[5..7], 16).ok()?;
    Some((r, g, b))
}

// ---------------------------------------------------------------------------
// 3. Battlepass Calculator
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BattlepassInput {
    pub current_level: u32,
    pub target_level: u32,
    #[serde(default)]
    pub current_points: u32,
    #[serde(default = "default_bp_points_per_level")]
    pub points_per_level: u32,
    #[serde(default = "default_bp_daily")]
    pub daily_points: u32,
    #[serde(default = "default_bp_weekly")]
    pub weekly_points: u32,
    #[serde(default = "default_bp_days")]
    pub days_remaining: u32,
    #[serde(default)]
    pub level_buyout_price_rub: f64,
}

fn default_bp_points_per_level() -> u32 {
    1000
}
fn default_bp_daily() -> u32 {
    1500
}
fn default_bp_weekly() -> u32 {
    6000
}
fn default_bp_days() -> u32 {
    30
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BattlepassResult {
    pub levels_needed: u32,
    pub points_needed: u64,
    pub projected_points: u64,
    pub projected_final_level: u32,
    pub surplus_points: i64,
    pub avg_points_per_day: f64,
    pub days_to_target: f64,
    pub achievable_free: bool,
    pub missing_levels: u32,
    pub buyout_cost_rub: f64,
}

pub fn calc_battlepass(input: &BattlepassInput) -> BattlepassResult {
    let ppl = input.points_per_level.max(1) as u64;
    let levels_needed = input.target_level.saturating_sub(input.current_level);
    let raw_points_needed = (levels_needed as u64) * ppl;
    let points_needed = raw_points_needed.saturating_sub(input.current_points as u64);

    let full_weeks = (input.days_remaining as u64) / 7;
    let projected_points = (input.days_remaining as u64) * (input.daily_points as u64)
        + full_weeks * (input.weekly_points as u64);

    let total_earned_from_cur = (input.current_points as u64) + projected_points;
    let gained_levels = (total_earned_from_cur / ppl) as u32;
    let projected_final_level = input.current_level.saturating_add(gained_levels);

    let surplus_points = (projected_points as i64) - (points_needed as i64);
    let avg_points_per_day =
        (input.daily_points as f64) + (input.weekly_points as f64) / 7.0;
    let days_to_target = if points_needed == 0 {
        0.0
    } else if avg_points_per_day > 0.0 {
        (points_needed as f64) / avg_points_per_day
    } else {
        f64::INFINITY
    };

    let missing_levels = input.target_level.saturating_sub(projected_final_level);
    let buyout_cost_rub = (missing_levels as f64) * input.level_buyout_price_rub.max(0.0);

    BattlepassResult {
        levels_needed,
        points_needed,
        projected_points,
        projected_final_level,
        surplus_points,
        avg_points_per_day,
        days_to_target: if days_to_target.is_finite() {
            days_to_target
        } else {
            0.0
        },
        achievable_free: surplus_points >= 0,
        missing_levels,
        buyout_cost_rub,
    }
}

// ---------------------------------------------------------------------------
// 4. Arsenal Reputation Efficiency Calculator
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArsenalItemInput {
    pub name: String,
    pub reputation_per_unit: f64,
    pub price_rub: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArsenalInput {
    pub current_reputation: f64,
    pub target_reputation: f64,
    pub items: Vec<ArsenalItemInput>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArsenalItemEval {
    pub name: String,
    pub reputation_per_unit: f64,
    pub price_rub: f64,
    pub rub_per_reputation: f64,
    pub units_needed: u64,
    pub total_cost_rub: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArsenalResult {
    pub reputation_needed: f64,
    pub ranked_items: Vec<ArsenalItemEval>,
    pub best_item_name: Option<String>,
    pub best_total_cost_rub: f64,
}

pub fn calc_arsenal(input: &ArsenalInput) -> ArsenalResult {
    let rep_needed = (input.target_reputation - input.current_reputation).max(0.0);
    let mut ranked: Vec<ArsenalItemEval> = input
        .items
        .iter()
        .filter(|it| it.reputation_per_unit > 0.0 && it.price_rub >= 0.0)
        .map(|it| {
            let rub_per_rep = it.price_rub / it.reputation_per_unit;
            let units_needed = if rep_needed > 0.0 {
                (rep_needed / it.reputation_per_unit).ceil() as u64
            } else {
                0
            };
            let total_cost_rub = (units_needed as f64) * it.price_rub;
            ArsenalItemEval {
                name: it.name.clone(),
                reputation_per_unit: it.reputation_per_unit,
                price_rub: it.price_rub,
                rub_per_reputation: rub_per_rep,
                units_needed,
                total_cost_rub,
            }
        })
        .collect();

    ranked.sort_by(|a, b| {
        a.rub_per_reputation
            .partial_cmp(&b.rub_per_reputation)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    let best_item_name = ranked.first().map(|r| r.name.clone());
    let best_total_cost_rub = ranked.first().map(|r| r.total_cost_rub).unwrap_or(0.0);

    ArsenalResult {
        reputation_needed: rep_needed,
        ranked_items: ranked,
        best_item_name,
        best_total_cost_rub,
    }
}

// ---------------------------------------------------------------------------
// 5. Donate / Stalcoints Auction Profit Calculator
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DonateLotInput {
    pub name: String,
    pub cost_stalcoins: f64,
    pub auction_price_rub: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DonateInput {
    pub budget_stalcoins: f64,
    #[serde(default = "default_auction_tax")]
    pub auction_tax_pct: f64,
    #[serde(default = "default_rub_per_100_sc")]
    pub real_rub_per_100_sc: f64,
    pub lots: Vec<DonateLotInput>,
}

fn default_auction_tax() -> f64 {
    5.0
}
fn default_rub_per_100_sc() -> f64 {
    100.0
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DonateLotEval {
    pub name: String,
    pub cost_stalcoins: f64,
    pub auction_price_rub: f64,
    pub net_auction_rub: f64,
    pub game_rub_per_stalcoin: f64,
    pub game_rub_per_real_rub: f64,
    pub max_units_for_budget: u64,
    pub total_net_game_rub: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DonateResult {
    pub budget_stalcoins: f64,
    pub auction_tax_pct: f64,
    pub ranked_lots: Vec<DonateLotEval>,
    pub best_lot_name: Option<String>,
    pub best_total_net_game_rub: f64,
}

pub fn calc_donate(input: &DonateInput) -> DonateResult {
    let tax_mult = 1.0 - (input.auction_tax_pct.clamp(0.0, 50.0) / 100.0);
    let sc_per_real_rub = if input.real_rub_per_100_sc > 0.0 {
        100.0 / input.real_rub_per_100_sc
    } else {
        1.0
    };
    let budget = input.budget_stalcoins.max(0.0);

    let mut ranked: Vec<DonateLotEval> = input
        .lots
        .iter()
        .filter(|l| l.cost_stalcoins > 0.0 && l.auction_price_rub >= 0.0)
        .map(|l| {
            let net_rub = l.auction_price_rub * tax_mult;
            let game_rub_per_sc = net_rub / l.cost_stalcoins;
            let game_rub_per_real = game_rub_per_sc * sc_per_real_rub;
            let max_units = (budget / l.cost_stalcoins).floor().max(0.0) as u64;
            let total_net = (max_units as f64) * net_rub;
            DonateLotEval {
                name: l.name.clone(),
                cost_stalcoins: l.cost_stalcoins,
                auction_price_rub: l.auction_price_rub,
                net_auction_rub: net_rub,
                game_rub_per_stalcoin: game_rub_per_sc,
                game_rub_per_real_rub: game_rub_per_real,
                max_units_for_budget: max_units,
                total_net_game_rub: total_net,
            }
        })
        .collect();

    ranked.sort_by(|a, b| {
        b.game_rub_per_stalcoin
            .partial_cmp(&a.game_rub_per_stalcoin)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    let best_lot_name = ranked.first().map(|r| r.name.clone());
    let best_total_net_game_rub = ranked.first().map(|r| r.total_net_game_rub).unwrap_or(0.0);

    DonateResult {
        budget_stalcoins: budget,
        auction_tax_pct: input.auction_tax_pct,
        ranked_lots: ranked,
        best_lot_name,
        best_total_net_game_rub,
    }
}

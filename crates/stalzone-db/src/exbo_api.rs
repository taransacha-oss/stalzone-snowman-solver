use crate::sync::USER_AGENT;
use app_i18n::{tr, trf};
use reqwest::blocking::Client;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::time::Duration;

pub const EXBO_PUBLIC_API_BASE: &str = "https://eapi.stalzone.net";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AuctionLot {
    pub item_id: String,
    pub amount: u64,
    pub start_price: u64,
    pub current_price: Option<u64>,
    pub buyout_price: u64,
    pub start_time: String,
    pub end_time: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AuctionPricePoint {
    pub amount: u64,
    pub price: u64,
    pub time: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum AuctionResponse {
    NeedsApiToken {
        message: String,
    },
    Ok {
        region: String,
        item_id: String,
        total_lots: u64,
        lots: Vec<AuctionLot>,
        history: Vec<AuctionPricePoint>,
    },
    Error {
        message: String,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CharacterStatEntry {
    pub id: String,
    pub stat_type: String,
    pub value: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum CharacterResponse {
    NeedsApiToken {
        message: String,
    },
    Ok {
        region: String,
        name: String,
        alliance: Option<String>,
        clan_name: Option<String>,
        clan_tag: Option<String>,
        last_login: Option<String>,
        stats: Vec<CharacterStatEntry>,
    },
    Error {
        message: String,
    },
}

fn sanitize_region(region: &str) -> &'static str {
    match region.trim().to_ascii_lowercase().as_str() {
        "eu" => "eu",
        "na" => "na",
        "sea" => "sea",
        _ => "ru",
    }
}

fn sanitize_segment(raw: &str) -> String {
    raw.trim()
        .chars()
        .filter(|c| !matches!(c, '/' | '\\' | '?' | '#' | '&'))
        .collect()
}

fn status_message(status: reqwest::StatusCode) -> String {
    match status.as_u16() {
        401 | 403 => tr(
            "EXBO не принял ключ. Проверь его в настройках",
            "EXBO rejected the key. Check it in settings",
            "EXBO не прийняв ключ. Перевір його в налаштуваннях",
        )
        .into(),
        404 => tr("Ничего не нашлось", "Nothing found", "Нічого не знайдено").into(),
        429 => tr(
            "Слишком много запросов. Попробуй через минуту",
            "Too many requests. Try again in a minute",
            "Забагато запитів. Спробуй за хвилину",
        )
        .into(),
        code => trf!(
            "Сервер EXBO ответил с ошибкой {}",
            "The EXBO server answered with error {}",
            "Сервер EXBO відповів із помилкою {}",
            code
        ),
    }
}

fn build_client() -> Result<Client, reqwest::Error> {
    Client::builder()
        .user_agent(USER_AGENT)
        .timeout(Duration::from_secs(15))
        .build()
}

pub fn fetch_auction(
    region: &str,
    item_id: &str,
    api_token: &str,
    limit: usize,
) -> AuctionResponse {
    let token = api_token.trim();
    if token.is_empty() {
        return AuctionResponse::NeedsApiToken {
            message: tr("Нужен ключ EXBO API. Добавь его в настройках", "An EXBO API key is required. Add it in settings", "Потрібен ключ EXBO API. Додай його в налаштуваннях").into(),
        };
    }

    let reg = sanitize_region(region);
    let clean_id = sanitize_segment(item_id);
    if clean_id.is_empty() {
        return AuctionResponse::Error {
            message: tr("Выбери предмет", "Choose an item", "Обери предмет").into(),
        };
    }

    let client = match build_client() {
        Ok(c) => c,
        Err(e) => {
            return AuctionResponse::Error {
                message: format!("HTTP client error: {e}"),
            }
        }
    };

    let lim = limit.clamp(1, 100);
    let lots_url =
        format!("{EXBO_PUBLIC_API_BASE}/{reg}/auction/{clean_id}/lots?limit={lim}&sort=buyout_price&order=asc");
    let lots_resp = match client.get(&lots_url).bearer_auth(token).send() {
        Ok(r) => r,
        Err(e) => {
            return AuctionResponse::Error {
                message: trf!("Сервер EXBO не отвечает: {}", "The EXBO server does not respond: {}", "Сервер EXBO не відповідає: {}", e),
            }
        }
    };

    if !lots_resp.status().is_success() {
        return AuctionResponse::Error {
            message: status_message(lots_resp.status()),
        };
    }

    let lots_json: Value = match lots_resp.json() {
        Ok(v) => v,
        Err(e) => {
            return AuctionResponse::Error {
                message: trf!("Сервер EXBO ответил непонятно: {}", "The EXBO server sent an unexpected answer: {}", "Сервер EXBO відповів незрозуміло: {}", e),
            }
        }
    };

    let total_lots = lots_json
        .get("total")
        .and_then(|v| v.as_u64())
        .unwrap_or(0);
    let lots = lots_json
        .get("lots")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .map(|x| AuctionLot {
                    item_id: x
                        .get("itemId")
                        .and_then(|v| v.as_str())
                        .unwrap_or(&clean_id)
                        .to_string(),
                    amount: x.get("amount").and_then(|v| v.as_u64()).unwrap_or(1),
                    start_price: x.get("startPrice").and_then(|v| v.as_u64()).unwrap_or(0),
                    current_price: x.get("currentPrice").and_then(|v| v.as_u64()),
                    buyout_price: x.get("buyoutPrice").and_then(|v| v.as_u64()).unwrap_or(0),
                    start_time: x
                        .get("startTime")
                        .and_then(|v| v.as_str())
                        .unwrap_or_default()
                        .to_string(),
                    end_time: x
                        .get("endTime")
                        .and_then(|v| v.as_str())
                        .unwrap_or_default()
                        .to_string(),
                })
                .collect()
        })
        .unwrap_or_default();

    // Best-effort history fetch
    let hist_url = format!("{EXBO_PUBLIC_API_BASE}/{reg}/auction/{clean_id}/history?limit=20");
    let history = client
        .get(&hist_url)
        .bearer_auth(token)
        .send()
        .ok()
        .filter(|r| r.status().is_success())
        .and_then(|r| r.json::<Value>().ok())
        .and_then(|v| v.get("prices").and_then(|p| p.as_array()).cloned())
        .map(|arr| {
            arr.iter()
                .map(|x| AuctionPricePoint {
                    amount: x.get("amount").and_then(|v| v.as_u64()).unwrap_or(1),
                    price: x.get("price").and_then(|v| v.as_u64()).unwrap_or(0),
                    time: x
                        .get("time")
                        .and_then(|v| v.as_str())
                        .unwrap_or_default()
                        .to_string(),
                })
                .collect()
        })
        .unwrap_or_default();

    AuctionResponse::Ok {
        region: reg.to_string(),
        item_id: clean_id,
        total_lots,
        lots,
        history,
    }
}

pub fn fetch_character(region: &str, character_name: &str, api_token: &str) -> CharacterResponse {
    let token = api_token.trim();
    if token.is_empty() {
        return CharacterResponse::NeedsApiToken {
            message: tr("Нужен ключ EXBO API. Добавь его в настройках", "An EXBO API key is required. Add it in settings", "Потрібен ключ EXBO API. Додай його в налаштуваннях").into(),
        };
    }

    let reg = sanitize_region(region);
    let clean_name = sanitize_segment(character_name);
    if clean_name.is_empty() {
        return CharacterResponse::Error {
            message: tr("Введи ник персонажа", "Enter a character name", "Введи нік персонажа").into(),
        };
    }

    let client = match build_client() {
        Ok(c) => c,
        Err(e) => {
            return CharacterResponse::Error {
                message: format!("HTTP client error: {e}"),
            }
        }
    };

    let url = format!("{EXBO_PUBLIC_API_BASE}/{reg}/character/by-name/{clean_name}/profile");
    let resp = match client.get(&url).bearer_auth(token).send() {
        Ok(r) => r,
        Err(e) => {
            return CharacterResponse::Error {
                message: trf!("Сервер EXBO не отвечает: {}", "The EXBO server does not respond: {}", "Сервер EXBO не відповідає: {}", e),
            }
        }
    };

    if !resp.status().is_success() {
        return CharacterResponse::Error {
            message: status_message(resp.status()),
        };
    }

    let json: Value = match resp.json() {
        Ok(v) => v,
        Err(e) => {
            return CharacterResponse::Error {
                message: trf!("Сервер EXBO ответил непонятно: {}", "The EXBO server sent an unexpected answer: {}", "Сервер EXBO відповів незрозуміло: {}", e),
            }
        }
    };

    let clan = json.get("clan").and_then(|c| c.get("info"));
    let clan_name = clan
        .and_then(|c| c.get("name"))
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let clan_tag = clan
        .and_then(|c| c.get("tag"))
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());

    let stats = json
        .get("stats")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|s| {
                    let id = s.get("id")?.as_str()?.to_string();
                    let stat_type = s
                        .get("type")
                        .and_then(|v| v.as_str())
                        .unwrap_or("INTEGER")
                        .to_string();
                    let val_raw = s.get("value")?;
                    let value = match val_raw {
                        Value::String(st) => st.clone(),
                        other => other.to_string(),
                    };
                    Some(CharacterStatEntry {
                        id,
                        stat_type,
                        value,
                    })
                })
                .collect()
        })
        .unwrap_or_default();

    CharacterResponse::Ok {
        region: reg.to_string(),
        name: json
            .get("username")
            .and_then(|v| v.as_str())
            .unwrap_or(&clean_name)
            .to_string(),
        alliance: json
            .get("alliance")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string()),
        clan_name,
        clan_tag,
        last_login: json
            .get("lastLogin")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string()),
        stats,
    }
}

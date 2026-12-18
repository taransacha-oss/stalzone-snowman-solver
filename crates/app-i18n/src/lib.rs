//! One interface language for the whole app, and helpers that pick a text for it.

use std::sync::atomic::{AtomicU8, Ordering};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
#[repr(u8)]
pub enum Lang {
    #[default]
    Ru = 0,
    En = 1,
    Uk = 2,
}

impl Lang {
    /// Unknown codes fall back to Russian, the language the app is written in.
    pub fn from_code(code: &str) -> Self {
        match code.trim().to_ascii_lowercase().as_str() {
            "en" => Self::En,
            "uk" | "ua" => Self::Uk,
            _ => Self::Ru,
        }
    }

    pub fn code(self) -> &'static str {
        match self {
            Self::Ru => "ru",
            Self::En => "en",
            Self::Uk => "uk",
        }
    }

    pub fn pick<'a>(self, ru: &'a str, en: &'a str, uk: &'a str) -> &'a str {
        match self {
            Self::Ru => ru,
            Self::En => en,
            Self::Uk => uk,
        }
    }
}

static CURRENT: AtomicU8 = AtomicU8::new(0);

pub fn set_lang(lang: Lang) {
    CURRENT.store(lang as u8, Ordering::Relaxed);
}

pub fn lang() -> Lang {
    match CURRENT.load(Ordering::Relaxed) {
        1 => Lang::En,
        2 => Lang::Uk,
        _ => Lang::Ru,
    }
}

/// Text in the current language.
pub fn tr<'a>(ru: &'a str, en: &'a str, uk: &'a str) -> &'a str {
    lang().pick(ru, en, uk)
}

/// `format!` in the current language: three templates, then the shared arguments.
#[macro_export]
macro_rules! trf {
    ($ru:literal, $en:literal, $uk:literal $(, $arg:expr)* $(,)?) => {
        match $crate::lang() {
            $crate::Lang::Ru => format!($ru $(, $arg)*),
            $crate::Lang::En => format!($en $(, $arg)*),
            $crate::Lang::Uk => format!($uk $(, $arg)*),
        }
    };
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_codes_fall_back_to_russian() {
        assert_eq!(Lang::from_code("EN"), Lang::En);
        assert_eq!(Lang::from_code("uk"), Lang::Uk);
        assert_eq!(Lang::from_code("de"), Lang::Ru);
    }

    #[test]
    fn texts_follow_the_chosen_language() {
        set_lang(Lang::En);
        assert_eq!(tr("да", "yes", "так"), "yes");
        assert_eq!(trf!("ход {}", "move {}", "хід {}", 3), "move 3");
        set_lang(Lang::Ru);
        assert_eq!(trf!("ход {}", "move {}", "хід {}", 3), "ход 3");
    }
}

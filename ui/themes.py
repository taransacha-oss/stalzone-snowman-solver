"""Theme stylesheets and color palettes for Stalzone Snowman Solver (Tactical PDA).

Provides two cohesive matte tactical themes without neon glare or bubbly pills:
- "winter": STALZONE PDA (matte dark-steel #0d1117, card #141923, steel-blue #4d88c4, amber-gold #d99a2b)
- "dark":   Строгий графит (low-glare neutral graphite for long night sessions)
"""

from __future__ import annotations

THEME_WINTER = "winter"
THEME_DARK = "dark"

THEME_DISPLAY_NAMES: dict[str, str] = {
    THEME_WINTER: "STALZONE PDA",
    THEME_DARK: "Строгий графит",
}

THEME_PALETTES: dict[str, dict[str, str]] = {
    THEME_WINTER: {
        "name": THEME_WINTER,
        "bg_deep": "#0d1117",
        "bg_base": "#0f141c",
        "bg_card": "#141923",
        "bg_card_alt": "#1a2130",
        "bg_input": "#0d1117",
        "border": "#242e40",
        "border_hover": "#34435c",
        "border_bright": "#4d88c4",
        "text_primary": "#e6ecf5",
        "text_secondary": "#8592a6",
        "text_muted": "#5c687a",
        "accent_blue": "#4d88c4",
        "accent_cyan": "#4d88c4",
        "accent_cyan_dim": "#223b57",
        "accent_gold": "#d99a2b",
        "accent_gold_soft": "#e6b55a",
        "accent_emerald": "#3ca374",
        "accent_danger": "#c84b4b",
        "header_grad_left": "#111620",
        "header_grad_mid": "#141923",
        "header_grad_right": "#111620",
        "crystal_fill": "#4d88c4",
        "chart_bg": "#111620",
        "chart_grid": "#1e2736",
        "bar_good_top": "#3ca374",
        "bar_good_bot": "#2d7d59",
        "bar_mid_top": "#4d88c4",
        "bar_mid_bot": "#366594",
        "bar_high_top": "#d99a2b",
        "bar_high_bot": "#9e6e1d",
    },
    THEME_DARK: {
        "name": THEME_DARK,
        "bg_deep": "#111317",
        "bg_base": "#14171d",
        "bg_card": "#1a1e26",
        "bg_card_alt": "#212630",
        "bg_input": "#12151b",
        "border": "#2a303c",
        "border_hover": "#3b4454",
        "border_bright": "#5d87b3",
        "text_primary": "#e4e8ef",
        "text_secondary": "#8b93a1",
        "text_muted": "#626a78",
        "accent_blue": "#5d87b3",
        "accent_cyan": "#5d87b3",
        "accent_cyan_dim": "#2a3f54",
        "accent_gold": "#cf932a",
        "accent_gold_soft": "#e0b15c",
        "accent_emerald": "#3b996d",
        "accent_danger": "#bf4d4d",
        "header_grad_left": "#14171d",
        "header_grad_mid": "#181c24",
        "header_grad_right": "#14171d",
        "crystal_fill": "#5d87b3",
        "chart_bg": "#14171d",
        "chart_grid": "#242a34",
        "bar_good_top": "#3b996d",
        "bar_good_bot": "#2b7352",
        "bar_mid_top": "#5d87b3",
        "bar_mid_bot": "#416385",
        "bar_high_top": "#cf932a",
        "bar_high_bot": "#94681c",
    },
}


def normalize_theme_name(theme_name: str | None) -> str:
    """Normalize any theme identifier to a supported theme key."""
    if str(theme_name or "").strip().lower() == THEME_DARK:
        return THEME_DARK
    return THEME_WINTER


def get_theme_display_name(theme_name: str | None) -> str:
    """Return user-facing Russian display name for a theme."""
    return THEME_DISPLAY_NAMES[normalize_theme_name(theme_name)]


def get_theme_palette(theme_name: str | None) -> dict[str, str]:
    """Return color palette dict for custom QPainter widgets."""
    return dict(THEME_PALETTES[normalize_theme_name(theme_name)])


def get_theme_stylesheet(theme_name: str | None = THEME_WINTER) -> str:
    """Return full Qt stylesheet for the requested theme ('winter' or 'dark')."""
    key = normalize_theme_name(theme_name)
    p = THEME_PALETTES[key]
    if key == THEME_WINTER:
        btn_bg = "#1a2130"
        btn_hover = "#222b3e"
        btn_press = "#131824"
        primary_bg = "#d99a2b"
        primary_hover = "#e5a93c"
        primary_press = "#bd8320"
        primary_fg = "#0d1117"
        gold_bg = "#241d12"
        gold_hover = "#332817"
        gold_border = "#6b4f1b"
        danger_bg = "#261618"
        danger_hover = "#381e22"
        tab_bg = "#111620"
        tab_sel_bg = "#141923"
        header_bg = "#141923"
        scroll_bg = "#0d1117"
        scroll_handle = "#263145"
        scroll_hover = "#3a4b69"
    else:
        btn_bg = "#212630"
        btn_hover = "#2a303d"
        btn_press = "#171b22"
        primary_bg = "#cf932a"
        primary_hover = "#dda23b"
        primary_press = "#b57e1f"
        primary_fg = "#111317"
        gold_bg = "#262016"
        gold_hover = "#332a1c"
        gold_border = "#664e21"
        danger_bg = "#29191b"
        danger_hover = "#382124"
        tab_bg = "#14171d"
        tab_sel_bg = "#1a1e26"
        header_bg = "#1a1e26"
        scroll_bg = "#111317"
        scroll_handle = "#303745"
        scroll_hover = "#444e61"

    return f"""
QWidget {{
    background-color: transparent;
    color: {p['text_primary']};
    font-family: "Segoe UI";
    font-size: 9.5pt;
}}
QMainWindow, QDialog {{
    background-color: {p['bg_deep']};
    color: {p['text_primary']};
    font-family: "Segoe UI";
    font-size: 9.5pt;
}}
QWidget#centralRoot, QWidget#tabPage {{
    background-color: {p['bg_deep']};
}}
QTabWidget::pane {{
    border: 1px solid {p['border']};
    border-radius: 3px;
    background-color: {p['bg_base']};
    margin-top: -1px;
}}
QTabBar::tab {{
    background-color: {tab_bg};
    color: {p['text_secondary']};
    border: 1px solid {p['border']};
    border-bottom: none;
    padding: 8px 15px;
    margin-right: 3px;
    border-top-left-radius: 3px;
    border-top-right-radius: 3px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {p['text_primary']};
    background-color: {btn_bg};
    border-color: {p['border_hover']};
}}
QTabBar::tab:selected {{
    background-color: {tab_sel_bg};
    color: {p['text_primary']};
    border-color: {p['border_hover']};
    border-bottom: 2px solid {p['accent_blue']};
}}
QGroupBox {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 3px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
    color: {p['text_secondary']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    background-color: {p['bg_base']};
    color: {p['text_primary']};
    border-radius: 2px;
}}
QFrame#metricCard {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 3px;
}}
QFrame#metricCardGold {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-left: 2px solid {p['accent_gold']};
    border-radius: 3px;
}}
QFrame#metricCardCyan {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-left: 2px solid {p['accent_blue']};
    border-radius: 3px;
}}
QFrame#glassPanel {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 3px;
}}
QFrame#subPanel {{
    background-color: {p['bg_card_alt']};
    border: 1px solid {p['border']};
    border-radius: 3px;
}}
QPushButton {{
    background-color: {btn_bg};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 3px;
    padding: 6px 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {btn_hover};
    border-color: {p['border_hover']};
}}
QPushButton:pressed {{
    background-color: {btn_press};
}}
QPushButton:disabled {{
    background-color: {p['bg_input']};
    color: {p['text_muted']};
    border-color: {p['border']};
}}
QPushButton#primaryBtn {{
    background-color: {primary_bg};
    border: 1px solid {p['accent_gold']};
    color: {primary_fg};
    font-weight: 700;
}}
QPushButton#primaryBtn:hover {{
    background-color: {primary_hover};
    border-color: {p['accent_gold_soft']};
}}
QPushButton#primaryBtn:pressed {{
    background-color: {primary_press};
}}
QPushButton#primaryBtn:disabled {{
    background-color: {p['bg_card_alt']};
    border-color: {p['border']};
    color: {p['text_muted']};
}}
QPushButton#goldBtn {{
    background-color: {gold_bg};
    border: 1px solid {gold_border};
    color: {p['accent_gold_soft']};
}}
QPushButton#goldBtn:hover {{
    background-color: {gold_hover};
    border-color: {p['accent_gold']};
    color: {p['text_primary']};
}}
QPushButton#dangerBtn {{
    background-color: {danger_bg};
    border: 1px solid {p['accent_danger']};
    color: #e6a3a3;
}}
QPushButton#dangerBtn:hover {{
    background-color: {danger_hover};
    color: #ffffff;
}}
QPushButton#headerBtn {{
    background-color: {p['bg_card_alt']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 3px;
    padding: 4px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}}
QPushButton#headerBtn:hover {{
    background-color: {btn_hover};
    border-color: {p['border_hover']};
}}
QPushButton#headerBtn:checked {{
    background-color: {gold_bg};
    border-color: {p['accent_gold']};
    color: {p['accent_gold_soft']};
}}
QTableWidget {{
    background-color: {p['bg_input']};
    alternate-background-color: {p['bg_card']};
    gridline-color: {p['border']};
    border: 1px solid {p['border']};
    border-radius: 3px;
    selection-background-color: {p['accent_cyan_dim']};
    selection-color: {p['text_primary']};
}}
QTableWidget::item {{
    padding: 4px 7px;
}}
QHeaderView::section {{
    background-color: {header_bg};
    color: {p['text_secondary']};
    padding: 6px 8px;
    border: none;
    border-right: 1px solid {p['border']};
    border-bottom: 1px solid {p['border']};
    font-weight: 600;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border']};
    border-radius: 3px;
    padding: 5px 8px;
    color: {p['text_primary']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {p['accent_blue']};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background-color: {p['bg_card']};
    color: {p['text_primary']};
    border: 1px solid {p['border_hover']};
    selection-background-color: {p['accent_cyan_dim']};
}}
QCheckBox, QRadioButton {{
    spacing: 7px;
    color: {p['text_primary']};
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 2px;
    border: 1px solid {p['border_hover']};
    background-color: {p['bg_input']};
}}
QCheckBox::indicator:hover {{
    border-color: {p['accent_blue']};
}}
QCheckBox::indicator:checked {{
    background-color: {p['accent_blue']};
    border-color: {p['accent_blue']};
}}
QRadioButton::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 7px;
    border: 1px solid {p['border_hover']};
    background-color: {p['bg_input']};
}}
QRadioButton::indicator:hover {{
    border-color: {p['accent_blue']};
}}
QRadioButton::indicator:checked {{
    background-color: {p['accent_blue']};
    border: 3px solid {p['bg_card']};
}}
QSlider::groove:horizontal {{
    height: 4px;
    background-color: {p['bg_input']};
    border: 1px solid {p['border']};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background-color: {p['accent_blue']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background-color: {p['text_primary']};
    border: 1px solid {p['accent_blue']};
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 2px;
}}
QSlider::handle:horizontal:hover {{
    background-color: {p['accent_gold']};
    border-color: {p['accent_gold']};
}}
QProgressBar {{
    border: 1px solid {p['border']};
    border-radius: 3px;
    background-color: {p['bg_input']};
    text-align: center;
    color: {p['text_primary']};
    font-weight: 600;
}}
QProgressBar::chunk {{
    background-color: {p['accent_emerald']};
    border-radius: 2px;
}}
QScrollArea {{
    border: none;
    background-color: transparent;
}}
QScrollBar:vertical {{
    background-color: {scroll_bg};
    width: 8px;
    margin: 2px;
    border-radius: 2px;
}}
QScrollBar::handle:vertical {{
    background-color: {scroll_handle};
    min-height: 28px;
    border-radius: 2px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {scroll_hover};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QToolTip {{
    background-color: {p['bg_card']};
    color: {p['text_primary']};
    border: 1px solid {p['border_hover']};
    padding: 5px 8px;
    border-radius: 3px;
}}
QMessageBox {{
    background-color: {p['bg_base']};
}}
"""

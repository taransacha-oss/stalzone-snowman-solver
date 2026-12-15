"""Theme stylesheets and color palettes for Stalzone Snowman Solver.

Provides two complete, original Qt visual themes:
- "winter": STALZONE Winter (deep frost-navy, frosted glass cards, frost-cyan & warm gold accents)
- "dark":   Строгий тёмный (sleek low-glare graphite with muted cyan/gold accents)
"""

from __future__ import annotations

THEME_WINTER = "winter"
THEME_DARK = "dark"

THEME_DISPLAY_NAMES: dict[str, str] = {
    THEME_WINTER: "Морозный STALZONE",
    THEME_DARK: "Строгий тёмный",
}

THEME_PALETTES: dict[str, dict[str, str]] = {
    THEME_WINTER: {
        "name": THEME_WINTER,
        "bg_deep": "#070e1f",
        "bg_base": "#0c1730",
        "bg_card": "#101f3d",
        "bg_card_alt": "#132548",
        "bg_input": "#091326",
        "border": "#223a68",
        "border_bright": "#38d9f5",
        "text_primary": "#eef5ff",
        "text_secondary": "#9cb5d9",
        "text_muted": "#6680a8",
        "accent_cyan": "#38d9f5",
        "accent_cyan_dim": "#195c78",
        "accent_gold": "#f7b529",
        "accent_gold_soft": "#ffd566",
        "accent_emerald": "#24f5a5",
        "accent_danger": "#f0657b",
        "header_grad_left": "#050b1a",
        "header_grad_mid": "#0d1f42",
        "header_grad_right": "#08142b",
        "crystal_fill": "#38d9f5",
        "chart_bg": "#091224",
        "chart_grid": "#1a2d52",
        "bar_good_top": "#2df2a9",
        "bar_good_bot": "#128a6b",
        "bar_mid_top": "#38d9f5",
        "bar_mid_bot": "#1a5d91",
        "bar_high_top": "#f7b529",
        "bar_high_bot": "#a66316",
    },
    THEME_DARK: {
        "name": THEME_DARK,
        "bg_deep": "#11141b",
        "bg_base": "#181d27",
        "bg_card": "#1e2431",
        "bg_card_alt": "#242b3a",
        "bg_input": "#141821",
        "border": "#2f384a",
        "border_bright": "#4cc3d9",
        "text_primary": "#e8edf5",
        "text_secondary": "#9da7b8",
        "text_muted": "#6c7689",
        "accent_cyan": "#4cc3d9",
        "accent_cyan_dim": "#245563",
        "accent_gold": "#e0a938",
        "accent_gold_soft": "#f0c96e",
        "accent_emerald": "#35d497",
        "accent_danger": "#e06c7f",
        "header_grad_left": "#0f1218",
        "header_grad_mid": "#1a202c",
        "header_grad_right": "#131720",
        "crystal_fill": "#4cc3d9",
        "chart_bg": "#131720",
        "chart_grid": "#262e3d",
        "bar_good_top": "#3bd49b",
        "bar_good_bot": "#1e7a5a",
        "bar_mid_top": "#4cc3d9",
        "bar_mid_bot": "#266075",
        "bar_high_top": "#e0a938",
        "bar_high_bot": "#8f621c",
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
        btn_bg = "#14274a"
        btn_hover = "#1d3869"
        btn_press = "#0f1e3b"
        primary_bg = "#0f6a82"
        primary_hover = "#1589a6"
        gold_bg = "#593e0e"
        gold_hover = "#785413"
        tab_bg = "#0c1933"
        tab_sel_bg = "#142952"
        header_bg = "#122345"
        scroll_bg = "#081022"
        scroll_handle = "#264275"
        scroll_hover = "#38d9f5"
    else:
        btn_bg = "#252c3b"
        btn_hover = "#313b4f"
        btn_press = "#1d222e"
        primary_bg = "#1f6170"
        primary_hover = "#287c8f"
        gold_bg = "#4d3a15"
        gold_hover = "#664d1c"
        tab_bg = "#161b24"
        tab_sel_bg = "#222938"
        header_bg = "#1e2432"
        scroll_bg = "#12151d"
        scroll_handle = "#364054"
        scroll_hover = "#4cc3d9"

    return f"""
QMainWindow, QDialog {{
    background-color: {p['bg_deep']};
    color: {p['text_primary']};
    font-family: "Segoe UI";
    font-size: 9.5pt;
}}
QWidget {{
    background-color: transparent;
    color: {p['text_primary']};
    font-family: "Segoe UI";
    font-size: 9.5pt;
}}
QWidget#centralRoot, QWidget#tabPage {{
    background-color: {p['bg_deep']};
}}
QTabWidget::pane {{
    border: 1px solid {p['border']};
    border-radius: 9px;
    background-color: {p['bg_base']};
    margin-top: -1px;
}}
QTabBar::tab {{
    background-color: {tab_bg};
    color: {p['text_secondary']};
    border: 1px solid {p['border']};
    border-bottom: none;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {p['text_primary']};
    background-color: {btn_bg};
}}
QTabBar::tab:selected {{
    background-color: {tab_sel_bg};
    color: #ffffff;
    border-color: {p['border_bright']};
    border-bottom: 2px solid {p['accent_cyan']};
}}
QGroupBox {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 9px;
    margin-top: 13px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: {p['accent_cyan']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 7px;
    background-color: {p['bg_base']};
    border-radius: 4px;
}}
QFrame#metricCard {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}
QFrame#metricCardGold {{
    background-color: {p['bg_card']};
    border: 1px solid {p['accent_gold']};
    border-radius: 9px;
}}
QFrame#metricCardCyan {{
    background-color: {p['bg_card']};
    border: 1px solid {p['accent_cyan']};
    border-radius: 9px;
}}
QFrame#glassPanel {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}
QPushButton {{
    background-color: {btn_bg};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {btn_hover};
    border-color: {p['accent_cyan']};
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
    border: 1px solid {p['accent_cyan']};
    color: #ffffff;
}}
QPushButton#primaryBtn:hover {{
    background-color: {primary_hover};
}}
QPushButton#goldBtn {{
    background-color: {gold_bg};
    border: 1px solid {p['accent_gold']};
    color: {p['accent_gold_soft']};
}}
QPushButton#goldBtn:hover {{
    background-color: {gold_hover};
    color: #ffffff;
}}
QPushButton#headerBtn {{
    background-color: rgba(20, 39, 74, 180);
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 8.5pt;
    font-weight: 600;
}}
QPushButton#headerBtn:hover {{
    background-color: {btn_hover};
    border-color: {p['accent_cyan']};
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
    border-radius: 7px;
    selection-background-color: {p['accent_cyan_dim']};
    selection-color: #ffffff;
}}
QTableWidget::item {{
    padding: 4px 6px;
}}
QHeaderView::section {{
    background-color: {header_bg};
    color: {p['text_secondary']};
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid {p['border']};
    font-weight: 600;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    padding: 5px 8px;
    color: {p['text_primary']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {p['accent_cyan']};
}}
QComboBox QAbstractItemView {{
    background-color: {p['bg_card']};
    color: {p['text_primary']};
    border: 1px solid {p['border_bright']};
    selection-background-color: {p['accent_cyan_dim']};
}}
QCheckBox {{
    spacing: 7px;
    color: {p['text_primary']};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {p['border']};
    background-color: {p['bg_input']};
}}
QCheckBox::indicator:hover {{
    border-color: {p['accent_cyan']};
}}
QCheckBox::indicator:checked {{
    background-color: {p['accent_cyan']};
    border-color: {p['accent_cyan']};
}}
QSlider::groove:horizontal {{
    height: 6px;
    background-color: {p['bg_input']};
    border: 1px solid {p['border']};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background-color: {p['accent_cyan']};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background-color: {p['accent_gold']};
    border: 2px solid #ffffff;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}
QProgressBar {{
    border: 1px solid {p['border']};
    border-radius: 6px;
    background-color: {p['bg_input']};
    text-align: center;
    color: {p['text_primary']};
    font-weight: 600;
}}
QProgressBar::chunk {{
    background-color: {p['accent_emerald']};
    border-radius: 5px;
}}
QScrollArea {{
    border: none;
    background-color: transparent;
}}
QScrollBar:vertical {{
    background-color: {scroll_bg};
    width: 9px;
    margin: 2px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical {{
    background-color: {scroll_handle};
    min-height: 28px;
    border-radius: 4px;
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
    border: 1px solid {p['accent_cyan']};
    padding: 5px 8px;
    border-radius: 5px;
}}
QMessageBox {{
    background-color: {p['bg_base']};
}}
"""

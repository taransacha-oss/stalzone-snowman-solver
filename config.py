"""Configuration management for Stalzone Snowman Solver."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

IS_FROZEN = bool(getattr(sys, "frozen", False))
PROJECT_ROOT = Path(__file__).resolve().parent
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else PROJECT_ROOT


def _is_dir_writable(target_dir: Path) -> bool:
    """Return True if target_dir can be created and written to."""
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target_dir),
            prefix=".write_probe_",
            suffix=".tmp",
            delete=True,
        ) as probe:
            probe.write("ok")
            probe.flush()
        return True
    except OSError:
        return False


def resolve_data_dir(app_dir: Path | None = None, local_appdata: str | None = None) -> Path:
    """Resolve writable data directory, preferring portable APP_DIR/data with LOCALAPPDATA fallback."""
    base_app_dir = APP_DIR if app_dir is None else app_dir
    preferred = base_app_dir / "data"
    if _is_dir_writable(preferred):
        return preferred

    env_local = local_appdata if local_appdata is not None else os.environ.get("LOCALAPPDATA")
    if env_local:
        fallback = Path(env_local) / "StalzoneSnowmanSolver" / "data"
    else:
        fallback = Path.home() / "AppData" / "Local" / "StalzoneSnowmanSolver" / "data"
    try:
        fallback.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return fallback


def resolve_bundled_opening_book(
    data_dir: Path | None = None,
    bundle_root: Path | None = None,
) -> Path:
    """Resolve readable opening_book.json: prefer user/portable DATA_DIR override, else bundled copy."""
    d_dir = DATA_DIR if data_dir is None else data_dir
    b_root = BUNDLE_ROOT if bundle_root is None else bundle_root
    local_book = d_dir / "opening_book.json"
    if local_book.exists():
        return local_book
    return b_root / "data" / "opening_book.json"


DATA_DIR = resolve_data_dir()
LOGS_DIR = DATA_DIR / "logs"
UPDATES_DIR = DATA_DIR / "updates"
WEB_PROFILE_DIR = DATA_DIR / "web_profile"
CONFIG_PATH = DATA_DIR / "config.json"
STATS_PATH = DATA_DIR / "stats.json"
ANALYTICS_PATH = DATA_DIR / "board_analytics.json"
OPENING_BOOK_PATH = resolve_bundled_opening_book()

DEFAULT_GAP_RATIO = 0.097  # gap width/height relative to cell pitch (measured: 12/124 = 0.0968)
VALID_GAME_MODES = ("auto", "snowman", "turbovik")
VALID_THEMES = ("winter", "dark")
VALID_SNOWFALL_INTENSITIES = ("light", "medium", "blizzard")
DEFAULT_MAP_URL = "https://stalzone.wiki/maps"
VALID_MAP_PRESETS = ("pda_center", "mini_tr", "mini_tl", "custom")

DEFAULT_HOTKEYS: dict[str, str] = {
    "reset_card": "F6",
    "toggle_minimal": "F7",
    "toggle_overlay": "F8",
    "calibrate": "F9",
    "toggle_panel": "F10",
    "toggle_map": "Alt+M",
    "toggle_map_clickthrough": "Alt+Shift+M",
}


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(val, bool):
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return max(lo, min(hi, f))


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(val, bool):
        return default
    try:
        if isinstance(val, float):
            if not math.isfinite(val):
                return default
            iv = int(round(val))
        else:
            iv = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, iv))


def validate_map_url(val: Any, default: str = DEFAULT_MAP_URL) -> str:
    """Validate an http/https URL for the interactive map overlay, returning default if invalid."""
    if not isinstance(val, str):
        return default
    url = val.strip()
    if not url or len(url) > 2048:
        return default
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        return default
    try:
        parsed = urlparse(url)
    except ValueError:
        return default
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return default
    return url


def _validate_map_rect(val: Any) -> list[int]:
    """Validate saved [x, y, w, h] window geometry; returns empty list if invalid."""
    if not isinstance(val, (list, tuple)) or len(val) != 4:
        return []
    coords: list[int] = []
    for item in val:
        if isinstance(item, bool):
            return []
        try:
            if isinstance(item, float):
                if not math.isfinite(item):
                    return []
                coords.append(int(round(item)))
            else:
                coords.append(int(item))
        except (TypeError, ValueError):
            return []
    x, y, w, h = coords
    if not (-16384 <= x <= 16384 and -16384 <= y <= 16384):
        return []
    if not (240 <= w <= 8192 and 180 <= h <= 8192):
        return []
    return [x, y, w, h]


def _atomic_write_text(path: Path, content: str) -> None:
    """Write UTF-8 text atomically via temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = f.name
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _backup_corrupt_file(path: Path) -> None:
    """Best-effort backup of a corrupt JSON file before recovering to defaults."""
    try:
        if path.exists():
            backup = path.with_name(path.name + ".corrupt")
            os.replace(path, backup)
    except OSError:
        pass


@dataclass
class GridCalibration:
    """Saved bounding box for the 5x6 lottery grid in screen coordinates."""

    x: int
    y: int
    w: int
    h: int
    gap_x_ratio: float = DEFAULT_GAP_RATIO
    gap_y_ratio: float = DEFAULT_GAP_RATIO

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GridCalibration:
        return cls(
            x=int(data["x"]),
            y=int(data["y"]),
            w=int(data["w"]),
            h=int(data["h"]),
            gap_x_ratio=_clamp_float(data.get("gap_x_ratio", DEFAULT_GAP_RATIO), DEFAULT_GAP_RATIO, 0.0, 0.45),
            gap_y_ratio=_clamp_float(data.get("gap_y_ratio", DEFAULT_GAP_RATIO), DEFAULT_GAP_RATIO, 0.0, 0.45),
        )


@dataclass
class AppConfig:
    """Persistent application settings."""

    calibrations: dict[str, dict[str, Any]] = field(default_factory=dict)
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))
    capture_fps: float = 4.5
    auto_hide: bool = True
    auto_detect_enabled: bool = True
    minimal_mode: bool = False
    overlay_opacity: float = 0.94
    game_mode: str = "auto"  # "auto", "snowman", "turbovik"
    show_runner_up: bool = True
    show_zero_markers: bool = True
    sound_alerts: bool = False
    use_adaptive_prior: bool = False
    adaptive_prior_alpha: float = 30.0  # Bayesian shrinkage pseudo-count toward uniform prior
    theme: str = "winter"
    safe_manual_mode: bool = False
    check_updates_on_startup: bool = True
    skipped_version: str = ""
    onboarding_completed: bool = False
    snowfall_enabled: bool = True
    snowfall_intensity: str = "medium"  # "light", "medium", "blizzard"
    sleep_when_game_closed: bool = True
    map_url: str = DEFAULT_MAP_URL
    map_preset: str = "pda_center"  # "pda_center", "mini_tr", "mini_tl", "custom"
    map_opacity: float = 0.90
    map_click_through: bool = False
    map_exclude_capture: bool = True
    map_compact_css: bool = True
    map_auto_unload_minutes: int = 5
    map_rect: list[int] = field(default_factory=list)

    def get_calibration(self, screen_w: int, screen_h: int) -> GridCalibration | None:
        key = f"{screen_w}x{screen_h}"
        raw = self.calibrations.get(key)
        if not raw:
            return None
        try:
            cal = GridCalibration.from_dict(raw)
            if cal.w >= 120 and cal.h >= 100:
                return cal
        except (KeyError, TypeError, ValueError):
            return None
        return None

    def set_calibration(self, screen_w: int, screen_h: int, cal: GridCalibration) -> None:
        key = f"{screen_w}x{screen_h}"
        self.calibrations[key] = cal.to_dict()

    def clear_calibration(self, screen_w: int, screen_h: int) -> None:
        key = f"{screen_w}x{screen_h}"
        self.calibrations.pop(key, None)


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    """Load configuration from JSON, recovering cleanly from corrupt files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        cfg = AppConfig()
        save_config(cfg, path)
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Config root must be a JSON object")
        default = AppConfig()
        hotkeys = dict(default.hotkeys)
        if isinstance(raw.get("hotkeys"), dict):
            for k, v in raw["hotkeys"].items():
                if isinstance(k, str) and isinstance(v, str) and v.strip():
                    hotkeys[k] = v.strip()
        calibrations: dict[str, dict[str, Any]] = {}
        raw_cals = raw.get("calibrations")
        if isinstance(raw_cals, dict):
            for k, v in raw_cals.items():
                if isinstance(k, str) and isinstance(v, dict):
                    calibrations[k] = dict(v)
        game_mode = str(raw.get("game_mode", default.game_mode))
        if game_mode not in VALID_GAME_MODES:
            game_mode = default.game_mode
        theme = str(raw.get("theme", default.theme)).strip().lower()
        if theme not in VALID_THEMES:
            theme = default.theme
        snowfall_intensity = str(raw.get("snowfall_intensity", default.snowfall_intensity)).strip().lower()
        if snowfall_intensity not in VALID_SNOWFALL_INTENSITIES:
            snowfall_intensity = default.snowfall_intensity
        map_preset = str(raw.get("map_preset", default.map_preset)).strip().lower()
        if map_preset not in VALID_MAP_PRESETS:
            map_preset = default.map_preset
        map_url = validate_map_url(raw.get("map_url", default.map_url), default.map_url)
        map_rect = _validate_map_rect(raw.get("map_rect", default.map_rect))
        raw_skipped = raw.get("skipped_version", default.skipped_version)
        skipped_version = "" if raw_skipped is None else str(raw_skipped).strip()[:32]
        return AppConfig(
            calibrations=calibrations,
            hotkeys=hotkeys,
            capture_fps=_clamp_float(raw.get("capture_fps", default.capture_fps), default.capture_fps, 1.5, 12.0),
            auto_hide=bool(raw.get("auto_hide", default.auto_hide)),
            auto_detect_enabled=bool(raw.get("auto_detect_enabled", default.auto_detect_enabled)),
            minimal_mode=bool(raw.get("minimal_mode", default.minimal_mode)),
            overlay_opacity=_clamp_float(
                raw.get("overlay_opacity", default.overlay_opacity), default.overlay_opacity, 0.35, 1.0
            ),
            game_mode=game_mode,
            show_runner_up=bool(raw.get("show_runner_up", default.show_runner_up)),
            show_zero_markers=bool(raw.get("show_zero_markers", default.show_zero_markers)),
            sound_alerts=bool(raw.get("sound_alerts", default.sound_alerts)),
            use_adaptive_prior=bool(raw.get("use_adaptive_prior", default.use_adaptive_prior)),
            adaptive_prior_alpha=_clamp_float(
                raw.get("adaptive_prior_alpha", default.adaptive_prior_alpha),
                default.adaptive_prior_alpha,
                5.0,
                200.0,
            ),
            theme=theme,
            safe_manual_mode=bool(raw.get("safe_manual_mode", default.safe_manual_mode)),
            check_updates_on_startup=bool(
                raw.get("check_updates_on_startup", default.check_updates_on_startup)
            ),
            skipped_version=skipped_version,
            onboarding_completed=bool(raw.get("onboarding_completed", default.onboarding_completed)),
            snowfall_enabled=bool(raw.get("snowfall_enabled", default.snowfall_enabled)),
            snowfall_intensity=snowfall_intensity,
            sleep_when_game_closed=bool(raw.get("sleep_when_game_closed", default.sleep_when_game_closed)),
            map_url=map_url,
            map_preset=map_preset,
            map_opacity=_clamp_float(raw.get("map_opacity", default.map_opacity), default.map_opacity, 0.30, 1.00),
            map_click_through=bool(raw.get("map_click_through", default.map_click_through)),
            map_exclude_capture=bool(raw.get("map_exclude_capture", default.map_exclude_capture)),
            map_compact_css=bool(raw.get("map_compact_css", default.map_compact_css)),
            map_auto_unload_minutes=_clamp_int(
                raw.get("map_auto_unload_minutes", default.map_auto_unload_minutes),
                default.map_auto_unload_minutes,
                0,
                60,
            ),
            map_rect=map_rect,
        )
    except Exception:
        _backup_corrupt_file(path)
        cfg = AppConfig()
        try:
            save_config(cfg, path)
        except OSError:
            pass
        return cfg


def save_config(cfg: AppConfig, path: Path = CONFIG_PATH) -> None:
    """Persist configuration atomically to JSON."""
    content = json.dumps(asdict(cfg), ensure_ascii=False, indent=2)
    _atomic_write_text(path, content)

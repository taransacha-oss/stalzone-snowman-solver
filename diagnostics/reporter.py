"""Sanitized diagnostic bundle builder, GitHub issue URL builders, and community dataset export."""

from __future__ import annotations

import ctypes
import json
import platform
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from config import (
    ANALYTICS_PATH,
    CONFIG_PATH,
    LOGS_DIR,
    STATS_PATH,
    _atomic_write_text,
)
from diagnostics.logger import sanitize_text
from solver.models import NUM_CELLS, NUM_LEGENDARIES
from version import APP_NAME, APP_VERSION, ISSUES_URL

if TYPE_CHECKING:
    from storage.analytics_store import BoardAnalyticsRecord


def _get_screen_geometry() -> str:
    """Best-effort primary screen geometry without requiring a Qt event loop."""
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            w = int(user32.GetSystemMetrics(0))
            h = int(user32.GetSystemMetrics(1))
            if w > 0 and h > 0:
                return f"{w}x{h}"
        except Exception:
            pass
    return "unknown"


def collect_system_info() -> dict[str, Any]:
    """Collect non-PII system environment metadata for bug reports."""
    return {
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "os": sanitize_text(platform.platform()),
        "os_system": platform.system(),
        "os_release": platform.release(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "screen_geometry": _get_screen_geometry(),
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _anonymize_board_dict(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Extract strictly anonymized board payload with zero timestamps, paths, or PII."""
    y_raw = raw.get("yellow_indices")
    if not isinstance(y_raw, list):
        return None
    try:
        yellows = sorted({int(i) for i in y_raw if 0 <= int(i) < NUM_CELLS})
    except (TypeError, ValueError):
        return None
    if len(yellows) != NUM_LEGENDARIES:
        return None

    y_set = set(yellows)
    r_raw = raw.get("red_indices", [])
    reds: list[int] = []
    if isinstance(r_raw, list):
        try:
            reds = sorted({int(i) for i in r_raw if 0 <= int(i) < NUM_CELLS and int(i) not in y_set})
        except (TypeError, ValueError):
            reds = []

    mode = "turbovik" if str(raw.get("mode", "snowman")) == "turbovik" else "snowman"
    try:
        clicks = max(NUM_LEGENDARIES, min(NUM_CELLS, int(raw.get("clicks_used", NUM_LEGENDARIES))))
    except (TypeError, ValueError):
        clicks = NUM_LEGENDARIES

    return {
        "mode": mode,
        "clicks_used": clicks,
        "yellow_indices": yellows,
        "red_indices": reds,
        "full_reveal_seen": bool(raw.get("full_reveal_seen", False)),
    }


def export_anonymized_community_dataset(
    records: list[BoardAnalyticsRecord],
    out_path: Path,
) -> int:
    """Export strictly anonymized board layouts (zero timestamps, paths, or PII).

    Returns the number of exported valid boards.
    """
    boards: list[dict[str, Any]] = []
    for rec in records:
        item = _anonymize_board_dict(
            {
                "mode": rec.mode,
                "clicks_used": rec.clicks_used,
                "yellow_indices": rec.yellow_indices,
                "red_indices": rec.red_indices,
                "full_reveal_seen": rec.full_reveal_seen,
            }
        )
        if item is not None:
            boards.append(item)

    payload = {
        "app_version": APP_VERSION,
        "count": len(boards),
        "boards": boards,
    }
    _atomic_write_text(out_path, json.dumps(payload, ensure_ascii=False, indent=2))
    return len(boards)


def _anonymize_stats_json(stats_path: Path) -> str | None:
    """Read stats.json and return an anonymized JSON summary without timestamps or paths."""
    if not stats_path.exists():
        return None
    try:
        raw = json.loads(stats_path.read_text(encoding="utf-8-sig"))
        items = raw.get("records", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        clean_records: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            mode = "turbovik" if str(item.get("mode", "snowman")) == "turbovik" else "snowman"
            clean_records.append(
                {
                    "mode": mode,
                    "clicks_used": int(item.get("clicks_used", 0)),
                    "coals_spent": int(item.get("coals_spent", 0)),
                    "duration_sec": float(item.get("duration_sec", 0.0)),
                    "source": str(item.get("source", "live")),
                }
            )
        return json.dumps(
            {"app_version": APP_VERSION, "count": len(clean_records), "records": clean_records},
            ensure_ascii=False,
            indent=2,
        )
    except Exception:
        return None


def _anonymize_analytics_json(analytics_path: Path) -> str | None:
    """Read board_analytics.json and return strictly anonymized boards JSON."""
    if not analytics_path.exists():
        return None
    try:
        raw = json.loads(analytics_path.read_text(encoding="utf-8-sig"))
        items = raw.get("records", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        boards: list[dict[str, Any]] = []
        for item in items:
            if isinstance(item, dict):
                clean = _anonymize_board_dict(item)
                if clean is not None:
                    boards.append(clean)
        return json.dumps(
            {"app_version": APP_VERSION, "count": len(boards), "boards": boards},
            ensure_ascii=False,
            indent=2,
        )
    except Exception:
        return None


def create_diagnostic_bundle(
    out_dir: Path = LOGS_DIR,
    include_analytics: bool = False,
    config_path: Path = CONFIG_PATH,
    stats_path: Path = STATS_PATH,
    analytics_path: Path = ANALYTICS_PATH,
    logs_dir: Path = LOGS_DIR,
) -> Path:
    """Create a sanitized diagnostic_bundle_v{APP_VERSION}_{ts}.zip for bug reports."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bundle_path = out_dir / f"diagnostic_bundle_v{APP_VERSION}_{ts}.zip"
    suffix = 1
    while bundle_path.exists():
        bundle_path = out_dir / f"diagnostic_bundle_v{APP_VERSION}_{ts}_{suffix}.zip"
        suffix += 1

    with zipfile.ZipFile(bundle_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. System info
        sys_info = collect_system_info()
        zf.writestr(
            "system_info.json",
            sanitize_text(json.dumps(sys_info, ensure_ascii=False, indent=2)),
        )

        # 2. Rotating application logs
        if logs_dir.exists():
            log_candidates = [logs_dir / "app.log"] + [logs_dir / f"app.log.{i}" for i in range(1, 4)]
            for lp in log_candidates:
                if lp.is_file():
                    try:
                        text = lp.read_text(encoding="utf-8", errors="replace")
                        zf.writestr(lp.name, sanitize_text(text))
                    except OSError:
                        pass

            # 3. Recent crash dumps (both new and seen, up to 5 most recent)
            crash_files = sorted(
                (p for p in logs_dir.glob("crash_*.log") if p.is_file()),
                key=lambda p: (p.stat().st_mtime, p.name),
                reverse=True,
            )[:5]
            for cp in crash_files:
                try:
                    text = cp.read_text(encoding="utf-8", errors="replace")
                    zf.writestr(f"crashes/{cp.name}", sanitize_text(text))
                except OSError:
                    pass

        # 4. Sanitized config.json
        if config_path.is_file():
            try:
                cfg_text = config_path.read_text(encoding="utf-8-sig", errors="replace")
                zf.writestr("config.json", sanitize_text(cfg_text))
            except OSError:
                pass

        # 5. Optional anonymized stats & analytics
        if include_analytics:
            stats_anon = _anonymize_stats_json(stats_path)
            if stats_anon is not None:
                zf.writestr("stats_anonymized.json", sanitize_text(stats_anon))
            analytics_anon = _anonymize_analytics_json(analytics_path)
            if analytics_anon is not None:
                zf.writestr("analytics_anonymized.json", sanitize_text(analytics_anon))

    return bundle_path


def build_github_bug_issue_url(
    summary: str = "",
    bundle_name: str = "",
    crash_excerpt: str = "",
) -> str:
    """Build a URL-encoded GitHub Issue URL pre-filling bug_report.yml fields."""
    clean_summary = sanitize_text(summary).strip()
    clean_bundle = sanitize_text(bundle_name).strip()
    clean_excerpt = sanitize_text(crash_excerpt).strip()
    if len(clean_excerpt) > 1200:
        clean_excerpt = clean_excerpt[:1200] + "\n... [truncated]"

    os_label = sanitize_text(platform.platform())
    params: dict[str, str] = {
        "template": "bug_report.yml",
        "title": f"[Bug] {clean_summary}" if clean_summary else f"[Bug] v{APP_VERSION}: ",
        "version": f"v{APP_VERSION}",
        "os": os_label,
    }
    if clean_bundle:
        params["bundle"] = clean_bundle
    if clean_excerpt:
        params["logs"] = clean_excerpt

    return f"{ISSUES_URL}?{urlencode(params)}"


def build_github_dataset_issue_url(board_count: int, filename: str) -> str:
    """Build a URL-encoded GitHub Issue URL pre-filling community_dataset.yml fields."""
    count = max(0, int(board_count))
    clean_file = sanitize_text(Path(filename).name if filename else "").strip()
    params: dict[str, str] = {
        "template": "community_dataset.yml",
        "title": f"[Dataset] {count} boards (v{APP_VERSION})",
        "version": f"v{APP_VERSION}",
        "board_count": str(count),
    }
    if clean_file:
        params["dataset_file"] = clean_file
    return f"{ISSUES_URL}?{urlencode(params)}"

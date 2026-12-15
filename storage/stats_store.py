"""Persistent session statistics and coal savings tracking."""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from config import STATS_PATH

if TYPE_CHECKING:
    from storage.analytics_store import BoardAnalyticsRecord

RANDOM_BASELINE_CLICKS = 24.8  # Exact analytical expectation: 4 * 31 / 5
DIAMOND_BASELINE_CLICKS = 12.69  # Empirically measured optimal Bayesian Diamond baseline
OPTIMAL_SOLVER_BASELINE_CLICKS = 11.35  # Optimal exact-DP solver expected clicks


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


@dataclass
class CardRecord:
    """Single completed lottery card record."""

    timestamp: str
    mode: str  # "snowman" or "turbovik"
    cost_per_click: int  # 1 or 10
    clicks_used: int
    coals_spent: int
    duration_sec: float = 0.0
    source: str = "live"  # "live" or "manual"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CardRecord:
        if not isinstance(raw, dict):
            raise TypeError("CardRecord entry must be a dict")
        mode_raw = str(raw.get("mode", "snowman"))
        mode = "turbovik" if mode_raw == "turbovik" else "snowman"
        default_cost = 10 if mode == "turbovik" else 1
        cost_per_click = max(1, int(raw.get("cost_per_click", default_cost)))
        clicks_used = max(1, int(raw["clicks_used"]))
        coals_spent = max(0, int(raw.get("coals_spent", clicks_used * cost_per_click)))
        dur_raw = float(raw.get("duration_sec", 0.0))
        duration_sec = max(0.0, dur_raw) if math.isfinite(dur_raw) else 0.0
        return cls(
            timestamp=str(raw["timestamp"]),
            mode=mode,
            cost_per_click=cost_per_click,
            clicks_used=clicks_used,
            coals_spent=coals_spent,
            duration_sec=duration_sec,
            source=str(raw.get("source", "live")),
        )


@dataclass
class StatsSummary:
    """Aggregated performance metrics."""

    total_cards: int
    snowman_cards: int
    turbovik_cards: int
    total_clicks: int
    total_coals_spent: int
    avg_clicks_per_card: float
    best_card_clicks: int
    worst_card_clicks: int
    coals_saved_vs_random: float
    coals_saved_vs_diamond: float


@dataclass
class DetailedStats:
    """Rich chart-ready performance metrics combining session stats and board analytics."""

    clicks_histogram: dict[int, int] = field(default_factory=dict)
    recent_clicks: list[int] = field(default_factory=list)
    rolling_avg: list[float] = field(default_factory=list)
    luck_index: float = 0.0
    deviation_extra_clicks: float = 0.0
    follow_rate: float = 0.0
    current_streak_le11: int = 0
    best_streak_le11: int = 0
    avg_duration_sec: float = 0.0
    cards_per_hour: float = 0.0


def compute_detailed_stats(
    stats_records: list[CardRecord],
    analytics_records: list[BoardAnalyticsRecord],
    mode_filter: str | None = None,
) -> DetailedStats:
    """Compute histogram, rolling trend, luck index, deviation cost, streaks, and pace."""
    s_items = [r for r in stats_records if mode_filter is None or r.mode == mode_filter]
    a_items = [r for r in analytics_records if mode_filter is None or r.mode == mode_filter]

    # Histogram & streaks over filtered stats records
    raw_hist: dict[int, int] = {}
    cur_streak = 0
    best_streak = 0
    positive_durations: list[float] = []

    for rec in s_items:
        c = int(rec.clicks_used)
        raw_hist[c] = raw_hist.get(c, 0) + 1
        if c <= 11:
            cur_streak += 1
            if cur_streak > best_streak:
                best_streak = cur_streak
        else:
            cur_streak = 0
        if rec.duration_sec > 0.0 and math.isfinite(rec.duration_sec):
            positive_durations.append(float(rec.duration_sec))

    clicks_histogram = {k: raw_hist[k] for k in sorted(raw_hist)}

    # Last 50 cards + aligned 10-card rolling average
    recent_clicks = [int(r.clicks_used) for r in s_items[-50:]]
    rolling_avg: list[float] = []
    running_sum = 0
    for idx, val in enumerate(recent_clicks):
        running_sum += val
        if idx >= 10:
            running_sum -= recent_clicks[idx - 10]
            window_len = 10
        else:
            window_len = idx + 1
        rolling_avg.append(running_sum / window_len)

    # Pace metrics
    avg_duration_sec = (
        sum(positive_durations) / len(positive_durations) if positive_durations else 0.0
    )
    cards_per_hour = (3600.0 / avg_duration_sec) if avg_duration_sec > 0.0 else 0.0

    # Analytics-derived luck index, deviation extra clicks, and solver follow rate
    matched_replays = [r for r in a_items if r.solver_replay_clicks > 0]
    if matched_replays:
        mean_replay = sum(r.solver_replay_clicks for r in matched_replays) / len(matched_replays)
        luck_index = OPTIMAL_SOLVER_BASELINE_CLICKS - mean_replay
        deviation_extra_clicks = sum(
            r.clicks_used - r.solver_replay_clicks for r in matched_replays
        ) / len(matched_replays)
    else:
        luck_index = 0.0
        deviation_extra_clicks = 0.0

    total_moves = 0
    followed_moves = 0
    for rec in a_items:
        for mv in rec.move_history:
            total_moves += 1
            if mv.was_solver_best:
                followed_moves += 1
    follow_rate = (followed_moves / total_moves) if total_moves > 0 else 0.0

    return DetailedStats(
        clicks_histogram=clicks_histogram,
        recent_clicks=recent_clicks,
        rolling_avg=rolling_avg,
        luck_index=luck_index,
        deviation_extra_clicks=deviation_extra_clicks,
        follow_rate=follow_rate,
        current_streak_le11=cur_streak,
        best_streak_le11=best_streak,
        avg_duration_sec=avg_duration_sec,
        cards_per_hour=cards_per_hour,
    )


class StatsStore:
    """JSON-backed store for closed lottery cards."""

    def __init__(self, path: Path = STATS_PATH) -> None:
        self.path = path
        self.records: list[CardRecord] = []
        self.load()

    def load(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.records = []
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, list):
                raw_items = raw
            elif isinstance(raw, dict) and isinstance(raw.get("records"), list):
                raw_items = raw["records"]
            else:
                raise ValueError("Unsupported stats JSON structure")
        except Exception:
            try:
                backup = self.path.with_name(self.path.name + ".corrupt")
                os.replace(self.path, backup)
            except OSError:
                pass
            self.records = []
            return

        parsed: list[CardRecord] = []
        for item in raw_items:
            try:
                parsed.append(CardRecord.from_dict(item))
            except (KeyError, TypeError, ValueError):
                continue
        self.records = parsed

    def save(self) -> None:
        payload = {"records": [r.to_dict() for r in self.records]}
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        _atomic_write_text(self.path, content)

    def add_card(
        self,
        clicks_used: int,
        mode: str = "snowman",
        duration_sec: float = 0.0,
        source: str = "live",
    ) -> CardRecord:
        mode_norm = "turbovik" if mode == "turbovik" else "snowman"
        cost = 10 if mode_norm == "turbovik" else 1
        clicks_clean = max(1, int(clicks_used))
        dur_val = float(duration_sec)
        dur_clean = max(0.0, round(dur_val, 1)) if math.isfinite(dur_val) else 0.0
        rec = CardRecord(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            mode=mode_norm,
            cost_per_click=cost,
            clicks_used=clicks_clean,
            coals_spent=clicks_clean * cost,
            duration_sec=dur_clean,
            source=source,
        )
        self.records.append(rec)
        self.save()
        return rec

    def clear(self) -> None:
        self.records = []
        self.save()

    def summarize(self, mode_filter: str | None = None) -> StatsSummary:
        items = [r for r in self.records if mode_filter is None or r.mode == mode_filter]
        if not items:
            return StatsSummary(
                total_cards=0,
                snowman_cards=0,
                turbovik_cards=0,
                total_clicks=0,
                total_coals_spent=0,
                avg_clicks_per_card=0.0,
                best_card_clicks=0,
                worst_card_clicks=0,
                coals_saved_vs_random=0.0,
                coals_saved_vs_diamond=0.0,
            )

        total_clicks = sum(r.clicks_used for r in items)
        total_coals = sum(r.coals_spent for r in items)
        saved_random = sum((RANDOM_BASELINE_CLICKS - r.clicks_used) * r.cost_per_click for r in items)
        saved_diamond = sum((DIAMOND_BASELINE_CLICKS - r.clicks_used) * r.cost_per_click for r in items)

        return StatsSummary(
            total_cards=len(items),
            snowman_cards=sum(1 for r in items if r.mode == "snowman"),
            turbovik_cards=sum(1 for r in items if r.mode == "turbovik"),
            total_clicks=total_clicks,
            total_coals_spent=total_coals,
            avg_clicks_per_card=total_clicks / len(items),
            best_card_clicks=min(r.clicks_used for r in items),
            worst_card_clicks=max(r.clicks_used for r in items),
            coals_saved_vs_random=saved_random,
            coals_saved_vs_diamond=saved_diamond,
        )

"""Persistent full-board analytics dataset for Snowman Lottery pattern discovery.

Records exact 4-legendary layouts, full-reveal red/gray item distributions,
move-by-move decision histories, and uniform-solver replay benchmarks for every
completed card, enabling statistical bias testing and adaptive empirical priors.
"""

from __future__ import annotations

import csv
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from config import ANALYTICS_PATH, _atomic_write_text, _backup_corrupt_file
from solver.models import COLS, NUM_CELLS, NUM_LEGENDARIES


@dataclass
class MoveTrace:
    """One observed cell opening during a card."""

    step: int
    cell: int
    bg: str  # "yellow" | "red" | "gray"
    border: str  # "yellow" | "red" | "gray"
    prob_before: float = 0.0
    was_solver_best: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> MoveTrace:
        return cls(
            step=max(1, int(raw.get("step", 1))),
            cell=max(0, min(NUM_CELLS - 1, int(raw.get("cell", 0)))),
            bg=str(raw.get("bg", "gray")),
            border=str(raw.get("border", "gray")),
            prob_before=float(raw.get("prob_before", 0.0)),
            was_solver_best=bool(raw.get("was_solver_best", False)),
        )


@dataclass
class BoardAnalyticsRecord:
    """Complete record of one Snowman / Turbovik x10 lottery board."""

    timestamp: str
    mode: str  # "snowman" | "turbovik"
    clicks_used: int
    coals_spent: int
    yellow_indices: list[int]  # Always sorted, length 4, unique in 0..29
    red_indices: list[int] = field(default_factory=list)
    full_reveal_seen: bool = False
    move_history: list[MoveTrace] = field(default_factory=list)
    solver_replay_clicks: int = 0  # Exact clicks uniform solver takes on this exact layout
    duration_sec: float = 0.0
    source: str = "live"  # "live" | "manual" | "screenshot" | "imported"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["move_history"] = [m.to_dict() for m in self.move_history]
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BoardAnalyticsRecord:
        if not isinstance(raw, dict):
            raise ValueError("BoardAnalyticsRecord must be a dict")
        y_raw = raw.get("yellow_indices")
        if not isinstance(y_raw, list):
            raise ValueError("yellow_indices must be a list")
        yellows = sorted({int(i) for i in y_raw if 0 <= int(i) < NUM_CELLS})
        if len(yellows) != NUM_LEGENDARIES:
            raise ValueError(f"Expected {NUM_LEGENDARIES} unique yellow indices, got {len(yellows)}")

        y_set = set(yellows)
        r_raw = raw.get("red_indices", [])
        reds = (
            sorted({int(i) for i in r_raw if 0 <= int(i) < NUM_CELLS and int(i) not in y_set})
            if isinstance(r_raw, list)
            else []
        )

        moves: list[MoveTrace] = []
        raw_moves = raw.get("move_history", [])
        if isinstance(raw_moves, list):
            for item in raw_moves:
                if isinstance(item, dict):
                    try:
                        moves.append(MoveTrace.from_dict(item))
                    except (TypeError, ValueError):
                        continue

        mode = "turbovik" if str(raw.get("mode", "snowman")) == "turbovik" else "snowman"
        clicks = max(NUM_LEGENDARIES, min(NUM_CELLS, int(raw.get("clicks_used", NUM_LEGENDARIES))))
        cost = 10 if mode == "turbovik" else 1
        coals = int(raw.get("coals_spent", clicks * cost))
        if coals <= 0:
            coals = clicks * cost

        return cls(
            timestamp=str(raw.get("timestamp", "")),
            mode=mode,
            clicks_used=clicks,
            coals_spent=coals,
            yellow_indices=yellows,
            red_indices=reds,
            full_reveal_seen=bool(raw.get("full_reveal_seen", False)),
            move_history=moves,
            solver_replay_clicks=max(0, min(NUM_CELLS, int(raw.get("solver_replay_clicks", 0)))),
            duration_sec=max(0.0, float(raw.get("duration_sec", 0.0))),
            source=str(raw.get("source", "live")),
        )


class BoardAnalyticsStore:
    """Crash-safe JSON store for full Snowman Lottery board layouts & move histories."""

    def __init__(self, path: Path = ANALYTICS_PATH) -> None:
        self.path = path
        self.records: list[BoardAnalyticsRecord] = []
        self._last_added_monotonic: float = 0.0
        self.load()

    def load(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.records = []
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except Exception:
            _backup_corrupt_file(self.path)
            self.records = []
            return

        raw_list: list[Any] | None = None
        if isinstance(raw, list):
            raw_list = raw
        elif isinstance(raw, dict) and isinstance(raw.get("records"), list):
            raw_list = raw["records"]

        if raw_list is None:
            _backup_corrupt_file(self.path)
            self.records = []
            return

        loaded: list[BoardAnalyticsRecord] = []
        for item in raw_list:
            try:
                loaded.append(BoardAnalyticsRecord.from_dict(item))
            except Exception:
                continue
        self.records = loaded

    def save(self) -> None:
        payload = {"version": 1, "records": [r.to_dict() for r in self.records]}
        _atomic_write_text(self.path, json.dumps(payload, ensure_ascii=False, indent=2))

    def add_board(
        self,
        yellow_indices: list[int],
        clicks_used: int,
        mode: str = "snowman",
        red_indices: list[int] | None = None,
        full_reveal_seen: bool = False,
        move_history: list[MoveTrace] | None = None,
        solver_replay_clicks: int = 0,
        duration_sec: float = 0.0,
        source: str = "live",
        dedupe_window_sec: float = 15.0,
    ) -> BoardAnalyticsRecord | None:
        """Record a completed board. Deduplicates accidental duplicate saves of the exact same board."""
        yellows = sorted({int(i) for i in yellow_indices if 0 <= int(i) < NUM_CELLS})
        if len(yellows) != NUM_LEGENDARIES:
            return None

        y_set = set(yellows)
        reds = sorted({int(i) for i in (red_indices or []) if 0 <= int(i) < NUM_CELLS and int(i) not in y_set})

        now_mono = time.monotonic()
        if (
            self.records
            and dedupe_window_sec > 0.0
            and (now_mono - self._last_added_monotonic) <= dedupe_window_sec
            and self.records[-1].yellow_indices == yellows
            and self.records[-1].source == source
        ):
            # Enrich existing just-saved record if full reveal arrived slightly after completion
            latest = self.records[-1]
            if full_reveal_seen and not latest.full_reveal_seen:
                latest.red_indices = reds
                latest.full_reveal_seen = True
                self.save()
            return latest

        mode_norm = "turbovik" if mode == "turbovik" else "snowman"
        cost = 10 if mode_norm == "turbovik" else 1
        clicks = max(NUM_LEGENDARIES, min(NUM_CELLS, int(clicks_used)))
        rec = BoardAnalyticsRecord(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            mode=mode_norm,
            clicks_used=clicks,
            coals_spent=clicks * cost,
            yellow_indices=yellows,
            red_indices=reds,
            full_reveal_seen=bool(full_reveal_seen),
            move_history=list(move_history or []),
            solver_replay_clicks=max(0, min(NUM_CELLS, int(solver_replay_clicks))),
            duration_sec=round(max(0.0, float(duration_sec)), 1),
            source=source,
        )
        self.records.append(rec)
        self._last_added_monotonic = now_mono
        self.save()
        return rec

    def enrich_latest_full_reveal(self, yellow_indices: list[int], red_indices: list[int]) -> bool:
        """Attach full-reveal red cell indices to the most recently recorded card if yellows match."""
        if not self.records:
            return False
        yellows = sorted({int(i) for i in yellow_indices if 0 <= int(i) < NUM_CELLS})
        latest = self.records[-1]
        if latest.yellow_indices != yellows or latest.full_reveal_seen:
            return False
        y_set = set(yellows)
        latest.red_indices = sorted(
            {int(i) for i in red_indices if 0 <= int(i) < NUM_CELLS and int(i) not in y_set}
        )
        latest.full_reveal_seen = True
        self.save()
        return True

    def clear(self) -> None:
        self.records = []
        self._last_added_monotonic = 0.0
        self.save()

    def export_json(self, out_path: Path) -> None:
        payload = {"version": 1, "count": len(self.records), "records": [r.to_dict() for r in self.records]}
        _atomic_write_text(out_path, json.dumps(payload, ensure_ascii=False, indent=2))

    def export_csv(self, out_path: Path) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "timestamp",
                    "mode",
                    "clicks_used",
                    "coals_spent",
                    "solver_replay_clicks",
                    "yellow_coords",
                    "yellow_indices",
                    "red_count",
                    "full_reveal_seen",
                    "duration_sec",
                    "source",
                ]
            )
            for r in self.records:
                coords = " ".join(f"({i // COLS + 1},{i % COLS + 1})" for i in r.yellow_indices)
                writer.writerow(
                    [
                        r.timestamp,
                        r.mode,
                        r.clicks_used,
                        r.coals_spent,
                        r.solver_replay_clicks,
                        coords,
                        ";".join(str(i) for i in r.yellow_indices),
                        len(r.red_indices) if r.full_reveal_seen else "",
                        r.full_reveal_seen,
                        r.duration_sec,
                        r.source,
                    ]
                )

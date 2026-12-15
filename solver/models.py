"""Core domain models for the 5x6 Snowman / Turbovik x10 lottery."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

ROWS = 5
COLS = 6
NUM_CELLS = ROWS * COLS  # 30
NUM_LEGENDARIES = 4


class Rarity(str, Enum):
    """Item / border rarity levels in Snowman Lottery."""

    UNKNOWN = "unknown"
    GRAY = "gray"
    RED = "red"
    YELLOW = "yellow"

    @property
    def is_yellow(self) -> bool:
        return self == Rarity.YELLOW


@dataclass(frozen=True)
class CellObservation:
    """Observed state of a single board cell."""

    opened: bool = False
    bg: Rarity = Rarity.UNKNOWN
    border: Rarity = Rarity.UNKNOWN
    confidence: float = 1.0
    occluded: bool = False

    def signature(self) -> tuple[bool, bool, bool]:
        """Minimal solver-equivalent state: (opened, bg_is_yellow, border_is_yellow)."""
        if not self.opened:
            return (False, False, False)
        return (True, self.bg == Rarity.YELLOW, self.border == Rarity.YELLOW)


@dataclass
class BoardState:
    """Full 5x6 lottery board state."""

    cells: list[CellObservation] = field(
        default_factory=lambda: [CellObservation() for _ in range(NUM_CELLS)]
    )

    def copy(self) -> BoardState:
        return BoardState(cells=list(self.cells))

    def cell(self, row: int, col: int) -> CellObservation:
        return self.cells[row * COLS + col]

    def set_cell(self, row: int, col: int, obs: CellObservation) -> None:
        self.cells[row * COLS + col] = obs

    @property
    def opened_count(self) -> int:
        return sum(1 for c in self.cells if c.opened)

    @property
    def found_legendaries(self) -> int:
        return sum(1 for c in self.cells if c.opened and c.bg == Rarity.YELLOW)

    @property
    def is_complete(self) -> bool:
        return self.found_legendaries >= NUM_LEGENDARIES

    def solver_key(self) -> tuple[tuple[bool, bool, bool], ...]:
        """Hashable canonical key for caching solver results."""
        return tuple(c.signature() for c in self.cells)


@dataclass(frozen=True)
class MoveCandidate:
    """Scored candidate cell recommended by the solver."""

    index: int
    row: int
    col: int
    prob_yellow: float
    expected_remaining_clicks: float
    info_gain_bits: float
    is_probe: bool  # True if prob_yellow == 0.0 (pure radar scan!)
    is_guaranteed: bool  # True if prob_yellow == 1.0


@dataclass
class SolverResult:
    """Complete solver output for the current board state."""

    consistent: bool
    num_hypotheses: int
    found_legendaries: int
    remaining_legendaries: int
    probs: list[float]  # Length 30; opened cells have 1.0 if yellow else 0.0
    best_move: MoveCandidate | None
    runner_up: MoveCandidate | None
    ranked_moves: list[MoveCandidate]
    expected_remaining_clicks: float
    solver_mode: str  # "complete", "inconsistent", "opening_book", "exact_endgame", "lookahead_2ply", "forced"
    solve_time_ms: float

    def copy(self, solve_time_ms: float | None = None) -> SolverResult:
        """Return a shallow-safe clone with independent mutable lists."""
        return SolverResult(
            consistent=self.consistent,
            num_hypotheses=self.num_hypotheses,
            found_legendaries=self.found_legendaries,
            remaining_legendaries=self.remaining_legendaries,
            probs=list(self.probs),
            best_move=self.best_move,
            runner_up=self.runner_up,
            ranked_moves=list(self.ranked_moves),
            expected_remaining_clicks=self.expected_remaining_clicks,
            solver_mode=self.solver_mode,
            solve_time_ms=self.solve_time_ms if solve_time_ms is None else solve_time_ms,
        )


def idx_to_rc(index: int) -> tuple[int, int]:
    return divmod(index, COLS)


def rc_to_idx(row: int, col: int) -> int:
    return row * COLS + col


def orthogonal_neighbors(index: int) -> list[int]:
    r, c = idx_to_rc(index)
    out: list[int] = []
    if r > 0:
        out.append((r - 1) * COLS + c)
    if r < ROWS - 1:
        out.append((r + 1) * COLS + c)
    if c > 0:
        out.append(r * COLS + (c - 1))
    if c < COLS - 1:
        out.append(r * COLS + (c + 1))
    return out

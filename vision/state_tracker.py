"""Monotonic temporal board state tracker with debounce, anti-tooltip occlusion guard,
logical consistency guard, and automatic card-completion / new-card lifecycle tracking.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from solver.engine import SnowmanSolver
from solver.models import NUM_CELLS, NUM_LEGENDARIES, BoardState, CellObservation, Rarity
from vision.cell_classifier import CellDebugInfo


@dataclass
class TrackerUpdate:
    """Output produced by StateTracker on every captured frame."""

    lottery_visible: bool
    board: BoardState
    board_changed: bool
    conflict_warning: bool
    completed_card_clicks: int | None  # Non-None on the exact frame a card finishes
    completed_card_duration_sec: float
    valid_cells_count: int
    status_message: str


class StateTracker:
    """Maintains a clean, flicker-free BoardState across noisy live screen frames."""

    def __init__(
        self,
        solver: SnowmanSolver,
        debounce_frames: int = 2,
        min_valid_cells_visible: int = 21,
        hide_after_missing_frames: int = 4,
        conflict_recovery_frames: int = 4,
    ) -> None:
        self.solver = solver
        self.debounce_frames = max(1, debounce_frames)
        self.min_valid_cells_visible = min_valid_cells_visible
        self.hide_after_missing_frames = max(1, hide_after_missing_frames)
        self.conflict_recovery_frames = max(2, conflict_recovery_frames)

        self.board = BoardState()
        self.lottery_visible = False
        self._missing_streak = 0
        self._reset_streak = 0
        self._small_reset_streak = 0
        self._conflict_streak = 0

        # Sustained-conflict self-healing snapshot debounce
        self._recovery_key: tuple[tuple[bool, bool, bool], ...] | None = None
        self._recovery_streak: int = 0

        # Per-cell candidate debounce: idx -> (signature, consecutive_frames, CellObservation)
        self._pending: dict[int, tuple[tuple[bool, bool, bool], int, CellObservation]] = {}

        # Card lifecycle tracking for accurate coal accounting
        self._card_started_at: float = time.monotonic()
        self._card_logged: bool = False
        self._observed_from_fresh_or_inprogress: bool = False
        self._has_inprogress_commit: bool = False
        self._last_inprogress_opened: int = 0
        self._last_inprogress_found: int = 0

    def reset_card(self) -> None:
        """Manually or automatically start tracking a fresh card."""
        self.board = BoardState()
        self._pending.clear()
        self._reset_streak = 0
        self._small_reset_streak = 0
        self._conflict_streak = 0
        self._recovery_key = None
        self._recovery_streak = 0
        self._card_started_at = time.monotonic()
        self._card_logged = False
        self._observed_from_fresh_or_inprogress = True
        self._has_inprogress_commit = False
        self._last_inprogress_opened = 0
        self._last_inprogress_found = 0

    def set_manual_cell(self, idx: int, obs: CellObservation) -> None:
        """Allow manual override of any cell from the Control Window."""
        if not (0 <= idx < NUM_CELLS):
            raise IndexError(f"Cell index {idx} out of range 0..{NUM_CELLS - 1}")
        self.board.cells[idx] = obs
        self._pending.pop(idx, None)
        self._conflict_streak = 0
        self._recovery_key = None
        self._recovery_streak = 0
        self._reset_streak = 0
        self._small_reset_streak = 0
        if not self.board.is_complete:
            self._observed_from_fresh_or_inprogress = True
            self._last_inprogress_opened = self.board.opened_count
            self._last_inprogress_found = self.board.found_legendaries
            if self.board.opened_count > 0:
                self._has_inprogress_commit = True

    def _is_board_consistent(self, board: BoardState) -> bool:
        """Return True iff `board` is logically consistent with SnowmanSolver's 4-legendary rules."""
        if board.found_legendaries > NUM_LEGENDARIES:
            return False
        return len(self.solver.filter_hypotheses(board)) > 0

    def _build_live_recovery_board(self, cell_infos: list[CellDebugInfo]) -> BoardState:
        """Construct a fresh board from current high-confidence observations, keeping occluded cells."""
        recovered = self.board.copy()
        for i, info in enumerate(cell_infos):
            obs = info.observation
            if not info.valid_lottery_cell or obs.occluded:
                continue
            if obs.opened and obs.confidence >= 0.62:
                recovered.cells[i] = obs
            elif (not obs.opened) and obs.confidence >= 0.72:
                recovered.cells[i] = CellObservation(opened=False, confidence=obs.confidence)
        return recovered

    def process_frame(self, cell_infos: list[CellDebugInfo], valid_count: int) -> TrackerUpdate:
        """Consume one classified frame (30 cells) and emit a stabilized TrackerUpdate."""
        if len(cell_infos) != NUM_CELLS:
            return TrackerUpdate(
                lottery_visible=self.lottery_visible,
                board=self.board.copy(),
                board_changed=False,
                conflict_warning=False,
                completed_card_clicks=None,
                completed_card_duration_sec=0.0,
                valid_cells_count=valid_count,
                status_message="Некорректное число ячеек",
            )

        # 1. Presence / Auto-hide check
        if valid_count < self.min_valid_cells_visible:
            self._missing_streak += 1
            if self._missing_streak >= self.hide_after_missing_frames:
                self.lottery_visible = False
                self._pending.clear()
                self._reset_streak = 0
                self._small_reset_streak = 0
                self._recovery_key = None
                self._recovery_streak = 0
            return TrackerUpdate(
                lottery_visible=self.lottery_visible,
                board=self.board.copy(),
                board_changed=False,
                conflict_warning=False,
                completed_card_clicks=None,
                completed_card_duration_sec=0.0,
                valid_cells_count=valid_count,
                status_message="Окно лотереи скрыто",
            )

        self._missing_streak = 0
        self.lottery_visible = True

        # 2. Detect card reset (new lottery card opened or mode tab switched!)
        reverted_clean = 0
        reverted_strong = 0
        clean_unopened_now = 0
        clean_opened_now = 0
        clean_yellows_now = 0
        for i, info in enumerate(cell_infos):
            obs = info.observation
            if not info.valid_lottery_cell or obs.occluded:
                continue
            if not obs.opened and obs.confidence >= 0.72:
                clean_unopened_now += 1
                if self.board.cells[i].opened:
                    reverted_clean += 1
                    if obs.confidence >= 0.78:
                        reverted_strong += 1
            elif obs.opened and obs.confidence >= 0.48:
                clean_opened_now += 1
                if obs.bg == Rarity.YELLOW:
                    clean_yellows_now += 1

        # Trigger reset ONLY when previously opened cells genuinely revert to unopened blue,
        # or a nearly full board (>=25 opened) suddenly has many clean unopened cells.
        # (Does NOT false-reset a completed card solved in <25 clicks prior to auto-reveal!)
        is_reset_frame = (
            reverted_clean >= 4
            or (self.board.is_complete and self.board.opened_count >= 4 and reverted_clean >= 3)
            or (self.board.opened_count >= 25 and clean_unopened_now >= 12)
            or (self.board.opened_count >= 28 and clean_unopened_now >= 6)
        )
        is_small_reset = (
            0 < self.board.opened_count < 4
            and reverted_strong == self.board.opened_count
            and clean_opened_now == 0
        )

        if is_reset_frame:
            self._reset_streak += 1
            self._small_reset_streak = 0
            if self._reset_streak >= self.debounce_frames:
                self.reset_card()
                # Apply high-confidence opened cells on the brand new card only if logically consistent
                seed_board = BoardState()
                for i, info in enumerate(cell_infos):
                    obs = info.observation
                    if (
                        info.valid_lottery_cell
                        and obs.opened
                        and not obs.occluded
                        and obs.confidence >= 0.65
                    ):
                        seed_board.cells[i] = obs
                if seed_board.opened_count > 0 and self._is_board_consistent(seed_board):
                    self.board = seed_board
                    if not self.board.is_complete:
                        self._last_inprogress_opened = self.board.opened_count
                        self._last_inprogress_found = self.board.found_legendaries
                        self._has_inprogress_commit = True
                return TrackerUpdate(
                    lottery_visible=True,
                    board=self.board.copy(),
                    board_changed=True,
                    conflict_warning=False,
                    completed_card_clicks=None,
                    completed_card_duration_sec=0.0,
                    valid_cells_count=valid_count,
                    status_message="Новая карточка обнаружена",
                )
            return TrackerUpdate(
                lottery_visible=True,
                board=self.board.copy(),
                board_changed=False,
                conflict_warning=False,
                completed_card_clicks=None,
                completed_card_duration_sec=0.0,
                valid_cells_count=valid_count,
                status_message="Переход на новую карту...",
            )
        else:
            self._reset_streak = 0

        if is_small_reset:
            self._small_reset_streak += 1
            if self._small_reset_streak >= max(3, self.debounce_frames + 1):
                self.reset_card()
                return TrackerUpdate(
                    lottery_visible=True,
                    board=self.board.copy(),
                    board_changed=True,
                    conflict_warning=False,
                    completed_card_clicks=None,
                    completed_card_duration_sec=0.0,
                    valid_cells_count=valid_count,
                    status_message="Новая карточка обнаружена",
                )
        else:
            self._small_reset_streak = 0

        # If this is the very first visible frame and the board is ALREADY completely revealed,
        # display it cleanly without falsely logging it as a freshly completed session card.
        if (
            not self._observed_from_fresh_or_inprogress
            and self.board.opened_count == 0
            and (
                clean_opened_now >= NUM_CELLS
                or (clean_yellows_now >= NUM_LEGENDARIES and clean_opened_now >= 18)
            )
        ):
            for i, info in enumerate(cell_infos):
                obs = info.observation
                if info.valid_lottery_cell and obs.opened and not obs.occluded and obs.confidence >= 0.48:
                    self.board.cells[i] = obs
            self._card_logged = True
            return TrackerUpdate(
                lottery_visible=True,
                board=self.board.copy(),
                board_changed=True,
                conflict_warning=False,
                completed_card_clicks=None,
                completed_card_duration_sec=0.0,
                valid_cells_count=valid_count,
                status_message="Карта уже полностью открыта",
            )

        if clean_opened_now < NUM_CELLS and clean_yellows_now < NUM_LEGENDARIES:
            self._observed_from_fresh_or_inprogress = True

        # 3. Monotonic per-cell debounce update (prevents tooltip occlusion & animation flicker)
        candidate_board = self.board.copy()
        proposed_changes = 0
        cosmetic_changed = False
        reclassify_frames = max(4, self.debounce_frames * 2)

        for i, info in enumerate(cell_infos):
            obs = info.observation
            cur = self.board.cells[i]

            if not info.valid_lottery_cell or obs.occluded or obs.confidence < 0.48:
                # Ignore occluded / hovered / mid-animation cells; keep previous known state!
                continue

            if not obs.opened:
                # Monotonic lock: never downgrade a committed OPENED cell to UNOPENED
                # (handled only by full card reset or sustained conflict recovery).
                continue

            # Cell is read as OPENED cleanly
            if cur.opened and cur.signature() == obs.signature():
                # Update cosmetic Red/Gray refinement if confidence improved
                if cur.bg != obs.bg or cur.border != obs.border:
                    if obs.confidence > cur.confidence:
                        candidate_board.cells[i] = obs
                        cosmetic_changed = True
                self._pending.pop(i, None)
                continue

            # New opened cell (or opened cell whose solver signature persistently changed)
            sig = obs.signature()
            prev_pend = self._pending.get(i)
            if prev_pend is not None and prev_pend[0] == sig:
                streak = prev_pend[1] + 1
            else:
                streak = 1
            self._pending[i] = (sig, streak, obs)

            if not cur.opened:
                if streak >= self.debounce_frames:
                    candidate_board.cells[i] = obs
                    proposed_changes += 1
            else:
                # Allow self-healing an already-opened cell if confidence is decisively higher,
                # OR if a high-confidence new signature persists across sustained frames.
                if (streak >= self.debounce_frames and obs.confidence >= cur.confidence + 0.12) or (
                    streak >= reclassify_frames
                    and obs.confidence >= 0.72
                    and obs.confidence >= cur.confidence - 0.05
                ):
                    candidate_board.cells[i] = obs
                    proposed_changes += 1

        if proposed_changes == 0:
            if cosmetic_changed:
                self.board = candidate_board
            return TrackerUpdate(
                lottery_visible=True,
                board=self.board.copy(),
                board_changed=False,
                conflict_warning=(self._conflict_streak >= 6),
                completed_card_clicks=None,
                completed_card_duration_sec=0.0,
                valid_cells_count=valid_count,
                status_message="Стабильно",
            )

        # 4. Logical consistency guard + automatic conflict recovery if a misread cell got locked
        recovered_from_conflict = False
        if not self._is_board_consistent(candidate_board):
            self._conflict_streak += 1
            live_board = self._build_live_recovery_board(cell_infos)
            if live_board.solver_key() != self.board.solver_key() and self._is_board_consistent(live_board):
                live_key = live_board.solver_key()
                if live_key == self._recovery_key:
                    self._recovery_streak += 1
                else:
                    self._recovery_key = live_key
                    self._recovery_streak = 1

                if (
                    self._conflict_streak >= self.conflict_recovery_frames
                    and self._recovery_streak >= max(2, self.debounce_frames)
                ):
                    candidate_board = live_board
                    recovered_from_conflict = True
                    self._pending.clear()
                    self._recovery_key = None
                    self._recovery_streak = 0
            else:
                self._recovery_key = None
                self._recovery_streak = 0

            if not recovered_from_conflict:
                return TrackerUpdate(
                    lottery_visible=True,
                    board=self.board.copy(),
                    board_changed=False,
                    conflict_warning=(self._conflict_streak >= 6),
                    completed_card_clicks=None,
                    completed_card_duration_sec=0.0,
                    valid_cells_count=valid_count,
                    status_message="Проверка согласованности кадра...",
                )

        # Commit validated changes!
        prev_opened = self.board.opened_count
        prev_found = self.board.found_legendaries
        if prev_found < NUM_LEGENDARIES and prev_opened < NUM_CELLS:
            self._last_inprogress_opened = prev_opened
            self._last_inprogress_found = prev_found
            if prev_opened > 0:
                self._has_inprogress_commit = True

        self.board = candidate_board
        self._conflict_streak = 0
        self._recovery_key = None
        self._recovery_streak = 0
        if not self.board.is_complete and self.board.opened_count < NUM_CELLS:
            self._last_inprogress_opened = self.board.opened_count
            self._last_inprogress_found = self.board.found_legendaries
            if self.board.opened_count > 0:
                self._has_inprogress_commit = True

        # 5. Detect card completion and compute exact clicks spent (accounting for auto-reveal!)
        completed_clicks: int | None = None
        completed_dur = 0.0
        if self.board.is_complete and not self._card_logged and self._observed_from_fresh_or_inprogress:
            new_opened = self.board.opened_count
            needed = max(1, NUM_LEGENDARIES - self._last_inprogress_found)
            delta_opened = new_opened - self._last_inprogress_opened

            if not self._has_inprogress_commit and self._last_inprogress_opened == 0 and new_opened >= 28:
                # Jumped directly from empty board to full reveal without intermediate clicks observed
                completed_clicks = None
            elif (
                self._last_inprogress_found < NUM_LEGENDARIES
                and new_opened >= 28
                and clean_unopened_now == 0
                and (
                    (new_opened == NUM_CELLS and delta_opened > needed)
                    or delta_opened >= needed + 2
                )
            ):
                # Game auto-revealed the remaining cells right after finding the 4th legendary!
                completed_clicks = min(NUM_CELLS, self._last_inprogress_opened + needed)
            else:
                completed_clicks = new_opened

            if completed_clicks is not None:
                completed_dur = max(0.0, time.monotonic() - self._card_started_at)
            self._card_logged = True

        status = (
            "Карта завершена!"
            if self.board.is_complete
            else ("Состояние восстановлено" if recovered_from_conflict else "Обновлено")
        )
        return TrackerUpdate(
            lottery_visible=True,
            board=self.board.copy(),
            board_changed=True,
            conflict_warning=False,
            completed_card_clicks=completed_clicks,
            completed_card_duration_sec=completed_dur,
            valid_cells_count=valid_count,
            status_message=status,
        )

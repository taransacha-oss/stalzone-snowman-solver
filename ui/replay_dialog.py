"""Interactive step-by-step Board Replay Dialog for completed Snowman Lottery cards."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from solver.engine import SnowmanSolver
from solver.models import COLS, NUM_CELLS, BoardState, CellObservation, Rarity, SolverResult
from storage.analytics_store import BoardAnalyticsRecord
from ui.themes import THEME_WINTER, get_theme_palette, get_theme_stylesheet, normalize_theme_name


def _rarity_from_str(val: str) -> Rarity:
    low = str(val or "").lower()
    if low == "yellow":
        return Rarity.YELLOW
    if low == "red":
        return Rarity.RED
    if low == "gray":
        return Rarity.GRAY
    return Rarity.UNKNOWN


class BoardReplayDialog(QDialog):
    """Step-by-step interactive replay of a BoardAnalyticsRecord."""

    def __init__(
        self,
        record: BoardAnalyticsRecord,
        solver: SnowmanSolver | None = None,
        theme_name: str = THEME_WINTER,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.record = record
        self.solver = solver if solver is not None else SnowmanSolver(use_opening_book=True)
        self._theme = normalize_theme_name(theme_name)
        self._total_steps = len(record.move_history)
        self._current_step = 0
        self._step_cache: dict[int, tuple[BoardState, SolverResult | None]] = {}

        self.setWindowTitle(f"Повтор партии — {record.timestamp or 'Карточка'}")
        self.resize(840, 560)
        self.setStyleSheet(get_theme_stylesheet(self._theme))

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        # Header summary strip
        hdr = QFrame()
        hdr.setObjectName("glassPanel")
        hdr_l = QHBoxLayout(hdr)
        hdr_l.setContentsMargins(12, 8, 12, 8)
        mode_lbl = "Турбовик ×10" if record.mode == "turbovik" else "Снеговик ×1"
        replay_part = (
            f"  ·  Идеал солвера: {record.solver_replay_clicks} ходов "
            f"(Δ = {record.clicks_used - record.solver_replay_clicks:+d})"
            if record.solver_replay_clicks > 0
            else ""
        )
        self.lbl_card_summary = QLabel(
            f"{record.timestamp or 'Без даты'}  ·  {mode_lbl}  ·  "
            f"Твои ходы: {record.clicks_used} ({record.coals_spent} уг.){replay_part}"
        )
        self.lbl_card_summary.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        hdr_l.addWidget(self.lbl_card_summary, 1)

        self.chk_reveal_final = QCheckBox("Показать 4 кейса (спойлер)")
        self.chk_reveal_final.setChecked(self._total_steps == 0)
        self.chk_reveal_final.toggled.connect(lambda _c: self._render_step(self._current_step))
        hdr_l.addWidget(self.chk_reveal_final)
        root.addWidget(hdr)

        # Center area: 5x6 board + step details sidebar
        body = QHBoxLayout()
        body.setSpacing(14)

        board_frame = QFrame()
        board_frame.setObjectName("glassPanel")
        grid = QGridLayout(board_frame)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setSpacing(7)
        self.tiles: list[QLabel] = []
        for idx in range(NUM_CELLS):
            r, c = divmod(idx, COLS)
            tile = QLabel()
            tile.setFixedSize(84, 68)
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile.setWordWrap(True)
            grid.addWidget(tile, r, c)
            self.tiles.append(tile)
        body.addWidget(board_frame, 3)

        side = QVBoxLayout()
        side.setSpacing(10)

        step_box = QGroupBox("Анализ текущего шага")
        step_l = QVBoxLayout(step_box)
        self.lbl_step_title = QLabel("Шаг 0")
        self.lbl_step_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        step_l.addWidget(self.lbl_step_title)

        self.lbl_step_detail = QLabel("")
        self.lbl_step_detail.setWordWrap(True)
        step_l.addWidget(self.lbl_step_detail)
        step_l.addStretch()
        side.addWidget(step_box, 2)

        legend_box = QGroupBox("Легенда и финальные 4 кейса")
        leg_l = QVBoxLayout(legend_box)
        coords_str = ", ".join(f"({i // COLS + 1},{i % COLS + 1})" for i in record.yellow_indices)
        self.lbl_legend = QLabel(
            f"★ 4 легендарных кейса: {coords_str}\n"
            f"• Зелёная рамка: ход игрока совпал с #1 солвера\n"
            f"• Оранжевая рамка: фактический клик игрока\n"
            f"• Голубая рамка: рекомендация солвера #1"
        )
        self.lbl_legend.setWordWrap(True)
        leg_l.addWidget(self.lbl_legend)
        side.addWidget(legend_box, 1)

        body.addLayout(side, 2)
        root.addLayout(body, 1)

        # Playback controls bar
        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)

        self.btn_first = QPushButton("⏮")
        self.btn_first.setFixedWidth(40)
        self.btn_first.clicked.connect(lambda: self.set_step(0))
        ctrl.addWidget(self.btn_first)

        self.btn_prev = QPushButton("◀ Назад")
        self.btn_prev.clicked.connect(lambda: self.set_step(self._current_step - 1))
        ctrl.addWidget(self.btn_prev)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, max(0, self._total_steps))
        self.slider.setValue(0)
        self.slider.valueChanged.connect(self.set_step)
        ctrl.addWidget(self.slider, 1)

        self.lbl_step_counter = QLabel(f"Шаг 0 / {self._total_steps}")
        self.lbl_step_counter.setFixedWidth(92)
        self.lbl_step_counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ctrl.addWidget(self.lbl_step_counter)

        self.btn_next = QPushButton("Вперёд ▶")
        self.btn_next.setObjectName("primaryBtn")
        self.btn_next.clicked.connect(lambda: self.set_step(self._current_step + 1))
        ctrl.addWidget(self.btn_next)

        self.btn_last = QPushButton("⏭")
        self.btn_last.setFixedWidth(40)
        self.btn_last.clicked.connect(lambda: self.set_step(self._total_steps))
        ctrl.addWidget(self.btn_last)

        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.accept)
        ctrl.addWidget(btn_close)

        root.addLayout(ctrl)

        self._render_step(0)

    def _get_step_state(self, step: int) -> tuple[BoardState, SolverResult | None]:
        step = max(0, min(self._total_steps, step))
        cached = self._step_cache.get(step)
        if cached is not None:
            return cached
        board = BoardState()
        for mv in self.record.move_history[:step]:
            board.cells[mv.cell] = CellObservation(
                opened=True,
                bg=_rarity_from_str(mv.bg),
                border=_rarity_from_str(mv.border),
                confidence=1.0,
            )
        res = self.solver.solve(board, use_cache=True)
        self._step_cache[step] = (board, res)
        return board, res

    def set_step(self, step: int) -> None:
        clamped = max(0, min(self._total_steps, int(step)))
        self._current_step = clamped
        self.slider.blockSignals(True)
        self.slider.setValue(clamped)
        self.slider.blockSignals(False)
        self._render_step(clamped)

    def _render_step(self, step: int) -> None:
        p = get_theme_palette(self._theme)
        board, res = self._get_step_state(step)
        yellow_set = set(self.record.yellow_indices)
        red_set = set(self.record.red_indices)
        reveal_final = self.chk_reveal_final.isChecked() or (step == self._total_steps)

        next_move = self.record.move_history[step] if step < self._total_steps else None
        player_cell = next_move.cell if next_move is not None else -1
        solver_best = (
            res.best_move.index
            if (
                self._total_steps > 0
                and next_move is not None
                and res is not None
                and res.consistent
                and res.best_move is not None
            )
            else -1
        )

        self.lbl_step_counter.setText(f"Шаг {step} / {self._total_steps}")
        self.btn_first.setEnabled(step > 0)
        self.btn_prev.setEnabled(step > 0)
        self.btn_next.setEnabled(step < self._total_steps)
        self.btn_last.setEnabled(step < self._total_steps)

        for idx, tile in enumerate(self.tiles):
            r, c = divmod(idx, COLS)
            obs = board.cells[idx]
            if obs.opened:
                if obs.bg == Rarity.YELLOW:
                    bg_css, title = "#8f6114", "★ КЕЙС"
                elif obs.bg == Rarity.RED:
                    bg_css, title = "#6f1d28", "Редк."
                else:
                    bg_css, title = "#373f4d", "Обыч."

                if obs.border == Rarity.YELLOW:
                    bd_css, bd_txt = "#f7b529", "[Жёлт.]"
                elif obs.border == Rarity.RED:
                    bd_css, bd_txt = "#e2475f", "[Красн.]"
                else:
                    bd_css, bd_txt = "#94a3b8", "[Сер.]"

                tile.setText(f"({r+1},{c+1})\n{title}\n{bd_txt}")
                tile.setStyleSheet(
                    f"background-color: {bg_css}; border: 2px dashed {bd_css}; "
                    f"border-radius: 7px; color: #ffffff; font-size: 8pt; font-weight: 600;"
                )
            else:
                prob = res.probs[idx] if (res is not None and res.consistent) else 0.0
                pct_str = f"{int(round(prob * 100))}%" if (res is not None and res.consistent) else "?"
                is_player = idx == player_cell
                is_best = idx == solver_best
                spoiler_star = " ★" if (reveal_final and idx in yellow_set) else (" ◆" if (reveal_final and idx in red_set) else "")

                if is_player and is_best:
                    tile.setText(f"({r+1},{c+1}){spoiler_star}\n✓ #1 ИГРОК\n{pct_str}")
                    tile.setStyleSheet(
                        "background-color: #0e3d30; border: 2.5px solid #24f5a5; "
                        "border-radius: 7px; color: #8affd4; font-size: 8pt; font-weight: 700;"
                    )
                elif is_player:
                    tile.setText(f"({r+1},{c+1}){spoiler_star}\n▶ ИГРОК\n{pct_str}")
                    tile.setStyleSheet(
                        "background-color: #42260d; border: 2.5px solid #ff9d3b; "
                        "border-radius: 7px; color: #ffd49e; font-size: 8pt; font-weight: 700;"
                    )
                elif is_best:
                    tile.setText(f"({r+1},{c+1}){spoiler_star}\n#1 СОЛВЕР\n{pct_str}")
                    tile.setStyleSheet(
                        "background-color: #0e3447; border: 2.5px solid #38d9f5; "
                        "border-radius: 7px; color: #8af0ff; font-size: 8pt; font-weight: 700;"
                    )
                elif reveal_final and idx in yellow_set:
                    tile.setText(f"({r+1},{c+1})\n★ КЕЙС\n({pct_str})")
                    tile.setStyleSheet(
                        "background-color: #4a3510; border: 2px solid #f7b529; "
                        "border-radius: 7px; color: #ffe27a; font-size: 8pt; font-weight: 700;"
                    )
                else:
                    tile.setText(f"({r+1},{c+1}){spoiler_star}\n{pct_str}")
                    tile.setStyleSheet(
                        f"background-color: {p['bg_input']}; border: 1px solid {p['border']}; "
                        f"border-radius: 7px; color: {p['text_secondary']}; font-size: 8pt;"
                    )

        # Update sidebar text
        if self._total_steps == 0:
            self.lbl_step_title.setText("Пошаговая запись отсутствует")
            self.lbl_step_detail.setText(
                "Эта карта была сохранена без пошаговой истории кликов (например, со скриншота).\n"
                "На поле показаны итоговые 4 легендарных кейса."
            )
            return

        if next_move is None:
            matched = sum(1 for m in self.record.move_history if m.was_solver_best)
            rate = (matched / self._total_steps) * 100.0 if self._total_steps else 0.0
            self.lbl_step_title.setText(f"Финал (Шаг {step} из {self._total_steps})")
            self.lbl_step_detail.setText(
                f"Карта завершена за {self.record.clicks_used} ходов.\n"
                f"Совпадений с #1 солвера: {matched}/{self._total_steps} ({rate:.0f}%).\n"
                f"Все 4 легендарных кейса показаны на поле."
            )
            return

        pr, pc = divmod(next_move.cell, COLS)
        p_before = next_move.prob_before * 100.0
        best_txt = "—"
        if solver_best >= 0:
            br, bc = divmod(solver_best, COLS)
            bp = (res.probs[solver_best] * 100.0) if (res is not None and res.consistent) else 0.0
            best_txt = f"({br+1}, {bc+1}) [{bp:.1f}%]"

        match_str = "✓ Совпало с #1 солвера!" if (next_move.cell == solver_best or next_move.was_solver_best) else "Отклонение от #1 солвера"
        bg_ru = {"yellow": "ЛЕГЕНДАРНЫЙ КЕЙС", "red": "Редкий", "gray": "Обычный"}.get(next_move.bg, next_move.bg)
        bd_ru = {"yellow": "Жёлтая (кейс рядом!)", "red": "Красная", "gray": "Серая (нет кейсов рядом)"}.get(
            next_move.border, next_move.border
        )

        self.lbl_step_title.setText(f"Перед ходом #{step + 1} из {self._total_steps}")
        self.lbl_step_detail.setText(
            f"Ход игрока: ({pr+1}, {pc+1})\n"
            f"Шанс до клика: {p_before:.1f}%\n"
            f"Солвер #1 советовал: {best_txt}\n"
            f"Вердикт: {match_str}\n\n"
            f"Результат открытия:\n"
            f"• Фон: {bg_ru}\n"
            f"• Рамка: {bd_ru}"
        )

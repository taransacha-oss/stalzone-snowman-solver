"""Subtle two-layer procedural snowfall overlay for ControlWindow.

IMPORTANT:
- WA_TranslucentBackground is ONLY used on this child widget inside ControlWindow,
  NEVER on LotteryOverlay (which uses Win32 LWA_COLORKEY + WDA_EXCLUDEFROMCAPTURE).
- Automatically pauses its ~30 FPS QTimer when hidden or when its parent window
  is hidden/minimized (0% CPU in system tray / background).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

SNOWFALL_PRESETS: dict[str, int] = {
    "light": 24,
    "medium": 45,
    "blizzard": 78,
}

DEFAULT_INTENSITY = "medium"
TARGET_FPS_MS = 33  # ~30 FPS


def normalize_snowfall_intensity(intensity: str | None) -> str:
    key = str(intensity or DEFAULT_INTENSITY).strip().lower()
    return key if key in SNOWFALL_PRESETS else DEFAULT_INTENSITY


@dataclass
class _Snowflake:
    x: float
    y: float
    layer: int  # 0 = distant frost dot, 1 = closer geometric flake
    radius: float
    vy: float  # pixels per second
    vx_base: float
    sway_amp: float
    sway_freq: float
    phase: float
    alpha: int
    angle: float
    rot_speed: float


class SnowfallOverlayWidget(QWidget):
    """Transparent click-through snowfall overlay mounted over a parent QWidget/QMainWindow."""

    def __init__(
        self,
        parent: QWidget,
        enabled: bool = True,
        intensity: str = DEFAULT_INTENSITY,
    ) -> None:
        super().__init__(parent)
        self._enabled = bool(enabled)
        self._intensity = normalize_snowfall_intensity(intensity)
        self._rng = random.Random(202612)
        self._flakes: list[_Snowflake] = []
        self._t_accum = 0.0
        self._installed_parent: QWidget | None = parent

        # Click-through transparent overlay child widget (never steals mouse or focus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._timer = QTimer(self)
        self._timer.setInterval(TARGET_FPS_MS)
        self._timer.timeout.connect(self._step)

        if parent is not None:
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())

        self._rebuild_flakes()
        self._sync_running_state()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def intensity(self) -> str:
        return self._intensity

    @property
    def flake_count(self) -> int:
        return len(self._flakes)

    @property
    def is_running(self) -> bool:
        return self._timer.isActive()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._sync_running_state()

    def set_intensity(self, intensity: str) -> None:
        norm = normalize_snowfall_intensity(intensity)
        if norm != self._intensity or len(self._flakes) != SNOWFALL_PRESETS[norm]:
            self._intensity = norm
            self._rebuild_flakes()
            if self.isVisible():
                self.update()

    def configure(self, enabled: bool, intensity: str) -> None:
        self._enabled = bool(enabled)
        self._intensity = normalize_snowfall_intensity(intensity)
        self._rebuild_flakes()
        self._sync_running_state()

    def shutdown(self) -> None:
        """Stop timer and detach parent event filter cleanly before window destruction."""
        if self._timer.isActive():
            self._timer.stop()
        if self._installed_parent is not None:
            try:
                self._installed_parent.removeEventFilter(self)
            except Exception:
                pass
            self._installed_parent = None

    def _spawn_flake(self, w: float, h: float, random_y: bool = True) -> _Snowflake:
        # ~64% distant subtle frost dots, ~36% closer delicate geometric snowflakes
        layer = 0 if self._rng.random() < 0.64 else 1
        blizzard_boost = 1.32 if self._intensity == "blizzard" else (0.85 if self._intensity == "light" else 1.0)
        if layer == 0:
            radius = self._rng.uniform(1.0, 1.8)
            vy = self._rng.uniform(14.0, 26.0) * blizzard_boost
            vx_base = self._rng.uniform(2.0, 7.0) * blizzard_boost
            sway_amp = self._rng.uniform(4.0, 11.0)
            alpha = self._rng.randint(28, 56)
            rot_speed = 0.0
        else:
            radius = self._rng.uniform(2.8, 4.7)
            vy = self._rng.uniform(26.0, 44.0) * blizzard_boost
            vx_base = self._rng.uniform(5.0, 12.0) * blizzard_boost
            sway_amp = self._rng.uniform(10.0, 22.0)
            alpha = self._rng.randint(46, 86)
            rot_speed = self._rng.uniform(-0.7, 0.7)

        x = self._rng.uniform(0.0, max(120.0, w))
        y = self._rng.uniform(0.0, max(120.0, h)) if random_y else self._rng.uniform(-18.0, -4.0)
        return _Snowflake(
            x=x,
            y=y,
            layer=layer,
            radius=radius,
            vy=vy,
            vx_base=vx_base,
            sway_amp=sway_amp,
            sway_freq=self._rng.uniform(0.55, 1.25),
            phase=self._rng.uniform(0.0, math.tau),
            alpha=alpha,
            angle=self._rng.uniform(0.0, math.tau),
            rot_speed=rot_speed,
        )

    def _rebuild_flakes(self) -> None:
        target = SNOWFALL_PRESETS[self._intensity]
        w = float(max(300, self.width()))
        h = float(max(240, self.height()))
        self._flakes = [self._spawn_flake(w, h, random_y=True) for _ in range(target)]

    def _parent_active(self) -> bool:
        par = self.parentWidget()
        if par is None:
            return self.isVisible()
        if not par.isVisible() or par.isMinimized():
            return False
        return True

    def _sync_running_state(self) -> None:
        if not self._enabled:
            if self._timer.isActive():
                self._timer.stop()
            if self.isVisible():
                self.hide()
            return

        if not self.isVisible():
            self.show()
            self.raise_()

        if self._parent_active() and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            if self._timer.isActive():
                self._timer.stop()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self.parentWidget():
            etype = event.type()
            if etype == QEvent.Type.Resize:
                par = self.parentWidget()
                if par is not None:
                    self.setGeometry(par.rect())
                    if self.isVisible():
                        self.raise_()
            elif etype in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WindowStateChange):
                if etype == QEvent.Type.Show and self._enabled:
                    par = self.parentWidget()
                    if par is not None:
                        self.setGeometry(par.rect())
                    self.raise_()
                self._sync_running_state()
            elif etype == QEvent.Type.Close:
                if self._timer.isActive():
                    self._timer.stop()
        return super().eventFilter(watched, event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        par = self.parentWidget()
        if par is not None:
            self.setGeometry(par.rect())
        self.raise_()
        if self._enabled and self._parent_active():
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._timer.isActive():
            self._timer.stop()

    def _step(self) -> None:
        if not self._enabled or not self._parent_active() or not self.isVisible():
            self._timer.stop()
            return

        dt = TARGET_FPS_MS / 1000.0
        self._t_accum += dt
        w = float(max(1, self.width()))
        h = float(max(1, self.height()))

        for f in self._flakes:
            drift = f.vx_base + math.sin(self._t_accum * f.sway_freq + f.phase) * f.sway_amp
            f.x += drift * dt
            f.y += f.vy * dt
            f.angle += f.rot_speed * dt

            if f.y > h + 10.0:
                f.y = -8.0
                f.x = self._rng.uniform(0.0, w)
            if f.x < -12.0:
                f.x = w + 10.0
            elif f.x > w + 12.0:
                f.x = -10.0

        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._enabled or not self._flakes:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        for f in self._flakes:
            if f.layer == 0:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(210, 224, 242, f.alpha))
                painter.drawEllipse(QPointF(f.x, f.y), f.radius, f.radius)
            else:
                col = QColor(220, 232, 248, f.alpha)
                pen = QPen(col, 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                r = f.radius
                for k in range(3):
                    ang = f.angle + k * (math.pi / 3.0)
                    dx = math.cos(ang) * r
                    dy = math.sin(ang) * r
                    painter.drawLine(QPointF(f.x - dx, f.y - dy), QPointF(f.x + dx, f.y + dy))

        painter.end()

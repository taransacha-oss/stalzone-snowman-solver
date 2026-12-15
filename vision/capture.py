"""Fast passive screen capture using mss (GDI BitBlt, read-only, zero hooks)."""

from __future__ import annotations

import threading
from types import TracebackType

import mss
import numpy as np


class ScreenCapture:
    """Thread-safe wrapper around mss for low-overhead BGR screen grabs."""

    def __init__(self) -> None:
        self._local = threading.local()
        self._lock = threading.Lock()
        self._instances: list[mss.MSS] = []

    def __enter__(self) -> ScreenCapture:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def _sct(self) -> mss.MSS:
        sct = getattr(self._local, "sct", None)
        if sct is None or getattr(sct, "_closed", False):
            sct = mss.MSS()
            self._local.sct = sct
            with self._lock:
                self._instances.append(sct)
        return sct

    def close_current_thread(self) -> None:
        """Close and release the mss instance bound to the calling thread."""
        sct = getattr(self._local, "sct", None)
        self._local.sct = None
        if sct is not None:
            with self._lock:
                try:
                    self._instances.remove(sct)
                except ValueError:
                    pass
            try:
                sct.close()
            except Exception:
                pass

    def close(self) -> None:
        """Close and release all mss instances created across all threads."""
        self._local.sct = None
        with self._lock:
            instances = list(self._instances)
            self._instances.clear()
        for sct in instances:
            try:
                sct.close()
            except Exception:
                pass

    def _select_monitor(self, index: int | None = None) -> dict[str, int]:
        monitors = self._sct().monitors
        if not monitors:
            raise RuntimeError("No display monitors detected")

        if index is None:
            # Prefer explicitly flagged primary monitor, else monitors[1], else virtual desktop
            mon = None
            for candidate in monitors[1:]:
                if candidate.get("is_primary"):
                    mon = candidate
                    break
            if mon is None:
                mon = monitors[1] if len(monitors) > 1 else monitors[0]
        else:
            if index < 0 or index >= len(monitors):
                raise IndexError(
                    f"Monitor index {index} out of range (available: 0..{len(monitors) - 1})"
                )
            mon = monitors[index]

        w, h = int(mon["width"]), int(mon["height"])
        if w <= 0 or h <= 0:
            raise RuntimeError(f"Invalid monitor geometry: {mon}")
        return mon

    def primary_monitor_geometry(self) -> tuple[int, int, int, int]:
        """Return (left, top, width, height) of the primary monitor."""
        mon = self._select_monitor(None)
        return int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])

    def virtual_screen_geometry(self) -> tuple[int, int, int, int]:
        """Return (left, top, width, height) of the combined virtual desktop (all monitors)."""
        mon = self._select_monitor(0)
        return int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])

    def monitor_geometry(self, index: int = 1) -> tuple[int, int, int, int]:
        """Return (left, top, width, height) of monitor `index` (0 = virtual desktop)."""
        mon = self._select_monitor(index)
        return int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])

    def grab_region(self, x: int, y: int, w: int, h: int) -> np.ndarray:
        """Capture screen rectangle as a contiguous BGR uint8 numpy array.

        Validates positive dimensions and bounds against the virtual desktop:
        - Raises ValueError if w <= 0, h <= 0, or the rectangle lies completely outside
          the virtual desktop.
        - If partially outside the virtual desktop, safely clamps the GDI grab to the
          valid intersection and places it at the exact offset in a (h, w, 3) BGR array
          so caller-relative coordinates remain exact.
        """
        x, y, w, h = int(x), int(y), int(w), int(h)
        if w <= 0 or h <= 0:
            raise ValueError(f"Capture region dimensions must be positive, got {w}x{h}")

        vx, vy, vw, vh = self.virtual_screen_geometry()
        ix0 = max(x, vx)
        iy0 = max(y, vy)
        ix1 = min(x + w, vx + vw)
        iy1 = min(y + h, vy + vh)
        if ix1 <= ix0 or iy1 <= iy0:
            raise ValueError(
                f"Capture region ({x}, {y}, {w}, {h}) lies outside virtual screen ({vx}, {vy}, {vw}, {vh})"
            )

        if ix0 == x and iy0 == y and ix1 == x + w and iy1 == y + h:
            raw = self._sct().grab({"left": x, "top": y, "width": w, "height": h})
            arr = np.asarray(raw, dtype=np.uint8)
            # mss returns BGRA; drop alpha cleanly
            return np.ascontiguousarray(arr[:, :, :3])

        # Partially out of bounds: capture only the valid sub-rect and preserve exact (h, w, 3) frame
        raw = self._sct().grab(
            {"left": ix0, "top": iy0, "width": ix1 - ix0, "height": iy1 - iy0}
        )
        arr = np.asarray(raw, dtype=np.uint8)[:, :, :3]
        out = np.zeros((h, w, 3), dtype=np.uint8)
        out[iy0 - y : iy1 - y, ix0 - x : ix1 - x] = arr
        return out

    def grab_primary_screen(self) -> tuple[np.ndarray, tuple[int, int, int, int]]:
        """Capture the full primary monitor and return (bgr_image, (left, top, w, h))."""
        geom = self.primary_monitor_geometry()
        bgr = self.grab_region(*geom)
        return bgr, geom

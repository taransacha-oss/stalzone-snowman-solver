"""Passive Win32 game window locator for STALZONE / STALCRAFT.

Strictly uses standard read-only desktop window geometry APIs from user32.dll:
- EnumWindows, GetWindowTextLengthW, GetWindowTextW
- IsWindowVisible, IsIconic
- GetClientRect, ClientToScreen, GetWindowRect, GetWindowLongW
- MonitorFromWindow, GetMonitorInfoW, GetSystemMetrics

Never opens game processes, never inspects process memory, and never installs hooks.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
from dataclasses import dataclass

from config import GridCalibration

GWL_STYLE = -16
GWL_EXSTYLE = -20

WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008

MONITOR_DEFAULTTONEAREST = 0x00000002
SM_CXSCREEN = 0
SM_CYSCREEN = 1

DEFAULT_TITLE_KEYWORDS: tuple[str, ...] = ("STALZONE", "STALCRAFT")

# Always ignore our own solver/overlay windows and common desktop shells/browsers/IDEs
# so folders or browser tabs mentioning "Stalzone" never masquerade as the game window.
OWN_WINDOW_SUBSTRINGS: tuple[str, ...] = (
    "snowman solver",
    "stalzone snowman",
    "карта зоны",
)
NON_GAME_SUBSTRINGS: tuple[str, ...] = (
    "google chrome",
    "microsoft edge",
    "mozilla firefox",
    "opera",
    "brave",
    "yandex",
    "visual studio code",
    "powershell",
    "command prompt",
    "cmd.exe",
    "antigravity",
)

VALID_WINDOW_MODES: tuple[str, ...] = ("borderless", "windowed", "fullscreen_suspect")


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_USER32 = None
if sys.platform == "win32":
    try:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)

        _USER32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
        _USER32.EnumWindows.restype = wintypes.BOOL

        _USER32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        _USER32.GetWindowTextLengthW.restype = ctypes.c_int

        _USER32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        _USER32.GetWindowTextW.restype = ctypes.c_int

        _USER32.IsWindowVisible.argtypes = [wintypes.HWND]
        _USER32.IsWindowVisible.restype = wintypes.BOOL

        _USER32.IsIconic.argtypes = [wintypes.HWND]
        _USER32.IsIconic.restype = wintypes.BOOL

        _USER32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        _USER32.GetClientRect.restype = wintypes.BOOL

        _USER32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        _USER32.ClientToScreen.restype = wintypes.BOOL

        _USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        _USER32.GetWindowRect.restype = wintypes.BOOL

        _USER32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        _USER32.GetWindowLongW.restype = ctypes.c_long

        _USER32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        _USER32.MonitorFromWindow.restype = wintypes.HMONITOR

        _USER32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
        _USER32.GetMonitorInfoW.restype = wintypes.BOOL

        _USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
        _USER32.GetSystemMetrics.restype = ctypes.c_int
    except Exception:
        _USER32 = None


@dataclass(frozen=True)
class GameWindowInfo:
    """Passive snapshot of a detected game window's geometry and display mode."""

    hwnd: int
    title: str
    client_rect: tuple[int, int, int, int]  # (x, y, w, h) in physical screen pixels
    is_minimized: bool
    window_mode: str  # "borderless" | "windowed" | "fullscreen_suspect"

    @property
    def has_valid_client_area(self) -> bool:
        """True if the window is not minimized and has a usable client area."""
        return (not self.is_minimized) and self.client_rect[2] >= 200 and self.client_rect[3] >= 150


class WindowFinder:
    """Passive Win32 top-level window finder for STALZONE / STALCRAFT."""

    def __init__(
        self,
        user32_dll=None,
        ignored_substrings: tuple[str, ...] = OWN_WINDOW_SUBSTRINGS + NON_GAME_SUBSTRINGS,
    ) -> None:
        self._user32 = _USER32 if user32_dll is None else user32_dll
        self._ignored_substrings = tuple(s.lower() for s in ignored_substrings if s)

    def _is_ignored_title(self, title: str) -> bool:
        low = title.lower()
        return any(bad in low for bad in self._ignored_substrings)

    def _get_window_title(self, hwnd: int) -> str:
        u32 = self._user32
        if u32 is None:
            return ""
        length = int(u32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        copied = int(u32.GetWindowTextW(hwnd, buf, length + 1))
        if copied <= 0:
            return ""
        return buf.value.strip()

    def _get_client_rect_screen(self, hwnd: int) -> tuple[int, int, int, int]:
        u32 = self._user32
        if u32 is None:
            return (0, 0, 0, 0)
        rc = wintypes.RECT()
        if not u32.GetClientRect(hwnd, ctypes.byref(rc)):
            return (0, 0, 0, 0)
        pt = wintypes.POINT(0, 0)
        if not u32.ClientToScreen(hwnd, ctypes.byref(pt)):
            return (0, 0, 0, 0)
        w = max(0, int(rc.right - rc.left))
        h = max(0, int(rc.bottom - rc.top))
        return (int(pt.x), int(pt.y), w, h)

    def _get_window_rect_screen(self, hwnd: int) -> tuple[int, int, int, int]:
        u32 = self._user32
        if u32 is None:
            return (0, 0, 0, 0)
        rc = wintypes.RECT()
        if not u32.GetWindowRect(hwnd, ctypes.byref(rc)):
            return (0, 0, 0, 0)
        w = max(0, int(rc.right - rc.left))
        h = max(0, int(rc.bottom - rc.top))
        return (int(rc.left), int(rc.top), w, h)

    def _get_monitor_rect(self, hwnd: int) -> tuple[int, int, int, int]:
        u32 = self._user32
        if u32 is None:
            return (0, 0, 1920, 1080)
        try:
            hmon = u32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            if hmon:
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcMonitor
                    mw = int(r.right - r.left)
                    mh = int(r.bottom - r.top)
                    if mw > 0 and mh > 0:
                        return (int(r.left), int(r.top), mw, mh)
        except Exception:
            pass
        try:
            mw = max(1, int(u32.GetSystemMetrics(SM_CXSCREEN)))
            mh = max(1, int(u32.GetSystemMetrics(SM_CYSCREEN)))
            return (0, 0, mw, mh)
        except Exception:
            return (0, 0, 1920, 1080)

    @staticmethod
    def classify_window_mode(
        style: int,
        ex_style: int,
        window_rect: tuple[int, int, int, int],
        client_rect: tuple[int, int, int, int],
        monitor_rect: tuple[int, int, int, int],
        is_minimized: bool,
    ) -> str:
        """Classify window mode into 'borderless', 'windowed', or 'fullscreen_suspect'."""
        u_style = int(style) & 0xFFFFFFFF
        u_ex_style = int(ex_style) & 0xFFFFFFFF
        has_caption = (u_style & WS_CAPTION) == WS_CAPTION
        has_thick_frame = bool(u_style & WS_THICKFRAME)
        is_popup = bool(u_style & WS_POPUP)
        is_topmost = bool(u_ex_style & WS_EX_TOPMOST)

        if is_minimized:
            return "windowed" if (has_caption or has_thick_frame) else "borderless"

        if has_caption:
            return "windowed"

        wx, wy, ww, wh = window_rect
        cx, cy, cw, ch = client_rect
        mx, my, mw, mh = monitor_rect
        tol = 2
        covers_monitor = (
            mw > 0
            and mh > 0
            and wx <= mx + tol
            and wy <= my + tol
            and (wx + ww) >= (mx + mw - tol)
            and (wy + wh) >= (my + mh - tol)
        )
        client_covers_monitor = (
            mw > 0
            and mh > 0
            and cx <= mx + tol
            and cy <= my + tol
            and (cx + cw) >= (mx + mw - tol)
            and (cy + ch) >= (my + mh - tol)
        )

        if covers_monitor and client_covers_monitor:
            if is_topmost and is_popup and not has_thick_frame:
                return "fullscreen_suspect"
            return "borderless"

        return "windowed"

    def find_game_window(
        self,
        title_keywords: tuple[str, ...] = DEFAULT_TITLE_KEYWORDS,
    ) -> GameWindowInfo | None:
        """Return the best matching STALZONE / STALCRAFT top-level window, or None."""
        u32 = self._user32
        if u32 is None:
            return None

        keywords = tuple(k.strip().lower() for k in title_keywords if k and k.strip())
        if not keywords:
            return None

        candidates: list[tuple[tuple[int, int, int, int], GameWindowInfo]] = []

        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            try:
                if not u32.IsWindowVisible(hwnd):
                    return True
                title = self._get_window_title(hwnd)
                if not title or self._is_ignored_title(title):
                    return True

                low_title = title.lower()
                if not any(kw in low_title for kw in keywords):
                    return True

                is_min = bool(u32.IsIconic(hwnd))
                if is_min:
                    client_rect = (0, 0, 0, 0)
                    window_rect = (0, 0, 0, 0)
                else:
                    client_rect = self._get_client_rect_screen(hwnd)
                    window_rect = self._get_window_rect_screen(hwnd)

                style = int(u32.GetWindowLongW(hwnd, GWL_STYLE))
                ex_style = int(u32.GetWindowLongW(hwnd, GWL_EXSTYLE))
                mon_rect = self._get_monitor_rect(hwnd)
                mode = self.classify_window_mode(
                    style=style,
                    ex_style=ex_style,
                    window_rect=window_rect,
                    client_rect=client_rect,
                    monitor_rect=mon_rect,
                    is_minimized=is_min,
                )

                info = GameWindowInfo(
                    hwnd=int(hwnd),
                    title=title,
                    client_rect=client_rect,
                    is_minimized=is_min,
                    window_mode=mode,
                )
                area = client_rect[2] * client_rect[3]
                exact_or_prefix = 1 if any(low_title == kw or low_title.startswith(kw) for kw in keywords) else 0
                usable = 1 if info.has_valid_client_area else 0
                not_min = 0 if is_min else 1
                rank = (usable, not_min, exact_or_prefix, area)
                candidates.append((rank, info))
            except Exception:
                return True
            return True

        cb = _WNDENUMPROC(_enum_cb)
        try:
            u32.EnumWindows(cb, 0)
        except Exception:
            return None

        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def get_window_info(self, hwnd: int) -> GameWindowInfo | None:
        """Refresh geometry/state for a known `hwnd` if it is still visible and valid."""
        u32 = self._user32
        if u32 is None or not hwnd:
            return None
        try:
            if not u32.IsWindowVisible(hwnd):
                return None
            title = self._get_window_title(hwnd)
            if not title or self._is_ignored_title(title):
                return None
            is_min = bool(u32.IsIconic(hwnd))
            if is_min:
                client_rect = (0, 0, 0, 0)
                window_rect = (0, 0, 0, 0)
            else:
                client_rect = self._get_client_rect_screen(hwnd)
                window_rect = self._get_window_rect_screen(hwnd)
            style = int(u32.GetWindowLongW(hwnd, GWL_STYLE))
            ex_style = int(u32.GetWindowLongW(hwnd, GWL_EXSTYLE))
            mon_rect = self._get_monitor_rect(hwnd)
            mode = self.classify_window_mode(
                style=style,
                ex_style=ex_style,
                window_rect=window_rect,
                client_rect=client_rect,
                monitor_rect=mon_rect,
                is_minimized=is_min,
            )
            return GameWindowInfo(
                hwnd=int(hwnd),
                title=title,
                client_rect=client_rect,
                is_minimized=is_min,
                window_mode=mode,
            )
        except Exception:
            return None

    @staticmethod
    def is_calibration_in_client(
        cal: GridCalibration,
        client_rect: tuple[int, int, int, int],
        tolerance: int = 16,
    ) -> bool:
        """Return True if `cal` lies inside `client_rect` within `tolerance` pixels."""
        cx, cy, cw, ch = client_rect
        if cw <= 0 or ch <= 0:
            return False
        tol = max(0, int(tolerance))
        return (
            cal.x >= cx - tol
            and cal.y >= cy - tol
            and (cal.x + cal.w) <= (cx + cw + tol)
            and (cal.y + cal.h) <= (cy + ch + tol)
        )

    @staticmethod
    def compute_relative_offset(
        cal: GridCalibration,
        client_rect: tuple[int, int, int, int],
    ) -> tuple[int, int]:
        """Compute `(dx, dy)` offset of `cal`'s top-left corner inside `client_rect`."""
        cx, cy, _, _ = client_rect
        return (int(cal.x) - int(cx), int(cal.y) - int(cy))

    @staticmethod
    def translate_calibration(
        cal: GridCalibration,
        rel_offset: tuple[int, int],
        client_rect: tuple[int, int, int, int],
        prev_client_size: tuple[int, int] | None = None,
    ) -> GridCalibration:
        """Translate a calibration to a moved (or resized) game `client_rect`.

        When `prev_client_size` is provided and differs from `(cw, ch)`, position and
        size are scaled proportionally to follow windowed resizes cleanly.
        """
        cx, cy, cw, ch = client_rect
        dx, dy = int(rel_offset[0]), int(rel_offset[1])

        if prev_client_size is not None and prev_client_size[0] > 0 and prev_client_size[1] > 0:
            prev_w, prev_h = int(prev_client_size[0]), int(prev_client_size[1])
            if cw > 0 and ch > 0 and (cw != prev_w or ch != prev_h):
                sx = cw / float(prev_w)
                sy = ch / float(prev_h)
                new_x = int(round(cx + dx * sx))
                new_y = int(round(cy + dy * sy))
                new_w = max(120, int(round(cal.w * sx)))
                new_h = max(100, int(round(cal.h * sy)))
                return GridCalibration(
                    x=new_x,
                    y=new_y,
                    w=new_w,
                    h=new_h,
                    gap_x_ratio=cal.gap_x_ratio,
                    gap_y_ratio=cal.gap_y_ratio,
                )

        return GridCalibration(
            x=int(cx) + dx,
            y=int(cy) + dy,
            w=int(cal.w),
            h=int(cal.h),
            gap_x_ratio=cal.gap_x_ratio,
            gap_y_ratio=cal.gap_y_ratio,
        )


def compute_relative_grid_offset(
    cal: GridCalibration,
    client_rect: tuple[int, int, int, int],
) -> tuple[int, int]:
    """Module-level alias for `WindowFinder.compute_relative_offset`."""
    return WindowFinder.compute_relative_offset(cal, client_rect)


def translate_grid_calibration(
    cal: GridCalibration,
    rel_offset: tuple[int, int],
    client_rect: tuple[int, int, int, int],
    prev_client_size: tuple[int, int] | None = None,
) -> GridCalibration:
    """Module-level alias for `WindowFinder.translate_calibration`."""
    return WindowFinder.translate_calibration(
        cal, rel_offset, client_rect, prev_client_size=prev_client_size
    )

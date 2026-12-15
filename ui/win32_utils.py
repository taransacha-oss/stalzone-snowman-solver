"""Win32 passive overlay helpers (click-through, exclude-from-capture, RegisterHotKey, monitors, single-instance).

Strictly uses standard documented Windows desktop APIs:
- SetWindowLongPtrW / SetWindowPos / SetLayeredWindowAttributes (LWA_COLORKEY | LWA_ALPHA)
- SetWindowDisplayAffinity / GetWindowDisplayAffinity (WDA_EXCLUDEFROMCAPTURE = 0x00000011)
- RegisterHotKey / UnregisterHotKey (no low-level keyboard/mouse hooks!)
- MonitorFromPoint / GetMonitorInfoW / ClientToScreen / GetSystemMetrics
- CreateMutexW (optional single-instance guard)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008

HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002
# Rare near-black chroma key color RGB(1, 2, 3) -> Win32 COLORREF 0x00BBGGRR
OVERLAY_CHROMA_RGB = (1, 2, 3)
OVERLAY_CHROMA_COLORREF = (
    OVERLAY_CHROMA_RGB[0]
    | (OVERLAY_CHROMA_RGB[1] << 8)
    | (OVERLAY_CHROMA_RGB[2] << 16)
)

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
ERROR_ALREADY_EXISTS = 183

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
MONITOR_DEFAULTTONEAREST = 0x00000002
MONITOR_DEFAULTTOPRIMARY = 0x00000001


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


# Explicit Win32 ctypes prototypes (64-bit HWND safe)
_get_window_long_ptr = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
_set_window_long_ptr = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
_get_window_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
_get_window_long_ptr.restype = ctypes.c_ssize_t
_set_window_long_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_set_window_long_ptr.restype = ctypes.c_ssize_t

user32.SetLayeredWindowAttributes.argtypes = [
    wintypes.HWND,
    wintypes.COLORREF,
    wintypes.BYTE,
    wintypes.DWORD,
]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL

user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.SetWindowDisplayAffinity.restype = wintypes.BOOL

user32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowDisplayAffinity.restype = wintypes.BOOL

user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL

user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL

user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL

user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR

user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL

user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL

kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

# Virtual key table for configurable global hotkeys
VK_MAP: dict[str, int] = {
    **{f"F{i}": 0x6F + i for i in range(1, 25)},
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): ord(str(d)) for d in range(10)},
    **{f"NUMPAD{d}": 0x60 + d for d in range(10)},
    "INSERT": 0x2D,
    "INS": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PAGEUP": 0x21,
    "PGDN": 0x22,
    "PAGEDOWN": 0x22,
    "SPACE": 0x20,
    "PAUSE": 0x13,
    "TAB": 0x09,
}


def apply_overlay_window_flags(hwnd: int, opacity: float = 0.94) -> tuple[bool, bool]:
    """Make `hwnd` click-through, color-key transparent, non-activating, and capture-excluded.

    Uses LWA_COLORKEY + LWA_ALPHA (rather than Qt's WA_TranslucentBackground / UpdateLayeredWindow)
    because Windows DWM rejects SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) with
    ERROR_NOT_ENOUGH_MEMORY on UpdateLayeredWindow surfaces, whereas LWA_COLORKEY succeeds cleanly
    and makes the overlay 100% invisible to mss/BitBlt screen capture.

    Returns (ex_style_ok, exclude_from_capture_ok).
    """
    ex_ok = False
    cap_ok = False
    alpha_byte = max(80, min(255, int(round(opacity * 255))))
    try:
        cur_style = _get_window_long_ptr(hwnd, GWL_EXSTYLE)
        new_style = (
            cur_style
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_NOACTIVATE
            | WS_EX_TOOLWINDOW
            | WS_EX_TOPMOST
        )
        _set_window_long_ptr(hwnd, GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        ex_ok = bool(
            user32.SetLayeredWindowAttributes(
                hwnd, OVERLAY_CHROMA_COLORREF, alpha_byte, LWA_COLORKEY | LWA_ALPHA
            )
        )
    except Exception:
        ex_ok = False

    try:
        cap_ok = bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        cap_ok = False

    return ex_ok, cap_ok


def get_window_display_affinity(hwnd: int) -> int:
    """Query current Win32 display affinity flags for `hwnd` (returns WDA_NONE on error)."""
    try:
        affinity = wintypes.DWORD(0)
        if user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity)):
            return int(affinity.value)
    except Exception:
        pass
    return WDA_NONE


def update_overlay_alpha(hwnd: int, opacity: float) -> bool:
    """Update uniform overlay opacity while preserving chroma-key transparency."""
    alpha_byte = max(80, min(255, int(round(opacity * 255))))
    try:
        return bool(
            user32.SetLayeredWindowAttributes(
                hwnd, OVERLAY_CHROMA_COLORREF, alpha_byte, LWA_COLORKEY | LWA_ALPHA
            )
        )
    except Exception:
        return False


def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    """Return physical (left, top, width, height) of the entire virtual desktop."""
    try:
        x = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        y = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        w = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        h = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if w > 0 and h > 0:
            return x, y, w, h
    except Exception:
        pass
    return get_primary_monitor_rect()


def get_primary_monitor_rect() -> tuple[int, int, int, int]:
    """Return physical (left, top, width, height) of the primary monitor."""
    try:
        hmon = user32.MonitorFromPoint(wintypes.POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
        if hmon:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    except Exception:
        pass
    w = max(1, int(user32.GetSystemMetrics(SM_CXSCREEN)))
    h = max(1, int(user32.GetSystemMetrics(SM_CYSCREEN)))
    return 0, 0, w, h


def get_monitor_rect_for_point(phys_x: int, phys_y: int) -> tuple[int, int, int, int]:
    """Return physical (left, top, width, height) of the monitor nearest to `(phys_x, phys_y)`."""
    try:
        hmon = user32.MonitorFromPoint(
            wintypes.POINT(int(phys_x), int(phys_y)),
            MONITOR_DEFAULTTONEAREST,
        )
        if hmon:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    except Exception:
        pass
    return get_primary_monitor_rect()


def get_client_origin_physical(hwnd: int) -> tuple[int, int] | None:
    """Return the exact Win32 physical screen coordinates of `hwnd`'s client origin (0, 0)."""
    try:
        pt = wintypes.POINT(0, 0)
        if user32.ClientToScreen(hwnd, ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None


def parse_hotkey_string(hotkey: str) -> tuple[int, int] | None:
    """Parse strings like 'F8', 'Ctrl+Shift+O', 'Alt+F7' into (modifiers, vk_code)."""
    if not isinstance(hotkey, str):
        return None
    parts = [p.strip().upper() for p in hotkey.split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    vk: int | None = None
    for part in parts:
        if part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "ALT":
            mods |= MOD_ALT
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part in VK_MAP:
            if vk is not None:
                return None  # Reject ambiguous multi-key chords like "Ctrl+F8+F9"
            vk = VK_MAP[part]
        else:
            return None
    if vk is None:
        return None
    return mods, vk


class SingleInstanceGuard:
    """Named Win32 mutex preventing duplicate app instances from colliding on hotkeys/config."""

    def __init__(self, name: str = "Local\\StalzoneSnowmanSolver_SingleInstance") -> None:
        self.name = name
        self._handle: int | None = None
        self.already_running: bool = False

    def acquire(self) -> bool:
        """Attempt to acquire the mutex. Returns True if primary instance, False if already running."""
        if self._handle is not None:
            return not self.already_running
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        err = ctypes.get_last_error()
        if not handle:
            # If mutex creation unexpectedly failed, don't block launch.
            self.already_running = False
            return True
        if err == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            self._handle = None
            self.already_running = True
            return False
        self._handle = int(handle)
        self.already_running = False
        return True

    def release(self) -> None:
        if self._handle is not None:
            try:
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


class _NativeHotkeyFilter(QAbstractNativeEventFilter):
    """Dedicated native event filter (avoids PySide6 QObject + QAbstractNativeEventFilter multi-inheritance)."""

    def __init__(self, manager: WinHotkeyManager) -> None:
        super().__init__()
        self._manager = manager

    def nativeEventFilter(self, eventType, message):  # noqa: N802
        return self._manager._handle_native_event(eventType, message)


class WinHotkeyManager(QObject):
    """Standard Win32 RegisterHotKey dispatcher integrated into Qt's native event loop."""

    hotkey_pressed = Signal(str)  # emits action name (e.g. "toggle_overlay")

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._id_to_action: dict[int, str] = {}
        self._next_id = 1001
        self.last_errors: dict[str, str] = {}
        self._event_filter = _NativeHotkeyFilter(self)
        self._installed_app = None

    def install(self, app) -> None:
        """Install native event filter on `QApplication` safely."""
        if self._installed_app is not None:
            self.uninstall(self._installed_app)
        app.installNativeEventFilter(self._event_filter)
        self._installed_app = app

    def uninstall(self, app=None) -> None:
        """Remove native event filter from `QApplication` safely."""
        target = app or self._installed_app
        if target is not None:
            try:
                target.removeNativeEventFilter(self._event_filter)
            except Exception:
                pass
        self._installed_app = None

    def register_all(self, hotkeys: dict[str, str]) -> dict[str, bool]:
        """Unregister previous bindings and register new action -> hotkey bindings.

        Populates `self.last_errors` with human-readable reasons for any failed bindings.
        """
        self.unregister_all()
        results: dict[str, bool] = {}
        self.last_errors = {}
        seen_combos: dict[tuple[int, int], str] = {}

        for action, hk_str in hotkeys.items():
            parsed = parse_hotkey_string(hk_str)
            if parsed is None:
                results[action] = False
                self.last_errors[action] = f"неверный формат «{hk_str}»"
                continue
            mods, vk = parsed
            combo = (mods, vk)
            if combo in seen_combos:
                results[action] = False
                self.last_errors[action] = f"дубликат «{hk_str}» (уже назначена для {seen_combos[combo]})"
                continue
            hk_id = self._next_id
            self._next_id += 1
            ctypes.set_last_error(0)
            ok = bool(user32.RegisterHotKey(None, hk_id, mods, vk))
            if ok:
                self._id_to_action[hk_id] = action
                seen_combos[combo] = action
            else:
                err_code = ctypes.get_last_error()
                if err_code == ERROR_HOTKEY_ALREADY_REGISTERED:
                    self.last_errors[action] = f"«{hk_str}» уже занята другой программой"
                else:
                    self.last_errors[action] = f"«{hk_str}» не удалось зарегистрировать (Win32 #{err_code})"
            results[action] = ok
        return results

    def unregister_all(self) -> None:
        for hk_id in list(self._id_to_action.keys()):
            try:
                user32.UnregisterHotKey(None, hk_id)
            except Exception:
                pass
        self._id_to_action.clear()
        self._next_id = 1001

    def _handle_native_event(self, eventType, message):
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    action = self._id_to_action.get(int(msg.wParam))
                    if action:
                        self.hotkey_pressed.emit(action)
                        return True, 0
            except Exception:
                pass
        return False, 0

    def nativeEventFilter(self, eventType, message):  # noqa: N802
        return self._handle_native_event(eventType, message)

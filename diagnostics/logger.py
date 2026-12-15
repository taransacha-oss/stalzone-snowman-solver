"""Rotating application logger, crash dump writer, and PII sanitizer."""

from __future__ import annotations

import logging
import os
import re
import socket
import sys
import threading
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Any

from config import LOGS_DIR
from version import APP_NAME, APP_VERSION

_WIN_USER_PATH_RE = re.compile(
    r"(?i)([A-Za-z]:(?:\\+|/+)+Users(?:\\+|/+)+)([^\\/\s\"'<>|:;]+)"
)
_POSIX_USER_PATH_RE = re.compile(
    r"(/(?:home|Users)/)([^/\s\"'<>|:;]+)"
)

_ORIGINAL_SYS_EXCEPTHOOK = sys.excepthook
_ORIGINAL_THREADING_EXCEPTHOOK = getattr(threading, "excepthook", None)
_ACTIVE_LOGS_DIR: Path = LOGS_DIR


def _collect_sensitive_tokens() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Collect (raw_value, placeholder) pairs for paths and user/host names."""
    path_replacements: list[tuple[str, str]] = []
    token_replacements: list[tuple[str, str]] = []

    userprofile = os.environ.get("USERPROFILE", "").strip()
    if userprofile:
        norm = userprofile.rstrip("\\/")
        if norm:
            drive_prefix = norm[:2] if len(norm) >= 2 and norm[1] == ":" else "C:"
            path_replacements.append((norm, f"{drive_prefix}\\Users\\<USER>"))
            path_replacements.append((norm.replace("\\", "\\\\"), f"{drive_prefix}\\\\Users\\\\<USER>"))
            path_replacements.append((norm.replace("\\", "/"), f"{drive_prefix}/Users/<USER>"))

    usernames: set[str] = set()
    env_user = os.environ.get("USERNAME", "").strip()
    if env_user:
        usernames.add(env_user)
    try:
        login_user = os.getlogin().strip()
        if login_user:
            usernames.add(login_user)
    except OSError:
        pass

    hostnames: set[str] = set()
    env_comp = os.environ.get("COMPUTERNAME", "").strip()
    if env_comp:
        hostnames.add(env_comp)
    try:
        sock_host = socket.gethostname().strip()
        if sock_host:
            hostnames.add(sock_host)
    except OSError:
        pass

    # Add hostnames and usernames longest-first so compound hostnames like USER-PC match cleanly
    combined: list[tuple[str, str]] = []
    for h in hostnames:
        if len(h) >= 2:
            combined.append((h, "<HOST>"))
    for u in usernames:
        if len(u) >= 2:
            combined.append((u, "<USER>"))
    combined.sort(key=lambda item: len(item[0]), reverse=True)
    token_replacements.extend(combined)
    return path_replacements, token_replacements


def sanitize_text(text: str) -> str:
    """Strip Windows/POSIX usernames, USERPROFILE paths, and hostnames from logs/reports."""
    if not text:
        return text

    result = str(text)
    path_replacements, token_replacements = _collect_sensitive_tokens()

    for raw_path, replacement in path_replacements:
        result = re.sub(re.escape(raw_path), lambda _m, rep=replacement: rep, result, flags=re.IGNORECASE)

    result = _WIN_USER_PATH_RE.sub(r"\1<USER>", result)
    result = _POSIX_USER_PATH_RE.sub(r"\1<USER>", result)

    for token, placeholder in token_replacements:
        pattern = re.compile(r"(?i)(?<!<)" + re.escape(token) + r"(?!>)")
        result = pattern.sub(lambda _m, rep=placeholder: rep, result)

    return result


class _SanitizingFormatter(logging.Formatter):
    """Logging formatter that sanitizes PII before writing to disk."""

    def format(self, record: logging.LogRecord) -> str:
        return sanitize_text(super().format(record))


def write_crash_dump(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
    logs_dir: Path | None = None,
    context: str = "main",
) -> Path:
    """Write a sanitized crash dump file crash_YYYYMMDD_HHMMSS.log into logs_dir."""
    target_dir = _ACTIVE_LOGS_DIR if logs_dir is None else logs_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    crash_path = target_dir / f"crash_{ts}.log"
    suffix = 1
    while crash_path.exists():
        crash_path = target_dir / f"crash_{ts}_{suffix}.log"
        suffix += 1

    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    header = (
        f"{APP_NAME} v{APP_VERSION} Crash Report\n"
        f"Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Context: {context}\n"
        f"Exception: {exc_type.__name__}: {exc_value}\n"
        f"{'-' * 60}\n"
    )
    sanitized = sanitize_text(header + tb_text)
    crash_path.write_text(sanitized, encoding="utf-8")
    return crash_path


def _install_exception_hooks(logs_dir: Path) -> None:
    """Install sys.excepthook and threading.excepthook writing sanitized crash dumps."""
    global _ACTIVE_LOGS_DIR
    _ACTIVE_LOGS_DIR = logs_dir

    def _sys_hook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: TracebackType | None,
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            _ORIGINAL_SYS_EXCEPTHOOK(exc_type, exc_value, exc_tb)
            return
        try:
            dump_path = write_crash_dump(exc_type, exc_value, exc_tb, logs_dir=logs_dir, context="main")
            logging.getLogger("stalzone.crash").critical(
                "Unhandled exception written to %s", dump_path.name, exc_info=(exc_type, exc_value, exc_tb)
            )
        except Exception:
            pass
        _ORIGINAL_SYS_EXCEPTHOOK(exc_type, exc_value, exc_tb)

    def _thread_hook(args: Any) -> None:
        exc_type = getattr(args, "exc_type", Exception)
        exc_value = getattr(args, "exc_value", Exception("Unknown thread exception"))
        exc_tb = getattr(args, "exc_traceback", None)
        thread_obj = getattr(args, "thread", None)
        thread_name = getattr(thread_obj, "name", "worker") if thread_obj is not None else "worker"
        if isinstance(exc_type, type) and issubclass(exc_type, KeyboardInterrupt):
            return
        try:
            dump_path = write_crash_dump(
                exc_type,
                exc_value,
                exc_tb,
                logs_dir=logs_dir,
                context=f"thread:{thread_name}",
            )
            logging.getLogger("stalzone.crash").critical(
                "Unhandled thread exception (%s) written to %s",
                thread_name,
                dump_path.name,
                exc_info=(exc_type, exc_value, exc_tb),
            )
        except Exception:
            pass
        if _ORIGINAL_THREADING_EXCEPTHOOK is not None:
            _ORIGINAL_THREADING_EXCEPTHOOK(args)

    sys.excepthook = _sys_hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_hook


def setup_logging(logs_dir: Path = LOGS_DIR) -> Path:
    """Configure RotatingFileHandler (app.log, 2MB x 3 backups, UTF-8) and crash excepthooks."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "app.log"

    root_logger = logging.getLogger()
    for existing in list(root_logger.handlers):
        if getattr(existing, "_stalzone_log_handler", False):
            root_logger.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass

    handler = RotatingFileHandler(
        filename=str(log_path),
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        _SanitizingFormatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    setattr(handler, "_stalzone_log_handler", True)
    root_logger.addHandler(handler)
    if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
        root_logger.setLevel(logging.INFO)

    _install_exception_hooks(logs_dir)
    logging.getLogger("stalzone").info("Logging initialized (%s v%s)", APP_NAME, APP_VERSION)
    return log_path


def find_recent_crash_log(logs_dir: Path = LOGS_DIR) -> Path | None:
    """Return the most recent unacknowledged crash_*.log file, ignoring *.seen.log."""
    if not logs_dir.exists():
        return None
    candidates = [
        p
        for p in logs_dir.glob("crash_*.log")
        if p.is_file() and not p.name.endswith(".seen.log")
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return candidates[0]


def mark_crash_log_seen(path: Path) -> Path:
    """Rename an unacknowledged crash log to *.seen.log so the prompt is not repeated."""
    if path.name.endswith(".seen.log"):
        return path
    seen_path = path.with_name(f"{path.stem}.seen.log")
    if path.exists():
        os.replace(path, seen_path)
    return seen_path

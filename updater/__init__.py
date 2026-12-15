"""GitHub Releases update checker, SHA256 verifier, and portable updater."""

from __future__ import annotations

from updater.github_updater import (
    UpdateInfo,
    build_portable_updater_script,
    check_latest_release,
    compute_file_sha256,
    download_and_verify_update,
    is_newer_version,
    launch_portable_updater,
    parse_semver,
    parse_sha256sums,
)

__all__ = [
    "UpdateInfo",
    "parse_semver",
    "is_newer_version",
    "check_latest_release",
    "parse_sha256sums",
    "compute_file_sha256",
    "download_and_verify_update",
    "build_portable_updater_script",
    "launch_portable_updater",
]

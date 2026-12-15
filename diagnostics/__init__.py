"""Diagnostics logging, crash dump management, and sanitized bug/dataset reporting."""

from __future__ import annotations

from diagnostics.logger import (
    find_recent_crash_log,
    mark_crash_log_seen,
    sanitize_text,
    setup_logging,
    write_crash_dump,
)
from diagnostics.reporter import (
    build_github_bug_issue_url,
    build_github_dataset_issue_url,
    collect_system_info,
    create_diagnostic_bundle,
    export_anonymized_community_dataset,
)

__all__ = [
    "setup_logging",
    "write_crash_dump",
    "find_recent_crash_log",
    "mark_crash_log_seen",
    "sanitize_text",
    "collect_system_info",
    "create_diagnostic_bundle",
    "build_github_bug_issue_url",
    "export_anonymized_community_dataset",
    "build_github_dataset_issue_url",
]

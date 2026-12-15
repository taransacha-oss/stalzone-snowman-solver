"""Comprehensive tests for version, config portable paths, diagnostics, GitHub updater, and DetailedStats."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import config
import version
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
    create_diagnostic_bundle,
    export_anonymized_community_dataset,
)
from solver.engine import SnowmanSolver
from storage.analytics_store import BoardAnalyticsRecord, BoardAnalyticsStore, MoveTrace
from storage.stats_store import (
    CardRecord,
    DetailedStats,
    StatsStore,
    compute_detailed_stats,
)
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


class _FakeHTTPResponse:
    """Minimal urllib response context manager stub for offline unit tests."""

    def __init__(self, payload: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(payload)
        self.headers = headers or {"Content-Length": str(len(payload))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._buf.close()


class TestVersionAndConfig(unittest.TestCase):
    def test_version_constants(self) -> None:
        self.assertEqual(version.APP_NAME, "Stalzone Snowman Solver")
        self.assertEqual(version.APP_VERSION, "1.0.1")
        self.assertEqual(version.GITHUB_OWNER, "taransacha-oss")
        self.assertEqual(version.GITHUB_REPO, "taransacha-oss/stalzone-snowman-solver")
        self.assertEqual(version.REPO_URL, "https://github.com/taransacha-oss/stalzone-snowman-solver")
        self.assertEqual(version.RELEASES_URL, "https://github.com/taransacha-oss/stalzone-snowman-solver/releases")
        self.assertEqual(version.ISSUES_URL, "https://github.com/taransacha-oss/stalzone-snowman-solver/issues/new")
        self.assertEqual(version.LICENSE_NAME, "MIT")

    def test_config_new_fields_and_backwards_compatibility(self) -> None:
        self.assertEqual(config.VALID_THEMES, ("winter", "dark"))
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"

            # Legacy config missing all 5 new v1.0.0 fields loads cleanly with defaults
            legacy_payload = {
                "capture_fps": 6.0,
                "game_mode": "turbovik",
                "minimal_mode": True,
            }
            cfg_path.write_text(json.dumps(legacy_payload), encoding="utf-8")
            loaded = config.load_config(cfg_path)
            self.assertEqual(loaded.capture_fps, 6.0)
            self.assertEqual(loaded.game_mode, "turbovik")
            self.assertTrue(loaded.minimal_mode)
            self.assertEqual(loaded.theme, "winter")
            self.assertFalse(loaded.safe_manual_mode)
            self.assertTrue(loaded.check_updates_on_startup)
            self.assertEqual(loaded.skipped_version, "")
            self.assertFalse(loaded.onboarding_completed)

            # Save updated fields and round-trip
            loaded.theme = "dark"
            loaded.safe_manual_mode = True
            loaded.check_updates_on_startup = False
            loaded.skipped_version = "1.1.0"
            loaded.onboarding_completed = True
            config.save_config(loaded, cfg_path)

            reloaded = config.load_config(cfg_path)
            self.assertEqual(reloaded.theme, "dark")
            self.assertTrue(reloaded.safe_manual_mode)
            self.assertFalse(reloaded.check_updates_on_startup)
            self.assertEqual(reloaded.skipped_version, "1.1.0")
            self.assertTrue(reloaded.onboarding_completed)

            # Invalid theme resets cleanly to default "winter"
            bad_theme = json.loads(cfg_path.read_text(encoding="utf-8"))
            bad_theme["theme"] = "neon_cyberpunk"
            bad_theme["skipped_version"] = None
            cfg_path.write_text(json.dumps(bad_theme), encoding="utf-8")
            sanitized_cfg = config.load_config(cfg_path)
            self.assertEqual(sanitized_cfg.theme, "winter")
            self.assertEqual(sanitized_cfg.skipped_version, "")

    def test_frozen_data_dir_fallback_and_opening_book_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            app_dir = root / "ProgramFilesApp"
            local_appdata = root / "LocalAppData"
            bundle_root = root / "MeipassBundle"

            # Writable portable dir -> prefers APP_DIR/data
            resolved_portable = config.resolve_data_dir(app_dir=app_dir, local_appdata=str(local_appdata))
            self.assertEqual(resolved_portable, app_dir / "data")

            # Unwritable portable dir -> falls back to LOCALAPPDATA/StalzoneSnowmanSolver/data
            with mock.patch.object(config, "_is_dir_writable", return_value=False):
                resolved_fallback = config.resolve_data_dir(app_dir=app_dir, local_appdata=str(local_appdata))
            self.assertEqual(resolved_fallback, local_appdata / "StalzoneSnowmanSolver" / "data")
            self.assertTrue(resolved_fallback.exists())

            # Opening book falls back to BUNDLE_ROOT/data/opening_book.json when absent in DATA_DIR
            bundled_book = bundle_root / "data" / "opening_book.json"
            bundled_book.parent.mkdir(parents=True, exist_ok=True)
            bundled_book.write_text("{}", encoding="utf-8")
            self.assertEqual(
                config.resolve_bundled_opening_book(data_dir=resolved_fallback, bundle_root=bundle_root),
                bundled_book,
            )

            # If user override exists in DATA_DIR, prefer DATA_DIR/opening_book.json
            local_book = resolved_fallback / "opening_book.json"
            local_book.write_text("{}", encoding="utf-8")
            self.assertEqual(
                config.resolve_bundled_opening_book(data_dir=resolved_fallback, bundle_root=bundle_root),
                local_book,
            )

    def test_utf8_bom_json_loading_across_stores_and_opening_book(self) -> None:
        """UTF-8 BOM JSON files (e.g., edited via PowerShell Set-Content -Encoding UTF8) must load without .corrupt reset."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_path = root / "config.json"
            stats_path = root / "stats.json"
            analytics_path = root / "board_analytics.json"
            book_path = root / "opening_book.json"

            cfg_payload = {"theme": "dark", "onboarding_completed": True, "capture_fps": 6.5}
            cfg_path.write_text(json.dumps(cfg_payload), encoding="utf-8-sig")
            loaded_cfg = config.load_config(cfg_path)
            self.assertEqual(loaded_cfg.theme, "dark")
            self.assertTrue(loaded_cfg.onboarding_completed)
            self.assertEqual(loaded_cfg.capture_fps, 6.5)
            self.assertFalse(cfg_path.with_name("config.json.corrupt").exists())

            stats_payload = {
                "records": [
                    {
                        "timestamp": "2026-12-15 20:00:00",
                        "mode": "snowman",
                        "clicks_used": 10,
                        "cost_per_click": 1,
                        "coals_spent": 10,
                        "duration_sec": 12.0,
                        "source": "live",
                    }
                ]
            }
            stats_path.write_text(json.dumps(stats_payload), encoding="utf-8-sig")
            st = StatsStore(stats_path)
            self.assertEqual(len(st.records), 1)
            self.assertEqual(st.records[0].clicks_used, 10)
            self.assertFalse(stats_path.with_name("stats.json.corrupt").exists())

            analytics_payload = {
                "version": 1,
                "records": [
                    {
                        "timestamp": "2026-12-15 20:00:00",
                        "mode": "snowman",
                        "clicks_used": 11,
                        "coals_spent": 11,
                        "yellow_indices": [0, 7, 14, 21],
                        "red_indices": [3],
                        "full_reveal_seen": True,
                        "move_history": [],
                        "solver_replay_clicks": 11,
                        "duration_sec": 15.0,
                        "source": "live",
                    }
                ],
            }
            analytics_path.write_text(json.dumps(analytics_payload), encoding="utf-8-sig")
            an = BoardAnalyticsStore(analytics_path)
            self.assertEqual(len(an.records), 1)
            self.assertEqual(an.records[0].yellow_indices, [0, 7, 14, 21])
            self.assertFalse(analytics_path.with_name("board_analytics.json.corrupt").exists())

            book_payload = {"": {"best_move": 7, "expected_clicks": 11.45}}
            book_path.write_text(json.dumps(book_payload), encoding="utf-8-sig")
            solver = SnowmanSolver(use_opening_book=False)
            solver.load_opening_book(book_path)
            self.assertEqual(solver.opening_book.get(""), {"best_move": 7, "expected_clicks": 11.45})

            # Diagnostic bundle must also parse BOM-prefixed stats/analytics/config cleanly
            bundle = create_diagnostic_bundle(
                out_dir=root,
                include_analytics=True,
                config_path=cfg_path,
                stats_path=stats_path,
                analytics_path=analytics_path,
                logs_dir=root / "logs",
            )
            with zipfile.ZipFile(bundle, "r") as zf:
                self.assertIn("stats_anonymized.json", zf.namelist())
                self.assertIn("analytics_anonymized.json", zf.namelist())
                self.assertFalse(zf.read("config.json").startswith(b"\xef\xbb\xbf"))


class TestDiagnosticsAndReporter(unittest.TestCase):
    def test_sanitize_text_scrubs_real_username_and_paths(self) -> None:
        real_user = os.environ.get("USERNAME", "")
        real_profile = os.environ.get("USERPROFILE", "")
        real_host = os.environ.get("COMPUTERNAME", "") or socket.gethostname()

        sample = (
            f"Traceback in {real_profile}\\AppData\\Local\\Temp\\crash.py\n"
            f"JSON path: \"C:\\\\Users\\\\{real_user or 'Alice'}\\\\Desktop\\\\data.json\"\n"
            f"Other user: C:/Users/BobSmith/project/main.py\n"
            f"User={real_user} Host={real_host}\n"
        )
        cleaned = sanitize_text(sample)

        self.assertIn("<USER>", cleaned)
        self.assertNotIn("BobSmith", cleaned)
        if real_user and len(real_user) >= 2:
            self.assertNotIn(real_user.lower(), cleaned.lower())
        if real_host and len(real_host) >= 2:
            self.assertNotIn(real_host.lower(), cleaned.lower())
        # Idempotent
        self.assertEqual(sanitize_text(cleaned), cleaned)

    def test_logging_crash_dump_lifecycle_and_bundle(self) -> None:
        real_user = os.environ.get("USERNAME", "")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            logs_dir = root / "logs"
            cfg_path = root / "config.json"
            stats_path = root / "stats.json"
            analytics_path = root / "board_analytics.json"

            old_sys_hook = sys.excepthook
            try:
                log_path = setup_logging(logs_dir=logs_dir)
                self.assertEqual(log_path, logs_dir / "app.log")
                logging.getLogger("test.platform").info(
                    "Running for user %s at C:\\Users\\SecretPlayer\\app", real_user or "SecretPlayer"
                )
                for h in logging.getLogger().handlers:
                    if getattr(h, "_stalzone_log_handler", False):
                        h.flush()

                log_text = log_path.read_text(encoding="utf-8")
                self.assertNotIn("SecretPlayer", log_text)
                if real_user and len(real_user) >= 2:
                    self.assertNotIn(real_user.lower(), log_text.lower())

                # No crash yet
                self.assertIsNone(find_recent_crash_log(logs_dir))

                # Write crash dump and verify discovery + seen transition
                try:
                    raise RuntimeError(f"Boom at C:\\Users\\{real_user or 'CrashUser'}\\file.py")
                except RuntimeError as exc:
                    crash_path = write_crash_dump(type(exc), exc, exc.__traceback__, logs_dir=logs_dir)

                found = find_recent_crash_log(logs_dir)
                self.assertEqual(found, crash_path)
                crash_content = crash_path.read_text(encoding="utf-8")
                self.assertIn("<USER>", crash_content)
                if real_user and len(real_user) >= 2:
                    self.assertNotIn(real_user.lower(), crash_content.lower())

                seen_path = mark_crash_log_seen(crash_path)
                self.assertTrue(seen_path.name.endswith(".seen.log"))
                self.assertTrue(seen_path.exists())
                self.assertIsNone(find_recent_crash_log(logs_dir))

                # Prepare config, stats, and analytics for bundle
                cfg = config.AppConfig(theme="winter", safe_manual_mode=True)
                config.save_config(cfg, cfg_path)
                stats_store = StatsStore(stats_path)
                stats_store.add_card(clicks_used=11, mode="snowman", duration_sec=14.2)
                analytics_store = BoardAnalyticsStore(analytics_path)
                analytics_store.add_board(
                    yellow_indices=[1, 7, 14, 22],
                    clicks_used=11,
                    mode="snowman",
                    red_indices=[2, 8, 19],
                    full_reveal_seen=True,
                )

                bundle = create_diagnostic_bundle(
                    out_dir=logs_dir,
                    include_analytics=True,
                    config_path=cfg_path,
                    stats_path=stats_path,
                    analytics_path=analytics_path,
                    logs_dir=logs_dir,
                )
                self.assertTrue(bundle.exists())
                self.assertTrue(bundle.name.startswith(f"diagnostic_bundle_v{version.APP_VERSION}_"))

                with zipfile.ZipFile(bundle, "r") as zf:
                    names = set(zf.namelist())
                    self.assertIn("system_info.json", names)
                    self.assertIn("app.log", names)
                    self.assertIn("config.json", names)
                    self.assertIn("stats_anonymized.json", names)
                    self.assertIn("analytics_anonymized.json", names)
                    self.assertTrue(any(n.startswith("crashes/crash_") for n in names))

                    sys_info = json.loads(zf.read("system_info.json").decode("utf-8"))
                    self.assertEqual(sys_info["app_version"], version.APP_VERSION)
                    self.assertIn("screen_geometry", sys_info)

                    anon_boards = json.loads(zf.read("analytics_anonymized.json").decode("utf-8"))
                    self.assertEqual(anon_boards["count"], 1)
                    self.assertEqual(
                        set(anon_boards["boards"][0].keys()),
                        {"mode", "clicks_used", "yellow_indices", "red_indices", "full_reveal_seen"},
                    )

                    # Ensure real username does not leak into any file in the zip
                    if real_user and len(real_user) >= 2:
                        for member in names:
                            content = zf.read(member).decode("utf-8", errors="replace")
                            self.assertNotIn(real_user.lower(), content.lower(), f"PII leaked in {member}")
            finally:
                # Close and remove temporary log handler so TemporaryDirectory cleans up cleanly on Windows
                root_logger = logging.getLogger()
                for h in list(root_logger.handlers):
                    if getattr(h, "_stalzone_log_handler", False):
                        root_logger.removeHandler(h)
                        h.close()
                sys.excepthook = old_sys_hook

    def test_anonymized_community_dataset_and_issue_urls(self) -> None:
        real_user = os.environ.get("USERNAME", "")
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "community_boards.json"
            recs = [
                BoardAnalyticsRecord(
                    timestamp="2026-12-15 21:10:00",
                    mode="snowman",
                    clicks_used=11,
                    coals_spent=11,
                    yellow_indices=[0, 7, 14, 29],
                    red_indices=[3, 8, 12],
                    full_reveal_seen=True,
                    move_history=[MoveTrace(step=1, cell=7, bg="yellow", border="gray", was_solver_best=True)],
                    solver_replay_clicks=10,
                    duration_sec=19.4,
                    source="live",
                ),
                BoardAnalyticsRecord(
                    timestamp="2026-12-15 21:12:00",
                    mode="turbovik",
                    clicks_used=12,
                    coals_spent=120,
                    yellow_indices=[1, 6, 18, 25],
                    red_indices=[],
                    full_reveal_seen=False,
                    source="manual",
                ),
            ]
            count = export_anonymized_community_dataset(recs, out_path)
            self.assertEqual(count, 2)
            raw_text = out_path.read_text(encoding="utf-8")
            self.assertNotIn("2026-12-15", raw_text)
            self.assertNotIn("move_history", raw_text)
            self.assertNotIn("duration_sec", raw_text)
            data = json.loads(raw_text)
            self.assertEqual(data["app_version"], version.APP_VERSION)
            self.assertEqual(data["count"], 2)
            self.assertEqual(len(data["boards"]), 2)
            self.assertEqual(
                set(data["boards"][0].keys()),
                {"mode", "clicks_used", "yellow_indices", "red_indices", "full_reveal_seen"},
            )

            bug_url = build_github_bug_issue_url(
                summary="Overlay freeze",
                bundle_name="diagnostic_bundle_v1.0.0_20261215.zip",
                crash_excerpt=f"RuntimeError in C:\\Users\\{real_user or 'TestUser'}\\main.py",
            )
            parsed_bug = urlparse(bug_url)
            q_bug = parse_qs(parsed_bug.query)
            self.assertEqual(q_bug["template"], ["bug_report.yml"])
            self.assertEqual(q_bug["version"], [f"v{version.APP_VERSION}"])
            self.assertEqual(q_bug["bundle"], ["diagnostic_bundle_v1.0.0_20261215.zip"])
            self.assertIn("<USER>", q_bug["logs"][0])
            if real_user and len(real_user) >= 2:
                self.assertNotIn(real_user.lower(), bug_url.lower())

            ds_url = build_github_dataset_issue_url(board_count=2, filename=str(out_path))
            parsed_ds = urlparse(ds_url)
            q_ds = parse_qs(parsed_ds.query)
            self.assertEqual(q_ds["template"], ["community_dataset.yml"])
            self.assertEqual(q_ds["board_count"], ["2"])
            self.assertEqual(q_ds["dataset_file"], ["community_boards.json"])


class TestGitHubUpdater(unittest.TestCase):
    def test_semver_parsing_and_comparison(self) -> None:
        self.assertEqual(parse_semver("1.0.0"), (1, 0, 0))
        self.assertEqual(parse_semver("v1.2.3"), (1, 2, 3))
        self.assertEqual(parse_semver("V2.4"), (2, 4, 0))
        self.assertEqual(parse_semver("1.3.0-beta.1"), (1, 3, 0))
        with self.assertRaises(ValueError):
            parse_semver("not-a-version")

        self.assertTrue(is_newer_version("1.1.0", "1.0.0"))
        self.assertTrue(is_newer_version("v1.0.1", "1.0.0"))
        self.assertTrue(is_newer_version("v2.0.0", "1.9.9"))
        self.assertFalse(is_newer_version("1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("0.9.9", "1.0.0"))
        self.assertFalse(is_newer_version("invalid", "1.0.0"))

    def test_check_latest_release_mocked_api(self) -> None:
        release_payload = {
            "tag_name": "v1.1.0",
            "draft": False,
            "prerelease": False,
            "body": "### What's New\n- Faster solver\n- Winter theme polish",
            "html_url": "https://github.com/taransacha-oss/stalzone-snowman-solver/releases/tag/v1.1.0",
            "published_at": "2026-12-20T12:00:00Z",
            "assets": [
                {
                    "name": "StalzoneSnowmanSolver-v1.1.0-win64.zip",
                    "browser_download_url": "https://github.com/taransacha-oss/stalzone-snowman-solver/releases/download/v1.1.0/StalzoneSnowmanSolver-v1.1.0-win64.zip",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://github.com/taransacha-oss/stalzone-snowman-solver/releases/download/v1.1.0/SHA256SUMS.txt",
                },
            ],
        }

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(json.dumps(release_payload).encode("utf-8")),
        ):
            info = check_latest_release(current_version="1.0.0")
        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info.tag_name, "v1.1.0")
        self.assertEqual(info.version, "1.1.0")
        self.assertEqual(info.zip_name, "StalzoneSnowmanSolver-v1.1.0-win64.zip")
        self.assertTrue(info.sha256_url.endswith("SHA256SUMS.txt"))

        # Up to date -> None
        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(json.dumps(release_payload).encode("utf-8")),
        ):
            self.assertIsNone(check_latest_release(current_version="1.1.0"))

        # Prerelease / draft ignored
        pre_payload = dict(release_payload, prerelease=True)
        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeHTTPResponse(json.dumps(pre_payload).encode("utf-8")),
        ):
            self.assertIsNone(check_latest_release(current_version="1.0.0"))

        # Network errors suppressed by default, raised when raise_on_error=True
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            self.assertIsNone(check_latest_release(current_version="1.0.0", raise_on_error=False))
            with self.assertRaises(urllib.error.URLError):
                check_latest_release(current_version="1.0.0", raise_on_error=True)

    def test_download_sha256_verification_and_corrupt_rejection(self) -> None:
        zip_bytes = b"PK\x03\x04fake-portable-release-payload-v1.1.0"
        good_sha = hashlib.sha256(zip_bytes).hexdigest()
        bad_sha = "0" * 64
        zip_name = "StalzoneSnowmanSolver-v1.1.0-win64.zip"

        self.assertEqual(parse_sha256sums(f"{good_sha}  {zip_name}\n", zip_name), good_sha)
        self.assertEqual(parse_sha256sums(f"{good_sha} *dist/{zip_name}\n", zip_name), good_sha)
        self.assertIsNone(parse_sha256sums(f"{good_sha}  other.zip\n", zip_name))

        info = UpdateInfo(
            tag_name="v1.1.0",
            version="1.1.0",
            release_notes="Update",
            html_url="https://example.com/release",
            zip_url="https://example.com/download/StalzoneSnowmanSolver-v1.1.0-win64.zip",
            zip_name=zip_name,
            sha256_url="https://example.com/download/SHA256SUMS.txt",
            published_at="2026-12-20T12:00:00Z",
        )

        with tempfile.TemporaryDirectory() as td:
            dest_dir = Path(td)
            progress_events: list[tuple[int, int]] = []

            def _fake_urlopen_good(req, timeout=30.0):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url.endswith("SHA256SUMS.txt"):
                    return _FakeHTTPResponse(f"{good_sha}  {zip_name}\n".encode("utf-8"))
                return _FakeHTTPResponse(zip_bytes)

            with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_good):
                out_zip = download_and_verify_update(
                    info,
                    dest_dir=dest_dir,
                    progress_cb=lambda d, t: progress_events.append((d, t)),
                )

            self.assertTrue(out_zip.exists())
            self.assertEqual(compute_file_sha256(out_zip), good_sha)
            self.assertTrue(len(progress_events) >= 1)
            self.assertEqual(progress_events[-1][0], len(zip_bytes))

            # Corrupt checksum must raise ValueError and delete the corrupt download
            corrupt_dir = Path(td) / "corrupt_test"

            def _fake_urlopen_bad(req, timeout=30.0):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url.endswith("SHA256SUMS.txt"):
                    return _FakeHTTPResponse(f"{bad_sha}  {zip_name}\n".encode("utf-8"))
                return _FakeHTTPResponse(zip_bytes)

            with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_bad):
                with self.assertRaises(ValueError):
                    download_and_verify_update(info, dest_dir=corrupt_dir)

            self.assertFalse((corrupt_dir / zip_name).exists())
            self.assertFalse((corrupt_dir / f"{zip_name}.part").exists())

    def test_portable_updater_script_preserves_data_and_relaunches(self) -> None:
        script = build_portable_updater_script(
            zip_path=Path(r"C:\Apps\Stalzone\data\updates\StalzoneSnowmanSolver-v1.1.0-win64.zip"),
            app_dir=Path(r"C:\Apps\Stalzone"),
            exe_name="StalzoneSnowmanSolver.exe",
            current_pid=4242,
        )
        self.assertIn("$TargetPid = 4242", script)
        self.assertIn("ExtractToDirectory", script)
        self.assertIn("if ($_.Name -ieq 'data')", script)
        self.assertIn("Start-Process", script)
        self.assertIn("StalzoneSnowmanSolver.exe", script)

    def test_portable_updater_utf8_bom_and_cyrillic_path_execution(self) -> None:
        """Updater script must be written with UTF-8 BOM and execute cleanly on Cyrillic paths."""
        with tempfile.TemporaryDirectory() as td:
            app_dir = Path(td) / "upd_Кириллица" / "Папка Игры"
            data_dir = app_dir / "data"
            updates_dir = data_dir / "updates"
            old_internal = app_dir / "_internal"
            updates_dir.mkdir(parents=True, exist_ok=True)
            old_internal.mkdir(parents=True, exist_ok=True)

            user_cfg = data_dir / "config.json"
            user_cfg.write_text('{"theme": "dark", "user_preserved": true}', encoding="utf-8")
            stale_file = old_internal / "stale_old.dll"
            stale_file.write_bytes(b"stale")

            zip_path = updates_dir / "StalzoneSnowmanSolver-v1.0.1-win64.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("StalzoneSnowmanSolver/README.md", "updated v1.0.1")
                zf.writestr("StalzoneSnowmanSolver/_internal/new_mod.pyd", b"fresh")
                zf.writestr("StalzoneSnowmanSolver/data/config.json", '{"overwrite": true}')

            with mock.patch("subprocess.Popen") as popen_mock:
                script_path = launch_portable_updater(
                    zip_path=zip_path,
                    app_dir=app_dir,
                    exe_name="NonExistent.exe",
                    current_pid=0,
                )
                self.assertEqual(popen_mock.call_count, 1)

            raw_bytes = script_path.read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"), "apply_update.ps1 must have UTF-8 BOM")

            if sys.platform == "win32":
                proc = subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(script_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"PS1 updater failed: {proc.stderr}\n{proc.stdout}")
                self.assertEqual((app_dir / "README.md").read_text(encoding="utf-8"), "updated v1.0.1")
                self.assertTrue((app_dir / "_internal" / "new_mod.pyd").exists())
                self.assertFalse(stale_file.exists(), "Stale _internal files must be removed on update")
                self.assertEqual(
                    json.loads(user_cfg.read_text(encoding="utf-8")),
                    {"theme": "dark", "user_preserved": True},
                )

    def test_start_bat_cli_mode_routing(self) -> None:
        """start.bat must dispatch --console/--tray/--panel outside parenthesized blocks."""
        bat_path = config.PROJECT_ROOT / "start.bat"
        bat_text = bat_path.read_text(encoding="utf-8")
        self.assertIn("goto :run_console", bat_text)
        self.assertIn("goto :run_tray", bat_text)
        self.assertIn("goto :run_panel", bat_text)
        self.assertIn('set "EXIT_CODE=%ERRORLEVEL%"', bat_text)

        venv_py = config.PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
        if sys.platform == "win32" and venv_py.exists():
            proc = subprocess.run(
                ["cmd", "/c", str(bat_path), "--console", "--help"],
                cwd=str(config.PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"start.bat --console --help failed: {proc.stderr}\n{proc.stdout}")
            self.assertNotIn("unrecognized arguments", proc.stderr)
            self.assertIn("--panel", proc.stdout)


class TestDetailedStats(unittest.TestCase):
    def test_empty_detailed_stats(self) -> None:
        d = compute_detailed_stats([], [])
        self.assertIsInstance(d, DetailedStats)
        self.assertEqual(d.clicks_histogram, {})
        self.assertEqual(d.recent_clicks, [])
        self.assertEqual(d.rolling_avg, [])
        self.assertEqual(d.luck_index, 0.0)
        self.assertEqual(d.deviation_extra_clicks, 0.0)
        self.assertEqual(d.follow_rate, 0.0)
        self.assertEqual(d.current_streak_le11, 0)
        self.assertEqual(d.best_streak_le11, 0)
        self.assertEqual(d.avg_duration_sec, 0.0)
        self.assertEqual(d.cards_per_hour, 0.0)

    def test_detailed_stats_math_streaks_rolling_and_filters(self) -> None:
        # 55 snowman cards: first 5 are 14 clicks, next 47 are 10 clicks (long streak),
        # then 13 clicks, then 9 and 11 clicks (trailing streak = 2)
        clicks_seq = [14] * 5 + [10] * 47 + [13, 9, 11]
        stats_records: list[CardRecord] = []
        for idx, c in enumerate(clicks_seq):
            stats_records.append(
                CardRecord(
                    timestamp=f"2026-12-15 20:{idx:02d}:00",
                    mode="snowman",
                    cost_per_click=1,
                    clicks_used=c,
                    coals_spent=c,
                    duration_sec=20.0 if idx % 2 == 0 else 0.0,
                )
            )
        # Add 2 turbovik cards to verify mode_filter separation
        stats_records.append(
            CardRecord(
                timestamp="2026-12-15 21:00:00",
                mode="turbovik",
                cost_per_click=10,
                clicks_used=11,
                coals_spent=110,
                duration_sec=30.0,
            )
        )
        stats_records.append(
            CardRecord(
                timestamp="2026-12-15 21:01:00",
                mode="turbovik",
                cost_per_click=10,
                clicks_used=12,
                coals_spent=120,
                duration_sec=60.0,
            )
        )

        analytics_records = [
            BoardAnalyticsRecord(
                timestamp="2026-12-15 20:10:00",
                mode="snowman",
                clicks_used=12,
                coals_spent=12,
                yellow_indices=[0, 1, 2, 3],
                solver_replay_clicks=10,
                move_history=[
                    MoveTrace(step=1, cell=0, bg="yellow", border="yellow", was_solver_best=True),
                    MoveTrace(step=2, cell=5, bg="gray", border="gray", was_solver_best=False),
                ],
            ),
            BoardAnalyticsRecord(
                timestamp="2026-12-15 20:11:00",
                mode="snowman",
                clicks_used=11,
                coals_spent=11,
                yellow_indices=[4, 5, 6, 7],
                solver_replay_clicks=11,
                move_history=[
                    MoveTrace(step=1, cell=4, bg="yellow", border="yellow", was_solver_best=True),
                    MoveTrace(step=2, cell=6, bg="yellow", border="yellow", was_solver_best=True),
                ],
            ),
            BoardAnalyticsRecord(
                timestamp="2026-12-15 21:00:00",
                mode="turbovik",
                clicks_used=11,
                coals_spent=110,
                yellow_indices=[8, 9, 10, 11],
                solver_replay_clicks=12,
                move_history=[
                    MoveTrace(step=1, cell=8, bg="yellow", border="yellow", was_solver_best=True),
                ],
            ),
        ]

        # Snowman filtered
        d_snow = compute_detailed_stats(stats_records, analytics_records, mode_filter="snowman")
        self.assertEqual(d_snow.clicks_histogram, {9: 1, 10: 47, 11: 1, 13: 1, 14: 5})
        self.assertEqual(len(d_snow.recent_clicks), 50)
        self.assertEqual(len(d_snow.rolling_avg), 50)
        self.assertEqual(d_snow.recent_clicks[-3:], [13, 9, 11])
        # Last 10 of recent_clicks are [10, 10, 10, 10, 10, 10, 10, 13, 9, 11] -> sum = 103 -> 10.3
        self.assertAlmostEqual(d_snow.rolling_avg[-1], 10.3, places=6)
        self.assertEqual(d_snow.best_streak_le11, 47)
        self.assertEqual(d_snow.current_streak_le11, 2)
        self.assertAlmostEqual(d_snow.avg_duration_sec, 20.0, places=6)
        self.assertAlmostEqual(d_snow.cards_per_hour, 180.0, places=6)
        # mean_replay = (10 + 11) / 2 = 10.5 -> luck_index = 11.35 - 10.5 = 0.85
        self.assertAlmostEqual(d_snow.luck_index, 0.85, places=6)
        # deviation = ((12 - 10) + (11 - 11)) / 2 = 1.0
        self.assertAlmostEqual(d_snow.deviation_extra_clicks, 1.0, places=6)
        # follow_rate = 3 / 4 = 0.75
        self.assertAlmostEqual(d_snow.follow_rate, 0.75, places=6)

        # Turbovik filtered
        d_turbo = compute_detailed_stats(stats_records, analytics_records, mode_filter="turbovik")
        self.assertEqual(d_turbo.clicks_histogram, {11: 1, 12: 1})
        self.assertEqual(d_turbo.best_streak_le11, 1)
        self.assertEqual(d_turbo.current_streak_le11, 0)
        self.assertAlmostEqual(d_turbo.avg_duration_sec, 45.0, places=6)
        self.assertAlmostEqual(d_turbo.cards_per_hour, 80.0, places=6)
        self.assertAlmostEqual(d_turbo.luck_index, 11.35 - 12.0, places=6)
        self.assertAlmostEqual(d_turbo.deviation_extra_clicks, -1.0, places=6)
        self.assertAlmostEqual(d_turbo.follow_rate, 1.0, places=6)


if __name__ == "__main__":
    unittest.main()

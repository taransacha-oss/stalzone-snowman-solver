"""Zero-dependency GitHub Releases auto-updater with SHA256 verification and portable swap."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from config import UPDATES_DIR
from version import APP_VERSION, GITHUB_REPO

logger = logging.getLogger("stalzone.updater")

_SEMVER_RE = re.compile(r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[+-].*)?$")
_SHA256_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]{64})\s+[\*\s]*(.+?)\s*$")


@dataclass(frozen=True)
class UpdateInfo:
    """Metadata for a newer GitHub Release."""

    tag_name: str
    version: str
    release_notes: str
    html_url: str
    zip_url: str
    zip_name: str
    sha256_url: str
    published_at: str


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse a semantic version string like 'v1.2.3' or '1.2' into (major, minor, patch)."""
    if not isinstance(version, str):
        raise ValueError(f"Invalid version type: {type(version).__name__}")
    match = _SEMVER_RE.match(version)
    if not match:
        raise ValueError(f"Invalid semantic version string: {version!r}")
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    return (major, minor, patch)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True iff `latest` is strictly greater than `current` by SemVer."""
    try:
        return parse_semver(latest) > parse_semver(current)
    except ValueError:
        return False


def _pick_release_assets(assets: list[dict]) -> tuple[str, str, str]:
    """Select (zip_url, zip_name, sha256_url) from GitHub release assets."""
    zip_candidates: list[tuple[int, str, str]] = []
    sha256_url = ""

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", "")).strip()
        url = str(asset.get("browser_download_url", "")).strip()
        if not name or not url:
            continue
        lower = name.lower()
        if lower.endswith(".zip"):
            score = 0
            if "win64" in lower or "win" in lower:
                score += 2
            if "stalzone" in lower or "snowman" in lower:
                score += 1
            zip_candidates.append((score, url, name))
        elif lower == "sha256sums.txt" or ("sha256" in lower and lower.endswith(".txt")):
            if not sha256_url or lower == "sha256sums.txt":
                sha256_url = url

    if zip_candidates:
        zip_candidates.sort(key=lambda item: item[0], reverse=True)
        _, zip_url, zip_name = zip_candidates[0]
    else:
        zip_url, zip_name = "", ""
    return zip_url, zip_name, sha256_url


def check_latest_release(
    repo: str = GITHUB_REPO,
    current_version: str = APP_VERSION,
    timeout: float = 6.0,
    raise_on_error: bool = False,
) -> UpdateInfo | None:
    """Query GitHub Releases API for a strictly newer non-draft, non-prerelease version."""
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StalzoneSnowmanSolver/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
        data = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        logger.warning("Failed to check GitHub release for %s: %s", repo, exc)
        if raise_on_error:
            raise
        return None

    if not isinstance(data, dict):
        return None
    if data.get("draft") or data.get("prerelease"):
        return None

    tag_name = str(data.get("tag_name", "")).strip()
    if not tag_name:
        return None
    normalized_version = tag_name.lstrip("vV").strip()
    if not is_newer_version(normalized_version, current_version):
        return None

    assets = data.get("assets", [])
    zip_url, zip_name, sha256_url = _pick_release_assets(assets if isinstance(assets, list) else [])

    return UpdateInfo(
        tag_name=tag_name,
        version=normalized_version,
        release_notes=str(data.get("body") or "").strip(),
        html_url=str(data.get("html_url") or "").strip(),
        zip_url=zip_url,
        zip_name=zip_name,
        sha256_url=sha256_url,
        published_at=str(data.get("published_at") or "").strip(),
    )


def parse_sha256sums(text: str, target_filename: str) -> str | None:
    """Parse a SHA256SUMS.txt payload and return the 64-char hex digest for target_filename."""
    if not text or not target_filename:
        return None
    target_base = Path(target_filename).name.lower()
    for line in text.splitlines():
        m = _SHA256_LINE_RE.match(line)
        if not m:
            continue
        digest, fname = m.group(1).lower(), m.group(2).strip()
        if Path(fname).name.lower() == target_base or fname.lower() == target_filename.lower():
            return digest
    return None


def compute_file_sha256(path: Path) -> str:
    """Compute lowercase hexadecimal SHA256 digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _validate_http_url(url: str, label: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValueError(f"Invalid {label} URL: {url!r}")


def download_and_verify_update(
    info: UpdateInfo,
    dest_dir: Path = UPDATES_DIR,
    progress_cb: Callable[[int, int], None] | None = None,
    timeout: float = 30.0,
) -> Path:
    """Download the portable update zip and verify SHA256 against SHA256SUMS.txt if present.

    Deletes any corrupt/mismatched file and raises ValueError on verification failure.
    """
    _validate_http_url(info.zip_url, "update zip")
    dest_dir.mkdir(parents=True, exist_ok=True)

    safe_name = Path(info.zip_name or f"update_{info.version}.zip").name
    final_path = dest_dir / safe_name
    part_path = dest_dir / f"{safe_name}.part"

    req = urllib.request.Request(
        info.zip_url,
        headers={"User-Agent": f"StalzoneSnowmanSolver/{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total_header = resp.headers.get("Content-Length") if resp.headers else None
            total_bytes = int(total_header) if total_header and total_header.isdigit() else 0
            downloaded = 0
            with open(part_path, "wb") as out_f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total_bytes)

        if info.sha256_url:
            _validate_http_url(info.sha256_url, "SHA256SUMS")
            sums_req = urllib.request.Request(
                info.sha256_url,
                headers={"User-Agent": f"StalzoneSnowmanSolver/{APP_VERSION}"},
            )
            with urllib.request.urlopen(sums_req, timeout=timeout) as sums_resp:
                sums_text = sums_resp.read().decode("utf-8", errors="replace")

            expected = parse_sha256sums(sums_text, safe_name)
            if expected is None:
                raise ValueError(f"SHA256SUMS.txt does not contain an entry for {safe_name}")
            actual = compute_file_sha256(part_path)
            if actual != expected:
                raise ValueError(
                    f"SHA256 verification failed for {safe_name}: expected {expected}, got {actual}"
                )

        os.replace(part_path, final_path)
        return final_path
    except Exception:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise


def _ps_quote(val: str) -> str:
    """Single-quote a string safely for PowerShell."""
    return "'" + val.replace("'", "''") + "'"


def build_portable_updater_script(
    zip_path: Path,
    app_dir: Path,
    exe_name: str,
    current_pid: int,
) -> str:
    """Generate a PowerShell script that waits for current_pid, extracts update preserving data/, and relaunches."""
    zip_str = _ps_quote(str(zip_path))
    app_str = _ps_quote(str(app_dir))
    exe_str = _ps_quote(str(exe_name))
    pid_val = max(0, int(current_pid))

    return "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            f"$ZipPath = {zip_str}",
            f"$AppDir = {app_str}",
            f"$ExeName = {exe_str}",
            f"$TargetPid = {pid_val}",
            "",
            "# Wait up to 30 seconds for the running application to exit cleanly",
            "for ($i = 0; $i -lt 100; $i++) {",
            "    if ($TargetPid -le 0) { break }",
            "    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue",
            "    if (-not $proc) { break }",
            "    Start-Sleep -Milliseconds 300",
            "}",
            "Start-Sleep -Milliseconds 400",
            "",
            "$StagingDir = Join-Path $AppDir '_update_staging'",
            "if (Test-Path -LiteralPath $StagingDir) {",
            "    Remove-Item -LiteralPath $StagingDir -Recurse -Force",
            "}",
            "Add-Type -AssemblyName System.IO.Compression.FileSystem",
            "[System.IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $StagingDir)",
            "",
            "# Handle zips with a single top-level directory (e.g. StalzoneSnowmanSolver/)",
            "$TopDirs = @(Get-ChildItem -LiteralPath $StagingDir -Directory)",
            "$TopFiles = @(Get-ChildItem -LiteralPath $StagingDir -File)",
            "if ($TopDirs.Count -eq 1 -and $TopFiles.Count -eq 0) {",
            "    $SourceRoot = $TopDirs[0].FullName",
            "} else {",
            "    $SourceRoot = $StagingDir",
            "}",
            "",
            "# Replace _internal cleanly if present in update package to avoid stale DLLs/modules",
            "$NewInternal = Join-Path $SourceRoot '_internal'",
            "$OldInternal = Join-Path $AppDir '_internal'",
            "if ((Test-Path -LiteralPath $NewInternal) -and (Test-Path -LiteralPath $OldInternal)) {",
            "    Remove-Item -LiteralPath $OldInternal -Recurse -Force",
            "}",
            "",
            "# Copy updated files into $AppDir while preserving user data/ directory",
            "Get-ChildItem -LiteralPath $SourceRoot -Force | ForEach-Object {",
            "    if ($_.Name -ieq 'data') {",
            "        return",
            "    }",
            "    Copy-Item -LiteralPath $_.FullName -Destination $AppDir -Recurse -Force",
            "}",
            "",
            "Remove-Item -LiteralPath $StagingDir -Recurse -Force -ErrorAction SilentlyContinue",
            "$ExePath = Join-Path $AppDir $ExeName",
            "if (Test-Path -LiteralPath $ExePath) {",
            "    Start-Process -FilePath $ExePath -WorkingDirectory $AppDir",
            "}",
            "",
        ]
    )


def launch_portable_updater(
    zip_path: Path,
    app_dir: Path,
    exe_name: str,
    current_pid: int | None = None,
) -> Path:
    """Write and launch the detached portable updater PowerShell script."""
    pid = os.getpid() if current_pid is None else int(current_pid)
    script_text = build_portable_updater_script(
        zip_path=zip_path,
        app_dir=app_dir,
        exe_name=exe_name,
        current_pid=pid,
    )
    script_path = zip_path.parent / "apply_update.ps1"
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(script_text, encoding="utf-8-sig")

    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
    ]
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
    subprocess.Popen(cmd, close_fds=True, creationflags=creationflags)
    return script_path

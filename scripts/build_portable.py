"""Build script for Stalzone Snowman Solver portable Windows distribution.

Creates:
- dist/StalzoneSnowmanSolver/ (PyInstaller onedir bundle + LICENSE + README.md)
- dist/StalzoneSnowmanSolver-v{version}-win64.zip
- dist/SHA256SUMS.txt

Usage:
    python scripts/build_portable.py --check-only
    python scripts/build_portable.py --clean
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = PROJECT_ROOT / "stalzone_solver.spec"
DIST_DIR = PROJECT_ROOT / "dist"
BUNDLE_NAME = "StalzoneSnowmanSolver"
BUNDLE_DIR = DIST_DIR / BUNDLE_NAME
EXE_NAME = f"{BUNDLE_NAME}.exe"
FALLBACK_VERSION = "1.1.0"

PERSONAL_DATA_FILES = (
    "config.json",
    "stats.json",
    "board_analytics.json",
)
PERSONAL_DATA_DIRS = (
    "logs",
    "updates",
    "web_profile",
)

REQUIRED_WEBENGINE_FILES = (
    "QtWebEngineProcess.exe",
    "icudtl.dat",
    "qtwebengine_resources.pak",
)


def read_app_version(project_root: Path = PROJECT_ROOT) -> str:
    """Read APP_VERSION from version.py without requiring runtime imports."""
    version_file = project_root / "version.py"
    if not version_file.exists():
        return FALLBACK_VERSION
    text = version_file.read_text(encoding="utf-8-sig")
    match = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if match:
        return match.group(1).strip()
    return FALLBACK_VERSION


def compute_sha256(path: Path) -> str:
    """Return lowercase SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_spec_syntax(spec_path: Path = SPEC_PATH) -> None:
    """Ensure the PyInstaller .spec file compiles as valid Python."""
    source = spec_path.read_text(encoding="utf-8")
    compile(source, str(spec_path), "exec")


def run_preflight_checks(project_root: Path = PROJECT_ROOT) -> tuple[list[str], bool]:
    """Validate required release inputs and check PyInstaller availability."""
    errors: list[str] = []
    required_files = [
        project_root / "main.py",
        project_root / "version.py",
        project_root / "stalzone_solver.spec",
        project_root / "assets" / "app_icon.ico",
        project_root / "data" / "opening_book.json",
        project_root / "LICENSE",
        project_root / "README.md",
        project_root / "requirements.txt",
    ]
    for path in required_files:
        if not path.exists():
            errors.append(f"Missing required file: {path.relative_to(project_root)}")

    version_path = project_root / "version.py"
    if version_path.exists():
        version_text = version_path.read_text(encoding="utf-8-sig")
        if not re.search(r'^APP_VERSION\s*=\s*["\'][^"\']+["\']', version_text, re.MULTILINE):
            errors.append("version.py does not define a valid APP_VERSION string")

    icon_path = project_root / "assets" / "app_icon.ico"
    if icon_path.exists() and icon_path.stat().st_size == 0:
        errors.append("assets/app_icon.ico is empty")

    book_path = project_root / "data" / "opening_book.json"
    if book_path.exists():
        try:
            book_data = json.loads(book_path.read_text(encoding="utf-8-sig"))
            if not isinstance(book_data, dict) or not book_data:
                errors.append("data/opening_book.json must be a non-empty JSON object")
        except (OSError, ValueError) as exc:
            errors.append(f"Invalid data/opening_book.json: {exc}")

    spec_path = project_root / "stalzone_solver.spec"
    if spec_path.exists():
        try:
            verify_spec_syntax(spec_path)
            spec_text = spec_path.read_text(encoding="utf-8")
            for required_mod in ("PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"):
                if f'"{required_mod}"' in spec_text.split("EXCLUDED_MODULES", 1)[-1].split("]", 1)[0]:
                    errors.append(
                        f"stalzone_solver.spec excludes {required_mod}, which is required for the map overlay"
                    )
        except SyntaxError as exc:
            errors.append(f"Syntax error in stalzone_solver.spec: {exc}")

    pyinstaller_available = importlib.util.find_spec("PyInstaller") is not None
    return errors, pyinstaller_available


def verify_webengine_bundle(bundle_dir: Path) -> tuple[dict[str, Path], list[str]]:
    """Verify QtWebEngineProcess.exe and core Chromium resource files exist in the built bundle."""
    found: dict[str, Path] = {}
    targets = {name.lower(): name for name in REQUIRED_WEBENGINE_FILES}
    for path in bundle_dir.rglob("*"):
        if not path.is_file():
            continue
        key = path.name.lower()
        if key in targets and targets[key] not in found:
            found[targets[key]] = path
            if len(found) == len(REQUIRED_WEBENGINE_FILES):
                break

    missing = [name for name in REQUIRED_WEBENGINE_FILES if name not in found]
    return found, missing


def scrub_personal_data(bundle_dir: Path) -> None:
    """Ensure no user-specific runtime data slipped into the distributable bundle."""
    for base in (bundle_dir / "data", bundle_dir / "_internal" / "data"):
        if not base.exists():
            continue
        for fname in PERSONAL_DATA_FILES:
            target = base / fname
            if target.exists():
                target.unlink()
        for dname in PERSONAL_DATA_DIRS:
            target_dir = base / dname
            if target_dir.exists():
                shutil.rmtree(target_dir)
        for corrupt in base.glob("*.corrupt"):
            corrupt.unlink()


def create_portable_zip(bundle_dir: Path, zip_path: Path) -> Path:
    """Zip dist/StalzoneSnowmanSolver/ into dist/StalzoneSnowmanSolver-v{version}-win64.zip."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()

    files = sorted(p for p in bundle_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in files:
            arcname = (Path(bundle_dir.name) / file_path.relative_to(bundle_dir)).as_posix()
            zf.write(file_path, arcname=arcname)
    return zip_path


def write_sha256sums(zip_path: Path, sums_path: Path) -> str:
    """Write standard sha256sum file (<sha256>  <filename>) and return digest."""
    digest = compute_sha256(zip_path)
    sums_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
    return digest


def build_portable(
    version: str,
    clean: bool = False,
    skip_pyinstaller: bool = False,
    check_only: bool = False,
) -> int:
    """Execute preflight validation and (unless check_only) build portable zip + SHA256SUMS."""
    errors, pyinstaller_available = run_preflight_checks(PROJECT_ROOT)
    zip_name = f"{BUNDLE_NAME}-v{version}-win64.zip"
    zip_path = DIST_DIR / zip_name
    sums_path = DIST_DIR / "SHA256SUMS.txt"

    print(f"[build_portable] App version : {version}")
    print(f"[build_portable] Spec file   : {SPEC_PATH}")
    print(f"[build_portable] Target zip  : {zip_path}")
    print(f"[build_portable] Checksums   : {sums_path}")
    print(f"[build_portable] PyInstaller : {'installed' if pyinstaller_available else 'not installed'}")

    if errors:
        for err in errors:
            print(f"[build_portable] ERROR: {err}", file=sys.stderr)
        return 1

    if check_only:
        print("[build_portable] Preflight checks PASSED (dry-run / check-only mode).")
        return 0

    if not skip_pyinstaller:
        if not pyinstaller_available:
            print(
                "[build_portable] ERROR: PyInstaller is not installed. "
                "Install it with: pip install pyinstaller>=6.10.0",
                file=sys.stderr,
            )
            return 1

        if clean and BUNDLE_DIR.exists():
            shutil.rmtree(BUNDLE_DIR)

        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm"]
        if clean:
            cmd.append("--clean")
        cmd.append(str(SPEC_PATH))

        print(f"[build_portable] Running: {' '.join(cmd)}")
        proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=False)
        if proc.returncode != 0:
            print(f"[build_portable] ERROR: PyInstaller exited with code {proc.returncode}", file=sys.stderr)
            return proc.returncode

    exe_path = BUNDLE_DIR / EXE_NAME
    if not exe_path.exists():
        print(f"[build_portable] ERROR: Expected executable not found: {exe_path}", file=sys.stderr)
        return 1

    # Verify bundled opening book exists in onedir bundle
    bundled_book_candidates = [
        BUNDLE_DIR / "_internal" / "data" / "opening_book.json",
        BUNDLE_DIR / "data" / "opening_book.json",
    ]
    if not any(p.exists() for p in bundled_book_candidates):
        print("[build_portable] ERROR: data/opening_book.json was not bundled into dist!", file=sys.stderr)
        return 1

    # Verify QtWebEngine runtime & resources exist in onedir bundle
    webengine_found, webengine_missing = verify_webengine_bundle(BUNDLE_DIR)
    if webengine_missing:
        print(
            "[build_portable] ERROR: Missing required QtWebEngine runtime files in dist: "
            + ", ".join(webengine_missing),
            file=sys.stderr,
        )
        return 1
    rel_found = ", ".join(
        f"{name} ({path.relative_to(BUNDLE_DIR).as_posix()})"
        for name, path in webengine_found.items()
    )
    print(f"[build_portable] WebEngine   : OK ({rel_found})")

    # Copy top-level documentation & license into portable folder
    shutil.copy2(PROJECT_ROOT / "LICENSE", BUNDLE_DIR / "LICENSE")
    shutil.copy2(PROJECT_ROOT / "README.md", BUNDLE_DIR / "README.md")
    scrub_personal_data(BUNDLE_DIR)

    # Create zip and SHA256SUMS.txt
    create_portable_zip(BUNDLE_DIR, zip_path)
    digest = write_sha256sums(zip_path, sums_path)
    size_mb = zip_path.stat().st_size / (1024 * 1024)

    print(f"[build_portable] Built  : {zip_path.name} ({size_mb:.2f} MB)")
    print(f"[build_portable] SHA256 : {digest}")
    print(f"[build_portable] Done.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build portable Windows onedir ZIP and SHA256SUMS.txt for Stalzone Snowman Solver."
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Override release version (defaults to APP_VERSION from version.py).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Clean PyInstaller cache and previous dist/StalzoneSnowmanSolver directory before building.",
    )
    parser.add_argument(
        "--check-only",
        "--dry-run",
        dest="check_only",
        action="store_true",
        help="Validate inputs, spec syntax, and resolved paths without invoking PyInstaller.",
    )
    parser.add_argument(
        "--skip-pyinstaller",
        action="store_true",
        help="Package an already-built dist/StalzoneSnowmanSolver directory into ZIP + SHA256SUMS.txt.",
    )
    args = parser.parse_args(argv)
    version = args.version or read_app_version(PROJECT_ROOT)
    return build_portable(
        version=version,
        clean=args.clean,
        skip_pyinstaller=args.skip_pyinstaller,
        check_only=args.check_only,
    )


if __name__ == "__main__":
    raise SystemExit(main())

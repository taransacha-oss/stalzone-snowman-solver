# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Stalzone Snowman Solver (portable Windows onedir bundle).

Build with:
    python scripts/build_portable.py --clean
or directly:
    pyinstaller --noconfirm --clean stalzone_solver.spec
"""

from pathlib import Path

block_cipher = None

SPEC_DIR = Path(SPECPATH).resolve()
OPENING_BOOK = SPEC_DIR / "data" / "opening_book.json"
APP_ICON = SPEC_DIR / "assets" / "app_icon.ico"

# Bundle only the precomputed opening book into data/ (never personal configs/logs/stats).
DATAS = []
if OPENING_BOOK.exists():
    DATAS.append((str(OPENING_BOOK), "data"))

# Exclude unused heavy PySide6 / Qt6 modules & dev libraries to keep the portable zip slim (~45-75 MB).
EXCLUDED_MODULES = [
    # Qt WebEngine / Web
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    # Qt PDF
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    # Qt 3D
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    # Qt Multimedia / Audio
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    # Qt QML / Quick
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickDialogs2",
    # Qt SQL / Designer / Help / Charts
    "PySide6.QtSql",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtHelp",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    # Other unused Qt modules
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtStateMachine",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtPrintSupport",
    "PySide6.QtDBus",
    # Heavy unrelated Python libraries
    "tkinter",
    "matplotlib",
    "scipy",
    "pytest",
    "IPython",
]

# Lowercase substrings of unused heavy Qt6 binaries/resources to prune if pulled in transitively.
PRUNE_QT_PATTERNS = (
    "qt6webengine",
    "qtwebengine",
    "qt6pdf",
    "qt63d",
    "qt6multimedia",
    "qt6spatialaudio",
    "qt6qml",
    "qt6quick",
    "qt6sql",
    "qt6designer",
    "qt6charts",
    "qt6graphs",
    "qt6datavisualization",
    "qt6bluetooth",
    "qt6nfc",
    "qt6location",
    "qt6positioning",
    "qt6sensors",
    "qt6serial",
    "qt6remoteobjects",
    "qt6webchannel",
    "qt6websockets",
    "qt6texttospeech",
    "qt6virtualkeyboard",
    "qt6test",
    "qt6help",
)


def _should_keep_entry(entry) -> bool:
    dest = str(entry[0]).replace("\\", "/").lower()
    src = str(entry[1]).replace("\\", "/").lower()
    for pat in PRUNE_QT_PATTERNS:
        if pat in dest or pat in src:
            return False
    return True


a = Analysis(
    [str(SPEC_DIR / "main.py")],
    pathex=[str(SPEC_DIR)],
    binaries=[],
    datas=DATAS,
    hiddenimports=[
        "mss.windows",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

a.binaries = [b for b in a.binaries if _should_keep_entry(b)]
a.datas = [d for d in a.datas if _should_keep_entry(d)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StalzoneSnowmanSolver",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(APP_ICON) if APP_ICON.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="StalzoneSnowmanSolver",
)

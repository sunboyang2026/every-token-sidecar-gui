# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPEC).resolve().parent.parent

a = Analysis(
    [str(ROOT / "run_everytoken.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    # run_everytoken.py imports the windowed entry point lazily. Keep the
    # whole local package (including tkinter GUI) explicit for frozen builds.
    hiddenimports=[
        "yaml",
        "compression.zstd",
        "sidecar.app",
        "sidecar.core",
        "sidecar.dsh_log",
        "sidecar.keystore",
        "sidecar.pricing",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.test", "unittest", "httpx", "astrbot"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EveryTokenSidecarGUI",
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
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="EveryTokenSidecarGUI",
)

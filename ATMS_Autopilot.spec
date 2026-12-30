# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[("bot/scoring/dom.js", "bot/scoring"), ("bot/scoring/guides", "bot/scoring/guides")],
    hiddenimports=[
        'loguru',
        'playwright',
        'playwright.async_api',
        'httpx',
        'deepl',
        'groq',
        'asyncio',
        'json',
        'pathlib',
        're',
        'datetime',
        'encodings',
        'encodings.utf_8',
        'tkinter',
        'tkinter.scrolledtext',
        'tkinter.ttk',
        'tkinter.messagebox',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure, a.zipped_data, block_cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='ATMS_Autopilot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # Keep this False for GUI app
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
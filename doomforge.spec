# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone DoomForge executable."""

from pathlib import Path
import sys

block_cipher = None

asset_datas = []
for rel in ('assets/doomforge.ico', 'assets/doomforge.png'):
    if Path(rel).is_file():
        asset_datas.append((rel, 'assets'))

win_icon = 'assets/doomforge.ico' if (sys.platform.startswith('win') and Path('assets/doomforge.ico').is_file()) else None

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=asset_datas,
    hiddenimports=[
        'tkinter',
        'tkinter.ttk',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'tkinter.colorchooser',
        'tkinter.simpledialog',
        'tkinter.font',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pytest', 'unittest'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='DoomForge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=(sys.platform.startswith('linux')),
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=win_icon,
)

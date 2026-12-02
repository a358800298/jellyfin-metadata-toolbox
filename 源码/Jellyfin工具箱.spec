# -*- mode: python ; coding: utf-8 -*-
"""Jellyfin 工具箱 · onedir 打包规格（第 12 轮同步固化 · 仅调试用）

交付物是 onefile（Jellyfin工具箱-onefile.spec）；本文件只用于免解包调试。
datas / hiddenimports 与 onefile 共用 _spec_common.py，不会漂移。
"""

import os
import sys

try:
    HERE = os.path.dirname(os.path.abspath(SPEC))          # noqa: F821
except Exception:
    HERE = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, HERE)
from _spec_common import DATA_FILES, HIDDEN                # noqa: E402

BACKEND_EXE = os.path.join(HERE, "backend", "metatube-server-windows-amd64.exe")
if not os.path.exists(BACKEND_EXE):
    raise SystemExit("缺少第三方二进制：%s（见 backend\\README.md）" % BACKEND_EXE)

datas = [(os.path.join(HERE, src), dst) for src, dst in DATA_FILES]

a = Analysis(
    [os.path.join(HERE, "app.py")],
    pathex=[HERE],
    binaries=[(BACKEND_EXE, "backend")],
    datas=datas,
    hiddenimports=HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Jellyfin工具箱-v2.0.1",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[os.path.join(HERE, "app.ico")],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Jellyfin工具箱-v2.0.1",
)

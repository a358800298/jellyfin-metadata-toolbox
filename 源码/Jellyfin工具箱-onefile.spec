# -*- mode: python ; coding: utf-8 -*-
# onefile 单文件 spec：所有路径相对本文件，便于在任何目录构建。
# 后端 metatube-server 需自行放到 backend/ 目录；未放置时可构建出壳，
# 步骤 2 会提示缺少后端文件。
import os as _os
_ROOT = SPECPATH  # PyInstaller 内置：spec 所在目录

def _p(rel):
    return _os.path.join(_ROOT, rel.replace('/', _os.sep))

_BACKEND = _p('backend/metatube-server-windows-amd64.exe')
_BINARIES = [(_BACKEND, 'backend')] if _os.path.exists(_BACKEND) else []

a = Analysis(
    [_p('app.py')],
    pathex=[],
    binaries=_BINARIES,
    datas=[
        (_p('scripts'), 'scripts'),
        (_p('steps_config.json'), '.'),
        (_p('error_codes.py'), '.'),
        (_p('paths.py'), '.'),
        (_p('check_env.py'), '.'),
        (_p('scan_new.py'), '.'),
        (_p('google_overview.py'), '.'),
        (_p('discover_jellyfin.py'), '.'),
        (_p('cacert.pem'), '.'),
    ],
    hiddenimports=['tkinter', 'subprocess', 'requests', 'json', 're', 'queue', 'threading',
                   'urllib.request', 'urllib.error', 'ctypes', 'socket', 'shutil',
                   'tkinter.ttk', 'tkinter.filedialog', 'tkinter.messagebox', 'ssl', 'http.client'],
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
    a.binaries,
    a.datas,
    [],
    exclude_binaries=False,
    name='Jellyfin工具箱',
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
    icon=[_p('app.ico')],
)

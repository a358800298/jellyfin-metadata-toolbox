# -*- mode: python ; coding: utf-8 -*-
"""Jellyfin 工具箱 · onefile 打包规格（第 12 轮固化 · 交付主产物）

约束（承第 12 轮段 2）：
  · 入口 app.py 不动（只做转发；md5 57c585ec47c67eb940fd262cc27d2a3c）；
  · 全部路径由 spec 自身位置推导，**禁止硬编码 D:\\ 或本机用户名**；
  · datas 带全 assets/（含已填真源的 scraper_sources.json）与 scripts/；
  · 第三方二进制取自仓库内 backend/，不依赖构建机上的旧版目录；
  · hiddenimports / datas 清单在 _spec_common.py，两个 spec 共用一份。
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
    raise SystemExit(
        "缺少第三方二进制：%s\n"
        "请把 metatube-server-windows-amd64.exe 放到 backend\\ 下"
        "（版本与 SHA-256 见 backend\\README.md）。" % BACKEND_EXE
    )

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
    a.binaries,
    a.datas,
    [],
    exclude_binaries=False,
    name="Jellyfin工具箱-v2.0.2",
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

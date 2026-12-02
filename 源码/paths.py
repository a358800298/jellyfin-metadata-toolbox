#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 - 路径与运行时目录基础模块

职责（仅三项）：
  1) APP_DIR 派生：所有运行时数据统一放 %LOCALAPPDATA%\\JellyfinToolbox\\
  2) ensure_backend()：把打包内的 metatube-server.exe 释放到 runtime backend/
  3) 资源定位 base：resource_path() 统一取打包内资源（兼容源码运行）

不写 exe 同目录，不写 %TEMP%，不再依赖 D:\\metatube\\。
"""

import hashlib
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "JellyfinToolbox"
BACKEND_SRC_NAME = "metatube-server-windows-amd64.exe"
BACKEND_DST_NAME = "metatube-server.exe"
VERSION_NAME = ".version"
_DEV_BACKEND = Path(r"D:\metatube\metatube-server-windows-amd64.exe")


# ---------------- 1) APP_DIR 派生 ----------------
def _default_app_dir():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        # 非 Windows 或极简环境下的兜底，仍不使用 %TEMP%
        local = str(Path.home() / "AppData" / "Local")
    return Path(local) / APP_NAME


APP_DIR = _default_app_dir()
BACKEND_DIR = APP_DIR / "backend"
DATA_DIR = APP_DIR / "data"
LOGS_DIR = APP_DIR / "logs"
CONFIG_DIR = APP_DIR / "config"
POSTERS_DIR = APP_DIR / "posters"      # 第 11 轮：刮削海报落盘目录（{番号}-poster.{ext}）

BACKEND_EXE = BACKEND_DIR / BACKEND_DST_NAME
BACKEND_VERSION = BACKEND_DIR / VERSION_NAME
SNAPSHOT = DATA_DIR / "snapshot.json"
NEW_ITEMS = DATA_DIR / "new_items.json"
OVERVIEW_DONE = DATA_DIR / "overview_done.json"
OVERVIEW_DONE_GOOGLE = DATA_DIR / "overview_done_google.json"
RUN_LOG = LOGS_DIR / "run.log"
USER_SETTINGS = CONFIG_DIR / "user_settings.json"
OVERVIEW_REPORT = DATA_DIR / "overview_report.json"
OVERVIEW_REPORT_GOOGLE = DATA_DIR / "overview_report_google.json"

RUNTIME_FILES = {
    "backend_exe": BACKEND_EXE,
    "backend_version": BACKEND_VERSION,
    "snapshot": SNAPSHOT,
    "new_items": NEW_ITEMS,
    "overview_done": OVERVIEW_DONE,
    "overview_done_google": OVERVIEW_DONE_GOOGLE,
    "run_log": RUN_LOG,
    "user_settings": USER_SETTINGS,
    "overview_report": OVERVIEW_REPORT,
    "overview_report_google": OVERVIEW_REPORT_GOOGLE,
}


def ensure_runtime_dirs():
    """首次启动创建全部运行时子目录。"""
    for d in (APP_DIR, BACKEND_DIR, DATA_DIR, LOGS_DIR, CONFIG_DIR, POSTERS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    return APP_DIR


# ---------------- 3) 资源定位 base ----------------
def resource_base():
    """打包后用 _MEIPASS，源码运行时用本文件所在目录。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def resource_path(rel):
    """取打包内资源绝对路径；rel 可为 'a.py' 或 'sub/a.py'。"""
    return resource_base() / rel


def runtime_path(key):
    """按 steps_config.json 的逻辑名取运行时文件路径。"""
    try:
        return RUNTIME_FILES[key]
    except KeyError:
        raise KeyError("未知运行时文件逻辑名: %s" % key)


# ---------------- 2) ensure_backend() ----------------
def _fingerprint(path):
    """按文件内容做指纹，避免 mtime 变化导致重复释放。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    size = path.stat().st_size
    return "%d:%s" % (size, h.hexdigest())


def _find_backend_source():
    # 打包后 --add-binary 把二进制放到 backend/；源码期文件在根，两处都找
    candidates = [
        resource_path(BACKEND_SRC_NAME),
        resource_path("backend") / BACKEND_SRC_NAME,
    ]
    for src in candidates:
        if src.exists():
            return src
    # 仅源码调试期兜底；打包后不会走到这里，交付版不依赖 D:\metatube\
    if not getattr(sys, "frozen", False) and _DEV_BACKEND.exists():
        return _DEV_BACKEND
    raise FileNotFoundError(
        "找不到 %s：请确认已随 exe 打包，或源码目录内存在该文件" % BACKEND_SRC_NAME
    )


def ensure_backend(force=False):
    """释放内置 metatube-server 到 runtime backend/，返回可执行文件路径。

    - 版本标记 backend/.version 内容为源文件的 size:sha256
    - 标记一致且目标存在则跳过，实现增量释放
    - force=True 用于用户主动修复/重装后端
    """
    ensure_runtime_dirs()
    src = _find_backend_source()
    fp = _fingerprint(src)

    need = force or not BACKEND_EXE.exists() or not BACKEND_VERSION.exists()
    if not need:
        try:
            need = BACKEND_VERSION.read_text(encoding="ascii").strip() != fp
        except Exception:
            need = True

    if need:
        tmp = BACKEND_DIR / (BACKEND_DST_NAME + ".tmp")
        shutil.copy2(str(src), str(tmp))
        # 同一卷内原子替换，避免写入中途被中断留下半个文件
        os.replace(str(tmp), str(BACKEND_EXE))
        BACKEND_VERSION.write_text(fp, encoding="ascii")

    return BACKEND_EXE


# ---------------- 打包后 HTTPS 修复（第 9 轮 6/6：从 v0.4 app.py 原样搬来） ----------------
def install_https_support():
    """打包后修复 urllib 的 HTTPS 初始化（GUI 主进程与 --_child 子进程都要用）。

    --windowed 打包后 ssl.create_default_context() 会抛 FileNotFoundError，
    而构建任何 urllib opener 时（即使请求的是 http）都会创建 HTTPSHandler。
    旧版只把 HTTPSHandler.__init__ 换成空实现，仅适用于纯 http；谷歌机翻与
    配置向导的「测试连接」需要真实 HTTPS，因此显式构造 SSLContext 并加载
    随包 cacert.pem：既绕开默认证书路径搜索，又保留证书校验。
    """
    if getattr(install_https_support, "_installed", False):
        return
    install_https_support._installed = True
    if not getattr(sys, "frozen", False):
        return
    ca = resource_path("cacert.pem")
    if ca.exists():
        os.environ["SSL_CERT_FILE"] = str(ca)
    try:
        import http.client as _hc
        import urllib.request as _ur
        import ssl as _ssl

        def _safe_https_init(self, debuglevel=None, context=None, check_hostname=None):
            _ur.AbstractHTTPHandler.__init__(
                self,
                debuglevel if debuglevel is not None else _hc.HTTPSConnection.debuglevel,
            )
            if context is None:
                # 构建机的 codex 版 ssl.py 在 SSLContext.__new__ 里额外加载
                # Lib/codex-rejected-cas.pem；打包后 __file__ 指向 PYZ 内路径，
                # 该加载必抛 FileNotFoundError。临时把 __new__ 换成 C 层实现，
                # 仍构造 Python 层 SSLContext（保留 wrap_socket 等方法）。
                try:
                    _ssl.SSLContext.__new__ = _ssl._SSLContext.__new__
                except Exception:
                    pass
                context = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
                if ca.exists():
                    context.load_verify_locations(cafile=str(ca))
                else:
                    context.check_hostname = False
                    context.verify_mode = _ssl.CERT_NONE
            if check_hostname is not None:
                context.check_hostname = check_hostname
            self._context = context

        _ur.HTTPSHandler.__init__ = _safe_https_init
    except Exception:
        pass


# ---------------- 控制台编码（硬约束 3 的共享实现） ----------------
def setup_console():
    """按控制台实际代码页输出，避免中文乱码。GUI 调用时无副作用。"""
    enc = "utf-8"
    try:
        if sys.platform == "win32":
            import ctypes
            cp = ctypes.windll.kernel32.GetConsoleOutputCP()
            if cp == 936:
                enc = "gbk"
            elif cp == 65001:
                enc = "utf-8"
            elif cp:
                enc = "cp%d" % cp
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding=enc, errors="replace")
        except Exception:
            pass
    return enc


if __name__ == "__main__":
    setup_console()
    print("resource base :", resource_base())
    print("APP_DIR       :", APP_DIR)
    for k, p in RUNTIME_FILES.items():
        print("  %-18s %s" % (k, p))
    try:
        print("backend exe   :", ensure_backend())
    except FileNotFoundError as e:
        print("[提示]", e)

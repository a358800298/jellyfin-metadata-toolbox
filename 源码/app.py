#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 v0.5 · 入口
============================
第 9 轮 6/6 入口切换：本文件只做启动期管道，**不含任何业务逻辑**。

  · `paths.install_https_support()` —— 打包后 urllib(HTTPS) 的证书修复，
    从 v0.4 app.py 原样搬到 paths.py（GUI 主进程与子进程共用）；
  · `core.pyexec.run_payload_as_child()` —— 打包后 `exe --_child <脚本>` 分发，
    让 exe 自身充当 Python 解释器，目标机无需装 Python。段 8 写 pyexec 时
    就注明「等入口切到 app_v05 时两边共用同一份」，此处即那一刻；
  · `app_v05.main()` —— 真正的界面入口。

回滚：用 `app_v04_backup.py` 覆盖本文件即可恢复 v0.4 现役能力。
业务实现全在 `app_v05.py` / `pages/` / `widgets/` / `core/`，改功能不必动这里。
"""

import sys

import paths


def main():
    # 打包后 --windowed 无控制台，子脚本调用必须先分发，绝不启动 GUI
    paths.install_https_support()
    if getattr(sys, "frozen", False):
        from core import pyexec
        if pyexec.run_payload_as_child(sys.argv):
            return
    # GUI 主进程：控制台编码按实际代码页（windowed 下无副作用）
    paths.setup_console()
    from app_v05 import main as gui_main
    gui_main()


if __name__ == "__main__":
    main()

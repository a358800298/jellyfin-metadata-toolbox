# -*- coding: utf-8 -*-
"""关掉 Windows 防火墙提示框（截图用）。

首次启动 metatube-server 时系统会弹「Windows 安全中心警报」，它会挡住截图。
这是 Windows 的入站放行询问，不是本工具的弹窗；关掉（=不允许入站）不影响
走 127.0.0.1 的本机访问。开发截图时顺手关掉，避免证据图被遮。

用法：python _dev/kill_fw_dialog.py
"""

import ctypes
import sys
from ctypes import wintypes

WM_CLOSE = 0x0010

user32 = ctypes.windll.user32
EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

found = []


def _text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _cls(hwnd):
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    return buf.value


def _cb(hwnd, _lparam):
    t = _text(hwnd)
    if _cls(hwnd) == "#32770" and ("安全" in t or "Security" in t or "防火墙" in t
                                   or "Firewall" in t):
        found.append((hwnd, t))
    return True


def close_all():
    found.clear()
    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    for hwnd, t in found:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return found


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    hits = close_all()
    for hwnd, t in hits:
        print("closed", hwnd, t)
    print("共关闭 %d 个系统提示框" % len(hits))

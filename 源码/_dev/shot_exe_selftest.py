# -*- coding: utf-8 -*-
"""打包产物取证：双击 exe 后自检失败，卡片右上角有没有「看原因 →」。

只读截图，不改配置、不碰 Jellyfin。用完杀掉进程。
产物：preview/125-exe-selftest-link.png
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, os.environ.get("SHOT_DIST", "dist-r13"),
                   "Jellyfin工具箱-v2.0.1.exe")
OUT = os.path.join(ROOT, "preview", os.environ.get("SHOT_OUT", "125-exe-selftest-link.png"))

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

user32 = ctypes.windll.user32


def windows():
    res = []

    def cb(hwnd, _l):
        n = user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            b = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, b, n + 1)
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            res.append((hwnd, b.value, pid.value, bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                          wintypes.LPARAM)(cb), 0)
    return res


def pid_image(pid):
    PROCESS_QUERY_LIMITED = 0x1000
    h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED, False, pid)
    if not h:
        return ""
    buf = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(1024)
    ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
    ctypes.windll.kernel32.CloseHandle(h)
    return buf.value if ok else ""


print("启动：", EXE, flush=True)
p = subprocess.Popen([EXE])
hwnd = None
deadline = time.time() + 90
while time.time() < deadline:
    for h, t, pid, vis in windows():
        if "Jellyfin" in t and vis and pid_image(pid).replace("\\", "/").endswith(
                "Jellyfin工具箱-v2.0.1.exe"):
            hwnd = h
            break
    if hwnd:
        break
    time.sleep(1)

if not hwnd:
    print("[FAIL] 没找到窗口")
    p.kill()
    sys.exit(1)

print("窗口已出现，等自检跑完（模型探测会超时，留 40s）…", flush=True)
time.sleep(40)

user32.SetForegroundWindow(hwnd)
time.sleep(1)
rect = wintypes.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(rect))
from PIL import ImageGrab  # noqa: E402

img = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
img.save(OUT)
print("saved", OUT, img.size, flush=True)

# 自检卡右上角：内容区 x0≈224，卡宽≈333，链接右边界≈539，y≈窗口顶+170
px = img.convert("RGB").load()
w, h = img.size
red = [(x, y) for y in range(120, 260) for x in range(430, min(600, w))
       if px[x, y][0] > 190 and px[x, y][1] < 120 and px[x, y][2] < 110]
print("红色像素：", len(red), flush=True)
if red:
    xs = [r[0] for r in red]
    ys = [r[1] for r in red]
    print("bbox", min(xs), min(ys), max(xs), max(ys), flush=True)

try:
    p.terminate()
except Exception:
    pass
time.sleep(1)
subprocess.run(["taskkill", "/F", "/IM", "Jellyfin工具箱-v2.0.1.exe"],
               capture_output=True)
print("已结束进程", flush=True)

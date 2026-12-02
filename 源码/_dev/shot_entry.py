# -*- coding: utf-8 -*-
"""第 9 轮 6/6 · 真实入口启动取证：跑 `python app.py`，按标题找窗口并截图。"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

from PIL import ImageGrab

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TITLE = "Jellyfin 工具箱 v2.0.1"
OUT = os.path.join(ROOT, "preview", "80-entry-launch.png")

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py")],
                        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

hwnd = 0
for _ in range(80):                       # 最多等 16s
    time.sleep(0.2)
    hwnd = user32.FindWindowW(None, TITLE)
    if hwnd:
        break

if not hwnd:
    proc.kill()
    print("FAIL 找不到标题为 %r 的窗口（进程还在？%s）" % (TITLE, proc.poll() is None))
    err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
    print(err[:1200])
    sys.exit(1)

# 系统级弹窗（首次拉起后端的防火墙询问）会盖住窗口，先关掉
try:
    sys.path.insert(0, os.path.join(ROOT, "_dev"))
    import kill_fw_dialog
    kill_fw_dialog.close_all()
except Exception as e:
    print("（关系统提示失败，忽略）", e)
time.sleep(14.0)                          # 等自检跑完（adb 项 5s 上限）+ 四灯首轮
user32.SetForegroundWindow(hwnd)
time.sleep(0.4)
rect = wt.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(rect))
box = (rect.left, rect.top, rect.right, rect.bottom)
img = ImageGrab.grab(bbox=box, all_screens=True)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
img.save(OUT)
print("OK 窗口 %r 尺寸 %dx%d → %s" % (TITLE, box[2] - box[0], box[3] - box[1], OUT))

proc.kill()
time.sleep(0.3)
print("进程已结束，returncode =", proc.poll())

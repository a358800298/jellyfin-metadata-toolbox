# -*- coding: utf-8 -*-
"""第 10 轮 5/5 · 失败降级的界面取证（不联网、不装、不写真实配置）。

99  网络失败页：明说「已下载的部分保留，可续传」+ 手动指南常驻
100 安装失败页：把已下载的安装包路径直接摆出来，可双击手动装
"""
import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

from PIL import ImageGrab  # noqa: E402

from app_v05 import App  # noqa: E402
from core import installer  # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

app = App()
app.geometry("1280x800+30+40")
app._set_engine = lambda *a, **k: None
installer.backfill_settings = lambda *a, **k: None
installer.probe_ollama = lambda *a, **k: (True, 3)

# 用运行时目录里那个真实下好的包做「路径展示」的素材（只读，不执行）
REAL = os.path.join(os.environ.get("LOCALAPPDATA") or "", "JellyfinToolbox",
                    "downloads", "OllamaSetup.exe")
if not os.path.exists(REAL):
    REAL = r"C:\Users\Administrator\AppData\Local\JellyfinToolbox\downloads\OllamaSetup.exe"


def shot(name):
    try:
        sys.path.insert(0, os.path.join(ROOT, "_dev"))
        import kill_fw_dialog
        kill_fw_dialog.close_all()
    except Exception:
        pass
    # 抬窗只对「主窗 + 弹窗」一起 lift；不能给主窗设 topmost，
    # 否则主窗会压住弹窗，截出来就是一张没有弹窗的图（踩过一次）。
    try:
        app.lift()
        win = getattr(getattr(app, "_deploy", None), "modal", None)
        win = getattr(win, "win", None)
        if win is not None:
            win.lift()
    except Exception:
        pass
    for _ in range(3):
        app.update_idletasks()
        app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height())).save(
        os.path.join(OUT, name))
    print("saved", name, flush=True)


def open_pc():
    try:
        app._deploy.modal.close()
    except Exception:
        pass
    app.update()
    app.open_deploy()
    d = app._deploy
    d.arch = "x64"
    return d


def phase_a():
    d = open_pc()
    d.screen = 3
    d.pc_stage = 1
    d.dl_code = "NETWORK"
    d.part_kept = True
    d.installer_path = None
    d.pc_msg = "网络失败，可重试或手动安装（下载未完成：已收 1.24 GB / 1.82 GB，可重试续传）"
    d.pc_log = ["23:41:02 下载 64%（1.24 GB / 1.82 GB · 2.1 MB/s）",
                "23:41:37 下载失败［NETWORK］：连接被重置"]
    d.modal.resize(d._size())
    d.modal.repaint()
    app.after(700, phase_b)


def phase_b():
    shot("99-pc-fail-network.png")
    d = open_pc()
    d.screen = 3
    d.pc_stage = 3
    d.dl_code = ""
    d.part_kept = False
    d.installer_path = REAL
    d.pc_msg = "安装器退出码 1603，请按手动指南双击安装包"
    d.pc_log = ["23:44:10 校验通过（1953925384 字节，sha256 8b5714e25168…）",
                "23:44:52 静默安装失败：退出码 1603"]
    d.modal.resize(d._size())
    d.modal.repaint()
    app.after(700, phase_c)


def phase_c():
    shot("100-pc-fail-install.png")
    os._exit(0)


app.after(2500, phase_a)
app.mainloop()

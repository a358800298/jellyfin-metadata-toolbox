# -*- coding: utf-8 -*-
"""开发用：PC 安装真流程截图 + 地址框键盘输入验证（不属于交付物）。"""
import ctypes
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

from PIL import ImageGrab

from app_v05 import App

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "preview")
TMP = Path(tempfile.mkdtemp(prefix="jt_ui_"))


def fake_inno():
    p = TMP / "OllamaSetup.exe"
    shutil.copy2(str(Path(os.environ["SystemRoot"]) / "System32" / "where.exe"), str(p))
    with open(str(p), "ab") as f:
        f.write(b"\nInno Setup Setup Data (6.0)\n")
    return str(p)


app = App()
app.geometry("1280x800+30+40")


def shot(name):
    app.update_idletasks()
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height())).save(
        os.path.join(OUT, name))
    print("saved", name, flush=True)


def phase1():
    app.state["page"] = "translate"
    app._set_engine("pc")
    app.open_deploy()
    d = app._deploy
    d.arch = "x64"
    d.installer_path = fake_inno()
    d.modal.repaint()
    shot("31b-pc-dir-ready.png")
    d._action("pc_install")
    app.after(500, phase2)


def phase2():
    shot("39-pc-progress.png")
    app.after(4000, phase3)


def phase3():
    d = app._deploy
    print("  stage=%s msg=%s" % (d.pc_stage, d.pc_msg), flush=True)
    print("  log=", d.pc_log, flush=True)
    shot("39b-pc-fail-real.png")
    d.modal.close()
    app.after(500, phase4)


def phase4():
    # 地址框键盘输入
    app._set_engine("nas")
    app.open_deploy()
    d = app._deploy
    d.modal.canvas.focus_force()
    app.update()
    for ch in "192.168.0.100":
        if ch == ".":
            d.modal.canvas.event_generate("<KeyPress>", keysym="period")
        else:
            d.modal.canvas.event_generate("<KeyPress>", keysym=ch)
        app.update()
    time.sleep(0.1)
    print("  键盘输入后 addr =", repr(d.addr), flush=True)
    d.modal.repaint()
    shot("41-nas-typed.png")
    app._on_close()
    shutil.rmtree(str(TMP), ignore_errors=True)
    os._exit(0)


app.after(3400, phase1)
app.mainloop()

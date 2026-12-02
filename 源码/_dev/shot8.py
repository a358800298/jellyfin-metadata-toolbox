# -*- coding: utf-8 -*-
"""开发用截图回归（第 8 轮 1–5 段）—— 不属于交付物。

用法：python _dev/shot8.py
产出：preview/30~37-*.png
"""
import ctypes
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from PIL import ImageGrab

from app_v05 import App

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "preview")
app = App()
app.geometry("1280x800+30+40")


def shot(name):
    app.update_idletasks()
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    img = ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height()))
    img.save(os.path.join(OUT, name))
    print("saved", name, img.size, {k: v[0] for k, v in app.lamp.items()}, flush=True)


def d():
    return app._deploy


STEPS = []


def step(fn):
    STEPS.append(fn)
    return fn


@step
def s30_lamps():
    app.state["page"] = "translate"
    app._set_engine("phone")
    shot("30-lamps-real.png")


@step
def s31_pc_dir():
    app._set_engine("pc")
    app.open_deploy()
    shot("31-deploy-pc-dir.png")


@step
def s32_pc_arm():
    d().arch = "arm64"
    d().modal.repaint()
    shot("32-pc-arch-arm64.png")


@step
def s33_arm_dialog():
    d()._action("pc_install")       # arm64 → 只弹窗，绝不安装（红线 1）
    shot("33-arm-dialog.png")


@step
def s34_arm_guide():
    d()._guide._act("try_local")
    shot("34-arm-guide.png")


@step
def s35_nas_addr():
    g = getattr(d(), "_guide", None)
    if g:
        g.close()
    app.after(400, lambda: None)
    d().modal.close()
    app._set_engine("nas")
    app.open_deploy()
    d().addr = "192.168.0.100"
    d().modal.repaint()
    shot("35-nas-addr.png")


@step
def s36_nas_verify():
    d()._action("nas_step2")
    d()._action("nas_test2")        # 真探 192.168.0.100:11434


@step
def s36b_shot():
    shot("36-nas-verify.png")


@step
def s37_pc_fail():
    d().modal.close()
    app._set_engine("pc")
    app.open_deploy()
    x = d()
    x.arch = "x64"
    x.installer_path = r"C:\Users\Administrator\Downloads\OllamaSetup.exe"
    x.pc_msg = "未找到 OllamaSetup.exe（示例失败态）"
    x.pc_log = ["10:00:01 识别为 inno，静默安装到 …",
                "10:00:02 未找到 OllamaSetup.exe"]
    x.screen = 3
    x.modal.resize(x._size())
    x.modal.repaint()
    shot("37-pc-fail-synthetic.png")


WAITS = [3400, 500, 400, 700, 500, 900, 4200, 200, 600]


def run(i=0):
    if i >= len(STEPS):
        print("done", flush=True)
        try:
            app._on_close()
        except Exception:
            pass
        os._exit(0)
        return
    STEPS[i]()
    app.after(WAITS[i], lambda: run(i + 1))


app.after(700, run)
app.mainloop()

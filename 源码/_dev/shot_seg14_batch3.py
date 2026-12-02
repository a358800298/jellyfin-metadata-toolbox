# -*- coding: utf-8 -*-
"""第 14 轮批三取证：首次设置向导 + 引擎部署引导两屏 + 可编辑设置面板。

133 首次设置向导：6 字段 + 如何获取提示 + token 遮蔽 + 测试连接
134 引擎引导屏 0：手机连接提醒 + adb 地址可编辑 + 两条路
135 引擎引导屏 1：自行部署准确指引（下载链接/命令/模型名/位置）
136 设置面板：与首次向导共用的可编辑表单
"""
import ctypes
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import theme as T                                   # noqa: E402
from PIL import ImageGrab                           # noqa: E402

from app_v05 import App, SettingsPanel              # noqa: E402
from widgets.engine_guide import EngineGuide        # noqa: E402
from widgets.setup_wizard import SetupWizard        # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)


def shot_win(win, name):
    if not win:
        print("  [skip]", name)
        return
    time.sleep(0.4)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    p = os.path.join(OUT, name)
    img.save(p)
    print("  saved", p, img.size)


def main():
    os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"
    app = App()
    app.withdraw()
    app.update()

    # 133 首次向导（token 遮蔽显示）
    wiz = SetupWizard(app, {"jellyfin_url": "http://192.168.0.145:8096",
                            "jellyfin_token": "74367a69809e4cdb8abfb7f1209e63ec",
                            "library_id": ""}, first_run=True)
    app._wiz_b3 = wiz
    wiz.open()
    app.update()
    shot_win(wiz.win, "133-r16-first-setup.png")
    wiz.close()
    app.update()

    # 134/135 引擎引导（手机）
    gd = EngineGuide(app, "phone", {"phone_adb": "192.168.0.145:5555"})
    app._gd_b3 = gd
    gd.open()
    app.update()
    shot_win(gd.win, "134-r16-engine-guide-phone.png")
    gd.screen = 1
    gd.repaint()
    app.update()
    shot_win(gd.win, "135-r16-engine-guide-self.png")
    gd.close()
    app.update()

    # 136 设置面板（可编辑，复用同一表单）
    panel = SettingsPanel(app)
    app._panel_b3 = panel
    panel.open()
    app.update()
    shot_win(panel.win, "136-r16-settings-edit.png")
    panel.close()
    app.update()

    app.destroy()
    print("done")


if __name__ == "__main__":
    main()

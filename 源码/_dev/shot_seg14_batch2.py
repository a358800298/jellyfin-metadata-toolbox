# -*- coding: utf-8 -*-
"""第 14 轮批二取证：修复弹窗两个真入口 + 手机部署向导 + 四项自检卡。

129 修复弹窗：手机缺模型 → 「一键部署模型到手机」真按钮（批二不再标"下一个版本"）
130 修复弹窗：PC 没装模型 → 「一键安装模型」真按钮
131 手机部署向导：5 步流程 + 日志区
132 公共页：四项自检明细（v2.0.1）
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
from PIL import Image, ImageGrab                     # noqa: E402

from app_v05 import App                              # noqa: E402
from widgets.engine_fix import EngineFixDialog       # noqa: E402
from widgets.phone_deploy_wizard import PhoneDeployWizard  # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

DEPLOY = {
    "engine": "手机离线", "mode": "offline-phone", "ok": False,
    "state": "off", "detail": "容器在（PID 1074828），但缺：模型文件（.gguf）",
    "action": "deploy_phone", "action_label": "一键部署模型到手机",
    "missing": ["模型文件（.gguf）"], "seconds": 1.8,
}
INSTALL = {
    "engine": "PC 离线", "mode": "offline-pc", "ok": False,
    "state": "off", "detail": "127.0.0.1 · 本机没有 Ollama，也没有可用的模型服务",
    "action": "install_pc", "action_label": "一键安装模型",
    "missing": ["Ollama"], "seconds": 2.3,
}


def shot_win(win, name):
    if not win:
        print("  [skip] no window", name)
        return
    time.sleep(0.5)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    p = os.path.join(OUT, name)
    img.save(p)
    print("  saved", p, img.size)


def main():
    app = App()
    app.withdraw()
    app.update()

    for res, name in ((DEPLOY, "129-r15-fix-deploy-real.png"),
                      (INSTALL, "130-r15-fix-install-real.png")):
        dlg = EngineFixDialog(app, res)
        app._dlg_b2 = dlg
        dlg.open()
        app.update()
        shot_win(dlg.win, name)
        dlg.close()
        app.update()

    wz = PhoneDeployWizard(app, {}, mode="offline-phone")
    app._wz_b2 = wz
    wz.open()
    app.update()
    wz.res = {"detail": "容器在（PID 1074828），但缺：模型文件（.gguf）",
              "missing": ["模型文件（.gguf）"], "ok": False}
    wz.logs = ["16:03:11 开始一键部署…",
               "16:03:12 正在连接手机…",
               "16:03:13 容器在 PID 1074828，缺模型文件（.gguf）"]
    wz.modal.repaint()
    app.update()
    shot_win(wz.modal.win, "131-r15-phone-deploy-wizard.png")
    wz.close()
    app.destroy()
    print("批二截图完成")


if __name__ == "__main__":
    main()

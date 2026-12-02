# -*- coding: utf-8 -*-
"""第 14 轮取证：四项自检卡 + 翻译页「检测中」+ 引擎修复弹窗。

125 翻译页：点开始后的「正在检测 手机 引擎…」
126 修复弹窗：手机缺模型（一键部署入口，灰/待做态）
127 修复弹窗：手机模型未运行（一键启动）
128 公共页：四项自检明细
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

import app_v05  # noqa: E402
from app_v05 import App  # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

SELF_RES = {
    "summary": "ready", "summary_cn": "全部就绪",
    "can_start": True, "can_scan": True, "failed": [],
    "items": [
        {"key": "backend", "label": "后端", "state": "ok", "block": True, "ignored": False,
         "detail": "127.0.0.1:8080 · 已监听"},
        {"key": "phone", "label": "手机", "state": "ok", "block": False, "ignored": False,
         "detail": "192.168.0.145:8096 · Jellyfin 在线，adb 可用"},
        {"key": "proxy", "label": "代理", "state": "idle", "block": False, "ignored": True,
         "detail": "127.0.0.1:7897 · 未启动（当前模式不使用）"},
        {"key": "deps", "label": "依赖", "state": "ok", "block": True, "ignored": False,
         "detail": "6 个模块 + 3 个脚本齐全"},
    ],
}

_FAIL = {
    "mode": "offline-phone", "engine": "手机离线", "ok": False, "state": "off",
    "detail": "容器在（PID 1074828），但缺：模型文件（.gguf）",
    "action": "deploy_phone", "action_label": "一键部署模型到手机",
    "missing": ["模型文件（.gguf）"], "seconds": 1.8,
}

_ERR = {
    "mode": "offline-phone", "engine": "手机离线", "ok": False, "state": "off",
    "detail": "容器 PID 1074828 · 服务状态 active，但 /health 返回 502（模型可能加载失败）",
    "action": "start_phone", "action_label": "一键启动手机模型",
    "missing": ["可用的模型服务"], "seconds": 1.7,
}


class _StubSelfTest(object):
    def __init__(self, cfg, mode, on_done=None, on_item=None):
        self.on_done = on_done

    def start(self):
        import time as _t
        if self.on_done:
            self.on_done(dict(SELF_RES, ts=_t.strftime("%H:%M")))


app_v05.selftest.SelfTest = _StubSelfTest

app = App()
app.geometry("1280x820+20+30")


def shot_win(w, name):
    for _ in range(3):
        app.update_idletasks()
        app.update()
    x, y = w.winfo_rootx(), w.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + w.winfo_width(), y + w.winfo_height())).save(
        os.path.join(OUT, name))
    print("saved", name, flush=True)


def p1():
    app.state["page"] = "translate"
    app.state["engine"] = "phone"
    app.state["selftest"] = dict(SELF_RES, ts="14:52")
    app.state["engine_check"] = {"mode": "offline-phone", "state": "checking"}
    app.render()
    app.after(700, p2)


def p2():
    shot_win(app, "125-r14-engine-checking.png")
    from widgets.engine_fix import EngineFixDialog
    app._dlg1 = EngineFixDialog(app, _FAIL)
    app._dlg1.open()
    app.after(700, p3)


def p3():
    if app._dlg1 and app._dlg1.win:
        shot_win(app._dlg1.win, "126-r14-fix-deploy.png")
        app._dlg1.close()
    from widgets.engine_fix import EngineFixDialog
    app._dlg2 = EngineFixDialog(app, _ERR)
    app._dlg2.open()
    app.after(700, p4)


def p4():
    if app._dlg2 and app._dlg2.win:
        shot_win(app._dlg2.win, "127-r14-fix-start.png")
        app._dlg2.close()
    app.state["page"] = "common"
    app.state["selftest"] = dict(SELF_RES, ts="14:52")
    app.state["common"]["selfcheck"] = "ok"
    app.render()
    app.after(500, p5)


def p5():
    app.pages["common"].open_selftest_detail()
    app.after(700, p6)


def p6():
    dlg = getattr(app, "_selftest_dialog", None)
    if dlg and dlg.win:
        shot_win(dlg.win, "128-r14-selftest-four.png")
    os._exit(0)


app.after(600, p1)
app.mainloop()

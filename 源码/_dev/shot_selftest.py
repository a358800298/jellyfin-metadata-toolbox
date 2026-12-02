# -*- coding: utf-8 -*-
"""自检明细取证：卡片右上角「看原因 →」+ 五项明细弹窗（真实词条，不打真库）。

121 公共页失败态：卡片右上角红字「看原因 →」
122 明细弹窗：五项 state + detail（后端未监听 / 模型无响应）
123 明细弹窗（通过态）：全绿 + 「明细 →」灰字入口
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
from pages.common import detail_link  # noqa: E402
from app_v05 import App  # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

FAIL_RES = {
    "summary": "unavailable", "summary_cn": "不可用",
    "can_start": False, "can_scan": True, "failed": ["backend", "model"],
    "items": [
        {"key": "backend", "label": "后端", "state": "off", "block": True, "ignored": False,
         "detail": "127.0.0.1:8080 · 未监听（可点「启动后端」）"},
        {"key": "phone", "label": "手机", "state": "ok", "block": False, "ignored": False,
         "detail": "192.168.0.145:8096 · Jellyfin 在线，adb 可用"},
        {"key": "proxy", "label": "代理", "state": "ok", "block": False, "ignored": False,
         "detail": "127.0.0.1:7897 · 已监听"},
        {"key": "model", "label": "模型", "state": "off", "block": True, "ignored": False,
         "detail": "192.168.0.145:11434 · 无响应（URLError）"},
        {"key": "deps", "label": "依赖", "state": "ok", "block": True, "ignored": False,
         "detail": "6 个模块 + 3 个脚本齐全"},
    ],
}

OK_RES = {
    "summary": "ready", "summary_cn": "全部就绪",
    "can_start": True, "can_scan": True, "failed": [],
    "items": [
        {"key": "backend", "label": "后端", "state": "ok", "block": True, "ignored": False,
         "detail": "127.0.0.1:8080 · 已监听"},
        {"key": "phone", "label": "手机", "state": "ok", "block": False, "ignored": False,
         "detail": "192.168.0.145:8096 · Jellyfin 在线，adb 可用"},
        {"key": "proxy", "label": "代理", "state": "idle", "block": False, "ignored": True,
         "detail": "127.0.0.1:7897 · 未启动（当前模式不使用）"},
        {"key": "model", "label": "模型", "state": "ok", "block": True, "ignored": False,
         "detail": "qwen2.5-1.5b · 11434 在线"},
        {"key": "deps", "label": "依赖", "state": "ok", "block": True, "ignored": False,
         "detail": "6 个模块 + 3 个脚本齐全"},
    ],
}

# 启动自检是 600ms 后自动跑的；用桩把它锁成固定结果，免得起线程与截图赛跑
_STUB = {"res": FAIL_RES}


class _StubSelfTest(object):
    def __init__(self, cfg, mode, on_done=None, on_item=None):
        self.on_done = on_done

    def start(self):
        import time as _t
        if self.on_done:
            self.on_done(dict(_STUB["res"], ts=_t.strftime("%H:%M")))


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
    app.state["page"] = "common"
    app.state["selftest"] = dict(FAIL_RES, ts="14:03")
    app.state["common"]["selfcheck"] = "fail"
    app.state["log"] = [
        ("14:03:26", "自检 不可用：后端=off 手机=ok 代理=ok 模型=off 依赖=ok"),
        ("14:03:21", "环境自检开始（mode=offline-phone）"),
        ("14:03:10", "自检 不可用：后端=off 手机=ok 代理=ok 模型=off 依赖=ok"),
    ]
    app.render()
    app.after(700, p2)


def p2():
    page = app.pages["common"]
    print("  dbg selftest ts=%r link=%r hits=%r"
          % ((page._selftest() or {}).get("ts"), detail_link(page._selftest()),
             [k for _b, k in page.hits]), flush=True)
    shot_win(app, "121-selftest-reason-link.png")
    app.pages["common"].open_selftest_detail()
    app.after(800, p3)


def p3():
    dlg = getattr(app, "_selftest_dialog", None)
    if dlg and dlg.win:
        shot_win(dlg.win, "122-selftest-detail.png")
        dlg.close()
    app.after(400, p4)


def p4():
    _STUB["res"] = OK_RES
    app.state["selftest"] = dict(OK_RES, ts="14:06")
    app.state["common"]["selfcheck"] = "ok"
    app.render()
    app.after(500, p5)


def p5():
    shot_win(app, "123-selftest-ok-link.png")
    app.pages["common"].open_selftest_detail()
    app.after(800, p6)


def p6():
    dlg = getattr(app, "_selftest_dialog", None)
    if dlg and dlg.win:
        shot_win(dlg.win, "124-selftest-detail-ok.png")
    os._exit(0)


app.after(700, p1)
app.mainloop()

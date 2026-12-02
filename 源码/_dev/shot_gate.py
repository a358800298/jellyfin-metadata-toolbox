# -*- coding: utf-8 -*-
"""第 9 轮 6/6 · 翻译页门槛取证（修订一：can_start=False → 按钮禁用 + 黄色说明）。

用真实 mainloop（线程回调只有在 mainloop 里才会被投递），等自检跑完切到翻译页截图。
不改任何状态，不改配置。
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import ImageGrab  # noqa: E402

import app_v05  # noqa: E402

OUT = os.path.join(ROOT, "preview", "81-translate-gate.png")
STATE = {"t0": time.time(), "shot": False}


def shoot(app):
    page = app.pages["translate"]
    print("自检 summary =", (app.state.get("selftest") or {}).get("summary"),
          "| can_start =", (app.state.get("selftest") or {}).get("can_start"))
    print("按钮可用性：", [(b.key, b.enabled) for b in page.buttons])
    print("跳转提示命中：", [h[1] for h in page.hits if h[1] == ("nav", "common")])
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print("截图 →", OUT, "| 总耗时 %.1fs" % (time.time() - STATE["t0"]))


def poll(app):
    res = app.state.get("selftest") or {}
    if res.get("summary"):
        app.state["page"] = "translate"
        app.render()
        app.after(700, lambda: (shoot(app), app.quit()))
        return
    if time.time() - STATE["t0"] > 40:
        print("超时：自检没有出结果")
        app.quit()
        return
    app.after(400, lambda: poll(app))


app = app_v05.App()
app.after(600, lambda: poll(app))
app.mainloop()

try:
    app.destroy()
except Exception:
    pass
sys.stdout.flush()
os._exit(0)

# -*- coding: utf-8 -*-
"""本次修复取证：封面页出现可勾选的缺封面行 + 扫描清单列出新增明细。

真跑一次 scanner.scan（只读，不写 Jellyfin），把结果喂给 App._on_scan，
截图封面页表格与「本次扫描清单」弹窗。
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

os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"

from PIL import ImageGrab                            # noqa: E402
from app_v05 import App, ListModal                   # noqa: E402
from core import scanner, probe                      # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)


def shot(win, name):
    time.sleep(0.4)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    p = os.path.join(OUT, name)
    img.save(p)
    print("  saved", p, img.size)


def main():
    app = App()
    app.update()

    cfg = probe.load_settings()
    res = scanner.scan(cfg, "offline-phone")
    print("scan: new=%d rows=%d cover_rows=%d" %
          (res["new"], len(res["rows"]), len(res["cover_rows"])))
    app._on_scan(res)
    app.update()

    # 封面页
    app.state["page"] = "cover"
    app.render()
    app.update()
    shot(app, "137-r17-cover-rows.png")

    # 扫描清单弹窗
    lm = ListModal(app)
    app._lm_shot = lm
    lm.open()
    app.update()
    shot(lm.win, "138-r17-scan-list.png")
    lm.close()
    app.destroy()
    print("done")


if __name__ == "__main__":
    main()

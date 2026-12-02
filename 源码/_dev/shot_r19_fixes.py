# -*- coding: utf-8 -*-
"""修复 3 取证：明细窗多行日志 + 翻译页独立刷新按钮。"""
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

from PIL import ImageGrab                         # noqa: E402
from app_v05 import App                           # noqa: E402
from core import scraper as SC                    # noqa: E402
from pages.cover import ResultDialog              # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)


def shot(win, name):
    time.sleep(0.5)
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    p = os.path.join(OUT, name)
    img.save(p)
    print("saved", p, img.size)


app = App()
app.deiconify()
app.update()

row = dict(no="HUNTC-533", id="item-HUNTC-533", name="HUNTC-533",
           title_zh=False, cover=False, ov="", gaps=["缺封面"])
app.state["rows"]["cover"] = [row]
app.state["page"] = "cover"
res = [{
    "code": "HUNTC-533", "item_id": "item-HUNTC-533", "status": SC.PARTIAL,
    "source_name": "metatube-local", "poster_path":
        "posters/HUNTC-533-poster.jpg", "size": 78296,
    "write": {"status": SC.EXISTS_SKIP, "poster": SC.NETWORK, "written": [],
              "reason": "上传海报失败：Jellyfin 12.4.0 · "
                        "http://192.168.0.145:8096/Items/2da876d6d6c44b9985bb45f07e26cdb6/Images/Primary · "
                        "base64→HTTP 500（System.FormatException: invalid base64）；raw→HTTP 500；"
                        "本地图 78296 字节 · posters/HUNTC-533-poster.jpg"},
}]
app.pages["cover"].sc.update(running=False, phase="done", results=res,
                             counts={"partial": 1}, skipped_nos=[])
app.render()
app.update()
shot(app, "139-r19-cover-bottom-first-error.png")

dlg = ResultDialog(app, res)
app._dlg_shot = dlg
dlg.open()
app.update()
shot(dlg.win, "140-r19-result-detail-multiline.png")
dlg.close()

app.state["page"] = "translate"
app.state["selftest"] = {"can_scan": True}
app.state["rows"]["translate"] = [dict(no="DVAJ-702", id="id-d",
                                        title_zh=False, cover=True, ov="kana",
                                        gaps=["待翻译"])]
app.render()
app.update()
shot(app, "141-r19-translate-refresh-button.png")
app.destroy()

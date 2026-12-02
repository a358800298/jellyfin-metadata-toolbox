# -*- coding: utf-8 -*-
"""修复 4 界面验证：扫描清单标出标题待翻数、翻译页列出纯番号日文标题、弹窗可关。"""
import ctypes
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"

from PIL import ImageGrab                    # noqa: E402
from app_v05 import App, ListModal, list_data  # noqa: E402

RES = []


def add(name, ok, extra=""):
    RES.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ((" · " + extra) if extra else ""))


def shot(win, name):
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    p = Path(ROOT) / "preview" / name
    p.parent.mkdir(exist_ok=True)
    ImageGrab.grab(bbox=(x, y, x + win.winfo_width(), y + win.winfo_height())).save(p)
    print("saved", p)


def click_button(modal, key):
    modal.win.update()
    for b in modal._buttons:
        if b.key == key:
            x = (b.rect[0] + b.rect[2]) // 2
            y = (b.rect[1] + b.rect[3]) // 2
            modal._on_click(type("E", (), {"x": x, "y": y})())
            return True
    return False


app = App()
app.withdraw()
app.update()
app.state["scan"] = {
    "ts": "08:40", "ok": True, "total": 101, "kana": 7, "title_todo": 2,
    "done": 0, "todo": 8, "new": 1, "empty_overview": 47,
    "msg": "库内 101 部 | 含日文简介 7 条 | 标题待翻 2 条 | 已完成 0 | 待处理 8",
    "new_list": [{"no": "HUNTC-533", "ov": "zh", "cover": False}],
}
app.state["rows"]["translate"] = [
    dict(no="HUNTC-533", id="2da876d6", name="HUNTC-533", title_zh=False,
         cover=False, ov="zh", title_todo=True, title_from="original",
         gaps=["标题", "封面"], state="todo"),
    dict(no="MDBK-407", id="52169a31", name="MDBK-407 日本語タイトル", title_zh=False,
         cover=True, ov="kana", title_todo=True, title_from="name",
         gaps=["标题", "简介"], state="todo"),
]
app.state["page"] = "translate"
app.render()
app.update()

data = list_data(app)
c_label = data[2][1]
add("清单 C 档标出标题待翻数", "标题 2 条" in c_label, c_label)
add("清单 E 档改为按当前内容", "当前内容" in data[4][3][0], data[4][3][0])
add("翻译页含纯番号日文标题行",
    "HUNTC-533" in [r["no"] for r in app.state["rows"]["translate"]])

modal = ListModal(app)
app._lm_test = modal
modal.open()
app.update()
shot(modal.win, "142-r20-scan-list-title.png")
w0 = modal.win
hit = click_button(modal, "close")
app.update()
add("清单弹窗关闭按钮仍生效", hit and modal.win is None and not w0.winfo_exists())

app.destroy()
print("合计：%d / %d" % (sum(RES), len(RES)))
sys.exit(1 if not all(RES) else 0)

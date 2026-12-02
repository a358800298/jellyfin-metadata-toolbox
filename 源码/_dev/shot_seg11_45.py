# -*- coding: utf-8 -*-
"""第 11 轮 4–5 段 · 封面页「手动上传」常驻入口取证（不联网、不写真库）。

108 空闲态：底栏右侧常驻「手动上传」
109 手动上传窗：列出本地已抓海报路径 + 打开海报目录
110 失败态：「全部未成功」时手动入口仍在，不把用户锁死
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

from app_v05 import App  # noqa: E402
from core import installer  # noqa: E402
from paths import POSTERS_DIR  # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

app = App()
app.geometry("1280x800+30+40")
installer.backfill_settings = lambda *a, **k: None
installer.probe_ollama = lambda *a, **k: (True, 3)


def rows():
    base = [
        ("ABC-123", "ABC-123 某标题", ["缺封面"]),
        ("DEF-456", "DEF-456 另一个标题", ["缺封面", "待翻译"]),
        ("GHI-789", "GHI-789 第三个", ["缺封面"]),
        ("SSIS-001", "SSIS-001 第四个", ["缺封面", "待翻译"]),
    ]
    out = []
    for i, (no, name, gaps) in enumerate(base):
        out.append(dict(no=no, name=name, title_zh=(i % 2 == 0), cover=False,
                        ov="kana" if "待翻译" in gaps else "zh", gaps=gaps,
                        chars=120 + i * 10, id="f%040d" % i))
    return out


def shot(name, dialogs=()):
    try:
        sys.path.insert(0, os.path.join(ROOT, "_dev"))
        import kill_fw_dialog
        kill_fw_dialog.close_all()
    except Exception:
        pass
    try:
        app.lift()
        for d in dialogs:
            if getattr(d, "win", None) is not None:
                d.win.lift()
    except Exception:
        pass
    for _ in range(3):
        app.update_idletasks()
        app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height())).save(
        os.path.join(OUT, name))
    print("saved", name, flush=True)


def p1():
    app.state["page"] = "cover"
    app.state["rows"]["cover"] = rows()
    app.state["scrape"] = {"running": False, "phase": "", "cancelled": False,
                           "stage": 0, "stage_pct": 0.0, "marquee": 0.0,
                           "done": 0, "total": 0, "cur_no": "", "msg": "",
                           "results": [], "counts": {}, "skipped_nos": [],
                           "write_done": 0, "write_total": 0}
    app.state["selected"]["cover"] = {"ABC-123", "DEF-456"}
    app.render()
    app.after(700, p2)


def p2():
    shot("108-cover-manual-link.png")
    # 手动上传窗：路径指向真实 posters 目录下（可能不存在，窗内会提示去抓）
    paths = [("ABC-123", str(POSTERS_DIR / "ABC-123-poster.jpg")),
             ("DEF-456", str(POSTERS_DIR / "DEF-456-poster.webp"))]
    dlg = app.pages["cover"]._manual_dialog(paths) if hasattr(
        app.pages["cover"], "_manual_dialog") else None
    if dlg is None:
        from pages.cover import ManualDialog
        dlg = ManualDialog(app, paths)
    dlg.open()
    app.after(700, lambda: p3(dlg))


def p3(dlg):
    shot("109-cover-manual-dialog.png", [dlg])
    dlg.close()
    sc = app.pages["cover"].sc
    sc.update(running=False, phase="failed", done=4, total=4, stage=4,
              counts={"ok": 0, "partial": 0, "notfound": 2, "failed": 2, "skip": 0},
              msg="全部未成功：2 未找到 · 2 失败",
              results=[
                  {"code": "ABC-123", "item_id": "f1", "status": "NOT_FOUND",
                   "poster_path": "", "meta": {}, "reason": "各源均未找到该番号"},
                  {"code": "DEF-456", "item_id": "f2", "status": "NETWORK",
                   "poster_path": "", "meta": {},
                   "reason": "网络失败，可重试或手动"},
              ])
    app.render()
    app.after(700, p4)


def p4():
    shot("110-cover-failed-manual.png")
    os._exit(0)


app.after(2500, p1)
app.mainloop()

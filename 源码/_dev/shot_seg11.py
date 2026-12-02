# -*- coding: utf-8 -*-
"""第 11 轮 1–3 段 · 封面页与失败页的界面取证（不联网、不写真库、不装任何东西）。

101 封面页空闲：待补清单 6 条（带 ItemId）+ 未配置源的黄字提示
102 刮削中：五段进度条走到第 3 段、按钮变「取消刮削」
103 命中多条候选：选择窗列出两条，用户不选就跳过
104 写回中：第 4 段跑马灯（不造假百分比）
105 结果明细：成功/部分/未找到/失败/已跳过 五档
106 部署失败页：新增「重试下载」第四键（就地续传）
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
from pages.cover import ChoiceDialog  # noqa: E402

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

app = App()
app.geometry("1280x800+30+40")
installer.backfill_settings = lambda *a, **k: None
installer.probe_ollama = lambda *a, **k: (True, 3)


def rows(ids=True):
    base = [
        ("ABC-123", "ABC-123 某标题", ["缺封面"]),
        ("DEF-456", "DEF-456 另一个标题", ["缺封面", "待翻译"]),
        ("GHI-789", "GHI-789 第三个", ["缺封面"]),
        ("SSIS-001", "SSIS-001 第四个", ["缺封面", "待翻译"]),
        ("MNO-345", "MNO-345 第五个", ["缺封面"]),
        ("FTHTD-207", "FTHTD-207 第六个", ["缺封面"]),
    ]
    out = []
    for i, (no, name, gaps) in enumerate(base):
        out.append(dict(no=no, name=name, title_zh=(i % 2 == 0), cover=False,
                        ov="kana" if "待翻译" in gaps else "zh", gaps=gaps,
                        chars=120 + i * 10,
                        id=("f%040d" % i) if ids else ""))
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
    app.state["selected"]["cover"] = {"ABC-123", "DEF-456", "GHI-789"}
    app.render()
    app.after(700, p2)


def p2():
    shot("101-cover-idle.png")
    sc = app.pages["cover"].sc
    sc.update(running=True, phase="scraping", total=6, done=2, stage=2,
              stage_pct=0.62, cur_no="GHI-789")
    app.render()
    app.after(700, p3)


def p3():
    shot("102-cover-scraping.png")
    cands = [
        {"source": "primary", "title": "ABC-123 版本一（2019）", "year": 2019,
         "poster_url": "http://x/1.jpg", "original_title": "ABC-123", "overview": "",
         "actors": [], "tags": [], "runtime": 0},
        {"source": "backup", "title": "ABC-123 版本二（2021）", "year": 2021,
         "poster_url": "http://x/2.jpg", "original_title": "ABC-123", "overview": "",
         "actors": [], "tags": [], "runtime": 0},
    ]
    dlg = ChoiceDialog(app, "ABC-123", cands, lambda pick, ctx: None)
    dlg.open()
    app.after(700, lambda: p4(dlg))


def p4(dlg):
    shot("103-cover-choice.png", [dlg])
    dlg.close()
    sc = app.pages["cover"].sc
    sc.update(running=True, phase="writing", total=6, done=6, stage=3,
              write_total=4, write_done=1, marquee=1.35, cur_no="")
    app.render()
    app.after(700, p5)


def p5():
    shot("104-cover-writing.png")
    sc = app.pages["cover"].sc
    sc.update(running=False, phase="done", done=6, total=6, stage=4,
              write_done=4, write_total=4,
              counts={"ok": 3, "partial": 1, "notfound": 1, "failed": 0, "skip": 1},
              skipped_nos=["GHI-789"],
              results=[
                  {"code": "ABC-123", "item_id": "f1", "status": "OK",
                   "poster_path": "x.jpg", "meta": {"title": "ABC-123"},
                   "write": {"status": "OK", "reason": "", "written": ["PrimaryImage"]}},
                  {"code": "DEF-456", "item_id": "f2", "status": "PARTIAL",
                   "poster_path": "y.jpg", "meta": {"title": "DEF-456"},
                   "write": {"status": "PARTIAL", "reason": "字段提交失败：超时"}},
                  {"code": "GHI-789", "item_id": "f3", "status": "EXISTS_SKIP",
                   "poster_path": "z.jpg", "meta": {"title": "GHI-789"},
                   "write": {"status": "EXISTS_SKIP", "reason": "已有主图，未覆盖"}},
                  {"code": "SSIS-001", "item_id": "f4", "status": "NOT_FOUND",
                   "poster_path": "", "meta": {},
                   "reason": "各源均未找到该番号"},
                  {"code": "MNO-345", "item_id": "f5", "status": "OK",
                   "poster_path": "a.jpg", "meta": {"title": "MNO-345"},
                   "write": {"status": "OK", "reason": "", "written": ["PrimaryImage"]}},
              ])
    app.render()
    app.pages["cover"].open_detail()
    app.after(700, p6)


def p6():
    dlg = None
    for w in app.winfo_children():
        if w.__class__.__name__ == "Toplevel":
            pass
    shot("105-cover-result.png")
    # 关掉结果窗
    try:
        app._close_top()
    except Exception:
        pass
    for w in list(app.winfo_children()):
        try:
            if w.winfo_class() == "Toplevel":
                w.destroy()
        except Exception:
            pass
    app.update()
    app.open_deploy()
    d = app._deploy
    d.arch = "x64"
    d.screen = 3
    d.pc_stage = 1
    d.dl_code = "NETWORK"
    d.part_kept = True
    d.installer_path = None
    d.pc_msg = "网络失败，可重试或手动安装（已收 1.24 GB / 1.82 GB）"
    d.pc_log = ["08:52:10 下载 64%（1.24 GB / 1.82 GB · 2.1 MB/s）",
                "08:52:44 下载失败［NETWORK］：连接被重置"]
    d.modal.resize(d._size())
    d.modal.repaint()
    app.after(800, p7)


def p7():
    shot("106-pc-retry-dl.png", [app._deploy.modal])
    os._exit(0)


app.after(2500, p1)
app.mainloop()

# -*- coding: utf-8 -*-
"""第 13 轮 · 翻译页「同时翻译标题」开关取证（不联网、不写真库）。

117 开关打开（默认）：引擎卡底部一行 checkbox + 说明
118 开关关闭：说明改成「已关闭 —— 只翻简介（老行为）」
119 谷歌模式：开关行不被黄条压住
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

OUT = os.path.join(ROOT, "preview")
os.makedirs(OUT, exist_ok=True)

app = App()
app.geometry("1280x800+30+40")
installer.backfill_settings = lambda *a, **k: None
installer.probe_ollama = lambda *a, **k: (True, 3)


def rows():
    base = [
        ("SSNI-667", "SSNI-667 あいうえお 濃密な一日", True, "kana", []),
        ("MDBK-407", "MDBK-407 顔面パイズリと尻顔騎", False, "kana", ["待翻译"]),
        ("ABP-123", "ABP-123 中文标题已就位", True, "zh", []),
        ("91CM-108", "91CM-108 すごい作品", False, "kana", ["待翻译"]),
        ("SSIS-001", "SSIS-001 短いタイトル", False, "empty", ["空简介"]),
        ("MNO-345", "MNO-345 テスト用の長い日本語タイトル", False, "kana", ["待翻译"]),
    ]
    return [dict(no=no, name=name, title_zh=zh, cover=True, ov=ov, gaps=gaps,
                 chars=len(name), id="f%040d" % i)
            for i, (no, name, zh, ov, gaps) in enumerate(base)]


def shot(name):
    try:
        sys.path.insert(0, os.path.join(ROOT, "_dev"))
        import kill_fw_dialog
        kill_fw_dialog.close_all()
    except Exception:
        pass
    try:
        app.lift()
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
    app.state["page"] = "translate"
    app.state["rows"]["translate"] = rows()
    app.state["selected"]["translate"] = {"MDBK-407", "91CM-108"}
    app.state["translate_title"] = True
    app.state["engine"] = "phone"
    app.render()
    app.after(800, p2)


def p2():
    shot("117-r13-title-on.png")
    app.state["translate_title"] = False
    app.render()
    app.after(600, p3)


def p3():
    shot("118-r13-title-off.png")
    app.state["translate_title"] = True
    app.state["engine"] = "google"
    app.render()
    app.after(600, p4)


def p4():
    shot("119-r13-title-google.png")
    os._exit(0)


app.after(700, p1)
app.mainloop()

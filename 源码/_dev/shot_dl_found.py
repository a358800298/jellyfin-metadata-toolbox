# -*- coding: utf-8 -*-
"""第 10 轮 1/5 · 真实状态取证：官方包已下载并通过 sha256 校验，部署器应直接「开始安装」。"""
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
from core import downloader  # noqa: E402

app = App()
app.geometry("1280x800+30+40")


def phase():
    app.state["page"] = "translate"
    app.open_deploy()
    d = app._deploy
    d.arch = "x64"
    d.dl_st = downloader.status()          # 真实清单（已填 sha256）
    print("清单可用 :", d.dl_st.get("ok"), "| 版本", d.dl_st.get("version"))
    print("已定位包 :", d.installer_path)
    print("sha256   :", (d.dl_st.get("entry") or {}).get("sha256", "")[:16], "…")
    d.modal.repaint()
    # 别的窗口可能压在上面（例如代理客户端），截图前把本程序提到最前
    try:
        app.lift()
        app.attributes("-topmost", True)
        app.focus_force()
        if d.modal is not None and d.modal.win is not None:
            d.modal.win.lift()
            d.modal.win.attributes("-topmost", True)
    except Exception:
        pass
    app.update_idletasks()
    app.update()
    try:
        sys.path.insert(0, os.path.join(ROOT, "_dev"))
        import kill_fw_dialog
        kill_fw_dialog.close_all()
        app.update()
    except Exception:
        pass
    x, y = app.winfo_rootx(), app.winfo_rooty()
    out = os.path.join(ROOT, "preview", "90-pc-dl-found.png")
    ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height())).save(out)
    print("saved", out, flush=True)
    os._exit(0)


app.after(3000, phase)
app.mainloop()

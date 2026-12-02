"""开发用截图回归脚本 —— 不属于交付物，不参与打包。

用法：python _dev/shot.py
产出：preview/*.png（14 张）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ctypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from PIL import ImageGrab
from app_v05 import App

app = App()
app.geometry("1280x800+30+40")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "preview")

def grab(name):
    app.update_idletasks(); app.update()
    app.after(60, lambda: _save(name))

def _save(name):
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    img.save(os.path.join(OUT, name))
    info = ""
    d = getattr(app, "_deploy", None)
    if d and d.modal and d.modal.win:
        try:
            info = " | dlg %s" % d.modal.win.geometry()
        except Exception as e:
            info = " | err %s" % e
    print("saved", name, img.size, info, flush=True)

def steps():
    yield ("10-app-common.png", None)
    yield ("11-app-translate.png", lambda: app.state.update(page="translate") or app.render())
    yield ("12-app-translate-sel.png", lambda: (app.state["selected"]["translate"].add("DVAJ-702"), app.render()))
    yield ("12b-app-translate-half.png", lambda: (app.state["selected"]["translate"].add("SSIS-001"), app.render()))
    yield ("13-app-cover.png", lambda: (app.state["selected"]["translate"].clear(), app.state.update(page="cover"), app.render()))
    yield ("14-app-settings.png", lambda: (app.state.update(page="translate", engine="pc"), app.render(), app.open_settings()))
    # 部署器 15~20 已由第 8 轮的 _dev/shot8.py / shot8b.py 接管（旧桩态截图作废）
    yield ("21-list-modal.png", lambda: (app._close_top(), app.open_list_modal()))
    yield ("22-clean-modal.png", lambda: (app._close_top(), app.open_clean_modal()))


def run():
    seq = list(steps())
    def step(i=0):
        if i >= len(seq):
            app.destroy(); print("done"); return
        name, fn = seq[i]
        if fn:
            fn()
        app.after(700, lambda: (grab(name), app.after(700, lambda: step(i + 1))))
    step()

app.after(800, run)
app.mainloop()

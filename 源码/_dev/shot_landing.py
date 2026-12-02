"""第 8 轮收尾 · 证据截图（不属于交付物）。

隔离 LOCALAPPDATA，造一份 translate_mode=google 的配置，启动后截图：
应看到「手机离线」被选中、无任何弹窗/遮罩。

用法：python _dev/shot_landing.py
产出：preview/64-google-landing.png
"""
import ctypes
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="jf-shot-")
os.environ["LOCALAPPDATA"] = TMP
os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"   # 批三：截图不被首次向导挡
sys.path.insert(0, ROOT)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from PIL import ImageGrab                      # noqa: E402
from core import probe                         # noqa: E402

CFG = str(probe.USER_SETTINGS)
os.makedirs(os.path.dirname(CFG), exist_ok=True)
with open(CFG, "w", encoding="utf-8") as f:
    json.dump({"translate_mode": "google",
               "translate_provider": "google",
               "jellyfin_url": "http://192.168.0.100:8096"}, f, ensure_ascii=False, indent=2)

from app_v05 import App                        # noqa: E402

OUT = os.path.join(ROOT, "preview")
app = App()
app.geometry("1280x800+30+40")


def shot():
    app.state["page"] = "translate"
    app.render()
    app.update_idletasks()
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(os.path.join(OUT, "64-google-landing.png"))
    print("saved 64-google-landing.png", flush=True)
    print("engine =", app.state["engine"], flush=True)
    print("toplevel =", len([c for c in app.winfo_children() if c.winfo_class() == "Toplevel"]),
          flush=True)
    with open(CFG, encoding="utf-8") as f:
        print("disk =", json.load(f), flush=True)
    try:
        app._on_close()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)


app.after(2200, shot)
app.mainloop()

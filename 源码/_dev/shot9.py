"""开发用截图回归（第 8 轮 6–10 段）—— 不属于交付物，不参与打包。

用法：python _dev/shot9.py
产出：preview/5x-*.png
"""
import os
import shutil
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
from core import checkpoint, modes, probe
from core import translate as TR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "preview")
PC_CKPT = str(checkpoint.local_path(modes.MODE_PC))
BAK = PC_CKPT + ".shotbak"

app = App()
app.geometry("1280x800+30+40")


def grab(name):
    app.update_idletasks(); app.update()
    app.after(80, lambda: _save(name))


def _save(name):
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(os.path.join(OUT, name))
    print("saved", name, flush=True)


def close_modal():
    for w in app.winfo_children():
        if hasattr(w, "destroy") and w.winfo_class() == "Toplevel":
            try:
                w.destroy()
            except Exception:
                pass


def step_consent_ok():
    """模拟点「我已知晓，继续」：关掉弹窗 → 置 google_ok → 切到谷歌。"""
    m = getattr(app, "_consent", None)
    if m:
        m.close()
    app._google_ok = True
    app.state.update(page="translate")
    app._set_engine("google", force=True)


def step_proxy_off():
    app.lamp["proxy"] = [probe.STATE_OFF, "127.0.0.1:7897 · 未启动（截图造态）"]
    app.render()


def step_proxy_on():
    app.lamp["proxy"] = [probe.STATE_OK, "127.0.0.1:7897 · 已监听"]
    app.render()


def step_pc_empty():
    """把 PC 断点挪走，制造「PC 侧无断点 + 手机 34 条」的触发条件。"""
    if os.path.exists(BAK):
        os.remove(BAK)
    if os.path.exists(PC_CKPT):
        shutil.move(PC_CKPT, BAK)
    app._refresh_ckpt()
    app._maybe_import(modes.MODE_PC)


def step_import_yes():
    # 找到当前的 ImportPrompt 并点「导入」
    for w in app.winfo_children():
        if w.winfo_class() == "Toplevel":
            try:
                w.destroy()
            except Exception:
                pass
    res = checkpoint.import_to_pc(app.settings, modes.MODE_PC, expect_count=34)
    print("  import ->", res, flush=True)
    app._refresh_ckpt()
    app._notice("断点导入", [res["msg"],
                          "offline-pc 与 offline-nas 共用这份断点，切换不会重翻。"])


def step_close_note():
    close_modal()


def step_job_running():
    app.state["job"] = dict(running=True, done=3, total=6, ok=2, failed=1,
                            last_no="SSIS-001", last_log="[3/6] SSIS-001 原文 210 字 ...",
                            job=None, kind=TR.KIND_APPLY)
    app.state["busy"] = True
    app.render()


def step_job_done():
    app.state["job"] = {}
    app.state["busy"] = False
    app.render()


def step_select_two():
    app.state["selected"]["translate"] = {"DVAJ-702", "SSIS-001"}
    app.render()


def step_mark_one():
    app.mark_translated("DVAJ-702")


def step_mark_two():
    app.mark_translated("SSIS-001")


def steps():
    yield ("50-google-consent.png", None, 900)
    yield ("51-google-gate.png", lambda: (step_consent_ok(), app.after(300, step_proxy_off)), 900)
    yield ("52-google-ok.png", step_proxy_on, 500)
    yield ("53-import-prompt.png",
           lambda: (step_close_note(), app.state.update(page="translate", engine="pc"),
                    app.render(), step_pc_empty()), 3000)
    yield ("54-import-done.png", step_import_yes, 900)
    yield ("55-translate-pc.png", step_close_note, 700)
    yield ("56-job-running.png", step_job_running, 600)
    yield ("57-job-done.png", step_job_done, 500)
    yield ("58-selected.png", step_select_two, 500)
    yield ("59-badge-1.png", step_mark_one, 500)
    yield ("60-badge-2.png", step_mark_two, 500)


def run():
    seq = list(steps())

    def step(i=0):
        if i >= len(seq):
            if os.path.exists(BAK) and not os.path.exists(PC_CKPT):
                shutil.move(BAK, PC_CKPT)
            app._on_close()
            print("done")
            return
        name, fn, wait = seq[i]
        try:
            if fn:
                fn()
        except Exception as e:
            print("  step error", name, repr(e), flush=True)
        app.after(wait, lambda: (grab(name), app.after(400, lambda: step(i + 1))))
    step()


app.after(1500, run)
app.mainloop()

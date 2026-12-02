"""第 9 轮公共页接线 · 截图与状态回归（开发用，不进交付）。

按真实环境跑：启动 → 自检 → 扫描 → 启动后端 → 清理确认窗。
截图存 preview/70~74。

用法：python _dev/shot_seg9.py
"""
import ctypes
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from PIL import ImageGrab                        # noqa: E402
from app_v05 import App                          # noqa: E402
from core import backend as BE                   # noqa: E402
from core import cleanup                         # noqa: E402

OUT = os.path.join(ROOT, "preview")
app = App()
app.geometry("1280x800+30+40")
RESULT = {}


def grab(name):
    # 首次拉起后端会弹系统防火墙提示，先关掉再截图
    try:
        sys.path.insert(0, os.path.join(ROOT, "_dev"))
        import kill_fw_dialog
        kill_fw_dialog.close_all()
        app.update()
    except Exception:
        pass
    app.update_idletasks()
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(os.path.join(OUT, name))
    print("  saved", name, flush=True)


def wait(ms, fn):
    app.after(ms, fn)


def step1():
    print("[1] 自检结果：", flush=True)
    res = app.state.get("selftest") or {}
    print("   summary =", res.get("summary"), res.get("summary_cn"),
          "| can_start =", res.get("can_start"), flush=True)
    for it in res.get("items", []):
        print("   %-8s %-4s %s" % (it["key"], it["state"], it["detail"]), flush=True)
    RESULT["selftest"] = bool(res) and app.state["common"]["selfcheck"] != "idle"
    RESULT["not_cascade"] = all(it["state"] in ("ok", "warn", "off", "idle")
                                for it in res.get("items", []))
    grab("70-common-selfcheck.png")
    # 演示态：只改界面引擎，不写盘（避免动用户配置）
    app.state["engine"] = "google"
    app.render()
    wait(400, step2)


def step2():
    print("[2] 开始扫描（谷歌引擎，仅界面态）", flush=True)
    app._start_scan()
    wait(6000, step3)


def step3():
    res = app.state.get("scan") or {}
    print("   scan:", {k: res.get(k) for k in
                       ("ok", "total", "kana", "done", "todo", "new", "empty_overview")},
          flush=True)
    rows = app.state["rows"]["translate"]
    print("   行数 =", len(rows), "| 首行字段 =", sorted(rows[0].keys()) if rows else "-",
          flush=True)
    RESULT["scan_counts"] = (res.get("total") == 101 and res.get("kana") == 6)
    RESULT["rows_replaced"] = len(rows) == res.get("todo")
    RESULT["rows_have_id"] = all(r.get("id") for r in rows)
    grab("71-common-scanned.png")
    app.state["page"] = "translate"
    app.render()
    wait(400, step4)


def step4():
    grab("72-translate-real-rows.png")
    app.state["page"] = "common"
    app.render()
    wait(300, step5)


def step5():
    print("[3] 启动后端", flush=True)
    app._toggle_backend()
    wait(9000, step6)


def step6():
    st = app.state.get("common", {}).get("backend")
    b = app.state.get("backend") or {}
    print("   backend state =", st, "| pid =", b.get("pid"), "| own =", b.get("own"),
          "| ready =", BE.is_ready(app.settings), flush=True)
    RESULT["backend_started"] = (st == "ok") and BE.is_ready(app.settings)
    grab("73-common-backend.png")
    print("[4] 停止后端（只停自己的 PID）", flush=True)
    app._toggle_backend()
    wait(4000, step7)


def step7():
    print("   after stop ready =", BE.is_ready(app.settings),
          "| own =", BE.own_pids(), flush=True)
    RESULT["backend_stopped"] = not BE.is_ready(app.settings) and not BE.own_pids()
    print("[5] 清理确认窗", flush=True)
    app.open_clean_modal()
    wait(900, step8)


def step8():
    grab("74-clean-confirm.png")
    m = getattr(app, "_clean", None)
    plan = cleanup.plan()
    RESULT["clean_guard"] = all("overview_done" not in (i.get("path") or "")
                                for t in plan["tiers"] for i in t["items"] if not i.get("skip"))
    print("   清理计划项数 =", plan["count"], "| 断点未入选 =", RESULT["clean_guard"], flush=True)
    # 关掉弹窗，不做实际清理（避免动真实数据）
    for w in app.winfo_children():
        if w.winfo_class() == "Toplevel":
            try:
                w.destroy()
            except Exception:
                pass
    wait(600, done)


def done():
    print("\n结果：", json.dumps(RESULT, ensure_ascii=False), flush=True)
    print("PASS %d / %d" % (sum(1 for v in RESULT.values() if v), len(RESULT)), flush=True)
    try:
        app._on_close()
    except Exception:
        pass
    sys.stdout.flush()
    os._exit(0 if all(RESULT.values()) else 1)


app.after(6000, step1)
app.mainloop()

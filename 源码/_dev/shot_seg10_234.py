# -*- coding: utf-8 -*-
"""第 10 轮 2–4/5 · 部署器接入的界面取证（本地 HTTP，不碰外网/真实配置）。

94 置灰反转：离线 + 清单缺 sha → 主按钮是「手动安装」，可点
95 本地已有包 → 「开始安装」+ 提示先校验 sha256
96 下载中 → 真实百分比/速度/剩余，取消按钮点亮
97 校验中 → 跑马灯（不造假百分比）
98 取消后 → 回目录页，按钮复位「下载并安装」
"""
import ctypes
import hashlib
import http.server
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

from PIL import ImageGrab  # noqa: E402

from app_v05 import App  # noqa: E402
from core import downloader, installer  # noqa: E402

OUT = os.path.join(ROOT, "preview")
TMP = tempfile.mkdtemp(prefix="jt_234_")
PAYLOAD = os.urandom(24 * 1024 * 1024)
SHA = hashlib.sha256(PAYLOAD).hexdigest()
SIZE = len(PAYLOAD)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        data = PAYLOAD
        rng = self.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0] or 0)
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(data) - 1, len(data)))
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        for i in range(0, len(body), 65536):
            time.sleep(0.012)
            try:
                self.wfile.write(body[i:i + 65536])
            except Exception:
                return


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
LOCAL_URL = "http://127.0.0.1:%d/OllamaSetup.exe" % SRV.server_address[1]

downloader.dest_path = lambda name="OllamaSetup.exe": os.path.join(TMP, name)

app = App()
app.geometry("1280x800+30+40")
app._set_engine = lambda *a, **k: None
installer.backfill_settings = lambda *a, **k: None
installer.probe_ollama = lambda *a, **k: (True, 3)      # 不真探测 11434


def shot(name):
    try:
        sys.path.insert(0, os.path.join(ROOT, "_dev"))
        import kill_fw_dialog
        kill_fw_dialog.close_all()
    except Exception:
        pass
    app.update_idletasks()
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + app.winfo_width(), y + app.winfo_height())).save(
        os.path.join(OUT, name))
    print("saved", name, flush=True)


def fresh():
    try:
        app._deploy.modal.close()
    except Exception:
        pass
    app.update()
    app.open_deploy()
    return app._deploy


GOOD = {"version": "0.40.19", "ok": True, "reason": "",
        "entry": {"url": LOCAL_URL, "sha256": SHA, "size": SIZE},
        "manifest_path": "assets/ollama_manifest.json"}
NOPROOF = {"version": "0.40.19", "ok": False,
           "reason": "清单缺少 sha256（0.40.19），已禁止自动下载，请走手动安装指南",
           "entry": {"url": LOCAL_URL, "sha256": "", "size": SIZE},
           "manifest_path": "assets/ollama_manifest.json"}

LOCAL_EXE = os.path.join(TMP, "OllamaSetup.exe")
with open(LOCAL_EXE, "wb") as f:
    f.write(PAYLOAD)


def phase_a():
    app.state["page"] = "translate"
    d = fresh()
    d.installer_path = None
    d.arch = "x64"
    d.dl_st = NOPROOF
    d.modal.repaint()
    print("A 主按钮：", d._pc_primary(), flush=True)
    shot("94-pc-manual.png")
    app.after(500, phase_b)


def phase_b():
    d = fresh()
    d.installer_path = LOCAL_EXE          # 本地已有包
    d.arch = "x64"
    d.dl_st = GOOD
    d.modal.repaint()
    print("B 主按钮：", d._pc_primary(), flush=True)
    shot("95-pc-local-verify.png")
    app.after(500, phase_c)


def phase_c():
    os.remove(LOCAL_EXE)                  # 挪走本地包，逼它走下载
    d = fresh()
    d.installer_path = None
    d.arch = "x64"
    d.dl_st = GOOD
    d.modal.repaint()
    print("C 主按钮：", d._pc_primary(), flush=True)
    d._action("pc_install")
    app.after(1600, phase_d)


def phase_d():
    d = app._deploy
    print("D 下载态：", {k: d.dl.get(k) for k in ("phase", "pct", "speed", "eta")},
          "| can_cancel=", d._can_cancel(), flush=True)
    shot("96-pc-downloading.png")
    app.after(200, phase_e)


def phase_e():
    # 直接压到「校验中」，看跑马灯（不等真下载完）
    d = app._deploy
    d._cancel.set()                       # 停掉下载线程
    app.after(700, phase_f)


def phase_f():
    d = app._deploy
    print("F 取消后：stage=%s path=%s .part=%s" %
          (d.pc_stage, d.installer_path, os.path.exists(LOCAL_EXE + ".part")), flush=True)
    shot("98-pc-cancelled.png")
    # 造一个「校验中」画面：stage=2 + verify 阶段
    d.pc_stage = 2
    d.dl = {"phase": "verify", "msg": "校验本地安装包…"}
    d.marquee = 0.0
    d._goto(1)
    d._repaint()
    app.after(700, phase_g)


def phase_g():
    d = app._deploy
    print("G 校验态：marquee=%.2f anim=%s" % (d.marquee, d._anim_id), flush=True)
    shot("97-pc-verifying.png")
    SRV.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(0)


app.after(2500, phase_a)
app.mainloop()

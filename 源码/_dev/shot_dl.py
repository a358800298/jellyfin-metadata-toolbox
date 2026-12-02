# -*- coding: utf-8 -*-
"""第 10 轮 1/5 · 部署器接真下载的三个界面取证（本地 HTTP 服务，不碰外网/真实配置）。

A 现状（清单 sha 为空）→ 自动下载禁用、开始安装置灰
B 清单可用 → 「下载并安装」可点
C 下载中进度（真实百分比/速度/剩余）+ 端到端到完成页（安装与探活用桩替换）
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
TMP = tempfile.mkdtemp(prefix="jt_dl_")

PAYLOAD = os.urandom(24 * 1024 * 1024)
SHA = hashlib.sha256(PAYLOAD).hexdigest()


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
            time.sleep(0.006)
            try:
                self.wfile.write(body[i:i + 65536])
            except Exception:
                return


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
LOCAL_URL = "http://127.0.0.1:%d/OllamaSetup.exe" % SRV.server_address[1]

REAL_STATUS = downloader.status
REAL_DEST = downloader.dest_path
downloader.dest_path = lambda name="OllamaSetup.exe": os.path.join(TMP, name)

app = App()
app.geometry("1280x800+30+40")
app._set_engine = lambda *a, **k: None        # 不写真实配置
installer.backfill_settings = lambda *a, **k: None


def shot(name):
    # 系统级弹窗（防火墙入站询问）会盖住窗口，先关掉再拍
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


def phase_a():
    app.state["page"] = "translate"
    d = fresh()
    d.installer_path = None
    d.arch = "x64"
    d.dl_st = REAL_STATUS()                   # 真实清单：sha 为空
    print("A 清单可用？", d.dl_st.get("ok"), "|", d.dl_st.get("reason"), flush=True)
    d.modal.repaint()
    shot("90-pc-dl-disabled.png")
    app.after(300, phase_b)


def phase_b():
    d = fresh()
    d.installer_path = None
    d.arch = "x64"
    d.dl_st = {"version": "0.40.19", "ok": True, "reason": "",
               "entry": {"url": LOCAL_URL, "sha256": SHA, "size": len(PAYLOAD)},
               "manifest_path": "assets/ollama_manifest.json"}
    d.modal.repaint()
    print("B 清单可用？", d.dl_st.get("ok"), flush=True)
    shot("91-pc-dl-ready.png")
    d._action("pc_install")
    app.after(1200, phase_c)


def phase_c():
    d = app._deploy
    print("C 进度：", {k: d.dl.get(k) for k in ("phase", "pct", "speed", "eta", "msg")}, flush=True)
    shot("92-pc-dl-progress.png")
    # 下载完 → 安装与探活用桩，验证端到端能走到完成页
    installer.install_pc = lambda *a, **k: (True, "（桩）静默安装完成")
    installer.probe_ollama = lambda *a, **k: (True, 3)
    app.after(6000, phase_d)


def phase_d():
    d = app._deploy
    print("D 结果：screen=%s stage=%s path=%s" % (d.screen, d.pc_stage, d.installer_path),
          flush=True)
    print("  文件：", os.path.exists(os.path.join(TMP, "OllamaSetup.exe")),
          os.path.getsize(os.path.join(TMP, "OllamaSetup.exe"))
          if os.path.exists(os.path.join(TMP, "OllamaSetup.exe")) else -1, flush=True)
    shot("93-pc-dl-done.png")
    SRV.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(0)


app.after(3000, phase_a)
app.mainloop()

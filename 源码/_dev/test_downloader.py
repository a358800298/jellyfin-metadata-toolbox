# -*- coding: utf-8 -*-
"""第 10 轮 1/5 · 下载器 + sha256 校验自测（本地 HTTP 服务，不碰外网）。

覆盖：正常下载 / 断点续传 / 服务端不支持 Range / 0 字节守卫 / 大小不符 /
sha 不符 / 清单缺 sha 拒绝 / 非白名单拒绝 / 取消 / 进度单调。
"""
import hashlib
import http.server
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import checksum, downloader  # noqa: E402

R = {}


def add(k, ok, proof=""):
    R[k] = (bool(ok), proof)


# ---------------------------------------------------------------- 本地服务

class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        data = self.server.payload
        rng = self.headers.get("Range")
        code, body = 200, data
        if rng and self.server.support_range:
            try:
                start = int(rng.split("=")[1].split("-")[0])
            except Exception:
                start = 0
            body = data[start:]
            code = 206
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d"
                             % (start, max(len(data) - 1, 0), len(data)))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
        else:
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
        step = 65536
        for i in range(0, len(body), step):
            if self.server.slow:
                time.sleep(0.004)
            try:
                self.wfile.write(body[i:i + step])
            except Exception:
                return


def serve(payload, support_range=True, slow=False):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.payload = payload
    srv.support_range = support_range
    srv.slow = slow
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/OllamaSetup.exe" % srv.server_address[1]


TMP = tempfile.mkdtemp(prefix="jf-dl-")
PAYLOAD = os.urandom(3 * 1024 * 1024 + 12345)
SHA = hashlib.sha256(PAYLOAD).hexdigest()
SIZE = len(PAYLOAD)

# ---------------------------------------------------------------- T1 正常
srv, url = serve(PAYLOAD)
dest = os.path.join(TMP, "a", "OllamaSetup.exe")
prog = []
job = downloader.DownloadJob(url, dest, SIZE, SHA, on_progress=prog.append)
job.start()
job.join(120)
r = job.result or {}
add("T1 正常下载", r.get("ok") and r.get("size") == SIZE and r.get("sha256") == SHA
    and os.path.exists(dest) and not os.path.exists(dest + ".part"),
    "%s / %d 字节" % (r.get("msg", "")[:40], r.get("size") or 0))
add("T1b 进度单调且有速度/ETA",
    bool(prog) and all(prog[i]["got"] <= prog[i + 1]["got"] for i in range(len(prog) - 1) if
                       prog[i].get("phase") == "download" and prog[i + 1].get("phase") == "download")
    and any(p.get("speed") for p in prog) and any(p.get("phase") == "verify" for p in prog),
    "%d 次回调" % len(prog))

# ---------------------------------------------------------------- T2 断点续传
dest2 = os.path.join(TMP, "b", "OllamaSetup.exe")
os.makedirs(os.path.dirname(dest2), exist_ok=True)
with open(dest2 + ".part", "wb") as f:
    f.write(PAYLOAD[:1024 * 1024])
job2 = downloader.DownloadJob(url, dest2, SIZE, SHA)
job2.start()
job2.join(120)
r2 = job2.result or {}
add("T2 断点续传（Range 206）", r2.get("ok") and r2.get("resumed")
    and hashlib.sha256(open(dest2, "rb").read()).hexdigest() == SHA,
    "resumed=%s" % r2.get("resumed"))

# ---------------------------------------------------------------- T3 服务端不支持 Range
dest3 = os.path.join(TMP, "c", "OllamaSetup.exe")
os.makedirs(os.path.dirname(dest3), exist_ok=True)
with open(dest3 + ".part", "wb") as f:
    f.write(b"\0" * 1024)
srv_nr, url_nr = serve(PAYLOAD, support_range=False)
job3 = downloader.DownloadJob(url_nr, dest3, SIZE, SHA)
job3.start()
job3.join(120)
r3 = job3.result or {}
add("T3 不支持 Range 时从头重下", r3.get("ok") and not r3.get("resumed")
    and hashlib.sha256(open(dest3, "rb").read()).hexdigest() == SHA,
    "resumed=%s" % r3.get("resumed"))

# ---------------------------------------------------------------- T4 0 字节守卫
srv0, url0 = serve(b"")
dest4 = os.path.join(TMP, "d", "OllamaSetup.exe")
job4 = downloader.DownloadJob(url0, dest4, 100, SHA)
job4.start()
job4.join(60)
r4 = job4.result or {}
add("T4 0 字节守卫", (not r4.get("ok")) and "0 字节" in (r4.get("msg") or "")
    and not os.path.exists(dest4), r4.get("msg", "")[:40])

# ---------------------------------------------------------------- T5 大小不符
srv1, url1 = serve(PAYLOAD)
dest5 = os.path.join(TMP, "e", "OllamaSetup.exe")
job5 = downloader.DownloadJob(url1, dest5, SIZE + 1, SHA)
job5.start()
job5.join(60)
r5 = job5.result or {}
add("T5 大小不符 → 删目标", (not r5.get("ok")) and "大小不符" in (r5.get("msg") or "")
    and not os.path.exists(dest5) and not os.path.exists(dest5 + ".part"),
    r5.get("msg", "")[:44])

# ---------------------------------------------------------------- T6 sha 不符
dest6 = os.path.join(TMP, "f", "OllamaSetup.exe")
job6 = downloader.DownloadJob(url1, dest6, SIZE, "0" * 64)
job6.start()
job6.join(60)
r6 = job6.result or {}
add("T6 sha256 不符 → 删目标", (not r6.get("ok")) and "sha256 不符" in (r6.get("msg") or "")
    and not os.path.exists(dest6), r6.get("msg", "")[:44])

# ---------------------------------------------------------------- T7 清单闸门
ok7, why7 = downloader.check_entry("0.40.19", {
    "url": "https://github.com/ollama/ollama/releases/download/v0.40.19/OllamaSetup.exe",
    "sha256": "", "size": 1953925384})
add("T7 清单缺 sha → 拒绝", (not ok7) and "sha256" in why7, why7[:36])

ok8, why8 = downloader.check_entry("x", {
    "url": "https://evil.example.com/OllamaSetup.exe", "sha256": "a" * 64, "size": 1})
add("T8 非白名单源 → 拒绝", (not ok8) and "官方" in why8, why8[:36])

ok9, why9 = downloader.check_entry("x", {
    "url": "https://github.com/ollama/ollama/releases/download/v1/setup.exe",
    "sha256": "a" * 64, "size": 1})
add("T9 非 OllamaSetup.exe → 拒绝", (not ok9) and "只允许" in why9, why9[:36])

ok10, _ = downloader.check_entry("x", {
    "url": "https://github.com/ollama/ollama/releases/download/v1/OllamaSetup.exe",
    "sha256": "A" * 64, "size": 123})
add("T10 合法条目 → 放行（sha 大写也认）", ok10)

# ---------------------------------------------------------------- T11 取消
srv_slow, url_slow = serve(PAYLOAD, slow=True)
dest11 = os.path.join(TMP, "g", "OllamaSetup.exe")
stop = threading.Event()
job11 = downloader.DownloadJob(url_slow, dest11, SIZE, SHA, should_stop=stop.is_set)
job11.start()
for _ in range(200):
    time.sleep(0.02)
    if os.path.exists(dest11 + ".part") and os.path.getsize(dest11 + ".part") > 100000:
        break
stop.set()
job11.join(60)
r11 = job11.result or {}
add("T11 取消下载 → 删 .part", (not r11.get("ok")) and "取消" in (r11.get("msg") or "")
    and not os.path.exists(dest11 + ".part"), r11.get("msg", "")[:30])

# ---------------------------------------------------------------- T12 清单文件
mpath = os.path.join(TMP, "manifest.json")
with io.open(mpath, "w", encoding="utf-8") as f:
    json.dump({"default": "9.9.9", "versions": {"9.9.9": {
        "url": "https://ollama.com/download/OllamaSetup.exe", "sha256": "b" * 64,
        "size": 10}}}, f)
m = downloader.load_manifest(mpath)
ver, ent = downloader.select(None, m)
add("T12 清单读取 / 选版本", ver == "9.9.9" and ent.get("size") == 10,
    "%s / %s" % (ver, ent.get("url", "")[-20:]))

# ---------------------------------------------------------------- T13 校验器
good = checksum.verify_file(dest, SHA, SIZE)
bad = checksum.verify_file(dest, "f" * 64, SIZE)
add("T13 校验器正/负例", good["ok"] and (not bad["ok"]) and "不符" in bad["reason"],
    good["reason"][:30])

srv.shutdown(); srv_nr.shutdown(); srv0.shutdown(); srv1.shutdown(); srv_slow.shutdown()
shutil.rmtree(TMP, ignore_errors=True)

print()
for k, (ok, proof) in R.items():
    print("%-34s %s  %s" % (k, "PASS" if ok else "FAIL", proof))
bad_n = sum(1 for ok, _ in R.values() if not ok)
print("\n合计：%d / %d PASS" % (len(R) - bad_n, len(R)))
sys.stdout.flush()
sys.exit(0 if bad_n == 0 else 1)

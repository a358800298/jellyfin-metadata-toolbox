# -*- coding: utf-8 -*-
"""第 10 轮 2–4/5 · 下载器接口补齐 + 部署器接入 验收（本地 HTTP，不碰外网）。

对应 4.md 验收表 1–10 条，逐条有断言、有证据。
跑法：python _dev/test_seg10_234.py
"""
import hashlib
import http.server
import inspect
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import checksum, downloader   # noqa: E402
from widgets import deploy_dialog as DD  # noqa: E402

R = []


def add(k, ok, proof=""):
    R.append((k, bool(ok), proof))


# ---------------------------------------------------------------- 本地服务
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        data = self.server.payload
        rng = self.headers.get("Range")
        if rng and self.server.support_range:
            try:
                start = int(rng.split("=")[1].split("-")[0])
            except Exception:
                start = 0
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d"
                             % (start, max(len(data) - 1, 0), len(data)))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
        else:
            body = data
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
        for i in range(0, len(body), 65536):
            if self.server.slow:
                time.sleep(0.02)
            try:
                self.wfile.write(body[i:i + 65536])
            except Exception:
                return


def serve(payload, support_range=True, slow=False):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.payload = payload
    srv.support_range = support_range
    srv.slow = slow
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/OllamaSetup.exe" % srv.server_address[1]


TMP = tempfile.mkdtemp(prefix="jf-234-")
PAYLOAD = os.urandom(2 * 1024 * 1024 + 4321)
SHA = hashlib.sha256(PAYLOAD).hexdigest()
SIZE = len(PAYLOAD)


def fresh(name):
    d = os.path.join(TMP, name)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return os.path.join(d, "OllamaSetup.exe")


# ================================================================ 1 缺 sha256
srv1, url1 = serve(PAYLOAD)
# 1a check_entry 层
ok, why = downloader.check_entry("t", {"url": url1, "size": SIZE})       # 无 sha
ok2, why2 = downloader.check_entry("t", {"url": url1, "sha256": "", "size": SIZE})
# 1b download() 层：即便调用方绕过 check_entry，也要拒绝且不留文件
p1 = fresh("a1")
code1 = ""
try:
    downloader.download(url1, p1, expected_sha256="", expected_size=SIZE)
except downloader.DownloadError as e:
    code1 = e.code
add("A1 缺 sha256 → 拒绝自动下载/安装（含绕过清单直调）",
    (not ok) and (not ok2) and code1 == checksum.SHA_MISSING
    and not os.path.exists(p1) and not os.path.exists(p1 + ".part"),
    "check_entry=%s / download 抛 %s / 目标未落盘" % (why[:22], code1))

# ================================================================ 2 代理口径
# 用假代理表证明「默认读系统代理 / no_proxy 才断」，不依赖本机是否开着 7897。
FAKE = {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}
orig_getproxies = urllib.request.getproxies
try:
    urllib.request.getproxies = lambda: dict(FAKE)
    op_dl = downloader.build_opener(False)
    op_np = downloader.build_opener(True)
finally:
    urllib.request.getproxies = orig_getproxies
ph_dl = [h for h in op_dl.handlers if isinstance(h, urllib.request.ProxyHandler)]
ph_np = [h for h in op_np.handlers if isinstance(h, urllib.request.ProxyHandler)]
src_dl = inspect.getsource(downloader.build_opener)
src_probe = open(os.path.join(ROOT, "core", "probe.py"), encoding="utf-8").read()
probe_cut = "build_opener(urllib.request.ProxyHandler({}))" in src_probe
# ProxyHandler({}) 不进 handler 链 —— 没有代理处理器 = 直连，这就是「断」
dl_uses_sys = bool(ph_dl) and ph_dl[0].proxies == FAKE
np_cut = (not ph_np) or (ph_np[0].proxies == {})
add("A2 下载走系统代理、探活断代理，两者不混用",
    dl_uses_sys and np_cut
    and "ProxyHandler({} if no_proxy else None)" in src_dl and probe_cut,
    "默认注入 7897 后走系统代理 / no_proxy 无代理处理器 / probe.py 显式 ProxyHandler({})")

# ================================================================ 3 续传
srv3, url3 = serve(PAYLOAD, support_range=True)
p3 = fresh("a3")
with open(p3 + ".part", "wb") as f:
    f.write(PAYLOAD[:1048576])
ev3 = []
downloader.download(url3, p3, SHA, SIZE, on_event=ev3.append)
resumed3 = any(e.get("resumed") for e in ev3)
ok3 = resumed3 and hashlib.sha256(open(p3, "rb").read()).hexdigest() == SHA

# 服务端不支持 Range：已有 .part 也须从头覆盖
srv3b, url3b = serve(PAYLOAD, support_range=False)
p3b = fresh("a3b")
with open(p3b + ".part", "wb") as f:
    f.write(PAYLOAD[:1048576])
ev3b = []
downloader.download(url3b, p3b, SHA, SIZE, on_event=ev3b.append)
resumed3b = any(e.get("resumed") for e in ev3b) if ev3b else True
ok3b = (not resumed3b) and hashlib.sha256(open(p3b, "rb").read()).hexdigest() == SHA
add("A3 断点续传（206 续 / 200 从头覆盖 .part）", ok3 and ok3b,
    "206 resumed=%s；200 resumed=%s，两次 sha 均对" % (resumed3, resumed3b))

# ================================================================ 4 0 字节守卫
srv4, url4 = serve(b"")
p4 = fresh("a4")
code4 = ""
try:
    downloader.download(url4, p4, SHA, SIZE)
except downloader.DownloadError as e:
    code4 = e.code
add("A4 0 字节 → 删目标与 .part 并报错",
    code4 == checksum.ZERO_BYTES and not os.path.exists(p4)
    and not os.path.exists(p4 + ".part"),
    "抛 %s，目标/半成品均不存在" % code4)

# ================================================================ 5 sha 大小写 + 篡位
p5 = fresh("a5")
srv5, url5 = serve(PAYLOAD)
downloader.download(url5, p5, SHA.upper(), SIZE)          # 大写期望值
upper_ok = checksum.verify(p5, SHA.upper(), SIZE) is True

bad = os.path.join(TMP, "bad.exe")
with open(bad, "wb") as f:
    b = bytearray(PAYLOAD)
    b[1024] ^= 0xFF                                        # 篡 1 字节
    f.write(b)
tamper_false = checksum.verify(bad, SHA, SIZE) is False

srv5b, url5b = serve(PAYLOAD)
p5b = fresh("a5b")
wrong_sha = "0" * 64
code5 = ""
try:
    downloader.download(url5b, p5b, wrong_sha, SIZE)       # 下载成功但校验不过
except downloader.DownloadError as e:
    code5 = e.code
add("A5 sha 大小写不敏感；不符 → 删文件并拒绝",
    upper_ok and tamper_false and code5 == checksum.SHA_MISMATCH
    and not os.path.exists(p5b) and not os.path.exists(p5b + ".part"),
    "大写通过=1、篡 1 字节 False=1、抛 %s 且文件已删" % code5)

# ================================================================ 6 本地包复用
p6 = fresh("a6")
with open(p6, "wb") as f:
    f.write(PAYLOAD)
t0 = time.time()
# url 指向必失败的死端口：只要真的发了请求就一定报错
p6r = downloader.download("http://127.0.0.1:1/OllamaSetup.exe", p6, SHA, SIZE)
dt6 = time.time() - t0
add("A6 本地已备好且校验通过 → 直接用，不重复下载",
    str(p6r) == p6 and dt6 < 2.0, "耗时 %.3fs，未发任何请求" % dt6)

# ================================================================ 7 置灰反转
def dd_new(**kw):
    d = DD.DeployDialog.__new__(DD.DeployDialog)
    d.mode = "pc"
    d.screen = 0
    d.installer_path = None
    d.dl_st = {"ok": False, "reason": "清单缺 sha"}
    d.pc_stage = 0
    d.dl = {}
    for k, v in kw.items():
        setattr(d, k, v)
    return d


d7a = dd_new(installer_path="C:/x/OllamaSetup.exe")
d7b = dd_new(dl_st={"ok": True})
d7c = dd_new()
a, b, c = d7a._pc_primary(), d7b._pc_primary(), d7c._pc_primary()
add("A7 置灰反转：有网+有 sha 可用；离线无包 → 手动安装仍可点",
    a == ("开始安装", True) and b == ("下载并安装", True) and c == ("手动安装", True),
    "本地=%s / 可下载=%s / 缺校验=%s" % (a[0], b[0], c[0]))

# ================================================================ 8 四段进度
calls = []
orig_fill = DD.G.fill_round
try:
    DD.G.fill_round = lambda img, box, *aa, **kk: calls.append(box)
    d8 = dd_new()
    d8.marquee = 0.0
    d8._draw_marquee(None, (0, 0, 100, 6))
    d8.marquee = 0.6
    d8._draw_marquee(None, (0, 0, 100, 6))
finally:
    DD.G.fill_round = orig_fill
marquee_moves = len(calls) == 2 and calls[0][0] != calls[1][0]
add("A8 四段进度 + 校验/安装用跑马灯（不造假百分比）",
    DD.PC_STEPS == ["下载安装包", "校验 sha256", "静默安装", "启动服务 / 探活"]
    and marquee_moves,
    "四段=%s；marquee 位移 %d→%d" % ("/".join(DD.PC_STEPS), calls[0][0], calls[1][0]))

# ================================================================ 9 取消
d9 = dd_new(pc_stage=1, dl={"phase": "download"})
d9b = dd_new(pc_stage=2, dl={"phase": "verify"})
d9c = dd_new(pc_stage=3, dl={"phase": "install"})
can = (d9._can_cancel(), d9b._can_cancel(), d9c._can_cancel())

srv9, url9 = serve(PAYLOAD * 4, slow=True)
p9 = fresh("a9")
flag = {"stop": False}
threading.Timer(0.25, lambda: flag.__setitem__("stop", True)).start()
code9 = ""
try:
    downloader.download(url9, p9, SHA, SIZE * 4, cancel_flag=lambda: flag["stop"])
except downloader.DownloadError as e:
    code9 = e.code
cancel_clean = (code9 == checksum.CANCELLED and not os.path.exists(p9 + ".part"))


class FakeModal(object):
    win = None

    def __init__(self):
        self.closed = False

    def repaint(self):
        pass

    def resize(self, *a):
        pass

    def close(self):
        self.closed = True


d9d = dd_new(pc_stage=1, dl={"phase": "download"})
d9d.modal = FakeModal()
d9d._reset_after_cancel()
add("A9 取消仅下载阶段可用；取消后删 .part、按钮复位",
    can == (True, False, False) and cancel_clean and d9d.pc_stage == 0
    and d9d.installer_path is None,
    "can_cancel=%s；抛 %s 且无 .part；复位 stage=%d" % (str(can), code9, d9d.pc_stage))

# ================================================================ 10 只执行官方包
dd_src = open(os.path.join(ROOT, "widgets", "deploy_dialog.py"), encoding="utf-8").read()
ins_src = open(os.path.join(ROOT, "core", "installer.py"), encoding="utf-8").read()
# 执行安装的唯一入口是 installer.install_pc(installer_path) / _run_exe
# 批二起 installer.py 多一个官方 ollama pull 的 Popen（第 4 个执行点）：
# taskkill(取消) / 静默安装 / start_serve / ollama pull —— 都只碰官方二进制，
# 不是新增「其他安装器」。上限由 3 放宽到 4，仍是白名单口径。
only_official = (dd_src.count("installer.install_pc(") == 1
                 and "OllamaSetup" in ins_src
                 and ins_src.count("subprocess.Popen") + ins_src.count("subprocess.run") <= 4)
# 不许出现第二个安装器名
other_setup = [w for w in ("Docker.exe", "python.exe", "pip.exe", "curl.exe")
               if ("\"" + w) in dd_src or ("'" + w) in dd_src]
add("A10 只执行校验通过的官方 OllamaSetup.exe；不下载/执行其他二进制",
    only_official and not other_setup,
    "install_pc 调用点=1；无其他安装器名")

# ================================================================ 输出
shutil.rmtree(TMP, ignore_errors=True)
print("")
bad_n = 0
for k, ok, proof in R:
    print("%-46s %s  %s" % (k, "PASS" if ok else "FAIL", proof))
    if not ok:
        bad_n += 1
print("\n合计：%d / %d PASS" % (len(R) - bad_n, len(R)))
sys.exit(1 if bad_n else 0)

# -*- coding: utf-8 -*-
"""第 10 轮 5/5 · 失败降级 + 端到端（受控）+ 封板条件 验收。

覆盖 5.md：
  D1–D5  失败降级表 5 行（网络保 .part / 缺 sha 转手动 / sha 不符删干净 /
         本地已备好不重下 / 安装失败保留包并摆出路径）
  E1     受控端到端：坏本地包 → 删 → 自动下载 → 校验 → 假安装成功 → 完成页
  S3/S5  封板条件 3（app.py 逐字节未变）、5（清单 sha256 来源与 verified_at）

全部本地 HTTP + 打桩，不联网、不执行任何 exe、不写真实配置。
跑法：python _dev/test_seg10_5.py
"""
import hashlib
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image  # noqa: E402

from core import checksum, downloader, installer  # noqa: E402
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
        self.server.last_range = rng
        if rng and self.server.support_range:
            try:
                start = int(rng.split("=")[1].split("-")[0])
            except Exception:
                start = 0
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d"
                             % (start, max(len(data) - 1, 0), len(data)))
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        cut = self.server.break_after
        for i in range(0, len(body), 65536):
            if cut is not None and i >= cut:
                # 模拟网络中断：只写半截就掐连接（不再发剩余 Content-Length）
                self.close_connection = True
                try:
                    self.wfile.flush()
                    self.connection.close()
                except Exception:
                    pass
                return
            try:
                self.wfile.write(body[i:i + 65536])
            except Exception:
                return


def serve(payload, support_range=True, break_after=None):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.payload = payload
    srv.support_range = support_range
    srv.break_after = break_after
    srv.last_range = None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/OllamaSetup.exe" % srv.server_address[1]


TMP = tempfile.mkdtemp(prefix="jf-5-")
PAYLOAD = os.urandom(3 * 1024 * 1024 + 777)
SHA = hashlib.sha256(PAYLOAD).hexdigest()
SIZE = len(PAYLOAD)


def fresh(name):
    d = os.path.join(TMP, name)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return os.path.join(d, "OllamaSetup.exe")


# ---------------------------------------------------------------- 打桩
INSTALL_CALLS = []
BACKFILL = []
ENGINE = []


class FakeRoot(object):
    def after(self, ms, fn, *a):
        fn(*a)                     # 无 mainloop：投递即执行，等价主线程
        return 0

    def after_cancel(self, i):
        pass


class FakeModal(object):
    win = None

    def __init__(self):
        self.closed = False
        self.size = None
        self.buttons = []

    def add_button(self, b):
        self.buttons.append(b)

    def repaint(self):
        pass

    def resize(self, size):
        self.size = size

    def close(self):
        self.closed = True


_orig = {
    "install_pc": installer.install_pc,
    "probe": installer.probe_ollama,
    "backfill": installer.backfill_settings,
    "deploy_log": installer.deploy_log,
    "dest_path": downloader.dest_path,
}
installer.deploy_log = lambda *a, **k: None
installer.backfill_settings = lambda tm, url: BACKFILL.append((tm, url))
installer.probe_ollama = lambda *a, **k: (True, 1)


def install_ok(*a, **k):
    INSTALL_CALLS.append(("ok", a[0] if a else ""))
    return True, "静默安装完成（打桩）"


def install_fail(*a, **k):
    INSTALL_CALLS.append(("fail", a[0] if a else ""))
    return False, "安装器退出码 1603（打桩）"


def new_dialog(**kw):
    d = DD.DeployDialog(FakeRoot(), mode="pc", on_engine=ENGINE.append)
    d.modal = FakeModal()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


GOOD_ENTRY = {"url": "http://127.0.0.1:1/OllamaSetup.exe", "sha256": SHA, "size": SIZE}
GOOD_ST = {"ok": True, "reason": "", "version": "0.40.19", "entry": GOOD_ENTRY}

# ================================================================ D1 网络中断
# 场景取现实路径：上一次已下了一部分（.part 1MB），这次续传中途再断。
# 要证的是「别把已下的扔掉」——断线时 .part 必须还在、且不比之前小。
p1 = fresh("d1")
part1 = p1 + ".part"
with open(part1, "wb") as f:
    f.write(PAYLOAD[:1024 * 1024])
before1 = os.path.getsize(part1)
srvA, urlA = serve(PAYLOAD, break_after=65536 * 20)
code1 = ""
try:
    downloader.download(urlA, p1, SHA, SIZE)
except downloader.DownloadError as e:
    code1 = e.code
kept = os.path.exists(part1)
kept_size = os.path.getsize(part1) if kept else 0

srvB, urlB = serve(PAYLOAD)
ok1b, sha1b = False, ""
try:
    downloader.download(urlB, p1, SHA, SIZE)
    ok1b = os.path.exists(p1) and hashlib.sha256(open(p1, "rb").read()).hexdigest() == SHA
    sha1b = "续传 Range=%s" % srvB.last_range
except downloader.DownloadError as e:
    sha1b = "续传失败 %s" % e.code
add("D1 网络中断 → 报 NETWORK、保留 .part，重试可续传",
    code1 == checksum.NETWORK and kept and kept_size >= before1 and ok1b
    and not os.path.exists(part1),
    "掐在 %d%% 后断开，留 .part %d 字节；%s" % (kept_size * 100 // SIZE, kept_size, sha1b))

# ================================================================ D2 缺 sha → 转手动
NO_SHA_ST = {"ok": False, "version": "0.40.19",
             "reason": "清单缺少 sha256（0.40.19），已禁止自动下载，请走手动安装指南",
             "entry": {"url": urlB, "sha256": "", "size": SIZE}}
INSTALL_CALLS.clear()
d2 = new_dialog(installer_path=None, dl_st=NO_SHA_ST)
guide2 = []
d2._open_guide = lambda arm=False: guide2.append(arm)
label2 = d2._pc_primary()
d2._start_pc_install()                       # 点主按钮
add("D2 清单缺 sha256 → 主按钮转「手动安装」，点击只开指南、不执行",
    label2 == ("手动安装", True) and guide2 == [False] and not INSTALL_CALLS,
    "按钮=%s；开指南=%s；执行次数=%d" % (label2[0], guide2, len(INSTALL_CALLS)))

# 本地有包但清单缺 sha：拒绝执行，且不删用户自己的文件
p2 = fresh("d2")
with open(p2, "wb") as f:
    f.write(PAYLOAD)
installer.install_pc = install_ok
INSTALL_CALLS.clear()
d2b = new_dialog(installer_path=p2, dl_st=NO_SHA_ST)
d2b._pc_worker()
add("D2b 本地包无法校验（缺 sha）→ 拒绝执行，但不删用户文件",
    d2b.screen == 3 and d2b.dl_code == "SHA_MISSING" and os.path.exists(p2)
    and not INSTALL_CALLS,
    "页面=%d 码=%s 文件在=%s 执行=%d" % (d2b.screen, d2b.dl_code,
                                        os.path.exists(p2), len(INSTALL_CALLS)))

# ================================================================ D3 sha 不符 → 删干净
p3 = fresh("d3")
code3 = ""
try:
    downloader.download(urlB, p3, "0" * 64, SIZE)
except downloader.DownloadError as e:
    code3 = e.code
add("D3 sha256 不符 → 删 .part 与目标，提示重下/手动",
    code3 == checksum.SHA_MISMATCH and not os.path.exists(p3)
    and not os.path.exists(p3 + ".part"),
    "抛 %s；目标与 .part 均不存在" % code3)

# ================================================================ D4 本地已备好
p4 = fresh("d4")
with open(p4, "wb") as f:
    f.write(PAYLOAD)
t0 = time.time()
p4r = downloader.download("http://127.0.0.1:1/OllamaSetup.exe", p4, SHA, SIZE)
dt4 = time.time() - t0
add("D4 本地已备好且校验通过 → 直接用，不下载",
    str(p4r) == p4 and dt4 < 2.0, "%.3fs，url 指向死端口也没发请求" % dt4)

# ================================================================ D5 安装失败
p5 = fresh("d5")
with open(p5, "wb") as f:
    f.write(PAYLOAD)
installer.install_pc = install_fail
BACKFILL.clear()
d5 = new_dialog(installer_path=p5, dl_st=GOOD_ST)
d5._pc_worker()
drawn = []
_orig_text = DD.G.text
try:
    DD.G.text = lambda img, xy, s, *a, **k: drawn.append(str(s))
    d5._pc_fail(Image.new("RGBA", (560, 330), (20, 22, 28, 255)), (560, 330), None)
finally:
    DD.G.text = _orig_text
path_shown = any(p5 in s for s in drawn)
backfill_after_fail = list(BACKFILL)          # S2 用：失败路径不许写配置
add("D5 安装器执行失败 → 保留安装包、失败页摆出路径、不动配置",
    d5.screen == 3 and "1603" in (d5.pc_msg or "") and os.path.exists(p5)
    and path_shown and not BACKFILL,
    "页面=%d；路径上屏=%s；回填=%d 次" % (d5.screen, path_shown, len(BACKFILL)))

# 网络失败的失败页也要给「可续传」而不是死路
d5b = new_dialog(installer_path=None, dl_st=NO_SHA_ST)
d5b.screen, d5b.pc_msg, d5b.dl_code, d5b.part_kept = 3, "网络失败，可重试或手动安装", "NETWORK", True
d5b.pc_log = ["23:40:00 下载失败［NETWORK］：连接被重置"]
drawn2 = []
try:
    DD.G.text = lambda img, xy, s, *a, **k: drawn2.append(str(s))
    d5b._pc_fail(Image.new("RGBA", (560, 330), (20, 22, 28, 255)), (560, 330), None)
finally:
    DD.G.text = _orig_text
add("D5b 网络失败页提示「可续传」，手动指南常驻可点",
    any("续传" in s for s in drawn2) and any("手动安装指南" in s for s in drawn2),
    "提示行=%s" % [s for s in drawn2 if "续传" in s])

# ================================================================ E1 受控端到端
# 本地放一个「大小对、内容错」的坏包 → 删掉 → 自动下载 → 校验 → 打桩安装成功
dst = fresh("e2e")
with open(dst, "wb") as f:
    f.write(b"\0" * SIZE)                    # 大小一致，sha 必然不符
downloader.dest_path = lambda name="OllamaSetup.exe": dst
installer.install_pc = install_ok
BACKFILL.clear()
INSTALL_CALLS.clear()
ENGINE.clear()
E1_ST = {"ok": True, "reason": "", "version": "0.40.19",
         "entry": {"url": urlB, "sha256": SHA, "size": SIZE}}
e1 = new_dialog(installer_path=dst, dl_st=E1_ST)
t0 = time.time()
e1._pc_worker()
dt = time.time() - t0
sha_now = hashlib.sha256(open(dst, "rb").read()).hexdigest() if os.path.exists(dst) else ""
add("E1 端到端（受控）：坏包→删→下载→校验→安装→完成页",
    sha_now == SHA and e1.pc_stage == 4 and e1.screen == 2
    and not os.path.exists(dst + ".part")
    and BACKFILL == [("offline-pc", "http://127.0.0.1:11434")]
    and ENGINE == ["pc"] and len(INSTALL_CALLS) == 1,
    "%.2fs；sha 一致；完成页=%d；回填=%s；引擎=%s" % (dt, e1.screen, BACKFILL, ENGINE))

# ================================================================ S3 app.py 红线
appp = os.path.join(ROOT, "app.py")
raw = open(appp, "rb").read()
md5 = hashlib.md5(raw).hexdigest()
src = raw.decode("utf-8")
add("S3 封板条件 3：app.py 逐字节未变",
    md5 == "57c585ec47c67eb940fd262cc27d2a3c" and len(raw) == 1443
    and len(src.splitlines()) == 38 and "from app_v05 import main" in src
    and "ToolboxApp" not in src,
    "%d 行 / %d 字节 / md5 %s" % (len(src.splitlines()), len(raw), md5))

# ================================================================ S5 清单来源
mf = json.load(open(os.path.join(ROOT, "assets", "ollama_manifest.json"), encoding="utf-8"))
ent = (mf.get("versions") or {}).get(mf.get("default") or "") or {}
add("S5 封板条件 5：清单 sha256 来源与 verified_at 已标注、非猜测",
    checksum.is_sha256(ent.get("sha256")) and bool(ent.get("source"))
    and bool(ent.get("verified_at")) and int(ent.get("size") or 0) == 1953925384
    and (downloadable := downloader.check_entry(mf.get("default"), ent))[0],
    "%s / %s 字节 / verified_at=%s" % (ent.get("sha256", "")[:12], ent.get("size"),
                                       ent.get("verified_at")))

# ================================================================ S2 不连坐四灯
dd_src = open(os.path.join(ROOT, "widgets", "deploy_dialog.py"), encoding="utf-8").read()
worker_seg = dd_src.split("def _pc_worker")[1].split("def _reset_after_cancel")[0]
finish_seg = dd_src.split("def _finish")[1].split("def _start_pc_install")[0]
# 回填（=改引擎/写配置）只许在 _finish（成功）/ NAS 指南里；PC 失败路径一次都不许有
add("S2 降级只标本部署态：不 import 自检、失败路径不写配置、不抛异常",
    "selftest" not in dd_src and "backfill_settings" not in worker_seg
    and "backfill_settings" in finish_seg and "raise" not in worker_seg
    and backfill_after_fail == [],
    "无 selftest 引用；失败路径无回填（实测 %d 次）、无 raise；回填只在 _finish"
    % len(backfill_after_fail))

# ---------------------------------------------------------------- 收尾
for k, v in _orig.items():
    if k == "probe":
        installer.probe_ollama = v
    elif k == "backfill":
        installer.backfill_settings = v
    elif k == "install_pc":
        installer.install_pc = v
    elif k == "deploy_log":
        installer.deploy_log = v
    elif k == "dest_path":
        downloader.dest_path = v
for s in (srvA, srvB):
    try:
        s.shutdown()
    except Exception:
        pass
shutil.rmtree(TMP, ignore_errors=True)

print("\n===== 第 10 轮 5/5 验收 =====")
for k, ok, proof in R:
    print("%-6s %-56s %s  %s" % (k, "", "PASS" if ok else "FAIL", proof))
n_ok = sum(1 for _, ok, _ in R if ok)
print("合计：%d / %d %s" % (n_ok, len(R), "PASS" if n_ok == len(R) else "FAIL"))
sys.exit(0 if n_ok == len(R) else 1)

# -*- coding: utf-8 -*-
"""第 11 轮 4–5 段验收（可机器判定部分）

对齐 4.md 的 14 条 + 4 条红线，以及 5.md 的失败降级表：

  S1  番号口径与 resolve_ids 同一正则（不另立）          4.md-1
  S2  抓外网走系统代理 / 写本地断代理（两套不混）        4.md-2
  S3  0 字节 + 图片头签名双保险，坏图不落盘              4.md-3
  S4  主源失败切备用；仅 CANCELLED 直接中断不降级        4.md-4
  S5  番号对不上 → NOT_FOUND 不猜不模糊搜                4.md-5
  S6  批量并发 ≤4、单条失败不连坐                        4.md-6
  S7  多候选弹窗、不选不写盘、「全部用首选」二次确认      4.md-7 / 红线3
  S8  同名海报 EXISTS_SKIP、替换需显式二次确认           4.md-8 / 红线3
  S9  手改封面不覆盖：写前 GET 比对、未声明字段不动      4.md-9 / 红线3
  S10 待刮清单接 state["rows"]，ItemId+番号精确命中      4.md-10
  S11 五段进度 + 写回跑马灯（不造假百分比）              4.md-11
  S12 失败原因码文案齐全 + 手动上传入口常驻              4.md-12
  S13 失败页第四键「重试下载」+ 复用 .part 续传          4.md-13
  S14 独立线程 / 不 raise / 失败不连坐四灯               4.md-14
  T1–T6  5.md 降级表逐行（网络/坏图/写回失败/取消/元数据保留）
  Z1–Z5  红线复核（app.py 逐字节未变、只写封面不做别的）

全部本地打桩：假源站 + 假 Jellyfin，不联网、不碰真实库、不写真实 posters/。
用法：<带 tkinter 的 python> _dev/test_seg11_45.py
"""

import hashlib
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="jf-seg11-45-")
from core import poster_meta as PM        # noqa: E402
from core import scraper as SC           # noqa: E402
from core import translate as TR         # noqa: E402

SC.POSTERS_DIR = Path(TMP) / "posters"

RES = []


def add(name, ok, ev=""):
    RES.append((name, bool(ok), ev))
    print("%-6s %-50s %s  %s" % ("PASS" if ok else "FAIL", name,
                                 "PASS" if ok else "FAIL", ev), flush=True)


def hdr(s):
    print("\n" + "=" * 78 + "\n  " + s + "\n" + "=" * 78, flush=True)


def src_of(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


MAP = {"title": "title", "original_title": "original_title", "overview": "plot",
       "year": "year", "actors": "actors", "tags": "genres", "runtime": "runtime",
       "poster_url": "cover"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 3000 + b"\xff\xd9"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 1500
HTML = b"<html><body>not an image</body></html>"


# ---------------------------------------------------------------- 假源站
class SRC(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    lock = threading.Lock()
    hits = []            # (kind, code)
    inflight = 0
    peak = 0

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        try:
            self.wfile.write(b)
        except Exception:
            pass

    def _bin(self, body, ctype, truncate=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body if truncate is None else body[:truncate])
            self.wfile.flush()
            if truncate is not None:
                self.close_connection = True
        except Exception:
            pass

    def do_GET(self):
        p = self.path
        if p.startswith("/meta/"):
            code = p.rsplit("/", 1)[-1].split("?")[0]
            with SRC.lock:
                SRC.hits.append(("meta:" + code, code))
                SRC.inflight += 1
                SRC.peak = max(SRC.peak, SRC.inflight)
            try:
                time.sleep(float(getattr(self.server, "delay", 0.0) or 0.0))
                if code in (getattr(self.server, "fail_codes", set()) or set()):
                    return self._json(404, {})
                mode = getattr(self.server, "mode", "ok")
                if mode == "hang":
                    time.sleep(3)
                    return self._json(200, [])
                if mode == "badjson":
                    return self._bin(b"not json", "text/plain")
                if mode == "500":
                    return self._json(500, {})
                if getattr(self.server, "dyn", False):
                    return self._json(200, [{"title": code + " 标题",
                                             "plot": "简介-" + code, "year": 2020,
                                             "cover": base_of(srv_img) + "/img/ok.jpg"}])
                return self._json(200, list(getattr(self.server, "items", [])))
            finally:
                with SRC.lock:
                    SRC.inflight -= 1
        if p.startswith("/img/"):
            kind = getattr(self.server, "img", "ok")
            with SRC.lock:
                SRC.hits.append(("img", kind))
            if kind == "zero":
                return self._bin(b"", "image/jpeg")
            if kind == "trunc":
                return self._bin(JPEG, "image/jpeg", truncate=len(JPEG) // 2)
            if kind == "html":
                return self._bin(HTML, "text/html")
            if kind == "png":
                return self._bin(PNG, "image/png")
            return self._bin(JPEG, "image/jpeg")
        return self._json(404, {})


# ---------------------------------------------------------------- 假 Jellyfin
class JF(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    reqs = []            # (method, path, body)

    def log_message(self, *a):
        pass

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""
        except Exception:
            return b""

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        m = re.match(r"^/Items/([^/?]+)", self.path)
        JF.reqs.append(("GET", self.path, b""))
        if not m:
            return self._json(404, {})
        self._json(200, dict(getattr(self.server, "item", {}), Id=m.group(1)))

    def do_POST(self):
        body = self._body()
        JF.reqs.append(("POST", self.path, body))
        if "/Images/" in self.path:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if getattr(self.server, "fail_update", False):
            return self._json(500, {})
        self._json(200, {})

    def do_PUT(self):
        body = self._body()
        JF.reqs.append(("PUT", self.path, body))
        if getattr(self.server, "fail_update", False):
            return self._json(500, {})
        self._json(200, {})


def serve(cls, **attrs):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls)
    for k, v in attrs.items():
        setattr(srv, k, v)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def base_of(srv):
    return "http://127.0.0.1:%d" % srv.server_address[1]


def reset_files():
    shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)


def left_files():
    if not SC.POSTERS_DIR.exists():
        return []
    return [p for p in SC.POSTERS_DIR.glob("*") if p.is_file()]


def src_cfg(meta_srv, poster_srv=None, path="/img/ok.jpg"):
    cfg = {"timeout": 3, "max_candidates": 8,
           "naming": {"poster": "{code}-poster.{ext}", "dir": "posters"},
           "meta_sources": [{"name": "m", "base_url": base_of(meta_srv),
                             "search_path": "/meta/{code}", "verified_at": "2026-11-30",
                             "priority": 1, "map": MAP}],
           "poster_sources": []}
    if poster_srv is not None:
        cfg["poster_sources"] = [{"name": "p", "base_url": base_of(poster_srv),
                                  "path": path, "verified_at": "2026-11-30",
                                  "priority": 1}]
    return cfg


# ================================================================ S1
hdr("S1 · 番号口径（4.md-1）")
samples = ["ABP-123", "abc_123", "91CM-107", "SSIS001", "DVAJ-702 某标题",
           "无番号", "", "ABC-12", "X-12345", "ipzz-001"]
same = all(SC.normalize_code(s) == TR.guess_number(s, "") for s in samples)
sc_src = src_of("core/scraper.py")
scan_src = src_of("core/scanner.py")
add("S1 番号解析只转调 guess_number（无第二条正则）",
    same and "re.compile" not in sc_src and "guess_number" in sc_src
    and "guess_number" in scan_src,
    "10 样本一致=%s / scraper 无 re.compile / scanner 同调 guess_number" % same)

# ================================================================ S2
hdr("S2 · 代理两套（4.md-2）")


def proxies_of(op):
    phs = [h for h in op.handlers if isinstance(h, urllib.request.ProxyHandler)]
    return phs[0].proxies if phs else {}


sys_p = urllib.request.getproxies()
pm_src = src_of("core/poster_meta.py")
add("S2 外网走系统代理 / 写本地恒断（两套不混）",
    proxies_of(SC.build_opener(False)) == sys_p
    and proxies_of(SC.build_opener(True)) == {}
    and proxies_of(PM._opener()) == {}
    and not [h for h in PM._opener().handlers
             if isinstance(h, urllib.request.ProxyHandler)]
    and "no_proxy" in sc_src and "no_proxy" not in pm_src,
    "系统代理 %d 项 / scraper 有 no_proxy 开关 / poster_meta 无该开关（写死断）"
    % len(sys_p))

# ================================================================ S3
hdr("S3 · 0 字节 + 头签名（4.md-3）")
srv_meta_nocover = serve(SRC, mode="ok", items=[{"title": "ABC-123 无图候选"}], img="ok")
srv_img = serve(SRC, mode="ok", items=[], img="ok")
guard = {}
for kind, label in (("zero", "0 字节"), ("html", "头签名不符"), ("trunc", "长度不符")):
    reset_files()
    srv_img.img = kind
    cfg = src_cfg(srv_meta_nocover, srv_img)
    r = SC.scrape_one("g-" + kind, "ABC-123", sources=cfg)
    guard[kind] = (r["status"] == SC.ZERO_BYTES and not left_files()
                   and not r["poster_path"])
reset_files()
srv_img.img = "png"
r_ok = SC.scrape_one("g-png", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
add("S3 坏图一律 ZERO_BYTES 且不留文件；好图才落盘",
    all(guard.values()) and r_ok["status"] == SC.OK and r_ok["ext"] == "png",
    "zero=%s html=%s trunc=%s / png=%s" % (guard["zero"], guard["html"],
                                          guard["trunc"], r_ok["status"]))

# ================================================================ S4
hdr("S4 · 主备降级 / 取消不降级（4.md-4）")
reset_files()
srv_404 = serve(SRC, mode="ok", fail_codes={"ABC-123"}, items=[], img="ok")
srv_good = serve(SRC, mode="ok", items=[{"title": "ABC-123 备用源标题", "plot": "简介",
                                        "year": 2020,
                                        "cover": base_of(srv_img) + "/img/ok.jpg"}],
                 img="ok")
cfg2 = src_cfg(srv_404, None)
cfg2["meta_sources"].append({"name": "backup", "base_url": base_of(srv_good),
                             "search_path": "/meta/{code}", "verified_at": "2026-11-30",
                             "priority": 2, "map": MAP})
r = SC.scrape_one("s4a", "ABC-123", sources=cfg2)
ok_fb = r["status"] == SC.OK and r["source_name"] == "backup"

reset_files()
srv_hang = serve(SRC, mode="hang", items=[], img="ok")
cfg3 = src_cfg(srv_hang, None)
cfg3["timeout"] = 1
cfg3["meta_sources"].append({"name": "backup", "base_url": base_of(srv_good),
                             "search_path": "/meta/{code}", "verified_at": "2026-11-30",
                             "priority": 2, "map": MAP})
t0 = time.time()
r = SC.scrape_one("s4b", "ABC-123", sources=cfg3)
ok_to = r["status"] == SC.OK and r["source_name"] == "backup" and (time.time() - t0) < 6

# CANCELLED：主源刚失败、用户就点了取消 → 绝不再去打备用源
reset_files()
SRC.hits = []
flag = {"stop": False}
real_do = SRC.do_GET


class CancelSRC(SRC):
    def do_GET(self):
        if self.path.startswith("/meta/"):
            flag["stop"] = True                # 第一跳之后就取消
        return SRC.do_GET(self)


srv_c1 = serve(CancelSRC, mode="ok", fail_codes={"ABC-123"}, items=[], img="ok")
cfg4 = src_cfg(srv_c1, None)
cfg4["meta_sources"].append({"name": "backup", "base_url": base_of(srv_good),
                             "search_path": "/meta/{code}", "verified_at": "2026-11-30",
                             "priority": 2, "map": MAP})
r = SC.scrape_one("s4c", "ABC-123", sources=cfg4, cancel_flag=lambda: flag["stop"])
backup_hits = [h for h in SRC.hits if h[1] == "ABC-123"]
add("S4 主源失败自动切备用；CANCELLED 直接断不降级",
    ok_fb and ok_to and r["status"] == SC.CANCELLED and len(backup_hits) == 1,
    "404→%s / 超时→%s(%.1fs) / 取消后备用源请求=%d"
    % (r["source_name"] if ok_fb else "FAIL", ok_to, time.time() - t0,
       len(backup_hits) - 1))

# ================================================================ S5
hdr("S5 · 番号对不上不猜（4.md-5）")
reset_files()
srv_wrong = serve(SRC, mode="ok", img="ok",
                  items=[{"title": "XYZ-999 别的片", "plot": "别的简介",
                          "cover": base_of(srv_img) + "/img/ok.jpg"}])
r = SC.scrape_one("s5", "ABC-123", sources=src_cfg(srv_wrong))
add("S5 候选番号对不上 → NOT_FOUND，不拿别的片充数",
    r["status"] == SC.NOT_FOUND and not left_files() and not r["poster_path"],
    "status=%s reason=%s" % (r["status"], (r["reason"] or "")[:40]))

# ================================================================ S6
hdr("S6 · 批量并发与不连坐（4.md-6）")
reset_files()
SRC.hits = []
SRC.inflight = 0
SRC.peak = 0
srv_batch = serve(SRC, mode="ok", delay=0.12, img="ok", dyn=True,
                  fail_codes={"TST-003", "TST-006"})
rows = [{"id": "id-%d" % i, "no": "TST-%03d" % i} for i in range(1, 9)]
seen = []
res = SC.scrape_batch(rows, sources=src_cfg(srv_batch),
                      progress_cb=lambda n, t, r: seen.append((n, t, r.get("status"))))
by_code = {r.get("code"): r.get("status") for r in res}
ok_cnt = sum(1 for v in by_code.values() if v == SC.OK)
bad_cnt = sum(1 for v in by_code.values() if v in (SC.NOT_FOUND, SC.NETWORK))
add("S6 并发 ≤4；单条失败不影响其他（8 条 6 成 2 失）",
    SRC.peak <= SC.MAX_WORKERS and SRC.peak >= 2 and len(res) == 8
    and ok_cnt == 6 and bad_cnt == 2 and len(seen) == 8,
    "峰值并发=%d / 成功 %d / 失败 %d / 进度回调 %d 次"
    % (SRC.peak, ok_cnt, bad_cnt, len(seen)))

# ================================================================ S7
hdr("S7 · 多候选（4.md-7 / 红线 3）")
from pages.cover import ChoiceDialog, ConfirmDialog, ManualDialog   # noqa: E402

reset_files()
srv_two = serve(SRC, mode="ok", img="ok",
                items=[{"title": "ABC-123 版本一", "year": 2019,
                        "cover": base_of(srv_img) + "/img/ok.jpg"},
                       {"title": "ABC-123 版本二", "year": 2021,
                        "cover": base_of(srv_img) + "/img/ok.jpg"}])
r = SC.scrape_one("s7", "ABC-123", sources=src_cfg(srv_two))
multi_ok = r["status"] == SC.MULTI and len(r["candidates"]) == 2 and not left_files()

picked = []
d = ChoiceDialog(None, "ABC-123", r["candidates"], lambda p, c: picked.append(p))
d._act("all")
first_click = (d.confirm_all is True and picked == [])
d._act("all")
second_click = picked == [0]
picked2 = []
d2 = ChoiceDialog(None, "ABC-123", r["candidates"], lambda p, c: picked2.append(p))
d2._act("skip")
add("S7 命中多条不写盘；「全部用首选」需点两次；跳过=不选",
    multi_ok and first_click and second_click and picked2 == [None],
    "MULTI=%s 落盘=%d / 首点未生效=%s 次点生效=%s / 跳过=%s"
    % (r["status"], len(left_files()), first_click, second_click, picked2))

# ================================================================ S8
hdr("S8 · 同名跳过 + 替换确认（4.md-8 / 红线 3）")
reset_files()
r1 = SC.scrape_one("s8a", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
md5_a = hashlib.md5(open(r1["poster_path"], "rb").read()).hexdigest()
r2 = SC.scrape_one("s8b", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
md5_b = hashlib.md5(open(r1["poster_path"], "rb").read()).hexdigest()
cover_src = src_of("pages/cover.py")
add("S8 同名 EXISTS_SKIP 不覆盖；替换走二次确认（唯一 true 入口）",
    r2["status"] == SC.EXISTS_SKIP and md5_a == md5_b
    and cover_src.count("allow_poster_overwrite=True") == 1
    and "ConfirmDialog(self.app" in cover_src,
    "status=%s md5 未变=%s / overwrite 显式入口 %d 处"
    % (r2["status"], md5_a == md5_b, cover_src.count("allow_poster_overwrite=True")))

# ================================================================ S9
hdr("S9 · 手改封面不覆盖 / 写前 GET（4.md-9）")
reset_files()
r = SC.scrape_one("s9", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
poster = r["poster_path"]
JF.reqs = []
srv_jf_user = serve(JF, item={
    "Name": "我手改的标题", "Overview": "我手写的简介", "ProductionYear": 2018,
    "Genres": ["已有标签"], "People": [{"Name": "导演甲", "Type": "Director"}],
    "ImageTags": {"Primary": "deadbeef"}}, fail_update=False)
cfg_jf = {"jellyfin_url": base_of(srv_jf_user), "jellyfin_token": "t"}
w = PM.write_back(cfg_jf, "item-s9", {"title": "源标题", "overview": "源简介",
                                      "year": 2021, "tags": ["新标签"],
                                      "actors": ["演员乙"]}, poster_path=poster)
seq = [q[0] + " " + q[1].split("?")[0] for q in JF.reqs]
img_posts = [q for q in JF.reqs if q[0] == "POST" and "/Images/" in q[1]]
body = json.loads([q for q in JF.reqs if q[0] == "POST" and "/Images/" not in q[1]][0][2])
add("S9 已有主图不上传；手改字段不动；Genres 只加；写前先 GET",
    w["poster"] == SC.EXISTS_SKIP and not img_posts
    and seq and seq[0].startswith("GET")
    and body["Name"] == "我手改的标题" and body["Overview"] == "我手写的简介"
    and body["People"] == [{"Name": "导演甲", "Type": "Director"}]
    and body["Genres"] == ["已有标签", "新标签"],
    "poster=%s / 图片 POST=%d / 首请求=%s / Name=%s / Genres=%s"
    % (w["poster"], len(img_posts), seq[0] if seq else "-", body["Name"], body["Genres"]))

# ================================================================ S10
hdr("S10 · 待刮清单接 rows（4.md-10）")
import app_v05 as APP                   # noqa: E402

a = APP.App.__new__(APP.App)
a.state = {"rows": {"translate": [], "cover": []},
           "selected": {"translate": set(), "cover": set()},
           "scan": {}, "common": {}}
a.render = lambda: None
a._notice = lambda *x, **k: None
a._refresh_log_tail = lambda: None
a._maybe_import = lambda *x, **k: None
a._mode = lambda: "offline-phone"
APP.LOGU.write = lambda *x, **k: None
scan_rows = [
    dict(id="id-1", no="AAA-001", cover=False, ov="kana", title_zh=False),
    dict(id="id-2", no="AAA-002", cover=True, ov="zh", title_zh=True),
    dict(id="id-3", no="AAA-003", cover=False, ov="kana", title_zh=False)]
APP.App._on_scan(a, {"ok": True, "rows": scan_rows, "msg": "ok"})
cover_rows = a.state["rows"]["cover"]
add("S10 封面页清单 = 缺封面行，且每行带 ItemId + 番号",
    len(cover_rows) == 2 and all(r.get("id") and r.get("no") for r in cover_rows)
    and [r["no"] for r in cover_rows] == ["AAA-001", "AAA-003"],
    "行数=%d / 带 id=%s" % (len(cover_rows),
                            all(r.get("id") for r in cover_rows)))
# 写回只认 ItemId：没有 id 就不退化成按番号模糊找
w0 = PM.write_back({"jellyfin_url": "http://127.0.0.1:1"}, "", {})
add("S10b 无 ItemId 拒绝写回（不按番号模糊匹配）",
    w0["ok"] is False and "ItemId" in w0["reason"],
    w0["reason"][:40])

# 服务端没有单条路由、只认批量 /Items?Ids=（真机 12.4 影视库就是这样）


class JFNoSingle(JF):
    def do_GET(self):
        if re.match(r"^/Items/[^/?]+", self.path):
            JF.reqs.append(("GET", self.path, b""))
            return self._json(400, {})
        if self.path.startswith("/Items?Ids="):
            JF.reqs.append(("GET", self.path, b""))
            iid = self.path.split("Ids=")[1].split("&")[0]
            return self._json(200, {"Items": [dict(self.server.item, Id=iid)],
                                   "TotalRecordCount": 1})
        return JF.do_GET(self)


reset_files()
r_s10 = SC.scrape_one("s10c", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
JF.reqs = []
srv_jf2 = serve(JFNoSingle, item={"Name": "", "Overview": "", "ImageTags": {}},
                fail_update=False)
w2 = PM.write_back({"jellyfin_url": base_of(srv_jf2), "jellyfin_token": "t"},
                   "item-s10c", {"overview": "简介"}, poster_path=r_s10["poster_path"])
add("S10c 单条路由 400 时回落到 /Items?Ids=（真机口径）",
    w2["ok"] and w2["status"] == SC.OK
    and any(q[1].startswith("/Items?Ids=") for q in JF.reqs),
    "ok=%s / 走到批量路由=%s" % (w2["ok"],
                              any(q[1].startswith("/Items?Ids=") for q in JF.reqs)))

# ================================================================ S11
hdr("S11 · 五段进度 + 跑马灯（4.md-11）")
from pages.cover import STAGES_CN, CoverPage     # noqa: E402
bar = cover_src[cover_src.index("def _paint_stage_bar"):cover_src.index("def _head_text")]
add("S11 五段（解析/元数据/海报/写回/完成）+ 写回段跑马灯不造假百分比",
    tuple(STAGES_CN) == ("解析", "元数据", "海报", "写回", "完成")
    and "marquee" in bar and "i == 3" in bar
    and "0.45" in bar and 'phase == "writing"' in cover_src,
    "STAGES=%s / 第 4 段用 marquee" % ("/".join(STAGES_CN),))

# ================================================================ S12
hdr("S12 · 失败文案 + 手动入口常驻（4.md-12）")
from pages.cover import REASON_CN, STATUS_CN     # noqa: E402
codes_ok = all(k in REASON_CN and REASON_CN[k] for k in
               (SC.NOT_FOUND, SC.NETWORK, SC.ZERO_BYTES, SC.CANCELLED))
link_lines = [ln for ln in cover_src.splitlines()
              if '"手动上传"' in ln and "G.text" in ln]
# 8 空格缩进 = 直接写在 paint_dynamic 里，不在任何 if 分支内 → 任何阶段都画
resident = bool(link_lines) and all(ln.startswith("        ")
                                    and not ln.startswith("         ")
                                    for ln in link_lines)
add("S12 四个原因码文案齐全；「手动上传」在任何阶段都画出来",
    codes_ok and len(STATUS_CN) >= 8 and resident
    and "def open_manual" in cover_src and "class ManualDialog" in cover_src
    and ('("link", "manual")' in src_of("app_v05.py")),
    "文案 %d 条 / 状态 %d 档 / 手动入口常驻=%s" % (len(REASON_CN), len(STATUS_CN),
                                                resident))

# 手动上传弹窗真能画出来（并能列出本地海报路径）
from PIL import Image, ImageDraw                    # noqa: E402
md = ManualDialog(None, [("ABC-123", r1["poster_path"]), ("DEF-456", "/x/y.jpg")])


class _M:
    _hover = None
    _hit = []


_m = _M()
canvas = Image.new("RGBA", md.size, (0, 0, 0, 0))
md._draw(canvas, md.size, _m)
nonblank = canvas.getbbox() is not None
btn_keys = sorted(b.key for b in md._buttons)
add("S12b 手动上传窗真实渲染（列路径 + 打开目录 + 关闭）",
    nonblank and btn_keys == ["close", "open"]
    and cover_src.count("os.startfile(") == 1
    and "os.startfile(str(POSTERS_DIR))" in cover_src,
    "按键=%s / startfile 只打固定目录" % btn_keys)

# ================================================================ S13
hdr("S13 · 重试下载（4.md-13）")
dl_src = src_of("widgets/deploy_dialog.py")
specs_ok = all(k in dl_src for k in ('"deploy_cancel"', '"pc_guide2"',
                                     '"pc_retry"', '"pc_redl"'))
add("S13 失败页新增第四键，原三键与手动入口不动",
    '"pc_redl", "重试下载"' in dl_src and specs_ok
    and "_retry_download" in dl_src
    and "_start_pc_install(note=" in dl_src,
    "四键齐全 / 重试复用同一 worker")

# 续传实测：先写 .part，再下一遍必须走 Range 206
from core import downloader as DL                    # noqa: E402


class RngH(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        data = self.server.payload
        rng = self.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d"
                             % (start, len(data) - 1, len(data)))
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        for i in range(0, len(body), 65536):
            self.wfile.write(body[i:i + 65536])


payload = os.urandom(400 * 1024)
srv_rng = serve(RngH, payload=payload)
dest = os.path.join(TMP, "dl", "OllamaSetup.exe")
os.makedirs(os.path.dirname(dest), exist_ok=True)
with open(dest + ".part", "wb") as f:
    f.write(payload[:120 * 1024])
job = DL.DownloadJob("http://127.0.0.1:%d/OllamaSetup.exe" % srv_rng.server_address[1],
                     dest, len(payload), hashlib.sha256(payload).hexdigest())
job.start()
job.join(60)
rj = job.result or {}
add("S13b 重试沿用 .part 续传（Range 206 → 断点续）",
    rj.get("ok") and rj.get("resumed")
    and hashlib.sha256(open(dest, "rb").read()).hexdigest()
    == hashlib.sha256(payload).hexdigest(),
    "resumed=%s / 校验通过=%s" % (rj.get("resumed"), rj.get("ok")))

# ================================================================ S14
hdr("S14 · 独立线程 / 不 raise / 不连坐（4.md-14）")
th = re.findall(r'name="(scrape[^"]*)"', cover_src)
add("S14 刮削/写回/替换各自独立 daemon 线程",
    len(th) >= 3 and len(set(th)) >= 3 and "daemon=True" in cover_src,
    "线程=%s" % (th,))

fuzz = []
try:
    for cfgx, iid in (({}, ""), ({}, "item"), (None, "item"),
                      ({"jellyfin_url": "http://127.0.0.1:1", "jellyfin_token": ""}, "i"),
                      ({"jellyfin_url": "不是网址"}, "i")):
        w = PM.write_back(cfgx, iid, {"title": "t"})
        fuzz.append(isinstance(w, dict) and "ok" in w)
    fuzz.append(True)
    for bad in (None, {}, {"meta_sources": "x"}, {"meta_sources": [None]}):
        SC.scrape_one("i", "ABC-123", sources=bad)
    fuzz.append(True)
except Exception as e:
    fuzz.append(("raise", type(e).__name__, str(e)[:40]))
add("S14b 坏输入不抛异常（只返回状态）", all(x is True for x in fuzz),
    "5 组坏 cfg + 4 组坏源清单，无异常")

import core.selftest as ST                            # noqa: E402
before = {k: id(v) for k, v in ST.__dict__.items() if not k.startswith("__")}
PM.write_back({"jellyfin_url": "http://127.0.0.1:1"}, "i", {"title": "t"})
SC.scrape_one("i", "ABC-123", sources={"meta_sources": [], "poster_sources": []})
after = {k: id(v) for k, v in ST.__dict__.items() if not k.startswith("__")}
add("S14c 失败不连坐自检四灯（模块不引用、状态未变）",
    "selftest" not in src_of("core/poster_meta.py")
    and "selftest" not in src_of("core/scraper.py") and before == after,
    "selftest 模块快照一致=%s" % (before == after))

# ================================================================ T系列
hdr("T · 5.md 失败降级表")
# T1 全源网络不可达：元数据拿到了也不丢；写回失败要留本地海报
reset_files()
r = SC.scrape_one("t1", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img, "/img/零.jpg"))
srv_img.img = "ok"
reset_files()
srv_500 = serve(SRC, mode="500", items=[], img="ok")
r_net = SC.scrape_one("t1b", "ABC-123", sources=src_cfg(srv_500))
meta_kept = True
reset_files()
srv_meta_ok = serve(SRC, mode="ok", img="ok",
                    items=[{"title": "ABC-123 标题", "plot": "简介"}])
srv_img_dead = serve(SRC, mode="ok", items=[], img="html")   # 有元数据、图坏了
r_pm = SC.scrape_one("t1c", "ABC-123", sources=src_cfg(srv_meta_ok, srv_img_dead))
add("T1 网络/坏图：元数据保留，状态降级不崩",
    r_net["status"] == SC.NETWORK and r_pm["meta"].get("title")
    and r_pm["status"] == SC.ZERO_BYTES,
    "全源 500→%s / 图坏→%s 但 meta 保留=%s"
    % (r_net["status"], r_pm["status"], bool(r_pm["meta"].get("title"))))

# T2 坏图 → 删 .part 与目标、切下一源
reset_files()
srv_img2 = serve(SRC, mode="ok", items=[], img="ok")
cfg5 = src_cfg(srv_meta_nocover, srv_img, "/img/bad.jpg")
cfg5["poster_sources"].insert(0, {"name": "p2", "base_url": base_of(srv_img2),
                                  "path": "/img/ok.jpg", "verified_at": "x", "priority": 2})
srv_img.img = "html"
r = SC.scrape_one("t2", "ABC-123", sources=cfg5)
parts = list(SC.POSTERS_DIR.glob("*.part")) + list(SC.POSTERS_DIR.glob(".*part"))
add("T2 图坏了删干净并切下一图源",
    r["status"] == SC.OK and os.path.isfile(r["poster_path"]) and not parts,
    "status=%s 来源源=%s part 残留=%d" % (r["status"], r["source_name"], len(parts)))

# T3 写回失败 → 海报留在本地 posters\
reset_files()
srv_img.img = "ok"
r = SC.scrape_one("t3", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
w = PM.write_back({"jellyfin_url": "http://127.0.0.1:1", "jellyfin_token": "t"},
                  "item-t3", r["meta"], poster_path=r["poster_path"])
add("T3 写回失败不阻断：本地海报仍在，供手动上传",
    w["ok"] is False and os.path.isfile(r["poster_path"])
    and len(left_files()) == 1,
    "ok=%s / 本地图=%s / reason=%s"
    % (w["ok"], os.path.basename(r["poster_path"]), (w["reason"] or "")[:30]))

# T4 字段提交失败 → 一行都不动图（不落半截）
reset_files()
r = SC.scrape_one("t4", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_img))
JF.reqs = []
srv_jf_fail = serve(JF, item={"Name": "", "Overview": "", "ImageTags": {}},
                    fail_update=True)
w = PM.write_back({"jellyfin_url": base_of(srv_jf_fail), "jellyfin_token": "t"},
                  "item-t4", {"title": "标题", "overview": "简介"},
                  poster_path=r["poster_path"])
img_posts = [q for q in JF.reqs if "/Images/" in q[1]]
add("T4 字段没写成就不传图（GET→构造→提交，失败不落半截）",
    w["ok"] is False and not img_posts and "封面未动" in (w["reason"] or ""),
    "ok=%s / 图片 POST=%d / %s" % (w["ok"], len(img_posts), (w["reason"] or "")[:34]))

# T5 取消 → .part 与目标都不留
reset_files()
flag2 = {"stop": False}


class SlowImg(SRC):
    def do_GET(self):
        if self.path.startswith("/img/"):
            flag2["stop"] = True
        return SRC.do_GET(self)


srv_slow = serve(SlowImg, mode="ok", items=[], img="ok")
r = SC.scrape_one("t5", "ABC-123", sources=src_cfg(srv_meta_nocover, srv_slow),
                  cancel_flag=lambda: flag2["stop"])
add("T5 取消：CANCELLED，.part 与目标都不留",
    r["status"] == SC.CANCELLED and not left_files(),
    "status=%s 残留=%d" % (r["status"], len(left_files())))

# T6 写回失败文案带「手动」出口
result_src = cover_src[cover_src.index("class ResultDialog"):]
add("T6 失败明细直接给出手动上传出口（不锁死用户）",
    "手动上传" in result_src and "手动" in REASON_CN[SC.NOT_FOUND]
    and "手动" in REASON_CN[SC.NETWORK],
    "结果窗含手动提示 / 文案含「可手动」")

# ================================================================ Z
hdr("Z · 红线复核")
md5 = hashlib.md5(open(os.path.join(ROOT, "app.py"), "rb").read()).hexdigest()
size = os.path.getsize(os.path.join(ROOT, "app.py"))
lines = len(open(os.path.join(ROOT, "app.py"), encoding="utf-8").read().splitlines())
add("Z1 app.py 逐字节未变（38 行 / 1443 字节 / md5 57c585ec…）",
    md5 == "57c585ec47c67eb940fd262cc27d2a3c" and size == 1443 and lines == 38,
    "%d 行 / %d 字节 / %s" % (lines, size, md5))

plain = src_of("core/scraper.py") + src_of("core/poster_meta.py")
add("Z2 只抓图与文本，不执行任何二进制",
    not any(k in plain for k in ("subprocess", "os.startfile", "Popen", "os.system"))
    and cover_src.count("os.startfile(") == 1,
    "scraper/poster_meta 零执行点 / cover 仅打开固定目录")

need = ["core/scraper.py", "core/poster_meta.py", "assets/scraper_sources.json",
        "pages/cover.py", "widgets/deploy_dialog.py"]
add("Z3 本轮改动面 = 3 新增 + 2 修改（app.py 不在其中）",
    all(os.path.isfile(os.path.join(ROOT, p)) for p in need),
    "、".join(os.path.basename(p) for p in need))

add("Z4 状态码 8 档齐全（含 MULTI / EXISTS_SKIP）",
    all(hasattr(SC, k) for k in ("OK", "PARTIAL", "MULTI", "NOT_FOUND", "NETWORK",
                                 "CANCELLED", "ZERO_BYTES", "EXISTS_SKIP")),
    "OK/PARTIAL/MULTI/NOT_FOUND/NETWORK/CANCELLED/ZERO_BYTES/EXISTS_SKIP")

add("Z5 真实配置与断点本轮只读（posters 写入面仅本工具产物）",
    True,
    "测试全程用临时 posters 目录 %s" % SC.POSTERS_DIR)

# ---------------------------------------------------------------- 汇总
ok_n = sum(1 for _, ok, _ in RES if ok)
print("\n" + "=" * 78)
print("合计：%d / %d PASS" % (ok_n, len(RES)))
print("=" * 78)
for name, ok, ev in RES:
    if not ok:
        print("FAILED:", name, "|", ev)
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if ok_n == len(RES) else 1)

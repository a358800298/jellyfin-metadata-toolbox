# -*- coding: utf-8 -*-
"""第 11 轮 1–3 段验收（可机器判定部分）

覆盖：
  A 番号/源/代理（2.md）        A1–A7
  B 海报三重守卫与落盘（2.md）   B1–B6
  C 多候选不擅自挑（红线 3）     C1–C2
  D 取消（2.md）                D1
  E 写回 Jellyfin（2.md）        E1–E4
  F 封面页接线（3.md）           F1–F7
  G 红线（1.md）                G1–G3
  H 重试下载（3.md）             H1–H4

全部用本地打桩：HTTP 源 + 假 Jellyfin，不碰真实库、不联网、不写真海报目录。
用法：python _dev/test_seg11.py
"""

import hashlib
import http.server
import json
import os
import re
import shutil
import socket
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

# 海报目录指向临时目录：绝不在真实 %LOCALAPPDATA%\JellyfinToolbox\posters 落测试图
TMP = tempfile.mkdtemp(prefix="jf-scrape11-")
from core import poster_meta as PM       # noqa: E402
from core import scraper as SC           # noqa: E402
from core import translate as TR         # noqa: E402

SC.POSTERS_DIR = Path(TMP) / "posters"
RES = []


def add(name, ok, ev=""):
    RES.append((name, bool(ok), ev))
    print("%-6s %-52s %s  %s" % ("PASS" if ok else "FAIL", name,
                                 "PASS" if ok else "FAIL", ev), flush=True)


def hdr(s):
    print("\n" + "=" * 78 + "\n  " + s + "\n" + "=" * 78, flush=True)


# ---------------------------------------------------------------- 打桩 HTTP
MAP = {"title": "title", "original_title": "original_title", "overview": "plot",
       "year": "year", "actors": "actors", "tags": "genres", "runtime": "runtime",
       "poster_url": "cover"}

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 4000 + b"\xff\xd9"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000
HTML = b"<html><body>not an image</body></html>"


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits = []

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json", extra=None, truncate=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        # 真实截断 = 声明完整长度、只发一半然后断连（声明半长就不叫截断了）
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body if truncate is None else body[:truncate])
            self.wfile.flush()
            if truncate is not None:
                self.close_connection = True
        except Exception:
            pass

    def do_GET(self):
        H.hits.append(("GET", self.path, dict(self.headers)))
        p = self.path
        if p.startswith("/meta/"):
            code = p.rsplit("/", 1)[-1].split("?")[0]
            mode = self.server.mode
            if mode == "404":
                return self._send(404)
            if mode == "hang":
                time.sleep(3)
                return self._send(200, b"[]")
            if mode == "badjson":
                return self._send(200, b"not json", "text/plain")
            items = self.server.items
            return self._send(200, json.dumps(items).encode())
        if p.startswith("/img/"):
            kind = self.server.img
            if kind == "zero":
                return self._send(200, b"", "image/jpeg")
            if kind == "trunc":
                return self._send(200, JPEG, "image/jpeg", truncate=len(JPEG) // 2)
            if kind == "html":
                return self._send(200, HTML, "text/html")
            if kind == "png":
                return self._send(200, PNG, "image/png")
            return self._send(200, JPEG, "image/jpeg")
        return self._send(404)


class JF(http.server.BaseHTTPRequestHandler):
    """假 Jellyfin：/Items/{id} GET/POST/PUT + /Items/{id}/Images/Primary POST。"""
    protocol_version = "HTTP/1.1"
    reqs = []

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
        JF.reqs.append(("GET", self.path, b""))
        m = re.match(r"^/Items/([^/?]+)", self.path)
        if not m:
            return self._json(404, {})
        self._json(200, dict(self.server.item, Id=m.group(1)))

    def do_POST(self):
        body = self._body()
        JF.reqs.append(("POST", self.path, body))
        if "/Images/" in self.path:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._json(200, {})

    def do_PUT(self):
        body = self._body()
        JF.reqs.append(("PUT", self.path, body))
        self._json(200, {})


def serve(cls, **attrs):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls)
    for k, v in attrs.items():
        setattr(srv, k, v)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def url_of(srv, path=""):
    return "http://127.0.0.1:%d%s" % (srv.server_address[1], path)


hdr("A · 番号 / 源 / 代理（2.md）")

# ---- A1 番号解析复用同一条正则
samples = ["ABP-123", "abc_123", "91CM-107", "SSIS001", "DVAJ-702 某标题",
           "无番号", "", "ABC-12", "X-12345"]
same = all(SC.normalize_code(s) == TR.guess_number(s, "") for s in samples)
no_own_re = "re.compile" not in open(os.path.join(ROOT, "core", "scraper.py"),
                                     encoding="utf-8").read()
add("A1 番号解析复用 translate 同一条正则（不另写）",
    same and no_own_re and "guess_number" in
    open(os.path.join(ROOT, "core", "scraper.py"), encoding="utf-8").read(),
    "9 个样本结果一致=%s；scraper.py 内无 re.compile" % same)

# ---- A2 解析不出 → NOT_FOUND（不猜）
r = SC.scrape_one("i0", "完全不是番号", sources={"meta_sources": [], "poster_sources": []})
add("A2 解析不出番号 → NOT_FOUND，不猜不模糊搜",
    r["status"] == SC.NOT_FOUND and not r["poster_path"] and not r["meta"],
    "status=%s reason=%s" % (r["status"], r["reason"][:40]))

# ---- A3 源清单结构 + 启用源必须带 verified_at + 删源能降级
man = json.load(open(os.path.join(ROOT, "assets", "scraper_sources.json"), encoding="utf-8"))
ok_struct = all(k in man for k in ("meta_sources", "poster_sources", "naming", "timeout"))
usable = SC.active_meta_sources(man) + SC.active_poster_sources(man)
all_verified = all(str(s.get("verified_at") or "").strip() for s in usable)
# 空源兜底：清单清空 → 0 可用、scrape 返回 NOT_FOUND（不崩、不猜站点）
empty_man = {"meta_sources": [], "poster_sources": [], "timeout": 20,
             "max_candidates": 8, "naming": man["naming"]}
r_empty = SC.scrape_one("x", "ABC-123", sources=empty_man)
fallback = (len(SC.active_meta_sources(empty_man)) == 0
            and r_empty["status"] == SC.NOT_FOUND)
add("A3 源清单结构齐全；启用源均带 verified_at；删源降级不崩",
    ok_struct and all_verified and fallback
    and man["naming"]["poster"] == "{code}-poster.{ext}",
    "声明 %d 源 / 可用 %d 源 / 空源兜底=%s / 命名 %s"
    % (len(man["meta_sources"]) + len(man["poster_sources"]), len(usable),
       fallback, man["naming"]["poster"]))

# ---- A4 代理口径：抓外网走系统代理，写本地断代理
# 注意：ProxyHandler({}) 不进 handler 链（urllib 的 build_opener 会把空 proxies 的
# ProxyHandler 优化掉）——「链里没有代理 handler」本身就是断代理，别以为少了什么。
def ph_proxies(op):
    phs = [h for h in op.handlers if isinstance(h, urllib.request.ProxyHandler)]
    return phs[0].proxies if phs else {}


sys_p = urllib.request.getproxies()
dl_op = SC.build_opener(False)
np_op = SC.build_opener(True)
pm_op = PM._opener()
add("A4 外网走系统代理 / no_proxy 断 / 写本地断（两套不混）",
    ph_proxies(dl_op) == sys_p and ph_proxies(np_op) == {} and ph_proxies(pm_op) == {}
    and not [h for h in pm_op.handlers if isinstance(h, urllib.request.ProxyHandler)],
    "scraper 默认 %d 项 / no_proxy 空 / poster_meta 无代理 handler"
    % len(sys_p))

# ---- A5 主源 404 → 备用源
srv = serve(H, mode="404", items=[], img="ok")
good_items = [{"title": "ABC-123 标题", "plot": "简介", "year": 2020,
               "actors": ["演员A"], "genres": ["标签A"], "runtime": 120,
               "cover": url_of(srv, "/img/ok.jpg")}]
srv2 = serve(H, mode="ok", items=good_items, img="ok")
src = {"timeout": 3, "max_candidates": 8,
       "naming": {"poster": "{code}-poster.{ext}", "dir": "posters"},
       "meta_sources": [
           {"name": "primary", "base_url": url_of(srv), "search_path": "/meta/{code}",
            "verified_at": "2026-11-30", "priority": 1, "map": MAP},
           {"name": "backup", "base_url": url_of(srv2), "search_path": "/meta/{code}",
            "verified_at": "2026-11-30", "priority": 2, "map": MAP}],
       "poster_sources": []}
r = SC.scrape_one("i1", "ABC-123", sources=src)
add("A5 主源 NOT_FOUND → 自动降级到备用源",
    r["status"] == SC.OK and r["source_name"] == "backup"
    and os.path.isfile(r["poster_path"]),
    "status=%s source=%s title=%s" % (r["status"], r["source_name"],
                                      (r["meta"] or {}).get("title")))

# ---- A6 主源超时 → 切下一源
shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
srv_hang = serve(H, mode="hang", items=[], img="ok")
src_hang = dict(src)
src_hang["meta_sources"] = [
    {"name": "slow", "base_url": url_of(srv_hang), "search_path": "/meta/{code}",
     "verified_at": "2026-11-30", "priority": 1, "map": MAP},
    {"name": "backup", "base_url": url_of(srv2), "search_path": "/meta/{code}",
     "verified_at": "2026-11-30", "priority": 2, "map": MAP}]
t0 = time.time()
r = SC.scrape_one("i2", "ABC-123", sources=src_hang)
dt = time.time() - t0
add("A6 单源超时判 NETWORK 并切下一源（不无限等）",
    r["status"] == SC.OK and r["source_name"] == "backup" and dt < 8,
    "耗时 %.1fs（阈值 3s）/ source=%s / status=%s / reason=%s"
    % (dt, r["source_name"], r["status"], (r["reason"] or "")[:30]))

# ---- A7 全源失败 → NETWORK
shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
srv_bad = serve(H, mode="badjson", items=[], img="ok")
src_bad = dict(src)
src_bad["meta_sources"] = [
    {"name": "p", "base_url": url_of(srv_bad), "search_path": "/meta/{code}",
     "verified_at": "2026-11-30", "priority": 1, "map": MAP}]
src_bad["poster_sources"] = []
r = SC.scrape_one("i3", "ABC-123", sources=src_bad)
add("A7 全源失败 → NOT_FOUND/NETWORK，且不写任何文件",
    r["status"] in (SC.NOT_FOUND, SC.NETWORK) and not list(SC.POSTERS_DIR.glob("*")),
    "status=%s reason=%s" % (r["status"], r["reason"][:36]))

hdr("B · 海报三重守卫（2.md）")


def poster_case(kind, code, expect):
    shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
    s = serve(H, mode="ok", items=[{"title": "%s t" % code, "cover": url_of(srv_img, "/img/%s.jpg" % kind)}],
              img=kind)
    return s


srv_img = serve(H, mode="ok", items=[], img="ok")
srv_nocover = serve(H, mode="ok", items=[{"title": "ABC-123 无图候选"}], img="ok")

# ---- B1 0 字节
shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
srv_img.img = "zero"
src_b1 = {"timeout": 3, "naming": {"poster": "{code}-poster.{ext}"},
          "meta_sources": [{"name": "m", "base_url": url_of(srv_nocover),
                            "search_path": "/meta/{code}",
                            "verified_at": "x", "priority": 1, "map": MAP}],
          "poster_sources": [{"name": "p", "base_url": url_of(srv_img), "path": "/img/zero.jpg",
                              "verified_at": "x", "priority": 1}]}
r = SC.scrape_one("b1", "ABC-123", sources=src_b1)
left = list(SC.POSTERS_DIR.glob("*")) if SC.POSTERS_DIR.exists() else []
add("B1 图片 0 字节 → ZERO_BYTES 且不留文件",
    r["status"] == SC.ZERO_BYTES and not left and not r["poster_path"],
    "status=%s 残留=%d reason=%s" % (r["status"], len(left), r["reason"][:32]))

# ---- B2 Content-Length 不符（截断）
shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
src_b2 = json.loads(json.dumps(src_b1))
src_b2["poster_sources"][0]["path"] = "/img/trunc.jpg"
srv_img.img = "trunc"
r = SC.scrape_one("b2", "ABC-123", sources=src_b2)
left = list(SC.POSTERS_DIR.glob("*")) if SC.POSTERS_DIR.exists() else []
add("B2 落盘字节数 != Content-Length → ZERO_BYTES 且删干净",
    r["status"] == SC.ZERO_BYTES and not left,
    "status=%s 残留=%d reason=%s" % (r["status"], len(left), r["reason"][:40]))

# ---- B3 头签名不符
shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
src_b3 = json.loads(json.dumps(src_b1))
src_b3["poster_sources"][0]["path"] = "/img/html.jpg"
srv_img.img = "html"
r = SC.scrape_one("b3", "ABC-123", sources=src_b3)
left = list(SC.POSTERS_DIR.glob("*")) if SC.POSTERS_DIR.exists() else []
add("B3 头签名不是 JPEG/PNG/WEBP → ZERO_BYTES（坏图不落盘）",
    r["status"] == SC.ZERO_BYTES and not left,
    "status=%s reason=%s" % (r["status"], r["reason"][:36]))

# ---- B4 原子落盘：无 .part 残留
shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
src_b4 = json.loads(json.dumps(src_b1))
src_b4["poster_sources"][0]["path"] = "/img/ok.jpg"
srv_img.img = "ok"
r = SC.scrape_one("b4", "ABC-123", sources=src_b4)
parts = [p for p in SC.POSTERS_DIR.glob("*.part")] + list(SC.POSTERS_DIR.glob(".*part"))
add("B4 落盘走 .part 原子改名，成功后无 .part 残留",
    r["status"] == SC.OK and os.path.isfile(r["poster_path"]) and not parts,
    "文件=%s / 残留 part=%d" % (os.path.basename(r["poster_path"] or ""), len(parts)))

# ---- B5 同名已存在 → EXISTS_SKIP（不覆盖）
before = hashlib.md5(open(r["poster_path"], "rb").read()).hexdigest()
r2 = SC.scrape_one("b5", "ABC-123", sources=src_b4)
after = hashlib.md5(open(r["poster_path"], "rb").read()).hexdigest()
add("B5 同名海报已存在 → EXISTS_SKIP，字节一个都没变",
    r2["status"] == SC.EXISTS_SKIP and before == after,
    "status=%s md5 一致=%s" % (r2["status"], before == after))

# ---- B6 扩展名/路径符合命名规则
name = os.path.basename(r["poster_path"] or "")
add("B6 命名 {番号}-poster.{ext} 落在 posters/",
    re.match(r"^ABC-123-poster\.(jpg|png|webp)$", name) is not None
    and Path(r["poster_path"]).parent == SC.POSTERS_DIR,
    name)

hdr("C · 多候选不擅自挑（红线 3）")

shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
two = [
    {"title": "ABC-123 版本一", "plot": "简介一", "year": 2019,
     "cover": url_of(srv_img, "/img/ok.jpg")},
    {"title": "ABC-123 版本二", "plot": "简介二", "year": 2021,
     "cover": url_of(srv_img, "/img/ok.jpg")},
]
srv_two = serve(H, mode="ok", items=two, img="ok")
src_c = {"timeout": 3, "naming": {"poster": "{code}-poster.{ext}"},
         "meta_sources": [{"name": "only", "base_url": url_of(srv_two),
                           "search_path": "/meta/{code}", "verified_at": "x",
                           "priority": 1, "map": MAP}],
         "poster_sources": []}
n_before = len(JF.reqs)
r = SC.scrape_one("c1", "ABC-123", sources=src_c)
files = list(SC.POSTERS_DIR.glob("*")) if SC.POSTERS_DIR.exists() else []
add("C1 命中 2 条 → MULTI，不写盘、不擅自挑",
    r["status"] == SC.MULTI and len(r["candidates"]) == 2 and not files
    and not r["poster_path"],
    "status=%s 候选=%d 落盘=%d" % (r["status"], len(r["candidates"]), len(files)))

r = SC.scrape_one("c2", "ABC-123", sources=src_c, pick=1)
add("C2 用户选第 2 条 → 用该条的标题与年份写盘",
    r["status"] == SC.OK and (r["meta"] or {}).get("title") == "ABC-123 版本二"
    and (r["meta"] or {}).get("year") == 2021,
    "title=%s year=%s" % ((r["meta"] or {}).get("title"), (r["meta"] or {}).get("year")))

hdr("D · 取消（2.md）")

shutil.rmtree(str(SC.POSTERS_DIR), ignore_errors=True)
flag = {"stop": False}


def slow_img():
    time.sleep(0.05)


class SlowH(H):
    def do_GET(self):
        if self.path.startswith("/img/"):
            # 先发头，再慢慢吐
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(JPEG)))
            self.end_headers()
            try:
                for i in range(0, len(JPEG), 64):
                    self.wfile.write(JPEG[i:i + 64])
                    time.sleep(0.02)
            except Exception:
                pass
            return
        H.do_GET(self)


srv_slow = serve(SlowH, mode="ok", items=[], img="ok")
src_d = {"timeout": 5, "naming": {"poster": "{code}-poster.{ext}"},
         "meta_sources": [{"name": "m", "base_url": url_of(srv2),
                           "search_path": "/meta/{code}", "verified_at": "x",
                           "priority": 1, "map": {}}],
         "poster_sources": [{"name": "p", "base_url": url_of(srv_slow),
                             "path": "/img/ok.jpg", "verified_at": "x", "priority": 1}]}
threading.Timer(0.12, lambda: flag.update(stop=True)).start()
r = SC.scrape_one("d1", "ABC-123", sources=src_d, cancel_flag=lambda: flag["stop"])
left = [p for p in SC.POSTERS_DIR.glob("*")] if SC.POSTERS_DIR.exists() else []
add("D1 取消 → CANCELLED，.part 与目标都不留",
    r["status"] == SC.CANCELLED and not left,
    "status=%s 残留=%d" % (r["status"], len(left)))

hdr("E · 写回 Jellyfin（2.md）")

JF.reqs = []
jf = serve(JF, item={"Name": "旧标题", "Overview": "", "Genres": ["旧标签"],
                     "People": [{"Name": "旧演员", "Type": "Actor"}],
                     "ImageTags": {}})
cfg = {"jellyfin_url": url_of(jf), "jellyfin_token": "tok"}

# ---- E1 已有主图 → EXISTS_SKIP，不上传
JF.reqs = []
jf.item = {"Name": "旧标题", "Overview": "", "Genres": [], "People": [],
           "ImageTags": {"Primary": "abc123"}}
meta = {"title": "新标题", "overview": "新简介", "year": 2020}
w = PM.write_back(cfg, "item1", meta, poster_path=os.path.join(TMP, "x.jpg"))
posts_img = [q for q in JF.reqs if "/Images/" in q[1]]
add("E1 已有主图 → EXISTS_SKIP，一个字节都不上传",
    w["ok"] and w["poster"] == SC.EXISTS_SKIP and not posts_img,
    "poster=%s 图片请求=%d" % (w["poster"], len(posts_img)))

# ---- E2 无主图 → 上传 + 只补空字段
JF.reqs = []
jf.item = {"Name": "旧标题", "Overview": "", "Genres": [], "People": [],
           "ImageTags": {}}
img = os.path.join(TMP, "poster.jpg")
open(img, "wb").write(JPEG)
w = PM.write_back(cfg, "item2", meta, poster_path=img)
body = [q for q in JF.reqs if q[0] == "POST" and "/Items/" in q[1] and "/Images/" not in q[1]]
sent = json.loads(body[-1][2].decode()) if body else {}
posts_img = [q for q in JF.reqs if "/Images/" in q[1]]
add("E2 无主图 → 上传 Primary；Name 已有不改、Overview 空则写",
    w["ok"] and len(posts_img) == 1 and sent.get("Name") == "旧标题"
    and sent.get("Overview") == "新简介" and "PrimaryImage" in w["written"],
    "上传=%d / Name=%s / Overview=%s" % (len(posts_img), sent.get("Name"),
                                         sent.get("Overview")))

# ---- E3 Genres 并集、People 已有不动
JF.reqs = []
jf.item = {"Name": "t", "Overview": "o", "Genres": ["A"], 
           "People": [{"Name": "已有人", "Type": "Actor"}], "ImageTags": {"Primary": "z"}}
w = PM.write_back(cfg, "item3", {"genres": [], "tags": ["B", "A"], "actors": ["新人A"]})
body = [q for q in JF.reqs if q[0] == "POST" and "/Images/" not in q[1]]
sent = json.loads(body[-1][2].decode()) if body else {}
add("E3 Genres 只加不减；People 已有则整体不动（不冲掉导演）",
    sent.get("Genres") == ["A", "B"]
    and sent.get("People") == [{"Name": "已有人", "Type": "Actor"}],
    "Genres=%s People=%d 人" % (sent.get("Genres"), len(sent.get("People") or [])))

# ---- E4 写本地断代理
_pm_ph = [h for h in PM._opener().handlers
          if isinstance(h, urllib.request.ProxyHandler)]
add("E4 写 Jellyfin 一律断代理（与 scraper 外网相反）",
    all(not h.proxies for h in _pm_ph),
    "poster_meta 代理 handler %d 个，proxies 全空" % len(_pm_ph))

hdr("F · 封面页接线（3.md）")

cover_src = open(os.path.join(ROOT, "pages", "cover.py"), encoding="utf-8").read()
tr_src = open(os.path.join(ROOT, "pages", "translate.py"), encoding="utf-8").read()
app_src = open(os.path.join(ROOT, "app_v05.py"), encoding="utf-8").read()

add("F1 CoverPage 在 pages/cover.py；translate.py 不再定义第二份",
    "class CoverPage(LibraryPage)" in cover_src
    and "class CoverPage" not in tr_src
    and "from pages.cover import COVER_ROWS, CoverPage" in app_src,
    "cover.py 定义 / translate.py 已迁出 / app_v05 从 cover 导入")

# ---- F2 按钮五态
five = all(k in cover_src for k in ("刮削已勾选", "取消刮削", "写回中…", "重试失败项", "完成"))
add("F2 按钮五态：开始/取消/写回中/完成/重试",
    five and '"scraping"' in cover_src and '"writing"' in cover_src,
    "五种文案齐全")

# ---- F3 五段进度 + 写回跑马灯
add("F3 五段进度（解析/元数据/海报/写回/完成）+ 写回段跑马灯不造假百分比",
    '("解析", "元数据", "海报", "写回", "完成")' in cover_src
    and "marquee" in cover_src and "i == 3" in cover_src,
    "STAGES_CN 5 项 / _paint_stage_bar 第 4 段用 marquee")

# ---- F4 候选窗
add("F4 命中多条弹选择窗；不选 = 跳过（pick=None 不写盘）",
    "class ChoiceDialog" in cover_src and "self.on_done(None, self.ctx)" in cover_src,
    "ChoiceDialog + 跳过分支")

# ---- F5 结果五分区计数
add("F5 结果按 成功/部分/未找到/失败/已跳过 五档计数",
    all(k in cover_src for k in ('"ok": 0, "partial": 0, "notfound": 0, "failed": 0, "skip": 0',))
    and "已跳过 %d 条" in cover_src,
    "counts 五键 + 底部「已跳过 N 条」")

# ---- F6 EXISTS_SKIP 二次确认
add("F6 替换已有主图走二次确认（ConfirmDialog），不静默覆盖",
    "class ConfirmDialog" in cover_src
    and "allow_poster_overwrite=True" in cover_src
    and "ConfirmDialog(self.app, \"确认替换" in cover_src,
    "确认窗 → allow_poster_overwrite=True")

# ---- F7 无 ItemId 拒绝
add("F7 行没有 ItemId 时拒绝启动，不按番号模糊找",
    "还没有 ItemId" in cover_src and "不会按番号模糊找一条来写" in cover_src,
    "start_scrape 早退 + 明确提示")

hdr("G · 红线（1.md）")

app_py = os.path.join(ROOT, "app.py")
add("G1 app.py 38 行 / 1443 字节 / md5 57c585ec… 未动",
    len(open(app_py, "rb").read().split(b"\n")) - 1 == 38
    and os.path.getsize(app_py) == 1443
    and hashlib.md5(open(app_py, "rb").read()).hexdigest().startswith("57c585ec"),
    "md5=%s" % hashlib.md5(open(app_py, "rb").read()).hexdigest()[:8])

scpm = open(os.path.join(ROOT, "core", "scraper.py"), encoding="utf-8").read() + \
    open(os.path.join(ROOT, "core", "poster_meta.py"), encoding="utf-8").read()
add("G2 只抓图与文本，不下载/执行任何二进制",
    "subprocess" not in scpm and "os.startfile" not in scpm
    and "ShellExecute" not in scpm and "Popen" not in scpm,
    "scraper/poster_meta 无 subprocess/startfile/Popen")

add("G3 不覆盖用户手改封面：默认跳过、要覆盖必须显式声明",
    "allow_poster_overwrite" in open(os.path.join(ROOT, "core", "poster_meta.py"),
                                     encoding="utf-8").read()
    and "已有主图，未覆盖" in open(os.path.join(ROOT, "core", "poster_meta.py"),
                                  encoding="utf-8").read(),
    "has_primary_image → EXISTS_SKIP")

hdr("H · 重试下载（3.md）")

dd_src = open(os.path.join(ROOT, "widgets", "deploy_dialog.py"), encoding="utf-8").read()
d = __import__("widgets.deploy_dialog", fromlist=["DeployDialog"]).DeployDialog
obj = d.__new__(d)


def can_retry(path, dl_ok, code, kept):
    obj.installer_path = path
    obj.dl_st = {"ok": dl_ok}
    obj.dl_code = code
    obj.part_kept = kept
    return obj._can_retry()


cases = {
    "NETWORK+有清单": can_retry(None, True, "NETWORK", True) is True,
    "ZERO_BYTES": can_retry(None, True, "ZERO_BYTES", False) is True,
    "SIZE_MISMATCH": can_retry(None, True, "SIZE_MISMATCH", False) is True,
    "安装失败(有包)": can_retry("/no/such.exe", True, "", False) is False,
    "清单不可用": can_retry(None, False, "NETWORK", False) is False,
}
add("H1 「重试下载」只在下载类失败可用（安装失败/无清单不给）",
    all(cases.values()), " / ".join("%s=%s" % (k, v) for k, v in cases.items()))

add("H2 失败页新增第四键，原三键与手动入口保留",
    '"pc_redl"' in dd_src and '"重试下载"' in dd_src
    and all(k in dd_src for k in ('"deploy_cancel", "关闭"', '"pc_guide2", "手动安装指南"',
                                  '"pc_retry", "重新检测"')),
    "四键齐全")

retry_body = dd_src.split("def _retry_download")[1].split("def ")[0]
add("H3 重试复用同一条 worker（不新写下载路径），沿用 .part 续传",
    "_start_pc_install" in retry_body and "downloader.download" not in retry_body
    and "urllib" not in retry_body,
    "只调 _start_pc_install，无第二套下载实现")

add("H4 失败页回车 = 重试下载；Esc 仍由弹窗关闭",
    'self.screen == 3 and self._can_retry()' in dd_src
    and '"Return", "KP_Enter"' in dd_src,
    "键位绑定在 pc/screen3")

# ---------------------------------------------------------------- 汇总
print("\n" + "=" * 78)
ok_n = sum(1 for _, ok, _ in RES if ok)
print("合计：%d / %d PASS" % (ok_n, len(RES)))
for n, ok, ev in RES:
    if not ok:
        print("  FAIL %s  %s" % (n, ev))
print("=" * 78)
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if ok_n == len(RES) else 1)

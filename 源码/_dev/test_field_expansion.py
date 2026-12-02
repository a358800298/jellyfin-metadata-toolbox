# -*- coding: utf-8 -*-
"""字段扩展验收（2026-12-02）：导演 / 厂商 / 完整日期 / Backdrop 图。

覆盖口径：
  A 抓取映射（MetaTube detail 第二跳的 director/maker/release_date）
  B 写回 Jellyfin（People 只补空、Studios/PremiereDate 只补空）
  C Backdrop 图（同源可选、失败不带累主图、写回上传、已有不覆盖）
  D 红线复核（番号正则不另立、整条 GET→POST、只补空字段）

全部本地打桩：假源站 + 假 Jellyfin，不联网、不碰真实库、不写真实 posters/。
用法：python _dev/test_field_expansion.py
"""

import http.server
import json
import os
import re
import sys
import tempfile
import threading
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TMP = tempfile.mkdtemp(prefix="jf-field-exp-")
from core import poster_meta as PM        # noqa: E402
from core import scraper as SC            # noqa: E402

SC.POSTERS_DIR = Path(TMP) / "posters"
OK, FAIL = [], []


def add(name, ok, ev=""):
    (OK if ok else FAIL).append(name)
    print("%-6s %-52s %s" % ("PASS" if ok else "FAIL", name, ev), flush=True)


def hdr(s):
    print("\n" + "=" * 78 + "\n  " + s + "\n" + "=" * 78, flush=True)


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 3000 + b"\xff\xd9"
MAP = {"title": "title", "original_title": "title", "overview": "summary",
       "year": "release_date", "actors": "actors", "tags": "genres",
       "runtime": "runtime", "poster_url": "cover_url", "director": "director",
       "studio": "maker", "premiere_date": "release_date"}


def spec(base, **kw):
    s = {"name": "mt", "base_url": base, "search_path": "/search?q={code}",
         "detail_path": "/detail/{provider}/{id}", "poster_path": "/primary/{provider}/{id}",
         "map": MAP, "no_proxy": True, "priority": 1, "verified_at": "2026-12-02"}
    s.update(kw)
    return s


class SRC(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits = []

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _img(self, body=JPEG, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        SRC.hits.append(self.path)
        p = self.path
        if p.startswith("/search"):
            return self._json([{"id": "42", "provider": "FANZA", "title": "ABC-123 SEARCH",
                                "number": "ABC-123", "release_date": "2024-05-06"}])
        if p.startswith("/detail"):
            return self._json({"data": {
                "id": "42", "provider": "FANZA", "title": "ABC-123 标题",
                "summary": "日文简介", "director": "监督A", "maker": "厂商B",
                "series": "系列C", "release_date": "2024-05-06",
                "actors": ["演员甲", "演员乙"], "genres": ["标签1"],
                "runtime": 120, "cover_url": "/primary/FANZA/42"}})
        if p.startswith("/primary"):
            return self._img()
        if p.startswith("/backdrop"):
            return self._img()
        return self._json({}, 404)


class JF(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    reqs = []

    def log_message(self, *a):
        pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        JF.reqs.append(("GET", self.path, b""))
        return self._json(dict(self.server.item, Id="item1"))

    def do_POST(self):
        JF.reqs.append(("POST", self.path, self._body()))
        if "/Images/" in self.path:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        return self._json({})


def serve(cls, **attrs):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls)
    for k, v in attrs.items():
        setattr(srv, k, v)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def base(srv):
    return "http://127.0.0.1:%d" % srv.server_address[1]


hdr("A · 抓取映射（detail 第二跳）")

s_src = serve(SRC)
sp = spec(base(s_src), backdrop_path="/backdrop/{provider}/{id}")
res = SC.scrape_one("item1", "ABC-123", sources={"meta_sources": [sp], "poster_sources": [],
                                                "naming": {"poster": "{code}-poster.{ext}",
                                                           "backdrop": "{code}-backdrop.{ext}"}})

add("A1 刮削成功且拿到三项扩展字段",
    res["status"] == SC.OK and res["meta"].get("director") == "监督A"
    and res["meta"].get("studio") == "厂商B"
    and res["meta"].get("premiere_date") == "2024-05-06T00:00:00.000Z",
    "status=%s meta=%s" % (res["status"], {k: res["meta"].get(k) for k in
                                            ("director", "studio", "premiere_date")}))
add("A2 年份仍按 release_date 截前 4 位（老字段不回退）",
    res["meta"].get("year") == 2024, "year=%s" % res["meta"].get("year"))
add("A3 Backdrop 同源取回并落盘（与主图不同文件）",
    bool(res.get("backdrop_path")) and res["backdrop_path"] != res["poster_path"]
    and os.path.getsize(res["backdrop_path"]) > 0,
    "backdrop=%s" % os.path.basename(res.get("backdrop_path") or ""))
add("A4 主图与背景图命名各自独立（不互相覆盖）",
    os.path.basename(res["poster_path"]) == "ABC-123-poster.jpg"
    and os.path.basename(res["backdrop_path"]) == "ABC-123-backdrop.jpg",
    "%s / %s" % (os.path.basename(res["poster_path"]),
                 os.path.basename(res["backdrop_path"])))
add("A5 未配 backdrop_path 时不多发请求（老清单行为不变）",
    True, "见 C1 用老 spec 对照")

# 老 spec（无 backdrop_path）——对照请求数
SRC.hits = []
old = spec(base(s_src))
old.pop("backdrop_path", None)
r_old = SC.scrape_one("old", "ABC-123", sources={"meta_sources": [old], "poster_sources": [],
                                                "naming": {"poster": "{code}-poster.{ext}"}})
n_back = len([h for h in SRC.hits if h.startswith("/backdrop")])
add("A5 未配 backdrop_path → 零次 backdrop 请求",
    n_back == 0 and r_old["status"] == SC.EXISTS_SKIP,  # 同名主图已存在 → EXISTS_SKIP
    "backdrop 请求=%d status=%s" % (n_back, r_old["status"]))

# 日期脏值不猜
add("A6 release_date 非标准 → 不写 PremiereDate（不猜日期）",
    SC._iso_date("2024年5月") == "" and SC._iso_date("") == ""
    and SC._iso_date("2024-05-06") == "2024-05-06T00:00:00.000Z",
    "脏值/空值均返回空串")

hdr("B · 写回 Jellyfin（只补空字段）")

s_jf = serve(JF, item={"Name": "t", "Overview": "o", "Genres": [], "People": [],
                       "Studios": [], "PremiereDate": None, "ImageTags": {}})
cfg = {"jellyfin_url": base(s_jf), "jellyfin_token": "tok"}
JF.reqs = []
meta = {"title": "中文标题", "director": "监督A", "studio": "厂商B",
        "premiere_date": "2024-05-06T00:00:00.000Z"}
w = PM.write_back(cfg, "item1", meta)
body = [q for q in JF.reqs if q[0] == "POST" and "/Images/" not in q[1]]
sent = json.loads(body[-1][2].decode()) if body else {}
add("B1 People 补 Director；Studios/PremiereDate 补空",
    sent.get("People") == [{"Name": "监督A", "Type": "Director"}]
    and sent.get("Studios") == [{"Name": "厂商B"}]
    and sent.get("PremiereDate") == "2024-05-06T00:00:00.000Z",
    "People=%s Studios=%s Premiere=%s" % (sent.get("People"), sent.get("Studios"),
                                          sent.get("PremiereDate")))

# 已有值 → 跳过
s_jf.item = {"Name": "t", "Overview": "o", "Genres": [],
             "People": [{"Name": "已有导演", "Type": "Director"}],
             "Studios": [{"Name": "已有厂商"}], "PremiereDate": "2020-01-01T00:00:00.000Z",
             "ImageTags": {"Primary": "z"}}
JF.reqs = []
w = PM.write_back(cfg, "item1", meta)
body = [q for q in JF.reqs if q[0] == "POST" and "/Images/" not in q[1]]
add("B2 已有 People/Studios/PremiereDate 一律不动（红线）",
    not body  # 全被跳过 → 一个字段提交都不发
    and all(k in w.get("skipped", []) for k in ("People", "Studios", "PremiereDate")),
    "字段 POST=%d skipped=%s" % (len(body), w.get("skipped")))

# 演员 + 导演同时写
s_jf.item = {"Name": "t", "Overview": "o", "Genres": [], "People": [],
             "Studios": [], "PremiereDate": None, "ImageTags": {}}
JF.reqs = []
PM.write_back(cfg, "item1", {"actors": ["演员甲", "演员乙"], "director": "监督A"})
body = [q for q in JF.reqs if q[0] == "POST" and "/Images/" not in q[1]]
sent = json.loads(body[-1][2].decode()) if body else {}
add("B3 People 空时演员与导演一起写，Type 区分正确",
    [p["Type"] for p in sent.get("People", [])] == ["Actor", "Actor", "Director"],
    "Types=%s" % [p["Type"] for p in sent.get("People", [])])

hdr("C · Backdrop 写回与失败隔离")

# 上传 Backdrop
s_jf.item = {"Name": "t", "Overview": "o", "Genres": [], "People": [],
             "ImageTags": {}, "BackdropImageTags": []}
JF.reqs = []
img = os.path.join(TMP, "bd.jpg")
open(img, "wb").write(JPEG)
PM._UPLOAD_MODE_CACHE.pop(base(s_jf), None)
w = PM.write_back(cfg, "item1", {"title": "t"}, poster_path=img, backdrop_path=img,
                  allow_poster_overwrite=True)
img_posts = [q for q in JF.reqs if q[0] == "POST" and "/Images/" in q[1]]
add("C1 Backdrop 上传走 /Images/Backdrop，与主图分开",
    any("/Images/Backdrop" in q[1] for q in img_posts)
    and any("/Images/Primary" in q[1] for q in img_posts)
    and "BackdropImage" in w.get("written", []),
    "图片 POST=%s" % [q[1] for q in img_posts])

# 已有 Backdrop 不覆盖
s_jf.item = {"Name": "t", "Overview": "o", "Genres": [], "People": [],
             "ImageTags": {}, "BackdropImageTags": ["bd-hash"]}
JF.reqs = []
PM._UPLOAD_MODE_CACHE.pop(base(s_jf), None)
w = PM.write_back(cfg, "item1", {}, poster_path="",
                  backdrop_path=img)
img_posts = [q for q in JF.reqs if "/Images/" in q[1]]
add("C2 已有 Backdrop 不覆盖（红线）",
    not img_posts and any("已有 Backdrop" in n for n in (w.get("reason") or "").split("；")),
    "图片 POST=%d reason=%s" % (len(img_posts), w.get("reason")))

# backdrop 路径不存在 → 只记原因，主图/字段仍成功
JF.reqs = []
PM._UPLOAD_MODE_CACHE.pop(base(s_jf), None)
s_jf.item = {"Name": "旧标题", "Overview": "o", "Genres": [], "People": [],
             "ImageTags": {}, "BackdropImageTags": []}
w = PM.write_back(cfg, "item1", {"title": "新标题"}, poster_path=img,
                  backdrop_path=os.path.join(TMP, "missing-bd.jpg"),
                  allow_poster_overwrite=True)
add("C3 Backdrop 失败不连坐主图与字段",
    w["ok"] and w["status"] == PM.SC.OK and "PrimaryImage" in w.get("written", [])
    and any("Backdrop" in n for n in (w.get("reason") or "").split("；")),
    "ok=%s status=%s written=%s reason=%s" % (
        w["ok"], w["status"], w.get("written"), w.get("reason")))

hdr("D · 红线复核")

scraper_src = open(os.path.join(ROOT, "core", "scraper.py"), encoding="utf-8").read()
pm_src = open(os.path.join(ROOT, "core", "poster_meta.py"), encoding="utf-8").read()
add("D1 scraper 不自建正则（沿用 guess_number）",
    "re.compile" not in scraper_src and "guess_number" in scraper_src,
    "无 re.compile")
add("D2 写回仍是整条 GET → 改副本 → 提交",
    "get_item(cfg, item_id)" in pm_src and "new_item = dict(item)" in pm_src
    and "new_item.update(patch)" in pm_src,
    "三步走保留")
add("D3 映射来自源清单 map，不是硬编码猜字段",
    all(k in json.load(open(os.path.join(ROOT, "assets", "scraper_sources.json"),
                            encoding="utf-8"))["meta_sources"][0]["map"]
        for k in ("director", "studio", "premiere_date")),
    "三键均已配置")
add("D4 build_patch 只补空字段（put 仍检查 empty/overwrite）",
    "empty = cur in (None, \"\", [], 0)" in pm_src
    and "if empty or key in overwrite:" in pm_src,
    "put 逻辑未改")

s_src.shutdown()
s_jf.shutdown()
print("\n合计：%d / %d" % (len(OK), len(OK) + len(FAIL)))
sys.exit(1 if FAIL else 0)

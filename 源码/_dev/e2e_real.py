# -*- coding: utf-8 -*-
"""第 11 轮 · 真机端到端（真实 Jellyfin 库，一条真实条目）

流程严格按封板条件 4：
    真实库内取一条目 → 抓海报 + 元数据 → 落盘 → 写回 Jellyfin → 复验封面
然后**还原**：删掉本次上传的 Primary 图、把被补的字段写回原值，并逐项复验。

源站是本地伪造源（assets/scraper_sources.json 里没有真实源，本轮不猜站点）。
海报是程序生成的测试图，只用来验证「落盘 → 上传 → 服务端确实在发这张图」。

用法：<带 tkinter 的 python> _dev/e2e_real.py [--keep]
  --keep  保留上传的图（默认会还原）
"""

import hashlib
import http.server
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from PIL import Image, ImageDraw                       # noqa: E402

from core import poster_meta as PM                     # noqa: E402
from core import scraper as SC                         # noqa: E402
from paths import APP_DIR, POSTERS_DIR, ensure_runtime_dirs    # noqa: E402

KEEP = "--keep" in sys.argv
CODE = sys.argv[sys.argv.index("--code") + 1] if "--code" in sys.argv else ""
CFG_PATH = Path(os.path.expandvars(r"%LOCALAPPDATA%\JellyfinToolbox\config\user_settings.json"))


def say(tag, msg):
    print("[%-6s] %s" % (tag, msg), flush=True)


def jreq(cfg, method, path, body=None, ctype="application/json", raw=False):
    url = str(cfg["jellyfin_url"]).rstrip("/") + path
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"X-Emby-Token": str(cfg["jellyfin_token"]),
                                          "Accept": "application/json",
                                          "Content-Type": ctype})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(req, timeout=30) as r:
        payload = r.read()
        return r.status, (payload if raw else payload.decode("utf-8", "replace"))


# ---------------------------------------------------------------- 1) 选条目
cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
ensure_runtime_dirs()
say("STEP", "Jellyfin = %s" % cfg["jellyfin_url"])

q = urllib.parse.urlencode({"Recursive": "true", "IncludeItemTypes": "Movie", "Limit": "500",
                            "Fields": "ImageTags,Overview,Genres,People,Name,"
                                      "ProductionYear,RunTimeTicks"})
_, body = jreq(cfg, "GET", "/Items?" + q)
items = (json.loads(body) or {}).get("Items") or []
cand = [i for i in items if not (i.get("ImageTags") or {}).get("Primary")
        and (CODE and (i.get("Name") or "").startswith(CODE)
             or not CODE and SC.normalize_code(i.get("Name") or ""))]
if not cand:
    say("FAIL", "库里没有可用作端到端验证的条目（需无主图 + 名称含番号）")
    sys.exit(2)
item = cand[0]
IID = item["Id"]
ORIG = dict(item)
say("PICK", "%s | ItemId=%s | 主图=%s | 简介 %d 字 | 类型 %s"
    % (item.get("Name"), IID, bool((item.get("ImageTags") or {}).get("Primary")),
       len(item.get("Overview") or ""), item.get("Type")))
poster_local = POSTERS_DIR / ("%s-poster.jpg" % SC.normalize_code(item.get("Name") or ""))

# ---------------------------------------------------------------- 2) 本地伪造源
IMG_BYTES = None


def make_poster(code):
    img = Image.new("RGB", (420, 600), (18, 22, 30))
    d = ImageDraw.Draw(img)
    for y in range(600):
        d.line([(0, y), (420, y)], fill=(18 + y // 12, 22 + y // 18, 30 + y // 8))
    d.rounded_rectangle([24, 24, 396, 576], 18, outline=(124, 92, 255), width=3)
    d.text((48, 60), "COVER TEST", fill=(255, 255, 255))
    d.text((48, 96), code, fill=(160, 200, 255))
    d.text((48, 140), "JellyfinToolbox E2E", fill=(150, 160, 180))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


class FakeSrc(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        FakeSrc.hits.append(self.path)
        if self.path.startswith("/poster"):
            b = IMG_BYTES
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            try:
                self.wfile.write(b)
            except Exception:
                pass
            return
        if self.path.startswith("/search"):
            code = urllib.parse.parse_qs(self.path.split("?", 1)[1]).get("q", [""])[0]
            host = "http://127.0.0.1:%d" % self.server.server_address[1]
            payload = [{"title": code, "original_title": code,
                        "plot": "【端到端验证】本条简介由工具箱端到端脚本写入，验证后自动还原。",
                        "year": 2026, "actors": ["验证演员甲"], "genres": ["验证标签"],
                        "runtime": 90, "cover": host + "/poster.jpg"}]
            b = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            try:
                self.wfile.write(b)
            except Exception:
                pass
            return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()


IMG_BYTES = make_poster(SC.normalize_code(item.get("Name") or ""))
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSrc)
threading.Thread(target=srv.serve_forever, daemon=True).start()
SRC_BASE = "http://127.0.0.1:%d" % srv.server_address[1]
say("SRC", "本地伪造源 %s（不入 assets/scraper_sources.json）" % SRC_BASE)

sources = {"timeout": 5, "max_candidates": 8,
           "naming": {"dir": "posters", "poster": "{code}-poster.{ext}"},
           "meta_sources": [{"name": "e2e-local", "base_url": SRC_BASE,
                             "search_path": "/search?q={code}", "verified_at": "2026-11-30",
                             "priority": 1, "no_proxy": True,
                             "map": {"title": "title", "original_title": "original_title",
                                     "overview": "plot", "year": "year",
                                     "actors": "actors", "tags": "genres",
                                     "runtime": "runtime", "poster_url": "cover"}}],
           "poster_sources": []}

# ---------------------------------------------------------------- 3) 抓
stages = []
t0 = time.time()
res = SC.scrape_one(IID, item.get("Name") or "", sources=sources,
                    progress_cb=lambda s, d, t: stages.append(s))
say("SCRAPE", "status=%s 阶段=%s 耗时=%.1fs" % (res["status"],
                                             "→".join(dict.fromkeys(stages)), time.time() - t0))
say("SCRAPE", "落盘=%s (%d 字节) / meta 字段=%s"
    % (res["poster_path"], res["size"], sorted(k for k in res["meta"] if k != "code")))

ok_plan = res["status"] == SC.OK and os.path.isfile(res["poster_path"])
say("CHECK", "抓取通过=%s" % ok_plan)

# ---------------------------------------------------------------- 4) 写回 + 复验 + 还原
written_ok = served_ok = restored = False
touched = False
FIELDS = "Overview,Genres,Name,ProductionYear,People,RunTimeTicks,ImageTags"


def read_item():
    _, body = jreq(cfg, "GET", "/Items?Ids=%s&Fields=%s" % (IID, FIELDS))
    return json.loads(body)["Items"][0]


def do_restore():
    global restored
    try:
        st, _ = jreq(cfg, "DELETE", "/Items/%s/Images/Primary" % IID)
        say("RESTORE", "删除本次上传的主图 HTTP %s" % st)
    except urllib.error.HTTPError as e:
        say("RESTORE", "删除主图 HTTP %s" % e.code)
    keep = {k: ORIG.get(k) for k in ("Name", "Overview", "Genres", "People",
                                     "ProductionYear", "RunTimeTicks",
                                     "OriginalTitle")}
    try:
        st, _ = jreq(cfg, "POST", "/Items/%s" % IID, body=dict(ORIG, **keep))
        say("RESTORE", "字段写回原值 HTTP %s" % st)
        time.sleep(1.0)
        cur = read_item()
        restored = (not (cur.get("ImageTags") or {}).get("Primary")
                    and (cur.get("Overview") or "") == (ORIG.get("Overview") or "")
                    and (cur.get("Genres") or []) == (ORIG.get("Genres") or [])
                    and (cur.get("Name") or "") == (ORIG.get("Name") or ""))
        say("RESTORE", "复验还原：主图=%s / 名称=%s / 简介=%d 字 / Genres=%s → %s"
            % (bool((cur.get("ImageTags") or {}).get("Primary")),
               cur.get("Name"), len(cur.get("Overview") or ""),
               cur.get("Genres"), restored))
    except Exception as e:
        say("RESTORE", "还原失败：%s" % e)


try:
    touched = True
    w = PM.write_back(dict(cfg), IID, res["meta"], poster_path=res["poster_path"])
    say("WRITE", "ok=%s status=%s written=%s poster=%s reason=%s"
        % (w["ok"], w["status"], w["written"], w["poster"], (w["reason"] or "-")[:50]))
    written_ok = bool(w["ok"])

    cur = read_item()
    tags = (cur.get("ImageTags") or {})
    say("VERIFY", "ImageTags.Primary=%s / Overview=%d 字 / Genres=%s / Year=%s"
        % ((tags.get("Primary") or "-")[:12], len(cur.get("Overview") or ""),
           cur.get("Genres"), cur.get("ProductionYear")))

    if w["poster"] == "uploaded":
        local_sha = hashlib.sha256(open(res["poster_path"], "rb").read()).hexdigest()
        try:
            st, raw = jreq(cfg, "GET", "/Items/%s/Images/Primary?maxHeight=600" % IID,
                           raw=True)
            srv_sha = hashlib.sha256(raw).hexdigest()
            served_ok = st == 200 and len(raw) > 1000 and srv_sha == local_sha
            say("VERIFY", "取图 HTTP %s / %d 字节 / 与原图一致=%s / sha %s"
                % (st, len(raw), srv_sha == local_sha, srv_sha[:16]))
            out = Path(ROOT) / "preview" / "107-e2e-jellyfin-cover.jpg"
            out.write_bytes(raw)
            say("SHOT", "服务端返回的封面已存 %s" % out)
        except urllib.error.HTTPError as e:
            say("VERIFY", "取图失败 HTTP %s（服务端没挂上这张图）" % e.code)
    else:
        say("VERIFY", "封面未上传成功（poster=%s），跳过取图复验" % w["poster"])
except Exception as e:
    say("ERR", "写回/复验异常：%s" % e)
finally:
    if not KEEP and touched:
        do_restore()
    srv.shutdown()
    if poster_local.exists() and not KEEP:
        poster_local.unlink()
        say("CLEAN", "本地测试海报已删除：%s" % poster_local.name)

print("\n" + "=" * 70)
print("真机端到端：抓取=%s 元数据写回=%s 封面写回+出图=%s 还原=%s"
      % (ok_plan, written_ok, served_ok, restored if not KEEP else "跳过（--keep）"))
print("条目：%s（ItemId=%s）" % (item.get("Name"), IID))
print("=" * 70)
if ok_plan and written_ok and served_ok and (KEEP or restored):
    sys.exit(0)
if ok_plan and written_ok and (KEEP or restored):
    print("注意：封面没写进去 —— 服务端图片接口不可用（见 VERIFY），"
          "按 5.md 标注为「未做真机封面写回」。")
    sys.exit(3)
sys.exit(1)

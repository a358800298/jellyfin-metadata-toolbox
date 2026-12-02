# -*- coding: utf-8 -*-
"""
刮削器核心（第 11 轮 · 段 2/5）
================================
按番号抓「海报 + 文本元数据」，落盘到 posters/，把结果交给上层写回 Jellyfin。

三条不能踩的线（承 1.md / 2.md）：
  1) 番号解析复用 core.translate 的同一条正则（NUM_RE / guess_number），
     不另写一套 —— 界面行、断点、扫描、脚本必须同口径，否则勾一条刮另一条。
  2) 抓外网走**系统代理**；只有清单里显式标 no_proxy=true 的源才断代理。
     写本地 Jellyfin（127.0.0.1）是 poster_meta 的事，那里必须断代理 —— 两套别混。
  3) 宁缺毋滥：解析不出番号、或候选的番号与目标对不上，就 NOT_FOUND，
     不猜、不模糊搜、不拿占位图冒充；命中多条一律交回上层让用户选。

状态码
------
OK           图和元数据都拿到了
PARTIAL      有图无元数据 / 有元数据无图（上层按半边写回）
MULTI        命中多条候选，等用户选（指令枚举未列，但「不擅自挑一个」必须有状态）
NOT_FOUND    各源都没有，或番号对不上
NETWORK      各源都超时/连不上
CANCELLED    用户取消
ZERO_BYTES   图坏了（0 字节 / 长度不符 / 头签名不符），已删除
EXISTS_SKIP  同名海报已存在，默认不覆盖
"""

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from core import translate as TR
    from paths import POSTERS_DIR, resource_path
except ImportError:                                    # 直接跑脚本时的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import translate as TR
    from paths import POSTERS_DIR, resource_path

# ---------------------------------------------------------------- 状态码
OK = "OK"
PARTIAL = "PARTIAL"
MULTI = "MULTI"
NOT_FOUND = "NOT_FOUND"
NETWORK = "NETWORK"
CANCELLED = "CANCELLED"
ZERO_BYTES = "ZERO_BYTES"
EXISTS_SKIP = "EXISTS_SKIP"

# 进度阶段（3.md 的「解析 → 元数据 → 海报 → 落盘 → 完」）
STAGE_PARSE = "parse"
STAGE_META = "meta"
STAGE_POSTER = "poster"
STAGE_SAVE = "save"
STAGE_DONE = "done"
STAGES = (STAGE_PARSE, STAGE_META, STAGE_POSTER, STAGE_SAVE, STAGE_DONE)

SRC_REL = "assets/scraper_sources.json"
BLOCK = 1 << 16                 # 64KB：进度够密，又不至于把 UI 刷爆
READ_TIMEOUT = 15               # 单源超时（清单可覆盖）
MAX_JSON = 4 << 20              # 元数据响应上限 4MB，防对端返回大文件把内存打爆
MAX_POSTER = 32 << 20           # 海报上限 32MB，超出判坏图
EMIT_GAP = 0.1                  # 进度节流：≤10 次/秒
MAX_WORKERS = 4                 # 批量并发上限，防打爆源站
UA = "JellyfinToolbox/0.5 (+scraper)"


# ---------------------------------------------------------------- 异常 / 结果
class ScrapeError(Exception):
    """内部失败用异常表达（原因码 + 人话），scrape_one 负责折成状态，不冒到 UI。"""

    def __init__(self, code, message=""):
        Exception.__init__(self, message or code)
        self.code = code
        self.message = message or code


class ScrapeResult(dict):
    """既支持 r["status"] 也支持 r.status —— 上层两种写法都有人在用。"""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)


def new_result(item_id, code, status, **kw):
    out = ScrapeResult(item_id=str(item_id or ""), code=code or "",
                       poster_path="", backdrop_path="", meta={}, source_name="",
                       status=status, reason="", candidates=[], ext="", size=0,
                       stage=STAGE_DONE)
    out.update(kw)
    return out


# ---------------------------------------------------------------- 源清单
def _runtime_sources_file():
    """运行时覆盖文件：%LOCALAPPDATA%\\JellyfinToolbox\\scraper_sources.json。

    用户换源/加源只改这一个文件，不必重新打包（第 12 轮段 4 第 7 条）。
    不存在就返回 None，回落到包内的 assets/scraper_sources.json。
    """
    try:
        from paths import APP_DIR
        p = Path(APP_DIR) / os.path.basename(SRC_REL)
        return p if p.is_file() else None
    except Exception:
        return None


def _read_sources(path):
    """读一个清单文件；读不到/不是合法 JSON 对象都返回 None（交给上层回落）。"""
    try:
        if path is None or not os.path.isfile(str(path)):
            return None
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def load_sources():
    """读源清单：运行时覆盖文件优先，其次包内 assets/scraper_sources.json。

    都读不到返回空清单（不是崩，是「没配就是没有」→ 刮削降级手动）。
    """
    data = _read_sources(_runtime_sources_file())
    if data is None:
        try:
            data = _read_sources(resource_path(SRC_REL))
        except Exception:
            data = None
    if data is None:
        return {"meta_sources": [], "poster_sources": [], "timeout": READ_TIMEOUT,
                "max_candidates": 8, "naming": {"dir": "posters",
                                                "poster": "{code}-poster.{ext}"}}
    data.setdefault("meta_sources", [])
    data.setdefault("poster_sources", [])
    data.setdefault("timeout", READ_TIMEOUT)
    data.setdefault("max_candidates", 8)
    data.setdefault("naming", {"dir": "posters", "poster": "{code}-poster.{ext}"})
    return data


def _usable(spec):
    """一个源算不算「可用」：填了地址 + 标了实测日期。没标的源不参与，免得瞎猜。"""
    if not isinstance(spec, dict):
        return False
    if not str(spec.get("base_url") or "").strip():
        return False
    return bool(str(spec.get("verified_at") or "").strip())


def active_meta_sources(sources=None):
    src = sources if isinstance(sources, dict) else load_sources()
    items = [s for s in (src.get("meta_sources") or []) if _usable(s)]
    items.sort(key=lambda s: (int(s.get("priority") or 99), str(s.get("name") or "")))
    return items


def active_poster_sources(sources=None):
    src = sources if isinstance(sources, dict) else load_sources()
    items = [s for s in (src.get("poster_sources") or []) if _usable(s)]
    items.sort(key=lambda s: (int(s.get("priority") or 99), str(s.get("name") or "")))
    return items


# ---------------------------------------------------------------- 番号
def normalize_code(text):
    """归一为界面/断点/脚本同口径的番号（大写 + 单连字符）。

    唯一的解析实现点是 core.translate.guess_number（同一条 NUM_RE），这里只做转调，
    绝不另立正则 —— 否则「界面显示 ABC-123、实际查 abc_123」这种错位迟早出现。
    """
    src = str(text or "").strip()
    if not src:
        return ""
    try:
        return TR.guess_number(src, "") or ""
    except Exception:
        return ""


# ---------------------------------------------------------------- 网络
def build_opener(no_proxy=False):
    """外网抓取专用 opener（与探活相反）。

    默认 `ProxyHandler()` 空参 = 读系统/环境代理；只有清单显式 no_proxy=true 才断开。
    """
    handler = urllib.request.ProxyHandler({} if no_proxy else None)
    return urllib.request.build_opener(handler)


class _Progress(object):
    """进度节流：同一阶段 ≤10 次/秒；阶段切换必发（否则最后一步停在 99%）。"""

    def __init__(self, cb):
        self.cb = cb
        self.last = 0.0
        self.last_stage = ""

    def __call__(self, stage, done=0, total=1, force=False):
        if not self.cb:
            return
        now = time.monotonic()
        if not force and stage == self.last_stage and (now - self.last) < EMIT_GAP:
            return
        self.last = now
        self.last_stage = stage
        try:
            self.cb(stage, int(done), int(total))
        except Exception:
            pass                     # 回调是 UI 的，它炸了不能把抓取带下来


def _check_cancel(cancel_flag):
    try:
        return bool(cancel_flag and cancel_flag())
    except Exception:
        return False


def _get(opener, url, timeout, cancel_flag):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "*/*"})
    return opener.open(req, timeout=timeout)


def _fetch_json(opener, url, timeout, cancel_flag):
    """取一个 JSON。失败抛 ScrapeError；404/410 折成 NOT_FOUND 让上层降级。"""
    if _check_cancel(cancel_flag):
        raise ScrapeError(CANCELLED, "已取消")
    try:
        with _get(opener, url, timeout, cancel_flag) as r:
            raw = r.read(MAX_JSON + 1)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise ScrapeError(NOT_FOUND, "源返回 %s" % e.code)
        raise ScrapeError(NETWORK, "源返回 HTTP %s" % e.code)
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        raise ScrapeError(NETWORK, "连接失败：%s" % e)
    except Exception as e:
        raise ScrapeError(NETWORK, "抓取失败：%s" % e)
    if len(raw) > MAX_JSON:
        raise ScrapeError(NETWORK, "元数据响应超过 %d 字节，已放弃" % MAX_JSON)
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise ScrapeError(NOT_FOUND, "源返回的不是 JSON")


def _pick_list(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in ("items", "results", "data", "list"):
            v = payload.get(k)
            if isinstance(v, list):
                return v
        return [payload]
    return []


def _first_text(v):
    """字段可能是字符串或数组（不同源口径不一）；只取第一条文本。

    不在这里猜、不拼接：MetaTube 的 director/maker 本身就只有一个值，
    别的源真给了数组，取第一条比拼成一坨更不容易写错。
    """
    if isinstance(v, (list, tuple)):
        return str(v[0]).strip() if v else ""
    return str(v or "").strip()


def _iso_date(v):
    """MetaTube release_date（YYYY-MM-DD）→ Jellyfin PremiereDate。

    只认标准日期；非标准/空值返回空串，由上层跳过（宁缺毋滥，不猜日期）。
    这里用纯字符串切分，不引入正则引擎（seg11 A1 红线：本文件不自建正则）。
    """
    s = str(v or "").strip()[:10]
    if (len(s) == 10 and s[4:5] == "-" and s[7:8] == "-"
            and s[:4].isdigit() and s[5:7].isdigit() and s[8:10].isdigit()):
        return s + "T00:00:00.000Z"
    return ""


def _cand_from(raw, spec, code):
    """源返回的一条 → 标准候选 dict；番号对不上返回 None（宁缺毋滥）。"""
    if not isinstance(raw, dict):
        return None
    m = spec.get("map") or {}
    title = str(raw.get(m.get("title", "title")) or "").strip()
    orig = str(raw.get(m.get("original_title", "original_title")) or "").strip()
    # 番号校验：候选自报的番号（title/原文/自带 code 字段）必须与目标完全一致。
    # 只在解析不出时回退到「数字段出现在标题里」，仍然要求整段番号能解析回来。
    for txt in (raw.get("code"), raw.get("number"), title, orig):
        if txt and normalize_code(str(txt)) == code:
            break
    else:
        return None
    actors = raw.get(m.get("actors", "actors")) or []
    tags = raw.get(m.get("tags", "genres")) or raw.get(m.get("tags", "tags")) or []
    if isinstance(actors, str):
        actors = [s.strip() for s in actors.replace("，", ",").split(",") if s.strip()]
    if isinstance(tags, str):
        tags = [s.strip() for s in tags.replace("，", ",").split(",") if s.strip()]
    year = raw.get(m.get("year", "year")) or ""
    try:
        year = int(str(year)[:4]) if str(year).strip() else 0
    except Exception:
        year = 0
    runtime = raw.get(m.get("runtime", "runtime")) or 0
    try:
        runtime = int(runtime)
    except Exception:
        runtime = 0
    return {
        "source": str(spec.get("name") or ""),
        # 详情/同源取图要用的对端主键（MetaTube 系源才有，别的源留空即可）
        "provider": str(raw.get("provider") or ""),
        "ref_id": str(raw.get("id") or ""),
        "_raw": raw,
        "title": title,
        "original_title": orig or title,
        "overview": str(raw.get(m.get("overview", "overview")) or "").strip(),
        "year": year,
        "actors": [str(a) for a in actors][:30],
        "tags": [str(t) for t in tags][:30],
        "runtime": runtime,
        "poster_url": str(raw.get(m.get("poster_url", "poster_url")) or "").strip(),
        # 三项扩展字段：搜索结果没有，靠 detail_path 第二跳合并进 _raw 后才有。
        # 取不到就是空串，绝不拿番号/标题冒充。
        "director": _first_text(raw.get(m.get("director", "director"))),
        "studio": _first_text(raw.get(m.get("studio", "maker"))),
        "premiere_date": _iso_date(raw.get(m.get("premiere_date", "release_date"))),
    }


def _dedupe(cands):
    """同一部片子的多个镜像不算「多候选」。

    同一个番号在 FANZA / DAHLIA / JAV321 各有一条、标题只差引号的情况很常见；
    那是同一部片的不同镜像，按标题（去标点后前 12 字）判同，保留先到的那条。
    标题确实不同的才留成多条 → 上层弹窗让用户选（不擅自挑）。
    """
    out, seen = [], set()
    for c in cands:
        t = "".join(ch for ch in str(c.get("title") or "").lower() if ch.isalnum())
        if not t:
            out.append(c)
            continue
        key = t[:12]
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def _source_url(spec, code, key="search_path"):
    base = str(spec.get("base_url") or "").rstrip("/")
    path = str(spec.get(key) or "")
    if not base:
        return ""
    return base + path.replace("{code}", urllib.parse.quote(code, safe=""))


def _ref_url(spec, cand, key):
    """带 {provider}/{id} 的二次请求地址（详情 / 同源主图）。

    只给「搜索一次就返回全部字段」的源用不上这两个钩子：spec 里没写 key
    或候选里没有对端主键，就返回空串，调用方自然跳过 —— 不填即老行为。
    """
    base = str(spec.get("base_url") or "").rstrip("/")
    path = str(spec.get(key) or "")
    if not base or not path:
        return ""
    prov = str((cand or {}).get("provider") or "")
    rid = str((cand or {}).get("ref_id") or "")
    if "{provider}" in path or "{id}" in path:
        if not prov or not rid:
            return ""
        path = path.replace("{provider}", urllib.parse.quote(prov, safe=""))
        path = path.replace("{id}", urllib.parse.quote(rid, safe=""))
    return base + path


# ---------------------------------------------------------------- 海报落盘
def _ext_of(url, ctype=""):
    low = str(url or "").lower().split("?")[0]
    for e in (".jpeg", ".jpg", ".png", ".webp", ".gif"):
        if low.endswith(e):
            return "jpg" if e == ".jpeg" else e.lstrip(".")
    c = str(ctype or "").lower()
    if "jpeg" in c:
        return "jpg"
    if "png" in c:
        return "png"
    if "webp" in c:
        return "webp"
    return ""


def _head_ext(path):
    """图片头签名。不认识的返回空串 —— 由调用方判 ZERO_BYTES/损坏。"""
    try:
        with open(str(path), "rb") as f:
            head = f.read(16)
    except Exception:
        return ""
    if head[:2] == b"\xff\xd8":
        return "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return ""


def _existing_poster(code, naming=None, kind="poster"):
    """同名图是否已存在（任意扩展名）。默认不覆盖（红线 3）。

    kind=poster → 主图；kind=backdrop → 背景图。两套命名各自独立，
    免得补 backdrop 时把主图当成「已存在」跳过。
    """
    key = "poster" if kind == "poster" else "backdrop"
    fallback = "{code}-poster.{ext}" if kind == "poster" else "{code}-backdrop.{ext}"
    pattern = ((naming or {}).get(key) or fallback)
    prefix = pattern.replace("{code}", code).split("{ext}")[0]
    try:
        for p in POSTERS_DIR.glob(prefix + "*"):
            if p.is_file() and p.stat().st_size > 0:
                return str(p)
    except Exception:
        pass
    return ""


def _download_poster(opener, url, code, timeout, cancel_flag, naming=None, prog=None,
                     kind="poster"):
    """下图 → .part → 三重校验 → 原子改名。返回 (path, ext, size) 或抛 ScrapeError。"""
    key = "poster" if kind == "poster" else "backdrop"
    fallback = "{code}-poster.{ext}" if kind == "poster" else "{code}-backdrop.{ext}"
    target_prefix = ((naming or {}).get(key) or fallback)
    prefix = target_prefix.replace("{code}", code).split("{ext}")[0]
    try:
        POSTERS_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        raise ScrapeError(ZERO_BYTES, "建不了海报目录：%s" % e)

    part = POSTERS_DIR / ("." + prefix + "tmp.part")
    ext = ""
    declared = 0
    got = 0
    try:
        with _get(opener, url, timeout, cancel_flag) as r:
            declared = int(r.headers.get("Content-Length") or 0)
            ext = _ext_of(url, r.headers.get("Content-Type") or "")
            with open(str(part), "wb") as f:
                while True:
                    if _check_cancel(cancel_flag):
                        raise ScrapeError(CANCELLED, "已取消抓取")
                    try:
                        block = r.read(BLOCK)
                    except Exception as e:
                        raise ScrapeError(NETWORK, "读取中断：%s" % e)
                    if not block:
                        break
                    f.write(block)
                    got += len(block)
                    if got > MAX_POSTER:
                        raise ScrapeError(ZERO_BYTES, "图片超过 %d 字节，判坏图" % MAX_POSTER)
                    if prog:
                        prog(STAGE_POSTER, min(got, declared or got), declared or got)
                try:
                    f.flush()
                    os.fsync(f.fileno())
                except Exception:
                    pass
    except urllib.error.HTTPError as e:
        _safe_unlink(part)
        if e.code in (404, 410):
            raise ScrapeError(NOT_FOUND, "图源返回 %s" % e.code)
        raise ScrapeError(NETWORK, "图源返回 HTTP %s" % e.code)
    except ScrapeError:
        _safe_unlink(part)                 # 取消/中断都不留半截图
        raise ScrapeError(CANCELLED, "已取消") if False else _reraise()
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        _safe_unlink(part)
        raise ScrapeError(NETWORK, "下载海报失败：%s" % e)
    except Exception as e:
        _safe_unlink(part)
        raise ScrapeError(NETWORK, "下载海报失败：%s" % e)

    # ---- 三重守卫：>0 / Content-Length 相符 / 头签名认得
    try:
        size = os.path.getsize(str(part))
    except OSError as e:
        _safe_unlink(part)
        raise ScrapeError(ZERO_BYTES, "读不到落盘大小：%s" % e)
    if size <= 0:
        _safe_unlink(part)
        raise ScrapeError(ZERO_BYTES, "图片 0 字节，已删除（0 字节守卫）")
    if declared and size != declared:
        _safe_unlink(part)
        raise ScrapeError(ZERO_BYTES, "图片被截断：声明 %d 字节，实收 %d" % (declared, size))
    head = _head_ext(part)
    if not head:
        _safe_unlink(part)
        raise ScrapeError(ZERO_BYTES, "图片头签名不符（不是 JPEG/PNG/WEBP），已删除")
    ext = head or ext or "jpg"

    final = POSTERS_DIR / (prefix + ext)
    try:
        os.replace(str(part), str(final))
    except Exception as e:
        _safe_unlink(part)
        raise ScrapeError(ZERO_BYTES, "落盘改名失败：%s" % e)
    return str(final), ext, size


def _reraise():
    import sys
    exc = sys.exc_info()[1]
    raise exc


def _safe_unlink(p):
    try:
        if p and Path(str(p)).exists():
            Path(str(p)).unlink()
    except Exception:
        pass


# ---------------------------------------------------------------- 单条刮削
def scrape_one(item_id, code, sources=None, progress_cb=None, cancel_flag=None,
               pick=None):
    """刮一条。

    item_id  Jellyfin ItemId（原样带回，写回要靠它精确命中）
    code     番号或含番号的名称（内部走 normalize_code 归一）
    sources  已加载的清单 dict；None 则读 assets/scraper_sources.json
    pick     多候选时用户选定的下标（0 起）；None 表示不替用户挑
    """
    src = sources if isinstance(sources, dict) else load_sources()
    timeout = float(src.get("timeout") or READ_TIMEOUT)
    naming = src.get("naming") or {"dir": "posters", "poster": "{code}-poster.{ext}"}
    max_cand = int(src.get("max_candidates") or 8)
    prog = _Progress(progress_cb)

    prog(STAGE_PARSE, 0, 1, force=True)
    norm = normalize_code(code)
    if not norm:
        prog(STAGE_DONE, 1, 1, force=True)
        return new_result(item_id, "", NOT_FOUND,
                          reason="解析不出番号，不猜也不模糊搜（请先修正文件名）")
    prog(STAGE_PARSE, 1, 1, force=True)

    metas = active_meta_sources(src)
    posters = active_poster_sources(src)
    if not metas and not posters:
        prog(STAGE_DONE, 1, 1, force=True)
        return new_result(item_id, norm, NOT_FOUND,
                          reason="未配置刮削源：assets/scraper_sources.json 里还没有"
                                 "填 base_url + verified_at")

    # ---- 元数据：主源 → 备用源，逐级降级；CANCELLED 直接断，不降级
    candidates = []
    net_errs = []
    hit_src = ""
    for i, spec in enumerate(metas):
        if _check_cancel(cancel_flag):
            prog(STAGE_DONE, 1, 1, force=True)
            return new_result(item_id, norm, CANCELLED, reason="已取消")
        prog(STAGE_META, i, max(len(metas), 1), force=True)
        url = _source_url(spec, norm, "search_path")
        if not url:
            continue
        opener = build_opener(bool(spec.get("no_proxy")))
        try:
            payload = _fetch_json(opener, url, timeout, cancel_flag)
        except ScrapeError as e:
            if e.code == CANCELLED:
                prog(STAGE_DONE, 1, 1, force=True)
                return new_result(item_id, norm, CANCELLED, reason=e.message)
            if e.code == NETWORK:
                net_errs.append("%s：%s" % (spec.get("name"), e.message))
            continue                     # NOT_FOUND / 坏 JSON → 切下一源
        picked = []
        for raw in _pick_list(payload):
            c = _cand_from(raw, spec, norm)
            if c:
                picked.append(c)
            if len(picked) >= max_cand:
                break
        if picked:
            candidates = _dedupe(picked)
            hit_src = str(spec.get("name") or "")
            break
    prog(STAGE_META, len(metas), max(len(metas), 1), force=True)

    if not candidates:
        # 有图源也可能单独给图（元数据全灭时仍可只补封面）
        has_poster_source = bool(posters)
        if not has_poster_source:
            prog(STAGE_DONE, 1, 1, force=True)
            if net_errs:
                return new_result(item_id, norm, NETWORK,
                                  reason="；".join(net_errs[:2]))
            return new_result(item_id, norm, NOT_FOUND,
                              reason="各源均未找到该番号")

    # ---- 多候选：交回上层，不擅自挑（红线 3）
    if len(candidates) > 1 and pick is None:
        prog(STAGE_DONE, 1, 1, force=True)
        return new_result(item_id, norm, MULTI, source_name=hit_src,
                          candidates=candidates,
                          reason="命中 %d 条候选，等用户选择" % len(candidates))

    cand = {}
    if candidates:
        idx = 0 if pick is None else int(pick)
        if idx < 0 or idx >= len(candidates):
            prog(STAGE_DONE, 1, 1, force=True)
            return new_result(item_id, norm, NOT_FOUND, reason="候选项下标越界")
        cand = dict(candidates[idx])
        hit_src = cand.get("source") or hit_src

    # 命中源（后面详情补充与同源取图都要按它的 no_proxy/地址走）
    hit_spec = {}
    for s in metas:
        if str(s.get("name") or "") == hit_src:
            hit_spec = s
            break
    if not hit_spec and metas:
        hit_spec = metas[0]

    # ---- 可选的第二跳：搜索只给概要、详情才给简介/类型/时长的源（MetaTube 系）
    # 未配 detail_path 的源完全不受影响；详情失败只降级，不影响海报。
    durl = _ref_url(hit_spec, cand, "detail_path") if cand else ""
    if durl:
        try:
            dp = _fetch_json(build_opener(bool(hit_spec.get("no_proxy"))), durl,
                             timeout, cancel_flag)
            d = dp.get("data") if isinstance(dp, dict) else None
            if isinstance(d, dict):
                merged = dict(cand.get("_raw") or {})
                merged.update(d)
                c2 = _cand_from(merged, hit_spec, norm)
                if c2:
                    cand = c2
        except ScrapeError as e:
            if e.code == CANCELLED:
                prog(STAGE_DONE, 1, 1, force=True)
                return new_result(item_id, norm, CANCELLED, reason=e.message)
            # 详情拿不到就用手上这份（通常还有标题/演员/封面）

    meta = {k: cand.get(k) for k in ("title", "original_title", "overview", "year",
                                     "actors", "tags", "runtime", "director",
                                     "studio", "premiere_date") if cand.get(k)}
    meta["code"] = norm
    # 「有没有元数据」只看真实字段，不看 code —— code 是每条都有的，
    # 拿它当判据会让「只有图、没有标题/简介」被误判成 OK（PARTIAL 就永远出不来）。
    has_meta = len([k for k in meta if k != "code"]) > 0

    # ---- 海报：同名已存在 → EXISTS_SKIP（不覆盖）
    existing = _existing_poster(norm, naming)
    if existing:
        prog(STAGE_DONE, 1, 1, force=True)
        status = OK if has_meta else PARTIAL
        return new_result(item_id, norm, EXISTS_SKIP, poster_path=existing,
                          meta=meta, source_name=hit_src, status_extra=status,
                          size=os.path.getsize(existing) if os.path.exists(existing) else 0,
                          reason="同名海报已存在，默认不覆盖")

    # 图 URL 三档：
    #  ① 命中源的「同源主图」接口（{provider}/{id}）—— 图中转由对端代取，
    #     no_proxy 跟该源一致；本地后端就是靠这条绕开站点直连限制。
    #  ② 候选自带的绝对图地址 —— 第三方 CDN，一律走系统代理。
    #  ③ 独立图源模板（按番号拼）。
    attempts = []
    same_host = _ref_url(hit_spec, cand, "poster_path") if cand else ""
    if same_host:
        attempts.append((same_host, bool(hit_spec.get("no_proxy"))))
    if cand.get("poster_url"):
        attempts.append((cand.get("poster_url"), False))
    for spec in posters:
        u = _source_url(spec, norm, "path")
        if u:
            attempts.append((u, bool(spec.get("no_proxy"))))

    if not attempts:
        prog(STAGE_DONE, 1, 1, force=True)
        if has_meta:
            return new_result(item_id, norm, PARTIAL, meta=meta, source_name=hit_src,
                              reason="拿到元数据，但没有任何可用图源")
        return new_result(item_id, norm, NOT_FOUND, reason="没有任何可用图源")

    last = ""
    zp = ""
    for i, (url, np_) in enumerate(attempts):
        if _check_cancel(cancel_flag):
            prog(STAGE_DONE, 1, 1, force=True)
            return new_result(item_id, norm, CANCELLED, meta=meta, reason="已取消")
        opener = build_opener(np_)
        try:
            path, ext, size = _download_poster(opener, url, norm, timeout,
                                               cancel_flag, naming, prog)
        except ScrapeError as e:
            if e.code == CANCELLED:
                prog(STAGE_DONE, 1, 1, force=True)
                return new_result(item_id, norm, CANCELLED, meta=meta, reason=e.message)
            last = e.message
            if e.code == ZERO_BYTES:
                zp = e.message
            continue                     # 坏图/超时 → 切下一个图源，不「图坏也写盘」
        # ---- Backdrop（可选）：只有源清单显式配了 backdrop_path 才取，失败不影响主图状态。
        # 不配就完全不多发一个请求 —— 老清单/测试源的行为逐字节不变。
        backdrop_path = ""
        burl = _ref_url(hit_spec, cand, "backdrop_path") if cand else ""
        if burl:
            try:
                bpath, _bext, _bsize = _download_poster(
                    build_opener(bool(hit_spec.get("no_proxy"))), burl, norm,
                    timeout, cancel_flag, naming, None, kind="backdrop")
                backdrop_path = bpath
            except ScrapeError as e:
                if e.code == CANCELLED:
                    prog(STAGE_DONE, 1, 1, force=True)
                    return new_result(item_id, norm, CANCELLED, meta=meta, reason=e.message)
                # 背景图坏/404/超时 → 只当没拿到，绝不带累已成功的海报与元数据

        prog(STAGE_SAVE, 0, 1, force=True)
        prog(STAGE_SAVE, 1, 1, force=True)
        prog(STAGE_DONE, 1, 1, force=True)
        return new_result(item_id, norm, OK if has_meta else PARTIAL, poster_path=path,
                          backdrop_path=backdrop_path, meta=meta, source_name=hit_src,
                          ext=ext, size=size,
                          reason="" if has_meta else "只有海报，没有元数据")

    prog(STAGE_DONE, 1, 1, force=True)
    if zp:
        return new_result(item_id, norm, ZERO_BYTES, meta=meta, source_name=hit_src,
                          reason=zp)
    return new_result(item_id, norm, NETWORK if has_meta else NOT_FOUND, meta=meta,
                      source_name=hit_src, reason=last or "图源均失败")


# ---------------------------------------------------------------- 批量
def scrape_batch(rows, sources=None, progress_cb=None, cancel_flag=None, picks=None):
    """批量刮削：并发 ≤4，每条独立状态，一条失败不连坐其他。

    rows   [{... "id"/"item_id", "no"/"code" ...}]
    picks  {番号: 候选下标} —— 用户在候选窗里选过的
    返回按输入顺序排列的 ScrapeResult 列表（永不抛）。
    """
    rows = list(rows or [])
    if not rows:
        return []
    picks = picks or {}
    src = sources if isinstance(sources, dict) else load_sources()
    out = [None] * len(rows)
    total = len(rows)
    done = [0]
    lock = threading.Lock()

    def work(i, row):
        iid = row.get("id") or row.get("item_id") or ""
        code = row.get("no") or row.get("code") or row.get("name") or ""
        try:
            r = scrape_one(iid, code, sources=src, cancel_flag=cancel_flag,
                           pick=picks.get(normalize_code(code)))
        except Exception as e:            # 兜底：绝不把异常扔给 UI
            r = new_result(iid, normalize_code(code), NETWORK,
                           reason="刮削异常：%s" % e)
        out[i] = r
        with lock:
            done[0] += 1
            if progress_cb:
                try:
                    progress_cb(done[0], total, r)
                except Exception:
                    pass

    workers = max(1, min(MAX_WORKERS, total))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, row in enumerate(rows):
            pool.submit(work, i, row)
    return [r for r in out if r is not None]


# ---------------------------------------------------------------- 自检
def probe_sources(sources=None, timeout=3.0):
    """给界面/自检用：各源是否可用（不抓内容，只看配置齐不齐）。"""
    src = sources if isinstance(sources, dict) else load_sources()
    metas = src.get("meta_sources") or []
    posters = src.get("poster_sources") or []
    return {
        "configured": len(active_meta_sources(src)) + len(active_poster_sources(src)),
        "declared": len(metas) + len(posters),
        "meta": [s.get("name") for s in active_meta_sources(src)],
        "poster": [s.get("name") for s in active_poster_sources(src)],
    }

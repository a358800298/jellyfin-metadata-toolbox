# -*- coding: utf-8 -*-
"""
元数据 → Jellyfin 写回（第 11 轮 · 段 2/5）
==========================================
只干两件事：把文本元数据补进条目、把海报图挂成 Primary 图。

三条防线（1.md / 2.md 红线 3 的落地）：
  1) 已有主图默认**不覆盖**（用户手改的封面最贵，宁可少写一次）；
  2) 只补「空字段」，用户已填的内容一律不动；要覆盖必须由调用方显式声明字段名；
  3) 写前先 GET 现状，三步走（GET 原值 → 本地构造 → 提交），不做盲覆盖。

代理口径（与 scraper 相反，别混）：
  · 这里所有请求都打 127.0.0.1 / 局域网 Jellyfin —— 一律 ProxyHandler({}) 断代理；
  · 外网抓图是 core/scraper.py 的事，那边走系统代理。

接口口径说明（与指令原文的差异，实测优先）：
  · Jellyfin 各版本对 POST /Items/{id}/Images/{type} 的请求体口径不一致：
    10.9+/12.x 要「纯 Base64 文本」，旧版收原始字节。这里 base64 优先、raw 兜底，
    按服务端实际响应记住可用模式，不按界面显示的「版本」猜。multipart 一律不用。
  · 指令写「PUT 写元数据」—— Jellyfin 官方是 POST /Items/{id}；这里 POST 为主，
    遇 404/405 再退回 PUT，两种服务端都能过。
"""

import base64
import json
import mimetypes
import os
import re
import socket
import urllib.error
import urllib.request

try:
    from core import scraper as SC
except ImportError:
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import scraper as SC

TIMEOUT = 10.0
POSTER_TIMEOUT = 30.0
TICKS_PER_MIN = 60 * 10 ** 7        # Jellyfin 的 RunTimeTicks 是 100ns 单位

# 标准元数据键 → Jellyfin 字段名
FIELD_MAP = {
    "title": "Name",
    "original_title": "OriginalTitle",
    "overview": "Overview",
    "year": "ProductionYear",
    "actors": "People",
    "tags": "Genres",
    "runtime": "RunTimeTicks",
    # 三项扩展：MetaTube detail 第二跳才给，取不到就是空、不写
    "director": "People",
    "studio": "Studios",
    "premiere_date": "PremiereDate",
}
GET_FIELDS = ("Overview,Name,OriginalTitle,ProductionYear,Genres,People,"
              "Studios,PremiereDate,RunTimeTicks,ImageTags,BackdropImageTags,Path")

# ---------------------------------------------------------------- 第 13 轮 · 标题
# 番号口径与 core/translate.guess_number、两个翻译脚本里的 NUM 是同一条正则，
# 三处必须一致 —— _dev/test_seg13.py 会把它们放在一起比对，防止悄悄分叉。
CODE_RE = re.compile(r"(\d{0,3}[A-Za-z]{2,6})[-_ ]?(\d{2,5})")
KANA_RE = re.compile(r"[\u3040-\u30ff]")


def split_code(title):
    """把标题拆成 (番号, 余下标题)。

    'SSNI-667 あいう' → ('SSNI-667', 'あいう')
    '91CM-108 标题'   → ('91CM-108', '标题')    # 数字前缀不丢
    '没有番号'        → ('', '没有番号')
    """
    t = (title or "").strip()
    m = CODE_RE.search(t)
    if not m:
        return "", t
    code = "%s-%s" % (m.group(1).upper(), m.group(2))
    rest = (t[:m.start()] + " " + t[m.end():])
    rest = re.sub(r"^[\s\-_:：·]+|[\s\-_:：·]+$", "", rest)
    rest = re.sub(r"\s{2,}", " ", rest).strip()
    return code, rest


def compose_title(orig_title, cn_title):
    """{番号} {中文标题}；没有番号就只留中文。"""
    code, _rest = split_code(orig_title)
    cn = (cn_title or "").strip()
    return ("%s %s" % (code, cn)).strip() if code else cn


def title_needs_translation(title):
    """番号后面那段还含假名才需要翻 —— 中文/英文标题不重翻。"""
    _code, rest = split_code(title)
    return bool(rest and KANA_RE.search(rest))


def _item_url(cfg, item_id, tail=""):
    base = str(cfg.get("jellyfin_url") or "").rstrip("/")
    return "%s/Items/%s%s" % (base, item_id, tail)


def _opener():
    """本地写接口必须断代理 —— 系统代理会把 127.0.0.1 的请求也带走。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _headers(cfg, ctype=None):
    h = {"Accept": "application/json",
         "X-Emby-Token": str(cfg.get("jellyfin_token") or "")}
    if ctype:
        h["Content-Type"] = ctype
    return h


def _result(ok, status, **kw):
    out = {"ok": bool(ok), "status": status, "written": [], "poster": "",
           "reason": "", "item_id": "", "skipped": []}
    out.update(kw)
    return out


# ---------------------------------------------------------------- 读现状
def get_item(cfg, item_id, timeout=TIMEOUT):
    """GET 一个条目。返回 (item|None, err_str)。

    两跳：标准口径是 `GET /Items/{id}`；但实测有服务端（12.4 的影视库）这条
    路由直接 400，只认批量 `GET /Items?Ids=`。两条都试，返回同一种 dict ——
    不因为服务端实现差异就让整条写回链路失败。
    """
    base = str(cfg.get("jellyfin_url") or "").rstrip("/")
    urls = [_item_url(cfg, item_id) + "?Fields=" + GET_FIELDS,
            "%s/Items?Ids=%s&Fields=%s" % (base, item_id, GET_FIELDS)]
    errs = []
    for i, url in enumerate(urls):
        try:
            req = urllib.request.Request(url, headers=_headers(cfg))
            with _opener().open(req, timeout=timeout) as r:
                data = json.loads(r.read(4 << 20).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            errs.append("HTTP %s" % e.code)
            if e.code not in (400, 404, 405):
                return None, "Jellyfin 返回 HTTP %s" % e.code
            continue                       # 换下一条路由
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            return None, "连不上 Jellyfin：%s" % e
        except Exception as e:
            return None, "读条目失败：%s" % e
        if isinstance(data, dict) and isinstance(data.get("Items"), list):
            data = (data["Items"] or [{}])[0]
        if isinstance(data, dict) and data.get("Id"):
            return data, ""
        errs.append("第 %d 跳返回结构不认识" % (i + 1))
    return None, "读条目失败：%s" % "；".join(errs)


def has_primary_image(item):
    tags = (item or {}).get("ImageTags") or {}
    try:
        return bool(tags.get("Primary"))
    except Exception:
        return False


# ---------------------------------------------------------------- 字段映射
def build_patch(meta, item, overwrite=()):
    """构造要写的字段。

    默认只补空字段（overwrite 为空）：用户已写的简介/标题一个字都不动。
    Genres 走并集（补标签不会删已有标签）；People 只在原来为空时写
    （整体覆盖 People 会把导演/编剧一起冲掉，风险太大）。
    """
    meta = dict(meta or {})
    item = dict(item or {})
    overwrite = set(overwrite or ())
    patch, skipped = {}, []

    def put(key, val):
        if val in (None, "", [], 0):
            return
        cur = item.get(key)
        empty = cur in (None, "", [], 0)
        if empty or key in overwrite:
            patch[key] = val
        else:
            skipped.append(key)

    put("Name", str(meta.get("title") or "").strip())
    put("OriginalTitle", str(meta.get("original_title") or "").strip())
    put("Overview", str(meta.get("overview") or "").strip())

    try:
        year = int(meta.get("year") or 0)
    except Exception:
        year = 0
    if year > 1900:
        put("ProductionYear", year)

    try:
        mins = int(meta.get("runtime") or 0)
    except Exception:
        mins = 0
    if mins > 0:
        put("RunTimeTicks", mins * TICKS_PER_MIN)

    tags = [str(t).strip() for t in (meta.get("tags") or []) if str(t).strip()]
    if tags:
        cur = [str(t) for t in (item.get("Genres") or [])]
        merged = cur + [t for t in tags if t not in cur]
        if merged != cur:                      # 只加不减
            patch["Genres"] = merged

    actors = [str(a).strip() for a in (meta.get("actors") or []) if str(a).strip()]
    director = str(meta.get("director") or "").strip()
    if (actors or director) and not (item.get("People") or []):
        # People 原来为空才写：演员 + 导演一起写进去。
        # 原来有人（哪怕只有一个演员）就整体不动 —— E3 红线：不能冲掉已有导演/演员。
        people = [{"Name": a, "Type": "Actor"} for a in actors[:20]]
        if director:
            people.append({"Name": director, "Type": "Director"})
        patch["People"] = people
    elif (actors or director):
        skipped.append("People")

    # 厂商 → Jellyfin Studios（数组对象，只补空、不覆盖）
    studio = str(meta.get("studio") or "").strip()
    if studio and not (item.get("Studios") or []):
        patch["Studios"] = [{"Name": studio}]
    elif studio:
        skipped.append("Studios")

    # 完整日期 → Jellyfin PremiereDate（ISO 8601，由 scraper 归一后传入）
    premiere = str(meta.get("premiere_date") or "").strip()
    if premiere and not item.get("PremiereDate"):
        patch["PremiereDate"] = premiere
    elif premiere:
        skipped.append("PremiereDate")

    return patch, skipped


# ---------------------------------------------------------------- 写
def _update_item(cfg, item_id, item, timeout=TIMEOUT):
    """把整条 item 提交回去。POST 为主，404/405 退回 PUT（两种服务端都覆盖）。"""
    body = json.dumps(item).encode("utf-8")
    urls = [(_item_url(cfg, item_id), "POST"), (_item_url(cfg, item_id), "PUT")]
    last = ""
    for url, method in urls:
        try:
            req = urllib.request.Request(url, data=body, method=method,
                                         headers=_headers(cfg, "application/json"))
            with _opener().open(req, timeout=timeout) as r:
                r.read(1024)
            return True, ""
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
            if e.code in (404, 405, 400):
                continue                      # 换一种方法再试
            return False, last
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            return False, "连不上 Jellyfin：%s" % e
        except Exception as e:
            return False, "提交失败：%s" % e
    return False, last or "服务端拒绝"


# 同一台 Jellyfin 只需探测一次：第一次成功后记住 body 口径，后续直接走可用模式。
# 切换面板改地址后 key 自然会变，不会串台。
_UPLOAD_MODE_CACHE = {}
_VERSION_CACHE = {}


def server_version(cfg, timeout=5.0):
    """读 Jellyfin 版本（公开接口，不需要 token）；失败返回空串，不影响上传。"""
    base = str(cfg.get("jellyfin_url") or "").rstrip("/")
    if not base:
        return ""
    if base in _VERSION_CACHE:
        return _VERSION_CACHE[base]
    ver = ""
    try:
        req = urllib.request.Request(base + "/System/Info/Public",
                                     headers={"Accept": "application/json"})
        with _opener().open(req, timeout=timeout) as r:
            info = json.loads(r.read(200000).decode("utf-8", "replace"))
        ver = str(info.get("Version") or "")
    except Exception:
        ver = ""
    _VERSION_CACHE[base] = ver
    return ver


def upload_poster(cfg, item_id, poster_path, timeout=POSTER_TIMEOUT,
                  image_type="Primary"):
    """挂图片，自动适配 Jellyfin 版本；默认 Primary，可传 Backdrop。

    口径（v12.4 实测 + 官方文档）：
      · 12.x / 10.9+：body = 纯 Base64 文本，Jellyfin 内部 FromBase64Transform 解码；
        直接发原始 JPEG 会 500 FormatException，并在媒体目录留下 0 字节 folder.jpg。
      · 旧版：body = 原始图片字节。
    这里 base64 优先、raw 兜底；成功后按 base URL 缓存，失败原因写全，便于界面直接看。
    """
    path = str(poster_path or "")
    label = "海报" if image_type == "Primary" else image_type
    if not os.path.isfile(path):
        return False, "%s文件不存在：%s" % (label, path)
    try:
        with open(path, "rb") as f:
            data = f.read()
    except Exception as e:
        return False, "读%s失败：%s" % (label, e)
    if not data:
        return False, "%s 0 字节，拒绝上传（0 字节守卫）" % label

    ctype = mimetypes.guess_type(path)[0] or "image/jpeg"
    base = str(cfg.get("jellyfin_url") or "").rstrip("/")
    url = _item_url(cfg, item_id, "/Images/%s" % image_type)
    ver = server_version(cfg)
    vtext = ("Jellyfin %s" % ver) if ver else "Jellyfin（版本未读到）"

    cached = _UPLOAD_MODE_CACHE.get(base)
    modes = [cached, "base64" if cached == "raw" else "raw"] if cached else ["base64", "raw"]
    attempts = []
    opener = _opener()
    for mode in modes:
        body = base64.b64encode(data) if mode == "base64" else data
        try:
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers=_headers(cfg, ctype))
            with opener.open(req, timeout=timeout) as r:
                r.read(1024)
            _UPLOAD_MODE_CACHE[base] = mode
            return True, "%s · %s · /Items/%s/Images/%s · %d 字节" % (
                vtext, mode, item_id, image_type, len(data))
        except urllib.error.HTTPError as e:
            snippet = ""
            try:
                snippet = (e.read(200) or b"").decode("utf-8", "replace").strip()
            except Exception:
                pass
            attempts.append("%s→HTTP %s%s" % (
                mode, e.code, ("（%s）" % snippet[:80]) if snippet else ""))
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            attempts.append("%s→%s" % (mode, e))
        except Exception as e:
            attempts.append("%s→%s" % (mode, e))

    return False, ("上传图片失败（%s）：%s · %s · %s；本地图 %d 字节 · %s"
                   % (image_type, vtext, url, "；".join(attempts), len(data), path))


def write_back(cfg, item_id, meta, poster_path="", overwrite=(), allow_poster_overwrite=False,
               backdrop_path=""):
    """把一条刮削结果写回 Jellyfin。

    返回 dict(ok, status, written, poster, reason, skipped)。
    status ∈ OK / PARTIAL / EXISTS_SKIP / NETWORK / NOT_FOUND
    永不抛 —— 失败只标本条态，不连坐（红线 2）。

    backdrop_path 是可选背景图：失败只记原因，绝不连坐已成功的字段与主图。
    """
    if not item_id:
        return _result(False, SC.NOT_FOUND, reason="没有 ItemId，无法写回（不退化为模糊匹配）")
    cfg = dict(cfg or {})              # 坏输入只返回状态，绝不抛给 UI

    item, err = get_item(cfg, item_id)
    if item is None:
        return _result(False, SC.NETWORK, item_id=str(item_id),
                       reason=err or "读不到条目")

    patch, skipped = build_patch(meta, item, overwrite)
    written, poster_state, notes = [], "", []

    # ---- 元数据先写：GET 原值 → 改副本 → 提交（三步走，失败就停在字段这一步）
    # 顺序是有意的：图先传、字段后失败，会留下「封面换了、文字没进去」的半截条目，
    # 而上传过的图没法干净回滚。先写字段，字段没成就一行都不动图。
    if patch:
        new_item = dict(item)
        new_item.update(patch)
        ok, msg = _update_item(cfg, item_id, new_item)
        if ok:
            written.extend(sorted(patch.keys()))
        else:
            return _result(False, SC.NETWORK, item_id=str(item_id),
                           reason="字段提交失败：%s（封面未动）" % msg, skipped=skipped)

    # ---- 海报：默认不覆盖已有主图（红线 3 第一条防线）
    if poster_path:
        if has_primary_image(item) and not allow_poster_overwrite:
            poster_state = SC.EXISTS_SKIP
            notes.append("已有主图，未覆盖")
        else:
            ok, msg = upload_poster(cfg, item_id, poster_path)
            if ok:
                poster_state = "uploaded"
                written.append("PrimaryImage")
            else:
                poster_state = SC.NETWORK
                notes.append(msg)

    # ---- Backdrop：可选，失败只记原因，不改字段/主图的成功状态
    if backdrop_path:
        btags = item.get("BackdropImageTags") or []
        if btags and not allow_poster_overwrite:
            notes.append("已有 Backdrop，未覆盖")
        else:
            bok, bmsg = upload_poster(cfg, item_id, backdrop_path,
                                      image_type="Backdrop")
            if bok:
                written.append("BackdropImage")
            else:
                notes.append(bmsg)

    if written:
        status = SC.OK if poster_state in ("uploaded", SC.EXISTS_SKIP, "") else SC.PARTIAL
        return _result(True, status, item_id=str(item_id), written=written,
                       poster=poster_state, reason="；".join(notes), skipped=skipped)

    # 什么都没写：要么全被跳过，要么本来就齐
    return _result(True, SC.EXISTS_SKIP, item_id=str(item_id), written=[],
                   poster=poster_state,
                   reason="；".join(notes) or "字段已是最新，无写入",
                   skipped=skipped)


# ---------------------------------------------------------------- 自检
def probe(cfg, timeout=3.0):
    """给自检/界面用：Jellyfin 能不能读（只看是否可连，不写）。"""
    base = str(cfg.get("jellyfin_url") or "").rstrip("/")
    if not base:
        return {"ok": False, "msg": "未配置 Jellyfin 地址"}
    try:
        req = urllib.request.Request(base + "/System/Info/Public",
                                     headers={"Accept": "application/json"})
        with _opener().open(req, timeout=timeout) as r:
            data = json.loads(r.read(64 << 10).decode("utf-8", "replace"))
        return {"ok": True, "msg": "Jellyfin %s" % (data.get("Version") or "可达")}
    except Exception as e:
        return {"ok": False, "msg": "连不上 Jellyfin：%s" % e}

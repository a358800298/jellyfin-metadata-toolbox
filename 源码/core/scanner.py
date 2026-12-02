# -*- coding: utf-8 -*-
"""
增量扫描（第 9 轮 · 段 2 / 块二）
=================================
流程（照块二原文四步，修复 4 更新判定口径）：
  1. 拉库：GET {jellyfin_url}/Items?parentId={library_id}（token 走 header），分页取全，
     Fields 含 Overview / Name / OriginalTitle。
  2. 判定：按 **Jellyfin 当前实际内容** 决定是否待翻 —— 简介含假名，或标题需翻
     （番号后仍有假名；纯番号 Name 时 OriginalTitle 含假名）。与 batch_overview.py
     共用 core/translate.title_todo，不另立标准。
  3. 比对：断点只用于统计「已完成」，不再按 id 排除条目 —— 断点记过但内容仍是
     日文（如 MDBK-407 的标题）必须能重回待翻清单。
  4. 产出：库内 N 部 / 含日文简介 M 条 / 标题待翻 T 条 / 本次待处理 K 条。

硬约束（块二）：
  · 独立线程跑，失败只标扫描态，不连坐四灯、不 raise；
  · 断点 0 字节按「损坏」处理（checkpoint.stats 已经这么判），**不当作 0 条已完成**，
    并把 broken_ckpt 抛给界面去走段 7 的重新导入/重翻；
  · 只读，不写断点、不改 snapshot.json、不自动开翻。

本模块不碰 tkinter。
"""

import json
import os
import re
import urllib.parse
import urllib.request

try:
    from core import checkpoint, modes, probe
    from core import translate as TR
    from paths import DATA_DIR, SNAPSHOT
except ImportError:
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import checkpoint, modes, probe
    from core import translate as TR
    from paths import DATA_DIR, SNAPSHOT

# 与 batch_overview.py 第 44 行逐字一致：平假名 + 片假名
KANA = re.compile(r"[\u3040-\u30ff]")
CJK = re.compile(r"[\u4e00-\u9fff]")     # 标题是否已是中文（翻译页「标题」列用）

PAGE_LIMIT = 500          # 分页大小，避免一次请求超时
MAX_PAGES = 40            # 安全上限：2 万部，超了按异常处理，不无限拉
FETCH_TIMEOUT = 15.0


def _jf_json(cfg, path, timeout=FETCH_TIMEOUT):
    """只读 Jellyfin。本地/内网请求必须断代理（承第 8 轮实测约束）。"""
    base = str(cfg.get("jellyfin_url") or "").rstrip("/")
    url = base + path
    headers = {"X-Emby-Token": str(cfg.get("jellyfin_token") or ""),
               "Accept": "application/json"}
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def fetch_items(cfg, on_progress=None):
    """分页拉全库。返回 (items, total_reported, error)。

    error 非空时 items 是已拉到的部分（可能为空），调用方按失败处理。
    """
    lib = str(cfg.get("library_id") or "").strip() or TR.DEFAULT_LIBRARY
    items = []
    total = 0
    start = 0
    for page in range(MAX_PAGES):
        q = urllib.parse.urlencode({
            "ParentId": lib, "Recursive": "true",
            "IncludeItemTypes": "Movie,Video",
            "Fields": "Overview,Name,Path,ImageTags,PrimaryImageTag,OriginalTitle",
            "StartIndex": start, "Limit": PAGE_LIMIT,
            "EnableTotalRecordCount": "true",
        })
        try:
            data = _jf_json(cfg, "/Items?" + q)
        except Exception as e:
            return items, total, "取库失败：%s（%s）" % (type(e).__name__, str(e)[:60])
        batch = data.get("Items") or []
        total = int(data.get("TotalRecordCount") or total or 0)
        items.extend(batch)
        if on_progress:
            try:
                on_progress({"stage": "fetch", "done": len(items),
                             "total": total or len(items)})
            except Exception:
                pass
        if not batch or len(batch) < PAGE_LIMIT:
            break
        start += len(batch)
        if total and len(items) >= total:
            break
    else:
        return items, total, "库超过 %d 页，已中止（请缩小库或调大上限）" % MAX_PAGES
    return items, total or len(items), ""


def done_ids(cfg, mode):
    """当前模式对应断点里的已完成 id。

    返回 dict(ids=set, source=str, broken=bool, size=int, count=int, msg=str)。
    **读不到就返回空集 + broken/msg，绝不假装「0 条已完成」**。
    """
    out = {"ids": set(), "source": "", "broken": False, "size": 0, "count": 0, "msg": ""}
    if modes.ckpt_kind(mode) == modes.CKPT_PHONE:
        info = checkpoint.read_phone(cfg)
        out["source"] = modes.PHONE_DONE_REMOTE
        out["size"] = int(info.get("size") or 0)
        out["count"] = int(info.get("count") or 0)
        if info.get("ok"):
            out["ids"] = set(str(x) for x in (info.get("ids") or []))
            out["msg"] = info.get("msg") or ""
        else:
            out["broken"] = True
            out["msg"] = info.get("msg") or "手机断点读取失败"
        return out

    path = checkpoint.local_path(mode)
    out["source"] = str(path)
    st = checkpoint.stats(path)
    out["size"] = st["size"]
    out["count"] = st["count"]
    if not st["exists"]:
        # 「还没有断点」不等于「断点坏了」：全新 PC / 全新谷歌模式就是没有文件，
        # 按 0 条已完成处理，只提示，不把整次扫描判成不可信。
        out["msg"] = "尚无断点（0 条已完成）"
        return out
    if st["broken"]:
        out["broken"] = True
        out["msg"] = st["reason"] or "断点损坏"
        return out
    try:
        out["ids"] = set(checkpoint.read_ids(path))
    except checkpoint.CheckpointError as e:
        out["broken"] = True
        out["msg"] = str(e)
    return out


def _row_flags(it, title_on=True):
    """翻译页表格列：标题是否中文 / 有无封面 / 简介语种 / 缺什么 / 标题待翻。"""
    name = it.get("Name") or ""
    ov = (it.get("Overview") or "").strip()
    tags = it.get("ImageTags") or {}
    need_t, title_src, _code, title_from = TR.title_todo(
        name, it.get("OriginalTitle"), title_on)
    ov_kana = bool(KANA.search(ov))
    title_zh = bool(CJK.search(name)) and not KANA.search(name)
    cover = bool(it.get("PrimaryImageTag") or (isinstance(tags, dict) and tags.get("Primary")))
    kind = "empty" if not ov else ("kana" if ov_kana else "zh")
    gaps = []
    if need_t or not title_zh:
        gaps.append("标题")
    if not cover:
        gaps.append("封面")
    if kind != "zh":
        gaps.append("简介")
    return {"title_zh": title_zh, "cover": cover, "ov": kind, "gaps": gaps,
            "ov_kana": ov_kana, "title_todo": need_t, "title_src": title_src,
            "title_from": title_from}


def _snapshot_ids():
    """读快照基线，返回 id 集合；没有快照返回 None（区别于「有快照但为空」）。

    现网 snapshot.json 是 v1：{"version":1, "items":{<id>: {...}}}，
    所以必须优先取 items 字典的键 —— 直接 data.keys() 会拿到 version/items 两个字。
    """
    try:
        with open(str(SNAPSHOT), encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if isinstance(data, list):
        return set(str(x) for x in data)
    if isinstance(data, dict):
        for key in ("items", "ids", "records"):
            v = data.get(key)
            if isinstance(v, dict):
                return set(str(k) for k in v.keys())
            if isinstance(v, list):
                return set(str(x) for x in v)
        return set(str(k) for k in data.keys() if not str(k).startswith("_"))
    return None


def scan(cfg, mode, on_progress=None, with_phone=True):
    """跑一次增量扫描。永不抛。

    返回 dict：
      ok           拉库成功且断点可读
      msg          给人看的一句话
      total        库内部数
      kana         含日文简介条数
      title_todo   标题待翻条数（番号后假名 / 纯番号+日文 OriginalTitle）
      done / todo  已完成 / 本次待处理（todo 含未匹配番号的条目）
      rows         待翻清单，每行 {no, id, name, chars}；**带 ItemId**
                   含「标题待翻但简介已是中文」的条目（如 HUNTC-533）。
      cover_rows   待补封面清单：全库缺主图且能解析番号的条目，与简介语种无关。
                    封面补全不需要日文简介，故独立于 rows；空简介的新片也能补封面。
      unmatched    待翻但解析不出番号的条目 [{id, name, chars}]
      empty_overview 空简介条数（摘要 D 用）
      new          本次新增（对比 snapshot.json；无快照记 0）
      new_list     本次新增的条目行（供清单弹窗列出是哪些）
      ckpt         断点统计 dict（broken/source/size/count/msg）
    """
    res = {"ok": False, "msg": "", "total": 0, "kana": 0, "title_todo": 0,
           "done": 0, "todo": 0, "rows": [], "cover_rows": [], "unmatched": [],
           "empty_overview": 0, "new": 0, "new_list": [], "ckpt": {}, "mode": mode}

    items, total, err = fetch_items(cfg, on_progress=on_progress)
    res["total"] = total
    if err:
        res["msg"] = err
        return res

    # 判定：按 Jellyfin 当前内容，而不是按断点 id。
    # 断点记过但标题/简介仍是日文的条目必须重回待翻（修复 4 的核心）。
    title_on = TR.title_enabled(cfg)
    kana_items, candidates = [], []
    empty = 0
    title_n = 0
    for it in items:
        ov = (it.get("Overview") or "").strip()
        if not ov:
            empty += 1
        ov_kana = bool(KANA.search(ov))
        if ov_kana:
            kana_items.append(it)
        need_t = TR.title_todo(it.get("Name"), it.get("OriginalTitle"), title_on)[0]
        if need_t:
            title_n += 1
        if ov_kana or need_t:
            candidates.append(it)
    res["kana"] = len(kana_items)
    res["title_todo"] = title_n
    res["empty_overview"] = empty

    # 断点只统计已完成，不再用来排除条目
    dk = done_ids(cfg, mode) if with_phone else {"ids": set(), "broken": False}
    res["ckpt"] = dk

    rows, unmatched = [], []
    for it in candidates:
        iid = str(it.get("Id") or "")
        no = TR.guess_number(it.get("Name"), it.get("Path"))
        flags = _row_flags(it, title_on)
        if not no:
            unmatched.append({"id": iid, "name": it.get("Name") or "",
                              "chars": len((it.get("Overview") or "").strip()),
                              "ov_kana": flags["ov_kana"], "title_todo": flags["title_todo"]})
            continue
        rows.append({"no": no, "id": iid, "name": it.get("Name") or "",
                     "chars": len((it.get("Overview") or "").strip()), **flags})

    # 番号重复时保留第一条并加后缀，避免勾选/徽标按番号对齐时串行
    seen = {}
    for r in rows:
        if r["no"] in seen:
            seen[r["no"]] += 1
            r["no"] = "%s#%d" % (r["no"], seen[r["no"]])
        else:
            seen[r["no"]] = 1
    rows.sort(key=lambda r: r["no"])

    # done 保持旧语义：含日文简介里「不需要再翻简介」的条数。
    done_n = len(kana_items) - sum(1 for r in rows if r.get("ov_kana")) \
        - sum(1 for u in unmatched if u.get("ov_kana"))
    res["done"] = max(0, done_n)
    res["todo"] = len(rows) + len(unmatched)
    res["rows"] = rows
    res["unmatched"] = unmatched

    # 待补封面清单：全库缺主图且能解析番号的条目。
    # 封面补全与简介无关，不能像 rows 那样只收「含日文且未完成」——
    # 否则新入库的空简介影片（如 HUNTC-533）明明缺封面却无处可勾。
    cover_rows, seen_cover = [], set()
    for it in items:
        flags = _row_flags(it, title_on)
        if flags["cover"]:
            continue
        no = TR.guess_number(it.get("Name"), it.get("Path"))
        if not no or no in seen_cover:
            continue
        seen_cover.add(no)
        cover_rows.append({"no": no, "id": str(it.get("Id") or ""),
                           "name": it.get("Name") or "",
                           "chars": len((it.get("Overview") or "").strip()),
                           **flags})
    cover_rows.sort(key=lambda r: r["no"])
    res["cover_rows"] = cover_rows

    snap = _snapshot_ids()
    if snap:
        new_items = [it for it in items if str(it.get("Id") or "") not in snap]
        res["new"] = len(new_items)
        res["new_list"] = [{"name": it.get("Name") or "",
                            "id": str(it.get("Id") or ""),
                            "no": TR.guess_number(it.get("Name"), it.get("Path")) or "",
                            "cover": _row_flags(it, title_on)["cover"],
                            "ov": _row_flags(it, title_on)["ov"]} for it in new_items]

    if dk.get("broken"):
        res["msg"] = "断点异常（%s）：已完成数不可信，请重新导入或确认后重翻" % (
            dk.get("msg") or "损坏")
    else:
        res["msg"] = ("库内 %d 部 | 含日文简介 %d 条 | 标题待翻 %d 条 | 已完成 %d | 待处理 %d"
                      % (res["total"], res["kana"], res["title_todo"],
                         res["done"], res["todo"]))
    res["ok"] = not dk.get("broken")
    if on_progress:
        try:
            on_progress({"stage": "done", "done": res["todo"], "total": res["todo"],
                         "msg": res["msg"]})
        except Exception:
            pass
    return res


class Scanner(object):
    """块二：独立线程扫描。on_done(result) 由调用方 dispatch 回主线程。"""

    def __init__(self, cfg, mode, on_done=None, on_progress=None):
        import threading
        self._t = threading.Thread(target=self._run, name="scanner", daemon=True)
        self.cfg = cfg
        self.mode = mode
        self.on_done = on_done
        self.on_progress = on_progress
        self.result = None

    def start(self):
        self._t.start()

    def _run(self):
        try:
            self.result = scan(self.cfg, self.mode, on_progress=self.on_progress)
        except Exception as e:      # 红线 2
            self.result = {"ok": False, "msg": "扫描异常：%r" % e,
                           "total": 0, "kana": 0, "title_todo": 0,
                           "done": 0, "todo": 0, "rows": [], "cover_rows": [],
                           "unmatched": [], "empty_overview": 0,
                           "new": 0, "new_list": [], "ckpt": {}, "mode": self.mode}
        if self.on_done:
            try:
                self.on_done(self.result)
            except Exception:
                pass


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    cfg = probe.load_settings()
    m = sys.argv[1] if len(sys.argv) > 1 else (cfg.get("translate_mode") or probe.MODE_PHONE)
    print("mode =", m)
    r = scan(cfg, m, on_progress=lambda d: print("  progress", d))
    print("ok=%s | %s" % (r["ok"], r["msg"]))
    print("库内 %d | 含日文 %d | 已完成 %d | 待处理 %d | 空简介 %d | 新增 %d"
          % (r["total"], r["kana"], r["done"], r["todo"], r["empty_overview"], r["new"]))
    print("断点：", {k: r["ckpt"].get(k) for k in ("source", "size", "count", "broken")})
    for row in r["rows"][:10]:
        print("  待翻 %-12s %-6d 字  %s" % (row["no"], row["chars"], row["id"]))
    for u in r["unmatched"][:5]:
        print("  未匹配 %-40s %d 字" % (u["name"][:40], u["chars"]))

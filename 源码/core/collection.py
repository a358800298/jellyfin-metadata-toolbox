# -*- coding: utf-8 -*-
"""
Jellyfin 合集（前缀分组）
=========================
把库内影片按**番号字母段**分组，每组在 Jellyfin 建一个 Collection（合集）。

口径（用户在第 15 轮明确）：
  · 分组键 = 番号正则 `(\\d{0,3}[A-Za-z]{2,6})[-_ ]?(\\d{2,5})` 里第 1 组的
    **完整字母段**，与数字前缀解耦：SSNI-667 → SSNI、91CM-108 → CM、
    DVMM-211-C → DVMM。无番号 / 提不出字母段的条目跳过，不建「无番号」合集。
  · 不碰演员 / 导演 —— 那两类是 Jellyfin 原生人物页，点详情页头像直接进，
    工具箱不参与（也无需建合集）。

Jellyfin API（官方 OpenAPI 实证）：
  · GET  /Items?IncludeItemTypes=BoxSet&Recursive=true&Fields=Name     列已有合集
  · POST /Collections?name=<name>&ids=<id1,id2>                        建合集并塞首批条目
  · POST /Collections/{collectionId}/Items?ids=<id1,id2>               往已有合集追加
  · DELETE /Items/{id}                                                  删合集（整条）

红线：
  1) 只读库在这里拉、写只写合集实体，**不改任何影片条目的元数据**；
  2) 同名合集已存在 → 追加缺失条目，不重建、不覆盖已有成员；
  3) 失败只标本组状态与原因，不 raise、不连坐其他组；
  4) 本地/内网请求断代理（承 scanner / poster_meta 的实测约束）；
  5) 本模块不碰 tkinter，可在线程里跑。
"""

import json
import urllib.error
import urllib.parse
import urllib.request

try:
    from core import translate as TR
except ImportError:
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import translate as TR

STATUS_OK = "ok"             # 已建好 / 已是最新
STATUS_NEW = "new"           # 本次新建
STATUS_APPEND = "append"     # 本次追加了条目
STATUS_EXISTS = "exists"     # 已存在且成员齐全，未动
STATUS_FAIL = "fail"         # 失败（原因在 reason）
STATUS_EMPTY = "empty"       # 屏幕上还没有这一组（空组不建）

TIMEOUT = 15.0


# ---------------------------------------------------------------- 分组

def prefix_of(no):
    """番号 → 字母段前缀。SSNI-667/91CM-108/DVMM-211-C → SSNI/CM/DVMM。

    只从番号里提，不从标题提（标题里的中文/假名不参与）。返回大写字符串，
    提不出返回 ""。注意复用 TR.NUM_RE —— 与全项目番号口径同一条正则。
    """
    code = str(no or "").strip().upper()
    m = TR.NUM_RE.search(code)
    if not m:
        return ""
    letters = "".join(ch for ch in m.group(1) if ch.isalpha())
    return letters.upper()


def group_items(items, min_count=2):
    """把 Jellyfin 条目按番号字母段分组。

    items: [{Id, Name, OriginalTitle, Path}, ...]（scanner.fetch_items 的原样输出）
    返回 groups: [{prefix, ids, count, numbers, sample}, ...]，按 count 降序、
    prefix 升序排。`min_count` 默认 2 —— 只有 1 部的小组不建合集（避免碎片），
    若用户想全建可传 1。

    无番号的条目数通过 out_total / skipped 之外的 keys 返回给调用方。
    """
    buckets = {}
    no_code = 0
    for it in items or []:
        no = TR.guess_number(it.get("Name"), it.get("Path")) if isinstance(it, dict) else ""
        if not no:
            no_code += 1
            continue
        p = prefix_of(no)
        if not p:
            no_code += 1
            continue
        b = buckets.setdefault(p, {"ids": [], "numbers": []})
        iid = str(it.get("Id") or "")
        if iid and iid not in b["ids"]:
            b["ids"].append(iid)
        if no not in b["numbers"]:
            b["numbers"].append(no)

    groups = []
    for p, b in buckets.items():
        if len(b["ids"]) < max(1, int(min_count or 1)):
            continue
        groups.append({
            "prefix": p,
            "ids": b["ids"],
            "count": len(b["ids"]),
            "numbers": b["numbers"][:8],
            "sample": "、".join(b["numbers"][:3]),
        })
    groups.sort(key=lambda g: (-g["count"], g["prefix"]))
    return {"groups": groups, "no_code": no_code,
            "total": len(items or []), "grouped": sum(g["count"] for g in groups)}


# ---------------------------------------------------------------- Jellyfin HTTP

def _url(cfg, path, **params):
    base = str((cfg or {}).get("jellyfin_url") or "").rstrip("/")
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    return base + path + (("?" + q) if q else "")


def _headers(cfg, ctype=None):
    h = {"X-Emby-Token": str((cfg or {}).get("jellyfin_token") or ""),
         "Accept": "application/json"}
    if ctype:
        h["Content-Type"] = ctype
    return h


def _request(cfg, method, path, params=None, body=None, timeout=TIMEOUT):
    """统一请求：断代理、返回 (dict|None, err)。非 2xx 抛前先读错误体。"""
    url = _url(cfg, path, **(params or {}))
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=_headers(
        cfg, "application/json" if data is not None else None), method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
        return (json.loads(raw) if raw.strip() else {}), ""
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "replace")[:120]
        except Exception:
            pass
        return None, "HTTP %s %s %s" % (e.code, url, raw)
    except Exception as e:
        return None, "%s %s %s" % (type(e).__name__, url, str(e)[:80])


def list_collections(cfg, timeout=TIMEOUT):
    """列 Jellyfin 已有合集。返回 (by_name: dict[name] = id, err)。"""
    data, err = _request(cfg, "GET", "/Items", {
        "IncludeItemTypes": "BoxSet", "Recursive": "true",
        "Fields": "Name", "Limit": 1000,
    }, timeout=timeout)
    if err:
        return {}, err
    out = {}
    for it in (data or {}).get("Items") or []:
        name = str(it.get("Name") or "").strip()
        iid = str(it.get("Id") or "")
        if name and iid:
            out.setdefault(name, iid)
    return out, ""


def create_collection(cfg, name, ids, timeout=TIMEOUT):
    """建合集并塞首批条目。返回 (collection_id, err)。"""
    ids = [str(i) for i in (ids or []) if str(i)]
    if not ids:
        return "", "没有可加入的条目"
    data, err = _request(cfg, "POST", "/Collections", {
        "name": name, "ids": ",".join(ids),
    }, timeout=timeout)
    if err:
        return "", err
    return str((data or {}).get("Id") or ""), "" if (data or {}).get("Id") else "建合集返回无 Id"


def append_collection(cfg, collection_id, ids, timeout=TIMEOUT):
    """往已有合集追加条目（幂等：已在合集的重复 ids Jellyfin 会忽略）。"""
    ids = [str(i) for i in (ids or []) if str(i)]
    if not ids or not collection_id:
        return ""
    _data, err = _request(cfg, "POST",
                          "/Collections/%s/Items" % urllib.parse.quote(str(collection_id)),
                          {"ids": ",".join(ids)}, timeout=timeout)
    return err


def members_of(cfg, collection_id, timeout=TIMEOUT):
    """列合集现有成员 Id 集合。读不到返回 (set(), err)，不假装空合集。"""
    data, err = _request(cfg, "GET", "/Items", {
        "ParentId": str(collection_id), "Recursive": "true",
        "IncludeItemTypes": "Movie,Video", "Fields": "Name", "Limit": 1000,
    }, timeout=timeout)
    if err:
        return set(), err
    return set(str(it.get("Id") or "") for it in (data or {}).get("Items") or []), ""


def delete_collection(cfg, collection_id, timeout=TIMEOUT):
    """删合集实体（只删合集，不删影片）。"""
    if not collection_id:
        return ""
    _data, err = _request(cfg, "DELETE", "/Items/%s" % urllib.parse.quote(str(collection_id)),
                          timeout=timeout)
    return err


# ---------------------------------------------------------------- 编排

def sync(cfg, groups, on_progress=None, timeout=TIMEOUT, do_delete=False):
    """按分组批量建/补合集。返回 {rows, created, appended, skipped, failed, deleted}。

    rows 每组一行：{prefix, count, sample, status, reason, collection_id, missing}。
    `do_delete=True` 时，对 groups 里已有的同名合集**整条删除**（危险操作，界面
    必须二次确认后才传 True）—— 用于「重建全部合集」；默认 False 只增不删。
    """
    out = {"rows": [], "created": 0, "appended": 0, "skipped": 0,
           "failed": 0, "deleted": 0}
    existing, err = list_collections(cfg, timeout=timeout)
    if err:
        # 列不到合集就整批不写 —— 避免同名重复建出一堆合集
        out["failed"] = len(groups or [])
        out["rows"] = [{"prefix": g.get("prefix", ""), "count": g.get("count", 0),
                        "sample": g.get("sample", ""), "status": STATUS_FAIL,
                        "reason": "列已有合集失败：" + err, "collection_id": "",
                        "missing": 0} for g in (groups or [])]
        out["reason"] = err
        return out

    for i, g in enumerate(groups or []):
        p = str(g.get("prefix") or "").strip()
        ids = [str(x) for x in (g.get("ids") or []) if str(x)]
        row = {"prefix": p, "count": len(ids), "sample": g.get("sample", ""),
               "status": STATUS_EMPTY, "reason": "", "collection_id": "",
               "missing": 0}
        if not p or not ids:
            row["status"] = STATUS_FAIL
            row["reason"] = "空分组"
            out["failed"] += 1
            out["rows"].append(row)
            continue

        if do_delete and p in existing:
            de = delete_collection(cfg, existing[p], timeout=timeout)
            if de:
                row["status"] = STATUS_FAIL
                row["reason"] = "删旧合集失败：" + de
                out["failed"] += 1
                out["rows"].append(row)
                continue
            out["deleted"] += 1
            existing.pop(p, None)

        if p not in existing:
            cid, ce = create_collection(cfg, p, ids, timeout=timeout)
            if ce:
                row["status"] = STATUS_FAIL
                row["reason"] = ce
                out["failed"] += 1
            else:
                row["status"] = STATUS_NEW
                row["collection_id"] = cid
                out["created"] += 1
            out["rows"].append(row)
            if on_progress:
                on_progress(i + 1, len(groups or []), row)
            continue

        cid = existing[p]
        row["collection_id"] = cid
        have, me = members_of(cfg, cid, timeout=timeout)
        if me:
            row["status"] = STATUS_FAIL
            row["reason"] = "读合集成员失败：" + me
            out["failed"] += 1
            out["rows"].append(row)
            if on_progress:
                on_progress(i + 1, len(groups or []), row)
            continue
        missing = [x for x in ids if x not in have]
        row["missing"] = len(missing)
        if not missing:
            row["status"] = STATUS_EXISTS
            out["skipped"] += 1
        else:
            ae = append_collection(cfg, cid, missing, timeout=timeout)
            if ae:
                row["status"] = STATUS_FAIL
                row["reason"] = "追加失败：" + ae
                out["failed"] += 1
            else:
                row["status"] = STATUS_APPEND
                out["appended"] += 1
        out["rows"].append(row)
        if on_progress:
            on_progress(i + 1, len(groups or []), row)

    return out


def summary_text(res):
    """给日志/结果栏的一句话。"""
    r = res or {}
    return ("合集：新建 %d · 追加 %d · 已齐 %d · 删除 %d · 失败 %d"
            % (r.get("created", 0), r.get("appended", 0), r.get("skipped", 0),
               r.get("deleted", 0), r.get("failed", 0)))

# -*- coding: utf-8 -*-
"""
清理执行（第 9 轮 · 段 4 / 块五）
=================================
三档，不一刀切（块五的表）：

| 档 | 内容 | 默认 |
|---|---|---|
| 安全档 | %TEMP% 内本工具产物、data 下的 *.tmp 临时清单 | 勾选 |
| 缓存档 | 缩略图/解析缓存（data\\cache、*.cache） | 可选 |
| 日志档 | 超期日志（>7 天） | 可选 |

★ 第 9 轮红线：断点不清理 ★
  `overview_done*.json`（含 PC / 谷歌 / 手机侧副本）**永远不进清理范围**：
  _PROTECTED_RE 白名单显式排除，目录递归前先扫一遍有没有受保护文件，
  有就整目录跳过。这条是第 6.5 轮 uninstall 误删的教训，别删。

★ 现网 34 条不能因清理丢失：动 data 目录前先校验 pc/nas 共用断点非空，
  空/损坏就跳过 data 侧全部条目并提示（不静默）。

其它硬约束：
  · 只删本工具产物；路径不在白名单内一律拒绝；
  · 确认窗由界面负责（列出项与体积），本模块只负责 plan() + execute()；
  · 单文件失败跳过继续，末尾汇总「N 项成功 / M 项跳过」；
  · 跑独立线程由调用方负责。
"""

import os
import shutil
import time

try:
    from core import checkpoint, modes
    from core import logging_util as LOG
    from paths import DATA_DIR, LOGS_DIR
except ImportError:
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import checkpoint, modes
    from core import logging_util as LOG
    from paths import DATA_DIR, LOGS_DIR

# 第 9 轮红线：断点不清理（名字含 overview_done 的一律不动）
_PROTECTED_RE_MARKS = ("overview_done",)

TIER_SAFE = "safe"
TIER_CACHE = "cache"
TIER_LOG = "log"

TIER_CN = {TIER_SAFE: "安全档 · 临时文件", TIER_CACHE: "缓存档", TIER_LOG: "日志档 · 超期日志"}

# %TEMP% 下属于本工具的目录/文件前缀
TEMP_PREFIXES = ("jellyfin_toolbox", "jellyfintoolbox-", "jf-shot-", "jf-landing-")
TEMP_FILE_PREFIXES = ("_ckpt_",)


# ---------------------------------------------------------------- 保护判定

def is_protected(path):
    """断点保护：文件名（或任一路径片段）含 overview_done 即受保护。"""
    p = str(path).replace("\\", "/").lower()
    return any(mark in p for mark in _PROTECTED_RE_MARKS)


def _under(path, root):
    try:
        p = os.path.abspath(str(path)).lower()
        r = os.path.abspath(str(root)).lower()
        return p == r or p.startswith(r + os.sep)
    except Exception:
        return False


def _allowed(path):
    """白名单：只允许 logs 下的日志、data 下的临时/缓存、%TEMP% 下本工具产物。

    顺序很重要：**先判 data / logs 这两个具名根，再判 %TEMP%**。
    否则一旦 APP_DIR 恰好落在 %TEMP% 里（自测就是这么隔离的），
    data\\*.tmp 会先被 %TEMP% 分支接走、按「陌生文件名」拒掉。
    """
    p = str(path)
    if _under(p, LOGS_DIR):
        name = os.path.basename(p).lower()
        return name.endswith(".log") or ".log." in name
    if _under(p, DATA_DIR):
        name = os.path.basename(p).lower()
        return (name.endswith(".tmp") or name.endswith(".cache") or
                _under(p, str(DATA_DIR / "cache")))
    tmp = os.environ.get("TEMP") or os.environ.get("TMP") or ""
    if tmp and _under(p, tmp):
        name = os.path.basename(p).lower()
        if name.startswith(TEMP_PREFIXES) or name.startswith(TEMP_FILE_PREFIXES):
            return True
        segs = p.replace("\\", "/").lower().split("/")
        return any(seg.startswith(TEMP_PREFIXES) for seg in segs)
    return False


def _size_of(path):
    try:
        if os.path.isfile(str(path)):
            return os.path.getsize(str(path))
        tot = 0
        for root, _dirs, files in os.walk(str(path)):
            for fn in files:
                try:
                    tot += os.path.getsize(os.path.join(root, fn))
                except Exception:
                    pass
        return tot
    except Exception:
        return 0


def _dir_protected_file(path):
    """目录递归前的守卫：返回目录里第一个受保护文件名，没有就返回 ""。

    走不动（权限/占用）一律当「有保护」，宁可少删。
    """
    try:
        for root, _dirs, files in os.walk(str(path)):
            for fn in files:
                if is_protected(os.path.join(root, fn)):
                    return fn
    except Exception:
        return "(无法遍历)"
    return ""


def _dir_has_protected(path):
    return bool(_dir_protected_file(path))


def _protect_msg(name):
    return "目录内含断点 %s · 断点已保护，未删除" % (name or "")


# ---------------------------------------------------------------- 计划

def _temp_candidates():
    tmp = os.environ.get("TEMP") or os.environ.get("TMP") or ""
    out = []
    if not tmp or not os.path.isdir(tmp):
        return out
    try:
        for name in os.listdir(tmp):
            low = name.lower()
            if low.startswith(TEMP_PREFIXES) or low.startswith(TEMP_FILE_PREFIXES):
                out.append(os.path.join(tmp, name))
    except Exception:
        pass
    return out


def _data_tmp_candidates():
    out = []
    try:
        for p in DATA_DIR.glob("*.tmp"):
            out.append(str(p))
        cache = DATA_DIR / "cache"
        if cache.exists():
            out.append(str(cache))
        for p in DATA_DIR.glob("*.cache"):
            out.append(str(p))
    except Exception:
        pass
    return out


def _old_logs(days=LOG.LOG_KEEP_DAYS):
    base = time.time() - days * 86400
    out = []
    try:
        for p in LOGS_DIR.glob("app_*.log*"):
            try:
                if p.stat().st_mtime < base:
                    out.append(str(p))
            except Exception:
                pass
    except Exception:
        pass
    return out


def _item(path, tier):
    size = _size_of(path)
    skip = ""
    if is_protected(path):
        skip = "断点已保护，未删除"
    elif not _allowed(path):
        skip = "不在白名单内，拒绝删除"
    elif os.path.isdir(path) and _dir_has_protected(path):
        skip = _protect_msg(_dir_protected_file(path))
    return {"path": str(path), "size": size, "tier": tier, "skip": skip,
            "kind": "dir" if os.path.isdir(path) else "file",
            "name": os.path.basename(str(path)) or str(path)}


def plan(cfg=None):
    """生成三档清理计划。只读，不动文件。"""
    safe = [_item(p, TIER_SAFE) for p in _temp_candidates() + _data_tmp_candidates()]
    # 缓存档：只认 data\cache 与 *.cache（临时 .tmp 归安全档）
    cache = [_item(p, TIER_CACHE) for p in _data_tmp_candidates()
             if os.path.basename(str(p)).lower().endswith(".cache")
             or _under(p, str(DATA_DIR / "cache"))]
    cache = [i for i in cache if i not in safe]
    logs = [_item(p, TIER_LOG) for p in _old_logs()]

    tiers = [
        {"tier": TIER_SAFE, "name": TIER_CN[TIER_SAFE], "items": safe, "default": True},
        {"tier": TIER_CACHE, "name": TIER_CN[TIER_CACHE], "items": cache, "default": False},
        {"tier": TIER_LOG, "name": TIER_CN[TIER_LOG], "items": logs, "default": False},
    ]
    total = sum(i["size"] for t in tiers for i in t["items"] if not i["skip"])
    return {"tiers": tiers, "total_size": total,
            "count": sum(len(t["items"]) for t in tiers)}


def _checkpoint_guard():
    """动 data 目录前的守卫：pc/nas 共用断点必须非空且可读。

    返回 "" 表示可以动；否则返回跳过原因。
    """
    try:
        st = checkpoint.local_stats(modes.MODE_PC)
    except Exception as e:
        return "断点状态读不到（%s），已跳过 data 目录清理" % type(e).__name__
    if st.get("exists") and st.get("broken"):
        return "共用断点异常（%s），已跳过 data 目录清理" % (st.get("reason") or "损坏")
    if st.get("exists") and st.get("count", 0) <= 0:
        return "共用断点为空，已跳过 data 目录清理"
    return ""


def execute(tiers=None, on_progress=None):
    """执行清理。

    tiers: 选中的档（默认只 safe）。
    返回 dict(ok, deleted, skipped, failed, freed, items, msg)。
    """
    selected = list(tiers or [TIER_SAFE])
    p = plan()
    data_guard = _checkpoint_guard()
    deleted, skipped, failed = [], [], []
    freed = 0

    queue = [i for t in p["tiers"] if t["tier"] in selected for i in t["items"]]
    for n, it in enumerate(queue, 1):
        path = it["path"]
        if on_progress:
            try:
                on_progress({"done": n, "total": len(queue), "name": it["name"]})
            except Exception:
                pass
        # 守卫依次：计划里已标 skip → 断点 → 白名单 → data 目录守卫
        if it.get("skip"):
            skipped.append(it)
            continue
        if is_protected(path):
            it = dict(it, skip="断点已保护，未删除")
            skipped.append(it)
            continue
        if not _allowed(path):
            it = dict(it, skip="不在白名单内，拒绝删除")
            skipped.append(it)
            continue
        if _under(path, DATA_DIR) and data_guard:
            it = dict(it, skip=data_guard)
            skipped.append(it)
            continue
        try:
            if os.path.isdir(path):
                if _dir_has_protected(path):
                    it = dict(it, skip=_protect_msg(_dir_protected_file(path)))
                    skipped.append(it)
                    continue
                shutil.rmtree(str(path))
            else:
                os.remove(str(path))
            deleted.append(it)
            freed += it["size"]
        except Exception as e:
            failed.append(dict(it, skip="删除失败：%s" % type(e).__name__))

    ok = not failed
    msg = "清理完成：成功 %d 项 / 跳过 %d 项 / 失败 %d 项，释放 %s" % (
        len(deleted), len(skipped), len(failed), LOG._human(freed))
    if not queue:
        msg = "没有可清理的项（%s）" % "、".join(selected)
    return {"ok": ok, "deleted": deleted, "skipped": skipped, "failed": failed,
            "freed": freed, "msg": msg, "guard": data_guard}


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = plan()
    print("计划：共 %d 项 / %.1f KB" % (p["count"], p["total_size"] / 1024.0))
    for t in p["tiers"]:
        print(" [%s] %d 项" % (t["name"], len(t["items"])))
        for i in t["items"][:5]:
            print("   - %-52s %8d B %s" % (i["name"][:52], i["size"], i["skip"]))
    print("data 守卫：", _checkpoint_guard() or "可以清理 data 临时项")
    print("受保护示例：", is_protected(str(DATA_DIR / "overview_done.json")))
    print("白名单外示例：", _allowed(r"C:\Windows\System32\drivers\etc\hosts"))

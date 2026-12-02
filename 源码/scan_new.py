#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 - 增量扫描（步骤 1.5）

读取 Jellyfin 全库，按 A/B/C/D/E 分类写出 data/new_items.json，
然后覆盖写 data/snapshot.json 作为下次扫描的基线。

两套机制不混：
  new_items.json    本次要处理哪些，每次扫描重算（本脚本产出）
  overview_done.json 翻译支线内部已完成哪些，跨次累积（batch_overview.py 维护）
本脚本不读、不写 overview_done.json。

返回码：0 成功；1 Jellyfin 不可达。
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

# ---- 资源/运行时路径（打包后不依赖 D 盘） ----
try:
    from paths import (resource_base, DATA_DIR, NEW_ITEMS, SNAPSHOT,
                       USER_SETTINGS, setup_console)
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from paths import (resource_base, DATA_DIR, NEW_ITEMS, SNAPSHOT,
                       USER_SETTINGS, setup_console)

setup_console()

# ---- 番号提取：直接复用 batch_scrape.extract_number，不重写规则 ----
def _settings_token():
    """真实 token 只从运行时配置/环境变量读，不随包分发（第 12 轮段 4 第 7 条）。"""
    try:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Local")
        p = os.path.join(base, "JellyfinToolbox", "config", "user_settings.json")
        with open(p, encoding="utf-8") as f:
            return (json.load(f).get("jellyfin_token") or "")
    except Exception:
        return ""


def _load_extract_number():
    # 打包后 batch_scrape.py 在 _MEIPASS/scripts\，自检/扫描脚本在根；
    # 不依赖 D:\metatube
    bases = ((resource_base() / "scripts", resource_base()) if getattr(sys, "frozen", False)
             else (resource_base(), Path(r"D:\metatube")))
    for base in bases:
        if not base.exists():
            continue
        p = str(base)
        if p not in sys.path:
            sys.path.insert(0, p)
        try:
            from batch_scrape import extract_number
            return extract_number
        except ImportError:
            continue
    raise ImportError("找不到 batch_scrape.extract_number，请确认已随 exe 打包")


extract_number = _load_extract_number()

# ---- 判定特征 ----
CN = re.compile(r"[\u4e00-\u9fa5]")
KANA = re.compile(r"[\u3040-\u30ff]")

DEFAULT_SETTINGS = {
    "jellyfin_url": "http://192.168.0.145:8096",
    "jellyfin_token": _settings_token(),
    "library_id": "",  # 留空则按任务书 URL 不带 ParentId 扫全库
}


def load_settings():
    cfg = dict(DEFAULT_SETTINGS)
    try:
        with open(USER_SETTINGS, encoding="utf-8") as f:
            cfg.update(json.load(f) or {})
    except Exception:
        pass
    return cfg


def fetch_items(cfg):
    url = (cfg["jellyfin_url"].rstrip("/")
           + "/Items?Recursive=true&IncludeItemTypes=Movie"
           + "&Fields=Overview,ImageTags,Name,ProviderIds")
    req = urllib.request.Request(url, headers={"X-Emby-Token": cfg["jellyfin_token"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    return data.get("Items", []) or []


def load_snapshot():
    try:
        with open(SNAPSHOT, encoding="utf-8") as f:
            snap = json.load(f)
        return set(snap.get("items", {}).keys())
    except Exception:
        return set()


def classify(items, known_ids):
    out = {"A": [], "B": [], "C": [], "D": [], "E_count": 0}
    snap_items = {}

    for it in items:
        iid = it.get("Id") or ""
        name = (it.get("Name") or "").strip()
        overview = (it.get("Overview") or "").strip()
        images = it.get("ImageTags") or {}
        number = extract_number(name) or ""

        has_cn_title = bool(CN.search(name))
        has_primary = "Primary" in images
        has_cn_overview = bool(overview) and not bool(KANA.search(overview))
        has_kana_overview = bool(KANA.search(overview))

        snap_items[iid] = {
            "name": name,
            "number": number,
            "has_cn_title": has_cn_title,
            "has_primary": has_primary,
            "has_cn_overview": has_cn_overview,
        }
        row = {
            "id": iid,
            "name": name,
            "number": number,
        }

        # A：快照中不存在 → 需刮标题+封面+简介（新片，独占分类）
        if iid not in known_ids:
            row["reason"] = "新片：需刮标题+封面+简介"
            out["A"].append(row)
            continue

        # E：三项全满足 → 跳过（独占分类）
        if has_cn_title and has_primary and has_cn_overview:
            out["E_count"] += 1
            continue

        # B：有番号缺封面 → 补封面
        if number and not has_primary:
            out["B"].append(dict(row, reason="有番号缺封面"))

        # C：简介含假名且可处理 → 翻译（不读 overview_done，由翻译支线自行断点）
        if number and has_kana_overview:
            out["C"].append(dict(row, reason="简介含日文假名"))

        # D：空简介 / 无番号 → 需先刮削或手动处理，不进翻译队列
        if (not overview) or (not number):
            why = []
            if not overview:
                why.append("空简介")
            if not number:
                why.append("无番号")
            out["D"].append(dict(row, reason="需先刮削或手动处理：" + "/".join(why)))

    return out, snap_items


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", default=str(SNAPSHOT), help="快照路径")
    ap.add_argument("--out", default=str(NEW_ITEMS), help="输出清单路径")
    args = ap.parse_args()
    snapshot_path = Path(args.snapshot)
    out_path = Path(args.out)

    cfg = load_settings()
    print("=" * 66)
    print(" 增量扫描 -> new_items.json")
    print("=" * 66)
    print("Jellyfin:", cfg["jellyfin_url"])

    try:
        items = fetch_items(cfg)
    except Exception as e:
        code = getattr(e, "code", None)
        print("[错误] Jellyfin 不可达：%s" % (code or str(e)[:80]))
        print("检查 %s" % cfg["jellyfin_url"])
        return 1

    if not items:
        print("库内无影片，请先在 Jellyfin 添加媒体库")
        write_json(out_path, {"A": [], "B": [], "C": [], "D": [], "E_count": 0})
        write_json(snapshot_path, {"version": 1, "items": {}})
        return 0

    old_snapshot_path = snapshot_path if snapshot_path.exists() else SNAPSHOT
    known = load_snapshot() if old_snapshot_path == snapshot_path else set()
    result, snap_items = classify(items, known)

    write_json(out_path, result)
    write_json(snapshot_path, {"version": 1, "items": snap_items})

    print("-" * 66)
    print("库内 %d 部 | A 新片 %d | B 待补封面 %d | C 待翻译 %d | D 需先刮削 %d | E 已完成 %d"
          % (len(items), len(result["A"]), len(result["B"]),
             len(result["C"]), len(result["D"]), result["E_count"]))
    if result["E_count"] == len(items):
        print("全部条目已完成")
    print("清单:", out_path)
    print("快照:", snapshot_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

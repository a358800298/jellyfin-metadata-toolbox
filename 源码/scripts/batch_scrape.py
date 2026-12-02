#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量补标题 + 封面（只写标题和封面，不动其他字段）

用法：
    python batch_scrape.py              # 预览：只列出要处理的片子，什么都不改
    python batch_scrape.py --apply      # 真正执行
    python batch_scrape.py --apply --limit 5   # 只做前 5 部，方便先试
"""

import json
import re
import sys
import time
import argparse
import urllib.request
import urllib.error

# ---------------- 配置 ----------------
# 后端/服务地址可通过环境变量覆盖；默认本机 127.0.0.1:8080，
# 这样拷到任意 Windows 机器、后端随 exe 在本机启动后可直接用，不依赖固定 IP。
import os as _os


def _settings_token():
    """真实 token 只从运行时配置/环境变量读，不随包分发（第 12 轮段 4 第 7 条）。"""
    try:
        base = _os.environ.get("LOCALAPPDATA") or os.path.join(
            _os.path.expanduser("~"), "AppData", "Local")
        p = _os.path.join(base, "JellyfinToolbox", "config", "user_settings.json")
        with open(p, encoding="utf-8") as f:
            return (json.load(f).get("jellyfin_token") or "")
    except Exception:
        return ""

JELLYFIN = _os.environ.get("JELLYFIN_TOOLBOX_URL", "http://192.168.0.145:8096")
TOKEN    = _os.environ.get("JELLYFIN_TOOLBOX_TOKEN", "") or _settings_token()
LIBRARY  = _os.environ.get("JELLYFIN_TOOLBOX_LIB", "2ee13988968248b1ba82ae48088bd2b0")
SERVER   = _os.environ.get("JELLYFIN_METATUBE_URL", "http://127.0.0.1:8080")

# 国产 / 自制编号：任何刮削站都不收录，直接跳过
SKIP_PREFIX = ("91CM", "MD-", "MD_", "MDBK", "TM0", "TMW", "TPIN",
               "MDX", "MDSR", "MDS", "MDL")

# 番号候选：可出现在文件名任意位置；字母 2~6 位 + 数字 2~5 位。
# 边界限定避免命中长串中间的片段；结尾单独的可选 -C/-UC 不纳入捕获组
# （与旧版一致，番号主体不带后缀）。
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])([0-9]{0,3}[A-Za-z]{2,6}[-_ ]?[0-9]{2,5})(?![0-9A-Za-z])"
)
# 站点域名后缀：候选后面紧跟这些时，说明命中的其实是网址片段（如 hhd800.com@），
# 不是番号，必须跳过。
DOMAIN_TAIL_RE = re.compile(
    r"^\s*[.@\-_]\s*(?:com|net|org|cn|xyz|top|io|cc|tv|info|biz|me|su|one|"
    r"cloud|site|online|link|click|vip|shop|club|pro|website|co)\b",
    re.IGNORECASE,
)
# -------------------------------------


def api(path, data=None, method=None, timeout=180, base=None):
    url = (base or JELLYFIN) + path
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(
        url, data=body, method=method or ("POST" if body is not None else "GET")
    )
    req.add_header("X-Emby-Token", TOKEN)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def check_server():
    try:
        with urllib.request.urlopen(SERVER + "/v1/providers", timeout=8) as r:
            return r.status == 200
    except Exception:
        return False


def extract_number(name):
    """智能提取番号：扫描整个标题，跳过站点域名前缀，取最像番号的候选。

    旧版只匹配开头，遇到 ``hhd800.com@FTHTD-207`` 会错认成 HHD800。
    新版在全串找所有候选，过滤掉后面紧跟 .com/.net 等域名后缀的假候选，
    再按“番号样式完整度”排序取最优。普通开头即番号的文件名行为不变。
    """
    text = name or ""
    candidates = []
    for m in NUMBER_RE.finditer(text):
        tail = text[m.end():]
        if DOMAIN_TAIL_RE.match(tail):
            continue
        num = m.group(1).upper().replace("_", "-")
        num = re.sub(r"\s+", "-", num)
        if num.startswith(SKIP_PREFIX):
            continue
        # 打分：带 - 或 _ 分隔的更可信；字母数在 2~6、数字段长的更可信；
        # 位置越靠前越可信。
        letters = re.match(r"^[0-9]*([A-Za-z]+)", m.group(1))
        n_letters = len(letters.group(1)) if letters else 0
        has_sep = bool(re.search(r"[-_ ]", m.group(1)))
        digits = re.search(r"([0-9]{2,5})$", m.group(1))
        n_digits = len(digits.group(1)) if digits else 0
        score = (1 if has_sep else 0, n_digits, -m.start(), n_letters)
        candidates.append((score, num))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def fetch_targets(only_missing_cover=True):
    data = api(
        f"/Items?ParentId={LIBRARY}&Recursive=true"
        "&IncludeItemTypes=Movie,Video&Fields=Path&Limit=500"
    )
    targets = []
    for it in data.get("Items", []):
        has_cover = bool((it.get("ImageTags") or {}).get("Primary"))
        if only_missing_cover and has_cover:
            continue
        num = extract_number(it.get("Name"))
        if not num:
            continue
        targets.append(
            {"id": it["Id"], "name": it.get("Name") or "", "number": num,
             "has_cover": has_cover}
        )
    return targets


def search_one(item):
    """返回候选列表"""
    res = api("/Items/RemoteSearch/Movie", {
        "SearchInfo": {"Name": item["number"]},
        "ItemId": item["id"],
        "SearchProviderName": "MetaTube",
        "IncludeDisabledProviders": True,
    })
    return res if isinstance(res, list) else []


def pick_best(cands):
    """优先带封面的候选"""
    with_img = [c for c in cands if c.get("ImageUrl")]
    return (with_img or cands)[0] if cands else None


def apply_one(item, cand):
    return api(
        f"/Items/RemoteSearch/Apply/{item['id']}?ReplaceAllImages=true",
        cand, method="POST",
    )


def after_state(item_id):
    d = api(f"/Items/{item_id}")
    return {
        "name": d.get("Name") or "",
        "cover": bool((d.get("ImageTags") or {}).get("Primary")),
    }


def setup_console():
    """按控制台实际代码页输出，避免中文乱码。"""
    enc = "utf-8"
    try:
        if sys.platform == "win32":
            import ctypes
            cp = ctypes.windll.kernel32.GetConsoleOutputCP()
            if cp == 936:
                enc = "gbk"
            elif cp == 65001:
                enc = "utf-8"
            elif cp:
                enc = "cp%d" % cp
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding=enc, errors="replace")
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写入；不加此参数只预览")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 部")
    ap.add_argument("--sleep", type=float, default=1.5, help="每部之间等待秒数")
    args = ap.parse_args()

    setup_console()

    print("=" * 62)
    print(" 批量补标题 + 封面")
    print("=" * 62)

    if not check_server():
        print(f"\n[错误] 连不上后端 {SERVER}")
        print("请先双击 D:\\metatube\\START-METATUBE.cmd，确认黑窗口还在。")
        return 1
    print(f"\n[OK] 后端正常：{SERVER}")

    try:
        targets = fetch_targets()
    except Exception as e:
        print(f"[错误] 读取 Jellyfin 库失败：{e}")
        return 1

    if args.limit > 0:
        targets = targets[: args.limit]

    print(f"[OK] 待处理 {len(targets)} 部（缺封面且有番号）\n")

    if not args.apply:
        print("以下是将要处理的清单（预览模式，不会改动任何东西）：\n")
        for i, t in enumerate(targets, 1):
            print(f"  {i:>2}. {t['number']:<12} {t['name'][:42]}")
        print(f"\n确认无误后，加参数 --apply 执行：")
        print(f"  python batch_scrape.py --apply")
        return 0

    ok = skip = fail = 0
    start = time.time()

    for i, t in enumerate(targets, 1):
        tag = f"[{i}/{len(targets)}] {t['number']:<12}"
        try:
            cands = search_one(t)
        except Exception as e:
            print(f"{tag} 搜索失败：{str(e)[:40]}")
            fail += 1
            continue

        cand = pick_best(cands)
        if not cand:
            print(f"{tag} 无候选，跳过")
            skip += 1
            continue

        try:
            apply_one(t, cand)
        except Exception as e:
            print(f"{tag} 写入失败：{str(e)[:40]}")
            fail += 1
            continue

        time.sleep(2)
        try:
            st = after_state(t["id"])
        except Exception:
            st = {"name": "", "cover": False}

        mark = "封面OK" if st["cover"] else "封面未写"
        print(f"{tag} 完成  {mark}  标题→ {st['name'][:38]}")
        if st["cover"]:
            ok += 1
        else:
            fail += 1
        time.sleep(args.sleep)

    cost = int(time.time() - start)
    print("\n" + "=" * 62)
    print(f" 成功 {ok} 部 | 无候选 {skip} 部 | 失败 {fail} 部 | 用时 {cost} 秒")
    print("=" * 62)
    print("\n去 Jellyfin 里按 Ctrl+F5 强刷看效果。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
谷歌机翻（可选引擎）：只翻译 Jellyfin 里含日文假名的 Overview。

重要边界：
  - 只有在工具箱界面显式选择「谷歌机翻」后才会被调用；默认引擎仍是手机离线模型。
  - 本脚本不会主动扫描、分析或翻译任何内容；必须由用户点击步骤 7 / 8 才运行。
  - 空简介不处理；只动 Overview，不动标题、演员、封面等其他字段。
  - 需要经过本机代理访问 Google 翻译接口；简介会离开本机，请用户自行确认可接受。

用法（由 app.py 的 --_child 分发器或 python 调用）：
    google_overview.py                    # 预览：只列清单，不请求翻译、不写入
    google_overview.py --chars 10         # 试译：只取一条简介前 10 字，不写入
    google_overview.py --sample 1         # 试译完整的一条，不写入
    google_overview.py --apply            # 正式批量翻译并写回（需用户确认）
    google_overview.py --apply --limit 5  # 先写前 5 条
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ---------------- 可配置参数（全部可由 GUI 注入环境变量覆盖） ----------------
JF_URL = os.environ.get("JELLYFIN_URL", "").rstrip("/")
TOKEN = os.environ.get(
    "JELLYFIN_TOKEN", ""
)
LIB = os.environ.get(
    "JELLYFIN_LIBRARY_ID", ""
)
GOOGLE_URL = os.environ.get(
    "JELLYFIN_GOOGLE_URL",
    "https://translate.googleapis.com/translate_a/single",
)

_proxy = os.environ.get("GOOGLE_TRANSLATE_PROXY", "http://127.0.0.1:7897").strip()
if _proxy.lower() in ("", "none", "direct", "off"):
    PROXY = ""
else:
    PROXY = _proxy

_local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
DATA_DIR = os.environ.get(
    "JELLYFIN_TOOLBOX_DATA_DIR", os.path.join(_local, "JellyfinToolbox", "data")
)
DONE_FILE = os.path.join(DATA_DIR, "overview_done_google.json")
REPORT_FILE = os.path.join(DATA_DIR, "overview_report_google.json")
COMMON_REPORT = os.path.join(DATA_DIR, "overview_report.json")

KANA = re.compile(r"[\u3040-\u30ff]")
NUM = re.compile(r"(\d{0,3}[A-Za-z]{2,6})[-_ ]?(\d{2,5})")

# Jellyfin 在手机局域网内，必须直连，不能走 Google 用的出网代理。
JF_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
if PROXY:
    GOOGLE_OPENER = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
    )
else:
    GOOGLE_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------------- 基础 HTTP ----------------
def request_json(opener, url, data=None, headers=None, method=None, timeout=60):
    hdr = {"Accept": "application/json"}
    if headers:
        hdr.update(headers)
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        hdr["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdr, method=method)
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw) if raw.strip() else {}


def jf_get(path, timeout=60):
    return request_json(
        JF_OPENER, JF_URL + path,
        headers={"X-Emby-Token": TOKEN}, timeout=timeout,
    )


def jf_post(path, data, timeout=60):
    return request_json(
        JF_OPENER, JF_URL + path, data=data,
        headers={"X-Emby-Token": TOKEN}, method="POST", timeout=timeout,
    )


# ---------------- 断点 / 报告 ----------------
def md5(s):
    return hashlib.md5((s or "").encode("utf-8")).hexdigest()


def ensure_data_dir():
    try:
        Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def load_done():
    try:
        with open(DONE_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def save_done(ids):
    ensure_data_dir()
    try:
        with open(DONE_FILE, "w", encoding="utf-8") as f:
            json.dump(sorted(ids), f)
    except Exception:
        pass


def save_report(rows):
    payload = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": "google",
        "proxy": PROXY or "direct",
        "total_in_report": len(rows),
        "ok": sum(1 for r in rows if r["status"] == "ok"),
        "failed": sum(1 for r in rows if r["status"] == "failed"),
        "rows": rows,
    }
    ensure_data_dir()
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    for path in (REPORT_FILE, COMMON_REPORT):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception:
            pass
    return payload


# ---------------- 翻译 ----------------
def split_chunks(text, limit=800):
    """按句号/换行优先切块，避免 URL 过长；不改动原文信息。"""
    parts = []
    buf = ""
    for ch in text:
        buf += ch
        if len(buf) >= limit and ch in "。！？!?\n":
            parts.append(buf)
            buf = ""
    if buf:
        while len(buf) > limit:
            cut = buf.rfind(" ", 0, limit)
            if cut < limit // 2:
                cut = limit
            parts.append(buf[:cut])
            buf = buf[cut:]
        if buf:
            parts.append(buf)
    return [p for p in parts if p.strip()]


def parse_google_result(raw):
    try:
        obj = json.loads(raw)
    except Exception:
        return ""
    if isinstance(obj, list) and obj and isinstance(obj[0], list):
        return "".join(
            seg[0]
            for seg in obj[0]
            if isinstance(seg, list) and seg and isinstance(seg[0], str)
        )
    return ""


def google_translate(text, retries=2):
    """调用 Google 翻译接口。仅在用户显式选择本引擎后才会走到这里。"""
    chunks = split_chunks(text)
    if not chunks:
        return ""
    outs = []
    idx = 0
    for chunk in chunks:
        idx += 1
        query = urllib.parse.urlencode({
            "client": "gtx", "sl": "ja", "tl": "zh-CN", "dt": "t", "q": chunk,
        })
        url = GOOGLE_URL + "?" + query
        last = "空结果"
        for attempt in range(retries + 1):
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "Mozilla/5.0"}
                )
                with GOOGLE_OPENER.open(req, timeout=40) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                out = parse_google_result(raw).strip()
                if out:
                    outs.append(out)
                    break
                last = "空结果"
            except Exception as exc:
                last = str(exc)[:100]
            if attempt < retries:
                time.sleep(1.5)
        else:
            return "<翻译失败: 第%d/%d段 %s>" % (idx, len(chunks), last)
        if idx < len(chunks):
            time.sleep(0.2)
    return "".join(outs)


# ---------------- 条目 ----------------
def guess_number(name, path):
    base = os.path.splitext(os.path.basename(path or ""))[0]
    for src in (base, name or ""):
        m = NUM.search(src or "")
        if m:
            return "%s-%s" % (m.group(1).upper(), m.group(2))
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="正式写入 Jellyfin")
    ap.add_argument("--sample", type=int, default=0, help="试译前 N 条，只打印不写入")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条")
    ap.add_argument("--retry-failed", action="store_true", help="重跑上次失败的条目")
    ap.add_argument("--chars", type=int, default=0, help="只取简介前 N 字做快速测试，绝不写入")
    args = ap.parse_args()
    if args.chars > 0:
        args.apply = False
        args.sample = args.sample or 1

    items = jf_get(
        "/Items?ParentId=%s&Recursive=true&IncludeItemTypes=Movie,Video"
        "&Fields=Overview,Name,Path&Limit=1000" % LIB
    ).get("Items", [])

    kana_items = [it for it in items if KANA.search((it.get("Overview") or ""))]
    done = load_done()
    if args.retry_failed:
        try:
            with open(REPORT_FILE, encoding="utf-8") as f:
                old = json.load(f)
            failed_ids = {r["id"] for r in old.get("rows", []) if r["status"] == "failed"}
            done -= failed_ids
        except Exception:
            pass

    todo = [it for it in kana_items if it["Id"] not in done]
    if args.limit > 0:
        todo = todo[: args.limit]

    print("=" * 70)
    print(" 谷歌机翻（在线） - 仅简介")
    print("=" * 70)
    print(" 代理：%s" % (PROXY or "直连（未设置代理）"))
    print(" 注意：本次简介会经代理外发到 Google 翻译服务，请确认可接受。")
    print(" 库内 %d 部 | 含日文简介 %d 条 | 已完成 %d 条 | 本次待处理 %d 条"
          % (len(items), len(kana_items), len(kana_items) - len(todo), len(todo)))
    mode = "正式写入" if args.apply else (
        "测试前%d字" % args.chars if args.chars else
        ("试译%d条" % args.sample if args.sample else "仅预览")
    )
    print(" 模式：%s" % mode)
    print("-" * 70)

    if not todo:
        print("没有需要处理的条目（全部已完成或已跳过）。")
        save_report([])
        return 0

    if not args.apply and not args.sample:
        for i, it in enumerate(todo, 1):
            print("  %2d. %-14s 简介 %4d 字"
                  % (i, guess_number(it.get("Name"), it.get("Path")) or "(无番号)",
                     len((it.get("Overview") or "").strip())))
        print("\n预览模式未请求翻译、未写入。正式执行请加 --apply。")
        return 0

    run_count = min(args.sample, len(todo)) if args.sample else len(todo)
    rows = []
    ok = failed = 0
    start_all = time.time()

    for i, it in enumerate(todo[:run_count], 1):
        iid = it["Id"]
        number = guess_number(it.get("Name"), it.get("Path")) or "(无番号)"
        src = (it.get("Overview") or "").strip()
        if args.chars > 0:
            src = src[: args.chars]
        t0 = time.time()
        print("[%d/%d] %s  原文 %d 字 ..." % (i, run_count, number, len(src)), flush=True)
        translated = google_translate(src)

        if translated.startswith("<翻译失败:"):
            failed += 1
            status = "failed"
            print("      失败: %s" % translated, flush=True)
        else:
            status = "ok"
            print("      译文字数 %d | 耗时 %d 秒"
                  % (len(translated), int(time.time() - t0)), flush=True)
            if args.apply:
                try:
                    full = jf_get("/Items?Ids=%s" % iid)
                    target = (full.get("Items") or [it])[0]
                    target["Overview"] = translated
                    jf_post("/Items/%s" % iid, target)
                    check = (
                        jf_get("/Items?Ids=%s&Fields=Overview" % iid).get("Items") or [{}]
                    )[0]
                    if md5(check.get("Overview")) == md5(translated):
                        ok += 1
                        done.add(iid)
                        save_done(done)
                        print("      已写入并回读确认", flush=True)
                    else:
                        failed += 1
                        status = "failed"
                        print("      写入后回读不一致，请检查", flush=True)
                except Exception as exc:
                    failed += 1
                    status = "failed"
                    print("      写入失败: %s" % str(exc)[:100], flush=True)

        rows.append({
            "id": iid,
            "number": number,
            "engine": "google",
            "before_len": len(src),
            "after_len": len(translated) if status == "ok" else 0,
            "seconds": int(time.time() - t0),
            "status": status,
        })
        save_report(rows)

    report = save_report(rows)
    print("-" * 70)
    print("处理 %d 条 | 成功 %d | 失败 %d | 总耗时 %d 秒"
          % (len(rows), report["ok"], report["failed"], int(time.time() - start_all)))
    print("明细报告（不含原文/译文）: %s" % REPORT_FILE)
    if args.sample:
        print("试译模式未写入。满意后请用步骤 8 正式执行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量翻译 Jellyfin 视频简介（只翻简介，不动标题，不访问任何外网）

翻译由手机容器内的 llama-server（Qwen2.5-1.5B）完成：127.0.0.1:11434
数据源只有 Jellyfin 已有的 Overview 字段，不查任何网站、不调用在线翻译。

用法（由 run_overview.sh 在容器内调用）：
    python3 batch_overview.py                  # 预览：列清单，不翻译、不写入
    python3 batch_overview.py --sample 1       # 试译 1 条，只打印不写入
    python3 batch_overview.py --apply          # 正式批量翻译并写回
    python3 batch_overview.py --apply --limit 5 # 先跑 5 条
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.request

JF = "http://127.0.0.1:8096"
TOKEN = os.environ.get("JELLYFIN_TOKEN", "")
LIB = os.environ.get("JELLYFIN_LIBRARY_ID", "")
LLM = "http://127.0.0.1:11434/v1/chat/completions"
MODEL = "qwen2.5-1.5b"

BASE = "/opt/local-llm"
DONE_FILE = BASE + "/overview_done.json"
REPORT_FILE = BASE + "/overview_report.json"

KANA = re.compile(r"[\u3040-\u30ff]")
NUM = re.compile(r"(\d{0,3}[A-Za-z]{2,6})[-_ ]?(\d{2,5})")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def http_json(url, data=None, headers=None, method=None, timeout=300):
    hdr = {"Accept": "application/json"}
    if headers:
        hdr.update(headers)
    body = json.dumps(data).encode("utf-8") if data is not None else None
    if body is not None:
        hdr["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdr, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def jf_get(path, timeout=60):
    return http_json(JF + path, headers={"X-Emby-Token": TOKEN}, timeout=timeout)


def jf_post(path, data, timeout=60):
    return http_json(JF + path, data=data,
                     headers={"X-Emby-Token": TOKEN}, method="POST", timeout=timeout)


def guess_number(name, path):
    base = os.path.splitext(os.path.basename(path or ""))[0]
    for src in (base, name or ""):
        m = NUM.search(src or "")
        if m:
            return "%s-%s" % (m.group(1).upper(), m.group(2))
    return ""


def md5(s):
    return hashlib.md5((s or "").encode("utf-8")).hexdigest()


def load_done():
    try:
        with open(DONE_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def save_done(ids):
    try:
        with open(DONE_FILE, "w", encoding="utf-8") as f:
            json.dump(sorted(ids), f)
    except Exception:
        pass


def save_report(rows):
    payload = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_in_report": len(rows),
        "ok": sum(1 for r in rows if r["status"] == "ok"),
        "failed": sum(1 for r in rows if r["status"] == "failed"),
        "rows": rows,
    }
    try:
        with open(REPORT_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return payload


def llm_translate(text, retries=2):
    """只调用本机 llama-server；不访问外网。"""
    prompt = (
        "你是专业的日译中翻译。把下面的日文剧情简介翻成简体中文。\n"
        "要求：只输出译文本身，不要加引号、标题或解释；不要保留日文假名；"
        "人名和专有名词用常见中文写法；保持原文的信息量和语气。\n\n"
        "日文：%s\n中文：" % text
    )
    payload = {
        "model": MODEL,
        "temperature": 0.2,
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": prompt}],
    }
    last = ""
    for _ in range(retries + 1):
        try:
            d = http_json(LLM, data=payload, timeout=600)
            out = (d["choices"][0]["message"]["content"] or "").strip()
            out = re.sub(r"^\s*(中文|译文)[:：]\s*", "", out)
            out = out.strip().strip('"').strip("「」")
            if out:
                return out
            last = "空结果"
        except Exception as e:
            last = str(e)[:80]
            time.sleep(2)
    return "<翻译失败: %s>" % last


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
        f"/Items?ParentId={LIB}&Recursive=true&IncludeItemTypes=Movie,Video"
        "&Fields=Overview,Name,Path&Limit=1000"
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

    print("=" * 66)
    print(" 本地离线翻译 - 仅简介（Qwen2.5-1.5B / 127.0.0.1:11434）")
    print("=" * 66)
    print("库内 %d 部 | 含日文简介 %d 条 | 已完成 %d 条 | 本次待处理 %d 条"
          % (len(items), len(kana_items), len(kana_items) - len(todo), len(todo)))
    mode = "正式写入" if args.apply else ("测试前%d字" % args.chars if args.chars else
             ("试译%d条" % args.sample if args.sample else "仅预览"))
    print("模式: %s" % mode)
    print("-" * 66)
    if not todo:
        print("没有需要处理的条目（全部已完成或已跳过）。")
        save_report([])
        return 0

    if not args.apply and not args.sample:
        for i, it in enumerate(todo, 1):
            print("  %2d. %-14s 简介 %4d 字"
                  % (i, guess_number(it.get("Name"), it.get("Path")) or "(无番号)",
                     len((it.get("Overview") or "").strip())))
        print("\n预览模式未翻译、未写入。正式执行请加 --apply。")
        return 0

    run_count = args.sample if args.sample else len(todo)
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
        try:
            translated = llm_translate(src)
        except Exception as e:
            translated = "<翻译失败: %s>" % str(e)[:80]

        if translated.startswith("<翻译失败:"):
            failed += 1
            status = "failed"
            print("      失败: %s" % translated, flush=True)
        else:
            status = "ok"
            print("      译文字数 %d | 耗时 %d 秒" % (len(translated), int(time.time() - t0)), flush=True)
            if args.apply:
                full = jf_get(f"/Items?Ids={iid}")
                target = (full.get("Items") or [it])[0]
                target["Overview"] = translated
                try:
                    jf_post("/Items/" + iid, target)
                    check = (jf_get(f"/Items?Ids={iid}&Fields=Overview").get("Items") or [{}])[0]
                    if md5(check.get("Overview")) == md5(translated):
                        ok += 1
                        done.add(iid)
                        save_done(done)
                        print("      已写入并回读确认", flush=True)
                    else:
                        failed += 1
                        status = "failed"
                        print("      写入后回读不一致，请检查", flush=True)
                except Exception as e:
                    failed += 1
                    status = "failed"
                    print("      写入失败: %s" % str(e)[:80], flush=True)

        rows.append({
            "id": iid,
            "number": number,
            "before_len": len(src),
            "after_len": len(translated) if status == "ok" else 0,
            "seconds": int(time.time() - t0),
            "status": status,
        })
        save_report(rows)

    report = save_report(rows)
    print("-" * 66)
    print("处理 %d 条 | 成功 %d | 失败 %d | 总耗时 %d 秒"
          % (len(rows), report["ok"], report["failed"], int(time.time() - start_all)))
    print("明细报告（不含原文/译文）: %s" % REPORT_FILE)
    if args.sample:
        print("试译模式未写入。满意后请用批量入口正式执行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

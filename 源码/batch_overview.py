#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量翻译 Jellyfin 视频的简介与标题（不访问任何外网）

翻译由手机容器内的 llama-server（Qwen2.5-1.5B）完成：127.0.0.1:11434
数据源只有 Jellyfin 已有的 Overview / Name 字段，不查任何网站、不调用在线翻译。

第 13 轮起标题也翻（默认开，TRANSLATE_TITLE=0 或 --no-title 可退回只翻简介）：
  · 标题写成 `{番号} {中文标题}`，番号口径与 guess_number 同一条正则；
  · 原日文标题挪进 OriginalTitle 留存（已有别的 OriginalTitle 值时不覆盖）；
  · 写回恒为「整条 GET → 只改 Name/OriginalTitle/Overview → 整条 POST」，
    绝不裸发单字段 —— POST /Items/{id} 是整体替换，会把类型/演员/时长冲掉。

用法（由 run_overview.sh 在容器内调用）：
    python3 batch_overview.py                  # 预览：列清单，不翻译、不写入
    python3 batch_overview.py --sample 1       # 试译 1 条，只打印不写入
    python3 batch_overview.py --apply          # 正式批量翻译并写回
    python3 batch_overview.py --apply --limit 5 # 先跑 5 条
    python3 batch_overview.py --apply --no-title  # 只翻简介（老行为）
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.request

def _env(name, default=""):
    """环境变量读值：空串按未设置处理（配置里 library_id 可能是 ""）。"""
    v = os.environ.get(name)
    return v if v not in (None, "") else default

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



# 第 8 轮段 6/8：同一个脚本要跑三种部署形态（手机容器 / PC / NAS 远端），
# 所以地址、token、库 ID、模型名、断点路径都允许由 GUI 用环境变量注入。
# 不注入时保持原默认值 —— 手机容器里的行为一字不变。
JF = _env("JELLYFIN_URL", "http://127.0.0.1:8096").rstrip("/")
TOKEN = _env("JELLYFIN_TOKEN", "") or _settings_token()
LIB = _env("JELLYFIN_LIBRARY_ID", "2ee13988968248b1ba82ae48088bd2b0")
LLM = _env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/") + "/v1/chat/completions"
MODEL = _env("OVERVIEW_MODEL", "qwen2.5-1.5b")

BASE = _env("OVERVIEW_BASE", "/opt/local-llm")
DONE_FILE = _env("OVERVIEW_DONE_FILE", BASE + "/overview_done.json")
REPORT_FILE = _env("OVERVIEW_REPORT_FILE", BASE + "/overview_report.json")

# 第 13 轮：标题翻译开关（缺省开）。GUI 用 TRANSLATE_TITLE 注入，命令行另有 --no-title。
TRANSLATE_TITLE = _env("TRANSLATE_TITLE", "1").strip().lower() not in (
    "0", "false", "no", "off", "disable", "disabled")

KANA = re.compile(r"[\u3040-\u30ff]")
NUM = re.compile(r"(\d{0,3}[A-Za-z]{2,6})[-_ ]?(\d{2,5})")

# 整条取回要带的字段。少带一个，POST 回去就可能把它冲掉。
ITEM_FIELDS = ("Overview,Name,OriginalTitle,ProductionYear,Genres,People,"
               "RunTimeTicks,ImageTags,Path")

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


def jf_item(iid):
    """整条取回（/Items?Ids= 形式；/Items/{id} 直 GET 在 12.4 上会 400）。"""
    d = jf_get("/Items?Ids=%s&Fields=%s" % (iid, ITEM_FIELDS))
    its = d.get("Items") or []
    if its and isinstance(its[0], dict) and its[0].get("Id"):
        return its[0]
    return None


def write_item(iid, overview=None, cn_title=None, src_title=""):
    """整条 GET → 只改 Name / OriginalTitle / Overview → 整条 POST → 回读。

    返回 (ok, 写过的字段列表, 错误说明)。读不到完整条目就直接失败、**不写入** ——
    拿半截 DTO POST 回去会把类型/演员/时长一起冲掉（第 11 轮 91CM-108 的坑）。
    """
    cur = jf_item(iid)
    if cur is None:
        return False, [], "读不到完整条目，未写入（不退化为裸 POST）"

    want = {}
    if overview is not None:
        cur["Overview"] = overview
        want["Overview"] = overview
    if cn_title:
        old = (cur.get("Name") or src_title or "").strip()
        exist = (cur.get("OriginalTitle") or "").strip()
        if not exist or exist == old:
            cur["OriginalTitle"] = old        # 原日文标题留存，不丢
        cur["Name"] = cn_title
        want["Name"] = cn_title
        want["OriginalTitle"] = cur.get("OriginalTitle") or ""

    if not want:
        # 修复 5：旧版这里发空 POST 也算写入成功，导致标题没译成却报成功、写断点。
        return False, [], "没有字段需要写入（标题未译成且简介无需翻译）"

    jf_post("/Items/" + iid, cur)

    chk = jf_item(iid) or {}
    bad = [k for k, v in want.items() if md5(chk.get(k)) != md5(v)]
    if bad:
        return False, [], "写入后回读不一致：%s" % "、".join(sorted(bad))
    return True, sorted(want.keys()), ""


def guess_number(name, path):
    base = os.path.splitext(os.path.basename(path or ""))[0]
    for src in (base, name or ""):
        m = NUM.search(src or "")
        if m:
            return "%s-%s" % (m.group(1).upper(), m.group(2))
    return ""


def md5(s):
    return hashlib.md5((s or "").encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 第 13 轮 · 标题
def split_code(title):
    """把标题拆成 (番号, 余下标题)。番号口径与 guess_number 同一条 NUM 正则。

    'SSNI-667 あいう' → ('SSNI-667', 'あいう')
    '91CM-108 标题'   → ('91CM-108', '标题')    # 数字前缀不丢
    '只有标题没番号'   → ('', '只有标题没番号')
    """
    t = (title or "").strip()
    m = NUM.search(t)
    if not m:
        return "", t
    code = "%s-%s" % (m.group(1).upper(), m.group(2))
    rest = (t[:m.start()] + " " + t[m.end():])
    rest = re.sub(r"^[\s\-_:：·]+|[\s\-_:：·]+$", "", rest)
    rest = re.sub(r"\s{2,}", " ", rest).strip()
    return code, rest


def compose_name(orig_title, cn_title):
    """{番号} {中文标题}；没有番号就只留中文，不留孤零零的空格。"""
    code, _rest = split_code(orig_title)
    cn = (cn_title or "").strip()
    return ("%s %s" % (code, cn)).strip() if code else cn


SENT_END_RE = re.compile(r"[。！!？?]")
TITLE_SRC_LIMIT = 60


def title_source(text):
    """从 OriginalTitle 抽第一句当标题源（修复 5）。

    Jellyfin 里 OriginalTitle 有时被塞整段日文文案（真机 HUNTC-533 198 字），
    整段送翻必然过不了 title_ok。取第一个完整短句（含句末标点），超长再截到 60 字。
    """
    s = (text or "").strip()
    if not s:
        return ""
    m = SENT_END_RE.search(s)
    if m:
        s = s[:m.end()]
    s = s.strip()
    if len(s) > TITLE_SRC_LIMIT:
        s = s[:TITLE_SRC_LIMIT].rstrip() + "…"
    return s.strip()


def title_todo(title, original_title="", enabled=True):
    """要不要翻这条标题。返回 (need, 待翻文本, 番号, 来源)。

    番号后仍有假名才翻；Name 只有番号时改从 OriginalTitle 取日文标题（修复 4）。
    中文/英文标题不重翻。兼容旧调用 title_todo(title, False)。
    """
    if isinstance(original_title, bool):
        enabled, original_title = original_title, ""
    if not enabled:
        return False, "", "", ""
    code, rest = split_code(title)
    if rest:
        return (True, rest, code, "name") if KANA.search(rest) else (False, "", code, "")
    src = title_source(original_title)
    if src and KANA.search(src):
        return True, src, code, "original"
    return False, "", code, ""


def title_ok(cn_text):
    """标题译文的基本体检：非空、不残留假名、不像解释性长句。"""
    t = (cn_text or "").strip()
    if not t or len(t) > 120:
        return False
    return not KANA.search(t)


def load_done():
    try:
        with open(DONE_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def _atomic_write(path, text):
    """先写 .tmp 再 os.replace：中途崩溃也不会留下 0 字节断点。

    第 14 轮实测：PC 侧 overview_done.json 与 overview_report.json 在同一秒变成
    0 字节（14:38:34），下次运行被判「断点损坏」→ 已翻过的条目全部重翻。
    旧的 open(path,"w") 会先截断再写，写之前崩溃就是 0 字节。
    """
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def save_done(ids):
    try:
        _atomic_write(DONE_FILE, json.dumps(sorted(ids)))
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
        _atomic_write(REPORT_FILE, json.dumps(payload, ensure_ascii=False, indent=1))
    except Exception:
        pass
    return payload


def llm_translate(text, retries=2, title=False):
    """只调用本机 llama-server；不访问外网。

    title=True 走标题专用 prompt（更短的上限、不许带番号/引号/解释），
    引擎还是同一个 —— 不新引依赖。
    """
    if title:
        prompt = (
            "你是专业的日译中翻译。把下面的日文影片标题翻成简体中文。\n"
            "要求：只输出译文本身，不要加番号、引号、书名号或任何解释；"
            "不要保留日文假名；尽量简短，保留原文语气。\n\n"
            "日文：%s\n中文：" % text
        )
        max_tokens, temperature = 96, 0.3
    else:
        prompt = (
            "你是专业的日译中翻译。把下面的日文剧情简介翻成简体中文。\n"
            "要求：只输出译文本身，不要加引号、标题或解释；不要保留日文假名；"
            "人名和专有名词用常见中文写法；保持原文的信息量和语气。\n\n"
            "日文：%s\n中文：" % text
        )
        max_tokens, temperature = 1024, 0.2
    payload = {
        "model": MODEL,
        "temperature": temperature,
        "max_tokens": max_tokens,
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


def _ids_from_arg(val):
    """解析 --only-ids：支持 `id1,id2` 与 `@文件` 两种写法（可混用）。

    走 @文件 是为了绕开 Windows 命令行 8191 字符上限：勾选几百条时
    ID 串会超长，GUI 写一份清单文件、这里读回来即可。
    """
    want = set()
    for part in str(val or "").split(","):
        part = part.strip()
        if not part:
            continue
        if part.startswith("@"):
            path = part[1:]
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except Exception as e:
                raise SystemExit("[错误] 读不到 ID 清单文件：%s（%s）" % (path, e))
            for line in text.replace(",", "\n").splitlines():
                line = line.strip()
                if line:
                    want.add(line)
        else:
            want.add(part)
    return want


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="正式写入 Jellyfin")
    ap.add_argument("--sample", type=int, default=0, help="试译前 N 条，只打印不写入")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条")
    ap.add_argument("--retry-failed", action="store_true", help="重跑上次失败的条目")
    ap.add_argument("--chars", type=int, default=0, help="只取简介前 N 字做快速测试，绝不写入")
    ap.add_argument("--only-ids", default="", help="只处理这些 ID（逗号分隔，或 @清单文件）")
    ap.add_argument("--no-title", action="store_true", help="只翻简介，不动标题（老行为）")
    args = ap.parse_args()
    if args.chars > 0:
        args.apply = False
        args.sample = args.sample or 1

    # 标题开关：环境变量 TRANSLATE_TITLE（GUI 注入）与 --no-title 任一说关就关
    title_on = TRANSLATE_TITLE and not args.no_title

    items = jf_get(
        f"/Items?ParentId={LIB}&Recursive=true&IncludeItemTypes=Movie,Video"
        "&Fields=Overview,Name,Path,OriginalTitle&Limit=1000"
    ).get("Items", [])

    def _needs(it):
        # 修复 4：按 Jellyfin 当前内容判定；断点记过但内容仍日文也要重翻
        return (bool(KANA.search((it.get("Overview") or ""))) or
                title_todo(it.get("Name"), it.get("OriginalTitle"), title_on)[0])

    kana_items = [it for it in items if KANA.search((it.get("Overview") or ""))]
    title_n = sum(1 for it in items
                  if title_todo(it.get("Name"), it.get("OriginalTitle"), title_on)[0])
    done = load_done()
    candidates = [it for it in items if _needs(it)]
    if args.retry_failed:
        try:
            with open(REPORT_FILE, encoding="utf-8") as f:
                old = json.load(f)
            failed_ids = {r["id"] for r in old.get("rows", []) if r["status"] == "failed"}
            candidates = [it for it in candidates if it["Id"] in failed_ids]
        except Exception:
            pass

    todo = candidates   # 不再按断点 id 排除
    if args.only_ids:
        want = _ids_from_arg(args.only_ids)
        todo = [it for it in todo if it["Id"] in want]
    if args.limit > 0:
        todo = todo[: args.limit]

    print("=" * 66)
    print(" 本地离线翻译 - 简介%s（Qwen2.5-1.5B / 127.0.0.1:11434）"
          % (" + 标题" if title_on else ""))
    print("=" * 66)
    print("库内 %d 部 | 含日文简介 %d 条 | 标题待翻 %d 条 | 断点 %d 条 | 本次待处理 %d 条"
          % (len(items), len(kana_items), title_n, len(done), len(todo)))
    mode = "正式写入" if args.apply else ("测试前%d字" % args.chars if args.chars else
             ("试译%d条" % args.sample if args.sample else "仅预览"))
    print("模式: %s | 标题: %s" % (mode, "翻（保留番号前缀）" if title_on else "不翻"))
    print("-" * 66)
    if not todo:
        print("没有需要处理的条目（全部已完成或已跳过）。")
        save_report([])
        return 0

    if not args.apply and not args.sample:
        for i, it in enumerate(todo, 1):
            no = guess_number(it.get("Name"), it.get("Path")) or "(无番号)"
            need_t, _tsrc, _code, _tfrom = title_todo(
                it.get("Name") or "", it.get("OriginalTitle"), title_on)
            print("  %2d. %-14s 简介 %4d 字%s"
                  % (i, no, len((it.get("Overview") or "").strip()),
                     "  · 标题也待翻" if need_t else ""))
        print("\n预览模式未翻译、未写入。正式执行请加 --apply。")
        return 0

    run_count = args.sample if args.sample else len(todo)
    rows = []
    ok = failed = 0
    start_all = time.time()

    for i, it in enumerate(todo[:run_count], 1):
        iid = it["Id"]
        number = guess_number(it.get("Name"), it.get("Path")) or "(无番号)"
        ov_raw = (it.get("Overview") or "").strip()
        need_ov = bool(KANA.search(ov_raw))
        src = ov_raw[: args.chars] if args.chars > 0 else ov_raw
        src_title = (it.get("Name") or "").strip()
        # --chars 是简介快速测试，标题不跟着翻（省一次模型调用）
        do_title, title_src, _code, title_from = title_todo(
            src_title, it.get("OriginalTitle"), title_on and args.chars == 0)
        t0 = time.time()
        print("[%d/%d] %s  简介 %d 字%s%s ..."
              % (i, run_count, number, len(src),
                 " · 待翻" if need_ov else " · 无需翻",
                 " · 标题待翻" if do_title else ""), flush=True)
        if need_ov:
            try:
                translated = llm_translate(src)
            except Exception as e:
                translated = "<翻译失败: %s>" % str(e)[:80]
        else:
            translated = ""    # 空/中文简介：不翻译，也不写回 Overview（红线）

        # ---- 标题：失败只跳过标题，简介照写（单条失败不连坐）
        cn_title, title_note, title_state = "", "", "off"
        if do_title:
            title_state = "failed"
            try:
                t_cn = llm_translate(title_src, title=True)
            except Exception as e:
                t_cn = "<翻译失败: %s>" % str(e)[:80]
            if t_cn.startswith("<翻译失败:"):
                title_note = "标题未译（引擎无响应），本条只写已翻译字段"
            elif not title_ok(t_cn):
                title_note = "标题译文不合格（残留假名或过长），本条只写已翻译字段"
            else:
                cn_title = compose_name(src_title, t_cn)
                title_state = "ok"

        # 修复 5：标题没译成、简介也不用翻 → 没有任何字段可写。
        # 旧版把空 POST 当成功并写断点，界面显示成功但内容没变，刷新清单又回来。
        no_field = (not need_ov and not cn_title)
        if translated.startswith("<翻译失败:"):
            failed += 1
            status = "failed"
            print("      失败: %s" % translated, flush=True)
        elif no_field:
            failed += 1
            status = "failed"
            reason = "标题未译成，无任何字段写入（%s）" % (
                title_note or "简介无需翻译")
            print("      失败: %s" % reason, flush=True)
        else:
            status = "ok"
            print("      %s | 耗时 %d 秒"
                  % (("译文字数 %d" % len(translated)) if need_ov else "简介无需翻译",
                     int(time.time() - t0)), flush=True)
            if cn_title:
                print("      标题 %s → %s" % (number, cn_title), flush=True)
            elif title_note:
                print("      " + title_note, flush=True)
            if args.apply:
                # 整条 GET → 只改 Name/OriginalTitle/Overview → 整条 POST → 回读
                okk, _fields, err = write_item(
                    iid, overview=translated if need_ov else None,
                    cn_title=cn_title, src_title=src_title)
                if okk:
                    ok += 1
                    done.add(iid)
                    save_done(done)
                    print("      已写入并回读确认", flush=True)
                else:
                    failed += 1
                    status = "failed"
                    print("      写入失败: %s" % (err or "未知原因"), flush=True)

        rows.append({
            "id": iid,
            "number": number,
            "title_before": src_title,
            "title_after": cn_title,
            "title_status": title_state,
            "title_from": title_from,
            "need_ov": need_ov,
            "before_len": len(src),
            "after_len": len(translated) if status == "ok" else 0,
            "seconds": int(time.time() - t0),
            "status": status,
            "reason": (("无字段写入；" if no_field else "") + (title_note or "")),
        })
        save_report(rows)

    report = save_report(rows)
    n_title = sum(1 for r in rows if r.get("title_status") == "ok")
    print("-" * 66)
    print("处理 %d 条 | 成功 %d | 失败 %d | 标题已翻 %d 条 | 总耗时 %d 秒"
          % (len(rows), report["ok"], report["failed"], n_title,
             int(time.time() - start_all)))
    print("明细报告（不含简介原文/译文；标题记原名→新名）: %s" % REPORT_FILE)
    if args.sample:
        print("试译模式未写入。满意后请用批量入口正式执行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

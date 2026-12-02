# -*- coding: utf-8 -*-
"""第 13 轮 · 真机端到端（一条真实条目，touched 标记 + finally 还原）

规矩（第 11 轮事故后立的）：
  · 只动一条，动之前先把 Name/Overview/OriginalTitle/Genres/People/Year/Ticks/ImageTags
    整份快照存下来；
  · 全程只走「整条 GET → 改三项 → 整条 POST」，绝不裸发单字段；
  · finally 里无论如何还原，并用 **独立实现**（core.poster_meta，不走被测脚本）
    复核回到原值；
  · 断点/报告写到临时目录，不污染正式 overview_done。

两种引擎：
  --engine google  谷歌机翻（经代理）。出口被限流（429）时当场告知，不落库。
  --engine mock    本地桩引擎（默认）。只验「写回链路 + 字段保全 + OriginalTitle」，
                   译文是写死的，报告里会标明 —— 真引擎不可用时的退路。

用法：<python> _dev/e2e_real_title.py [--engine mock|google]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import poster_meta as PM  # noqa: E402
from core import probe  # noqa: E402

CFG = probe.load_settings()
TMP = tempfile.mkdtemp(prefix="jf-r13-real-")
EVID = os.path.join(ROOT, "_dev", "r13_real_evidence.json")
WATCH = ("Name", "Overview", "OriginalTitle", "Genres", "People",
         "ProductionYear", "RunTimeTicks", "ImageTags")
KANA = re.compile(r"[\u3040-\u30ff]")

MOCK_TITLE = "颜面与尻颜骑的浓密一日"
MOCK_OV = "（桩译）本条简介由本地假引擎生成，只用于验证写回链路与字段保全。"


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- 桩引擎
class MockLLM(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw)
        except Exception:
            body = {}
        prompt = (body.get("messages") or [{}])[0].get("content", "")
        out = MOCK_TITLE if "影片标题" in prompt else MOCK_OV
        data = json.dumps({"choices": [{"message": {"content": out}}]},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_mock():
    srv = HTTPServer(("127.0.0.1", 0), MockLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---------------------------------------------------------------- 数据
def listing():
    base = str(CFG.get("jellyfin_url")).rstrip("/")
    lib = str(CFG.get("library_id") or "").strip() or "2ee13988968248b1ba82ae48088bd2b0"
    url = ("%s/Items?ParentId=%s&Recursive=true&IncludeItemTypes=Movie,Video"
           "&Fields=Overview,Name,Path&Limit=1000" % (base, lib))
    req = urllib.request.Request(url, headers={
        "X-Emby-Token": str(CFG.get("jellyfin_token") or "")})
    with PM._opener().open(req, timeout=20) as r:
        return json.loads(r.read(8 << 20).decode("utf-8", "replace")).get("Items") or []


def snapshot(iid):
    it, err = PM.get_item(CFG, iid)
    if it is None:
        raise SystemExit("读不到条目 %s：%s" % (iid, err))
    snap = {k: it.get(k) for k in WATCH}
    snap["Id"] = iid
    return snap


def restore(iid, base):
    """整条 GET → 只写回三项 → 整条 POST（独立于被测脚本的实现）。"""
    it, err = PM.get_item(CFG, iid)
    if it is None:
        return False, "读不到条目：%s" % err
    for k in ("Name", "Overview", "OriginalTitle"):
        it[k] = base.get(k) or ""
    ok, msg = PM._update_item(CFG, iid, it)
    return ok, msg


def run_engine(iid, engine, mock_port=0):
    data_dir = os.path.join(TMP, "data")
    os.makedirs(data_dir, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "JELLYFIN_URL": str(CFG.get("jellyfin_url")),
        "JELLYFIN_TOKEN": str(CFG.get("jellyfin_token") or ""),
        "JELLYFIN_LIBRARY_ID": str(CFG.get("library_id") or ""),
        "GOOGLE_TRANSLATE_PROXY": "http://%s:%s" % (
            CFG.get("proxy_host") or "127.0.0.1", CFG.get("proxy_port") or 7897),
        "JELLYFIN_TOOLBOX_DATA_DIR": data_dir,
        "TRANSLATE_TITLE": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    })
    if engine == "mock":
        env["OLLAMA_URL"] = "http://127.0.0.1:%d" % mock_port
        env["OVERVIEW_MODEL"] = "r13-mock"
        # 断点/报告一律落临时目录：默认值是 /opt/local-llm/，跑一次就可能把
        # 这条 id 记成「已完成」，用户正式跑时会跳过它（第 6.5 轮踩过的坑）。
        env["OVERVIEW_DONE_FILE"] = os.path.join(data_dir, "overview_done.json")
        env["OVERVIEW_REPORT_FILE"] = os.path.join(data_dir, "overview_report.json")
        script = "batch_overview.py"
    else:
        script = "google_overview.py"
    p = subprocess.run([sys.executable, os.path.join(ROOT, script),
                        "--apply", "--only-ids", iid],
                       cwd=ROOT, env=env, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=600)
    return (p.stdout or "") + (p.stderr or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="mock", choices=("mock", "google"))
    ap.add_argument("--id", default="", help="指定 ItemId；空则自动挑第一条日文标题+日文简介")
    a = ap.parse_args()

    items = listing()
    log("库内 %d 条 | 引擎 %s" % (len(items), a.engine))
    if a.id:
        cand = [it for it in items if it.get("Id") == a.id]
    else:
        cand = [it for it in items
                if KANA.search(it.get("Name") or "") and KANA.search(it.get("Overview") or "")]
    if not cand:
        log("没有「日文标题 + 日文简介」的条目，无法验这条改动")
        return 2
    tgt = cand[0]
    iid = tgt["Id"]
    log("目标条目：%s / %s" % (iid, (tgt.get("Name") or "")[:46]))

    base = snapshot(iid)
    touched = {"id": iid, "name": base.get("Name"), "at": time.strftime("%F %T")}
    # 落盘一份改动前快照：万一进程被强杀，还能照它手工还原
    with open(os.path.join(ROOT, "_dev", "r13_base_backup.json"), "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, indent=1)
    log("快照 Name=%r" % (base.get("Name") or ""))
    log("      OriginalTitle=%r Overview=%d 字 Genres=%d People=%d Year=%s"
        % (base.get("OriginalTitle") or "", len(base.get("Overview") or ""),
           len(base.get("Genres") or []), len(base.get("People") or []),
           base.get("ProductionYear")))

    mock = start_mock() if a.engine == "mock" else None
    out, after, restored, final, checks = "", {}, None, {}, {}
    try:
        out = run_engine(iid, a.engine, mock.server_address[1] if mock else 0)
        log("\n---------- 引擎输出 ----------")
        for ln in out.splitlines():
            log("  " + ln)
        log("---------- 输出结束 ----------\n")

        after = snapshot(iid)
        name = after.get("Name") or ""
        ov = after.get("Overview") or ""
        code, rest = PM.split_code(base.get("Name") or "")
        checks = {
            "B1 标题变 {番号} {中文}":
                bool(code) and name.startswith(code + " ") and not KANA.search(name)
                and name != (base.get("Name") or ""),
            "B2 番号前缀一字不差": name.split(" ")[0] == code,
            "B3 原日文标题进 OriginalTitle":
                (after.get("OriginalTitle") or "") == (base.get("Name") or ""),
            "B4 简介变中文且无假名":
                bool(ov) and not KANA.search(ov) and ov != (base.get("Overview") or ""),
            "B5 类型条数未变":
                len(after.get("Genres") or []) == len(base.get("Genres") or []),
            "B6 演员条数未变":
                len(after.get("People") or []) == len(base.get("People") or []),
            "B7 年份未变": after.get("ProductionYear") == base.get("ProductionYear"),
            "B8 时长未变": after.get("RunTimeTicks") == base.get("RunTimeTicks"),
            "B9 主图标记未变": after.get("ImageTags") == base.get("ImageTags"),
        }
        for k, v in checks.items():
            log("%-6s %s" % ("PASS" if v else "FAIL", k))
        log("\n写入后标题：%r" % name)
        log("写入后原题：%r" % (after.get("OriginalTitle") or ""))
    finally:
        if after and any(after.get(k) != base.get(k) for k in WATCH):
            ok, msg = restore(iid, base)
            restored = {"ok": ok, "msg": msg}
            log("\n[finally] 已还原：%s %s" % ("成功" if ok else "失败", msg))
        else:
            restored = {"ok": True, "msg": "条目无变化，未写入"}
            log("\n[finally] 条目无变化，未写入")
        final = snapshot(iid)
        same = all(final.get(k) == base.get(k) for k in WATCH)
        log("[独立复核] 回到改动前：%s" % ("是" if same else "否"))
        for k in WATCH:
            if final.get(k) != base.get(k):
                log("   %s: 期望 %r 实际 %r" % (k, base.get(k), final.get(k)))
        if mock:
            mock.shutdown()

    ev = {"engine": a.engine, "target": iid, "touched": touched,
          "checks": checks, "before": base, "after": after,
          "restored": restored, "final": final,
          "final_matches_before": all(final.get(k) == base.get(k) for k in WATCH),
          "engine_output": out, "at": time.strftime("%F %T"),
          "note": ("译文由本地桩引擎产出，仅验写回链路与字段保全"
                   if a.engine == "mock" else "谷歌机翻真译文")}
    with open(EVID, "w", encoding="utf-8") as f:
        json.dump(ev, f, ensure_ascii=False, indent=1)
    log("\n证据：%s" % EVID)
    return 0 if all(checks.values()) and restored and restored.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

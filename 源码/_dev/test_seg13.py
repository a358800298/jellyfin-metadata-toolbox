# -*- coding: utf-8 -*-
"""第 13 轮验收：翻译时标题一起翻（保留番号前缀）

对齐改动清单 + 三条红线：

  A 组 · 纯函数（不联网）
   A1  TRANSLATE_TITLE 缺省为开
   A2  split_code 五类番号样例（含 91CM/300MIUM 数字前缀）
   A3  compose_name 格式 {番号} {中文}，无番号只留中文
   A4  title_todo：日文标题要翻 / 中文标题不翻 / 纯番号不翻 / 关掉不翻
   A5  title_ok：空、残留假名、超长一律不合格
   A6  三处实现（两个脚本 + poster_meta）对同一批样例结论一致，不分叉
   A7  build_env 注入 TRANSLATE_TITLE=1
   A8  build_env 注入 TRANSLATE_TITLE=0
   A9  translate_title=False 时命令行带 --no-title
   A10 translate_title=True  时命令行不带 --no-title
   A11 根目录与 scripts/ 的 batch_overview.py 逐字节一致
   A12 根目录与 scripts/ 的 google_overview.py 逐字节一致

  B 组 · 端到端（假 Jellyfin + 假 LLM，127.0.0.1，不碰真库）
   B1  标题变成 {番号} {中文}
   B2  原日文标题落进 OriginalTitle
   B3  简介变成中文
   B4  整体替换陷阱：Genres/People/ProductionYear/RunTimeTicks/ImageTags 一个不丢
   B5  数字前缀番号 91CM-108 不被截成 CM-108
   B6  已有 OriginalTitle（非原名）不被覆盖
   B7  已是中文的标题不重翻，Name 一字不动
   B8  输出含「已写入并回读确认」三条
   B9  报告 rows 记 title_before / title_after / title_status

  C 组 · 退回与失败
   C1  --no-title：Name 全不变、Overview 全变（老行为）
   C2  引擎不可用：三条全 failed、一条都没写进库（不连坐四灯）
   C3  读不到完整条目：拒绝写入，不出现裸 POST
   C4  回读不一致：该条标失败
   C5  标题译文不合格：只跳过标题，简介照写，且不误触「失败」计数

  D 组 · 红线
   D1  app.py 38 行 / 1443 字节 / md5 57c585ec… 未动

用法：<带 tkinter 的 python> _dev/test_seg13.py
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

RES = []


def add(name, ok, ev=""):
    RES.append((name, bool(ok), ev))
    print("%-6s %-44s %s  %s" % ("PASS" if ok else "FAIL", name,
                                 "PASS" if ok else "FAIL", ev), flush=True)


def hdr(s):
    print("\n" + "=" * 78 + "\n  " + s + "\n" + "=" * 78, flush=True)


def src_of(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ================================================================ 假服务端

FULL_COLS = ("Overview", "Name", "OriginalTitle", "ProductionYear",
             "Genres", "People", "RunTimeTicks", "ImageTags", "Path")
BASE_COLS = ("Name", "Overview", "Path")


def item(iid, name, overview, **kw):
    d = {"Id": iid, "Name": name, "Overview": overview,
         "Path": r"C:\media\%s.mkv" % iid}
    d.update(kw)
    return d


def seed():
    """三条：日文标题 + 数字前缀番号 + 中文标题（不该重翻）。"""
    return {
        "idA": item("idA", "SSNI-667 あいうえお 濃密な一日", "これは日本語の紹介文です。" * 3,
                    Genres=["単体作品", "巨乳", "中出し", "痴女", "人妻", "3P", "4P"],
                    People=[{"Name": "女優A", "Type": "Actor"},
                            {"Name": "監督B", "Type": "Director"}],
                    ProductionYear=2024, RunTimeTicks=8940000000,
                    ImageTags={"Primary": "aa11"}, OriginalTitle=""),
        "idB": item("idB", "91CM-108 すごい作品", "これも日本語の紹介です。" * 2,
                    Genres=["素人"], People=[], ProductionYear=2023,
                    RunTimeTicks=5400000000, ImageTags={"Primary": "bb22"},
                    OriginalTitle="既存の別名"),
        "idC": item("idC", "ABP-123 中文标题已就位", "まだ日本語のままの紹介。" * 2,
                    Genres=["単体作品"], People=[], ProductionYear=2022,
                    RunTimeTicks=3600000000, ImageTags={}, OriginalTitle=""),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    # ---------- 工具 ----------
    def _send(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8") if obj is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def _cols(self, q):
        want = (q.get("Fields") or [""])[0]
        cols = [c.strip() for c in want.split(",") if c.strip()]
        return cols or list(BASE_COLS)

    def _view(self, it, cols):
        out = {"Id": it["Id"]}
        for k in cols:
            if k in it:
                out[k] = it[k]
        return out

    # ---------- GET ----------
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        st = self.server.st
        if u.path != "/Items":
            return self._send({"error": "no route"}, 404)

        ids = q.get("Ids") or []
        if ids:
            iid = ids[0]
            if iid in st["hidden"]:
                # 模拟读不到完整 DTO（12.4 上 /Items/{id} 会 400，这里直接给空）
                return self._send({"Items": [], "TotalRecordCount": 0})
            it = st["store"].get(iid)
            cols = self._cols(q)
            return self._send({"Items": [self._view(it, cols)] if it else [],
                               "TotalRecordCount": 1 if it else 0})

        cols = self._cols(q)
        return self._send({"Items": [self._view(it, cols) for it in st["store"].values()],
                           "TotalRecordCount": len(st["store"])})

    # ---------- POST ----------
    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        st = self.server.st

        # ---- 假 LLM
        if u.path == "/v1/chat/completions":
            if st["llm_down"]:
                return self._send({"error": "engine down"}, 500)
            body = json.loads(raw or b"{}")
            prompt = (body.get("messages") or [{}])[0].get("content", "")
            if "影片标题" in prompt:
                st["llm_title_calls"] += 1
                if st["title_bad"]:
                    return self._send({"choices": [{"message": {
                        "content": "まだ日本語のままの标题"}}]})
                return self._send({"choices": [{"message": {"content": "浓密的一日"}}]})
            st["llm_ov_calls"] += 1
            return self._send({"choices": [{"message": {
                "content": "这是翻译后的中文简介。"}}]})

        # ---- 假 Jellyfin 写回（整体替换语义：收到什么就是什么）
        if u.path.startswith("/Items/"):
            iid = u.path.split("/")[2]
            dto = json.loads(raw or b"{}")
            st["posts"].append({"id": iid, "keys": sorted(dto.keys()), "body": dto})
            new = dict(dto)
            new.setdefault("Id", iid)
            st["store"][iid] = new
            if iid in st["rollback"]:
                st["store"][iid]["Overview"] = "回读不一致的旧值"
            return self._send({}, 200)

        return self._send({"error": "no route"}, 404)


def start_server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.st = {"store": seed(), "posts": [], "hidden": set(), "rollback": set(),
              "llm_down": False, "title_bad": False,
              "llm_title_calls": 0, "llm_ov_calls": 0}
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def reset(srv, **kw):
    st = srv.st
    st["store"] = seed()
    st["posts"] = []
    st["hidden"] = set()
    st["rollback"] = set()
    st["llm_down"] = False
    st["title_bad"] = False
    st["llm_title_calls"] = 0
    st["llm_ov_calls"] = 0
    for k, v in kw.items():
        st[k] = v


_RUN_SEQ = [0]


def run_script(srv, tmp, args, title_env="1"):
    """以子进程跑 batch_overview.py（与 GUI 调用同一条路）。"""
    port = srv.server_address[1]
    base = "http://127.0.0.1:%d" % port
    _RUN_SEQ[0] += 1
    tag = _RUN_SEQ[0]
    env = os.environ.copy()
    env.update({
        "JELLYFIN_URL": base,
        "JELLYFIN_TOKEN": "seg13-fake-token",
        "JELLYFIN_LIBRARY_ID": "lib13",
        "OLLAMA_URL": base,
        "OVERVIEW_MODEL": "seg13-mock",
        "OVERVIEW_DONE_FILE": os.path.join(tmp, "done_%d.json" % tag),
        "OVERVIEW_REPORT_FILE": os.path.join(tmp, "report_%d.json" % tag),
        "TRANSLATE_TITLE": title_env,
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "PYTHONIOENCODING": "utf-8",
    })
    p = subprocess.run([sys.executable, os.path.join(ROOT, "batch_overview.py")] + args,
                       cwd=ROOT, env=env, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=180)
    return (p.stdout or "") + (p.stderr or "")


# ================================================================ A 组

def group_a():
    hdr("A 组 · 纯函数与配置（不联网）")
    import batch_overview as B
    import google_overview as G
    from core import poster_meta as PM
    from core import translate as TR

    add("A1 TRANSLATE_TITLE 缺省为开",
        B.TRANSLATE_TITLE is True and G.TRANSLATE_TITLE is True,
        "batch=%r google=%r" % (B.TRANSLATE_TITLE, G.TRANSLATE_TITLE))

    cases = [("SSNI-667 あいうえお", "SSNI-667", "あいうえお"),
             ("91CM-108 すごい作品", "91CM-108", "すごい作品"),
             ("300MIUM-123 テスト", "300MIUM-123", "テスト"),
             ("中文标题没有假名", "", "中文标题没有假名"),
             ("ABP-123", "ABP-123", "")]
    bad = []
    for t, code, rest in cases:
        got = B.split_code(t)
        if got != (code, rest):
            bad.append("%r→%r(期望 %r)" % (t, got, (code, rest)))
    add("A2 split_code 五类番号样例", not bad, "；".join(bad) or "SSNI/91CM/300MIUM/无番号/纯番号 全对")

    add("A3 compose_name 保留番号前缀",
        B.compose_name("SSNI-667 あいう", "中文标题") == "SSNI-667 中文标题"
        and B.compose_name("没有番号", "中文标题") == "中文标题",
        "%r | %r" % (B.compose_name("SSNI-667 あいう", "中文标题"),
                     B.compose_name("没有番号", "中文标题")))

    t4 = (B.title_todo("SSNI-667 あいう")[0] is True
          and B.title_todo("ABP-123 中文标题")[0] is False
          and B.title_todo("ABP-123")[0] is False
          and B.title_todo("SSNI-667 あいう", False)[0] is False)
    add("A4 title_todo 四类判定", t4,
        "日文✓ 中文✗ 纯番号✗ 关闭✗")

    t5 = (not B.title_ok("") and not B.title_ok("中文あ") and not B.title_ok("长" * 130)
          and B.title_ok("中文标题"))
    add("A5 title_ok 体检", t5, "空✗ 残假名✗ 超长✗ 正常✓")

    samples = ["SSNI-667 あいう", "91CM-108 标题", "ABP-123", "300MIUM-9 テスト",
               "中文", "", "MDBK-407 顔面パイズリ", "SSIS-001 短い", "ABC-1 x",
               "1PONDO-010425_001 タイトル"]
    diff = []
    for s in samples:
        a, g, p = B.split_code(s), G.split_code(s), PM.split_code(s)
        if not (a == g == p):
            diff.append("%r: batch=%r google=%r meta=%r" % (s, a, g, p))
        if B.title_todo(s)[0] != PM.title_needs_translation(s):
            diff.append("%r 判定不一致" % s)
    add("A6 三处实现一致不分叉", not diff, "；".join(diff) or "%d 个样例三处同结论" % len(samples))

    e1 = TR.build_env({"jellyfin_url": "http://x", "translate_title": True}, "offline-pc")
    e0 = TR.build_env({"jellyfin_url": "http://x", "translate_title": False}, "offline-pc")
    add("A7 build_env 注入 TRANSLATE_TITLE=1", e1.get("TRANSLATE_TITLE") == "1",
        "got %r" % e1.get("TRANSLATE_TITLE"))
    add("A8 build_env 注入 TRANSLATE_TITLE=0", e0.get("TRANSLATE_TITLE") == "0",
        "got %r" % e0.get("TRANSLATE_TITLE"))

    j_on = TR.TranslateJob({"translate_title": True}, "offline-pc", kind=TR.KIND_APPLY)
    j_off = TR.TranslateJob({"translate_title": False}, "offline-pc", kind=TR.KIND_APPLY)
    add("A9 关标题时命令行带 --no-title", "--no-title" in j_off._args(),
        "args=%r" % j_off._args())
    add("A10 开标题时命令行不带 --no-title", "--no-title" not in j_on._args(),
        "args=%r" % j_on._args())

    for rel, label in (("batch_overview.py", "A11"), ("google_overview.py", "A12")):
        a = hashlib.md5(open(os.path.join(ROOT, rel), "rb").read()).hexdigest()
        b = hashlib.md5(open(os.path.join(ROOT, "scripts", rel), "rb").read()).hexdigest()
        add("%s %s 根目录与 scripts/ 一致" % (label, rel), a == b, "%s / %s" % (a[:12], b[:12]))


# ================================================================ B 组

def group_b(srv, tmp):
    hdr("B 组 · 端到端（假 Jellyfin + 假 LLM）")
    reset(srv)
    out = run_script(srv, tmp, ["--apply"])
    store = srv.st["store"]
    posts = srv.st["posts"]

    a, b, c = store["idA"], store["idB"], store["idC"]
    add("B1 标题变成 {番号} {中文}", a["Name"] == "SSNI-667 浓密的一日",
        "Name=%r" % a["Name"])
    add("B2 原日文标题落进 OriginalTitle",
        a["OriginalTitle"] == "SSNI-667 あいうえお 濃密な一日",
        "OriginalTitle=%r" % a["OriginalTitle"])
    add("B3 简介变成中文", a["Overview"] == "这是翻译后的中文简介。",
        "Overview=%r" % a["Overview"][:30])

    keep = (a.get("Genres") == seed()["idA"]["Genres"]
            and a.get("People") == seed()["idA"]["People"]
            and a.get("ProductionYear") == 2024
            and a.get("RunTimeTicks") == 8940000000
            and a.get("ImageTags") == {"Primary": "aa11"})
    add("B4 整体替换陷阱：其余字段一个不丢", keep,
        "Genres=%d People=%d Year=%s Ticks=%s Tags=%s"
        % (len(a.get("Genres") or []), len(a.get("People") or []),
           a.get("ProductionYear"), a.get("RunTimeTicks"), a.get("ImageTags")))

    add("B5 数字前缀番号 91CM-108 未被截断", b["Name"] == "91CM-108 浓密的一日",
        "Name=%r" % b["Name"])
    add("B6 已有 OriginalTitle 不被覆盖", b["OriginalTitle"] == "既存の別名",
        "OriginalTitle=%r" % b["OriginalTitle"])
    add("B7 已是中文的标题不重翻", c["Name"] == "ABP-123 中文标题已就位",
        "Name=%r" % c["Name"])

    n_ok = out.count("已写入并回读确认")
    add("B8 输出含「已写入并回读确认」三条", n_ok == 3, "出现 %d 次" % n_ok)

    rep = None
    for fn in os.listdir(tmp):
        if fn.startswith("report_") and fn.endswith(".json"):
            try:
                d = json.load(open(os.path.join(tmp, fn), encoding="utf-8"))
            except Exception:
                continue
            if len(d.get("rows") or []) == 3:
                rep = d
    rows = (rep or {}).get("rows") or []
    by = {r["id"]: r for r in rows}
    b9 = (len(rows) == 3
          and by.get("idA", {}).get("title_before") == "SSNI-667 あいうえお 濃密な一日"
          and by.get("idA", {}).get("title_after") == "SSNI-667 浓密的一日"
          and by.get("idA", {}).get("title_status") == "ok"
          and by.get("idC", {}).get("title_status") == "off")
    add("B9 报告记 title_before/after/status", b9,
        "rows=%d 例=%r" % (len(rows), by.get("idA")))

    # POST 的 body 里必须带全量字段键（证明确实是整条 POST，而不是单字段）
    keys = posts[0]["keys"] if posts else []
    need = [k for k in ("Genres", "People", "RunTimeTicks", "ImageTags") if k not in keys]
    add("B10 POST 体是整条 DTO（非单字段）", posts and not need,
        "键 %d 个，缺 %r" % (len(keys), need))


# ================================================================ C 组

def group_c(srv, tmp):
    hdr("C 组 · 退回与失败")

    # ---- C1 --no-title
    reset(srv)
    out = run_script(srv, tmp, ["--apply", "--no-title"], title_env="0")
    store = srv.st["store"]
    c1 = (store["idA"]["Name"] == "SSNI-667 あいうえお 濃密な一日"
          and store["idB"]["Name"] == "91CM-108 すごい作品"
          and store["idA"]["Overview"] == "这是翻译后的中文简介。"
          and srv.st["llm_title_calls"] == 0)
    add("C1 --no-title 退回只翻简介", c1,
        "A.Name 未动 · A.Overview 已翻 · 标题调用 %d 次" % srv.st["llm_title_calls"])

    # ---- C2 引擎不可用
    reset(srv, llm_down=True)
    out = run_script(srv, tmp, ["--apply"], title_env="1")
    before = seed()
    untouched = all(srv.st["store"][k] == before[k] for k in before)
    n_fail = out.count("      失败: ")
    add("C2 引擎不可用：三条全 failed 且没写库",
        untouched and n_fail == 3 and not srv.st["posts"],
        "失败行 %d 次 · 写入 %d 次" % (n_fail, len(srv.st["posts"])))

    # ---- C3 读不到完整条目 → 拒绝写入
    reset(srv, hidden={"idA"})
    out = run_script(srv, tmp, ["--apply"], title_env="1")
    posted_ids = [p["id"] for p in srv.st["posts"]]
    c3 = ("idA" not in posted_ids
          and "读不到完整条目" in out
          and srv.st["store"]["idA"]["Name"] == "SSNI-667 あいうえお 濃密な一日")
    add("C3 读不到条目拒绝写入（无裸 POST）", c3,
        "POST 到 %r · 输出含提示=%s" % (posted_ids, "读不到完整条目" in out))

    # ---- C4 回读不一致 → 该条失败
    reset(srv, rollback={"idB"})
    out = run_script(srv, tmp, ["--apply"], title_env="1")
    ok_rows = out.count("已写入并回读确认")
    add("C4 回读不一致标该条失败", ok_rows == 2 and "回读不一致" in out,
        "回读确认 %d 条 · 出现不一致提示=%s" % (ok_rows, "回读不一致" in out))

    # ---- C5 标题译文不合格：只跳过标题，不误触失败计数
    reset(srv, title_bad=True)
    out = run_script(srv, tmp, ["--apply"], title_env="1")
    st = srv.st["store"]
    bad_lines = [ln for ln in out.splitlines() if "不合格" in ln]
    c5 = (st["idA"]["Name"] == "SSNI-667 あいうえお 濃密な一日"
          and st["idA"]["Overview"] == "这是翻译后的中文简介。"
          and out.count("已写入并回读确认") == 3
          and bad_lines
          and not any(h in bad_lines[0] for h in ("失败:", "翻译失败", "写入失败")))
    add("C5 标题不合格只跳标题、不误触失败", c5,
        "%.60s" % (bad_lines[0].strip() if bad_lines else "（无提示行）"))


# ================================================================ D 组

def group_d():
    hdr("D 组 · 红线")
    raw = open(os.path.join(ROOT, "app.py"), "rb").read()
    md5 = hashlib.md5(raw).hexdigest()
    lines = raw.count(b"\n") + (0 if raw.endswith(b"\n") else 1)
    add("D1 app.py 38 行 / 1443 字节 / md5 未动",
        lines == 38 and len(raw) == 1443 and md5 == "57c585ec47c67eb940fd262cc27d2a3c",
        "行 %d · 字节 %d · %s" % (lines, len(raw), md5))


def main():
    print("=" * 78)
    print("第 13 轮验收：翻译标题（保留番号前缀）")
    print("解释器：%s" % sys.version.split()[0])
    print("=" * 78)
    tmp = tempfile.mkdtemp(prefix="jf-seg13-")
    srv = start_server()
    try:
        group_a()
        group_b(srv, tmp)
        group_c(srv, tmp)
        group_d()
    finally:
        try:
            srv.shutdown()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    ok = sum(1 for _n, o, _e in RES if o)
    print("\n" + "=" * 78)
    for n, o, e in RES:
        if not o:
            print("  未过：%-40s %s" % (n, e))
    print("合计：%d / %d" % (ok, len(RES)))
    print("=" * 78)
    return 0 if ok == len(RES) else 1


if __name__ == "__main__":
    sys.exit(main())

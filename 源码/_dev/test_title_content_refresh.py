# -*- coding: utf-8 -*-
"""修复 4：待翻按 Jellyfin 当前内容判定（含纯番号取 OriginalTitle 标题）。

覆盖：三处 title_todo 口径一致 / 断点内仍日文要重回清单 / 空简介不翻 /
      两脚本 Fields 与 todo 口径 / 写回只改需要改的字段。
"""
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import scanner, translate as TR  # noqa: E402
import batch_overview as B                  # noqa: E402
import google_overview as G                 # noqa: E402

OK, FAIL = [], []


def add(name, cond, detail=""):
    (OK if cond else FAIL).append(name)
    print("%s %s%s" % ("PASS" if cond else "FAIL", name,
                       (" · " + detail) if detail else ""))


SAMPLES = [
    ("MDBK-407 顔面パイズリと尻顔騎", "", True, True, "name"),
    ("HUNTC-533", "今年から6月第三日曜日は兄の日", True, True, "original"),
    ("ABP-123 中文标题已就位", "旧日文标题", True, False, ""),
    ("91CM-108 English title", "", True, False, ""),
    ("ABP-123", "", True, False, ""),
    ("SSNI-667 あいう", "", False, False, ""),
]

for i, (name, orig, enabled, need, src) in enumerate(SAMPLES, 1):
    r = TR.title_todo(name, orig, enabled)
    add("A%d core.title_todo 判定" % i,
        r[0] is need and (not need or r[3] == src),
        "%r → %s" % (name[:24], r))

for label, mod in (("B", B), ("C", G)):
    agree = True
    for name, orig, enabled, need, src in SAMPLES:
        r = mod.title_todo(name, orig, enabled)
        agree = agree and r[0] is need and (not need or r[3] == src)
    add("%s 两脚本 title_todo 与 core 一致" % label, agree)

# ---------------- 扫描：按当前内容，不按断点 ----------------
ITEMS = [
    dict(Id="id-a", Name="MDBK-407 日本語タイトル", Overview="日本語の紹介文です。",
         Path="/media/MDBK-407.mkv", OriginalTitle=""),
    dict(Id="id-b", Name="HUNTC-533", Overview="已经是中文简介。",
         Path="/media/HUNTC-533.mkv", OriginalTitle="今年から6月第三日曜日は兄の日"),
    dict(Id="id-c", Name="ABP-123 中文标题", Overview="已经是中文简介。",
         Path="/media/ABP-123.mkv", OriginalTitle="旧日文标题"),
    dict(Id="id-d", Name="NOCODE-1", Overview="",
         Path="/media/NOCODE-1.mkv", OriginalTitle=""),
]
_real_fetch, _real_done = scanner.fetch_items, scanner.done_ids
scanner.fetch_items = lambda cfg, on_progress=None: (ITEMS, len(ITEMS), "")
scanner.done_ids = lambda cfg, mode: {
    "ids": {"id-a", "id-b", "id-c"}, "source": "mock", "broken": False,
    "size": 100, "count": 3, "msg": ""}
try:
    r = scanner.scan({}, "offline-phone")
finally:
    scanner.fetch_items, scanner.done_ids = _real_fetch, _real_done

nos = sorted(x["no"] for x in r["rows"])
add("D1 断点内仍日文标题/简介仍进待翻",
    nos == ["HUNTC-533", "MDBK-407"], "rows=%s" % nos)
row_b = next((x for x in r["rows"] if x["no"] == "HUNTC-533"), {})
row_a = next((x for x in r["rows"] if x["no"] == "MDBK-407"), {})
add("D2 纯番号标题标出 OriginalTitle 来源",
    row_b.get("title_from") == "original" and row_b.get("title_todo") is True
    and row_b.get("ov_kana") is False and "标题" in row_b.get("gaps", [])
    and "简介" not in row_b.get("gaps", []), str(row_b.get("gaps")))
add("D3 标题+简介双待翻同时标记",
    row_a.get("title_todo") is True and row_a.get("ov_kana") is True
    and "标题" in row_a.get("gaps", []) and "简介" in row_a.get("gaps", []))
add("D4 已翻完的中文标题与空简介不进待翻",
    all(x not in nos for x in ("ABP-123", "NOCODE-1")) and r["todo"] == 2,
    "todo=%d" % r["todo"])
add("D5 标题待翻计数", r["title_todo"] == 2, "title_todo=%d" % r["title_todo"])

# ---------------- 两脚本源码口径 ----------------
for label, path in (("E", Path(ROOT) / "batch_overview.py"),
                    ("F", Path(ROOT) / "google_overview.py")):
    src = path.read_text(encoding="utf-8")
    add("%s1 拉库带 OriginalTitle" % label,
        "Fields=Overview,Name,Path,OriginalTitle" in src)
    add("%s2 todo 不再按断点排除" % label,
        "todo = candidates" in src and "it[\"Id\"] not in done" not in src)
    add("%s3 空/中文简介不调用翻译" % label,
        "if need_ov:" in src or "if need_ov else \"\"" in src)
    add("%s4 写回不碰无需翻译的简介" % label,
        "overview=translated if need_ov else None" in src)
    add("%s5 报告记标题来源与简介需求" % label,
        "\"title_from\": title_from" in src and "\"need_ov\": need_ov" in src)

print("合计：%d / %d" % (len(OK), len(OK) + len(FAIL)))
sys.exit(1 if FAIL else 0)

# -*- coding: utf-8 -*-
"""修复 5：OriginalTitle 整段日文抽第一句 + 无字段写入不再假成功。

覆盖：三处 title_source 同口径 / 抽句后仍走 original 来源 /
      write_item 空 want 不发 POST / no_field 分支算失败且不写断点 /
      报告带 reason / GUI 失败关键字能捕获。
"""
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import translate as TR  # noqa: E402
import batch_overview as B         # noqa: E402
import google_overview as G        # noqa: E402

OK, FAIL = [], []


def add(name, cond, detail=""):
    (OK if cond else FAIL).append(name)
    print("%s %s%s" % ("PASS" if cond else "FAIL", name,
                       (" · " + detail) if detail else ""))


# 真机 HUNTC-533 的 OriginalTitle（198 字整段日文文案，这里取足量前缀）
LONG = ("今年から6月第三日曜日は年に一度の『兄の日』になりました！"
        "兄の言う事は絶対！この日ばかりはどんなお兄ちゃんでも妹とヤリたい放題！"
        "両親の前でもお構いなし！普段はケンカしまくりの仲が悪い妹でも、"
        "この日は感謝をこめて何でも言うことを聞かなきゃいけない！")
FIRST = "今年から6月第三日曜日は年に一度の『兄の日』になりました！"

# ---------------- A · 标题源抽取 ----------------
for label, mod in (("A1", TR), ("A2", B), ("A3", G)):
    got = mod.title_source(LONG)
    add("%s core/两脚本抽第一句" % label,
        got == FIRST and "！" not in got[:-1] and len(got) <= 60,
        "%d 字 → %d 字" % (len(LONG), len(got)))

add("A4 三处 title_source 输出完全一致",
    TR.title_source(LONG) == B.title_source(LONG) == G.title_source(LONG))

add("A5 无句末标点时截到 60 字",
    len(TR.title_source("あ" * 200)) == 61 and
    TR.title_source("あ" * 200).endswith("…"))

add("A6 空输入返回空",
    TR.title_source("") == "" and TR.title_source(None) == "")

add("A7 短日文标题不被拉伸",
    TR.title_source("兄の日") == "兄の日")

# ---------------- B · title_todo 用抽句后的源 ----------------
for label, mod in (("B1", TR), ("B2", B), ("B3", G)):
    need, src, code, from_ = mod.title_todo("HUNTC-533", LONG, True)
    add("%s title_todo 拿第一句而非整段" % label,
        need is True and src == FIRST and code == "HUNTC-533" and from_ == "original")

add("B4 中文标题仍不因 OriginalTitle 日文而误翻",
    TR.title_todo("ABP-123 中文标题已就位", LONG, True)[0] is False)

add("B5 关闭标题开关仍返回不翻",
    TR.title_todo("HUNTC-533", LONG, False)[0] is False)

# ---------------- C · write_item 空写入守卫（函数级 mock） ----------------
for label, mod in (("C1", B), ("C2", G)):
    posts = []
    real_item, real_post = mod.jf_item, mod.jf_post
    mod.jf_item = lambda iid: {"Id": iid, "Name": "HUNTC-533"}
    mod.jf_post = lambda *a, **k: posts.append(a)
    try:
        ok, fields, err = mod.write_item("item-x", overview=None, cn_title=None)
    finally:
        mod.jf_item, mod.jf_post = real_item, real_post
    add("%s 空字段时拒绝写入且不发 POST" % label,
        ok is False and fields == [] and not posts and "没有字段需要写入" in err,
        "posts=%d" % len(posts))

for label, mod in (("C3", B), ("C4", G)):
    store = {"Id": "item-y", "Name": "HUNTC-533", "Overview": "old"}
    posts = []
    real_item, real_post = mod.jf_item, mod.jf_post
    mod.jf_item = lambda iid: dict(store)
    mod.jf_post = lambda iid, cur: (store.update(cur), posts.append(iid))
    try:
        ok, fields, err = mod.write_item(
            "item-y", cn_title="HUNTC-533 兄の日", src_title="HUNTC-533")
    finally:
        mod.jf_item, mod.jf_post = real_item, real_post
    add("%s 有字段时仍正常写回" % label,
        ok is True and "Name" in fields and len(posts) == 1, str(fields))

# ---------------- D · 两脚本源码口径 ----------------
for label, path in (("D1", Path(ROOT) / "batch_overview.py"),
                    ("D2", Path(ROOT) / "google_overview.py")):
    src = path.read_text(encoding="utf-8")
    add("%s 源码含无字段失败分支" % label,
        "no_field = (not need_ov and not cn_title)" in src
        and "标题未译成，无任何字段写入" in src)
    add("%s 报告带 reason 字段" % label,
        '"reason": (("无字段写入；" if no_field else "") + (title_note or ""))' in src)
    add("%s 空写入守卫在 POST 之前" % label,
        src.index("if not want:") < src.index('jf_post("/Items/" + iid, cur)'))
    start = src.index("elif no_field:")
    end = src.index('        else:\n            status = "ok"', start)
    add("%s no_field 分支不写断点" % label,
        "done.add" not in src[start:end] and "save_done" not in src[start:end])
    add("%s 失败提示可被 GUI 捕获" % label,
        'print("      失败: %s" % reason, flush=True)' in src)

add("D3 GUI FAIL_HINTS 覆盖失败: 前缀",
    'FAIL_HINTS = ("失败:", "翻译失败", "写入失败", "写入后回读不一致")'
    in (Path(ROOT) / "core" / "translate.py").read_text(encoding="utf-8"))

# ---------------- E · 旧测试口径不回退 ----------------
add("E1 修复4 纯番号仍可进待翻", TR.title_todo("HUNTC-533", "兄の日", True)[0] is True)
add("E2 title_ok 仍拒绝长译文与假名",
    B.title_ok("中文标题") is True and B.title_ok("あいう") is False
    and B.title_ok("中" * 130) is False)

print("合计：%d / %d" % (len(OK), len(OK) + len(FAIL)))
sys.exit(1 if FAIL else 0)

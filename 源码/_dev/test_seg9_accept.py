# -*- coding: utf-8 -*-
"""第 9 轮段 5 · 公共页五项验收（可机器判定的部分）

覆盖：1 自检不连坐 / 3 扫描口径 / 4 行替换+ItemId+清断点+1 / 5 假番号拒绝 /
      6 后端已起不重启 / 7 只停自己。
第 2 条（grep）与第 8/9 条（日志/清理）分别由命令行 grep 与 _dev/test_cleanup_log.py 取证。

隔离：LOCALAPPDATA→临时目录，真实断点只读复制，不改一个字节。
用法：python _dev/test_seg9_accept.py
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_DATA = os.path.join(os.environ.get("LOCALAPPDATA", ""), "JellyfinToolbox", "data")
REAL_CFG = os.path.join(os.environ.get("LOCALAPPDATA", ""), "JellyfinToolbox",
                        "config", "user_settings.json")
with open(REAL_CFG, encoding="utf-8") as _f:      # 先抓真实配置（含 token），再换目录
    REAL_SETTINGS = json.load(_f)
TMP = tempfile.mkdtemp(prefix="jf-acc9-")
os.environ["LOCALAPPDATA"] = TMP
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import backend as BE, checkpoint, modes, probe, scanner, selftest   # noqa: E402
from paths import DATA_DIR, OVERVIEW_DONE, ensure_runtime_dirs                 # noqa: E402

ensure_runtime_dirs()
RES = {}


def hdr(t):
    print("\n" + "=" * 70)
    print(" " + t)
    print("=" * 70)


def copy_ckpt():
    src = os.path.join(REAL_DATA, "overview_done.json")
    with open(src, "rb") as f:
        raw = f.read()
    try:
        json.loads(raw.decode("utf-8"))
    except Exception:
        # 真实断点可能是 0 字节（第 14 轮实测：14:38 被写成 0 字节）。
        # 这里按「空断点」继续，只提示、不伪造进度；真实文件仍是只读。
        print("[提示] 真实断点不是合法 JSON（%d 字节）→ 本测试按空断点处理" % len(raw))
        raw = b"[]"
    with open(str(OVERVIEW_DONE), "wb") as f:
        f.write(raw)
    return raw


cfg = dict(probe.load_settings())
cfg.update(REAL_SETTINGS)          # token / jellyfin_url 用真实值，断点路径仍是隔离目录
print("隔离目录：", TMP)
print("真实断点：%s（只读复制）" % os.path.join(REAL_DATA, "overview_done.json"))

# ---------------------------------------------------------------- 1 自检不连坐
hdr("验收 1 · 断手机：只有手机项变黄，其余四项字节级不变")
base = selftest.run(cfg, modes.MODE_PC)
base_map = {i["key"]: (i["state"], i["detail"]) for i in base["items"]}
print("  基线：", {k: v[0] for k, v in base_map.items()}, "| 汇总", base["summary"])

_orig = selftest.check_phone
selftest.check_phone = lambda c: selftest._item("phone", probe.STATE_WARN,
                                               "192.168.0.145:8096 · 手机不可达（造态）")
try:
    off = selftest.run(cfg, modes.MODE_PC)
finally:
    selftest.check_phone = _orig
off_map = {i["key"]: (i["state"], i["detail"]) for i in off["items"]}
print("  造态后：", {k: v[0] for k, v in off_map.items()}, "| 汇总", off["summary"])
diffs = [k for k in base_map if base_map[k] != off_map[k]]
print("  变化的项：", diffs)
RES["A1"] = (diffs == ["phone"] and off_map["phone"][0] == "warn"
             and off["can_scan"] == base["can_scan"] and "selftest" not in off["failed"])

# ---------------------------------------------------------------- 3 扫描口径
hdr("验收 3 · 扫描口径：扫描计数与 Jellyfin 库自身计数一致（不看死数字）")
raw = copy_ckpt()
_REAL_CKPT = os.path.join(REAL_DATA, "overview_done.json")
_real_md5 = hashlib.md5(open(_REAL_CKPT, "rb").read()).hexdigest()
_items_now, total_now, _e = scanner.fetch_items(cfg)
_kana_ids0 = [str(it["Id"]) for it in _items_now
              if scanner.KANA.search(it.get("Overview") or "")]
if not json.loads(raw.decode("utf-8") or "[]") and _kana_ids0:
    # 真实断点损坏（0 字节）时构造临时断点，让「扫描口径」可验；只写隔离目录。
    raw = json.dumps([_kana_ids0[0]]).encode("utf-8")
    with open(str(OVERVIEW_DONE), "wb") as f:
        f.write(raw)
    print("[提示] 真实断点不可用 → 用 1 条含日文条目构造临时断点（仅隔离目录）")
ckpt_md5 = hashlib.md5(raw).hexdigest()
kana_now = sum(1 for it in _items_now if scanner.KANA.search(it.get("Overview") or ""))
r = scanner.scan(cfg, modes.MODE_PC)
print("  ", r["msg"])
print("   空简介 =", r["empty_overview"], "| 新增 =", r["new"])
print("   API 口径：库内 %s / 含日文 %s（库会变，断言只认「两边一致」）"
      % (total_now, kana_now))
# 断言口径：total / kana 与 API 一致；todo = rows + unmatched。
# 修复 4 起待翻按 Jellyfin 当前内容判定（含标题待翻），不再要求 done+todo==kana。
RES["A3"] = (r["ok"] and r["total"] == total_now and r["kana"] == kana_now
             and r["todo"] == len(r["rows"]) + len(r["unmatched"])
             and len(r["rows"]) == r["todo"])

# ---------------------------------------------------------------- 4 行 + ItemId + 清一条 +1
hdr("验收 4 · 断点不再决定待翻：清一条断点后待处理不变，行带 ItemId、字段齐全")
# 数据驱动：先量一次基线 todo，再精确移除「一个含日文的 id」，只允许它回涨。
# 旧版写死「todo==1」并顺手 ids[1:] 多砍一条，库/断点一变就误报。
ids = json.loads(raw.decode("utf-8"))
_items, _tot, _err = scanner.fetch_items(cfg)
kana_ids = [str(it["Id"]) for it in _items if scanner.KANA.search(it.get("Overview") or "")]
if not ids and kana_ids:
    # 真实断点已损坏（0 字节）时，用库里 1 条含日文条目构造临时断点，
    # 只为验证「移除一条 → todo +1」这条逻辑；只写隔离目录，不碰真实文件。
    ids = [kana_ids[0]]
    with open(str(OVERVIEW_DONE), "w", encoding="utf-8") as f:
        json.dump(ids, f)
    print("[提示] 断点为空 → 用 1 条含日文条目构造临时断点（仅隔离目录）")
base2 = scanner.scan(cfg, modes.MODE_PC)
todo0 = base2["todo"]
removed = kana_ids[0]
was_done = removed in ids                      # 在断点里 → 移除后它变待翻，todo +1
ids = [i for i in ids if i != removed]
with open(str(OVERVIEW_DONE), "w", encoding="utf-8") as f:
    json.dump(ids, f)
r2 = scanner.scan(cfg, modes.MODE_PC)
expect = todo0   # 修复 4：按当前内容判定，清断点不改变待翻数
print("  基线待处理 =%d；移除含日文条目 %s（原来%s断点）后 =%d，期望 %d"
      % (todo0, removed[:12], "在" if was_done else "不在", r2["todo"], expect))
hit = [row for row in r2["rows"] if row.get("id") == removed]
row = hit[0] if hit else (r2["rows"][0] if r2["rows"] else {})
print("  行字段：", sorted(row.keys()))
print("  行内容：no=%s id=%s chars=%s ov=%s gaps=%s" % (
    row.get("no"), (row.get("id") or "")[:12], row.get("chars"), row.get("ov"), row.get("gaps")))
RES["A4"] = (r2["todo"] == expect and bool(r2["rows"])
             and {"no", "id", "name", "chars", "title_zh", "cover", "ov", "gaps"} <= set(row.keys()))

# 复位
copy_ckpt()

# ---------------------------------------------------------------- 5 假番号拒绝
hdr("验收 5 · 假番号不匹配：拒绝执行，不退化全量")
from core import translate as TR
ids5, missing5 = TR.resolve_ids(cfg, ["ZZZ-999"])
print("  resolve_ids('ZZZ-999') →", ids5, missing5)
RES["A5"] = (ids5 == [] and missing5 == ["ZZZ-999"])

# ---------------------------------------------------------------- 6/7 后端
hdr("验收 6/7 · 后端：未起→启动→复用→只停自己")
print("  ready0 =", BE.is_ready(cfg))
s1 = BE.start(cfg, modes.MODE_PC)
print("  start1 =", {k: s1[k] for k in ("ok", "how", "pid")})
t0 = time.time()
s2 = BE.start(cfg, modes.MODE_PC)
print("  start2 =", {k: s2[k] for k in ("ok", "how")}, "耗时 %.2fs" % (time.time() - t0))
st = BE.stop(cfg)
time.sleep(1.0)
print("  stop   =", st["msg"], "| ready =", BE.is_ready(cfg), "| own =", BE.own_pids())
RES["A6"] = (not s1["ok"] is False) and s1["ok"] and s1["how"] == "started" \
            and s2["ok"] and s2["how"] == "already"
RES["A7"] = (st["ok"] and st["killed"] and not BE.is_ready(cfg) and not BE.own_pids())

# ---------------------------------------------------------------- 汇总
print("\n" + "-" * 70)
print("验收（可机器判定部分）：%d / %d PASS | %s"
      % (sum(1 for v in RES.values() if v), len(RES), RES))
print("真实断点文件未被本测试改动：",
      hashlib.md5(open(_REAL_CKPT, "rb").read()).hexdigest() == _real_md5,
      "（本测试用的是隔离副本，真实文件只读）")
print("-" * 70)

shutil.rmtree(TMP, ignore_errors=True)
sys.stdout.flush()
os._exit(0 if all(RES.values()) else 1)

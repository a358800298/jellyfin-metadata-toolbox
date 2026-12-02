# -*- coding: utf-8 -*-
"""第 8 轮 6–10 段 · 模块级自测（不碰 GUI，不动真实翻译）"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import checkpoint, modes, probe, translate


def hdr(t):
    print("\n" + "=" * 68)
    print(" " + t)
    print("=" * 68)


cfg = probe.load_settings()

hdr("T1 · 四模式预检（谷歌应被代理门禁挡住）")
for m in modes.MODES:
    job = translate.TranslateJob(cfg, m, kind=translate.KIND_PREVIEW)
    ok, msg = job.preflight(probe.STATE_OFF if m == modes.MODE_GOOGLE else None)
    print("  %-14s ok=%-5s %s" % (m, ok, msg or "-"))

hdr("T2 · 预检：代理绿了谷歌才放行")
job = translate.TranslateJob(cfg, modes.MODE_GOOGLE, kind=translate.KIND_PREVIEW)
print("  proxy=off  ->", job.preflight(probe.STATE_OFF))
print("  proxy=ok   ->", job.preflight(probe.STATE_OK))

hdr("T3 · NAS 仍指本机时应拒绝")
cfg2 = dict(cfg)
cfg2["ollama_url"] = "http://127.0.0.1:11434"
job = translate.TranslateJob(cfg2, modes.MODE_NAS, kind=translate.KIND_PREVIEW)
print("  ", job.preflight())

hdr("T4 · 0 字节源导出（验收第 3 条）")
zero = os.path.join(os.environ["TEMP"], "_ckpt_zero.json")
open(zero, "w").close()
dst = os.path.join(os.environ["TEMP"], "_ckpt_dst.json")
with open(dst, "w", encoding="utf-8") as f:
    f.write('["keep-me"]')
try:
    checkpoint.export_checkpoint(zero, dst)
    print("  [失败] 未报错")
except checkpoint.CheckpointError as e:
    print("  报错：", e)
print("  目标已删除：", not os.path.exists(dst))
os.remove(zero)

hdr("T5 · 手机 34 条 → PC 断点导入（验收第 4 条）")
info = checkpoint.read_phone(cfg)
print("  手机侧：", info["msg"])
res = checkpoint.import_to_pc(cfg, modes.MODE_PC, expect_count=info["count"], phone=info)
print("  导入  ：", res)
st = checkpoint.local_stats(modes.MODE_PC)
print("  PC 断点：size=%s count=%s broken=%s" % (st["size"], st["count"], st["broken"]))

hdr("T6 · pc / nas 共用同一断点（验收第 5 条）")
a = checkpoint.local_path(modes.MODE_PC)
b = checkpoint.local_path(modes.MODE_NAS)
c = checkpoint.local_path(modes.MODE_GOOGLE)
print("  pc     ->", a)
print("  nas    ->", b)
print("  同一文件：", a == b)
print("  谷歌独立：", c not in (a, b))
print("  pc 条数=%d / nas 条数=%d" % (checkpoint.local_stats(modes.MODE_PC)["count"],
                                     checkpoint.local_stats(modes.MODE_NAS)["count"]))

hdr("T7 · 调度真实跑一次 PREVIEW（offline-pc，不写入）")
logs = []
items = []
job = translate.TranslateJob(
    cfg, modes.MODE_PC, kind=translate.KIND_PREVIEW,
    on_event=lambda k, p: (logs.append(p) if k == "log" else
                           items.append(p) if k == "item" else None))
job.start()
for _ in range(120):
    if not job.is_running():
        break
    time.sleep(0.5)
print("  rc =", job.rc)
print("  日志最后 6 行：")
for line in logs[-6:]:
    print("    " + line[:110])

hdr("T8 · 耗时统计")
print("  offline-pc :", translate.average_seconds(modes.MODE_PC))
print("  google     :", translate.average_seconds(modes.MODE_GOOGLE))
print("  ETA(6)     :", translate.eta_seconds(modes.MODE_PC, 6))
print("  ETA(0)     :", translate.eta_seconds(modes.MODE_PC, 0))

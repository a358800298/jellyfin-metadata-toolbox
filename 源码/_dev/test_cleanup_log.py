# -*- coding: utf-8 -*-
"""第 9 轮段 4 自测：日志脱敏/轮转/导出 + 清理白名单与断点保护。

隔离：LOCALAPPDATA → 临时目录（真实 data/logs 不动）；TEMP 只造自己的子目录。
用法：python _dev/test_cleanup_log.py
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP_APP = tempfile.mkdtemp(prefix="jf-seg4-")
os.environ["LOCALAPPDATA"] = TMP_APP
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import cleanup, logging_util as LOG          # noqa: E402
from paths import DATA_DIR, LOGS_DIR, ensure_runtime_dirs  # noqa: E402

ensure_runtime_dirs()
RES = {}


def hdr(t):
    print("\n" + "=" * 68)
    print(" " + t)
    print("=" * 68)


TOKEN = "0123456789abcdef0123456789abcdef"

# ---------------------------------------------------------------- T1 脱敏
hdr("T1 · 脱敏：token / 鉴权头 / URL 参数")
raw = ('POST /Items X-Emby-Token: %s Authorization: Bearer abcdef123456 '
       '{"jellyfin_token":"%s","password":"p@ssw0rd"} '
       'http://192.168.0.145:8096/Items?api_key=%s' % (TOKEN, TOKEN, TOKEN))
out = LOG.redact(raw)
print("  脱敏后：", out)
leak = any(x for x in (TOKEN, "abcdef123456", "p@ssw0rd") if x in out)
print("  原始值是否残留：", leak)
RES["T1"] = (not leak) and out.count("***") >= 4

# ---------------------------------------------------------------- T2 落盘脱敏 + 原子写
hdr("T2 · 落盘：写入含 token 的日志，文件里不能有原文")
LOG.write("测试脱敏 token=%s" % TOKEN, tag="selftest")
p = str(LOG.app_log_path())
with open(p, encoding="utf-8") as f:
    body = f.read()
print("  文件路径：", p)
print("  最后一行：", body.strip().splitlines()[-1])
print("  残留原文：", TOKEN in body)
print("  无 .tmp 残留：", not os.path.exists(p + ".tmp"))
RES["T2"] = (TOKEN not in body) and os.path.getsize(p) > 0

# ---------------------------------------------------------------- T3 轮转
hdr("T3 · 轮转：超阈值切分为 .1")
with open(p, "a", encoding="utf-8") as f:
    f.write("x" * 200 + "\n")
rotated = LOG._rotate(LOG.app_log_path(), max_bytes=100)
rot = p + ".1"
print("  已轮转：", rotated, "| .1 存在：", os.path.exists(rot))
print("  新文件大小：", os.path.getsize(p) if os.path.exists(p) else -1)
RES["T3"] = rotated and os.path.exists(rot)

# ---------------------------------------------------------------- T4 导出
hdr("T4 · 导出：正常打包 + 0 字节守卫")
dst = os.path.join(TMP_APP, "export")
r = LOG.export_zip(dst)
print("  正常：", {k: r[k] for k in ("ok", "size", "files")}, r["msg"])
print("  产物：", [n for n in os.listdir(dst)] if os.path.isdir(dst) else [])
ok1 = r["ok"] and r["size"] > 0 and os.path.exists(r["path"])

_orig = LOG.log_files
LOG.log_files = lambda: []
r0 = LOG.export_zip(dst)
print("  无日志：", r0["ok"], r0["msg"])
LOG.log_files = _orig
RES["T4"] = ok1 and (not r0["ok"]) and ("没有可导出" in r0["msg"])

# ---------------------------------------------------------------- 造清理素材
hdr("T5 · 清理计划：白名单 / 断点保护")
temp_root = os.environ.get("TEMP")
tool_dir = os.path.join(temp_root, "jellyfin_toolbox")
prot_dir = os.path.join(temp_root, "jf-shot-protect")
for d in (tool_dir, prot_dir):
    os.makedirs(d, exist_ok=True)
with open(os.path.join(tool_dir, "junk.bin"), "wb") as f:
    f.write(b"0" * 2048)
with open(os.path.join(prot_dir, "overview_done.json"), "w", encoding="utf-8") as f:
    json.dump(["keep-me"], f)
data_tmp = str(DATA_DIR / "leftover.tmp")
with open(data_tmp, "w", encoding="utf-8") as f:
    f.write("tmp")

# 断点（受保护，且是 data 守卫的依据）
ckpt = str(DATA_DIR / "overview_done.json")
ckpt_ids = ["id-%02d" % i for i in range(34)]
with open(ckpt, "w", encoding="utf-8") as f:
    json.dump(ckpt_ids, f)
ckpt_md5 = hashlib.md5(open(ckpt, "rb").read()).hexdigest()

old_log = str(LOGS_DIR / "app_20200101.log")
with open(old_log, "w", encoding="utf-8") as f:
    f.write("old\n")
old = time.time() - 30 * 86400
os.utime(old_log, (old, old))

pl = cleanup.plan()
names = [(i["name"], i["skip"]) for t in pl["tiers"] for i in t["items"]]
print("  计划项：")
for n, s in names:
    print("    %-30s %s" % (n, s or "可删"))
print("  受保护：", cleanup.is_protected(ckpt),
      "| 白名单外：", cleanup._allowed(r"C:\Windows\win.ini"))
RES["T5"] = (cleanup.is_protected(ckpt)
             and not cleanup._allowed(r"C:\Windows\win.ini")
             and any("断点已保护" in s and "overview_done.json" in s for n, s in names))

# ---------------------------------------------------------------- T6 执行
hdr("T6 · 执行安全档 + 日志档：断点不动、受保护目录跳过")
res = cleanup.execute([cleanup.TIER_SAFE, cleanup.TIER_LOG])
print("  ", res["msg"])
print("  守卫：", res["guard"] or "-")
for i in res["skipped"]:
    print("    跳过 %-28s %s" % (i["name"], i["skip"]))
print("  断点 md5 不变：", hashlib.md5(open(ckpt, "rb").read()).hexdigest() == ckpt_md5)
print("  junk.bin 已删：", not os.path.exists(os.path.join(tool_dir, "junk.bin")))
print("  受保护目录仍在：", os.path.exists(os.path.join(prot_dir, "overview_done.json")))
print("  data 临时已删：", not os.path.exists(data_tmp))
print("  超期日志已删：", not os.path.exists(old_log))
RES["T6"] = (hashlib.md5(open(ckpt, "rb").read()).hexdigest() == ckpt_md5
             and not os.path.exists(os.path.join(tool_dir, "junk.bin"))
             and os.path.exists(os.path.join(prot_dir, "overview_done.json"))
             and not os.path.exists(data_tmp) and not os.path.exists(old_log))

# ---------------------------------------------------------------- T7 断点损坏时跳过 data
hdr("T7 · 共用断点损坏 → data 侧全跳过并提示")
with open(data_tmp, "w", encoding="utf-8") as f:
    f.write("tmp2")
with open(ckpt, "w", encoding="utf-8") as f:
    f.write("")                        # 造成 0 字节：断点损坏
res2 = cleanup.execute([cleanup.TIER_SAFE])
print("  守卫：", res2["guard"])
print("  data 临时仍在：", os.path.exists(data_tmp))
RES["T7"] = ("跳过 data" in (res2["guard"] or "")) and os.path.exists(data_tmp)

print("\n" + "-" * 68)
print("合计：%d / %d PASS | %s" % (sum(1 for v in RES.values() if v), len(RES), RES))
print("-" * 68)

os.remove(data_tmp)
shutil.rmtree(prot_dir, ignore_errors=True)
shutil.rmtree(tool_dir, ignore_errors=True)
shutil.rmtree(TMP_APP, ignore_errors=True)
sys.stdout.flush()
os._exit(0 if all(RES.values()) else 1)

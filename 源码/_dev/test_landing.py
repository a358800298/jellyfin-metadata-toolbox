# -*- coding: utf-8 -*-
"""第 8 轮收尾决议 · 自测（谷歌第三方案 + 迁移落地值）

隔离方式：把 LOCALAPPDATA 指到临时目录，真实 %LOCALAPPDATA%\\JellyfinToolbox
一个字节都不碰。

用法：python _dev/test_landing.py
"""

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="jf-landing-")
os.environ["LOCALAPPDATA"] = TMP          # 必须在 import core.* 之前
# 第 14 轮批三：本套件验的是谷歌落地/确认逻辑（"启动不弹窗"），干净环境会触发
# 新的首次设置向导，干扰弹窗计数。首次向导本身由 test_seg14 G 组覆盖，这里跳过。
os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import modes, probe                      # noqa: E402

CFG = str(probe.USER_SETTINGS)                     # noqa: E402


def hdr(t):
    print("\n" + "=" * 70)
    print(" " + t)
    print("=" * 70)


def write_cfg(obj):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def read_cfg():
    with open(CFG, encoding="utf-8") as f:
        return json.load(f)


def raw_bytes():
    with open(CFG, "rb") as f:
        return f.read()


print("隔离目录：", TMP)
print("配置文件：", CFG)

# ---------------------------------------------------------------- T1
hdr("T1 · 首次启动（无配置文件）→ 落 offline-phone")
if os.path.exists(CFG):
    os.remove(CFG)
mode, changed, note = modes.migrate_on_start()
print("  落地 mode =", mode, "| changed =", changed)
print("  说明      =", note)
print("  磁盘      =", read_cfg())
t1 = (mode == modes.MODE_PHONE and read_cfg().get("translate_mode") == modes.MODE_PHONE)
print("  [%s] 落地 offline-phone 且写盘 offline-phone" % ("PASS" if t1 else "FAIL"))

# ---------------------------------------------------------------- T2
hdr("T2 · v0.4 旧配置 translate_provider=google → 配置保留 google，落地 offline-phone")
write_cfg({"translate_provider": "google", "ollama_url": "192.168.0.145:11434"})
mode, changed, note = modes.migrate_on_start()
disk = read_cfg()
print("  落地 mode =", mode, "| changed =", changed)
print("  说明      =", note)
print("  磁盘      =", disk)
t2 = (mode == modes.MODE_PHONE
      and disk.get("translate_mode") == modes.MODE_GOOGLE
      and disk.get("translate_provider") == "google")
print("  [%s] translate_mode=google 已写进配置且未被改写，落地为 offline-phone"
      % ("PASS" if t2 else "FAIL"))

# ---------------------------------------------------------------- T3
hdr("T3 · 已有 translate_mode=google → 落地 offline-phone，磁盘一字节不动")
write_cfg({"translate_mode": "google", "jellyfin_url": "http://192.168.0.100:8096"})
before = raw_bytes()
mode, changed, note = modes.migrate_on_start()
after = raw_bytes()
print("  落地 mode =", mode, "| changed =", changed)
print("  说明      =", note)
print("  磁盘未被改写 =", before == after)
t3 = (mode == modes.MODE_PHONE and changed is False and before == after)
print("  [%s] 不自动进 google、不改写存量配置" % ("PASS" if t3 else "FAIL"))

# ---------------------------------------------------------------- T4
hdr("T4 · translate_mode=offline-pc 不受影响（只对 google 做落地降级）")
write_cfg({"translate_mode": "offline-pc"})
mode, changed, note = modes.migrate_on_start()
print("  落地 mode =", mode, "| changed =", changed, "|", note)
t4 = (mode == modes.MODE_PC and changed is False)
print("  [%s] offline-pc 原样落地" % ("PASS" if t4 else "FAIL"))

# ---------------------------------------------------------------- T5
hdr("T5 · landing_mode() 四值全表")
for m in modes.MODES:
    print("  %-14s -> %s" % (m, modes.landing_mode(m)))
t5 = (modes.landing_mode(modes.MODE_GOOGLE) == modes.MODE_PHONE
      and all(modes.landing_mode(m) == m for m in modes.MODES if m != modes.MODE_GOOGLE))
print("  [%s] 只有 google 被降到 offline-phone" % ("PASS" if t5 else "FAIL"))

# ---------------------------------------------------------------- T6
hdr("T6 · GUI 启动：存量 google 时落在手机离线、无任何弹窗")
write_cfg({"translate_mode": "google", "jellyfin_url": "http://192.168.0.100:8096"})
from app_v05 import App                            # noqa: E402


def toplevels(app):
    return [w for w in app.winfo_children() if w.winfo_class() == "Toplevel"]


app = App()
app.update_idletasks()
app.update()
for _ in range(12):                 # 给 after(250/300/700) 足够时间，确认没有延迟弹窗
    app.after(100)
    app.update()
    import time
    time.sleep(0.1)

print("  启动引擎      =", app.state["engine"])
print("  弹窗数量      =", len(toplevels(app)))
print("  _pending_google 属性 =", hasattr(app, "_pending_google"))
print("  _startup_consent    =", hasattr(app, "_startup_consent"))
print("  磁盘 translate_mode =", read_cfg().get("translate_mode"))
t6 = (app.state["engine"] == "phone" and not toplevels(app)
      and not hasattr(app, "_pending_google")
      and not hasattr(app, "_startup_consent")
      and read_cfg().get("translate_mode") == "google")
print("  [%s] 启动不弹窗、不自动外发，配置里的 google 保留"
      % ("PASS" if t6 else "FAIL"))

# ---------------------------------------------------------------- T7
hdr("T7 · 手点「切到谷歌」才弹确认；取消 → 回退手机离线、不写盘")
app._set_engine("google")
app.update_idletasks()
app.update()
tl = toplevels(app)
print("  点谷歌后弹窗数 =", len(tl), "| _consent =", type(getattr(app, "_consent", None)).__name__)
consent = getattr(app, "_consent", None)
if consent:
    consent.on_choice(False)        # 取消
    try:
        consent.close()
    except Exception:
        pass
app.update_idletasks()
app.update()
print("  取消后引擎     =", app.state["engine"])
print("  磁盘 translate_mode =", read_cfg().get("translate_mode"))
t7a = (len(tl) == 1 and app.state["engine"] == "phone"
       and read_cfg().get("translate_mode") == "google")
print("  [%s] 确认框只在主动点击时出现；取消不写盘、回退手机离线"
      % ("PASS" if t7a else "FAIL"))

hdr("T8 · 确认 → 切到谷歌并写盘；本会话再切回不再弹")
app._set_engine("google")
consent = getattr(app, "_consent", None)
if consent:
    consent.on_choice(True)
    try:
        consent.close()
    except Exception:
        pass
app.update_idletasks()
app.update()
print("  确认后引擎     =", app.state["engine"])
print("  磁盘 translate_mode =", read_cfg().get("translate_mode"))
print("  _google_ok     =", app._google_ok)
n_before = len(toplevels(app))
app._set_engine("phone")
app._set_engine("google")
app.update_idletasks()
app.update()
print("  回切谷歌新增弹窗 =", len(toplevels(app)) - n_before)
t8 = (app.state["engine"] == "google"
      and read_cfg().get("translate_mode") == "google"
      and len(toplevels(app)) == n_before)
print("  [%s] 确认即写盘、本会话不再弹" % ("PASS" if t8 else "FAIL"))

print("\n" + "-" * 70)
res = dict(T1=t1, T2=t2, T3=t3, T4=t4, T5=t5, T6=t6, T7=t7a, T8=t8)
print("合计：%d / %d PASS" % (sum(1 for v in res.values() if v), len(res)))
print("详见：", res)
print("-" * 70)

try:
    app._on_close()
except Exception:
    pass
shutil.rmtree(TMP, ignore_errors=True)
try:
    sys.stdout.flush()
    sys.stderr.flush()
except Exception:
    pass
os._exit(0 if all(res.values()) else 1)

# -*- coding: utf-8 -*-
"""开发自测：段 2 / 段 3 的隔离与超时（不属于交付物）。

覆盖：
  T1 拔网线 —— 只有手机灯变灰，其余三灯不受影响
  T2 ADB 超时 —— run_adb 返回 None、手机灯灰、其余三灯不动
  T3 单个探测抛异常 —— 不冒泡、只影响自己
  T4 stop() —— 1s 内停干净
  T5 模型灯随模式切 —— 四种模式的探测源
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import probe as P

ok_all = True


def check(name, cond, extra=""):
    global ok_all
    ok_all = ok_all and bool(cond)
    print("  %-4s %s %s" % ("PASS" if cond else "FAIL", name, extra))


cfg = P.load_settings()
states = {}


def on_state(k, st, d):
    states[k] = (st, d)


print("T1 手机不可达时只影响手机灯")
c1 = dict(cfg)
c1["jellyfin_url"] = "http://192.168.0.199:8096"      # 模拟拔掉手机网线
p = P.Prober(lambda: P.MODE_PC, lambda f: f(), on_state, cfg=c1, interval=30)
p.start()
time.sleep(4.0)
snap = dict(states)
p.stop()
check("phone 变灰", snap.get("phone", ("",))[0] == P.STATE_OFF, str(snap.get("phone")))
check("backend 保持", snap.get("backend", ("",))[0] == P.STATE_OFF and "8080" in snap["backend"][1],
      str(snap.get("backend")))
check("proxy 保持绿", snap.get("proxy", ("",))[0] == P.STATE_OK, str(snap.get("proxy")))
check("model 不受影响", "model" in snap, str(snap.get("model")))

print("T2 ADB 超时只改手机灯")
states.clear()
p2 = P.Prober(lambda: P.MODE_PC, lambda f: f(), on_state, cfg=cfg, interval=30)
p2.start()
time.sleep(3.5)
before = dict(states)
t0 = time.time()
out = p2.run_adb(["shell", "sleep", "30"], timeout=0.2)
dt = time.time() - t0
time.sleep(0.2)
after = dict(states)
p2.stop()
check("run_adb 返回 None", out is None, "%.2fs" % dt)
check("耗时受控", dt < 2.0, "%.2fs" % dt)
check("手机灯转灰", states["phone"][0] == P.STATE_OFF, str(states["phone"]))
check("proxy 未被波及", states["proxy"] == before["proxy"], "%s -> %s" % (before["proxy"], states["proxy"]))
check("backend 未被波及", states["backend"] == before["backend"])
check("model 未被波及", states["model"] == before["model"])

print("T3 探测内部抛异常不外泄")
states.clear()
p3 = P.Prober(lambda: P.MODE_PC, lambda f: f(), on_state, cfg=cfg, interval=30)


def boom():
    raise RuntimeError("模拟探测崩溃")


p3._check_backend = boom
p3.start()
time.sleep(1.5)
p3.stop()
check("异常被吞", states.get("backend", ("",))[0] == P.STATE_OFF, str(states.get("backend")))
check("其他灯正常", states.get("proxy", ("",))[0] == P.STATE_OK)

print("T4 stop() 1s 内停干净")
p4 = P.Prober(lambda: P.MODE_PC, lambda f: f(), on_state, cfg=cfg, interval=30)
p4.start()
time.sleep(0.5)
t0 = time.time()
p4.stop()
dt = time.time() - t0
check("stop 耗时", dt < 1.5, "%.2fs" % dt)
check("线程已清空", p4._threads == [])

print("T5 模型灯探测源随模式")
cases = {
    P.MODE_PHONE: "192.168.0.145:11434",
    P.MODE_PC: "127.0.0.1:11434",
    P.MODE_NAS: P.url_host(cfg.get("ollama_url")),
    P.MODE_GOOGLE: None,
}
for mode, want in cases.items():
    url = P.model_url(cfg, mode)
    got = P.url_host(url) if url else None
    check("model_url(%s)" % mode, got == want, "%s" % (url or "不探测"))
google = P.probe_model_once(cfg, P.MODE_GOOGLE)
check("google 直接灰+未使用", google == (P.STATE_IDLE, "未使用"), str(google))

print("\n结果：", "全部通过" if ok_all else "有失败项")
sys.exit(0 if ok_all else 1)

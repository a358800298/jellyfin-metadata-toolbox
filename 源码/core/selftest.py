# -*- coding: utf-8 -*-
"""
环境自检（第 9 轮 · 段 1 / 块一；第 14 轮改为四项）
==================================================
四项：后端 / 手机 / 代理 / 依赖。

第 14 轮为什么把「模型」拿出来
------------------------------
手机引擎的模型是**按需启动**的：run_overview.sh 进容器 `systemctl start llama-server`，
跑完再 stop 释放内存；服务又只 `--host 127.0.0.1`，PC 侧连手机 IP 的 11434 永远连不上。
所以「翻译前先要求 11434 在线」这件事本身与设计冲突，旧版 check_env 也是 adb forward
后只探端口。结论：模型不该做启动期硬门槛，改到点「翻译」时按引擎判（core/model_check.py）。

复用，不重写（照块一原文）：
  · 探测一律走第 8 轮 core/probe.py，不另写连接逻辑；
  · 本地探活 urllib 显式 ProxyHandler({}) 断 7897。

硬约束（块一）：
  · 跑独立线程，不阻塞 UI；
  · 某项失败只标该项，不 raise、不连坐（承第 8 轮红线 2，与 ADB 上限 5s 一致）；
  · 汇总结论只有三态：全部就绪 / 部分就绪 / 不可用，用来驱动「开始」按钮。

不碰 tkinter，不写盘（落盘由调用方接 logging_util）。
"""

import importlib.util
import os
import threading

try:
    from core import probe, modes
    from paths import resource_path
except ImportError:  # 源码直接跑 core/selftest.py 的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import probe, modes
    from paths import resource_path

# 汇总三态
SUM_READY = "ready"            # 全部就绪
SUM_PARTIAL = "partial"        # 部分就绪（可跑，但有降级项）
SUM_UNAVAILABLE = "unavailable"  # 不可用（缺依赖 / 后端与模型都不可用）

SUM_CN = {SUM_READY: "全部就绪", SUM_PARTIAL: "部分就绪", SUM_UNAVAILABLE: "不可用"}

# 四项定义：key, 名称, 失败时是否阻断「开始」
# 第 14 轮：模型项移出（改由 core/model_check.py 在点翻译时按引擎判）
ITEMS = (
    ("backend", "后端", True),
    ("phone", "手机", False),      # 标黄，不阻断：离线模式仍可用
    ("proxy", "代理", False),      # 只有谷歌模式才阻断
    ("deps", "依赖", True),
)

# 依赖项：缺一个就算依赖不完整
REQUIRED_MODULES = ("tkinter", "PIL", "urllib.request", "json", "zipfile", "threading")
REQUIRED_SCRIPTS = ("batch_overview.py", "google_overview.py", "run_overview.sh")


def _item(key, state, detail, block=False, ignored=False):
    return {"key": key, "state": state, "detail": detail,
            "block": bool(block), "ignored": bool(ignored)}


# ---------------------------------------------------------------- 单项

def check_backend(cfg):
    """块一：8080 探活。失败不 raise，状态交给界面与「启动后端」按钮。"""
    port = int(cfg.get("backend_port") or 8080)
    try:
        ok = probe.tcp_open("127.0.0.1", port, probe.TIMEOUT_BACKEND)
    except Exception as e:
        return _item("backend", probe.STATE_OFF, "探测异常：%s" % type(e).__name__, block=True)
    if ok:
        return _item("backend", probe.STATE_OK, "127.0.0.1:%d · 已监听" % port)
    return _item("backend", probe.STATE_OFF,
                 "127.0.0.1:%d · 未监听（可点「启动后端」）" % port, block=True)


def check_phone(cfg):
    """块一：手机可达 = adb 连通 + Jellyfin 8096。不可达只标黄，不阻断。"""
    hostport = probe.url_host(cfg.get("jellyfin_url") or "192.168.0.145:8096").split("/")[0]
    host, _, port = hostport.partition(":")
    port = int(port or 8096)
    try:
        jf_ok = probe.tcp_open(host, port, probe.TIMEOUT_PHONE)
    except Exception:
        jf_ok = False

    adb_ok = None
    try:
        from core import adb as adb_mod
        # connect() 内部先连再 devices，超时 5s（红线 2），失败返回 False 不抛
        adb_ok = bool(adb_mod.connect(cfg, timeout=probe.TIMEOUT_ADB))
    except Exception:
        adb_ok = False

    if jf_ok and adb_ok:
        return _item("phone", probe.STATE_OK, "%s:%d · Jellyfin 在线，adb 可用" % (host, port))
    if jf_ok and not adb_ok:
        # Jellyfin 通但 adb 不通：手机模式跑不了，其余模式照跑 → 黄
        return _item("phone", probe.STATE_WARN, "%s:%d · Jellyfin 在线，adb 不可用" % (host, port))
    if adb_ok and not jf_ok:
        return _item("phone", probe.STATE_WARN, "%s:%d · adb 可用，Jellyfin 无响应" % (host, port))
    return _item("phone", probe.STATE_WARN,
                 "%s:%d · 手机不可达（离线模式仍可用）" % (host, port))


def check_proxy(cfg, mode):
    """块一：7897 探活。**仅谷歌模式标红**，其余模式记为忽略。"""
    host = cfg.get("proxy_host") or "127.0.0.1"
    port = int(cfg.get("proxy_port") or 7897)
    try:
        ok = probe.tcp_open(host, port, probe.TIMEOUT_PROXY)
    except Exception:
        ok = False
    only_google = (mode or "") == modes.MODE_GOOGLE
    if ok:
        return _item("proxy", probe.STATE_OK, "%s:%d · 已监听" % (host, port))
    if only_google:
        return _item("proxy", probe.STATE_OFF,
                     "%s:%d · 未启动（谷歌模式必须开代理）" % (host, port), block=True)
    return _item("proxy", probe.STATE_OFF,
                 "%s:%d · 未启动（当前模式不使用）" % (host, port), ignored=True)


def check_model(cfg, mode):
    """**第 14 轮起不再由自检调用**，保留只给老调用方/自测兜底。

    真正的模型检测在 core/model_check.py：手机走「容器 + unit + 模型文件」，
    PC/NAS 走 /api/tags，谷歌走代理；本函数只认 /api/tags，对手机引擎不成立
    （llama.cpp 没有这个接口，且服务只在手机 loopback 上）。
    """
    try:
        st, detail = probe.probe_model_once(cfg, mode, probe.TIMEOUT_MODEL)
    except Exception as e:
        return _item("model", probe.STATE_OFF, "探测异常：%s" % type(e).__name__, block=True)
    if st == probe.STATE_IDLE:
        return _item("model", probe.STATE_IDLE, "谷歌机翻不使用本地模型", ignored=True)
    if st == probe.STATE_OK:
        return _item("model", probe.STATE_OK, detail)
    if st == probe.STATE_WARN:
        return _item("model", probe.STATE_WARN, detail, block=True)
    return _item("model", probe.STATE_OFF, detail, block=True)


def check_deps():
    """关键模块 import 无缺 + 关键脚本在包里。失败标红并列出缺失项。

    第 14 轮修：原来只用 resource_path(rel) 查**包根**，而 batch_overview.py 与
    run_overview.sh 是随 `scripts` 目录一起打的（包根只有 google_overview.py），
    于是出厂版一启动就报「缺少 batch_overview.py、run_overview.sh」，deps 判红
    → 汇总直接「不可用」→ 「开始翻译」永远点不动（实测踩到）。
    现在与 core/translate.script_path() 用同一条解析规则：先 scripts\\ 再包根。
    """
    missing = []
    for name in REQUIRED_MODULES:
        try:
            if importlib.util.find_spec(name) is None:
                missing.append(name)
        except Exception:
            missing.append(name)
    for rel in REQUIRED_SCRIPTS:
        if not _script_exists(rel):
            missing.append(rel)
    if missing:
        return _item("deps", probe.STATE_OFF, "缺少：%s" % "、".join(missing), block=True)
    return _item("deps", probe.STATE_OK, "%d 个模块 + %d 个脚本齐全"
                 % (len(REQUIRED_MODULES), len(REQUIRED_SCRIPTS)))


def _script_exists(name):
    """与 translate.script_path() 同一口径：scripts\\ 优先，其次包根。

    不直接 import translate，避免自检被调度模块的依赖（adb/checkpoint）拖住；
    两处规则必须一致，由 test_seg14 交叉校验。
    """
    try:
        from paths import resource_path
        for cand in (resource_path("scripts") / name, resource_path(name)):
            if cand.exists():
                return True
    except Exception:
        pass
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for cand in (os.path.join(here, "scripts", name), os.path.join(here, name)):
        if os.path.exists(cand):
            return True
    return False


# ---------------------------------------------------------------- 汇总

def summarize(items):
    """三态判定（第 14 轮口径）。

    全部就绪 = 无阻断项；不可用 = **只有**依赖缺（缺模块/脚本 → 什么都跑不了）；
    其余为部分就绪（后端不通、手机不可达、谷歌模式代理没开都算部分就绪）。

    改前「后端不通 且 模型不通」也算不可用 —— 模型项移出后，这个组合不存在了；
    且模型是跑翻译才需要的东西，不该把整个工具箱判死。
    """
    by_key = {i["key"]: i for i in items}
    if by_key.get("deps", {}).get("state") != probe.STATE_OK:
        return SUM_UNAVAILABLE
    blocked = [i for i in items if i["block"] and i["state"] != probe.STATE_OK]
    if not blocked:
        return SUM_READY
    return SUM_PARTIAL


def _by_key(items):
    return {i["key"]: i for i in items}


def can_scan(items):
    """「开始扫描」可用性：扫描只读 Jellyfin，只需要依赖齐全。

    扫描**不需要**后端 8080、也不需要本地模型 —— 模型没起来不应该把扫描锁死，
    否则「模型没装就永远扫不出清单、也就永远不知道该翻什么」的死结。
    """
    return _by_key(items).get("deps", {}).get("state") == probe.STATE_OK


def can_start(summary, items):
    """「开始翻译」可用性：依赖齐全即可（第 14 轮）。

    模型不再是自检门槛：点「开始/试译」时会按**当前选定引擎**做一次检测
    （core/model_check.py），缺模型就地给安装/启动入口。这里只拦真正跑不了的情况。
    """
    if summary == SUM_UNAVAILABLE:
        return False
    return _by_key(items).get("deps", {}).get("state") == probe.STATE_OK


def run(cfg, mode, on_item=None):
    """同步跑完四项（调用方负责放线程）。任何一项异常都不外抛。"""
    out = []
    checks = (
        lambda: check_backend(cfg),
        lambda: check_phone(cfg),
        lambda: check_proxy(cfg, mode),
        lambda: check_deps(),
    )
    labels = {k: n for k, n, _b in ITEMS}
    for fn in checks:
        try:
            it = fn()
        except Exception as e:      # 红线 2：单项异常不外抛
            it = _item("unknown", probe.STATE_OFF, "自检项异常：%r" % e, block=True)
        it["label"] = labels.get(it["key"], it["key"])
        out.append(it)
        if on_item:
            try:
                on_item(it)
            except Exception:
                pass
    summary = summarize(out)
    return {"ok": summary == SUM_READY, "summary": summary, "summary_cn": SUM_CN[summary],
            "items": out, "can_start": can_start(summary, out),
            "can_scan": can_scan(out),
            "failed": [i["key"] for i in out if i["state"] != probe.STATE_OK and not i["ignored"]]}


class SelfTest(threading.Thread):
    """块一：独立线程自检，结果经 on_done(result) 回主线程（调用方自己 dispatch）。"""

    def __init__(self, cfg, mode, on_done=None, on_item=None):
        threading.Thread.__init__(self, name="selftest", daemon=True)
        self.cfg = cfg
        self.mode = mode
        self.on_done = on_done
        self.on_item = on_item
        self.result = None

    def run(self):
        try:
            self.result = run(self.cfg, self.mode, on_item=self.on_item)
        except Exception as e:      # 兜底：绝不把异常甩给主线程
            self.result = {"ok": False, "summary": SUM_UNAVAILABLE,
                           "summary_cn": SUM_CN[SUM_UNAVAILABLE],
                           "items": [], "can_start": False, "can_scan": False,
                           "failed": ["selftest"], "error": repr(e)}
        if self.on_done:
            try:
                self.on_done(self.result)
            except Exception:
                pass


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import json
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    cfg = probe.load_settings()
    mode = cfg.get("translate_mode") or probe.MODE_PHONE
    print("mode =", mode, "| proxy = %s:%s" % (cfg.get("proxy_host"), cfg.get("proxy_port")))
    res = run(cfg, mode)
    for it in res["items"]:
        print("  %-8s %-4s %s%s" % (it["key"], it["state"],
                                    it["detail"], "  [忽略]" if it["ignored"] else ""))
    print("汇总：%s（%s）| 可开始=%s | 未通过=%s"
          % (res["summary_cn"], res["summary"], res["can_start"], res["failed"]))
    print(json.dumps(res, ensure_ascii=False)[:200], "...")

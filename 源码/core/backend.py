# -*- coding: utf-8 -*-
"""
启动 / 停止后端（第 9 轮 · 段 3 / 块三）
========================================
边界（块三原文）：
  · 只管「启动 / 停止后端服务 + 就绪探活」；
  · 不负责安装（安装归第 8 轮段 5 部署器）、不负责翻译（归段 8 调度）。

后端是谁：公共页文案与 paths.py 都指向**内置 metatube-server**（监听 8080），
启动参数与 steps_config.json 步骤 2 逐字一致：
    -dsn metatube.db -port {backend_port}
    env: HTTP_PROXY / HTTPS_PROXY = 代理，NO_PROXY = localhost,127.0.0.1,192.168.0.0/16
  这一步 v0.4 已经跑通过，不另造参数。

分流（块三的表）：
  · Windows 本机：先探 8080，已就绪直接复用（reuse_if_port_open）；
  · 手机容器：后端仍在 PC 侧（8080 与 translate_mode 无关），同上；
  · NAS / 远端：只在 NAS 侧起，本工具**不本地拉起**，只探活并提示。

硬约束：
  · 独立线程跑，按钮点击后置禁用态，就绪或失败再恢复；
  · **只停本工具拉起的进程**：记下自己 Popen 的 PID（_OWN_PIDS），绝不 taskkill 别人的；
  · 超时/失败只标后端，不 raise、不影响其他四灯（承第 8 轮红线 2）；
  · 本地探活一律 ProxyHandler({}) 断 7897（probe.tcp_open 是裸 TCP，不经过代理）。
"""

import os
import subprocess
import threading
import time

try:
    from core import modes, probe
    from paths import BACKEND_DIR, BACKEND_EXE, ensure_backend, ensure_runtime_dirs
except ImportError:
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import modes, probe
    from paths import BACKEND_DIR, BACKEND_EXE, ensure_backend, ensure_runtime_dirs

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# 本工具自己拉起的后端 PID：停止时只认这些，绝不误杀用户已有的 Jellyfin / 后端
_OWN_PIDS = set()
_pid_lock = threading.Lock()

READY_TRIES = 3            # 段 3：最多 3 次
READY_GAP = 2.0            # 段 3：间隔 2s（合计 6s）

START_ARGS = ("-dsn", "metatube.db", "-port")


def backend_port(cfg):
    return int((cfg or {}).get("backend_port") or 8080)


def is_ready(cfg):
    """块三：就绪 = 8080 已监听。裸 TCP，不经系统代理。"""
    try:
        return probe.tcp_open("127.0.0.1", backend_port(cfg), probe.TIMEOUT_BACKEND)
    except Exception:
        return False


def own_pids():
    with _pid_lock:
        return sorted(_OWN_PIDS)


def _remember(pid):
    if not pid:
        return
    with _pid_lock:
        _OWN_PIDS.add(int(pid))


def _forget(pid):
    with _pid_lock:
        _OWN_PIDS.discard(int(pid or 0))


def _alive(pid):
    """Windows 上 os.kill(pid, 0) 不可靠（会真发信号），改用 tasklist 查。"""
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except Exception:
            return False
    try:
        p = subprocess.run(["tasklist", "/FI", "PID eq %d" % int(pid), "/NH"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=5, creationflags=CREATE_NO_WINDOW)
        out = p.stdout.decode("utf-8", "replace")
        return str(int(pid)) in out
    except Exception:
        return False


def _start_env(cfg):
    """与 steps_config 一致的代理环境；去掉小写变体，避免两套并存。"""
    env = {}
    for k, v in os.environ.items():
        if k.lower() in ("http_proxy", "https_proxy", "no_proxy"):
            continue
        env[k] = v
    proxy = "http://%s:%s" % (cfg.get("proxy_host") or "127.0.0.1",
                              int(cfg.get("proxy_port") or 7897))
    env["HTTP_PROXY"] = proxy
    env["HTTPS_PROXY"] = proxy
    env["NO_PROXY"] = "localhost,127.0.0.1,192.168.0.0/16"
    return env


def wait_ready(cfg, on_log=None):
    """段 3 原文：「启动后轮询 8080，间隔 1s、最多 3 次 × 间隔 2s（合计 6s）」。

    这是「服务起监听有 1~3s 延迟」的**唯一容差实现，非擅自加需求**；
    口径取「最多 3 次 × 间隔 2s」，与第 8 轮 installer.probe_ollama 同款，
    下轮勿删（删了会把「刚起还没监听」误判成失败）。
    """
    for i in range(READY_TRIES):
        if is_ready(cfg):
            return True
        if i < READY_TRIES - 1:
            if on_log:
                on_log("等待后端监听（%d/%d，间隔 %gs）" % (i + 1, READY_TRIES, READY_GAP))
            time.sleep(READY_GAP)
    return is_ready(cfg)


def start(cfg, mode=None, on_log=None, timeout_ready=True):
    """启动后端。返回 dict(ok, how, pid, msg)。

    how: already（已就绪，复用） / started（本工具拉起） / nas（远端不启动） /
         missing（找不到可执行，转手动指南） / fail（起了但没就绪）
    """
    mode = mode or (cfg or {}).get("translate_mode") or probe.MODE_PHONE
    port = backend_port(cfg)

    # 1) 先探一次：已就绪就不重复启动（块三 + steps_config reuse_if_port_open）
    if is_ready(cfg):
        return {"ok": True, "how": "already", "pid": 0,
                "msg": "后端已在监听 127.0.0.1:%d，直接复用，未重复启动" % port}

    # 2) NAS / 远端：本工具不本地拉起
    if mode == modes.MODE_NAS:
        return {"ok": False, "how": "nas", "pid": 0,
                "msg": "NAS 模式请先在 NAS 侧启动后端；本工具不会在本地拉起"}

    # 3) 释放内置二进制并拉起
    ensure_runtime_dirs()
    try:
        exe = ensure_backend()
    except FileNotFoundError as e:
        return {"ok": False, "how": "missing", "pid": 0,
                "msg": "找不到内置后端：%s（转第 8 轮段 5 手动指南）" % str(e)[:80]}
    except Exception as e:
        return {"ok": False, "how": "missing", "pid": 0,
                "msg": "释放后端失败：%s" % type(e).__name__}

    argv = [str(exe)] + list(START_ARGS) + [str(port)]
    try:
        proc = subprocess.Popen(argv, cwd=str(BACKEND_DIR), env=_start_env(cfg),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=CREATE_NO_WINDOW)
    except Exception as e:
        return {"ok": False, "how": "fail", "pid": 0,
                "msg": "启动失败：%s（%s）" % (type(e).__name__, str(e)[:60])}

    _remember(proc.pid)
    if on_log:
        on_log("已拉起后端 PID %d：%s" % (proc.pid, os.path.basename(str(BACKEND_EXE))))

    if timeout_ready and not wait_ready(cfg, on_log=on_log):
        rc = proc.poll()
        if rc is not None:
            _forget(proc.pid)
            return {"ok": False, "how": "fail", "pid": proc.pid,
                    "msg": "后端进程已退出（rc=%s），端口未监听；可查看日志" % rc}
        # 进程还在但没监听：保留进程（可能仍在初始化），只报未就绪
        return {"ok": False, "how": "fail", "pid": proc.pid,
                "msg": "已拉起 PID %d，但 6s 内未监听 %d；可稍后重试或查看日志"
                       % (proc.pid, port)}
    return {"ok": True, "how": "started", "pid": proc.pid,
            "msg": "后端已启动并监听 127.0.0.1:%d（PID %d）" % (port, proc.pid)}


def stop(cfg=None, on_log=None):
    """只停本工具拉起的进程。返回 dict(ok, killed, msg)。

    用户自己起的后端 / Jellyfin 不在 _OWN_PIDS 里，一律不碰。
    """
    pids = own_pids()
    if not pids:
        return {"ok": True, "killed": [],
                "msg": "没有本工具拉起的后端进程（用户自己起的不会被停）"}
    killed, failed = [], []
    for pid in pids:
        if not _alive(pid):
            _forget(pid)
            continue
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=10, creationflags=CREATE_NO_WINDOW)
            else:
                os.kill(pid, 15)
            killed.append(pid)
            _forget(pid)
            if on_log:
                on_log("已停止后端 PID %d" % pid)
        except Exception as e:
            failed.append((pid, type(e).__name__))
    if failed:
        return {"ok": False, "killed": killed,
                "msg": "已停止 %d 个；失败 %d 个（%s）" % (
                    len(killed), len(failed),
                    "、".join("PID %d %s" % (p, e) for p, e in failed))}
    if not killed:
        return {"ok": True, "killed": [],
                "msg": "本工具拉起的进程已不在运行，无需停止"}
    return {"ok": True, "killed": killed, "msg": "已停止本工具拉起的 %d 个后端进程" % len(killed)}


class Starter(threading.Thread):
    """块三：启动 / 停止都放独立线程，完成后 on_done(result) 由调用方 dispatch。"""

    def __init__(self, cfg, mode, action="start", on_done=None, on_log=None):
        threading.Thread.__init__(self, name="backend-%s" % action, daemon=True)
        self.cfg, self.mode, self.action = cfg, mode, action
        self.on_done, self.on_log = on_done, on_log
        self.result = None

    def run(self):
        try:
            if self.action == "stop":
                self.result = stop(self.cfg, on_log=self.on_log)
            else:
                self.result = start(self.cfg, self.mode, on_log=self.on_log)
        except Exception as e:      # 红线 2：绝不 raise
            self.result = {"ok": False, "how": "fail", "pid": 0,
                           "msg": "后端操作异常：%r" % e}
        if self.on_done:
            try:
                self.on_done(self.result)
            except Exception:
                pass


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    cfg = probe.load_settings()
    print("port =", backend_port(cfg), "| ready =", is_ready(cfg),
          "| own pids =", own_pids())
    action = sys.argv[1] if len(sys.argv) > 1 else "start"
    if action == "stop":
        print(stop(cfg, on_log=lambda m: print("  " + m)))
    else:
        t0 = time.time()
        res = start(cfg, cfg.get("translate_mode"), on_log=lambda m: print("  " + m))
        print(res, "耗时 %.1fs" % (time.time() - t0))
        print("recheck ready =", is_ready(cfg), "| own pids =", own_pids())

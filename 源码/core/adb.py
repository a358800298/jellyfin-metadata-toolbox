# -*- coding: utf-8 -*-
"""
ADB 最小封装（第 8 轮 · 段 6/7/8 共用）
=======================================
只提供「无副作用」的调用：connect / push / pull / shell / shell_su / popen。

与 core.probe.Prober.run_adb 的分工：
  · probe.run_adb 保留原实现，因为它会顺手改手机灯（4 灯隔离是段 3 的硬约束）；
  · 本模块给断点导入、脚本推送、翻译调度用，**不碰任何灯**，
    免得一次 pull 失败把手机灯弄灰。

超时口径：
  · 连接类（connect / 轻量 shell）默认 5s —— 红线 2 的「ADB 超时上限 5 秒」；
  · 段 7 的 su 导入单独给 10s（段 7 明文），只用于那一次读断点；
  · 翻译调度用 popen 流式跑，不设总超时（一次批量可能几十分钟）。
"""

import os
import subprocess

TIMEOUT_ADB = 5.0       # 红线 2：连接类操作上限，不许调大
TIMEOUT_IMPORT = 10.0   # 段 7：su 导入超时 10s
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def exe(cfg):
    """取 adb 可执行文件；配置里的路径不存在就交回 PATH，让调用方拿异常。"""
    adb = str((cfg or {}).get("adb_path") or "adb").strip()
    if os.path.isfile(adb):
        return adb
    return "adb"


def run(cfg, args, timeout=TIMEOUT_ADB):
    """跑一条 adb 命令，返回 (rc, stdout, stderr)。

    超时返回 (None, "", "timeout")，其余异常返回 (None, "", 异常名)；
    绝不抛 —— 调用方只按 rc 判断，不写 try。
    """
    argv = [exe(cfg)] + [str(a) for a in args]
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return (p.returncode,
                p.stdout.decode("utf-8", "replace"),
                p.stderr.decode("utf-8", "replace"))
    except subprocess.TimeoutExpired:
        return None, "", "timeout"
    except Exception as e:
        return None, "", type(e).__name__


def popen(cfg, args):
    """流式启动（翻译调度用）：返回 Popen，stdout/stderr 合并。"""
    argv = [exe(cfg)] + [str(a) for a in args]
    return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=CREATE_NO_WINDOW, bufsize=0)


def connect(cfg, timeout=TIMEOUT_ADB):
    """adb connect <phone_adb>；已连接也返回 True（device 列表里出现过即可）。"""
    target = str((cfg or {}).get("phone_adb") or "").strip()
    if target:
        run(cfg, ["connect", target], timeout=timeout)
    rc, out, _err = run(cfg, ["devices"], timeout=timeout)
    if rc is None:
        return False
    for line in (out or "").splitlines()[1:]:
        if "\tdevice" in line:
            return True
    return False


def push(cfg, local, remote, timeout=TIMEOUT_IMPORT):
    rc, _out, err = run(cfg, ["push", str(local), str(remote)], timeout=timeout)
    return rc == 0, (err or "").strip()


def pull(cfg, remote, local, timeout=TIMEOUT_IMPORT):
    rc, _out, err = run(cfg, ["pull", str(remote), str(local)], timeout=timeout)
    return rc == 0, (err or "").strip()


def shell(cfg, cmd, timeout=TIMEOUT_ADB):
    """普通 shell（uid=2000）。cmd 是整串，内部只用单引号，别塞双引号。"""
    rc, out, err = run(cfg, ["shell", cmd], timeout=timeout)
    return rc, out, err


def shell_su(cfg, cmd, timeout=TIMEOUT_IMPORT):
    """su -c 整串执行。

    adb shell 会把参数拼成一条命令交给设备上的 sh，所以整串必须没有裸双引号，
    否则 Windows 侧的 list2cmdline 和设备的 sh 会各解释一次，出现
    `syntax error: unexpected 'do'`（实测）。
    """
    inner = "su -c '%s'" % cmd
    rc, out, err = run(cfg, ["shell", inner], timeout=timeout)
    return rc, out, err

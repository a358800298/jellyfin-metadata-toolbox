#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 - 环境自检（步骤 1）

6 项检查，每项返回 (bool, 提示语)，失败不抛异常。
输出 JSON 结果到 stdout 末尾（供 GUI 读取），同时返回码：
  0 = 全部通过；1 = 至少一项失败。
"""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

try:
    from paths import (APP_DIR, BACKEND_DIR, BACKEND_EXE, USER_SETTINGS,
                       setup_console)
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from paths import (APP_DIR, BACKEND_DIR, BACKEND_EXE, USER_SETTINGS,
                       setup_console)

setup_console()

DEFAULT_SETTINGS = {
    "jellyfin_url": "http://192.168.0.145:8096",
    "adb_path": r"C:\platform-tools\adb.exe",
    "phone_adb": "192.168.0.145:5555",
    "proxy_host": "127.0.0.1",
    "proxy_port": 7897,
    "backend_port": 8080,
    "llama_port": 11434,
}


def load_settings():
    cfg = dict(DEFAULT_SETTINGS)
    try:
        with open(USER_SETTINGS, encoding="utf-8") as f:
            cfg.update(json.load(f) or {})
    except Exception:
        pass
    return cfg


def tcp_open(host, port, timeout=2.0):
    """TCP 可达性；不抛异常。"""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def run_cmd(cmd, timeout=15):
    """返回 stdout 字符串；失败返回空串，不抛异常。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        return (p.stdout or "") + (p.stderr or "")
    except Exception:
        return ""


# ---------------- 6 项自检 ----------------
def check_proxy(cfg):
    host, port = cfg["proxy_host"], int(cfg["proxy_port"])
    ok = tcp_open(host, port)
    if ok:
        return True, "代理 %s:%d 可达（记得确认节点是日本 Tokyo）" % (host, port)
    return False, "代理 %s:%d 不可达；启动 Clash Verge 并切日本节点" % (host, port)


def check_jellyfin(cfg):
    url = cfg["jellyfin_url"].rstrip("/")
    host = url.split("//")[-1].split(":")[0]
    port = int(url.rsplit(":", 1)[-1]) if ":" in url.split("//")[-1] else 8096
    ok = tcp_open(host, port)
    if ok:
        return True, "Jellyfin %s 可达" % url
    return False, "Jellyfin %s 不可达；检查 %s" % (url, url)


def check_backend_port(cfg):
    """8080 是否被占用。占用=True（步骤2 会复用），空闲=False 也属正常。"""
    port = int(cfg["backend_port"])
    occupied = tcp_open("127.0.0.1", port, timeout=1.5)
    if occupied:
        return True, "8080 已占用；步骤2 将复用，若非 metatube 用 netstat -ano | findstr 8080"
    return True, "8080 空闲；步骤2 将自动启动内置后端（属正常）"


def check_llama(cfg):
    """容器内 llama-server；先试直连，再用 adb forward 在同一进程内转发后探测。"""
    host = "127.0.0.1"
    port = int(cfg["llama_port"])
    if tcp_open(host, port, timeout=1.5):
        return True, "本地模型 %s:%d 可达" % (host, port)

    adb = cfg["adb_path"]
    if os.path.exists(adb):
        # connect 与 forward 在同一次调用进程内完成，避免 daemon 被回收
        run_cmd([adb, "connect", cfg["phone_adb"]], timeout=10)
        run_cmd([adb, "forward", "tcp:%d" % port, "tcp:%d" % port], timeout=10)
        if tcp_open(host, port, timeout=2.0):
            return True, "经 adb forward 后 %s:%d 可达" % (host, port)
    return False, "本地模型 %s:%d 不可达；容器内 systemctl start llama-server（翻译脚本会按需启动）" % (host, port)


def check_adb(cfg):
    adb = cfg["adb_path"]
    if not os.path.exists(adb):
        return False, "找不到 adb：%s；确认 C:\\platform-tools\\adb.exe" % adb
    out = run_cmd([adb, "devices"], timeout=15)
    target = cfg["phone_adb"]
    if target in out:
        return True, "adb devices 含 %s" % target
    # 同进程内重连一次再查
    run_cmd([adb, "connect", target], timeout=10)
    out = run_cmd([adb, "devices"], timeout=15)
    if target in out:
        return True, "adb 已重连：%s" % target
    return False, "adb devices 未含 %s；检查手机 USB/网络调试与 IP" % target


def check_backend_exe(cfg):
    exe = BACKEND_EXE
    if exe.exists():
        return True, "后端已就绪：%s（%d 字节）" % (exe, exe.stat().st_size)
    src = BACKEND_DIR / "metatube-server-windows-amd64.exe"
    if src.exists():
        return True, "后端源已就绪：%s（首次运行会自动释放）" % src
    return False, "未找到后端：%s；确认已随 exe 打包" % exe


CHECKS = [
    ("proxy", "代理 7897", check_proxy),
    ("jellyfin", "Jellyfin 8096", check_jellyfin),
    ("backend_port", "后端端口 8080", check_backend_port),
    ("llama", "本地模型 11434", check_llama),
    ("adb", "adb 设备", check_adb),
    ("backend_exe", "内置后端文件", check_backend_exe),
]

# 必过项；8080 与 llama 属可选项（由步骤2/翻译脚本按需处理）
REQUIRED = {"proxy", "jellyfin", "adb", "backend_exe"}


def main():
    cfg = load_settings()
    results = []
    print("=" * 66)
    print(" 环境自检")
    print("=" * 66)
    for key, name, fn in CHECKS:
        try:
            ok, hint = fn(cfg)
        except Exception as e:
            ok, hint = False, "检查异常：%s" % str(e)[:60]
        flag = "OK  " if ok else "FAIL"
        print("[%s] %-18s %s" % (flag, name, hint))
        results.append({"key": key, "name": name, "ok": ok,
                        "required": key in REQUIRED, "hint": hint})

    failed_required = [r for r in results if r["required"] and not r["ok"]]
    print("-" * 66)
    print("必过项：%d/%d；可选失败 %d 项"
          % (len(REQUIRED) - len(failed_required), len(REQUIRED),
             sum(1 for r in results if not r["required"] and not r["ok"])))
    print("JSON结果:", json.dumps(results, ensure_ascii=False))
    return 1 if failed_required else 0


if __name__ == "__main__":
    sys.exit(main())

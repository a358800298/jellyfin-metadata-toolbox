# -*- coding: utf-8 -*-
"""打包冒烟 · 宿主侧驱动（五项脚本化，承第 12 轮段 3/段 4 第 5 条）。

用法：
    python _dev/smoke_exe.py                       # 默认 dist-r13/Jellyfin工具箱.exe
    python _dev/smoke_exe.py --exe <路径> --code SSNI-667 --keep-env

五项（任一不过即非零退出）：
  1. `--_child` 分发：exe 自己当解释器跑子脚本，不需要目标机装 Python；
  2. 包内源清单 usable == 2 且每条都有 verified_at（出厂即真源，不是空壳）；
  3. 后端自动释放到 %LOCALAPPDATA%（本次指向临时空目录）并监听 8080；
  4. 真实番号真抓：海报落盘 + 简介非空；
  5. 双击起 GUI：主进程真的起了「Jellyfin 工具箱 v2.0.1」窗口且不崩。

干净环境 = 把 LOCALAPPDATA 指到一个空的临时目录，等价于全新机器。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXE = ROOT / "dist-r15" / "Jellyfin工具箱-v2.0.1.exe"
CHILD = ROOT / "_dev" / "smoke_child.py"


# ---------------------------------------------------------------- 小工具
def port_pids(port):
    """netstat 取监听该端口的 PID（不经系统代理）。"""
    pids = set()
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True,
                             timeout=20, encoding="utf-8", errors="replace").stdout
    except Exception:
        return pids
    for line in out.splitlines():
        if "LISTENING" not in line:
            continue
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(":%d" % port):
            try:
                pids.add(int(parts[-1]))
            except ValueError:
                pass
    return pids


def kill_tree(pid):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                   capture_output=True, timeout=30)


def visible_windows():
    """枚举所有带标题的顶层窗口：[(title, pid, visible)]。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    buf_res = []

    def _cb(hwnd, _lp):
        n = user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            b = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, b, n + 1)
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            buf_res.append((b.value, pid.value, bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                          wintypes.LPARAM)(_cb), 0)
    return buf_res


def pid_image(pid):
    """取进程映像完整路径（onefile 的窗口属于 bootloader 的子进程，不是父进程）。"""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        k32.CloseHandle(h)


def close_firewall_dialog():
    try:
        sys.path.insert(0, str(ROOT / "_dev"))
        from kill_fw_dialog import close_all
        return close_all()
    except Exception:
        return []


# ---------------------------------------------------------------- 五项
def smoke(exe, code, keep_env):
    items = []

    def add(no, name, ok, evidence):
        items.append({"no": no, "name": name, "ok": bool(ok), "evidence": evidence})

    env_dir = Path(tempfile.mkdtemp(prefix="wb-smoke-"))
    out_json = env_dir / "child.json"
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(env_dir)
    env["SMOKE_OUT"] = str(out_json)
    env["SMOKE_CODE"] = code
    # 批三：干净环境没配过 Jellyfin，首次设置向导会弹出来；冒烟只验 GUI 起窗，
    # 显式跳过向导，避免弹窗干扰窗口标题检测（首次向导本身由 _dev 测试覆盖）。
    env["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)

    before_pids = port_pids(8080)
    rec = {}
    child_ok = False
    timed_out = False
    try:
        proc = subprocess.run([str(exe), "--_child", str(CHILD)], env=env,
                              capture_output=True, timeout=600,
                              encoding="utf-8", errors="replace")
        if out_json.exists():
            rec = json.loads(out_json.read_text(encoding="utf-8"))
        child_ok = bool(rec.get("ok"))
        tail = (proc.stderr or proc.stdout or "")[-400:]
        print("  child exit=%s frozen=%s steps=%d"
              % (proc.returncode, rec.get("frozen"), len(rec.get("steps") or {})))
        if not rec:
            print("  child stderr:", tail)
    except subprocess.TimeoutExpired:
        timed_out = True
        print("  子进程 600s 超时")
    finally:
        # 3) 后端：本次冒烟拉起的 8080 只按 PID 收，绝不动用户原有的服务
        pids_now = port_pids(8080)
        for pid in pids_now - before_pids:
            kill_tree(pid)

    steps = rec.get("steps") or {}

    orig = rec.get("orig_argv") or []
    add(1, "--_child 分发（exe 自身当解释器）",
        bool(rec.get("frozen")) and bool(child_ok) and "--_child" in orig,
        "超时" if timed_out else
        "frozen=%s 命令行首位参数=%s https_context=%s"
        % (rec.get("frozen"), orig[1] if len(orig) > 1 else "?", steps.get("https_context")))

    src = steps.get("sources") or {}
    metas = src.get("meta_usable") or []
    add(2, "包内源清单：真源可用 2 条 + 带 verified_at",
        len(metas) == 2 and all(m[2] for m in metas),
        "; ".join("%s %s @%s" % (m[0], m[1], m[2]) for m in metas) or "无可用源")

    be = steps.get("backend") or {}
    add(3, "后端自动释放并监听 8080",
        bool(be.get("ready")) and bool(be.get("released")),
        "how=%s ready=%s 用时=%ss exe=%s"
        % ((be.get("start") or {}).get("how"), be.get("ready"),
           be.get("secs"), Path(be.get("exe") or "").name))

    sc = steps.get("scrape") or {}
    add(4, "真实番号真抓：海报落盘 + 简介非空",
        str(sc.get("status") or "").upper() in ("OK", "PARTIAL")
        and (sc.get("poster_size") or 0) > 10000
        and (sc.get("overview_len") or 0) > 0
        and (sc.get("poster_head") or "").startswith(("ffd8", "8950", "5249")),
        "%s %s / 海报 %s 字节 head=%s / 简介 %s 字 / 类型 %s / 用时 %ss"
        % (sc.get("code"), sc.get("status"), sc.get("poster_size"),
           sc.get("poster_head"), sc.get("overview_len"), sc.get("tags"),
           sc.get("secs")))

    # 5) 双击起 GUI
    gpid = None
    try:
        p = subprocess.Popen([str(exe)], env=env)
        gpid = p.pid
        deadline = time.time() + 60
        hit = None
        while time.time() < deadline:
            close_firewall_dialog()
            for title, pid, vis in visible_windows():
                if "Jellyfin" in title and vis and \
                        os.path.normcase(pid_image(pid)) == os.path.normcase(str(exe)):
                    hit = title
                    break
            if hit:
                break
            if p.poll() is not None:
                break
            time.sleep(1.0)
        alive = p.poll() is None
        add(5, "双击起 GUI（窗口出现且进程存活）", bool(hit) and alive,
            "窗口=%r 存活=%s 退出码=%s" % (hit, alive, p.poll()))
    finally:
        if gpid:
            kill_tree(gpid)

    for pid in port_pids(8080) - before_pids:
        kill_tree(pid)

    if keep_env:
        print("  干净环境保留在:", env_dir)
    else:
        shutil.rmtree(str(env_dir), ignore_errors=True)

    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(DEFAULT_EXE))
    ap.add_argument("--code", default="SSNI-667")
    ap.add_argument("--keep-env", action="store_true")
    a = ap.parse_args()

    exe = Path(a.exe).resolve()
    if not exe.exists():
        print("找不到产物：%s" % exe)
        return 2
    print("冒烟目标：%s（%.1f MB）" % (exe, exe.stat().st_size / 1048576.0))
    items = smoke(exe, a.code, a.keep_env)

    print("\n" + "=" * 78)
    for it in items:
        print("%s %d. %s" % ("PASS" if it["ok"] else "FAIL", it["no"], it["name"]))
        print("       %s" % it["evidence"])
    bad = [it for it in items if not it["ok"]]
    print("=" * 78)
    print("冒烟合计：%d/%d 通过" % (len(items) - len(bad), len(items)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())

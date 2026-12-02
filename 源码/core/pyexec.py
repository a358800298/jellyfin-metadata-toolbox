# -*- coding: utf-8 -*-
"""
子进程 Python（第 8 轮 · 段 8 需要）
====================================
PC 侧跑 batch_overview.py / google_overview.py 时，用哪个解释器：

  · 源码运行：sys.executable（本机 python）
  · 打包运行：exe 自己（`exe --_child <脚本> ...`），目标机无需装 Python
    —— 分发逻辑沿用 app.py 的 run_payload_as_child，这里只做最小复刻，
      等第 10 节把入口切到 app_v05 时两边共用同一份。

环境变量 JELLYFIN_TOOLBOX_PYTHON 可强制指定解释器（调试用）。
"""

import io
import os
import subprocess
import sys
from pathlib import Path

CHILD_FLAG = "--_child"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def python_exe():
    override = os.environ.get("JELLYFIN_TOOLBOX_PYTHON")
    if override and Path(override).exists():
        return override
    return sys.executable


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def argv_for(script, args=None):
    """构造「用 python / 用 exe 自身」跑业务脚本的参数列表。"""
    parts = [python_exe()]
    if is_frozen():
        parts.append(CHILD_FLAG)
    parts.append(str(script))
    parts.extend(str(a) for a in (args or []))
    return parts


def popen(script, args=None, env=None, cwd=None):
    """启动子进程，stdout/stderr 合并为管道，调用方按行读。"""
    return subprocess.Popen(
        argv_for(script, args),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env or os.environ.copy(),
        cwd=str(cwd) if cwd else None,
        creationflags=CREATE_NO_WINDOW,
        bufsize=0,
    )


def run_payload_as_child(argv):
    """打包后让 exe 充当解释器：exe --_child <脚本> [args...]。

    与 app.py 的实现保持行为一致（UTF-8 流重建 + SystemExit 视为正常结束）。
    返回 True 表示本次是子脚本调用，调用方应立即结束。
    """
    if len(argv) < 3 or argv[1] != CHILD_FLAG:
        return False
    script = argv[2]
    if sys.stdout is None:
        sys.stdout = io.TextIOWrapper(open(1, "wb", buffering=0),
                                      encoding="utf-8", errors="replace", newline="\n")
    if sys.stderr is None:
        sys.stderr = io.TextIOWrapper(open(2, "wb", buffering=0),
                                      encoding="utf-8", errors="replace", newline="\n")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    g = {"__name__": "__main__", "__file__": script, "__package__": None}
    sys.argv = [script] + list(argv[3:])
    try:
        code = compile(Path(script).read_bytes(), script, "exec")
        exec(code, g)
    except SystemExit:
        pass
    except Exception as exc:
        sys.stderr.write("[child error] %s\n" % exc)
        return True
    return True

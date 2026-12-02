# -*- coding: utf-8 -*-
"""开发自测：installer 的四条分支（不属于交付物）。

用系统自带 exe 伪造安装包，验证：
  A 未找到安装包      B 类型无法识别
  C 正常跑完+探活失败  D 超时后杀进程
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import core.installer as I

SYS = Path(os.environ["SystemRoot"]) / "System32"
tmp = Path(tempfile.mkdtemp(prefix="jt_inst_"))
print("tmp:", tmp)

def fake(name, src, marker):
    p = tmp / name
    shutil.copy2(str(SYS / src), str(p))
    if marker:
        with open(str(p), "ab") as f:
            f.write(b"\n" + marker + b"\n")
    return str(p)

def run(label, **kw):
    t0 = time.time()
    ok, msg = I.install_pc(**kw)
    print("  %-4s ok=%-5s %.1fs  %s" % (label, ok, time.time() - t0, msg))
    return ok, msg

ino = fake("OllamaSetup_inno.exe", "where.exe", b"Inno Setup Setup Data (5.6.1)")
nsis = fake("OllamaSetup_nsis.exe", "where.exe", b"Nullsoft.NSIS.2.51")
is_ = fake("OllamaSetup_is.exe", "where.exe", b"InstallShield")
unk = fake("OllamaSetup_unk.exe", "where.exe", None)
slow = fake("OllamaSetup_slow.exe", "ping.exe", b"Inno Setup")

print("detect_installer_type:")
for p in (ino, nsis, is_, unk):
    print("  %-24s %s" % (Path(p).name, I.detect_installer_type(p)))

print("install_pc 分支：")
run("A", exe_path=str(tmp / "nope.exe"))
run("B", exe_path=unk)
run("C", exe_path=ino, target_dir=str(tmp / "ollama"))

# D 超时分支：把 inno 的静默参数临时换成 python 休眠，验证 5 分钟超时逻辑（这里压到 3s）
real = I.SILENT_ARGS["inno"]
real_detect = I.detect_installer_type
I.SILENT_ARGS["inno"] = '-c "import time; time.sleep(30)"'
I.detect_installer_type = lambda p: "inno"          # python.exe 头里没有 Inno 标识
run("D", exe_path=sys.executable, target_dir=str(tmp / "ollama2"), timeout=3)
I.SILENT_ARGS["inno"] = real
I.detect_installer_type = real_detect

shutil.rmtree(str(tmp), ignore_errors=True)
print("cleaned:", not tmp.exists())

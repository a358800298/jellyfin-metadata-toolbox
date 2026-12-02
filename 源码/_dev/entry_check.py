# -*- coding: utf-8 -*-
"""第 9 轮 6/6 · 入口切换自检（源码侧）

A. 打包模拟：sys.frozen=True + `--_child <脚本>` 必须只跑脚本、绝不开 GUI；
B. 源码运行：`import app` 后 app.main 存在且只依赖 paths/pyexec/app_v05。
"""
import io
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="jf-entry-")
CHILD = os.path.join(TMP, "child_probe.py")
with io.open(CHILD, "w", encoding="utf-8") as f:
    f.write("# -*- coding: utf-8 -*-\n"
            "import sys\n"
            "print('CHILD_OK', sys.argv[1], '\\u4e2d\\u6587')\n"
            "print('ARGV', sys.argv)\n")

runner = os.path.join(TMP, "run_main.py")
with io.open(runner, "w", encoding="utf-8") as f:
    f.write(
        "import sys\n"
        "sys.path.insert(0, %r)\n"
        "sys.frozen = True\n"
        "sys.argv = ['JellyfinToolbox.exe', '--_child', %r, '32']\n"
        "import app\n"
        "app.main()\n"
        "print('RETURNED_WITHOUT_GUI')\n" % (ROOT, CHILD))

p = subprocess.run([sys.executable, runner], capture_output=True, timeout=90)
out = p.stdout.decode("utf-8", "replace")
err = p.stderr.decode("utf-8", "replace")
print("--- child 输出 ---")
print(out.strip())
if err.strip():
    print("--- stderr ---")
    print(err.strip()[:800])

R = {}
R["child_ran"] = "CHILD_OK 32 中文" in out
R["no_gui"] = "RETURNED_WITHOUT_GUI" in out and p.returncode == 0
R["argv_ok"] = "'--_child'" not in out          # sys.argv 已被改写为 [script, args]

# 源码侧：app 模块只应引用 paths / core.pyexec / app_v05
src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
R["no_business_logic"] = ("ToolboxApp" not in src and "def run_step" not in src
                          and "kill_tree" not in src)
R["forwards_to_v05"] = "from app_v05 import main" in src
R["has_child_dispatch"] = "run_payload_as_child" in src
R["has_https_fix"] = "install_https_support" in src

for k, v in R.items():
    print("%-22s %s" % (k, "PASS" if v else "FAIL"))
print("SUMMARY %d/%d PASS" % (sum(1 for v in R.values() if v), len(R)))
sys.stdout.flush()
os._exit(0 if all(R.values()) else 1)

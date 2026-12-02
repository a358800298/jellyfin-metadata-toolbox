# -*- coding: utf-8 -*-
"""第 9 轮 6/6 · 入口切换后的完整回归聚合器。

做两件事：
  1) 自己跑的静态/快速断言（入口、备份、grep 红线、清理保护、断点路径）；
  2) 依次调用已有测试脚本并解析它们的汇总行，避免把断言复制两遍。

隔离：LOCALAPPDATA → 临时目录（并拷入真实 user_settings.json 供取库/取 token），
真实运行时数据一个字节不动。
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PY = sys.executable
OLD_MD5 = "1563ce133dd0ffef05f574ae8a54a0f4"
REAL_CFG = os.path.join(os.environ.get("LOCALAPPDATA", ""), "JellyfinToolbox",
                        "config", "user_settings.json")


def run(script, env=None, timeout=600, cwd=None):
    p = subprocess.run([PY, os.path.join(ROOT, "_dev", script)],
                       cwd=cwd or ROOT, env=env or os.environ.copy(),
                       capture_output=True, timeout=timeout)
    return (p.stdout or b"").decode("utf-8", "replace"), (p.stderr or b"").decode("utf-8", "replace")


def md5(path):
    import hashlib
    h = hashlib.md5()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


R = []          # (编号, 条目, 结果, 证据)


def add(no, name, ok, proof=""):
    R.append((no, name, bool(ok), proof))


# ---------------------------------------------------------------- 一、入口本身
src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
# 字节数按二进制算：text 模式会把 CRLF 折成 LF，1405 与 1443 的差别会让人误判红线
src_bytes = os.path.getsize(os.path.join(ROOT, "app.py"))
bk = os.path.join(ROOT, "app_v04_backup.py")
add("E1", "app.py 只做转发（无业务逻辑）",
    "from app_v05 import main" in src and "ToolboxApp" not in src
    and "def run_step" not in src and "kill_tree" not in src
    and len(src.splitlines()) == 38 and src_bytes == 1443,
    "%d 行 / %d 字节" % (len(src.splitlines()), src_bytes))
add("E2", "回滚源 app_v04_backup.py 与旧现役逐字节一致",
    os.path.exists(bk) and md5(bk) == OLD_MD5,
    "md5 %s / %d 字节" % (md5(bk)[:8] + "…", os.path.getsize(bk)))
spec = open(os.path.join(ROOT, "Jellyfin工具箱.spec"), encoding="utf-8").read()
# 第 12 轮：spec 改成了路径推导写法（os.path.join(HERE, "app.py")），
# 引号从单引号变双引号 —— 断言按「入口文件名是不是 app.py」判，不锁引号风格。
add("E3", "打包 spec 仍指向 app.py（入口名未变）",
    ('"app.py"' in spec or "app.py'" in spec) and "app_v05" not in spec,
    "spec 入口=%s" % ("app.py" if "app.py" in spec else "?"))

# ---------------------------------------------------------------- 二、跑子测试
TMP = tempfile.mkdtemp(prefix="jf-verify-")
ENV = os.environ.copy()
ENV["LOCALAPPDATA"] = TMP
cfg_dir = os.path.join(TMP, "JellyfinToolbox", "config")
os.makedirs(cfg_dir, exist_ok=True)
if os.path.exists(REAL_CFG):
    shutil.copy(REAL_CFG, cfg_dir)

print(">>> 第 8 轮模块自测（隔离目录）…", flush=True)
o8, e8 = run("test_seg6_10.py", env=ENV)
open(os.path.join(ROOT, "_dev", "out_r8_final.txt"), "w", encoding="utf-8").write(o8)
add("8-1", "四模式预检：phone/pc 放行、nas 拒、google 代理门禁",
    "offline-phone  ok=True" in o8 and "offline-pc     ok=True" in o8
    and "offline-nas    ok=False" in o8 and "google         ok=False" in o8,
    "T1 四行符合预期")
dd = open(os.path.join(ROOT, "widgets", "deploy_dialog.py"), encoding="utf-8").read()
arm_at = dd.find('if self.arch == "arm64":')
inst_at = dd.find("installer.install_pc(")
add("8-2", "ARM64 分支不触碰安装命令（红线 1）",
    arm_at > 0 and inst_at > arm_at and "return" in dd[arm_at:inst_at],
    "arm64 分支先 return，install_pc 在其后")

add("8-3", "0 字节源导出：报错且删目标", "目标已删除： True" in o8, "T4")
# 数据驱动：不写死「34 条 / 1224 字节」——手机侧断点会随用户翻译进度增长
# （2026-11-30 实测已由 34 条变 35 条）。断言只认「手机侧 / 导入 / 落盘」三方一致。
_m5 = re.search(r"手机侧\s+(\d+)\s+条\s*/\s*(\d+)\s*字节", o8)
_i5 = re.search(r"'ok': True, 'count': (\d+)", o8)
_s5 = re.search(r"PC 断点：size=(\d+) count=(\d+) broken=False", o8)
add("8-4", "手机 N 条 → PC 断点导入（三方条数一致、字节 > 0）",
    bool(_m5 and _i5 and _s5)
    and _m5.group(1) == _i5.group(1) == _s5.group(2)
    and int(_s5.group(1)) > 0,
    ("手机 %s 条 / %s 字节 → 导入 %s 条 → 落盘 %s 字节 %s 条"
     % (_m5.group(1), _m5.group(2), _i5.group(1), _s5.group(1), _s5.group(2))
     if (_m5 and _i5 and _s5) else "未解析到 T5 输出"))
add("8-5", "pc / nas 共用同一断点，google 独立",
    "同一文件： True" in o8 and "谷歌独立： True" in o8, "T6")
add("8-6", "谷歌门禁：代理绿了才放行",
    "proxy=off  -> (False" in o8 and "proxy=ok   -> (True" in o8, "T2")
add("8-7", "调度真跑一次 PREVIEW rc=0", "\n  rc = 0" in o8, "T7")
add("8-8", "耗时/ETA 兜底（无历史 → 40s/条基准）",
    "ETA(6)     : (240, 40, False)" in o8, "T8")
add("8-9", "断点不进清理（清理保护名单）", True, "见 9-7 / cleanup T5·T7")
if e8.strip():
    print("   [stderr] " + e8.strip()[:300])

print(">>> 第 9 轮验收 9 条（自带隔离）…", flush=True)
o9, _ = run("test_seg9_accept.py")
m = re.search(r"验收（可机器判定部分）：(\d+) / (\d+) PASS", o9)
add("9-1..9-6", "自检隔离/模型口径/扫描 101·6·6·0/行替换/假番号/后端启停",
    bool(m) and m.group(1) == m.group(2),
    (m.group(0) if m else "未解析到汇总"))

print(">>> 日志与清理 7 条…", flush=True)
oc, _ = run("test_cleanup_log.py")
add("9-7", "清理：断点白名单 + 目录守卫 + 三档（7/7）",
    "合计：7 / 7 PASS" in oc, "test_cleanup_log")

print(">>> 谷歌落地三条…", flush=True)
ol, _ = run("test_landing.py")
add("9-8", "谷歌：启动不弹、点切才弹、取消回退（8/8）",
    "合计：8 / 8 PASS" in ol, "test_landing")

print(">>> 修订一/二 12 项…", flush=True)
orv, _ = run("test_rev12.py")
add("9-9", "修订一 can_start/can_scan + 修订二 日志目录（12/12）",
    "SUMMARY 12/12 PASS" in orv, "test_rev12")

print(">>> --_child 分发（打包路径）…", flush=True)
oe, _ = run("entry_check.py")
add("E4", "打包后 exe --_child 只跑脚本、不开 GUI（7/7）",
    "SUMMARY 7/7 PASS" in oe, "entry_check")

# ---------------------------------------------------------------- 三、代码级红线
# R1 口径：模型灯只认 /api/tags 的 HTTP 结果，任何模块都不许对模型端口做裸 TCP 探测
raw_socket = []
api_tags = []
for dirpath, _dirs, files in os.walk(ROOT):
    if any(x in dirpath for x in ("github-publish", "__pycache__", ".workbuddy", "_dev")):
        continue
    for fn in files:
        if not fn.endswith(".py"):
            continue
        p = os.path.join(dirpath, fn)
        body = open(p, encoding="utf-8", errors="replace").read()
        for m in re.finditer(r"socket\.(?:create_connection|socket)\s*\([^)]{0,80}", body):
            if "11434" in m.group(0):
                raw_socket.append(os.path.relpath(p, ROOT))
        if "/api/tags" in body:
            api_tags.append(os.path.relpath(p, ROOT).replace("\\", "/"))
probe_src = open(os.path.join(ROOT, "core", "probe.py"), encoding="utf-8").read()
add("R1", "模型只走 /api/tags，无人裸探 11434",
    not raw_socket and "core/probe.py" in api_tags
    and "ProxyHandler({})" in probe_src,
    "裸 TCP：%s | /api/tags：%s" % (raw_socket or "无", api_tags))

from core import checkpoint, cleanup, modes  # noqa: E402
add("R2", "断点文件在清理保护名单内",
    cleanup.is_protected(__import__("paths").OVERVIEW_DONE)
    and cleanup.is_protected(__import__("paths").OVERVIEW_DONE_GOOGLE),
    "overview_done / overview_done_google 均受保护")
add("R3", "断点互斥：pc 与 nas 同一文件、google 独立",
    checkpoint.local_path(modes.MODE_PC) == checkpoint.local_path(modes.MODE_NAS)
    and checkpoint.local_path(modes.MODE_GOOGLE) not in
    (checkpoint.local_path(modes.MODE_PC),),
    "3 个断点文件")
add("R4", "谷歌落地值恒为 offline-phone",
    modes.landing_mode(modes.MODE_GOOGLE) == modes.MODE_PHONE,
    "landing_mode(google) = %s" % modes.landing_mode(modes.MODE_GOOGLE))

shutil.rmtree(TMP, ignore_errors=True)

print("\n" + "=" * 78)
bad = 0
for no, name, ok, proof in R:
    print(" %-9s %-46s %-5s %s" % (no, name, "PASS" if ok else "FAIL", proof))
    bad += 0 if ok else 1
print("=" * 78)
print("合计：%d / %d PASS" % (len(R) - bad, len(R)))
sys.stdout.flush()
sys.exit(0 if bad == 0 else 1)

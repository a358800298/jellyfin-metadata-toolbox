# -*- coding: utf-8 -*-
"""第 9 轮 6/6 前置：修订一（can_start / can_scan 双语义）、修订二（日志目录）落地自测。

不连网、不跑自检线程：直接注入 selftest 结果，验证页面上的按钮可用性与提示。
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="jf-rev12-")
os.environ["LOCALAPPDATA"] = TMP          # 隔离，真实运行时目录不动
# 批三：干净环境会触发首次设置向导，干扰本套件的界面状态断言，显式跳过。
os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"

import tkinter as tk                      # noqa: E402

import app_v05                            # noqa: E402
from core import logging_util as LOGU     # noqa: E402
from core import selftest                 # noqa: E402
from paths import LOGS_DIR                # noqa: E402

R = {}


def items(model_state, deps_state="ok"):
    return [{"key": "backend", "label": "后端", "state": "off"},
            {"key": "phone", "label": "手机", "state": "ok"},
            {"key": "proxy", "label": "代理", "state": "ok"},
            {"key": "model", "label": "本地模型", "state": model_state},
            {"key": "deps", "label": "依赖", "state": deps_state}]


# ---------------- 语义层（纯函数，不开窗） ----------------
R["rev1_scan_needs_only_deps"] = (
    selftest.can_scan(items("off")) is True and
    selftest.can_start("unavailable", items("off")) is False)
R["rev1_start_google_idle_ok"] = (
    selftest.can_start("partial", items("idle")) is True)
# 第 14 轮：模型项已移出自检，can_start 只看依赖；模型由引擎检测在点翻译时判。
# 这里保留一条反向断言：汇总 ready + 依赖齐全 → 可开始（即使模型项是 off）
R["rev1_start_deps_only"] = (
    selftest.can_start("ready", items("off")) is True and
    selftest.can_start("unavailable", items("off")) is False)
R["rev1_start_deps_off"] = (
    selftest.can_start("unavailable", items("ok", "off")) is False)

# ---------------- 日志目录（修订二） ----------------
one = LOGS_DIR / ("app_%s.log" % time.strftime("%Y%m%d"))
LOGU.write("rev12 探针行", tag="selftest")
R["rev2_filename"] = one.exists() and one.is_file()
R["rev2_dir_is_logs"] = str(LOGS_DIR).replace("\\", "/").endswith(
    "/JellyfinToolbox/logs")
# purge_old 只扫 app_*.log*：造一个旧 run.log，调用后必须还在
old_run = LOGS_DIR / "run.log"
old_run.write_text("old run log\n", encoding="utf-8")
os.utime(str(old_run), (0, 0))              # mtime = 1970
old_app = LOGS_DIR / "app_19700101.log"
old_app.write_text("ancient\n", encoding="utf-8")
os.utime(str(old_app), (0, 0))
removed = LOGU.purge_old(7)
R["rev2_purge_untouched_runlog"] = old_run.exists()
R["rev2_purge_removed_applog"] = (not old_app.exists()) and \
    any("app_19700101" in p for p in removed)

# ---------------- 界面层：按钮可用性 ----------------
app = app_v05.App()
app.withdraw()
app.state["page"] = "translate"
page = app.pages["translate"]

app.state["selftest"] = {"summary": "unavailable", "summary_cn": "不可用",
                         "items": items("off"), "can_start": False,
                         "can_scan": True, "ts": "22:30"}
app.render()
btns = {b.key: b.enabled for b in page.buttons}
hint = [h for h in page.hits if h[1] == ("nav", "common")]
R["rev1_gui_gated"] = (btns.get("translate_all") is False and
                       btns.get("translate_sel") is False)
R["rev1_gui_hint"] = bool(hint)

app.state["selftest"] = {"summary": "partial", "summary_cn": "部分就绪",
                         "items": items("idle"), "can_start": True,
                         "can_scan": True, "ts": "22:31"}
app.render()
btns2 = {b.key: b.enabled for b in page.buttons}
R["rev1_gui_ungated"] = (btns2.get("translate_all") is True and
                         btns2.get("preview") is True)

# 自检还没跑过（state 空）不得锁死界面
app.state["selftest"] = {}
app.render()
btns3 = {b.key: b.enabled for b in page.buttons}
R["rev1_gui_before_selftest"] = btns3.get("translate_all") is True

try:
    app.destroy()
except Exception:
    pass

for k, v in R.items():
    print("%-30s %s" % (k, "PASS" if v else "FAIL"))
print("SUMMARY %d/%d PASS" % (sum(1 for v in R.values() if v), len(R)))
sys.stdout.flush()
os._exit(0 if all(R.values()) else 1)

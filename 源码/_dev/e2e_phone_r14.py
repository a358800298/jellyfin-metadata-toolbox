# -*- coding: utf-8 -*-
"""第 14 轮批一真机验收：手机离线引擎（含断点临时摘除，finally 还原）。

1) 按引擎检测（不探 LAN IP 11434）
2) 一键启动（systemctl start + /health）
3) 从手机断点里临时摘掉目标条目 → 走 TranslateJob KIND_SAMPLE 真跑一条
4) finally 还原断点，核对字节数与条目数回到原样

sample 不写 Jellyfin；断点改动有备份+还原，不改变用户进度。
"""
import io
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import adb, model_check as MC, modes, probe       # noqa: E402
from core import translate as TR                            # noqa: E402

TARGET = "START-276"
FIND_PID = ('P=""; for p in /proc/[0-9]*; do '
            'if [ -d "$p/root/opt/local-llm" ]; then P="${p#/proc/}"; break; fi; '
            'done; echo $P')


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def done_path(cfg):
    rc, out, _err = adb.shell_su(cfg, FIND_PID, timeout=adb.TIMEOUT_ADB)
    pid = (out or "").strip().splitlines()[-1].strip() if out else ""
    if not pid:
        return ""
    return "/proc/%s/root/opt/local-llm/overview_done.json" % pid


def read_remote(cfg, path):
    rc, out, _err = adb.shell_su(cfg, "cat %s" % path, timeout=adb.TIMEOUT_IMPORT)
    return out or ""


def write_remote(cfg, path, data):
    tmp = os.path.join(os.environ.get("TEMP") or ".", "jf_done_tmp.json")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(data)
    ok, err = adb.push(cfg, tmp, "/sdcard/jf_done_tmp.json", timeout=adb.TIMEOUT_IMPORT)
    try:
        os.remove(tmp)
    except Exception:
        pass
    if not ok:
        return False, err
    rc, out, e = adb.shell_su(
        cfg, "cat /sdcard/jf_done_tmp.json > %s" % path, timeout=adb.TIMEOUT_IMPORT)
    adb.run(cfg, ["shell", "rm -f /sdcard/jf_done_tmp.json"], timeout=adb.TIMEOUT_ADB)
    return rc == 0, (e or "")


cfg = probe.load_settings()
mode = modes.MODE_PHONE

log("=" * 66)
log("1) 引擎检测（%s）" % modes.label(mode))
res = MC.check(cfg, mode)
log("   ok=%s state=%s action=%s" % (res["ok"], res["state"], res["action"] or "-"))
log("   %s" % res["detail"])
if not res["ok"]:
    log("检测不通过，终止")
    sys.exit(2)

log("2) 一键启动（模拟弹窗上的按钮）")
t0 = time.time()
ok, msg = MC.start_phone(cfg, on_log=lambda m: log("   " + m))
log("   结果 ok=%s · %s（%.1fs）" % (ok, msg, time.time() - t0))
if not ok:
    sys.exit(3)

ids, missing = TR.resolve_ids(cfg, [TARGET])
log("3) 目标 %s → ItemId=%s" % (TARGET, ids))
if not ids:
    log("没匹配到条目，终止")
    sys.exit(4)
target_id = ids[0]

path = done_path(cfg)
if not path:
    log("找不到手机断点路径，终止")
    sys.exit(5)

orig = read_remote(cfg, path)
try:
    orig_ids = json.loads(orig)
except Exception:
    orig_ids = []
log("   断点：%s（%d 字节 / %d 条）" % (path, len(orig.encode("utf-8")), len(orig_ids)))

touched = target_id in orig_ids
if touched:
    kept = [i for i in orig_ids if i != target_id]
    okw, errw = write_remote(cfg, path, json.dumps(kept))
    log("   临时摘除目标条目（剩 %d 条）写入=%s %s" % (len(kept), okw, errw or ""))

job = None
try:
    job = TR.TranslateJob(cfg, mode, ids=[target_id], kind=TR.KIND_SAMPLE,
                          on_event=lambda k, p: log("   [%s] %s" % (k, p)))
    t0 = time.time()
    job.start()
    job.join(timeout=1500)
    log("   结束：rc=%s ok=%s failed=%s 耗时 %d 秒"
        % (job.rc, job.ok, job.failed, int(time.time() - t0)))
finally:
    if touched:
        okr, errr = write_remote(cfg, path, orig)
        back = read_remote(cfg, path)
        log("   还原断点：写入=%s %s | 字节 %d→%d | 条目 %d→%d"
            % (okr, errr or "", len(orig.encode("utf-8")), len(back.encode("utf-8")),
               len(orig_ids), len((json.loads(back) if back.strip() else []))))

# 4) 真实翻译产出的证据：以取回的报告为准。
#    --sample 不写 Jellyfin，TranslateJob.ok 只认「已写入并回读确认」，
#    试译模式下恒为 0，不能当判据；report.ok / rows[0].after_len 才是
#    模型真的返回了译文的证据。
try:
    from paths import DATA_DIR
    rp = DATA_DIR / "overview_report_phone.json"
except Exception:
    rp = None
rep = {}
if rp:
    try:
        with open(rp, encoding="utf-8") as f:
            rep = json.load(f)
    except Exception as e:
        log("   读报告失败：%s" % e)
rep_ok = int(rep.get("ok") or 0)
rep_failed = int(rep.get("failed") or 0)
rows = rep.get("rows") or []
log("4) 报告证据：generated=%s ok=%d failed=%d rows=%d"
    % (rep.get("generated") or "-", rep_ok, rep_failed, len(rows)))
translated = False
if rows:
    r0 = rows[0]
    n = int(r0.get("after_len") or 0)
    log("   第 1 条：status=%s 简介译文 %d 字 · 标题 %s→%s（%s）"
        % (r0.get("status"), n, r0.get("title_before") or "-",
           r0.get("title_after") or "-", r0.get("title_status") or "-"))
    translated = (r0.get("status") == "ok" and n > 0)

after = MC.check(cfg, mode)
log("5) 收尾：服务状态 %s · %s" % (after["state"], after["detail"]))
log("=" * 66)
passed = bool(job and job.rc == 0 and rep_ok >= 1 and translated)
log("结论：%s" % ("批一真机通过 —— 手机离线翻译有真实译文产出"
                 if passed else "未通过（无译文产出或调度失败）"))
sys.exit(0 if passed else 5)

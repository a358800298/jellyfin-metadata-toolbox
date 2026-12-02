# -*- coding: utf-8 -*-
"""手机容器模式真实跑一次（PREVIEW，不写入、不动模型）"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import modes, probe
from core import translate as TR

cfg = probe.load_settings()
logs = []

job = TR.TranslateJob(cfg, modes.MODE_PHONE, kind=TR.KIND_PREVIEW,
                      on_event=lambda k, p: logs.append((k, p)))
ok, msg = job.preflight()
print("preflight:", ok, msg)
t0 = time.time()
job.start()
for _ in range(240):
    if not job.is_running():
        break
    time.sleep(0.5)
print("rc=%s 用时 %.1fs" % (job.rc, time.time() - t0))
print("-" * 60)
for k, p in logs:
    if k == "log":
        print("  " + str(p)[:120])
    else:
        print("  [%s] %s" % (k, p))

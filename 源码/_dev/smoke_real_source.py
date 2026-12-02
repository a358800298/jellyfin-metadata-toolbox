# -*- coding: utf-8 -*-
"""冒烟：真源（本机内置后端）抓 1–2 条真番号，只落盘到临时目录，不碰 Jellyfin。"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import backend as BE          # noqa: E402
from core import scraper as SC          # noqa: E402

CFG = json.load(open(os.path.expandvars(
    r"%LOCALAPPDATA%\JellyfinToolbox\config\user_settings.json"), encoding="utf-8"))

tmp = Path(tempfile.mkdtemp(prefix="wb-scrape-"))
SC.POSTERS_DIR = tmp

codes = sys.argv[1:] or ["CAWD-876", "DLDSS-536"]
print("临时海报目录：%s" % tmp)
print("后端就绪(前)：%s" % BE.is_ready(CFG))
r0 = BE.start(CFG, timeout_ready=True)
print("后端启动：ok=%s how=%s %s" % (r0["ok"], r0["how"], r0["msg"]))

src = SC.load_sources()
print("可用源：%s" % [s["name"] for s in SC.active_meta_sources(src)])

bad = 0
for code in codes:
    r = SC.scrape_one("smoke-" + code, code, sources=src)
    m = r["meta"]
    print("\n--- %s ---" % code)
    print("  status=%s src=%s ext=%s size=%s" % (r["status"], r["source_name"],
                                                 r["ext"], r["size"]))
    print("  poster=%s" % r["poster_path"])
    print("  title=%s" % str(m.get("title"))[:48])
    print("  overview=%d 字 / genres=%s / year=%s / runtime=%s / actors=%s"
          % (len(m.get("overview") or ""), (m.get("tags") or [])[:4],
             m.get("year"), m.get("runtime"), (m.get("actors") or [])[:2]))
    if r["poster_path"]:
        p = Path(r["poster_path"])
        head = p.read_bytes()[:8].hex()
        print("  落盘=%s 字节 头=%s" % (p.stat().st_size, head))
    ok = r["status"] == SC.OK and m.get("overview") and r["poster_path"]
    if not ok:
        bad += 1

print("\n结果：%d 条，失败 %d" % (len(codes), bad))
BE.stop(CFG)
shutil.rmtree(str(tmp), ignore_errors=True)
sys.exit(1 if bad else 0)

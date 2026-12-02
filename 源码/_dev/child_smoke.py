# -*- coding: utf-8 -*-
"""打包后冒烟（由 exe --_child 执行）：证明包内资源、子进程分发、真源抓取都活着。"""
import json
import os
import sys
import time
from pathlib import Path

out = Path(os.environ.get("SMOKE_OUT") or (os.environ.get("TEMP", ".") + r"\child_smoke.json"))
rec = {"argv": sys.argv[1:4], "frozen": bool(getattr(sys, "frozen", False)),
       "exe": sys.executable, "meipass": getattr(sys, "_MEIPASS", ""), "steps": []}


def step(k, v):
    rec["steps"].append((k, v))


try:
    import paths                                   # noqa: E402
    from core import backend as BE                 # noqa: E402
    from core import scraper as SC                 # noqa: E402

    step("localappdata", os.environ.get("LOCALAPPDATA", ""))
    step("posters_dir", str(SC.POSTERS_DIR))
    step("asset_path", str(paths.resource_path("assets/scraper_sources.json")))

    src = SC.load_sources()
    metas = SC.active_meta_sources(src)
    step("sources_declared", len(src.get("meta_sources") or []))
    step("sources_usable", [(s.get("name"), s.get("base_url"), s.get("verified_at"))
                            for s in metas])

    # 包内资源是真的带源，不是空壳
    step("naming", src.get("naming"))

    cfg = {}
    r0 = BE.start(cfg, timeout_ready=True)
    step("backend_start", {k: r0.get(k) for k in ("ok", "how", "msg")})

    t0 = time.time()
    r = SC.scrape_one("smoke", "SSNI-667", sources=src)
    step("scrape", {"status": r["status"], "source": r["source_name"],
                    "poster": r["poster_path"], "size": r["size"],
                    "overview_len": len(r["meta"].get("overview") or ""),
                    "tags": (r["meta"].get("tags") or [])[:3],
                    "year": r["meta"].get("year"),
                    "secs": round(time.time() - t0, 1)})
    if r["poster_path"] and os.path.exists(r["poster_path"]):
        with open(r["poster_path"], "rb") as f:
            rec["poster_head"] = f.read(4).hex()
    BE.stop(cfg)
    rec["ok"] = r["status"] in (SC.OK, SC.PARTIAL) and bool(r["poster_path"])
except Exception as e:
    import traceback
    rec["error"] = traceback.format_exc()[-1200:]
    rec["ok"] = False

out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", out)

# -*- coding: utf-8 -*-
"""打包冒烟 · 子进程探针（由 `Jellyfin工具箱-v2.0.1.exe --_child` 执行）。

它只在**包内**语境里跑，用来证明四件事：
  1. `--_child` 分发真的把 exe 当解释器用了（能跑到这里即证）；
  2. 包内源清单是**真源**（usable == 2，且都带 verified_at）；
  3. 后端能自动释放并监听 8080；
  4. 真实番号能真抓到海报 + 简介。
第 5 项（GUI 起窗）由宿主侧 `_dev/smoke_exe.py` 负责。

环境变量：SMOKE_OUT（必填，结果 JSON 路径）。结果文件写不出来就等于失败。
"""

import json
import os
import sys
import time
import traceback
from pathlib import Path

OUT = Path(os.environ["SMOKE_OUT"])
rec = {
    "argv": sys.argv[1:4],
    # pyexec 会把 sys.argv 换成 [script] + argv[3:]，原始命令行看 orig_argv
    "orig_argv": list(getattr(sys, "orig_argv", [])),
    "frozen": bool(getattr(sys, "frozen", False)),
    "exe": sys.executable,
    "meipass": getattr(sys, "_MEIPASS", ""),
    "localappdata": os.environ.get("LOCALAPPDATA", ""),
    "steps": {},
}
CODE = os.environ.get("SMOKE_CODE", "SSNI-667")


def put(k, v):
    rec["steps"][k] = v


try:
    import paths                                        # noqa: E402
    from core import backend as BE                      # noqa: E402
    from core import scraper as SC                      # noqa: E402

    put("python", sys.version.split()[0])
    put("posters_dir", str(SC.POSTERS_DIR))
    put("asset", str(paths.resource_path("assets/scraper_sources.json")))

    # --- 2) 包内源清单：真源，不是空壳
    src = SC.load_sources()
    metas = SC.active_meta_sources(src)
    posters = SC.active_poster_sources(src)
    put("sources", {
        "declared": len(src.get("meta_sources") or []),
        "meta_usable": [(s.get("name"), s.get("base_url"), s.get("verified_at")) for s in metas],
        "poster_usable": [s.get("name") for s in posters],
    })
    put("naming", src.get("naming"))

    # --- HTTPS 管道：install_https_support 真的生效（构建 --windowed 后必过）
    import ssl
    import urllib.request
    ctx_ok = False
    try:
        # install_https_support() 把 HTTPSHandler.__init__ 换掉了，
        # 构造成功且拿到 _context，即证明这条补丁在包内语境里生效。
        h = urllib.request.HTTPSHandler()
        ctx = getattr(h, "_context", None)
        ctx_ok = isinstance(ctx, ssl.SSLContext)
        put("https_ca", str(paths.resource_path("cacert.pem")))
    except Exception as e:
        put("https_err", "%s: %s" % (type(e).__name__, e))
    put("https_context", bool(ctx_ok))
    try:
        urllib.request.build_opener(urllib.request.HTTPSHandler())
        put("https_opener", True)
    except Exception as e:
        put("https_opener", "%s: %s" % (type(e).__name__, e))

    # --- 3) 后端自动起 + 监听 8080
    t0 = time.time()
    r0 = BE.start({})
    ready = BE.is_ready({})
    put("backend", {"start": {k: r0.get(k) for k in ("ok", "how", "msg")},
                    "ready": bool(ready),
                    "secs": round(time.time() - t0, 1),
                    "exe": str(paths.BACKEND_EXE),
                    "released": paths.BACKEND_EXE.exists()})

    # --- 4) 真实番号：真抓海报 + 简介
    t1 = time.time()
    r = SC.scrape_one("smoke", CODE, sources=src)
    poster = r.get("poster_path") or ""
    size = 0
    head = ""
    if poster and os.path.exists(poster):
        size = os.path.getsize(poster)
        with open(poster, "rb") as f:
            head = f.read(4).hex()
    put("scrape", {
        "code": CODE,
        "status": r["status"],
        "source": r.get("source_name"),
        "candidates": len(r.get("candidates") or []),
        "poster": poster,
        "poster_size": size,
        "poster_head": head,
        "overview_len": len((r.get("meta") or {}).get("overview") or ""),
        "tags": ((r.get("meta") or {}).get("tags") or [])[:4],
        "year": (r.get("meta") or {}).get("year"),
        "reason": (r.get("reason") or "")[:160],
        "secs": round(time.time() - t1, 1),
    })
    put("posters_dir_after", os.listdir(str(SC.POSTERS_DIR)) if os.path.isdir(str(SC.POSTERS_DIR)) else [])

    BE.stop({})
    rec["ok"] = True
except Exception:
    rec["error"] = traceback.format_exc()[-1800:]
    rec["ok"] = False
finally:
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print("smoke child wrote", OUT)

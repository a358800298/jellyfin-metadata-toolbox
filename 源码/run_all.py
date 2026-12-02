# -*- coding: utf-8 -*-
"""Jellyfin 工具箱 · 全轮总回归（第 12 轮段 3 的「一条命令出总账」）

    python run_all.py            # 278 条 + 红线
    python run_all.py --smoke    # 再加打包冒烟五项（需先 build）
    python run_all.py --only seg11     # 只跑名字里带关键字的套件（排查用）

总账口径（承第 12 轮段 3 表格，第 13 轮追加一套）：
    verify_switch   21    第 8+9 轮 + 切换
    test_seg11      34    第 11 轮 1–3 段
    test_seg11_45   31    第 11 轮 4–5 段
    test_seg13      28    第 13 轮 标题翻译
    test_seg14      56    第 13 轮补 + 第 14 轮 四项自检/引擎检测 + 批二/批三
    test_downloader 14    第 10 轮
    test_seg10_234  10    第 10 轮
    test_seg10_5    11    第 10 轮
    test_jf_compat  10    图片上传版本自适应（Base64/raw）
    test_cover_retry_log 6  封面重试按钮 + 明细窗日志
    test_translate_refresh 5 翻译清单独立刷新
    test_title_content_refresh 23 待翻按内容判定（含 OriginalTitle 标题）
    test_title_source_nofield 29 整段日文抽第一句 + 空写入不算成功
    test_field_expansion  17  导演/厂商/完整日期/Backdrop（2026-12-02）
    test_collection       30  按番号前缀建 Jellyfin 合集（2026-12-02）
    --------------------------------
    合计           325

任一不过 → 非零退出（承红线 2：任一回退即打回，先修再打）。
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEV = ROOT / "_dev"

# app.py 红线（第 9 轮 6/6 定版，逐字节锁死）
APP_PY = {"lines": 38, "bytes": 1443,
          "md5": "57c585ec47c67eb940fd262cc27d2a3c"}

SUITES = [
    ("verify_switch.py", "verify_switch", 21, "第 8+9 轮 + 切换"),
    ("test_seg11.py", "test_seg11", 34, "第 11 轮 1–3 段"),
    ("test_seg11_45.py", "test_seg11_45", 31, "第 11 轮 4–5 段"),
    ("test_seg13.py", "test_seg13", 28, "第 13 轮 标题翻译"),
    ("test_seg14.py", "test_seg14", 56, "第 13 轮补 + 第 14 轮 四项自检/引擎检测 + 批二/批三"),
    ("test_downloader.py", "test_downloader", 14, "第 10 轮 下载器"),
    ("test_seg10_234.py", "test_seg10_234", 10, "第 10 轮 2–4 段"),
    ("test_seg10_5.py", "test_seg10_5", 11, "第 10 轮 5 段"),
    ("test_jf_compat.py", "test_jf_compat", 10, "图片上传版本自适应"),
    ("test_cover_retry_log.py", "test_cover_retry_log", 6, "封面重试与明细日志"),
    ("test_translate_refresh.py", "test_translate_refresh", 5, "翻译清单独立刷新"),
    ("test_title_content_refresh.py", "test_title_content_refresh", 23,
     "待翻按内容判定"),
    ("test_title_source_nofield.py", "test_title_source_nofield", 29,
     "抽第一句与空写入失败"),
    ("test_field_expansion.py", "test_field_expansion", 17,
     "导演/厂商/完整日期/Backdrop 扩展"),
    ("test_collection.py", "test_collection", 30,
     "番号前缀分组建 Jellyfin 合集"),
]

SUM_RE = re.compile(r"合计：\s*(\d+)\s*/\s*(\d+)")

# 会被打进 exe 的东西（数据 + 随包子脚本），只查这些就够
PACKED_INPUTS = [
    "steps_config.json", "error_codes.py", "paths.py", "check_env.py",
    "scan_new.py", "google_overview.py", "discover_jellyfin.py", "app.py",
    "app_v05.py", "theme.py", "_spec_common.py",
]
PACKED_DIRS = ["assets", "scripts", "core", "pages", "widgets"]
SECRET_RE = re.compile(
    r"(?i)(jellyfin[_-]?token|api[_-]?key|apikey|password|secret|authorization)"
    r"\s*[\"']?\s*[:=]\s*[\"']([^\"']*)[\"']")
# 明确的占位/空值不算凭据
PLACEHOLDER = ("", "null", "none", "your_token", "your_jellyfin_token")
HEX_RE = re.compile(r"\b[0-9a-f]{32}\b")


def find_pinned_python():
    """找 codex Python 3.12.14（有 tkinter）。"""
    cand = os.environ.get("CODEX_PY", "")
    if not cand:
        cand = str(Path.home() / ".cache" / "codex-runtimes"
                   / "codex-primary-runtime" / "dependencies" / "python" / "python.exe")
    return cand if Path(cand).exists() else ""


def ensure_tkinter():
    """默认 python 可能没 tkinter（会让 9-8/9-9 等三条误报 FAIL）——自动换解释器重跑。"""
    try:
        import tkinter  # noqa: F401
        return
    except Exception:
        pass
    alt = find_pinned_python()
    if alt and Path(alt).resolve() != Path(sys.executable).resolve():
        print("[init] 当前解释器没有 tkinter，改用钉死的解释器重跑：%s" % alt)
        os.execv(alt, [alt, str(Path(__file__).resolve())] + sys.argv[1:])
    print("[FAIL] 当前解释器没有 tkinter（%s），且找不到钉死的 3.12.14" % sys.executable)
    sys.exit(2)


# ---------------------------------------------------------------- 红线
def check_app_py():
    p = ROOT / "app.py"
    raw = p.read_bytes()
    md5 = hashlib.md5(raw).hexdigest()
    lines = raw.count(b"\n") + (0 if raw.endswith(b"\n") else 1)
    ok = (lines == APP_PY["lines"] and len(raw) == APP_PY["bytes"]
          and md5 == APP_PY["md5"])
    return ok, "行 %d/%d · 字节 %d/%d · md5 %s" % (
        lines, APP_PY["lines"], len(raw), APP_PY["bytes"],
        md5 if md5 == APP_PY["md5"] else md5 + "（期望 " + APP_PY["md5"] + "）")


def scan_credentials():
    """产物不含凭据：扫随包输入里的 token/密钥字样与长十六进制串。"""
    files = [ROOT / f for f in PACKED_INPUTS]
    for d in PACKED_DIRS:
        base = ROOT / d
        if base.is_dir():
            for f in base.rglob("*"):
                if f.is_file() and f.suffix.lower() in (
                        ".py", ".json", ".txt", ".md", ".bat", ".sh", ".cfg", ".ini"):
                    files.append(f)
    hits = []
    for f in sorted(set(files)):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for no, line in enumerate(text.splitlines(), 1):
            m = SECRET_RE.search(line)
            if m:
                val = (m.group(2) or "").strip()
                if val and val.lower() not in PLACEHOLDER and not val.startswith(
                        ("YOUR_", "<", "{{", "%", "$")):
                    hits.append("%s:%d  %s" % (f.relative_to(ROOT), no, line.strip()[:110]))
                    continue
            # 只有「长十六进制串 + 该行出现 token/key/secret 语境」才当凭据
            low = line.lower()
            if HEX_RE.search(line) and any(k in low for k in ("token", "key", "secret", "password")):
                if not any(k in low for k in ("library_id", "hash", "md5", "sha256", "uuid")):
                    hits.append("%s:%d  %s" % (f.relative_to(ROOT), no, line.strip()[:110]))
    return (not hits), ("无凭据字样" if not hits else "%d 处可疑：" % len(hits)), hits


# ---------------------------------------------------------------- 套件
def run_suite(script, key, expect, label):
    path = DEV / script
    if not path.exists():
        return {"key": key, "label": label, "ok": False, "got": 0, "expect": expect,
                "secs": 0.0, "why": "脚本不存在：%s" % path, "fails": []}
    import time
    t0 = time.time()
    p = subprocess.run([sys.executable, str(path)], cwd=str(ROOT),
                       capture_output=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    m = SUM_RE.findall(out)
    got = int(m[-1][0]) if m else 0
    total = int(m[-1][1]) if m else 0
    fails = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("FAIL")]
    ok = (p.returncode == 0 and got == expect and total == expect)
    why = ""
    if not m:
        why = "没解析到『合计：x / y』（退出码 %s）" % p.returncode
    elif got != expect or total != expect:
        why = "条数不符：%d/%d，期望 %d" % (got, total, expect)
    elif p.returncode != 0:
        why = "退出码 %s" % p.returncode
    return {"key": key, "label": label, "ok": ok, "got": got, "expect": expect,
            "secs": round(time.time() - t0, 1), "why": why, "fails": fails[:6]}


def quiet_smoke_port(port=8080):
    """冒烟前清掉前面套件留在 8080 上的本项目后端。

    为什么需要：套件里有用例会启动 GUI（app_v05 的 _boot_sequence 会真起后端），
    跑完 GUI 关了、后端进程还在 8080 上监听。冒烟第 3 项要求「自动释放并监听 8080」，
    端口被占就变成 how=already、released=False，误判为回退。
    只杀映像落在本项目 backend/ 下的 metatube-server，绝不动用户自己起的服务。
    """
    sys.path.insert(0, str(DEV))
    try:
        import smoke_exe as SE
    except Exception:
        return []
    killed = []
    for pid in SE.port_pids(port):
        img = (SE.pid_image(pid) or "").lower()
        if "metatube-server" in img or ("jellyfintoolbox" in img and "backend" in img):
            SE.kill_tree(pid)
            killed.append(pid)
    return killed


def run_smoke(exe=""):
    script = DEV / "smoke_exe.py"
    import time
    t0 = time.time()
    killed = quiet_smoke_port(8080)
    if killed:
        print("    （冒烟前清理 :8080 上的旧后端：%s）" % killed)
    cmd = [sys.executable, str(script)]
    if exe:
        cmd += ["--exe", str(exe)]
    p = subprocess.run(cmd, cwd=str(ROOT),
                       capture_output=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    m = re.search(r"冒烟合计：(\d+)/(\d+) 通过", out)
    got = int(m.group(1)) if m else 0
    total = int(m.group(2)) if m else 5
    lines = [ln for ln in out.splitlines() if ln.startswith(("PASS", "FAIL", " "))]
    return {"ok": p.returncode == 0 and got == 5, "got": got, "total": total,
            "secs": round(time.time() - t0, 1), "out": out, "lines": lines}


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="加跑打包冒烟五项（需先 build）")
    ap.add_argument("--exe", default="", help="冒烟用的 exe 路径（默认 dist-r15 里那个）")
    ap.add_argument("--only", default="", help="只跑名字含该关键字的套件")
    a = ap.parse_args()

    ensure_tkinter()

    print("=" * 78)
    print("Jellyfin 工具箱 · 全轮总回归")
    print("解释器：%s" % sys.version.split()[0])
    print("=" * 78)

    results = []
    for script, key, expect, label in SUITES:
        if a.only and a.only.lower() not in key.lower():
            continue
        print("\n>>> %-16s %-22s 期望 %d 条" % (key, label, expect), flush=True)
        r = run_suite(script, key, expect, label)
        results.append(r)
        print("    %s  %d/%d  %.1fs %s"
              % ("PASS" if r["ok"] else "FAIL", r["got"], r["expect"], r["secs"], r["why"]))
        for f in r["fails"]:
            print("      " + f)

    # 红线
    print("\n>>> 红线：app.py 逐字节未动", flush=True)
    app_ok, app_ev = check_app_py()
    print("    %s  %s" % ("PASS" if app_ok else "FAIL", app_ev))

    print("\n>>> 红线：产物不含凭据/token", flush=True)
    cred_ok, cred_ev, cred_hits = scan_credentials()
    print("    %s  %s" % ("PASS" if cred_ok else "FAIL", cred_ev))
    for h in cred_hits[:10]:
        print("      " + h)

    smoke = None
    if a.smoke:
        print("\n>>> 打包冒烟五项（干净 LOCALAPPDATA）", flush=True)
        smoke = run_smoke(a.exe)
        for ln in smoke["out"].splitlines():
            if ln.startswith(("PASS", "FAIL", "       ")):
                print("    " + ln)
        print("    合计 %d/%d  %.1fs" % (smoke["got"], smoke["total"], smoke["secs"]))

    # 总账
    got_sum = sum(r["got"] for r in results)
    exp_sum = sum(r["expect"] for r in results)
    bad = [r for r in results if not r["ok"]]
    all_ok = not bad and app_ok and cred_ok and (smoke is None or smoke["ok"])

    print("\n" + "=" * 78)
    print("总账")
    print("-" * 78)
    for r in results:
        print("  %-16s %-24s %3d/%-3d  %s"
              % (r["key"], r["label"], r["got"], r["expect"],
                 "PASS" if r["ok"] else "FAIL · " + r["why"]))
    print("  %-16s %-24s %3d/%-3d  %s"
          % ("app.py 红线", "38 行 / 1443 字节 / md5", 1 if app_ok else 0, 1,
             "PASS" if app_ok else "FAIL"))
    print("  %-16s %-24s %3d/%-3d  %s"
          % ("凭据扫描", "随包输入无 token", 1 if cred_ok else 0, 1,
             "PASS" if cred_ok else "FAIL"))
    if smoke is not None:
        print("  %-16s %-24s %3d/%-3d  %s"
              % ("打包冒烟", "干净环境五项", smoke["got"], smoke["total"],
                 "PASS" if smoke["ok"] else "FAIL"))
    print("-" * 78)
    print("回归合计：%d / %d 条%s" % (got_sum, exp_sum,
                                   "（含冒烟）" if smoke is not None else ""))
    print("=" * 78)
    print("结论：%s" % ("全绿 —— 可封板" if all_ok else "有回退/未过 —— 打回，先修再打"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

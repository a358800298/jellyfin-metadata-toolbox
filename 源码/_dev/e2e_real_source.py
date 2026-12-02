# -*- coding: utf-8 -*-
"""真机端到端（真源）——写回受控、全程还原。

A 条（真番号、只读抓取 + 只写空字段）：CAWD-876
B 条（scratch 目标，测封面上传）：91CM-108（无主图、空简介）

规矩（第 11 轮事故后立的）：
  · 任何 POST 都发**整条 DTO**，绝不发半截字段（半截 = 整体替换，会清空 Name）；
  · touched 标记 + finally 还原 + 还原后复验 Name/Overview/Genres/Primary 四项；
  · 还原后仍不一致就大声报错，不静默。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import backend as BE                # noqa: E402
from core import poster_meta as PM            # noqa: E402
from core import scraper as SC                # noqa: E402
from paths import POSTERS_DIR                 # noqa: E402

CFG = json.load(open(os.path.expandvars(
    r"%LOCALAPPDATA%\JellyfinToolbox\config\user_settings.json"), encoding="utf-8"))
BASE = CFG["jellyfin_url"].rstrip("/")
TOK = CFG["jellyfin_token"]
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
FIELDS = ("Overview,Genres,Name,ProductionYear,People,RunTimeTicks,"
          "OriginalTitle,Path,ImageTags,ProviderIds,MediaSources,Studios,Tags")

A_ID, A_CODE = "eb2da19b7d6e97414f92de0e412f8339", "CAWD-876"
B_ID, B_CODE = "ab466ef6a406424ff79854e621eab7b6", "91CM-108"

shot = ROOT / "preview"
shot.mkdir(exist_ok=True)


def jreq(method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"X-Emby-Token": TOK,
                                          "Accept": "application/json",
                                          "Content-Type": "application/json"})
    with OP.open(req, timeout=25) as r:
        b = r.read()
        return r.status, (b if raw else b.decode("utf-8", "replace"))


def read_item(iid):
    _, body = jreq("GET", "/Items?Ids=%s&Fields=%s" % (iid, FIELDS))
    return json.loads(body)["Items"][0]


def snap(it):
    return {"Name": it.get("Name") or "", "Overview": it.get("Overview") or "",
            "Genres": list(it.get("Genres") or []),
            "People": it.get("People") or [],
            "ProductionYear": it.get("ProductionYear"),
            "OriginalTitle": it.get("OriginalTitle"),
            "RunTimeTicks": it.get("RunTimeTicks"),
            "Primary": bool((it.get("ImageTags") or {}).get("Primary"))}


def say(tag, msg):
    print("[%-7s] %s" % (tag, msg), flush=True)


def restore(iid, orig_dto, had_primary, label):
    """还原：删掉我们上传的主图，再把整条原 DTO 写回去，最后复验四项。"""
    ok = True
    if not had_primary:
        try:
            st, _ = jreq("DELETE", "/Items/%s/Images/Primary" % iid)
            say("RESTORE", "%s 删主图 HTTP %s" % (label, st))
        except urllib.error.HTTPError as e:
            say("RESTORE", "%s 删主图 HTTP %s" % (label, e.code))
    try:
        st, _ = jreq("POST", "/Items/%s" % iid, body=orig_dto)
        say("RESTORE", "%s 整条写回原值 HTTP %s" % (label, st))
    except urllib.error.HTTPError as e:
        say("RESTORE", "%s 写回失败 HTTP %s" % (label, e.code))
        return False
    time.sleep(1.0)
    cur = snap(read_item(iid))
    want = snap(orig_dto)
    diff = {k: (want[k], cur[k]) for k in want if want[k] != cur[k]}
    say("RESTORE", "%s 复验 %s" % (label, "四项一致" if not diff else "仍有差异 %s" % diff))
    return ok and not diff


def main():
    print("=" * 72)
    print("真机端到端（真源）：%s / %s" % (A_CODE, B_CODE))
    print("=" * 72)
    r0 = BE.start(CFG, timeout_ready=True)
    say("BACKEND", "ok=%s how=%s %s" % (r0["ok"], r0["how"], r0["msg"]))
    if not r0["ok"]:
        say("FAIL", "后端没起来，后面必然 NETWORK")
        return 2

    src = SC.load_sources()
    say("SOURCE", "可用源 %s" % [s["name"] for s in SC.active_meta_sources(src)])

    # ---------------- 1) 真源抓取
    res = SC.scrape_one(A_ID, A_CODE, sources=src)
    meta = res["meta"]
    say("SCRAPE", "status=%s source=%s ext=%s size=%s"
        % (res["status"], res["source_name"], res["ext"], res["size"]))
    say("SCRAPE", "title=%s" % str(meta.get("title"))[:56])
    say("SCRAPE", "overview=%d 字 / genres=%s / year=%s / runtime=%s / actors=%s"
        % (len(meta.get("overview") or ""), (meta.get("tags") or [])[:3],
           meta.get("year"), meta.get("runtime"), (meta.get("actors") or [])[:2]))
    if not res["poster_path"]:
        say("FAIL", "没落盘海报")
        return 3
    p = Path(res["poster_path"])
    say("POSTER", "%s / %d 字节 / 头 %s / 在 posters 目录内=%s"
        % (p.name, p.stat().st_size, p.read_bytes()[:4].hex(),
           str(p.parent).lower() == str(POSTERS_DIR).lower()))
    (shot / "112-e2e-real-poster.jpg").write_bytes(p.read_bytes())

    a_ok = b_ok = False
    cover_up = False

    # ---------------- 2) A 条：只写空字段（已有主图 → 不覆盖）
    orig_a = read_item(A_ID)
    dto_a = json.loads(json.dumps(orig_a))
    before_a = snap(orig_a)
    say("BEFORE", "A %s 名称=%r 简介=%d 字 类型=%s 主图=%s"
        % (A_CODE, before_a["Name"], len(before_a["Overview"]),
           before_a["Genres"][:3], before_a["Primary"]))
    touched_a = False
    try:
        touched_a = True
        w = PM.write_back(dict(CFG), A_ID, meta, poster_path=res["poster_path"])
        say("WRITE", "A ok=%s status=%s written=%s poster=%s reason=%s"
            % (w["ok"], w["status"], w["written"], w["poster"], (w["reason"] or "-")[:40]))
        time.sleep(0.6)
        cur = snap(read_item(A_ID))
        say("VERIFY", "A 名称=%r 简介=%d 字 类型=%d 个 主图=%s"
            % (cur["Name"], len(cur["Overview"]), len(cur["Genres"]), cur["Primary"]))
        a_ok = (cur["Name"] == before_a["Name"] and len(cur["Overview"]) > 0
                and cur["Primary"] == before_a["Primary"])
    finally:
        if touched_a:
            restore(A_ID, dto_a, before_a["Primary"], "A")

    # ---------------- 3) B 条：scratch 目标，测封面写回
    orig_b = read_item(B_ID)
    dto_b = json.loads(json.dumps(orig_b))
    before_b = snap(orig_b)
    say("BEFORE", "B %s 名称=%r 简介=%d 字 主图=%s"
        % (B_CODE, before_b["Name"], len(before_b["Overview"]), before_b["Primary"]))
    touched_b = False
    try:
        touched_b = True
        w = PM.write_back(dict(CFG), B_ID, meta, poster_path=res["poster_path"])
        say("WRITE", "B ok=%s status=%s written=%s poster=%s reason=%s"
            % (w["ok"], w["status"], w["written"], w["poster"], (w["reason"] or "-")[:40]))
        time.sleep(0.8)
        it = read_item(B_ID)
        tag = (it.get("ImageTags") or {}).get("Primary")
        say("VERIFY", "B ImageTags.Primary=%s / 简介=%d 字 / 类型=%s"
            % ((tag or "-")[:12], len(it.get("Overview") or ""), (it.get("Genres") or [])[:3]))
        if tag:
            try:
                st, raw = jreq("GET", "/Items/%s/Images/Primary?maxHeight=600" % B_ID, raw=True)
                say("VERIFY", "B 取图 HTTP %s / %d 字节 / 头 %s"
                    % (st, len(raw), raw[:4].hex()))
                cover_up = st == 200 and len(raw) > 2000
                if cover_up:
                    (shot / "113-e2e-jellyfin-cover.jpg").write_bytes(raw)
                    say("SHOT", "服务端返回的封面已存 preview/113-e2e-jellyfin-cover.jpg")
            except urllib.error.HTTPError as e:
                say("VERIFY", "B 取图 HTTP %s（服务端没挂上图）" % e.code)
        b_ok = bool(it.get("Overview")) and not (it.get("ImageTags") or {}).get("Primary") == before_b["Primary"]
    finally:
        if touched_b:
            restore(B_ID, dto_b, before_b["Primary"], "B")

    if p.exists():
        p.unlink()
        say("CLEAN", "海报已从 posters/ 删除（证据留在 preview/）")

    print("\n" + "=" * 72)
    print("结果：真源抓取+落盘=%s / 元数据写回=%s / 封面写回=%s"
          % (bool(res["poster_path"]), a_ok, cover_up))
    print("=" * 72)
    return 0 if (a_ok and cover_up) else (4 if a_ok else 5)


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        try:
            BE.stop(CFG)
        except Exception:
            pass

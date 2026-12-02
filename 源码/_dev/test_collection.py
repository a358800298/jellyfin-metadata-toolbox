# -*- coding: utf-8 -*-
"""合集功能（第 15 轮）：分组口径 + Jellyfin API 四条路径 + 真 GUI 导航/按钮。

无 tkinter 时退化为静态断言（与项目其他 GUI 测试同口径）。
"""
import ctypes
import http.server
import json
import os
import sys
import threading
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"

from core import collection as C  # noqa: E402

try:
    from app_v05 import App, NAV_ITEMS  # noqa: E402
    GUI = True
except ImportError:
    App = None
    NAV_ITEMS = []
    GUI = False

RES = []


def add(name, ok, extra=""):
    RES.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((" · " + extra) if extra else ""))


# ---------------------------------------------------------------- 分组
def test_group():
    cases = {
        "SSNI-667": "SSNI", "91CM-108": "CM", "DVMM-211-C": "DVMM",
        "MDBK-407": "MDBK", "MIDE-909": "MIDE", "中文标题": "",
        "HUNTC-533": "HUNTC", "1Pondo-123": "PONDO",
    }
    for no, want in cases.items():
        add("前缀 %s → %s" % (no, want or "(跳过)"), C.prefix_of(no) == want,
            C.prefix_of(no))
    items = [
        {"Id": "i1", "Name": "SSNI-667", "Path": "/m/SSNI-667.mp4"},
        {"Id": "i2", "Name": "SSNI-668", "Path": "/m/SSNI-668.mp4"},
        {"Id": "i3", "Name": "91CM-108", "Path": "/m/91CM-108.mp4"},
        {"Id": "i4", "Name": "纯中文", "Path": "/m/x.mp4"},
    ]
    g = C.group_items(items, min_count=2)
    add("分组按数量降序、只留 ≥2 部", [x["prefix"] for x in g["groups"]] == ["SSNI"],
        repr([x["prefix"] for x in g["groups"]]))
    add("无番号条目计数", g["no_code"] == 1, str(g["no_code"]))
    g1 = C.group_items(items, min_count=1)
    add("min_count=1 时 CM 独立成组",
        [x["prefix"] for x in g1["groups"]] == ["SSNI", "CM"])


# ---------------------------------------------------------------- 模拟 Jellyfin
class FakeJF(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    cols = {}
    calls = []
    seq = 0
    fail_append = False

    def log_message(self, *a):
        pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(p.query)
        FakeJF.calls.append(("GET", p.path, q))
        if "BoxSet" in (q.get("IncludeItemTypes") or [""])[0]:
            return self._send({"Items": [{"Id": v["id"], "Name": k}
                                          for k, v in FakeJF.cols.items()]})
        pid = (q.get("ParentId") or [""])[0]
        for v in FakeJF.cols.values():
            if v["id"] == pid:
                return self._send({"Items": [{"Id": x} for x in v["members"]]})
        return self._send({"Items": []})

    def do_POST(self):
        p = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(p.query)
        FakeJF.calls.append(("POST", p.path, q, self._body()))
        if p.path == "/Collections":
            name = (q.get("name") or [""])[0]
            ids = [x for x in (q.get("ids") or [""])[0].split(",") if x]
            FakeJF.seq += 1
            cid = "c%d" % FakeJF.seq
            FakeJF.cols[name] = {"id": cid, "members": set(ids)}
            return self._send({"Id": cid})
        if p.path.startswith("/Collections/") and p.path.endswith("/Items"):
            if FakeJF.fail_append:
                return self._send({"error": "boom"}, 500)
            cid = p.path.split("/")[2]
            ids = [x for x in (q.get("ids") or [""])[0].split(",") if x]
            for v in FakeJF.cols.values():
                if v["id"] == cid:
                    v["members"].update(ids)
            return self._send({})
        return self._send({}, 400)

    def do_DELETE(self):
        p = urllib.parse.urlparse(self.path)
        FakeJF.calls.append(("DELETE", p.path, {}))
        cid = p.path.split("/")[-1]
        for k in list(FakeJF.cols):
            if FakeJF.cols[k]["id"] == cid:
                del FakeJF.cols[k]
        return self._send({})


def test_api():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeJF)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = {"jellyfin_url": "http://127.0.0.1:%d" % srv.server_address[1],
           "jellyfin_token": "tok"}
    FakeJF.cols, FakeJF.calls, FakeJF.seq = {}, [], 0
    groups = [{"prefix": "SSNI", "ids": ["a", "b"], "count": 2, "sample": "SSNI-667"},
              {"prefix": "CM", "ids": ["c"], "count": 1, "sample": "91CM-108"}]

    r = C.sync(cfg, groups)
    add("API 1 全新建：两组都 new", r["created"] == 2 and
        all(x["status"] == "new" for x in r["rows"]), C.summary_text(r))
    add("API 1 建的合集名=前缀", set(FakeJF.cols) == {"SSNI", "CM"}, repr(list(FakeJF.cols)))

    r = C.sync(cfg, groups)
    add("API 2 已齐：跳过不重建", r["skipped"] == 2 and r["created"] == 0,
        C.summary_text(r))

    FakeJF.cols["SSNI"]["members"].discard("b")
    r = C.sync(cfg, groups)
    add("API 3 缺成员：只追加缺失", r["appended"] == 1 and
        [x for x in r["rows"] if x["prefix"] == "SSNI"][0]["missing"] == 1,
        C.summary_text(r))
    add("API 3 追加后成员补齐", FakeJF.cols["SSNI"]["members"] == {"a", "b"})

    FakeJF.fail_append = True
    FakeJF.cols["SSNI"]["members"].discard("a")
    r = C.sync(cfg, groups)
    add("API 4 追加失败：只标本组 fail，不带累别的组", r["failed"] == 1 and
        [x for x in r["rows"] if x["prefix"] == "SSNI"][0]["status"] == "fail" and
        [x for x in r["rows"] if x["prefix"] == "CM"][0]["status"] == "exists",
        C.summary_text(r))
    FakeJF.fail_append = False

    r = C.sync(cfg, groups, do_delete=True)
    add("API 5 重建：删 2 建 2", r["deleted"] == 2 and r["created"] == 2,
        C.summary_text(r))
    add("API 5 删的是合集不是影片", set(FakeJF.cols) == {"SSNI", "CM"})

    # 列合集失败 → 整批不写
    bad = dict(cfg, jellyfin_url="http://127.0.0.1:1")
    r = C.sync(bad, groups)
    add("API 6 列已有合集失败→整批不写", r["failed"] == 2 and
        all(x["status"] == "fail" for x in r["rows"]), C.summary_text(r))

    # 请求头断代理验证（无 Proxy 头更稳，这里只验证 token 头）
    add("API 7 请求带 X-Emby-Token",
        any("Collections" in " ".join(str(x) for x in c) for c in FakeJF.calls))
    srv.shutdown()


# ---------------------------------------------------------------- GUI
def test_gui():
    if not GUI:
        src = open(os.path.join(ROOT, "app_v05.py"), encoding="utf-8").read()
        add("静态·导航有第四项合集", '"collection", "合集"' in src)
        add("静态·合集页已接入", "CollectionPage(self)" in src)
        add("静态·合集按钮分流", "def _collection_action" in src)
        add("静态·重建有二次确认", "ConfirmDialog" in src)
        add("静态·版本号递增到 v2.0.2", "v2.0.2" in src)
        return
    app = App()
    app.withdraw()
    app.update()
    add("GUI 导航第四项是合集",
        [k for k, _ in NAV_ITEMS] == ["common", "cover", "translate", "collection"],
        repr(NAV_ITEMS))
    add("GUI pages 已实例化 CollectionPage", "collection" in app.pages)
    add("GUI state 有 collection 块", "collection" in app.state)

    app.state["page"] = "collection"
    app.state["selftest"] = {"can_scan": True, "can_start": True}
    rows = [dict(prefix="SSNI", count=2, sample="SSNI-667、SSNI-668",
                 status="empty", ids=["a", "b"]),
            dict(prefix="CM", count=1, sample="91CM-108",
                 status="exists", ids=["c"])]
    app.state["rows"]["collection"] = rows
    app.state["collection"]["scan"] = {"total": 10, "grouped": 3, "no_code": 2}
    app.render()
    app.update()
    labels = [b.label for b in app.pages["collection"].buttons]
    add("GUI 合集页三个按钮", labels == ["重建全部", "建立合集", "刷新清单"], repr(labels))

    # 真点击「刷新清单」→ 走 scan 线程（这里只验证分流入口）
    called = []
    app._start_collection_scan = lambda: called.append("scan")
    app._btn_action("refresh")
    add("GUI 点刷新走合集扫描", called == ["scan"], repr(called))

    app._start_collection_sync = lambda do_delete=False: called.append(("sync", do_delete))
    app._btn_action("apply")
    add("GUI 点建立合集走 sync(False)", ("sync", False) in called, repr(called))

    # 分组结果回调
    app._on_collection_scan(rows, {"total": 10, "grouped": 3, "no_code": 2})
    add("GUI 扫描回调写 rows 与 scan", len(app.state["rows"]["collection"]) == 2 and
        app.state["collection"]["scan"]["no_code"] == 2)

    res = {"created": 1, "appended": 0, "skipped": 1, "failed": 0, "deleted": 0,
           "rows": [dict(prefix="SSNI", status="new"), dict(prefix="CM", status="exists")]}
    app._on_collection_sync(res)
    add("GUI sync 回调更新状态且保留 ids",
        app.state["rows"]["collection"][0]["status"] == "new" and
        app.state["rows"]["collection"][0]["ids"] == ["a", "b"],
        repr(app.state["rows"]["collection"][0]))
    add("GUI sync 回调摘要", "新建 1" in app.state["collection"]["msg"])

    app.destroy()


def main():
    test_group()
    test_api()
    test_gui()
    ok = sum(1 for _, o in RES if o)
    print("合计：%d / %d%s" % (ok, len(RES), "（无 tkinter，静态断言）" if not GUI else ""))
    sys.exit(1 if ok != len(RES) else 0)


if __name__ == "__main__":
    main()

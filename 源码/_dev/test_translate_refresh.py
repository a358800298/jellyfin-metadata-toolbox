# -*- coding: utf-8 -*-
"""翻译页「刷新翻译清单」：真点击 + 只更新 translate rows 不碰封面清单。"""
import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"

try:
    from app_v05 import App                     # noqa: E402
    GUI = True
except ImportError:
    App = None
    GUI = False

RES = []


def add(name, ok, extra=""):
    RES.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((" · " + extra) if extra else ""))


def main():
    if not GUI:
        app_src = open(os.path.join(ROOT, "app_v05.py"), encoding="utf-8").read()
        tr_src = open(os.path.join(ROOT, "pages", "translate.py"), encoding="utf-8").read()
        add("静态·翻译页有独立刷新按钮", '"refresh_translate"' in tr_src)
        add("静态·刷新只请求 translate 清单", '_start_scan(only="translate")' in app_src)
        add("静态·扫描回调支持 only 参数", "def _on_scan(self, res, only=None)" in app_src)
        add("静态·封面清单更新被 only 保护", "if only != \"translate\":" in app_src)
        add("静态·日志区分刷新与全量", "翻译清单刷新" in app_src)
        print("合计：%d / %d（无 tkinter，走静态断言）" % (
            sum(1 for _, ok in RES if ok), len(RES)))
        sys.exit(1 if any(not ok for _, ok in RES) else 0)

    app = App()
    app.withdraw()
    app.update()
    app.state["page"] = "translate"
    app.state["selftest"] = {"can_scan": True}
    app.state["rows"]["translate"] = []
    app.state["rows"]["cover"] = [dict(no="COVER-SENTINEL", id="sentinel",
                                        title_zh=False, cover=False, ov="", gaps=[])]
    app.render()
    app.update()

    labels = [b.label for b in app.pages["translate"].buttons]
    add("翻译页底栏出现「刷新翻译清单」", "刷新翻译清单" in labels, repr(labels))

    got = []
    app._start_scan = lambda only=None: got.append(only)
    app._btn_action("refresh_translate")
    add("点击按钮走独立刷新入口", got == ["translate"], repr(got))

    res = {"ok": True, "msg": "库内 2 部 | 含日文 1 条",
           "rows": [dict(no="ABC-123", id="id-a", title_zh=False, cover=True,
                         ov="kana", gaps=["待翻译"])],
           "cover_rows": [dict(no="ZZZ-999", id="id-z", title_zh=False, cover=False,
                               ov="", gaps=["缺封面"])]}
    app._on_scan(res, only="translate")
    add("独立刷新更新翻译行", [r["no"] for r in app.state["rows"]["translate"]] == ["ABC-123"])
    add("独立刷新不动封面清单",
        [r["no"] for r in app.state["rows"]["cover"]] == ["COVER-SENTINEL"])

    app._on_scan(res)
    add("公共页全量扫描仍更新封面清单",
        [r["no"] for r in app.state["rows"]["cover"]] == ["ZZZ-999"])

    app.destroy()
    print("合计：%d / %d" % (sum(1 for _, ok in RES if ok), len(RES)))
    sys.exit(1 if any(not ok for _, ok in RES) else 0)


if __name__ == "__main__":
    main()

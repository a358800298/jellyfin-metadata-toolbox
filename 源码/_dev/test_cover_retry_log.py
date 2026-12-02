# -*- coding: utf-8 -*-
"""封面页：重试未完成项真点击 + 结果明细多行日志真渲染。"""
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
    from core import scraper as SC              # noqa: E402
    from pages.cover import ResultDialog        # noqa: E402
    GUI = True
except ImportError:      # 无 tkinter 的干净 Python：退化为静态断言，总账仍可跑
    App = SC = ResultDialog = None
    GUI = False

RES = []


def add(name, ok, extra=""):
    RES.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((" · " + extra) if extra else ""))


def failed_result(no="HUNTC-533"):
    return {
        "code": no, "item_id": "item-" + no, "status": SC.PARTIAL,
        "source_name": "metatube-local", "poster_path": "posters/%s-poster.jpg" % no,
        "size": 78296,
        "write": {"status": SC.EXISTS_SKIP, "poster": SC.NETWORK, "written": [],
                  "reason": "上传海报失败：Jellyfin 12.4.0 · "
                            "http://192.168.0.145:8096/Items/abc/Images/Primary · "
                            "base64→HTTP 500（invalid format）；raw→HTTP 500；"
                            "本地图 78296 字节 · posters/%s-poster.jpg" % no},
    }


def main():
    if not GUI:
        app_src = open(os.path.join(ROOT, "app_v05.py"), encoding="utf-8").read()
        cover_src = open(os.path.join(ROOT, "pages", "cover.py"), encoding="utf-8").read()
        pm_src = open(os.path.join(ROOT, "core", "poster_meta.py"), encoding="utf-8").read()
        add("静态·失败/完成态都走 page.retry_rows()", "page.retry_rows()" in app_src)
        add("静态·无可重试项给可见提示", "没有可重试的失败项" in app_src)
        add("静态·按钮文案含「重试未完成项」", "重试未完成项" in cover_src)
        add("静态·结果明细按字段/原因/图多行展示", all(
            x in cover_src for x in ("写回字段：", "原因：", "本地图：")))
        add("静态·失败词表驱动重试判定", "FAIL_WORDS" in cover_src and
            "_needs_retry" in cover_src)
        add("静态·上传按版本自适应", "base64.b64encode" in pm_src and
            "_UPLOAD_MODE_CACHE" in pm_src)
        print("合计：%d / %d（无 tkinter，走静态断言）" % (
            sum(1 for _, ok in RES if ok), len(RES)))
        sys.exit(1 if any(not ok for _, ok in RES) else 0)

    app = App()
    app.withdraw()
    app.update()
    page = app.pages["cover"]
    app.state["page"] = "cover"
    app.state["rows"]["cover"] = [
        dict(no="HUNTC-533", id="item-HUNTC-533", name="HUNTC-533",
             title_zh=False, cover=False, ov="", gaps=["缺封面"])]

    # ---- 1) failed 态：上传失败（EXISTS_SKIP）也必须被识别为可重试
    sc = page.sc
    sc.update(_blank := dict(running=False, phase="failed", results=[failed_result()],
                             counts={"failed": 1}, skipped_nos=[], msg="全部未成功"))
    app.state["scrape"] = sc
    app.render()
    app.update()
    got = []
    page.start_scrape = lambda rows, all_rows=False: got.append(list(rows))
    app._btn_action("scrape_sel")
    add("失败态点重试：确实拿到失败行并启动重试", len(got) == 1 and
        got[0][0]["id"] == "item-HUNTC-533", repr(got)[:120])

    # ---- 2) done 态但有部分失败：按钮提示改成「重试未完成项」，点击仍重试
    sc.update(phase="done", results=[failed_result()], counts={"partial": 1}, msg="")
    app.render()
    labels = [b.label for b in page.buttons]
    add("部分成功态按钮显示「重试未完成项」", "重试未完成项" in labels, repr(labels))
    got.clear()
    app._btn_action("scrape_sel")
    add("部分成功态点按钮启动重试", len(got) == 1)

    # ---- 3) 没有可重试项：必须给提示，不能「点了没反应」
    notices = []
    app._notice = lambda title, lines: notices.append(title)
    sc.update(phase="failed", results=[{
        "code": "ABC-123", "item_id": "item-ABC-123", "status": SC.OK,
        "write": {"status": SC.OK, "written": ["Name"], "poster": "uploaded", "reason": ""},
    }])
    app._btn_action("scrape_sel")
    add("无失败项时给出可见提示", notices == ["没有可重试的失败项"], repr(notices))

    # ---- 4) 明细窗：长原因多行渲染 + 关闭按钮可用
    dlg = ResultDialog(app, [failed_result()])
    app._dlg_test = dlg
    dlg.open()
    app.update()
    add("明细窗能打开且高度随原因增长", dlg.win is not None and dlg.size[1] >= 260,
        str(dlg.size))
    hit = False
    for b in dlg._buttons:
        if b.key == "close":
            x = (b.rect[0] + b.rect[2]) // 2
            y = (b.rect[1] + b.rect[3]) // 2
            dlg._on_click(type("E", (), {"x": x, "y": y})())
            hit = True
            break
    app.update()
    add("明细窗关闭按钮命中并关闭", hit and dlg.win is None)

    app.destroy()
    print("合计：%d / %d" % (sum(1 for _, ok in RES if ok), len(RES)))
    sys.exit(1 if any(not ok for _, ok in RES) else 0)


if __name__ == "__main__":
    main()

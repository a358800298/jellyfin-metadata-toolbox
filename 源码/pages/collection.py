# -*- coding: utf-8 -*-
"""
合集页（第 15 轮新增）
======================
把库内影片按番号字母段分组，在 Jellyfin 建 Collection。只负责画与报命中，
真正的 HTTP 编排在 core/collection.py；执行在 app_v05 的线程里。

状态来源（app.state）：
  state["rows"]["collection"]  [{prefix, count, sample, status, reason, ...}]
  state["collection"]           {phase: idle|scan|apply, result, msg, progress}

红线：删旧合集必须二次确认（app 侧弹窗），本页只发意图不自己删。
"""

import theme as T
from widgets import glass as G
from widgets.glass import Button

STATUS_CN = {
    "ok": ("已建好", T.GREEN_TXT),
    "new": ("本次新建", T.GREEN_TXT),
    "append": ("已补成员", T.GREEN_TXT),
    "exists": ("已齐全", T.TEXT_DIM),
    "empty": ("待建立", T.YELLOW_TXT),
    "fail": ("失败", T.RED_TXT),
}

# 扫描前占位（无 ItemId，点了会提示先扫描）
COLLECTION_ROWS = []


def status_cn(s):
    return STATUS_CN.get(s or "", ("未知", T.TEXT_DIM))


class CollectionPage(object):
    mode = "collection"

    def __init__(self, app):
        self.app = app
        self.buttons = []
        self.hits = []
        self._row_rects = []

    @property
    def rows(self):
        return self.app.state["rows"].get("collection") or []

    def _layout(self, rect):
        x0, y0, x1, y1 = rect
        L = {"rect": rect}
        y = y0 + 52
        L["card"] = (x0, y, x1, y1 - 100)
        L["bbar"] = (x0, y1 - 88, x1, y1)
        return L

    # ------------------------------------------------------------ 静态层
    def paint_base(self, img, rect):
        L = self._layout(rect)
        x0, y0, x1, y1 = rect

        G.text(img, (x0, y0 + 4), "合集 · 按番号字母段分组", T.font(20, True), T.TEXT + (255,))
        G.text(img, (x0, y0 + 30),
               "SSNI-667 → SSNI，91CM-108 → CM；点影片详情页的演员/导演头像进人物页，不在这里建合集",
               T.font(12), T.TEXT_DIM + (255,))

        badge = "待处理 %d" % len(self.rows)
        bf = T.font(12)
        bw = G.text_w(badge, bf) + 24
        G.fill_round(img, (x1 - bw, y0 + 2, x1, y0 + 28), 13,
                     (124, 92, 255, 38), (124, 92, 255, 110), 1)
        G.text(img, (x1 - bw / 2, y0 + 15), badge, bf, T.PRIMARY_HOV + (255,), anchor="mm")

        cx0, cy0, cx1, cy1 = L["card"]
        G.glassify(img, L["card"])
        G.inset_panel(img, (cx0 + 1, cy0 + 1, cx1 - 1, cy0 + T.TABLE_HEAD_H),
                      radius=15, fill=(255, 255, 255, 12), border=None)

        hf = T.font(11)
        hy = cy0 + T.TABLE_HEAD_H // 2
        G.text(img, (cx0 + 20, hy), "前缀", hf, T.TEXT_DIM + (255,), anchor="lm")
        G.text(img, (cx0 + 130, hy), "影片数", hf, T.TEXT_DIM + (255,), anchor="lm")
        G.text(img, (cx0 + 215, hy), "示例番号", hf, T.TEXT_DIM + (255,), anchor="lm")
        G.text(img, (cx1 - 20, hy), "状态", hf, T.TEXT_DIM + (255,), anchor="rm")

        f_no = T.mono(12)
        f_b = T.font(12)
        self._row_rects = []
        for i, r in enumerate(self.rows):
            ry0 = cy0 + T.TABLE_HEAD_H + i * T.ROW_H
            ry1 = ry0 + T.ROW_H
            if ry1 > cy1 - 4:
                break
            self._row_rects.append((cx0 + 8, ry0, cx1 - 8, ry1))
            if i % 2 == 1:
                G.fill_round(img, (cx0 + 8, ry0, cx1 - 8, ry1), 8, (255, 255, 255, 6), None, 0)
            cy = (ry0 + ry1) // 2
            G.text(img, (cx0 + 20, cy), str(r.get("prefix") or ""), f_no, T.TEXT + (255,), anchor="lm")
            G.text(img, (cx0 + 130, cy), str(r.get("count") or 0), f_b, T.TEXT_DIM + (255,), anchor="lm")
            G.text(img, (cx0 + 215, cy), G.ellipsis(str(r.get("sample") or ""), f_b, cx1 - cx0 - 340),
                   f_b, T.TEXT_DIM + (255,), anchor="lm")
            label, col = status_cn(r.get("status"))
            G.text(img, (cx1 - 20, cy), label, f_b, col + (255,), anchor="rm")
            G.fill_round(img, (cx0 + 12, ry1 - 1, cx1 - 12, ry1), 0, (255, 255, 255, 12), None, 0)

        # 卡内说明
        st = self.app.state.get("collection") or {}
        scan = st.get("scan") or {}
        if scan:
            msg = ("库内 %d 部 · 有番号 %d · 已分组 %d · 无番号 %d"
                   % (scan.get("total", 0), scan.get("total", 0) - scan.get("no_code", 0),
                      scan.get("grouped", 0), scan.get("no_code", 0)))
        else:
            msg = "点「刷新清单」拉库分组；只有 1 部的组默认不建（避免碎片）"
        G.text(img, (cx0 + 20, cy1 - 20), msg, T.font(10), T.TEXT_FAINT + (255,))

        G.glassify(img, L["bbar"])

    # ------------------------------------------------------------ 动态层
    def paint_dynamic(self, img, rect, hover):
        L = self._layout(rect)
        st = self.app.state
        cs = st.get("collection") or {}
        job = cs.get("phase") or "idle"
        busy = bool(job in ("scan", "apply"))
        self.buttons = []
        self.hits = []

        bx0, by0, bx1, by1 = L["bbar"]
        by = by0 + 24
        bh = T.BTN_H

        # 结果行（有结果时显示摘要 + 首错）
        res = cs.get("result") or {}
        if res and not busy:
            from core import collection as C
            line = C.summary_text(res)
            first_err = ""
            for r in res.get("rows") or []:
                if r.get("status") == "fail" and r.get("reason"):
                    first_err = "%s：%s" % (r.get("prefix"), r["reason"])
                    break
            G.text(img, (bx0 + 18, by0 + 14), line, T.font(11), T.TEXT_DIM + (255,), anchor="lm")
            if first_err:
                G.text(img, (bx0 + 18, by0 + 30), G.ellipsis(first_err, T.font(10), bx1 - bx0 - 340),
                       T.font(10), T.RED_TXT + (255,), anchor="lm")
        elif cs.get("msg"):
            G.text(img, (bx0 + 18, by0 + 20), G.ellipsis(cs["msg"], T.font(11), bx1 - bx0 - 340),
                   T.font(11), T.YELLOW_TXT + (255,), anchor="lm")
        else:
            G.text(img, (bx0 + 18, by0 + 20),
                   "合集只存在 Jellyfin 数据库，不落磁盘；重建库会丢失，需重新生成",
                   T.font(11), T.TEXT_DIM + (255,), anchor="lm")

        # 三个按钮：刷新 / 建合集 / 重建全部（危险，二次确认）
        bx = bx1 - 16
        for key, label, kind, en in (
                ("rebuild", "重建全部", G.KIND_GHOST, not busy and bool(self.rows)),
                ("apply", "建立合集", G.KIND_PRIMARY, not busy and bool(self.rows)),
                ("refresh", "刷新清单", G.KIND_GHOST, not busy)):
            w = G.text_w(label, T.font(12)) + 26
            b = Button(key, label, (bx - w, by, bx, by + bh), kind, en)
            b.draw(img, hover == ("btn", key))
            self.buttons.append(b)
            bx -= w + 10

    def cursor_at(self, x, y):
        for b in self.buttons:
            if b.hit(x, y):
                return ("btn", b.key)
        return None

# -*- coding: utf-8 -*-
"""
公共页（第 9 轮 · 段 1–4 接线）
================================
三张流程卡（环境自检 / 增量扫描 / 启动后端）+ 扫描摘要卡 + 最近运行 + 维护入口。

第 9 轮起不再是视觉态：所有文案与按钮状态都从 app.state 读真实结果，
本页只负责“画”和“报命中”，不自己跑线程、不写盘（执行在 app_v05 里）。

状态来源（app.state）：
  state["common"]["selfcheck"]  idle / running / ok / warn / fail
  state["common"]["scan"]       idle / running / ok / fail
  state["common"]["backend"]    idle / starting / ok / fail
  state["selftest"]             {summary, summary_cn, items, can_start, ts}
  state["scan"]                 {total, kana, done, todo, new, empty_overview, msg, ts}
  state["log"]                  [(hh:mm:ss, 正文)]，最多 3 行
"""

import theme as T
from widgets import glass as G
from widgets.glass import Button

STEPS = [
    dict(key="selfcheck", icon="shield", title="环境自检", step="步骤 1",
         desc="查后端 / 手机 / 代理 / 依赖"),
    dict(key="scan", icon="scan", title="增量扫描", step="步骤 1.5",
         desc="按当前内容判定日文标题/简介，列出待翻清单"),
    dict(key="backend", icon="rocket", title="启动后端", step="步骤 2",
         desc="释放内置 metatube-server 并拉起 8080"),
]

LOG_FALLBACK = [("--:--:--", "还没有日志；跑一次自检或扫描就会写进来")]

STATE_STYLE = {
    "ok": (T.COLOR_GREEN, "通过"),
    "warn": (T.COLOR_YELLOW, "部分就绪"),
    "fail": (T.COLOR_RED, "失败"),
    "running": (T.COLOR_YELLOW, "进行中"),
    "starting": (T.COLOR_YELLOW, "启动中"),
    "idle": (T.COLOR_GRAY, "未跑"),
}

# 自检单项 state → (中文, 颜色)。detail 是"为什么"，state 只是"通没通"。
ITEM_CN = {
    "ok": ("通过", T.COLOR_GREEN),
    "warn": ("部分就绪", T.COLOR_YELLOW),
    "off": ("未就绪", T.COLOR_RED),
    "idle": ("未使用", T.COLOR_GRAY),
}


def _wrap_text(s, max_w, font):
    """按像素宽度折行（中文逐字，和 NoteDialog 同一套算法）。"""
    out, cur = [], ""
    for ch in (s or ""):
        if G.text_w(cur + ch, font) > max_w and cur:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out or [""]


def detail_rows(res, max_w, font):
    """把四项 items 摊成弹窗行：(名称, 状态文案, 颜色, [detail 折行])。

    ignored 的项（当前模式不用的代理/模型）统一压成灰字，避免用户以为出错了。
    """
    rows = []
    for i in (res or {}).get("items") or []:
        state = i.get("state") or "off"
        cn, col = ITEM_CN.get(state, ("未知", T.COLOR_GRAY))
        if i.get("ignored"):
            cn, col = "当前模式不使用", T.COLOR_GRAY
        elif i.get("block") and state != "ok":
            cn += " · 阻断"
        rows.append((i.get("label") or i.get("key") or "?",
                     cn, col, _wrap_text(i.get("detail") or "（没有详情）", max_w, font)))
    return rows


def detail_hit_rows(res, max_w, font):
    """弹窗总高：96（头）+ 每行 + 78（脚注+按钮）。"""
    h = 96
    for _n, _s, _c, lines in detail_rows(res, max_w, font):
        h += 22 + len(lines) * 18 + 12
    return h + 78


def detail_link(res):
    """自检卡右上角链接的 (文案, 颜色)；没跑过返回 None。"""
    if not res:
        return None
    s = res.get("summary")
    if s == "ready":
        return ("明细 →", T.TEXT_FAINT)
    if s == "partial":
        return ("看原因 →", T.COLOR_YELLOW)
    return ("看原因 →", T.COLOR_RED)


def selftest_log_text(res):
    """自检日志正文：四项状态 + 未通过项的真实原因。

    改前只记 `后端=off 模型=off`，日志里也看不到为什么 —— 这次把 detail 一起带上。
    """
    res = res or {}
    items = res.get("items") or []
    head = "、".join("%s=%s" % (i.get("label") or i.get("key"), i.get("state"))
                    for i in items)
    bad = [i for i in items if i.get("state") != "ok" and not i.get("ignored")]
    tail = ""
    if bad:
        tail = " ｜ 原因：" + "；".join(
            "%s %s" % (i.get("label") or i.get("key"), i.get("detail") or "") for i in bad)
    return "自检 %s：%s%s" % (res.get("summary_cn") or "未知", head or "（无结果）", tail)


# ---------------------------------------------------------------- 图标

def _icon(img, box, kind, color):
    x0, y0, x1, y1 = box
    G.fill_round(img, box, 10, (124, 92, 255, 30), (124, 92, 255, 92), 1)
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s = (x1 - x0) * 0.30
    if kind == "shield":
        d.line([cx, cy - s, cx + s * 0.8, cy - s * 0.55, cx + s * 0.8, cy + s * 0.15,
                cx, cy + s, cx - s * 0.8, cy + s * 0.15, cx - s * 0.8, cy - s * 0.55,
                cx, cy - s], fill=color, width=2, joint="curve")
    elif kind == "scan":
        d.ellipse([cx - s, cy - s, cx + s * 0.5, cy + s * 0.5], outline=color, width=2)
        d.line([cx + s * 0.35, cy + s * 0.4, cx + s, cy + s], fill=color, width=2)
    else:
        d.rounded_rectangle([cx - s, cy - s, cx + s, cy + s], radius=3,
                            outline=color, width=2)
        d.polygon([(cx - s * 0.28, cy - s * 0.45), (cx - s * 0.28, cy + s * 0.45),
                   (cx + s * 0.5, cy)], fill=color)


class CommonPage(object):
    def __init__(self, app):
        self.app = app
        self.buttons = []
        self.hits = []

    # ------------------------------------------------------------ 布局
    def _layout(self, rect):
        x0, y0, x1, y1 = rect
        gap = 16
        cw = (x1 - x0 - gap * 2) // 3
        head, card_h, summ_h, log_h, hint_h = 52, 200, 150, 132, 64
        blocks = head + card_h + summ_h + log_h + hint_h
        vgap = max(16, (y1 - y0 - blocks) / 4.0)
        cards = []
        for i in range(3):
            cx0 = x0 + i * (cw + gap)
            cards.append((cx0, y0 + head, cx0 + cw, y0 + head + card_h))
        sy0 = y0 + head + card_h + vgap
        summ = (x0, sy0, x1, sy0 + summ_h)
        ly0 = sy0 + summ_h + vgap
        logp = (x0, ly0, x1, ly0 + log_h)
        hint = (x0, y1 - hint_h, x1, y1)
        return {"cards": cards, "summ": summ, "log": logp, "hint": hint}

    # ------------------------------------------------------------ 数据口径
    def _st(self, key):
        return (getattr(self.app, "state", {}).get("common") or {}).get(key, "idle")

    def _selftest(self):
        return getattr(self.app, "state", {}).get("selftest") or {}

    def _scan(self):
        return getattr(self.app, "state", {}).get("scan") or {}

    def _meta(self, key):
        """每张卡的第三行：真实结果摘要。"""
        if key == "selfcheck":
            st = self._st("selfcheck")
            res = self._selftest()
            if st == "running":
                return "正在探测四项…"
            if not res:
                return "还没跑过 · 点右侧「开始自检」"
            ok_n = sum(1 for i in res.get("items", [])
                       if i.get("state") == "ok" and not i.get("ignored"))
            bad_n = len([k for k in res.get("failed", [])])
            ts = res.get("ts") or "--:--"
            return "上次 %s · %d 项通过 / %d 项未通过" % (ts, ok_n, bad_n)
        if key == "scan":
            st = self._st("scan")
            res = self._scan()
            if st == "running":
                return (res.get("progress") or "正在拉库…")
            if not res:
                return "还没扫过 · 先自检再扫描"
            return "上次 %s · 库内 %s 部 / 待翻 %s 条" % (
                res.get("ts") or "--:--", res.get("total", 0), res.get("todo", 0))
        # backend
        st = self._st("backend")
        lamps = (getattr(self.app, "lamp", None) or {}).get("backend", ["off"])[0]
        if st == "starting":
            return "正在释放并拉起，最多等 6s…"
        if lamps == "ok":
            pid = (getattr(self.app, "state", {}).get("backend") or {}).get("pid") or 0
            own = (getattr(self.app, "state", {}).get("backend") or {}).get("own")
            who = "本工具拉起" if own else "已存在，复用中"
            return ("PID %s · %s" % (pid, who)) if pid else "8080 已监听"
        return "未运行 · 右侧按钮会释放并启动 metatube-server"

    def _btn_spec(self, key):
        """(文案, 是否可用)。禁用态照块三：点击后置禁用，就绪或失败再恢复。"""
        st = self._st(key)
        if key == "selfcheck":
            if st == "running":
                return ("自检中…", False)
            return ("重新自检" if self._selftest() else "开始自检", True)
        if key == "scan":
            if st == "running":
                return ("扫描中…", False)
            can = bool(self._selftest().get("can_scan"))
            if not can:
                return ("需先自检", False)
            return ("重新扫描" if self._scan() else "开始扫描", True)
        # backend
        if st == "starting":
            return ("启动中…", False)
        lamps = (getattr(self.app, "lamp", None) or {}).get("backend", ["off"])[0]
        if lamps == "ok":
            return ("停止后端", True)
        return ("启动后端", True)

    # ------------------------------------------------------------ 静态层
    def paint_base(self, img, rect):
        L = self._layout(rect)
        x0, y0, x1, y1 = rect

        G.text(img, (x0, y0 + 4), "公共 · 先自检、再扫描、再起后端", T.font(20, True), T.TEXT + (255,))
        G.text(img, (x0, y0 + 30), "三件事有先后，从左到右点；扫描完成后徽标会告诉你还有多少待办。",
               T.font(12), T.TEXT_DIM + (255,))

        # 右上角：自检汇总 chip（三态）
        res = self._selftest()
        if res:
            summary = res.get("summary") or ""
            col, txt = {"ready": (T.COLOR_GREEN, "全部就绪"),
                        "partial": (T.COLOR_YELLOW, "部分就绪"),
                        "unavailable": (T.COLOR_RED, "不可用")}.get(
                            summary, (T.COLOR_GRAY, "未就绪"))
            chip = "自检 · " + txt
            cw = G.text_w(chip, T.font(10)) + 20
            G.fill_round(img, (x1 - cw, y0 + 4, x1, y0 + 28), 12,
                         col + (26,), col + (90,), 1)
            G.text(img, (x1 - cw / 2, y0 + 16), chip, T.font(10), col + (255,), anchor="mm")

        # ---- 三张流程卡
        for i, s in enumerate(STEPS):
            box = L["cards"][i]
            G.glassify(img, box)
            bx0, by0, bx1, by1 = box
            _icon(img, (bx0 + 18, by0 + 18, bx0 + 62, by0 + 62), s["icon"], T.PRIMARY_HOV + (255,))
            G.text(img, (bx0 + 76, by0 + 26), s["title"], T.font(15, True), T.TEXT + (255,))
            G.text(img, (bx0 + 76, by0 + 48), s["step"], T.font(11), T.TEXT_FAINT + (255,))
            G.text(img, (bx0 + 18, by0 + 84), s["desc"], T.font(12), T.TEXT_DIM + (255,))
            G.text(img, (bx0 + 18, by0 + 110), G.ellipsis(self._meta(s["key"]), T.font(10),
                                                        bx1 - bx0 - 36),
                   T.font(10), T.TEXT_FAINT + (255,))
            G.fill_round(img, (bx0 + 18, by1 - 66, bx1 - 18, by1 - 65), 0,
                         (255, 255, 255, 14), None, 0)

        # ---- 摘要卡
        sx0, sy0, sx1, sy1 = L["summ"]
        G.glassify(img, L["summ"])
        G.text(img, (sx0 + 20, sy0 + 20), "扫描摘要", T.font(14, True), T.TEXT + (255,))
        G.text(img, (sx0 + 92, sy0 + 22), "本次增量扫描结果（库内 → 待办）", T.font(11),
               T.TEXT_FAINT + (255,))
        G.text(img, (sx1 - 20, sy0 + 22), "查看完整清单 →", T.font(12), T.PRIMARY_HOV + (255,), anchor="ra")
        self.hits_link = (sx1 - 140, sy0 + 8, sx1 - 20, sy0 + 38)

        # 段 9：B/C 与侧栏徽标同源（行数），翻完一条两边一起减；
        # A/D 来自真实扫描（新增 = 对比快照，空简介 = Overview 为空）
        rows = getattr(self.app, "state", {}).get("rows") or {}
        sc = self._scan()
        summary = [("本次新增", str(sc.get("new", 0)), "A"),
                   ("待补封面", str(len(rows.get("cover") or [])), "B"),
                   ("待翻译", str(len(rows.get("translate") or [])), "C"),
                   ("空简介", str(sc.get("empty_overview", 0)), "D")]
        colw = (sx1 - sx0 - 40) // 4
        for i, (name, num, cls) in enumerate(summary):
            cx = sx0 + 20 + i * colw
            G.text(img, (cx, sy0 + 58), name, T.font(12), T.TEXT_DIM + (255,))
            G.text(img, (cx, sy0 + 80), num, T.font(30, True),
                   (T.TEXT if num not in ("0", "") else T.TEXT_FAINT) + (255,))
            G.text(img, (cx + G.text_w(num, T.font(30, True)) + 8, sy0 + 96), cls,
                   T.font(11), T.TEXT_FAINT + (255,))
            if i:
                G.fill_round(img, (cx - 18, sy0 + 52, cx - 17, sy0 + 120), 0,
                             (255, 255, 255, 18), None, 0)

        # ---- 最近运行
        lx0, ly0, lx1, ly1 = L["log"]
        G.glassify(img, L["log"])
        G.text(img, (lx0 + 20, ly0 + 18), "最近运行", T.font(14, True), T.TEXT + (255,))
        G.text(img, (lx0 + 92, ly0 + 20), r"logs\app_YYYYMMDD.log · 最后 3 行", T.font(10),
               T.TEXT_FAINT + (255,))
        G.text(img, (lx1 - 20, ly0 + 20), "保存日志 →", T.font(11), T.PRIMARY_HOV + (255,), anchor="ra")
        self.hit_log = (lx1 - 120, ly0 + 8, lx1 - 20, ly0 + 34)
        log_lines = getattr(self.app, "state", {}).get("log") or LOG_FALLBACK
        for i, (ts, line) in enumerate(log_lines[:3]):
            yy = ly0 + 54 + i * 24
            G.text(img, (lx0 + 20, yy), ts or "--:--:--", T.mono(10), T.TEXT_FAINT + (255,))
            G.text(img, (lx0 + 76, yy), G.ellipsis(line, T.font(11), lx1 - lx0 - 96),
                   T.font(11), T.TEXT_DIM + (255,))

        # ---- 底部指引条
        G.glassify(img, L["hint"], radius=12, blur=18)
        hx0, hy0, hx1, hy1 = L["hint"]
        G.text(img, (hx0 + 18, (hy0 + hy1) // 2), "下一步：", T.font(12), T.TEXT_DIM + (255,), anchor="lm")
        n_cover = len(rows.get("cover") or [])
        n_tr = len(rows.get("translate") or [])
        G.text(img, (hx0 + 72, (hy0 + hy1) // 2), "去「封面」补 %d 部缺图" % n_cover, T.font(12),
               T.PRIMARY_HOV + (255,), anchor="lm")
        G.text(img, (hx0 + 240, (hy0 + hy1) // 2), "或去「翻译」翻 %d 条简介" % n_tr, T.font(12),
               T.PRIMARY_HOV + (255,), anchor="lm")
        hy = (hy0 + hy1) // 2
        self.hit_cover = (hx0 + 68, hy - 12, hx0 + 68 + 140, hy + 12)
        self.hit_translate = (hx0 + 236, hy - 12, hx0 + 236 + 160, hy + 12)
        return L

    # ------------------------------------------------------------ 动态层
    def paint_dynamic(self, img, rect, hover):
        L = self._layout(rect)
        self.buttons = []
        self.hits = []
        if getattr(self, "hits_link", None):
            self.hits.append((self.hits_link, ("common", "list")))
        if getattr(self, "hit_log", None):
            self.hits.append((self.hit_log, ("tool", "log")))
        if getattr(self, "hit_cover", None):
            self.hits.append((self.hit_cover, ("nav", "cover")))
            self.hits.append((self.hit_translate, ("nav", "translate")))

        for i, s in enumerate(STEPS):
            bx0, by0, bx1, by1 = L["cards"][i]
            key = s["key"]
            st = self._st(key)

            # 灯：backend 以四灯探测为准；其余按本块真实态
            if key == "backend":
                bst = (getattr(self.app, "lamp", None) or {}).get("backend", ["off"])[0]
                if st == "starting":
                    lamp_col, txt = T.COLOR_YELLOW, "启动中…"
                elif bst == "ok":
                    lamp_col, txt = T.COLOR_GREEN, "8080 已监听"
                elif st == "fail":
                    lamp_col, txt = T.COLOR_RED, "未就绪"
                else:
                    lamp_col, txt = T.COLOR_GRAY, "未启动"
            else:
                lamp_col, txt = STATE_STYLE.get(st, STATE_STYLE["idle"])
                if key == "selfcheck" and st == "ok":
                    txt = "已通过"
                elif key == "scan" and st == "ok":
                    txt = "已完成 · %s" % (self._scan().get("ts") or "")
            G.lamp(img, bx0 + 24, by1 - 42, lamp_col)
            G.text(img, (bx0 + 38, by1 - 42), txt, T.font(12), T.TEXT_DIM + (255,), anchor="lm")

            label, enabled = self._btn_spec(key)
            bw = max(96, G.text_w(label, T.font(12)) + 34)
            btn = Button(key, label, (bx1 - 18 - bw, by1 - 60, bx1 - 18, by1 - 26),
                         G.KIND_GHOST, enabled)
            btn.draw(img, hover == ("btn", key))
            self.buttons.append(btn)

            # 第 13 轮补：自检算出的 detail 原来没人显示，用户只看得到「N 项未通过」。
            # 卡右上角给个入口，失败时红字「看原因 →」，通过时灰字「明细 →」。
            if key == "selfcheck":
                link = detail_link(self._selftest())
                if link:
                    txt, col = link
                    lx = bx1 - 18
                    G.text(img, (lx, by0 + 30), txt, T.font(11), col + (255,), anchor="ra")
                    lw = G.text_w(txt, T.font(11))
                    self.hits.append(((lx - lw - 8, by0 + 14, lx + 2, by0 + 46),
                                      ("common", "selftest_detail")))
        return L

    def open_selftest_detail(self):
        """打开四项明细弹窗（原因看 detail）。没有结果就不弹。"""
        res = self._selftest()
        if not res:
            return
        dlg = SelfTestDialog(self.app, res)
        try:
            self.app._selftest_dialog = dlg      # 防止弹窗对象被回收
        except Exception:
            pass
        dlg.open()

    # ------------------------------------------------------------ 命中
    def cursor_at(self, x, y):
        for b in self.buttons:
            if b.hit(x, y):
                return ("btn", b.key)
        for box, key in self.hits:
            if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                return key
        return None


# ---------------------------------------------------------------- 自检明细弹窗

class SelfTestDialog(G.GlassModal):
    """自检四项明细：每项的真实原因（core.selftest 的 detail 字段）。

    第 13 轮补的背景：自检失败时卡片只显示「2 项通过 / 3 项未通过」，
    detail 算出来了却没有出口，用户只能去日志里翻——而日志当时也只记了 state。
    这个弹窗就是那个出口，顺带标明哪几项是「阻断」（不解决无法开始）。
    """

    W = 660
    WRAP = W - 76

    def __init__(self, root, res):
        self.res = res or {}
        self.rows = detail_rows(self.res, self.WRAP, T.font(11))
        h = max(detail_hit_rows(self.res, self.WRAP, T.font(11)), 380)
        G.GlassModal.__init__(self, root, (self.W, h), render=self._draw,
                              dim=0.45, on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        items = self.res.get("items") or []
        ok_n = sum(1 for i in items if i.get("state") == "ok" and not i.get("ignored"))
        bad_n = len(self.res.get("failed") or [])
        G.text(img, (28, 24), "环境自检 · 四项明细", T.font(15, True), T.TEXT + (255,))
        G.text(img, (28, 50), "本次 %s · %d 项通过 / %d 项未通过"
               % (self.res.get("ts") or "--:--", ok_n, bad_n),
               T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 76, w - 1, 77), 0, (255, 255, 255, 20), None, 0)

        y = 94
        if not self.rows:
            msg = "自检没跑出结果"
            err = self.res.get("error")
            if err:
                msg += "：%s" % err
            for ln in _wrap_text(msg, self.WRAP, T.font(12)):
                G.text(img, (28, y), ln, T.font(12), T.COLOR_RED + (255,))
                y += 20
        for name, stag, col, lines in self.rows:
            G.fill_round(img, (30, y + 3, 38, y + 11), 4, col + (255,), None, 0)
            G.text(img, (48, y + 7), name, T.font(12, True), T.TEXT + (255,), anchor="lm")
            G.text(img, (116, y + 7), stag, T.font(11), col + (255,), anchor="lm")
            yy = y + 24
            for ln in lines:
                G.text(img, (48, yy), ln, T.font(11), T.TEXT_DIM + (255,))
                yy += 18
            y = yy + 12

        hint = ("红=阻断项，不解决无法开始（后端 / 依赖）；"
                "黄=可降级（手机、代理）；灰=当前模式不使用。")
        hy = h - 78
        for ln in _wrap_text(hint, w - 56, T.font(11)):
            G.text(img, (28, hy), ln, T.font(11), T.TEXT_FAINT + (255,))
            hy += 18

        by = h - 26 - T.BTN_H
        b = Button("close", "关闭", (w - 28 - 88, by, w - 28, by + T.BTN_H),
                   G.KIND_PRIMARY, True)
        b.draw(img, m._hover == ("btn", "close"))
        self.add_button(b)

    def _act(self, key):
        if key == "close":
            self.close()

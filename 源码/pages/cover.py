# -*- coding: utf-8 -*-
"""
封面页（第 11 轮 · 段 3/5 接线后）
==================================
从「视觉桩」接成真逻辑：按番号抓海报 + 元数据 → 落盘 → 写回 Jellyfin。

分工（别越界）：
  · core/scraper.py      抓外网（走系统代理）、0 字节/头签名守卫、.part 原子落盘
  · core/poster_meta.py  写本地 Jellyfin（断代理）、已有主图默认不覆盖
  · 本页                  只做编排与交互：按钮语义、五段进度、候选选择、结果汇总

三条红线在界面的落点：
  1) 命中多条候选 → 弹窗让用户选；不选就跳过该条，绝不替用户挑（ChoiceDialog）。
  2) 同名海报 / 已有主图 → 计入「已跳过」，要覆盖必须走「替换选中项」二次确认。
  3) 失败只标本条态（status + 原因），不 raise、不连坐其他条目；抓削/写回都在独立线程。

清单来源：接第 9 轮 state["rows"]，每行带 ItemId + 番号 —— 写回靠 ItemId 精确命中，
不退化为「按番号模糊找一条」。
"""

import os
import threading

import theme as T
from core import backend as BE
from core import poster_meta as PM
from core import scraper as SC
from pages.translate import (COL_W_CHECK, COL_W_COVER, COL_W_GAP, COL_W_NO, COL_W_OV,
                             LibraryPage)
from paths import POSTERS_DIR
from widgets import glass as G
from widgets.glass import Button

# 初始行（扫描前占位，无 ItemId —— 点了会提示先扫描，不会假装能写回）
COVER_ROWS = [
    dict(no="ABC-123", title_zh=True,  cover=False, ov="zh",   gaps=["缺封面"]),
    dict(no="DEF-456", title_zh=False, cover=False, ov="kana", gaps=["缺封面", "待翻译"]),
    dict(no="GHI-789", title_zh=True,  cover=False, ov="zh",   gaps=["缺封面"]),
]

STAGES_CN = ("解析", "元数据", "海报", "写回", "完成")
SC_TO_STAGE = {"parse": 0, "meta": 1, "poster": 2, "save": 2, "done": 3}

STATUS_CN = {
    SC.OK: "成功", SC.PARTIAL: "部分", SC.MULTI: "待选择",
    SC.NOT_FOUND: "未找到", SC.NETWORK: "网络失败",
    SC.CANCELLED: "已取消", SC.ZERO_BYTES: "图片损坏",
    SC.EXISTS_SKIP: "已跳过",
}

# 3.md 的原因码 → 人话
REASON_CN = {
    SC.NOT_FOUND: "各源均未找到，可手动",
    SC.NETWORK: "网络失败，可重试或手动",
    SC.ZERO_BYTES: "图片损坏已删除，重试",
    SC.CANCELLED: "已取消",
}

FAIL_WORDS = ("失败", "HTTP ", "异常", "错误", "拒绝", "未写", "无响应", "超时")


def _wrap_text(s, font, max_w):
    """按像素宽度折行（中文按字断，英文尽量按词断），用于明细窗多行原因。"""
    s = str(s or "")
    if not s:
        return [""]
    out, line = [], ""
    for ch in s:
        trial = line + ch
        if line and G.text_w(trial, font) > max_w:
            out.append(line)
            line = ch.lstrip() if ch.isspace() else ch
        else:
            line = trial
    if line:
        out.append(line)
    return out


def _write_reason(r):
    """一条刮削结果里最值得给用户看的原因（写回原因优先）。"""
    w = r.get("write") or {}
    for key in ("reason",):
        v = str(w.get(key) or "").strip()
        if v:
            return v
    v = str(r.get("reason") or "").strip()
    if v:
        return v
    return REASON_CN.get(r.get("status") or "", "")


def _needs_retry(r):
    """是否还需重试：成功/纯跳过不算；部分成功但写回报错也算。"""
    w = r.get("write") or {}
    stt = str(w.get("status") or r.get("status") or "")
    reason = _write_reason(r)
    if any(word in reason for word in FAIL_WORDS):
        return True
    if stt in (SC.NETWORK, SC.NOT_FOUND, SC.ZERO_BYTES, SC.PARTIAL):
        return True
    if stt == SC.EXISTS_SKIP and str(w.get("poster") or "") == SC.NETWORK:
        return True
    return stt not in (SC.OK, SC.EXISTS_SKIP, SC.MULTI, SC.CANCELLED, "")


def _blank_scrape():
    return {
        "running": False, "phase": "", "cancelled": False,
        "stage": 0, "stage_pct": 0.0, "marquee": 0.0,
        "done": 0, "total": 0, "cur_no": "", "msg": "", "note": "",
        "results": [], "counts": {}, "skipped_nos": [],
        "write_done": 0, "write_total": 0,
    }


class CoverPage(LibraryPage):
    mode = "cover"

    def __init__(self, app):
        LibraryPage.__init__(self, app)
        self._anim_id = None

    # ------------------------------------------------------------ 状态
    @property
    def sc(self):
        st = self.app.state
        if "scrape" not in st:
            st["scrape"] = _blank_scrape()
        return st["scrape"]

    def _sources(self):
        return SC.load_sources()

    def _ensure_anim(self):
        """写回阶段的跑马灯：70ms 一帧，只在 writing 时转。"""
        if self._anim_id is not None:
            return

        def tick():
            sc = self.sc
            if sc.get("phase") != "writing":
                self._anim_id = None
                return
            sc["marquee"] = (float(sc.get("marquee") or 0.0) + 0.22) % 6.28318
            self._anim_id = self.app.after(70, tick)
            self.app.render()

        self._anim_id = self.app.after(70, tick)

    # ------------------------------------------------------------ 布局
    def paint_base(self, img, rect):
        return LibraryPage.paint_base(self, img, rect)

    # ------------------------------------------------------------ 动态层
    def paint_dynamic(self, img, rect, hover):
        """表格 + 勾选沿用基类画法，底部栏换成刮削专用的五段进度。"""
        L = self._layout(rect)
        st = self.app.state
        sel = st["selected"]["cover"]
        self.buttons = []
        self.hits = []
        self._check_rects = []

        # ---- 表头三态复选框（同基类口径）
        tx0, ty0, tx1, ty1 = L["table"]
        n_all = len(self.rows)
        hcy = ty0 + T.TABLE_HEAD_H // 2
        hbox = (tx0 + 26, hcy - 8, tx0 + 42, hcy + 8)
        self._check_rects.append((hbox, "__all__"))
        G.checkbox(img, hbox, n_all > 0 and len(sel) == n_all,
                   hover == ("chk", "__all__"), half=(0 < len(sel) < n_all))

        # ---- 行勾选 + 选中高亮
        for i, r in enumerate(self.rows):
            ry0 = ty0 + T.TABLE_HEAD_H + i * T.ROW_H
            cx = tx0 + 26
            cy = (ry0 + ry0 + T.ROW_H) // 2
            box = (cx - 8, cy - 8, cx + 8, cy + 8)
            self._check_rects.append((box, r["no"]))
            G.checkbox(img, box, r["no"] in sel, hover == ("chk", r["no"]))
            if r["no"] in sel:
                G.fill_round(img, (tx0 + 8, ry0, tx1 - 8, ry0 + T.ROW_H), 8,
                             (255, 255, 255, 15), None, 0)
                G.fill_round(img, (tx0 + 8, ry0 + 6, tx0 + 10, ry0 + T.ROW_H - 6), 1,
                             (124, 92, 255, 255), None, 0)

        # ---- 底部栏
        bx0, by0, bx1, by1 = L["bbar"]
        sc = self.sc
        running = bool(sc.get("running"))
        phase = sc.get("phase") or ""

        # 细进度条：五段等分，当前段按真实百分比/跑马灯。
        # 空闲态不画 —— 五个灰段贴在表格底边会被误看成表格边框。
        if running or phase in ("writing", "done", "failed"):
            self._paint_stage_bar(img, (bx0 + 18, by0 + 8, bx1 - 18, by0 + 13), sc)

        f = T.font(12)
        if running or phase in ("writing", "done", "failed"):
            head = self._head_text(sc)
            col = T.RED_TXT if phase == "failed" else T.TEXT
            G.text(img, (bx0 + 18, by0 + 30), head, T.font(12, True), col + (255,), anchor="lm")
            cx = bx0 + 18 + G.text_w(head, T.font(12, True)) + 12
            cnt = "" if phase == "failed" else self._counts_text(sc)   # 失败态 msg 已含计数
            if cnt:
                G.text(img, (cx, by0 + 30), cnt, T.font(11),
                       T.TEXT_FAINT + (255,), anchor="lm")
                cx += G.text_w(cnt, T.font(11)) + 12
            # 首条错误直接摆在底部，不用点开明细才知道「部分」是哪儿部分
            first_bad = next((_write_reason(r) for r in (sc.get("results") or [])
                              if _needs_retry(r) and _write_reason(r)), "")
            if first_bad:
                room = (bx1 - 18) - cx - 96
                if room > 90:
                    tip = "首错：" + G.ellipsis(first_bad, T.font(11), room)
                    G.text(img, (cx, by0 + 30), tip, T.font(11),
                           T.RED_TXT + (255,), anchor="lm")
                    cx += G.text_w(tip, T.font(11)) + 12
            if sc.get("note"):
                G.text(img, (cx, by0 + 30), sc["note"], T.font(11),
                       T.YELLOW_TXT + (255,), anchor="lm")
                cx += G.text_w(sc["note"], T.font(11)) + 12
            if phase in ("done", "failed") and sc.get("skipped_nos"):
                nx = cx
                pre = "已跳过 %d 条 · " % len(sc["skipped_nos"])
                G.text(img, (nx, by0 + 30), pre, T.font(11), T.TEXT_DIM + (255,), anchor="lm")
                lx = nx + G.text_w(pre, T.font(11))
                G.text(img, (lx, by0 + 30), "替换选中项", T.font(11),
                       T.PRIMARY_HOV + (255,), anchor="lm")
                self.hits.append(((lx - 2, by0 + 18, lx + 92, by0 + 42),
                                  ("link", "replace_img")))
        else:
            n = self.n_sel()
            head = "已勾选 %d / 待补 %d" % (n, self.todo)
            G.text(img, (bx0 + 18, by0 + 30), head, f, T.TEXT_DIM + (255,), anchor="lm")
            cx = bx0 + 18 + G.text_w(head, f)
            src = SC.probe_sources(self._sources())
            if src["configured"] <= 0:
                hx = cx + 16
                G.dash(img, hx - 10, by0 + 30, (255, 193, 7, 120), half=4)
                G.text(img, (hx, by0 + 30), "未配置刮削源：assets/scraper_sources.json 待填",
                       T.font(11), T.YELLOW_TXT + (255,), anchor="lm")
            elif n == 0:
                hx = cx + 16
                G.dash(img, hx - 10, by0 + 30, (255, 255, 255, 60), half=4)
                pre = "请先勾选要补封面的条目 · "
                G.text(img, (hx, by0 + 30), pre, T.font(11), T.TEXT_FAINT + (255,), anchor="lm")
                lx = hx + G.text_w(pre, T.font(11))
                G.text(img, (lx, by0 + 30), "点此勾选第一条", T.font(11),
                       T.PRIMARY_HOV + (255,), anchor="lm")
                self.hits.append(((lx - 2, by0 + 18, lx + 100, by0 + 42), ("link", "first")))

        # ---- 按钮（五态）
        bh = T.BTN_H
        ybtn = by1 - 14 - bh
        right = bx1 - 18
        n = self.n_sel()
        idle = not running and phase not in ("scraping", "writing")
        if phase == "scraping":
            specs = [("preview", "预览清单", G.KIND_GHOST, False, 96),
                     ("scrape_all", "全量补全", G.KIND_SECONDARY, False, 108),
                     ("scrape_sel", "取消刮削", G.KIND_PRIMARY, True, 120)]
        elif phase == "writing":
            specs = [("preview", "预览清单", G.KIND_GHOST, False, 96),
                     ("scrape_all", "全量补全", G.KIND_SECONDARY, False, 108),
                     ("scrape_sel", "写回中…", G.KIND_PRIMARY, False, 120)]
        elif phase in ("done", "failed"):
            retry = self.retry_rows()
            label = ("重试未完成项" if retry else
                     ("重试失败项" if phase == "failed" else "完成"))
            specs = [("preview", "预览清单", G.KIND_GHOST, True, 96),
                     ("scrape_all", "重新全量", G.KIND_SECONDARY, True, 108),
                     ("scrape_sel", label, G.KIND_PRIMARY, True, 130)]
        else:
            specs = [("preview", "预览清单", G.KIND_GHOST, idle, 96),
                     ("scrape_sel", "刮削已勾选", G.KIND_PRIMARY, idle and n >= 1, 120),
                     ("scrape_all", "全量补全", G.KIND_SECONDARY, idle, 108)]
        for key, label, kind, en, w in reversed(specs):
            btn = Button(key, label, (right - w, ybtn, right, ybtn + bh), kind, en)
            btn.draw(img, hover == ("btn", key))
            self.buttons.append(btn)
            right -= w + 10

        # ---- 链接：紧贴按钮行左侧（按钮占着底栏右侧，链接画在文字行会被压住）
        # 「手动上传」无条件绘制 —— 5.md：任何失败态都要留一条不锁死用户的路。
        lx = right - 6
        ly = ybtn + bh // 2
        G.text(img, (lx, ly), "手动上传", T.font(11), T.PRIMARY_HOV + (255,), anchor="rm")
        self.hits.append(((lx - 62, ly - 12, lx + 2, ly + 12), ("link", "manual")))
        if phase in ("done", "failed"):
            lx -= 62 + 16
            G.text(img, (lx, ly), "查看明细", T.font(11), T.PRIMARY_HOV + (255,),
                   anchor="rm")
            self.hits.append(((lx - 76, ly - 12, lx + 2, ly + 12),
                              ("link", "result_detail")))
        if phase == "writing":
            self._ensure_anim()
        return L

    # ------------------------------------------------------------ 五段进度
    def _paint_stage_bar(self, img, box, sc):
        """把进度条切成 5 段：已过全亮、当前段按真实百分比、未到压暗。

        元数据/海报用回调里的真实 done/total；写回阶段没有百分比，用跑马灯
        （一个来回滑动的亮块），不造假进度（承第 10 轮同款）。
        """
        x0, y0, x1, y1 = box
        gap = 6
        seg_w = max(8, int((x1 - x0 - gap * 4) / 5.0))
        cur = int(sc.get("stage") or 0)
        pct = float(sc.get("stage_pct") or 0.0)
        ph = sc.get("phase") or ""
        if ph == "done":
            cur, pct = 4, 1.0
        for i in range(5):
            sx = x0 + i * (seg_w + gap)
            G.fill_round(img, (sx, y0, sx + seg_w, y1), 2,
                         (255, 255, 255, 18), None, 0)
            if i < cur or (ph == "done"):
                w = seg_w
            elif i == cur and (sc.get("running") or ph == "writing"):
                if i == 3:                       # 写回：跑马灯
                    w = int(seg_w * 0.45)
                    off = int((seg_w - w) * (0.5 + 0.5 * __import__("math").sin(
                        float(sc.get("marquee") or 0.0))))
                else:
                    w = int(seg_w * max(0.04, min(1.0, pct)))
            elif i == cur and ph in ("done", "failed"):
                w = seg_w
            else:
                w = 0
            if w > 1:
                col = T.RED_TXT if ph == "failed" else T.PRIMARY_HOV
                G.fill_round(img, (sx, y0, sx + w, y1), 2, col + (235,), None, 0)

    def _head_text(self, sc):
        ph = sc.get("phase") or ""
        stage = int(sc.get("stage") or 0)
        name = STAGES_CN[min(stage, 4)]
        if ph == "writing":
            return "写回中 %d/%d" % (int(sc.get("write_done") or 0),
                                    int(sc.get("write_total") or 0))
        if ph == "done":
            return "刮削完成 %d/%d" % (int(sc.get("done") or 0), int(sc.get("total") or 0))
        if ph == "failed":
            return sc.get("msg") or "刮削失败"
        cur = sc.get("cur_no") or ""
        return "刮削中 %d/%d · %s" % (int(sc.get("done") or 0),
                                     int(sc.get("total") or 0), cur or name)

    def _counts_text(self, sc):
        c = sc.get("counts") or {}
        if not c:
            return ""
        parts = []
        for k, label in (("ok", "成功"), ("partial", "部分"), ("notfound", "未找到"),
                         ("failed", "失败"), ("skip", "已跳过")):
            if c.get(k):
                parts.append("%s %d" % (label, c[k]))
        return " · ".join(parts)

    # ------------------------------------------------------------ 执行入口
    def start_scrape(self, rows, all_rows=False):
        sc = self.sc
        if sc.get("running"):
            return
        rows = [dict(r) for r in (rows or [])]
        if not rows:
            return
        no_id = [r for r in rows if not (r.get("id") or r.get("item_id"))]
        if no_id:
            self.app._notice("这些行还没有 ItemId", [
                "共 %d 行没有 Jellyfin ItemId（可能是扫描前的占位行）。" % len(no_id),
                "请先去「公共」页点「开始扫描」，封面页清单会换成真实条目。",
                "不会按番号模糊找一条来写 —— 那会写错片子。"])
            return
        sc.update(_blank_scrape())
        sc.update(running=True, phase="scraping", total=len(rows), stage=0)
        self.app.state["busy"] = True
        self.app.state["scrape"] = sc
        self.app.render()
        threading.Thread(target=self._worker, args=(rows,), daemon=True,
                         name="scrape").start()

    def retry_rows(self):
        """本轮结果里「还没真正成功」的行，用来给「重试失败项」精确重跑。"""
        out, seen = [], set()
        source = {r.get("no"): r for r in (self.rows or [])}
        for r in (self.sc.get("results") or []):
            if not _needs_retry(r):
                continue
            code = r.get("code") or ""
            iid = r.get("item_id") or ""
            if not iid or code in seen:
                continue
            seen.add(code)
            row = dict(source.get(code) or {})
            row.update(no=code, id=iid, item_id=iid)
            out.append(row)
        return out

    def cancel_scrape(self):
        self.sc["cancelled"] = True
        self.sc["msg"] = "正在取消…"
        self.app.render()

    # ------------------------------------------------ 后端
    def _ensure_backend(self, src):
        """源清单里有本机地址时，先确认后端在监听。返回 "" 或人话原因。

        老版本就是靠这个后端刮削的（D:\\metatube\\START-METATUBE.cmd），
        产品里同一份二进制在 backend/，core.backend.start 会先探再起、已起就复用。
        """
        metas = SC.active_meta_sources(src)
        local = [s for s in metas if "127.0.0.1" in str(s.get("base_url") or "")
                 or "localhost" in str(s.get("base_url") or "")]
        if not local:
            return ""
        try:
            cfg = getattr(self.app, "settings", {}) or {}
            if BE.is_ready(cfg):
                return ""
            mode = self.app._mode() if hasattr(self.app, "_mode") else None
            r = BE.start(cfg, mode=mode, timeout_ready=True)
            if r.get("ok"):
                return ""
            return str(r.get("msg") or "后端未就绪")
        except Exception as e:
            return "%s：%s" % (type(e).__name__, e)

    def _note_backend(self, msg):
        """有备用源时不中断，但把「主源没起来」如实写在进度行上。"""
        self.sc["note"] = "本机后端未就绪，已降级备用源"
        self.app.render()

    def _worker(self, rows):
        src = self._sources()

        # 主源是本机内置后端（127.0.0.1:8080）：它没在监听就整批 NETWORK，
        # 所以先按老版本同样的方式把它拉起来（已就绪则直接复用，不重复启）。
        err = self._ensure_backend(src)
        if err and len(SC.active_meta_sources(src)) <= 1:
            self.app.after(0, lambda: self._after_scrape(
                [], "刮削源需要本机后端在运行：%s" % err))
            return
        if err:
            self.app.after(0, lambda: self._note_backend(err))

        def on_item(n, total, r):
            self.app.after(0, lambda: self._on_item(n, total, r))

        try:
            res = SC.scrape_batch(rows, sources=src, progress_cb=on_item,
                                  cancel_flag=lambda: self.sc.get("cancelled"))
        except Exception as e:                     # 兜底：绝不把异常扔到 UI
            self.app.after(0, lambda: self._after_scrape([], "刮削线程异常：%s" % e))
            return
        self.app.after(0, lambda: self._after_scrape(res, ""))

    def _on_item(self, n, total, r):
        sc = self.sc
        sc["done"] = int(n)
        sc["total"] = int(total)
        sc["cur_no"] = r.get("code") or ""
        sc["stage"] = SC_TO_STAGE.get(r.get("stage") or "", 2)
        sc["stage_pct"] = 1.0
        sc["results"].append(r)
        self.app.render()

    def _after_scrape(self, res, err):
        sc = self.sc
        if err:
            sc.update(running=False, phase="failed", msg=err)
            self.app.state["busy"] = False
            self.app.render()
            return
        multi = [r for r in res if r.get("status") == SC.MULTI]
        if multi and not sc.get("cancelled"):
            # 不擅自挑：先让用户选，选完再继续（一次处理一条）
            self._ask_multi(multi, res, 0)
            return
        self._start_write(res)

    # ------------------------------------------------------------ 多候选
    def _ask_multi(self, multi, res, idx):
        if idx >= len(multi):
            self._start_write(res)
            return
        r = multi[idx]
        dlg = ChoiceDialog(self.app, r.get("code") or "", r.get("candidates") or [],
                           self._on_choice, context=(multi, res, idx))
        dlg.open()

    def _on_choice(self, pick, context):
        multi, res, idx = context
        r = multi[idx]
        code = r.get("code") or ""
        if pick is None:
            # 跳过这条：保留 MULTI 状态在结果里，写明「用户未选」
            r["reason"] = (r.get("reason") or "") + "（用户跳过）"
            self._ask_multi(multi, res, idx + 1)
            return
        # 用选定候选重跑这一条（只重跑它，不动其他）
        try:
            one = SC.scrape_one(r.get("item_id"), code, sources=self._sources(), pick=pick)
        except Exception as e:
            one = SC.new_result(r.get("item_id"), code, SC.NETWORK, reason=str(e))
        for i, x in enumerate(res):
            if x is r:
                res[i] = one
                break
        self._ask_multi(multi, res, idx + 1)

    # ------------------------------------------------------------ 写回
    def _start_write(self, res):
        """抓削完 → 逐条写回。写回阶段切跑马灯（没有真实百分比就不编）。"""
        sc = self.sc
        todo = [r for r in res if r.get("status") in (SC.OK, SC.PARTIAL, SC.EXISTS_SKIP)
                and r.get("item_id")]
        sc.update(running=True, phase="writing", write_total=len(todo), write_done=0,
                  stage=3, marquee=0.0)
        self.app.state["busy"] = True
        self.app.render()
        cfg = dict(self.app.settings)
        threading.Thread(target=self._write_worker, args=(res, todo, cfg),
                         daemon=True, name="scrape-write").start()

    def _write_worker(self, res, todo, cfg):
        done = 0
        for r in todo:
            if self.sc.get("cancelled"):
                break
            try:
                w = PM.write_back(cfg, r.get("item_id"), r.get("meta") or {},
                                  poster_path=r.get("poster_path") or "")
            except Exception as e:
                w = {"ok": False, "status": SC.NETWORK, "reason": "写回异常：%s" % e,
                     "poster": "", "written": []}
            r["write"] = w
            done += 1
            self.app.after(0, lambda d=done: self._on_written(d))
        self.app.after(0, lambda: self._finish_scrape(res))

    def _on_written(self, done):
        self.sc["write_done"] = int(done)
        self.app.render()

    def _finish_scrape(self, res):
        sc = self.sc
        counts = {"ok": 0, "partial": 0, "notfound": 0, "failed": 0, "skip": 0}
        skipped = []
        for r in res:
            stt = r.get("status")
            w = r.get("write") or {}
            final = w.get("status") or stt
            if stt == SC.CANCELLED or final == SC.CANCELLED:
                counts["failed"] += 1
                continue
            if stt == SC.MULTI:
                counts["skip"] += 1
                skipped.append(r.get("code") or "")
            elif final == SC.EXISTS_SKIP or stt == SC.EXISTS_SKIP:
                counts["skip"] += 1
                skipped.append(r.get("code") or "")
            elif final == SC.OK:
                counts["ok"] += 1
            elif final == SC.PARTIAL:
                counts["partial"] += 1
            elif final in (SC.NOT_FOUND,):
                counts["notfound"] += 1
            else:
                counts["failed"] += 1
        sc.update(running=False, write_done=int(sc.get("write_total") or 0),
                  counts=counts, skipped_nos=skipped, results=res,
                  phase="done" if (counts["ok"] or counts["partial"]) else "failed",
                  stage=4)
        if sc["phase"] == "failed":
            sc["msg"] = "全部未成功：%d 未找到 · %d 失败" % (
                counts["notfound"], counts["failed"])
        self.app.state["busy"] = False
        # 成功的条目从待补清单里移除（与翻译页「翻完一条少一条」同款）
        removed = set(r.get("code") for r in res
                      if (r.get("write") or {}).get("status") in (SC.OK, SC.PARTIAL))
        if removed:
            self.app.state["rows"]["cover"] = [
                r for r in self.app.state["rows"]["cover"] if r.get("no") not in removed]
            self.app.state["selected"]["cover"] -= removed
        self.app.render()

    # ------------------------------------------------------------ 替换选中项
    def replace_selected(self):
        """EXISTS_SKIP 的二次确认入口：只覆盖用户明确勾选的条目。"""
        sc = self.sc
        sel = self.app.state["selected"]["cover"]
        targets = [r for r in (sc.get("results") or [])
                   if r.get("code") in sel and r.get("poster_path")]
        if not targets:
            self.app._notice("没有可替换的条目", [
                "「替换选中项」只对本次刮到图、但被判定为「已有主图 / 同名海报」的条目生效。",
                "请先在表格里勾选这几条，再点这里。"])
            return
        ConfirmDialog(self.app, "确认替换 %d 条的封面？" % len(targets),
                      ["会覆盖 Jellyfin 里现有的 Primary 主图，旧图无法恢复。",
                       "只影响你勾选的这 %d 条，其他条目不动。" % len(targets),
                       "字段（标题/简介等）仍按「只补空值」处理，不会覆盖你手改的内容。"],
                      lambda: self._do_replace(targets)).open()

    def _do_replace(self, targets):
        cfg = dict(self.app.settings)
        sc = self.sc
        sc["phase"] = "writing"
        sc["write_total"] = len(targets)
        sc["write_done"] = 0
        sc["running"] = True
        self.app.state["busy"] = True
        self.app.render()

        def work():
            done = 0
            for r in targets:
                w = PM.write_back(cfg, r.get("item_id"), r.get("meta") or {},
                                  poster_path=r.get("poster_path") or "",
                                  allow_poster_overwrite=True)
                r["write"] = w
                done += 1
                self.app.after(0, lambda d=done: self._on_written(d))
            self.app.after(0, lambda: self._finish_scrape(sc.get("results") or []))

        threading.Thread(target=work, daemon=True, name="scrape-replace").start()

    # ------------------------------------------------------------ 手动上传
    def open_manual(self):
        """常驻出口：把本地已抓到的海报路径摆出来，并给出落盘目录。

        不假装能替用户上传 —— Jellyfin 的「上传图片」在网页端，这里只负责让用户
        拿得到文件（路径 + 打开目录）。任何失败态都能进，不把用户锁死（5.md）。
        """
        paths = []
        for r in (self.sc.get("results") or []):
            p = r.get("poster_path") or ""
            if p and os.path.isfile(p):
                paths.append((r.get("code") or os.path.basename(p), p))
        if not paths:                       # 本次没刮过：目录里有什么就列什么
            try:
                for p in sorted(POSTERS_DIR.glob("*-poster.*")):
                    if p.is_file() and p.stat().st_size > 0:
                        paths.append((p.name.split("-poster")[0], str(p)))
            except Exception:
                paths = []
        ManualDialog(self.app, paths).open()

    # ------------------------------------------------------------ 明细
    def open_detail(self):
        sc = self.sc
        res = sc.get("results") or []
        if not res:
            self.app._notice("还没有刮削结果", ["先勾选条目并点「刮削已勾选」。"])
            return
        ResultDialog(self.app, res).open()

    # ------------------------------------------------------------ 命中
    def cursor_at(self, x, y):
        for box, no in self._check_rects:
            if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                return ("chk", no)
        for box, key in self.hits:
            if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                return key
        for b in self.buttons:
            if b.hit(x, y):
                return ("btn", b.key)
        return None


# ---------------------------------------------------------------- 二次确认窗
class ConfirmDialog(G.GlassModal):
    """破坏性操作前的二次确认（替换已有主图用）。"""

    def __init__(self, app, title, lines, on_ok):
        self.title_text = title
        self.lines = list(lines or [])
        self.on_ok = on_ok
        n = max(1, len(self.lines))
        G.GlassModal.__init__(self, app, (600, 140 + n * 24 + 60), render=self._draw,
                              dim=0.45, on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 26), self.title_text, T.font(15, True), T.TEXT + (255,))
        G.fill_round(img, (1, 64, w - 1, 65), 0, (255, 255, 255, 20), None, 0)
        y = 82
        for s in self.lines:
            G.text(img, (28, y), G.ellipsis(s, T.font(12), w - 56), T.font(12),
                   T.TEXT_DIM + (255,))
            y += 24
        bh = T.BTN_H
        by = h - 26 - bh
        for key, label, kind, bx in (
                ("ok", "确认替换", G.KIND_PRIMARY, (w - 28 - 108, w - 28)),
                ("no", "取消", G.KIND_GHOST, (w - 28 - 108 - 10 - 88, w - 28 - 108 - 10))):
            b = Button(key, label, (bx[0], by, bx[1], by + bh), kind, True)
            b.draw(img, m._hover == ("btn", key))
            self.add_button(b)

    def _act(self, key):
        self.close()
        if key == "ok" and self.on_ok:
            self.on_ok()


# ---------------------------------------------------------------- 候选选择窗
class ChoiceDialog(G.GlassModal):
    """命中多条候选：列出来让用户选。不选 = 跳过这条（红线 3）。"""

    def __init__(self, app, code, candidates, on_done, context=None):
        self.app = app
        self.code = code
        self.cands = list(candidates or [])[:6]
        self.on_done = on_done
        self.ctx = context
        self.sel = 0
        self.confirm_all = False
        size = (640, 150 + max(1, len(self.cands)) * 62 + 76)
        G.GlassModal.__init__(self, app, size, render=self._draw, dim=0.45,
                              on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 24), "命中 %d 条候选" % len(self.cands), T.font(15, True),
               T.TEXT + (255,))
        G.text(img, (28, 48), "番号 %s —— 请选一条写入；不选则跳过这条，不会替你挑" % self.code,
               T.font(11), T.TEXT_DIM + (255,))
        y = 82
        for i, c in enumerate(self.cands):
            box = (28, y, w - 28, y + 54)
            on = (i == self.sel)
            G.fill_round(img, box, 10,
                         (124, 92, 255, 34) if on else (255, 255, 255, 10),
                         (124, 92, 255, 120) if on else (255, 255, 255, 26), 1)
            G.radio(img, 44, y + 27, on, m._hover == ("cand", i), True)
            G.text(img, (62, y + 12), G.ellipsis(c.get("title") or "（无标题）",
                                                 T.font(12, True), w - 140),
                   T.font(12, True), T.TEXT + (255,))
            sub = "%s · 来源 %s%s" % (c.get("year") or "年份未知", c.get("source") or "?",
                                     " · 有海报" if c.get("poster_url") else " · 无海报")
            G.text(img, (62, y + 32), sub, T.font(10), T.TEXT_FAINT + (255,))
            m._hit.append((box, ("cand", i)))
            y += 62

        bh = T.BTN_H
        by = h - 26 - bh
        self._mk(img, m, "ok", "用这条" if not self.confirm_all else "确认全部用首选？",
                 (w - 28 - 108, by, w - 28, by + bh), G.KIND_PRIMARY, True)
        self._mk(img, m, "all", "全部用首选", (w - 28 - 108 - 10 - 122, by,
                                          w - 28 - 108 - 10, by + bh),
                 G.KIND_GHOST, True)
        self._mk(img, m, "skip", "跳过这条", (28, by, 28 + 108, by + bh),
                 G.KIND_GHOST, True)

    def _mk(self, img, m, key, label, box, kind, en):
        b = Button(key, label, box, kind, en)
        b.draw(img, m._hover == ("btn", key))
        self.add_button(b)

    def _act(self, key):
        if key in ("cand",) or isinstance(key, tuple):
            if isinstance(key, tuple) and key[0] == "cand":
                self.sel = int(key[1])
                self.confirm_all = False
                self.repaint()
            return
        if key == "ok":
            if self.confirm_all:
                self.close()
                self.on_done(0, self.ctx)
                return
            self.close()
            self.on_done(self.sel, self.ctx)
        elif key == "all":
            if not self.confirm_all:
                self.confirm_all = True      # 二次确认：再点一次才生效
                self.repaint()
                return
            self.close()
            self.on_done(0, self.ctx)
        elif key == "skip":
            self.close()
            self.on_done(None, self.ctx)


# ---------------------------------------------------------------- 手动上传
def open_posters_dir(app):
    """打开海报目录（**只**打开 POSTERS_DIR 这一个固定目录）。

    红线「只写封面+元数据、不执行二进制」：这里 `os.startfile` 的目标恒为
    本工具自己的 posters 目录，绝不打开 results 里给的任意路径 —— 抓来的东西
    只能是图片，不是可执行文件。
    """
    try:
        POSTERS_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(POSTERS_DIR))       # noqa: S606 - 打开文件夹，不执行文件
        return True
    except Exception as e:
        app._notice("打不开海报目录", [
            "路径：%s" % POSTERS_DIR,
            "原因：%s" % e,
            "可以照着上面这行路径，自己到资源管理器里打开。"])
        return False


class ManualDialog(G.GlassModal):
    """手动上传：本地海报在哪、叫什么名字，一次说清。"""

    def __init__(self, app, paths):
        self.app = app
        self.paths = list(paths or [])[:7]
        size = (760, 148 + max(1, len(self.paths)) * 26 + 56)
        G.GlassModal.__init__(self, app, size, render=self._draw, dim=0.45,
                              on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 24), "手动上传（本地海报）", T.font(15, True), T.TEXT + (255,))
        G.text(img, (28, 48), "Jellyfin 网页 → 条目 → ⋯ → 编辑图片 → 上传；"
                              "文件名已按番号命名，直接选就行",
               T.font(11), T.TEXT_DIM + (255,))
        G.fill_round(img, (1, 74, w - 1, 75), 0, (255, 255, 255, 20), None, 0)

        y = 92
        if not self.paths:
            G.text(img, (28, y), "还没有抓到海报：先点「刮削已勾选」，"
                                 "或把图片按「番号-poster.jpg」放进下面的目录",
                   T.font(11), T.YELLOW_TXT + (255,))
            y += 26
        for code, p in self.paths:
            G.text(img, (28, y), G.ellipsis(code or "", T.font(12, True), 110),
                   T.font(12, True), T.TEXT + (255,))
            G.text(img, (148, y), G.ellipsis(p, T.font(10), w - 180),
                   T.font(10), T.TEXT_FAINT + (255,))
            y += 26
        if len(self.paths) >= 7:
            G.text(img, (28, y), "…还有更多，见目录", T.font(10), T.TEXT_FAINT + (255,))
            y += 26

        G.text(img, (28, h - 26 - T.BTN_H + 10),
               G.ellipsis("落盘目录  %s" % POSTERS_DIR, T.font(10), w - 300),
               T.font(10), T.TEXT_DIM + (255,))

        bh = T.BTN_H
        by = h - 26 - bh
        for key, label, kind, bx in (
                ("close", "关闭", G.KIND_PRIMARY, (w - 28 - 88, w - 28)),
                ("open", "打开海报目录", G.KIND_GHOST, (w - 28 - 88 - 10 - 132,
                                                  w - 28 - 88 - 10))):
            b = Button(key, label, (bx[0], by, bx[1], by + bh), kind, True)
            b.draw(img, m._hover == ("btn", key))
            self.add_button(b)

    def _act(self, key):
        if key == "open":
            open_posters_dir(self.app)
            return
        if key == "close":
            self.close()


# ---------------------------------------------------------------- 结果明细窗
class ResultDialog(G.GlassModal):
    """结果明细：每条按「番号 / 状态 / 字段 / 图 / 原因」多行摊开，不再截断成一行。"""

    def __init__(self, app, results):
        self.results = list(results or [])
        shown = min(len(self.results), 6)
        f10, f11 = T.font(10), T.font(11)
        est = 0
        for r in self.results[:shown]:
            est += 22 + 17 + len(_wrap_text(_write_reason(r), f10, 660)) * 15 + 12
        size = (760, max(260, 96 + est + 70))
        G.GlassModal.__init__(self, app, size, render=self._draw, dim=0.45,
                              on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 22), "刮削结果（%d 条）" % len(self.results), T.font(15, True),
               T.TEXT + (255,))
        G.text(img, (28, 46), "状态按「写回结果」判定；部分成功也会列出具体失败原因。",
               T.font(10), T.TEXT_FAINT + (255,))
        y = 68
        f10, f11 = T.font(10), T.font(11)
        for r in self.results[:6]:
            wr = r.get("write") or {}
            stt = wr.get("status") or r.get("status") or ""
            col = T.GREEN_TXT if stt == SC.OK else (
                T.YELLOW_TXT if stt in (SC.PARTIAL, SC.EXISTS_SKIP) else T.RED_TXT)
            G.text(img, (28, y), G.ellipsis(r.get("code") or "", f11, 150),
                   f11, T.TEXT + (255,))
            G.text(img, (186, y), STATUS_CN.get(stt, stt), f10, col + (255,))
            src = r.get("source_name") or "—"
            G.text(img, (270, y), "来源：" + G.ellipsis(src, f10, w - 300),
                   f10, T.TEXT_FAINT + (255,))
            y += 20

            fields = "、".join(wr.get("written") or []) or "—"
            G.text(img, (40, y), "写回字段：%s ｜ 海报：%s" % (
                G.ellipsis(fields, f10, 220), wr.get("poster") or "—"),
                f10, T.TEXT_DIM + (255,))
            y += 17

            reason = _write_reason(r)
            for i, line in enumerate(_wrap_text(reason, f10, w - 92)):
                G.text(img, (40, y), ("原因：" if i == 0 else "      ") + line,
                       f10, (T.RED_TXT if _needs_retry(r) else T.TEXT_FAINT) + (255,))
                y += 15
            pp = r.get("poster_path") or ""
            if pp:
                G.text(img, (40, y), "本地图：%s（%s 字节）" % (
                    G.ellipsis(pp, f10, w - 210), r.get("size") or "—"),
                    f10, T.TEXT_FAINT + (255,))
                y += 15
            y += 6
            G.ImageDraw.Draw(img).line((28, y, w - 28, y), fill=(255, 255, 255, 22))
            y += 10

        if len(self.results) > 6:
            G.text(img, (28, y), "…另有 %d 条未展示" % (len(self.results) - 6),
                   f10, T.TEXT_FAINT + (255,))
            y += 20
        bad = [r for r in self.results if _needs_retry(r)]
        if bad:
            G.text(img, (28, y + 2),
                   "以上「需重试」项可回列表点「重试未完成项」；图已抓到时也可点「手动上传」。",
                   f10, T.YELLOW_TXT + (255,))
        bh = T.BTN_H
        by = h - 26 - bh
        b = Button("close", "关闭", (w - 28 - 88, by, w - 28, by + bh),
                   G.KIND_PRIMARY, True)
        b.draw(img, m._hover == ("btn", "close"))
        self.add_button(b)

    def _act(self, key):
        if key == "close":
            self.close()

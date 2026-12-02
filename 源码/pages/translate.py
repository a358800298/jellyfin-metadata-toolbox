# -*- coding: utf-8 -*-
"""
翻译页 / 封面页（第 8 轮 · 段 6–9 接线后）
==========================================
两页共用一套明细表与底部操作栏，差异只有三处：
  翻译页：4 引擎单选 + 谷歌黄条 + 试译/翻译按钮
  封面页：无引擎区 + 刮削按钮

第 8 轮起本页有两处真数据：
  · 行数据来自 app.state["rows"]（翻完一条就少一条，徽标与「待翻 M」随之递减）；
  · 预计耗时来自 core.translate.eta_seconds（历史平均，无历史 40 秒/条兜底）。
勾选/引擎仍只改内存状态，真正的执行在 core.translate.TranslateJob。
"""

import theme as T
from core import checkpoint
from core import modes as M
from core import translate as TR
from widgets import glass as G
from widgets.glass import Button

# ---------------------------------------------------------------- 初始行

# 含 1 行 B+C 双缺口、1 行无番号（第 7 轮指令第六节要求）
TRANSLATE_ROWS = [
    dict(no="ABP-123",   title_zh=True,  cover=True,  ov="zh",    gaps=[]),
    dict(no="DVAJ-702",  title_zh=False, cover=True,  ov="kana",  gaps=["待翻译"]),
    dict(no="SSIS-001",  title_zh=True,  cover=False, ov="kana",  gaps=["缺封面", "待翻译"]),
    dict(no="FTHTD-207", title_zh=True,  cover=True,  ov="kana",  gaps=["待翻译"]),
    dict(no="91CM-107",  title_zh=True,  cover=True,  ov="empty", gaps=["空简介", "无番号"]),
    dict(no="MNO-345",   title_zh=True,  cover=True,  ov="kana",  gaps=["待翻译"]),
]

COVER_ROWS = [
    dict(no="ABC-123", title_zh=True,  cover=False, ov="zh",   gaps=["缺封面"]),
    dict(no="DEF-456", title_zh=False, cover=False, ov="kana", gaps=["缺封面", "待翻译"]),
    dict(no="GHI-789", title_zh=True,  cover=False, ov="zh",   gaps=["缺封面"]),
]   # 第 11 轮：封面页已迁到 pages/cover.py，这里保留常量以兼容旧引用

ENGINES = [
    ("phone",  "手机离线", "Qwen2.5-1.5B，内容不出本机"),
    ("pc",     "PC 离线",  "本地 Ollama"),
    ("nas",    "NAS 离线", "局域网 Ollama"),
    ("google", "谷歌机翻", "经代理外发"),
]

OV_TEXT = {"zh": "中文", "kana": "假名", "empty": "空"}

COL_W_CHECK, COL_W_NO, COL_W_COVER, COL_W_OV, COL_W_GAP = 36, 120, 56, 72, 160


def fmt_secs(sec):
    """把秒数说成人话：58 秒 / 12 分钟 / 1 小时 05 分。"""
    if sec < 60:
        return "%d 秒" % sec
    if sec < 3600:
        return "%d 分钟" % int(round(sec / 60.0))
    return "%d 小时 %02d 分" % (sec // 3600, (sec % 3600) // 60)


class LibraryPage(object):
    mode = "translate"

    def __init__(self, app):
        self.app = app
        self.buttons = []
        self.hits = []
        self._row_rects = []
        self._check_rects = []

    # ------------------------------------------------------------ 数据
    @property
    def rows(self):
        return self.app.state["rows"][self.mode]

    @property
    def sel_key(self):
        return "translate" if self.mode == "translate" else "cover"

    @property
    def todo(self):
        return len(self.rows)

    def n_sel(self):
        return len(self.app.state["selected"][self.sel_key])

    def mode_value(self):
        return M.from_engine(self.app.state["engine"])

    def eta_text(self, n):
        """段 9：已完成条数求平均 × 剩余条数；无历史 40 秒/条兜底。"""
        secs, per, has_hist = TR.eta_seconds(self.mode_value(), n)
        return "预计 %s · %d 秒/条%s" % (fmt_secs(secs), per,
                                         "" if has_hist else "（无历史，按默认估）")

    def ckpt_text(self):
        """段 7：显示条数前先校验字节数 > 0，0 字节按「断点损坏」处理。"""
        st = self.app.state["ckpt"].get(self.mode_value()) or {}
        if not st:
            return "", None
        if st.get("remote"):
            return st.get("reason") or "断点在手机上", None
        if st.get("broken"):
            return st.get("reason") or "断点损坏", T.RED_TXT
        if not st.get("exists"):
            return "断点未创建（0 条）", T.TEXT_FAINT
        return "断点 %d 条" % st.get("count", 0), T.TEXT_FAINT

    # ------------------------------------------------------------ 布局
    def _layout(self, rect):
        x0, y0, x1, y1 = rect
        L = {"rect": rect}
        y = y0 + 52

        if self.mode == "translate":
            # 第 13 轮：标题开关放在引擎卡标题行右侧（不占行高，不压表格）
            h = 184 + (46 if self.app.state["engine"] == "google" else 0)
            L["engine"] = (x0, y, x1, y + h)
            y += h + 14
        else:
            L["engine"] = None

        L["bbar"] = (x0, y1 - 88, x1, y1)
        L["table"] = (x0, y, x1, y1 - 88 - 14)
        return L

    # ------------------------------------------------------------ 静态层
    def paint_base(self, img, rect):
        L = self._layout(rect)
        x0, y0, x1, y1 = rect

        # ---- 页头
        if self.mode == "translate":
            title = "翻译 · 用本地模型翻标题与简介"
            sub = ("标题写成「番号 中文」，原日文留在 OriginalTitle；"
                   "只动 Name / Overview，类型、演员、年份、封面一律不碰。")
            badge = "待翻 %d" % self.todo
        else:
            title = "封面 · 只补缺失的封面与标题"
            sub = "勾选后点「刮削已勾选」，只处理勾中的；失败项留在表里可重试。"
            badge = "待补 %d" % self.todo

        G.text(img, (x0, y0 + 4), title, T.font(20, True), T.TEXT + (255,))
        G.text(img, (x0, y0 + 30), sub, T.font(12), T.TEXT_DIM + (255,))

        bf = T.font(12)
        bw = G.text_w(badge, bf) + 24
        G.fill_round(img, (x1 - bw, y0 + 2, x1, y0 + 28), 13,
                     (124, 92, 255, 38), (124, 92, 255, 110), 1)
        G.text(img, (x1 - bw / 2, y0 + 15), badge, bf, T.PRIMARY_HOV + (255,), anchor="mm")

        # ---- 引擎卡
        if L["engine"]:
            G.glassify(img, L["engine"])
            ex0, ey0, _, _ = L["engine"]
            G.text(img, (ex0 + 18, ey0 + 18), "引擎", T.font(14, True), T.TEXT + (255,))
            G.text(img, (ex0 + 62, ey0 + 20), "选择写入配置；启动恒落手机离线，切谷歌时才确认外发",
                   T.font(11), T.TEXT_FAINT + (255,))

        # ---- 表格卡
        tx0, ty0, tx1, ty1 = L["table"]
        G.glassify(img, L["table"])
        G.inset_panel(img, (tx0 + 1, ty0 + 1, tx1 - 1, ty0 + T.TABLE_HEAD_H), radius=15,
                      fill=(255, 255, 255, 12), border=None)

        hf = T.font(11)
        hy = ty0 + T.TABLE_HEAD_H // 2
        cx = tx0 + 16
        G.text(img, (cx + COL_W_CHECK + 2, hy), "番号", hf, T.TEXT_DIM + (255,), anchor="lm")
        G.text(img, (cx + COL_W_CHECK + COL_W_NO + 2, hy), "标题", hf,
               T.TEXT_DIM + (255,), anchor="lm")
        cvx = tx1 - 16 - COL_W_GAP - COL_W_OV - COL_W_COVER
        G.text(img, (cvx + COL_W_COVER // 2, hy), "封面", hf, T.TEXT_DIM + (255,), anchor="mm")
        G.text(img, (cvx + COL_W_COVER + COL_W_OV // 2, hy), "简介", hf,
               T.TEXT_DIM + (255,), anchor="mm")
        G.text(img, (tx1 - 16 - COL_W_GAP, hy), "缺口", hf, T.TEXT_DIM + (255,), anchor="lm")

        # 斑马纹 + 静态文字
        f_no = T.mono(12)
        f_b = T.font(12)
        for i, r in enumerate(self.rows):
            ry0 = ty0 + T.TABLE_HEAD_H + i * T.ROW_H
            ry1 = ry0 + T.ROW_H
            if i % 2 == 1:
                G.fill_round(img, (tx0 + 8, ry0, tx1 - 8, ry1), 8, (255, 255, 255, 6), None, 0)
            cy = (ry0 + ry1) // 2
            cxx = tx0 + 16 + COL_W_CHECK
            G.text(img, (cxx + 2, cy), r["no"], f_no, T.TEXT + (255,), anchor="lm")

            # 标题：中文对勾 / 原文横杠
            txx = cxx + COL_W_NO + 2
            if r["title_zh"]:
                G.tick(img, txx + 3, cy, T.GREEN_TXT)
                G.text(img, (txx + 16, cy), "中文", f_b, T.GREEN_TXT + (255,), anchor="lm")
            else:
                G.dash(img, txx + 3, cy, (255, 255, 255, 70))
                G.text(img, (txx + 16, cy), "原文", f_b, T.TEXT_DIM + (255,), anchor="lm")

            # 封面：对勾 / 横杠
            if r["cover"]:
                G.tick(img, cvx + COL_W_COVER // 2, cy, T.GREEN_TXT)
            else:
                G.dash(img, cvx + COL_W_COVER // 2, cy, (255, 255, 255, 70))

            ov = r["ov"]
            ovx = cvx + COL_W_COVER + COL_W_OV // 2
            if ov == "zh":
                G.text(img, (ovx, cy), "中文", f_b, T.GREEN_TXT + (255,), anchor="mm")
            elif ov == "kana":
                G.text(img, (ovx, cy), "假名", f_b, T.YELLOW_TXT + (255,), anchor="mm")
            else:
                G.text(img, (ovx, cy), "空", f_b, T.TEXT_FAINT + (255,), anchor="mm")

            gap = "、".join(r["gaps"]) or "无"
            G.text(img, (tx1 - 16 - COL_W_GAP, cy), gap, f_b,
                   (T.TEXT if r["gaps"] else T.TEXT_FAINT) + (255,), anchor="lm")

            G.fill_round(img, (tx0 + 12, ry1 - 1, tx1 - 12, ry1), 0,
                         (255, 255, 255, 12), None, 0)

        # 表尾说明
        G.text(img, (tx0 + 18, ty1 - 18), "共 %d 条 · 勾选只作用于可见行，翻完一条此处随即递减" % self.todo,
               T.font(10), T.TEXT_FAINT + (255,))

        # ---- 底部操作栏
        G.glassify(img, L["bbar"])
        return L

    # ------------------------------------------------------------ 动态层
    def paint_dynamic(self, img, rect, hover):
        L = self._layout(rect)
        st = self.app.state
        sel = st["selected"][self.sel_key]
        self.buttons = []
        self.hits = []
        self._check_rects = []

        # ---- 引擎单选
        if L["engine"]:
            ex0, ey0, ex1, ey1 = L["engine"]
            disabled = st["busy"]
            for i, (key, name, desc) in enumerate(ENGINES):
                cy = ey0 + 50 + i * 29
                rx = ex0 + 24
                G.radio(img, rx, cy, st["engine"] == key, hover == ("eng", key), not disabled)
                on = st["engine"] == key
                G.text(img, (rx + 18, cy), name, T.font(13, on),
                       (T.TEXT if on else T.TEXT_DIM) + (255,), anchor="lm")
                G.text(img, (rx + 18 + G.text_w(name, T.font(13, True)) + 8, cy),
                       "（%s）" % desc, T.font(11), T.TEXT_FAINT + (255,), anchor="lm")
                self.hits.append(((rx - 12, cy - 12, ex1 - 20, cy + 12), ("eng", key)))

            # ---- 第 13 轮：标题翻译开关（引擎卡标题行右侧；关掉即退回只翻简介）
            on_title = bool(st.get("translate_title", True))
            lab = "同时翻译标题"
            w_lab = G.text_w(lab, T.font(12, True))
            rgt = ex1 - 18
            G.text(img, (rgt, ey0 + 26), lab, T.font(12, on_title),
                   (T.TEXT if on_title else T.TEXT_DIM) + (255,), anchor="rm")
            lbox = (rgt - w_lab - 26, ey0 + 18, rgt - w_lab - 10, ey0 + 34)
            G.checkbox(img, lbox, on_title, hover == ("ttl", "on"), not disabled)
            tip = ("保留番号前缀「{番号} {中文}」" if on_title else "只翻简介（老行为）")
            tip_x = lbox[0] - 10 - G.text_w(tip, T.font(11))
            G.text(img, (tip_x, ey0 + 26), tip, T.font(11),
                   T.TEXT_FAINT + (255,), anchor="lm")
            # 插到最前：开关与第一行引擎的命中区有 4px 交叠，优先认开关
            self.hits.insert(0, ((tip_x - 6, ey0 + 8, rgt + 6, ey0 + 42), ("ttl", "on")))

            if st["engine"] == "google":
                by = ey1 - 44
                gate = self.app.proxy_off()
                fill = (244, 67, 54, 26) if gate else (255, 193, 7, 26)
                border = (244, 67, 54, 105) if gate else (255, 193, 7, 105)
                G.fill_round(img, (ex0 + 16, by, ex1 - 16, by + 30), 10, fill, border, 1)
                G.fill_round(img, (ex0 + 16, by + 6, ex0 + 19, by + 24), 2,
                             ((255, 138, 128) if gate else (255, 213, 79)) + (255,), None, 0)
                if gate:
                    txt = "代理未启动（%s）—— 谷歌机翻需要先启动代理，翻译按钮已禁用" % self.app.proxy_text()
                    col = T.RED_TXT
                else:
                    txt = "番号与原文将发送到 Google 服务器，可能被记录或关联"
                    col = T.YELLOW_TXT
                G.text(img, (ex0 + 30, by + 15), txt, T.font(12), col + (255,), anchor="lm")

        # ---- 表头三态复选框
        tx0, ty0, tx1, ty1 = L["table"]
        n_all = len(self.rows)
        hcy = ty0 + T.TABLE_HEAD_H // 2
        hbox = (tx0 + 26, hcy - 8, tx0 + 42, hcy + 8)
        self._check_rects.append((hbox, "__all__"))
        G.checkbox(img, hbox, n_all > 0 and len(sel) == n_all,
                   hover == ("chk", "__all__"), half=(0 < len(sel) < n_all))

        # ---- 勾选 + 选中行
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
        n = self.n_sel()
        f = T.font(12)
        job = st.get("job") or {}
        running = bool(job.get("running"))

        # 第 14 轮：翻译门槛只剩「依赖齐全」。模型不再由自检把关 —— 点按钮时会
        # 按**当前选中的引擎**检测（core/model_check.py），不通过弹修复窗，
        # 而不是把按钮禁用在这里（禁用后用户连原因都看不到）。
        st_self = (self.app.state.get("selftest") or {})
        gate_self = self.mode == "translate" and st_self.get("can_start") is False
        gate_why = self._gate_reason(st_self) if gate_self else ""
        ec = (self.app.state.get("engine_check") or {})
        checking = ec.get("state") in ("checking", "fixing")

        if running:
            # 跑起来时这一行由进度条接管，不再画「已勾选/断点」那行，避免叠字
            self._paint_job(img, L["bbar"], job)
        else:
            todo_name = "待翻" if self.mode == "translate" else "待补"
            head = "已勾选 %d / %s %d" % (n, todo_name, self.todo)
            G.text(img, (bx0 + 18, by0 + 20), head, f, T.TEXT_DIM + (255,), anchor="lm")
            cx = bx0 + 18 + G.text_w(head, f)

            # 断点条数（段 7：0 字节显示「断点损坏」并提示重新导入）
            ck_txt, ck_col = self.ckpt_text()
            if ck_txt:
                sep = "  ·  "
                G.text(img, (cx, by0 + 20), sep, T.font(11), T.TEXT_FAINT + (255,), anchor="lm")
                cx += G.text_w(sep, T.font(11))
                G.text(img, (cx, by0 + 20), ck_txt, T.font(11),
                       (ck_col or T.TEXT_FAINT) + (255,), anchor="lm")
                cx += G.text_w(ck_txt, T.font(11))

            if checking:
                # 第 14 轮：点「开始/试译」后先按引擎检测模型，这一行显示进展
                hx = cx + 22
                G.dash(img, hx - 12, by0 + 20, (124, 92, 255, 160), half=4)
                eng_name = dict((k, n) for k, n, _d in ENGINES).get(
                    st.get("engine") or "", "当前")
                tip = ("正在启动模型服务…" if ec.get("state") == "fixing"
                       else "正在检测 %s 引擎…" % eng_name)
                G.text(img, (hx, by0 + 20), tip, T.font(11),
                       T.PRIMARY_HOV + (255,), anchor="lm")
            elif gate_self:
                # 修订一：门槛没过时，把「为什么不能点」写在同一行，代替 ETA / 勾选提示
                hx = cx + 22
                G.dash(img, hx - 12, by0 + 20, (255, 193, 7, 120), half=4)
                pre = "自检未通过：%s 未就绪 · " % gate_why
                G.text(img, (hx, by0 + 20), pre, T.font(11), T.YELLOW_TXT + (255,), anchor="lm")
                lx = hx + G.text_w(pre, T.font(11))
                G.text(img, (lx, by0 + 20), "去「公共」重新自检", T.font(11),
                       T.PRIMARY_HOV + (255,), anchor="lm")
                self.hits.append(((lx - 2, by0 + 8, lx + 120, by0 + 32), ("nav", "common")))
            elif n == 0:
                hx = cx + 16
                G.dash(img, hx - 10, by0 + 20, (255, 255, 255, 60), half=4)
                pre = "请先勾选要处理的条目 · "
                G.text(img, (hx, by0 + 20), pre, T.font(11), T.TEXT_FAINT + (255,), anchor="lm")
                lx = hx + G.text_w(pre, T.font(11))
                G.text(img, (lx, by0 + 20), "点此勾选第一条", T.font(11), T.PRIMARY_HOV + (255,),
                       anchor="lm")
                self.hits.append(((lx - 2, by0 + 8, lx + 100, by0 + 32), ("link", "first")))
            else:
                G.text(img, (bx1 - 18, by0 + 20), self.eta_text(n), f, T.TEXT_DIM + (255,),
                       anchor="rm")

        # ---- 按钮
        bh = T.BTN_H
        ybtn = by1 - 14 - bh
        right = bx1 - 18
        free = not running
        # 段 8 硬约束：谷歌模式且代理灯非绿 → 翻译类按钮禁用
        gate = self.app.proxy_off() and self.mode == "translate" and \
            st["engine"] == "google"
        can_run = free and not gate and not gate_self
        if self.mode == "translate":
            specs = [
                ("preview", "预览清单", G.KIND_GHOST, can_run, 96),
                ("sample", "试译一条", G.KIND_GHOST, can_run and n >= 1, 96),
                ("refresh_translate", "刷新翻译清单", G.KIND_SECONDARY, can_run, 108),
                ("translate_sel", "翻译已勾选" if not running else "翻译中…",
                 G.KIND_PRIMARY, can_run and n >= 1, 120),
                ("translate_all", "全量翻译", G.KIND_SECONDARY, can_run, 108),
            ]
        else:
            specs = [
                ("preview", "预览清单", G.KIND_GHOST, free, 96),
                ("scrape_sel", "刮削已勾选", G.KIND_PRIMARY, free and n >= 1, 120),
                ("scrape_all", "全量补全", G.KIND_SECONDARY, free, 108),
            ]
        for key, label, kind, en, w in reversed(specs):
            btn = Button(key, label, (right - w, ybtn, right, ybtn + bh), kind, en)
            btn.draw(img, hover == ("btn", key))
            self.buttons.append(btn)
            right -= w + 10

        return L

    def _gate_reason(self, st_self):
        """把 can_start=False 翻成一句人话（只报第一项不合格的）。

        第 14 轮起只可能是「依赖」—— 模型项已移出自检，改由引擎检测负责。
        """
        for i in (st_self.get("items") or []):
            if i.get("key") == "deps" and i.get("state") not in ("ok", "idle"):
                return i.get("label") or i.get("key")
        return "依赖"

    def _paint_job(self, img, box, job):
        """跑起来时底部栏改成进度：i/n + 当前番号 + 细进度条。"""
        bx0, by0, bx1, by1 = box
        done, total = int(job.get("done") or 0), int(job.get("total") or 0)
        cur = job.get("last_no") or ""
        head = "翻译中 %d/%d" % (done, total) if total else "翻译中 …"
        G.text(img, (bx0 + 18, by0 + 20), head, T.font(12, True), T.TEXT + (255,), anchor="lm")
        x = bx0 + 18 + G.text_w(head, T.font(12, True)) + 10
        if cur:
            G.text(img, (x, by0 + 20), cur, T.font(12), T.PRIMARY_HOV + (255,), anchor="lm")
            x += G.text_w(cur, T.font(12)) + 10
        ok, failed = int(job.get("ok") or 0), int(job.get("failed") or 0)
        G.text(img, (x, by0 + 20), "成功 %d · 失败 %d" % (ok, failed), T.font(11),
               T.TEXT_FAINT + (255,), anchor="lm")

        # 进度条贴着底栏上沿
        if total > 0:
            bx = (bx0 + 18, by0 + 6, bx1 - 18, by0 + 9)
            G.fill_round(img, bx, 2, (255, 255, 255, 20), None, 0)
            w = int((bx[2] - bx[0]) * min(1.0, done / float(total)))
            if w > 2:
                G.fill_round(img, (bx[0], bx[1], bx[0] + w, bx[3]), 2,
                             T.PRIMARY + (240,), None, 0)

        last = job.get("last_log") or ""
        if last:
            G.text(img, (bx1 - 18, by0 + 20), G.ellipsis(last, T.font(10), 360), T.font(10),
                   T.TEXT_FAINT + (255,), anchor="rm")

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


class TranslatePage(LibraryPage):
    mode = "translate"


# 第 11 轮：CoverPage 已搬到 pages/cover.py（那边接了 scraper + poster_meta）。
# 这里不再定义，避免两份实现分叉 —— 需要用请 from pages.cover import CoverPage。

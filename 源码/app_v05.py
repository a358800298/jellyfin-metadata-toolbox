# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 v2.0.2
================================================
运行： python app.py（正式入口，第 9 轮 6/6 已切换；直接跑 app_v05.py 等价）
本文件承载全部界面与界面层业务，`app.py` 只做启动期转发（含 --_child 分发）。

第 9 轮已接真的部分（公共页五块）：
  · 块一 环境自检：core.selftest，独立线程，五项分项判定 + 三态汇总；
  · 块二 增量扫描：core.scanner，分页拉库 → 日文判定 → 断点比对 → 行带 ItemId；
  · 块三 启动后端：core.backend，已就绪复用 / 本工具拉起 / 只停自己的 PID；
  · 块四 保存日志：core.logging_util，脱敏 + 原子写 + 0 字节守卫导出；
  · 块五 清理执行：core.cleanup，三档 + 断点白名单保护 + 确认窗。

第 8 轮已接真的部分：
  · 段 2/3 侧栏四灯：core.probe.Prober 起 4 个独立线程，5s 一轮，超时各自兜底。
  · 段 4/5 部署器：PC 分支 detect_arch → 静默安装 → 探活；ARM64 只弹窗，不装；
             NAS 分支真探 /api/tags 判三态，完成页回填 ollama_url / translate_mode。
  · 段 6 部署形态解耦：core.modes 四值表 + 三条硬规则；启动先做 provider→mode 迁移。
  · 段 7 断点：core.checkpoint 0 字节守卫 + 一次性导入（su，10s，条数校验）。
  · 段 8 翻译调度：core.translate 四模式，独立线程，进度回调，每条写断点。
  · 段 9 弹窗与徽标：谷歌外发强制确认、徽标逐条递减、预计耗时按历史平均。
"""

import os
import threading
import time
import tkinter as tk
from tkinter import filedialog

from PIL import Image, ImageDraw, ImageTk

import theme as T
from core import backend as BE
from core import checkpoint
from core import cleanup
from core import installer
from core import logging_util as LOGU
from core import model_check as MC
from core import modes
from core import probe
from core import scanner
from core import selftest
from core import translate as TR
from pages.collection import COLLECTION_ROWS, CollectionPage
from pages.common import CommonPage, selftest_log_text
from pages.cover import COVER_ROWS, CoverPage
from pages.translate import TRANSLATE_ROWS, TranslatePage
from widgets import glass as G
from widgets.consent import GoogleConsent, ImportPrompt
from widgets.deploy_dialog import DeployDialog, NoteDialog
from widgets.engine_fix import EngineFixDialog
from widgets.engine_guide import EngineGuide
from widgets.glass import Button
from widgets.phone_deploy_wizard import PhoneDeployWizard
from widgets.setup_wizard import SetupWizard, needs_setup

TOOLBAR_ITEMS = [
    ("settings", "设置"),
    ("rescan", "重新扫描"),
    ("snapshot", "重置快照"),
    ("trash", "清理数据"),
    ("log", "保存日志"),
]

NAV_ITEMS = [("common", "公共"), ("cover", "封面"), ("translate", "翻译"),
             ("collection", "合集")]

LAMPS = [("backend", "后端"), ("phone", "手机"), ("proxy", "代理"), ("model", "模型")]

LAMP_COLOR = {probe.STATE_OK: T.COLOR_GREEN,
              probe.STATE_WARN: T.COLOR_YELLOW,
              probe.STATE_OFF: None,
              probe.STATE_IDLE: None}

LAMP_STATE_CN = {probe.STATE_OK: "正常", probe.STATE_WARN: "待处理",
                 probe.STATE_OFF: "不可用", probe.STATE_IDLE: "未使用"}


# ---------------------------------------------------------------- 图标

def glyph(img, kind, cx, cy, color):
    d = ImageDraw.Draw(img)
    c = color + (255,)
    if kind == "settings":
        d.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], outline=c, width=1)
        d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=c)
        for dx, dy in ((0, -9), (0, 9), (-9, 0), (9, 0), (-6, -6), (6, 6), (-6, 6), (6, -6)):
            d.line([cx + dx * 0.78, cy + dy * 0.78, cx + dx, cy + dy], fill=c, width=1)
    elif kind == "rescan":
        d.arc([cx - 7, cy - 7, cx + 7, cy + 7], start=40, end=330, fill=c, width=2)
        d.polygon([(cx + 5, cy - 8), (cx + 9, cy - 2), (cx + 2, cy - 3)], fill=c)
    elif kind == "snapshot":
        d.rounded_rectangle([cx - 7, cy - 7, cx + 5, cy + 5], radius=2, outline=c, width=1)
        d.rounded_rectangle([cx - 4, cy - 4, cx + 8, cy + 8], radius=2, outline=c, width=1)
    elif kind == "trash":
        d.line([cx - 6, cy - 4, cx + 6, cy - 4], fill=c, width=1)
        d.line([cx - 2, cy - 7, cx + 2, cy - 7], fill=c, width=1)
        d.polygon([(cx - 5, cy - 3), (cx + 5, cy - 3), (cx + 3, cy + 8), (cx - 3, cy + 8)],
                  outline=c, width=1)
    else:  # log
        d.rounded_rectangle([cx - 6, cy - 7, cx + 6, cy + 7], radius=2, outline=c, width=1)
        for i in (-3, 0, 3):
            d.line([cx - 3, cy + i, cx + 3, cy + i], fill=c, width=1)


# ---------------------------------------------------------------- 主窗口

class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title("Jellyfin 工具箱 v2.0.2")
        self.geometry("%dx%d" % (T.WIN_W, T.WIN_H))
        self.minsize(1200, 760)
        self.configure(bg="#0f1115")

        self.settings = probe.load_settings()

        # 段 6 开工前置：provider → mode 一次性迁移（以 translate_mode 为准）
        mode, migrated, note = modes.migrate_on_start()
        self._migrate = dict(mode=mode, changed=migrated, note=note)
        # 收尾决议（谷歌第三方案）：配置里的 translate_mode=google 由 modes 保留不改，
        # 但落地值恒为 offline-phone —— 启动不进 google、不弹外发确认。
        # 外发确认只在用户手点「切到谷歌」时触发（段 9，见 _set_engine / _ask_google）。
        engine = modes.to_engine(mode)
        self._google_ok = False

        self.state = {
            "page": "common",
            "engine": engine,
            "selected": {"cover": set(), "translate": set()},
            # 第 15 轮：合集页（按番号字母段建 Jellyfin Collection）
            "collection": {"phase": "idle", "result": {}, "msg": "", "scan": {}},
            "common": {"selfcheck": "idle", "scan": "idle", "backend": "idle"},
            # 第 9 轮：五块的真实结果都在这里，页面只读不跑
            "selftest": {},          # {summary, summary_cn, items, can_start, ts}
            "scan": {},              # {total, kana, done, todo, new, empty_overview, ts}
            "backend": {},           # {pid, own, how, msg}
            "log": [],               # [(hh:mm:ss, 正文)]
            "rows": {"translate": [dict(r) for r in TRANSLATE_ROWS],
                     "cover": [dict(r) for r in COVER_ROWS],
                     "collection": [dict(r) for r in COLLECTION_ROWS]},
            "job": {},
            "ckpt": {},
            # 第 14 轮：点「开始翻译」时按引擎检测模型的结果
            # {mode, state: checking|fixing|ok|fail, detail, seconds}
            "engine_check": {},
            "busy": False,
            # 第 13 轮：翻简介时连标题一起翻（关掉退回只翻简介的老行为）
            "translate_title": TR.title_enabled(self.settings),
        }
        self.lamp = {k: [probe.STATE_OFF, "等待探测"] for k, _l in LAMPS}
        # 第 14 轮：模型灯不再轮询（手机模型按需启动、只监听 loopback），
        # 改由「点翻译时的引擎检测」点亮；初始为「未检测」。
        self.lamp["model"] = [probe.STATE_IDLE, "点「开始翻译」时按引擎检测"]
        self.prober = None
        self._hover = None
        self._dim = 0.0          # 弹窗遮罩透明度 0~0.4
        self._dim_target = 0.0
        self._modal_open = False
        self._static = None
        self._static_key = None
        self._photo = None
        self._size = (T.WIN_W, T.WIN_H)

        self.canvas = tk.Canvas(self, width=T.WIN_W, height=T.WIN_H, bd=0,
                                highlightthickness=0, bg="#0f1115")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Button-1>", self._on_click)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Escape>", lambda e: self._close_top())

        self.pages = {"common": CommonPage(self), "cover": CoverPage(self),
                      "translate": TranslatePage(self),
                      "collection": CollectionPage(self)}
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.render()
        self.after(250, self._start_prober)
        self.after(300, self._refresh_ckpt)
        # 第 9 轮块一：启动即自检（独立线程），并把上一轮日志尾巴读出来
        # 第 14 轮：自检前先拉后端（开机流程第 1 步），见 _boot_sequence
        # 第 14 轮批三：首次启动先弹设置向导，用户填完（或跳过）后才进后端→自检
        self.after(300, self._startup_gate)
        self.after(900, self._refresh_log_tail)

    # ------------------------------------------------------------ 探测
    def _mode(self):
        return probe.ENGINE_TO_MODE.get(self.state["engine"], probe.MODE_PHONE)

    def _start_prober(self):
        if self.prober:
            return
        self.prober = probe.Prober(
            get_mode=self._mode,
            dispatch=lambda fn: self.after(0, fn),
            on_state=self._on_lamp,
            cfg=self.settings)
        self.prober.start()

    def _on_lamp(self, key, st, detail):
        """探测线程回调（已切回主线程）：只有变化才重绘。"""
        if self.lamp.get(key) == [st, detail]:
            return
        self.lamp[key] = [st, detail]
        self.render()

    def _on_close(self):
        try:
            job = self.state.get("job") or {}
            if job.get("job"):
                job["job"].cancel()
        except Exception:
            pass
        try:
            if self.prober:
                self.prober.stop()
        except Exception:
            pass
        self.destroy()

    # ------------------------------------------------------------ 段 9 · 外发确认
    def _ask_google(self, prev_engine):
        """只在用户手点「切到谷歌」时调用（收尾决议第 2 条：启动不自动弹）。

        段 9 口径：确认才切（写盘由 _set_engine 负责）→ 本会话不再弹；
        取消则回退到 prev_engine，**不写盘**（配置里的 google 存量保持原样）。
        """
        def choice(ok):
            if ok:
                self._google_ok = True
                self._set_engine("google", force=True)
                return
            self.state["engine"] = prev_engine
            self.render()
        self._consent = GoogleConsent(self, proxy_text=self.proxy_text(),
                                      on_choice=choice)
        self._consent.open()

    # ------------------------------------------------------------ 段 7 · 断点
    def _refresh_ckpt(self):
        try:
            for m in modes.MODES:
                self.state["ckpt"][m] = checkpoint.local_stats(m)
        except Exception:
            pass
        self.render()

    def _maybe_import(self, mode):
        """段 7：切到 offline-pc / offline-nas 时，PC 侧空且手机侧有记录才问。"""
        if modes.ckpt_kind(mode) != modes.CKPT_PC_OFFLINE:
            return
        if (self.state["ckpt"].get(mode) or {}).get("count", 0) > 0:
            return

        def work():
            info = checkpoint.read_phone(self.settings)
            need = checkpoint.need_import(mode, self.settings, phone=info)
            if need:
                self.after(0, lambda: self._ask_import(mode, need))

        threading.Thread(target=work, name="ckpt-probe", daemon=True).start()

    def _ask_import(self, mode, need):
        def choice(yes):
            if not yes:
                self._notice("断点导入", [
                    "已选择不导入。",
                    "PC 侧从空断点开始，已翻过的条目会再翻一遍。"])
                return
            res = checkpoint.import_to_pc(self.settings, mode,
                                          expect_count=need.get("phone_count"))
            self._refresh_ckpt()
            if res.get("ok"):
                self._notice("断点导入", [
                    res["msg"],
                    "offline-pc 与 offline-nas 共用这份断点，切换不会重翻。"])
            else:
                self._notice("导入失败，将重新翻译", [
                    res.get("msg") or "未知原因",
                    "可以稍后重试，或直接让 PC 侧从空断点开始。"])
        self._import_prompt = ImportPrompt(self, need.get("phone_count", 0),
                                           need.get("phone_size", 0), on_choice=choice)
        self._import_prompt.open()

    # ------------------------------------------------------------ 段 8 · 调度
    def _selected_numbers(self, key):
        sel = self.state["selected"][key]
        return [r["no"] for r in self.state["rows"][key] if r["no"] in sel]

    def _all_numbers(self, key):
        return [r["no"] for r in self.state["rows"][key]]

    def _run_translate(self, kind, numbers):
        """numbers=None 表示全量；[] 表示不按番号过滤（预览清单）。

        第 14 轮：正式翻译/试译前先按**当前选中的引擎**检测模型
        （core/model_check）。预览只读 Jellyfin、不用模型，不检测也不该被挡。
        """
        if (self.state.get("job") or {}).get("running"):
            return
        mode = self._mode()
        if kind == TR.KIND_PREVIEW:
            self._launch_translate(kind, numbers, mode)
            return
        self._engine_gate(mode, lambda: self._launch_translate(kind, numbers, mode))

    # ---------- 第 14 轮 · 引擎检测与修复
    def _engine_gate(self, mode, cont):
        """按引擎检测模型；通过就继续，不通过弹修复窗。"""
        if (self.state.get("engine_check") or {}).get("state") in ("checking", "fixing"):
            return
        self.state["engine_check"] = {"mode": mode, "state": "checking"}
        self.state["busy"] = True
        self.render()
        LOGU.write("引擎检测开始：%s" % modes.label(mode), tag="translate")
        t0 = time.time()

        def work():
            res = MC.check(self.settings, mode)
            res["seconds"] = round(time.time() - t0, 1)
            self.after(0, lambda: self._on_engine_check(res, cont))

        threading.Thread(target=work, name="engine-check", daemon=True).start()

    def _on_engine_check(self, res, cont):
        res = dict(res or {})
        self.state["engine_check"] = {
            "mode": res.get("mode"),
            "state": "ok" if res.get("ok") else "fail",
            "detail": res.get("detail") or "",
            "seconds": res.get("seconds") or 0,
        }
        self.state["busy"] = False
        # 模型灯跟着本次检测走（含「模型未运行但可自动拉起」这种黄色可开工态）
        self.lamp["model"] = [res.get("state") or probe.STATE_OFF,
                              res.get("detail") or ""]
        LOGU.write("引擎检测：%s · %s · %s（%.1fs）"
                   % (res.get("engine") or res.get("mode"),
                      "可开工" if res.get("ok") else "不可开工",
                      res.get("detail") or "", res.get("seconds") or 0),
                   tag="translate", level="INFO" if res.get("ok") else "WARN")
        self.render()
        self._refresh_log_tail()
        if res.get("ok"):
            cont()
            return
        self._engine_fix_prompt(res, cont)

    def _engine_fix_prompt(self, res, cont):
        def on_action(r):
            self._engine_fix(r, cont)

        def on_switch():
            self._notice("换个引擎", [
                "在「翻译」页的引擎卡里选另一个引擎，再点一次「开始翻译」。",
                "手机模型没装好时，谷歌机翻或 PC 离线往往立刻可用。"])

        self._engine_fix_dlg = EngineFixDialog(self, res, on_action=on_action,
                                               on_switch=on_switch)
        self._engine_fix_dlg.open()

    def _engine_fix(self, res, cont):
        """执行一键修复（手机起服务 / 本机起 ollama / 装模型 / 部署手机），
        成功后自动续跑原任务。需要分步指引的走向导，其余走后台线程。"""
        action = res.get("action") or ""
        mode = res.get("mode") or self._mode()
        LOGU.write("尝试修复：%s（%s）" % (res.get("action_label") or "无", action or "-"),
                   tag="translate")
        if action == MC.ACT_DEPLOY_PHONE:
            self.state["engine_check"] = {"mode": mode, "state": "fixing"}
            self._phone_wizard = PhoneDeployWizard(
                self, self.settings, mode=mode,
                on_done=lambda ok: self._after_phone_deploy(ok, mode, cont))
            self._phone_wizard.open()
            return
        self.state["busy"] = True
        self.state["engine_check"] = {"mode": mode, "state": "fixing"}
        self.render()

        def on_log(msg):
            self.after(0, lambda: self._log_line(msg, tag="translate"))

        def work():
            ok, msg = MC.fix(self.settings, res, on_log=on_log)
            self.after(0, lambda: self._after_fix(ok, msg, mode, cont))

        threading.Thread(target=work, name="engine-fix", daemon=True).start()

    def _after_phone_deploy(self, ok, mode, cont):
        """手机部署向导收尾：成功则重新检测并续跑，失败留界面给用户改。"""
        self.state["busy"] = False
        self.state["engine_check"] = {"mode": mode, "state": "idle"}
        if not ok:
            LOGU.write("手机部署未完成，翻译已取消（未改动任何条目）",
                       tag="translate", level="WARN")
            self.render()
            return
        LOGU.write("手机部署完成，重新检测后继续", tag="translate")
        self.render()
        self._engine_gate(mode, cont)

    def _after_fix(self, ok, msg, mode, cont):
        self.state["busy"] = False
        LOGU.write("修复结果：%s" % msg, tag="translate", level="INFO" if ok else "WARN")
        self.render()
        self._refresh_log_tail()
        if not ok:
            self._notice("没能自动修复", [
                msg,
                "可以先点「换个引擎」用别的引擎；或按提示手动处理后重试。"])
            return
        # 修复成功 → 重新检测，通过就接着跑用户刚才点的任务。
        # ★ 必须先把状态从 fixing 放开，否则 _engine_gate 的守卫会直接 return。
        self.state["engine_check"] = {"mode": mode, "state": "idle"}
        self._engine_gate(mode, cont)

    def _launch_translate(self, kind, numbers, mode=None):
        mode = mode or self._mode()
        job = TR.TranslateJob(self.settings, mode, kind=kind, on_event=self._job_event)
        ok, msg = job.preflight(self.lamp.get("proxy", [probe.STATE_OFF])[0])
        if not ok:
            self._notice("无法开始", [msg])
            return

        ids = []
        missing = []
        if numbers:
            # 块二：扫描行自带 ItemId，优先直接用，避免再拉一次库、也避免假番号被解析成别的条目
            by_no = {r.get("no"): r.get("id") for r in self.state["rows"]["translate"]}
            ids = [by_no[n] for n in numbers if by_no.get(n)]
            rest = [n for n in numbers if not by_no.get(n)]
            if rest:
                more, missing = TR.resolve_ids(self.settings, rest)
                ids += more
            if not ids:
                self._notice("勾选的条目没匹配上", [
                    "在 Jellyfin 里找不到这些番号对应的条目：",
                    "、".join((missing or numbers)[:8]) + ("…" if len(missing or numbers) > 8 else ""),
                    "已拒绝执行，不会退化成全量翻译。",
                    "请确认库 ID 与番号写法；需要全量请点「翻全部」。"])
                return
            if missing:
                self._notice("有 %d 条勾选没匹配上" % len(missing),
                             ["已跳过：" + "、".join(missing[:8])])
        job.ids = ids
        self.state["job"] = dict(running=True, done=0, total=0, ok=0, failed=0,
                                 last_no="", last_log="", job=job, kind=kind)
        self.state["busy"] = True
        job.start()
        self.render()

    def _job_event(self, kind, payload):
        """工作线程回调 → 切回主线程。"""
        try:
            self.after(0, lambda: self._apply_job(kind, payload))
        except Exception:
            pass

    def _apply_job(self, kind, payload):
        st = self.state.get("job") or {}
        if kind == "log":
            st["last_log"] = str(payload)
        elif kind == "progress":
            try:
                st["done"], st["total"] = payload
            except Exception:
                pass
        elif kind == "item":
            no = (payload or {}).get("no") or ""
            st["last_no"] = no
            if (payload or {}).get("ok"):
                st["ok"] = int(st.get("ok", 0)) + 1
                self.mark_translated(no)
            else:
                st["failed"] = int(st.get("failed", 0)) + 1
        elif kind == "error":
            st["last_log"] = "错误：" + str(payload)
            self._notice("翻译中断", [str(payload)])
        elif kind == "done":
            st["running"] = False
            self.state["busy"] = False
            d = payload or {}
            self._refresh_ckpt()
            self._notice("翻译结束", [
                "模式：%s" % modes.label(self._mode()),
                "成功 %d 条 · 失败 %d 条 · 用时 %d 秒" % (d.get("ok", 0), d.get("failed", 0),
                                                     d.get("seconds", 0)),
                "每条完成即写断点，中断后可从断点续跑。"])
        self.render()

    def mark_translated(self, no):
        """段 9：每翻完一条，待翻数 -1（徽标、待翻 M、底部勾选数同步）。"""
        rows = self.state["rows"]["translate"]
        idx = next((i for i, r in enumerate(rows) if r["no"] == no), None)
        if idx is None and rows:
            # 番号解析不出（脚本打印「(无番号)」）时退化为移除第一行，
            # 保证徽标与表里行数一致，不至于一直卡在「待翻 1」。
            idx = 0
        if idx is not None:
            gone = rows.pop(idx)
            self.state["selected"]["translate"].discard(gone["no"])
        self.render()

    def _notice(self, title, lines):
        NoteDialog(self, title, lines if isinstance(lines, list) else [str(lines)]).open()

    # ------------------------------------------------------------ 第 9 轮 · 公共页五块
    def _log_line(self, msg, tag="app", level="INFO"):
        """块四：各块日志汇到一处（写失败不影响主流程，logging_util 内部吞异常）。"""
        LOGU.write(msg, tag=tag, level=level)
        self.after(0, self._refresh_log_tail)

    def _refresh_log_tail(self):
        try:
            self.state["log"] = LOGU.tail(3)
        except Exception:
            self.state["log"] = []
        self.render()

    # ---------- 第 14 轮批三 · 首次启动设置向导
    def _startup_gate(self):
        """首次启动（没配过 Jellyfin）先弹设置向导；后端/自检等填完再做。

        顺序：设置向导 → 后端 → 自检。这样自检拿到的就是用户填的真实地址，
        不会拿默认地址探测出一片红误导用户。跳过/关闭向导也照常进后端。
        """
        if not needs_setup(self.settings):
            self._boot_sequence()
            return
        LOGU.write("首次启动：先设置 Jellyfin 连接信息", tag="app")
        self._setup_wiz = SetupWizard(
            self, self.settings, first_run=True,
            on_done=lambda ok: self._after_first_setup(ok))
        self._setup_wiz.open()

    def _after_first_setup(self, ok):
        """向导收尾：重读配置、刷新标题开关，然后进后端→自检。"""
        self.settings = probe.load_settings()
        self.state["translate_title"] = TR.title_enabled(self.settings)
        LOGU.write("首次设置%s，继续启动后端与自检"
                   % ("完成" if ok else "跳过（仍用默认地址）"), tag="app")
        self.render()
        self._boot_sequence()

    # ---------- 第 14 轮 · 开机顺序：后端 → 自检
    def _boot_sequence(self):
        """开机第 1 步启动后端，第 2 步再跑环境自检。

        为什么先后端：自检里有一项就是后端；先起再检，自检能一次全绿，
        不会出现「卡片先红，再让用户自己点启动后端」这种自相矛盾的引导。
        后端失败**不阻断**自检 —— 否则连失败原因都看不到（承红线 2）。
        """
        if BE.is_ready(self.settings):
            self.state["common"]["backend"] = "ok"
            LOGU.write("后端已就绪（复用已有进程，跳过启动）", tag="backend")
            self._refresh_log_tail()
            self._start_selftest()
            return

        self.state["common"]["backend"] = "starting"
        self.render()
        LOGU.write("启动后端（开机流程第 1 步；首次运行需释放内置后端，约几秒）",
                   tag="backend")

        def done(res):
            self.after(0, lambda: self._on_boot_backend(res))

        def on_log(msg):
            self.after(0, lambda: self._log_line(msg, tag="backend"))

        t = BE.Starter(self.settings, self._mode(), action="start",
                       on_done=done, on_log=on_log)
        self._backend_thread = t
        t.start()

    def _on_boot_backend(self, res):
        res = dict(res or {})
        ok = bool(res.get("ok"))
        self.state["backend"] = {"pid": res.get("pid") or 0,
                                 "own": bool(BE.own_pids()),
                                 "how": res.get("how") or "",
                                 "msg": res.get("msg") or ""}
        self.state["common"]["backend"] = "ok" if ok else "fail"
        LOGU.write("后端%s：%s" % ("就绪" if ok else "未就绪", res.get("msg") or ""),
                   tag="backend", level="INFO" if ok else "WARN")
        self.render()
        self._refresh_log_tail()
        # 后端起不来也照跑自检，卡片里会如实显示「后端未就绪」及原因
        self._start_selftest()

    # ---------- 块一 · 环境自检
    def _start_selftest(self):
        if self.state["common"].get("selfcheck") == "running":
            return
        self.state["common"]["selfcheck"] = "running"
        self.render()
        LOGU.write("环境自检开始（mode=%s）" % self._mode(), tag="selftest")

        def done(res):
            self.after(0, lambda: self._on_selftest(res))

        t = selftest.SelfTest(self.settings, self._mode(), on_done=done)
        self._selftest_thread = t
        t.start()

    def _on_selftest(self, res):
        res = dict(res or {})
        res["ts"] = time.strftime("%H:%M")
        self.state["selftest"] = res
        self.state["common"]["selfcheck"] = {
            "ready": "ok", "partial": "warn", "unavailable": "fail"
        }.get(res.get("summary"), "fail")
        # 第 13 轮补：日志也要带失败原因（原来只记 后端=off 模型=off，看不出为什么）
        LOGU.write(selftest_log_text(res), tag="selftest",
                   level="INFO" if res.get("summary") == "ready" else "WARN")
        self._refresh_log_tail()
        self.render()

    # ---------- 块二 · 增量扫描
    def _start_scan(self, only=None):
        """only='translate' 时只刷新翻译页清单，不碰封面页待补清单。"""
        if self.state["common"].get("scan") == "running":
            return
        if not (self.state.get("selftest") or {}).get("can_scan"):
            self._notice("先跑环境自检", [
                "扫描要连 Jellyfin 取库，自检没通过前不开扫。",
                "点「开始自检」，五项里后端通了再回来。"])
            return
        self.state["common"]["scan"] = "running"
        self.state["scan"] = {"progress": ("正在刷新翻译清单…" if only == "translate"
                                          else "正在拉库…")}
        self.render()
        LOGU.write(("翻译清单刷新开始（mode=%s）" if only == "translate"
                    else "增量扫描开始（mode=%s）") % self._mode(), tag="scan")

        def done(res):
            self.after(0, lambda: self._on_scan(res, only))

        def prog(p):
            self.after(0, lambda: self._on_scan_progress(p))

        sc = scanner.Scanner(self.settings, self._mode(), on_done=done, on_progress=prog)
        self._scan_thread = sc
        sc.start()

    def _on_scan_progress(self, p):
        p = p or {}
        if p.get("stage") == "fetch":
            self.state.setdefault("scan", {})["progress"] = "已拉 %s / %s 部" % (
                p.get("done", 0), p.get("total", 0))
            self.render()

    def _on_scan(self, res, only=None):
        res = dict(res or {})
        res["ts"] = time.strftime("%H:%M")
        rows = [dict(r, state="todo") for r in (res.get("rows") or [])]
        # 块二：扫描结果替换第 8 轮遗留的 6 条演示行，每行带 ItemId
        self.state["rows"]["translate"] = rows
        keep = set(r["no"] for r in rows)
        self.state["selected"]["translate"] &= keep
        # 封面页待补清单 = 全库缺主图且能解析番号的条目（scanner.cover_rows）。
        # 补封面与简介语种无关：新入库的空简介影片（如 HUNTC-533）也缺封面，
        # 旧口径「只从待翻 rows 里挑缺封面」会把它漏掉 → 新增 1 却无处可勾。
        # 翻译页 rows 口径不变，空简介仍不进待翻（红线）。
        if only != "translate":
            cover_src = res.get("cover_rows")
            if cover_src is None:  # 旧调用方只给 rows：回退到「待翻行里缺封面」
                cover_src = [r for r in (res.get("rows") or []) if not r.get("cover")]
            cover_rows = [dict(r, state="todo") for r in (cover_src or [])]
            self.state["rows"]["cover"] = cover_rows
            self.state["selected"]["cover"] &= set(r["no"] for r in cover_rows)
        self.state["scan"] = res
        self.state["common"]["scan"] = "ok" if res.get("ok") else "fail"
        LOGU.write("%s：%s" % ("翻译清单刷新" if only == "translate" else "扫描",
                              res.get("msg") or ""), tag="scan",
                   level="INFO" if res.get("ok") else "WARN")
        self._refresh_log_tail()
        self.render()

        unmatched = res.get("unmatched") or []
        if unmatched:
            self._notice("有 %d 条含日文但解析不出番号" % len(unmatched), [
                "这些条目不会进待翻清单，也不会被悄悄当成全量：",
                "、".join((u.get("name") or "")[:32] for u in unmatched[:6]) +
                ("…" if len(unmatched) > 6 else ""),
                "需要处理请先修正文件名里的番号。"])

        ckpt = res.get("ckpt") or {}
        if ckpt.get("broken"):
            # 块二：断点 0 字节按「损坏」处理 → 走段 7 的重新导入 / 重翻流程
            self._notice("断点异常，已完成数不可信", [
                ckpt.get("msg") or "断点损坏",
                "不会把它当成「0 条已完成」；PC 侧会接着走段 7 的导入流程。"])
            if modes.ckpt_kind(self._mode()) == modes.CKPT_PC_OFFLINE:
                self._maybe_import(self._mode())

    # ---------- 块三 · 启动后端
    def _toggle_backend(self):
        if self.state["common"].get("backend") == "starting":
            return
        ready = BE.is_ready(self.settings)
        own = BE.own_pids()
        if ready and not own:
            self._notice("后端已在运行", [
                "127.0.0.1:%d 已被占用，未重复启动。" % BE.backend_port(self.settings),
                "这个进程不是本工具拉起的，停止也不会动它。"])
            self.state["common"]["backend"] = "ok"
            self.render()
            return
        action = "stop" if (ready and own) else "start"
        self.state["common"]["backend"] = "starting"
        self.render()
        LOGU.write("后端 %s 开始" % ("停止" if action == "stop" else "启动"), tag="backend")

        def done(res):
            self.after(0, lambda: self._on_backend(res, action))

        def on_log(msg):
            self.after(0, lambda: self._log_line(msg, tag="backend"))

        t = BE.Starter(self.settings, self._mode(), action=action, on_done=done, on_log=on_log)
        self._backend_thread = t
        t.start()

    def _on_backend(self, res, action="start"):
        res = dict(res or {})
        ok = bool(res.get("ok"))
        self.state["backend"] = {"pid": res.get("pid") or 0,
                                 "own": bool(BE.own_pids()),
                                 "how": res.get("how") or "", "msg": res.get("msg") or ""}
        if action == "stop":
            self.state["common"]["backend"] = "idle" if ok else "fail"
        else:
            self.state["common"]["backend"] = "ok" if ok else "fail"
        LOGU.write("后端%s：%s" % ("停止" if action == "stop" else "启动",
                                 res.get("msg") or ""),
                   tag="backend", level="INFO" if ok else "WARN")
        if self.prober:
            self.prober.refresh("backend")
        self._refresh_log_tail()
        self.render()
        if not ok and action == "start":
            self._notice("后端未就绪", [res.get("msg") or "未知原因",
                                     "可点「保存日志」把 app 日志导出来看。"])

    # ---------- 块四 · 保存日志
    def save_logs(self):
        d = filedialog.askdirectory(title="选择日志导出位置")
        if not d:
            return
        res = LOGU.export_zip(d)
        LOGU.write("保存日志：%s" % res.get("msg"), tag="log",
                   level="INFO" if res.get("ok") else "WARN")
        lines = [res.get("msg") or ""]
        if res.get("ok"):
            lines.append(res.get("path") or "")
            lines.append("导出前已按 token / 鉴权头 / URL 参数三类脱敏。")
        self._notice("保存日志", lines)
        self._refresh_log_tail()

    # ---------- 块五 · 清理执行（确认窗由 CleanModal 负责，这里只跑线程）
    def _run_cleanup(self, tiers, modal=None):
        LOGU.write("清理开始：%s" % "、".join(tiers or []), tag="clean")
        if modal:
            modal.busy = True
            modal.repaint()

        def work():
            res = cleanup.execute(tiers)
            self.after(0, lambda: self._on_cleanup(res, modal))

        threading.Thread(target=work, name="cleanup", daemon=True).start()

    def _on_cleanup(self, res, modal=None):
        res = dict(res or {})
        if modal:
            try:
                modal.close()
            except Exception:
                pass
        LOGU.write("清理：%s" % (res.get("msg") or ""), tag="clean",
                   level="INFO" if res.get("ok") else "WARN")
        lines = [res.get("msg") or ""]
        if res.get("guard"):
            lines.append(res["guard"])
        skipped = res.get("skipped") or []
        if skipped:
            lines.append("跳过 %d 项：" % len(skipped))
            lines += ["· %s — %s" % (i.get("name"), i.get("skip")) for i in skipped[:4]]
        failed = res.get("failed") or []
        if failed:
            lines.append("失败 %d 项：%s" % (len(failed),
                                         "、".join(i.get("name", "") for i in failed[:3])))
        self._notice("清理执行", lines)
        self._refresh_log_tail()

    # ------------------------------------------------------------ 代理
    def proxy_text(self):
        return "%s:%s" % (self.settings.get("proxy_host") or "127.0.0.1",
                          int(self.settings.get("proxy_port") or 7897))

    def proxy_off(self):
        return self.lamp.get("proxy", [probe.STATE_OFF])[0] != probe.STATE_OK

    # ------------------------------------------------------------ 布局
    def _content_rect(self):
        w, h = self._size
        return (T.NAV_W + 24, T.TOOLBAR_H + 24, w - 24, h - 24)

    # ------------------------------------------------------------ 静态层
    def _build_static(self):
        w, h = self._size
        img = G.background(w, h)

        # ---- 左侧导航
        G.glassify(img, (0, 0, T.NAV_W, h), radius=0, blur=18,
                   tint=(255, 255, 255, 12), border=(255, 255, 255, 26),
                   highlight=None, shadow=None)
        G.fill_round(img, (T.NAV_W - 1, 0, T.NAV_W, h), 0, (255, 255, 255, 26), None, 0)

        G.text(img, (22, 26), "Jellyfin", T.font(17, True), T.TEXT + (255,))
        G.text(img, (22, 50), "工具箱 v2.0.2", T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (22, 74, T.NAV_W - 22, 75), 0, (255, 255, 255, 22), None, 0)

        # 模块项
        y = 96
        for key, label in NAV_ITEMS:
            # 段 9：徽标跟行数走，翻完一条少一条
            badge = {"cover": len(self.state["rows"]["cover"]),
                     "translate": len(self.state["rows"]["translate"])}.get(key)
            active = self.state["page"] == key
            if active:
                G.fill_round(img, (12, y, T.NAV_W - 12, y + 40), 10,
                             (124, 92, 255, 46), (124, 92, 255, 120), 1)
                G.fill_round(img, (12, y + 10, 14, y + 30), 1, T.PRIMARY + (255,), None, 0)
            G.text(img, (28, y + 20), label, T.font(13, active),
                   (T.TEXT if active else T.TEXT_DIM) + (255,), anchor="lm")
            if badge:
                bx1 = T.NAV_W - 22
                bx0 = bx1 - (18 if badge < 10 else 24)
                G.fill_round(img, (bx0, y + 11, bx1, y + 29), 9,
                             (255, 255, 255, 26) if not active else (255, 255, 255, 40), None, 0)
                G.text(img, ((bx0 + bx1) / 2, y + 20), str(badge), T.font(10),
                       T.TEXT + (255,), anchor="mm")
            y += 44

        # ---- 状态灯区（标题固定，灯色在动态层画）
        lamp_y0 = h - 28 - len(LAMPS) * 26
        G.fill_round(img, (22, lamp_y0 - 16, T.NAV_W - 22, lamp_y0 - 15), 0,
                     (255, 255, 255, 22), None, 0)
        G.text(img, (22, lamp_y0 - 34), "全局状态", T.font(10), T.TEXT_FAINT + (255,))

        # ---- 顶部工具条
        x0, y0, x1, y1 = self._content_rect()
        G.text(img, (x0, 18), "v2.0.2 · 稳定版", T.font(11),
               T.TEXT_FAINT + (255,))
        chip = "四灯真实探测"
        cw = G.text_w(chip, T.font(10)) + 18
        G.fill_round(img, (x0 + 148, 13, x0 + 148 + cw, 33), 10,
                     (76, 175, 80, 26), (76, 175, 80, 90), 1)
        G.text(img, (x0 + 148 + cw / 2, 23), chip, T.font(10), T.GREEN_TXT + (255,), anchor="mm")
        G.fill_round(img, (T.NAV_W, T.TOOLBAR_H - 1, w, T.TOOLBAR_H), 0,
                     (255, 255, 255, 18), None, 0)

        # ---- 页面静态层
        self.pages[self.state["page"]].paint_base(img, self._content_rect())
        self._static = img

    # ------------------------------------------------------------ 动态层
    def render(self):
        key = (self._size, self.state["page"], self.state["engine"],
               tuple(sorted(self.state["common"].items())),
               self.lamp.get("backend", [None])[0],    # 公共页文案跟后端灯联动
               len(self.state["rows"]["cover"]),       # 段 9：徽标逐条递减
               len(self.state["rows"]["translate"]),
               (self.state.get("collection") or {}).get("phase"),  # 第 15 轮：合集页状态
               (self.state.get("collection") or {}).get("msg"),
               # 第 9 轮：卡上的「上次 xx」文案随真实结果变
               (self.state.get("selftest") or {}).get("ts"),
               (self.state.get("scan") or {}).get("ts"),
               (self.state.get("scan") or {}).get("progress"),
               (self.state.get("backend") or {}).get("pid"),
               (self.state.get("log") or [None])[0])
        if key != self._static_key:
            self._build_static()
            self._static_key = key

        img = self._static.copy()
        w, h = self._size
        x0, y0, x1, y1 = self._content_rect()

        # 导航 hover
        ry = 96
        for key, label in NAV_ITEMS:
            if self._hover == ("nav", key) and self.state["page"] != key:
                G.fill_round(img, (12, ry, T.NAV_W - 12, ry + 40), 10, (255, 255, 255, 16), None, 0)
            ry += 44

        # 四盏灯（真实探测结果）
        lamp_y0 = h - 28 - len(LAMPS) * 26
        for i, (key, label) in enumerate(LAMPS):
            ly = lamp_y0 + i * 26
            st = self.lamp.get(key, [probe.STATE_OFF, ""])[0]
            col = LAMP_COLOR.get(st, None)
            on = st in (probe.STATE_OK, probe.STATE_WARN)
            G.lamp(img, 30, ly, col, d=9, glow=5)
            G.text(img, (44, ly), label, T.font(11),
                   (T.TEXT_DIM if on else (142, 151, 162)) + (255,), anchor="lm")

        # 工具条按钮
        bx1 = x1
        self._tool_rects = []
        for key, label in reversed(TOOLBAR_ITEMS):
            rect = (bx1 - 34, 15, bx1, 49)
            hov = self._hover == ("tool", key)
            G.fill_round(img, rect, 8, (255, 255, 255, 40 if hov else 16),
                         (255, 255, 255, 60 if hov else 30), 1)
            glyph(img, key, (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2,
                  (T.RED_TXT if key == "trash" else T.TEXT_DIM))
            self._tool_rects.insert(0, (rect, key, label))
            bx1 -= 42

        # 页面动态层
        self.pages[self.state["page"]].paint_dynamic(img, (x0, y0, x1, y1), self._hover)

        # 灯 tooltip
        if self._hover and self._hover[0] == "lamp":
            lamp_y0 = h - 28 - len(LAMPS) * 26
            idx = [l[0] for l in LAMPS].index(self._hover[1])
            key = self._hover[1]
            st, detail = self.lamp.get(key, [probe.STATE_OFF, ""])
            head = "%s · %s" % ([l[1] for l in LAMPS if l[0] == key][0],
                                LAMP_STATE_CN.get(st, "未知"))
            extra = []
            if key == "model":
                url = probe.model_url(self.settings, self._mode())
                extra = ["探测源：%s" % (url or "不探测")]
                if st == probe.STATE_IDLE:
                    extra.append("谷歌机翻模式不使用本地模型")
            elif key == "proxy":
                extra = ["仅检测端口；出口 IP 检测默认关闭"]
            elif key == "phone":
                extra = ["ADB 操作超时上限 5s，失败只影响本灯"]
            G.tooltip(img, (30, lamp_y0 + idx * 26 - 6), [head] + ([detail] if detail else []) + extra)
        elif self._hover and self._hover[0] == "tool":
            for rect, key, label in getattr(self, "_tool_rects", []):
                if key == self._hover[1]:
                    extra = []
                    if key == "trash":
                        extra = ["后端运行中，请先停止后端"]
                    if key == "snapshot":
                        extra = ["下次扫描会把全库视为新增"]
                    G.tooltip(img, (rect[2] - 40, rect[3]), [label] + extra)
        elif self._hover and self._hover[0] == "nav":
            ny = 96 + [k for k, _ in NAV_ITEMS].index(self._hover[1]) * 44
            G.tooltip(img, (T.NAV_W - 30, ny + 40),
                      {"cover": ["封面支线 · 待补 %d 部" % len(self.state["rows"]["cover"])],
                       "translate": ["翻译支线 · 待翻 %d 条" % len(self.state["rows"]["translate"])],
                       "collection": ["合集 · 按番号前缀分组建 Jellyfin Collection"],
                       "common": ["公共 · 自检 / 扫描 / 启动后端"]}[self._hover[1]])

        if self._dim > 0:
            veil = Image.new("RGBA", img.size, (0, 0, 0, int(255 * self._dim)))
            img = Image.alpha_composite(img, veil)

        self._photo = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")

    # ------------------------------------------------------------ 命中
    def _hit(self, x, y):
        # 导航
        ry = 96
        for key, _ in NAV_ITEMS:
            if 12 <= x <= T.NAV_W - 12 and ry <= y <= ry + 40:
                return ("nav", key)
            ry += 44
        # 灯
        h = self._size[1]
        lamp_y0 = h - 28 - len(LAMPS) * 26
        for i, (key, _l) in enumerate(LAMPS):
            ly = lamp_y0 + i * 26
            if 16 <= x <= T.NAV_W - 16 and ly - 12 <= y <= ly + 12:
                return ("lamp", key)
        # 工具条
        for rect, key, _l in getattr(self, "_tool_rects", []):
            if rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
                return ("tool", key)
        # 页面
        page = self.pages[self.state["page"]]
        return page.cursor_at(x, y)

    # ------------------------------------------------------------ 事件
    def _on_motion(self, e):
        if self._modal_open:
            return
        key = self._hit(e.x, e.y)
        if key != self._hover:
            self._hover = key
            self.canvas.configure(cursor="hand2" if key else "arrow")
            self.render()

    def _on_leave(self, _e):
        if self._hover is not None:
            self._hover = None
            self.canvas.configure(cursor="arrow")
            self.render()

    def _on_click(self, e):
        if self._modal_open:
            return
        key = self._hit(e.x, e.y)
        if not key:
            return
        kind = key[0]
        if kind == "nav":
            self.state["page"] = key[1]
            self._hover = None
        elif kind == "tool":
            self._tool_action(key[1])
        elif kind == "btn":
            self._btn_action(key[1])
        elif kind == "chk":
            page = self.pages[self.state["page"]]
            s = self.state["selected"]["translate" if self.state["page"] == "translate" else "cover"]
            if key[1] == "__all__":
                nos = [r["no"] for r in page.rows]
                if len(s) == len(nos):
                    s.clear()
                else:
                    s.update(nos)
            else:
                (s.discard if key[1] in s else s.add)(key[1])
        elif kind == "eng":
            self._choose_engine(key[1])
        elif kind == "ttl":
            self._toggle_title()
        elif key == ("link", "first"):
            page = self.pages[self.state["page"]]
            key_s = "translate" if self.state["page"] == "translate" else "cover"
            if page.rows:
                self.state["selected"][key_s].add(page.rows[0]["no"])
        elif key == ("common", "list"):
            self.open_list_modal()
        elif key == ("common", "selftest_detail"):
            # 第 13 轮补：自检卡右上角「看原因 →」，把五项 detail 摆出来
            self.pages["common"].open_selftest_detail()
        elif key == ("link", "replace_img"):
            # 红线 3：替换已有主图必须二次确认，这里只负责把请求转进去
            self.pages["cover"].replace_selected()
        elif key == ("link", "result_detail"):
            self.pages["cover"].open_detail()
        elif key == ("link", "manual"):
            # 5.md：手动上传入口常驻，失败态也不把用户锁死
            self.pages["cover"].open_manual()
        self.render()

    def _btn_action(self, k):
        if self.state["page"] == "translate":
            if k == "preview":
                # 预览清单：只列全库待翻，不按勾选过滤（脚本里就是不带 --apply）
                self._run_translate(TR.KIND_PREVIEW, None)
            elif k == "sample":
                one = (self._selected_numbers("translate") or
                       self._all_numbers("translate"))[:1]
                self._run_translate(TR.KIND_SAMPLE, one)
            elif k == "refresh_translate":
                self._start_scan(only="translate")
            elif k == "translate_sel":
                self._run_translate(TR.KIND_APPLY, self._selected_numbers("translate"))
            elif k == "translate_all":
                self._run_translate(TR.KIND_APPLY, None)
            return

        if self.state["page"] == "cover":
            self._cover_action(k)
            return

        if self.state["page"] == "collection":
            self._collection_action(k)
            return

        if k == "selfcheck":
            self._start_selftest()
        elif k == "scan":
            self._start_scan()
        elif k == "backend":
            self._toggle_backend()
        self.render()

    # ---------- 第 15 轮 · 合集页（按番号前缀分组）
    def _collection_gate(self):
        """合集页拉库/写合集都要连 Jellyfin，沿用公共页自检门槛。"""
        if not (self.state.get("selftest") or {}).get("can_scan"):
            self._notice("先跑环境自检", [
                "合集要连 Jellyfin 取库、写 Collection，自检通过前不开工。",
                "点「开始自检」，Jellyfin 通了再回来。"])
            return False
        return True

    def _collection_action(self, k):
        if k == "refresh":
            self._start_collection_scan()
        elif k == "apply":
            self._start_collection_sync(do_delete=False)
        elif k == "rebuild":
            # 二次确认：重建会删掉同名合集再建，避免误删用户手工建的合集
            from pages.cover import ConfirmDialog
            ConfirmDialog(self, "重建全部合集？", [
                "会先删除与前缀同名的 Jellyfin 合集，再按当前库重建。",
                "只删合集实体，不删影片、不改影片元数据。",
                "你自己手工建的同名合集也会被删，请确认。"],
                lambda: self._start_collection_sync(True)).open()

    def _start_collection_scan(self):
        if not self._collection_gate():
            return
        cs = self.state["collection"]
        if cs.get("phase") in ("scan", "apply"):
            return
        cs.update(phase="scan", msg="正在拉库按番号前缀分组…", result={})
        self.render()

        def work():
            try:
                import json as _json
                from core import collection as C
                from core import scanner as SC
                from core import translate as TR
                items, total, err = SC.fetch_items(self.settings)
                if err:
                    raise RuntimeError(err)
                # 分组口径：完整字母段，至少 2 部才成组
                grouped = C.group_items(items, min_count=2)
                rows = [{"prefix": g["prefix"], "count": g["count"], "sample": g["sample"],
                         "status": "empty", "reason": "", "ids": g["ids"]}
                        for g in grouped["groups"]]
                # 标出 Jellyfin 里已存在的同名合集
                existing, e2 = C.list_collections(self.settings)
                for r in rows:
                    if r["prefix"] in existing:
                        r["status"] = "exists"
                note = ("（已有合集列表读取失败：%s）" % e2) if e2 else ""
                self.after(0, lambda: self._on_collection_scan(rows, grouped, note))
            except Exception as e:
                self.after(0, lambda: self._on_collection_error("分组失败：%s" % e))

        import threading
        threading.Thread(target=work, daemon=True).start()

    def _on_collection_scan(self, rows, grouped, note=""):
        cs = self.state["collection"]
        cs.update(phase="idle", result={}, scan=grouped,
                  msg=("分组完成：%d 组，共 %d 部有番号%s"
                       % (len(rows), grouped.get("grouped", 0), note)))
        self.state["rows"]["collection"] = rows
        self._log_line("合集分组：%d 组 / %d 部有番号 / 无番号 %d"
                       % (len(rows), grouped.get("grouped", 0), grouped.get("no_code", 0)),
                       tag="collection")
        self.render()

    def _start_collection_sync(self, do_delete=False):
        if not self._collection_gate():
            return
        cs = self.state["collection"]
        if cs.get("phase") in ("scan", "apply"):
            return
        rows = list(self.state["rows"].get("collection") or [])
        if not rows:
            self._notice("先刷新清单", ["还没有分组，点「刷新清单」拉库。"])
            return
        groups = [{"prefix": r["prefix"], "ids": r.get("ids") or [],
                   "count": r.get("count", 0), "sample": r.get("sample", "")}
                  for r in rows if r.get("prefix") and r.get("ids")]
        cs.update(phase="apply", msg=("正在重建合集…" if do_delete else "正在建立合集…"))
        self.render()

        def work():
            try:
                from core import collection as C
                res = C.sync(self.settings, groups, do_delete=do_delete)
                self.after(0, lambda: self._on_collection_sync(res))
            except Exception as e:
                self.after(0, lambda: self._on_collection_error("建合集失败：%s" % e))

        import threading
        threading.Thread(target=work, daemon=True).start()

    def _on_collection_sync(self, res):
        cs = self.state["collection"]
        from core import collection as C
        # 用最新状态覆盖行（保留 ids 供后续追加）
        old = {r.get("prefix"): r for r in self.state["rows"].get("collection") or []}
        newrows = []
        for r in res.get("rows") or []:
            base = dict(old.get(r.get("prefix")) or {})
            base.update(r)
            newrows.append(base)
        if newrows:
            self.state["rows"]["collection"] = newrows
        cs.update(phase="idle", result=res, msg=C.summary_text(res))
        self._log_line(C.summary_text(res), tag="collection")
        self.render()

    def _on_collection_error(self, msg):
        self.state["collection"].update(phase="idle", msg=msg, result={})
        self._log_line(msg, tag="collection", level="WARN")
        self.render()

    # ---------- 第 11 轮 · 封面页（刮削）
    def _cover_action(self, k):
        """封面页按钮：五态语义在这里分流，真正的活都在 CoverPage 里。"""
        page = self.pages["cover"]
        sc = page.sc
        ph = sc.get("phase") or ""
        if k == "preview":
            self._preview_cover()
            return
        if k == "scrape_all":
            if not ph:                      # 抓削/写回中不让重开，免得两套线程打架
                page.start_scrape([dict(r) for r in page.rows], all_rows=True)
            return
        if k != "scrape_sel":
            return
        if ph == "scraping":
            page.cancel_scrape()
        elif ph == "writing":
            pass                            # 写回中：按钮本来就是禁用灰，点不动
        elif ph in ("failed", "done"):
            # 重试失败/未完成项：部分成功但图没传上去的也算，成功的绝不重跑。
            rows = page.retry_rows()
            if rows:
                page.start_scrape(rows)
                return
            if ph == "failed":
                self._notice("没有可重试的失败项", [
                    "这一轮每条都写回成功或明确跳过，没有半成品可以重试。",
                    "如果仍看不到图，点「查看明细」看每条的写回状态与原因。"])
            else:
                # 「完成」= 清掉本轮结果回到空闲态（清单已按成功条数递减）
                sc.update({"phase": "", "results": [], "counts": {}, "skipped_nos": [],
                           "done": 0, "total": 0, "stage": 0,
                           "write_done": 0, "write_total": 0, "msg": ""})
                self.render()
        else:
            sel = self.state["selected"]["cover"]
            rows = [dict(r) for r in page.rows if r["no"] in sel]
            page.start_scrape(rows)

    def _preview_cover(self):
        page = self.pages["cover"]
        rows = page.rows
        if not rows:
            self._notice("待补清单为空", [
                "当前没有待补封面的条目。",
                "先去「公共」页点「开始扫描」；封面页清单来自扫描结果里缺封面的行。"])
            return
        lines = []
        for r in rows[:10]:
            gaps = "、".join(r.get("gaps") or []) or "—"
            lines.append("%s · %s%s" % (r.get("no") or "?", gaps,
                                        "" if r.get("id") else "（无 ItemId）"))
        if len(rows) > 10:
            lines.append("…共 %d 条" % len(rows))
        lines.append("只补「缺封面」的条目；扫描范围沿用第 9 轮口径（含日文简介的条目）。")
        self._notice("待补封面清单（%d 条）" % len(rows), lines)

    def _tool_action(self, k):
        if k == "settings":
            self.open_settings()
        elif k == "trash":
            self.open_clean_modal()
        elif k == "log":
            self.save_logs()
        elif k == "rescan":
            self._start_scan()
        else:
            pass

    def _on_configure(self, e):
        if e.widget is not self:
            return
        size = (e.width, e.height)
        if size != self._size and e.width > 200 and e.height > 200:
            self._size = size
            self.render()

    # ------------------------------------------------------------ 遮罩动效
    def begin_dim(self, target=0.40, step=0):
        self._modal_open = True
        self._dim_target = target
        self._dim = target * (step / 6.0)
        self.render()
        if step < 6:
            self.after(T.ANIM_NORMAL // 6, lambda: self.begin_dim(target, step + 1))

    def end_dim(self, step=0):
        start = self._dim
        self._dim = start * (1 - step / 6.0)
        self.render()
        if step < 6:
            self.after(T.ANIM_NORMAL // 12, lambda: self.end_dim(step + 1))
        else:
            self._dim = 0.0
            self._modal_open = False
            self.render()

    # ------------------------------------------------------------ 弹窗
    def _after_settings(self, ok):
        """设置面板保存后：重读配置，引擎/标题开关/断点状态同步刷新。"""
        if not ok:
            return
        self.settings = probe.load_settings()
        self.state["translate_title"] = TR.title_enabled(self.settings)
        self._refresh_ckpt()
        self.render()
        LOGU.write("设置已保存并生效", tag="app")

    def open_settings(self):
        panel = SettingsPanel(self)
        panel.open()
        self._settings = panel

    def open_deploy(self):
        mode = "nas" if self.state["engine"] == "nas" else "pc"
        self._deploy = DeployDialog(self, mode=mode, on_done=self._deploy_done,
                                    on_engine=self._set_engine,
                                    on_open_deploy=self._open_deploy_for)
        self._deploy.open()

    def _open_deploy_for(self, mode):
        """ARM64 弹窗切到 NAS 后直接进 NAS 部署流程。"""
        self._set_engine("nas")
        self.open_deploy()

    def _deploy_done(self, mode, url, count):
        self._set_engine(mode)
        if self.prober:
            self.prober.refresh("model")

    def _toggle_title(self):
        """第 13 轮：标题翻译开关（写盘，下次启动仍生效）。

        只影响后续任务，不回改已经写进 Jellyfin 的条目 —— 想退回中文标题需要
        用户自己去库里改，这里不提供「撤销翻译」这种危险动作。
        """
        if self.state.get("busy") or (self.state.get("job") or {}).get("running"):
            return
        new = not bool(self.state.get("translate_title", True))
        self.state["translate_title"] = new
        self.settings["translate_title"] = new
        probe.save_settings({"translate_title": new})
        self.render()

    def _choose_engine(self, key):
        """用户点引擎卡：先按原逻辑切换，再对离线三引擎弹部署方式引导。

        谷歌走原外发确认（_set_engine 内部）；手机/PC/NAS 切完后弹轻量引导，
        让用户选一键部署 / 自行部署（给准确指引）/ 跳过。引导只影响模型准备，
        不写 Jellyfin，也不改变已选引擎。
        """
        self._set_engine(key)
        if key not in ("phone", "pc", "nas"):
            return
        if self.state.get("busy") or self._modal_open:
            return

        def on_action(act):
            if act == "skip":
                return
            self.settings = probe.load_settings()   # 引导里可能改了 adb/Ollama 地址
            if act == "one":
                if key == "phone":
                    # 手机一键部署向导（缺组件时列步骤，模型需用户放进容器）
                    self._open_phone_wizard_for_engine(key)
                else:
                    # open_deploy 按当前引擎选 PC / NAS 流程
                    self.open_deploy()

        self._engine_guide = EngineGuide(self, key, self.settings, on_action=on_action)
        self._engine_guide.open()

    def _open_phone_wizard_for_engine(self, key):
        """从引擎引导进手机部署向导：完成后重检测即可，不绑定具体翻译任务。"""
        self._phone_wizard = PhoneDeployWizard(
            self, self.settings, mode=modes.from_engine(key),
            on_done=lambda ok: self._notice(
                "手机部署" if ok else "手机部署未完成",
                ["模型服务已就绪，点「开始翻译」即可。" if ok else
                 "向导里列出了缺的步骤，按提示处理后重试。"]))
        self._phone_wizard.open()

    def _set_engine(self, key, force=False):
        """切引擎。段 6 起 translate_mode 会写盘（google 也照写，但下次启动按
        landing_mode 落 offline-phone、不自动外发）；段 9 起切到谷歌必须先过外发
        确认；段 7 起切到 pc/nas 会问一次断点导入。"""
        if key not in probe.ENGINE_TO_MODE:
            return
        if key == self.state["engine"]:
            return
        if key == "google" and not self._google_ok and not force:
            self._ask_google(self.state["engine"])
            return

        self.state["engine"] = key
        mode = modes.from_engine(key)
        probe.save_settings({"translate_mode": mode})
        self._refresh_ckpt()
        # 第 14 轮：换引擎后旧的检测结论作废，模型灯回「未检测」
        self.state["engine_check"] = {}
        self.lamp["model"] = [probe.STATE_IDLE, "引擎已切换，点「开始翻译」时重新检测"]
        if modes.ckpt_kind(mode) == modes.CKPT_PC_OFFLINE:
            self.after(120, lambda: self._maybe_import(mode))
        self.render()

    def open_list_modal(self):
        ListModal(self).open()

    def open_clean_modal(self):
        CleanModal(self).open()

    def _close_top(self):
        for w in self.winfo_children():
            if isinstance(w, tk.Toplevel):
                try:
                    w.destroy()
                except tk.TclError:
                    pass


# ---------------------------------------------------------------- 查看完整清单

def list_data(app):
    """A~E 五类：全部来自本次扫描 + 当前行表，不再有演示数据。"""
    st = getattr(app, "state", {}) or {}
    sc = st.get("scan") or {}
    cover = st.get("rows", {}).get("cover") or []
    trans = st.get("rows", {}).get("translate") or []
    if not sc and not trans:
        return [("A", "本次新增", 0, []), ("B", "待补封面", len(cover), []),
                ("C", "待翻译", len(trans), []), ("D", "空简介", 0, []),
                ("E", "已完成", 0, [])]
    # A 档列出本次新增是哪些：新增按快照对比得出，与「是否待翻」是两套口径。
    # C 档按 Jellyfin 当前内容判定：标题仍含日文（含纯番号+日文 OriginalTitle）
    # 或简介仍含日文都进清单，断点里记过也不会漏掉。
    new_rows = []
    for it in (sc.get("new_list") or [])[:4]:
        flag = {"empty": "空简介（不翻译）", "kana": "日文简介",
                "zh": "中文简介"}.get(it.get("ov"), it.get("ov") or "")
        cf = "缺封面" if not it.get("cover") else "有封面"
        new_rows.append("%s · %s · %s" % (it.get("no") or it.get("name") or "(无番号)",
                                          flag, cf))
    if sc.get("new", 0) > 4:
        new_rows.append("…另有 %d 条" % (sc.get("new", 0) - 4))
    if not new_rows:
        new_rows = ["对比 data\\snapshot.json 得出"]

    return [
        ("A", "本次新增", sc.get("new", 0), new_rows),
        ("B", "待补封面", len(cover), ["%s · %s" % (r.get("no", ""), "、".join(r.get("gaps") or []))
                                    for r in cover[:3]]),
        ("C", "待翻译（标题 %d 条）" % sc.get("title_todo", 0), len(trans),
         ["%s · %s" % (r.get("no", ""), "、".join(r.get("gaps") or []))
          for r in trans[:3]]),
        ("D", "空简介", sc.get("empty_overview", 0), ["Overview 为空的条目（不翻简介，但可补封面/翻标题）"]),
        ("E", "已完成", sc.get("done", 0), ["已无日文简介的条目数（按当前内容判定）"]),
    ]


class ListModal(G.GlassModal):
    def __init__(self, app):
        self.app = app
        # ★ 必须传 on_action：否则「关闭」按钮点下去 self.on_action("close")
        #   调到 None，弹窗关不掉（与批三修复的弹窗覆盖同类问题）。
        G.GlassModal.__init__(self, app, (720, 520), render=self._draw,
                              on_action=self._act)

    def _act(self, key):
        if key == "close":
            self.close()

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (26, 24), "本次扫描清单 · 只读", T.font(16, True), T.TEXT + (255,))
        G.text(img, (26, 50), "A~E 五类全量明细；此处不可勾选，勾选请去封面 / 翻译页。",
               T.font(11), T.TEXT_DIM + (255,))
        G.fill_round(img, (1, 76, w - 1, 77), 0, (255, 255, 255, 20), None, 0)

        y = 92
        for cls, name, n, rows in list_data(self.app):
            G.fill_round(img, (26, y, w - 26, y + 26), 8, (255, 255, 255, 12), None, 0)
            G.text(img, (38, y + 13), "%s · %s" % (cls, name), T.font(11, True),
                   T.TEXT_DIM + (255,), anchor="lm")
            G.text(img, (w - 38, y + 13), "%d 条" % n, T.font(11), T.TEXT_FAINT + (255,), anchor="rm")
            y += 32
            for r in rows[:3]:
                G.text(img, (50, y), r, T.font(11), T.TEXT_DIM + (255,))
                y += 18
            if not rows:
                G.text(img, (50, y), "（无）", T.font(11), T.TEXT_FAINT + (255,))
                y += 18
            y += 6

        btn = Button("close", "关闭", (w - 116, h - 48, w - 26, h - 14), G.KIND_GHOST, True)
        btn.draw(img, m._hover == ("btn", "close"))
        m.add_button(btn)


# ---------------------------------------------------------------- 清理数据

class CleanModal(G.GlassModal):
    """块五：清理确认窗。列真实计划项与体积，确认才执行。

    ★ 断点永不进清理范围：计划由 core.cleanup 生成，overview_done*.json 被白名单排除；
      这里连「断点会丢」这种勾选项都不提供，避免又给用户一个误删入口。
    """

    def __init__(self, app):
        self.app = app
        self.plan = cleanup.plan(app.settings)
        self.picked = {t["tier"]: bool(t["default"]) for t in self.plan["tiers"]}
        self.busy = False
        G.GlassModal.__init__(self, app, (760, 400), render=self._draw)

    def _tier_size(self):
        return sum(i["size"] for t in self.plan["tiers"] if self.picked.get(t["tier"])
                   for i in t["items"] if not i.get("skip"))

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (26, 22), "清理运行时数据 · 只删本工具产物", T.font(16, True), T.TEXT + (255,))
        G.text(img, (26, 48), "断点文件（overview_done*.json）永不进清理范围；确认后才执行。",
               T.font(11), T.TEXT_DIM + (255,))
        G.fill_round(img, (1, 74, w - 1, 75), 0, (255, 255, 255, 20), None, 0)

        y = 88
        for t in self.plan["tiers"]:
            on = self.picked.get(t["tier"], False)
            items = t["items"]
            size_b = sum(i["size"] for i in items if not i.get("skip"))
            box = (30, y + 6, 46, y + 22)
            G.checkbox(img, box, on, m._hover == ("chk", t["tier"]), not self.busy)
            m._hit.append((box, ("chk", t["tier"])))
            G.text(img, (58, y + 2), t["name"], T.font(12, True), T.TEXT + (255,))
            G.text(img, (w - 30, y + 4), "%d 项 · %s" % (len(items), LOGU._human(size_b)),
                   T.font(11), T.TEXT_DIM + (255,), anchor="ra")
            if not items:
                G.text(img, (58, y + 22), "没有可清理的项", T.font(10), T.TEXT_FAINT + (255,))
            for it in items[:2]:
                tail = it.get("skip") or it.get("name") or ""
                G.text(img, (58, y + 22), G.ellipsis(tail, T.font(10), w - 120),
                       T.font(10), (T.RED_TXT if it.get("skip") else T.TEXT_FAINT) + (255,))
                y += 16
            y += 40

        G.text(img, (26, y + 4),
               "当前勾选将释放约 %s；跳过项会在结果里逐条列出。" % LOGU._human(self._tier_size()),
               T.font(11), T.YELLOW_TXT + (255,))

        label = "清理中…" if self.busy else "确认清理"
        can = (not self.busy) and any(self.picked.values())
        btn = Button("clean_ok", label, (w - 268, h - 48, w - 150, h - 14),
                     G.KIND_SECONDARY, can)
        btn.draw(img, m._hover == ("btn", "clean_ok"))
        m.add_button(btn)
        btn2 = Button("close", "取消", (w - 138, h - 48, w - 26, h - 14), G.KIND_GHOST,
                      not self.busy)
        btn2.draw(img, m._hover == ("btn", "close"))
        m.add_button(btn2)

    def on_action(self, key):
        if key == "close":
            self.close()
        elif key == "clean_ok" and not self.busy:
            tiers = [t for t, on in self.picked.items() if on]
            if tiers:
                self.app._run_cleanup(tiers, modal=self)

    def _on_click(self, e):
        for box, key in self._hit:
            if box[0] <= e.x <= box[2] and box[1] <= e.y <= box[3]:
                tier = key[1]
                if not self.busy:
                    self.picked[tier] = not self.picked.get(tier, False)
                self.repaint()
                return
        G.GlassModal._on_click(self, e)


# ---------------------------------------------------------------- 设置面板
# 第 14 轮批三：原「静态只读面板」升级为可编辑表单，与首次向导共用同一套控件。
# 保留 SettingsPanel 这个名字只为兼容旧引用；实际就是 SetupWizard 的编辑态。

class SettingsPanel(SetupWizard):
    def __init__(self, app):
        SetupWizard.__init__(self, app, app.settings, first_run=False,
                             on_done=lambda ok: app._after_settings(ok),
                             on_deploy=app.open_deploy)


def main():
    App().mainloop()


if __name__ == "__main__":
    main()

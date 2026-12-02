# -*- coding: utf-8 -*-
"""
手机一键部署向导（第 14 轮批二）
================================
只在用户点了「开始翻译 / 试译」、选中手机引擎、且手机缺组件（容器在但
python3 / 模型 / unit 不全，或 adb 没连上）时，从修复窗进来。

能自动的自动做
--------------
  · 连 adb → 定位容器 → 推控制脚本 → 起 llama-server → 验 /health 200；
  · 全程在后台线程，日志实时回显；完成后自动续跑用户刚才点的任务。

不能自动的给步骤
----------------
模型（约 1 GB gguf）与 systemd unit 是手机容器内的资产，PC 侧不可能
假装「一键」把它塞进去。向导会列出缺项与容器内命令，照做后点「重新检测」。

红线：本向导不写 Jellyfin、不改用户模型文件；唯一写手机侧的是推控制脚本
（/sdcard/jellyfin_llm.sh）与 systemctl start/stop，都可逆。
"""

import threading
import time

import theme as T
from core import model_check as MC
from core import probe
from widgets import glass as G
from widgets.glass import Button

W, H = 700, 596
LINE_H = 17

STEPS = ("连接手机", "定位容器", "检查组件", "推送控制脚本", "启动模型服务")


def _wrap(text, width, font, max_lines=8):
    text = (text or "").strip()
    if not text:
        return []
    lines, cur = [], ""
    for ch in text:
        if G.text_w(cur + ch, font) <= width:
            cur += ch
            continue
        lines.append(cur)
        cur = ch
        if len(lines) >= max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines:
        last = lines[-1]
        while last and G.text_w(last + "…", font) > width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


class PhoneDeployWizard(object):
    """cfg 来自 probe.load_settings()；on_done(ok) 在收尾时回调。"""

    def __init__(self, root, cfg, on_done=None, mode=None):
        self.root = root
        self.cfg = dict(cfg or {})
        self.on_done = on_done
        self.mode = mode or probe.MODE_PHONE
        self.modal = None
        self.running = False
        self.done_ok = False
        self.res = None
        self.logs = []
        self._worker = None

    # ------------------------------------------------------------ 生命周期
    def open(self):
        self.modal = G.GlassModal(self.root, (W, H), render=self._draw,
                                  on_action=self._act, dim=0.45)
        self.modal.open()
        self._log("准备就绪。点「一键部署」开始；缺的组件会在下方列步骤。")

    def close(self):
        if self.modal:
            self.modal.close()
        if self.on_done:
            self.on_done(self.done_ok)

    def _ui(self, fn):
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def _log(self, msg):
        self.logs.append("%s %s" % (time.strftime("%H:%M:%S"), msg))
        self.logs = self.logs[-40:]
        if self.modal:
            self._ui(self.modal.repaint)

    def _start(self):
        if self.running:
            return
        self.running = True
        self.done_ok = False
        self.logs = []
        self._log("开始一键部署…")
        self._worker = threading.Thread(target=self._work, daemon=True,
                                        name="phone-deploy")
        self._worker.start()

    def _work(self):
        def log(s):
            self._ui(lambda s=s: self._log(s))

        try:
            ok, msg = MC.deploy_phone(self.cfg, on_log=log)
        except Exception as e:
            ok, msg = False, "部署异常：%s: %s" % (type(e).__name__, e)
        res = MC.check(self.cfg, self.mode)
        self._ui(lambda: self._finish(ok, msg, res))

    def _finish(self, ok, msg, res):
        self.running = False
        self.done_ok = bool(ok)
        self.res = res
        self.logs.append("%s %s" % (time.strftime("%H:%M:%S"),
                                    ("成功：" if ok else "未就绪：") + msg))
        self.logs = self.logs[-40:]
        if self.modal:
            self.modal.repaint()

    # ------------------------------------------------------------ 绘制
    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 22), "一键部署模型到手机", T.font(17, True), T.TEXT + (255,))
        G.text(img, (28, 48), "自动：连设备 → 定位容器 → 起服务；模型与 unit 缺的步骤照下方做。",
               T.font(10), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 74, w - 1, 75), 0, (255, 255, 255, 20), None, 0)

        # ---- 步骤条
        y = 88
        res = self.res or {}
        detail = res.get("detail") or ""
        if self.done_ok:
            done = len(STEPS)
        elif self.running:
            done = 2
        else:
            done = 0
        for i, name in enumerate(STEPS):
            col = T.GREEN_TXT if done > i else (T.PRIMARY_HOV if self.running and i == done
                                                else T.TEXT_FAINT)
            G.lamp(img, 34, y + 6, col, d=8, glow=3)
            G.text(img, (50, y), name, T.font(11), col + (255,))
            if i < len(STEPS) - 1:
                G.fill_round(img, (37, y + 16, 38, y + 24), 0, (255, 255, 255, 24), None, 0)
            y += 26

        # ---- 状态 / 缺项
        y += 6
        state_col = (T.GREEN_TXT if self.done_ok else
                     T.RED_TXT if (res and not res.get("ok") and not self.running)
                     else T.YELLOW_TXT)
        G.text(img, (28, y), "状态：" + (detail or "尚未检测"), T.font(11),
               state_col + (255,))
        y += 22
        missing = (res.get("missing") or []) if res else []
        if missing and not self.done_ok:
            G.text(img, (28, y), "缺少：" + "、".join(missing), T.font(11),
                   T.YELLOW_TXT + (255,))
            y += 22
            manual = [
                "1) 在手机的 Linux 容器里准备模型 /opt/local-llm/models/*.gguf（约 1 GB），",
                "   并确认容器内有 python3 与 llama-server.service（ctx-size 4096）。",
                "2) 服务只监听容器 127.0.0.1:11434，这是正常设计，不要改 LAN IP。",
                "3) 手机需要 root 授权 adb shell su；没有 root 时本向导无法自动执行。",
            ]
            for ln in manual:
                G.text(img, (28, y), ln, T.font(10), T.TEXT_DIM + (255,))
                y += 17

        # ---- 日志区
        lbox = (28, y + 4, w - 28, h - 70)
        G.inset_panel(img, lbox, radius=10, fill=(0, 0, 0, 76), border=(255, 255, 255, 32))
        G.text(img, (lbox[0] + 12, lbox[1] + 8), "过程日志", T.font(10),
               T.TEXT_FAINT + (255,))
        avail = int((lbox[3] - lbox[1] - 30) // LINE_H)
        for i, ln in enumerate(self.logs[-max(avail, 1):]):
            col = (T.GREEN_TXT if ("成功" in ln or "就绪" in ln or "完成" in ln)
                   else T.RED_TXT if ("失败" in ln or "未就绪" in ln or "缺" in ln)
                   else T.TEXT_DIM)
            G.text(img, (lbox[0] + 12, lbox[1] + 28 + i * LINE_H),
                   G.ellipsis(ln, T.font(10), lbox[2] - lbox[0] - 24),
                   T.font(10), col + (255,))

        # ---- 底部按钮（从右往左排）
        by = h - 26 - T.BTN_H
        right = w - 28
        specs = [("close", "关闭", G.KIND_GHOST, True)]
        if not self.running:
            specs.append(("retry", "重新检测", G.KIND_GHOST, True))
            specs.append(("go", "完成并继续" if self.done_ok else "一键部署",
                          G.KIND_PRIMARY, True))
        else:
            specs.append(("cancel", "部署中…", G.KIND_GHOST, False))
        for key, label, kind, enabled in reversed(specs):
            bw = max(96, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 34)
            b = Button(key, label, (right - bw, by, right, by + T.BTN_H),
                       kind, enabled)
            b.draw(img, m._hover == ("btn", key))
            self.modal.add_button(b)
            right -= bw + 10

    # ------------------------------------------------------------ 交互
    def _act(self, key):
        if key == "close":
            self.close()
        elif key == "go":
            if self.done_ok:
                self.close()
            else:
                self._start()
        elif key == "retry":
            res = MC.check(self.cfg, self.mode)
            self._ui(lambda: self._finish(bool(res.get("ok")),
                                          res.get("detail") or "", res))
        elif key == "cancel":
            pass  # 部署中不打断：起服务是短动作，取消会造成半状态

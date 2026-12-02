# -*- coding: utf-8 -*-
"""
首次设置向导 / 可编辑设置面板（第 14 轮批三）
==============================================
首次打开软件时引导用户填 Jellyfin 地址、API Token、媒体库 ID，
以及按需的手机 adb 地址 / Ollama 地址 / 代理端口；后期从侧栏「设置」
打开同一个表单修改。

设计口径：
  · 自绘界面没有 Entry —— 复用 deploy_dialog 的思路：canvas 收键盘，
    点框切焦点，BackSpace 删除，Ctrl+V 粘贴，token 用 • 遮蔽显示。
  · token 只存真实值进 user_settings.json，界面与日志都不回显。
  · 「测试连接」带 token 请求 /System/Info，后台线程，不卡界面。
  · needs_setup() 决定是否首次弹出：显式跳过 / 已有 setup_done / 已有
    token 都不弹 —— 这样老用户与 GUI 截图测试不会被向导挡住。
"""

import json
import os
import threading
import urllib.request

import theme as T
from widgets import glass as G
from widgets.glass import Button
from core import probe

# (key, 标签, 占位提示, 是否必填, 是否遮蔽)
FIELDS = [
    ("jellyfin_url", "Jellyfin 地址（含端口）", "http://192.168.0.145:8096", True, False),
    ("jellyfin_token", "API Token", "粘贴 Jellyfin API 密钥", True, True),
    ("library_id", "媒体库 ID（可留空）", "留空 = 用内置默认库", False, False),
    ("phone_adb", "手机 adb 地址（手机离线时）", "192.168.0.145:5555", False, False),
    ("ollama_url", "Ollama 地址（PC / NAS）", "http://127.0.0.1:11434", False, False),
    ("proxy_port", "代理端口（谷歌机翻时）", "7897", False, False),
]

SKIP_ENV = "JELLYFIN_TOOLBOX_SKIP_SETUP"
HOWTO = (
    "Jellyfin 地址：浏览器地址栏复制，保留端口（通常 8096）。",
    "API Token：Jellyfin 控制台 → 仪表板 → API 密钥 → 新建，复制后用 Ctrl+V 粘贴。",
    "媒体库 ID：可留空；要指定时从媒体库页面链接里取那串 32 位字符。",
)


def needs_setup(cfg=None):
    """是否需要首次设置。

    三条不弹的规矩，按优先级：
      1) 环境变量 JELLYFIN_TOOLBOX_SKIP_SETUP=1（截图/冒烟用）；
      2) 配置里 setup_done 为真（用户已完成过）；
      3) 配置里已有非空 jellyfin_token（老用户手动配过，不打扰）。
    """
    if os.environ.get(SKIP_ENV) == "1":
        return False
    cfg = cfg if cfg is not None else probe.load_settings()
    if cfg.get("setup_done"):
        return False
    return not str(cfg.get("jellyfin_token") or "").strip()


class SetupWizard(G.GlassModal):
    """可编辑表单。first_run=True 是首次引导；False 是侧栏「设置」。"""

    W, H = 640, 660

    def __init__(self, root, cfg=None, first_run=False, on_done=None, on_deploy=None):
        self.cfg = dict(cfg or probe.load_settings())
        self.values = {}
        for key, _label, _ph, _req, _secret in FIELDS:
            self.values[key] = str(self.cfg.get(key) or "")
        self.first_run = bool(first_run)
        self.on_done = on_done
        self.on_deploy = on_deploy
        self.focus = 0
        self.err = ""
        self.test_state = ""          # "" / "checking" / "ok" / "fail"
        self.test_msg = ""
        self._saved = False
        self._finished = False
        G.GlassModal.__init__(self, root, (self.W, self.H), render=self._draw,
                              dim=0.45, on_action=self._act,
                              on_close=self._closed)

    # ---------- 生命周期
    def open(self):
        G.GlassModal.open(self)
        # 只绑 canvas：绑到 Toplevel 会和 canvas 各收一次，字符被打两遍。
        try:
            c = self.canvas
            c.bind("<Key>", self._on_key)
            c.bind("<Button-1>", lambda e: c.focus_set(), add="+")
            c.focus_set()
        except Exception:
            pass

    def _closed(self):
        if not self._saved:
            self._finish(False)

    def _finish(self, ok):
        if self._finished:
            return
        self._finished = True
        if self.on_done:
            self.on_done(ok)

    # ---------- 键盘输入
    def _on_key(self, e):
        ks = e.keysym
        if ks == "Tab":
            self.focus = (self.focus + (1 if e.state & 0x1 else len(FIELDS) - 1)) % len(FIELDS)
            self.err = ""
            self.repaint()
            return
        if ks == "BackSpace":
            key = FIELDS[self.focus][0]
            self.values[key] = self.values[key][:-1]
        elif ks in ("Return", "KP_Enter"):
            self._test()
            return
        elif ks.lower() == "v" and (e.state & 0x4):     # Ctrl+V 粘贴
            try:
                txt = self.root.clipboard_get()
            except Exception:
                txt = ""
            key = FIELDS[self.focus][0]
            self.values[key] = (self.values[key] + str(txt))[:200]
        elif e.char and e.char >= " " and e.char != "\x7f":
            key = FIELDS[self.focus][0]
            self.values[key] = (self.values[key] + e.char)[:200]
        else:
            return
        self.err = ""
        self.test_state, self.test_msg = "", ""
        self.repaint()

    # ---------- 绘制
    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 24), "欢迎使用 · 首次设置" if self.first_run else "设置",
               T.font(16, True), T.TEXT + (255,))
        G.text(img, (28, 50),
               "先连上 Jellyfin；填错的项以后随时能从这里改。"
               if self.first_run else "改完点「保存」，下次启动即生效。",
               T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)

        G.text(img, (28, 92), "连接 Jellyfin（必填）", T.font(12, True), T.TEXT + (255,))
        for idx in (0, 1, 2):
            self._row(img, idx, 108 + idx * 58, m)
        G.text(img, (28, 286), "离线模型（按需填写，可稍后再配）",
               T.font(12, True), T.TEXT + (255,))
        for idx in (3, 4, 5):
            self._row(img, idx, 302 + (idx - 3) * 58, m)

        y = 486
        for line in HOWTO:
            G.text(img, (28, y), line, T.font(10), T.TEXT_FAINT + (255,))
            y += 16

        ty = 546
        if self.test_state == "ok":
            G.text(img, (28, ty), self.test_msg, T.font(11), T.GREEN_TXT + (255,))
        elif self.test_state == "fail":
            G.text(img, (28, ty), self.test_msg, T.font(11), T.RED_TXT + (255,))
        elif self.err:
            G.text(img, (28, ty), self.err, T.font(11), T.YELLOW_TXT + (255,))
        elif self.test_state == "checking":
            G.text(img, (28, ty), "正在连接 Jellyfin…", T.font(11), T.TEXT_DIM + (255,))

        # 底部按钮：从右往左 保存 / 取消 / 测试连接 /（编辑态）部署向导
        by = h - 26 - T.BTN_H
        right = w - 28
        specs = [("cancel", "稍后再设" if self.first_run else "关闭", G.KIND_GHOST)]
        specs.insert(0, ("save", "完成" if self.first_run else "保存", G.KIND_PRIMARY))
        specs.insert(0, ("test", "测试连接", G.KIND_GHOST))
        if not self.first_run and self.on_deploy:
            specs.insert(0, ("deploy", "部署向导", G.KIND_GHOST))
        for key, label, kind in reversed(specs):
            bw = max(84, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 30)
            b = Button(key, label, (right - bw, by, right, by + T.BTN_H), kind, True)
            b.draw(img, m._hover == ("btn", key))
            self.add_button(b)
            right -= bw + 8

    def _row(self, img, idx, y, m):
        key, label, ph, req, secret = FIELDS[idx]
        G.text(img, (28, y), label + ("  *" if req else ""), T.font(11),
               T.TEXT_DIM + (255,))
        box = (28, y + 18, self.W - 28, y + 50)
        focused = self.focus == idx
        G.fill_round(img, box, 8, (255, 255, 255, 14),
                     (124, 92, 255, 150) if focused else (255, 255, 255, 46), 1)
        raw = self.values.get(key) or ""
        shown = ("•" * min(len(raw), 40)) if secret and raw else (raw or ph)
        col = T.TEXT + (255,) if raw else T.TEXT_FAINT + (255,)
        # 占位符可能含中文（如「留空 = 用内置默认库」），mono 字体无中文字形会
        # 显示成方块；有值（URL/数字/遮蔽点）才用 mono。
        f = T.mono(12) if raw else T.font(12)
        G.text(img, (box[0] + 12, (box[1] + box[3]) // 2), shown, f,
               col, anchor="lm")
        # 整个输入框可点：点中即切焦点
        self._hit.append((box, ("field", idx)))
        if focused:
            d = G.ImageDraw.Draw(img)
            cx = box[2] - 14
            cy = (box[1] + box[3]) // 2
            d.line([cx, cy - 7, cx, cy + 7], fill=(124, 92, 255, 220), width=2)

    # ---------- 交互
    def _act(self, key):
        if isinstance(key, tuple) and key and key[0] == "field":
            self.focus = int(key[1])
            self.err = ""
            self.repaint()
            return
        if key == "cancel":
            self._saved = True          # 明确取消不算「中途关闭」
            self.close()
            self._finish(False)
        elif key == "test":
            self._test()
        elif key == "deploy":
            if self.on_deploy:
                self._saved = True
                self.close()
                self.on_deploy()
        elif key == "save":
            self._save()

    def _save(self):
        missing = [lab for k, lab, _ph, req, _s in FIELDS
                   if req and not (self.values.get(k) or "").strip()]
        if missing:
            self.err = "还缺必填项：" + "、".join(missing)
            self.repaint()
            return
        patch = {}
        for key, _lab, _ph, _req, _secret in FIELDS:
            val = (self.values.get(key) or "").strip()
            patch[key] = int(val) if key == "proxy_port" and val.isdigit() else val
        patch["setup_done"] = True
        if not probe.save_settings(patch):
            self.err = "保存失败：配置目录不可写，请检查磁盘权限。"
            self.repaint()
            return
        self._saved = True
        self.close()
        self._finish(True)

    def _test(self):
        if self.test_state == "checking":
            return
        url = (self.values.get("jellyfin_url") or "").strip().rstrip("/")
        token = (self.values.get("jellyfin_token") or "").strip()
        if not url or not token:
            self.test_state, self.test_msg = "fail", "请先填 Jellyfin 地址和 API Token。"
            self.repaint()
            return
        self.test_state, self.test_msg, self.err = "checking", "", ""
        self.repaint()

        def work():
            try:
                req = urllib.request.Request(
                    url + "/System/Info", headers={"X-Emby-Token": token})
                op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with op.open(req, timeout=6) as r:
                    data = json.loads(r.read(65536).decode("utf-8", "replace"))
                name = (data or {}).get("ServerName") or "Jellyfin"
                ok, msg = True, "连接成功：%s" % name
            except Exception as ex:
                ok, msg = False, "连接失败：%s（地址和 Token 是否填对？）" % type(ex).__name__
            self.root.after(0, lambda: self._after_test(ok, msg))

        threading.Thread(target=work, name="setup-test", daemon=True).start()

    def _after_test(self, ok, msg):
        self.test_state = "ok" if ok else "fail"
        self.test_msg = msg
        self.repaint()

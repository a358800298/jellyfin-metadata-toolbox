# -*- coding: utf-8 -*-
"""
两个一次性确认弹窗（第 8 轮 · 段 9 / 段 7）
==========================================
1. GoogleConsent —— 切到谷歌机翻时的强制外发确认（段 9）。
   文案照段 9 原文；取消则回退到上一个模式；确认后写 user_settings.json，
   本会话内不再重复弹。
2. ImportPrompt —— 切到 offline-pc / offline-nas 时的一次性断点导入询问（段 7）。
   文案照段 7 原文，两个按钮：导入 / 不导入，重新翻译。

两个都只做「问一句、把结果回给 app」，不自己动磁盘、不起线程。
"""

import theme as T
from widgets import glass as G
from widgets.glass import Button


def _bottom(img, size, specs, hover, modal):
    """右下角按钮排（从右往左），specs = [(key, label, kind, enabled)]。"""
    y = size[1] - 26 - T.BTN_H
    right = size[0] - 28
    for key, label, kind, en in reversed(specs):
        bw = max(88, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 34)
        b = Button(key, label, (right - bw, y, right, y + T.BTN_H), kind, en)
        b.draw(img, hover == ("btn", key))
        modal.add_button(b)
        right -= bw + 10


class _SimpleModal(G.GlassModal):
    """两个弹窗的公共骨架：标题 + 副标题 + 分隔线 + 底部按钮。"""

    def __init__(self, root, size, title, subtitle):
        self.title_text = title
        self.subtitle = subtitle
        self.buttons_spec = []
        self.boxes = []          # [(rect, fill, border)] 说明块
        self.lines = []          # [(x, y, text, size, color, bold)]
        self.lamps = []          # [(x, y, color)]
        G.GlassModal.__init__(self, root, size, render=self._draw,
                              dim=0.45, on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 24), self.title_text, T.font(16, True), T.TEXT + (255,))
        G.text(img, (28, 52), self.subtitle, T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)

        for box, fill, border in self.boxes:
            G.inset_panel(img, box, radius=10, fill=fill, border=border)
        for x, y, text, sz, col, bold in self.lines:
            G.text(img, (x, y), text, T.font(sz, bold), col + (255,))
        for x, y, col in self.lamps:
            G.lamp(img, x, y, col, d=10, glow=5)
        _bottom(img, size, self.buttons_spec, m._hover, m)

    def _act(self, key):
        if key == "close":
            self.close()


# ---------------------------------------------------------------- 谷歌确认

class GoogleConsent(_SimpleModal):
    """段 9：即将使用谷歌机翻。番号与原文将发送到 Google 服务器，可能被记录或关联。"""

    def __init__(self, root, proxy_text="127.0.0.1:7897", on_choice=None):
        _SimpleModal.__init__(
            self, root, (600, 344),
            "即将使用谷歌机翻",
            "这一步需要你明确同意：内容会离开本机。")
        self.on_choice = on_choice
        self.proxy_text = proxy_text

        box = (28, 96, 572, 224)
        self.boxes.append((box, (255, 193, 7, 22), (255, 193, 7, 96)))
        self.lines += [
            (44, 112, "番号与原文将发送到 Google 服务器，可能被记录或关联。", 13, T.YELLOW_TXT, True),
            (44, 142, "· 只发送简介原文与番号，不发送文件、不发送账号", 11, T.TEXT_DIM, False),
            (44, 166, "· 经本机代理 %s 外发，可在设置里改端口" % self.proxy_text, 11, T.TEXT_DIM, False),
            (44, 190, "· 谷歌断点独立保存，与离线三模式不共用、不互相覆盖", 11, T.TEXT_DIM, False),
        ]
        self.lines += [
            (28, 240, "同意后写入配置，本次运行不再重复询问；取消则回到上一个引擎。", 11,
             T.TEXT_FAINT, False),
        ]
        self.buttons_spec = [
            ("consent_cancel", "取消", G.KIND_GHOST, True),
            ("consent_ok", "我已知晓，继续", G.KIND_SECONDARY, True),
        ]

    def _act(self, key):
        if key == "consent_ok":
            self.close()
            if self.on_choice:
                self.on_choice(True)
        elif key == "consent_cancel":
            self.close()
            if self.on_choice:
                self.on_choice(False)


# ---------------------------------------------------------------- 断点导入

class ImportPrompt(_SimpleModal):
    """段 7：检测到 PC 侧无断点，手机侧有 N 条记录。是否导入？"""

    def __init__(self, root, phone_count, phone_size=0, on_choice=None):
        _SimpleModal.__init__(
            self, root, (620, 348),
            "断点导入",
            "切到 PC / NAS 离线前，先把手机上已有的翻译记录带过来。")
        self.on_choice = on_choice
        self.phone_count = int(phone_count)
        self.phone_size = int(phone_size or 0)

        self.lines += [
            (28, 100, "检测到 PC 侧无断点，手机侧有 %d 条记录。是否导入？" % self.phone_count,
             14, T.TEXT, True),
            (28, 128, "手机侧文件 %s 字节，来自 /opt/local-llm/overview_done.json" % self.phone_size,
             11, T.TEXT_FAINT, False),
        ]
        box = (28, 156, 592, 216)
        self.boxes.append((box, (255, 193, 7, 20), (255, 193, 7, 88)))
        self.lines += [
            (44, 170, "（导入需 su 权限，失败将重新翻译）", 12, T.YELLOW_TXT, False),
            (44, 192, "· 导入后 offline-pc 与 offline-nas 共用这份断点，切换不重翻", 11,
             T.TEXT_DIM, False),
        ]
        self.lines += [
            (28, 236, "不导入也不影响使用：PC 侧会从空断点开始，已翻过的条目会被再翻一遍。",
             11, T.TEXT_FAINT, False),
        ]
        self.buttons_spec = [
            ("import_no", "不导入，重新翻译", G.KIND_GHOST, True),
            ("import_yes", "导入 %d 条" % self.phone_count, G.KIND_PRIMARY, True),
        ]

    def _act(self, key):
        if key == "import_yes":
            self.close()
            if self.on_choice:
                self.on_choice(True)
        elif key == "import_no":
            self.close()
            if self.on_choice:
                self.on_choice(False)

# -*- coding: utf-8 -*-
"""
引擎检测不通过时的修复弹窗（第 14 轮）
=====================================
只在用户点了「开始翻译 / 试译」、且按引擎检测不通过时弹出。

设计口径：
  · 说清三件事：哪个引擎、具体什么原因、缺的是什么；
  · 只给**真能执行**的按钮：能用一键启停就一键，需要装东西就明说「需安装」；
  · 「换个引擎」常驻 —— 手机模型没装好时，谷歌或 PC 引擎往往立刻就能用，
    不能把用户锁死在一条路上（承「任何失败都给可执行出口」）。
"""

import theme as T
from widgets import glass as G
from widgets.glass import Button

WRAP_INSET = 32
LINE_H = 18

# 批二起 install_pc / deploy_phone 都有真入口（安装器全流程 / 手机部署向导），
# 不再有「画了按钮却什么都不做」的动作。


def wrap_text(text, width, font, max_lines=6):
    """按像素宽度折行（中文按字符切，英文按空格机会切）。"""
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


class EngineFixDialog(G.GlassModal):
    """res 来自 core/model_check.check()。"""

    W = 640

    def __init__(self, root, res, on_action=None, on_switch=None):
        self.res = dict(res or {})
        # ★ 不能叫 self.on_action：会覆盖 GlassModal.on_action，导致按钮点击
        #   绕过 _act() 里的 close()（点与「跳过」同类的按钮没反应）。
        self._cb_action = on_action
        self.on_switch = on_switch
        self.body = wrap_text(self.res.get("detail") or "未知原因",
                              self.W - 2 * WRAP_INSET - 16, T.font(12), max_lines=4)
        self.h = 300 + len(self.body) * LINE_H + (
            24 if self.res.get("missing") else 0)
        G.GlassModal.__init__(self, root, (self.W, self.h), render=self._draw,
                              dim=0.45, on_action=self._act)

    # ---------- 绘制
    def _draw(self, img, size, m):
        w, h = size
        engine = self.res.get("engine") or "当前引擎"
        G.text(img, (28, 24), "%s · 模型不可用" % engine, T.font(16, True),
               T.TEXT + (255,))
        G.text(img, (28, 52), "这次没有开始翻译，也不会改动任何条目。",
               T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)

        y = 96
        G.lamp(img, 36, y + 7, T.COLOR_RED, d=10, glow=5)
        G.text(img, (52, y), "原因", T.font(12, True), T.TEXT + (255,))
        y += 24
        for ln in self.body:
            G.text(img, (52, y), ln, T.font(12), T.TEXT_DIM + (255,))
            y += LINE_H

        missing = self.res.get("missing") or []
        if missing:
            y += 8
            G.text(img, (52, y), "缺少：" + "、".join(missing), T.font(11),
                   T.YELLOW_TXT + (255,))
            y += 22

        y += 10
        tip = self._tip()
        for ln in wrap_text(tip, w - 56, T.font(11)):
            G.text(img, (28, y), ln, T.font(11), T.TEXT_FAINT + (255,))
            y += 17

        # 底部按钮：修复（有动作才画）→ 换个引擎 → 关闭
        by = h - 26 - T.BTN_H
        right = w - 28
        specs = [("close", "关闭", G.KIND_GHOST)]
        specs.insert(0, ("switch", "换个引擎", G.KIND_GHOST))
        action = self.res.get("action") or ""
        if action:
            specs.insert(0, ("fix", self.res.get("action_label") or "一键修复",
                             G.KIND_PRIMARY))
        for key, label, kind in reversed(specs):
            bw = max(88, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 34)
            b = Button(key, label, (right - bw, by, right, by + T.BTN_H), kind, True)
            b.draw(img, m._hover == ("btn", key))
            self.add_button(b)
            right -= bw + 10

    def _tip(self):
        action = self.res.get("action") or ""
        if action == "start_phone":
            return ("「一键启动」会在手机上执行 systemctl start llama-server，"
                    "最多等 120 秒；成功后自动继续刚才的翻译任务。")
        if action == "start_pc":
            return "「启动本机模型服务」会拉起 ollama serve；成功后自动继续刚才的任务。"
        if action == "install_pc":
            return ("「一键安装模型」会下载官方 OllamaSetup.exe（约 1.9 GB）、静默安装、"
                    "再拉 qwen2.5:1.5b；全程有日志，完成后自动继续刚才的任务。")
        if action == "deploy_phone":
            return ("「一键部署模型到手机」会连接设备、定位容器、推送控制脚本并启动服务；"
                    "模型文件（约 1 GB）需已放进容器，缺的步骤向导里会列。")
        if action == "proxy":
            return "谷歌机翻必须经代理。打开代理后回到这里再点一次「开始翻译」即可。"
        if action == "guide_nas":
            return "NAS 模型需要在「部署向导」里配好地址与模型；配好后回来重试。"
        return "按上面提示处理后，再点一次「开始翻译」即可。"

    # ---------- 交互
    def _act(self, key):
        if key == "close":
            self.close()
        elif key == "switch":
            self.close()
            if self.on_switch:
                self.on_switch()
        elif key == "fix":
            self.close()
            if self._cb_action:
                self._cb_action(self.res)

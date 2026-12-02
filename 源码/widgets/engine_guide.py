# -*- coding: utf-8 -*-
"""
选引擎后的部署方式引导（第 14 轮批三）
=====================================
用户选中手机 / PC / NAS 引擎时弹这一页，不再等到「开始翻译」失败才提示。

两屏：
  screen 0 —— 连接提醒（手机 adb 地址 / NAS IP 可直接改，写回配置）+ 两条路：
              「一键部署」接现有向导，「自行部署」翻到 screen 1；
  screen 1 —— 按引擎给**准确**的自行部署指引：下载链接、安装/拉取命令、
              模型名、默认位置与工具靠什么识别。没有「选择文件夹」——
              PC/NAS 靠 Ollama tag 名、手机靠容器内文件名，选文件夹无效。
"""

import theme as T
from widgets import glass as G
from widgets.glass import Button
from core import probe

NAMES = {"phone": "手机离线", "pc": "PC 离线", "nas": "NAS 离线"}
# 连接地址字段：手机=adb 地址，NAS=Ollama 地址，PC=无
ADDR_KEY = {"phone": "phone_adb", "nas": "ollama_url"}

# 自行部署指引（按引擎）。每条是 (小标题, [行...])
SELF_GUIDE = {
    "phone": [
        ("模型与位置", [
            "模型：Qwen2.5-1.5B 的 GGUF 量化版（约 1 GB，q4_k_m 即可）。",
            "下载：https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF",
            "放进手机 Linux 容器：/opt/local-llm/models/*.gguf（文件名任意，按 .gguf 识别）。",
        ]),
        ("服务与识别", [
            "容器里需有 llama-server.service（systemd），监听 127.0.0.1:11434——这是正常设计。",
            "工具按「容器在 + unit 在 + *.gguf 在 + python3 在」判可开工，跑时自动拉起服务。",
            "手机需 root 授权 adb shell su；没有 root 时请在手机上手动部署。",
        ]),
    ],
    "pc": [
        ("安装 Ollama", [
            "下载：https://ollama.com/download/windows（OllamaSetup.exe，约 1.9 GB）。",
            "装完执行：ollama pull qwen2.5:1.5b（模型约 1 GB，需联网）。",
            "模型存到 %USERPROFILE%\\.ollama\\models，由 Ollama 自己管理。",
        ]),
        ("工具如何识别", [
            "工具请求 http://127.0.0.1:11434/api/tags，按模型名前缀 qwen2.5:1.5b 识别。",
            "不需要也不提供「选择文件夹」——指定别处 Ollama 读不到。",
            "端口 11434 若被旧版 adb forward 占用，切 PC 时工具会自动清掉。",
        ]),
    ],
    "nas": [
        ("在 NAS 上装 Ollama", [
            "Docker：docker run -d --name ollama -p 11434:11434 ollama/ollama",
            "拉模型：docker exec ollama ollama pull qwen2.5:1.5b（约 1 GB）。",
            "模型在 NAS 上 Ollama 容器的卷里，由 Ollama 管理。",
        ]),
        ("工具如何识别", [
            "在上一页填 NAS 的 IP，工具请求 http://IP:11434/api/tags 按 qwen2.5:1.5b 识别。",
            "不需要也不提供「选择文件夹」——模型不在本机，选不到。",
            "也可从侧栏「设置」随时改 Ollama 地址。",
        ]),
    ],
}


class EngineGuide(G.GlassModal):
    W, H = 660, 480

    def __init__(self, root, engine, cfg=None, on_action=None):
        self.engine = engine if engine in NAMES else "phone"
        self.cfg = dict(cfg or probe.load_settings())
        self.addr_key = ADDR_KEY.get(self.engine)
        self.addr = str(self.cfg.get(self.addr_key) or "") if self.addr_key else ""
        self.screen = 0
        # ★ 不能叫 self.on_action：那会覆盖 GlassModal.on_action 方法，
        #   按钮点击（_on_click → self.on_action(key)）就会绕过 _act() 里的 close()。
        self._cb_action = on_action       # (action) -> None
        self.err = ""
        G.GlassModal.__init__(self, root, (self.W, self.H), render=self._draw,
                              dim=0.45, on_action=self._act)

    def open(self):
        G.GlassModal.open(self)
        try:
            c = self.canvas
            c.bind("<Key>", self._on_key)
            c.bind("<Button-1>", lambda e: c.focus_set(), add="+")
            c.focus_set()
        except Exception:
            pass

    def _on_key(self, e):
        if self.screen != 0 or not self.addr_key:
            return
        ks = e.keysym
        if ks == "BackSpace":
            self.addr = self.addr[:-1]
        elif ks.lower() == "v" and (e.state & 0x4):
            try:
                txt = self.root.clipboard_get()
            except Exception:
                txt = ""
            self.addr = (self.addr + str(txt))[:120]
        elif e.char and e.char >= " " and e.char != "\x7f":
            self.addr = (self.addr + e.char)[:120]
        else:
            return
        self.err = ""
        self.repaint()

    def _draw(self, img, size, m):
        w, h = size
        if self.screen == 0:
            self._draw_choose(img, w, h, m)
        else:
            self._draw_self(img, w, h, m)

    def _draw_choose(self, img, w, h, m):
        G.text(img, (28, 24), "%s · 选好部署方式" % NAMES[self.engine],
               T.font(16, True), T.TEXT + (255,))
        G.text(img, (28, 50), "这一步只做连接准备，不会写入 Jellyfin 的任何条目。",
               T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)

        y = 100
        if self.engine == "phone":
            tip = ["确认手机已连上（USB 或网络调试），adb 地址写错就连不上。"]
        elif self.engine == "nas":
            tip = ["填 NAS 的 IP；Ollama 需在该地址 :11434 上监听。"]
        else:
            tip = ["本机离线用 Ollama，不需要填 IP；一键安装会自动下载并拉模型。"]
        for line in tip:
            G.text(img, (28, y), line, T.font(12), T.TEXT_DIM + (255,))
            y += 24

        if self.addr_key:
            label = "手机 adb 地址" if self.engine == "phone" else "Ollama 地址（含 IP）"
            G.text(img, (28, y + 6), label, T.font(11), T.TEXT_DIM + (255,))
            box = (28, y + 24, w - 28, y + 58)
            G.fill_round(img, box, 8, (255, 255, 255, 14), (124, 92, 255, 150), 1)
            G.text(img, (box[0] + 12, (box[1] + box[3]) // 2),
                   self.addr or "点这里输入地址",
                   T.mono(12) if self.addr else T.font(12),
                   T.TEXT + (255,) if self.addr else T.TEXT_FAINT + (255,), anchor="lm")
            self._hit.append((box, ("addr", 0)))
            y += 74

        G.text(img, (28, y), "两条路都可在「设置」里随时改，改完点「测试连接」验证。",
               T.font(11), T.TEXT_FAINT + (255,))
        if self.err:
            G.text(img, (28, y + 20), self.err, T.font(11), T.YELLOW_TXT + (255,))

        by = h - 26 - T.BTN_H
        right = w - 28
        specs = [("skip", "跳过", G.KIND_GHOST),
                 ("self", "自行部署", G.KIND_SECONDARY),
                 ("one", "一键部署", G.KIND_PRIMARY)]
        for key, label, kind in reversed(specs):
            bw = max(92, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 32)
            b = Button(key, label, (right - bw, by, right, by + T.BTN_H), kind, True)
            b.draw(img, m._hover == ("btn", key))
            self.add_button(b)
            right -= bw + 10

    def _draw_self(self, img, w, h, m):
        G.text(img, (28, 24), "%s · 自行部署指引" % NAMES[self.engine],
               T.font(16, True), T.TEXT + (255,))
        G.text(img, (28, 50), "按下面顺序装好，回来点「开始翻译」即可自动识别。",
               T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)
        y = 98
        for head, lines in SELF_GUIDE[self.engine]:
            G.text(img, (28, y), head, T.font(12, True), T.YELLOW_TXT + (255,))
            y += 22
            for line in lines:
                for seg in self._wrap(line, w - 60, T.font(11)):
                    G.text(img, (32, y), seg, T.font(11), T.TEXT_DIM + (255,))
                    y += 18
            y += 10
        by = h - 26 - T.BTN_H
        right = w - 28
        for key, label, kind in reversed([
                ("back", "返回", G.KIND_GHOST),
                ("done", "知道了", G.KIND_PRIMARY)]):
            bw = max(88, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 30)
            b = Button(key, label, (right - bw, by, right, by + T.BTN_H), kind, True)
            b.draw(img, m._hover == ("btn", key))
            self.add_button(b)
            right -= bw + 10

    def _wrap(self, s, max_w, f):
        out, cur = [], ""
        for ch in s:
            if G.text_w(cur + ch, f) > max_w and cur:
                out.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            out.append(cur)
        return out

    def _act(self, key):
        if isinstance(key, tuple) and key and key[0] == "addr":
            self.repaint()
            return
        if key == "back":
            self.screen = 0
            self.repaint()
        elif key == "self":
            self.screen = 1
            self.repaint()
        elif key == "done":
            self.close()
            if self._cb_action:
                self._cb_action("done")
        elif key == "skip":
            self.close()
            if self._cb_action:
                self._cb_action("skip")
        elif key == "one":
            # 地址有改动先写回，再让调用方打开对应的一键入口
            if self.addr_key and self.addr.strip() and self.addr.strip() != str(
                    self.cfg.get(self.addr_key) or ""):
                probe.save_settings({self.addr_key: self.addr.strip()})
            self.close()
            if self._cb_action:
                self._cb_action("one")

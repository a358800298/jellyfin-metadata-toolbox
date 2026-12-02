# -*- coding: utf-8 -*-
"""
液态玻璃渲染基元 + 通用控件（第 7 轮 · 纯静态）
==============================================
所有界面都是「PIL 合成到一张位图上，再交给 Tk 显示」：
  background()  -> 深色渐变底
  glassify()    -> 把任意矩形区域变成玻璃卡片（模糊 + 白 7% + 描边 + 高光 + 阴影）
  Button        -> 圆角按钮（primary / secondary / ghost / link），hover 提亮
  Lamp          -> 状态灯（10px 圆点 + 6px 同色外发光）
  GlassModal    -> 居中弹窗：40% 黑遮罩 + 200ms 淡入
本模块不做任何网络 / 文件 / 子进程操作。
"""

import tkinter as tk

from PIL import Image, ImageDraw, ImageFilter

import theme as T

# ---------------------------------------------------------------- 背景


def background(w, h):
    """深色竖向渐变 + 左上柔光。"""
    top, bot = T.hex2rgb(T.BG_TOP), T.hex2rgb(T.BG_BOTTOM)
    strip = Image.new("RGB", (1, h))
    px = strip.load()
    for y in range(h):
        c = T.mix(top, bot, y / max(1, h - 1))
        px[0, y] = c
    img = strip.resize((w, h), Image.BILINEAR).convert("RGBA")

    # 左上柔光：给玻璃一点"可被模糊"的层次，否则纯渐变上看不出 blur
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse([-int(w * 0.25), -int(h * 0.45), int(w * 0.55), int(h * 0.55)],
              fill=(124, 92, 255, 26))
    d.ellipse([int(w * 0.55), int(h * 0.55), int(w * 1.15), int(h * 1.25)],
              fill=(56, 132, 255, 18))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    img.alpha_composite(glow)
    return img


# ---------------------------------------------------------------- 玻璃


def rounded_mask(size, radius):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1],
                                        radius=radius, fill=255)
    return m


def glassify(img, box, radius=T.GLASS_RADIUS, blur=T.GLASS_BLUR,
             tint=T.GLASS_BG, border=T.GLASS_BORDER,
             highlight=T.GLASS_HIGHLIGHT, shadow=T.GLASS_SHADOW,
             shadow_offset=8):
    """把 img 上的 box 区域渲染成一块玻璃卡片（就地修改）。"""
    x0, y0, x1, y1 = [int(v) for v in box]
    w, h = x1 - x0, y1 - y0
    if w < 4 or h < 4:
        return box

    # 1) 阴影
    if shadow and shadow[3] > 0:
        m = 18
        layer = Image.new("RGBA", (w + m * 2, h + m * 2), (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle(
            [m, m + shadow_offset, m + w, m + h + shadow_offset],
            radius=radius, fill=shadow)
        layer = layer.filter(ImageFilter.GaussianBlur(10))
        img.alpha_composite(layer, dest=(x0 - m, y0 - m))

    # 2) 背景模糊 + 白色薄纱
    region = img.crop(box).filter(ImageFilter.GaussianBlur(blur))
    veil = Image.new("RGBA", (w, h), tint)
    region = Image.alpha_composite(region, veil)
    img.paste(region, (x0, y0), rounded_mask((w, h), radius))

    # 3) 描边 + 顶部高光
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius,
                        outline=border, width=1)
    if highlight:
        d.line([radius * 0.7, 0.6, w - radius * 0.7, 0.6], fill=highlight, width=1)
    img.alpha_composite(ov, dest=(x0, y0))
    return box


def inset_panel(img, box, radius=12, fill=(255, 255, 255, 10),
                border=(255, 255, 255, 26)):
    """卡片内部的次级凹槽（表头、代码框、命令框）。"""
    x0, y0, x1, y1 = [int(v) for v in box]
    w, h = x1 - x0, y1 - y0
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=fill,
                        outline=border, width=1)
    img.alpha_composite(ov, dest=(x0, y0))


# ---------------------------------------------------------------- 文本


def text(img, xy, s, f, fill, anchor="la", spacing=0):
    """在 img 上写字；CJK 无需额外处理。"""
    d = ImageDraw.Draw(img)
    if spacing:
        d.text(xy, s, font=f, fill=fill, anchor=anchor, spacing=spacing)
    else:
        d.text(xy, s, font=f, fill=fill, anchor=anchor)


def text_w(s, f):
    return int(ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(s, font=f))


def ellipsis(s, f, max_w):
    """超宽截断为省略号。"""
    if text_w(s, f) <= max_w:
        return s
    while s and text_w(s + "…", f) > max_w:
        s = s[:-1]
    return s + "…"


# ---------------------------------------------------------------- 圆角填充


def fill_round(img, box, radius, fill, outline=None, width=1):
    x0, y0, x1, y1 = [int(v) for v in box]
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius,
                        fill=fill, outline=outline, width=width)
    img.alpha_composite(ov, dest=(x0, y0))


# ---------------------------------------------------------------- 按钮

KIND_PRIMARY = "primary"
KIND_SECONDARY = "secondary"
KIND_GHOST = "ghost"
KIND_LINK = "link"


class Button:
    """一个按钮的矩形 + 文案 + 视觉种类；enabled 由调用方按状态算。"""

    def __init__(self, key, label, rect, kind=KIND_GHOST, enabled=True,
                 icon=None, font_size=13, bold=False):
        self.key = key
        self.label = label
        self.rect = tuple(int(v) for v in rect)
        self.kind = kind
        self.enabled = enabled
        self.icon = icon
        self.font_size = font_size
        self.bold = bold

    def hit(self, x, y):
        x0, y0, x1, y1 = self.rect
        return self.enabled and x0 <= x <= x1 and y0 <= y <= y1

    def draw(self, img, hover=False):
        x0, y0, x1, y1 = self.rect
        f = T.font(self.font_size, self.bold)
        label = self.label

        if self.kind == KIND_LINK:
            col = T.PRIMARY_HOV if (hover and self.enabled) else T.PRIMARY
            if not self.enabled:
                col = T.TEXT_FAINT
            text(img, (x0, (y0 + y1) // 2), label, f, col + (255,), anchor="lm")
            return

        if self.kind == KIND_PRIMARY:
            base = T.PRIMARY
            fill_a = 255 if self.enabled else 72
            if hover and self.enabled:
                base = T.PRIMARY_HOV
            fill = base + (fill_a,)
            border = (255, 255, 255, 60 if self.enabled else 30)
            fg = (255, 255, 255, 255 if self.enabled else 130)
        elif self.kind == KIND_SECONDARY:
            fill = (255, 138, 128, 22 if self.enabled else 10)
            border = (255, 138, 128, 150 if self.enabled else 60)
            if hover and self.enabled:
                fill = (255, 138, 128, 40)
            fg = T.RED_TXT + (255 if self.enabled else 110,)
        else:  # ghost
            fill = (255, 255, 255, 24 if self.enabled else 10)
            if hover and self.enabled:
                fill = (255, 255, 255, 40)
            border = (255, 255, 255, 46 if self.enabled else 20)
            fg = T.TEXT + (255 if self.enabled else 105,)

        fill_round(img, self.rect, T.BTN_RADIUS, fill, border, 1)
        text(img, ((x0 + x1) // 2, (y0 + y1) // 2), label, f, fg,
             anchor="mm")


# ---------------------------------------------------------------- 灯


def lamp(img, cx, cy, color, d=10, glow=6, alpha=255, label_alpha=255):
    """状态灯：圆点 + 同色外发光。color=None 表示灰。"""
    layer = Image.new("RGBA", (d + glow * 4, d + glow * 4), (0, 0, 0, 0))
    c = d + glow * 2
    ld = ImageDraw.Draw(layer)
    if color is not None:
        ld.ellipse([glow * 2 - glow, glow * 2 - glow,
                    glow * 2 + d + glow, glow * 2 + d + glow],
                   fill=color + (int(alpha * 0.30),))
        layer = layer.filter(ImageFilter.GaussianBlur(glow))
        ld = ImageDraw.Draw(layer)
    ld.ellipse([glow * 2, glow * 2, glow * 2 + d - 1, glow * 2 + d - 1],
               fill=((color or T.COLOR_GRAY) + (alpha,)))
    img.alpha_composite(layer, dest=(int(cx - c), int(cy - c)))


# ---------------------------------------------------------------- 复选框 / 单选


def checkbox(img, box, checked, hover=False, enabled=True, half=False):
    x0, y0, x1, y1 = box
    if half:
        a = 255 if enabled else 110
        fill_round(img, box, 4, T.PRIMARY + (a,), (255, 255, 255, 70), 1)
        d = ImageDraw.Draw(img)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        d.line([cx - 4, cy, cx + 4, cy], fill=(255, 255, 255, a), width=2)
        return
    if checked:
        fill_round(img, box, 4, T.PRIMARY + (255 if enabled else 110,),
                   (255, 255, 255, 70), 1)
        d = ImageDraw.Draw(img)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        d.line([cx - 4, cy, cx - 1, cy + 3, cx + 4, cy - 3],
               fill=(255, 255, 255, 255 if enabled else 120), width=2, joint="curve")
    else:
        fill_round(img, box, 4,
                   (255, 255, 255, 30 if hover else 16),
                   (255, 255, 255, 90 if hover else 62), 1)


def radio(img, cx, cy, selected, hover=False, enabled=True, d=14):
    r = d / 2
    ov = Image.new("RGBA", (d + 6, d + 6), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    box = [3, 3, 3 + d - 1, 3 + d - 1]
    if selected:
        dr.ellipse(box, outline=T.PRIMARY + (255 if enabled else 120,), width=2)
        dr.ellipse([3 + d * 0.29, 3 + d * 0.29, 3 + d * 0.71, 3 + d * 0.71],
                   fill=T.PRIMARY + (255 if enabled else 120,))
    else:
        a = 96 if hover else 66
        dr.ellipse(box, outline=(255, 255, 255, a), width=2)
    img.alpha_composite(ov, dest=(int(cx - r - 3), int(cy - r - 3)))


def tick(img, cx, cy, color, w=2):
    """对勾：✓ 字形手工绘制（字体里没有也不会有豆腐块）。"""
    d = ImageDraw.Draw(img)
    d.line([cx - 5, cy, cx - 1, cy + 4, cx + 6, cy - 5], fill=color + (255,),
           width=w, joint="curve")


def dash(img, cx, cy, color=(255, 255, 255, 70), half=5):
    d = ImageDraw.Draw(img)
    d.line([cx - half, cy, cx + half, cy], fill=color + (255,) if len(color) == 3 else color,
           width=1)


# ---------------------------------------------------------------- Tooltip


def tooltip(img, anchor_xy, lines, max_w=320):
    """在 anchor 附近画一个玻璃 tooltip（自动避让窗口边缘）。"""
    f = T.font(12)
    pad_x, pad_y, lh = 10, 7, 17
    w = max(text_w(s, f) for s in lines) + pad_x * 2
    h = lh * len(lines) + pad_y * 2
    ax, ay = anchor_xy
    W, H = img.size
    x = min(max(8, ax + 12), W - w - 8)
    y = ay - h - 10
    if y < 8:
        y = ay + 14
    box = (x, y, x + w, y + h)
    glassify(img, box, radius=10, blur=0, tint=(24, 27, 34, 235),
             border=(255, 255, 255, 46), highlight=None, shadow=(0, 0, 0, 90))
    for i, s in enumerate(lines):
        text(img, (x + pad_x, y + pad_y + i * lh + lh // 2), s, f,
             T.TEXT_DIM + (255,), anchor="lm")


# ---------------------------------------------------------------- 弹窗


class GlassModal:
    """居中弹窗：主窗口 40% 黑遮罩 + 卡片直接呈现。

    Windows 上给 overrideredirect 窗口设 -alpha 会把窗口变成 layered window，
    与卡片的 per-pixel alpha 叠加后整体发灰（实测卡片被压到 ~15% 不透明度）。
    因此这里**不碰 -alpha**：遮罩由主窗口自己合成（app.begin_dim），
    淡入也由主窗口的遮罩从 0 → 40% 用 200ms 完成，视觉等价且跨 DPI 可靠。
    """

    def __init__(self, root, size, render, on_close=None, dim=0.40, on_action=None):
        self.root = root
        self.size = size
        self._render = render
        self.on_close = on_close
        self._action = on_action
        self.dim = dim
        self.win = None
        self.canvas = None
        self._photo = None
        self._img = None
        self._hit = []          # [(rect, key)]
        self._buttons = []      # [Button]
        self._hover = None

    # ---------- 生命周期 ----------
    def open(self):
        r = self.root
        r.update_idletasks()
        rx, ry = r.winfo_rootx(), r.winfo_rooty()
        rw, rh = r.winfo_width(), r.winfo_height()
        w, h = self.size
        self.win = tk.Toplevel(r)
        self.win.overrideredirect(True)
        self.win.geometry("%dx%d+%d+%d" % (w, h, rx + (rw - w) // 2, ry + (rh - h) // 2))
        self.win.configure(bg="#14171d")
        self.win.attributes("-topmost", True)

        self.canvas = tk.Canvas(self.win, width=w, height=h, bd=0,
                                highlightthickness=0, bg="#14171d")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_click)
        self.win.bind("<Escape>", lambda e: self.close())

        if self.dim > 0 and hasattr(r, "begin_dim"):
            r.begin_dim(self.dim)
        self.repaint()

    def close(self):
        if self.dim > 0 and hasattr(self.root, "end_dim"):
            self.root.end_dim()
        try:
            if self.win:
                self.win.destroy()
        except tk.TclError:
            pass
        self.win = None
        if self.on_close:
            self.on_close()

    # ---------- 渲染 ----------
    def repaint(self):
        if not self.win:
            return
        w, h = self.size
        img = Image.new("RGBA", (w, h), (26, 30, 38, 255))
        self._hit = []
        self._buttons = []
        self._render(img, (w, h), self)
        draw_card_frame(img, (w, h))
        out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        out.paste(img, (0, 0), rounded_mask((w, h), 18))
        self._img = out
        from PIL import ImageTk
        self._photo = ImageTk.PhotoImage(out)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")

    def add_button(self, btn):
        self._buttons.append(btn)
        return btn

    def resize(self, size):
        """换页时改尺寸并重新居中（多屏弹窗用）。"""
        self.size = size
        if not self.win:
            return
        r = self.root
        rx, ry = r.winfo_rootx(), r.winfo_rooty()
        rw, rh = r.winfo_width(), r.winfo_height()
        w, h = size
        self.win.geometry("%dx%d+%d+%d" % (w, h, rx + (rw - w) // 2, ry + (rh - h) // 2))
        self.canvas.configure(width=w, height=h)
        self.repaint()

    # ---------- 交互 ----------
    def _on_motion(self, e):
        hit = None
        for b in self._buttons:
            if b.hit(e.x, e.y):
                hit = ("btn", b.key)
                break
        if hit is None:
            for box, key in self._hit:
                if box[0] <= e.x <= box[2] and box[1] <= e.y <= box[3]:
                    hit = key
                    break
        if hit != self._hover:
            self._hover = hit
            try:
                self.canvas.configure(cursor="hand2" if hit else "arrow")
            except tk.TclError:
                return
            self.repaint()

    def _on_click(self, e):
        for b in self._buttons:
            if b.hit(e.x, e.y):
                if b.key == "__close__":
                    self.close()
                else:
                    self.on_action(b.key)
                return
        for box, key in self._hit:
            if box[0] <= e.x <= box[2] and box[1] <= e.y <= box[3]:
                self.on_action(key)
                return

    def on_action(self, key):
        if self._action:
            self._action(key)


def draw_card_frame(img, size, radius=18):
    """弹窗外框：只描 1px 内描边 + 顶部高光，不重填底色。

    重填会把整卡的不透明度从 255 压到 250，叠到主窗口遮罩上会显脏，
    所以这里 fill=None，交给 repaint() 的初始底色。
    """
    w, h = size
    fill_round(img, (0, 0, w - 1, h - 1), radius, None, (255, 255, 255, 52), 1)
    d = ImageDraw.Draw(img)
    d.line([radius, 1, w - 1 - radius, 1], fill=(255, 255, 255, 30), width=1)

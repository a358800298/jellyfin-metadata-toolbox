# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 v0.5 · 第 7 轮 · 液态玻璃设计令牌
=================================================
纯静态轮：本文件只有常量与纯函数，不做任何 I/O。

令牌数值来自《第 7 轮指令 · 液态玻璃视觉》第二节，逐字落位；
其后的「派生令牌」是为了渲染需要新增的，不改动指令值。
"""

import os
from functools import lru_cache

# ===== 液态玻璃令牌 =====
GLASS_BG        = (255, 255, 255, 18)      # 卡片底：白 7% 不透明
GLASS_BORDER    = (255, 255, 255, 40)      # 1px 内描边
GLASS_BLUR      = 24                       # 背景模糊半径 px
GLASS_RADIUS    = 16                       # 卡片圆角
GLASS_SHADOW    = (0, 0, 0, 60)            # 外阴影
GLASS_HIGHLIGHT = (255, 255, 255, 90)      # 顶部 1px 高光

# ===== 状态色（沿用 v0.4，不改）=====
COLOR_GREEN  = (76, 175, 80)
COLOR_GRAY   = (158, 158, 158)
COLOR_RED    = (244, 67, 54)
COLOR_YELLOW = (255, 193, 7)

# ===== 动效 =====
ANIM_FAST   = 120   # ms，按钮 hover
ANIM_NORMAL = 200   # ms，弹窗淡入
ANIM_SLOW   = 320   # ms，页面切换

# ===== 字体 =====
FONT_FAMILY = "Source Han Sans SC, Inter, Microsoft YaHei"
SIZE_TITLE  = 15    # 500
SIZE_BODY   = 13    # 400


# ============ 派生令牌（渲染用，不影响上面的指令值） ============

# 背景：深色渐变
BG_TOP    = "#1a1d24"
BG_BOTTOM = "#0f1115"

# 文字
TEXT       = (236, 239, 244)   # 正文 / 标题
TEXT_DIM   = (156, 165, 176)   # 次要说明
TEXT_FAINT = (108, 116, 128)   # 禁用 / 占位

# 主题色（主按钮、选中态）
PRIMARY       = (124, 92, 255)
PRIMARY_HOV   = (146, 118, 255)
PRIMARY_DIM   = (124, 92, 255, 46)

# 语义色（描边 / 文本用，比状态色更亮一档，保证深底对比度）
GREEN_TXT  = (129, 199, 132)
RED_TXT    = (255, 138, 128)
YELLOW_TXT = (255, 213, 79)
GRAY_TXT   = (158, 158, 158)

# 布局（1280×800 基准，超宽时内容区居中拉伸）
WIN_W, WIN_H     = 1280, 800
NAV_W            = 200
PAD              = 24
TOOLBAR_H        = 64
ROW_H            = 34
TABLE_HEAD_H     = 36
BTN_H            = 34
BTN_RADIUS       = 8

# 字体文件（Windows 优先思源黑体，回退雅黑）
_FONT_CANDIDATES = [
    (r"C:\Windows\Fonts\SourceHanSansSC-Regular.otf", r"C:\Windows\Fonts\SourceHanSansSC-Bold.otf"),
    (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc"),
    (r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simhei.ttf"),
]
MONO_CANDIDATES = [
    r"C:\Windows\Fonts\consola.ttf",
    r"C:\Windows\Fonts\cour.ttf",
]


def _pick(pairs):
    for p in pairs:
        if os.path.exists(p):
            return p
    return None


def font_path(bold=False):
    if bold:
        for _, b in _FONT_CANDIDATES:
            if os.path.exists(b):
                return b
    p = _pick([x[0] for x in _FONT_CANDIDATES])
    return p


@lru_cache(maxsize=128)
def font(size, bold=False):
    """PIL 字体句柄（带缓存）。缺失字体时回退 PIL 默认位图字体。"""
    from PIL import ImageFont
    path = font_path(bold)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


@lru_cache(maxsize=32)
def mono(size):
    from PIL import ImageFont
    p = _pick(MONO_CANDIDATES)
    if p:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return font(size)


def rgba(c, a):
    """(r,g,b) -> (r,g,b,a)；已是 4 元组则改 alpha。"""
    if len(c) == 4:
        return (c[0], c[1], c[2], a)
    return (c[0], c[1], c[2], a)


def mix(c1, c2, t):
    """线性混色，t=0 -> c1，t=1 -> c2。"""
    t = max(0.0, min(1.0, t))
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def lighten(c, t):
    return mix(c, (255, 255, 255), t)


def darken(c, t):
    return mix(c, (0, 0, 0), t)


def hex2rgb(s):
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))

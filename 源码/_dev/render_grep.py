# -*- coding: utf-8 -*-
"""把 grep 自检输出渲染成 PNG（第 9 节要求的自检截图）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
txt = open(os.path.join(BASE, "_dev", "grep_out8b.txt"), encoding="utf-8").read().splitlines()

f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 20)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 13)
f_cjk = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 14)   # Consolas 无 CJK，含中文的行换字体

PAD, LH = 26, 22
W = 1000
H = 92 + LH * len(txt) + 30
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)

d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((PAD, 16), "第 8 轮 6–10 段 · 第 9 节第 8 条 grep 自检", font=f_title, fill=(236, 239, 244))
d.text((PAD, 42), "%s  ·  python -m py_compile 全绿" % BASE, font=f_sub, fill=(140, 150, 162))

y = 84
for line in txt:
    if line.startswith("$"):
        col = (146, 118, 255)
    elif "无命中" in line:
        col = (129, 199, 132)
    elif "arm64" in line or "红线" in line or "TIMEOUT_ADB" in line:
        col = (255, 213, 79)
    elif line.strip() == "":
        col = (108, 116, 128)
    else:
        col = (196, 204, 214)
    d.text((PAD, y), line, font=(f_cjk if any(ord(c) > 127 for c in line) else f), fill=col)
    y += LH

out = os.path.join(BASE, "preview", "62-grep-selfcheck.png")
img.save(out)
print("saved", out, img.size)

# -*- coding: utf-8 -*-
"""第 8 轮收尾决议 · 验收图（preview/63-closure.png）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 20)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 13)

DECISIONS = [
    ("1", "入口切换：不执行段 10", "app.py 未动（md5 1563ce13… / mtime 14:41）；公共页五项排入第 9 轮第 1 段"),
    ("2a", "谷歌存量：配置保留、不丢弃", "translate_provider=google → 写 translate_mode=google，磁盘不被改成 phone"),
    ("2b", "谷歌落地：offline-phone", "启动引擎恒为 phone，零弹窗；确认框只在手点「切到谷歌」时出现"),
    ("2c", "段 9 弹窗逻辑不变", "确认才切+写盘、本会话不再弹；取消回退、不写盘"),
    ("3", "md5 基线更新", "e4370155c28efe72b542461b2930fcea（两份副本 diff 空，11317 字节）"),
]

TESTS = [
    ("T1", "首次启动无配置 → 落 offline-phone 并写盘"),
    ("T2", "旧字段 provider=google → 配置留 google，落地 offline-phone"),
    ("T3", "已有 translate_mode=google → 落地 offline-phone，磁盘零改写"),
    ("T4", "translate_mode=offline-pc → 原样落地（只降级 google）"),
    ("T5", "landing_mode 四值全表：只有 google 被降级"),
    ("T6", "GUI 启动：engine=phone、弹窗 0、无 _pending_google/_startup_consent"),
    ("T7", "手点谷歌 → 弹 1 个确认；取消 → engine=phone、磁盘仍 google"),
    ("T8", "确认 → engine=google 且写盘；回切不再弹（_google_ok=True）"),
]

W = 1180
H = 78 + len(DECISIONS) * 30 + 40 + len(TESTS) * 26 + 122
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((26, 12), "第 8 轮 · 收尾决议落实情况", font=f_title, fill=(236, 239, 244))
d.text((26, 40), "四条拍板逐条落地 · 自测 8 / 8 PASS（隔离 LOCALAPPDATA，未触碰真实配置）",
       font=f_sub, fill=(140, 150, 162))

y = 80
d.text((26, y), "决议落实", font=f_b, fill=(146, 118, 255))
y += 26
for no, item, ev in DECISIONS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((60, y), item, font=f_b, fill=(236, 239, 244))
    d.text((300, y), ev, font=f, fill=(168, 178, 190))
    d.text((W - 90, y), "已落实", font=f_b, fill=(129, 199, 132))
    y += 30

y += 10
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 18
d.text((26, y), "自测明细（_dev/test_landing.py）", font=f_b, fill=(146, 118, 255))
y += 26
for no, item in TESTS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((66, y), item, font=f, fill=(236, 239, 244))
    d.text((W - 90, y), "PASS", font=f_b, fill=(129, 199, 132))
    y += 26

y += 12
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
d.text((26, y), "本轮边界：未做公共页接线、未动 app.py、未开下载器。段 10 待公共页五项全绿后执行。",
       font=f, fill=(255, 213, 79))

out = os.path.join(BASE, "preview", "63-closure.png")
img.save(out)
print("saved", out)

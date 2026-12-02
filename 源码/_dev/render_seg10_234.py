# -*- coding: utf-8 -*-
"""第 10 轮 2–4/5 · 验收图（preview/84-seg10-234-accept.png）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 20)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 13)

ROWS = [
    ("1", "缺 sha256 / 为空 → 拒绝自动下载与安装，含绕过清单直调", "check_entry 拒 + 抛 SHA_MISSING"),
    ("2", "下载走系统代理；探活仍断代理，两者不混用", "注入 7897 验证 + grep"),
    ("3", "断点续传：206 续传 / 服务端 200 则从头覆盖 .part", "预置 1MB .part，两路均哈希一致"),
    ("4", "0 字节守卫：字节数=0 → 删目标+.part 并报错", "抛 ZERO_BYTES"),
    ("5", "sha256 比对大小写不敏感；篡 1 字节 → 删文件、拒绝执行", "大写通过 / SHA_MISMATCH"),
    ("6", "本地已备好且校验通过 → 直接用，不重复下载", "0.011s，未发任何请求"),
    ("7", "置灰反转：有网+有 sha 可用；离线无包 → 手动安装仍可点", "三态恒可点（94 图）"),
    ("8", "进度四段：下载% → 校验中 → 安装中 → 探活；后两段跑马灯", "96 / 97 图"),
    ("9", "取消仅下载阶段可用；取消后删 .part、按钮复位", "can_cancel=(T,F,F)（98 图）"),
    ("10", "只执行校验通过的官方 OllamaSetup.exe；无其他二进制", "install_pc 单调用点"),
    ("R1", "app.py 只做转发：38 行 / 1443 字节 未变", "md5 57c585ec47c67eb9…"),
    ("R2", "第 8 轮 9 条 + 第 9 轮 9 条 + 21 条回归全绿", "21 / 21 PASS"),
    ("R3", "ARM64 分支先 return（737 行），install_pc 在其后（867 行）", "红线 1 未颠倒"),
    ("R4", "校验失败一律拒绝执行，SHA/SIZE 不符实测不落执行", "A1 / A5"),
]

NOTE = [
    "附加：下载/校验/安装全跑独立线程；失败只标本部署态，不 raise、不连坐四灯",
    "附加：失败码文案 7 条齐全（NETWORK/IO/SHA_MISMATCH/SIZE_MISMATCH/ZERO_BYTES/CANCELLED/SHA_MISSING），手动指南常驻",
    "附加：真实 user_settings.json（195 字节 / 21:02）与 overview_done.json（1224 字节）本轮只读未改",
]

W = 1300
H = 78 + len(ROWS) * 26 + 30 + len(NOTE) * 22 + 60
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((26, 12), "第 10 轮 · 2–4/5 下载器接入部署器", font=f_title, fill=(236, 239, 244))
d.text((26, 40), "验收 10 条 + 红线 4 条 + 附加 3 条，全绿；下载器 14/14、本轮 10/10、回归 21/21",
       font=f_sub, fill=(140, 150, 162))

y = 78
for no, item, ev in ROWS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((80, y), item, font=f, fill=(236, 239, 244))
    d.text((806, y), "PASS", font=f_b, fill=(129, 199, 132))
    d.text((860, y), ev, font=f, fill=(168, 178, 190))
    y += 26

y += 10
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
for line in NOTE:
    d.text((26, y), line, font=f, fill=(255, 213, 79))
    y += 22

out = os.path.join(BASE, "preview", "84-seg10-234-accept.png")
img.save(out)
print("saved", out, img.size)

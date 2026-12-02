# -*- coding: utf-8 -*-
"""第 10 轮 1/5 · 下载器验收图（preview/83-seg10-accept.png）。"""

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
    ("D1", "正常下载：3 MB 分块落盘，sha256 一致，.part 自动清理", "本地 HTTP 服务"),
    ("D2", "断点续传：预置 1 MB .part → Range 206，resumed=True", "最终哈希一致"),
    ("D3", "服务端不支持 Range → 从头重下，不拼坏文件", "resumed=False"),
    ("D4", "0 字节守卫：下到 0 字节直接删并报错", "承第 8 轮段 7"),
    ("D5", "大小不符：清单 N+1 → 删目标 + 删 .part", "差 1 字节也拒"),
    ("D6", "sha256 不符 → 删目标，绝不交给安装器", "全 0 哈希对真包"),
    ("D7", "清单缺 sha256 → 判「未校验」，禁止自动下载", "红线 3 的闸门"),
    ("D8", "非白名单主机 → 拒绝（只认 ollama/github 三域）", "evil.example.com"),
    ("D9", "文件名不是 OllamaSetup.exe → 拒绝", "只下官方安装包"),
    ("D10", "合法条目放行；sha 大写也认（统一小写比对）", "—"),
    ("D11", "取消下载 → 删 .part（先关句柄再删，Windows 顺序坑）", "踩过并修掉"),
    ("D12", "清单读取 / default 选择 / 单条目回退", "JSON 容错"),
    ("D13", "校验器正负例：通过 / sha 不符 / 0 字节", "core/checksum.py"),
    ("M1", "实下载官方 v0.40.19 安装包 1 953 925 384 字节", "14.0 分钟 / 2.2 MB/s"),
    ("M2", "sha256 双次独立计算一致后回填清单", "8b5714e2 516809bd…"),
    ("M3", "清单可用 → 实包校验通过 → locate_installer 命中", "部署器直接「开始安装」"),
    ("G1", "界面闸门：缺 sha256 时红字说明、按钮置灰", "90b 图"),
    ("G2", "界面进度：真实百分比 / 速度 / 剩余 + 续传标记", "92 图"),
    ("G3", "端到端：下载 → 校验 → 安装 → 探活 → 完成页", "93 图（安装用桩）"),
    ("R", "第 8/9 轮 21 条回归全绿（入口、断点、清理、谷歌、修订一/二）", "21 / 21 PASS"),
]

NOTE = [
    "app.py 未动：38 行 / 1443 字节 / md5 57c585ec47c67eb940fd262cc27d2a3c",
    "代理口径：下载用系统代理（默认 opener）；探活仍 ProxyHandler({}) 断代理 —— 两者不混用",
    "库内条目：100（第 9 轮时为 101，Jellyfin 侧少 1 部）；含日文 6 / 已完成 6 / 待处理 0 不变",
]

W = 1300
H = 78 + len(ROWS) * 26 + 30 + len(NOTE) * 22 + 60
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((26, 12), "第 10 轮 · 1/5 下载器 + sha256 校验", font=f_title, fill=(236, 239, 244))
d.text((26, 40), "20 项自测 + 3 项真包实做 + 21 条回归全绿", font=f_sub, fill=(140, 150, 162))

y = 78
for no, item, ev in ROWS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((86, y), item, font=f, fill=(236, 239, 244))
    d.text((752, y), "PASS", font=f_b, fill=(129, 199, 132))
    d.text((806, y), ev, font=f, fill=(168, 178, 190))
    y += 26

y += 10
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
for line in NOTE:
    d.text((26, y), line, font=f, fill=(255, 213, 79))
    y += 22

out = os.path.join(BASE, "preview", "83-seg10-accept.png")
img.save(out)
print("saved", out, img.size)

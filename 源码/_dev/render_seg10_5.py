# -*- coding: utf-8 -*-
"""第 10 轮 5/5 · 封板验收图（preview/85-seg10-seal.png）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 21)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 13)
f_h = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 14)

DEGRADE = [
    ("网络不可达 / 超时", "判 NETWORK、保留已下 .part；失败页写「可续传」，手动指南常驻",
     "D1 掐在 74% 留 2.25MB → 续传 Range=bytes=2359296- → 哈希一致"),
    ("清单缺 sha256 / 空值", "check_entry 拒绝；主按钮转「手动安装」，点击只开指南、不执行",
     "D2 按钮=手动安装、指南=开、执行 0 次；D2b 不删用户文件"),
    ("sha256 / size 不符", "删 .part 与目标，提示重下或手动",
     "D3 抛 SHA_MISMATCH，目标与 .part 均不存在"),
    ("本地已备好且校验通过", "直接秒回，不发请求、不重复下载",
     "D4 0.015s，url 指向死端口也成功"),
    ("安装器执行失败", "保留已下载安装包；失败页摆出完整路径 + 手动指南",
     "D5 页面=3、路径上屏=True、回填 0 次（不写配置）"),
]

SEAL = [
    ("1", "段 4 验收 10 条 + 4 条红线全绿", "10/10 + 4/4（84 图）"),
    ("2", "第 8 轮 9 条 + 第 9 轮 9 条 + 切换 21 条复跑无回退", "21 / 21 PASS"),
    ("3", "app.py 逐字节未变（md5 + 行数 + 字节）", "38 行 / 1443 字节 / 57c585ec47c67eb…"),
    ("4", "端到端：真机下载+校验链路 + 受控全链路", "1.86GB 实测复验 8.2s 一致；E1 全链路"),
    ("5", "清单 sha256 来源与 verified_at 已标注、非猜测", "8b5714e25168… / 1953925384 / 2026-11-29"),
]

NOTE = [
    "真机说明：本轮真机跑的是「官方包下载 + 产品校验器复验」（1.86GB / 8.2s / 与清单一致）；",
    "          没有在真机执行安装（会改用户机器），安装分支由 E1 打入受控桩覆盖，如实标注。",
    "降级边界：任何失败只标本部署态，不 raise、不连坐四灯；失败路径零配置写入（实测 0 次）。",
    "回滚：新增 core/downloader.py、core/checksum.py、assets/ollama_manifest.json；改 widgets/deploy_dialog.py；",
    "      app.py 未碰（5.md 写的 core/installer_pc.py、pages/common.py 实际不存在/未改，按现状落地）。",
    "遗留：多版本管理与自动升级检测、封面页刮削接线（第 11 轮）、清单签名校验 —— 均不在本轮。",
]

W = 1420
H = 84 + 34 + len(DEGRADE) * 44 + 46 + 34 + len(SEAL) * 30 + 24 + len(NOTE) * 22 + 46
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 68], fill=(30, 34, 42))
d.text((26, 13), "第 10 轮 · 5/5 失败降级 + 封板", font=f_title, fill=(236, 239, 244))
d.text((26, 44), "降级 5 行 + 封板条件 5 条全绿；下载器 14/14、2–4 段 10/10、5/5 11/11、切换 21/21",
       font=f_sub, fill=(140, 150, 162))

y = 88
d.text((26, y), "一 · 失败降级（5.md 表格逐行落地）", font=f_h, fill=(146, 118, 255))
y += 34
for scene, behave, proof in DEGRADE:
    d.text((26, y), scene, font=f_b, fill=(236, 239, 244))
    d.text((196, y), behave, font=f, fill=(168, 178, 190))
    d.text((1040, y), "PASS", font=f_b, fill=(129, 199, 132))
    y += 19
    d.text((196, y), proof, font=f, fill=(120, 130, 145))
    y += 25
y += 34

d.text((26, y), "二 · 封板条件（缺一不可）", font=f_h, fill=(146, 118, 255))
y += 34
for no, cond, ev in SEAL:
    d.text((26, y), "条件 %s" % no, font=f_b, fill=(146, 118, 255))
    d.text((110, y), cond, font=f, fill=(236, 239, 244))
    d.text((790, y), "PASS", font=f_b, fill=(129, 199, 132))
    d.text((850, y), ev, font=f, fill=(168, 178, 190))
    y += 30

y += 10
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
for line in NOTE:
    d.text((26, y), line, font=f, fill=(255, 213, 79) if line.startswith("真机") else (150, 160, 172))
    y += 22

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "preview", "85-seg10-seal.png")
img.save(out)
print("saved", out, img.size)

# -*- coding: utf-8 -*-
"""第 9 轮 6/6 · 入口切换验收图（preview/82-switch-accept.png）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 20)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 13)
f_mono = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 12)

ROWS = [
    ("E1", "app.py 只做转发（无 ToolboxApp / run_step / kill_tree）", "38 行 / 1443 字节"),
    ("E2", "app_v04_backup.py 与旧现役逐字节一致", "1563ce13… / 58094 字节"),
    ("E3", "打包 spec 仍指向 app.py（入口名未变）", "Jellyfin工具箱.spec 未改"),
    ("E4", "打包路径 --_child 只跑脚本、不开 GUI", "模拟 frozen：7/7 PASS"),
    ("8-1", "四模式预检：phone/pc 放行、NAS 拒、谷歌代理门禁", "T1 四行符合预期"),
    ("8-2", "ARM64 先 return，install_pc 在其后（红线 1）", "静态核对分支顺序"),
    ("8-3", "0 字节源导出：报错且删目标", "T4"),
    ("8-4", "手机 34 条 / 1224 字节 → PC 断点导入", "T5"),
    ("8-5", "pc / nas 共用同一断点、google 独立", "T6"),
    ("8-6", "谷歌门禁：proxy=off 拒、proxy=ok 放行", "T2"),
    ("8-7", "调度真跑一次 PREVIEW", "rc = 0"),
    ("8-8", "ETA 兜底：无历史 40s/条（6 条 = 240s）", "T8"),
    ("8-9", "断点不进清理（保护名单）", "is_protected(overview_done)"),
    ("9-1…6", "自检隔离 / 模型口径 / 扫描 101·6·6·0 / 行替换 / 假番号 / 后端启停", "6/6 PASS"),
    ("9-7", "清理：断点白名单 + 目录守卫 + 三档", "7/7 PASS"),
    ("9-8", "谷歌：启动不弹、点切才弹、取消回退", "8/8 PASS"),
    ("9-9", "修订一 can_start/can_scan + 修订二 日志目录", "12/12 PASS"),
    ("R1", "模型只走 /api/tags，无模块裸探 11434", "裸 TCP：无"),
    ("R2", "overview_done / _google 在清理保护名单内", "默认库 2 个文件"),
    ("R3", "断点互斥：pc 与 nas 同一文件、google 独立", "3 个断点文件"),
    ("R4", "谷歌落地值恒为 offline-phone", "landing_mode(google)"),
]

EVID = [
    "1563ce133dd0ffef05f574ae8a54a0f4   app_v04_backup.py   58094 字节   mtime 2026-11-29 14:41:14",
    "57c585ec47c67eb940fd262cc27d2a3c   app.py              1443 字节   38 行，只做转发",
    "cmp 两文件在备份前逐字节一致；回滚 = cp app_v04_backup.py app.py",
]

W = 1300
H = 78 + len(ROWS) * 27 + 26 + len(EVID) * 22 + 74
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((26, 12), "第 9 轮 · 6/6 入口切换验收", font=f_title, fill=(236, 239, 244))
d.text((26, 40), "21 / 21 PASS · app.py 已切为纯入口，v0.4 原文件完整备份 · 第 9 轮封板",
       font=f_sub, fill=(140, 150, 162))

y = 78
for no, item, ev in ROWS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((92, y), item, font=f, fill=(236, 239, 244))
    d.text((712, y), "PASS", font=f_b, fill=(129, 199, 132))
    d.text((766, y), ev, font=f, fill=(168, 178, 190))
    y += 27

y += 10
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
d.text((26, y), "备份实证（修订三）", font=f_b, fill=(255, 193, 7))
y += 24
for line in EVID:
    d.text((26, y), line, font=f, fill=(168, 178, 190))
    y += 22

y += 8
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
d.text((26, y), "边界：未做下载器；真实配置与断点只读（mtime 21:02 / 1224 字节未变）；无残留 8080 / 进程。",
       font=f, fill=(255, 213, 79))

out = os.path.join(BASE, "preview", "82-switch-accept.png")
img.save(out)
print("saved", out, img.size)

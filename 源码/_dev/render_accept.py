# -*- coding: utf-8 -*-
"""把第 9 节 9 条验收结果渲染成 PNG。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 20)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 14)
f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 14)

ROWS = [
    ("1", "拔手机网线，只有手机灯灰，其余三灯正常", "PASS",
     "T1/T2：phone→off，backend/proxy/model 状态字节级不变"),
    ("2", "ARM64 分支全局搜 subprocess / install 调用", "PASS",
     "DeployGuide 类内 0 处；全项目唯一 install_pc( 在 _start_pc_install，前置 arch 判断"),
    ("3", "0 字节陷阱：造 0 字节源，导出应报错并删目标", "PASS",
     "CheckpointError 抛出 + 目标已删除；run_overview.sh 同步改判源/判目标"),
    ("4", "断点导入：手机 34 条导入 PC，条数校验 = 34", "PASS",
     "手机 1224 字节 / 34 条 → data\\overview_done.json 1224 字节 / 34 条"),
    ("5", "offline-pc 与 offline-nas 切换，断点不重翻", "PASS",
     "pc→nas→pc 三轮预览均「已完成 6 条 / 待处理 0 条」，同一文件同一 34 条"),
    ("6", "谷歌模式代理灯非绿时，翻译按钮禁用", "PASS",
     "preflight 拒绝 + 四个按钮全灰 + 红条提示（见 51-google-gate）"),
    ("7", "徽标递减、耗时随勾选变化", "PASS",
     "6→5→4 逐条递减；ETA 按历史平均，无历史 40 秒/条，0 勾选隐藏"),
    ("8", "grep requests|subprocess|open(.*'w' 逐条确认", "PASS",
     "见 62-grep-selfcheck.png 清单，全部为必要调用"),
    ("9", "app.py 未被修改", "PASS",
     "md5 1563ce133dd0ffef05f574ae8a54a0f4，mtime 2026-11-29 14:41（本轮未触碰）"),
]

W = 1180
LH = 30
H = 92 + LH * (len(ROWS) + 2) + 40
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((26, 14), "第 8 轮 · 第 9 节 9 条验收", font=f_title, fill=(236, 239, 244))
d.text((26, 40), "全部必过项 PASS · 证据见 preview/ 截图与 _dev 测试输出", font=f_sub,
       fill=(140, 150, 162))

y = 84
for no, item, res, ev in ROWS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((52, y), item, font=f_b, fill=(236, 239, 244))
    d.text((560, y), res, font=f_b, fill=(129, 199, 132))
    d.text((620, y), ev, font=f, fill=(168, 178, 190))
    y += LH

y += 8
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
d.text((26, y), "第 10 节：9 条全过 → 允许动 app.py。是否切换由你在交付说明末尾确认后执行。",
       font=f, fill=(255, 213, 79))

out = os.path.join(BASE, "preview", "61-acceptance.png")
img.save(out)
print("saved", out, img.size)

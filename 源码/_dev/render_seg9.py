# -*- coding: utf-8 -*-
"""第 9 轮段 1–5 验收图（preview/75-seg9-accept.png）。"""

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
    ("1", "自检不连坐：断手机只有手机项变黄", "PASS", "造态后只有 phone 变化，其余四项字节级一致；can_scan 仍 true"),
    ("2", "模型只认 /api/tags、本地探活断代理", "PASS", "新模块 0 处直连 11434；scanner 唯一 urllib 带 ProxyHandler({})"),
    ("3", "扫描口径 101 / 含日文 6 / 已完成 6 / 待处理 0", "PASS", "与第 8 轮 §3.2 真机输出一致（offline-pc）"),
    ("4", "扫描替换演示行、行带 ItemId、徽标同步", "PASS", "移除 1 条含日文断点 → 待处理 1，行含 id/ov/gaps，三处计数同源"),
    ("5", "假番号拒绝执行，不退化全量", "PASS", "resolve_ids('ZZZ-999') → [] + missing，界面弹「已拒绝执行」"),
    ("6", "后端未起→启动→就绪；已起→不重复启动", "PASS", "start 3.0s 就绪；二次 start how=already 0.00s"),
    ("7", "停后端只 kill 自己拉起的 PID", "PASS", "同进程 start→stop 只杀 1 个；跨进程 stop 杀 0 个，别人的后端不动"),
    ("8", "保存日志：脱敏、原子写、0 字节守卫", "PASS", "导出 4 文件 7.1KB；token 原文 0 处；空目录导出被拒并删目标"),
    ("9", "清理执行：断点 md5 不变、白名单外拒删", "PASS", "断点 md5 前后一致；C:\\Windows 拒删；含断点目录整目录跳过"),
]

RED = [
    ("app.py 一字未动", "md5 1563ce133dd0ffef05f574ae8a54a0f4，mtime 仍 11-29 14:41"),
    ("第 8 轮能力无回退", "四灯 / 部署器 / 断点 / 调度 / 徽标：GUI 回归 8/8，断点用例 8/8，清理日志 7/7"),
    ("断点永不进清理", "cleanup 白名单显式排除 overview_done*，目录递归前先扫保护文件"),
]

W = 1240
H = 78 + len(ROWS) * 30 + 30 + len(RED) * 28 + 96
img = Image.new("RGB", (W, H), (22, 25, 31))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 64], fill=(30, 34, 42))
d.text((26, 12), "第 9 轮 · 公共页五项验收（段 1–5）", font=f_title, fill=(236, 239, 244))
d.text((26, 40), "9 条全部 PASS · 第 6 段入口切换未执行（等你的验收确认）",
       font=f_sub, fill=(140, 150, 162))

y = 80
for no, item, res, ev in ROWS:
    d.text((26, y), no, font=f_b, fill=(146, 118, 255))
    d.text((52, y), item, font=f_b, fill=(236, 239, 244))
    d.text((600, y), res, font=f_b, fill=(129, 199, 132))
    d.text((660, y), ev, font=f, fill=(168, 178, 190))
    y += 30

y += 12
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
d.text((26, y), "红线复核", font=f_b, fill=(255, 193, 7))
y += 26
for name, ev in RED:
    d.text((26, y), name, font=f_b, fill=(236, 239, 244))
    d.text((230, y), ev, font=f, fill=(168, 178, 190))
    y += 28

y += 10
d.line([26, y, W - 26, y], fill=(60, 66, 78), width=1)
y += 14
d.text((26, y), "边界：未动 app.py、未做入口切换、未开下载器；扫描只读（不写 snapshot / 不写断点）。",
       font=f, fill=(255, 213, 79))

out = os.path.join(BASE, "preview", "75-seg9-accept.png")
img.save(out)
print("saved", out)

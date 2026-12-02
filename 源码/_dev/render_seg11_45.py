# -*- coding: utf-8 -*-
"""第 11 轮 4–5 段 · 验收与封板核查图（preview/87-seg11-45-accept.png）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

FD = r"C:\Windows\Fonts"
f_title = ImageFont.truetype(os.path.join(FD, "msyhbd.ttc"), 21)
f_sub = ImageFont.truetype(os.path.join(FD, "msyh.ttc"), 13)
f = ImageFont.truetype(os.path.join(FD, "msyh.ttc"), 12)
f_b = ImageFont.truetype(os.path.join(FD, "msyhbd.ttc"), 12)
f_h = ImageFont.truetype(os.path.join(FD, "msyhbd.ttc"), 13)
f_big = ImageFont.truetype(os.path.join(FD, "msyhbd.ttc"), 24)

GREEN = (129, 199, 132)
YELLOW = (255, 202, 87)
RED = (239, 130, 130)
PURPLE = (124, 92, 255)
DIM = (120, 132, 148)
TXT = (196, 204, 216)
HEAD = (200, 210, 225)

GROUPS = [
    ("一 · 4.md 验收 14 条（31 条机器判定全绿）", "14 / 14", [
        ("1", "番号解析只转调 guess_number，scraper 内零 re.compile", "10 样本一致", GREEN),
        ("2", "抓外网走系统代理 / 写本地恒断，两套不混", "系统代理 3 项", GREEN),
        ("3", "0 字节 + Content-Length + 头签名三道守卫", "坏图 3 类全删", GREEN),
        ("4", "主源失败切备用；仅 CANCELLED 直接断不降级", "取消后备用源 0 请求", GREEN),
        ("5", "候选番号对不上 → NOT_FOUND，不拿别的片充数", "不猜不模糊搜", GREEN),
        ("6", "批量并发 ≤4；8 条 6 成 2 失不连坐", "峰值并发 4", GREEN),
        ("7", "多条候选不写盘；「全部用首选」需点两次", "首点不生效", GREEN),
        ("8", "同名 EXISTS_SKIP；替换只有一处显式 true 入口", "md5 未变", GREEN),
        ("9", "已有主图不上传；手改字段不动；写前先 GET", "图片 POST=0", GREEN),
        ("10", "清单接 state[rows]，ItemId+番号精确命中", "单条路由 400 会回落", GREEN),
        ("11", "五段进度；写回段跑马灯不造假百分比", "marquee@第4段", GREEN),
        ("12", "四原因码文案 + 「手动上传」任何阶段常驻", "8 空格缩进=无条件", GREEN),
        ("13", "失败页第四键「重试下载」，沿用 .part 续传", "resumed=True", GREEN),
        ("14", "三条独立 daemon 线程；坏输入不抛；不连坐四灯", "selftest 快照一致", GREEN),
    ]),
    ("二 · 红线 4 条", "4 / 4", [
        ("Z1", "app.py 38 行 / 1443 字节 / md5 57c585ec… 逐字节未变", "48 小时未动", GREEN),
        ("Z2", "只抓图与文本；cover 唯一 startfile 只打固定海报目录", "零执行点", GREEN),
        ("Z3", "改动面 = 3 新增 + 2 修改，app.py 不在其中", "5 个文件", GREEN),
        ("Z4", "状态码 8 档齐全（含 MULTI / EXISTS_SKIP）", "OK…EXISTS_SKIP", GREEN),
        ("Z5", "真实配置/断点只读；测试全用临时 posters 目录", "零污染", GREEN),
    ]),
    ("三 · 5.md 失败降级表", "6 / 6", [
        ("T1", "全源网络不可达：元数据保留、状态降级不崩", "NETWORK / meta 保留", GREEN),
        ("T2", "坏图删干净并切下一图源，无 .part 残留", "第 2 源成功", GREEN),
        ("T3", "写回失败不阻断：本地海报留在 posters\\ 供手动上传", "文件在", GREEN),
        ("T4", "字段没写成就不传图（GET→构造→提交，不落半截）", "图片 POST=0", GREEN),
        ("T5", "取消：CANCELLED，.part 与目标都不留", "残留 0", GREEN),
        ("T6", "结果明细直接给出手动出口，不锁死用户", "含「手动上传」", GREEN),
    ]),
    ("四 · 封板五条件", "3 满足 · 1 部分 · 1 未满足", [
        ("1", "4.md 14 条 + 4 条红线全绿", "满足", GREEN),
        ("2", "第 8/9/10 轮复跑无回退（21+9+14+34+31+10+11）", "满足", GREEN),
        ("3", "app.py 逐字节未变（md5 + 38 行 / 1443 字节）", "满足", GREEN),
        ("4", "真机端到端：元数据写回→复验→还原全通；封面被服务端 500 挡住",
         "部分（封面未完成）", YELLOW),
        ("5", "assets/scraper_sources.json 各源 base_url + verified_at 已标注",
         "未满足（无真实源）", RED),
    ]),
]

REGRESS = [
    ("verify_switch.py（第 8+9 轮 + 切换）", "21 / 21", "E1–E4 · 8-1…8-9 · 9-1…9-9 · R1–R4"),
    ("test_seg11.py（1–3 段）", "34 / 34", "A1–A7 / B1–B6 / C1–C2 / D1 / E1–E4 / F1–F7 / G / H"),
    ("test_seg11_45.py（4–5 段）", "31 / 31", "S1–S14 + T1–T6 + Z1–Z5"),
    ("test_downloader.py", "14 / 14", "T1–T13 + 校验器正负例"),
    ("test_seg10_234.py", "10 / 10", "第 10 轮 4.md 十条"),
    ("test_seg10_5.py", "11 / 11", "D1–D5b / E1 / S2–S5"),
    ("e2e_real.py（真实库 91CM-107）", "3 / 4", "抓取✓ 元数据写回✓ 还原✓ 封面✗（服务端 500）"),
]

NOTE = [
    "本轮补的两处真缺口（都是 4.md/5.md 要求、但 1–3 段没做到）：",
    "  · 封面页没有「手动上传」常驻入口 → 底栏加链接 + ManualDialog（列本地路径/打开海报目录）。",
    "  · 写回顺序原先是「先传图、后写字段」，字段失败会留下半截条目 → 改成先写字段，失败就不动图。",
    "真机接口口径（实测，已写进代码注释）：",
    "  · GET /Items/{id} 在这台 12.4.0 上直接 400，只认 GET /Items?Ids= → get_item 做成两跳。",
    "  · POST /Items/{id} 是**整体替换**元数据：只带部分字段会把没带的字段清空（我探测时踩过，已还原）。",
    "  · 图片接口对任何图片都 500（1×1 PNG 亦然；空 body 反而 204）→ 判定为服务端图片处理不可用。",
    "真机验证过程中对 91CM-107 的改动已全部还原并复验：名称/简介/Genres/主图 均与操作前一致。",
    "结论：条件 1–3 满足，条件 4 部分（封面写回未完成），条件 5 未满足 → 第 11 轮不封板。",
]

data_h = 108 + 40
for _, _, items in GROUPS:
    data_h += 34 + len(items) * 30 + 10
H = data_h + 40 + 34 + len(REGRESS) * 30 + 24 + 34 + len(NOTE) * 22 + 44
W = 1180

img = Image.new("RGBA", (W, H), (17, 20, 26, 255))
d = ImageDraw.Draw(img)


def fit(txt, font, maxw):
    """按像素宽度截断，避免描述压到右侧证据列。"""
    if d.textlength(txt, font=font) <= maxw:
        return txt
    while txt and d.textlength(txt + "…", font=font) > maxw:
        txt = txt[:-1]
    return txt + "…"

d.text((26, 22), "第 11 轮 4–5 段 · 验收与封板核查", font=f_title, fill=(238, 241, 246))
d.text((26, 54), "4.md 14 条 + 4 条红线 + 5.md 降级表全绿；真机元数据写回走通并还原；"
                 "封面写回被服务端 500 挡住，源清单仍为空 —— 不封板",
       font=f_sub, fill=(150, 160, 175))
d.text((W - 26, 28), "31 / 31", font=f_big, fill=GREEN, anchor="ra")
d.line((26, 86, W - 26, 86), fill=(255, 255, 255, 30), width=1)

y = 106
for title, score, items in GROUPS:
    d.text((26, y), title, font=f_h, fill=HEAD)
    col = GREEN if score in ("14 / 14", "4 / 4", "6 / 6") else YELLOW if "部分" in score else RED
    d.text((W - 26, y), score, font=f_b, fill=col, anchor="ra")
    y += 26
    for key, desc, ev, c in items:
        d.text((40, y), key, font=f_b, fill=PURPLE)
        d.text((84, y), fit(desc, f, W - 84 - 350), font=f, fill=TXT)
        d.text((W - 26, y), ev, font=f, fill=c, anchor="ra")
        y += 30
    y += 8

d.line((26, y + 4, W - 26, y + 4), fill=(255, 255, 255, 26), width=1)
y += 22
d.text((26, y), "五 · 回归（本轮改动后全量复跑）", font=f_h, fill=HEAD)
y += 28
for name, score, detail in REGRESS:
    d.text((40, y), name, font=f_b, fill=(226, 232, 240))
    d.text((330, y), score, font=f_b,
           fill=GREEN if score.startswith(("21", "34", "31", "14", "10", "11")) else YELLOW)
    d.text((430, y), detail, font=f, fill=DIM)
    y += 30

y += 14
d.line((26, y, W - 26, y), fill=(255, 255, 255, 26), width=1)
y += 18
d.text((26, y), "六 · 偏差与如实说明", font=f_h, fill=HEAD)
y += 26
for s in NOTE:
    d.text((26, y), s, font=f, fill=(150, 160, 175) if s.startswith("  ") else (178, 188, 200))
    y += 22

img = img.crop((0, 0, W, min(H, y + 34)))
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "preview", "87-seg11-45-accept.png")
img.convert("RGB").save(out)
print("saved", out, img.size)

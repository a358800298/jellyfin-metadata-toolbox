# -*- coding: utf-8 -*-
"""第 11 轮 1–3 段 · 验收图（preview/86-seg11-accept.png）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont

f_title = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 21)
f_sub = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 13)
f = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 12)
f_b = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 12)
f_h = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 13)

GROUPS = [
    ("A · 番号 / 源 / 代理（2.md）", "7 / 7", [
        ("A1", "番号解析复用 translate 同一条正则，scraper 内无第二处 re.compile", "9 样本一致"),
        ("A5", "主源 NOT_FOUND → 自动降级备用源", "source=backup / OK"),
        ("A6", "单源超时判 NETWORK 并切下一源", "3.1s 切到 backup"),
        ("A4", "外网走系统代理 / no_proxy 断 / 写本地断", "两套口径分开"),
    ]),
    ("B · 海报三重守卫 + 原子落盘（2.md）", "6 / 6", [
        ("B1", "0 字节 → ZERO_BYTES，.part 与目标都不留", "残留 0"),
        ("B2", "落盘字节 != Content-Length（截断）→ ZERO_BYTES", "声明 4006 / 实收 2003"),
        ("B3", "头签名非 JPEG/PNG/WEBP → ZERO_BYTES", "坏图不落盘"),
        ("B5", "同名已存在 → EXISTS_SKIP，字节零变化", "md5 一致"),
    ]),
    ("C · 多候选不擅自挑（红线 3）", "2 / 2", [
        ("C1", "命中 2 条 → MULTI，不写盘、不发图请求", "落盘 0"),
        ("C2", "用户选第 2 条 → 用该条标题与年份", "版本二 / 2021"),
    ]),
    ("D · 取消（2.md）", "1 / 1", [
        ("D1", "cancel_flag → CANCELLED，无 .part 残留", "残留 0"),
    ]),
    ("E · 写回 Jellyfin（2.md）", "4 / 4", [
        ("E1", "已有主图 → EXISTS_SKIP，一个字节都不上传", "图片请求 0"),
        ("E2", "无主图 → 上传 Primary；Name 已有不改、Overview 空则写", "只补空值"),
        ("E3", "Genres 只加不减；People 已有则整体不动", "A→A,B"),
        ("E4", "写本地一律断代理（与外网抓取相反）", "proxies 全空"),
    ]),
    ("F · 封面页接线（3.md）", "7 / 7", [
        ("F2", "按钮五态：刮削已勾选 / 取消刮削 / 写回中… / 完成 / 重试失败项", "五态齐全"),
        ("F3", "五段进度 解析→元数据→海报→写回→完成；写回段跑马灯", "不造假百分比"),
        ("F4", "命中多条弹选择窗；不选 = 跳过该条", "pick=None 不写"),
        ("F6", "替换已有主图走二次确认，不静默覆盖", "ConfirmDialog"),
    ]),
    ("G · 红线（1.md）", "3 / 3", [
        ("G1", "app.py 38 行 / 1443 字节 / md5 57c585ec… 未动", "逐字节一致"),
        ("G2", "只抓图与文本，不下载/执行任何二进制", "无 subprocess"),
        ("G3", "不覆盖用户手改封面：默认跳过，覆盖须显式声明", "has_primary_image"),
    ]),
    ("H · 重试下载（3.md 清遗留）", "4 / 4", [
        ("H1", "仅 NETWORK / 0 字节 / size 不符 可用；安装失败不给", "四态判定"),
        ("H2", "失败页第四键，原三键与手动入口全保留", "四键齐全"),
        ("H3", "复用同一条 worker，沿用 .part 续传", "无第二套下载"),
        ("H4", "失败页回车 = 重试下载；Esc = 关闭", "键位已绑"),
    ]),
]

REGRESS = [
    ("第 11 轮验收", "34 / 34 PASS", "A1–A7 / B1–B6 / C1–C2 / D1 / E1–E4 / F1–F7 / G1–G3 / H1–H4"),
    ("第 8+9 轮 + 切换", "21 / 21 PASS", "E1–E4 · 8-1…8-9 · 9-1…9-6 · R1–R4"),
    ("第 9 轮公共页", "9 / 9 PASS", "自检/扫描/后端/日志/清理"),
    ("下载器单测", "14 / 14 PASS", "T1–T13 + 校验器正负例"),
    ("第 10 轮 2–4 段", "10 / 10 PASS", "4.md 十条"),
    ("第 10 轮 5/5", "11 / 11 PASS", "D1–D5b / E1 / S2–S5"),
]

NOTE = [
    "路径偏差：指令写 pages/cover.py「改」，但 CoverPage 原先在 pages/translate.py。",
    "  本轮新建 pages/cover.py 并把类迁过去；translate.py 只留常量兼容，不再有第二份实现。",
    "接口偏差：Jellyfin 图片接口收 raw body（multipart 会 415），改元数据官方接口是 POST /Items/{id}。",
    "  代码按实测口径写，PUT 作兜底；两处差异在源码注释与本文档都标了。",
    "枚举补全：2.md 的 status 里没有「多候选待选」，却又要求「返回候选列表给上层」——",
    "  新增 MULTI。不补它，上层只能二选一：擅自挑一条，或根本没有状态可判。",
    "刮削源：assets/scraper_sources.json 只给结构与命名规则，源条目留空即不参与。",
    "  程序不内置也不猜站点；未填时刮削返回 NOT_FOUND 并明说原因。",
    "数据事件：11-29 23:47 真实 overview_done.json 被写成 0 字节（34 条标记丢失）。",
    "  已从隔离副本恢复 34 条 / 1224 字节，并复跑全部回归确认不再被改动；overview_report.json 仍为空。",
]

data = [("一 · 验收（1–3 段共 34 条，全绿）", None)]
W = 1180
H = 108 + 40
for title, score, items in GROUPS:
    H += 34 + len(items) * 30 + 10
H += 40 + 34 + len(REGRESS) * 30 + 20 + 34 + len(NOTE) * 22 + 40

img = Image.new("RGBA", (W, H), (17, 20, 26, 255))
d = ImageDraw.Draw(img)

d.text((26, 24), "第 11 轮 1–3 段 · 封面页刮削接线", font=f_title, fill=(238, 241, 246))
d.text((26, 56), "按番号抓海报与元数据 → 落盘 posters/ → 写回 Jellyfin；三段共 34 条验收全绿，前几轮回归无回退",
       font=f_sub, fill=(150, 160, 175))
d.text((W - 26, 30), "34 / 34", font=ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 26),
       fill=(129, 199, 132), anchor="ra")
d.line((26, 88, W - 26, 88), fill=(255, 255, 255, 30), width=1)

y = 108
for title, score, items in GROUPS:
    d.text((26, y), title, font=f_h, fill=(200, 210, 225))
    d.text((W - 26, y), score, font=f_b, fill=(129, 199, 132), anchor="ra")
    y += 26
    for key, desc, ev in items:
        d.text((40, y), key, font=f_b, fill=(124, 92, 255))
        d.text((92, y), desc, font=f, fill=(196, 204, 216))
        d.text((W - 26, y), ev, font=f, fill=(120, 132, 148), anchor="ra")
        y += 30
    y += 8

d.line((26, y + 4, W - 26, y + 4), fill=(255, 255, 255, 26), width=1)
y += 22
d.text((26, y), "二 · 回归（改动前后各一次，均无回退）", font=f_h, fill=(200, 210, 225))
y += 28
for name, score, detail in REGRESS:
    d.text((40, y), name, font=f_b, fill=(226, 232, 240))
    d.text((250, y), score, font=f_b, fill=(129, 199, 132))
    d.text((400, y), detail, font=f, fill=(120, 132, 148))
    y += 30

y += 14
d.line((26, y, W - 26, y), fill=(255, 255, 255, 26), width=1)
y += 18
d.text((26, y), "三 · 偏差与如实说明", font=f_h, fill=(200, 210, 225))
y += 26
for s in NOTE:
    d.text((26, y), s, font=f, fill=(150, 160, 175) if s.startswith("  ") else (178, 188, 200))
    y += 22

img = img.crop((0, 0, W, min(H, y + 36)))
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "preview", "86-seg11-accept.png")
img.convert("RGB").save(out)
print("saved", out, img.size)

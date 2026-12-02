# -*- coding: utf-8 -*-
"""第 11 轮 真源迁移 / 封板 / 打包 一页核查图。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1240, 840
BG = (18, 20, 26)
CARD = (26, 29, 37)
TXT = (232, 236, 244)
DIM = (150, 158, 172)
FAINT = (110, 118, 132)
GREEN = (63, 185, 120)
YELLOW = (240, 190, 70)
BLUE = (92, 156, 255)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)


def F(sz, bold=False):
    for name in (("msyhbd.ttc", "msyh.ttc") if bold else ("msyh.ttc",)):
        for base in (r"C:\Windows\Fonts\\",):
            p = base + name
            try:
                return ImageFont.truetype(p, sz)
            except Exception:
                continue
    return ImageFont.load_default()


def fit(t, f, maxw):
    if d.textlength(t, font=f) <= maxw:
        return t
    while t and d.textlength(t + "…", font=f) > maxw:
        t = t[:-1]
    return t + "…"


d.text((46, 34), "第 11 轮 · 真源迁移 → 封板 → 打包", font=F(26, True), fill=TXT)
d.text((46, 74), "旧版源就地取证（只读）· 真机端到端 · 121 条回归 · 打包后干净环境冒烟",
       font=F(13), fill=DIM)

SECTIONS = [
    ("一、旧版源取证（不是猜的）", [
        ("配置", "D:\\metatube\\cfg_local.json → http://192.168.0.8:8080（自建后端）", BLUE),
        ("配置", "cfg_new.json / mt_config_final.json → https://metatube-server.hf.space/", BLUE),
        ("代码", "batch_scrape.py 无写死站点：走 Jellyfin RemoteSearch → Apply，抓取在 Go 二进制里", BLUE),
        ("库", "metatube.db 38 条缓存：FANZA 37 / DAHLIA 1 → 实际干活的是 FANZA", BLUE),
        ("可达", "本机内置后端：搜索/详情/主图全 200（简介 799 字、主图 281320 字节）", GREEN),
        ("可达", "公共镜像：仅 JAV321 通，简介/类型为空；FANZA 500、JavBus 404", YELLOW),
    ]),
    ("二、真机端到端（真实库 ds-share 12.4.0）", [
        ("抓取", "CAWD-876 → OK，源 metatube-local，简介 799 字 / 4 类型 / 149 分钟", GREEN),
        ("落盘", "posters/CAWD-876-poster.jpg · 281320 字节 · 头 ffd8ffdb", GREEN),
        ("写回A", "Overview 0→799 字、Genres 1→10；已有主图 EXISTS_SKIP；Name 未动", GREEN),
        ("写回B", "91CM-108 scratch：元数据写成功；封面上传 HTTP 500", YELLOW),
        ("还原", "A/B 均整条写回原值 + DELETE 主图，复验四项一致（外部独立复核同）", GREEN),
        ("封面", "该服务端对任何图片都 500（1×1 PNG 也一样）→ 如实标注，桩服务覆盖分支", YELLOW),
    ]),
    ("三、封板五条件 + 回归 + 打包", [
        ("条件5", "两个源均迁移自旧版，verified_at=2026-11-30 已标注", GREEN),
        ("条件4", "真源抓取+落盘+元数据写回+还原真机全通；封面按约定如实标注", GREEN),
        ("回归", "21 + 34 + 31 + 14 + 10 + 11 = 121 条，全绿", GREEN),
        ("红线", "app.py 38 行 / 1443 字节 / md5 57c585ec… 逐字节未动", GREEN),
        ("打包", "onefile 48,450,746 字节；--_child 分发 + install_https_support 保活", GREEN),
        ("冒烟", "干净 LOCALAPPDATA：源 2 条在包内、后端自启、SSNI-667 抓取 OK（42267 字节）", GREEN),
    ]),
]

y = 116
for title, rows in SECTIONS:
    box_h = 34 + 26 * len(rows) + 10
    d.rounded_rectangle((40, y, W - 40, y + box_h), radius=10, fill=CARD)
    d.text((60, y + 12), title, font=F(15, True), fill=TXT)
    yy = y + 44
    for tag, text, col in rows:
        d.rounded_rectangle((60, yy - 1, 60 + 54, yy + 17), radius=4, fill=col + (0,) if False else col)
        d.text((60 + 27 - d.textlength(tag, font=F(11)) / 2, yy + 1), tag, font=F(11),
               fill=(16, 20, 26))
        d.text((60 + 68, yy), fit(text, F(12), W - 200), font=F(12), fill=TXT)
        yy += 26
    y += box_h + 16

d.text((46, H - 44), "证据：preview/112-e2e-real-poster.jpg · 114-packaged-gui.png · _dev/child_smoke.json",
       font=F(11), fill=FAINT)
img.save(str(ROOT / "preview" / "115-r11-board.png"))
print("saved", ROOT / "preview" / "115-r11-board.png")

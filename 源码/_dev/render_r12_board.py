# -*- coding: utf-8 -*-
"""第 12 轮 2–4 段（构建流水线 / 总回归 / 验收封板）一页核查图。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W = 1240
BG = (18, 20, 26)
CARD = (26, 29, 37)
TXT = (232, 236, 244)
DIM = (150, 158, 172)
FAINT = (110, 118, 132)
GREEN = (63, 185, 120)
YELLOW = (240, 190, 70)
BLUE = (92, 156, 255)

SECTIONS = [
    ("一、一条命令构建（build.bat / build.sh，实测各跑通）", [
        ("顺序", "clean → PyInstaller(spec) → 产物断言 → 冒烟 → dist-r12\\；日志 logs\\build_YYYYMMDD.log", BLUE),
        ("钉死", "codex Python 3.12.14 + PyInstaller 6.22.3；版本不符直接退出，不碰系统 Python", BLUE),
        ("路径", "spec 由 SPEC 自身位置推导；全相对路径，零 D:\\ 与本机用户名", BLUE),
        ("后端", "metatube-server 47,316,992 字节入库 backend/，sha256 e306bf62…，换机无需外部下载", BLUE),
        ("断言", "PYZ 内模块名被压缩 → 用 pyi-archive_viewer -r -l 列目录表再查（core.pyexec / paths / 后端 / 源清单）", BLUE),
        ("实测", "build.bat 两次 + build.sh 一次，均 5/5 冒烟通过；产物 49,512,432 字节", GREEN),
    ]),
    ("二、121 条总回归（run_all.py --smoke）", [
        ("21", "verify_switch —— 第 8+9 轮 + 切换", GREEN),
        ("34", "test_seg11 —— 第 11 轮 1–3 段", GREEN),
        ("31", "test_seg11_45 —— 第 11 轮 4–5 段", GREEN),
        ("14", "test_downloader —— 第 10 轮下载器", GREEN),
        ("10+11", "test_seg10_234 / test_seg10_5 —— 第 10 轮", GREEN),
        ("红线", "app.py 38 行 / 1443 字节 / md5 57c585ec… 逐字节未动", GREEN),
        ("冒烟", "干净 LOCALAPPDATA 五项：分发 / 源 2 条 / 后端 8080 / SSNI-667 真抓 / GUI 起窗", GREEN),
    ]),
    ("三、段 4 验收 7 条（逐条勾）", [
        ("1", "一条命令可复现构建，换机不依赖本机路径 —— build.bat + build.sh 双入口实测", GREEN),
        ("2", "spec 入口 app.py 不动，datas / hiddenimports 齐全（共用 _spec_common.py）", GREEN),
        ("3", "两件管道保活：core.pyexec 与 paths 在产物目录表内（grep 实证）", GREEN),
        ("4", "121 条全绿 + app.py md5 未动", GREEN),
        ("5", "干净环境冒烟五项全过", GREEN),
        ("6", "出厂即真源（2 条带 verified_at），删源/空源降级手动不崩", GREEN),
        ("7", "产物不含凭据：真实 token 已从 steps_config 与随包脚本清除，改读运行时配置", GREEN),
    ]),
    ("四、本轮发现并修掉的缺陷（不是新功能）", [
        ("凭据", "steps_config.json 与 5 个随包脚本内嵌真实 Jellyfin token → 清除，改从 user_settings / 环境变量读", YELLOW),
        ("断言", "verify_switch E3 锁单引号写法，spec 改双引号即误报 → 改为按入口文件名判定", YELLOW),
        ("冒烟", "onefile 窗口属于 bootloader 子进程，按 pid 判归属永远找不到 → 改按进程映像路径匹配", YELLOW),
        ("冒烟", "pyexec 会重写 sys.argv，取不到 --_child → 改用 sys.orig_argv 取证", YELLOW),
        ("换源", "源清单只读包内副本，用户改源必须重打包 → 加运行时覆盖（%LOCALAPPDATA%\\JellyfinToolbox\\scraper_sources.json）", YELLOW),
        ("批处理", "中文注释导致 cmd 解析错乱、整条构建失败 → build.bat 改纯 ASCII，中文文件名用通配符解析", YELLOW),
    ]),
]


def F(sz, bold=False):
    name = "msyhbd.ttc" if bold else "msyh.ttc"
    try:
        return ImageFont.truetype(r"C:\Windows\Fonts" + "\\" + name, sz)
    except Exception:
        return ImageFont.load_default()


# 先算高度
H = 116 + sum(34 + 26 * len(rows) + 10 + 16 for _, rows in SECTIONS) + 56
img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)


def fit(t, f, maxw):
    if d.textlength(t, font=f) <= maxw:
        return t
    while t and d.textlength(t + "…", font=f) > maxw:
        t = t[:-1]
    return t + "…"


d.text((46, 34), "第 12 轮 2–4 段 · 构建流水线 → 总回归 → 验收封板", font=F(26, True), fill=TXT)
d.text((46, 74), "把段 1 的手工打包固化成一条命令；121 条总账 + 干净环境冒烟五项；v0.5 收口",
       font=F(13), fill=DIM)

y = 116
for title, rows in SECTIONS:
    box_h = 34 + 26 * len(rows) + 10
    d.rounded_rectangle((40, y, W - 40, y + box_h), radius=10, fill=CARD)
    d.text((60, y + 12), title, font=F(15, True), fill=TXT)
    yy = y + 44
    for tag, text, col in rows:
        tw = d.textlength(tag, font=F(11))
        bwd = max(54, tw + 22)
        d.rounded_rectangle((60, yy - 1, 60 + bwd, yy + 17), radius=4, fill=col)
        d.text((60 + bwd / 2 - tw / 2, yy + 1), tag, font=F(11), fill=(16, 20, 26))
        d.text((60 + bwd + 14, yy), fit(text, F(12), W - 200 - bwd), font=F(12), fill=TXT)
        yy += 26
    y += box_h + 16

d.text((46, H - 40),
       "证据：logs/build_20261130.log · run_all.py 总账输出 · _dev/smoke_exe.py · dist-r12/Jellyfin工具箱.exe",
       font=F(11), fill=FAINT)
out = ROOT / "preview" / "116-r12-board.png"
img.save(str(out))
print("saved", out, img.size)

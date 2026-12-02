# -*- coding: utf-8 -*-
"""
内置离线模型部署器 · NAS / PC 两条路径（第 8 轮 · 段 4 / 段 5 接线）
=====================================================================
NAS：生成 compose → 用户粘贴部署 → 真探 http://IP:11434/api/tags 判三态。
PC ：detect_arch() → x64/unknown 走 install_pc() 静默装 → 探服务；
     arm64 → DeployGuide(arm=True) 只弹窗与切模式，**不碰任何安装命令**（红线 1）。

与第 7 轮静态桩的差别：
  · PC 安装目录固定为 Ollama 官方默认 %LOCALAPPDATA%\\Programs\\Ollama（段 5），
    不再自选盘符 —— 附 3 §7 的 D:\\JellyfinToolbox\\runtime\\ollama 被段 5 覆盖。
  · 安装进度、NAS 验证结果全部来自真实探测，右上角「调试」下拉已移除。
  · 完成页回填 ollama_url / translate_mode 后通知主窗口切引擎、刷模型灯。
"""

import os
import threading
import time
from pathlib import Path

import theme as T
from core import checksum
from core import downloader
from core import installer
from widgets import glass as G
from widgets.glass import Button

BRANDS = [("群晖", "/volume1/docker/ollama"),
          ("威联通", "/share/Container/ollama"),
          ("绿联", "/volume1/docker/ollama"),
          ("其他", "/opt/ollama")]

BRAND_STEPS = {
    "群晖": "Container Manager → 项目 → 新增 → 粘贴 → 部署",
    "威联通": "Container Station → 应用程序 → 创建",
    "绿联": "Docker → 项目 → 新建 → 粘贴 → 部署",
    "其他": "任意 Docker 环境 → 新建 compose 项目 → 粘贴 → 部署",
}

MODEL_TAG = "qwen2.5:1.5b"

# 第 10 轮 3/5：失败码 → 可读文案。键与 core.checksum 的原因码一一对应，
# 界面只查这张表，不在各个分支里各写一句中文（否则同一个码两种说法）。
FAIL_TEXT = {
    "NETWORK": "网络失败，可重试或手动安装",
    "IO": "读写失败，可重试或手动安装",
    "SHA_MISMATCH": "文件校验不通过，已删除；重新下载或手动安装",
    "SIZE_MISMATCH": "文件大小不符，已删除；重新下载或手动安装",
    "ZERO_BYTES": "下载到 0 字节，已删除；重新下载或手动安装",
    "CANCELLED": "已取消下载",
    "SHA_MISSING": "清单未含校验值，已转手动安装",
}

# 进度页四段（3.md：下载 → 校验 → 安装 → 完成）
PC_STEPS = ["下载安装包", "校验 sha256", "静默安装", "启动服务 / 探活"]


def fail_text(code, extra=""):
    base = FAIL_TEXT.get(code or "", extra or "安装未完成")
    if extra and code in FAIL_TEXT and extra not in base:
        return "%s（%s）" % (base, extra)
    return base


def compose_text(ip, brand):
    vol = dict(BRANDS)[brand]
    return (
        "# TODO 第8轮锁版本：image 待锁定 digest\n"
        "services:\n"
        "  ollama:\n"
        "    image: ollama/ollama:latest\n"
        "    container_name: ollama\n"
        "    restart: unless-stopped\n"
        "    ports:\n"
        '      - "%s:11434:11434"\n'
        "    volumes:\n"
        "      - %s:/root/.ollama\n" % (ip, vol)
    )


class DeployDialog(object):
    def __init__(self, root, mode="nas", on_done=None, on_engine=None,
                 on_open_deploy=None):
        self.root = root
        self.mode = mode              # "nas" / "pc"
        self.on_done = on_done        # (mode, ollama_url, model_count)
        self.on_engine = on_engine    # (engine_key) 切换引擎，不关窗
        self.on_open_deploy = on_open_deploy   # ARM64 切 NAS 后打开 NAS 部署
        self.screen = 0
        self.addr = ""
        self.addr_test = ""           # "" / "checking" / "ok" / "fail"
        self.addr_models = 0
        self.addr_edit = False
        self.fill_url = ""
        self.brand = "群晖"
        self.copied = False
        self.modal = None

        # ---- 真实状态（段 4 / 段 5）
        self.arch = installer.detect_arch()
        self.target_dir = installer.default_install_dir()
        self.installer_path = None
        self.searched = []
        self.pc_stage = 0            # 0 未开始 / 1 定位 / 2 安装 / 3 启动 / 4 探活
        self.pc_log = []
        self.pc_msg = ""
        self.pc_ok = False
        self.model_count = 0
        self._cancel = threading.Event()
        self._worker = None
        # ---- 第 10 轮：安装包下载（清单 → 下载 → sha256 校验）
        self.dl_st = {"ok": False, "reason": "未读取清单", "version": None, "entry": {}}
        self.dl = {}                 # 下载进度：phase / pct / got / total / speed / eta / msg
        self.dl_job = None
        self.dl_msg = ""
        self.dl_code = ""            # 失败原因码，失败页文案按它查表（3.md）
        self.part_kept = False       # 网络类失败：.part 留着可续传（5.md 降级表）
        self.marquee = 0.0           # 不确定态跑马灯相位 0..1，只在校验/安装阶段转
        self._anim_id = None
        self.verify = ""             # NAS 验证态："" / "checking" / "fail" / "nomodel" / "ready"
        self.done_lines = []

    # ------------------------------------------------------------ 生命周期
    def open(self):
        if self.mode == "pc":
            self.installer_path, self.searched = installer.locate_installer()
            # 清单只读一次：sha256 缺失 → dl_st["ok"]=False → 按钮禁用转手动指南（红线 3）
            self.dl_st = downloader.status()
        self.modal = G.GlassModal(self.root, self._size(), render=self._render,
                                  on_action=self._action, on_close=None)
        self.modal.open()
        # 自绘界面没有 Entry，地址框靠键盘事件自己收字符。
        # 只绑 canvas：绑到 Toplevel 会和 canvas 各收一次，字符会被打两遍。
        try:
            c = self.modal.canvas
            c.bind("<Key>", self._on_key)
            c.bind("<Button-1>", lambda e: c.focus_set(), add="+")
            c.focus_set()
        except Exception:
            pass

    def _on_key(self, e):
        # 第 11 轮：失败页回车 = 重试下载（焦点在「重试下载」时不等同于点它，
        # 但这一页只有这一个确定性动作，直接绑定不会误触）；Esc 由 GlassModal 关窗。
        if self.mode == "pc" and self.screen == 3 and self._can_retry():
            ks = e.keysym
            if ks in ("Return", "KP_Enter"):
                self._retry_download()
            return
        if self.mode != "nas" or self.screen != 0:
            return
        ks = e.keysym
        if ks == "BackSpace":
            self.addr = self.addr[:-1]
        elif ks in ("Return", "KP_Enter"):
            if self.addr:
                self._test_addr()
            return
        elif ks.lower() == "v" and (e.state & 0x4):
            try:
                txt = self.root.clipboard_get()
            except Exception:
                txt = ""
            self.addr += "".join(c for c in str(txt) if c.isdigit() or c == ".")
        elif e.char and (e.char.isdigit() or e.char == "."):
            self.addr += e.char
        else:
            return
        self.addr = self.addr[:39]
        self.addr_test = ""
        self.addr_edit = True
        self._repaint()

    def _size(self):
        if self.mode == "pc":
            return {0: (620, 330), 1: (720, 505), 2: (520, 360), 3: (560, 330)}[self.screen]
        return {0: (560, 340), 1: (760, 545), 2: (620, 392), 3: (520, 340)}[self.screen]

    def _goto(self, screen):
        self.screen = screen
        self.modal.resize(self._size())

    # ------------------------------------------------------------ 通用片段
    def _head(self, img, size, title, sub=None):
        w = size[0]
        G.text(img, (28, 26), title, T.font(16, True), T.TEXT + (255,))
        if sub:
            G.text(img, (28, 52), sub, T.font(11), T.TEXT_DIM + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)

    def _field(self, img, box, value, placeholder=None, mono=False, focused=False):
        G.fill_round(img, box, 8, (255, 255, 255, 14),
                     (124, 92, 255, 150) if focused else (255, 255, 255, 46), 1)
        f = T.mono(12) if mono else T.font(12)
        if value:
            G.text(img, (box[0] + 12, (box[1] + box[3]) // 2), value, f, T.TEXT + (255,), anchor="lm")
        else:
            G.text(img, (box[0] + 12, (box[1] + box[3]) // 2), placeholder or "", f,
                   T.TEXT_FAINT + (255,), anchor="lm")

    def _dropdown(self, img, box, value):
        G.fill_round(img, box, 8, (255, 255, 255, 14), (255, 255, 255, 46), 1)
        G.text(img, (box[0] + 12, (box[1] + box[3]) // 2), value, T.font(12),
               T.TEXT + (255,), anchor="lm")
        cx, cy = box[2] - 16, (box[1] + box[3]) // 2
        d = G.ImageDraw.Draw(img)
        d.line([cx - 4, cy - 2, cx, cy + 2, cx + 4, cy - 2], fill=T.TEXT_DIM + (255,), width=2)

    def _btn(self, img, key, label, rect, kind=G.KIND_GHOST, enabled=True, hover=None):
        b = Button(key, label, rect, kind, enabled)
        b.draw(img, hover == ("btn", key))
        self.modal.add_button(b)
        return b

    def _bottom_buttons(self, img, size, specs, hover):
        """specs: [(key,label,kind,enabled)]，从右往左排。"""
        y = size[1] - 26 - T.BTN_H
        right = size[0] - 28
        for key, label, kind, en in reversed(specs):
            w = max(88, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 34)
            self._btn(img, key, label, (right - w, y, right, y + T.BTN_H), kind, en, hover)
            right -= w + 10

    def _hits(self, rects):
        for box, key in rects:
            self.modal._hit.append((box, key))

    # ------------------------------------------------------------ 渲染分发
    def _render(self, img, size, modal):
        hover = getattr(modal, "_hover", None)
        if self.mode == "pc":
            if self.screen == 0:
                self._pc_dir(img, size, hover)
            elif self.screen == 1:
                self._pc_progress(img, size, hover)
            elif self.screen == 2:
                self._done(img, size, hover)
            else:
                self._pc_fail(img, size, hover)
        else:
            if self.screen == 0:
                self._nas_addr(img, size, hover)
            elif self.screen == 1:
                self._nas_compose(img, size, hover)
            elif self.screen == 2:
                self._nas_verify(img, size, hover)
            else:
                self._done(img, size, hover)

    # ------------------------------------------------------------ NAS · 弹窗 1
    def _nas_addr(self, img, size, hover):
        w, h = size
        self._head(img, size, "部署到 NAS · 填地址",
                   "软件只生成配置并验证连接，不登录 NAS、不远程执行命令。")

        G.text(img, (28, 96), "NAS 地址", T.font(11), T.TEXT_DIM + (255,))
        abox = (28, 114, 366, 148)
        self._field(img, abox, self.addr, "192.168.0.100",
                    focused=hover == ("addr",) or self.addr_edit)
        self._hits([(abox, ("addr",))])

        G.text(img, (382, 96), "端口", T.font(11), T.TEXT_DIM + (255,))
        pbox = (382, 114, 532, 148)
        self._field(img, pbox, "11434")
        self._hits([(pbox, ("port",))])

        G.text(img, (28, 160), "请填 NAS 的内网 IP，不要填公网地址", T.font(11),
               T.TEXT_FAINT + (255,))
        G.text(img, (28, 180), "点地址框后直接键盘输入；只接受数字与小数点", T.font(11),
               T.TEXT_FAINT + (255,))

        if self.addr_test == "checking":
            G.text(img, (28, 208), "正在探测 http://%s:11434/api/tags …" % self.addr,
                   T.font(11), T.TEXT_DIM + (255,))
        elif self.addr_test == "ok":
            G.text(img, (28, 208), "11434 已响应（%d 个模型）" % self.addr_models,
                   T.font(11), T.GREEN_TXT + (255,))
        elif self.addr_test == "fail":
            G.text(img, (28, 208), "11434 未响应 —— 正常，说明 NAS 上还没跑 Ollama，请继续下一步",
                   T.font(11), T.YELLOW_TXT + (255,))
            G.text(img, (28, 226), "（不判失败、不阻断流程）", T.font(10), T.TEXT_FAINT + (255,))

        has_addr = bool(self.addr)
        self._bottom_buttons(img, size, [
            ("deploy_cancel", "取消", G.KIND_GHOST, True),
            ("nas_step2", "生成配置，下一步", G.KIND_PRIMARY, has_addr),
            ("nas_test", "测试连接", G.KIND_GHOST, has_addr and self.addr_test != "checking"),
        ], hover)

    # ------------------------------------------------------------ NAS · 主界面
    def _nas_compose(self, img, size, hover):
        w, h = size
        self._head(img, size, "部署到 NAS · 第 1 步：在 NAS 上创建容器",
                   "把下面的 compose 粘到 NAS 的项目里；端口必须是内网 IP，禁止 0.0.0.0。")

        G.text(img, (28, 96), "品牌", T.font(11), T.TEXT_DIM + (255,))
        dbox = (68, 88, 208, 122)
        self._dropdown(img, dbox, self.brand)
        self._hits([(dbox, ("brand",))])

        G.text(img, (224, 96), "模型卷", T.font(11), T.TEXT_DIM + (255,))
        G.text(img, (224, 114), dict(BRANDS)[self.brand], T.mono(11), T.TEXT_DIM + (255,))

        # YAML 只读框
        ybox = (28, 138, w - 28, h - 196)
        G.inset_panel(img, ybox, radius=10, fill=(0, 0, 0, 70), border=(255, 255, 255, 34))
        fm = T.mono(11)
        y = ybox[1] + 12
        for line in compose_text(self.addr or "192.168.0.100", self.brand).splitlines():
            is_comment = line.lstrip().startswith("#")
            col = T.TEXT_FAINT if is_comment else T.TEXT
            # 注释里有中文，必须用中文字体，否则 Consolas 会出豆腐块
            G.text(img, (ybox[0] + 14, y), line, T.font(11) if is_comment else fm, col + (255,))
            y += 16

        # 部署说明
        G.text(img, (28, h - 168), "部署路径（%s）：%s" % (self.brand, BRAND_STEPS[self.brand]),
               T.font(11), T.TEXT_DIM + (255,))
        G.text(img, (28, h - 148), "建好后回到这里点「我已部署，测试连接」。",
               T.font(11), T.TEXT_FAINT + (255,))

        self._bottom_buttons(img, size, [
            ("nas_back", "上一步", G.KIND_GHOST, True),
            ("nas_copy", "已复制 ✓" if self.copied else "复制到剪贴板", G.KIND_GHOST, True),
            ("nas_guide", "打开部署说明", G.KIND_GHOST, True),
            ("nas_test2", "我已部署，测试连接", G.KIND_PRIMARY, True),
        ], hover)

    # ------------------------------------------------------------ NAS · 弹窗 2
    def _nas_verify(self, img, size, hover):
        w, h = size
        self._head(img, size, "部署到 NAS · 第 2 步：验证连接",
                   "探测 http://%s:11434/api/tags" % (self.addr or "192.168.0.100"))

        if self.verify in ("", "checking"):
            G.text(img, (28, 136), "正在验证 …" if self.verify == "checking" else "尚未验证",
                   T.font(13), T.TEXT_DIM + (255,))
            G.text(img, (28, 160), "验证只发一次 GET，不登录 NAS、不执行远程命令",
                   T.font(11), T.TEXT_FAINT + (255,))
            self._bottom_buttons(img, size, [
                ("deploy_cancel", "取消", G.KIND_GHOST, True),
                ("nas_verify_now", "重新验证", G.KIND_PRIMARY, self.verify != "checking"),
                ("nas_back", "返回上一步", G.KIND_GHOST, True),
            ], hover)

        elif self.verify == "fail":
            G.text(img, (28, 136), "连接失败，请确认容器已启动、端口已映射", T.font(13),
                   T.RED_TXT + (255,))
            G.text(img, (28, 160), "常见原因：容器未运行 / 端口未映射 / IP 填成了网关地址",
                   T.font(11), T.TEXT_FAINT + (255,))
            self._bottom_buttons(img, size, [
                ("deploy_cancel", "取消", G.KIND_GHOST, True),
                ("nas_verify_now", "重试", G.KIND_PRIMARY, True),
                ("nas_back", "返回上一步", G.KIND_GHOST, True),
            ], hover)

        elif self.verify == "nomodel":
            G.text(img, (28, 136), "Ollama 已运行，但 %s 未安装" % MODEL_TAG, T.font(13),
                   T.YELLOW_TXT + (255,))
            G.text(img, (28, 160), "在 NAS 的 SSH 终端或 Container Manager 的终端里执行下面这句：",
                   T.font(11), T.TEXT_DIM + (255,))
            cbox = (28, 182, w - 28, 216)
            G.inset_panel(img, cbox, radius=8, fill=(0, 0, 0, 80), border=(255, 255, 255, 34))
            G.text(img, (cbox[0] + 12, (cbox[1] + cbox[3]) // 2),
                   "docker exec ollama ollama pull %s" % MODEL_TAG, T.mono(11),
                   T.TEXT + (255,), anchor="lm")
            self._bottom_buttons(img, size, [
                ("deploy_cancel", "取消", G.KIND_GHOST, True),
                ("nas_copycmd", "已复制 ✓" if self.copied else "复制命令", G.KIND_GHOST, True),
                ("nas_verify_now", "重新验证", G.KIND_GHOST, True),
                ("nas_finish", "模型已拉取，完成部署", G.KIND_PRIMARY, True),
            ], hover)

        else:
            G.text(img, (28, 136), "连接成功，模型 %s 已就绪" % MODEL_TAG, T.font(13),
                   T.GREEN_TXT + (255,))
            G.text(img, (28, 160), "模型共 %d 个，直接进入完成页 →" % self.model_count,
                   T.font(11), T.TEXT_FAINT + (255,))
            self._bottom_buttons(img, size, [
                ("deploy_cancel", "取消", G.KIND_GHOST, True),
                ("nas_finish", "完成部署", G.KIND_PRIMARY, True),
            ], hover)

    # ------------------------------------------------------------ PC · 目录
    def _pc_dir(self, img, size, hover):
        w, h = size
        self._head(img, size, "部署到 PC · 安装 Ollama 运行时",
                   "只装运行时，不打包模型权重；装完自动探活并回填 127.0.0.1:11434。")

        G.text(img, (28, 96), "架构", T.font(11), T.TEXT_DIM + (255,))
        arch_txt = {"x64": "x64 · 可自动安装",
                    "unknown": "未识别 · 按 x64 处理（宁保守）",
                    "arm64": "ARM64 · 不做本地安装，将弹窗推荐 NAS"}[self.arch]
        G.text(img, (74, 96), arch_txt, T.font(11),
               (T.RED_TXT if self.arch == "arm64" else T.TEXT) + (255,))

        G.text(img, (28, 124), "安装目录（固定）", T.font(11), T.TEXT_DIM + (255,))
        G.fill_round(img, (28, 142, w - 28, 176), 8, (255, 255, 255, 10),
                     (255, 255, 255, 34), 1)
        G.text(img, (40, 159), self.target_dir, T.mono(11), T.TEXT_DIM + (255,), anchor="lm")
        G.text(img, (28, 184), "Ollama 官方默认目录，不再自选盘符：自定义目录会让升级与卸载踩坑",
               T.font(10), T.TEXT_FAINT + (255,))

        G.text(img, (28, 210), "安装包", T.font(11), T.TEXT_DIM + (255,))
        if self.installer_path:
            G.text(img, (74, 210), os.path.basename(self.installer_path), T.font(11),
                   T.TEXT + (255,))
            G.text(img, (28, 230), G.ellipsis(self.installer_path, T.font(10), w - 56),
                   T.font(10), T.TEXT_FAINT + (255,))
            G.text(img, (28, 250), "本地已有：先校验 sha256，通过才执行；不符会删掉重下",
                   T.font(10), T.TEXT_FAINT + (255,))
        elif self.dl_st.get("ok"):
            # 第 10 轮：本地没有 → 走官方源下载（清单可用才允许）
            ent = self.dl_st.get("entry") or {}
            G.text(img, (74, 210), "本地未找到 · 可下载 %s" % (self.dl_st.get("version") or ""),
                   T.font(11), T.TEXT + (255,))
            G.text(img, (28, 230), "官方源 %s 字节 · 下完先校验 sha256 %s… 再装"
                   % (ent.get("size") or "?", str(ent.get("sha256") or "")[:12]),
                   T.font(10), T.TEXT_FAINT + (255,))
            G.text(img, (28, 250), "下载走系统代理；断线可续传，取消会删掉半截文件",
                   T.font(10), T.TEXT_FAINT + (255,))
        else:
            G.text(img, (74, 210), "未找到 OllamaSetup.exe", T.font(11), T.RED_TXT + (255,))
            G.text(img, (28, 230), G.ellipsis("自动下载已禁用：%s" % (self.dl_st.get("reason") or ""),
                                              T.font(10), w - 56),
                   T.font(10), T.RED_TXT + (255,))
            G.text(img, (28, 250), "按手动指南装一遍即可，装好回来点「重新检测」",
                   T.font(10), T.TEXT_FAINT + (255,))

        # 按钮五态 + 置灰反转（3.md）：主按钮恒可点，只是语义与动作随状态变。
        # 旧逻辑「本地无包就置灰」会让离线用户彻底没有出口，这里一律保留可点。
        label, en = self._pc_primary()
        self._bottom_buttons(img, size, [
            ("deploy_cancel", "取消", G.KIND_GHOST, True),
            ("pc_guide", "手动安装指南", G.KIND_GHOST, True),
            ("pc_install", label, G.KIND_PRIMARY, en),
        ], hover)

    def _pc_primary(self):
        """目录页主按钮（3.md 五态里的三个落地态）：恒可点，按状态换文案。

        「下载中…／校验中…／安装中…」三态发生在进度页，不在这里。
        返回 (label, enabled)；enabled 恒 True —— 置灰反转就是为了不给死路。
        """
        if self.installer_path:
            return "开始安装", True
        if self.dl_st.get("ok"):
            return "下载并安装", True
        return "手动安装", True

    def _can_cancel(self):
        """取消只在下载进行中可用（3.md 第 9 条）；校验/安装阶段不可中断。"""
        return self.pc_stage == 1 and self.dl.get("phase") == "download"

    # ------------------------------------------------------------ PC · 进度
    def _pc_progress(self, img, size, hover):
        w, h = size
        running = self.pc_stage < 4
        stage_cn = {1: "下载中", 2: "校验中", 3: "安装中"}.get(self.pc_stage, "安装中")
        self._head(img, size, "部署到 PC · %s" % stage_cn,
                   r"下载 → 校验 → 安装 → 探活；全过程写 logs\deploy.log。")

        y = 94
        for i, name in enumerate(PC_STEPS):
            marquee = False
            if self.pc_stage > i + 1:
                pct, st_txt, col = 1.0, "完成", T.GREEN_TXT
            elif self.pc_stage == i + 1:
                col = T.PRIMARY_HOV
                if i == 0:
                    # 下载段给真实百分比；本地已有包时这段会被判「完成」，不会走到这里
                    if self.dl.get("phase") == "download":
                        pct = min(self.dl.get("pct", 0.0) / 100.0, 1.0)
                        st_txt = "下载 %d%%" % int(self.dl.get("pct", 0.0))
                    else:
                        pct, st_txt = 0.0, "准备中"
                else:
                    # 校验 / 安装：不造假百分比，走跑马灯（3.md）
                    pct, st_txt, marquee = 0.0, ("校验中…" if i == 1 else "安装中…"), True
            else:
                pct, st_txt, col = 0.0, "等待", T.TEXT_FAINT
            G.text(img, (28, y), name, T.font(11), col + (255,))
            G.text(img, (w - 28, y), st_txt, T.font(10), T.TEXT_FAINT + (255,), anchor="ra")
            y += 18
            bx = (28, y, w - 28, y + 6)
            G.fill_round(img, bx, 3, (255, 255, 255, 18), None, 0)
            if marquee:
                self._draw_marquee(img, bx)
            elif pct > 0:
                G.fill_round(img, (bx[0], bx[1], bx[0] + int((w - 56) * pct), bx[3]), 3,
                             T.PRIMARY + (235,), None, 0)
            y += 20

        # 校验/安装阶段驱动跑马灯；离开这两段它会自己停
        if self.pc_stage in (2, 3):
            self._anim_start()

        # ---- 安装包来源 / 下载详情（速度、剩余时间、校验阶段）
        src = self._dl_line()
        if src:
            G.text(img, (28, y + 2), G.ellipsis(src[0], T.font(10), w - 56), T.font(10),
                   (src[1] or T.TEXT_DIM) + (255,))

        lbox = (28, y + 22, w - 28, h - 74)
        G.inset_panel(img, lbox, radius=10, fill=(0, 0, 0, 76), border=(255, 255, 255, 32))
        G.text(img, (lbox[0] + 12, lbox[1] + 10), r"日志（logs\deploy.log）", T.font(10),
               T.TEXT_FAINT + (255,))
        lines = self.pc_log[-6:]
        for i, s in enumerate(lines):
            col = T.RED_TXT if ("失败" in s or "超时" in s or "取消" in s) else T.TEXT_DIM
            G.text(img, (lbox[0] + 12, lbox[1] + 30 + i * 16), G.ellipsis(s, T.font(10), w - 100),
                   T.font(10), col + (255,))

        # 取消仅下载阶段可用（3.md）；校验/安装阶段给禁用灰按钮，让用户看见但点不动
        can_cancel = self._can_cancel()
        # 顺序：上一步放最左，主按钮（取消下载）压最右 —— _bottom_buttons 从右往左排
        specs = [("pc_back", "上一步", G.KIND_GHOST, not running)]
        if running:
            specs.append(("pc_later", "后台继续", G.KIND_GHOST, True))
            specs.append(("pc_cancel_dl", "取消下载",
                          G.KIND_PRIMARY if can_cancel else G.KIND_GHOST, can_cancel))
        else:
            specs.append(("pc_later", "关闭", G.KIND_GHOST, True))
        self._bottom_buttons(img, size, specs, hover)

    def _draw_marquee(self, img, bx):
        """不确定态进度条：一段亮块来回扫，不冒充百分比。"""
        x0, y0, x1, y1 = bx
        span = x1 - x0
        bw = max(40, int(span * 0.26))
        pos = int((span - bw) * self.marquee)
        G.fill_round(img, (x0 + pos, y0, x0 + pos + bw, y1), 3, T.PRIMARY + (205,), None, 0)

    def _anim_start(self):
        if self._anim_id is None:
            self._anim_loop()

    def _anim_loop(self):
        # -1 是「正在跑」的哨兵：repaint 过程中会重入 _pc_progress → _anim_start，
        # 那时 _anim_id 已非 None，直接 return，否则递归到爆栈。
        self._anim_id = -1
        win = getattr(self.modal, "win", None) if self.modal else None
        if self.screen != 1 or self.pc_stage not in (2, 3) or not win:
            self._anim_id = None
            return
        self.marquee = (self.marquee + 0.045) % 1.0
        try:
            self.modal.repaint()
        except Exception:
            self._anim_id = None
            return
        try:
            self._anim_id = self.root.after(70, self._anim_loop)
        except Exception:
            self._anim_id = None

    # ------------------------------------------------------------ PC · 失败
    def _pc_fail(self, img, size, hover):
        w, h = size
        self._head(img, size, "部署到 PC · 未完成", None)
        G.text(img, (28, 96), self.pc_msg or fail_text(self.dl_code), T.font(13),
               T.RED_TXT + (255,))
        G.text(img, (28, 122), "可以按手动指南装一遍，回来点「重新检测」；已装的模型不会重下。",
               T.font(11), T.TEXT_DIM + (255,))
        can_retry = self._can_retry()
        # 5.md：失败态必须把手动入口与「已下载的安装包路径」直接摆出来，不把用户锁死。
        if self.installer_path and os.path.exists(self.installer_path):
            G.text(img, (28, 150), "安装包（可直接双击安装）", T.font(10), T.TEXT_DIM + (255,))
            G.text(img, (28, 166), G.ellipsis(self.installer_path, T.font(10), w - 56),
                   T.font(10), T.TEXT_FAINT + (255,))
            ly = 188
        elif can_retry:
            # 第 11 轮：不再让用户「关窗回目录页」多走一步 —— 就地重试，沿用同一 .part
            G.text(img, (28, 150), "已下载的部分已保留：点「重试下载」就地续传，不用关窗",
                   T.font(10), T.TEXT_FAINT + (255,))
            ly = 172
        elif self.dl_code == "NETWORK" or self.part_kept:
            G.text(img, (28, 150), "已下部分已保留：关掉本窗回目录页，点「下载并安装」即续传",
                   T.font(10), T.TEXT_FAINT + (255,))
            ly = 172
        else:
            G.text(img, (28, 150), "未保留安装包：按手动指南到官网下载", T.font(10),
                   T.TEXT_FAINT + (255,))
            ly = 172
        for s in self.pc_log[-2:]:
            G.text(img, (28, ly), G.ellipsis(s, T.font(10), w - 56), T.font(10),
                   T.TEXT_FAINT + (255,))
            ly += 16
        # 顺序从右往左排：主操作「重试下载」压最右，「重新检测」降为次要。
        # 安装器执行失败（dl_code 为空）时不显示重试下载 —— 那条只有「手动安装」+ 路径。
        specs = [("deploy_cancel", "关闭", G.KIND_GHOST, True),
                 ("pc_guide2", "手动安装指南", G.KIND_GHOST, True),
                 ("pc_retry", "重新检测",
                  G.KIND_GHOST if can_retry else G.KIND_PRIMARY, True)]
        if can_retry:
            specs.append(("pc_redl", "重试下载", G.KIND_PRIMARY, True))
        self._bottom_buttons(img, size, specs, hover)

    def _can_retry(self):
        """只有下载类失败才给「重试下载」：网断了/图坏了/大小不对都能续。

        安装器执行失败（dl_code 为空、installer_path 有值）不给 —— 那种要的是
        手动安装或看日志，重下安装包解决不了问题。
        """
        if self.installer_path and os.path.exists(self.installer_path):
            return False
        if not self.dl_st.get("ok"):
            return False                 # 清单不可用，重试也没源
        return self.dl_code in ("NETWORK", "ZERO_BYTES", "SIZE_MISMATCH") or self.part_kept

    def _retry_download(self):
        """就地重试：复用 downloader 的 .part 续传，不新写一条下载路径。"""
        if not self._can_retry():
            return
        # _start_pc_install 会清 _cancel / dl_code / pc_msg，再走同一条 worker：
        # 本地无包 → 直接进下载分支 → downloader 检测到 .part 就发 Range 续传。
        self._start_pc_install(note="用户点了「重试下载」（就地续传）")


    # ------------------------------------------------------------ 完成页
    def _done(self, img, size, hover):
        w, h = size
        G.text(img, (28, 26), "部署完成", T.font(16, True), T.TEXT + (255,))
        G.fill_round(img, (1, 78, w - 1, 79), 0, (255, 255, 255, 20), None, 0)

        lines = self.done_lines or ["模型已就绪"]
        y = 112
        for s in lines:
            G.lamp(img, 56, y, T.COLOR_GREEN, d=10, glow=5)
            G.text(img, (76, y), s, T.font(13), T.TEXT + (255,), anchor="lm")
            y += 40

        if self.model_count == 0:
            G.text(img, (28, y + 6), "%s 未安装，客户端一跑就会报模型缺失：" % MODEL_TAG,
                   T.font(11), T.YELLOW_TXT + (255,))
            cbox = (28, y + 26, w - 28, y + 58)
            G.inset_panel(img, cbox, radius=8, fill=(0, 0, 0, 80), border=(255, 255, 255, 34))
            cmd = installer.pull_command(MODEL_TAG) if self.mode == "pc" else \
                "docker exec ollama " + installer.pull_command(MODEL_TAG)
            G.text(img, (cbox[0] + 12, (cbox[1] + cbox[3]) // 2), cmd, T.mono(11),
                   T.TEXT + (255,), anchor="lm")
        else:
            G.text(img, (28, y + 8), "ollama_url = %s（共 %d 个模型）" % (self.fill_url, self.model_count),
                   T.font(11), T.TEXT_FAINT + (255,))

        self._bottom_buttons(img, size, [
            ("deploy_done", "知道了", G.KIND_PRIMARY, True),
        ], hover)

    # ------------------------------------------------------------ 交互
    def _action(self, key):
        if key == "deploy_cancel":
            self._cancel.set()
            self.modal.close()
        elif key == "addr":
            self.addr_edit = True
            self.modal.repaint()
        elif key == "nas_test":
            self._test_addr()
        elif key == "nas_step2":
            self._goto(1)
        elif key == "brand":
            i = [b[0] for b in BRANDS].index(self.brand)
            self.brand = BRANDS[(i + 1) % len(BRANDS)][0]
            self.modal.repaint()
        elif key == "nas_copy":
            self._clip(compose_text(self.addr or "192.168.0.100", self.brand), "nas_copy")
        elif key == "nas_copycmd":
            self._clip("docker exec ollama ollama pull %s" % MODEL_TAG, "nas_copycmd")
        elif key == "nas_guide":
            NoteDialog(self.root, "部署说明 · %s" % self.brand, [
                "创建路径：%s" % BRAND_STEPS[self.brand],
                "端口必须绑 %s:11434:11434，禁止 0.0.0.0" % (self.addr or "192.168.0.100"),
                "容器建好后回到本窗点「我已部署，测试连接」。",
            ]).open()
        elif key == "nas_test2":
            self._goto(2)
            self._verify()
        elif key == "nas_verify_now":
            self._verify()
        elif key == "nas_back":
            self._goto(1)
        elif key == "nas_finish":
            self._finish("nas")
        elif key == "pc_install":
            self._start_pc_install()
        elif key == "pc_guide":
            self._open_guide(arm=False)
        elif key == "pc_guide2":
            self._open_guide(arm=False)
        elif key == "pc_retry":
            self._pc_retry()
        elif key == "pc_redl":
            self._retry_download()
        elif key == "pc_back":
            self._goto(0)
        elif key == "pc_cancel_dl":
            # 只在下载阶段被点亮；取消后由 worker 的 CANCELLED 分支删 .part 并回目录页
            self._cancel.set()
            self.pc_log.append("%s 用户点了「取消下载」" % time.strftime("%H:%M:%S"))
            self._repaint()
        elif key == "pc_later":
            if self.pc_stage < 4:
                pass                 # 后台继续：只关窗，线程继续跑
            self.modal.close()
        elif key == "deploy_done":
            self.modal.close()
            if self.on_done:
                self.on_done(self.mode, self.ollama_url(), self.model_count)

    # ------------------------------------------------------------ 真实动作
    def ollama_url(self):
        return ("http://%s:11434" % self.addr) if self.mode == "nas" else \
            "http://127.0.0.1:11434"

    def _ui(self, fn):
        """把回调切回 Tk 主线程；窗口已关就丢弃。"""
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def _repaint(self):
        try:
            self.modal.repaint()
        except Exception:
            pass

    def _test_addr(self):
        """弹窗 1 的「测试连接」：只探一次 /api/tags，不通不判失败（附 3 §4）。"""
        if not self.addr:
            return
        self.addr_test = "checking"
        self._repaint()
        url = "http://%s:11434" % self.addr

        def work():
            ok, n = installer.probe_ollama(url, timeout=3)

            def done():
                self.addr_test = "ok" if ok else "fail"
                self.addr_models = n
                self._repaint()
            self._ui(done)

        threading.Thread(target=work, daemon=True, name="nas-test").start()

    def _verify(self):
        """弹窗 2：真判三态。通且有模型 → 直接完成页。"""
        if self.verify == "checking":
            return
        self.verify = "checking"
        self._repaint()
        url = "http://%s:11434" % self.addr

        def work():
            ok, n = installer.probe_ollama(url, timeout=3)

            def done():
                if not ok:
                    self.verify = "fail"
                elif n == 0:
                    self.verify = "nomodel"
                    self.model_count = 0
                else:
                    self.verify = "ready"
                    self.model_count = n
                    self._finish("nas")
                    return
                self._repaint()
            self._ui(done)

        threading.Thread(target=work, daemon=True, name="nas-verify").start()

    def _finish(self, mode):
        """回填 ollama_url / translate_mode，切引擎，进完成页。"""
        url = self.ollama_url()
        tm = "offline-nas" if mode == "nas" else "offline-pc"
        installer.backfill_settings(tm, url)
        if self.on_engine:
            self.on_engine("nas" if mode == "nas" else "pc")
        name = "NAS 离线" if mode == "nas" else "PC 离线"
        self.done_lines = ["模型已就绪", "已切换翻译引擎为「%s」" % name, "模型灯已转绿"]
        self.fill_url = url
        # PC 的完成页是 screen 2、失败页是 3；NAS 反过来。第 8 轮这里统一写 3，
        # 导致 PC 装成功后落到「未完成」（当时真机没装成过，一直没暴露）。
        self._goto(3 if mode == "nas" else 2)

    def _start_pc_install(self, note=""):
        # 红线 1：ARM64 分支只弹窗 + 切模式，这里直接分流，绝不往下走安装
        if self.arch == "arm64":
            self._open_guide(arm=True)
            return
        # 本地没有包：清单可用才允许「下载并安装」，否则直接转手动指南（红线 3）
        if not self.installer_path and not self.dl_st.get("ok"):
            self._open_guide(arm=False)
            return
        self._cancel.clear()          # 上一轮点过取消，Event 还是 set 状态，不清会立刻又被中断
        self.pc_stage = 1
        self.pc_log = []
        if note:
            self.pc_log.append("%s %s" % (time.strftime("%H:%M:%S"), note))
        self.pc_ok = False
        self.dl = {}
        self.dl_msg = ""
        self.dl_code = ""
        self.part_kept = False
        self.marquee = 0.0
        self._goto(1)
        installer.deploy_log("=== 开始 PC 部署：%s ===" % (self.installer_path or "需下载"))
        threading.Thread(target=self._pc_worker, daemon=True, name="pc-install").start()

    # ---- 第 10 轮：下载进度回调（worker → UI 线程）
    def _on_dl(self, p):
        self.dl = dict(self.dl, **(p or {}))
        self._repaint()

    def _dl_line(self):
        """进度页那一行：下载中给速度/剩余，校验时说明，下完给来源。"""
        d = self.dl or {}
        ph = d.get("phase")
        if ph == "download":
            eta = d.get("eta")
            if eta is None or eta < 0:
                eta_txt = "剩余时间待测"
            elif eta >= 60:
                eta_txt = "剩 %d 分" % (eta // 60)
            else:
                eta_txt = "剩 %d 秒" % eta
            return ("下载 %d%% · %s · %.2f MB/s · %s%s"
                    % (int(d.get("pct") or 0), d.get("msg") or "", d.get("speed") or 0.0,
                       eta_txt, "（续传）" if d.get("resumed") else ""), T.PRIMARY_HOV)
        if ph == "verify":
            return ("正在校验 sha256…（%s）" % (d.get("msg") or ""), T.YELLOW_TXT)
        if ph == "error":
            return (d.get("msg") or "下载失败", T.RED_TXT)
        if self.dl_msg:
            return (self.dl_msg, T.GREEN_TXT if self.installer_path else T.TEXT_DIM)
        if self.installer_path:
            return ("安装包：%s" % self.installer_path, T.TEXT_DIM)
        return None

    def _pc_worker(self):
        def log(s):
            installer.deploy_log(s)

            def add(s=s):
                self.pc_log.append("%s %s" % (time.strftime("%H:%M:%S"), s))
                self._repaint()
            self._ui(add)

        ent = self.dl_st.get("entry") or {}
        expect_sha = ent.get("sha256") or ""
        expect_size = ent.get("size") or 0

        # ---- 本地已有包：先校验，通过才用（3.md 第 6 条：不重复下载）
        if self.installer_path:
            self.pc_stage = 2
            self._ui(lambda: self._on_dl({"phase": "verify", "msg": "校验本地安装包…"}))
            log("校验本地包：%s" % self.installer_path)
            chk = checksum.verify_file(self.installer_path, expect_sha, expect_size)
            if chk["ok"]:
                self.dl_msg = "本地包校验通过，跳过下载（%s）" % chk["reason"]
                log(self.dl_msg)
                self._ui(self._repaint)
            elif chk["code"] == "SHA_MISSING":
                # 清单没校验值 → 无法证明是官方包，拒绝执行；也不删用户自己的文件
                self.dl_code = chk["code"]
                self.pc_msg = fail_text(chk["code"], chk["reason"])
                log("本地包无法校验：%s" % chk["reason"])
                self._ui(lambda: self._goto(3))
                return
            else:
                # 坏包（大小/sha 不符）：删掉，能下载就重下，不能下载就转手动
                log("本地包校验失败，已删除：%s" % chk["reason"])
                try:
                    Path(self.installer_path).unlink()
                except Exception:
                    pass
                self.installer_path = None
                if not self.dl_st.get("ok"):
                    self.dl_code = chk["code"]
                    self.pc_msg = fail_text(chk["code"], chk["reason"])
                    self._ui(lambda: self._goto(3))
                    return

        # ---- 需要下载：清单 → 官方源 → .part 续传 → 0 字节/大小/sha 三道守卫
        if not self.installer_path:
            dst = downloader.dest_path()
            self.pc_stage = 1
            self.marquee = 0.0
            self._ui(lambda: self._on_dl({"phase": "download", "pct": 0.0, "got": 0,
                                          "total": expect_size, "msg": "连接官方源…",
                                          "speed": 0.0, "eta": -1, "resumed": False}))
            log("下载 %s → %s" % (ent.get("url") or "", dst))
            try:
                path = downloader.download(
                    ent.get("url") or "", dst,
                    expected_sha256=expect_sha, expected_size=expect_size,
                    cancel_flag=self._cancel.is_set,
                    no_proxy=bool(ent.get("no_proxy")),
                    on_event=lambda p: self._ui(lambda p=p: self._on_dl(p)))
            except downloader.DownloadError as e:
                self.pc_ok = False
                self.dl_code = e.code
                self.pc_msg = fail_text(e.code, e.message)
                self.part_kept = (e.code == "NETWORK") and Path(
                    str(dst) + ".part").exists()
                log("下载失败［%s］：%s" % (e.code, e.message))
                if e.code == "CANCELLED":
                    # downloader 已删 .part；回目录页，主按钮复位
                    self._ui(lambda: (self._on_dl({"phase": "", "pct": 0.0}),
                                      self._reset_after_cancel()))
                else:
                    self._ui(lambda: (self._on_dl({"phase": "error", "msg": e.message}),
                                      self._goto(3)))
                return
            self.installer_path = str(path)
            self.dl_msg = "已下载并校验：%s" % ent.get("sha256", "")[:12]
            log(self.dl_msg)
            self._ui(self._repaint)

        # ---- 安装：只执行校验通过的官方 OllamaSetup.exe（红线 3）
        self.pc_stage = 3
        self._ui(self._repaint)
        ok, msg = installer.install_pc(self.installer_path, self.target_dir,
                                       on_log=log, should_stop=self._cancel.is_set)
        self.pc_ok = ok
        self.pc_msg = msg
        if ok:
            self.model_count = installer.probe_ollama(timeout=3)[1]
        log(msg)

        def done():
            self.pc_stage = 4
            if ok:
                self._finish("pc")
            else:
                self._goto(3)
        self._ui(done)

    def _reset_after_cancel(self):
        """取消下载后复位：回目录页、主按钮变回「下载并安装」。

        半截 .part 由 downloader 在抛 CANCELLED 前删掉了，这里不再重复删。
        """
        self.pc_stage = 0
        self.dl = {}
        self.dl_msg = "已取消下载，半截文件已删除"
        self.dl_code = "CANCELLED"
        self.part_kept = False
        self._goto(0)
        self._repaint()

    def _pc_retry(self):
        """失败页的「重新检测」：只探活，不重装。"""
        self.pc_msg = "正在探测 127.0.0.1:11434 …"
        self._repaint()

        def work():
            ok, n = installer.probe_ollama(timeout=3)

            def done():
                if ok:
                    self.model_count = n
                    self._finish("pc")
                else:
                    self.pc_msg = "仍未检测到服务，请确认 Ollama 已启动"
                    self._repaint()
            self._ui(done)

        threading.Thread(target=work, daemon=True, name="pc-retry").start()

    def _open_guide(self, arm):
        dlg = DeployGuide(self.root, arm=arm,
                          on_switch_nas=self._guide_switch_nas,
                          on_keep_phone=self._guide_keep_phone,
                          on_ready=self._guide_ready)
        self._guide = dlg
        dlg.open()

    def _guide_switch_nas(self):
        """段 5：关窗 → translate_mode=offline-nas → 进 deploy_nas。"""
        installer.backfill_settings("offline-nas", None)
        if self.on_engine:
            self.on_engine("nas")
        try:
            self.modal.close()
        except Exception:
            pass
        if self.on_open_deploy:
            self.on_open_deploy("nas")

    def _guide_keep_phone(self):
        installer.backfill_settings("offline-phone", None)
        if self.on_engine:
            self.on_engine("phone")
        self.modal.close()

    def _guide_ready(self, count):
        """手动装好后重新探到服务：直接按 PC 模式收尾。"""
        self.model_count = count
        self.pc_ok = True
        self._finish("pc")

    def _clip(self, s, key):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(s)
            self.copied = True
            self.modal.repaint()
            self.modal.win.after(1200, self._uncopy)
        except Exception:
            pass

    def _uncopy(self):
        self.copied = False
        try:
            self.modal.repaint()
        except Exception:
            pass


# ---------------------------------------------------------------- ARM64 弹窗 / 手动指南

class DeployGuide(G.GlassModal):
    """ARM64 推荐换 NAS 的弹窗 + 手动安装指南（段 5）。

    红线 1：本类只做「弹窗 + 切模式 + 探活」，**不含任何安装/下载调用**。
    唯一的外部动作是 installer.probe_ollama()（一次 GET /api/tags）。
    「仍要尝试本地安装」只展开手动指南，不会去跑安装器。
    """

    ARM_LINES = [
        "如骁龙 X 系列。本地跑 Ollama 只能走 x64 模拟，",
        "慢且可能无法启动，所以本机不做安装。",
        "",
        "推荐改用「NAS 离线」：模型跑在 NAS 上，",
        "本机只负责翻译调度，更快更稳。",
    ]

    STEPS = [
        ("1", "打开 ollama.com/download/windows"),
        ("2", "点「Download for Windows」下载"),
        ("3", "双击安装（默认选项，不要改目录）"),
        ("4", "回来点「我已装好，重新检测」"),
    ]

    def __init__(self, root, arm=False, on_switch_nas=None, on_keep_phone=None,
                 on_ready=None):
        self.arm = arm
        self.on_switch_nas = on_switch_nas
        self.on_keep_phone = on_keep_phone
        self.on_ready = on_ready
        self.screen = 0 if arm else 1
        self.state = ""            # "" / checking / fail
        G.GlassModal.__init__(self, root, self._size(), render=self._draw,
                              dim=0.45, on_action=self._act)

    def _size(self):
        return (620, 430) if self.screen == 0 else (620, 372)

    # ---------- 绘制 ----------
    def _draw(self, img, size, m):
        w, h = size
        cbox = (w - 40, 16, w - 16, 40)
        d = G.ImageDraw.Draw(img)
        cx, cy = (cbox[0] + cbox[2]) / 2, (cbox[1] + cbox[3]) / 2
        d.line([cx - 5, cy - 5, cx + 5, cy + 5], fill=T.TEXT_DIM + (255,), width=2)
        d.line([cx - 5, cy + 5, cx + 5, cy - 5], fill=T.TEXT_DIM + (255,), width=2)
        m._hit.append((cbox, "close"))

        if self.screen == 0:
            self._draw_arm(img, size, m)
        else:
            self._draw_guide(img, size, m)

    def _draw_arm(self, img, size, m):
        w, h = size
        G.text(img, (28, 26), "您的电脑是 ARM64 架构", T.font(16, True), T.TEXT + (255,))
        G.text(img, (28, 54), "因此本机不做自动安装", T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 80, w - 1, 81), 0, (255, 255, 255, 20), None, 0)

        y = 104
        for s in self.ARM_LINES:
            if s:
                G.text(img, (28, y), s, T.font(12), T.TEXT_DIM + (255,))
            y += 22

        y += 8
        G.inset_panel(img, (28, y, w - 28, y + 54), radius=10,
                      fill=(124, 92, 255, 22), border=(124, 92, 255, 90))
        G.text(img, (44, y + 16), "NAS 离线：群晖 / 威联通 / 绿联 均可，容器里跑 qwen2.5:1.5b",
               T.font(11), T.TEXT + (255,))
        G.text(img, (44, y + 34), "切过去后不需要在这台电脑上装任何东西", T.font(10),
               T.TEXT_FAINT + (255,))

        self._bottom(img, size, [
            ("try_local", "仍要尝试本地安装", G.KIND_GHOST, True),
            ("switch_nas", "切换到 NAS 离线", G.KIND_PRIMARY, True),
        ], m._hover)

    def _draw_guide(self, img, size, m):
        w, h = size
        G.text(img, (28, 26), "手动安装指南", T.font(16, True), T.TEXT + (255,))
        G.text(img, (28, 54), "本机不做自动安装；按下面 4 步手动装，装好回来点重新检测。",
               T.font(11), T.TEXT_FAINT + (255,))
        G.fill_round(img, (1, 80, w - 1, 81), 0, (255, 255, 255, 20), None, 0)

        y = 104
        for no, text in self.STEPS:
            G.fill_round(img, (28, y - 2, 48, y + 18), 10, (255, 255, 255, 22), None, 0)
            G.text(img, (38, y + 8), no, T.font(10, True), T.TEXT + (255,), anchor="mm")
            G.text(img, (60, y + 8), text, T.font(12), T.TEXT_DIM + (255,), anchor="lm")
            y += 34

        if self.state == "checking":
            G.text(img, (28, y + 6), "正在探测 127.0.0.1:11434/api/tags …", T.font(11),
                   T.TEXT_DIM + (255,))
        elif self.state == "fail":
            G.text(img, (28, y + 6), "未检测到服务，请确认 Ollama 已启动", T.font(11),
                   T.RED_TXT + (255,))
        else:
            G.text(img, (28, y + 6), "检测只看 127.0.0.1:11434 是否响应，不改任何设置。",
                   T.font(10), T.TEXT_FAINT + (255,))

        specs = []
        if self.arm:
            specs.append(("guide_back", "返回", G.KIND_GHOST, True))
        specs.append(("redetect", "我已装好，重新检测", G.KIND_PRIMARY,
                      self.state != "checking"))
        self._bottom(img, size, specs, m._hover)

    def _bottom(self, img, size, specs, hover):
        y = size[1] - 26 - T.BTN_H
        right = size[0] - 28
        for key, label, kind, en in reversed(specs):
            bw = max(96, G.text_w(label, T.font(13, kind == G.KIND_PRIMARY)) + 34)
            b = Button(key, label, (right - bw, y, right, y + T.BTN_H), kind, en)
            b.draw(img, hover == ("btn", key))
            self.add_button(b)
            right -= bw + 10

    # ---------- 交互 ----------
    def _act(self, key):
        if key == "switch_nas":
            self.close()
            if self.on_switch_nas:
                self.on_switch_nas()
        elif key == "try_local":
            self._goto(1)
        elif key == "guide_back":
            self._goto(0)
        elif key == "redetect":
            self._redetect()
        elif key == "close":
            self.close()
            if self.arm and self.screen == 0 and self.on_keep_phone:
                self.on_keep_phone()

    def _goto(self, screen):
        self.screen = screen
        self.resize(self._size())

    def _redetect(self):
        self.state = "checking"
        self.repaint()
        root = self.root

        def work():
            ok, n = installer.probe_ollama(timeout=3)

            def done():
                if ok:
                    self.close()
                    if self.on_ready:
                        self.on_ready(n)
                else:
                    self.state = "fail"
                    try:
                        self.repaint()
                    except Exception:
                        pass
            root.after(0, done)

        threading.Thread(target=work, daemon=True, name="guide-redetect").start()


class NoteDialog(G.GlassModal):
    """只读说明弹窗（NAS 部署说明用）。"""

    def __init__(self, root, title, lines, size=(560, 300)):
        self.title_text = title
        self.lines = lines
        G.GlassModal.__init__(self, root, size, render=self._draw,
                              dim=0.45, on_action=self._act)

    def _draw(self, img, size, m):
        w, h = size
        G.text(img, (28, 26), self.title_text, T.font(15, True), T.TEXT + (255,))
        G.fill_round(img, (1, 66, w - 1, 67), 0, (255, 255, 255, 20), None, 0)
        y = 84
        for s in self.lines:
            for seg in self._wrap(s, w - 56, T.font(12)):
                G.text(img, (28, y), seg, T.font(12), T.TEXT_DIM + (255,))
                y += 22
            y += 4
        y = size[1] - 26 - T.BTN_H
        right = size[0] - 28
        b = Button("close", "关闭", (right - 88, y, right, y + T.BTN_H),
                   G.KIND_PRIMARY, True)
        b.draw(img, m._hover == ("btn", "close"))
        self.add_button(b)

    def _wrap(self, s, max_w, f):
        out, cur = [], ""
        for ch in s:
            if G.text_w(cur + ch, f) > max_w and cur:
                out.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            out.append(cur)
        return out

    def _act(self, key):
        if key == "close":
            self.close()

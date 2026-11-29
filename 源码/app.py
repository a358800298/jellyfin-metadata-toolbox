#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 - GUI（第 6 轮）

本轮范围：
  - 翻译支线新增引擎选择：手机离线（默认）/ 谷歌机翻（在线，需显式选择）
  - 步骤 7/8 按所选引擎分派到离线 bat 或 PC 侧 google_overview.py
  - 两种引擎使用独立断点/报告，互不覆盖；步骤 8 确认框显示引擎与外发提醒
  - 修复 --windowed 下 HTTPSHandler 初始化，使可选在线翻译在打包版可用

步骤 1~6/9 保持上一轮的真调用；全部禁止自动连跑。
"""

import ctypes
import io
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from paths import (
    APP_DIR, BACKEND_DIR, BACKEND_EXE, DATA_DIR, NEW_ITEMS, SNAPSHOT,
    OVERVIEW_DONE, OVERVIEW_DONE_GOOGLE, OVERVIEW_REPORT, OVERVIEW_REPORT_GOOGLE,
    RUN_LOG, USER_SETTINGS,
    ensure_backend, ensure_runtime_dirs, resource_base, resource_path, setup_console,
)
from error_codes import from_returncode

APP_TITLE = "Jellyfin 工具箱  v0.4 (步骤 1~9 + 翻译引擎选择)"
ICONS = {"pending": "⬜", "running": "⏳", "ok": "✅", "fail": "❌"}
POLL_MS = 100
PROXY_URL = "http://127.0.0.1:7897"
NO_PROXY_VALUE = "localhost,127.0.0.1,192.168.0.0/16"
BACKEND_PORT = 8080
SCRIPTS_DIR = APP_DIR / "scripts"

# 子脚本自带 setup_console() 会读 GetConsoleOutputCP()；系统默认 936 时会输出 GBK，
# 而 run_step 按 UTF-8 解码，故先在子 shell 里把代码页固定为 65001。
# 打包后为 --windowed（无控制台），chcp 无效且可能报 stderr，改由 --_child 分发器固定 UTF-8。
CHCP_PREFIX = ("chcp 65001 >nul & " if sys.platform == "win32" and not getattr(sys, "frozen", False) else "")
CHILD_FLAG = "--_child"

# 发布到 scripts\ 时要剔除的交互等待行（子进程里会永久阻塞）
INTERACTIVE_RE = re.compile(r"^\s*(pause\b|timeout\s+/t\b)", re.I)
PYEXE_LINE_RE = re.compile(r'^\s*set\s+"?PYEXE=', re.I)

PROVIDER_OFFLINE = "offline"
PROVIDER_GOOGLE = "google"
PROVIDER_LABELS = {
    PROVIDER_OFFLINE: "手机离线翻译（默认）",
    PROVIDER_GOOGLE: "谷歌机翻（在线）",
}
PROVIDER_HINTS = {
    PROVIDER_OFFLINE: "内容不出本机；模型按需启停。",
    PROVIDER_GOOGLE: "简介会经代理外发到 Google，请自行确认。",
}

COVER_SCRIPTS = ["1-预览清单.bat", "3-先试5部.bat", "2-执行补全.bat"]
OVERVIEW_SCRIPTS = ["3-简介清单.bat", "4-简介试译.bat", "5-简介批量.bat"]
SUPPORT_FILES = ["batch_scrape.py", "batch_overview.py", "run_overview.sh", "google_overview.py"]
ALL_SCRIPT_FILES = COVER_SCRIPTS + OVERVIEW_SCRIPTS + SUPPORT_FILES
REPORT_SCRIPT_STEPS = ("6", "7", "8")
# 打包后随包脚本在 _MEIPASS/scripts\，自检/扫描脚本在 _MEIPASS 根；
# D:\metatube 仅源码调试期兜底，交付版完全不依赖它。
DEV_SCRIPT_DIRS = ((resource_base() / "scripts", resource_base()) if getattr(sys, "frozen", False)
                   else (resource_base() / "scripts", resource_base(), Path(r"D:\metatube")))

# 长任务进度行：已处理 12/33 或 [12/33]
PROGRESS_RE = re.compile(
    r"(?:已处理|进度)\s*(\d+)\s*/\s*(\d+)|\[\s*(\d+)\s*/\s*(\d+)\s*\]"
)
CHECK_LINE_RE = re.compile(r"^\[(OK|FAIL)\s*\]\s*(.+?)\s{2,}(.*)$")


# ---------------------------------------------------------------------------
# 系统能力
# ---------------------------------------------------------------------------
def is_admin():
    """任务书要求用 shell32.IsUserAdmin；部分系统只有 IsUserAnAdmin，做兼容回退。"""
    try:
        shell = ctypes.windll.shell32
        fn = getattr(shell, "IsUserAdmin", None) or getattr(shell, "IsUserAnAdmin", None)
        return bool(fn()) if fn else False
    except Exception:
        return False


def port_open(host, port, timeout=1.5):
    """TCP 可达性，不抛异常。"""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def python_exe():
    """取能跑业务脚本的解释器。

    源码运行：当前解释器（须带 tkinter 的那个）。
    打包运行：exe 自身。PyInstaller 把本文件做成 exe 后，sys.executable 指向 exe，
              用 `exe --_child <脚本> [args...]` 让同一个 exe 充当 Python 解释器；
              这样目标机器无需另装 Python（任务书要求"拷到任意 Windows 机器双击即用"）。
    """
    override = os.environ.get("JELLYFIN_TOOLBOX_PYTHON")
    if override and Path(override).exists():
        return override
    return sys.executable


def run_child_cmd(script, args=None):
    """构造"用 exe/python 跑一个业务脚本"的命令行。"""
    exe = python_exe()
    parts = [exe]
    if getattr(sys, "frozen", False):
        parts.append(CHILD_FLAG)
    parts.append(str(script))
    parts.extend(str(a) for a in (args or []))
    return quote_cmd(parts)


def quote_cmd(parts):
    """把参数列表转成 shell=True 可安全执行的命令行。"""
    return subprocess.list2cmdline([str(p) for p in parts])


def find_script_source(name):
    """源码期在工作区与 D:\\metatube 找；打包后资源都在 _MEIPASS。"""
    for base in DEV_SCRIPT_DIRS:
        candidate = base / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError("找不到随包脚本：%s" % name)


def release_scripts():
    """把 bat 及依赖脚本发布到 %LOCALAPPDATA%\\JellyfinToolbox\\scripts\\。

    - 去掉 pause / timeout /t，避免子进程非交互执行时卡死
    - 把 bat 内硬编码的 PYEXE 替换成当前可用解释器
    - 按内容比对，只在变化时写入（增量释放）
    """
    ensure_runtime_dirs()
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    for name in ALL_SCRIPT_FILES:
        src = find_script_source(name)
        dst = SCRIPTS_DIR / name
        if name.lower().endswith(".bat"):
            text = src.read_text(encoding="utf-8", errors="replace")
            kept = []
            py_done = False
            frozen = getattr(sys, "frozen", False)
            for line in text.splitlines():
                if INTERACTIVE_RE.match(line) or re.search(r"Press any key", line, re.I):
                    continue
                if PYEXE_LINE_RE.match(line):
                    if not py_done:
                        kept.append('set "PYEXE=%s"' % python_exe())
                        py_done = True
                    continue
                # 打包后 exe 充当解释器：在 "%PYEXE%" "<script>.py" 中间插入 --_child
                if frozen and '"%PYEXE%"' in line and '.py"' in line:
                    # 注意：不要写成 '"%PYEXE%" %s ' % CHILD_FLAG —— 模板里的 %P
                    # 会被当成格式化占位符，抛 unsupported format character 'P'。
                    line = line.replace('"%PYEXE%" ',
                                        '"%PYEXE%" ' + CHILD_FLAG + ' ', 1)
                kept.append(line)
            data = ("\r\n".join(kept) + "\r\n").encode("utf-8")
        else:
            data = src.read_bytes()
        if not dst.exists() or dst.read_bytes() != data:
            dst.write_bytes(data)
    return SCRIPTS_DIR


# ---------------------------------------------------------------------------
# subprocess 封装
# ---------------------------------------------------------------------------
def _pump_stream(stream, kind, sink):
    """后台线程：逐行读流并推入 sink('out'|'err', line)，不阻塞调用方。"""
    try:
        for line in iter(stream.readline, ""):
            if not line:
                break
            sink(kind, line.rstrip("\r\n"))
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def kill_tree(pid):
    """按进程树终止（taskkill /T /F），用于超时与关闭窗口时清理后端。"""
    if not pid:
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            timeout=15,
        )
    except Exception:
        pass


def run_step(cmd, cwd=None, timeout=None, env_extra=None, sink=None):
    """执行一条命令并实时回传输出。返回 (returncode, stderr_last_line)。"""
    env = os.environ.copy()
    for key, value in (env_extra or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = str(value)

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        CHCP_PREFIX + cmd, shell=True, cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=flags,
    )

    last_err = {"line": ""}

    def emit(kind, line):
        if kind == "err" and line.strip():
            last_err["line"] = line.strip()
        if sink:
            sink(kind, line)

    readers = [
        threading.Thread(target=_pump_stream, args=(proc.stdout, "out", emit), daemon=True),
        threading.Thread(target=_pump_stream, args=(proc.stderr, "err", emit), daemon=True),
    ]
    for t in readers:
        t.start()

    try:
        rc = proc.wait(timeout=timeout) if timeout else proc.wait()
    except subprocess.TimeoutExpired:
        emit("err", "[超时] 正在终止进程树 PID=%s" % proc.pid)
        kill_tree(proc.pid)
        try:
            rc = proc.wait(timeout=10)
        except Exception:
            rc = 124

    for t in readers:
        t.join(timeout=2)
    return rc, last_err["line"]


def parse_progress(line):
    m = PROGRESS_RE.search(line or "")
    if not m:
        return None
    done = m.group(1) or m.group(3)
    total = m.group(2) or m.group(4)
    if not done or not total:
        return None
    return int(done), int(total)


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class ToolboxApp:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.log_buffer = []
        self.running = False
        self.current_step = None
        self.backend_pid = None
        self.backend_proc = None
        self.icons = {}
        self.buttons = {}
        self.step_labels = {}
        self.step_desc_labels = {}
        self.progress_var = tk.StringVar(value="进度：—")

        ensure_runtime_dirs()
        self.cfg = self._load_config()
        self.steps = self.cfg.get("steps", [])
        self.step_map = {str(s["id"]): s for s in self.steps}
        self.new_items = None

        defaults = self.cfg.get("defaults") or {}
        # 配置优先级：用户设置（向导保存） > 环境变量 > 配置默认值。
        # 发布版 steps_config.json 里是占位符/空值，首次运行由向导补齐。
        self.settings = self._load_settings()
        self.jf_url = (self.settings.get("jellyfin_url")
                       or os.environ.get("JELLYFIN_URL")
                       or defaults.get("jellyfin_url") or "")
        self.jf_token = (self.settings.get("jellyfin_token")
                         or os.environ.get("JELLYFIN_TOKEN")
                         or defaults.get("jellyfin_token") or "")
        self.library_id = (self.settings.get("library_id")
                           or os.environ.get("JELLYFIN_LIBRARY_ID")
                           or defaults.get("library_id") or "")
        google_cfg = (
            ((self.cfg.get("translation_providers") or {}).get("providers") or {})
            .get("google") or {}
        )
        self.google_proxy = google_cfg.get("proxy") or PROXY_URL
        self.google_url = defaults.get("google_translate_url", "")

        self.translate_provider = self.settings.get("translate_provider", PROVIDER_OFFLINE)
        if self.translate_provider not in PROVIDER_LABELS:
            self.translate_provider = PROVIDER_OFFLINE

        root.title(APP_TITLE)
        root.geometry("1180x700")
        root.minsize(980, 600)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._build_ui()
        self.refresh_state()
        self._append("提示：步骤 1~9 已接真调用；严禁自动连跑，请逐点执行。", "warn")
        self.root.after(POLL_MS, self._poll)
        # 首次运行（未配置 Jellyfin 地址或 token）自动弹出配置向导
        if not self._is_configured():
            self._append("尚未配置 Jellyfin，即将打开首次配置向导。", "warn")
            self.root.after(150, self.open_setup_wizard)

    # ---------------- 配置 / 数据 ----------------
    def _load_config(self):
        try:
            with open(resource_path("steps_config.json"), encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:
            return {"steps": [], "error": str(exc)}

    def _load_settings(self):
        try:
            data = json.loads(USER_SETTINGS.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_settings(self):
        try:
            USER_SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            USER_SETTINGS.write_text(
                json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception as exc:
            self.q.put(("log", "保存用户设置失败：%s" % exc, "err"))

    def _provider_name(self):
        return PROVIDER_LABELS.get(self.translate_provider, PROVIDER_LABELS[PROVIDER_OFFLINE])

    def _is_configured(self):
        url = (self.jf_url or "").strip()
        token = (self.jf_token or "").strip()
        if not url or not token:
            return False
        # 只检测通用占位符标记，不写入任何真实地址/token
        markers = ("your_", "replace_", "change_me", "changeme", "<", "填写", "占位")
        low = (url + token).lower()
        return not any(m in low for m in markers)

    def _test_jellyfin(self, url, token, timeout=4):
        """用公开接口 + 带 token 的接口验证地址与 token，返回 (ok, 消息)。"""
        url = (url or "").strip().rstrip("/")
        token = (token or "").strip()
        if not url.startswith("http"):
            url = "http://" + url
        # Jellyfin 通常在同一局域网；系统代理（如 Clash）会拦截 192.168.x.x，
        # 这里显式直连，避免「地址明明可达却连接失败」。
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            req = urllib.request.Request(url + "/System/Info/Public")
            with opener.open(req, timeout=timeout) as r:
                info = json.loads(r.read() or b"{}")
            name = info.get("ServerName") or info.get("Id") or "Jellyfin"
            version = info.get("Version") or ""
        except Exception as exc:
            return False, "连接失败：%s" % exc
        if token:
            try:
                req = urllib.request.Request(url + "/System/Info")
                req.add_header("X-Emby-Token", token)
                with opener.open(req, timeout=timeout) as r:
                    r.read()
            except Exception as exc:
                return False, "地址可达，但 token 验证失败：%s" % exc
        tail = "（token 校验通过）" if token else "（未填 token，仅验证地址）"
        return True, "已连接：%s %s%s" % (name, version, tail)

    def open_setup_wizard(self):
        """首次配置向导：自动发现局域网 Jellyfin，填 token，测试并保存。"""
        if self.running:
            messagebox.showwarning("提示", "运行中不能修改服务器设置，请等当前步骤结束。")
            return
        win = tk.Toplevel(self.root)
        win.title("首次配置 - 连接 Jellyfin")
        win.geometry("620x430")
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="第 1 步：选择或输入 Jellyfin 地址",
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=(12, 4))
        tk.Label(win, text="正在扫描局域网……（只读探测，不修改任何数据）",
                 foreground="#666666").pack(anchor="w", padx=14)

        url_var = tk.StringVar(value=self.jf_url or "")
        url_combo = ttk.Combobox(win, textvariable=url_var, width=58)
        url_combo.pack(padx=14, pady=4, fill="x")
        hint_var = tk.StringVar(value="扫描中…")
        tk.Label(win, textvariable=hint_var, foreground="#2874a6",
                 wraplength=580, justify="left").pack(anchor="w", padx=14)

        tk.Label(win, text="第 2 步：填写 API Token（在 Jellyfin 后台 → 控制台 → API 密钥 获取）",
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=(12, 4))
        token_var = tk.StringVar(value=self.jf_token if self._is_configured() else "")
        tk.Entry(win, textvariable=token_var, width=58, show="*").pack(padx=14, fill="x")
        tk.Label(win, text="第 3 步：库 ID 可留空（留空则扫描全库）",
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=(12, 4))
        lib_var = tk.StringVar(value=self.library_id if self._is_configured() else "")
        tk.Entry(win, textvariable=lib_var, width=58).pack(padx=14, fill="x")

        result_var = tk.StringVar(value="")
        tk.Label(win, textvariable=result_var, wraplength=580,
                 justify="left").pack(anchor="w", padx=14, pady=(10, 2), fill="x")

        btn_row = ttk.Frame(win)
        btn_row.pack(pady=(6, 12))

        def on_discovered(results):
            urls = [x["url"] for x in results]
            url_combo["values"] = urls
            if urls and not url_var.get().strip():
                url_var.set(urls[0])
            if urls:
                detail = "；".join(
                    "%s %s" % (x["url"], x.get("name") or "") for x in results[:5]
                )
                hint_var.set("发现 %d 台：%s" % (len(results), detail))
            else:
                hint_var.set("未自动发现，请手动输入地址（例如 http://192.168.1.10:8096）。")

        def do_scan():
            hint_var.set("扫描中…")
            def worker():
                try:
                    from discover_jellyfin import discover
                    results = discover()
                except Exception as exc:
                    results = []
                    win.after(0, lambda: hint_var.set("扫描出错：%s" % exc))
                    return
                win.after(0, lambda: on_discovered(results))
            threading.Thread(target=worker, daemon=True).start()

        def do_test():
            ok, msg = self._test_jellyfin(url_var.get(), token_var.get())
            result_var.set(("✅ " if ok else "❌ ") + msg)

        def do_save():
            ok, msg = self._test_jellyfin(url_var.get(), token_var.get())
            if not ok:
                result_var.set("❌ " + msg + "（请先测试通过再保存）")
                return
            self.jf_url = url_var.get().strip().rstrip("/")
            self.jf_token = token_var.get().strip()
            self.library_id = lib_var.get().strip()
            self.settings["jellyfin_url"] = self.jf_url
            self.settings["jellyfin_token"] = self.jf_token
            self.settings["library_id"] = self.library_id
            self._save_settings()
            self._append("Jellyfin 配置已保存：%s" % self.jf_url, "ok")
            win.destroy()

        ttk.Button(btn_row, text="重新扫描", command=do_scan).pack(side="left", padx=4)
        ttk.Button(btn_row, text="测试连接", command=do_test).pack(side="left", padx=4)
        ttk.Button(btn_row, text="保存并关闭", command=do_save).pack(side="left", padx=4)
        ttk.Button(btn_row, text="稍后", command=win.destroy).pack(side="left", padx=4)

        # 后台发现，避免阻塞界面
        win.after(80, do_scan)

    def _load_new_items(self):
        try:
            data = json.loads(NEW_ITEMS.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _resolve_args(self, step):
        """替换 steps_config.json 里的运行时占位符。"""
        mapping = {
            "snapshot": SNAPSHOT, "new_items": NEW_ITEMS,
            "backend_exe": BACKEND_EXE, "backend_version": BACKEND_DIR / ".version",
            "overview_report": OVERVIEW_REPORT, "backend_port": BACKEND_PORT,
            "backend_source_resource": "metatube-server-windows-amd64.exe",
        }
        out = []
        for arg in (step.get("args") or []):
            text = str(arg)
            for key, value in mapping.items():
                text = text.replace("{%s}" % key, str(value))
            out.append(text)
        return out

    def _class_counts(self):
        data = self._load_new_items() or {}
        counts = {}
        for cls in "ABCDE":
            value = data.get(cls) or []
            counts[cls] = len(value) if isinstance(value, list) else 0
        return counts

    def _class_allowed(self, sid):
        """执行前重读 new_items.json：未扫描或本支线类别为空 -> 不允许。"""
        step = self.step_map.get(sid, {})
        if not step.get("require_scan"):
            return True, ""
        if self._load_new_items() is None:
            return False, (self.cfg.get("gating") or {}).get("scan_required_message", "请先扫描")
        cls = (step.get("skip_if") or {}).get("new_items_class_empty")
        if cls and self._class_counts().get(cls, 0) == 0:
            name = (self.cfg.get("item_classes") or {}).get(cls, {}).get("name", cls)
            return False, "%s 为空" % name
        return True, ""

    # ---------------- 界面 ----------------
    def _build_ui(self):
        root = self.root

        top = ttk.Frame(root, padding=(12, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Jellyfin 工具箱", font=("Segoe UI", 16, "bold")).pack(side="left")
        ttk.Label(top, text="刮削 / 补封面 / 本地离线翻译", foreground="#555555").pack(
            side="left", padx=(12, 0), pady=(6, 0)
        )

        if not is_admin():
            bar = tk.Frame(root, bg="#FFF3CD", height=30)
            bar.pack(fill="x")
            tk.Label(
                bar,
                text="建议以管理员身份运行（否则 adb / 后端端口可能无权限）",
                bg="#FFF3CD", fg="#856404", anchor="w", padx=12,
            ).pack(fill="x")

        status_box = ttk.LabelFrame(root, text="本次状态", padding=(10, 5))
        status_box.pack(fill="x", padx=12, pady=(6, 2))
        self.status_var = tk.StringVar(value="本次新增 0 部 | 待补封面 0 | 待翻译 0 条 | 空简介 0 条")
        ttk.Label(status_box, textvariable=self.status_var, font=("Consolas", 11)).pack(
            side="left", anchor="w"
        )
        ttk.Label(status_box, textvariable=self.progress_var, font=("Consolas", 10),
                  foreground="#2874a6").pack(side="right", anchor="e")
        self.hint_var = tk.StringVar(value="")
        ttk.Label(status_box, textvariable=self.hint_var, foreground="#b8860b").pack(
            side="left", anchor="w", padx=(18, 0)
        )

        main = ttk.Frame(root, padding=(12, 4))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)
        main.columnconfigure(2, weight=0)
        main.rowconfigure(0, weight=1)
        main.rowconfigure(1, weight=0)

        common = ttk.LabelFrame(main, text="公共步骤", padding=(8, 4))
        common.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        for sid in ("1", "1.5", "2", "9"):
            step = self.step_map.get(sid)
            if step:
                self._make_step_row(common, step, compact=True)

        cover = ttk.LabelFrame(main, text="封面支线（步骤 3 / 4 / 5）", padding=(8, 6))
        cover.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        overview = ttk.LabelFrame(main, text="翻译支线（步骤 6 / 7 / 8）", padding=(8, 6))
        overview.grid(row=1, column=1, sticky="nsew", padx=(6, 0))

        engine_row = ttk.Frame(overview)
        engine_row.pack(fill="x", pady=(0, 6))
        ttk.Label(engine_row, text="翻译引擎：").pack(side="left")
        self.engine_var = tk.StringVar(value=self._provider_name())
        self.engine_combo = ttk.Combobox(
            engine_row, textvariable=self.engine_var,
            values=list(PROVIDER_LABELS.values()), state="readonly", width=20,
        )
        self.engine_combo.pack(side="left")
        self.engine_combo.bind("<<ComboboxSelected>>", self.on_engine_change)
        self.engine_hint_var = tk.StringVar()
        ttk.Label(engine_row, textvariable=self.engine_hint_var,
                  foreground="#B8860B", wraplength=280, justify="left").pack(
            side="left", padx=(8, 0)
        )

        side = ttk.LabelFrame(main, text="常驻操作", padding=(8, 6))
        side.grid(row=1, column=2, sticky="ns", padx=(6, 0))

        for sid in ("3", "4", "5"):
            if sid in self.step_map:
                self._make_step_row(cover, self.step_map[sid])
        for sid in ("6", "7", "8"):
            if sid in self.step_map:
                self._make_step_row(overview, self.step_map[sid])
        self._apply_engine_display(log=False)

        for text, cmd in (
            ("服务器设置", self.open_setup_wizard),
            ("重新扫描", self.do_rescan),
            ("重置快照", self.reset_snapshot),
            ("清理数据", self.clean_data),
            ("保存日志", self.save_log),
        ):
            ttk.Button(side, text=text, width=14, command=cmd).pack(fill="x", pady=4)
        ttk.Label(side, text="两条支线互相独立\n可只跑封面或只跑翻译",
                  foreground="#666666", justify="center").pack(pady=(10, 0))

        out_box = ttk.LabelFrame(root, text="运行输出", padding=(6, 4))
        out_box.pack(fill="both", expand=True, padx=12, pady=(4, 10))
        self.output = tk.Text(
            out_box, height=13, wrap="none", font=("Consolas", 10),
            bg="#FFFFFF", fg="#202020", state="disabled",
        )
        scroll = ttk.Scrollbar(out_box, orient="vertical", command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        self.output.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        for tag, color in (
            ("out", "#202020"), ("err", "#C0392B"), ("warn", "#B8860B"),
            ("info", "#155724"), ("ok", "#1E8449"), ("progress", "#2874A6"),
        ):
            self.output.tag_configure(tag, foreground=color)

    def _make_step_row(self, parent, step, compact=False):
        sid = str(step["id"])
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=2)

        ttk.Label(row, text=sid, width=5, font=("Consolas", 10, "bold")).pack(side="left")
        ttk.Label(row, text=step.get("name", ""), width=11).pack(side="left")
        desc = step.get("description", "")
        if not compact:
            desc_label = ttk.Label(row, text=desc, wraplength=330, justify="left",
                                   foreground="#555555")
            desc_label.pack(side="left", fill="x", expand=True, padx=6)
        else:
            desc_label = ttk.Label(row, text=desc, foreground="#777777")
            desc_label.pack(side="left", padx=6)
        self.step_desc_labels[sid] = desc_label

        icon_var = tk.StringVar(value=ICONS["pending"])
        self.icons[sid] = icon_var
        tk.Label(row, textvariable=icon_var, font=("Segoe UI Symbol", 13), width=2).pack(side="left")

        label = "执行本步（需确认）" if step.get("confirm_before_run") else "执行本步"
        btn = ttk.Button(row, text=label, width=17,
                         command=lambda s=sid: self.execute_step(s))
        btn.pack(side="left", padx=(6, 0))
        self.buttons[sid] = btn
        self.step_labels[sid] = step.get("name", "")

    # ---------------- 翻译引擎选择 ----------------
    def _apply_engine_display(self, log=False):
        """把当前引擎同步到下拉框、提示行与步骤 7/8 的说明文字。"""
        self.engine_var.set(self._provider_name())
        self.engine_hint_var.set(PROVIDER_HINTS.get(self.translate_provider, ""))
        descriptions = {
            "7": ("按当前引擎试译一条简介前 10 字，只打印不写入。"
                  if self.translate_provider == PROVIDER_OFFLINE else
                  "谷歌机翻试译一条简介前 10 字，经代理外发，不写入。"),
            "8": ("手机离线全量翻译，约 1~1.5 小时，断点续传（需确认）。"
                  if self.translate_provider == PROVIDER_OFFLINE else
                  "谷歌机翻全量写入，速度较快但内容外发，断点独立（需确认）。"),
        }
        for sid, text in descriptions.items():
            label = self.step_desc_labels.get(sid)
            if label is not None:
                label.config(text=text)
        if log:
            tag = "warn" if self.translate_provider == PROVIDER_GOOGLE else "ok"
            self._append("翻译引擎已切换为：%s" % self._provider_name(), tag)
            if self.translate_provider == PROVIDER_GOOGLE:
                self._append("提醒：步骤 7/8 的简介会经 %s 外发到 Google。"
                             % self.google_proxy, "warn")
            else:
                self._append("提醒：步骤 7/8 改回手机容器内本地模型，内容不外发。", "info")

    def on_engine_change(self, _event=None):
        if self.running:
            self.engine_var.set(self._provider_name())
            self._append("运行中不能切换翻译引擎，请等当前步骤结束。", "warn")
            return
        reverse = {label: key for key, label in PROVIDER_LABELS.items()}
        new_provider = reverse.get(self.engine_var.get(), PROVIDER_OFFLINE)
        if new_provider == self.translate_provider:
            return
        self.translate_provider = new_provider
        self.settings["translate_provider"] = new_provider
        self._save_settings()
        self._apply_engine_display(log=True)

    # ---------------- 状态机 ----------------
    def refresh_state(self):
        counts = self._class_counts()
        self.new_items = self._load_new_items()
        scanned = self.new_items is not None

        self.status_var.set(
            "本次新增 %d 部 | 待补封面 %d | 待翻译 %d 条 | 空简介 %d 条"
            % (counts["A"], counts["B"], counts["C"], counts["D"])
        )

        gated = set((self.cfg.get("gating") or {}).get("scan_required_steps") or
                    ("3", "4", "5", "6", "7", "8"))
        scan_msg = (self.cfg.get("gating") or {}).get("scan_required_message", "请先扫描")
        hints = []
        if not scanned and not NEW_ITEMS.exists():
            hints.append(scan_msg)

        for sid, btn in self.buttons.items():
            if self.running:
                continue
            if sid in gated:
                allowed, reason = self._class_allowed(sid)
                btn.config(state="normal" if allowed else "disabled")
                if not allowed:
                    self.step_labels[sid] = reason
                    if reason not in hints:
                        hints.append(reason)
                else:
                    self.step_labels[sid] = self.step_map.get(sid, {}).get("name", "")
            else:
                btn.config(state="normal")

        self.hint_var.set("；".join(hints[:2]))

    # ---------------- 日志 ----------------
    def _append(self, text, tag="out"):
        stamp = datetime.now().strftime("%H:%M:%S")
        line = "[%s] %s" % (stamp, text)
        self.log_buffer.append(line)
        self.output.configure(state="normal")
        self.output.insert("end", line + "\n", tag)
        self.output.see("end")
        self.output.configure(state="disabled")
        try:
            with open(RUN_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    # ---------------- 真实步骤 ----------------
    def run_check_env(self, step):
        """步骤 1：跑 check_env.py，解析 JSON结果 行，逐项打 ✅/❌。"""
        cmd = run_child_cmd(resource_path(step["resource"]), self._resolve_args(step))
        captured = []

        def sink(kind, line):
            if kind == "out" and (line.startswith("[OK") or line.startswith("[FAIL")
                                  or line.startswith("JSON结果:")):
                captured.append(line)
                return
            self.q.put((kind, line))

        rc, err = run_step(cmd, cwd=str(resource_base()),
                           timeout=step.get("timeout_sec", 90), sink=sink)

        results = None
        for line in captured:
            if line.startswith("JSON结果:"):
                try:
                    parsed = json.loads(line.split(":", 1)[1].strip())
                    if isinstance(parsed, list):
                        results = parsed
                except Exception:
                    pass

        if results is None:
            results = []
            for line in captured:
                m = CHECK_LINE_RE.match(line)
                if m:
                    results.append({
                        "ok": m.group(1) == "OK",
                        "name": m.group(2).strip(),
                        "hint": m.group(3).strip(),
                    })

        ok_count = 0
        for item in results:
            ok = bool(item.get("ok"))
            ok_count += 1 if ok else 0
            self.q.put(("check", ok, item.get("name", ""), item.get("hint", "")))
        if results:
            self.q.put(("log", "自检汇总：✅ %d / ❌ %d（必过项失败时返回码为 1）"
                        % (ok_count, len(results) - ok_count), "info"))
        else:
            self.q.put(("log", "未能解析自检结果，请查看上方原始输出。", "warn"))
        return rc, err

    def run_scan_new(self, step):
        """步骤 1.5：跑 scan_new.py，读 new_items.json 推给 GUI。"""
        cmd = run_child_cmd(resource_path(step["resource"]), self._resolve_args(step))
        rc, err = run_step(cmd, cwd=str(resource_base()),
                           timeout=step.get("timeout_sec", 180),
                           sink=lambda kind, line: self.q.put((kind, line)))
        if rc == 0:
            try:
                data = json.loads(NEW_ITEMS.read_text(encoding="utf-8"))
                counts = {c: len(data.get(c) or []) for c in "ABCD"}
                self.q.put(("scan_counts", counts))
            except Exception as exc:
                self.q.put(("log", "读取 new_items.json 失败：%s" % exc, "err"))
        return rc, err

    def run_start_backend(self, step):
        """步骤 2：先释放后端文件；8080 已占用则复用，否则以代理环境启动。

        无论复用还是新启动，都把本次应注入的代理 env 打印到输出框，便于确认
        FANZA 地区限制相关配置。复用分支不改动已有进程，只提示需手动确认节点。
        """
        try:
            exe = ensure_backend()
        except Exception as exc:
            return 1, "释放后端失败：%s" % exc

        # 统一打印代理配置（复用与启动两分支共用）
        self.q.put(("log", "本次后端代理配置 env：", "info"))
        self.q.put(("log", "  HTTP_PROXY  = %s" % PROXY_URL, "info"))
        self.q.put(("log", "  HTTPS_PROXY = %s" % PROXY_URL, "info"))
        self.q.put(("log", "  NO_PROXY    = %s" % NO_PROXY_VALUE, "info"))
        self.q.put(("log", "  （FANZA 需日本 Tokyo 节点；请在 Clash Verge 确认）", "warn"))

        if port_open("127.0.0.1", BACKEND_PORT):
            self.q.put(("log", "后端文件已就绪：%s" % exe, "info"))
            self.q.put(("log", "后端已在运行：127.0.0.1:%d，跳过启动" % BACKEND_PORT, "warn"))
            self.q.put(("log", "注意：8080 已被现有进程占用，本次未重新注入上面的 env；"
                               "该进程的实际代理节点无法从此处确认，请检查它的启动方式或 Clash 当前节点。", "warn"))
            return 0, ""

        env = os.environ.copy()
        env.pop("http_proxy", None)
        env.pop("https_proxy", None)
        env["HTTP_PROXY"] = PROXY_URL
        env["HTTPS_PROXY"] = PROXY_URL
        env["NO_PROXY"] = NO_PROXY_VALUE
        self.q.put(("log", "已将上面的 env 注入新启动的后端进程。", "ok"))

        args = [str(exe), "-dsn", "metatube.db", "-port", str(BACKEND_PORT)]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            proc = subprocess.Popen(
                args, cwd=str(BACKEND_DIR), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=flags,
            )
        except Exception as exc:
            return 1, "启动后端失败：%s" % exc

        self.backend_proc = proc
        self.q.put(("ctrl", "backend_pid", proc.pid))
        self.q.put(("log", "后端进程已启动 PID=%s，工作目录 %s" % (proc.pid, BACKEND_DIR), "info"))
        for stream, kind in ((proc.stdout, "out"), (proc.stderr, "err")):
            threading.Thread(
                target=_pump_stream,
                args=(stream, kind, lambda k, line: self.q.put((k, line))),
                daemon=True,
            ).start()

        for _ in range(25):
            if proc.poll() is not None:
                return 1, "后端进程提前退出，返回码 %s" % proc.returncode
            if port_open("127.0.0.1", BACKEND_PORT, timeout=0.5):
                self.q.put(("log", "后端就绪：127.0.0.1:%d 已监听；请确认 Clash 为日本节点"
                            % BACKEND_PORT, "ok"))
                return 0, ""
            time.sleep(0.2)

        self.q.put(("log", "后端已启动但 %d 尚未监听，请查看上方输出" % BACKEND_PORT, "warn"))
        return 0, ""

    def run_bat_step(self, sid, step):
        """步骤 3~8：从 scripts\\ 目录执行发布版 bat。"""
        try:
            scripts = release_scripts()
        except Exception as exc:
            return 1, "释放脚本失败：%s" % exc

        bat = scripts / step["resource"]
        if not bat.exists():
            return 1, "找不到脚本：%s" % bat
        self.q.put(("log", "工作目录：%s" % scripts, "info"))

        cmd = quote_cmd([str(bat)] + self._resolve_args(step))
        # 业务脚本从环境变量取后端地址，默认本机 8080；显式注入避免依赖固定 IP。
        # --windowed 下 urllib 读小写代理变量会触发 FileNotFoundError，统一清掉小写项。
        env_extra = {
            "JELLYFIN_METATUBE_URL": "http://127.0.0.1:%d" % BACKEND_PORT,
            "http_proxy": None, "https_proxy": None,
            "NO_PROXY": NO_PROXY_VALUE,
        }
        rc, err = run_step(cmd, cwd=str(scripts), env_extra=env_extra,
                           timeout=step.get("timeout_sec", 180),
                           sink=lambda kind, line: self.q.put((kind, line)))

        # 手机离线翻译 bat 把报告与断点拉到 scripts\，这里同步回 runtime data\
        # 断点在容器内的原件保留（翻译脚本跨次续传要用），电脑副本仅供查看/备份。
        # 谷歌机翻在 PC 侧直接写 data\，其断点文件独立，不能拿旧副本覆盖。
        if sid in REPORT_SCRIPT_STEPS and self.translate_provider == PROVIDER_OFFLINE:
            for name, dest in (("overview_report.json", OVERVIEW_REPORT),
                               ("overview_done.json", OVERVIEW_DONE)):
                pulled = scripts / name
                if pulled.exists():
                    try:
                        shutil.copy2(str(pulled), str(dest))
                        self.q.put(("log", "%s 已同步：%s" % (name, dest), "ok"))
                    except Exception as exc:
                        self.q.put(("log", "同步 %s 失败：%s" % (name, exc), "err"))
        return rc, err

    def run_google_step(self, sid, step):
        """步骤 7/8 的谷歌机翻分支：PC 侧脚本，经本机代理访问在线接口。

        仅在用户显式选择该引擎后调用；脚本自身也只处理含日文假名的 Overview，
        断点与报告独立于手机离线引擎，避免相互覆盖。
        """
        try:
            scripts = release_scripts()
        except Exception as exc:
            return 1, "释放脚本失败：%s" % exc
        script = scripts / "google_overview.py"
        if not script.exists():
            return 1, "找不到脚本：%s" % script

        engine_args = (step.get("args_by_engine") or {}).get("google")
        if engine_args is None:
            engine_args = step.get("args") or []
        cmd = run_child_cmd(script, self._resolve_args({"args": engine_args}))

        env_extra = {
            "JELLYFIN_URL": self.jf_url,
            "JELLYFIN_TOKEN": self.jf_token,
            "JELLYFIN_LIBRARY_ID": self.library_id,
            "GOOGLE_TRANSLATE_PROXY": self.google_proxy,
            # 同时存在大小写代理变量会导致部分 Windows API 抛重复键错误
            "http_proxy": None,
            "https_proxy": None,
        }
        if self.google_url:
            env_extra["JELLYFIN_GOOGLE_URL"] = self.google_url

        self.q.put(("log", "翻译引擎：谷歌机翻（在线）", "warn"))
        self.q.put(("log", "简介会经 %s 外发到 Google，请确认可接受。"
                    % self.google_proxy, "warn"))
        self.q.put(("log", "工作目录：%s" % scripts, "info"))
        rc, err = run_step(
            cmd, cwd=str(scripts), env_extra=env_extra,
            timeout=step.get("timeout_sec", 1800),
            sink=lambda kind, line: self.q.put((kind, line)),
        )
        self.q.put(("log", "谷歌机翻报告：%s" % OVERVIEW_REPORT_GOOGLE, "info"))
        return rc, err

    def run_open_report(self, step):
        """步骤 9：系统默认程序打开报告 + 提示强刷。"""
        report = OVERVIEW_REPORT
        if not report.exists():
            pulled = SCRIPTS_DIR / "overview_report.json"
            if pulled.exists():
                try:
                    shutil.copy2(str(pulled), str(report))
                except Exception:
                    pass
        if not report.exists():
            self.q.put(("log", "报告尚未生成，请先运行步骤 6 / 7 / 8。", "warn"))
            return 1, "overview_report.json 不存在"
        try:
            if sys.platform == "win32":
                os.startfile(str(report))  # 明确要求用系统默认程序打开
            else:
                subprocess.Popen(["xdg-open", str(report)])
        except Exception as exc:
            return 1, "打开报告失败：%s" % exc
        self.q.put(("log", "已用系统默认程序打开：%s" % report, "ok"))
        self.q.put(("log", "Jellyfin 影片页 Ctrl+F5 强刷", "info"))
        return 0, ""

    # ---------------- 执行调度 ----------------
    def execute_step(self, sid):
        if self.running:
            self._append("已有步骤正在运行，请等待完成后再点。", "warn")
            return

        # 执行前重读 new_items.json 判空置灰，防止清单变化后误点
        self.refresh_state()
        step = self.step_map.get(sid)
        btn = self.buttons.get(sid)
        if not step or not btn:
            return
        if str(btn["state"]) == "disabled":
            self._append("步骤 %s 当前不可执行：%s" % (sid, self.step_labels.get(sid, "条件未满足")), "warn")
            return
        allowed, reason = self._class_allowed(sid)
        if not allowed:
            self._append("步骤 %s 当前不可执行：%s" % (sid, reason), "warn")
            return

        if step.get("confirm_before_run"):
            extra = ""
            if sid == "8":
                extra = "\n\n本次翻译引擎：%s" % self._provider_name()
                if self.translate_provider == PROVIDER_GOOGLE:
                    extra += ("\n注意：简介会经 %s 外发到 Google，请确认可接受。"
                              % self.google_proxy)
            ok = messagebox.askyesno(
                "确认执行",
                "步骤 %s「%s」会写入数据，确定现在执行吗？%s"
                % (sid, step.get("name", ""), extra),
            )
            if not ok:
                self._append("已取消步骤 %s" % sid, "warn")
                return

        self.running = True
        self.current_step = sid
        self.icons[sid].set(ICONS["running"])
        btn.config(text="运行中…", state="disabled")
        for other, button in self.buttons.items():
            if other != sid:
                button.config(state="disabled")
        if sid in ("5", "8"):
            self.progress_var.set("进度：已启动，等待输出…")
        self.q.put(("log", "即将执行：%s %s" % (sid, step.get("name", "")), "info"))

        worker = threading.Thread(target=self._worker, args=(sid, step), daemon=True)
        worker.start()

    def _worker(self, sid, step):
        if sid == "1":
            rc, err = self.run_check_env(step)
        elif sid == "1.5":
            rc, err = self.run_scan_new(step)
        elif sid == "2":
            rc, err = self.run_start_backend(step)
        elif sid in ("7", "8") and self.translate_provider == PROVIDER_GOOGLE:
            rc, err = self.run_google_step(sid, step)
        elif sid in ("3", "4", "5", "6", "7", "8"):
            rc, err = self.run_bat_step(sid, step)
        elif sid == "9":
            rc, err = self.run_open_report(step)
        else:
            rc, err = 1, "未知步骤 %s" % sid

        self.q.put(("log", "返回码：%s" % rc, "info" if rc == 0 else "err"))
        if rc != 0:
            title, hint = from_returncode(rc, err)
            self.q.put(("log", "返回码 %s → %s → %s" % (rc, title, hint or "无建议"), "err"))
        self.q.put(("ctrl", "done", sid, rc, err))

    # ---------------- 队列消费（GUI 线程） ----------------
    def _poll(self):
        try:
            while True:
                self._handle_msg(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._poll)

    def _handle_msg(self, msg):
        kind = msg[0]
        if kind == "out":
            line = msg[1]
            self._append(line, "out")
            if self.current_step in ("5", "8"):
                progress = parse_progress(line)
                if progress:
                    self.progress_var.set("进度：已处理 %d/%d" % progress)
        elif kind == "err":
            self._append(msg[1], "err")
        elif kind == "log":
            self._append(msg[1], msg[2] if len(msg) > 2 else "out")
        elif kind == "check":
            _, ok, name, hint = msg
            self._append("%s %s — %s" % ("✅" if ok else "❌", name, hint),
                         "ok" if ok else "err")
        elif kind == "scan_counts":
            counts = msg[1]
            self._append("扫描结果：A 新片 %d | B 待补封面 %d | C 待翻译 %d | D 需先刮削 %d"
                         % (counts.get("A", 0), counts.get("B", 0),
                            counts.get("C", 0), counts.get("D", 0)), "info")
            self.refresh_state()
        elif kind == "ctrl" and msg[1] == "done":
            _, _, sid, rc, _err = msg
            self.icons[sid].set(ICONS["ok"] if rc == 0 else ICONS["fail"])
            self.running = False
            self.current_step = None
            self.progress_var.set("进度：—")
            btn = self.buttons.get(sid)
            if btn is not None:
                btn.config(text="执行本步（需确认）"
                           if self.step_map.get(sid, {}).get("confirm_before_run")
                           else "执行本步")
            if sid == "2" and rc != 0 and self.backend_proc is not None:
                kill_tree(self.backend_pid)
                self.backend_pid = None
                self.backend_proc = None
            self.refresh_state()
            if sid == "1.5" and rc == 0:
                self._append("扫描完成：顶部状态已刷新，步骤 3~8 按 B/C 列表解锁。", "ok")
        elif kind == "ctrl" and msg[1] == "backend_pid":
            self.backend_pid = msg[2]

    # ---------------- 右侧常驻操作 ----------------
    def do_rescan(self):
        self.execute_step("1.5")

    def reset_snapshot(self):
        if self.running:
            self._append("运行中，不能重置快照。", "warn")
            return
        for path in (SNAPSHOT, NEW_ITEMS):
            try:
                if path.exists():
                    path.unlink()
            except Exception as exc:
                self._append("删除 %s 失败：%s" % (path.name, exc), "err")
        for sid in ("3", "4", "5", "6", "7", "8"):
            self.icons[sid].set(ICONS["pending"])
        self.refresh_state()
        self._append("快照与待办清单已重置，请重新扫描。", "warn")

    def clean_data(self):
        if self.running:
            self._append("运行中，不能清理数据。", "warn")
            return
        if not messagebox.askyesno("确认清理",
                                   "将删除翻译断点、报告与运行日志（不删除 Jellyfin 数据）。继续？"):
            return
        for path in (OVERVIEW_DONE, OVERVIEW_DONE_GOOGLE,
                     OVERVIEW_REPORT, OVERVIEW_REPORT_GOOGLE, RUN_LOG):
            try:
                if path.exists():
                    path.unlink()
            except Exception as exc:
                self._append("删除 %s 失败：%s" % (path.name, exc), "err")
        self._append("运行时数据已清理（user_settings.json 保留）。", "warn")

    def save_log(self):
        path = filedialog.asksaveasfilename(
            title="保存运行日志", defaultextension=".log",
            filetypes=[("日志文件", "*.log"), ("文本文件", "*.txt")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.log_buffer) + "\n")
            self._append("日志已保存到：%s" % path, "ok")
        except Exception as exc:
            self._append("保存日志失败：%s" % exc, "err")

    def on_close(self):
        if self.backend_pid:
            self._append("关闭窗口，正在终止后端进程树 PID=%s" % self.backend_pid, "warn")
            kill_tree(self.backend_pid)
        self.root.destroy()


def install_https_support():
    """打包后修复 urllib 的 HTTPS 初始化（GUI 主进程与 --_child 子进程都要用）。

    --windowed 打包后 ssl.create_default_context() 会抛 FileNotFoundError，
    而构建任何 urllib opener 时（即使请求的是 http）都会创建 HTTPSHandler。
    旧版只把 HTTPSHandler.__init__ 换成空实现，仅适用于纯 http；谷歌机翻与
    配置向导的「测试连接」需要真实 HTTPS，因此显式构造 SSLContext 并加载
    随包 cacert.pem：既绕开默认证书路径搜索，又保留证书校验。
    """
    if getattr(install_https_support, "_installed", False):
        return
    install_https_support._installed = True
    if not getattr(sys, "frozen", False):
        return
    ca = resource_path("cacert.pem")
    if ca.exists():
        os.environ["SSL_CERT_FILE"] = str(ca)
    try:
        import http.client as _hc
        import urllib.request as _ur
        import ssl as _ssl

        def _safe_https_init(self, debuglevel=None, context=None, check_hostname=None):
            _ur.AbstractHTTPHandler.__init__(
                self,
                debuglevel if debuglevel is not None else _hc.HTTPSConnection.debuglevel,
            )
            if context is None:
                # 构建机的 codex 版 ssl.py 在 SSLContext.__new__ 里额外加载
                # Lib/codex-rejected-cas.pem；打包后 __file__ 指向 PYZ 内路径，
                # 该加载必抛 FileNotFoundError。临时把 __new__ 换成 C 层实现，
                # 仍构造 Python 层 SSLContext（保留 wrap_socket 等方法）。
                try:
                    _ssl.SSLContext.__new__ = _ssl._SSLContext.__new__
                except Exception:
                    pass
                context = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
                if ca.exists():
                    context.load_verify_locations(cafile=str(ca))
                else:
                    context.check_hostname = False
                    context.verify_mode = _ssl.CERT_NONE
            if check_hostname is not None:
                context.check_hostname = check_hostname
            self._context = context

        _ur.HTTPSHandler.__init__ = _safe_https_init
    except Exception:
        pass


def run_payload_as_child(argv):
    """打包后让 exe 自身充当 Python 解释器：exe --_child <脚本> [args...]。

    源码运行时不会走到这里（走 __main__ 正常分支）。这样目标机器无需装 Python，
    也无需随包释放 python.exe；bat 与 run_check_env/run_scan_new 统一经此执行。
    返回 True 表示本次是子脚本调用（调用方应立即结束，不再启动 GUI）。
    """
    if len(argv) < 3 or argv[1] != CHILD_FLAG:
        return False
    script = argv[2]
    install_https_support()
    # --windowed 打包后没有控制台，sys.stdout/stderr 可能是 None；
    # 父进程用 PIPE 捕获，这里必须重建为可写的 UTF-8 流，否则子脚本 print 会崩。
    if sys.stdout is None:
        sys.stdout = io.TextIOWrapper(open(1, "wb", buffering=0),
                                      encoding="utf-8", errors="replace", newline="\n")
    if sys.stderr is None:
        sys.stderr = io.TextIOWrapper(open(2, "wb", buffering=0),
                                      encoding="utf-8", errors="replace", newline="\n")
    # 固定 UTF-8 输出，与父进程 run_step 的 encoding='utf-8' 对齐
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    # 让脚本能像 __main__ 一样运行（脚本内 sys.exit(main()) 抛 SystemExit 属预期）
    g = {"__name__": "__main__", "__file__": script, "__package__": None}
    sys.argv = [script] + argv[3:]
    try:
        code = compile(Path(script).read_bytes(), script, "exec")
        exec(code, g)
    except SystemExit:
        pass
    except Exception as exc:
        sys.stderr.write("[child error] %s\n" % exc)
        sys.exit(1)
    return True


def main():
    # --windowed 打包后无控制台，子脚本调用必须先分发，绝不启动 GUI
    if getattr(sys, "frozen", False) and run_payload_as_child(sys.argv):
        return
    # GUI 主进程的「测试连接」/谷歌机翻也走 urllib，必须与子进程同样修复 HTTPS
    install_https_support()
    setup_console()
    root = tk.Tk()
    ToolboxApp(root)
    root.mainloop()


# 打包注意：ALL_SCRIPT_FILES(steps/check_env/scan_new/error_codes/paths/batch_*)
# 全部用 --add-data 随 exe 打包；后端二进制用 --add-binary 放到 backend/。
# 子脚本经 exe --_child 执行，目标机器无需另装 Python。
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    main()

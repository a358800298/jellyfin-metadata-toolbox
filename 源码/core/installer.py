# -*- coding: utf-8 -*-
"""
自适应安装（第 8 轮 · 段 4 / 段 5）
====================================
判定树（段 4，照抄）：

    点「安装 PC 离线」
        ↓
    detect_arch()
        ├ x64 / unknown → 自动安装
        │       ↓
        │   detect_installer_type()
        │       ├ inno / nsis / installshield → 静默装 → 探服务 → 回填 127.0.0.1:11434
        │       └ unknown → 转手动指南
        │
        └ arm64 → 弹「推荐切 NAS」窗（见段 5）

红线（段 5）：ARM64 分支禁止调用任何安装命令。本模块把「唯一能装东西的入口」
收拢在 install_pc() 一个函数里，界面层只有 x64 分支会调它（见 widgets/deploy_dialog.py
里 ARM64 弹窗的实现注释与第 9 节 grep 自检）。
"""

import ctypes
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

try:
    from core import checksum, downloader
    from core.probe import MODEL_PORT, http_json, save_settings
except ImportError:  # 源码直接跑 core/installer.py 时的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import checksum, downloader
    from core.probe import MODEL_PORT, http_json, save_settings

# ---------------------------------------------------------------- 常量

OLLAMA_EXE_NAME = "ollama.exe"
INSTALL_TIMEOUT = 300            # 段 5：安装超时 5 分钟
PROBE_TIMEOUT = 3

# 段 5 静默参数表（写死，不试错）
SILENT_ARGS = {
    "inno": '/DIR="{dir}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
    "nsis": "/S /D={dir}",          # /D= 必须最后、不带引号
    "installshield": '/s /v"/qn INSTALLDIR=\\"{dir}\\""',
}

INSTALLER_KINDS = ("inno", "nsis", "installshield")
MODEL_TAG = "qwen2.5:1.5b"


# ---------------------------------------------------------------- 检测

def detect_arch():
    """三重校验，任一命中 arm64 即按 arm 处理（宁保守）。"""
    import platform
    signals = [
        platform.machine().lower(),
        os.environ.get('PROCESSOR_ARCHITECTURE', '').lower(),
        os.environ.get('PROCESSOR_ARCHITEW6432', '').lower(),
    ]
    if any('arm64' in s for s in signals):
        return 'arm64'
    if any(('amd64' in s or 'x86_64' in s) for s in signals):
        return 'x64'
    return 'unknown'


def detect_installer_type(exe_path):
    """读前 2MB 文件头判定，不执行。"""
    with open(exe_path, 'rb') as f:
        head = f.read(2 * 1024 * 1024).lower()
    if b'inno setup' in head or b'innounp' in head:
        return 'inno'
    if b'nullsoft' in head or b'nsis' in head:
        return 'nsis'
    if b'installshield' in head:
        return 'installshield'
    return 'unknown'


def probe_ollama(url=None, timeout=PROBE_TIMEOUT):
    """返回 (ok: bool, model_count: int)。"""
    url = (url or "http://127.0.0.1:%d" % MODEL_PORT).rstrip("/")
    try:
        data = http_json(url + "/api/tags", timeout=timeout)
    except Exception:
        return False, 0
    models = data.get("models") if isinstance(data, dict) else None
    return True, len(models or [])


# ---------------------------------------------------------------- 默认目录

def default_install_dir():
    """段 5：默认目录不改，用 Ollama 官方默认 %LOCALAPPDATA%\\Programs\\Ollama。

    注意这与附 3 §7 的 D:\\JellyfinToolbox\\runtime\\ollama 冲突，
    段 5 是更晚的指令，以段 5 为准（见第 8 轮交付说明「规格冲突」一节）。

    第 8 轮 6–10 段前置决议第 1/4 条已拍板：
      · 固定此目录、只读展示、无盘符自选；附 3 §7 与 §3 步骤 3 一并作废；
      · 不设 OLLAMA_MODELS，模型落 Ollama 自己的 %USERPROFILE%\\.ollama\\models，
        避免覆盖用户已有的环境变量原值（卸载时也不用还原）。
    """
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return str(Path(local) / "Programs" / "Ollama")


def ollama_exe():
    """先找默认安装目录，再退回 PATH。"""
    p = Path(default_install_dir()) / OLLAMA_EXE_NAME
    if p.exists():
        return str(p)
    return shutil.which(OLLAMA_EXE_NAME) or ""


# ---------------------------------------------------------------- 安装包定位

def installer_search_paths():
    """安装包只从这些位置找，不联网下载（下载环节不在段 4/5 的判定树里）。"""
    local = os.environ.get("LOCALAPPDATA") or ""
    profile = os.environ.get("USERPROFILE") or str(Path.home())
    paths = [
        Path(local) / "JellyfinToolbox" / "downloads",
        Path(profile) / "Downloads",
        Path(os.environ.get("TEMP") or ""),
    ]
    return [p for p in paths if str(p)]


def locate_installer():
    """返回 (path, searched)。path 为 None 表示没找到。"""
    searched = []
    for d in installer_search_paths():
        searched.append(str(d))
        try:
            if not d.exists():
                continue
            hits = sorted(d.glob("OllamaSetup*.exe"), key=lambda p: p.stat().st_mtime,
                          reverse=True)
            if hits:
                return str(hits[0]), searched
        except Exception:
            continue
    return None, searched


# ---------------------------------------------------------------- 静默参数

def _short_path(p):
    """NSIS 的 /D= 不允许带引号，路径里有空格时用 8.3 短名兜一圈。"""
    try:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, 260):
            return buf.value or str(p)
    except Exception:
        pass
    return str(p)


def build_silent_args(kind, target_dir):
    """按段 5 的表生成参数串（不含 exe 本身），字符串原样拼进命令行。

    这里刻意返回**字符串**而不是列表：inno 的 /DIR="..." 与 installshield 的
    /v"/qn INSTALLDIR=\\"...\\"" 都依赖精确的引号形态，交给 subprocess.list2cmdline
    二次转义会变成 /DIR=\\"...\\"，安装器可能解析失败。
    """
    if kind not in SILENT_ARGS:
        raise ValueError("未知安装包类型：%s" % kind)
    if kind == "nsis":
        d = _short_path(target_dir)
        if " " in d:
            raise ValueError("路径含空格且拿不到 8.3 短名，NSIS 无法静默指定目录")
        return SILENT_ARGS["nsis"].format(dir=d)     # /D= 必须在最后、不带引号
    return SILENT_ARGS[kind].format(dir=target_dir)


def build_command(exe_path, kind, target_dir):
    """完整命令行字符串（exe 路径带引号 + 静默参数）。"""
    return '"%s" %s' % (exe_path, build_silent_args(kind, target_dir))


# ---------------------------------------------------------------- 安装

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _kill_tree(pid):
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=10, creationflags=_NO_WINDOW)
    except Exception:
        pass


def install_pc(exe_path, target_dir=None, on_log=None, timeout=INSTALL_TIMEOUT,
               should_stop=None):
    """x64 分支的静默安装。返回 (ok, message)。

    流程严格按段 4/5：识别类型 → 静默装（5 分钟超时，超时杀进程）→ 探服务
    → 不通再 start ollama serve 探一次 → 仍不通报错转手动。
    **不做**下载、不拉模型（都不在段 4/5 内）。
    """
    log = on_log or (lambda s: None)
    target = target_dir or default_install_dir()

    if not exe_path or not os.path.exists(exe_path):
        return False, "未找到 OllamaSetup.exe"
    try:
        kind = detect_installer_type(exe_path)
    except Exception as e:
        return False, "读安装包失败：%s" % e
    if kind == "unknown":
        log("安装包类型无法识别（前 2MB 未见 inno / nsis / installshield 标识）")
        return False, "安装包类型无法识别，请按手动指南安装"

    try:
        cmdline = build_command(exe_path, kind, target)
    except ValueError as e:
        return False, str(e)

    log("识别为 %s，静默安装到 %s" % (kind, target))
    log("命令：" + cmdline)
    try:
        proc = subprocess.Popen(cmdline, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=_NO_WINDOW)
    except Exception as e:
        return False, "启动安装程序失败：%s" % e

    t0 = time.time()
    while True:
        if should_stop and should_stop():
            _kill_tree(proc.pid)
            return False, "用户取消"
        rc = proc.poll()
        if rc is not None:
            break
        if time.time() - t0 > timeout:
            _kill_tree(proc.pid)
            log("安装超时（>%ds），已终止进程" % timeout)
            return False, "安装超时（超过 %d 秒），已终止" % timeout
        time.sleep(0.5)

    log("安装进程退出码 %s（耗时 %.0fs）" % (rc, time.time() - t0))

    ok, n = probe_ollama(timeout=PROBE_TIMEOUT)
    if ok:
        log("服务已就绪，模型数 %d" % n)
        return True, "已安装，服务在线（模型 %d 个）" % n

    log("首次探活失败，尝试 ollama serve")
    if not start_serve(log):
        return False, "安装完成但本机没有 ollama.exe，请按手动指南检查"
    # 段 5 写的是「再探一次」；serve 起来到真正监听有 1~3s 延迟，一次探往往还早，
    # 这里最多探 3 次、每次间隔 2s（合计 6s），之后按失败转手动指南。
    # ★ 这是段 5「再探一次」的唯一容差实现，非擅自加需求（第 8 轮 6–10 段前置决议第 3 条）。
    #   下一轮若要改回严格一次，只改这个 range(3) 与 sleep(2)，别处没有第二份重试逻辑。
    for i in range(3):
        time.sleep(2)
        ok, n = probe_ollama(timeout=PROBE_TIMEOUT)
        if ok:
            log("服务已就绪，模型数 %d" % n)
            return True, "已安装，服务在线（模型 %d 个）" % n
        log("第 %d 次重试仍不通" % (i + 1))

    return False, "安装完成但服务未响应，请按手动指南检查"


def start_serve(on_log=None):
    """后台拉起 ollama serve（不阻塞界面）。"""
    log = on_log or (lambda s: None)
    exe = ollama_exe()
    if not exe:
        log("未找到 ollama.exe，跳过启动")
        return False
    if exe.lower() == OLLAMA_EXE_NAME:
        argv = [OLLAMA_EXE_NAME, "serve"]
    else:
        argv = [exe, "serve"]
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=_NO_WINDOW, close_fds=True)
        log("已启动：" + " ".join(argv))
        return True
    except Exception as e:
        log("启动失败：%s" % e)
        return False


def clear_port_forward(port=MODEL_PORT, cfg=None, on_log=None):
    """切到 PC 引擎前，移除旧版自检遗留的 adb forward tcp:<port>。

    当前代码已不用端口转发（手机侧在容器内直连 127.0.0.1），历史 forward 会
    占住本机 11434 让 Ollama 起不来。只移除这一个端口，不动其他转发；
    没 adb / 没转发 / 失败都静默，绝不阻断安装。返回 (removed, detail)。
    """
    try:
        from core import adb, probe
        cfg = cfg or probe.load_settings()
        rc, out, _err = adb.run(cfg, ["forward", "--list"], timeout=adb.TIMEOUT_ADB)
        if rc != 0 or not out:
            return False, ""
        target = "tcp:%d" % port
        serials = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == target:
                serials.append(parts[0])
        if not serials:
            return False, ""
        for serial in serials:
            adb.run(cfg, ["-s", serial, "forward", "--remove", target],
                    timeout=adb.TIMEOUT_ADB)
        detail = "已移除历史遗留的 adb 端口转发 tcp:%d（切到 PC 引擎）" % port
        if on_log:
            on_log(detail)
        return True, detail
    except Exception:
        return False, ""


def model_pulled(tag=MODEL_TAG, url=None, timeout=6):
    """服务在线时，/api/tags 里是否已有指定模型（按名字前缀匹配）。

    Ollama 的 tag 形如 ``qwen2.5:1.5b``，而 /api/tags 返回的 name 可能是
    ``qwen2.5:1.5b`` 或 ``qwen2.5:1.5b-latest``，所以用 ``tag`` 开头匹配。
    """
    u = (url or ("http://127.0.0.1:%d" % MODEL_PORT)).rstrip("/")
    try:
        data = http_json(u + "/api/tags", timeout=timeout)
    except Exception:
        return False
    models = data.get("models") if isinstance(data, dict) else None
    for m in models or []:
        name = (m.get("name") or "") if isinstance(m, dict) else ""
        if name.startswith(tag):
            return True
    return False


def pull_model(tag=MODEL_TAG, on_log=None, should_stop=None, timeout=900,
               url=None):
    """ollama pull <tag>，流式回报进度；可取消、超时杀进程。

    返回 (ok, message)。Ollama 的 pull 进度写到 stderr 且用 \r 刷新，
    所以 stdout/stderr 合并后按块读、只保留尾部一段再抽百分比。
    """
    log = on_log or (lambda s: None)
    exe = ollama_exe()
    if not exe:
        return False, "未找到 ollama.exe，无法拉取模型"
    argv = [exe, "pull", tag]
    log("正在拉取模型 %s（首次约 1 GB，请耐心等待）…" % tag)
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=_NO_WINDOW, bufsize=0)
    except Exception as e:
        return False, "启动 ollama pull 失败：%s" % e

    tail = {"s": ""}

    def drain():
        try:
            while True:
                chunk = proc.stdout.read(256)
                if not chunk:
                    break
                tail["s"] = (tail["s"] + chunk.decode("utf-8", "replace"))[-8192:]
        except Exception:
            pass

    threading.Thread(target=drain, daemon=True, name="ollama-pull-reader").start()
    t0 = time.time()
    last_pct = -1
    while True:
        rc = proc.poll()
        if rc is not None:
            break
        if should_stop and should_stop():
            _kill_tree(proc.pid)
            return False, "用户取消"
        if time.time() - t0 > timeout:
            _kill_tree(proc.pid)
            return False, "拉取模型超时（超过 %d 秒）" % timeout
        pcts = re.findall(r"(\d{1,3})%", tail["s"])
        if pcts:
            p = int(pcts[-1])
            if p != last_pct:
                last_pct = p
                log("拉取模型 %s：%d%%" % (tag, p))
        time.sleep(0.5)
    if rc != 0:
        return False, "ollama pull 退出码 %s：%s" % (rc, (tail["s"] or "")[-300:] or "无输出")
    log("模型 %s 拉取完成" % tag)
    return True, "模型 %s 已就绪" % tag


def install_and_pull(on_log=None, should_stop=None, download_progress=None,
                     timeout=INSTALL_TIMEOUT, pull_timeout=900):
    """PC 一键安装全流程（第 14 轮批二）：定位/下载 → 校验 → 静默安装 →
    起服务 → 拉 qwen2.5:1.5b → 回填设置，任一步失败即停并给出原因。

    与既有 ``DeployDialog``（段 4/5，只装不拉模型）互补：这里供
    ``core.model_check.fix(ACT_INSTALL_PC)`` 调用，装完就能直接开工。
    """
    log = on_log or (lambda s: None)
    clear_port_forward(on_log=log)   # 旧版自检的 adb forward 会占住 11434
    st = downloader.status()
    ent = st.get("entry") or {}
    path = locate_installer()[0]

    # 本地已有包：先验，坏包删掉重下（红线 3：绝不执行未校验的安装包）
    if path:
        chk = checksum.verify_file(path, ent.get("sha256") or "", ent.get("size") or 0)
        if chk["ok"]:
            log("本地安装包校验通过，跳过下载：%s" % path)
        else:
            log("本地安装包校验失败（%s），重新下载" % chk.get("reason") or "")
            try:
                os.remove(path)
            except Exception:
                pass
            path = None

    if not path:
        if not st.get("ok"):
            return False, st.get("reason") or "下载清单不可用，无法一键安装"
        log("从官方源下载 OllamaSetup.exe…")
        try:
            path = str(downloader.download(
                ent.get("url") or "", downloader.dest_path(),
                expected_sha256=ent.get("sha256") or "", expected_size=ent.get("size") or 0,
                cancel_flag=should_stop, no_proxy=bool(ent.get("no_proxy")),
                on_event=download_progress))
        except downloader.DownloadError as e:
            return False, "下载安装包失败：%s" % (e.message or e.code)

    ok, msg = install_pc(path, on_log=log, should_stop=should_stop, timeout=timeout)
    if not ok:
        return False, msg
    if not start_serve(on_log=log):
        return False, "Ollama 已安装，但无法启动服务"
    ok, msg = pull_model(on_log=log, should_stop=should_stop, timeout=pull_timeout)
    if not ok:
        return False, msg
    backfill_settings("offline-pc", "http://127.0.0.1:%d" % MODEL_PORT)
    log("PC 一键安装完成，已切换到 PC 离线引擎")
    return True, "Ollama 与模型 %s 已就绪，可开始翻译" % MODEL_TAG


def backfill_settings(mode, url=None):
    """部署完成后回填 ollama_url / translate_mode（附 3 §4 完成页）。"""
    patch = {"translate_mode": mode}
    if url:
        patch["ollama_url"] = url.rstrip("/")
    return save_settings(patch)


def pull_command(tag=MODEL_TAG):
    return "ollama pull %s" % tag


def deploy_log(msg):
    """部署过程写 logs/deploy.log（附 3 §5）；写失败吞掉，不影响部署。"""
    try:
        from paths import LOGS_DIR, ensure_runtime_dirs
        ensure_runtime_dirs()
        path = LOGS_DIR / "deploy.log"
        if path.exists() and path.stat().st_size > 4 * 1024 * 1024:
            try:
                path.unlink()
            except Exception:
                pass
        with open(str(path), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    print("detect_arch()      :", detect_arch())
    print("default_install_dir:", default_install_dir())
    print("ollama_exe()       :", ollama_exe() or "(未找到)")
    p, searched = locate_installer()
    print("locate_installer() :", p or "(未找到)")
    for s in searched:
        print("   searched:", s)
    print("probe_ollama()     :", probe_ollama())
    for kind in INSTALLER_KINDS:
        try:
            print("  %-13s %s" % (kind, build_silent_args(kind, r"C:\Users\x\AppData\Local\Programs\Ollama")))
        except Exception as e:
            print("  %-13s ERR %s" % (kind, e))
        print("  %-13s cmd: %s" % ("", build_command(r"C:\tmp\OllamaSetup.exe", kind,
                                                    r"C:\Users\x\AppData\Local\Programs\Ollama")))

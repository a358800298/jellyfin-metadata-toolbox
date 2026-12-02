# -*- coding: utf-8 -*-
"""
翻译调度（第 8 轮 · 段 8/10）
=============================
四模式调用方式（照段 8 的表）：

| 模式          | 执行位置   | 调用方式 |
|---------------|-----------|----------|
| offline-phone | 手机容器   | adb shell 进容器执行 batch_overview.py |
| offline-pc    | PC        | 本地 python 执行 batch_overview.py |
| offline-nas   | PC        | 本地执行，OLLAMA_URL 指向 NAS |
| google        | PC        | 执行 google_overview.py，经代理 7897 |

硬约束（段 8，写进代码）：
 · 两种 batch_overview.py 已核 md5 一致，共用一份 —— 本模块只认「一份脚本」，
   不做手机/PC 两份分支拷贝。
 · 谷歌模式先校验代理灯为绿，非绿则禁用「翻译」按钮并提示。
 · 每条翻译完成即写断点，支持中断续跑（写断点在 batch_overview.py 里，每条
   save_done + save_report，不在本模块另存一份，免得分叉）。
 · 调度不阻塞 UI：整个 run 跑在独立工作线程，进度经 on_event 回调；回调由
   界面自己 dispatch 回 Tk 主线程。

本模块不碰 tkinter，只跑子进程 + 解析输出。
"""

import json
import os
import re
import subprocess
import threading
import time

try:
    from core import adb, checkpoint, modes, probe, pyexec
    from paths import DATA_DIR, OVERVIEW_REPORT, OVERVIEW_REPORT_GOOGLE, ensure_runtime_dirs
except ImportError:
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import adb, checkpoint, modes, probe, pyexec
    from paths import DATA_DIR, OVERVIEW_REPORT, OVERVIEW_REPORT_GOOGLE, ensure_runtime_dirs

# 任务类型
KIND_APPLY = "apply"        # 正式翻译并写回
KIND_SAMPLE = "sample"      # 试译一条，不写入
KIND_PREVIEW = "preview"    # 只列清单

PROGRESS_RE = re.compile(r"\[\s*(\d+)\s*/\s*(\d+)\s*\]")
ITEM_RE = re.compile(r"^\[\s*(\d+)\s*/\s*(\d+)\s*\]\s+(\S+)")
OK_HINTS = ("已写入并回读确认",)
FAIL_HINTS = ("失败:", "翻译失败", "写入失败", "写入后回读不一致")
# run_overview.sh 自己也打 [1/3] [2/3] [3/3] 三个阶段标记，
# 不能把它们当条目进度，否则进度条会先跳到 3/3 再退回 1/6。
STAGE_HINTS = ("启动本地模型", "模型就绪", "模型已在运行", "仅列清单",
               "开始处理简介", "关闭模型", "模型状态未改动")
NUM_RE = re.compile(r"(\d{0,3}[A-Za-z]{2,6})[-_ ]?(\d{2,5})")
KANA = re.compile(r"[\u3040-\u30ff]")

DEFAULT_LIBRARY = "2ee13988968248b1ba82ae48088bd2b0"   # 与 batch_overview.py 的 LIB 一致

FALLBACK_SECONDS = 40       # 段 9：无历史数据时 40 秒/条兜底


def _truthy(val, default=True):
    """配置里的布尔开关：bool / 数字 / 字符串都认，缺省按 default。"""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() not in ("0", "false", "no", "off", "", "disable")


def title_enabled(cfg):
    """第 13 轮：`translate_title` 开关（缺省开）。关掉即退回只翻简介。"""
    return _truthy((cfg or {}).get("translate_title"), True)


def split_code(title):
    """标题拆成 (番号, 余下标题)。番号口径与两脚本的 NUM 完全同一条。"""
    t = (title or "").strip()
    m = NUM_RE.search(t)
    if not m:
        return "", t
    code = "%s-%s" % (m.group(1).upper(), m.group(2))
    rest = (t[:m.start()] + " " + t[m.end():])
    rest = re.sub(r"^[\s\-_:：·]+|[\s\-_:：·]+$", "", rest)
    rest = re.sub(r"\s{2,}", " ", rest).strip()
    return code, rest


SENT_END_RE = re.compile(r"[。！!？?]")
TITLE_SRC_LIMIT = 60


def title_source(text):
    """从 OriginalTitle 抽第一句当标题源（修复 5）。

    Jellyfin 里 OriginalTitle 有时被塞整段日文文案（真机 HUNTC-533 198 字），
    整段送翻必然过不了 title_ok。取第一个完整短句（含句末标点），超长再截到 60 字。
    """
    s = (text or "").strip()
    if not s:
        return ""
    m = SENT_END_RE.search(s)
    if m:
        s = s[:m.end()]
    s = s.strip()
    if len(s) > TITLE_SRC_LIMIT:
        s = s[:TITLE_SRC_LIMIT].rstrip() + "…"
    return s.strip()


def title_todo(title, original_title="", enabled=True):
    """标题是否需要翻，返回 (need, 待翻文本, 番号, 文本来源)。

    第 13 轮口径：番号后仍有假名才翻，中文/英文标题不重翻。
    修复 4 扩展：Name 只有番号（番号后无内容）时，若 OriginalTitle 含假名，
    也从 OriginalTitle 取标题来翻 —— 这正是 HUNTC-533 这类条目的情况。
    兼容旧调用 title_todo(title, False)：第二个位置参数是 bool 时视为开关。
    """
    if isinstance(original_title, bool):
        enabled, original_title = original_title, ""
    if not enabled:
        return False, "", "", ""
    code, rest = split_code(title)
    if rest:
        return (True, rest, code, "name") if KANA.search(rest) else (False, "", code, "")
    src = title_source(original_title)
    if src and KANA.search(src):
        return True, src, code, "original"
    return False, "", code, ""


def compose_name(orig_title, cn_title):
    """{番号} {中文标题}；没有番号就只留中文。与两脚本同口径。"""
    code, _rest = split_code(orig_title)
    cn = (cn_title or "").strip()
    return ("%s %s" % (code, cn)).strip() if code else cn


class TranslateError(Exception):
    pass


# ---------------------------------------------------------------- 番号 → ID

def guess_number(name, path):
    """与 batch_overview.py 完全同一条规则，保证勾选能对上脚本里的番号。"""
    base = os.path.splitext(os.path.basename(path or ""))[0]
    for src in (base, name or ""):
        m = NUM_RE.search(src or "")
        if m:
            return "%s-%s" % (m.group(1).upper(), m.group(2))
    return ""


def library_items(cfg, timeout=10.0):
    """取库内条目（只读 Jellyfin，不碰任何网站）。失败返回 []。

    库 ID 为空时用脚本里的默认库 —— 必须和 batch_overview.py 用同一个库，
    否则界面上算出来的「待翻」与脚本实际处理的范围不一致。
    """
    lib = str(cfg.get("library_id") or "").strip() or DEFAULT_LIBRARY
    url = (str(cfg.get("jellyfin_url") or "").rstrip("/") +
           "/Items?ParentId=%s&Recursive=true&IncludeItemTypes=Movie,Video"
           "&Fields=Overview,Name,Path&Limit=1000" % lib)
    headers = {"X-Emby-Token": str(cfg.get("jellyfin_token") or "")}
    try:
        import urllib.request
        req = urllib.request.Request(url, headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return data.get("Items") or []
    except Exception as e:
        probe._log("[translate] 取库内条目失败：%r" % e)
        return []


def resolve_ids(cfg, numbers):
    """番号列表 → Jellyfin ItemId 列表（勾选执行用）。

    返回 (ids, missing)。missing 是没在库里匹配到的番号，调用方要如实告知，
    不能悄悄当成「全量」跑 —— 那会把用户没勾的条目也翻掉。
    """
    want = set(n.strip() for n in (numbers or []) if n and n.strip())
    if not want:
        return [], []
    items = library_items(cfg)
    if not items:
        return [], sorted(want)
    mapping = {}
    for it in items:
        key = guess_number(it.get("Name"), it.get("Path"))
        if key and key in want and key not in mapping:
            mapping[key] = it.get("Id")
    missing = sorted(want - set(mapping))
    return [mapping[k] for k in sorted(mapping)], missing


# ---------------------------------------------------------------- 脚本定位

def script_path(name):
    """按 resource_path → scripts → 根目录 找业务脚本（源码与打包都覆盖）。"""
    try:
        from paths import resource_path
        for cand in (resource_path("scripts") / name, resource_path(name)):
            if cand.exists():
                return str(cand)
    except Exception:
        pass
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for cand in (os.path.join(here, "scripts", name), os.path.join(here, name)):
        if os.path.exists(cand):
            return cand
    return ""


def report_path(mode):
    kind = modes.ckpt_kind(mode)
    if kind == modes.CKPT_PHONE:
        return str(DATA_DIR / "overview_report_phone.json")
    if kind == modes.CKPT_PC_GOOGLE:
        return str(OVERVIEW_REPORT_GOOGLE)
    return str(OVERVIEW_REPORT)


def average_seconds(mode):
    """段 9：已完成条数求平均单条耗时。返回 (avg, n)；无历史返回 (None, 0)。"""
    path = report_path(mode)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
        rows = data.get("rows") or []
    except Exception:
        return None, 0
    secs = [r.get("seconds") for r in rows
            if isinstance(r, dict) and r.get("status") == "ok"
            and isinstance(r.get("seconds"), (int, float)) and r.get("seconds") > 0]
    if not secs:
        return None, 0
    return float(sum(secs)) / len(secs), len(secs)


def eta_seconds(mode, count):
    """预计耗时（秒）。无历史按 40 秒/条兜底；count<=0 返回 0（界面自行隐藏）。"""
    if count <= 0:
        return 0, FALLBACK_SECONDS, False
    avg, n = average_seconds(mode)
    if avg is None:
        return count * FALLBACK_SECONDS, FALLBACK_SECONDS, False
    return int(round(count * avg)), int(round(avg)), True


# ---------------------------------------------------------------- 环境变量

def build_env(cfg, mode):
    """PC 侧执行时注入的环境变量。手机模式不用（由脚本默认值跑）。"""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["JELLYFIN_URL"] = str(cfg.get("jellyfin_url") or "http://192.168.0.145:8096")
    token = str(cfg.get("jellyfin_token") or "").strip()
    if token:
        env["JELLYFIN_TOKEN"] = token
    lib = str(cfg.get("library_id") or "").strip()
    if lib:
        env["JELLYFIN_LIBRARY_ID"] = lib
    env["JELLYFIN_TOOLBOX_DATA_DIR"] = str(DATA_DIR)
    # 第 13 轮：标题翻译开关（脚本侧另有 --no-title 兜底，两道都落）
    env["TRANSLATE_TITLE"] = "1" if title_enabled(cfg) else "0"

    if modes.ckpt_kind(mode) == modes.CKPT_PC_GOOGLE:
        host = str(cfg.get("proxy_host") or "127.0.0.1")
        port = int(cfg.get("proxy_port") or 7897)
        env["GOOGLE_TRANSLATE_PROXY"] = "http://%s:%d" % (host, port)
        return env

    # offline-pc / offline-nas：只差 OLLAMA_URL
    url = modes.model_url(cfg, mode) or "http://127.0.0.1:11434"
    env["OLLAMA_URL"] = url
    env["OVERVIEW_MODEL"] = "qwen2.5:1.5b"     # Ollama 侧的 tag 写法（容器里是 qwen2.5-1.5b）
    env["OVERVIEW_DONE_FILE"] = str(checkpoint.local_path(mode))
    env["OVERVIEW_REPORT_FILE"] = str(OVERVIEW_REPORT)
    return env


# ---------------------------------------------------------------- 任务

class TranslateJob(object):
    """一次翻译任务。线程里跑，事件回主线程。

    on_event(kind, payload)：
      ("log",      行字符串)
      ("progress", (done, total))
      ("item",     dict(no=..., ok=..., seconds=...))
      ("done",     dict(rc=..., ok=..., failed=..., total=..., seconds=...))
      ("error",    字符串)
    """

    def __init__(self, cfg, mode, ids=None, kind=KIND_APPLY, on_event=None):
        self.cfg = dict(cfg or {})
        self.mode = mode
        self.ids = list(ids) if ids else []
        self.kind = kind
        self.on_event = on_event
        self.proc = None
        self.rc = None
        self._stop = threading.Event()
        self._thread = None
        self.started_at = 0.0
        self.total = 0
        self.done = 0
        self.ok = 0
        self.failed = 0
        self._cur_no = ""
        self._cur_t0 = 0.0

    # ---------- 预检 ----------
    def preflight(self, proxy_state=None):
        """返回 (ok, msg)。谷歌模式必须先看代理灯（段 8 硬约束）。"""
        if self.mode not in modes.MODES:
            return False, "未知模式：%s" % self.mode
        if modes.ckpt_kind(self.mode) == modes.CKPT_PC_GOOGLE:
            if proxy_state is not None and proxy_state != probe.STATE_OK:
                return False, "代理未就绪（%s），谷歌机翻需要先启动代理" % (
                    "未启动" if proxy_state == probe.STATE_OFF else "异常")
            if not script_path("google_overview.py"):
                return False, "找不到 google_overview.py，请检查安装目录"
            return True, ""

        if not script_path("batch_overview.py"):
            return False, "找不到 batch_overview.py，请检查安装目录"

        if modes.runs_in_container(self.mode):
            if not os.environ.get("JELLYFIN_TOOLBOX_NO_ADB") and \
                    not os.path.isfile(str(self.cfg.get("adb_path") or "")):
                # adb 不在配置路径也不算硬失败，交给 PATH 试一次
                pass
            return True, ""

        # PC / NAS：本地执行，OLLAMA_URL 必须指得通
        url = modes.model_url(self.cfg, self.mode) or ""
        if not url:
            return False, "没有配置模型地址（ollama_url）"
        if self.mode == modes.MODE_NAS:
            host = probe.url_host(url).split(":")[0]
            if host in ("127.0.0.1", "localhost"):
                return False, "NAS 模式仍指向本机（%s），请先在部署器里填 NAS 地址" % url
        return True, ""

    # ---------- 生命周期 ----------
    def start(self):
        if self._thread and self._thread.is_alive():
            return False
        self._stop.clear()
        self.started_at = time.time()
        self._thread = threading.Thread(target=self._run, name="translate-job", daemon=True)
        self._thread.start()
        return True

    def cancel(self):
        self._stop.set()
        p = self.proc
        if p is not None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=adb.CREATE_NO_WINDOW)
                else:
                    p.terminate()
            except Exception:
                pass

    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def join(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)

    # ---------- 事件 ----------
    def _emit(self, kind, payload=None):
        if not self.on_event:
            return
        try:
            self.on_event(kind, payload)
        except Exception:
            pass

    # ---------- 主流程 ----------
    def _run(self):
        t0 = time.time()
        try:
            if modes.runs_in_container(self.mode):
                self.rc = self._run_phone()
            else:
                self.rc = self._run_pc()
        except TranslateError as e:
            self._emit("error", str(e))
            self.rc = -1
        except Exception as e:
            self._emit("error", "%s: %s" % (type(e).__name__, e))
            self.rc = -1
        finally:
            summary = dict(rc=self.rc, ok=self.ok, failed=self.failed,
                           total=self.total, seconds=int(time.time() - t0),
                           cancelled=self._stop.is_set())
            try:
                if modes.runs_in_container(self.mode) and self.rc == 0:
                    checkpoint.pull_report(self.cfg, self.mode)
            except Exception:
                pass
            self._emit("done", summary)

    # ---------- 输出解析 ----------
    def _feed(self, line):
        line = line.rstrip("\r\n")
        if not line.strip():
            return
        self._emit("log", line)

        stage = any(h in line for h in STAGE_HINTS)
        if stage:
            # 脚本自己的 [n/3] 阶段标记，只当日志，不当进度
            return

        m = PROGRESS_RE.search(line)
        if m:
            d, t = int(m.group(1)), int(m.group(2))
            if t:
                self.total = t
            self.done = d
            self._emit("progress", (d, t))

        mi = ITEM_RE.match(line)
        if mi:
            self._cur_no = mi.group(3)
            self._cur_t0 = time.time()

        if any(h in line for h in OK_HINTS):
            self.ok += 1
            self._item_finished(True, time.time() - self._cur_t0)
        elif any(h in line for h in FAIL_HINTS):
            self.failed += 1
            self._item_finished(False, time.time() - self._cur_t0)

    def _item_finished(self, ok, seconds):
        self._emit("item", dict(no=self._cur_no, ok=ok, seconds=int(seconds)))
        self._cur_no = ""
        self._cur_t0 = 0.0

    def _pump(self, stream):
        for raw in iter(stream.readline, b""):
            if self._stop.is_set() and self.proc is not None:
                break
            self._feed(raw.decode("utf-8", "replace"))
        try:
            stream.close()
        except Exception:
            pass

    def _args(self):
        """命令行参数（两种脚本共用同一套开关）。"""
        args = []
        if self.kind == KIND_APPLY:
            args.append("--apply")
        elif self.kind == KIND_SAMPLE:
            args.extend(["--sample", "1"])
        # 第 13 轮：关掉标题翻译时显式传 --no-title —— 手机模式下脚本拿不到
        # 环境变量（build_env 只作用于 PC/NAS），命令行是唯一可靠的通道。
        if not title_enabled(self.cfg):
            args.append("--no-title")
        return args

    # ---------- PC / NAS ----------
    def _run_pc(self):
        name = "google_overview.py" if modes.ckpt_kind(self.mode) == modes.CKPT_PC_GOOGLE \
            else "batch_overview.py"
        script = script_path(name)
        if not script:
            raise TranslateError("找不到 %s" % name)

        args = self._args()
        ids_file = None
        if self.ids and self.kind != KIND_PREVIEW:
            args += ["--only-ids", "@" + self._write_ids_file()]
            ids_file = args[-1][1:]

        env = build_env(self.cfg, self.mode)
        self._emit("log", "[调度] %s · 本地执行 · %s" % (modes.label(self.mode), name))
        self._emit("log", "[调度] 模型地址 %s" % env.get("OLLAMA_URL", "（谷歌，不使用本地模型）"))
        if self.ids:
            self._emit("log", "[调度] 只处理勾选的 %d 条" % len(self.ids))

        self.proc = pyexec.popen(script, args, env=env)
        self._pump(self.proc.stdout)
        rc = self.proc.wait()
        if ids_file:
            try:
                os.remove(ids_file)
            except Exception:
                pass
        if self._stop.is_set():
            raise TranslateError("已取消（已处理 %d 条）" % (self.ok + self.failed))
        return rc

    def _write_ids_file(self):
        ensure_runtime_dirs()
        path = str(DATA_DIR / "selected_ids.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.ids))
        return path

    # ---------- 手机容器 ----------
    def _write_phone_env(self):
        """第 14 轮：把 Jellyfin 地址/token/库 ID/标题开关写成 sh 脚本推到手机。

        为什么需要：手机模式是在手机上 `sh run_overview.sh`，拿不到电脑的环境变量；
        而 batch_overview.py 里已没有内置 token（第 12 轮防泄漏删掉），
        不注入就会 401 Unauthorized（第 14 轮真机实测）。
        """
        ensure_runtime_dirs()
        path = str(DATA_DIR / "phone_env.sh")

        def q(v):
            return "'" + str(v).replace("'", "'\\''") + "'"

        lines = [
            "export JELLYFIN_URL=%s" % q(self.cfg.get("jellyfin_url") or ""),
            "export JELLYFIN_TOKEN=%s" % q(self.cfg.get("jellyfin_token") or ""),
            "export TRANSLATE_TITLE=%s" % ("1" if title_enabled(self.cfg) else "0"),
        ]
        lib = str(self.cfg.get("library_id") or "").strip()
        if lib:
            lines.append("export JELLYFIN_LIBRARY_ID=%s" % q(lib))
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        return path

    def _run_phone(self):
        cfg = self.cfg
        if not adb.connect(cfg, timeout=adb.TIMEOUT_ADB):
            raise TranslateError("手机未连接：adb devices 里没有设备（超时 5s）")
        self._emit("log", "[调度] 手机离线 · adb 已连接")

        src = script_path("batch_overview.py")
        sh = script_path("run_overview.sh")
        ok1, e1 = adb.push(cfg, src, "/sdcard/batch_overview.py", timeout=adb.TIMEOUT_IMPORT)
        ok2, e2 = adb.push(cfg, sh, "/sdcard/run_overview.sh", timeout=adb.TIMEOUT_IMPORT)
        if not (ok1 and ok2):
            raise TranslateError("推送脚本失败：%s" % (e1 or e2 or "未知原因"))
        # 环境变量（含 token）随本次任务推送，跑完删除，不在手机上留底
        ok_env, e_env = adb.push(cfg, self._write_phone_env(), "/sdcard/jf_env.sh",
                                 timeout=adb.TIMEOUT_IMPORT)
        if not ok_env:
            raise TranslateError("推送运行配置失败：%s" % (e_env or "未知原因"))
        self._emit("log", "[调度] 脚本与运行配置已同步到 /sdcard")

        args = self._args()
        if self.ids and self.kind != KIND_PREVIEW:
            local_ids = self._write_ids_file()
            ok3, e3 = adb.push(cfg, local_ids, "/sdcard/jf_ids.txt", timeout=adb.TIMEOUT_IMPORT)
            if not ok3:
                raise TranslateError("推送勾选清单失败：%s" % (e3 or "未知原因"))
            args += ["--only-ids", "@/sdcard/jf_ids.txt"]
            self._emit("log", "[调度] 只处理勾选的 %d 条" % len(self.ids))

        cmd = "sh /sdcard/run_overview.sh " + " ".join(args)
        self._emit("log", "[调度] 容器内执行：%s" % cmd)
        self.proc = adb.popen(cfg, ["shell", "su -c '%s'" % cmd])
        self._pump(self.proc.stdout)
        rc = self.proc.wait()
        # 跑完即删 /sdcard/jf_env.sh：token 不在手机上留底
        try:
            adb.run(cfg, ["shell", "rm -f /sdcard/jf_env.sh"], timeout=adb.TIMEOUT_ADB)
        except Exception:
            pass
        if self._stop.is_set():
            raise TranslateError("已取消本地等待（手机上的当前条目会跑完才停）")

        # 报告取回（run_overview.sh 已判过 0 字节，这里只做兜底）
        local_report = checkpoint.pull_report(cfg, self.mode)
        if local_report:
            self._emit("log", "[调度] 报告已取回：%s" % local_report)
        else:
            self._emit("log", "[提示] 没能取回报告，预计耗时将继续用旧数据")
        return rc


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    cfg = probe.load_settings()
    mode = sys.argv[1] if len(sys.argv) > 1 else modes.current_mode()
    print("mode =", mode, "|", modes.label(mode))
    job = TranslateJob(cfg, mode, ids=None, kind=KIND_PREVIEW,
                       on_event=lambda k, p: print("  [%s] %s" % (k, p)))
    print("preflight:", job.preflight(probe.STATE_OFF if mode == modes.MODE_GOOGLE else None))
    print("脚本：", script_path("batch_overview.py"))
    print("脚本：", script_path("google_overview.py") or "（无）")
    print("报告：", report_path(mode))
    print("平均：", average_seconds(mode))
    print("ETA 6 条：", eta_seconds(mode, 6))
    print("ETA 0 条：", eta_seconds(mode, 0))

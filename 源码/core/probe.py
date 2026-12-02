# -*- coding: utf-8 -*-
"""
四灯探测（第 8 轮 · 段 2 / 段 3）
=================================
四盏灯：后端 / 手机 / 代理 / 模型。前三盏与 translate_mode 无关；模型灯随模式切。

硬约束（照抄段 3，写进代码，不许在这里改）：
  1. 每个探测独立线程 + 独立超时，异常吞掉只记日志。
  2. 任一探测失败/超时，只改自己的灯，绝不 raise 到主线程，绝不阻塞其他灯。
  3. 探测循环间隔 5s，界面关闭时 join(timeout=1) 后强制退出。
  4. ADB 相关操作统一走 run_adb(cmd, timeout=5)：超时即 return None 并置手机灯为灰，
     不重试、不阻塞；ADB 失败不得影响模型灯、代理灯、后端灯的任何状态。

对外只暴露：load_settings / save_settings / Prober / 状态常量。
"""

import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

try:
    from paths import CONFIG_DIR, LOGS_DIR, USER_SETTINGS, ensure_runtime_dirs
except ImportError:  # 源码直接跑 core/probe.py 时的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from paths import CONFIG_DIR, LOGS_DIR, USER_SETTINGS, ensure_runtime_dirs

# ---------------------------------------------------------------- 状态

STATE_OK = "ok"        # 绿
STATE_WARN = "warn"    # 黄
STATE_OFF = "off"      # 灰
STATE_IDLE = "idle"    # 灰 + 「未使用」

LAMP_KEYS = ("backend", "phone", "proxy", "model")

# 段 2 探测源与超时（单位秒）
TIMEOUT_BACKEND = 2.0
TIMEOUT_PHONE = 2.0
TIMEOUT_PROXY = 2.0
TIMEOUT_MODEL = 3.0
TIMEOUT_ADB = 5.0       # 段 3 硬上限，不许调大
INTERVAL = 5.0          # 段 3 探测循环间隔

# translate_mode 四值（附 3 §2，界面用 phone/pc/nas/google 简写）
MODE_PHONE = "offline-phone"
MODE_PC = "offline-pc"
MODE_NAS = "offline-nas"
MODE_GOOGLE = "google"
MODES = (MODE_PHONE, MODE_PC, MODE_NAS, MODE_GOOGLE)

ENGINE_TO_MODE = {"phone": MODE_PHONE, "pc": MODE_PC,
                  "nas": MODE_NAS, "google": MODE_GOOGLE}
MODE_TO_ENGINE = {v: k for k, v in ENGINE_TO_MODE.items()}

MODEL_PORT = 11434


# ---------------------------------------------------------------- 设置

DEFAULT_SETTINGS = {
    "jellyfin_url": "http://192.168.0.145:8096",
    "adb_path": r"C:\platform-tools\adb.exe",
    "phone_adb": "192.168.0.145:5555",
    "proxy_host": "127.0.0.1",
    "proxy_port": 7897,
    "backend_port": 8080,
    "llama_port": MODEL_PORT,
    "phone_model_url": "",       # 空 = 从 jellyfin_url 的 host 派生 :11434
    "ollama_url": "http://127.0.0.1:11434",
    "translate_mode": MODE_PHONE,
    # 第 13 轮：翻简介时是否连标题一起翻（关掉即退回只翻简介的老行为）
    "translate_title": True,
}


def load_settings():
    """读 user_settings.json，缺项用默认值补齐；任何异常都返回默认值，不抛。"""
    cfg = dict(DEFAULT_SETTINGS)
    try:
        if USER_SETTINGS.exists():
            with open(str(USER_SETTINGS), encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                cfg.update(data)
    except Exception:
        pass
    return cfg


def save_settings(patch):
    """增量写回 user_settings.json（tmp + os.replace 原子替换，保留其它键）。

    返回 True/False；失败不抛（调用方只用来决定是否提示）。
    """
    try:
        ensure_runtime_dirs()
        cur = {}
        if USER_SETTINGS.exists():
            try:
                with open(str(USER_SETTINGS), encoding="utf-8") as f:
                    cur = json.load(f) or {}
            except Exception:
                cur = {}
        cur.update(patch or {})
        tmp = str(USER_SETTINGS) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(USER_SETTINGS))
        return True
    except Exception as e:
        _log("save_settings 失败：%s" % e)
        return False


# ---------------------------------------------------------------- 日志

_log_lock = threading.Lock()


def _log(msg):
    """探测日志写 logs/probe.log；写失败一律吞掉（日志不许影响探测）。"""
    try:
        ensure_runtime_dirs()
        path = LOGS_DIR / "probe.log"
        with _log_lock:
            if path.exists() and path.stat().st_size > 2 * 1024 * 1024:
                try:
                    path.unlink()
                except Exception:
                    pass
            with open(str(path), "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


# ---------------------------------------------------------------- 基础探测

def tcp_open(host, port, timeout=2.0):
    """TCP 可达性，不抛异常。"""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def http_json(url, timeout=3.0, raw=False):
    """GET 一个 JSON 端点。

    注意：必须显式断掉系统代理（本机 7897 常开），否则 127.0.0.1 的请求也会被
    代理接管，拿到的是代理的错误页而不是 Ollama 的响应。
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "jellyfin-toolbox/0.5"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            body = r.read(65536)
        if raw:
            return body.decode("utf-8", "replace")
        return json.loads(body.decode("utf-8", "replace"))
    except Exception:
        raise


def url_host(url):
    """从 http://ip:port 里取 ip:port，取不到就原样返回。"""
    s = (url or "").strip()
    for pre in ("http://", "https://"):
        if s.startswith(pre):
            s = s[len(pre):]
    return s.rstrip("/")


def derive_phone_model_url(cfg):
    """手机模式的模型地址：显式配置优先，否则从 jellyfin_url 的 host 派生 :11434。"""
    if cfg.get("phone_model_url"):
        return cfg["phone_model_url"].rstrip("/")
    host = url_host(cfg.get("jellyfin_url")) or "192.168.0.145:8096"
    host = host.split("/")[0].split(":")[0] or "192.168.0.145"
    return "http://%s:%d" % (host, MODEL_PORT)


def model_url(cfg, mode):
    """按 translate_mode 给出模型探测地址；google 返回 None（不探测）。"""
    if mode == MODE_GOOGLE:
        return None
    if mode == MODE_PC:
        return "http://127.0.0.1:%d" % int(cfg.get("llama_port") or MODEL_PORT)
    if mode == MODE_NAS:
        return (cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
    return derive_phone_model_url(cfg)


def probe_model_once(cfg, mode, timeout=TIMEOUT_MODEL):
    """返回 (state, detail)。detail 会直接显示在 tooltip 里。"""
    url = model_url(cfg, mode)
    if url is None:
        return STATE_IDLE, "未使用"
    tags = url + "/api/tags"
    try:
        data = http_json(tags, timeout=timeout)
    except urllib.error.HTTPError as e:
        return STATE_OFF, "%s · HTTP %s" % (url_host(url), e.code)
    except Exception as e:
        # 端口通但 /api/tags 无响应也要判灰：本机实测 11434 曾被 adb.exe 占着，
        # 只测端口会误报绿灯。
        return STATE_OFF, "%s · 无响应（%s）" % (url_host(url), type(e).__name__)
    models = data.get("models") if isinstance(data, dict) else None
    n = len(models or [])
    if n > 0:
        return STATE_OK, "%s · %d 个模型" % (url_host(url), n)
    return STATE_WARN, "%s · 服务在线，模型未安装或拉取中" % url_host(url)


# ---------------------------------------------------------------- Prober

class Prober:
    """四盏灯的探测器。

    get_mode() 由界面提供，返回 translate_mode 四值之一（每次循环都读，切换模式后
    调用 refresh("model") 可立即重探）。
    dispatch(fn) 把回调切回 Tk 主线程（通常传 app.after 的包装）。
    on_state(key, state, detail) 在**主线程**里被调用。
    """

    def __init__(self, get_mode, dispatch, on_state, cfg=None, interval=INTERVAL):
        self.get_mode = get_mode
        self._dispatch = dispatch
        self._on_state = on_state
        self.cfg = cfg or load_settings()
        self.interval = interval
        self.states = {k: [STATE_OFF, "等待探测"] for k in LAMP_KEYS}
        self._stop = threading.Event()
        self._wake = {k: threading.Event() for k in LAMP_KEYS}
        self._threads = []
        self._booted = False

    # ---------- 生命周期 ----------
    def start(self):
        if self._threads:
            return
        # 第 14 轮：只在启动期轮询这三盏；「模型」灯改由引擎检测结果驱动
        # （core/model_check.py）。原因：手机模型按需启动、只监听 loopback，
        # 轮询 /api/tags 永远红，既误导用户又白耗 adb。
        for key, fn in (("backend", self._check_backend),
                        ("phone", self._check_phone),
                        ("proxy", self._check_proxy)):
            t = threading.Thread(target=self._loop, args=(key, fn),
                                 name="probe-%s" % key, daemon=True)
            self._threads.append(t)
            t.start()
        self._log("prober 启动：3 线程 / 间隔 %.0fs（模型灯交由引擎检测）" % self.interval)

    def stop(self):
        """段 3：join(timeout=1) 后强制退出（线程是 daemon，进程退出即被杀）。"""
        self._stop.set()
        for ev in self._wake.values():
            ev.set()
        alive = []
        for t in self._threads:
            t.join(timeout=1.0)
            if t.is_alive():
                alive.append(t.name)
        if alive:
            self._log("prober 关闭：%s 未在 1s 内退出（daemon，随进程终止）" % ",".join(alive))
        self._threads = []

    def refresh(self, key=None):
        """立即重探（模式切换 / 手动重试）。"""
        keys = [key] if key else list(self._wake)
        for k in keys:
            ev = self._wake.get(k)
            if ev:
                ev.set()

    def state(self, key):
        return tuple(self.states.get(key, (STATE_OFF, "")))

    # ---------- 内部 ----------
    def _loop(self, key, check):
        # 首轮不做等待，界面起来就能看到真实灯色
        while not self._stop.is_set():
            try:
                st, detail = check()
            except Exception as e:      # 硬约束 2：绝不 raise 到主线程
                st, detail = STATE_OFF, "探测异常：%s" % type(e).__name__
                self._log("%s 探测异常：%r" % (key, e))
            self._publish(key, st, detail)
            ev = self._wake[key]
            ev.wait(timeout=self.interval)
            ev.clear()

    def _publish(self, key, st, detail):
        old = self.states.get(key)
        self.states[key] = [st, detail]
        if old == [st, detail]:
            return
        try:
            self._dispatch(lambda: self._on_state(key, st, detail))
        except Exception as e:
            self._log("回调失败 %s：%r" % (key, e))

    def _set_lamp(self, key, st, detail):
        """供 ADB 等外部路径强制改灯（只改自己那一盏）。"""
        self._publish(key, st, detail)

    def _check_backend(self):
        port = int(self.cfg.get("backend_port") or 8080)
        ok = tcp_open("127.0.0.1", port, TIMEOUT_BACKEND)
        return (STATE_OK, "127.0.0.1:%d · 已监听" % port) if ok else \
               (STATE_OFF, "127.0.0.1:%d · 未监听" % port)

    def _check_phone(self):
        hostport = url_host(self.cfg.get("jellyfin_url") or "192.168.0.145:8096")
        hostport = hostport.split("/")[0]
        host, _, port = hostport.partition(":")
        port = int(port or 8096)
        ok = tcp_open(host, port, TIMEOUT_PHONE)
        return (STATE_OK, "%s:%d · Jellyfin 在线" % (host, port)) if ok else \
               (STATE_OFF, "%s:%d · 无响应" % (host, port))

    def _check_proxy(self):
        host = self.cfg.get("proxy_host") or "127.0.0.1"
        port = int(self.cfg.get("proxy_port") or 7897)
        ok = tcp_open(host, port, TIMEOUT_PROXY)
        return (STATE_OK, "%s:%d · 已监听" % (host, port)) if ok else \
               (STATE_OFF, "%s:%d · 未启动" % (host, port))

    def _check_model(self):
        try:
            mode = self.get_mode()
        except Exception:
            mode = MODE_PHONE
        return probe_model_once(self.cfg, mode, TIMEOUT_MODEL)

    # ---------- ADB（段 3） ----------
    def run_adb(self, cmd, timeout=TIMEOUT_ADB):
        """统一的 ADB 入口。超时 return None 并把手机灯置灰；不重试、不阻塞别的灯。

        cmd 传参数列表（不含 adb 本身），例如 ["devices"] 或 ["shell", "su", "-c", "..."]。
        """
        adb = (self.cfg.get("adb_path") or "adb").strip()
        if not os.path.exists(adb):
            adb = "adb"      # 交给 PATH；仍失败则下面的 except 兜住
        argv = [adb] + [str(c) for c in cmd]
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=timeout, creationflags=flags)
            out = p.stdout.decode("utf-8", "replace")
            if p.returncode != 0 and not out.strip():
                err = p.stderr.decode("utf-8", "replace").strip()
                self._set_lamp("phone", STATE_OFF, "ADB 返回 %d：%s" % (p.returncode, err[:60]))
                self._log("adb rc=%d %s" % (p.returncode, err[:200]))
            return out
        except subprocess.TimeoutExpired:
            self._set_lamp("phone", STATE_OFF, "ADB 超时（>%gs）" % timeout)
            self._log("adb 超时：%s" % " ".join(argv))
            return None
        except Exception as e:
            self._set_lamp("phone", STATE_OFF, "ADB 不可用：%s" % type(e).__name__)
            self._log("adb 异常：%r" % e)
            return None

    def _log(self, msg):
        _log("[prober] " + msg)


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    cfg = load_settings()
    print("settings:", json.dumps({k: cfg[k] for k in
                                  ("jellyfin_url", "ollama_url", "translate_mode",
                                   "proxy_port", "backend_port")}, ensure_ascii=False))
    mode = sys.argv[1] if len(sys.argv) > 1 else cfg.get("translate_mode", MODE_PHONE)
    print("mode:", mode)

    p = Prober(lambda: mode, lambda f: f(), lambda k, s, d: print("  [update] %-7s %-4s %s" % (k, s, d)))
    p.start()
    time.sleep(4.0)
    p.stop()
    print("--- 最终状态 ---")
    for k in LAMP_KEYS:
        st, d = p.state(k)
        print("  %-7s %-4s %s" % (k, st, d))

# -*- coding: utf-8 -*-
"""
按引擎检测模型能否开工（第 14 轮）
==================================
为什么不在自检里做
------------------
手机引擎的模型是**按需启动**的：`run_overview.sh` 进容器 `systemctl start llama-server`，
跑完 `stop` 释放内存；服务又只 `--host 127.0.0.1`。所以
  ① 用手机 LAN IP 探 11434 永远连不上；
  ② 即使用 127.0.0.1，翻译前它本来就没起。
旧版 `check_env.check_llama()` 是 `adb forward` 后只探端口，从不要求「已在线」。

本模块的口径
------------
「可开工」不等于「已在线」：
  · 手机：容器在 + unit 在 + 模型在 + python3 在 → 可开工（跑的时候脚本会拉起服务）
  · PC/NAS：Ollama 必须有响应（/api/tags），这是 Ollama 的真接口
  · 谷歌：代理通即可，不用本地模型

只做探测与「启动服务」这类可逆动作；不发 POST、不改 Jellyfin、不写用户数据。
"""

import os
import time
import urllib.error
import urllib.request

try:
    from core import adb, modes, probe
except ImportError:  # 源码直接跑 core/model_check.py 的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import adb, modes, probe

# 修复动作（界面按这个决定按钮）
ACT_NONE = ""                 # 无自动修复，只能给指引
ACT_START_PHONE = "start_phone"     # 一键启动手机上的 llama-server
ACT_DEPLOY_PHONE = "deploy_phone"   # 手机缺容器/模型 → 批二的一键部署向导
ACT_START_PC = "start_pc"           # 本机 ollama serve
ACT_INSTALL_PC = "install_pc"       # 本机装 Ollama + 拉模型（批二）
ACT_GUIDE_NAS = "guide_nas"         # 打开部署器
ACT_PROXY = "proxy"                 # 提示开代理

ACTION_LABEL = {
    ACT_START_PHONE: "一键启动手机模型",
    ACT_DEPLOY_PHONE: "一键部署模型到手机",
    ACT_START_PC: "启动本机模型服务",
    ACT_INSTALL_PC: "一键安装模型",
    ACT_GUIDE_NAS: "打开部署向导",
    ACT_PROXY: "查看代理设置",
}

PHONE_HELPER = "/sdcard/jellyfin_llm.sh"
PHONE_LLM_DIR = "/opt/local-llm"
PHONE_HEALTH = "http://127.0.0.1:11434/health"
START_TIMEOUT = 210          # 起服务最多等 60×2s=120s，加 adb 往返余量

# ---------------------------------------------------------------- 手机侧助手

HELPER_SOURCE = """#!/system/bin/sh
# 手机侧模型服务控制（由 Jellyfin 工具箱推送；只启停 llama-server，不碰其他服务）
# 用法： su -c 'sh /sdcard/jellyfin_llm.sh status|start|stop'
P=""
for p in /proc/[0-9]*; do
  if [ -d "$p/root/opt/local-llm" ]; then P="${p#/proc/}"; break; fi
done
if [ -z "$P" ]; then
  echo "STATE=no_container"
  exit 0
fi
ROOT="/proc/$P/root"
D="$ROOT/opt/local-llm"
echo "PID=$P"
if [ -x "$ROOT/usr/bin/python3" ]; then echo "PYTHON=ok"; else echo "PYTHON=missing"; fi
if ls "$D"/models/*.gguf >/dev/null 2>&1; then echo "MODEL=ok"; else echo "MODEL=missing"; fi
if [ -f "$ROOT/etc/systemd/system/llama-server.service" ]; then
  echo "UNIT=ok"
else
  echo "UNIT=missing"
fi

# ★ 不要把容器的 aarch64 库路径 export 到当前 shell：那会让手机 toybox 的
#   tr / sleep / cat 全部链接失败（run_overview.sh 里也记着同一个坑）。
#   这里只在执行 nsenter 的那一条命令上做前缀赋值。
LP="$ROOT/lib/aarch64-linux-gnu:$ROOT/usr/lib/aarch64-linux-gnu:/lib64:/system/lib64"
LD="$ROOT/lib/ld-linux-aarch64.so.1"
NS="$ROOT/usr/bin/nsenter"

incontainer() {
  LD_LIBRARY_PATH="$LP" $LD $NS -t $P -m -p -i -u -- /bin/bash -c \
    "export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; $1"
}

echo "ACTIVE=$(incontainer 'systemctl is-active llama-server')"

health() {
  incontainer 'curl -s -m 3 -o /dev/null -w %{http_code} http://127.0.0.1:11434/health'
}

case "$1" in
  status)
    echo "HEALTH=$(health)"
    ;;
  start)
    incontainer 'systemctl start llama-server' >/dev/null 2>&1
    CODE=000
    i=0
    while [ $i -lt 60 ]; do
      CODE=$(health)
      [ "$CODE" = "200" ] && break
      sleep 2
      i=$((i+1))
    done
    echo "HEALTH=$CODE"
    ;;
  stop)
    incontainer 'systemctl stop llama-server' >/dev/null 2>&1
    echo "HEALTH=000"
    ;;
esac
"""


def _log(msg):
    try:
        probe._log("[model_check] %s" % msg)
    except Exception:
        pass


def _kv(text):
    """把助手输出的 KEY=VALUE 解析成 dict（第一次出现的键为准）。"""
    out = {}
    for line in (text or "").replace("\r", "").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("="):
            k, _, v = line.partition("=")
            k = k.strip().upper()
            if k and " " not in k and k not in out:
                out[k] = v.strip()
    return out


def _ensure_helper(cfg, timeout=None):
    """把助手推到 /sdcard（先写本地临时文件再 adb push，避免转义问题）。"""
    try:
        tmp = os.path.join(os.environ.get("TEMP") or ".", "jellyfin_llm.sh")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(HELPER_SOURCE)
        ok, err = adb.push(cfg, tmp, PHONE_HELPER,
                           timeout=timeout or adb.TIMEOUT_IMPORT)
        try:
            os.remove(tmp)
        except Exception:
            pass
        return ok, err
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def _run_helper(cfg, action, timeout=None):
    """跑助手，返回 (dict, 原始输出, 错误)。"""
    ok, err = _ensure_helper(cfg, timeout=timeout)
    if not ok:
        return {}, "", "推送控制脚本失败：%s" % (err or "未知原因")
    rc, out, err2 = adb.shell_su(
        cfg, "sh %s %s" % (PHONE_HELPER, action),
        timeout=timeout or adb.TIMEOUT_IMPORT)
    if rc != 0 and not out:
        return {}, out or "", (err2 or "su 执行失败（rc=%s）" % rc)
    return _kv(out), out or "", (err2 or "")


# ---------------------------------------------------------------- 手机

def check_phone(cfg):
    """手机引擎能否开工：容器 / unit / 模型 / python3。"""
    if not os.environ.get("JELLYFIN_TOOLBOX_NO_ADB"):
        if not adb.connect(cfg, timeout=adb.TIMEOUT_ADB):
            return _res(False, probe.STATE_OFF,
                        "手机未连接（adb devices 里没有设备）", ACT_NONE,
                        ["adb 连接"])
    info, raw, err = _run_helper(cfg, "status", timeout=adb.TIMEOUT_IMPORT)
    if not info:
        return _res(False, probe.STATE_OFF,
                    err or "读不到手机端状态（容器可能没启动）", ACT_NONE, [])

    if info.get("STATE") == "no_container":
        return _res(False, probe.STATE_OFF,
                    "手机上没有 Linux 容器（找不到 /opt/local-llm），"
                    "需先装容器 App 再部署模型", ACT_NONE, ["容器"])

    missing = []
    if info.get("PYTHON") != "ok":
        missing.append("容器内 python3")
    if info.get("MODEL") != "ok":
        missing.append("模型文件（.gguf）")
    if info.get("UNIT") != "ok":
        missing.append("llama-server 服务单元")
    pid = info.get("PID") or "?"
    if missing:
        return _res(False, probe.STATE_OFF,
                    "容器在（PID %s），但缺：%s" % (pid, "、".join(missing)),
                    ACT_DEPLOY_PHONE, missing)

    health = info.get("HEALTH") or ""
    active = info.get("ACTIVE") or ""
    if health == "200":
        return _res(True, probe.STATE_OK,
                    "容器 PID %s · 模型已就绪（/health 200）" % pid, ACT_NONE, [])
    if health in ("", "000"):
        # 服务没起是**正常态**：run_overview.sh 会 systemctl start，跑完再 stop。
        # 所以这里判「可开工」，不弹窗打断用户。
        return _res(True, probe.STATE_WARN,
                    "容器 PID %s · 模型未运行，开始翻译时会自动拉起" % pid,
                    ACT_START_PHONE, [])
    # 服务在、但 /health 不是 200：这是真异常（模型加载失败/端口被占），需要用户处理
    return _res(False, probe.STATE_OFF,
                "容器 PID %s · 服务状态 %s，但 /health 返回 %s（模型可能加载失败）"
                % (pid, active or "未知", health), ACT_START_PHONE, ["可用的模型服务"])


def start_phone(cfg, on_log=None):
    """一键启动手机模型：systemctl start + 轮询 /health（与 run_overview.sh 同口径）。"""
    if on_log:
        on_log("正在启动手机模型（最多等 120 秒）…")
    info, raw, err = _run_helper(cfg, "start", timeout=START_TIMEOUT)
    if not info:
        return False, err or "启动失败：读不到手机端返回"
    if info.get("STATE") == "no_container":
        return False, "手机上没有 Linux 容器，无法启动模型"
    code = info.get("HEALTH") or ""
    if code == "200":
        if on_log:
            on_log("手机模型已就绪（/health 200）")
        return True, "手机模型已就绪（/health 200）"
    return False, ("启动超时（/health=%s）；可在手机上手动执行 "
                   "systemctl start llama-server 后重试" % (code or "无响应"))


def stop_phone(cfg):
    info, _raw, err = _run_helper(cfg, "stop", timeout=adb.TIMEOUT_IMPORT)
    if not info:
        return False, err or "停止失败"
    return True, "已停止手机模型"


def deploy_phone(cfg, on_log=None):
    """手机一键部署：连设备 → 查容器/组件 → 推控制脚本 → 启动 → 验 /health。

    这是批二的可自动部分：组件齐（容器/python3/模型/unit）时全自动完成；
    缺组件时把缺项说清楚，由界面向导给出手动步骤（模型约 1 GB，不能假装一键）。
    返回 (ok, msg)。
    """
    log = on_log or (lambda s: None)
    if not os.environ.get("JELLYFIN_TOOLBOX_NO_ADB"):
        log("正在连接手机…")
        if not adb.connect(cfg, timeout=adb.TIMEOUT_ADB):
            return False, "连不上手机（adb 里没有设备），请检查 USB/网络调试与 adb 地址"
    res = check_phone(cfg)
    log("检测：%s" % res["detail"])
    if res.get("ok"):
        ok, msg = start_phone(cfg, on_log=log)
        if ok:
            log("手机部署完成，模型服务已就绪")
        return ok, msg
    if res.get("action") == ACT_DEPLOY_PHONE:
        return False, ("%s；缺：%s" % (res["detail"], "、".join(res.get("missing") or [])))
    return False, res["detail"]


# ---------------------------------------------------------------- PC / NAS

def _http_code(url, timeout=6.0):
    """GET 一个小接口，返回 (status, body)；网络不通返回 (None, 错误串)。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as r:
            return r.status, r.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


def _ollama_models(url):
    """问 Ollama /api/tags，返回 (状态, 模型数, 说明)。

    状态：ok / empty（服务在但没模型）/ down（连不上）
    """
    code, body = _http_code(url.rstrip("/") + "/api/tags", timeout=6.0)
    if code is None:
        return "down", 0, body
    if code != 200:
        return "down", 0, "HTTP %s" % code
    try:
        import json
        data = json.loads(body or "{}")
    except Exception:
        return "down", 0, "返回不是 JSON"
    n = len((data or {}).get("models") or [])
    return ("ok" if n else "empty"), n, ""


def check_pc(cfg):
    url = probe.model_url(cfg, modes.MODE_PC) or "http://127.0.0.1:11434"
    st, n, why = _ollama_models(url)
    if st == "ok":
        return _res(True, probe.STATE_OK, "%s · %d 个模型" % (probe.url_host(url), n),
                    ACT_NONE, [])
    if st == "empty":
        return _res(False, probe.STATE_WARN,
                    "%s · 服务在线，但没装模型（需拉 qwen2.5:1.5b）"
                    % probe.url_host(url), ACT_INSTALL_PC, ["qwen2.5:1.5b"])
    # 连不上：装没装 Ollama 决定是「启动」还是「安装」
    try:
        from core import installer
        exe = installer.ollama_exe()
    except Exception:
        exe = ""
    if exe:
        return _res(False, probe.STATE_OFF,
                    "%s 未响应（Ollama 已安装，服务没起）" % probe.url_host(url),
                    ACT_START_PC, ["模型服务"])
    return _res(False, probe.STATE_OFF,
                "本机没有 Ollama，也没有可用的模型服务", ACT_INSTALL_PC, ["Ollama"])


def start_pc(cfg, on_log=None):
    """拉起本机 ollama serve，再轮询 /api/tags。"""
    try:
        from core import installer
    except Exception as e:
        return False, "无法加载安装器模块：%s" % e
    if on_log:
        on_log("正在启动本机 Ollama 服务…")
    installer.clear_port_forward(on_log=on_log)   # 旧版 adb forward 会占住 11434
    installer.start_serve(on_log=on_log)
    url = probe.model_url(cfg, modes.MODE_PC) or "http://127.0.0.1:11434"
    for _ in range(15):
        st, n, _why = _ollama_models(url)
        if st in ("ok", "empty"):
            if on_log:
                on_log("本机模型服务已就绪（%d 个模型）" % n)
            return True, "本机模型服务已就绪"
        time.sleep(2)
    return False, "Ollama 启动后仍无响应，请检查安装或手动执行 ollama serve"


def check_nas(cfg):
    url = probe.model_url(cfg, modes.MODE_NAS) or ""
    if not url:
        return _res(False, probe.STATE_OFF, "还没配置 NAS 模型地址", ACT_GUIDE_NAS,
                    ["NAS 地址"])
    st, n, why = _ollama_models(url)
    if st == "ok":
        return _res(True, probe.STATE_OK, "%s · %d 个模型" % (probe.url_host(url), n),
                    ACT_NONE, [])
    if st == "empty":
        return _res(False, probe.STATE_WARN,
                    "%s · 服务在线，但没装模型" % probe.url_host(url),
                    ACT_GUIDE_NAS, ["qwen2.5:1.5b"])
    return _res(False, probe.STATE_OFF,
                "%s · 无响应（%s）" % (probe.url_host(url), why or "连接失败"),
                ACT_GUIDE_NAS, ["NAS 模型服务"])


def check_google(cfg):
    host = cfg.get("proxy_host") or "127.0.0.1"
    port = int(cfg.get("proxy_port") or 7897)
    try:
        ok = probe.tcp_open(host, port, probe.TIMEOUT_PROXY)
    except Exception:
        ok = False
    if ok:
        return _res(True, probe.STATE_OK, "代理 %s:%d 已监听（不占用本地模型）"
                    % (host, port), ACT_NONE, [])
    return _res(False, probe.STATE_OFF, "谷歌机翻需要代理，%s:%d 未监听" % (host, port),
                ACT_PROXY, ["代理"])


# ---------------------------------------------------------------- 汇总入口

def _res(ok, state, detail, action, missing):
    return {"ok": bool(ok), "state": state, "detail": detail,
            "action": action, "action_label": ACTION_LABEL.get(action, ""),
            "missing": list(missing or [])}


def check(cfg, mode):
    """按引擎检测。永不抛异常（异常也折成 off + 原因）。"""
    label = modes.label(mode) if mode in modes.MODES else str(mode)
    try:
        if mode == modes.MODE_PHONE:
            res = check_phone(cfg)
        elif mode == modes.MODE_PC:
            res = check_pc(cfg)
        elif mode == modes.MODE_NAS:
            res = check_nas(cfg)
        elif mode == modes.MODE_GOOGLE:
            res = check_google(cfg)
        else:
            res = _res(False, probe.STATE_OFF, "未知引擎：%s" % mode, ACT_NONE, [])
    except Exception as e:
        res = _res(False, probe.STATE_OFF, "检测异常：%s: %s" % (type(e).__name__, e),
                   ACT_NONE, [])
    res["mode"] = mode
    res["engine"] = label
    _log("%s · %s · %s" % (label, "可开工" if res["ok"] else "不可开工", res["detail"]))
    return res


def fix(cfg, res, on_log=None):
    """执行 res["action"] 对应的修复。返回 (ok, msg)。"""
    action = (res or {}).get("action") or ""
    if action == ACT_START_PHONE:
        return start_phone(cfg, on_log=on_log)
    if action == ACT_START_PC:
        return start_pc(cfg, on_log=on_log)
    if action == ACT_PROXY:
        return False, ("代理未启动。请先打开代理软件（默认 %s:%s）后重试。"
                       % (cfg.get("proxy_host") or "127.0.0.1",
                          int(cfg.get("proxy_port") or 7897)))
    if action == ACT_DEPLOY_PHONE:
        return deploy_phone(cfg, on_log=on_log)
    if action == ACT_INSTALL_PC:
        try:
            from core import installer
        except Exception as e:
            return False, "无法加载安装器模块：%s" % e
        return installer.install_and_pull(on_log=on_log)
    if action == ACT_GUIDE_NAS:
        return False, "请在「部署向导」里完成 NAS 模型部署后重试。"
    return False, "没有可自动执行的修复动作。"


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    cfg = probe.load_settings()
    mode = sys.argv[1] if len(sys.argv) > 1 else (cfg.get("translate_mode")
                                                  or modes.MODE_PHONE)
    r = check(cfg, mode)
    print("引擎：%s" % r["engine"])
    print("可开工：%s | 状态：%s" % (r["ok"], r["state"]))
    print("原因：%s" % r["detail"])
    print("缺项：%s | 动作：%s" % (r["missing"] or "无", r["action"] or "无"))

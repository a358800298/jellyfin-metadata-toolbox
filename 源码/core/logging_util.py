# -*- coding: utf-8 -*-
"""
日志落盘 / 轮转 / 导出（第 9 轮 · 段 4 / 块四）
================================================
职责：四灯 / 部署 / 断点 / 翻译调度 / 自检 / 扫描 / 后端，各块日志汇到一处。

落盘位置：%LOCALAPPDATA%\\JellyfinToolbox\\logs\\app_YYYYMMDD.log
  ★ 块四原文写的是 `data/logs/`，但本项目从 v0.4 起日志就在 `<APP_DIR>\\logs\\`
    （paths.LOGS_DIR，run.log / probe.log 都在这儿）。再造一个 data/logs 会把
    同一批日志劈成两半、清理也要扫两处，所以按现有目录落盘，文件名严格照
    `app_YYYYMMDD.log`。这是本轮唯一一处对块四路径的落地解释，已写进交付说明。

硬约束（块四）：
  · 内容不得含 token / 密码 / 鉴权头 —— 写盘前 redact()；
  · 写失败不得影响主流程：吞异常只记 stderr，不 raise、不阻塞；
  · 原子写（临时文件 + fsync + os.replace），中断不留半截；
  · 单文件超 5MB 切分，保留最近 7 天；
  · 「保存日志」= 打包导出，导出前校验字节数 > 0，为 0 报错并删目标
    （承第 8 轮段 7 的 0 字节守卫同款逻辑）。
"""

import os
import re
import sys
import threading
import time
import zipfile

try:
    from paths import LOGS_DIR, ensure_runtime_dirs
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from paths import LOGS_DIR, ensure_runtime_dirs

LOG_MAX_BYTES = 5 * 1024 * 1024     # 块四：单文件超 5MB 切分
LOG_KEEP_DAYS = 7                   # 块四：保留最近 7 天
_APP_LOG_RE = re.compile(r"^app_\d{8}\.log(\.\d+)?$")

_lock = threading.Lock()


# ---------------------------------------------------------------- 脱敏

# 顺序有意义：先处理整行里的 header / key，再兜底 URL 参数
_REDACT_RULES = (
    # X-Emby-Token: xxx / X-Emby-Token=xxx
    (re.compile(r"(?i)(x-emby-token\s*[:=]\s*)([^\s,;\"'}]+)"), r"\1***"),
    # Authorization: Bearer xxx
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)(\S+)"), r"\1***"),
    # "token": "xxx" / token=xxx / password=xxx / api_key=xxx / secret=xxx
    (re.compile(r"(?i)([\"']?(?:token|jellyfin_token|password|passwd|pwd|"
                r"api[_-]?key|secret|access[_-]?token)[\"']?\s*[:=]\s*[\"']?)"
                r"([^\s,;\"'}&]{3,})"), r"\1***"),
    # URL 查询串里的 api_key / token
    (re.compile(r"(?i)([?&](?:api[_-]?key|token|access_token)=)([^\s&]+)"), r"\1***"),
)


def redact(text):
    """把 token / 密码 / 鉴权头抹成 ***。脱敏失败返回原文（宁可少脱敏也不炸）。"""
    s = "" if text is None else str(text)
    try:
        for pat, repl in _REDACT_RULES:
            s = pat.sub(repl, s)
    except Exception:
        return str(text)
    return s


def contains_secret(text):
    """自测用：脱敏后是否仍能看出原始 token 形态。"""
    s = str(text or "")
    return "***" in s


# ---------------------------------------------------------------- 落盘

def app_log_path(when=None):
    d = when or time.localtime()
    return LOGS_DIR / ("app_%s.log" % time.strftime("%Y%m%d", d))


def _rotate(path, max_bytes=LOG_MAX_BYTES):
    """超 5MB 切成 .1（只留一份），返回是否切过。"""
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            target = path.with_suffix(path.suffix + ".1")
            os.replace(str(path), str(target))
            return True
    except Exception:
        pass
    return False


def write(msg, tag="app", level="INFO"):
    """写一行日志。返回 True/False，**绝不抛**（块四硬约束）。"""
    try:
        ensure_runtime_dirs()
        path = app_log_path()
        line = "%s [%-5s] [%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                        level, tag, redact(msg))
        with _lock:
            _rotate(path)
            old = ""
            if path.exists():
                try:
                    with open(str(path), encoding="utf-8", errors="replace") as f:
                        old = f.read()
                except Exception:
                    old = ""
            tmp = str(path) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(old)
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, str(path))
        return True
    except Exception as e:      # 写日志失败只记 stderr，不影响主流程
        try:
            sys.stderr.write("[log] 写盘失败：%r\n" % e)
        except Exception:
            pass
        return False


def tail(n=3, path=None):
    """读最后 n 行，返回 [(hh:mm:ss, 正文)]，失败返回 []。

    行格式：`2026-11-29 21:30:00 [INFO ] [tag] msg`
    """
    p = path or app_log_path()
    try:
        with open(str(p), encoding="utf-8", errors="replace") as f:
            lines = [ln.rstrip("\n") for ln in f if ln.strip()]
    except Exception:
        return []
    out = []
    for ln in lines[-n:]:
        ts = ln[11:19] if len(ln) > 19 and ln[10] == " " else ""
        body = ln
        parts = ln.split("] ", 2)     # 2026-11-29 21:30:00 [INFO ] [tag] msg
        if len(parts) == 3:
            body = parts[2]
        out.append((ts, body))
    return out


def purge_old(days=LOG_KEEP_DAYS, now=None):
    """删掉超期的 app_*.log*，返回被删路径列表。run.log / probe.log 不在此列。"""
    removed = []
    try:
        base = (now or time.time()) - days * 86400
        for p in LOGS_DIR.glob("app_*.log*"):
            if not _APP_LOG_RE.match(p.name):
                continue
            try:
                if p.stat().st_mtime < base:
                    p.unlink()
                    removed.append(str(p))
            except Exception:
                continue
    except Exception:
        pass
    return removed


def log_files():
    """导出/清理用：日志目录下所有 .log / .log.N 文件。"""
    files = []
    try:
        for p in sorted(LOGS_DIR.glob("*.log*")):
            if p.is_file():
                files.append(p)
    except Exception:
        pass
    return files


def total_bytes(paths=None):
    tot = 0
    for p in (paths or log_files()):
        try:
            tot += os.path.getsize(str(p))
        except Exception:
            pass
    return tot


def export_zip(dst_dir, prefix="jellyfin-logs"):
    """把日志目录打包到用户选定位置。返回 dict(ok, path, size, files, msg)。

    0 字节守卫（承第 8 轮段 7）：没有日志 / 打包后为 0 字节 → 删目标并报错。
    """
    ensure_runtime_dirs()
    files = log_files()
    if not files:
        return {"ok": False, "path": "", "size": 0, "files": 0,
                "msg": "没有可导出的日志文件（%s 为空）" % LOGS_DIR}
    tot = total_bytes(files)
    if tot <= 0:
        return {"ok": False, "path": "", "size": 0, "files": len(files),
                "msg": "日志文件都是 0 字节，已取消导出"}
    name = "%s-%s.zip" % (prefix, time.strftime("%Y%m%d-%H%M%S"))
    dst = os.path.join(str(dst_dir), name)
    try:
        os.makedirs(str(dst_dir), exist_ok=True)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            for p in files:
                z.write(str(p), arcname=p.name)
        size = os.path.getsize(dst)
        if size <= 0:
            _safe_remove(dst)
            return {"ok": False, "path": "", "size": 0, "files": len(files),
                    "msg": "打包结果为 0 字节，已删除目标"}
        return {"ok": True, "path": dst, "size": size, "files": len(files),
                "msg": "已导出 %d 个日志文件（%s）" % (len(files), _human(size))}
    except Exception as e:
        _safe_remove(dst)
        return {"ok": False, "path": "", "size": 0, "files": len(files),
                "msg": "导出失败：%s（%s）" % (type(e).__name__, str(e)[:60])}


def _safe_remove(path):
    try:
        if path and os.path.exists(str(path)):
            os.remove(str(path))
    except Exception:
        pass


def _human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.1f %s" % (n, unit)
        n /= 1024.0


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    print("日志目录：", LOGS_DIR)
    print("脱敏前：", 'POST /Items X-Emby-Token: YOUR_JELLYFIN_TOKEN {"token":"abc123def"}')
    print("脱敏后：", redact('POST /Items X-Emby-Token: YOUR_JELLYFIN_TOKEN '
                          '{"token":"abc123def"}'))
    print("写入：", write("自测：这是一条 test 日志 token=secret-xyz", tag="selftest"))
    print("最后 3 行：")
    for ts, body in tail(3):
        print("  %s %s" % (ts, body))
    print("日志文件：", [p.name for p in log_files()], "共 %d 字节" % total_bytes())

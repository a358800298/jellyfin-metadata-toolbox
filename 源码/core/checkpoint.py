# -*- coding: utf-8 -*-
"""
断点（第 8 轮 · 段 7/10）
=========================
三件事，全部围绕「别把 34 条读成 0 条」：

 1. export_checkpoint(src, dst)：导出前判源可读且非空；失败删目标并报错。
    —— 这就是段 7 给的代码，逐字落位。
 2. 一次性断点导入：切到 offline-pc / offline-nas 时，PC 侧为空且手机侧有记录
    才触发；走 su（超时 10s）；成功须校验字节数 > 0 且条数 == 手机侧条数。
 3. 条数统计：GUI 显示条数前先校验字节数 > 0，0 字节按「断点损坏」处理。

实测背景（第 6.5 轮 §11.4）：手机容器内 /opt/local-llm/overview_done.json 是
1224 字节 / 34 条 v1 数组；而 /sdcard/overview_done.json 与 PC data\\overview_done.json
都是 0 字节 —— run_overview.sh 里 `cat 源 > /sdcard/... 2>/dev/null` 非 root 时
静默失败、仍然建了个空文件。本轮把那条写法废掉（见 run_overview.sh）。
"""

import json
import os
import shutil
import time

try:
    from core import adb, modes
    from paths import DATA_DIR, OVERVIEW_DONE, OVERVIEW_DONE_GOOGLE, ensure_runtime_dirs
except ImportError:  # 源码直接跑 core/checkpoint.py 时的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import adb, modes
    from paths import DATA_DIR, OVERVIEW_DONE, OVERVIEW_DONE_GOOGLE, ensure_runtime_dirs

# 手机侧脚本助手（随 exe 打包在 scripts\ 下，运行时推到 /sdcard/）
PHONE_CKPT_SH = "jellyfin_ckpt.sh"
PHONE_CKPT_REMOTE = "/sdcard/" + PHONE_CKPT_SH


class CheckpointError(Exception):
    """断点相关的一切失败都走这里，调用方只 catch 这一个类型。"""


# ---------------------------------------------------------------- 读

def read_ids(path):
    """读出断点里的条目 ID 列表。支持历史格式，坏数据抛 CheckpointError。

    v1（现状，手机会写这个）：["id1", "id2", ...]
    v2（第 6.5 轮的兼容目标）：  {"records": {"id1": {...}, ...}}
    也接受 {"id1": {...}} 这种直接以 ID 为键的写法。
    """
    try:
        with open(str(path), encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        raise CheckpointError("断点文件不存在：%s" % path)
    except Exception as e:
        raise CheckpointError("断点文件读不动：%s（%s）" % (path, type(e).__name__))

    if not raw.strip():
        raise CheckpointError("断点文件为空（0 字节）：%s" % path)
    try:
        data = json.loads(raw)
    except Exception as e:
        raise CheckpointError("断点文件不是合法 JSON：%s（%s）" % (path, type(e).__name__))

    if isinstance(data, list):
        return [str(x) for x in data if str(x).strip()]
    if isinstance(data, dict):
        recs = data.get("records")
        if isinstance(recs, dict):
            return [str(k) for k in recs]
        if isinstance(recs, list):
            return [str(x) for x in recs if str(x).strip()]
        # 直接以 ID 为键
        return [str(k) for k in data if not str(k).startswith("_")]
    raise CheckpointError("断点文件结构不认识：%s" % path)


def stats(path):
    """给界面用的统计。**字节数为 0 一律判损坏**，不猜。"""
    p = str(path)
    out = {"path": p, "exists": os.path.isfile(p), "size": 0,
           "count": 0, "broken": False, "reason": "", "mtime": ""}
    if not out["exists"]:
        out["reason"] = "文件不存在"
        return out
    try:
        st = os.stat(p)
        out["size"] = st.st_size
        out["mtime"] = time.strftime("%m-%d %H:%M", time.localtime(st.st_mtime))
    except Exception as e:
        out["broken"] = True
        out["reason"] = "取不到文件信息（%s）" % type(e).__name__
        return out

    if out["size"] == 0:
        out["broken"] = True
        out["reason"] = "0 字节 · 断点损坏"
        return out
    try:
        out["count"] = len(read_ids(p))
    except CheckpointError as e:
        out["broken"] = True
        out["reason"] = str(e)
        return out
    if out["count"] == 0:
        out["broken"] = True
        out["reason"] = "文件非空但没有任何条目 · 断点损坏"
    return out


def local_path(mode):
    """该模式对应的本地断点文件；手机模式返回 None（断点在手机上）。"""
    kind = modes.ckpt_kind(mode)
    if kind == modes.CKPT_PHONE:
        return None
    if kind == modes.CKPT_PC_GOOGLE:
        return OVERVIEW_DONE_GOOGLE
    return OVERVIEW_DONE


def local_stats(mode):
    p = local_path(mode)
    if p is None:
        return {"path": modes.PHONE_DONE_REMOTE, "exists": None, "size": 0,
                "count": 0, "broken": False, "reason": "断点在手机上，需连手机读取",
                "mtime": "", "remote": True}
    out = stats(p)
    out["remote"] = False
    return out


# ---------------------------------------------------------------- 写 / 导出

def _safe_remove(path):
    try:
        if path and os.path.exists(str(path)):
            os.remove(str(path))
    except Exception:
        pass


def export_checkpoint(src, dst):
    """段 7 原文代码：导出前判源可读且非空；失败删目标并报错。

    ★ 不要退回 `cat 源 > 目标 2>/dev/null` 那种写法：源读不到时它照样建一个
      0 字节文件，下游把它当「没有记录」，34 条就变成 0 条、全量重翻。

    ★ 与段 7 代码块的一处差异：段 7 的代码在「源为空」分支是直接 raise，
      目标文件原样留着；但同一节的验收第 3 条写的是「造 0 字节源，导出应报错
      **并删目标**」。按验收第 3 条执行——源不可信时不能把上一次的目标留在原地
      让下游当有效断点读，所以先 _safe_remove(dst) 再抛。
    """
    if not os.path.isfile(src) or os.path.getsize(src) == 0:
        _safe_remove(dst)
        raise CheckpointError("源断点不可读或为空：%s" % src)
    try:
        shutil.copy2(src, dst)
    except Exception as e:
        _safe_remove(dst)
        raise CheckpointError("导出失败：%s" % e)
    if os.path.getsize(dst) == 0:
        _safe_remove(dst)
        raise CheckpointError("导出后目标为 0 字节，已删除")


def write_ids(path, ids):
    """原子写一份 v1 数组断点（tmp + os.replace）。"""
    ensure_runtime_dirs()
    p = str(path)
    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(set(ids)), f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
        return True
    except Exception as e:
        _safe_remove(tmp)
        raise CheckpointError("写断点失败：%s" % e)


# ---------------------------------------------------------------- 手机侧

def _push_helper(cfg, timeout=adb.TIMEOUT_IMPORT):
    """把读断点的助手脚本推到 /sdcard。

    为什么不直接在 adb shell 里写 for 循环：那段循环需要 `"$p/root/..."` 双引号，
    经 Windows list2cmdline → adb → 设备 sh 三层转义后会被啃坏（实测报
    `syntax error: unexpected 'do'`）。推一个小脚本，命令串里就没有引号了。
    """
    try:
        from paths import resource_path
    except Exception:
        resource_path = None
    local = None
    if resource_path:
        for cand in (resource_path("scripts") / PHONE_CKPT_SH, resource_path(PHONE_CKPT_SH)):
            if cand.exists():
                local = cand
                break
    if local is None:
        # 源码/测试期兜底：直接落一份到临时目录
        tmpdir = os.path.join(os.environ.get("TEMP") or DATA_DIR, "jellyfin_toolbox")
        os.makedirs(tmpdir, exist_ok=True)
        local = os.path.join(tmpdir, PHONE_CKPT_SH)
        with open(local, "w", encoding="utf-8", newline="\n") as f:
            f.write(HELPER_SOURCE)
    return adb.push(cfg, local, PHONE_CKPT_REMOTE, timeout=timeout)


HELPER_SOURCE = """#!/system/bin/sh
# 读容器内断点（需 root）。用法：su -c 'sh /sdcard/jellyfin_ckpt.sh'
for p in /proc/[0-9]*; do
  if [ -d "$p/root/opt/local-llm" ]; then
    f="$p/root/opt/local-llm/overview_done.json"
    if [ -f "$f" ]; then
      cat "$f"
      exit 0
    fi
  fi
done
echo "NO_CONTAINER_OR_NO_FILE" >&2
exit 3
"""


def read_phone(cfg, timeout=adb.TIMEOUT_IMPORT):
    """读手机侧断点，返回 dict(ok, size, count, ids, msg)。

    su 超时 10s（段 7 明文）；失败不抛，让界面决定「导入失败，将重新翻译」。
    """
    if not adb.connect(cfg, timeout=adb.TIMEOUT_ADB):
        return {"ok": False, "size": 0, "count": 0, "ids": [], "msg": "手机未连接（adb devices 无设备）"}
    ok, err = _push_helper(cfg, timeout=timeout)
    if not ok:
        return {"ok": False, "size": 0, "count": 0, "ids": [],
                "msg": "推送读取脚本失败：%s" % (err[:60] or "未知原因")}

    rc, out, err = adb.shell_su(cfg, "sh " + PHONE_CKPT_REMOTE, timeout=timeout)
    if rc is None:
        return {"ok": False, "size": 0, "count": 0, "ids": [], "msg": "su 读取超时（>%gs）" % timeout}
    if rc != 0 or not (out or "").strip():
        return {"ok": False, "size": 0, "count": 0, "ids": [],
                "msg": "su 读取失败（rc=%s，%s）" % (rc, (err or "").strip()[:60])}

    raw = out.encode("utf-8", "replace")
    try:
        data = json.loads(out)
    except Exception:
        return {"ok": False, "size": len(raw), "count": 0, "ids": [],
                "msg": "手机断点不是合法 JSON（%d 字节）" % len(raw)}

    if isinstance(data, list):
        ids = [str(x) for x in data if str(x).strip()]
    elif isinstance(data, dict):
        recs = data.get("records")
        ids = ([str(k) for k in recs] if isinstance(recs, dict)
               else [str(x) for x in (recs or [])] if isinstance(recs, list)
               else [str(k) for k in data])
    else:
        ids = []
    if not ids:
        return {"ok": False, "size": len(raw), "count": 0, "ids": [],
                "msg": "手机断点为空（%d 字节）" % len(raw)}
    return {"ok": True, "size": len(raw), "count": len(ids), "ids": ids,
            "msg": "手机侧 %d 条 / %d 字节" % (len(ids), len(raw))}


def need_import(mode, cfg, phone=None):
    """段 7 触发条件：切到 offline-pc / offline-nas，PC 侧为空且手机侧有记录。

    返回 None（不该问）或 dict(phone_count, phone_size, pc_path)。
    phone 可传入已读到的 read_phone() 结果，避免重复走 adb。
    """
    if modes.ckpt_kind(mode) != modes.CKPT_PC_OFFLINE:
        return None
    st = local_stats(mode)
    if st["count"] > 0:
        return None
    info = phone if phone is not None else read_phone(cfg)
    if not info.get("ok") or info.get("count", 0) <= 0:
        return None
    return {"phone_count": info["count"], "phone_size": info.get("size", 0),
            "pc_path": st["path"]}


def import_to_pc(cfg, mode, expect_count=None, phone=None):
    """段 7 一次性导入：手机 → PC 断点（仅 offline-pc / offline-nas）。

    成功条件（缺一按失败处理）：字节数 > 0 且条数 == 手机侧条数（默认 34）。
    失败不写目标文件，调用方按「导入失败，将重新翻译」提示用户。
    """
    if modes.ckpt_kind(mode) != modes.CKPT_PC_OFFLINE:
        return {"ok": False, "count": 0, "msg": "当前模式不使用 PC 侧断点，无需导入"}
    info = phone if phone is not None else read_phone(cfg)
    if not info.get("ok"):
        return {"ok": False, "count": 0, "msg": info.get("msg") or "手机侧读取失败"}

    ids = info.get("ids") or []
    if expect_count is not None and len(ids) != expect_count:
        return {"ok": False, "count": len(ids),
                "msg": "条数校验失败：期望 %d 条，实际 %d 条" % (expect_count, len(ids))}

    dst = local_path(mode)
    try:
        write_ids(dst, ids)
    except CheckpointError as e:
        return {"ok": False, "count": 0, "msg": str(e)}

    st = stats(dst)
    if st["size"] <= 0 or st["count"] != len(ids):
        _safe_remove(dst)
        return {"ok": False, "count": st["count"],
                "msg": "导入后校验失败（%d 字节 / %d 条），已删除目标" % (st["size"], st["count"])}
    return {"ok": True, "count": st["count"],
            "msg": "已导入 %d 条（%d 字节）" % (st["count"], st["size"])}


def pull_report(cfg, mode):
    """跑完把手机侧报告取回 PC，供「预计耗时」用历史平均。失败静默。

    注意取的是 /sdcard 上那份（run_overview.sh 导出到共享目录），
    不是容器内 /opt/local-llm —— adb pull 以 uid=2000 跑，读不到容器 root。
    """
    if modes.ckpt_kind(mode) != modes.CKPT_PHONE:
        return None
    ensure_runtime_dirs()
    local = str(DATA_DIR / "overview_report_phone.json")
    ok, _err = adb.pull(cfg, "/sdcard/overview_report.json", local, timeout=adb.TIMEOUT_IMPORT)
    try:
        return local if ok and os.path.getsize(local) > 0 else None
    except Exception:
        return None


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    from core import probe
    cfg = probe.load_settings()

    print("=== 1) 本地断点统计 ===")
    for m in modes.MODES:
        st = local_stats(m)
        print("  %-14s %-42s size=%-6s count=%-4s %s"
              % (m, st["path"], st["size"], st["count"],
                 "损坏：" + st["reason"] if st["broken"] else "ok"))

    print("=== 2) 0 字节陷阱：export_checkpoint ===")
    ensure_runtime_dirs()
    zero = str(DATA_DIR / "_zero_src.json")
    with open(zero, "w", encoding="utf-8") as f:
        f.write("")
    dst = str(DATA_DIR / "_zero_dst.json")
    with open(dst, "w", encoding="utf-8") as f:
        f.write('["stale"]')
    try:
        export_checkpoint(zero, dst)
        print("  [失败] 没有报错，用例不合格")
    except CheckpointError as e:
        print("  报错正确：%s" % e)
        print("  目标已被删除：%s" % (not os.path.exists(dst)))
    _safe_remove(zero)

    print("=== 3) 手机侧读取 ===")
    info = read_phone(cfg)
    print("  ", info["msg"], "| size=%s count=%s" % (info.get("size"), info.get("count")))

    print("=== 4) 触发条件（offline-pc）===")
    need = need_import(modes.MODE_PC, cfg, phone=info)
    print("  need_import =", need)

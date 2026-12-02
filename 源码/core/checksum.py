# -*- coding: utf-8 -*-
"""
sha256 校验（第 10 轮 1/5）
==========================
只做两件事：算文件哈希、把「清单里的期望值」和「盘上的实际值」对上。
不联网、不删文件 —— 删不删由调用方（`core.downloader`）决定，
这样 0 字节守卫与校验失败的处理只有一处，不会两处各写一遍然后走偏。

口径（承第 8 轮段 7 的 0 字节守卫）：
  · 文件不存在 / 打不开        → ok=False
  · 大小为 0 或与清单 size 不符 → ok=False，理由写明差多少字节
  · sha256 与清单不符          → ok=False，理由给出前 12 位方便比对
  · 清单 sha256 为空 / 非 64 位 → 视为「未校验」，调用方必须拒绝安装

`DownloadError` 为什么定义在这里：`core.downloader` 要 import 本模块，
反过来 import 会成环。异常放在最底层模块，downloader 直接 re-export，
于是 `from core.checksum import DownloadError` 与
`from core.downloader import DownloadError` 拿到的是同一个类。
"""

import hashlib
import os
import re

CHUNK = 1 << 20                       # 1MB，算哈希与下载用同一粒度
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

# 原因码（第 10 轮 2/5 接口约定）。NETWORK/IO 都是「传输没成」，前者对外文案统一叫网络失败。
NETWORK = "NETWORK"
IO = "IO"
SIZE_MISMATCH = "SIZE_MISMATCH"
SHA_MISMATCH = "SHA_MISMATCH"
SHA_MISSING = "SHA_MISSING"
ZERO_BYTES = "ZERO_BYTES"
CANCELLED = "CANCELLED"


class DownloadError(Exception):
    """下载或校验失败。`code` 为原因码，`message` 为给人看的中文说明。

    2.md 要求失败抛这个异常而不是返回 False，所以门面函数（downloader.download）
    在这里把内部 dict 结果翻成异常；UI 只 catch 一次就能分类提示。
    """

    def __init__(self, code, message=""):
        Exception.__init__(self, message or code)
        self.code = code or NETWORK
        self.message = message or self.code

    def __str__(self):
        return self.message


def is_sha256(value):
    """是不是一个合法的 sha256 十六进制串（大小写不敏感，去空格）。"""
    return bool(_SHA_RE.match(str(value or "").strip().lower()))


def sha256_file(path, on_progress=None, should_stop=None):
    """分块算 sha256，返回小写十六进制。

    on_progress(done_bytes, total_bytes) 每块回调一次（调用方自己节流）；
    should_stop() 为真时抛 InterruptedError，由调用方按「取消」处理。
    """
    path = str(path)
    total = os.path.getsize(path)
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as f:
        while True:
            if should_stop and should_stop():
                raise InterruptedError("校验已取消")
            block = f.read(CHUNK)
            if not block:
                break
            h.update(block)
            done += len(block)
            if on_progress:
                on_progress(done, total)
    return h.hexdigest()


def verify_file(path, expect_sha, expect_size=None, on_progress=None, should_stop=None):
    """校验一个文件，返回 dict(ok, reason, code, sha256, size)。

    绝不抛异常：任何意外都折成 ok=False + reason + code，调用方只看 ok。
    code 供 UI 分类提示（见模块顶部原因码）。
    """
    out = {"ok": False, "reason": "", "code": "", "sha256": "", "size": 0}
    path = str(path)

    if not os.path.isfile(path):
        out["reason"] = "文件不存在：%s" % path
        out["code"] = IO
        return out

    try:
        size = os.path.getsize(path)
    except OSError as e:
        out["reason"] = "读不到文件大小：%s" % e
        out["code"] = IO
        return out
    out["size"] = size

    if size <= 0:
        out["reason"] = "0 字节文件，已拒绝（0 字节守卫）"
        out["code"] = ZERO_BYTES
        return out

    if expect_size:
        try:
            expect_size = int(expect_size)
        except (TypeError, ValueError):
            expect_size = 0
        if expect_size > 0 and size != expect_size:
            out["reason"] = "大小不符：清单 %d 字节，实际 %d 字节（差 %+d）" % (
                expect_size, size, size - expect_size)
            out["code"] = SIZE_MISMATCH
            return out

    if not is_sha256(expect_sha):
        out["reason"] = "清单没有可用的 sha256，视为未校验"
        out["code"] = SHA_MISSING
        return out

    try:
        actual = sha256_file(path, on_progress=on_progress, should_stop=should_stop)
    except InterruptedError:
        out["reason"] = "校验已取消"
        out["code"] = CANCELLED
        return out
    except OSError as e:
        out["reason"] = "算哈希失败：%s" % e
        out["code"] = IO
        return out

    out["sha256"] = actual
    if actual != str(expect_sha).strip().lower():
        out["reason"] = "sha256 不符：清单 %s… 实际 %s…" % (
            str(expect_sha).strip().lower()[:12], actual[:12])
        out["code"] = SHA_MISMATCH
        return out

    out["ok"] = True
    out["code"] = ""
    out["reason"] = "校验通过（%d 字节，sha256 %s…）" % (size, actual[:12])
    return out


# ---------------------------------------------------------------- 2.md 规格名
# 内部实现用 *_file 命名（表达「这是个文件」），对外再给 2.md 约定的名字，
# 两套并存免得改了内部名把既有调用点（downloader / 测试）一起带翻。

def sha256_of(path, on_progress=None, should_stop=None):
    """2.md 规格名：分块算 sha256。读失败抛 DownloadError（不返回空串）。"""
    try:
        return sha256_file(path, on_progress=on_progress, should_stop=should_stop)
    except InterruptedError:
        raise DownloadError(CANCELLED, "校验已取消")
    except OSError as e:
        raise DownloadError(IO, "读取文件失败：%s" % e)


def verify(path, expected_sha256, expected_size=None):
    """2.md 规格名：校验通过返回 True，否则 False（含「清单没 sha256」）。

    调用方拿到 False 就删文件 + 报错，绝不「校验失败仍继续安装」（红线 3）。
    """
    return verify_file(path, expected_sha256, expected_size).get("ok", False)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("用法：python core/checksum.py <文件> <期望sha256> [期望字节数]")
        raise SystemExit(2)
    size = int(sys.argv[3]) if len(sys.argv) > 3 else None
    r = verify_file(sys.argv[1], sys.argv[2], size)
    print(r["reason"] or ("OK" if r["ok"] else "FAIL"))
    print("size=%s sha256=%s" % (r["size"], r["sha256"] or "-"))
    raise SystemExit(0 if r["ok"] else 1)

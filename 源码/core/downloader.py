# -*- coding: utf-8 -*-
"""
安装包下载器 + 版本清单（第 10 轮 1/5）
=======================================
唯一职责：把**官方** OllamaSetup.exe 拉到本地、校验、落盘。不执行、不装、不拉模型。

三条不可动的约束（改动前先看这几条）：

1. **代理口径与探活相反**（第 8 轮约束的例外，别「统一」掉）：
   探活类本地请求必须 `ProxyHandler({})` 断代理；下载是外网大文件，
   必须尊重用户的系统/环境代理 —— 这里 `build_opener(ProxyHandler())` 走系统代理，
   只有清单项显式标注 no_proxy 时才断（见 `build_opener()`）。
2. **不猜 sha256**：`assets/ollama_manifest.json` 里 sha256 为空或不是 64 位十六进制
   → 直接判「未校验」，拒绝自动下载/安装，界面转手动指南（红线 3）。
3. **0 字节守卫**：下完先看大小（>0 且与清单 size 一致），再校验 sha256；
   任何一步不过都删掉目标与 .part，绝不留半成品给安装器。

清单结构：
    {
      "default": "0.40.19",
      "versions": {
        "0.40.19": {"url": "...", "sha256": "<64位十六进制>", "size": 1953925384,
                    "source": "官方 release", "verified_at": "YYYY-MM-DD"}
      }
    }
"""

import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from core import checksum
    from paths import APP_DIR, resource_path
except ImportError:                                   # 直接跑本文件时
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import checksum
    from paths import APP_DIR, resource_path

MANIFEST_REL = "assets/ollama_manifest.json"
INSTALLER_NAME = "OllamaSetup.exe"
BLOCK = 1 << 18                       # 256KB：进度回调够密，又不至于刷爆 UI
READ_TIMEOUT = 30                     # 单块读超时（2.md）：30s 无数据判 NETWORK，不做无限重试
UA = "JellyfinToolbox/0.5 (+https://ollama.com)"

# 异常与原因码在 checksum 里定义（避免循环 import），这里 re-export，
# 让 `from core.downloader import DownloadError` 也能用 —— 2.md 的调用方两边都可能写。
DownloadError = checksum.DownloadError
NETWORK = checksum.NETWORK
IO = checksum.IO
SIZE_MISMATCH = checksum.SIZE_MISMATCH
SHA_MISMATCH = checksum.SHA_MISMATCH
SHA_MISSING = checksum.SHA_MISSING
ZERO_BYTES = checksum.ZERO_BYTES
CANCELLED = checksum.CANCELLED


def build_opener(no_proxy=False):
    """下载专用 opener（与探活相反，别混用）。

    默认 `ProxyHandler()` 空参 = 走系统/环境代理（代理例外，2.md 明确要求）；
    只有清单项显式标注 no_proxy=true 时才 `ProxyHandler({})` 断代理。
    “探活必须断代理”那条在 core/probe.py，两边口径不同是故意的。
    """
    handler = urllib.request.ProxyHandler({} if no_proxy else None)
    return urllib.request.build_opener(handler)

# 只认这三个域：官方直链与 GitHub Release（release asset 会 302 到
# release-assets.githubusercontent.com，跳转由 urllib 跟随）
ALLOWED_HOSTS = ("ollama.com", "www.ollama.com", "github.com", "objects.githubusercontent.com",
                 "release-assets.githubusercontent.com")
ALLOWED_NAMES = (INSTALLER_NAME.lower(), "ollamasetup-x64.exe")


# ---------------------------------------------------------------- 清单

def manifest_path():
    """打包内优先；源码运行时同目录；都没有则用运行时目录（可手工放）。"""
    p = Path(resource_path(MANIFEST_REL))
    if p.exists():
        return p
    return Path(APP_DIR) / MANIFEST_REL


def load_manifest(path=None):
    """读清单，返回 dict；任何异常都折成空清单（调用方按「无可用条目」处理）。"""
    p = Path(path) if path else manifest_path()
    try:
        with open(str(p), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("versions"), dict):
            data["_path"] = str(p)
            return data
    except Exception:
        pass
    return {"_path": str(p), "versions": {}}


def select(version=None, manifest=None):
    """取一个版本条目，返回 (version, entry)。取不到返回 (None, {})。"""
    m = manifest if manifest is not None else load_manifest()
    versions = m.get("versions") or {}
    if version and version in versions:
        return version, versions[version]
    default = m.get("default")
    if default and default in versions:
        return default, versions[default]
    if len(versions) == 1:
        only = next(iter(versions))
        return only, versions[only]
    return None, {}


def check_entry(version, entry):
    """条目是否可用于自动下载，返回 (ok, reason)。

    这里就是红线 3 的闸门：sha256 缺失 → 一律不可用（不猜、不跳过）。
    """
    if not entry:
        return False, "清单里没有可用版本"
    url = str(entry.get("url") or "").strip()
    if not url.lower().startswith("https://"):
        return False, "下载地址必须是 https"
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        return False, "不是官方下载源：%s" % (host or "未知主机")
    name = os.path.basename(urllib.parse.urlparse(url).path).lower()
    if name not in ALLOWED_NAMES:
        return False, "只允许下载 %s，清单给的是 %s" % (INSTALLER_NAME, name or "空文件名")
    if not checksum.is_sha256(entry.get("sha256")):
        return False, "清单缺少 sha256（%s），已禁止自动下载，请走手动安装指南" % (
            version or "当前版本")
    try:
        size = int(entry.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return False, "清单缺少文件大小，无法做 0 字节守卫"
    return True, ""


def status(version=None):
    """给界面用的一行状态：dict(version, entry, ok, reason, manifest, manifest_path)。"""
    m = load_manifest()
    ver, ent = select(version, m)
    ok, reason = check_entry(ver, ent)
    return {"version": ver, "entry": ent or {}, "ok": ok, "reason": reason,
            "manifest": m, "manifest_path": m.get("_path", "")}


# ---------------------------------------------------------------- 落盘位置

def target_dir():
    """downloads\\ 优先，其次 %TEMP%；都建好再返回（承第 8 轮段 5 的定位顺序）。"""
    for d in (Path(APP_DIR) / "downloads",
              Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".")):
        try:
            d.mkdir(parents=True, exist_ok=True)
            return d
        except Exception:
            continue
    return Path(APP_DIR)


def dest_path(name=INSTALLER_NAME):
    return target_dir() / name


# ---------------------------------------------------------------- 下载

class DownloadJob(threading.Thread):
    """分块下载 + 断点续传 + 进度回调。跑在独立线程，绝不阻塞 UI。

    回调：
      on_progress(dict) —— got / total / pct / speed(MB/s) / eta(秒) / phase / msg
      on_done(dict)     —— ok / path / size / sha256 / msg / reason / resumed
    phase: "download" → "verify" → "done"（错误时直接给 "error"，并带 ok=False）
    """

    def __init__(self, url, dest, expect_size=0, expect_sha="", on_progress=None,
                 on_done=None, should_stop=None, timeout=READ_TIMEOUT, verify=True,
                 block=BLOCK, no_proxy=False):
        threading.Thread.__init__(self, name="downloader", daemon=True)
        self.url = url
        self.dest = Path(dest)
        self.expect_size = int(expect_size or 0)
        self.expect_sha = str(expect_sha or "")
        self.on_progress = on_progress
        self.on_done = on_done
        self.should_stop = should_stop or (lambda: False)
        self.timeout = timeout
        self.verify = verify
        self.block = block
        self.no_proxy = bool(no_proxy)
        self.opener = build_opener(self.no_proxy)
        self.result = None
        self._last_emit = 0.0

    # ---- 回调小工具
    def _emit(self, **kw):
        if not self.on_progress:
            return
        now = time.time()
        if kw.get("phase") == "download" and now - self._last_emit < 0.25:
            return                       # 节流：0.25s 一次，UI 不抖
        self._last_emit = now
        try:
            self.on_progress(kw)
        except Exception:
            pass

    def _finish(self, res):
        self.result = res
        try:
            if self.on_done:
                self.on_done(res)
        except Exception:
            pass
        return res

    def _fail(self, reason, part=None, code=NETWORK, keep_part=False):
        """收尾失败：默认把 .part 与目标一起删干净（5.md：校验类失败必删）。

        只有网络类失败 keep_part=True —— 5.md 要求「保留已下 .part 供续传」，
        删了就等于把用户已经下掉的几个 G 扔掉。取消/0 字节/大小/sha 一律照删。
        """
        for p in (part, self.dest):
            if keep_part and p is part:
                continue
            try:
                if p and Path(p).exists():
                    Path(p).unlink()
            except Exception:
                pass
        self._emit(phase="error", msg=reason, got=0, total=0, pct=0.0, code=code)
        return self._finish({"ok": False, "path": "", "size": 0, "sha256": "",
                             "msg": reason, "reason": reason, "code": code,
                             "resumed": False})

    # ---- 主流程
    def run(self):
        part = Path(str(self.dest) + ".part")
        try:
            self.dest.parent.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return self._fail("建不了目标目录：%s" % e, code=IO)

        have = part.stat().st_size if part.exists() else 0
        if self.expect_size and have >= self.expect_size:
            try:
                part.unlink()            # .part 比清单还大，肯定不干净，重下
            except Exception:
                pass
            have = 0

        headers = {"User-Agent": UA, "Accept": "application/octet-stream"}
        if have:
            headers["Range"] = "bytes=%d-" % have

        t0 = time.time()
        try:
            req = urllib.request.Request(self.url, headers=headers)
            resp = self.opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:       # Range 越界：清掉重来
                try:
                    part.unlink()
                except Exception:
                    pass
                return self._retry_fresh()
            return self._fail("下载失败：HTTP %s" % e.code, part if have else None,
                              keep_part=bool(have))
        except Exception as e:
            return self._fail("下载失败：%s（.part 保留，可续传）" % e, part, keep_part=True)

        resumed = bool(have) and getattr(resp, "status", 200) == 206
        if have and not resumed:             # 服务端不支持 Range：从头来
            have = 0
            t0 = time.time()

        total = 0
        wire_total = 0                       # 对端自己声明的总长，判「传输没走完」用
        try:
            length = int(resp.headers.get("Content-Length") or 0)
            wire_total = length + have if resumed else (length or have)
            total = wire_total
        except (TypeError, ValueError):
            total = 0
        if self.expect_size and total and total != self.expect_size:
            total = self.expect_size         # 以清单为准报进度，误差留给大小守卫

        got = have
        mode = "ab" if resumed else "wb"
        cancelled = False
        try:
            with open(str(part), mode) as f:
                while True:
                    if self.should_stop():
                        cancelled = True      # 先跳出 with（关文件句柄），再删 .part
                        break
                    try:
                        block = resp.read(self.block)
                    except http.client.IncompleteRead as ir:
                        # 连接被掐断：http.client 把已收到的残块放在 .partial 里。
                        # 不写盘就等于白扔用户已下的字节，下次也没得续（5.md 降级表）。
                        if ir.partial:
                            f.write(ir.partial)
                            got += len(ir.partial)
                        raise
                    if not block:
                        break
                    f.write(block)
                    got += len(block)
                    dt = max(time.time() - t0, 0.001)
                    speed = got / dt / 1048576.0
                    eta = int((total - got) / 1048576.0 / speed) if (total and speed) else -1
                    self._emit(phase="download", got=got, total=total,
                               pct=(got * 100.0 / total if total else 0.0),
                               speed=speed, eta=eta, resumed=resumed,
                               msg="%s / %s" % (_mb(got), _mb(total) if total else "?"))
        except Exception as e:
            return self._fail("下载中断：%s（.part 保留，可续传）" % e, part, code=NETWORK,
                              keep_part=True)
        finally:
            try:
                resp.close()
            except Exception:
                pass

        if cancelled:
            # Windows 上句柄没关时删不掉，所以一定放在 with 之后
            return self._fail("已取消下载", part, code=CANCELLED)

        # 传输没走完（对端提前关连接 / 掐断）：属于网络问题，保留 .part 供续传。
        # 不能记成「大小不符」把用户已经下掉的几个 G 删掉 —— 5.md 降级表就这么定的。
        if wire_total and got < wire_total:
            return self._fail("下载未完成：已收 %s / %s，可重试续传" % (_mb(got), _mb(wire_total)),
                              part, code=NETWORK, keep_part=True)

        # ---- 0 字节守卫 + 大小核对（承第 8 轮段 7）
        size = part.stat().st_size if part.exists() else 0
        if size <= 0:
            return self._fail("下载得到 0 字节，已删除（0 字节守卫）", part, code=ZERO_BYTES)
        if self.expect_size and size != self.expect_size:
            return self._fail("大小不符：清单 %d，实际 %d（已删除）" % (self.expect_size, size),
                              part, code=SIZE_MISMATCH)

        # ---- sha256
        sha = ""
        if self.verify:
            self._emit(phase="verify", got=size, total=size, pct=100.0, speed=0.0,
                       eta=0, msg="正在校验 sha256…")
            chk = checksum.verify_file(part, self.expect_sha, self.expect_size,
                                       should_stop=self.should_stop)
            if not chk["ok"]:
                return self._fail(chk["reason"] + "（已删除）", part,
                                  code=chk.get("code") or SHA_MISMATCH)
            sha = chk["sha256"]

        try:
            os.replace(str(part), str(self.dest))
        except Exception as e:
            return self._fail("落盘失败：%s" % e, part, code=IO)

        msg = "下载完成：%s" % _mb(size)
        if self.verify:
            msg += "，sha256 校验通过（%s…）" % sha[:12]
        self._emit(phase="done", got=size, total=size, pct=100.0, speed=0.0, eta=0, msg=msg)
        return self._finish({"ok": True, "path": str(self.dest), "size": size,
                             "sha256": sha, "msg": msg, "reason": "", "resumed": resumed})

    def _retry_fresh(self):
        job = DownloadJob(self.url, self.dest, self.expect_size, self.expect_sha,
                          self.on_progress, self.on_done, self.should_stop,
                          self.timeout, self.verify, self.block, self.no_proxy)
        return job.run()


def _mb(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    if n >= 1024 ** 3:
        return "%.2f GB" % (n / 1024 ** 3)
    return "%.0f MB" % (n / 1048576.0)


def _safe(fn, *a):
    """回调是 UI 的地盘，它自己炸了不能连累下载线程。"""
    try:
        fn(*a)
    except Exception:
        pass


def download(url, dst, expected_sha256=None, expected_size=None,
             progress_cb=None, cancel_flag=None, timeout=READ_TIMEOUT,
             no_proxy=False, on_event=None):
    """2.md 约定的门面：同步下载 + 校验，成功返回落盘 Path，失败抛 `DownloadError`。

    参数
      url              https 直链。域白名单/文件名闸门在 `check_entry()`，这里只管落盘。
      dst              最终路径；已存在且校验通过 → 直接秒回，不重复下载（3.md 第 6 条）。
      expected_sha256  期望 sha256。空/非法 → 判「未校验」并抛 SHA_MISSING（红线 3）。
      expected_size    期望字节数；给了就做 0 字节守卫与大小核对。
      progress_cb      `(done_bytes, total_bytes)`，节流 ≤10 次/秒。
      cancel_flag      `() -> bool`；True 则中断、删 .part、抛 CANCELLED。
      on_event         `(dict)`，带 phase/got/total/pct/speed/eta/msg，给界面画四段用。
      no_proxy         True 才断系统代理；仅清单项显式标注 no_proxy 时传。

    不做的事：不校验清单域白名单（调用方先 `check_entry`），不执行安装包。
    """
    dst = Path(dst)
    total = int(expected_size or 0)

    # 本地已备好且校验通过 → 秒回，不重复下载（尊重用户自己的包）
    if dst.exists():
        chk = checksum.verify_file(dst, expected_sha256, expected_size)
        if chk["ok"]:
            ev = {"phase": "done", "got": chk["size"], "total": chk["size"], "pct": 100.0,
                  "speed": 0.0, "eta": 0, "msg": "本地已就绪，跳过下载（%s）" % chk["reason"]}
            if on_event:
                _safe(on_event, ev)
            if progress_cb:
                _safe(progress_cb, chk["size"], chk["size"])
            return dst

    last = [0.0]

    def on_prog(p):
        if on_event:
            _safe(on_event, p)
        if progress_cb and p.get("phase") == "download":
            now = time.time()
            if now - last[0] >= 0.1:          # ≤10 次/秒，不刷爆 UI
                last[0] = now
                _safe(progress_cb, int(p.get("got") or 0),
                      int(p.get("total") or 0) or total)

    job = DownloadJob(url, dst, total, expected_sha256 or "", on_progress=on_prog,
                      should_stop=cancel_flag, timeout=timeout, no_proxy=no_proxy)
    job.start()
    job.join()
    res = job.result or {}
    if not res.get("ok"):
        raise DownloadError(res.get("code") or NETWORK, res.get("msg") or "下载失败")
    if progress_cb:
        _safe(progress_cb, int(res.get("size") or 0), int(res.get("size") or 0))
    return dst


def download_sync(version=None, on_progress=None, should_stop=None, dest=None,
                  timeout=READ_TIMEOUT, url=None, expect_size=None, expect_sha=None,
                  no_proxy=None):
    """同步下载（测试/命令行用）。返回 job.result 形状的 dict。

    不给 url 时走清单：清单不可用就直接返回 ok=False（不猜哈希、不降级）。
    """
    if url is None:
        st = status(version)
        if not st["ok"]:
            return {"ok": False, "path": "", "size": 0, "sha256": "",
                    "msg": st["reason"], "reason": st["reason"], "resumed": False}
        ent = st["entry"]
        url = ent["url"]
        expect_size = ent.get("size") if expect_size is None else expect_size
        expect_sha = ent.get("sha256") if expect_sha is None else expect_sha
        if no_proxy is None:                 # 清单项显式标注才断代理，否则一律走系统代理
            no_proxy = bool(ent.get("no_proxy"))
        dest = dest or dest_path()

    job = DownloadJob(url, dest or dest_path(), expect_size or 0, expect_sha or "",
                      on_progress=on_progress, should_stop=should_stop, timeout=timeout,
                      no_proxy=bool(no_proxy))
    job.start()
    job.join()
    return job.result


if __name__ == "__main__":
    st = status()
    print("清单       :", st["manifest_path"])
    print("版本       :", st["version"])
    print("可用       :", st["ok"], st["reason"] or "-")
    if st["entry"]:
        print("URL        :", st["entry"].get("url"))
        print("size       :", st["entry"].get("size"))
        print("sha256     :", st["entry"].get("sha256") or "（空）")

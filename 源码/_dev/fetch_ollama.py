# -*- coding: utf-8 -*-
"""后台拉取官方 OllamaSetup.exe（可续传），用于给 manifest 填真实 sha256。

只下载、只计算哈希，**绝不执行**安装包。
"""
import hashlib
import os
import sys
import time
import urllib.request as u

URL = "https://github.com/ollama/ollama/releases/download/v0.40.19/OllamaSetup.exe"
DEST = os.path.join(os.environ["LOCALAPPDATA"], "JellyfinToolbox", "downloads")
NAME = "OllamaSetup.exe"
BLOCK = 262144


def main():
    os.makedirs(DEST, exist_ok=True)
    final = os.path.join(DEST, NAME)
    part = final + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0

    h = hashlib.sha256()
    if have:
        with open(part, "rb") as f:
            while True:
                b = f.read(1 << 20)
                if not b:
                    break
                h.update(b)
        print("续传：已有 %d 字节，先补算前缀哈希" % have, flush=True)
    else:
        print("全新下载", flush=True)

    headers = {"User-Agent": "JellyfinToolbox/0.5"}
    if have:
        headers["Range"] = "bytes=%d-" % have
    req = u.Request(URL, headers=headers)
    t0 = time.time()
    got = have
    try:
        r = u.urlopen(req, timeout=60)
        total = int(r.headers.get("Content-Length") or 0) + (have if r.status == 206 else 0)
        if r.status == 200 and have:
            # 服务端不支持续传：从头来
            have = got = 0
            h = hashlib.sha256()
            print("服务端不支持 Range，重下", flush=True)
        mode = "ab" if have else "wb"
        with open(part, mode) as f:
            last = time.time()
            while True:
                b = r.read(BLOCK)
                if not b:
                    break
                f.write(b)
                h.update(b)
                got += len(b)
                if time.time() - last > 15:
                    last = time.time()
                    sp = got / max(time.time() - t0, 0.001) / 1048576
                    left = (total - got) / 1048576 / max(sp, 0.001) / 60
                    print("  %.2f%%  %.0fMB/%dMB  %.2fMB/s  剩 %.1f 分"
                          % (got * 100.0 / total, got / 1048576, total // 1048576, sp, left),
                          flush=True)
    except Exception as e:
        print("下载中断：%r（.part 保留，可再跑本脚本续传）" % e, flush=True)
        return 2

    size = os.path.getsize(part)
    print("下载完成：%d 字节 / 用时 %.1f 分" % (size, (time.time() - t0) / 60), flush=True)
    print("SHA256 =", h.hexdigest(), flush=True)
    os.replace(part, final)
    print("已落盘：", final, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
维护者工具：给 assets/ollama_manifest.json 填真实 sha256（第 10 轮 1/5）
=====================================================================
清单不猜哈希（红线 3）。本脚本负责「在联网机器上实测一遍再写回」：

  python scripts/fill_manifest.py                  # 按清单 URL 下载 → 算 sha256 → 回写
  python scripts/fill_manifest.py --file D:\\OllamaSetup.exe
                                                   # 用本地已下好的包，不联网
  python scripts/fill_manifest.py --version 0.40.19 --file ...

写入方式：tmp + os.replace 原子替换，写完回读校验；大小与清单不符直接拒绝。
产物只改 sha256 / verified_at / size 三个字段，不动 url 与 source。
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from core import checksum, downloader  # noqa: E402

MANIFEST = os.path.join(ROOT, "assets", "ollama_manifest.json")


def write_back(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    with open(path, encoding="utf-8") as f:          # 回读校验
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--version", default=None)
    ap.add_argument("--file", default=None, help="已下好的安装包路径（给了就不联网）")
    args = ap.parse_args()

    with open(args.manifest, encoding="utf-8") as f:
        data = json.load(f)
    ver, ent = downloader.select(args.version, data)
    if not ent:
        print("[失败] 清单里没有可填的版本")
        return 2

    expect_size = int(ent.get("size") or 0)
    path = args.file
    if not path:
        print("下载 %s" % ent.get("url"))
        res = downloader.download_sync(ver, timeout=60)
        if not res.get("ok"):
            print("[失败] 下载未完成：%s" % (res.get("msg") or res.get("reason")))
            return 3
        path = res["path"]
        print("落盘：%s（%d 字节）" % (path, res["size"]))

    size = os.path.getsize(path)
    if expect_size and size != expect_size:
        print("[失败] 大小与清单不符：清单 %d，实际 %d。请先确认清单里的 size 是否过期。"
              % (expect_size, size))
        return 4

    print("计算 sha256（%d 字节，可能要一两分钟）…" % size)
    t0 = time.time()
    sha = checksum.sha256_file(path)
    print("sha256 = %s（用时 %.1f 秒）" % (sha, time.time() - t0))

    ent["sha256"] = sha
    ent["size"] = size
    ent["verified_at"] = time.strftime("%Y-%m-%d")
    data["versions"][ver] = ent
    data["updated_at"] = ent["verified_at"]
    back = write_back(args.manifest, data)

    ok = back["versions"][ver]["sha256"] == sha
    print("%s %s" % ("[完成] 已回写" if ok else "[失败] 回读不一致", args.manifest))
    print("       版本 %s · %d 字节 · sha256 %s…" % (ver, size, sha[:12]))
    return 0 if ok else 5


if __name__ == "__main__":
    raise SystemExit(main())

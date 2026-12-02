#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一键安装 / 修复 Jellyfin 的 MetaTube 插件（由 Jellyfin工具箱-v2.0.1.exe --_child 执行）。

只做三件事：
  1. 下载 MetaTube 插件 zip（经本机代理）
  2. adb 推送到手机容器，解压到 Jellyfin 插件目录，写入 MetaTube.xml（Server = 电脑局域网 IP:8080）
  3. 重启容器内 jellyfin.service，等待 Jellyfin 重新可访问

不会扫描、分析或翻译任何影片内容；不会改动 Jellyfin 媒体库本身。
"""

import argparse
import os
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ADB = os.environ.get("JELLYFIN_TOOLBOX_ADB", r"C:\platform-tools\adb.exe")
PHONE = os.environ.get("JELLYFIN_TOOLBOX_PHONE", "192.168.0.145:5555")
JF = os.environ.get("JELLYFIN_TOOLBOX_URL", "http://192.168.0.145:8096").rstrip("/")
PLUGIN_VER = os.environ.get("JELLYFIN_TOOLBOX_PLUGIN_VER", "2025.1102.2200.0")
PLUGIN_URL = (
    "https://github.com/metatube-community/jellyfin-plugin-metatube/releases/download/"
    "v{ver}/Jellyfin.MetaTube@v{ver}.zip"
).format(ver=PLUGIN_VER)
PROXY = os.environ.get("JELLYFIN_TOOLBOX_PLUGIN_PROXY", "http://127.0.0.1:7897").strip()
TMP = Path(os.environ.get("TEMP") or Path.home() / "AppData" / "Local" / "Temp")
ZIP_PATH = TMP / "JellyfinToolbox_MetaTube.zip"
SH_PATH = TMP / "JellyfinToolbox_install_mt.sh"

XML_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<PluginConfiguration xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <Server>@SERVER@</Server>
  <Token />
  <EnableCollections>false</EnableCollections>
  <EnableDirectors>true</EnableDirectors>
  <EnableRatings>true</EnableRatings>
  <EnableTrailers>false</EnableTrailers>
  <EnableRealActorNames>false</EnableRealActorNames>
  <EnableBadges>false</EnableBadges>
  <BadgeUrl>zimu.png</BadgeUrl>
  <PrimaryImageRatio>-1</PrimaryImageRatio>
  <DefaultImageQuality>90</DefaultImageQuality>
  <EnableMovieProviderFilter>false</EnableMovieProviderFilter>
  <RawMovieProviderFilter />
  <EnableTemplate>true</EnableTemplate>
  <NameTemplate>{number} {title}</NameTemplate>
  <TaglineTemplate>配信開始日 {date}</TaglineTemplate>
  <TranslationMode>Title</TranslationMode>
  <TranslationEngine>GoogleFree</TranslationEngine>
  <BaiduAppId />
  <BaiduAppKey />
  <GoogleApiKey />
  <GoogleApiUrl />
  <DeepLApiKey />
  <DeepLApiUrl />
  <OpenAiApiKey />
  <OpenAiApiUrl />
  <OpenAiModel />
  <EnableTitleSubstitution>false</EnableTitleSubstitution>
  <TitleRawSubstitutionTable />
  <EnableActorSubstitution>false</EnableActorSubstitution>
  <ActorRawSubstitutionTable />
  <EnableGenreSubstitution>false</EnableGenreSubstitution>
  <GenreRawSubstitutionTable />
</PluginConfiguration>
"""

SH_TEMPLATE = """#!/system/bin/sh
PID=@PID@
R=/proc/$PID/root
TARGET=$R/var/lib/jellyfin/plugins/MetaTube_@VER@
mkdir -p "$TARGET" || exit 2
cd "$TARGET" || exit 2
unzip -o /sdcard/jellyfintoolbox-metatube.zip >/dev/null 2>&1
if [ ! -f MetaTube.dll ]; then
  echo "[ERROR] MetaTube.dll not found after unzip"
  exit 2
fi
echo "[OK] MetaTube.dll installed: $TARGET/MetaTube.dll"
mkdir -p "$R/var/lib/jellyfin/plugins/configurations" || exit 2
cat > "$R/var/lib/jellyfin/plugins/configurations/MetaTube.xml" <<'XML'
@XML@
XML
chmod 644 "$R/var/lib/jellyfin/plugins/configurations/MetaTube.xml" 2>/dev/null
echo "[OK] MetaTube.xml written, Server=@SERVER@"
export LD_LIBRARY_PATH=/proc/$PID/root/lib/aarch64-linux-gnu:/proc/$PID/root/usr/lib/aarch64-linux-gnu:/lib64:/system/lib64
LD=/proc/$PID/root/lib/ld-linux-aarch64.so.1
NS=/proc/$PID/root/usr/bin/nsenter
$LD $NS -t $PID -m -p -i -u -- /bin/bash -c "export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; systemctl restart jellyfin"
echo "[OK] jellyfin.service restarted"
"""


def log(msg, tag="info"):
    print("[%s] %s" % (tag, msg), flush=True)


def detect_pc_ip(host, port=8096):
    """用 UDP connect 取本机访问手机时实际使用的局域网 IP，不发任何数据。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, port))
        return s.getsockname()[0]
    finally:
        s.close()


def adb(args):
    return subprocess.run(
        [ADB] + list(args),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", timeout=120,
    )


def adb_su(command):
    # 用双引号包住整条 su 命令，避免 adb shell 拆分参数。
    return adb(["shell", "su -c \"%s\"" % command.replace('"', '\\"')])


def find_container_pid():
    cmd = (
        'for p in /proc/[0-9]*; do d=${p#/proc/}; '
        'if [ -d "$p/root/opt/local-llm" ]; then echo $d; break; fi; done'
    )
    out = adb_su(cmd)
    for line in (out.stdout or "").splitlines():
        line = line.strip()
        if line.isdigit():
            return line
    raise RuntimeError("找不到运行 Jellyfin 的容器（未发现 /opt/local-llm）")


def download_plugin():
    handlers = []
    if PROXY and PROXY.lower() not in ("none", "direct", "off"):
        handlers.append(urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
    else:
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(PLUGIN_URL, headers={"User-Agent": "Mozilla/5.0"})
    log("下载插件 zip：%s" % PLUGIN_URL)
    with opener.open(req, timeout=180) as resp:
        data = resp.read()
    if len(data) < 10000:
        raise RuntimeError("插件 zip 过小（%d 字节），下载可能失败" % len(data))
    ZIP_PATH.write_bytes(data)
    log("已保存：%s（%d 字节）" % (ZIP_PATH, len(data)))
    with zipfile.ZipFile(ZIP_PATH) as z:
        names = z.namelist()
    log("zip 内文件：%s" % ", ".join(names[:8]))
    if "MetaTube.dll" not in names:
        raise RuntimeError("zip 内未找到 MetaTube.dll，请确认版本是否正确")
    return names


def wait_jellyfin(timeout_sec=120):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with opener.open(JF + "/System/Info/Public", timeout=4) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="只检查下载链路与配置生成，不推送、不重启 Jellyfin")
    args = ap.parse_args()

    log("=" * 64)
    log("安装 / 修复 MetaTube 插件（版本 %s）" % PLUGIN_VER)
    log("=" * 64)

    pc_ip = detect_pc_ip("192.168.0.145")
    server = "http://%s:8080" % pc_ip
    log("电脑局域网 IP：%s" % pc_ip)
    log("插件 Server 将设为：%s" % server)
    log("代理：%s" % (PROXY or "直连"))

    download_plugin()

    xml = XML_TEMPLATE.replace("@SERVER@", server)

    if args.dry_run:
        log("dry-run：下面是要写入的 MetaTube.xml 关键行", "warn")
        for line in xml.splitlines():
            if "<Server>" in line or "<TranslationMode>" in line or "<TranslationEngine>" in line:
                log("  " + line.strip())
        log("dry-run 结束：未推送、未改配置、未重启 Jellyfin。", "warn")
        return 0

    log("连接 adb：%s" % PHONE)
    r = adb(["connect", PHONE])
    log((r.stdout or r.stderr or "").strip())
    r = adb(["devices"])
    if PHONE not in (r.stdout or ""):
        log("adb 未连接上 %s" % PHONE, "err")
        return 2

    pid = find_container_pid()
    log("容器 PID：%s" % pid)

    sh = (SH_TEMPLATE.replace("@PID@", pid)
          .replace("@VER@", PLUGIN_VER)
          .replace("@SERVER@", server)
          .replace("@XML@", xml))
    SH_PATH.write_text(sh, encoding="utf-8", newline="\n")

    log("推送插件 zip 与安装脚本到手机 ...")
    for src, dst in ((ZIP_PATH, "/sdcard/jellyfintoolbox-metatube.zip"),
                     (SH_PATH, "/sdcard/jellyfintoolbox_install_mt.sh")):
        rr = adb(["push", str(src), dst])
        if rr.returncode != 0:
            log("推送失败：%s -> %s\n%s" % (src, dst, rr.stderr), "err")
            return 2

    rr = adb_su("sh /sdcard/jellyfintoolbox_install_mt.sh")
    log("容器内安装输出：")
    for line in (rr.stdout or "").splitlines():
        if line.strip():
            log("  " + line.strip())
    if (rr.stderr or "").strip():
        log("stderr: %s" % rr.stderr.strip()[:300], "err")
    if rr.returncode != 0:
        log("安装脚本返回码 %s，停止后续步骤。" % rr.returncode, "err")
        return rr.returncode

    log("等待 Jellyfin 重启完成 ...")
    if wait_jellyfin():
        log("Jellyfin 已恢复：%s" % JF, "ok")
    else:
        log("Jellyfin 尚未恢复，请手动检查容器服务。", "warn")

    log("完成。请回到工具箱执行步骤 1 自检 → 步骤 1.5 扫描。", "ok")
    log("注意：第一次扫描会把全部影片记为 A（建立快照），请再扫描一次才会出现 B/C。", "warn")
    return 0


if __name__ == "__main__":
    sys.exit(main())

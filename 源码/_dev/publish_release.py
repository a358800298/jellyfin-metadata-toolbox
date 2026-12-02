# -*- coding: utf-8 -*-
"""发布 v2.0.2 Release：创建 Release + 上传 exe 与截图（ASCII 附件名）。

令牌从 git credential fill 读取，不落盘、不打印。
直连 GitHub（当前 Clash 7897 返回 502，直连可用）。
"""
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "github-publish"
REPO = "a358800298/jellyfin-metadata-toolbox"
TAG = "v2.0.2"

out = subprocess.run(
    ["git", "credential", "fill"],
    input="protocol=https\nhost=github.com\n\n",
    capture_output=True, text=True, cwd=str(PUB)).stdout
cred = dict(line.rstrip("\n").split("=", 1) for line in out.splitlines() if "=" in line)
TOKEN = cred.get("password", "")
if not TOKEN:
    sys.exit("FAIL: 没有可用的 GitHub 令牌")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
HDR = {"Authorization": "Bearer " + TOKEN,
       "User-Agent": "JellyfinToolbox-publisher",
       "Accept": "application/vnd.github+json"}


def api(url, method="GET", payload=None, raw=None, ctype=None, timeout=180):
    data = None
    headers = dict(HDR)
    if raw is not None:
        data = raw
        headers["Content-Type"] = ctype or "application/octet-stream"
    elif payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with OPENER.open(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    return json.loads(body) if body else {}


BODY = """## 重要提示：刮削必须有代理，且节点必须为日本

启动软件前请先开启代理工具（推荐 Clash Verge），把节点切到「日本」。MetaTube 数据源（FANZA 等）有严格地区限制，没有代理或节点不在日本会出现「刮削完成但没图片」「上传海报 HTTP 500」「留下 0 字节 folder.jpg」等问题。代理端口默认 `127.0.0.1:7897`。

## v2.0.2 新增了什么

1. **字段扩展**：新增导演 / 厂商 / 发行日期 / 背景图。取自 MetaTube 详情第二跳，写回 Jellyfin 的 People(Type=Director) / Studios / PremiereDate / Backdrop；全部只补空不覆盖，背景图失败不带累封面与文字。
2. **新增左侧第 4 栏「合集」**：按番号完整字母段分组（SSNI-667→SSNI、91CM-108→CM、DVMM-211-C→DVMM），≥2 部成组；建立合集幂等，重建全部有二次确认且只删合集实体。演员/导演走 Jellyfin 原生人物页，不建合集。
3. **版本递增约定**：从本版起每次修改版本号递增。本版同时含 v2.0.1 的全部修复（图片接口自适应、失败重试、翻译清单独立刷新、按内容判定待翻、修复假成功）。

## 不需要装 MetaTube 插件，也不需要 JvedioNext

工具箱刮削走 exe 内置 metatube-server，写回走 Jellyfin API，全程不调用插件；JvedioNext 只在你想把 NFO 写进影片目录时才需要。只需：Jellyfin 建库扫描出影片 → 工具箱首次设置填地址/token/库 ID → 开日本节点 → 自检 / 扫描 / 刮削 / 翻译。

### 校验

| 文件 | 大小 | SHA-256 |
|---|---|---|
| `JellyfinToolbox-v2.0.2.exe` | 49,627,694 字节 | `212bbdb847a0470142f01b4ee731594f7c5d4ccfa746f12143a4c76f641f7283` |

全量回归 325/325，打包冒烟 5/5。仓库首页含完整流程、界面截图与使用说明：https://github.com/a358800298/jellyfin-metadata-toolbox
"""



def main():
    releases = api("https://api.github.com/repos/%s/releases" % REPO)
    existing = next((r for r in releases if r.get("tag_name") == TAG), None)
    if existing:
        print("Release 已存在，复用 id=%s" % existing["id"])
        rel = existing
    else:
        rel = api("https://api.github.com/repos/%s/releases" % REPO, "POST", {
            "tag_name": TAG,
            "name": "Jellyfin 工具箱 v2.0.2（字段扩展 + 合集）",
            "body": BODY,
            "draft": False,
            "prerelease": False,
        })
        print("创建 Release：id=%s html=%s" % (rel.get("id"), rel.get("html_url")))

    # GitHub 上传接口会截断非 ASCII 文件名，附件统一用 ASCII 名
    assets = [
        (PUB / "Jellyfin工具箱-v2.0.2.exe", "JellyfinToolbox-v2.0.2.exe"),
        (PUB / "screenshots/01-翻译页.png", "screenshot-01-translate.png"),
        (PUB / "screenshots/02-封面页.png", "screenshot-02-cover.png"),
        (PUB / "screenshots/03-首次设置向导.png", "screenshot-03-setup-wizard.png"),
        (PUB / "screenshots/04-引擎部署引导.png", "screenshot-04-engine-guide.png"),
        (PUB / "screenshots/05-扫描清单.png", "screenshot-05-scan-list.png"),
    ]
    existing_names = {a["name"] for a in rel.get("assets", [])}
    for path, name in assets:
        if name in existing_names:
            print("跳过已存在附件：%s" % name)
            continue
        raw = path.read_bytes()
        url = ("https://uploads.github.com/repos/%s/releases/%s/assets?name=%s"
               % (REPO, rel["id"], urllib.parse.quote(name)))
        print("上传 %s (%d 字节)..." % (name, len(raw)), flush=True)
        a = api(url, "POST", raw=raw, ctype="application/octet-stream", timeout=600)
        print("  完成：%s" % a.get("browser_download_url"))

    check = api("https://api.github.com/repos/%s/releases/%s" % (REPO, rel["id"]))
    print("\n=== Release 最终状态 ===")
    print("tag=%s name=%s" % (check.get("tag_name"), check.get("name")))
    print("url=%s" % check.get("html_url"))
    for a in check.get("assets", []):
        print("asset: %s (%d bytes)" % (a["name"], a["size"]))
    print("DONE")


if __name__ == "__main__":
    main()

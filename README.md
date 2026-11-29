# Jellyfin 工具箱

一个单文件 Windows 图形工具，把已入库 Jellyfin 影片的 **元数据刮削 / 封面补全 / 简介翻译** 串成一个可逐步点击的工作台。复制 `Jellyfin工具箱.exe` 到任意 Windows 机器即可双击使用，无需安装 Python，所有运行时数据写在 `%LOCALAPPDATA%\JellyfinToolbox\`。

[使用说明](./使用说明.md) · [前置脚本](#前置准备) · [构建](#从源码构建) · [常见问题](#常见问题)

当影片已经扫描进 Jellyfin，但只有文件名、没有封面、简介是日文时，这个工具解决的问题是：**怎么把标题、封面、中文简介批量补进 Jellyfin，同时不改动本地影片文件、不生成 NFO、不自动连跑任何写入操作。**

- **增量扫描**：对比快照把影片分成 A「本次新增」/ B「缺封面」/ C「待翻译简介」/ D「无番号或空简介，跳过」/ E「已完成」，只解锁当前该做的步骤
- **封面补全**：先预览清单，再试跑 5 部，确认无误才全量写入；番号智能识别，可处理 `hhd800.com@FTHTD-207` 这类带站点前缀的文件名
- **简介翻译**：可选「手机离线翻译」（内容不出本机）或「谷歌机翻」（经本机代理外发），两者断点独立、切换不互相覆盖，空简介一律不翻
- **单文件交付**：exe 内置后端与全部脚本，目标机不需要 Python、不需要 `D:\metatube\`、不需要散落的 bat/json
- **安全节奏**：每一步手动点击，所有写入步骤（全量补封面、批量翻译）必须弹窗确认，程序不会自动连跑、不会主动扫描或分析简介内容

---

## 适合这些场景

- 你已经在 Jellyfin 里扫描好了本地影片，但封面和简介还是空的
- 你想要一个图形界面按步骤操作，而不是一堆需要改路径的 bat 脚本
- 你希望翻译默认在本机完成，必要时才切换到在线机翻，且不喜欢内容被悄悄外发
- 你会把 exe 拷到另一台 Windows 机器上用，希望配置、日志、断点都跟着用户目录走，不散落在程序旁边

---

## 和 JvedioNext 的区别

[JvedioNext](https://github.com/spartawhy117/JvedioNext) 是独立的**本地影片管理工具**，会整理目录、写 NFO 和图片、管理演员与标签。

本工具箱的定位不同：

- 它**不是** Jellyfin 插件，也**不是**本地文件整理器
- 它直接通过 Jellyfin API 把标题、封面、简介写进 **Jellyfin 数据库**，不移动/重命名影片文件，不生成或更新 NFO
- 它依赖 Jellyfin 端的 **MetaTube 插件** 和电脑上随 exe 释放的 `metatube-server` 后端，两者仅在此处与 JvedioNext 共用同一套 MetaTube 生态
- 删掉 Jellyfin 用户、新建账号再扫同一批文件，已写入的元数据仍然在；真正需要重跑的是重建数据库或删库重扫的情况

如果你需要的是整理本地目录、写 sidecar，请用 JvedioNext；如果你已经有 Jellyfin 库、只想补元数据，用本工具箱即可。

---

## 前置准备

工具箱不是"从零刮削全部元数据"的入口，而是 Jellyfin 已部署、影片已入库之后的批量后处理工具。使用前需要：

- **Jellyfin** 已部署且媒体库已扫描到影片
- **MetaTube 插件** 已安装并配置好 Server 地址（仓库根目录的 `0-安装MetaTube插件.bat` 可一键安装/修复；它会覆盖现有 `MetaTube.xml`，已配好的不用跑）
- **Clash Verge** 常开，代理在 `127.0.0.1:7897`；补封面须切日本节点（FANZA 有地区限制）
- **adb 可用**，`C:\platform-tools\adb.exe`，手机网络调试可达
- 手机离线翻译还需要容器内已有 `llama-server` + Qwen2.5-1.5B；没有的话可改用谷歌机翻

文件名需要能提取番号，例如 `ABC-123.mp4` 或以标准番号结尾的名称；国产/自制编号（`91CM`、`MD_`、`MDBK`、`TMW` 等）会被跳过。

---

## 快速开始

1. 双击 `0-安装MetaTube插件.bat`，输入 `Y` 安装/修复插件（已装好可跳过）。可先加 `--dry-run` 参数只检查不改动。脚本会探测本机局域网 IP，手机插件的 Server 地址由它自动写入。
2. **首次双击 `Jellyfin工具箱.exe` 会弹出配置向导**：程序自动扫描局域网里的 Jellyfin（只读探测），列出候选地址；选中或手填地址，再填入你在 Jellyfin 后台「控制台 → API 密钥」生成的 Token，点「测试连接」通过后再「保存并关闭」。库 ID 可留空（留空则扫描全库）。以后可从右侧「服务器设置」随时重开。
3. 点 **步骤 1 环境自检**。后端 8080 首次显示失败属正常，由步骤 2 处理。
4. 点 **步骤 2 启动后端**，程序释放内置 `metatube-server` 并注入代理；确认 Clash 是日本节点。
5. 点 **步骤 1.5 增量扫描**。第一次因快照为空会把全部影片记为 A「本次新增」，步骤 3~8 仍置灰——这是建立基线，**再点一次「重新扫描」** 才会按当前字段分类并解锁。
6. 按分类操作：
   - **B 缺封面** → 步骤 3 预览 → 步骤 4 试跑 5 部 → 步骤 5 全量（需确认）
   - **C 待翻译** → 步骤 6 清单 → 步骤 7 试译 → 步骤 8 批量（需确认）
7. 步骤 9 打开统计报告，并在 Jellyfin 影片页按 Ctrl+F5 强刷。

全部步骤逐点执行，**不自动连跑**。步骤 5 和 8 默认不勾选、点击会先弹确认框。

---

## 翻译引擎（步骤 7 / 8）

翻译支线顶部的下拉框可切换，默认「手机离线翻译」：

| 引擎 | 内容是否离开本机 | 断点 / 报告 |
|---|---|---|
| 手机离线翻译（默认） | 否 | `overview_done.json` / `overview_report.json` |
| 谷歌机翻（在线） | **是**，经代理外发到 Google | `overview_done_google.json` / `overview_report_google.json` |

选择会保存到 `config\user_settings.json`，下次启动沿用。两种引擎断点独立，切换后不会把对方的已完成记录带过来。空简介一律不翻译。

---

## 目录结构

```
.
├── Jellyfin工具箱.exe          # 单文件程序（发布包提供）
├── 0-安装MetaTube插件.bat       # 前置：一键安装/修复插件
├── 使用说明.md                 # 完整操作说明、返回码表、FAQ
└── 源码/                       # 可自行构建的源码
    ├── app.py                  # GUI 与调度
    ├── paths.py                # 运行时路径与资源释放
    ├── steps_config.json       # 步骤表与默认配置
    ├── check_env.py / scan_new.py
    ├── discover_jellyfin.py    # 局域网 Jellyfin 自动发现（首次配置向导用）
    ├── install_metatube_plugin.py
    ├── google_overview.py      # 谷歌机翻（PC 侧）
    ├── backend/                # 构建时把 metatube-server exe 放这里
    ├── Jellyfin工具箱-onefile.spec
    └── scripts/                # 随 exe 释放的业务脚本
```

运行时数据（不在 exe 同目录、不写 `D:\`）：

| 用途 | 路径 |
|---|---|
| 快照 / 增量清单 | `%LOCALAPPDATA%\JellyfinToolbox\data\` |
| 翻译断点（离线 / 谷歌） | `...\data\overview_done.json` / `overview_done_google.json` |
| 统计报告 | `...\data\overview_report.json` |
| 用户设置 | `...\config\user_settings.json` |
| 运行日志 | `...\logs\run.log` |

---

## 从源码构建

使用带 tkinter 的 Python 3.12 + PyInstaller 6.x：

```
# 先把 metatube-server-windows-amd64.exe 放到 源码/backend/，再构建
cd 源码
python -m PyInstaller --noconfirm \
  --distpath ../dist --workpath ../build \
  Jellyfin工具箱-onefile.spec
```

注意：

- spec 的 `datas` 必须把 `scripts\` 整个目录打进去（dest 为 `scripts`），配置和根脚本放 `.`
- `--windowed` 下需保留 `app.py --_child` 分发器、UTF-8 流重建，以及 C 层 `_SSLContext` 修复（否则 HTTPS/谷歌机翻会失败）
- 避开 `--clean`，改用新的 `--distpath/--workpath` 目录

---

## 常见问题

**第一次扫描全是 A、按钮全灰**：先扫第二次建立分类基线，属正常。

**步骤 3/4/5 没有候选**：MetaTube 插件没装或 Server 填错。Server 要填电脑的局域网 IP（如 `http://<你的电脑局域网IP>:8080`），不是 `127.0.0.1`。

**补封面失败**：确认 Clash 是日本节点；番号不在文件名开头时确认已被智能识别（步骤 1.5 的扫描结果里 number 字段非空）。

**谷歌机翻失败**：确认 `127.0.0.1:7897` 可用、节点能访问 Google；接口为非官方免费端点，可能限流或变更，介意稳定性或内容外发请切回手机离线引擎。

**49 条空简介不翻译**：无番号或未刮削，属预期，需先在 Jellyfin 里刮出简介。

更多见 [使用说明.md](./使用说明.md)。

---

## 特别声明

本工具仅用于管理用户自己本地的影片库，通过 Jellyfin API 写回元数据；不内置任何影片资源，不具备上传、分发或传播内容的能力。用户须自行确保所管理的内容符合所在地区法律法规，开发者对用户的使用行为不承担任何法律责任。

谷歌机翻为在线功能，**只有在界面显式选择后**才会经本机代理把简介外发到 Google；默认离线引擎不会外发任何内容。

---

## 致谢

- [metatube-community](https://github.com/metatube-community) — MetaTube 插件与服务端，元数据刮削能力来源
- [JvedioNext](https://github.com/spartawhy117/JvedioNext) — README 结构与本地影片管理思路参考
- [Jellyfin](https://jellyfin.org/) — 媒体服务器与 API

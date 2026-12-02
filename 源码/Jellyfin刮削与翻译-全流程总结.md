# Jellyfin 媒体库刮削与本地离线翻译 — 全流程任务总结

时间跨度：2026-11-28 ~ 2026-11-29
对象：手机 Droidspaces Debian 容器中的 Jellyfin（192.168.0.145:8096）与 JvedioNext（8090）

---

## 一、贯穿全程的目标与约束

**目标**：让媒体库里的影片有中文标题、封面；在简介已经刮削进库后，用本地离线模型批量翻译成中文。

**用户明确的约束（全程遵守）**：

- 不要助手直接翻译任何简介内容，不要逐条手动翻译
- 不要改用在线翻译（翻译环节全程只用本地模型）
- 不要刮削或分析任何敏感词数据；助手只做搭建与操作说明
- 脚本搭好后由用户自己测试执行

---

## 二、环境与基础设施

| 项 | 值 |
|---|---|
| 手机 | Droidspaces Debian 容器（droidspaces --name=share），SDM845，容器内 6 核、内存 5.7G（可用 2.2G）、swap 7G、根分区 19G 空闲；跑 Jellyfin 8096 + JvedioNext 8090，宿主有 guard 脚本每 120s 拉起容器 |
| 电脑 | 192.168.0.8，E5-1620（仅 AVX，无 AVX2）、16G、RX470；Clash Verge 监听 127.0.0.1:7897 |
| adb | `C:\platform-tools\adb.exe`，设备 192.168.0.145:5555（操作需 connect + 请求写在同一调用内，daemon 会被回收） |
| Jellyfin 关键 ID | token `74367a69…`；javdb 库 `2ee13988…`；admin `ff778227…`；javdb 用户 `0489f593…`；插件 `01cc53ec…` |
| 网络事实 | 手机直连 dmm/javdb/javbus 不通；电脑直连 javdb/javbus/dmm 超时；手机→电脑 8080 局域网通；手机可直连 metatube / modelscope / pypi / gitcode，github/huggingface/google 全不通；电脑仅 modelscope 通 |
| 代理关键性 | 本地后端必须带 `HTTP_PROXY`/`HTTPS_PROXY` 启动，直接双击 exe 走直连（中国 IP）会被 FANZA 地区限制 |

---

## 三、JvedioNext 侧排查与导入（11-28 上午）

- **根因不是翻译坏了，而是库是空的**：`GET /api/libraries` 返回空，sqlite 里 metadata 等表全 0 行。
- **媒体根必须是真实挂载点**：把 `JVEDIO_MEDIA_ROOTS` 写成 `/mnt/usbdl/javdb`（子目录）会触发 `server.media.offline`（409）。改为真实挂载点 `["/mnt/media","/mnt/usbdl"]`，扫描目录再指子目录，验证通过。
- **翻译功能真实形态**：只有「标签译名」（genre/series/studio），存储于 `taxonomy_translation_override`，接口 `PUT /api/videos/taxonomy/{kind}/{name}/translation`；影片标题无翻译字段，只能手改或重抓。
- **刮削能力受限**：库为 `metadataSource=mdcx`，`canSelectRemoteMetadata=false`；库级「抓取元数据」可用（补缺失字段），详情页「重新抓取」禁用。
- 结果：100 部全部入库，95 部标题纯中文。

---

## 四、Jellyfin 刮削主线

### 4.1 插件配置与手动识别

- MetaTube 插件 TranslationMode 共 4 档：`Disabled / Title / Summary / Both`，引擎含 GoogleFree 等。翻译实际由 MetaTube 服务端 `/v1/translate` 代做，**插件本体不翻译**；本地模型无法直接接进插件（服务端访问不到手机内网）。
- **GoogleFree 曾经被误判不可用**，实测可用（后端代翻，约 9s）。
- 手动识别接口：`POST /Items/RemoteSearch/Movie` → `POST /Items/RemoteSearch/Apply/{id}`。番号要填「名称」框，不是「MetaTube 电影 Id」框，且 `#txtLookupYear` 之后的 ID 区是高级用法。
- **权限坑**：浏览器登录的是非管理员 `javdb` 账号，导致「识别」「编辑详情」菜单缺失。通过 `POST /Users/{id}/Policy` 整包回写把 `IsAdministrator` 改 true 解决。
- 番号写法坑：`DVMM-211-C` 必须去掉 `-C` 才能命中。
- 公共后端 hf.space 命中率极低：45 个有番号无简介条目中仅 8 个有候选；且 JAV321 响应 title 是 mojibake、`summary` 恒空。

### 4.2 JavDB 路线调研与本地后端

- **代理放在电脑**：插件只把番号发给 Server 地址，手机无需代理。
- 自建 metatube-server v1.4.0：仓库 `metatube-community/metatube-server-releases`（不是无后缀那个），经 `gh-proxy.com` 镜像下载（直连 github 仅 ~20KB/s），部署到 `D:/metatube/`，30 个 provider。
- **JavDB 不能作为简介源**：官方版无 JavDB provider（仅第三方 fork 有）；且 JavDB 详情页本身没有剧情简介，只能补演员/封面/类别/日期。
- **FANZA 是简介最全的源，但只放行日本 IP**：台湾、美国节点均返回地区限制页。
- 换日本节点（Tokyo）后本地后端 FANZA 全面恢复，32 个待补封面的日系番号 **32/32 全命中**。
- 插件 Server 切到 `http://192.168.0.8:8080`；启动脚本 `D:\metatube\START-METATUBE.cmd`（带代理变量），手机→电脑 8080 直连 200 已验证。

### 4.3 封面批量补齐

- 库统计：100 部中中文标题 90、有封面 24 / 缺封面 76；有番号且缺封面 41（32 日系可补 + 9 部国产自制 `91CM/MD_/MDBK/TM/TMW/TPIN` 无解）。
- **`batch_scrape.py` 流程**：拉库 → 筛掉已有 Primary 封面 → 正则提番号（去 `-C/-UC`/中文后缀）→ 跳过国产前缀 → `RemoteSearch` → 优先选带 `ImageUrl` 的候选 → `Apply?ReplaceAllImages=true` → 回读校验。默认 dry-run，需 `--apply`。
- 双击入口（`D:\metatube\`）：`1-预览清单.bat`、`3-先试5部.bat`（`--apply --limit 5`）、`2-执行补全.bat`（全量）。
- 用户先手动补了 5 部，脚本自动跳过已有封面的，待处理从 32 降为 27。
- **乱码坑**：控制台代码页与 Python 输出编码不一致会导致中文变方块。最终方案是 `setup_console()` 按 `GetConsoleOutputCP()` 动态选择编码（936→gbk，65001→utf-8），bat 里配 `chcp 65001`。

---

## 五、本地离线翻译主线（11-29）

### 5.1 服务可用性核查

| 检查项 | 结果 |
|---|---|
| 模型 | `/opt/local-llm/models/qwen2.5-1.5b-instruct-q4_k_m.gguf`（1.0G）存在 |
| 二进制与服务 | llama-server 存在，systemd 单元 `ctx-size 4096`、`disabled + inactive`（按需启停，平时不占内存） |
| 监听 | 容器内 `127.0.0.1:11434`，OpenAI 兼容 `/v1/chat/completions` |
| 翻译实测 | 通用测试句 15s 返回正确中文；简介前 10 字 18s；373 字完整试译 327 字 / 182s |
| 写回接口 | `POST /Items/{id}` 返回 204，原样回写验证内容未改动 |

结论：服务完整可用，具备批量翻译条件。

### 5.2 库内简介实况（与描述有出入）

用户称"每条都有简介"，实际统计：100 部中有简介 51 部（**33 条含日文假名需翻译**、16 条已是中文），**49 条为空**。因此批量脚本只针对 33 条含假名的简介；49 条空简介本地模型无法凭空生成原文，需先刮削补齐。

### 5.3 交付的批量流程

| 文件 | 作用 |
|---|---|
| `batch_overview.py` | 核心脚本（容器内）。只读 Jellyfin 现有 Overview，调本地 llama-server 翻译，写回并回读校验。不联网、不动标题、断点续传（`overview_done.json`）、输出统计报告（`overview_report.json`） |
| `run_overview.sh` | 手机侧封装：定位容器 PID → 同步脚本 → 按需启停模型 → 导出报告到 `/sdcard/overview_report.json` |
| `3-简介清单.bat` | 列清单，不启动模型、不写入 |
| `4-简介试译.bat` | 只取一条简介前 10 字快速测试（约 20s），不写入 |
| `5-简介批量.bat` | 全量写入（已搭好并验证写回接口，**未实际执行**） |

**bat 闪退修复**：原入口用中文 + 多行 `if (...)` 括号块，CMD 在 `chcp 65001` 下解析复合语句会崩。改为纯 ASCII 英文提示 + `goto` 跳转 + CRLF 换行；核验 non-ascii=0、bare-LF=0。

---

## 六、交付物总清单

**工作区根目录**（`C:\Users\Administrator\WorkBuddy\2026-11-28-15-29-19\`）：

- `Jellyfin中文标题简介-操作手册.md` — 中文标题/简介插件方案
- `Jellyfin-封面补齐-操作手册.md` — 封面补齐方案（只要标题+封面）
- `Jellyfin-刮削操作说明.md` — 日本节点打通后的单部/批量刮削说明
- `批量补封面-使用说明.md` — 封面批量脚本用法
- `本地离线翻译-任务总结.md` — 翻译环节专项总结（本文档为全流程版）
- `Jellyfin刮削与翻译-全流程总结.md` — 本文档
- 脚本：`batch_overview.py`、`run_overview.sh`、`check_ov.py`、`verify_write.py`、`3-简介清单.bat`、`4-简介试译.bat`、`5-简介批量.bat`

**D:\metatube\**：

- `START-METATUBE.cmd` — 带代理启动本地后端（必须用它启动）
- `batch_scrape.py` + `1-预览清单.bat` / `3-先试5部.bat` / `2-执行补全.bat`

---

## 七、操作步骤速查

**封面补齐（用户已基本完成）**：双击 `START-METATUBE.cmd`（管理员）保持后端窗口 → 双击 `D:\metatube\1-预览清单.bat` 看清单 → `3-先试5部.bat` 试跑 → `2-执行补全.bat` 全量。

**简介翻译**：双击 `3-简介清单.bat` 看 33 条待翻列表 → `4-简介试译.bat` 做 10 字测试 → 满意后再双击 `5-简介批量.bat` 全量（1~1.5 小时，保持手机连接）。可改 `4-简介试译.bat` 的参数为 `--sample 1` 试译完整一条（仍不写入）。

**结果查看**：运行窗口实时打印统计；`overview_report.json` 自动拉回工作区（仅含番号/字数/耗时/状态，不含原文译文）；Jellyfin 影片页 `Ctrl+F5` 强刷。断点文件 `overview_done.json` 保证中断后重跑跳过已完成。

---

## 八、已知限制与经验教训

- 翻译引擎是 Qwen2.5-1.5B，质量中等，长文本可能漏译；全量写入前建议先试译确认可接受。
- 49 条空简介不在离线翻译范围；本地模型不能凭空生成原文。
- 刮削受源限制：公共后端命中率低，JavDB 无简介，FANZA 需日本 IP；国产自制编号任何站都不收录。
- 沙箱限制：PowerShell/Cmd 启动的常驻进程在调用结束被回收；`schtasks`、WMI、`New-NetFirewallRule` 被安全策略拒绝 → 需要用户双击启动的环节一律做成 bat/cmd。
- 终端显示的乱码要先分辨：CP932 型（如 `銉愩偣`）是服务端数据真坏了；GBK 型（如 `鍏ㄨ８`）只是控制台解码问题，落盘按 UTF-8 读即可证实。
- 按用户要求，助手全程未执行任何全量翻译、未刮削分析敏感内容。

# 第 14 轮修复 3 · Jellyfin 版本适配 / 重试按钮 / 明细日志 / 翻译独立刷新

## 一、问题与定位

用户反馈四点：

1. 刮削结果提示「上传海报失败：HTTP 500」，媒体目录里只有一个打不开的 `folder.jpg`；
2. 第二次扫描后点「重试失败项」没有反应；
3. 底部日志太粗，看不出具体哪里出错；
4. 第一次增量刷新没有标题/简介，要先刮封面才能得到待翻译条目，希望翻译页能单独刷新。

### 1. 图片上传失败的根因（已实测）

- 本机海报其实已下载成功：`%LOCALAPPDATA%\JellyfinToolbox\posters\HUNTC-533-poster.jpg`，
  78,296 字节，文件头 `ffd8ffdb`（正常 JPEG）。
- Jellyfin 12.4.0 里该条目 `ImageTags` 为空，说明主图没挂上。
- 服务端日志 22:58:47 / 23:02:16 两次：
  `POST /Items/2da876d6…/Images/Primary` → `System.FormatException`，
  栈落在 `FromBase64Transform` → `ImageSaver.SaveImageToLocation`。
- Jellyfin 12.4 的 `SetItemImage` 用 `GetFromBase64Stream(Request.Body)` 解码请求体，
  **要求 body 是纯 Base64 文本**；工具箱原来发的是原始 JPEG 二进制。
  服务端先创建/清空媒体目录里的 `folder.jpg`，再解码失败，于是留下 0 字节空文件。

### 2. 重试按钮没反应的根因

- 部分成功（字段写入成功、图片失败且无字段可写）时 `write_back` 返回 `EXISTS_SKIP`，
  界面把这轮判为 `failed`，按钮显示「重试失败项」。
- 旧的重试过滤只看 `write.status not in ("OK","PARTIAL")`，且未覆盖
  「`EXISTS_SKIP` 但 `poster=NETWORK` / reason 含 HTTP 失败」这种半截状态；
  没有可重试行时又直接 `return`，界面上表现为「点了没反应」。

## 二、改动

### 1. 上传自适应 Jellyfin 版本（`core/poster_meta.py`）

- `upload_poster()` 改为 **base64 优先、raw 兜底**：
  - 12.x / 10.9+：body = `base64.b64encode(jpeg)`，Content-Type 仍 `image/jpeg`；
  - 旧版若拒绝 base64，再发原始字节；
  - 成功模式按 `jellyfin_url` 缓存，同一台服务端后续不再试错。
- 不按界面上的「版本号」猜接口：以服务端实际响应为准，兼容魔改版 / 反代后的版本串。
- 失败原因一次写全：Jellyfin 版本、完整接口 URL、每种模式的 HTTP 码与响应片段、
  本地图字节数与绝对路径。`server_version()` 走 `/System/Info/Public`，读不到也不阻断上传。

### 2. 重试按钮与明细日志（`pages/cover.py` / `app_v05.py`）

- 新增 `_needs_retry()` / `CoverPage.retry_rows()`：
  只要 reason 含失败词、或状态是 `PARTIAL/NETWORK/NOT_FOUND/ZERO_BYTES`、
  或 `EXISTS_SKIP` 但 `poster=NETWORK`，都算「未完成」，可精确重跑。
- `failed` 与 `done` 两个状态都支持重试：有未完成项时按钮显示
  「重试未完成项」并直接重跑；没有时给可见提示，不再静默。
- 底部状态行新增「首错：…」，不用点开明细就能看到第一条失败原因。
- 「查看明细」改为多行完整信息：番号 / 状态 / 来源 / 写回字段 / 海报状态 /
  **原因全文（按像素折行）** / 本地图路径与字节数；窗口高度随内容增长。

### 3. 翻译页独立刷新（`app_v05.py` / `pages/translate.py`）

- 翻译页底栏新增「刷新翻译清单」按钮。
- `_start_scan(only="translate")` → `_on_scan(res, only="translate")`：
  只重跑 Jellyfin 扫描并替换 `rows["translate"]`，**不覆盖封面页 `rows["cover"]`**；
  公共页原来的「重新扫描」仍是全量刷新。
- 日志区分「翻译清单刷新」与「增量扫描」，便于回看。

## 三、验收

| 项目 | 结果 |
|---|---|
| `test_jf_compat.py`（12.4 Base64 / 旧版 raw / 缓存 / 错误可读） | 10/10 |
| `test_cover_retry_log.py`（真实点击重试 + 明细窗关闭） | 6/6 |
| `test_translate_refresh.py`（真实点击刷新 + 只动翻译行） | 5/5 |
| `run_all.py` 全量回归 | **226/226** |
| `run_all.py --smoke --exe dist-r19\Jellyfin工具箱-v2.0.1.exe` | **226 + 5/5** |
| app.py 红线（38 行 / 1443 字节 / md5 `57c585…`） | PASS |
| 凭据扫描 | PASS |

产物：`Jellyfin工具箱-v2.0.1.exe`，49,588,492 字节，
sha256 `206d71f6ba0fddbc04930d33301fa27d13021b427cf647a573263c281674df82`。

## 四、用户侧操作

1. 换上新 exe 后，回封面页对 HUNTC-533 点「刮削已勾选」或「重试未完成项」；
   上传成功后 Jellyfin 会用正常 JPEG 覆盖那个坏的 `folder.jpg`，媒体目录里的空文件不用手动删。
2. 如果还看到 HTTP 500，点「查看明细」把完整原因发我——里面已含版本、接口与响应片段。
3. 刮完封面后不用回公共页，直接在翻译页点「刷新翻译清单」即可拿到新的待翻条目。

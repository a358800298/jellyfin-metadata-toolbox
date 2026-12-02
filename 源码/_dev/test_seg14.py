# -*- coding: utf-8 -*-
"""第 13 轮补丁验收 + 第 14 轮改造：自检四项 + 按引擎检测模型

背景 1（第 13 轮补）：自检每项都算了 detail（"127.0.0.1:8080 · 未监听" 这类），
但界面只显示「N 项通过 / N 项未通过」，日志也只记 `后端=off`，用户看不到为什么。
背景 2（第 14 轮）：模型项移出自检 —— 手机模型按需启动、只监听 loopback，
用 LAN IP 探 /api/tags 永远红，把「开始翻译」永久锁死。

  A 组 · 纯函数（原因出口）
   A1  detail_link：没结果 → None（不画链接、不给空入口）
   A2  detail_link：ready → 灰字「明细 →」
   A3  detail_link：partial → 黄字「看原因 →」
   A4  detail_link：unavailable → 红字「看原因 →」
   A5  detail_rows：项数与 items 对齐
   A6  detail_rows：ignored 项压成灰字「当前模式不使用」，不标「阻断」
   A7  detail_rows：block 且未通过 → 状态文案带「阻断」
   A8  detail_rows：detail 折行后每行宽度不超过给定宽度
   A9  detail_hit_rows：随 detail 行数增长（长原因不裁切）

  B 组 · 日志带原因
   B1  未通过项的 detail 写进日志正文
   B2  全部就绪时不出现「原因：」尾巴
   B3  ignored 项（当前模式不用的代理）不进原因列表
   B4  没跑出结果时给「（无结果）」，不抛异常

  C 组 · 界面命中（渲染到图片，不起窗口）
   C1  有结果时自检卡产生 ("common","selftest_detail") 命中
   C2  没结果时不产生该命中
   C3  命中框落在自检卡内、贴右边界、高度覆盖标题行
   C4  ready / unavailable 两态都能画完不抛异常

  D 组 · 接线与红线
   D1  app_v05 点击分发里存在 selftest_detail 分支
   D2  app_v05 的 _on_selftest 改调 selftest_log_text（不再自己拼 "、"）
   D3  app.py 38 行 / 1443 字节 / md5 57c585ec… 未动

用法：<带 tkinter 的 python> _dev/test_seg14.py
"""

import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import theme as T                                   # noqa: E402
from PIL import Image                               # noqa: E402
from pages import common as C                       # noqa: E402

RES = []


def add(name, ok, ev=""):
    RES.append((name, bool(ok), ev))
    print("%-6s %-46s %s  %s" % ("PASS" if ok else "FAIL", name,
                                 "PASS" if ok else "FAIL", ev), flush=True)


def hdr(s):
    print("\n" + "=" * 78 + "\n  " + s + "\n" + "=" * 78, flush=True)


def src_of(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def mk(summary, items, failed=None, ts="14:03"):
    return {"summary": summary, "summary_cn": summary, "failed": failed or [],
            "items": items, "ts": ts}


def it(key, state, detail, block=False, ignored=False, label=None):
    return {"key": key, "label": label or key, "state": state, "detail": detail,
            "block": block, "ignored": ignored}


FAIL_RES = mk("unavailable", [
    it("backend", "off", "127.0.0.1:8080 · 未监听（可点「启动后端」）", True, label="后端"),
    it("phone", "ok", "192.168.0.145:8096 · Jellyfin 在线，adb 可用", label="手机"),
    it("proxy", "off", "127.0.0.1:7897 · 未启动（当前模式不使用）", ignored=True, label="代理"),
    it("deps", "ok", "6 个模块 + 3 个脚本齐全", True, label="依赖"),
], failed=["backend"])

OK_RES = mk("ready", [
    it("backend", "ok", "127.0.0.1:8080 · 已监听", True, label="后端"),
    it("phone", "ok", "192.168.0.145:8096 · Jellyfin 在线，adb 可用", label="手机"),
    it("proxy", "idle", "127.0.0.1:7897 · 未启动（当前模式不使用）", ignored=True, label="代理"),
    it("deps", "ok", "6 个模块 + 3 个脚本齐全", True, label="依赖"),
])

PARTIAL_RES = mk("partial", [
    it("backend", "off", "127.0.0.1:8080 · 未监听", True, label="后端"),
    it("phone", "ok", "Jellyfin 在线", label="手机"),
    it("proxy", "ok", "已监听", label="代理"),
    it("deps", "ok", "齐全", True, label="依赖"),
], failed=["backend"])


class FakeApp(object):
    """只给 CommonPage 用到的那几个字段。"""

    def __init__(self, selftest=None):
        self.state = {
            "page": "common", "engine": "phone",
            "common": {"selfcheck": "fail", "scan": "idle", "backend": "idle"},
            "selftest": selftest or {},
            "rows": {}, "scan": {}, "log": [], "selected": {},
        }
        self.lamp = {"backend": ["off"]}


# ================================================================ A 组
hdr("A 组 · 原因出口的纯函数")

add("A1 没结果时不给入口", C.detail_link(None) is None and C.detail_link({}) is None)

lk = C.detail_link(OK_RES)
add("A2 ready → 灰字「明细 →」", lk == ("明细 →", T.TEXT_FAINT), repr(lk))

lk = C.detail_link(PARTIAL_RES)
add("A3 partial → 黄字「看原因 →」", lk == ("看原因 →", T.COLOR_YELLOW), repr(lk))

lk = C.detail_link(FAIL_RES)
add("A4 unavailable → 红字「看原因 →」", lk == ("看原因 →", T.COLOR_RED), repr(lk))

rows = C.detail_rows(FAIL_RES, 580, T.font(11))
add("A5 行数与 items 对齐（四项）", len(rows) == 4, "rows=%d" % len(rows))

by_name = {r[0]: r for r in rows}
proxy = by_name.get("代理", ("", "", None, []))
add("A6 ignored 项压成灰字、不标阻断",
    proxy[1] == "当前模式不使用" and proxy[2] == T.COLOR_GRAY and "阻断" not in proxy[1],
    repr(proxy[1]))

be = by_name.get("后端", ("", "", None, []))
add("A7 阻断项状态文案带「阻断」", "阻断" in be[1] and be[2] == T.COLOR_RED,
    repr(be[1]))

wrap_ok = True
long_res = mk("unavailable", [it("backend", "off", "很久" * 80, True, label="后端")])
lrows = C.detail_rows(long_res, 300, T.font(11))
for seg in lrows[0][3]:
    if C.G.text_w(seg, T.font(11)) > 300:
        wrap_ok = False
add("A8 detail 折行不超宽", wrap_ok and len(lrows[0][3]) > 1,
    "lines=%d" % len(lrows[0][3]))

h_short = C.detail_hit_rows(mk("unavailable", [it("a", "off", "短", True)]), 580, T.font(11))
h_long = C.detail_hit_rows(long_res, 300, T.font(11))
add("A9 高随 detail 行数增长", h_long > h_short, "%d > %d" % (h_long, h_short))

# ================================================================ B 组
hdr("B 组 · 日志要带原因")

txt = C.selftest_log_text(FAIL_RES)
add("B1 未通过项的 detail 进日志",
    "未监听" in txt and "原因：" in txt and "后端" in txt.split("原因：")[-1], txt[:80])

txt_ok = C.selftest_log_text(OK_RES)
add("B2 全就绪时无「原因：」尾巴", "原因：" not in txt_ok, txt_ok[:60])

add("B3 ignored 项不进原因",
    "未启动（当前模式不使用）" not in txt and "7897" not in txt.split("原因：")[-1]
    if "原因：" in txt else True, "原因段=%r" % (txt.split("原因：")[-1][:50]))

try:
    empty_txt = C.selftest_log_text({})
    ok = "（无结果）" in empty_txt
    ev = empty_txt
except Exception as e:
    ok, ev = False, repr(e)
add("B4 空结果不抛异常且写明", ok, ev)

# ================================================================ C 组
hdr("C 组 · 卡片入口命中（渲染取证）")


def render(app):
    page = C.CommonPage(app)
    img = Image.new("RGBA", (1280, 820), (20, 22, 28, 255))
    rect = (224, 88, 1256, 776)
    page.paint_base(img, rect)
    page.paint_dynamic(img, rect, None)
    return page, img


page_f, _img_f = render(FakeApp(FAIL_RES))
keys = [k for _b, k in page_f.hits]
add("C1 有结果时出现明细入口", ("common", "selftest_detail") in keys, repr(keys))

page_n, _img_n = render(FakeApp(None))
keys_n = [k for _b, k in page_n.hits]
add("C2 没结果时没有入口", ("common", "selftest_detail") not in keys_n, repr(keys_n))

box = None
for b, k in page_f.hits:
    if k == ("common", "selftest_detail"):
        box = b
# 卡片矩形：rect.y0 + head(52) 起，宽 (1256-224-32)//3
cx0, cy0 = 224, 88 + 52
cx1 = cx0 + (1256 - 224 - 32) // 3
add("C3 命中框贴卡片右上、在卡内",
    box is not None and box[0] > cx0 + 150 and box[2] <= cx1 and
    box[1] >= cy0 + 10 and box[3] <= cy0 + 70,
    "%r | 卡片 x %d..%d y %d..%d" % (box, cx0, cx1, cy0, cy0 + 200))


def render_ok(res):
    try:
        render(FakeApp(res))
        return True, ""
    except Exception as e:
        return False, repr(e)


c4a, e4a = render_ok(OK_RES)
c4b, e4b = render_ok(PARTIAL_RES)
add("C4 两态都能画完不抛异常", c4a and c4b, "%s / %s" % (e4a, e4b))

# ================================================================ D 组
hdr("D 组 · 接线与红线")

app_src = src_of("app_v05.py")
add("D1 点击分发有 selftest_detail 分支",
    '("common", "selftest_detail")' in app_src and "open_selftest_detail" in app_src)

add("D2 _on_selftest 改调 selftest_log_text",
    "selftest_log_text(res)" in app_src and
    'detail = "、".join' not in app_src)

app_py = os.path.join(ROOT, "app.py")
raw = open(app_py, "rb").read()
lines = raw.decode("utf-8").count("\n") + (0 if raw.endswith(b"\n") else 1)
md5 = hashlib.md5(raw).hexdigest()
add("D3 app.py 红线未动",
    len(raw) == 1443 and lines == 38 and md5 == "57c585ec47c67eb940fd262cc27d2a3c",
    "%d 字节 / %d 行 / %s" % (len(raw), lines, md5[:8]))


# ================================================================ E 组
hdr("E 组 · 第 14 轮：自检四项 + 按引擎检测")

import tempfile                                            # noqa: E402
import core.selftest as ST                                 # noqa: E402
import core.model_check as MC                              # noqa: E402
import paths as PATHS                                      # noqa: E402

keys_now = [k for k, _n, _b in ST.ITEMS]
add("E1 自检只剩四项且无「模型」", keys_now == ["backend", "phone", "proxy", "deps"],
    repr(keys_now))

deps_off = [it("dep", "off", "缺少：x", True, label="依赖")]
add("E2 deps 缺 → 不可用", ST.summarize(deps_off) == ST.SUM_UNAVAILABLE)
be_off = [it("backend", "off", "未监听", True, label="后端"),
          it("deps", "ok", "齐全", True, label="依赖")]
add("E3 后端不通、依赖齐全 → 部分就绪（不再判死）",
    ST.summarize(be_off) == ST.SUM_PARTIAL)

ok_items = [it("backend", "ok", "已监听", True, label="后端"),
            it("deps", "ok", "齐全", True, label="依赖")]
add("E4 依赖齐全即可开始（不再看模型项）",
    ST.can_start(ST.SUM_READY, ok_items) is True and
    ST.can_start(ST.SUM_PARTIAL, be_off + [it("backend", "ok", "x", True)]) is True)

# E5 依赖检查要与 translate.script_path 同口径（打包态：脚本只在 scripts/ 下）
tmp_root = tempfile.mkdtemp(prefix="jf-deps-")
os.makedirs(os.path.join(tmp_root, "scripts"), exist_ok=True)
for f in ST.REQUIRED_SCRIPTS:
    with open(os.path.join(tmp_root, "scripts", f), "w", encoding="utf-8") as fh:
        fh.write("# stub")
_orig_rp = PATHS.resource_path
try:
    PATHS.resource_path = lambda rel: __import__("pathlib").Path(tmp_root) / rel
    found_in_scripts = ST._script_exists("batch_overview.py")
finally:
    PATHS.resource_path = _orig_rp
st_src = src_of("core/selftest.py")
add("E5 依赖按 scripts/ 找脚本（与 translate 同一条规则）",
    found_in_scripts and 'resource_path("scripts")' in st_src,
    "scripts/ 命中=%s | 规则同源=%s"
    % (found_in_scripts, 'resource_path("scripts")' in st_src))

# E6 手机：五种状态的判定（不碰真机，桩 _run_helper）
_orig_run = MC._run_helper
_orig_conn = MC.adb.connect
try:
    MC.adb.connect = lambda cfg, timeout=None: True
    MC._run_helper = lambda *a, **k: ({"STATE": "no_container"}, "", "")
    r_noc = MC.check_phone({})
    MC._run_helper = lambda *a, **k: ({"PID": "1", "PYTHON": "ok", "MODEL": "missing",
                                       "UNIT": "ok", "ACTIVE": "inactive", "HEALTH": "000"}, "", "")
    r_nomodel = MC.check_phone({})
    MC._run_helper = lambda *a, **k: ({"PID": "1", "PYTHON": "ok", "MODEL": "ok",
                                       "UNIT": "ok", "ACTIVE": "inactive", "HEALTH": "000"}, "", "")
    r_idle = MC.check_phone({})
    MC._run_helper = lambda *a, **k: ({"PID": "1", "PYTHON": "ok", "MODEL": "ok",
                                       "UNIT": "ok", "ACTIVE": "active", "HEALTH": "200"}, "", "")
    r_live = MC.check_phone({})
    MC._run_helper = lambda *a, **k: ({"PID": "1", "PYTHON": "ok", "MODEL": "ok",
                                       "UNIT": "ok", "ACTIVE": "active", "HEALTH": "502"}, "", "")
    r_bad = MC.check_phone({})
finally:
    MC._run_helper = _orig_run
    MC.adb.connect = _orig_conn
add("E6 手机五态：无容器/缺模型 → 不可开工；未运行 → 可开工；200 绿；502 红",
    (not r_noc["ok"]) and r_noc["action"] == MC.ACT_NONE and
    (not r_nomodel["ok"]) and r_nomodel["action"] == MC.ACT_DEPLOY_PHONE and
    r_idle["ok"] and r_idle["state"] == "warn" and
    r_live["ok"] and r_live["state"] == "ok" and
    (not r_bad["ok"]) and r_bad["action"] == MC.ACT_START_PHONE,
    "%s/%s/%s/%s/%s" % (r_noc["state"], r_nomodel["state"], r_idle["state"],
                        r_live["state"], r_bad["state"]))

# E7 PC：有模型 / 没模型 / 连不上（装没装 Ollama 决定装还是启）
_orig_om = MC._ollama_models
_orig_exe = MC.installer_ollama_exe if hasattr(MC, "installer_ollama_exe") else None
try:
    MC._ollama_models = lambda url: ("ok", 3, "")
    p_ok = MC.check_pc({})
    MC._ollama_models = lambda url: ("empty", 0, "")
    p_empty = MC.check_pc({})
    MC._ollama_models = lambda url: ("down", 0, "URLError")
    import core.installer as INS
    _oe = INS.ollama_exe
    INS.ollama_exe = lambda: ""
    p_none = MC.check_pc({})
    INS.ollama_exe = lambda: r"C://x//ollama.exe"
    p_noexe = MC.check_pc({})
finally:
    MC._ollama_models = _orig_om
    INS.ollama_exe = _oe
add("E7 PC 四态：有模型绿 / 空模型装模型 / 没装安装 / 装了没起→启动",
    p_ok["ok"] and p_empty["action"] == MC.ACT_INSTALL_PC and
    p_none["action"] == MC.ACT_INSTALL_PC and p_noexe["action"] == MC.ACT_START_PC,
    "%s/%s/%s/%s" % (p_ok["state"], p_empty["state"], p_none["state"], p_noexe["state"]))

# E8 修复动作分发
_orig_sp = MC.start_phone
try:
    MC.start_phone = lambda cfg, on_log=None: (True, "已启动")
    ok_fix, msg_fix = MC.fix({}, {"action": MC.ACT_START_PHONE})
finally:
    MC.start_phone = _orig_sp
add("E8 fix() 能按动作分发到 start_phone", ok_fix and msg_fix == "已启动", msg_fix)

ef_src = src_of("widgets/engine_fix.py")
add("E9 批二：安装/部署动作都有真入口（不再有 NOT_YET 拦截）",
    "NOT_YET" not in ef_src and
    "if action:" in ef_src and
    "install_pc" in ef_src and "deploy_phone" in ef_src)

app_src2 = src_of("app_v05.py")
add("E10 开机顺序：向导门 → 后端先行再自检",
    "def _boot_sequence" in app_src2 and
    "self.after(300, self._startup_gate)" in app_src2 and
    "def _startup_gate" in app_src2 and
    "self._boot_sequence()" in app_src2.split("def _startup_gate")[1][:900] and
    "self.after(600, self._start_selftest)" not in app_src2 and
    "_start_selftest()" in app_src2.split("def _boot_sequence")[1][:1600])
add("E11 探测器不再轮询模型灯",
    '"model", self._check_model' not in src_of("core/probe.py"))

mc_src = src_of("core/model_check.py")
add("E12 手机检测不探 LAN IP 的 11434，走容器内 /health",
    "derive_phone_model_url" not in mc_src and "/health" in mc_src and
    "no_container" in mc_src)

# ================================================================ F 组 · 批二
hdr("F 组 · 批二：PC 一键安装 + 手机部署向导")

import core.installer as INS2
import core.model_check as MC2

# F1 install_and_pull：本地包校验通过 → 跳过下载；缺包 → 下载；顺序正确
_orig = {}
for k in ("status", "locate_installer", "verify_file", "download",
          "install_pc", "start_serve", "pull_model", "backfill_settings",
          "clear_port_forward"):
    mod = INS2.downloader if k in ("status", "download") else (
        INS2.checksum if k == "verify_file" else INS2)
    _orig[k] = (mod, getattr(mod, k))
try:
    calls = []
    INS2.downloader.status = lambda: {"ok": True, "entry": {
        "url": "https://x/OllamaSetup.exe", "sha256": "a" * 64, "size": 100}}
    INS2.locate_installer = lambda: ("C:/tmp/local.exe", [])
    INS2.checksum.verify_file = lambda *a: {"ok": True, "reason": "ok"}
    INS2.downloader.download = lambda *a, **k: (calls.append("download"), "x")[1]
    INS2.install_pc = lambda *a, **k: (calls.append("install"), (True, "ok"))[1]
    INS2.start_serve = lambda **k: (calls.append("serve"), True)[1]
    INS2.pull_model = lambda **k: (calls.append("pull"), (True, "ok"))[1]
    INS2.backfill_settings = lambda *a: (calls.append("backfill"), True)[1]
    INS2.clear_port_forward = lambda **k: (calls.append("clear"), (True, ""))[1]
    f_ok, f_msg = INS2.install_and_pull()
    local_calls = list(calls)
    calls.clear()
    INS2.locate_installer = lambda: (None, [])
    f_ok2, _ = INS2.install_and_pull()
    dl_calls = list(calls)
finally:
    for k, (mod, fn) in _orig.items():
        setattr(mod, k, fn)
add("F1 PC 一键安装：本地包跳过下载 / 缺包走下载，顺序 装→起→拉→回填",
    f_ok and f_ok2 and local_calls == ["clear", "install", "serve", "pull", "backfill"]
    and dl_calls[0] == "clear" and "download" in dl_calls,
    "本地:%s 下载:%s" % (",".join(local_calls), ",".join(dl_calls)))

# F2 install_pc 失败即停，不拉模型
_orig2 = {k: getattr(INS2, k) for k in ("clear_port_forward", "install_pc", "pull_model")}
try:
    ins_calls = []
    INS2.clear_port_forward = lambda **k: (True, "")
    INS2.install_pc = lambda *a, **k: (ins_calls.append("install"), (False, "装失败"))[1]
    INS2.pull_model = lambda **k: (ins_calls.append("pull"), (True, "ok"))[1]
    f2_ok, f2_msg = INS2.install_and_pull()
finally:
    for k, fn in _orig2.items():
        setattr(INS2, k, fn)
add("F2 安装失败即停，不拉模型、不回填", (not f2_ok) and ins_calls == ["install"],
    "%s / %s" % (f2_ok, ",".join(ins_calls)))

# F3 model_pulled 用 /api/tags 且按 tag 前缀匹配
_orig3 = INS2.http_json
try:
    INS2.http_json = lambda url, timeout=6: {"models": [{"name": "qwen2.5:1.5b"}]}
    m_yes = INS2.model_pulled()
    INS2.http_json = lambda url, timeout=6: {"models": [{"name": "llama3:8b"}]}
    m_no = INS2.model_pulled()
finally:
    INS2.http_json = _orig3
add("F3 model_pulled 按 tag 前缀匹配 /api/tags", m_yes and not m_no)

# F4 clear_port_forward：有转发则移除、无则静默不抛
from core import adb as _ADB
_orig4 = _ADB.run
try:
    cf_cmds = []
    def cf_run(cfg, args, timeout=None):
        cf_cmds.append(list(args))
        if args[:2] == ["forward", "--list"]:
            return 0, "192.168.0.145:5555 tcp:11434 tcp:11434\n", ""
        return 0, "", ""
    _ADB.run = cf_run
    cf_ok, cf_detail = INS2.clear_port_forward(cfg={"adb_path": "adb"})
    cf_shape = (isinstance(cf_ok, bool) and isinstance(cf_detail, str) and cf_ok
                and any("--remove" in c for c in cf_cmds))
finally:
    _ADB.run = _orig4
add("F4 clear_port_forward 有转发则移除、返回 (bool, str)", cf_shape)

# F5 MC.fix 两个新动作分发到真入口
_orig5 = (INS2.install_and_pull, MC2.deploy_phone)
try:
    disp = []
    INS2.install_and_pull = lambda **k: (disp.append("pc"), (True, "pc ok"))[1]
    MC2.deploy_phone = lambda cfg, on_log=None: (disp.append("phone"), (True, "phone ok"))[1]
    r_pc = MC2.fix({}, {"action": MC2.ACT_INSTALL_PC})
    r_ph = MC2.fix({}, {"action": MC2.ACT_DEPLOY_PHONE})
finally:
    INS2.install_and_pull, MC2.deploy_phone = _orig5
add("F5 fix() 分发 install_pc→安装器 / deploy_phone→手机部署",
    disp == ["pc", "phone"] and r_pc[0] and r_ph[0], ",".join(disp))

# F6 deploy_phone：组件齐自动启动；缺组件给缺项
_orig6 = (MC2.check_phone, MC2.start_phone, MC2.adb.connect)
try:
    MC2.adb.connect = lambda *a, **k: True
    MC2.check_phone = lambda cfg: {"ok": True, "detail": "可开工", "action": ""}
    MC2.start_phone = lambda cfg, on_log=None: (True, "已启动")
    d_ok, d_msg = MC2.deploy_phone({})
    MC2.check_phone = lambda cfg: {"ok": False, "detail": "缺模型",
                                    "action": MC2.ACT_DEPLOY_PHONE, "missing": ["模型文件"]}
    d2_ok, d2_msg = MC2.deploy_phone({})
finally:
    MC2.check_phone, MC2.start_phone, MC2.adb.connect = _orig6
add("F6 手机部署：组件齐则启动 / 缺组件报缺项",
    d_ok and (not d2_ok) and "模型文件" in d2_msg, d_msg + " | " + d2_msg)

# F7 向导与接线：5 步、不写 Jellyfin、app 分发到向导、成功后重新检测
wz_src = src_of("widgets/phone_deploy_wizard.py")
app_src3 = src_of("app_v05.py")
add("F7 手机向导存在 + 5 步 + app 分发 + 成功后重新检测续跑",
    "class PhoneDeployWizard" in wz_src and "STEPS =" in wz_src and
    "PhoneDeployWizard" in app_src3 and
    "action == MC.ACT_DEPLOY_PHONE" in app_src3 and
    "_after_phone_deploy" in app_src3 and
    "self._engine_gate(mode, cont)" in app_src3)

# F8 PC 端口冲突处理：安装与启动都要清 adb forward
add("F8 切 PC 前清历史 adb forward（安装 + 启动两处）",
    "clear_port_forward" in src_of("core/installer.py") and
    "clear_port_forward" in src_of("core/model_check.py") and
    "installer.clear_port_forward" in src_of("core/model_check.py"))

# ================================================================ G 组 · 批三：首次向导 / 可编辑设置 / 引擎引导
import os as _osG
import importlib as _ilG

# 用真实模块测 needs_setup 的三条分支（不弹窗、不写盘）
_sw = _ilG.import_module("widgets.setup_wizard")
_eg = _ilG.import_module("widgets.engine_guide")

add("G1 needs_setup 三态：空配置弹 / 有 token 不弹 / setup_done 不弹",
    _sw.needs_setup({}) is True and
    _sw.needs_setup({"jellyfin_token": "abc"}) is False and
    _sw.needs_setup({"setup_done": True}) is False)

_old_skip = _osG.environ.get(_sw.SKIP_ENV)
try:
    _osG.environ[_sw.SKIP_ENV] = "1"
    g1_skip = _sw.needs_setup({})
finally:
    if _old_skip is None:
        _osG.environ.pop(_sw.SKIP_ENV, None)
    else:
        _osG.environ[_sw.SKIP_ENV] = _old_skip
add("G2 环境变量可跳过首次向导（冒烟/截图不被挡）", g1_skip is False)

add("G3 首次向导 6 字段，Jellyfin 地址与 Token 必填",
    len(_sw.FIELDS) == 6 and
    [f[0] for f in _sw.FIELDS if f[3]] == ["jellyfin_url", "jellyfin_token"])

add("G4 Token 字段遮蔽显示（secret=True）",
    any(k == "jellyfin_token" and s for k, _l, _p, _r, s in _sw.FIELDS))

sw_src = src_of("widgets/setup_wizard.py")
add("G5 向导带「如何获取」提示 + 测试连接 + 写回 setup_done",
    "Jellyfin 控制台" in sw_src and "API 密钥" in sw_src and
    "def _test" in sw_src and "/System/Info" in sw_src and
    '"setup_done"' in sw_src and "save_settings" in sw_src)

appG = src_of("app_v05.py")
add("G6 首次向导在后端/自检之前，且设置面板可编辑复用同一表单",
    "_startup_gate" in appG and "self.after(300, self._startup_gate)" in appG and
    "_after_first_setup" in appG and "_boot_sequence()" in appG and
    "class SettingsPanel(SetupWizard)" in appG and "_after_settings" in appG and
    "静态面板" not in appG)

# 引擎引导：两条路 + 无「选择文件夹」 + 三引擎指引齐全
eg_src = src_of("widgets/engine_guide.py")
add("G7 引擎引导两条路（一键部署/自行部署）+ 三引擎指引齐全",
    "class EngineGuide" in eg_src and
    '"one", "一键部署"' in eg_src and '"self", "自行部署"' in eg_src and
    all(k in _eg.SELF_GUIDE for k in ("phone", "pc", "nas")))

add("G8 自行部署给准确指引（下载链接/命令/模型名/位置），无「选择文件夹」",
    "huggingface.co" in eg_src and "ollama.com/download" in eg_src and
    "ollama pull qwen2.5:1.5b" in eg_src and "docker exec" in eg_src and
    "/opt/local-llm/models" in eg_src and ".ollama\\\\models" in eg_src and
    "选择文件夹" in eg_src and  # 仅出现在「不需要也不提供」的否定说明里
    "不需要也不提供「选择文件夹」" in eg_src)

add("G9 引擎引导接一键部署：手机走向导、PC/NAS 走部署器",
    "def _choose_engine" in appG and "_choose_engine(key[1])" in appG and
    "_open_phone_wizard_for_engine" in appG and "self.open_deploy()" in appG)

add("G10 引擎地址可编辑并写回配置（手机 adb / NAS ollama_url）",
    "ADDR_KEY" in eg_src and '"phone": "phone_adb"' in eg_src and
    '"nas": "ollama_url"' in eg_src and
    "probe.save_settings({self.addr_key" in eg_src)

# G11..G13：弹窗 on_action 命名冲突（跳过/一键部署/修复窗无法关闭）
ef_src2 = src_of("widgets/engine_fix.py")
eg_src2 = src_of("widgets/engine_guide.py")
add("G11 弹窗不再用 self.on_action 覆盖 GlassModal 方法",
    "self.on_action =" not in eg_src2 and "self.on_action =" not in ef_src2 and
    "self._cb_action = on_action" in eg_src2 and
    "self._cb_action = on_action" in ef_src2)
add("G12 引擎引导 skip/one 分支先 close 再回调",
    eg_src2.count("self.close()") >= 3 and
    eg_src2.count("self._cb_action(") >= 3 and
    'key == "skip"' in eg_src2 and 'key == "one"' in eg_src2)
add("G13 修复窗 fix 分支 close 后用新回调名",
    'key == "fix"' in ef_src2 and
    "self.close()" in ef_src2 and "self._cb_action(self.res)" in ef_src2)

# G14..G16：扫描清单关闭 + 新增条目映射（空简介可补封面但不进翻译）
app_src4 = src_of("app_v05.py")
scan_src = src_of("core/scanner.py")
add("G14 扫描清单弹窗传 on_action 且有 close 分支",
    "class ListModal(G.GlassModal)" in app_src4 and
    "on_action=self._act" in app_src4.split("class ListModal")[1][:400] and
    'key == "close"' in app_src4.split("class ListModal")[1][:600])
add("G15 scanner 产出独立 cover_rows（缺主图+可解析番号）",
    '"cover_rows": []' in scan_src and 'res["cover_rows"] = cover_rows' in scan_src and
    'flags["cover"]' in scan_src and "TR.guess_number" in scan_src)
add("G16 封面页行表用 cover_rows、翻译页仍用 rows（空简介不进待翻）",
    'res.get("cover_rows")' in app_src4 and
    'self.state["rows"]["cover"] = cover_rows' in app_src4 and
    'self.state["rows"]["translate"] = rows' in app_src4)

# ================================================================ 汇总
bad = [n for n, ok, _e in RES if not ok]
print("\n" + "-" * 78)
print("合计：%d / %d" % (len(RES) - len(bad), len(RES)))
if bad:
    print("FAIL：" + "、".join(bad))
print("-" * 78)
sys.exit(0 if not bad else 1)

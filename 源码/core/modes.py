# -*- coding: utf-8 -*-
"""
部署形态解耦（第 8 轮 · 段 6/10）
=================================
四值定义（照抄段 6 的表，逐字落位）：

| translate_mode | 模型服务在哪 | 脚本在哪     | ollama_url          | 断点文件 |
|----------------|--------------|--------------|---------------------|----------|
| offline-phone  | 手机容器     | 手机容器内   | 192.168.0.145:11434 | 手机 /opt/local-llm/overview_done.json |
| offline-pc     | 本机 Ollama  | PC           | 127.0.0.1:11434     | PC data\\overview_done.json |
| offline-nas    | NAS Ollama   | PC（调远端） | http://<NAS_IP>:11434 | PC data\\overview_done.json（与 pc 共用） |
| google         | Google 服务器| PC           | 不适用              | PC data\\overview_done_google.json |

三条硬规则（本模块负责保证，其它模块不许绕过）：
 1. 脚本跟 PC 走：只有 offline-phone 的脚本进容器，其余三种都在 PC 执行
    → offline-pc 与 offline-nas 共用断点，切换不重翻。
 2. 谷歌断点永远独立：引擎不同、译文不同，不合并。
 3. 部署器只在 offline-pc / offline-nas 显示，手机与谷歌模式隐藏。

另有第 6 段开工前置：provider → mode 一次性迁移（见 migrate_on_start）。
"""

import json
import os

try:
    from core import probe
    from paths import USER_SETTINGS
except ImportError:  # 源码直接跑 core/modes.py 时的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import probe
    from paths import USER_SETTINGS

MODE_PHONE = probe.MODE_PHONE
MODE_PC = probe.MODE_PC
MODE_NAS = probe.MODE_NAS
MODE_GOOGLE = probe.MODE_GOOGLE
MODES = probe.MODES

# 手机容器内的断点（段 6 表第一行 + 段 7 导入源）
PHONE_DONE_REMOTE = "/opt/local-llm/overview_done.json"
PHONE_REPORT_REMOTE = "/opt/local-llm/overview_report.json"

# 断点归属：互斥单位是「引擎类别」不是「模式」
CKPT_PHONE = "phone"              # 手机端 1 个
CKPT_PC_OFFLINE = "pc-offline"    # PC 侧离线 1 个：offline-pc 与 offline-nas 共用
CKPT_PC_GOOGLE = "pc-google"      # PC 侧谷歌 1 个：永远独立

# 四值表（唯一事实来源，别处不许再写一份）
MODE_INFO = {
    MODE_PHONE: {
        "engine": "phone",
        "label": "手机离线",
        "model_host": "手机容器",
        "script_side": "container",       # 脚本进容器
        "ckpt": CKPT_PHONE,
        "deploy": False,
    },
    MODE_PC: {
        "engine": "pc",
        "label": "PC 离线",
        "model_host": "本机 Ollama",
        "script_side": "pc",
        "ckpt": CKPT_PC_OFFLINE,
        "deploy": True,
    },
    MODE_NAS: {
        "engine": "nas",
        "label": "NAS 离线",
        "model_host": "NAS Ollama",
        "script_side": "pc",              # 脚本在 PC，只是 OLLAMA_URL 指向 NAS
        "ckpt": CKPT_PC_OFFLINE,
        "deploy": True,
    },
    MODE_GOOGLE: {
        "engine": "google",
        "label": "谷歌机翻",
        "model_host": "Google 服务器",
        "script_side": "pc",
        "ckpt": CKPT_PC_GOOGLE,
        "deploy": False,
    },
}

# 旧字段映射（v0.4 只有 translate_provider）
LEGACY_PROVIDER_MAP = {"google": MODE_GOOGLE, "offline": MODE_PHONE}


# ---------------------------------------------------------------- 硬规则

def script_side(mode):
    """硬规则 1：返回 "container" 或 "pc"。只有手机模式进容器。"""
    return MODE_INFO.get(mode, MODE_INFO[MODE_PHONE])["script_side"]


def runs_in_container(mode):
    return script_side(mode) == "container"


def ckpt_kind(mode):
    """硬规则 1/2：断点归属类别。pc 与 nas 返回同一个值 —— 这就是「不重翻」的依据。"""
    return MODE_INFO.get(mode, MODE_INFO[MODE_PHONE])["ckpt"]


def deploy_visible(mode):
    """硬规则 3：部署器只在 offline-pc / offline-nas 显示。"""
    return bool(MODE_INFO.get(mode, MODE_INFO[MODE_PHONE])["deploy"])


def label(mode):
    return MODE_INFO.get(mode, MODE_INFO[MODE_PHONE])["label"]


def from_engine(engine_key):
    """界面用 phone/pc/nas/google 简写，转成 translate_mode 四值。"""
    return probe.ENGINE_TO_MODE.get(engine_key, MODE_PHONE)


def to_engine(mode):
    return probe.MODE_TO_ENGINE.get(mode, "phone")


def model_url(cfg, mode):
    """四值表的 ollama_url 列；google 返回 None（不适用）。"""
    return probe.model_url(cfg, mode)


def checkpoint_label(mode):
    """给界面显示用的一行说明。"""
    kind = ckpt_kind(mode)
    if kind == CKPT_PHONE:
        return "手机 %s" % PHONE_DONE_REMOTE
    if kind == CKPT_PC_GOOGLE:
        return r"PC data\overview_done_google.json"
    return r"PC data\overview_done.json（pc / nas 共用）"


# ---------------------------------------------------------------- 段 6 前置迁移

def _read_raw():
    """直接读磁盘原文，**不能**用 probe.load_settings()——它会补齐默认值，
    补完之后就分不清「用户真选过 translate_mode」和「默认填进来的」。"""
    try:
        if USER_SETTINGS.exists():
            with open(str(USER_SETTINGS), encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def landing_mode(stored):
    """启动落地值（第 8 轮收尾决议 · 谷歌第三方案）。

    配置里的 translate_mode=google **原样保留、绝不改写**（尊重 v0.4 用户的选择，
    不丢弃）；但每次启动一律先落 offline-phone —— 不自动进 google、不弹外发确认。
    外发确认只在用户手点「切到谷歌」时由界面触发（段 9：确认才切、写盘、
    本会话不再弹；取消回退）。
    """
    return MODE_PHONE if stored == MODE_GOOGLE else stored


def migrate_on_start():
    """段 6 开工前置：provider → mode 一次性迁移。

    规则（照段 6 前置 + 第 8 轮收尾决议）：
      · 以 translate_mode 为准 —— 它在且是四值之一，直接返回，不动文件；
      · 只有旧 provider 字段时，provider=google → mode=google、
        provider=offline → mode=offline-phone，并回写；
      · 两个字段都没有 / provider 值不认识 → 用默认 offline-phone。

    返回 (mode, changed, note)：**mode 是启动落地值**，不是磁盘存量值。
    存量是 google 时，磁盘保留 google，落地值给 offline-phone。
    changed=True 表示本次回写过磁盘。
    绝不抛异常：配置读不动就按默认跑，界面上还能手动改。
    """
    raw = _read_raw()
    mode = str(raw.get("translate_mode") or "").strip()

    if mode in MODES:
        if mode == MODE_GOOGLE:
            return MODE_PHONE, False, ("translate_mode 已存在（google），配置保留；"
                                       "启动落 offline-phone，不自动外发")
        return mode, False, "translate_mode 已存在（%s），不迁移" % mode

    provider = str(raw.get("translate_provider") or "").strip().lower()
    if mode and mode not in MODES:
        # 有字段但值不认识（例如历史的 "offline"/"local"），按引擎类别兜底
        mapped = MODE_GOOGLE if "google" in mode else MODE_PHONE
        ok = probe.save_settings({"translate_mode": mapped})
        note = "translate_mode=%r 不在四值内，按 %s 修正" % (mode, mapped)
        if landing_mode(mapped) != mapped:
            note += "；启动落 %s" % landing_mode(mapped)
        return landing_mode(mapped), ok, note

    if provider in LEGACY_PROVIDER_MAP:
        mapped = LEGACY_PROVIDER_MAP[provider]
        ok = probe.save_settings({"translate_mode": mapped})
        note = "旧字段 translate_provider=%r → translate_mode=%s" % (provider, mapped)
        if landing_mode(mapped) != mapped:
            # 谷歌：配置保留 google，落地 offline-phone（收尾决议第 2 条）
            note += "（配置保留），启动落 %s" % landing_mode(mapped)
        probe._log("[modes] " + note + ("（已回写）" if ok else "（回写失败）"))
        return landing_mode(mapped), ok, note

    # 两个字段都没有：写一次默认值，让下次启动有明确依据
    ok = probe.save_settings({"translate_mode": MODE_PHONE})
    return MODE_PHONE, ok, "无 translate_mode / translate_provider，落默认 offline-phone"


def current_mode():
    """界面启动时用：迁移 + 返回最终**落地**的 mode（google 存量会落成 offline-phone）。"""
    mode, _changed, _note = migrate_on_start()
    return mode


# ---------------------------------------------------------------- 自测入口

if __name__ == "__main__":
    try:
        import sys
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    print("原始配置：", json.dumps(_read_raw(), ensure_ascii=False))
    mode, changed, note = migrate_on_start()
    print("迁移结果：mode=%s changed=%s" % (mode, changed))
    print("说明    ：%s" % note)
    print("迁移后配置：", json.dumps(_read_raw(), ensure_ascii=False))
    print("-" * 60)
    for m in MODES:
        print("%-14s ckpt=%-11s script=%-10s deploy=%-5s label=%s"
              % (m, ckpt_kind(m), script_side(m), deploy_visible(m), label(m)))
    print("-" * 60)
    print("pc 与 nas 同断点：", ckpt_kind(MODE_PC) == ckpt_kind(MODE_NAS))
    print("谷歌断点独立    ：", ckpt_kind(MODE_GOOGLE) not in
          (ckpt_kind(MODE_PC), ckpt_kind(MODE_PHONE)))

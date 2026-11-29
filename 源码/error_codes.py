#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Jellyfin 工具箱 - 错误码字典与解释

用法：
    from error_codes import lookup, explain, ERROR_CODES
    title, hint = lookup(9009)          # 进程退出码 / 字符串键
    print(explain("proxy"))             # "FANZA 地区限制 -> Clash 切日本 Tokyo 节点，重开后端"

说明：
    - 键既支持整数退出码（含负数/无符号），也支持字符串语义键。
    - Windows 崩溃码在不同来源可能表现为有符号（-1073741511）或无符号
      （3221225785）形式，lookup() 会做等价归一化，避免查不到。
    - 字典本身与任务书保持一致，不擅自增删条目。
"""

# ---------------- 错误码字典（任务书原文） ----------------
ERROR_CODES = {
    0: ("成功", ""),
    1: ("通用失败", "看 stderr 最后一行；确认后端已启动且日本节点生效"),
    2: ("参数错误/端口占用", "netstat -ano | findstr 8080"),
    5: ("拒绝访问", "右键以管理员身份运行"),
    9009: ("找不到命令", "PATH 缺 python/adb"),
    409: ("server.media.offline", "JVEDIO_MEDIA_ROOTS 须为真实挂载点 /mnt/media 或 /mnt/usbdl"),
    -1073741511: ("0xC0000139 DLL缺失", "安装 VC++ 运行库"),
    1060: ("服务已存在", "sc delete 服务名 后重试"),
    3221225477: ("0xC0000005", "adb daemon 被回收，connect 与请求须在同一调用内"),
    "proxy": ("FANZA 地区限制", "Clash 切日本 Tokyo 节点，重开后端"),
    "llama_timeout": ("模型超时", "容器内 systemctl start llama-server"),
    "empty_overview": ("空简介跳过", "49 条空简介需先刮削，属预期"),
}
# ---------------------------------------------------------

# Windows 32 位退出码的有符号 / 无符号等价映射。
# 任务书中给出 -1073741511 (=0xC0000139) 与 3221225477 (=0xC0000005)，
# 这里补上它们各自的另一种表示，供 lookup() 归一化使用。
_UINT32 = 1 << 32
_CROSS_MAP = {}
for _k in list(ERROR_CODES.keys()):
    if isinstance(_k, int) and _k < 0:
        _CROSS_MAP[_k + _UINT32] = _k
    elif isinstance(_k, int) and _k >= _UINT32 // 2:
        _CROSS_MAP[_k - _UINT32] = _k


def _normalize_keys(code):
    """返回一个查找候选键序列：原值 -> 等价符号形式。"""
    keys = [code]
    if isinstance(code, int):
        if code < 0 and (code + _UINT32) != code:
            keys.append(code + _UINT32)
        elif code >= _UINT32 // 2 and (code - _UINT32) != code:
            keys.append(code - _UINT32)
    elif isinstance(code, str):
        # 允许 "9009" 这类字符串形式的整数码
        try:
            n = int(code.strip())
            keys.append(n)
            if n < 0:
                keys.append(n + _UINT32)
            elif n >= _UINT32 // 2:
                keys.append(n - _UINT32)
        except (ValueError, TypeError):
            pass
    return keys


def lookup(code, default=None):
    """查错误码，返回 (标题, 建议)。

    未找到时返回 default；default 为 None 时返回通用失败条目。
    """
    for k in _normalize_keys(code):
        if k in ERROR_CODES:
            return ERROR_CODES[k]
    return default if default is not None else ERROR_CODES[1]


def explain(code, default=None):
    """把错误码格式化成一行可读文本：'标题 -> 建议'。"""
    title, hint = lookup(code, default)
    if hint:
        return "%s -> %s" % (title, hint)
    return title


def from_returncode(returncode, stderr_last_line=""):
    """从子进程退出码 + stderr 末行给出结论。

    退出码为 0 时直接返回成功条目；非 0 且字典未收录时，
    退回通用失败并把 stderr 末行附在建议后，便于 GUI 展示。
    """
    if returncode == 0:
        return ERROR_CODES[0]
    title, hint = lookup(returncode, default=ERROR_CODES[1])
    if stderr_last_line:
        extra = stderr_last_line.strip()
        if extra and extra not in hint:
            hint = (hint + "；" if hint else "") + "stderr: " + extra
    return title, hint


if __name__ == "__main__":
    # 自检：打印全部条目，验证查找与归一化
    for key, (t, h) in ERROR_CODES.items():
        print("%-14s %s | %s" % (key, t, h))
    print("-" * 60)
    print("归一化自检:")
    print("  -1073741511 ->", explain(-1073741511))
    print("  3221225785  ->", explain(3221225785))
    print("  3221225477  ->", explain(3221225477))
    print("  -1073741819 ->", explain(-1073741819))
    print("  '9009'      ->", explain("9009"))

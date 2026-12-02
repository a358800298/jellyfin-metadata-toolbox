# -*- coding: utf-8 -*-
"""构建规格共用清单（onefile / onedir 两个 spec 共用一份，避免漂移）。

只被 PyInstaller 的 spec 导入，不参与运行时（不会进包）。
改这里即同时改两个 spec —— 这就是把它单独抽出来的原因。
"""

# 随包数据：解释器子脚本（--_child 调用）与资源
DATA_FILES = [
    ("assets", "assets"),                 # 源清单 / 图片等运行期资源
    ("scripts", "scripts"),               # 功能页调用的批处理脚本
    ("steps_config.json", "."),
    ("error_codes.py", "."),
    ("paths.py", "."),
    ("check_env.py", "."),
    ("scan_new.py", "."),
    ("google_overview.py", "."),
    ("discover_jellyfin.py", "."),
    ("cacert.pem", "."),
]

# 被动态调用/延迟导入的模块清单（显式写死，避免 Analysis 漏抓）
HIDDEN = [
    # GUI
    "tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox",
    # 图像（widgets/glass.py、theme.py、app_v05.py 延迟导入 ImageTk / ImageFont）
    "PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageTk", "PIL.ImageFont",
    "PIL.ImageFilter", "PIL.ImageEnhance", "PIL._imaging", "PIL._imagingtk",
    "PIL._webp", "PIL.JpegImagePlugin", "PIL.PngImagePlugin", "PIL.WebPImagePlugin",
    # 网络 / 证书
    "urllib.request", "urllib.error", "urllib.parse", "urllib.response",
    "urllib.robotparser", "http.client", "http.cookiejar", "ssl", "socket",
    "email", "email.utils", "mimetypes", "uuid",
    # 基础设施
    "subprocess", "threading", "queue", "json", "re", "csv", "hashlib", "hmac",
    "shutil", "tempfile", "ctypes", "ctypes.wintypes", "sqlite3", "zipfile",
    "logging", "logging.handlers", "importlib.util", "encodings.idna",
    # 本项目（被 app.py / pages 延迟导入，或经 --_child 子脚本使用）
    "core", "core.pyexec", "core.adb", "core.backend", "core.checkpoint",
    "core.checksum", "core.cleanup", "core.downloader", "core.installer",
    "core.collection", "core.logging_util", "core.model_check", "core.modes",
    "core.poster_meta", "core.probe", "core.scanner", "core.scraper", "core.selftest",
    "core.translate",
    "pages", "pages.collection", "pages.common", "pages.cover", "pages.translate",
    "widgets", "widgets.consent", "widgets.deploy_dialog", "widgets.engine_fix",
    "widgets.engine_guide", "widgets.glass", "widgets.phone_deploy_wizard",
    "widgets.setup_wizard",
]

# -*- coding: utf-8 -*-
"""打包 GUI 冒烟：干净 LOCALAPPDATA 启动 exe，确认窗口出来并截图。"""
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "_dev" / "clean_env" / "Jellyfin工具箱.exe"
LAD = ROOT / "_dev" / "clean_env" / "localappdata"
OUT = ROOT / "preview" / "114-packaged-gui.png"

env = dict(os.environ)
env["LOCALAPPDATA"] = str(LAD)
p = subprocess.Popen([str(EXE)], env=env)
print("pid=%d" % p.pid)
try:
    time.sleep(9)
    print("alive=%s" % (p.poll() is None))
    img = ImageGrab.grab()
    img.save(str(OUT))
    print("shot=%s size=%s" % (OUT, img.size))
finally:
    if p.poll() is None:
        subprocess.run(["taskkill", "/F", "/PID", str(p.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("killed")

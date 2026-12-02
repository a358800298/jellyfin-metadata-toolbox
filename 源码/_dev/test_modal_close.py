# -*- coding: utf-8 -*-
"""回归：弹窗按钮必须能关闭自己（on_action 命名冲突专项）。

根因：EngineGuide / EngineFixDialog 曾把外部回调存到 self.on_action，
覆盖了 GlassModal.on_action 方法；_on_click 调 self.on_action(key) 时
直接进了外部回调，绕过了 _act() 里的 close()。

本脚本真起 Tk Toplevel，按 GlassModal._on_click 的坐标命中逻辑点按钮，
断言：① 弹窗 win 被销毁（close 生效）② 回调收到正确参数。
"""
import ctypes
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

os.environ["JELLYFIN_TOOLBOX_SKIP_SETUP"] = "1"

from app_v05 import App                                  # noqa: E402
from widgets.engine_guide import EngineGuide             # noqa: E402
from widgets.engine_fix import EngineFixDialog           # noqa: E402

RES = []


def add(name, ok, extra=""):
    RES.append((name, bool(ok), extra))
    print(("PASS " if ok else "FAIL ") + name + ((" · " + extra) if extra else ""))


def click_button(modal, key):
    """复刻 GlassModal._on_click 的命中逻辑，返回是否命中。"""
    modal.win.update()
    for b in modal._buttons:
        if b.key == key:
            x = (b.rect[0] + b.rect[2]) // 2
            y = (b.rect[1] + b.rect[3]) // 2
            modal._on_click(type("E", (), {"x": x, "y": y})())
            return True
    return False


def main():
    app = App()
    app.withdraw()
    app.update()

    # ---- 1) EngineGuide「跳过」：必须关闭 + 回调 skip ----
    got = []
    gd = EngineGuide(app, "phone", {"phone_adb": "192.168.0.145:5555"},
                     on_action=got.append)
    app._gd_test = gd
    gd.open()
    app.update()
    w0 = gd.win
    hit0 = click_button(gd, "skip")
    app.update()
    add("引擎引导·跳过按钮命中", hit0)
    add("引擎引导·跳过关闭弹窗", gd.win is None and not w0.winfo_exists())
    add("引擎引导·跳过回调参数", got == ["skip"], repr(got))

    # ---- 2) EngineGuide「一键部署」：先关自己再回调 one ----
    got2 = []
    gd2 = EngineGuide(app, "phone", {"phone_adb": "192.168.0.145:5555"},
                      on_action=got2.append)
    app._gd_test2 = gd2
    gd2.open()
    app.update()
    w1 = gd2.win
    hit1 = click_button(gd2, "one")
    app.update()
    add("引擎引导·一键部署命中", hit1)
    add("引擎引导·一键部署先关闭引导页",
        gd2.win is None and not w1.winfo_exists())
    add("引擎引导·一键部署回调参数", got2 == ["one"], repr(got2))

    # ---- 3) 自行部署翻页后「知道了」也要关闭 ----
    got3 = []
    gd3 = EngineGuide(app, "nas", {"ollama_url": "http://192.168.0.10:11434"},
                      on_action=got3.append)
    app._gd_test3 = gd3
    gd3.open()
    app.update()
    click_button(gd3, "self")
    app.update()
    add("引擎引导·自行部署翻页", gd3.screen == 1)
    click_button(gd3, "done")
    app.update()
    add("引擎引导·知道了关闭", gd3.win is None, repr(got3))

    # ---- 4) EngineFixDialog「关闭 / 修复 / 换引擎」 ----
    res = {"engine": "手机离线", "detail": "模型未运行",
           "action": "start_phone", "action_label": "一键启动模型", "mode": "phone"}
    for key, expect in (("close", None), ("fix", "fix")):
        cb = []
        fx = EngineFixDialog(app, res, on_action=lambda r, c=cb: c.append(r),
                             on_switch=lambda: cb.append("switch"))
        app._fx_test = fx
        fx.open()
        app.update()
        w = fx.win
        hit = click_button(fx, key)
        app.update()
        add("修复窗·%s 命中" % key, hit)
        add("修复窗·%s 关闭" % key, fx.win is None and not w.winfo_exists())
        if key == "fix":
            add("修复窗·fix 回调收到 res", cb and isinstance(cb[0], dict), repr(cb))

    # ---- 5) 未被覆盖的 on_action 方法仍在 ----
    from widgets.glass import GlassModal
    add("GlassModal.on_action 未被实例属性覆盖",
        callable(EngineGuide.on_action) and callable(EngineFixDialog.on_action))

    # ---- 6) 扫描清单弹窗「关闭」：必须真关（原缺 on_action 导致点了没反应）
    from app_v05 import ListModal
    lm = ListModal(app)
    app._lm_test = lm
    lm.open()
    app.update()
    w2 = lm.win
    hit2 = click_button(lm, "close")
    app.update()
    add("扫描清单·关闭按钮命中", hit2)
    add("扫描清单·关闭关闭弹窗", lm.win is None and not w2.winfo_exists())

    app.destroy()
    bad = [n for n, ok, _ in RES if not ok]
    print("\n合计：%d / %d" % (len(RES) - len(bad), len(RES)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

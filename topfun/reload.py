"""报名点关着（“此区域出现骚乱”）时，从自动存档重进一次。

每一步都读字核对，只会按到“加载游戏”里的自动存档；绝不碰“保存游戏”“新游戏”。
"""
import time

import cv2

from .travel import like

ROWS = (205, 265, 325, 384, 444, 504)             # 暂停菜单左边几行的中线（1588×893）；“游戏”带图标，读字常多一个框，用位置认
SLOT = (.6, .1, 1, .25)                           # 右上角：选中的存档名


def reload(t, load=38.):
    """t：Traveler。没把握就退出菜单并返回 False。"""
    def key(k, w=1.1):
        t.tap(k, hold=.1, then=w)

    def say(box=(0, 0, 1, 1)):
        return "".join(x.s for x in t.look(box))

    def row():
        t.look((0, 0, .28, 1))
        b = t.selected()
        return b[1].s if b and b[0] > 150 else ""

    def go():
        if "摄影工坊" not in say():
            key("options", 2.)
            if "摄影工坊" not in say():
                return False
        for _ in range(8):
            f = cv2.resize(t.f, (1588, 893))
            v = [int(f[y, 300].mean()) for y in ROWS]
            k = v.index(max(v))
            if k == 1:
                key("cross", 1.6)
                break
            key("down" if k < 1 else "up")
            t.wait(.1)
        if "加载游戏" not in say():
            return False
        for _ in range(8):
            a = row()
            if a and like(a, "加载游戏") >= .9:
                t.wait(.3)
                if like(row(), "加载游戏") >= .9:
                    key("cross", 3.)
                    break
            key("up" if a and like(a, "新游戏") >= .9 else "down")
        else:
            return False
        for _ in range(5):                        # “自”常读成“但”，只认后三个字
            if "动保存" in say(SLOT):
                t.wait(.4)
                if "动保存" in say(SLOT):
                    key("cross", 2.)
                    break
            key("up")
        else:
            return False
        for _ in range(3):
            if "加载游戏存档" in say() and "动保存" in say(SLOT):
                key("cross", 1.)
                return True
            t.wait(.5)
        return False

    t.say("报名点像是关着，从自动存档重进一次")
    if not go():
        t.say("  没走到确认加载那一步，退出菜单")
        for _ in range(4):
            if not any(w in say() for w in ("加载", "保存游戏", "摄影工坊")):
                break
            key("circle", 1.2)
        return False
    end = time.perf_counter() + load + 40
    t.wait(load)
    while time.perf_counter() < end:              # 载完了：小地图上又有报名点
        if t.near():
            return True
        t.push(.15, "ly+")
        t.wait(2.)
    return False

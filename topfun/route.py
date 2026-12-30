"""

每一步写成“方位:秒”，方位从正北顺时针。w 慢走，j 边走边跳（翻栏杆、矮墙），d 不看水
（窄桥、甲板两边都是水，看了就不敢走）。@后面是附近报名点图标的真实方位：指北标记被图标挡住时拿它代替。
没转到位就不走；走完一段要看到该有的提示才接着做，看不到就停下来交给人，绝不乱走下水。"""
import re
import time

import cv2
import numpy as np

GO = {"dalton": ("175:w7 280:w7 292:dw3 293:dw6", "渡轮",
                 "208:w2 216:w7 214:w8 335:w3.5 350:dwj3@355 350:d4@355 325:dw2@355 352:dw2@358 350:dw7@0 352:dw6@8"),
      "ambrosia": ("270:w2 60:w3 112:dw1.8 80:dw2.5 85:dw3 118:dw4",)}
BACK = {"dalton": ("0:w2.5 265:w3 155:w9@355 175:w6@355 162:w2.5@355 135:dwj2.5@355 110:w1.5@352 45:w5@352 48:w4 35:w5 60:w3 300:dwj2.6 285:dwj2.2 326:dw3",
                   "渡轮", "112:dw5 102:w5 30:w2 98:w12 20:w6 45:w4 10:w5")}
STEP = re.compile(r"(\d+):([wjd]*)([\d.]+)(?:@(\d+))?$")


def heading(t, ref):
    """镜头朝着哪个方位；认不出返回 None。"""
    n = t.north()
    if n is None and ref is not None:
        p = t.icon() or t.goal()
        n = t.bearing(p)[0] - ref if p else None
    return None if n is None else -n % 360


def aim(t, want, ref=None):
    for _ in range(16):
        h = heading(t, ref)
        if h is None:                             # 标记被别的图标挡着：转一点再看
            t.turn(-14)
            t.wait(.5)
            continue
        a = (want - h + 180) % 360 - 180
        if abs(a) < 7:
            return True
        t.turn(max(-120., min(120., a)))
        t.wait(.45)
    return False


def step(t, s):
    m = STEP.match(s)
    want, how, sec, ref = float(m[1]), m[2], float(m[3]), m[4] and float(m[4])
    if not aim(t, want, ref):
        t.fail(f"认不出方向，没敢接着走（{s}）")
    if "d" not in how and t.wet(11):
        return
    key, still = t.r.pad._key, 0
    key("ly+", True)
    key("l3", "w" not in how)
    end = time.perf_counter() + sec
    try:
        if "j" in how:
            for _ in range(2):
                t.wait(.5)
                key("cross", True)
                t.wait(.25)
                key("cross", False)
        while time.perf_counter() < end:
            old = t.f
            t.wait(min(.35, max(.05, end - time.perf_counter())))
            if "d" not in how and (t.wet(16) or t.wet(11)):
                return
            a, b = (cv2.resize(cv2.cvtColor(q[int(.1 * len(q)):int(.75 * len(q))], cv2.COLOR_BGR2GRAY), (96, 54)).astype(float) for q in (old, t.f))
            still = still + 1 if np.abs(a - b).mean() < 2 else 0
            if still >= 4:                        # 顶住了
                return
    finally:
        key("l3", False)
        key("ly+", False)
        t.wait(.4)


def ferry(t):
    """甲板上看到渡轮提示才按住 ✕，只付一次；等船到岸。"""
    seen = lambda: any("渡轮" in q.s for q in t.look((.6, .8, 1, 1)))
    for _ in range(10):
        if seen():
            break
        t.wait(.6)
    else:
        t.fail("走到了码头，但没看到渡轮的提示")
    t.push(1.6, "cross")
    t0, gone, back = time.perf_counter(), False, 0
    while time.perf_counter() - t0 < 100:
        t.wait(1.)
        gone = gone or not seen()
        if not gone and time.perf_counter() - t0 > 12:
            t.fail("按了渡轮，提示还在，没有再按")
        back = back + 1 if gone and time.perf_counter() - t0 > 18 and (t.north() is not None or t.icon()) else 0
        if back >= 3:                             # 小地图回来了：到岸了
            return
    t.fail("渡轮一直没有到岸")


def follow(t, legs):
    for q in legs:
        if q == "渡轮":
            t.say("  坐渡轮")
            ferry(t)
            continue
        for s in q.split():
            if t.door():                          # 已经到车门口了
                return
            step(t, s)

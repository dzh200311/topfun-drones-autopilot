"""自己走的几段路：转向对不对、见水停、方向认不出就不走、渡轮只按一次。用假的人物，不碰游戏。"""
import sys
from pathlib import Path
from types import SimpleNamespace as N

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

from topfun import route


class Stop_(Exception):
    pass


class Fake:
    def __init__(self, blind=False, water=False, boat=True, works=True):
        self.h, self.x, self.y, self.t, self.down = 77., 0., 0., 0., set()
        self.blind, self.water, self.boat, self.works = blind, water, boat, works
        self.log, self.paid, self.rng, self.atdoor = [], None, np.random.default_rng(0), False
        self.r = N(pad=N(_key=lambda k, d: (self.down.add if d else self.down.discard)(k)))
        self.f = self.rng.integers(0, 255, (72, 128, 3), np.uint8)

    def wait(self, s):
        self.t += s
        if "ly+" in self.down:
            v = (6 if "l3" in self.down else 2) * s
            self.x += v * np.sin(np.radians(self.h))
            self.y += v * np.cos(np.radians(self.h))
        self.f = self.rng.integers(0, 255, (72, 128, 3), np.uint8)

    def turn(self, a):
        self.h = (self.h + a * .9) % 360          # 转不太准

    def north(self):
        return None if self.blind else (-self.h + 180) % 360 - 180

    def icon(self):
        return None

    goal = icon
    say = staticmethod(lambda s: None)

    def wet(self, far=22):
        return self.water

    def door(self):
        return self.atdoor

    def look(self, box=None):
        on = self.boat and (self.paid is None or not self.works or self.t - self.paid < 3)
        return [N(s="道尔顿岛渡轮（$50）")] if on else []

    def push(self, sec, *k):
        self.log.append(k)
        self.paid = self.t if self.paid is None else self.paid
        self.wait(sec)

    def fail(self, m):
        raise Stop_(m)


def run(f, legs):
    route.time = N(perf_counter=lambda: f.t)
    try:
        route.follow(f, legs)
    except Stop_ as e:
        return str(e)
    assert not f.down, "键没松开"


for name, legs in [*route.GO.items(), *route.BACK.items()]:       # 每一步都写得对
    for q in legs:
        assert q == "渡轮" or all(route.STEP.match(s) for s in q.split()), (name, q)

f = Fake()
assert run(f, ("90:w5",)) is None and f.x > 8 and abs(f.y) < 2, (f.x, f.y)      # 朝东慢走 5 秒
f = Fake()
assert run(f, ("180:3",)) is None and f.y < -14                                  # 朝南疾跑
f = Fake(water=True)
assert run(f, ("90:w5",)) is None and f.x == 0                                   # 前面是水：不走
f = Fake(water=True)
run(f, ("90:dw5",))
assert f.x > 8                                                                   # 栈桥上不看水
f = Fake(blind=True)
assert "认不出方向" in run(f, ("90:w5",)) and f.x == 0
f = Fake()
assert run(f, ("渡轮",)) is None and f.log == [("cross",)] and f.t > 18           # 只付一次，等到岸
f = Fake(works=False)
assert "没有再按" in run(f, ("渡轮",)) and len(f.log) == 1
f = Fake(boat=False)
assert "没看到渡轮" in run(f, ("渡轮",)) and not f.log                             # 没提示就不按
f = Fake()
f.atdoor = True
run(f, ("90:w5",))
assert f.x == 0                                                                  # 已经在车门口
print("通过")

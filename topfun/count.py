"""飞到第几环了：不靠自己估的位置，也不靠数，只看画面。

看得见的粉环有多远、在哪个方向，方位条上的灰点说下一环在哪个方向，这两样合起来就是一小截赛道的形状。
一截可能和好几处都像，所以把前后几截连起来比：每穿过一个环，猜测就跟着往后挪一格，很快只剩一处对得上。
"""
from __future__ import annotations

import math

import numpy as np

CAP = 4.                                    # 一截再对不上，最多也只算这么多：地图个别环可能记错
SPAN, MIN = .2, 6                           # 一截至少看这么久、这么多帧才算数


class Counter:
    def __init__(self):
        self.tot: np.ndarray | None = None  # 每个环号到上一截为止一共对不上多少
        self.seg: list = []                 # 当前这一截：[(时刻, 各环号差几度, 环相对自己的位置)]
        self.key = None
        self.lean: list = []                # 单看每一截，更像差几格：[差一格的方向 或 0]
        self.i = None
        self.leg = None                     # 刚穿过上一环：[它最后在自己的哪里, 之后自己挪了多少, 几帧量到的这一段(北, 东, 高)]
        self.step = None                    # 每个环号的那一段 (n, 3)

    def _cost(self, leg=False):
        """这一截和各环号差多少。leg：连同两环之间量到的远近高低一起算（刚撞过时自己的速度不准，这个会错，所以只给 slip 用）。"""
        if len(self.seg) < MIN or self.seg[-1][0] - self.seg[0][0] < SPAN:
            return None
        c = np.minimum(CAP, (np.median([s[1] for s in self.seg], 0) / 8) ** 2)
        if leg and self.leg is not None and len(self.leg[2]) >= 4:
            d = self.step - np.median(self.leg[2], 0)          # 两环之间差多远、多高：相邻几段方向差不多时全靠高低分辨
            c = c + np.minimum(CAP, .5 * (np.hypot(d[:, 0], d[:, 1]) / (1.5 + .12 * np.hypot(*self.step[:, :2].T))) ** 2 + .5 * (d[:, 2] / 1.2) ** 2)
        return c

    def add(self, t, w, nxt, rings, i, size=None, v=None):
        """w：环相对自己的位置（北, 东）；nxt：下一环的绝对方位（弧度）；rings：{环号: 位置}；i：程序以为的环号；v：自己的速度（北, 东, 上）。"""
        n = max(rings) + 1
        if len(rings) != n or n < 6:
            return
        if self.i is not None and i not in (self.i, self.i + 1):
            self.lean = []                  # 环号被改过：以前攒的“差一格”不算数了
        self.i = i
        if self.key != n:
            self.key, self.tot, self.seg, self.leg = n, None, [], None
        M = np.array([rings[k][:2] for k in range(n)], float)
        w = np.asarray(w, float)
        if v is not None and len(w) > 2:
            self.step = np.diff(np.array([[0., 0., 0.]] + [rings[k][:3] for k in range(n - 1)], float), axis=0)
        g = np.array([(size or {}).get(k, 1.) for k in range(n - 1)])[:, None]
        q = np.asarray(w)[:2] * g + np.diff(M, axis=0)
        e = np.abs((np.degrees(np.arctan2(q[:, 1], q[:, 0]) - nxt) + 180) % 360 - 180)
        if self.seg:                        # 环一下子跳到别处、或者突然变远了：换成下一个环了
            gap, u = t - self.seg[-1][0], self.seg[-1][2][:2]
            near, far = np.hypot(*u), np.hypot(*w[:2])
            if gap > 1.5 or np.hypot(*(u - w[:2])) > 2.5 + 16 * gap + .12 * near or far > 1.12 * near + 2.5 + 4 * gap:
                last = self.seg[-1][2]
                self._close(gap)
                ok = v is not None and len(w) > 2 and gap < .7 and near < 7 and far > near + 3
                self.leg = [last, np.array(v, float) * gap, []] if ok else None
            elif self.leg is not None:
                self.leg[1] = self.leg[1] + np.array(v, float) * gap
            if self.leg is not None and len(self.leg[2]) < 9:
                self.leg[2].append(w[:3] - self.leg[0] + self.leg[1])
        if self.tot is None:
            self.tot = np.minimum(CAP, .3 * abs(np.arange(n - 1) - i))
        self.seg.append((t, e, np.array(w), i))
        self.seg = self.seg[-60:]

    def _side(self, c):
        """单看这一截：像程序以为的那个环（0），还是像前后隔壁的（±1）；分不清返回 None。"""
        i = int(np.median([s[3] for s in self.seg]))
        if c is None or i >= len(c):
            return None
        q = {d: float(c[i + d]) for d in (-1, 0, 1) if 0 <= i + d < len(c)}
        d = min(q, key=q.get)
        return d if q[d] < 1. and min(v for j, v in q.items() if j != d and (d == 0 or j == 0)) - q[d] > 1.5 else None

    def slip(self, n=3):
        """连着 n 截都明明白白像隔壁的环：差了一格，返回 ±1；否则 0。（best 攒的总分里“跳一格”很便宜，差一格永远分不出来）"""
        d = self._side(self._cost(True)) if self.seg and self.seg[-1][0] - self.seg[0][0] > .35 else None
        q = (self.lean + [d])[-n:] if d is not None else []
        return d if len(q) == n and d and all(x == d for x in q) else 0

    def _close(self, gap):
        c = self._cost()
        d = self._side(self._cost(True))
        if d is not None:
            self.lean = (self.lean + [d])[-6:]
        self.seg = []
        a = .75 * (self.tot + c) if c is not None else self.tot
        s = lambda j: np.r_[np.full(j, 99.), a[:-j]] if j else a
        if c is None:                       # 太短，看不出是哪个环：可能是过了一个，也可能只是认错一两帧
            self.tot = np.minimum(s(0) + .1, s(1) + .1)
            return
        self.tot = np.minimum.reduce([s(0) + .5, s(1), s(2) + (.4 if gap > 1 else 1.), s(3) + (.8 if gap > 1 else 2.)])
        self.tot -= self.tot.min()

    def best(self, i):
        """返回 (最像第几环, 比程序以为的好多少, 比别的都好多少)；还说不准就返回 None。"""
        c = self._cost()
        if c is None or i >= len(c) or self.seg[0][3] != i:       # 这一截里程序刚算过了一个环：手上看的还是上一个环，先别下结论
            return None
        T = self.tot + c + .12 * np.minimum(10, abs(np.arange(len(c)) - i))
        k = int(np.argmin(T))
        o = np.delete(T, k)
        gain = float(T[i] - T[k])
        if k != i and min(self.tot[i] - self.tot[k], c[i] - c[k]) < 1.2:       # 单独一截对不上，可能只是地图那里记错：前面也得这么说
            gain = 0.
        return k, gain, float(o.min() - T[k])

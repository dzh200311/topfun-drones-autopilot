"""从顶部方位条读绝对朝向：N/E/S/W 四个字母（中文版也显示这四个字母）。

朝向 psi：正北为 0，顺时针为正，单位度。
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .vision import compass_to_deg, deg_to_compass

_F = Path(__file__).with_name("compass.npz")
HALF, CX = 191.3, 640.0          # 1280 宽坐标系
_GRID = np.arange(-180, 180, .5)
_X = CX + HALF * np.array([deg_to_compass(d) for d in _GRID])


class Heading:
    LIM = 105                     # 只用中间部分，靠边的字母会缩小

    def __init__(self):
        z = np.load(_F)
        self.t = [z[k].astype(np.float32) for k in "NESW"]
        self.pairs = [[], []]
        self.set_bias(0., 0.)

    def set_bias(self, a, b):
        """字母是地图远处的固定点，不在地图正中时看过去会偏：N 偏 +a、S 偏 -a、E 偏 +b、W 偏 -b（度）。
        同一地点的三场共用一组。"""
        self.bias = (float(a), float(b))
        self.off = np.array([a, 90. + b, 180. - a, 270. - b])

    def calibrate(self, m):
        """m = maps(帧)。同一帧里相邻两个清楚的字母：量出来的夹角减 90° 就是两个偏差之差。"""
        P = {}
        for j in range(4):
            k = int(m[j].argmax())
            s = m[j, k]
            if s > .85 and s - max(m[j, :max(0, k - 6)].max(initial=-1), m[j, k + 7:].max(initial=-1)) > .08:
                P[j] = compass_to_deg(min(1., max(-1., (k - CX) / HALF)))
        for j in P:
            q = P.get((j + 1) % 4)
            if q is not None and abs(q - P[j] - 90) < 22 and max(abs(q), abs(P[j])) < 120:
                e = q - P[j] - 90                 # N→E: b-a  E→S: -a-b  S→W: a-b  W→N: a+b
                self.pairs[j % 2].append(e if j in (2, 3) else -e)

    def solve_bias(self):
        """数据够了就返回 (a, b)，否则 None。"""
        if min(map(len, self.pairs)) < 40:
            return None
        d, s = (float(np.median(p)) for p in self.pairs)      # a-b, a+b
        return (s + d) / 2, (s - d) / 2

    def maps(self, frame):
        """每个字母在每个横坐标上的匹配度，形状 (4, 1280)。"""
        h, w = frame.shape[:2]
        s = frame[:int(round(h * 56 / 720))]
        if w != 1280:
            s = cv2.resize(s, (1280, 56), interpolation=cv2.INTER_AREA if w > 1280 else cv2.INTER_CUBIC)
        g = s[29:46].min(2).astype(np.float32)
        out = np.full((4, 1280), -1., np.float32)
        for i, t in enumerate(self.t):
            r = cv2.matchTemplate(g[:, 430:850], t, cv2.TM_CCOEFF_NORMED).max(0)
            a = 430 + t.shape[1] // 2
            out[i, a:a + len(r)] = r
        return out

    def score(self, m, psi):
        """朝向 psi（可为数组）下四个字母应在位置的平均匹配度与可见个数。"""
        psi = np.atleast_1d(psi)
        b = (self.off[None] - psi[:, None] + 180) % 360 - 180
        x = np.interp(b, _GRID, _X)
        vis = np.abs(b) < self.LIM
        xi = np.clip(np.rint(x).astype(int), 0, 1279)
        v = np.where(vis, m[np.arange(4)[None], xi], 0)
        return v, vis

    def read(self, frame, guess=None, win=14.0):
        """返回 (朝向, 置信度)；guess 给出时只在附近 win 度内找。"""
        m = self.maps(frame)
        c = np.arange(0, 360, .5) if guess is None else guess + np.arange(-win, win + .1, .25)
        v, vis = self.score(m, c)
        # 单个字母可能被圆点或图标挡住：取最好的一个为主，其余加分
        best = v.max(1)
        s = best + .5 * (np.clip(v, 0, 1).sum(1) - np.clip(best, 0, 1))
        if guess is not None:
            s = s - .004 * np.abs(c - guess)
        i = int(np.argmax(s))
        two = (v[i] > .55).sum()
        if best[i] < (.62 if guess is not None else .7) or guess is None and two < 2:
            return None, float(best[i])
        k = s > s[i] - .06
        k &= np.abs(c - c[i]) < 2
        return float(np.average(c[k], weights=s[k])) % 360, float(best[i])

    # ---- 起飞前朝向不变：把很多帧叠起来读，单帧里被圆点挡住的字母也能认出来 ----
    def begin(self):
        self.acc, self.n = np.zeros(720), 0

    def add(self, frame):
        v, _ = self.score(self.maps(frame), np.arange(0, 360, .5))
        self.acc += (np.clip(v - .55, 0, 1) ** 2).sum(1)   # 只累加非常像字母的：天亮时大半帧看不清，背景又常有半像不像的
        self.n += 1

    def settle(self):
        """返回 (朝向, 可信度 0~1)；看不清时返回 (None, 可信度)。"""
        if self.n < 12:
            return None, 0.0
        a = self.acc / self.n
        i, c = int(a.argmax()), np.arange(0, 360, .5)
        far = np.abs((c - c[i] + 180) % 360 - 180) > 6
        lead = float((1 - a[far].max() / max(a[i], 1e-9)) * min(1., a[i] / .01))
        if lead < .15:
            return None, lead
        d = (c - c[i] + 180) % 360 - 180
        k = (np.abs(d) < 3) & (a > .6 * a[i])
        return float(c[i] + np.average(d[k], weights=a[k])) % 360, lead


class HeadingFilter:
    """每半度一格的朝向概率。转动由视觉陀螺/按键模型推着走，字母哪怕很淡，几十帧累积起来也能定准。"""
    C = np.arange(0, 360, .5)
    GAIN, BASE = 5.0, .6         # 匹配度低于 BASE 的不算证据：半像不像的背景会连续很多帧骗人（8 段录像上扫参数定的）

    def __init__(self, reader: Heading):
        self.r, self.p = reader, None

    def start(self, psi, sig=1.5):
        d = (self.C - psi + 180) % 360 - 180
        self.p = np.exp(-.5 * (d / sig) ** 2) + 1e-9
        self.p /= self.p.sum()

    def turn(self, deg, sig):
        """右转 deg 度，误差 sig 度。"""
        k = deg * 2
        n = int(np.floor(k))
        f = k - n
        p = (1 - f) * np.roll(self.p, n) + f * np.roll(self.p, n + 1)
        s = max(.3, sig * 2)
        h = min(int(3 * s) + 1, 359)
        g = np.exp(-.5 * (np.arange(-h, h + 1) / s) ** 2)
        p = np.convolve(np.concatenate([p[-h:], p, p[:h]]), g / g.sum(), "valid")
        self.p = p * (1 - 2e-4) + 2e-4 / 720       # 留一点余地，真迷了路还能找回来

    def see(self, m):
        v, _ = self.r.score(m, self.C)
        self.p = self.p * np.exp(self.GAIN * (np.clip((v - self.BASE) / (1 - self.BASE), 0, 1) ** 2).sum(1))
        self.p /= self.p.sum()

    def bearing(self, deg, sig):
        """已知环的方位推出的朝向。"""
        d = (self.C - deg + 180) % 360 - 180
        self.p = self.p * (np.exp(-.5 * (d / sig) ** 2) + .05)
        self.p /= self.p.sum()

    def aim(self, deg, sig):
        """地图上环的方位减去方位条读数 = 朝向。很弱的约束，专门压住字母认错一整个方向的情况。"""
        d = (self.C - deg + 180) % 360 - 180
        self.p = self.p * (np.exp(-.5 * (d / sig) ** 2) + .05) ** .2
        self.p /= self.p.sum()

    def get(self):
        """返回 (朝向, 标准差)，单位度。"""
        c = self.C[int(self.p.argmax())]
        d = (self.C - c + 180) % 360 - 180
        k = np.abs(d) < 12
        w = self.p[k]
        m = float((w * d[k]).sum() / w.sum())
        far = 1 - w.sum()                          # 别处还有多少可能
        s = float(np.sqrt((w * (d[k] - m) ** 2).sum() / w.sum() + 900 * far))
        return (c + m) % 360, max(s, .4)


class HeadTracker:
    """朝向跟踪：按键模型 + 视觉陀螺 推着走，方位条字母纠正。"""

    def __init__(self, heading: Heading, gyro):
        self.h, self.g = heading, gyro
        self.f = HeadingFilter(heading)
        self.m = self.kick = 0.0
        self.extra, self.rate, self.ring = 0.0, None, None       # rate：实测的右转角速度（弧度/秒），没把握时 None
        self.marks = (0., None, None)

    def start(self, psi, sig=2.0):
        """psi=None：完全不知道朝哪。"""
        self.g.reset()
        self.m = self.kick = self.extra = 0.0
        self.rate = self.ring = None
        self.marks = (0., None, None)
        if psi is None:
            self.f.p = np.full(720, 1 / 720)
        else:
            self.f.start(psi, sig)

    def _marks(self, t, marks, g):
        """方位条上的粉点、灰点会随机头整体平移：撞击瞬间画面糊成一片时靠它们量转角（弧度，右转为正）。"""
        old, self.marks = self.marks, (t, *marks)
        if t - old[0] > .16:
            return None
        d = [(a - b + 180) % 360 - 180 if a is not None and b is not None and max(abs(a), abs(b)) < 112 else None
             for a, b in zip(marks, old[1:])]
        if None not in d and abs(d[0] - d[1]) < 3.5:          # 两个点一起动：肯定是机头在转
            return -np.radians(sum(d) / 2)
        # 只有一个点：换目标时它也会跳，所以要陀螺也说在往同一边转
        e = d[0] if d[0] is not None else d[1]
        if e is not None and g is not None and g[2] < .55 and abs(e) < 25 and -e * np.degrees(g[1]) > 1.2 * abs(e) ** .5:
            return -np.radians(e)
        return None

    def update(self, frame, t, dpsi, vel, rate, marks=(None, None), ring=None, aim=None, los=(0., 0.), ready=(None, None)):
        """dpsi：模型认为自上次调用以来右转的弧度；vel：机体系速度（右, 下, 前）；ring：在飞第几环；
        aim：(按地图和位置推出的朝向, 标准差)；los：光是自己在移动，两个点每秒会挪多少度，太近算不准时为 None。
        返回 (朝向, 标准差)，度。

        转角以实测为准（画面 + 方位条粉点）：串流的延迟会忽长忽短，按键模型只在两样都量不到时才用。"""
        self.m += dpsi
        g = self.g.update(frame, t, vel, rate, ready[0])
        if g is not None and g[2] == 0.0:            # 串流重复帧：攒着，等画面真的动了再一起算
            self.extra = self.kick = 0.0
            self.rate = None
            return self.f.get()
        m, self.m = self.m, 0.0
        # 从环旁边飞过去，粉点自己也会挪：不扣掉就会当成机头在往回转，过环后朝向差出十几二十度
        dt = t - self.marks[0]
        self.marks = (self.marks[0], *(None if a is None or v is None else a + v * dt for a, v in zip(self.marks[1:], los)))
        old, old_ring = self.marks, self.ring
        k = self._marks(t, marks, g)
        if k is None and ring == old_ring and t - old[0] < .16 and None not in (marks[0], old[1]) and max(abs(marks[0]), abs(old[1])) < 112:
            k = -np.radians((marks[0] - old[1] + 180) % 360 - 180)
            k = k if abs(k) < np.radians(25) else None
        self.ring, L = ring, []
        if k is not None:
            L.append((k, .006 + .03 * abs(k)))
        if g is not None and g[2] >= .5:
            L.append((g[1], (.005 if g[2] > .9 else .012) + .05 * abs(g[1])))
        if len(L) == 2 and abs(L[0][0] - L[1][0]) > .03 + .15 * abs(k):
            L = L[1:]                                # 粉点跳了：换了目标，或者认错
        if L:
            w = sum(1 / s ** 2 for _, s in L)
            v, s = sum(a / s ** 2 for a, s in L) / w, w ** -.5
        else:
            v, s = m, .024 + .32 * abs(m)
        self.extra = v - m                           # 模型没料到的转角，飞控要跟着改
        self.kick = self.extra if abs(self.extra) > .05 else 0.0
        dt = t - old[0]
        self.rate = v / dt if len(L) == 2 and .01 < dt < .15 else None
        self.f.turn(np.degrees(v), np.degrees(s))
        q = self.h.maps(frame) if ready[1] is None else ready[1]
        self.h.calibrate(q)
        self.f.see(q)
        if aim is not None:
            self.f.aim(*aim)
        return self.f.get()

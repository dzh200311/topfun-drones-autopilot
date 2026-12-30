"""不渲染画面的快速模拟：直接用几何关系给出“识别结果”，专门检验飞行控制与流程。

识别噪声、漏检、视野外不可见、串流延迟都会模拟；画面识别本身要靠实机录像检验。
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

from .control import ASPECT, FOCAL, horizon
from .sim import Sim
from .vision import Observation, Ring


class FastSim(Sim):
    miss = .05
    next_miss = .35      # 下一环（灰）漏检率

    def _see(self, j):
        if j >= len(self.rings):
            return None, None
        d = self.rings[j][0] - self.pos
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        f, r = d[0] * c + d[1] * s, -d[0] * s + d[1] * c
        bearing = math.degrees(math.atan2(r, f))
        if f < .4:
            return None, bearing
        n = self.rng.normal(0, 1, 3)
        rr = FOCAL / f * (1 + (r / f) ** 2 + (d[2] / f) ** 2) ** .425 * (1 + .03 * n[0])
        x = .5 + r / f * FOCAL / ASPECT + .002 * n[1]
        y = horizon(math.hypot(*self.vel[:2])) - d[2] / f * FOCAL + .003 * n[2]
        ex = rr / ASPECT
        vis = max(0, min(1, x + ex) - max(0, x - ex)) / (2 * ex) * max(0, min(1, y + rr) - max(0, y - rr)) / (2 * rr)
        if vis < .45 or rr < .015 or rr > .9 or self.rng.random() < self.miss:
            return None, bearing
        return Ring(x, y, rr, 1.0, vis < .97), bearing

    def render(self):
        ob = Observation(0.0)
        ob.black = self.state == "crash" and self.t - self.ts > 2.2 or self.state == "countdown" and self.t - self.ts < .3
        ob.gray = self.state == "crash" and not ob.black
        ob.motion = 5.0
        hud = None
        if self.state in ("race", "done"):
            ob.fpv = self.fpv_pref
            ob.ring, b = self._see(self.k)
            ob.next_ring, nb = self._see(self.k + 1)
            if nb is not None and self.rng.random() < .5:
                ob.next_deg = float(np.clip(nb + self.rng.normal(0, 1.5), -128, 128))
            if ob.next_ring is not None and (ob.next_ring.clipped or self.rng.random() < self.next_miss):
                ob.next_ring = None
            ob.compass = float(np.clip(b, -128, 128)) if b is not None else None
            hud = round(self.final if self.final else self.clock, 3)
        return ob, hud, self.par, math.degrees(self.yaw) % 360 if hud is not None else None, self._depth()

    seen_p = .5          # 每帧每根柱子被测到的概率

    ghosts = 0           # 假障碍个数：远处看着有，靠近就没了（地面、水面、树叶的误测）

    def _ghosts(self):
        if self.state != "race":
            return []
        if not hasattr(self, "gh"):
            r = np.random.default_rng(len(self.rings) + int(abs(self.rings[3][0][0]) * 100))
            self.gh = []
            for _ in range(self.ghosts):
                k = int(r.integers(0, len(self.rings) - 1))
                a, b = self.rings[k][0][:2], self.rings[k + 1][0][:2]
                self.gh.append(a + (b - a) * r.uniform(.2, .8) + r.normal(0, .8, 2))
        out, c, s = [], math.cos(self.yaw), math.sin(self.yaw)
        for g in self.gh:
            d = g - self.pos[:2]
            f, q = d[0] * c + d[1] * s, -d[0] * s + d[1] * c
            if 3.0 < f < 10 and abs(q) < .75 * f and self.rng.random() < .4:
                for _ in range(4):
                    out.append((f + self.rng.normal(0, .5), q + self.rng.normal(0, .9), self.rng.uniform(-.8, .6)))
        return out

    def _depth(self):
        """柱子表面的障碍点，机体坐标 (前, 右, 上)。"""
        out, c, s = self._ghosts(), math.cos(self.yaw), math.sin(self.yaw)
        if self.state != "race" or np.linalg.norm(self.vel) < 2:
            return None
        for _ in range(25):                    # 背景点：视线穿过的地方说明是空的
            f = self.rng.uniform(6, 14)
            q, u = self.rng.uniform(-.75, .75) * f, self.rng.uniform(-.25, .3) * f
            w = np.array([c * f - s * q, s * f + c * q])
            for x, y, r, h in self.pillars:
                e = np.array([x, y]) - self.pos[:2]
                k = np.clip(e @ w / (w @ w), 0, 1)
                if np.linalg.norm(e - k * w) < r:
                    break
            else:
                out.append((f, q, u if abs(u) > 1.2 else math.copysign(1.2, u)))
        for x, y, r, h in self.pillars:
            d = np.array([x, y]) - self.pos[:2]
            f, q = d[0] * c + d[1] * s, -d[0] * s + d[1] * c
            if 1.5 < f < 13 and abs(q) < .75 * f and self.rng.random() < self.seen_p:
                for _ in range(3):
                    k = 1 + .08 * self.rng.normal()
                    out.append(((f - r) * k, (q + r * self.rng.choice([-1, 1])) * k, self.rng.uniform(-.8, .8)))
        return np.array(out).reshape(-1, 3)


class FastVision:
    def __init__(self, sim):
        self.sim = sim

    compass = property(lambda self: self)

    def depth(self, frame, t, pose, vel):
        b = frame[4]
        if b is None or not len(b):
            return None
        x, y, z, c = pose
        cs, sn = math.cos(c), math.sin(c)
        return np.column_stack([x + b[:, 0] * cs - b[:, 1] * sn, y + b[:, 0] * sn + b[:, 1] * cs, z + b[:, 2],
                                np.full(len(b), .8)])

    def begin(self):
        pass

    def add(self, frame):
        pass

    def settle(self):
        return (math.degrees(self.sim.yaw) + self.sim.rng.normal(0, .5)) % 360, .5

    def analyze(self, frame, t):
        ob = Observation(**vars(frame[0]))
        ob.t = t
        return ob


def fast_runner(cls, sim, *a, **k):
    r = cls(sim, sim, *a, **k)
    r.vision = FastVision(sim)

    def update(frame, t):
        ob, v, par = frame[:3]
        r.hud.present = v is not None
        if v is not None:
            r.hud.par_votes.append(int(par))
            r.hud.read_log.append((t, v))
        return v
    r.hud.update = update
    r.compass.solve_bias = lambda: None

    def heading(ob):
        r.nav.predict(ob.t)
        if r.last_frame[3] is None or sim.rng.random() < .35:
            return 0., 99.
        return (r.last_frame[3] + sim.rng.normal(0, .8)) % 360, .9
    r.heading = heading
    r._third = lambda f: False                 # 模拟画面不是图，没有按键提示可认
    return r

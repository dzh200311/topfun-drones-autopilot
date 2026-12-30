"""飞行控制。

核心是一个以无人机为原点的目标位置估计：
  p = (前, 右, 上)，单位是“圆环半径”（圆环视半径直接给出距离）。
画面到手有延迟，所以每次都把测量值按“这段延迟里已经发出去的指令”推算到现在，
再决定打多少杆。圆环短暂被挡住时，靠同一个推算继续飞。
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass, field

import numpy as np

ASPECT = 16 / 9
FOCAL = 0.768          # 焦距 / 画面高（实机：方位条 90° 间隔 + 环的画面位置联合标定，约 98° 水平视野）
HORIZON_FPV = 0.460    # 第一人称准星高度


def horizon(v=9.0):
    """第一人称画面里真正的水平线高度，v 是水平速度。"""
    return .4910 - .001 * min(v, 14.)


@dataclass
class Model:
    """机体响应参数。首次飞行用默认值，之后由 learn.fit 从飞行日志里拟合。"""
    latency: float = 0.22     # 指令发出 → 画面里看到效果，秒
    yaw_rate: float = 1.75    # 右摇杆满舵的转向速度，弧度/秒
    climb_rate: float = 5.5   # R2/L2 全按的升降速度，半径/秒
    speed: float = 12.0       # 前进满速，半径/秒
    tau_v: float = 0.80       # 速度响应时间常数
    tau_w: float = 0.15       # 转向响应时间常数
    tau_z: float = 0.20       # 升降响应时间常数

    def dump(self):
        return asdict(self)


@dataclass
class Command:
    forward: float = 0.0
    yaw: float = 0.0
    climb: float = 0.0


def depth(x, y, r):
    """圆环的画面位置和半径 → 沿镜头方向的距离。环总是正对着飞机，越靠画面边缘被透视拉得越宽（实机：半径 ∝ 1/cos^1.85）。"""
    tx, ty = (x - .5) * ASPECT / FOCAL, (y - .49) / FOCAL
    return FOCAL / np.maximum(r, 1e-3) * (1 + np.minimum(tx * tx + ty * ty, 2.)) ** .425


def ring_to_body(x, y, r, fpv=True):
    """画面里的圆环 → 机体坐标（单位：圆环半径）。"""
    if fpv:
        y0 = HORIZON_FPV
    else:
        # 第三人称镜头在机身后上方：越近，圆环在画面里应该越低
        y0 = 0.40 + 0.85 * min(r, 0.35)
    fwd = float(depth(x, y, r))
    return np.array([fwd, (x - .5) * ASPECT / FOCAL * fwd, (y0 - y) / FOCAL * fwd])


class Predictor:
    """记录发出的指令，把某一时刻的机体系坐标推算到另一时刻。"""

    def __init__(self, model: Model):
        self.m = model
        self.h: deque = deque(maxlen=400)   # (t, v, w, vz) 实际运动状态
        self.v = self.w = self.vz = 0.0
        self.t = None

    def push(self, t, cmd: Command):
        if self.t is not None:
            dt = min(.1, max(0.0, t - self.t))
            m = self.m
            self.v += (cmd.forward * m.speed - self.v) * (1 - math.exp(-dt / m.tau_v))
            self.w += (cmd.yaw * m.yaw_rate - self.w) * (1 - math.exp(-dt / m.tau_w))
            self.vz += (cmd.climb * m.climb_rate - self.vz) * (1 - math.exp(-dt / m.tau_z))
            self.h.append((t, dt, self.v, self.w, self.vz))
        self.t = t

    def advance(self, p, t0, t1):
        """p 是 t0 时刻的坐标，返回 t1 时刻的坐标（t 为指令时钟）。"""
        p = np.array(p, float)
        for t, dt, v, w, vz in self.h:
            if t <= t0 or t > t1:
                continue
            p[0] -= v * dt
            p[2] -= vz * dt
            a = w * dt
            c, s = math.cos(a), math.sin(a)
            p[0], p[1] = c * p[0] + s * p[1], -s * p[0] + c * p[1]
        return p


@dataclass
class Tune:
    """某一个环的飞法（由 learn 在多次尝试之间调整）。"""
    scale: float = 1.0          # 油门上限
    ox: float = 0.0             # 接近段的绕行偏移，单位半径，右为正
    oy: float = 0.0             # 上为正


class Pilot:
    def __init__(self, model: Model, tunes: dict[int, Tune] | None = None):
        self.m = model
        self.tunes = tunes or {}
        self.reset()

    def reset(self):
        self.pred = Predictor(self.m)
        self.p = None               # 当前目标，时钟 = self.pt
        self.pt = 0.0
        self.q = None               # 再下一个环
        self.qt = 0.0
        self.last_seen = -1e9
        self.side = 1.0
        self.index = 0              # 已穿过几个环
        self.last_pass = -1e9
        self.log: list = []

    # ---- 感知更新 ----
    def observe(self, ob, now):
        t_eff = ob.t - self.m.latency        # 这帧画面对应的指令时刻
        if ob.next_ring is not None:
            n = ob.next_ring
            self.q, self.qt = ring_to_body(n.x, n.y, n.r, ob.fpv), t_eff
        if ob.ring is None:
            return
        z = ring_to_body(ob.ring.x, ob.ring.y, ob.ring.r, ob.fpv)
        if self.p is not None:
            e = self.pred.advance(self.p, self.pt, t_eff)
            jump = z[0] - e[0]
            if jump > max(3.0, .6 * abs(e[0])) and e[0] < 4.5 and now - self.last_pass > .25:
                self._passed(now)            # 目标突然变远 = 刚穿过一个
            elif np.linalg.norm(z - e) < max(2.0, .45 * z[0]):
                z = e + (z - e) * (.75 if not ob.ring.clipped else .4)
        self.p, self.pt = z, t_eff
        self.last_seen = now
        if abs(z[1]) > .3:
            self.side = math.copysign(1, z[1])

    def observe_compass(self, deg, now):
        """第三人称方位条：只有方位，没有距离，用于找回目标。"""
        a = math.radians(deg)
        self.side = math.copysign(1, deg) if abs(deg) > 3 else self.side
        d = 12.0
        self.p = np.array([d * math.cos(a), d * math.sin(a), 0.0])
        self.pt = now - self.m.latency

    def _passed(self, now):
        self.index += 1
        self.last_pass = now

    # ---- 决策 ----
    def target_now(self, now):
        if self.p is None:
            return None
        return self.pred.advance(self.p, self.pt, now)

    def decide(self, now) -> Command:
        m = self.m
        tune = self.tunes.get(self.index, Tune())
        p = self.target_now(now)
        # 已经飞过去但新环还没识别到：接着飞向之前看到的白环
        if p is not None and p[0] < .4 and now - self.last_seen > .08:
            if self.q is not None and now - self.qt < 2.0:
                q = self.pred.advance(self.q, self.qt, now)
                if q[0] > 1.0 or abs(q[1]) > 1.0:
                    if now - self.last_pass > .25:
                        self._passed(now)
                    self.p, self.pt, p = q, now, q
                    self.q = None
        if p is None:
            return Command()
        d = float(np.hypot(p[0], p[1]))
        aim = p.copy()
        # 切弯：靠近时把瞄准点往下一个环的方向挪一点（环内径约 0.78）
        if self.q is not None and now - self.qt < 1.0 and 0 < p[0] < 8:
            q = self.pred.advance(self.q, self.qt, now)
            off = q[1:] - p[1:] * (q[0] / max(p[0], 1.0))
            n = np.linalg.norm(off)
            if n > .5 and q[0] > p[0]:
                aim[1:] += off / n * min(.33, .04 * n)
        # 学到的绕行偏移：远处生效，进环前收回
        k = np.clip((d - 3.0) / 3.5, 0, 1)
        aim[1] += tune.ox * k
        aim[2] += tune.oy * k

        th = math.atan2(aim[1], aim[0])
        v = max(self.pred.v, 2.0)
        near = np.clip((d - .8) / 1.6, 0, 1)            # 贴脸时方位角噪声极大，淡出
        # 松杆后还会惯性多转 w*tau，先扣掉
        want_w = 4.0 * (th - self.pred.w * m.tau_w) + v * math.sin(th) / max(d, 1.5)
        yaw = float(np.clip(want_w * near / m.yaw_rate, -1, 1))

        t_go = max(d / v, .22)
        climb = float(np.clip((aim[2] - self.pred.vz * m.tau_z) / (t_go * .6) / m.climb_rate, -1, 1)) * float(near ** .5)
        if abs(climb) < .05:
            climb = 0.0

        # 油门：保证转弯半径、爬升率来得及
        fwd = 1.0
        if abs(th) > .12:
            fwd = min(fwd, .8 * m.yaw_rate * d / (2 * m.speed * abs(math.sin(th)) + 1e-6))
        if abs(th) > 1.2:
            fwd = min(fwd, .15)
        if abs(aim[2]) > .6:
            fwd = min(fwd, max(.25, 1.1 * m.climb_rate * d / (abs(aim[2]) * m.speed)))
        fwd = min(float(np.clip(fwd, .12, 1)), max(tune.scale, .35))

        lost = now - self.last_seen
        if lost > .9:                       # 真丢了：原地转向最后一次看到的方向
            return Command(0.0, .75 * self.side, 0.0)
        if lost > .45:
            fwd = min(fwd, .4)
        return Command(fwd, yaw, climb)

    def sent(self, now, cmd: Command):
        self.pred.push(now, cmd)

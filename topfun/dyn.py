"""飞机的动力学模型：按键 → 倾斜、转向 → 速度、位置。"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
from numba import njit


@dataclass
class Dyn:
    """实机标定（按键脉冲试验，单位：环外半径、秒、弧度）。

    平移：按键 → 机身倾斜（两级惯性）→ 加速。前后、左右两个轴各算各的阻力：
    没推、或推的方向和速度相反时会主动刹车。斜推时力量打折。
    转向：起转慢、松手停得快。边倾斜边俯仰会把机头带偏（和真四旋翼一样），带偏后不会自己回来。"""
    Lh: float = 0.163        # 指令 → 画面 延迟：平移 / 升降 / 转向
    t1: float = 0.06
    t2: float = 0.347
    A: float = 15.5
    k: float = 1.05          # 顺着推时的阻尼（极速 = A/k）
    kb: float = 3.35         # 主动刹车的阻尼
    g: float = 0.51          # 斜推时每个轴的有效量
    Lz: float = 0.173
    tz: float = 0.40        # 升降：按住时出力慢慢上来，松手很快没有，所以短促点按几乎不动
    Az: float = 33.1
    kz: float = 4.43
    kzb: float = 5.97
    tzo: float = 0.087
    Ly: float = 0.19
    tw: float = 0.335
    tb: float = 0.115        # 松开转向键：几乎立刻刹停
    to: float = 2.5          # 按反方向：只是匀速地减，比松手刹得慢得多（每秒减多少倍 W）
    W: float = 2.69
    cy: float = 0.0          # 侧倾 × 俯仰变化 → 机头偏转
    roll: float = -0.11      # 侧倾造成的画面旋转

    def dump(self):
        return asdict(self)

    def vec(self):
        return np.array([self.t1, self.t2, self.A, self.k, self.kb, self.g, self.tz, self.Az, self.kz, self.kzb,
                         self.tw, self.W, self.tb, self.cy, self.tzo, self.to])


TURN_A, TURN_K = .26, .21   # 满转速时推力少多少、往前的阻力多多少（真机拟合；另一半圈检验：急弯推 0.6 秒的位置误差 .95 → .77）


@njit(cache=True)
def _push(vx, vy, psi, af, as_, f, s, A, k, kb, g, dt, r=0.):
    """倾角 (af, as_) 与按键 (f, s) 下推进一小步速度。"""
    c, n = math.cos(psi), math.sin(psi)
    u, v = vx * c + vy * n, -vx * n + vy * c
    r = abs(r)                                    # 转得越急，往前推得越弱、掉速越快
    m = A * (1 - TURN_A * r) * (1 - (1 - g) * min(1., 2 * abs(af * as_) / (af * af + as_ * as_ + 1e-6)))
    u += (m * af - (k * (1 + TURN_K * r) if f * u > 0 else kb) * u) * dt
    v += (m * as_ - (k if s * v > 0 else kb) * v) * dt
    return u * c - v * n, u * n + v * c


@njit(cache=True)
def spin(r, yaw, tw, tb, to, dt):
    """转速这一小步变多少（W 的倍数）。松手刹得最快；反打不会主动刹车，只是匀速减下来。"""
    if yaw == 0:
        return -r * min(1., dt / tb)
    if yaw * r < 0:
        return yaw * min(to * dt, abs(r) + dt / tw)
    return (yaw - r) * min(1., dt / tw)


VS, SLIP = 4.2, .34
DOWN = 1.                  # 按下降时力道上来的时间是上升的几倍。
LIFT = .09                 # 上升时总推力大，同样的倾角往前推得更狠；下降时相反（每单位升降速度差这么多）


@njit(cache=True)
def sag(v):
    """升降的阻尼按多大的速度算：超过 VS 以后阻尼增加得很慢，长时间俯冲会越掉越快（实测到 13）。"""
    a = abs(v)
    return v if a <= VS else math.copysign(VS + SLIP * (a - VS), v)


@njit(cache=True)
def advance(X, f, s, yaw, climb, D, dt):
    """推进一小步。X = [x y psi vx vy | bf bs af as yr | z vz zb]"""
    t1, t2, A, k, kb, g, tz, Az, kz, kzb, tw, W, tb, cy, tzo, to = D
    X[9] += spin(X[9], yaw, tw, tb, to, dt)
    e1, e2 = min(1., dt / t1), min(1., dt / t2)
    X[5] += (f - X[5]) * e1
    X[6] += (s - X[6]) * e1
    da = (X[5] - X[7]) * e2
    X[7] += da
    X[8] += (X[6] - X[8]) * e2
    X[2] += W * X[9] * dt - cy * X[8] * da
    X[3], X[4] = _push(X[3], X[4], X[2], X[7], X[8], f, s, A * min(1.4, max(.45, 1 + LIFT * X[11])), k, kb, g, dt, X[9])
    X[0] += X[3] * dt
    X[1] += X[4] * dt
    X[12] += (climb - X[12]) * min(1., dt / (tz if climb > 0 else DOWN * tz if climb < 0 else tzo))
    X[11] += (Az * X[12] - (kz if climb * X[11] > 0 else kzb) * sag(X[11])) * dt
    X[10] += X[11] * dt

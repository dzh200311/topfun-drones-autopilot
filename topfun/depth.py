"""由运动估深度：跟踪前后两帧的特征点，去掉镜头转动造成的位移，剩下的位移大小就反映远近。

已知自己的速度，所以得到的是和地图同单位（圆环半径）的真实距离，不依赖颜色和具体场景。
"""
from __future__ import annotations

import math
from collections import deque

import cv2
import numpy as np

W, H = 480, 270
F = .70 * H
CX, CY = .5 * W, .46 * H


def _hud_mask():
    m = np.full((H, W), 255, np.uint8)

    def box(x0, x1, y0, y1):
        m[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)] = 0
    box(.25, .75, 0, .10)
    box(.31, .35, .14, .62)
    box(.65, .69, .14, .62)
    box(.44, .56, .43, .49)
    box(.44, .56, .57, .64)
    box(.80, 1, .84, 1)
    box(.30, .72, .86, .94)
    return m


class MotionDepth:
    LK = dict(winSize=(13, 13), maxLevel=3,
              criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 12, .03))

    def __init__(self, gap=.09, n=260):
        self.gap, self.n = gap, n
        self.hist: deque = deque(maxlen=12)        # (t, 灰度图, 位姿)
        self.base = _hud_mask()
        self.clahe = cv2.createCLAHE(3.0, (8, 5))
        self.dbg = None
        self.odo, self.last = np.zeros(3), 0.0

    def reset(self):
        self.hist.clear()

    def prep(self, frame):
        im = cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA)
        a = cv2.cvtColor(im, cv2.COLOR_BGR2LAB)[..., 1]
        # 粉环是画上去的，不算障碍
        hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
        pink = cv2.inRange(hsv, (155, 70, 130), (178, 200, 255)) & (a > 150).astype(np.uint8) * 255
        return self.clahe.apply(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)), cv2.dilate(pink, np.ones((7, 7), np.uint8))

    def update(self, frame, t, pose, vel):
        """pose = (x, y, z, 镜头朝向 rad)，vel = 世界系速度。返回 (N,4) 数组：世界坐标 x y z 与可信度；没有结果返回 None。"""
        # 位移用速度积分，不用位置相减：位置会被地图修正带着跳
        self.odo = self.odo + np.asarray(vel) * min(.2, max(0., t - self.last))
        self.last = t
        g, pink = self.prep(frame)
        if self.hist and float(cv2.absdiff(g[::4, ::4], self.hist[-1][1][::4, ::4]).mean()) < .25:
            return None                            # 串流重复帧
        self.hist.append((t, g, self.odo))
        old = next((h for h in reversed(self.hist) if t - h[0] >= self.gap), None)
        if old is None or t - old[0] > .3:
            return None
        x, y, z, c = pose
        dx, dy, dz = self.odo - old[2]
        cs, sn = math.cos(c), math.sin(c)
        T = np.array([-dx * sn + dy * cs, -dz, dx * cs + dy * sn])     # 右 下 前
        if np.linalg.norm(T) < .25:
            return None
        mask = self.base & ~pink
        p1 = cv2.goodFeaturesToTrack(g, self.n, .012, 6, mask=mask, blockSize=5)
        if p1 is None or len(p1) < 25:
            return None
        p0, st, _ = cv2.calcOpticalFlowPyrLK(g, old[1], p1, None, **self.LK)
        pb, st2, _ = cv2.calcOpticalFlowPyrLK(old[1], g, p0, None, **self.LK)
        ok = (st[:, 0] > 0) & (st2[:, 0] > 0) & (np.abs(pb - p1).max((1, 2)) < .7)
        p1, p0 = p1[ok, 0], p0[ok, 0]
        if len(p1) < 20:
            return None
        u, v = (p1[:, 0] - CX) / F, (p1[:, 1] - CY) / F
        fu, fv = (p1[:, 0] - p0[:, 0]) / F, (p1[:, 1] - p0[:, 1]) / F
        ax, ay = -T[0] + u * T[2], -T[1] + v * T[2]                    # 平移引起的方向，乘以 1/距离
        an = np.hypot(ax, ay) + 1e-6
        nx, ny = -ay / an, ax / an                                     # 垂直于它的分量只来自转动
        A = np.column_stack([nx * u * v + ny * (1 + v * v), -nx * (1 + u * u) - ny * u * v, nx * v - ny * u])
        b = nx * fu + ny * fv
        w = np.ones(len(u))
        for _ in range(8):
            R = np.linalg.solve(A.T @ (A * w[:, None]) + 1e-6 * np.eye(3), A.T @ (b * w))
            r = np.abs(A @ R - b)
            w = 1 / (1 + (r / .004) ** 2)
        gu = fu - (R[0] * u * v - R[1] * (1 + u * u) + R[2] * v)
        gv = fv - (R[0] * (1 + v * v) - R[1] * u * v - R[2] * u)
        rho = (gu * ax + gv * ay) / (an * an)
        se = .5 / F / an                                               # 1/距离 的误差
        good = (r < .009) & (rho > 3.0 * se) & (rho < 1.6) & (rho > .035) & (np.hypot(fu, fv) * F > .8)
        self.dbg = (p1, rho, good, R, float(np.median(r)))
        if good.sum() == 0:
            return np.zeros((0, 4))
        D = 1 / rho[good]
        rx, up = u[good] * D, -v[good] * D
        return np.column_stack([x + D * cs - rx * sn, y + D * sn + rx * cs, z + up,
                                np.clip(rho[good] / se[good] / 10, 0, 1)])

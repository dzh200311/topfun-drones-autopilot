"""视觉陀螺仪：从相邻两帧的画面运动直接算出镜头转了多少度，不靠方位条上的字母（白天看不清）。

远近不同的点，平移造成的位移大小不同，但都沿着“运动方向”；垂直于它的那部分只来自转动，用它解出转角。
"""
from __future__ import annotations

from collections import deque

import cv2
import numpy as np

from .control import FOCAL

W, H = 480, 270
F = FOCAL * H
CX, CY = .5 * W, .46 * H


def _hud_mask():
    m = np.full((H, W), 255, np.uint8)
    for x0, x1, y0, y1 in ((.25, .75, 0, .10), (.31, .35, .14, .62), (.65, .69, .14, .62), (.44, .56, .43, .49),
                           (.44, .56, .57, .64), (.80, 1, .84, 1), (.30, .72, .86, .94)):
        m[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)] = 0
    return m


class Gyro:
    LK = dict(winSize=(15, 15), maxLevel=4,
              criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 12, .03))

    def __init__(self, n=160):
        self.n, self.last, self.base = n, None, _hud_mask()
        self.way = None                            # (时刻, 飞行方向偏机头右侧多少弧度, 标准差, 内点比例)，见 course
        self.slips: deque = deque(maxlen=20)
        self.slip = -1e9, 1.0                      # (时刻, 画面平移速度)，见 moved
        self.clahe = cv2.createCLAHE(3.0, (8, 5))

    def reset(self):
        self.last = None

    def prep(self, frame, t):
        """只和画面有关的那一半（占绝大部分时间），可以提前放到别的线程里算；不改任何状态。"""
        im = cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA)
        g = self.clahe.apply(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
        if self.last is None or t - self.last[0] > .4:
            return t, g, "first", None, None
        old = self.last[1]
        if float(cv2.absdiff(g[::4, ::4], old[::4, ::4]).mean()) < .25:
            return t, g, "same", None, None        # 串流重复帧：不更新基准，等下一帧
        p0 = cv2.goodFeaturesToTrack(old, self.n, .01, 9, mask=self.base, blockSize=5)
        if p0 is None or len(p0) < 20:
            return t, g, "", None, None
        p1, st, _ = cv2.calcOpticalFlowPyrLK(old, g, p0, None, **self.LK)
        pb, s2, _ = cv2.calcOpticalFlowPyrLK(g, old, p1, None, **self.LK)
        ok = (st[:, 0] > 0) & (s2[:, 0] > 0) & (np.abs(pb - p0).max((1, 2)) < .7)
        return t, g, "", p0[ok, 0], p1[ok, 0]

    def update(self, frame, t, vel=None, turn=0.0, ready=None):
        """vel = 机体系速度（右, 下, 前），turn = 飞控预计的右转角速度，ready = 这一帧提前算好的 prep。
        返回 (上一帧时刻, 右转弧度, 内点比例)；算不出来返回 None。"""
        _, g, how, p0, p1 = ready if ready is not None and ready[0] == t else self.prep(frame, t)
        t0 = self.last[0] if self.last is not None else t
        if how == "same":
            return t0, 0.0, 0.0
        self.last = (t, g)
        if how == "first" or p1 is None or len(p1) < 15:
            return None
        self.slips.append((t, self.moved(p0, p1) / (t - t0)))
        q = [b for a, b in self.slips if a > t - .4]
        self.slip = t, float(np.median(q)) if len(q) > 5 else 1.0
        r = self.solve(p0, p1, t0, vel, turn * (t - t0))
        self.way = None
        if vel is not None and np.linalg.norm(vel) > 4 and self.slip[1] > .1:
            self.way = (t, *self.course(p0, p1, np.asarray(vel, float), r[1] if r[2] > .4 else turn * (t - t0)))
        return r

    @staticmethod
    def moved(p0, p1):
        """扣掉镜头转动以后，画面还剩多少位移（六成分位数）。顶在东西上飞不动时接近 0。"""
        u, v = (p1[:, 0] - CX) / F, (p1[:, 1] - CY) / F
        f = (p1 - p0) / F
        J = np.stack([np.column_stack([u * v, -(1 + u * u), v]), np.column_stack([1 + v * v, -u * v, -u])], 1)
        P = np.diag([1 / .03, 1 / .05, 1 / .03]) ** 2 * .003 ** 2
        w, R = np.ones(len(u)), np.zeros(3)
        for _ in range(6):
            q = np.hypot(*(np.einsum('nij,j->ni', J, R) - f).T)
            w = 1 / (1 + (q / .003) ** 2)
            R = np.linalg.solve(np.einsum('nij,nik,n->jk', J, J, w) + P, np.einsum('nij,ni,n->j', J, f, w))
        return float(np.percentile(np.hypot(*(np.einsum('nij,j->ni', J, R) - f).T), 60))

    @staticmethod
    def course(p0, p1, vel, turn):
        """连转动带平移方向一起解：返回 (飞行方向相对镜头偏右多少弧度, 标准差, 内点比例)。
        机头朝哪和往哪飞是两回事，侧滑全靠它量。vel 机体系速度（右, 下, 前）只当初值和弱约束。"""
        m = .5 * (p0 + p1)
        u, v = (m[:, 0] - CX) / F, (m[:, 1] - CY) / F
        f = (p1 - p0) / F
        J = np.stack([np.column_stack([u * v, -(1 + u * u), v]), np.column_stack([1 + v * v, -u * v, -u])], 1)
        n = float(np.linalg.norm(vel)) + 1e-6
        x0 = np.array([np.arctan2(vel[0], vel[2]), np.arcsin(np.clip(-vel[1] / n, -1, 1)), 0., turn, 0.])
        W0 = np.array([1 / .6, 1 / .3, 1 / .02, 1 / .01, 1 / .02]) ** 2
        x, c = x0.copy(), .003
        for it in range(14):
            ca, sa, ce, se = np.cos(x[0]), np.sin(x[0]), np.cos(x[1]), np.sin(x[1])
            T = np.array([sa * ce, -se, ca * ce])
            Ta, Te = np.array([ca * ce, 0., -sa * ce]), np.array([-sa * se, -ce, -ca * se])
            d = f - np.einsum('nij,j->ni', J, x[2:])
            ax, ay = -T[0] + u * T[2], -T[1] + v * T[2]
            an = np.hypot(ax, ay) + .02
            e = (-ay * d[:, 0] + ax * d[:, 1]) / an
            cols = [(-(-q[1] + v * q[2]) * d[:, 0] + (-q[0] + u * q[2]) * d[:, 1]) / an for q in (Ta, Te)]
            cols += [-(-ay * J[:, 0, k] + ax * J[:, 1, k]) / an for k in range(3)]
            B = np.column_stack(cols)
            w = 1 / (1 + (e / c) ** 2)
            A = (B * w[:, None]).T @ B / c ** 2 + np.diag(W0)
            g = B.T @ (e * w) / c ** 2 + W0 * (x - x0)
            step = np.linalg.solve(A, g)
            x = x - np.clip(step, -.3, .3)
            if np.abs(step).max() < 1e-4:
                break
        s = float(np.sqrt(np.linalg.inv(A)[0, 0]))
        return float(x[0]), s, float((np.abs(e) < .0045).mean())

    MODE = 1

    @classmethod
    def solve(cls, p0, p1, t0, vel=None, guess=0.0):
        u, v = (p1[:, 0] - CX) / F, (p1[:, 1] - CY) / F
        fu, fv = (p1[:, 0] - p0[:, 0]) / F, (p1[:, 1] - p0[:, 1]) / F
        J = np.stack([np.column_stack([u * v, -(1 + u * u), v]), np.column_stack([1 + v * v, -u * v, -u])], 1)     # n×2×3
        f = np.column_stack([fu, fv])
        prior = np.array([0., guess, 0.])
        P = np.diag([1 / .03, 1 / .015, 1 / .03]) ** 2 * .003 ** 2 * (1 if cls.MODE else 1e-6)      # 预计转角只当弱约束
        T = np.array([0., 0., 1.]) if vel is None or np.linalg.norm(vel) < 1 else np.asarray(vel, float) / np.linalg.norm(vel)
        if vel is not None and np.linalg.norm(vel) < 1:
            # 几乎不动：全部位移都来自转动
            R, w = prior, np.ones(len(u))
            for _ in range(8):
                q = np.hypot(*(np.einsum('nij,j->ni', J, R) - f).T)
                w = 1 / (1 + (q / .003) ** 2)
                R = np.linalg.solve(np.einsum('nij,nik,n->jk', J, J, w) + P, np.einsum('nij,ni,n->j', J, f, w) + P @ prior)
            return t0, float(R[1]), float((q < .006).mean())
        ax, ay = -T[0] + u * T[2], -T[1] + v * T[2]
        an = np.hypot(ax, ay) + 1e-6
        N = np.column_stack([-ay / an, ax / an])
        B, y = np.einsum('ni,nij->nj', N, J), (N * f).sum(1)
        R = prior
        for _ in range(12):
            q = np.abs(B @ R - y)
            w = 1 / (1 + (q / .003) ** 2)
            R = np.linalg.solve((B * w[:, None]).T @ B + P, B.T @ (y * w) + P @ prior)
        return t0, float(R[1]), float((q < .006).mean())

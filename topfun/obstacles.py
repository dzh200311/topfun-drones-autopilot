"""障碍地图：三维占据网格。

每个测到的点给所在格加分，从自己到这个点之间视线穿过的格子扣分（能看过去就说明是空的），
远处测距误差大所以分量轻。规划时取飞行高度附近的一层，换算成“离障碍多近、要罚多少”。
只用本次飞行实时测到的：两次飞行的位置估计会差两三个单位，旧障碍叠上来反而堵路。
"""
from __future__ import annotations

import math

import cv2
import numpy as np
from numba import njit

CELL = .5
N = 60                       # 局部网格 60 格，以自己为中心约 ±15
KEEP = .95                   # 离障碍小于这个距离就开始罚
NX, NZ = 640, 64             # 世界网格取模存放：320 × 320 × 32 个单位，一条赛道放得下
FREE = np.zeros((N, N))
WORST = 7.0                  # 从障碍正中穿过，相当于每单位路程多飞这么多
OCC = 3.0                    # 达到这个分数算有东西


@njit(cache=True)
def _ray(L, p, q):
    n = 0
    for k in range(q.shape[0]):
        dx, dy, dz = q[k, 0] - p[0], q[k, 1] - p[1], q[k, 2] - p[2]
        D = math.sqrt(dx * dx + dy * dy + dz * dz)
        if D > 15 or D < .3:
            continue
        end = D - .4 - .12 * D
        lx = ly = lz = -99999
        for s in range(1, int(end / .3)):
            t = s * .3 / D
            ix, iy, iz = int(math.floor((p[0] + dx * t) * 2)), int(math.floor((p[1] + dy * t) * 2)), \
                int(math.floor((p[2] + dz * t) * 2))
            if ix == lx and iy == ly and iz == lz:
                continue
            lx, ly, lz = ix, iy, iz
            i, j, m = ix % L.shape[0], iy % L.shape[1], iz % L.shape[2]
            if L[i, j, m] > -2:
                L[i, j, m] -= .35
        i, j, m = int(math.floor(q[k, 0] * 2)) % L.shape[0], int(math.floor(q[k, 1] * 2)) % L.shape[1], \
            int(math.floor(q[k, 2] * 2)) % L.shape[2]
        L[i, j, m] = min(12.0, L[i, j, m] + 2.2 * q[k, 3] * min(1.0, max(.3, 5.0 / D)))
        n += 1
    return n


@njit(cache=True)
def _slice(L, px, py, pz, m, n, hop, g):
    """飞行高度附近（下 .4 上 .7）的占据分合计。"""
    x0, y0 = math.floor((px - N * CELL / 2) * 2), math.floor((py - N * CELL / 2) * 2)
    Lm = max(1.0, math.hypot(m[0] - px, m[1] - py))
    has, hit = n[0] == n[0], 0
    for i in range(N):
        for j in range(N):
            x, y = (x0 + i + .5) * CELL, (y0 + j + .5) * CELL
            d = math.hypot(x - px, y - py)
            v = 0.0
            if math.hypot(x - m[0], y - m[1]) > .95 and d > .6 and not (has and math.hypot(x - n[0], y - n[1]) < .95):
                z = pz + (m[2] + hop - pz) * min(1.0, d / Lm)
                if has:
                    z += (n[2] - m[2]) * min(1.0, max(0.0, (d - Lm) / 12))
                a, b = int(math.floor((z - .4) * 2 + .5)), int(math.floor((z + .7) * 2 - .5))
                for k in range(a, b + 1):
                    v += max(0.0, L[int(x0 + i) % L.shape[0], int(y0 + j) % L.shape[1], k % L.shape[2]])
            g[i, j] = v
            hit += v > 0
    return hit, x0 * CELL, y0 * CELL


class Obstacles:
    def __init__(self):
        self.L = np.zeros((NX, NX, NZ), np.float32)
        self.g = np.zeros((N, N), np.float32)
        self.c = np.zeros(3)

    def add(self, pts, pos):
        self.c = np.asarray(pos, float).copy()
        if pts is not None and len(pts):
            _ray(self.L, self.c, np.ascontiguousarray(pts, dtype=np.float64))

    def grid(self, pos, m, n, hop=0.0):
        """返回 (代价网格, 左下角 x, y)。m 当前环，n 下一环（可为 nan）。"""
        hit, x0, y0 = _slice(self.L, *map(float, pos), np.asarray(m, float), np.asarray(n, float), hop, self.g)
        if not hit:
            return FREE, x0, y0
        # 测距误差会把一个物体摊到相邻几格，合起来看
        occ = (self.g >= OCC) | (cv2.blur(np.maximum(self.g, 0), (3, 3)) * 9 >= 1.7 * OCC) & (self.g > .7)
        if not occ.any():
            return FREE, x0, y0
        far = cv2.distanceTransform((~occ).astype(np.uint8), cv2.DIST_L2, 5) * CELL
        # 假障碍最多让它多绕几个单位，不会堵死
        return WORST * np.clip(1.6 * (1 - far / KEEP), 0, 1).astype(np.float64) ** 2, x0, y0

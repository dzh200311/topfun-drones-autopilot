"""滚动规划：每一拍从当前状态出发，用束搜索往前推几秒，同时考虑后面好几个环。

一步 = 按住一组键 0.15 秒（平移键 COMBO × 转向 3 种）。每层把相近的状态合并，只留最有希望的若干个。
平移只留“推满前”一种，省下的计算量用来看得更远（3 秒，大约后面两个环）。
"""
from __future__ import annotations

import math

import numpy as np
from numba import njit, prange

from .dyn import DOWN, sag, spin

RAD = math.pi / 180
# 平时束搜索只搜第 1 种（全速向前，靠转机头过弯），细修时才用上收油、侧移、刹车：只会往前推，急弯转不进学到的通道
COMBO = np.array([[1., 0.], [1., 1.], [1., -1.], [0., 0.], [0., 1.], [0., -1.], [-1., 0.], [-1., 1.], [-1., -1.]])
STEP = .15
SUB = 3
# 偏离环心、飞出代价图、目标出视野的罚分权重，剪枝宽度，离开航线的终值权重，慢飞，多近就不管视野，换一次平移键罚多少秒，平移键至少按几格，当前键还要按几格
TUNE = np.array([.6, .2, .1, 2.5, 1., .3, 3., .015, 1., 0., .8])      # 末项：过环时机头和飞得快的那几圈差多少（见 learn.stances），每弧度罚几秒
CELL = .4                # 代价图一格多大
NT = 14                  # 哈希表 2^14 格


@njit(cache=True, fastmath=True)
def _step(X, f, s, w, D, dt):
    """只算水平运动的 advance（见 nav.advance），X = [x y psi vx vy | bf bs af as yr]。"""
    t1, t2, A, k, kb, g, W, tb, cy, tw, to = D[0], D[1], D[2], D[3], D[4], D[5], D[11], D[12], D[13], D[10], D[15]
    X[9] += spin(X[9], w, tw, tb, to, dt)
    X[5] += (f - X[5]) * dt / t1
    X[6] += (s - X[6]) * dt / t1
    da = (X[5] - X[7]) * dt / t2
    X[7] += da
    X[8] += (X[6] - X[8]) * dt / t2
    X[2] += W * X[9] * dt - cy * X[8] * da
    c, n = math.cos(X[2]), math.sin(X[2])
    u, v, af, as_ = X[3] * c + X[4] * n, -X[3] * n + X[4] * c, X[7], X[8]
    m = A * (1 - (1 - g) * min(1., 2 * abs(af * as_) / (af * af + as_ * as_ + 1e-6)))
    u += (m * af - (k if f * u > 0 else kb) * u) * dt
    v += (m * as_ - (k if s * v > 0 else kb) * v) * dt
    X[3], X[4] = u * c - v * n, u * n + v * c
    X[0] += X[3] * dt
    X[1] += X[4] * dt


@njit(cache=True, fastmath=True)
def _seg(px, py, ax, ay, bx, by):
    ux, uy = bx - ax, by - ay
    t = min(1., max(0., ((px - ax) * ux + (py - ay) * uy) / (ux * ux + uy * uy + 1e-9)))
    return math.hypot(px - ax - t * ux, py - ay - t * uy)


@njit(cache=True, fastmath=True)
def _tgo(px, py, vx, vy, psi, mx, my, vm, tau):
    """飞到 (mx, my) 还要多久的粗估：直线时间 + 起速 + 横向速度和机头没对准的代价。"""
    dx, dy = mx - px, my - py
    d = math.hypot(dx, dy) + 1e-6
    vp, vn = (vx * dx + vy * dy) / d, abs(-vx * dy + vy * dx) / d
    h = abs((math.atan2(dy, dx) - psi + math.pi) % (2 * math.pi) - math.pi)
    return d / vm + tau * (1 - vp / vm) + tau * vn / vm * (.5 + 3. / (d + 2.)) + .22 * h * min(1., d / 4)


@njit(cache=True, fastmath=True)
def _after(x, y, vx, vy, psi, nx, ny, qx, qy, vm, tau):
    """到了 n 再转去 q，比匀速直飞多花多少时间。"""
    dx, dy = nx - x, ny - y
    d = math.hypot(dx, dy) + 1e-6
    w = min(1., d / 3.)
    c = w * _tgo(nx, ny, .9 * vm * dx / d, .9 * vm * dy / d, math.atan2(dy, dx), qx, qy, vm, tau)
    if w < 1:
        c += (1 - w) * _tgo(nx, ny, vx, vy, psi, qx, qy, vm, tau)
    return c - math.hypot(qx - nx, qy - ny) / vm


@njit(cache=True, fastmath=True)
def _value(X, i, P, rest, vm, tau, coast):
    """coast：松手后机头还会转多少（每单位转速）。"""
    n, psi = P.shape[0], X[2] + coast * X[9]
    if i >= n:
        return 0.
    tail, Q, J, C = rest
    if len(Q):                                     # 有高手的整条轨迹：离他哪一刻最像，就还要飞他剩下的那么久
        best = 1e9
        for j in range(J[i], J[i + 1] + 1):
            dx, dy = X[0] - Q[j, 0], X[1] - Q[j, 1]
            c = Q[j, 5] + C[0] * math.hypot(dx, dy) / vm
            if c < best:
                c += C[1] * tau * math.hypot(X[3] - Q[j, 2], X[4] - Q[j, 3]) / vm
                c += C[2] * abs((psi - Q[j, 4] + math.pi) % (2 * math.pi) - math.pi)
                best = min(best, c)
        # 离示范再近，没穿过的环也得去穿。C[3]：0 不管，1 一直这么算，2 只在已经从环旁边错过去之后算
        if C[3] == 0 or C[3] == 2 and (P[i, 0] - X[0]) * X[3] + (P[i, 1] - X[1]) * X[4] > 0:
            return best
        return max(best, _tgo(X[0], X[1], X[3], X[4], psi, P[i, 0], P[i, 1], vm, tau) + Q[J[i + 1], 5])
    v = _tgo(X[0], X[1], X[3], X[4], psi, P[i, 0], P[i, 1], vm, tau)
    if i + 1 < n:
        v += math.hypot(P[i + 1, 0] - P[i, 0], P[i + 1, 1] - P[i, 1]) / vm
        v += _after(X[0], X[1], X[3], X[4], psi, P[i, 0], P[i, 1], P[i + 1, 0], P[i + 1, 1], vm, tau)
        if i + 2 < n:
            v += _after(P[i, 0], P[i, 1], 0., 0., 0., P[i + 1, 0], P[i + 1, 1], P[i + 2, 0], P[i + 2, 1], vm, tau)
    return v + tail[min(i + 2, n)]


@njit(cache=True, fastmath=True)
def _pull(X, i, P, K, G, gx, gy):
    """看到的这段时间末尾还离着航线：后面还得付的代价。没有这一项，偏出去之后停着不动反而最“便宜”。"""
    if i >= P.shape[0]:
        return 0.
    # G[i + 1]：从每格绕开危险处飞到第 i 个目标，比直飞多付多少。有了它，停在危险处前面不动就不会显得便宜
    ix, iy = int((X[0] - gx) / CELL), int((X[1] - gy) / CELL)
    jx, jy = min(G.shape[1] - 1, max(0, ix)), min(G.shape[2] - 1, max(0, iy))
    return K[4] * (G[i + 1, jx, jy] + .2 * CELL * (abs(ix - jx) + abs(iy - jy)))


@njit(cache=True, fastmath=True)
def _sub(X, i, c, f, s, w, t, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy):
    """走一小步（0.05 秒），X 就地更新，t 为走完时的时刻。返回 (第几个目标, 累计罚分)。"""
    n, dt = P.shape[0], STEP / SUB
    ox, oy = X[0], X[1]
    _step(X, f, s, w, D, dt)
    if i >= n:
        return i, c
    d = _seg(P[i, 0], P[i, 1], ox, oy, X[0], X[1])
    sp = math.hypot(X[3], X[4])
    # 还在往里靠就先不算穿过，等走到最近点再算
    if Vc[i] < 0:                                  # 拐点只是路标：越过它的横线就算，偏了也不用绕回去
        ax, ay = (A0[0], A0[1]) if i == 0 else (P[i - 1, 0], P[i - 1, 1])
        ux, uy, wx, wy = P[i, 0] - ax, P[i, 1] - ay, P[i + 1, 0] - P[i, 0], P[i + 1, 1] - P[i, 1]
        a, b = math.hypot(ux, uy) + 1e-6, math.hypot(wx, wy) + 1e-6
        gx_, gy_ = ux / a + wx / b, uy / a + wy / b
        # 甩宽了从远处越过去也算；否则往前飞再远都以为还得回来补，宁可原地兜一圈
        if (X[0] - P[i, 0]) * gx_ + (X[1] - P[i, 1]) * gy_ > 0 and (d < 4. or d < 14. and (ox - P[i, 0]) * gx_ + (oy - P[i, 1]) * gy_ <= 0):
            c += .1 * max(0., min(d, 5.) - R[i])
            i += 1
    elif d < R[i] and (d < .15 or (P[i, 0] - X[0]) * X[3] + (P[i, 1] - X[1]) * X[4] <= 0):
        c += K[0] * d * d + 2.5 * max(0., Tz[i] - t) + .05 * max(0., sp - Vc[i]) ** 2
        if P[i, 2] < 90.:
            c += K[10] * min(.6, max(0., abs((X[2] - P[i, 2] + math.pi) % (2 * math.pi) - math.pi) - .1))
        i += 1
        if i == n:
            return i, c + t - 1e3                  # 飞完了：后面的时间不再计
    ix, iy = int((X[0] - gx) / CELL), int((X[1] - gy) / CELL)
    if 0 <= ix < G.shape[1] and 0 <= iy < G.shape[2]:       # 按路程罚，不按时间罚：慢速通过不吃亏，原地等也不占便宜
        c += G[n + 1 + i if G.shape[0] > n + 1 else 0, ix, iy] * sp * dt      # 后面 n 层：飞向第 i 个目标时用的过路费
    else:
        c += K[1] * sp * dt
    lag = .6 * D[2] / D[3]
    if sp < lag and i < n - 1:                     # “等一会再走”和“现在就走”估出来差不多时会一直拖：慢本身就要罚
        c += K[5] * (1 - sp / lag) * dt
    if sp > vlim:
        c += .3 * (sp - vlim) ** 2 * dt
    dx, dy = P[i, 0] - X[0], P[i, 1] - X[1]        # 目标尽量留在视野里：看得见环，位置才准
    if dx * dx + dy * dy > K[6] * K[6]:
        h = abs((math.atan2(dy, dx) - X[2] + math.pi) % (2 * math.pi) - math.pi)
        if h > .55:
            c += K[2] * (h - .55) * dt
    return i, c


@njit(cache=True, parallel=True, fastmath=True, nogil=True)
def beam(X0, j0, P, A0, R, Tz, Vc, rest, D, B, T, K, vlim, G, gx, gy, old, keep, nc):
    """返回 (每 0.05 秒一格的按键序列, 估值, 到第一个目标的时间)。old：上一拍方案剩下的部分，没有明显更好的就沿用。j0：此刻按着的键。

    P 目标点序列，A0 上一个目标，R 各点的命中半径，Tz 各点最早能对准高度的时刻，Vc 穿过各点时的限速。"""
    vm, tau = D[2] / D[3], 1 / D[3] + .25
    XS, XO = np.zeros((B, 10)), np.zeros((B * nc * 3, 10))
    IS, IO, CS, CO, VO = np.zeros(B, np.int64), np.zeros(B * nc * 3, np.int64), np.zeros(B), np.zeros(B * nc * 3), np.zeros(B * nc * 3)
    par = np.zeros((T, B), np.int32)
    XS[0] = X0
    JS = np.full(B, j0)
    m = 1
    tab, mask = np.zeros(1 << NT, np.int64), (1 << NT) - 1
    for t in range(T):
        for a in prange(m):
            for j in range(nc * 3):
                k = a * nc * 3 + j
                XO[k] = XS[a]
                f, s, w = COMBO[j // 3, 0], COMBO[j // 3, 1], float(j % 3 - 1)
                i, c = IS[a], CS[a] + K[7] * (j // 3 != JS[a] // 3) + .012 * (j % 3 != JS[a] % 3) + .006 * (w != 0)      # 少换键
                for q in range(SUB):
                    i, c = _sub(XO[k], i, c, f, s, w, t * STEP + (q + 1) * STEP / SUB, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy)
                IO[k], CO[k], VO[k] = i, c, c + _value(XO[k], i, P, rest, vm, tau, D[11] * D[12]) + _pull(XO[k], i, P, K, G, gx, gy)
        M = m * nc * 3
        tab[:] = -1
        cut = VO[:M].min() + K[3]
        for k in range(M):                         # 相近的状态只留最好的
            if VO[k] > cut:
                continue
            X = XO[k]
            h = IO[k]
            for v in (X[0] * 2.5, X[1] * 2.5, X[3] * .8, X[4] * .8, X[2] * 3., X[5] * 1.4, X[6] * 1.4, X[9] * 2.5):
                h = h * 1000003 + int(round(v)) + 7919
            h = (h ^ (h >> 17)) & mask
            if tab[h] < 0 or VO[k] < VO[tab[h]]:
                tab[h] = k
        o = tab[tab >= 0]
        o = o[np.argsort(VO[o])][:B]
        m = len(o)
        for a in range(m):
            k = o[a]
            XS[a] = XO[k]
            IS[a], CS[a], par[t, a], JS[a] = IO[k], CO[k], k, k % (nc * 3)
    seq = np.zeros(T * SUB, np.int64)
    a = 0
    for t in range(T - 1, -1, -1):
        k = par[t, a]
        seq[t * SUB:(t + 1) * SUB], a = k % (nc * 3), k // (nc * 3)
    best = VO[par[T - 1, 0]]
    if old[0] >= 0:
        v, h = _run(X0, j0, old, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy)
        if v < best + keep:
            return old, v, h
    return seq, best, _run(X0, j0, seq, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy)[1]


@njit(cache=True, fastmath=True)
def _run(X0, j0, seq, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy):
    """照着按键序列走一遍，返回 (估值, 到第一个目标的时间)。"""
    X, i, c, hit = X0.copy(), 0, 0., 9.
    for t in range(len(seq)):
        j = seq[t]
        c += K[7] * (j // 3 != j0 // 3) + .012 * (j % 3 != j0 % 3) + (.006 / SUB) * (j % 3 != 1)
        j0 = j
        i, c = _sub(X, i, c, COMBO[j // 3, 0], COMBO[j // 3, 1], float(j % 3 - 1), (t + 1) * STEP / SUB, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy)
        if i > 0 and hit > 8:
            hit = (t + 1) * STEP / SUB
    return c + _value(X, i, P, rest, D[2] / D[3], 1 / D[3] + .25, D[11] * D[12]) + _pull(X, i, P, K, G, gx, gy), hit


LENS = np.array([1, 3, 6, 10])
DELTA = np.array([-.5, .5, -.2, .2])       # 摇杆量每次试着改多少
NEAR = 14                                  # 只改最近这么多格：再远的反正还要重算
EASE = .008                                # 摇杆每动一整格罚多少秒：差不多的方案里挑手稳的


@njit(cache=True, fastmath=True)
def _fly(X, i, c, U, a, u0, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy, cap):
    """从第 a 格起照连续摇杆量 U 走到底，返回估值。"""
    f0, s0, w0 = u0
    for t in range(a, len(U)):
        f, s, w = U[t, 0], U[t, 1], U[t, 2]
        c += EASE * (abs(f - f0) + abs(s - s0) + abs(w - w0)) + .002 * abs(w)
        f0, s0, w0 = f, s, w
        i, c = _sub(X, i, c, f, s, w, (t + 1) * STEP / SUB, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy)
        if c > cap:
            return 1e9
    return c + _value(X, i, P, rest, D[2] / D[3], 1 / D[3] + .25, D[11] * D[12]) + _pull(X, i, P, K, G, gx, gy)


@njit(cache=True, parallel=True, fastmath=True, nogil=True)
def trim(X0, u0, U, old, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy, rounds, lo):
    """有真摇杆时：在按键方案（U）上把前、侧、转三个量连续微调。old 是上一拍的方案，更省就从它改起。lo：最多收油到多少。"""
    n, N = len(U), len(LENS) * len(DELTA) * 3
    best = _fly(X0.copy(), 0, 0., U, 0, (u0[0], u0[1], u0[2]), P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy, 1e8)
    if len(old) == n:
        v = _fly(X0.copy(), 0, 0., old, 0, (u0[0], u0[1], u0[2]), P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy, 1e8)
        if v < best + .02:
            best, U = v, old
    U = U.copy()
    m = min(n, NEAR)
    XS, IS, CS = np.zeros((m + 1, 10)), np.zeros(m + 1, np.int64), np.zeros(m + 1)
    V = np.zeros(m * N)
    for _ in range(rounds):
        X, i, c = X0.copy(), 0, 0.
        XS[0], IS[0], CS[0] = X0, 0, 0.
        f0, s0, w0 = u0[0], u0[1], u0[2]
        for t in range(m):
            f, s, w = U[t, 0], U[t, 1], U[t, 2]
            c += EASE * (abs(f - f0) + abs(s - s0) + abs(w - w0)) + .002 * abs(w)
            f0, s0, w0 = f, s, w
            i, c = _sub(X, i, c, f, s, w, (t + 1) * STEP / SUB, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy)
            XS[t + 1], IS[t + 1], CS[t + 1] = X, i, c
        for q in prange(m * N):
            t0, a, L, d = q // N, q % 3, LENS[q % N // 3 // len(DELTA)], DELTA[q % N // 3 % len(DELTA)]
            V[q] = 1e9
            z = min(1., max(lo if a == 0 else -1., U[t0, a] + d))
            if abs(z - U[t0, a]) < .02:
                continue
            Y = U.copy()
            for t in range(t0, min(n, t0 + L)):
                Y[t, a] = min(1., max(lo if a == 0 else -1., U[t, a] + d))
            b = (u0[0], u0[1], u0[2]) if t0 == 0 else (U[t0 - 1, 0], U[t0 - 1, 1], U[t0 - 1, 2])
            V[q] = _fly(XS[t0].copy(), IS[t0], CS[t0], Y, t0, b, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy, best + 1500.)
        q = int(V.argmin())
        if V[q] > best - .0015:
            break
        best = V[q]
        t0, a, L, d = q // N, q % 3, LENS[q % N // 3 // len(DELTA)], DELTA[q % N // 3 % len(DELTA)]
        for t in range(t0, min(n, t0 + L)):
            U[t, a] = min(1., max(lo if a == 0 else -1., U[t, a] + d))
    return U, best


@njit(cache=True, parallel=True, fastmath=True, nogil=True)
def polish(X0, j0, seq, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy, rounds, nc):
    """束搜索每步 0.15 秒、相近状态又合并过，方案比较粗。这里反复试着改一小段的平移键或转向键，每轮留最好的改动。"""
    n, N = len(seq), len(LENS)
    seq = seq.copy()
    vm, tau = D[2] / D[3], 1 / D[3] + .25
    best, hit = _run(X0, j0, seq, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy)
    XS, IS, CS = np.zeros((n + 1, 10)), np.zeros(n + 1, np.int64), np.zeros(n + 1)
    M = n * N * (nc + 3)
    V = np.zeros(M)
    for _ in range(rounds):
        XS[0], IS[0], CS[0] = X0, 0, 0.
        X, i, c, a = X0.copy(), 0, 0., j0
        for t in range(n):                         # 沿现在的方案记下每一格的状态，改哪一格就从哪一格接着算
            j = seq[t]
            c += K[7] * (j // 3 != a // 3) + .012 * (j % 3 != a % 3) + (.006 / SUB) * (j % 3 != 1)
            a = j
            i, c = _sub(X, i, c, COMBO[j // 3, 0], COMBO[j // 3, 1], float(j % 3 - 1), (t + 1) * STEP / SUB, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy)
            XS[t + 1], IS[t + 1], CS[t + 1] = X, i, c
        for m in prange(M):
            t0, L, q = m // (N * (nc + 3)), LENS[m // (nc + 3) % N], m % (nc + 3)
            V[m] = 1e9
            if t0 + L > n or (seq[t0] // 3 == q or L < K[8] or t0 < K[9] if q < nc else seq[t0] % 3 == q - nc):
                continue
            X, i, c = XS[t0].copy(), IS[t0], CS[t0]
            a = seq[t0 - 1] if t0 else j0
            for t in range(t0, n):
                j = seq[t]
                if t < t0 + L:
                    j = q * 3 + j % 3 if q < nc else j // 3 * 3 + q - nc
                c += K[7] * (j // 3 != a // 3) + .012 * (j % 3 != a % 3) + (.006 / SUB) * (j % 3 != 1)
                a = j
                i, c = _sub(X, i, c, COMBO[j // 3, 0], COMBO[j // 3, 1], float(j % 3 - 1), (t + 1) * STEP / SUB, P, A0, R, Tz, Vc, D, K, vlim, G, gx, gy)
                if c > best + 1500.:
                    break
            V[m] = c + _value(X, i, P, rest, vm, tau, D[11] * D[12]) + _pull(X, i, P, K, G, gx, gy)
        m = int(V.argmin())
        if V[m] > best - .002:
            break
        best = V[m]
        t0, L, q = m // (N * (nc + 3)), LENS[m // (nc + 3) % N], m % (nc + 3)
        for t in range(t0, t0 + L):
            seq[t] = q * 3 + seq[t] % 3 if q < nc else seq[t] // 3 * 3 + q - nc
    return seq, best, _run(X0, j0, seq, P, A0, R, Tz, Vc, rest, D, K, vlim, G, gx, gy)[1]


@njit(cache=True, fastmath=True)
def field(segs, hits, gx, gy, nx, ny, wd, free=.15, cap=1.):
    """代价图：离航线走廊多远、离撞过的地方多近（每单位路程罚多少秒）。

    segs 每行 (x1, y1, x2, y2, 半宽, 是否干净飞过)，hits 每行 (x, y, 分量)。"""
    D, F = np.full((nx, ny), 1e9), np.full((nx, ny), 1e9)
    far = math.sqrt(cap / max(wd, 1e-6))           # 再远代价就封顶了，只画线段附近的格子
    for q in range(segs.shape[0]):
        a = segs[q]
        m = far + a[4] + CELL
        i0, i1 = max(0, int((min(a[0], a[2]) - m - gx) / CELL)), min(nx, int((max(a[0], a[2]) + m - gx) / CELL) + 2)
        j0, j1 = max(0, int((min(a[1], a[3]) - m - gy) / CELL)), min(ny, int((max(a[1], a[3]) + m - gy) / CELL) + 2)
        for i in range(i0, i1):
            for j in range(j0, j1):
                e = _seg(gx + (i + .5) * CELL, gy + (j + .5) * CELL, a[0], a[1], a[2], a[3])
                if e - a[4] < D[i, j]:
                    D[i, j] = e - a[4]
                if a[5] > 0 and e < F[i, j]:
                    F[i, j] = e
    G = np.zeros((nx, ny))
    for i in range(nx):
        for j in range(ny):
            d = max(0., D[i, j])
            G[i, j] = cap if d > far else min(cap, wd * d * d)
    for q in range(hits.shape[0]):
        i0, i1 = max(0, int((hits[q, 0] - 1.5 - gx) / CELL) - 1), min(nx, int((hits[q, 0] + 1.5 - gx) / CELL) + 2)
        j0, j1 = max(0, int((hits[q, 1] - 1.5 - gy) / CELL) - 1), min(ny, int((hits[q, 1] + 1.5 - gy) / CELL) + 2)
        for i in range(i0, i1):
            for j in range(j0, j1):
                e = math.hypot(gx + (i + .5) * CELL - hits[q, 0], gy + (j + .5) * CELL - hits[q, 1])
                if e < 1.5:
                    G[i, j] += hits[q, 2] * (1 - e / 1.5) * (free if F[i, j] < .5 else 1.)      # 干净飞过的地方就是空的
    return G


@njit(cache=True, fastmath=True)
def paint(W, C, gx, gy, nx, ny, cap, dr):
    """代价图：每格找最近的一段示范线，按“沿路多远、偏左偏右多少”查危险图。

    W 每行 (x1, y1, x2, y2, 起点沿路第几格, 终点沿路第几格, 用第几张表)。"""
    D, G = np.full((nx, ny), 1e9), np.full((nx, ny), cap)
    half = (C.shape[2] - 1) / 2
    m = half * dr + CELL
    for q in range(W.shape[0]):
        x1, y1, x2, y2 = W[q, 0], W[q, 1], W[q, 2], W[q, 3]
        ux, uy = x2 - x1, y2 - y1
        n2 = ux * ux + uy * uy
        if n2 < 1e-6:
            continue
        n, c = math.sqrt(n2), int(W[q, 6])
        i0, i1 = max(0, int((min(x1, x2) - m - gx) / CELL)), min(nx, int((max(x1, x2) + m - gx) / CELL) + 2)
        j0, j1 = max(0, int((min(y1, y2) - m - gy) / CELL)), min(ny, int((max(y1, y2) + m - gy) / CELL) + 2)
        for i in range(i0, i1):
            for j in range(j0, j1):
                x, y = gx + (i + .5) * CELL - x1, gy + (j + .5) * CELL - y1
                t = min(1., max(0., (x * ux + y * uy) / n2))
                d = math.hypot(x - t * ux, y - t * uy)
                if d >= D[i, j] or d > half * dr:
                    continue
                D[i, j] = d
                r = d if (ux * y - uy * x) > 0 else -d
                a = W[q, 4] + t * (W[q, 5] - W[q, 4])
                b = r / dr + half
                a0, b0 = int(a), min(C.shape[2] - 2, int(b))
                fa, fb = a - a0, b - b0
                a1 = min(C.shape[1] - 1, a0 + 1)
                G[i, j] = ((1 - fa) * ((1 - fb) * C[c, a0, b0] + fb * C[c, a0, b0 + 1])
                           + fa * ((1 - fb) * C[c, a1, b0] + fb * C[c, a1, b0 + 1]))
    return G


@njit(cache=True, parallel=True, fastmath=True)
def detours(A, P, gx, gy, vm):
    """A[q]：飞向第 q 个目标时用的代价图。给每个目标算一遍“从每格飞过去最少要付多少”，减去空场直飞的时间。
    返回 [第一张代价图, 各目标的绕路代价 n 层, 各目标的代价图 n 层]。"""
    n, nx, ny = A.shape
    G = np.zeros((2 * n + 1, nx, ny))
    G[0] = A[0]
    for q in prange(n):
        C = A[q]
        G[n + 1 + q] = C
        V = np.full((nx, ny), 1e6)
        tx = min(nx - 1, max(0, int((P[q, 0] - gx) / CELL)))
        ty = min(ny - 1, max(0, int((P[q, 1] - gy) / CELL)))
        V[tx, ty] = 0.
        for turn in range(24):                     # 四个方向轮流扫，直到不再变小
            change = 0.
            sx, sy = 1 if turn % 2 == 0 else -1, 1 if turn // 2 % 2 == 0 else -1
            for a in range(nx):
                i = a if sx > 0 else nx - 1 - a
                for b in range(ny):
                    j = b if sy > 0 else ny - 1 - b
                    v = V[i, j]
                    for di, dj, w in ((-sx, 0, 1.), (0, -sy, 1.), (-sx, -sy, 1.41421356), (sx, -sy, 1.41421356)):
                        k, l = i + di, j + dj
                        if 0 <= k < nx and 0 <= l < ny:
                            t = V[k, l] + w * CELL * (1 / vm + .5 * (C[i, j] + C[k, l]))
                            if t < v:
                                v = t
                    if v < V[i, j]:
                        change = max(change, V[i, j] - v)
                        V[i, j] = v
            if turn > 3 and change < 1e-3:
                break
        for i in range(nx):
            for j in range(ny):
                a, b = abs(i - tx), abs(j - ty)
                G[q + 1, i, j] = min(4., max(0., V[i, j] - (max(a, b) + .41421356 * min(a, b)) * CELL / vm))
    return G


def detour(C, P, gx, gy, vm):
    """所有目标共用一张代价图。"""
    return detours(np.repeat(C[None], len(P), 0), P, gx, gy, vm)[:len(P) + 1]


NO_REF = np.zeros((0, 6)), np.zeros(1, np.int64)
REF = np.array([.5, .5, .3, 1.])  # 末端和示范比：差一段路程、差一点速度、差一点朝向各值多少时间


@njit(cache=True)
def rest_time(P, A0, vm, tau):
    """从每个目标点出发飞完后面的粗估时间。"""
    n = P.shape[0]
    r = np.zeros(n + 1)
    for i in range(n - 1, 0, -1):
        r[i] = r[i + 1] + math.hypot(P[i, 0] - P[i - 1, 0], P[i, 1] - P[i - 1, 1]) / vm
        if i + 1 < n:
            r[i] += _after(P[i - 1, 0], P[i - 1, 1], 0., 0., 0., P[i, 0], P[i, 1], P[i + 1, 0], P[i + 1, 1], vm, tau)
    return r


@njit(cache=True, fastmath=True)
def _near(px, py, Q, L, at):
    """位置在折线上走到了多远：只在 at 前后一小段里找，绕圈的路线不会认错。"""
    b, bl = 1e9, at
    for i in range(len(Q) - 1):
        if L[i + 1] < at - 1. or L[i] > at + 5.:
            continue
        ux, uy = Q[i + 1, 0] - Q[i, 0], Q[i + 1, 1] - Q[i, 1]
        t = min(1., max(0., ((px - Q[i, 0]) * ux + (py - Q[i, 1]) * uy) / (ux * ux + uy * uy + 1e-9)))
        d = math.hypot(px - Q[i, 0] - t * ux, py - Q[i, 1] - t * uy)
        if d < b:
            b, bl = d, L[i] + t * (L[i + 1] - L[i])
    return bl


SEGS = np.array([2, 5, 10, 18])            # 升降键在第几个 0.05 秒处可以换


@njit(cache=True, fastmath=True)
def climb(X0, seq, Z, D, Q, L, marks, at, key, lead, wr, lev):
    """沿水平方案 seq 往前看约 0.9 秒，枚举升降键序列，返回现在该按哪个。

    X0 水平状态（now+Lh 时刻），Z = [z vz zb]（now+Lz 时刻），lead = Lh-Lz 占几小步。
    Q 当前段和下一段的路线 (xyz)，L 累计路程，marks 各环所在的路程：环心处高度最要紧。"""
    n, dt = SEGS[-1], STEP / SUB
    zt, w, X, l = np.zeros(n), np.zeros(n), X0.copy(), at
    for t in range(n):
        if t >= lead:
            j = seq[min(t - lead, len(seq) - 1)]
            _step(X, COMBO[j // 3, 0], COMBO[j // 3, 1], float(j % 3 - 1), D, dt)
        l = max(l, _near(X[0], X[1], Q, L, l))
        zt[t] = np.interp(l, L, Q[:, 2])
        w[t] = 1.
        for m in marks:
            w[t] += wr * math.exp(-((l - m) / 1.2) ** 2)
    nl, u, out = len(lev), np.zeros(4), np.zeros(4)
    best = 1e18
    for c in range(nl ** 4):
        q = c
        for g in range(4):
            u[g] = lev[q % nl]
            q //= nl
        v = _lift(Z, u, zt, w, D, key)
        if v < best:
            best = v
            out[:] = u
    if nl > 3:                                     # 有真扳机：从最好的一档出发，力度再连续微调
        d = .2
        while d > .02:
            moved = False
            for g in range(4):
                for e in (-d, d):
                    u[:] = out
                    u[g] = min(1., max(-1., u[g] + e))
                    v = _lift(Z, u, zt, w, D, key)
                    if v < best - 1e-7:
                        best, moved = v, True
                        out[:] = u
            if not moved:
                d *= .5
    return out[0]


@njit(cache=True, fastmath=True)
def _lift(Z, u, zt, w, D, k0):
    """升降照四小段力度 u 走一遍，返回估值。"""
    tz, Az, kz, kzb, tzo, dt = D[6], D[7], D[8], D[9], D[14], STEP / SUB
    z, v, b, cost, a = Z[0], Z[1], Z[2], 0., 0
    for g in range(4):
        k = u[g]
        cost += .02 * abs(k - k0)
        k0 = k
        for t in range(a, SEGS[g]):
            for _ in range(2):
                b += (k - b) * min(1., .5 * dt / (tz if k > 0 else DOWN * tz if k < 0 else tzo))
                v += (Az * b - (kz if k * v > 0 else kzb) * sag(v)) * .5 * dt
                z += v * .5 * dt
            cost += w[t] * (z - zt[t]) ** 2 * dt
        a = SEGS[g]
    return cost + .15 * max(0., abs(v) - 3.) ** 2 * .1

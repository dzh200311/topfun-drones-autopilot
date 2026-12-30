"""从自己的飞行里学“通道”：示范路线每个位置上，偏多少过得去、偏多少会碰。

每飞一圈，沿路每隔两个单位左右就得到一条样本：在这里偏右 r、偏高 h，过去了还是碰了。
攒几圈之后，每个位置各自挑“考虑到自己会飞偏，仍然最不容易碰”的偏移，前后连成平滑的一条线。
不需要认识障碍物，跟具体赛道无关。
"""
from __future__ import annotations

import math

import numpy as np
from numba import njit

from .dyn import Dyn, advance as _advance

WIDE = 5.                                       # 离示范线多远以内的经验都记
STEP = 2.0                                      # 沿路每隔多远算一格
RS, HS = np.arange(-1.2, 1.21, .2), np.arange(-.8, 1.01, .2)
G = np.array([(r, h) for r in RS for h in HS])
SR, SH = .55, .28                               # 自己跟线的误差
KR, KH, KS = .4, .25, 1.6                       # 样本能代表多大一块地方
PRIOR, P0 = 1.2, .06
BACK = .5


def route(rings, path, k, a=None, b=None):
    """第 k 段原始示范线的点列；a、b 是两端环的位置（默认取地图）。"""
    if len(path) < 3:
        return None
    a = (np.array(rings[k - 1], float) if k else np.zeros(3)) if a is None else a
    b = np.array(rings[k], float) if b is None else b
    w = np.array(path[3] if len(path) > 3 else path[1], float)
    return np.vstack([a, a + w[:, :1] * (b - a) + w[:, 1:], b])


def _length(w):
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(w[:, :2], axis=0).T))])


def project(w, x, z):
    """点列 x (n,2)、高 z → (沿路走了多远, 偏右, 偏高)。"""
    L, u = _length(w), np.diff(w, axis=0)
    n2 = (u[:, :2] ** 2).sum(1) + 1e-9
    f = np.clip(((x[:, None] - w[None, :-1, :2]) * u[None, :, :2]).sum(2) / n2, 0, 1)
    c = w[None, :-1] + f[..., None] * u[None]
    d = np.hypot(*(np.moveaxis(c[..., :2] - x[:, None], 2, 0)))
    j = d.argmin(1)
    i = np.arange(len(x))
    c, e, U = c[i, j], x - c[i, j, :2], u[j]
    return (L[j] + f[i, j] * (L[j + 1] - L[j]),
            (-e[:, 0] * U[:, 1] + e[:, 1] * U[:, 0]) / np.sqrt(n2[j]), z - c[:, 2])


@njit(cache=True)
def _expect(t, tk, K, psi, vx, vy, A, D, Lh, Ly):
    """从第 A[i] 行的状态出发，只按记录的按键推到第 i 行：应有的速度和转过的角度。"""
    n, out = len(t), np.zeros((len(t), 2))
    for i in range(n):
        a = A[i]
        if a < 0:
            continue
        X, T, h, on = np.zeros(13), t[a] - .9, 0, False
        while h + 1 < n and tk[h + 1] <= T - Lh:
            h += 1
        u = h
        while T < t[i]:
            if not on and T >= t[a]:
                X[2], X[3], X[4], on = psi[a], vx[a], vy[a], True
            while h + 1 < n and tk[h + 1] <= T - Lh:
                h += 1
            while u + 1 < n and tk[u + 1] <= T - Ly:
                u += 1
            _advance(X, K[h, 0], K[h, 1], K[u, 2], 0., D, .0125)
            T += .0125
        out[i, 0], out[i, 1] = math.hypot(X[3], X[4]), X[2] - psi[a]
    return out


def contacts(R):
    """碰到东西的时刻（下标对：碰之前、发现时）。急弯本来就会掉速度，所以拿“按这些键应该飞成什么样”来比：
    比应有的慢了一截，或者机头被撞歪了，才算碰到。"""
    if len(R) and np.shape(R)[1] > 30:                # 有手柄震动的记录：直接用
        return [(max(0, int(b) - 1), int(b)) for b in np.flatnonzero(np.asarray(R)[:, 30] > 0)]
    R = np.asarray(R, float)
    if len(R) < 20:
        return []
    d = Dyn()
    t, v, psi = R[:, 0], np.hypot(R[:, 10], R[:, 11]), np.unwrap(R[:, 9])
    A = np.searchsorted(t, t - .4)
    A[(t - t[0] < 1.5) | (t - t[A] > .6)] = -1
    # 过环时位置一纠正，速度会虚高（估到 17，其实最快 14.8）；压回上限，免得回落时被当成撞停
    f = np.minimum(1., d.A / d.k / np.maximum(v, 1e-6))
    v = v * f
    E = _expect(t, R[:, 1].copy(), R[:, 2:5].copy(), psi, R[:, 10] * f, R[:, 11] * f, A, d.vec(), d.Lh, d.Ly)
    jump = np.concatenate([[0.], np.hypot(np.diff(R[:, 7]), np.diff(R[:, 8]))]) > 1.5      # 位置纠正，不是碰撞
    out, last = [], -9.
    for i in range(8, len(R)):
        a = A[i]
        if a < 0 or a >= i or t[i] - last < .9 or jump[a:i + 1].any():
            continue
        slow, spin = E[i, 0] - v[i], abs(psi[i] - psi[a] - E[i, 1])
        if slow > 2.2 or spin > .45 and slow > .5:
            out.append((a + int(v[a:i].argmax()), i))
            last = t[i]
    return out


def samples(rows, rings, paths, hit=None):
    """一次飞行 → {段: [[沿路多远, 偏右, 偏高, 碰没碰], ...]}"""
    R = np.asarray(rows, float)
    if len(R) < 40:
        return {}
    seg, v, t = R[:, 6].astype(int), np.hypot(R[:, 10], R[:, 11]), R[:, 0]
    hit = contacts(R) if hit is None else hit
    dead = np.zeros(len(R), bool)                # 碰完还没缓过来的那一小段不算数
    for a, b in hit:
        dead |= (t > t[a] - .15) & (t < t[b] + .5)
    out = {}
    for k in range(int(seg.max()) + 1):
        q = np.flatnonzero(seg == k)
        if k not in paths or k not in rings or k and k - 1 not in rings or len(q) < 4:
            continue
        end = lambda i, n: np.r_[np.median(R[i[-n:], 12:14], 0), np.median(R[i[-n:], 17])]
        a = np.zeros(3)
        if k:
            p = np.flatnonzero(seg == k - 1)
            if len(p) < 4:
                continue
            a = end(p, 6)
        w = route(rings, paths[k], k, a, end(q, 8))
        if w is None:
            continue
        s, r, h = project(w, R[q, 7:9], R[q, 14])
        near, S, last = (np.abs(r) < WIDE) & (np.abs(h) < 1.6), [], -9.
        for i in np.flatnonzero(near & ~dead[q] & (v[q] > 5)):
            if s[i] - last > STEP * .8:
                S.append([round(float(s[i]), 1), round(float(r[i]), 2), round(float(h[i]), 2), 0])
                last = s[i]
        for a0, b0 in hit:
            i = np.flatnonzero(q == a0)
            if len(i) and near[i[0]]:
                i = i[0]
                S.append([round(float(s[i] + BACK), 1), round(float(r[i]), 2), round(float(h[i]), 2), 1])
        if S:
            out[k] = S
    return out


def risk(S, at):
    """位置 at 处，每个候选偏移会碰的可能性（已经把跟线误差算进去）。"""
    r2 = (G[:, 0] / 1.6) ** 2 + (G[:, 1] / 1.0) ** 2
    p0 = P0 + .22 * r2                            # 没试过的地方：离示范越远越没底
    if not len(S):
        return p0
    S = np.asarray(S, float)
    w = np.exp(-.5 * ((S[:, 0] - at) / KS) ** 2)
    S, w = S[w > .03], w[w > .03]
    if S.shape[1] > 4:                            # 第五列：这个样本算几成（撞没撞是猜的，少算些）
        w = w * S[:, 4]
    if not len(S):
        return p0
    vr, vh = KR ** 2 + SR ** 2 * .5, KH ** 2 + SH ** 2 * .5
    K = w * np.exp(-.5 * ((G[:, :1] - S[:, 1]) ** 2 / vr + (G[:, 1:] - S[:, 2]) ** 2 / vh))
    return ((K * S[:, 3]).sum(1) + PRIOR * p0) / (K.sum(1) + PRIOR)


def solve(data, rings, paths, keep=.35):
    """返回 {段: [[沿路比例, 偏右, 偏高], ...]}"""
    cells = []
    for k in sorted(rings):
        w = route(rings, paths[k], k) if k in paths and (k == 0 or k - 1 in rings) else None
        if w is None:
            continue
        L = _length(w)[-1]
        n = max(2, int(round(L / STEP)))
        for j in range(n):
            s = (j + .5) * L / n
            c = 4. * risk(data.get(k, []), s) + .05 * (G[:, 0] ** 2 + 2 * G[:, 1] ** 2)
            # 环心附近：环半径 1，偏多了穿不过去
            e = max(0., 1 - min(s, L - s) / 2.5)
            c = c + e * (1.2 * np.maximum(0, np.abs(G[:, 0]) - .3) ** 2 + 2.5 * np.maximum(0, np.abs(G[:, 1]) - .25) ** 2) * 2
            cells.append((k, s / L, c, L / n))
    if not cells:
        return {}
    D = ((G[:, None] - G[None]) ** 2 * [1., 1.6]).sum(2)
    V, B = cells[0][2].copy(), []
    for k, s, c, ds in cells[1:]:
        M = V[:, None] + keep * D * (2. / ds)
        B.append(M.argmin(0))
        V = M.min(0) + c
    i, pick = int(V.argmin()), []
    for m in range(len(cells) - 1, -1, -1):
        pick.append(i)
        if m:
            i = int(B[m - 1][i])
    out = {}
    for (k, s, c, _), i in zip(cells, pick[::-1]):
        out.setdefault(k, []).append([round(s, 3), float(G[i, 0]), float(G[i, 1])])
    return out


SURE = -1                      # 一圈的样本里有这个键：撞没撞是手柄震动说的，不是猜的
GUESS = .25                    # 有了震动真值的段，以前靠猜的样本只算这么多（留一圈检验：.25～1 预测一样准，少了不亏）
OWN = 5                        # 同一段至少这么多圈干净，才照自己的线飞

WORN = 6                       # 最近这么多圈里最多一圈没撞：自己的线不灵了


def worn(laps):
    """最近几圈几乎圈圈撞的段。"""
    o = set()
    for k in {k for l in laps for k in l if k >= 0}:
        q = [l[k] for l in laps if k in l and len(l[k]) > 3][-WORN:]
        if len(q) == WORN and sum(any(x[3] > 0 for x in v) for v in q) >= WORN - 1:
            o.add(k)
    return o


HOLD = 20                      # 让开以后管用，就一直让着，最多回头看这么多圈
OFTEN = 3                      # 最近 WORN 圈里同一处、同一侧撞过几次就让：下一圈再撞的，常撞侧 .4 以上 56～83%，另一侧 40%（29 段 148 次）
ASIDE = .45                    # 圈圈撞的地方往示范另一侧让这么多


def posts(laps, push={}):
    """圈圈撞的段里，老撞的那一处：{段: (沿路多远, 在示范的哪一侧 ±1)}。
    示范从那儿过去没撞，我们老在它的一侧撞，障碍就在那一侧。前一半的圈找常撞点、后一半来验（14 段 254 次）：
    从另一侧 .4～.8 过去撞 4%，贴着示范或在常撞的那侧 8～16%，让过头（.8 以上）58%。
    push：{那圈开头时刻: {段: 障碍比机身偏右多少}}，见 Profile.pushes。甩头说障碍其实在里侧（柱子就立在示范线上）的，不让：让过去正好撞上。"""
    o = {}
    for k in {k for l in laps for k in l if k >= 0}:
        Q = [sorted(l[k]) for l in laps if k in l and len(l[k]) > 3]
        F = [next((x[:3] for x in v if x[3] > 0), None) for v in Q]
        T = [push.get(l[SURE][0][0], {}).get(k, 0.) if SURE in l else 0. for l in laps if k in l and len(l[k]) > 3]
        for e in range(min(HOLD, len(Q) - WORN) + 1):              # e：让开以后又飞了几圈
            q, late = F[len(Q) - e - WORN:len(Q) - e], F[len(Q) - e:]
            c = np.array([x for x in q if x is not None], float)
            if len(c) < OFTEN:
                continue
            near = np.abs(c[:, None, 0] - c[None, :, 0]) < 2.5
            m = c[near[near.sum(1).argmax()]]
            s0, r = float(np.median(m[:, 0])), float(np.median(m[:, 1]))
            if len(m) >= OFTEN and abs(r) >= .2 and (m[:, 1] * r > 0).mean() > .7 \
                    and sum(x is not None and abs(x[0] - s0) < 2.5 for x in late) <= .4 * len(late):      # 让开以后真不撞了才接着让，不然线又缩回老路
                y = [np.array([x[:2] for x in v if not x[3]], float) for v, x in zip(Q[len(Q) - e:], late) if x is None or x[0] > s0 + 2.5]
                y = [np.interp(s0, *v.T) * np.sign(r) for v in y if len(v) > 2]
                if e and (not y or np.median(y) > -.1):            # 没往另一侧让也不撞了：线自己改好了，别动
                    break
                n = [t * np.sign(r) for x, t in zip(q, T[len(Q) - e - WORN:]) if x is not None and t and x[1] * r > 0 and abs(x[0] - s0) < 2.5]
                if sum(x < 0 for x in n) > sum(x > 0 for x in n):
                    break
                o[k] = s0, float(np.sign(r))
                break
    return o


def aside(lines, spots, rings, paths):
    """把计划线在老撞的那一处挪到示范的另一侧，前后平缓过渡。本来就在那一侧更远的不动。"""
    out = dict(lines)
    for k, (s0, g) in spots.items():
        if k not in out or not len(out[k]):
            continue
        z = np.array(out[k], float)
        L = _length(route(rings, paths[k], k))[-1]
        f = np.unique(np.r_[z[:, 0], np.arange(.5, L, 1.) / L])
        r, h = np.interp(f, z[:, 0], z[:, 1]), np.interp(f, z[:, 0], z[:, 2])
        w = np.exp(-.5 * ((f * L - s0) / 3.) ** 2)
        r = np.where(r * g > -ASIDE, (1 - w) * r - w * g * ASIDE, r)
        out[k] = np.column_stack([f, r, h]).tolist()
    return out


_X = np.arange(-2.6, 2.61, .1)


def cheap(laps, over, push, lines, rings, paths):
    """常撞的段，在老撞的那一处从偏多少过去实际最省时间：{段: (沿路多远, 偏右多少)}。
    按真正飞过的位置算，不看计划线：计划贴着柱子边时，擦过去的成绩和正撞的混在一起，看不出该再让开多少。
    over：{那圈开头时刻: {段: 比顺利时多花几秒}}。"""
    out = {}
    for k in rings:
        if k not in lines or not len(lines[k]) or k not in paths or k and k - 1 not in rings:
            continue
        w = route(rings, paths[k], k)
        L = _length(w)[-1] if w is not None else 0.
        V = [(l[SURE][0][0], np.asarray(sorted(l[k]), float)) for l in laps if SURE in l and k in l and len(l[k]) > 2][-20:] if L > 5 else []
        first = [a[a[:, 3] > 0][0, :2] if a[:, 3].any() else None for _, a in V]
        if sum(x is not None for x in first) < 2 or np.mean([x is not None for x in first[-6:]]) < .5:
            continue
        s0, z = float(np.median([x[0] for x in first if x is not None])), []
        if not 2. < s0 < L - 1.:
            continue
        for (t0, a), h in zip(V, first):
            e = over.get(t0, {}).get(k)
            if e is None or h is not None and h[0] < s0 - 3:
                continue
            if h is not None and h[0] <= s0 + 3:
                z.append((h[1] + push.get(t0, {}).get(k, 0.), e))
            elif a[0, 0] <= s0 and a[-1, 0] >= s0 - 2.5:
                z.append((float(np.interp(s0, a[:, 0], a[:, 1])), e))
        if len(z) < 3:
            continue
        x, e = np.array(z).T
        K = np.exp(-.5 * ((_X[:, None] - x) / .4) ** 2)
        c = ((K * e).sum(1) + .5 * (e.mean() + .05 * _X ** 2)) / (K.sum(1) + .5)
        m = np.array(lines[k], float)
        now = float(np.interp(np.interp(s0 / L, m[:, 0], m[:, 1]), _X, c))
        if e.mean() - c.min() >= .5 and now - c.min() >= .3:       # 看得出哪里明显更好，而且现在的线不在那儿
            out[k] = s0, float(_X[c.argmin()])
    return out


def through(line, L, s0, x):
    """把线在 s0 前后挪到偏右 x，两头平缓接回原来的线。"""
    z = np.array(line, float)
    f = np.unique(np.r_[z[:, 0], np.arange(.5, L, 1.) / L])
    r, h = np.interp(f, z[:, 0], z[:, 1]), np.interp(f, z[:, 0], z[:, 2])
    w = np.exp(-.5 * (np.maximum(np.abs(f * L - s0) - 1., 0.) / 2.5) ** 2)
    return np.column_stack([f, (1 - w) * r + w * x, h]).round(3).tolist()


SAFE = .3                      # 干净的那条线得离所有撞过的路线这么远，才算真找到了空当


def proven(laps, rings, paths, base):
    """常撞的段：有没有一圈干净飞过、而且离撞过的路线都有距离？有就照它走，别去没验证过的地方碰运气。
    两场以上、82 段 535 次：贴着这样的线（.5 以内）撞 11～20%，离它 .8 以外撞 50%；哪怕以前只干净过一圈也是 12%。
    返回 {段: 线}；只在常撞处前后照抄，刚过环那截还用原来的线（那里偏多少是上一段甩出来的）。"""
    out = {}
    for k in rings:
        if k not in base or not len(base[k]) or k not in paths or k and k - 1 not in rings:
            continue
        w = route(rings, paths[k], k)
        L = _length(w)[-1] if w is not None else 0.
        V = [np.asarray(sorted(l[k]), float) for l in laps if SURE in l and k in l and len(l[k]) > 3] if L > 6 else []
        first = [a[a[:, 3] > 0][0, 0] if a[:, 3].any() else None for a in V]
        if len(V) < 3 or np.mean([x is not None for x in first[-8:]]) < .5:
            continue
        s0 = float(np.median([x for x in first if x is not None]))
        z = np.arange(max(.5, s0 - max(3., .15 * L)), min(L - .5, s0 + 1.5), .5)
        if len(z) < 3:
            continue

        def line(a, end=1e9):
            a = a[a[:, 0] <= end + .5]
            if len(a) < 2 or a[0, 0] > z[-1] or a[-1, 0] < z[0] + 1.:
                return None
            return np.column_stack([np.interp(z, a[:, 0], a[:, c], left=np.nan, right=np.nan) for c in (1, 2)])
        bad = [x for x in (line(a, e) for a, e in zip(V, first) if e is not None) if x is not None]
        side = np.array([np.nanmean(x[:, 0]) for x in bad if np.isfinite(x[:, 0]).any()])
        if len(side) and (side > .25).any() and (side < -.25).any():      # 两侧都撞过：空当就在中间，窄，照抄没有用（13 次撞 46%，和不抄一样）
            continue
        best = None
        for a, e in zip(V, first):
            if e is not None or a[0, 0] > min(6., z[0]) or a[-1, 0] < L - 5 or np.diff(a[:, 0]).max() > 8:
                continue
            c = line(a)
            if c is None or np.isnan(c).any():
                continue
            d = min([np.nanmean(np.hypot(*(c - b).T)) for b in bad if np.isfinite(c - b).all(1).any()] or [9.])
            if d > SAFE and (best is None or d > best[0]):
                best = d, a
        if best is None:
            continue
        a, m = best[1], np.array(base[k], float)
        s, f = np.arange(.5, L, 1.), np.ones(3) / 3
        r, h = (np.convolve(np.pad(np.interp(s, a[:, 0], a[:, c]), 1, "edge"), f, "valid") for c in (1, 2))
        g = np.minimum(np.clip((s - (s0 - 10.)) / 6., 0., 1.), np.clip((s - 1.) / 5., 0., 1.))
        r, h = g * r + (1 - g) * np.interp(s / L, m[:, 0], m[:, 1]), g * h + (1 - g) * np.interp(s / L, m[:, 0], m[:, 2])
        out[k] = [[round(float(x / L), 3), round(float(np.clip(y, -4.7, 4.7)), 2), round(float(np.clip(u, -1.2, 1.2)), 2)] for x, y, u in zip(s, r, h)]
    return out


def own(laps, rings, paths):
    """每段从自己干净飞过的整条轨迹里挑一条最稳的照着飞：{段: [[沿路比例, 偏右, 偏高], ...]}
    只从震动证明没撞过的圈里挑：靠速度猜的“干净”有三四成其实撞了，会把撞着柱子过去的线当成好线。
    障碍之间的空当往往只有一条线穿得过去，逐格取平均会落在两条线中间，正好撞上。"""
    out, bad = {}, worn(laps)
    for k in rings:
        w = route(rings, paths[k], k) if k in paths and (k == 0 or k - 1 in rings) else None
        L = _length(w)[-1] if w is not None else 0.
        q = [np.asarray(l[k], float) for l in laps if k in l and len(l[k]) > 3] if L > 3 else []
        sure = [np.asarray(l[k], float) for l in laps if SURE in l and k in l and len(l[k]) > 3] if L > 3 else []
        good = [a for a in sure if not a[:, 3].any() and a[:, 0].min() < 4 and a[:, 0].max() > L - 4 and np.diff(np.sort(a[:, 0])).max() < 8]
        if len(good) < OWN or len(q) < 5 or np.mean([a[:, 3].any() for a in q]) < .4:   # 多半能过：原来的线就行，单圈的线反而抖
            continue
        if k in bad:      # 照着飞还是圈圈撞：那一圈是侥幸过去的，别再抄
            continue
        s, S = np.arange(.5, L, 1.), np.vstack(q)
        best = None
        for g in good:
            a = g[np.argsort(g[:, 0])]
            r, h = np.interp(s, a[:, 0], a[:, 1]), np.interp(s, a[:, 0], a[:, 2])
            K = np.exp(-.5 * (((s[:, None] - S[:, 0]) / 1.3) ** 2 + ((r[:, None] - S[:, 1]) / .45) ** 2 + ((h[:, None] - S[:, 2]) / .35) ** 2))
            c = ((K @ S[:, 3] + .1) / (K.sum(1) + 1.)).sum() + .02 * (np.minimum(r ** 2, 4.) + h ** 2).sum() + 2 * max(0., abs(r[-1]) - .5) + 3 * max(0., abs(h[-1]) - .35)
            # 只有这一圈这么飞过的线不可靠：别的干净圈也走过附近才算数
            B = [np.exp(-((r - np.interp(s, b[:, 0], b[:, 1])) / .9) ** 2 - ((h - np.interp(s, b[:, 0], b[:, 2])) / .6) ** 2) for b in good if b is not g]
            c += .3 * np.exp(-1.5 * np.sum(B, 0)).sum() if B else .3 * len(s)
            if best is None or c < best[0]:
                best = c, r, h
        f = np.ones(3) / 3
        r, h = (np.convolve(np.pad(x, 1, "edge"), f, "valid") for x in best[1:])
        out[k] = [[round(float(a / L), 3), round(float(np.clip(b, -4.7, 4.7)), 2), round(float(np.clip(c, -1.2, 1.2)), 2)] for a, b, c in zip(s, r, h)]
    return out


_O = np.array([(a, b) for a in np.arange(-1.2, 1.21, .2) for b in np.arange(-.4, .41, .2)])
_OD = .4 * ((_O[:, None] - _O[None]) ** 2 * [1., 1.6]).sum(2)


def centre(lines, data, rings, paths):
    """挑好的线再微调一点（左右 1.2、高低 .4 以内）：离撞过的地方远些，往过得去的空当中间靠。"""
    out = {}
    for k, z in lines.items():
        S, z = np.asarray(data.get(k, []), float), np.array(z, float)
        L = _length(route(rings, paths[k], k))[-1]
        s = np.arange(.5, L, 1.)
        if len(S) < 20 or len(s) < 3 or not S[:, 3].any():
            out[k] = z.tolist()
            continue
        r, h = np.interp(s / L, z[:, 0], z[:, 1]), np.interp(s / L, z[:, 0], z[:, 2])
        e = np.maximum(0, 1 - np.minimum(s, L - s) / 3.)            # 环附近不动
        V, B = None, []
        for i in range(len(s)):
            A = np.exp(-.5 * ((s[i] - S[:, 0]) / 1.2) ** 2)
            m = A > .03
            K = A[m] * np.exp(-.5 * (((r[i] + _O[:, :1] - S[m, 1]) / .55) ** 2 + ((h[i] + _O[:, 1:] - S[m, 2]) / .4) ** 2))
            c = (K @ S[m, 3] + .75) / (K.sum(1) + 3.) + .02 * (_O ** 2 * [1, 2]).sum(1) + 3 * e[i] * (_O ** 2).sum(1)
            if V is None:
                V = c
                continue
            M = V[:, None] + _OD
            B.append(M.argmin(0))
            V = M.min(0) + c
        j = [int(V.argmin())]
        for b in B[::-1]:
            j.append(int(b[j[-1]]))
        d = _O[j[::-1]]
        d = np.column_stack([np.convolve(np.pad(d[:, c], 1, "edge"), np.ones(3) / 3, "valid") for c in (0, 1)])
        out[k] = [[round(float(a / L), 3), round(float(np.clip(b, -4.7, 4.7)), 2), round(float(np.clip(c, -1.4, 1.4)), 2)]
                  for a, b, c in zip(s, r + d[:, 0], h + d[:, 1])]
    return out


def funnel(lines, rings, paths):
    """离环越近越往环心收：穿环时偏心 .8 以上，随后撞上的机会是对准时的三倍（6277 次穿环，难的几场都这样）。
    很多环就嵌在洞口、门框里，学的时候又容易把“一直贴着下沿钻过去”当成好线。出环后头几个单位也一样，先穿出来再拐。"""
    out = {}
    for k, z in lines.items():
        L = _length(route(rings, paths[k], k))[-1]
        z = np.array(z, float)
        d = np.maximum(0., np.minimum(z[:, 0] * L if k else 99., (1 - z[:, 0]) * L) - .5)
        z[:, 1] = np.clip(z[:, 1], -(.4 + .3 * d), .4 + .3 * d)        # 出环就有招牌、柱子的地方得贴着一侧穿，左右别收死
        # 爬升总慢半拍，飞出来的轨迹偏低，照它学会一圈比一圈低，最后蹭到坡顶。低于示范 1 以上撞率是贴着线的四倍（12 场、10 万个样本）
        z[:, 2] = np.clip(z[:, 2], -np.minimum(.15, .1 + .2 * d), np.minimum(.7, .15 + .2 * d))
        out[k] = [[round(float(a), 3), round(float(b), 2), round(float(c), 2)] for a, b, c in z]
    return out


# ---- 给规划器用的危险图 ----
DS, DR, NR = .5, .2, 51                         # 沿路、横向每格多大；横向从 -5 到 5
PASS, NEW = 2.76, 4.                            # 干净飞过一圈在一格里的份量；撞一下折多少秒
FREE, BASE, CEIL, PAIN, TOP = .5, .3, .2, 1.2, .8   # 示范线两边多宽不罚、再外面的罚分、封顶、每单位路程撞上一次的代价（秒）、合计封顶


def danger(data, rings, paths, shift, mine=(), spots={}):
    """{段: [沿路格, 横向格] 的每单位路程代价}：没把握的地方按离示范线多远算，自己飞过、碰过的地方按经验算。"""
    out, r = {}, (np.arange(NR) - NR // 2) * DR
    base = np.minimum(CEIL, BASE * np.maximum(0, np.abs(r) - FREE) ** 2)
    for k in rings:
        w = route(rings, paths[k], k) if k in paths and (k == 0 or k - 1 in rings) else None
        if w is None:
            continue
        L = _length(w)[-1]
        n = max(2, int(np.ceil(L / DS)) + 1)
        s, C, S = np.linspace(0, L, n), np.tile(base, (n, 1)), np.asarray(data.get(k, []), float)
        if k in mine:                             # 照自己飞通的那条线：离它远才罚
            m = np.array(shift[k], float)
            C = np.minimum(CEIL, BASE * np.maximum(0, np.abs(r - np.interp(s / L, m[:, 0], m[:, 1])[:, None]) - .3) ** 2)
        W = S[:, 4] if len(S) and S.shape[1] > 4 else 1.      # 撞没撞是猜的样本，少算些
        if len(S):
            m = np.array(shift.get(k) or [[0., 0., 0.]], float)
            h = np.interp(s / L, m[:, 0], m[:, 2])
            A = W * np.exp(-.5 * (((s[:, None] - S[:, 0]) / 1.6) ** 2 + ((h[:, None] - S[:, 2]) / .45) ** 2))
            K = A[:, None] * np.exp(-.5 * ((r[:, None] - S[:, 1]) / .4) ** 2)[None]
            t = K.sum(2) + .7
            C = C * (1. if k in mine else .7 / t) + PAIN * (K * S[:, 3]).sum(2) / t
        # 没干净飞过的地方：撞率是老路的 18～70 倍（三场 5.6 万个样本），只占 5% 的路程却占三四成撞击。
        # 按附近干净飞过的圈数占比算撞的机会，折成秒；示范线算飞过一圈半
        m = np.array(shift.get(k) or [[0., 0., 0.]], float)
        h = np.interp(s / L, m[:, 0], m[:, 2])
        c = 1.5 * PASS * np.exp(-.5 * ((r / .4) ** 2 + (h[:, None] / .4) ** 2))
        n = np.full(len(s), 1.5 * PASS)
        if len(S):
            A = W * np.exp(-.5 * ((s[:, None] - S[:, 0]) / 1.1) ** 2)
            n = n + A.sum(1)
            A = A * np.exp(-.5 * ((h[:, None] - S[:, 2]) / .4) ** 2) * (S[:, 3] == 0)
            c = c + A @ np.exp(-.5 * ((S[:, 1][:, None] - r) / .4) ** 2)
        P = .16 * (1 + c * PASS / n[:, None] / .02) ** -.7
        C = C + NEW * (P - P.min(1, keepdims=True))
        if k in spots:                            # 老路圈圈撞：照挪开的线飞，别因为“没飞过”又缩回去
            s0, g = spots[k]
            m = np.array(shift[k], float)
            C = np.minimum(CEIL, BASE * np.maximum(0, np.abs(r - np.interp(s / L, m[:, 0], m[:, 1])[:, None]) - .2) ** 2) \
                + .5 * np.exp(-.5 * ((s - s0) / 2.) ** 2)[:, None] / (1 + np.exp(-(r * g) / .08))
        out[k] = np.minimum(TOP, _open(C))
    return out


def _open(C):
    """减去最好走的那条线上的代价：躲不开的不算钱，否则整排都贵的地方会让规划器停在前面不敢过。"""
    n, m = C.shape
    d = np.abs(np.arange(m)[:, None] - np.arange(m)[None])
    J = np.where(d > 2, 1e6, .004 * d)            # 每前进 .5 最多横移 .4
    V, B = C[0].copy(), []
    for c in C[1:]:
        M = V[:, None] + J
        B.append(M.argmin(0))
        V = M.min(0) + c
    j, best = int(V.argmin()), np.zeros(n)
    for i in range(n - 1, -1, -1):
        best[i] = C[i, j]
        if i:
            j = int(B[i - 1][j])
    return np.maximum(0., C - best[:, None])

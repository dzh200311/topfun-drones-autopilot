"""飞完一圈后核对地图：录像地图有时会多记一个不存在的环，之后每段都错一位，再飞多少圈也学不好。

不看程序自己数到第几环，只看画面里直接量到的“过了一个环，下一个在哪”，和地图从头对齐；
对齐时总要跳过同一个环、而且刚过上一环时方位条指的也是再下一个，就是多记的。
"""
from __future__ import annotations

import numpy as np

from .control import FOCAL


def measured(R):
    """每真过一个环之后量到的下一环：[(第几行, 从刚过的环到它的位移 或 None)]。环从大一下变小，才算过了一个。"""
    t = R[:, 0]
    i = np.flatnonzero(np.isfinite(R[:, 20]) & np.isfinite(R[:, 21]))
    if len(i) < 30:
        return []
    b = np.degrees(np.unwrap(R[:, 9])) + R[:, 21]

    def leg(j):
        q = i[(t[i] >= t[j] + .1) & (t[i] < t[j] + .9)]
        q = q[(R[q, 20] < .3) & (np.abs(R[q, 21]) < 60)]
        if len(q) < 4:
            return None
        a = np.radians(b[q])
        d = FOCAL / R[q, 20] * np.sqrt(1 + np.tan(np.radians(R[q, 21])) ** 2)
        return np.median(np.c_[d * np.cos(a), d * np.sin(a)] + R[q, 10:12] * (t[q] - t[j])[:, None], 0)
    out, last = [(0, leg(0))], t[0]
    for a, c in zip(i, i[1:]):
        if R[a, 20] > .17 and R[c, 20] < .55 * R[a, 20] and t[c] - last > .5 and t[c] - t[a] < 1.2:
            out.append((c, leg(c)))
            last = t[c]
    return out


def _err(v, w):
    if v is None:
        return 1.
    lv, lw = np.hypot(*v), np.hypot(*w)
    a = abs((np.arctan2(v[1], v[0]) - np.arctan2(w[1], w[0]) + np.pi) % (2 * np.pi) - np.pi)
    return min((a / np.radians(9)) ** 2 * min(1., lw / 6) + ((lv - lw) / max(3., .22 * lw)) ** 2, 12.)


def align(M, seq):
    """M：地图各段位移 (K,2)；seq：量到的各段。返回 [((量到第几段, 地图第几段), (下一个, 下一个)), ...]。"""
    K, n = len(M), len(seq)
    C, D, B = np.vstack([[0, 0], np.cumsum(M, 0)]), np.full((n + 1, K + 1), 1e9), {}
    D[0, 0] = 0

    def go(a, b, c):
        if c < D[b]:
            D[b], B[b] = c, a
    for j in range(n):
        for k in range(K + 1):
            if D[j, k] >= 1e9:
                continue
            for s in (1, 2, 3):                   # 地图多记了 s - 1 个
                if k + s <= K:
                    go((j, k), (j + 1, k + s), D[j, k] + 2.2 * (s - 1) + _err(seq[j], C[k + s] - C[k]))
            if j + 2 <= n and k < K and seq[j] is not None and seq[j + 1] is not None:      # 地图漏了一个
                go((j, k), (j + 2, k + 1), D[j, k] + 2.6 + _err(seq[j] + seq[j + 1], M[k]))
            go((j, k), (j + 1, k), D[j, k] + 3.)  # 撞歪以后把同一个环又看了一次
    e, P = (n, int(D[n].argmin())), []
    while e in B:
        P.append((B[e], e))
        e = B[e]
    return P[::-1]


def point(R, j, A, B):
    """刚过上一环（第 j 行）后 .4 秒里，方位条和看到的环更像在 A 还是在 B：各几票。"""
    t, n = R[:, 0], [0, 0]
    for x in np.flatnonzero((t >= t[j] + .06) & (t < t[j] + .4) & np.isfinite(R[:, 21])):
        c = []
        for T in (A, B):
            d = T - R[x, 10:12] * (t[x] - t[j])
            be = np.degrees((np.arctan2(d[1], d[0]) - R[x, 9] + np.pi) % (2 * np.pi) - np.pi)
            e = 9. if abs(be) > 120 else (abs((be - R[x, 21] + 180) % 360 - 180) / 8) ** 2
            if abs(be) <= 120 and np.isfinite(R[x, 20]) and abs(R[x, 21]) < 45:
                e += (np.log(max(np.hypot(*d), .5) / (FOCAL / R[x, 20])) / .3) ** 2
            c.append(min(e, 20.))
        if abs(c[0] - c[1]) > 3:
            n[int(c[1] < c[0])] += 1
    return n


def votes(rows, rings):
    """这一圈对每个环的意见：{环: (1 不存在 / -1 存在 / 0 说不清, 量到的从上一环到下下环的位移 或 None)}"""
    R = np.asarray(rows, float)
    if len(R) < 900:
        return {}
    m = measured(R)
    if len(m) < 6:
        return {}
    P = np.array([rings[k][:2] for k in sorted(rings)], float)
    M, out = np.diff(np.vstack([[0, 0], P]), axis=0), {}
    for (j0, k0), (j1, k1) in align(M, [v for _, v in m]):
        if j1 - j0 == 1 and j0 and k1 > k0 and k0 + 1 < len(M):
            y = point(R, m[j0][0], M[k0], M[k0] + M[k0 + 1])
            if sum(y) >= 3:
                s = 1 if y[1] > 2 * y[0] else -1 if y[0] > 2 * y[1] else 0
                out[k0] = s, m[j0][1] if s > 0 and k1 == k0 + 2 else None
    for k in felt(R):                             # 手柄震过的环一定存在，画面上怎么量都不算
        if k in rings:
            out[k] = -1, None
    return out


def which(R, rings):
    """每次过环后 .35 秒里，方位条的方向更像地图的下一段，还是更像错一格的那一段：[(时刻, 环号, 1 对 / -1 错一格 / 0 分不清)]。
    真错号的圈几乎每一环都是 -1。"""
    R = np.asarray(R, float)
    wrap = lambda a: (a + 180) % 360 - 180
    t, g, c, out = R[:, 0], R[:, 6].astype(int), R[:, 21], []
    psi = np.degrees(np.unwrap(R[:, 9]))
    M = {k: np.array(v, float)[:2] for k, v in rings.items()}
    for i in np.flatnonzero(np.diff(g) == 1) + 1:
        k = int(g[i])
        if k not in M or k - 1 not in M or k - 2 not in M:
            continue
        q = np.flatnonzero((t >= t[i]) & (t < t[i] + .35) & (g == k) & np.isfinite(c) & (np.abs(c) < 115))
        if len(q) < 5:
            continue
        X = np.cumsum(np.diff(t[q], prepend=t[i])[:, None] * R[q, 10:12], 0)
        a, b = (abs(float(np.median(wrap(psi[q] + c[q] - np.degrees(np.arctan2(d[1] - X[:, 1], d[0] - X[:, 0]))))))
                for d in (M[k] - M[k - 1], M[k - 1] - M[k - 2]))
        out.append((float(t[i]), k, 1 if a + 12 < b else -1 if b + 12 < a else 0))
    return out


def miscount(R, rings=None):
    """手柄每过一环震一次：从哪一环起程序多数了一个，而且一直没改回来。返回（环号, 时刻），没有返回 None。
    错号之后的飞行全安在了后一段头上，拿去学会把地图和路线都教坏。
    震动偶尔也会漏报一次：给了 rings 就再看方向，后面的环大多指得对，就不算错号。"""
    R = np.asarray(R, float)
    if R.ndim < 2 or R.shape[1] < 32 or (R[:, 31] > 0).sum() < 5:
        return None
    t, g, bad = R[:, 0], R[:, 6].astype(int), []
    u = t[R[:, 31] > 0]
    u = u[np.r_[True, np.diff(u) > .25]]
    for i in np.flatnonzero(np.diff(g) > 0):
        k = int(g[i + 1]) - 1
        if k > 2 and (u < t[i] + .6).sum() < k + 1:      # 起步时手柄可能还没连上，头几环不算
            bad.append((k, float(t[i])))
        else:
            if len(bad) >= 3:
                break
            bad = []
    if len(bad) < 2:
        return None
    if rings is not None:
        v = [x for u0, _, x in which(R, rings) if u0 > bad[0][1] + .3]
        if not v.count(-1) or v.count(-1) < v.count(1):
            return None
    return bad[0]


def slid(b, rings, tol=12.):
    """数环错开了一位的段：量到的方向正好是下一段（或上一段）的方向，而且挨着的那段也一样。这种读数说的不是地图错了。
    b：{段: 比地图偏几度}。"""
    way = {k: np.degrees(np.arctan2(*(np.asarray(rings[k], float) - rings[k - 1])[[1, 0]])) for k in rings if k - 1 in rings}
    wrap, out = lambda a: (a + 180) % 360 - 180, set()
    for s in (1, -1):
        hit = {k for k, d in b.items() if abs(d) > tol and k in way and k + s in way and abs(wrap(d - way[k + s] + way[k])) < tol}
        run = {k for k in hit if k - 1 in hit or k + 1 in hit}
        ahead = [abs(d) for k, d in b.items() if run and k < min(run)]
        if len(ahead) > 1 and np.median(ahead) < 8:       # 错开之前都对得上才算；整张图都歪的时候，碰巧像错位的多得很
            out |= run
    return out


def bearings(R, rings):
    """这一圈里，每段的实际方向比 rings 偏几度 {段: 度}。刚穿过上一环的 .3 秒里方位条指着哪，减去地图说该指哪；
    朝向用过环前的方位条校准，位置从过环那一刻用速度积分，所以地图错了也不会自己证明自己。"""
    R = np.asarray(R, float)
    if R.ndim < 2 or len(R) < 60:
        return {}
    wrap = lambda a: (a + 180) % 360 - 180
    bad = miscount(R, rings)
    if bad:
        R = R[R[:, 0] < bad[1] - .05]
        if len(R) < 60:
            return {}
    t, g, c, out = R[:, 0], R[:, 6].astype(int), R[:, 21], {}
    psi, ok = np.degrees(np.unwrap(R[:, 9])), np.isfinite(c) & (np.abs(c) < 115)
    for i in np.flatnonzero(np.diff(g) == 1) + 1:
        k = int(g[i])
        if k in out or k not in rings or k - 1 not in rings:
            continue
        w = np.flatnonzero((t > t[i] - 1.2) & (t < t[i]) & (g == k - 1))
        if len(w) < 8:
            continue
        d = np.hypot(R[w, 7] - R[w, 12], R[w, 8] - R[w, 13])
        p, n = w[np.argmin(d)], w[(d > 2.5) & (d < 10) & ok[w]]
        b = np.flatnonzero((t >= t[i]) & (t < t[i] + .3) & (g == k) & ok)
        if d.min() > 1.5 or len(n) < 4 or len(b) < 4:
            continue
        e = np.median(wrap(psi[n] + c[n] - np.degrees(np.arctan2(R[n, 13] - R[n, 8], R[n, 12] - R[n, 7]))))
        if abs(e) > 12:                           # 朝向本身就飘了
            continue
        a = np.arange(p, b[-1] + 1)
        dt = np.diff(t[a], prepend=t[p])[:, None]
        X = np.cumsum(dt * R[a, 10:12], axis=0) + R[p, 7:9] - R[w[-1], 12:14]
        C = (np.array(rings[k], float) - rings[k - 1])[:2] - X[b - p]
        out[k] = float(np.median(wrap(psi[b] + c[b] - e - np.degrees(np.arctan2(C[:, 1], C[:, 0])))))
    return out


def twins(R, base):
    """两次过环手柄只震了一次、后一段一闪而过：这两个编号是同一个环。base：{段: 正常用时}。
    返回 {前一个编号: 1 像是同一个 / -1 各震各的，肯定是两个}。"""
    R = np.asarray(R, float)
    if R.ndim < 2 or R.shape[1] < 32 or (R[:, 31] > 0).sum() < 5:
        return {}
    t, g, out = R[:, 0], R[:, 6].astype(int), {}
    u = t[R[:, 31] > 0]
    i = np.flatnonzero(np.diff(g) == 1) + 1
    for a, b in zip(i[:-1], i[1:]):
        k = int(g[a])
        if g[b - 1] != k or np.any(g[a:b] != k):
            continue
        n = int(((u > t[a] - .6) & (u < t[b] + .6)).sum())
        if n >= 2:
            out[k - 1] = -1
        elif n == 1 and t[b] - t[a] < .45 * base.get(k, 0.):
            out[k - 1] = 1
    return out


def felt(R, tol=.7):
    """穿过时手柄确实震了的环。一次震动只认离它最近的那一环。"""
    if R.shape[1] < 32:
        return []
    g, t = R[:, 6].astype(int), R[:, 0]
    i = np.flatnonzero(np.diff(g) == 1)
    if not len(i):
        return []
    near = {}
    for u in t[R[:, 31] > 0]:
        j = i[np.abs(t[i] - u).argmin()]
        if abs(t[j] - u) < tol:
            near[int(g[j])] = 1
    return sorted(near)


def heard(R):
    """每次真过环（手柄震动）以后，方位条指着的世界方向（度），看不清的是 None。不靠地图，也不靠程序数的环号。"""
    R = np.asarray(R, float)
    if R.ndim < 2 or R.shape[1] < 32:
        return []
    t, c, psi, out = R[:, 0], R[:, 21], np.degrees(np.unwrap(R[:, 9])), []
    u = t[R[:, 31] > 0]
    for x in u[np.r_[True, np.diff(u) > .25]] if len(u) else ():
        q = np.flatnonzero((t >= x + .12) & (t < x + .5) & np.isfinite(c) & (np.abs(c) < 115))
        out.append(float(np.median((psi[q] + c[q] - psi[q[0]] + 180) % 360 - 180) + psi[q[0]]) if len(q) >= 5 else None)
    return out


def steps(R):
    """每次真过环（手柄震动）时飞机在哪：只把速度累加起来，不靠程序数的环号。"""
    R = np.asarray(R, float)
    if R.ndim < 2 or R.shape[1] < 32:
        return np.zeros((0, 2))
    t = R[:, 0]
    u = t[R[:, 31] > 0]
    u = u[np.r_[True, np.diff(u) > .25]] if len(u) else u
    v = np.nan_to_num(R[:, 10:12])
    p = np.vstack([np.zeros(2), np.cumsum((v[1:] + v[:-1]) / 2 * np.minimum(np.diff(t), .3)[:, None], 0)])
    return np.column_stack([np.interp(u, t, c) for c in p.T]) if len(u) else np.zeros((0, 2))


def real(walks, P, k, near=4, far=.2, turn=20.):
    """有几圈能证明第 k 环真在那里：接连四次震动之间飞过的三步，和地图上第 k-1、k、k+1、k+2 环之间的远近、方向都对得上。
    多画的环夹在两环之间，它两边的步子比真飞的短，对不上。漏震最多几次，所以只在第 k 次前后 near 次里找。"""
    if not 0 < k < len(P) - 2:
        return 0
    m, n = np.diff(P[k - 1:k + 3], axis=0), 0
    L, A = np.hypot(*m.T), np.degrees(np.arctan2(m[:, 1], m[:, 0]))
    for w in walks:
        d = np.diff(w, axis=0)
        for j in range(max(0, k - 1 - near), min(len(d) - 2, k + near)):
            q = d[j:j + 3]
            if (np.abs(np.hypot(*q.T) - L) < far * L + .5).all() and (np.abs((np.degrees(np.arctan2(q[:, 1], q[:, 0])) - A + 180) % 360 - 180) < turn).all():
                n += 1
                break
    return n


def ghost(laps, rings, gain=150., after=6):
    """地图多画了一个环：把第 k 环删掉以后，每圈真过环时的方向串和地图明显更对得上（一次最多算差 50 度）。
    至少两圈、绝大多数飞过那里的圈都这么说才算。返回环号，没有返回 None。
    漏震一次也会让那一圈看着像多了一环，所以一圈不算数。"""
    M, S = {k: np.array(v, float)[:2] for k, v in rings.items()}, [s for s in map(heard, laps) if len(s) > after]
    if len(S) < 2 or sorted(M) != list(range(len(M))):
        return None
    P = np.array([M[k] for k in range(len(M))])
    walks = [w for w in map(steps, laps) if len(w) > 3]

    def cost(p):
        d = np.degrees(np.arctan2(*np.diff(p, axis=0).T[::-1]))
        return [np.array([12. if x is None or j >= len(d) else min(abs((x - d[j] + 180) % 360 - 180), 50.) for j, x in enumerate(s)]) for s in S]
    base, best = cost(P), None
    for k in range(1, len(P) - 2):
        c = cost(np.delete(P, k, 0))
        g = [float((b - e).sum()) for b, e, s in zip(base, c, S) if len(s) > k + after]
        if len(g) >= 2 and sum(x > gain for x in g) >= max(2, .7 * len(g)) and (best is None or np.median(g) > best[0]):
            if real(walks, P, k) < 2:             # 漏震会让后面整个错一位，看着也像多了一环：单独震过、位置又对得上的是真环
                best = float(np.median(g)), k
    return best and best[1]

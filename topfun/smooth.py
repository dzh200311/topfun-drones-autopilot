"""飞完一圈之后，用整圈数据把轨迹重新算一遍，再判断哪里真碰到了东西。

飞行中的速度估计会被“新环刚出现时偏小”之类的测量误差带得忽快忽慢，照它判断碰撞有一大半是假的，
假的又会把规划器从好路线上赶走。这里把前后的观测一起用上，并要求运动符合飞机的动力学：
真碰撞是机头突然被拧、或同时速度变了一大截；光看算出来的速度分不清（对着录像核过）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from .control import ASPECT, FOCAL, depth
from .dyn import Dyn
from .tunnel import SURE, _expect, contacts, samples

HIT = 6.0                                      # .3 秒里速度突变超过这么多才算碰到
WIN = .3
KICK, KEEP = .35, .25          # 弧度：机头偏这么多就算撞；原判据也认为撞了时，偏这么多就够


def solve(rows, rings, size=None, rounds=25):
    """→ (去掉重复行的 rows, 平滑后的位置, 速度, 每一步解释不了的速度变化)；位置以地图里的环为准。"""
    from scipy.optimize import least_squares
    from scipy.sparse import coo_matrix
    d, size = Dyn(), size or {}
    A, k0, kb = d.A, d.k, d.kb
    R = np.asarray(rows, float)
    R = R[np.r_[True, np.diff(R[:, 0]) > .004]]
    g = R[:, 6].astype(int)
    R = R[np.isin(g, list(rings))]
    if len(R) < 40:
        return None
    t, g, psi, N = R[:, 0], R[:, 6].astype(int), np.unwrap(R[:, 9]), len(R)
    ks = np.unique(g)
    n, K = np.searchsorted(ks, g), len(ks)
    M = np.array([rings[k][:2] for k in ks], float)
    dt = np.maximum(np.diff(t), .004)
    dm = (dt[1:] + dt[:-1]) / 2
    j = np.clip(np.searchsorted(R[:, 1], t - d.Lh - .05) - 1, 0, N - 1)
    f, s = R[j, 2][1:-1], R[j, 3][1:-1]
    since = t - np.array([t[g == k][0] for k in ks])[n]
    same = np.r_[False, (np.abs(np.diff(R[:, 18])) < 1e-9) & (np.abs(np.diff(R[:, 20])) < 1e-9)]
    i = np.flatnonzero(np.isfinite(R[:, 20]) & ~same & (since > .05))
    k, x, r = n[i], R[i, 18], R[i, 20]
    a = np.array([float(depth(*u)) for u in zip(x, R[i, 19], r)]) * np.array([size.get(int(ks[q]), 1.) for q in k])
    side = (x - .5) * ASPECT / FOCAL * a
    sf = (.03 * a + .15) * np.where(since[i] < .45, 6, 1)         # 刚换环时环还在长大，测距不准
    sr = .012 * a + .08
    c, n_, C, S = np.cos(psi[i]), np.sin(psi[i]), np.cos(psi[1:-1]), np.sin(psi[1:-1])

    def fun(z, parts=False):
        P, o = z[:2 * N].reshape(N, 2), z[2 * N:].reshape(K, 2)
        v = np.diff(P, axis=0) / dt[:, None]
        ac, m = np.diff(v, axis=0) / dm[:, None], (v[1:] + v[:-1]) / 2
        u, q = m[:, 0] * C + m[:, 1] * S, -m[:, 0] * S + m[:, 1] * C
        au, aq = A * f - k0 * u, A * s - kb * q
        e = np.stack([ac[:, 0] - au * C + aq * S, ac[:, 1] - au * S - aq * C], 1) * dm[:, None]
        if parts:
            return P, v, e
        h = M[k] + o[k] - P[i]
        ef, er = (h[:, 0] * c + h[:, 1] * n_ - a) / sf, (-h[:, 0] * n_ + h[:, 1] * c - side) / sr
        rob = lambda y: y / np.sqrt(np.sqrt(1 + y * y / 2) + 1) * .7
        return np.r_[(np.sign(e) * np.sqrt(np.log1p((e / .1) ** 2))).ravel(), rob(ef), rob(er), o.ravel() / .3]
    m = len(i)
    J = np.arange(N - 2)
    r1 = np.repeat(np.arange(2 * (N - 2)), 6)
    c1 = (2 * np.repeat(J, 12)[:, None] + np.tile(np.arange(6), 2 * (N - 2))[:, None]).ravel()
    q0 = 2 * (N - 2)
    r2 = np.repeat(np.arange(q0, q0 + 2 * m), 4)
    c2 = np.tile(np.stack([2 * i, 2 * i + 1, 2 * N + 2 * k, 2 * N + 2 * k + 1], 1), (2, 1)).ravel()
    q1 = q0 + 2 * m
    r3, c3 = np.arange(q1, q1 + 2 * K), np.arange(2 * N, 2 * N + 2 * K)
    rr, cc = np.r_[r1, r2, r3], np.r_[c1, c2, c3]
    sp = coo_matrix((np.ones(len(rr)), (rr, cc)), shape=(q1 + 2 * K, 2 * N + 2 * K)).tocsr()
    x0 = np.r_[(R[:, 7:9] - (R[:, 12:14] - M[n])).ravel(), np.zeros(2 * K)]
    P, v, e = fun(least_squares(fun, x0, jac_sparsity=sp, max_nfev=rounds, tr_solver="lsmr").x, True)
    return R, P, np.vstack([v[:1], (v[1:] + v[:-1]) / 2, v[-1:]]), e


def hits(t, e, lim=HIT):
    """速度突变集中的时刻 → [(碰之前那一行, 最突然的那一行, 突变多大)]"""
    tm = t[1:-1]
    C = np.vstack([[0, 0], np.cumsum(e, 0)])
    j = np.searchsorted(tm, tm - WIN)
    J = np.hypot(*(C[1:] - C[j]).T)
    J[tm < t[0] + .6] = 0
    out = []
    while len(J) and J.max() > lim:
        i = int(J.argmax())
        a, b = j[i], i
        w = np.hypot(*(C[a + 1:b + 2] - C[a]).T)
        on = a + int(np.argmax(w > .3 * w[-1]))
        out.append((max(0, on), b + 1, float(J[i])))
        J[np.abs(tm - tm[i]) < .9] = 0
    return sorted(out)


def twisted(t, psi, u, lim=18.):
    """机头实际转的比杆上打的多出 lim 度以上（0.2 秒内）的时刻。"""
    dt = .02
    g = np.arange(t[0], t[-1], dt)
    if len(g) < 100:
        return []
    w = np.convolve(np.gradient(np.interp(g, t, np.degrees(np.unwrap(psi))), dt), np.ones(5) / 5, "same")
    k = np.interp(g, t, u)
    best = None
    for lag in (7, 9, 11, 13):                        # 延迟和惯性每次串流略有不同，按这一圈自己的数据定
        for tau in (.05, .1, .15, .2):
            m, a = np.zeros(len(g)), dt / tau
            for i in range(1, len(g)):
                m[i] = m[i - 1] + a * ((k[i - lag] if i >= lag else 0.) - m[i - 1])
            m *= (m @ w) / (m @ m + 1e-9)
            r = np.abs(w - m).mean()
            if best is None or r < best[0]:
                best = r, m
    D = np.abs(np.convolve(w - best[1], np.ones(10), "same") * dt)
    out = []
    while D.max() > lim:
        i = int(D.argmax())
        out.append(float(g[i]))
        D[max(0, i - 45):i + 45] = 0
    return sorted(out)


def kicked(R, lim=KEEP):
    """机头被拧的时刻 → [(刚开始偏的那一行, 偏得最多的那一行, 偏了多少弧度)]。R 要有平滑后的速度。"""
    d, t, psi = Dyn(), R[:, 0], np.unwrap(R[:, 9])
    s = np.diff(psi)                                  # 单行转得快到不可能的，是朝向估计自己的校正，扣掉
    s[(np.abs(s) / np.maximum(np.diff(t), 1e-3) > 26) & (np.abs(s) > .15)] = 0
    psi = psi[0] + np.r_[0, np.cumsum(s)]
    A = np.searchsorted(t, t - .4)
    A[(t - t[0] < 1.5) | (t - t[A] > .6)] = -1
    E = _expect(t, R[:, 1].copy(), R[:, 2:5].copy(), psi, R[:, 10].copy(), R[:, 11].copy(), A, d.vec(), d.Lh, d.Ly)
    D = np.where(A >= 0, np.abs(psi - psi[A] - E[:, 1]), 0)
    left, out = D.copy(), []
    while left.max() > lim:
        i = int(left.argmax())
        left[np.abs(t - t[i]) < .9] = 0
        a = i
        while a > 0 and D[a - 1] > .3 * D[i] and t[i] - t[a - 1] < .45:
            a -= 1
        out.append((a, i, float(D[i])))
    return sorted(out)


def before(R, e, raw):
    """原来的判据，给出时刻。顺手改掉一处：contacts 的行号是原始行，不能拿去查去过重的 R。"""
    raw = np.asarray(raw, float)
    old, t, v, H = np.array([raw[b, 0] for a, b in contacts(raw)]), R[:, 0], np.hypot(R[:, 10], R[:, 11]), []
    for a, b, J in hits(t, e):
        near = v[np.abs(t - t[b]) < .6]
        if len(near) and np.median(near) > 18:
            continue
        q, w = v[(t > t[b] - .6) & (t < t[b] - .05)], v[(t > t[b]) & (t < t[b] + .7)]
        if len(old) and np.abs(old - t[b]).min() < .8 or \
                J < 60 and len(q) > 3 and len(w) > 3 and 7 < np.median(q) < 16.5 and w.min() < .55 * np.median(q):
            H.append(t[b])
    for x in twisted(t, R[:, 9], R[:, 4]):
        b = int(min(np.searchsorted(t, x), len(t) - 1))
        q, w = v[(t > x - .5) & (t < x - .1)], v[(t > x) & (t < x + .6)]
        if t[b] - t[0] > 1 and t[-1] - t[b] > 1.5 and len(q) > 3 and len(w) > 3 and 5 < np.median(q) < 16.5 and \
                w.min() < .7 * np.median(q) and all(abs(y - x) > .8 for y in H):
            H.append(t[b])
    return np.array(H)


def wedged(R, hit, T=4., D=2.):
    """卡住了却没震动（钻进箱子、顶着软网）：一段里有 T 秒以上几乎没挪窝，从刚卡住的那一刻起算碰，到挪开为止都不作数。
    不补上的话，这种地方会被记成“干净飞过”，下一圈照样往里钻。返回补上的 [(起, 止), ...]。"""
    t, g, x, out = R[:, 0], R[:, 6].astype(int), R[:, 7:9], []
    for k in np.unique(g):
        q = np.flatnonzero(g == k)
        if len(q) < 8 or t[q[-1]] - t[q[0]] < T + 1:
            continue
        for u in np.arange(t[q[0]], t[q[-1]] - T, .25):
            w = q[(t[q] >= u) & (t[q] < u + T)]
            if len(w) < 40:
                continue
            c = np.median(x[w], 0)
            if (np.hypot(*(x[w] - c).T) < D).mean() < .85:
                continue
            a = int(w[np.argmax(np.hypot(*(x[w] - c).T) < D)])
            far = q[(t[q] > u + T) & (np.hypot(*(x[q] - c).T) > 2 * D)]
            b = int(far[0]) if len(far) else int(q[-1])
            if not any(t[a] - 1. < t[i] < t[a] + 1.5 for i, _ in hit):
                out.append((a, b))
            break
    return out


def clean(rows, rings, size=None):
    """→ (位置和速度换成平滑结果的 rows, 碰撞 [(前, 后)])；算不了时返回 None。"""
    q = solve(rows, rings, size)
    if q is None:
        return None
    R, P, V, e = q
    R = R.copy()
    ks = R[:, 6].astype(int)
    M = np.array([rings[k][:2] for k in ks], float)
    R[:, 14] += np.array([rings[k][2] for k in ks]) - R[:, 17]
    R[:, 7:9], R[:, 10:12], R[:, 12:14] = P, V, M
    R[:, 17] = [rings[k][2] for k in ks]
    raw = np.asarray(rows, float)
    if raw.shape[1] > 30:                             # 手柄震动直接记下来的撞击（见 shake.py），不用猜
        i = [min(int(np.searchsorted(R[:, 0], raw[j, 0])), len(R) - 1) for j in np.flatnonzero(raw[:, 30] > 0)]
        H = [(max(0, b - 1), b) for b in i]
        return R, H + wedged(R, H)
    h, t = before(R, e, rows), R[:, 0]
    H = [(max(0, a - 1), i) for a, i, D in kicked(R) if D > KICK or len(h) and np.abs(h - t[a]).min() < .6]
    return R, H


def main(log, prof, out):
    """后台：一圈的记录 + 档案 → 这一圈的样本（json）。"""
    from .learn import Profile
    p = Profile(Path(prof))
    raw = np.load(log)
    q = clean(raw, p.rings, p.size)
    d = {} if q is None else samples(q[0], p.rings, p.paths, q[1])
    if d and raw.shape[1] > 30:
        d[SURE] = [[float(raw[0, 0]), 0., 0., 0]]
    tmp = Path(out + ".tmp")
    tmp.write_text(json.dumps(d), "utf8")
    tmp.replace(out)


if __name__ == "__main__":
    main(*sys.argv[1:4])

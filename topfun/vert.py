"""老撞在同一处、而且撞的圈和干净的圈高低分得开：照干净圈的高度过去，而且提前拉。

多半不是参考线低，是过完上一环才开始使劲，升降要一会儿才上得来，来不及。
所以两件事：线在那里不许比干净圈的高度更靠撞的那边（raised）；再晚就到不了那个高度时，不管规划器怎么想先按住（press）。"""
from __future__ import annotations

import numpy as np
from numba import njit

from . import tunnel
from .dyn import advance

ON = True                              # 总开关；关掉和以前完全一样
HITS, CLEAN = 3, 5                     # 至少撞过几圈、干净过几圈
SPAN, BACK = 1.5, 1.2                  # 沿路相差多少以内算同一处；看撞点前多远处的高度
APART, SURE = .35, .8                  # 高度中位差多少、随机各抽一圈有几成分得对，才算分得开
DOWN = False                           # 要不要也管“从低处过才干净”的：tune 组看不出好处（没低到 1/12 撞，低到了 3/39），先不管
AWAY = 9.                              # 上一段离环这么近撞过的圈不算
ROOM = .2                              # 上一环处最多比环心高（低）多少
SPARE = .3                             # 按住到底也只剩这么点富余：该按了
STEP = .025


def spots(free, rings, paths):
    """{段: [(沿路多远, 比示范高多少, +1 要更高 / -1 要更低)]}。free：各圈的样本，见 Profile.free；只看有震动真值的圈。"""
    out, laps = {}, [l for l in free if tunnel.SURE in l]
    for k in rings:
        if k < 1 or k not in paths or k - 1 not in rings:
            continue
        w = tunnel.route(rings, paths[k], k)
        v = tunnel.route(rings, paths[k - 1], k - 1) if k - 1 in paths and (k == 1 or k - 2 in rings) else None
        if w is None:
            continue
        L0, Q = tunnel._length(v)[-1] if v is not None else 1e9, []
        for l in laps:
            a = np.array(l.get(k, ()), float).reshape(-1, 4)
            h = np.flatnonzero(a[:, 3] > 0)       # 撞的排在后面，按先后
            if len(h) and any(x[3] > 0 and x[0] > L0 - AWAY for x in l.get(k - 1, ())):
                continue
            if len(h):                            # 只要第一次撞之前的
                a = a[(a[:, 3] == 0) & (a[:, 0] < a[h[0], 0] - 1.) | (np.arange(len(a)) == h[0])]
            if len(a):
                a = a[np.argsort(a[:, 0], kind="stable")]
                Q.append((a, a[-1, 0] if len(h) else None))
        F = np.array([f for _, f in Q if f is not None])
        if len(F) < HITS:
            continue
        near = np.abs(F[:, None] - F) <= SPAN
        j = int(near.sum(1).argmax())
        s0 = float(np.median(F[near[j]]))
        at = max(s0 - BACK, .5)
        z = lambda q: np.array([np.interp(at, a[:, 0], a[:, 2]) for a in q if a[0, 0] < at + 1.])
        b = z([a for a, f in Q if f is not None and abs(f - s0) <= SPAN])
        c = z([a for a, f in Q if f is None and a[-1, 0] > s0 + SPAN])       # 整段都干净才算：躲过这里又撞上后面的屋顶，不能当榜样
        if len(b) < HITS or len(c) < CLEAN:
            continue
        d = float(np.median(c) - np.median(b))
        g = 1. if d > 0 else -1.
        if (d > 0 or DOWN) and abs(d) >= APART and (g * (c[:, None] - b) > 0).mean() >= SURE:
            out[k] = [(s0, float(np.median(c)), g)]
    return out


def raised(q, w, S, rings):
    """第 k 段要飞的线 q 在 S 说的那几处不许比干净圈的高度更靠撞的那边；本来就过了的不动，所以不会越挪越远。w：示范。"""
    La, Lw = tunnel._length(q), tunnel._length(w)
    g = np.unique(np.r_[La, np.arange(0, La[-1], 1.)])
    p = np.column_stack([np.interp(g, La, c) for c in q.T])
    f = g / (La[-1] + 1e-9) * Lw[-1]
    base = np.interp(f, Lw, w[:, 2])
    for s0, h, up in S:
        m = np.interp(f, [s0 - BACK - 5., s0 - BACK, s0 + SPAN, s0 + SPAN + 4.], [0., 1., 1., 0.])
        z = base + h
        for c in rings:                           # 离环越近越靠环心
            r = ROOM + .5 * np.maximum(0., np.hypot(p[:, 0] - c[0], p[:, 1] - c[1]) - 1.5)
            z = np.clip(z, c[2] - r, c[2] + r)
        m[[0, -1]] = 0.
        p[:, 2] += m * up * np.maximum(0., up * (z - p[:, 2]))
    return p


def lift(w, m, S, rings, f):
    """示范 w 按学来的偏移 m 挪过以后，沿路 f（0～1）处又因为这里多挪了多少高低。"""
    L = tunnel._length(w)
    g = np.unique(np.r_[L, np.arange(0, L[-1], 1.)])
    q = np.column_stack([np.interp(g, L, c) for c in w.T])
    q[:, 2] += np.interp(g / (L[-1] + 1e-9), m[:, 0], m[:, 2])
    r = raised(q, w, S, rings)
    return np.interp(f * L[-1], tunnel._length(r), r[:, 2]) - np.interp(f * L[-1], g, q[:, 2])


@njit(cache=True)
def _ride(z, v, b, u, T, tr, D):
    """升降一直按 u，过 T 秒、过 tr 秒各在多高。"""
    X, t, zr = np.zeros(13), 0., np.nan
    X[10], X[11], X[12] = z, v, b
    while t < T:
        if zr != zr and t >= tr:
            zr = X[10]
        advance(X, 0., 0., 0., u, D, STEP)
        t += STEP
    return X[10], zr


def press(Z, D, T, goal, up, tr, ring, held):
    """再不按住就到不了吗？Z = [高 升速 出力]，T 秒后要到 goal（up：要更高还是更低）；tr 秒后先过上一环（高 ring，nan = 已经过了）。
    held：正按着。返回要不要按。"""
    z, zr = _ride(*Z, up, T, tr, D)
    if up * (_ride(*Z, 0., T, tr, D)[0] - goal) >= 0:      # 现在松手也够了
        return False
    if zr == zr and up * (zr - ring) > ROOM:     # 会从上一环的边上蹭过去
        return False
    return up * (z - goal) <= SPARE * (3. if held else 1.)

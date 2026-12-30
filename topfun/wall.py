"""柱子、墙角的边界：过了某条线就撞，没过就没事。

危险图按左右远近做平滑平均，这种一刀切的边界会被抹平。规划器只要知道边界在哪就绕得开，也不慢。
这里直接找：老撞的地方，哪一侧、从多远开始，“界外一个撞率、界内一个撞率”比“全段一个撞率”说得通得多。"""
import numpy as np

from . import tunnel

ON = True
NEED = 3.                                       # 对数似然要好出这么多
LAPS, NEAR = 40, 4.                             # 看最近多少圈；离老撞处多远以内算同一处
BEFORE, AFTER = 4., 2.                          # 老撞处之前、之后多远都立上墙
ROOM = .6                                       # 瞄的地方离界至少这么远


def cut(v):
    """一圈一段的样本 → (第一下撞在沿路哪儿, 撞之前的 [[沿路, 偏右], ...])。弹开以后的不要。"""
    h = [q for q in v if q[3] > 0]
    s0 = h[0][0] - tunnel.BACK if h else 1e9
    a = [q[:2] for q in v if q[3] <= 0 and q[0] <= s0] + ([[s0, h[0][1]]] if h else [])
    return s0, np.array(sorted(a), float).reshape(-1, 2)


def look(Q, s):
    """[[偏右, 撞没撞], ...]：各圈到老撞处 s 跟前时在哪儿、有没有撞在那一带。更早就撞了的、没飞到的不算。"""
    o = []
    for s0, a in Q:
        if s0 < s - NEAR or not len(a) or a[0, 0] > s or a[-1, 0] < min(s, s0) - 3 or s0 > s + NEAR and a[-1, 0] < s:
            continue
        o.append((np.interp(s - 1, a[:, 0], a[:, 1]), s0 <= s + NEAR))
    return np.array(o, float).reshape(-1, 2)


def _fit(h, n):
    p = (h + .5) / (n + 1.)
    return h * np.log(p) + (n - h) * np.log(1 - p)


def edge(o):
    """(好出多少, 哪侧, 界, 界外撞率, 界内撞率, 界内中位)；说不清返回 None。示范算干净飞过一圈。"""
    x, y, best = np.r_[o[:, 0], 0.], np.r_[o[:, 1], 0.], None
    one = _fit(y.sum(), len(y))
    for g in (1, -1):
        for e in np.arange(-2, 2.05, .1):
            b = x * g >= e
            if b.sum() < 4 or (~b).sum() < 3 or y[b].mean() - y[~b].mean() < .3:
                continue
            d = _fit(y[b].sum(), b.sum()) + _fit(y[~b].sum(), (~b).sum()) - one
            if best is None or d > best[0]:
                best = float(d), g, float(e), float(y[b].mean()), float(y[~b].mean()), float(np.median(x[~b]))
    return best


def spots(Q):
    """最近各圈的首撞在沿路哪几处扎堆（NEAR 内 ≥3 次）。一段里常有好几处：绕开第一根柱子，就轮到后面的墙角；
    只认一处的话，撞的地方一往后移，前面那堵墙就没了，又去撞第一根。"""
    h, out = np.array([q[0] for q in Q[-LAPS:] if q[0] < 1e8]), []
    while len(h) >= 3:
        n = (np.abs(h[:, None] - h) <= NEAR).sum(1)
        i = np.abs(h - h[n.argmax()]) <= NEAR
        if n.max() < 3:
            break
        s = float(np.median(h[i]))
        h = h[~i]
        if s > 2:
            out.append(s)
    return out


def find(free):
    """各圈的样本 → {段: [(老撞处, 哪侧, 界, 界外撞率, 界内撞率, 界内中位), ...]}，沿路从近到远"""
    by, out = {}, {}
    for lap in free:
        if tunnel.SURE in lap:                    # 撞没撞是手柄震动说的才算
            for k, v in lap.items():
                if k != tunnel.SURE and len(v) > 2:
                    by.setdefault(k, []).append(cut(v))
    for k, Q in by.items():
        if len(Q) < 6:
            continue
        for s in sorted(spots(Q)):
            o = look(Q[-LAPS:], s)
            b = edge(o) if len(o) >= 6 else None
            if b and b[0] >= NEED:
                out.setdefault(k, []).append((s, *b[1:]))
    return out


def put(risk, walls, length):
    """把墙立进危险图：界外封顶，界内按离该走的位置多远算。length：{段: 沿路长}。返回新的一份，原来的不动。"""
    risk, r = dict(risk), (np.arange(tunnel.NR) - tunnel.NR // 2) * tunnel.DR
    for k, W in walls.items():
        if k not in risk or k not in length:
            continue
        C = np.array(risk[k], float)
        for i, s in enumerate(np.linspace(0, length[k], len(C))):
            on = [w for w in W if max(1., w[0] - BEFORE) <= s <= w[0] + AFTER]
            if not on:
                continue
            m = [g * min(m * g, e - ROOM) for _, g, e, _, _, m in on]
            m = m[int(np.argmin([abs(w[0] - s) for w in on]))]
            c = np.minimum(tunnel.CEIL, tunnel.BASE * np.maximum(0, np.abs(r - m) - tunnel.FREE) ** 2)
            c = c + tunnel.TOP * np.max([1 / (1 + np.exp(-(r * g - e) / .08)) for _, g, e, *_ in on], 0)
            C[i] = np.minimum(tunnel.TOP, c - c.min())        # 两边的墙合起来堵死时只留相对高低，不然会停在前面不敢过
        risk[k] = C
    return risk


def lengths(rings, paths, ks):
    out = {}
    for k in ks:
        w = tunnel.route(rings, paths[k], k) if k in paths and k in rings and (k == 0 or k - 1 in rings) else None
        if w is not None:
            out[k] = float(tunnel._length(w)[-1])
    return out

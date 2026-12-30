"""示范线错了的段：照着飞几乎圈圈撞，却有几圈没撞的走了同一条别的路。把那条路换上去试几圈，没明显变好就换回来。

只有一圈没撞多半是侥幸，所以要两圈以上没撞、彼此吻合、又都离示范线很远才换。"""
import numpy as np

from . import tunnel

MANY, LAST, RATE = 12, 8, .85        # 至少飞过几圈；最近几圈里撞了几成以上
OFF, NEAR = 1.2, .5                  # 离示范线多远算走了别的路；两圈之差小于它们离示范线的这么多倍，算同一条路
TRY, GAIN, FAST = 4, .3, .7          # 试几圈；撞的比例至少降这么多、又没变慢，或者平均快这么多秒，才留下


def cut(R, k, rings, path):
    """一圈里第 k 段：{撞没撞, 用时, 沿示范线各处的 (偏右, 偏高), 端点相对的点列}；看不全的返回 None。"""
    if R.ndim < 2 or R.shape[1] < 32 or R[:, 6].max() <= k:
        return None
    m, p = np.flatnonzero(R[:, 6] == k), np.flatnonzero(R[:, 6] == k - 1)
    if len(m) < 10 or len(p) < 5:
        return None
    o = {"hit": bool((R[m, 30] > 0).any()), "t": float(np.ptp(R[m, 0]))}
    a, b = (np.r_[np.median(R[q[-8:], 12:14], 0), np.median(R[q[-8:], 17])] for q in (p, m))
    X = R[m][:, [7, 8, 14]]
    w = tunnel.route(rings, path, k, a, b)
    if o["hit"] and w is not None:             # 每次撞之前那一刻：[沿路几成, 比示范线高多少, 升降速度]
        h = R[m, 30] > 0
        j = np.maximum(np.flatnonzero(h & ~np.r_[False, h[:-1]]) - 5, 0)
        s, _, u = tunnel.project(w, X[j, :2], X[j, 2])
        o["at"] = np.column_stack([s / tunnel._length(w)[-1], u, R[m[j], 15]]).tolist()
    if o["hit"]:
        return o
    u = (X[-1] - X[-min(6, len(X))])[:2]
    u, e = u / (np.hypot(*u) + 1e-6), X[-1] - b                 # 最后一帧往往还差一小截没到环：沿路的不算偏，横向和高低才算
    if w is None or abs(e[0] * u[1] - e[1] * u[0]) > 1.2 or abs(e[2]) > 1.2 or abs(e[:2] @ u) > 3 or np.linalg.norm(X[0] - a) > 6 or np.hypot(*np.diff(X[:, :2], axis=0).T).max() > 1.2:
        return o                               # 位置中途跳过、或者头尾对不上环：这条轨迹不能当路线
    s, r, h = tunnel.project(w, X[:, :2], X[:, 2])
    L = float(tunnel._length(w)[-1])
    if L < 12 or np.diff(np.maximum.accumulate(s)).max() > 8:
        return o
    z, u = np.arange(2., L - 2, 1.), np.maximum.accumulate(s)
    o["off"] = np.column_stack([np.interp(z, u, r), np.interp(z, u, h)])
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(X[:, :2], axis=0).T))]
    f = np.linspace(.03, .97, 32)
    P = np.column_stack([np.interp(f * d[-1], d, np.convolve(np.pad(X[:, c], 3, "edge"), np.ones(7) / 7, "valid")) for c in range(3)])
    o["pts"] = np.column_stack([f, P - a - f[:, None] * (b - a)]).round(3).tolist()
    return o


def pick(laps):
    """laps：各圈的 cut 结果，旧的在前。该换就返回那条路 (用时, 点列)，否则 None。"""
    v = [x for x in laps if x]
    if len(v) < MANY or np.mean([x["hit"] for x in v[-LAST:]]) < RATE:
        return None
    T = np.median([x["t"] for x in v if x["hit"]])
    C = [x for x in v if "off" in x and x["t"] < T and (np.abs(x["off"]) > OFF).any(1).mean() >= .4]
    best = None
    for x in C:
        near = [y for y in C if y is not x and _gap(x["off"], y["off"]) < NEAR * min(_gap(x["off"], 0 * x["off"]), _gap(y["off"], 0 * y["off"]))]
        if near and (best is None or x["t"] < best["t"]):
            best = x
    return None if best is None else (round(best["t"], 2), best["pts"])


def height(laps, new, path, rings, k):
    """整条换过去不行的，第二次只试高度：常撞的那一截用没撞过的圈的高度，左右和别处照旧。new 是 pick 挑的那条。"""
    w, z = (tunnel.route(rings, p, k) for p in (path, [new[0], new[1], "demo"]))
    A = np.array([q[0] for x in laps if x for q in x.get("at", [])[:3] if abs(q[1]) < 3.5])
    if w is None or z is None or len(A) < 10:
        return None
    L, M = tunnel._length(w), tunnel._length(z)
    lo, hi = np.percentile(A, [10, 90])
    f = np.linspace(.02, .98, 49)
    Q = np.column_stack([np.interp(f * L[-1], L, w[:, i]) for i in range(3)])
    g = np.clip(1 - np.maximum(np.maximum(lo - .04 - f, f - hi - .1), 0) * L[-1] / 6., 0, 1)       # 两头用 6 个单位接回去
    Q[:, 2] += g * (np.interp(f * M[-1], M, z[:, 2]) - Q[:, 2])
    a = np.array(rings[k - 1], float)
    return new[0], np.column_stack([f, Q - a - f[:, None] * (np.array(rings[k], float) - a)]).round(3).tolist()


def _gap(a, b):
    n = min(len(a), len(b))
    return float(np.median(np.hypot(*(a[:n] - b[:n]).T)))


def verdict(base, before, laps, mean=None):
    """换上以后的各圈 → 1 留下，-1 换回来，0 再看看。base：换之前撞的比例，before：撞的圈的中位用时，mean：换之前平均用时。"""
    v = [x for x in laps if x]
    if len(v) >= 2 and all(x["hit"] and x["t"] > before + 3 for x in v[:2]):
        return -1                              # 头两圈就明显更糟：不等了
    if len(v) < TRY:
        return 0
    t, h, m = np.mean([x["t"] for x in v[:TRY]]), np.mean([x["hit"] for x in v[:TRY]]), before if mean is None else mean
    return 1 if t <= m - FAST or h <= base - GAIN and t <= m else -1          # 要的是快：只剩轻擦、平均快了就留下

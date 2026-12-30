"""老撞在同一处、又看不出该高还是该低：主动试。一圈照旧、一圈把那一处压低一点，自己跟自己比，真好才留下；没好就算了。

光看记录学不出来：高度读数每圈漂零点几，而且几乎没飞过更低的线。撞时比示范飞得高的段往下压。"""
from __future__ import annotations

import numpy as np

from . import tunnel

ON = True                              # 总开关；关掉和以前完全一样
LAST, HITS, RATE = 12, 4, .35          # 最近几圈里，同一处撞过几圈、占几成，才算老撞
SPAN, STEP = 1.5, .5                   # 沿路相差多少以内算同一处；压低（抬高）多少
TRY, GAIN = 4, .3                      # 每边试几圈；平均每圈少花几秒才算好
BAD, WORST = 4., 6.                    # 头两次试都多花这么久：这边不行；一次最多算几秒
SIDES = -1,                            # 只试压低
BOTH = 2                               # 一圈最多同时试几处


def places(free, rings):
    """{段: (沿路多远, 撞时比示范高多少)}：最近老撞在同一处的段。"""
    out, laps = {}, [l for l in free if tunnel.SURE in l][-LAST:]
    for k in rings:
        q = [np.array(l[k], float).reshape(-1, 4) for l in laps if len(l.get(k, ()))]
        F = np.array([a[a[:, 3] > 0][0][[0, 2]] for a in q if (a[:, 3] > 0).any()])
        if k < 1 or k - 1 not in rings or k == max(rings) or len(F) < HITS:      # 最后一段：冲线时也震，不是撞
            continue
        near = np.abs(F[:, None, 0] - F[:, 0]) <= SPAN
        m = near[near.sum(1).argmax()]
        if m.sum() >= HITS and m.sum() >= RATE * len(q):
            out[k] = float(np.median(F[m, 0])), float(np.median(F[m, 1]))
    return out


def better(e, up):
    """试的圈比照旧的圈少花够多，而且撞得不更多。e: {"0": [[多花几秒, 撞没撞]], "-1": …, "1": …}"""
    a, b = (np.array(e.get(x, []), float).reshape(-1, 2) for x in (str(up), "0"))
    return len(a) >= 2 and len(b) >= 2 and a[:, 0].mean() <= b[:, 0].mean() - GAIN and a[:, 1].mean() <= b[:, 1].mean()


def side(e):
    """这一段该往哪边：(方向, 定了没有)；都试过不行返回 (0, True)。"""
    for up in (e["first"], -e["first"]):
        v = e.get(str(up), [])
        if up not in SIDES or len(v) >= 2 and min(x[0] for x in v[:2]) >= BAD:
            continue
        if len(v) < TRY:
            return up, False
        if better(e, up):
            return up, True
    return 0, True


def plan(P, free, rings, paths, skip, lap):
    """P：各段试的记录，就地添新的段。返回 (这圈各段往哪边 {段: -1／0／+1}, 给 vert 用的 {段: [(沿路多远, 高多少, 方向)]})。"""
    for k, (s, h) in places(free, rings).items():
        up = -1 if h > 0 else 1                   # 往示范那边试
        if k not in P and k in paths and k not in skip and up in SIDES:
            P[k] = {"s": round(s, 1), "h": round(h, 2), "first": up}
    now, spots, n = {}, {}, 0
    for k in sorted(P):
        if k in skip or k not in paths or k not in rings or k - 1 not in rings:
            continue
        up, sure = side(P[k])
        if up and not sure and ((lap + k) % 2 or n >= BOTH):
            up = 0
        elif up and not sure:
            n += 1
        now[k] = up
        if up:
            spots[k] = [(P[k]["s"], P[k]["h"] + up * STEP, float(up))]
    return now, spots


def note(P, now, late, hit):
    """飞完一圈记成绩。late: {段: 多花几秒}；hit: 撞过的段。上一段出了大事的不算，是被带歪的。"""
    for k, up in now.items():
        if k in P and k in late and late.get(k - 1, 0.) < 2.5:
            P[k][str(up)] = (P[k].get(str(up), []) + [[round(min(max(late[k], 0.), WORST), 1), int(k in hit)]])[-8:]

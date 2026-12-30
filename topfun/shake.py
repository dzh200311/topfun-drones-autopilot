"""手柄震动 → 过环和撞击。游戏自己发的信号，比从画面、速度里猜可靠得多。

过环是固定的波形：约 .1 秒爬到 85–100，回落，.3 秒处再鼓一下，然后拖一秒多的尾巴。
撞击是短尖峰：轻擦 50–80、一下就没；重撞 110 左右、撑两三百毫秒。平时螺旋桨只有 1–4。
"""
from __future__ import annotations

import numpy as np

DT = .02
RISE, HARD = 25., 95.                 # 至少抬高这么多才算一下；到这个强度算重撞
PEAK = 78.                            # 过环的主峰至少这么高（1738 次对得上的过环里 99% 在 86 以上），矮的是第二鼓或轻擦
TAIL = 13.                            # 一下之后 .42–.6 秒还有这么强：是过环的尾巴，撞击早没了


def series(Q, a=None, b=None):
    """[(时刻, 大, 小)] → 每 DT 一格的强度（没新消息就保持上一个值）。"""
    Q = np.asarray(Q, float).reshape(-1, 3)
    if not len(Q):
        return np.zeros(0), np.zeros(0)
    t = np.arange(Q[0, 0] if a is None else a, (Q[-1, 0] + 1. if b is None else b), DT)
    i = np.searchsorted(Q[:, 0], t, "right") - 1
    y = np.where(i >= 0, Q[np.maximum(i, 0), 1:].max(1), 0.)
    y[(i >= 0) & (t - Q[np.maximum(i, 0), 0] > 1.)] = 0.      # 太久没消息：当作停了
    return t, y


def decode(Q, now=None):
    """→ (过环时刻[], [(撞击时刻, 强度, 持续秒)])。now：实时用，只认已经看得全的（过环要等 .6 秒，撞击 .45 秒）。"""
    t, y = series(Q, b=now)
    n, rings, hits, k = len(y), [], [], int(.08 / DT)
    if n < 2 * k:
        return rings, hits
    low = np.array([y[max(0, i - k):i + 1].min() for i in range(n)])
    up = y - low
    i, w = 1, lambda s: int(round(s / DT))
    while i < n:
        if up[i] < RISE:
            i += 1
            continue
        j = i
        while j > 0 and i - j < k and y[j - 1] < y[j]:
            j -= 1                                # 开始抬的那一格
        base, top = low[i], float(y[j:j + w(.16)].max())
        if j + w(.6) > n and now is not None:
            break
        late, dip = y[j + w(.42):j + w(.6)], y[j + w(.16):j + w(.3)]
        ring = len(late) > 3 and top >= PEAK and np.median(late) > max(TAIL, base * .6 + 9) and len(dip) and y[j + w(.24):j + w(.42)].max() > dip.min() + 8
        if ring and rings and t[j] - rings[-1] < .62:     # 前一下的“尾巴”其实是这个环：前一下是撞击
            hits.append((rings.pop(), HARD, .2))
        if ring:
            rings.append(float(t[j]))
            # 过环波形的上沿：主峰 .08–.16 秒，.32–.44 秒必有第二鼓到 60–75，.6 秒还有一小鼓
            env = np.interp(np.arange(n - j) * DT, [.2, .24, .3, .5, .54, .68, .76, 1., 1.6], [118, 90, 82, 82, 60, 55, 42, 32, 16])
            m = j + w(.16)                         # 过环的波形之外再冒尖的，才是撞击
            while m < min(n, j + w(1.4)) and not (up[m] >= RISE and y[m] > env[m - j]):
                m += 1
            i = m
        else:
            e = j + 1
            while e < n and y[e] > base + .3 * (top - base):
                e += 1
            if hits and t[j] - hits[-1][0] < .16:  # 同一下分成两截发过来的
                hits[-1] = (hits[-1][0], max(top, hits[-1][1]), float(t[j] - hits[-1][0] + (e - j) * DT))
            else:
                hits.append((float(t[j]), top, float((e - j) * DT)))
            i = max(e, i + 1)
            while i < n and y[i] <= y[i - 1] and up[i] >= RISE:
                i += 1
    return rings, sorted(hits)


class Feel:
    """飞的时候一边收一边认。poll(现在) → (新的过环时刻[], 新的撞击[])，每件事只报一次。"""

    def __init__(self, pad, start):
        self.q, self.start = getattr(getattr(pad, "g", None), "shakes", None), start
        self.r = self.h = start
        self.n, self.t = 0, 0.

    def poll(self, now):
        if self.q is None or now - self.t < .05:
            return [], []
        self.t = now
        x = [e for e in list(self.q)[-400:] if e[0] > max(self.start, now - 3.5)]
        r, h = decode(x, now) if x else ([], [])
        r = [u for u in r if u > self.r + .3]
        h = [u for u in h if u[0] > max(self.h + .1, now - 1.2)]      # 窗口左边会切出半个旧波形，太早的不是新的一下
        if r:
            self.r, self.n = r[-1], self.n + len(r)
        if h:
            self.h = h[-1][0]
        return r, h


BUMP, RING = 30, 31                # 记录里新加的两列：这一行撞了多重（没撞是 0）、这一行穿过了环


class Match:
    """震动和画面对表。震动在串流那头排队：一直震就越积越晚（一圈能晚到 1 秒多），静一下又归零，
    所以晚多少要跟着量：每对上一个环就修一次。"""
    EARLY, LATE = .55, .65                # 比预计的早 / 晚这么多以内才算同一个环

    def __init__(self):
        self.lag, self.done, self.log, self.wait, self.n = 0., [], [], [], 0

    def mine(self, tp):
        return any(abs(m - tp) < .03 for m in self.done)

    def add(self, u, passes):
        """对上了返回那次过环的时刻，否则 None。"""
        far = lambda p: min(abs(u - p - self.lag), abs(u - p) + .35)      # 按刚才的延迟对，或者延迟刚归零
        c = [p for p in passes if not self.mine(p) and -self.EARLY < u - p < self.lag + self.LATE]
        if not c:
            self.wait = [w for w in self.wait if u - w < 3] + [u]     # 程序可能认得慢：先挂着
            return None
        p = min(c, key=far)
        e = u - p - self.lag
        self.lag = min(1.8, max(-.25, self.lag + (.5 if abs(e) < .45 else 1.) * e))
        self.done.append(p)
        self.log.append((p, u - p))
        self.n += 1
        return p

    def silent(self, tp, t):
        """这次过环该来的震动，到现在还没来（来了要 .62 秒才认得出）。"""
        if self.n < 3 or self.mine(tp) or t <= tp + self.lag + self.LATE + .68:
            return False
        w = [u for u in self.wait if abs(tp - u + max(0., self.lag)) < 2.2]
        if w:                                     # 早就震过了是程序认得慢；晚一点才震，是先认早了、随后真穿过了
            self.wait.remove(w[-1])
            self.done.append(tp)
            return False
        return True


def late(passes, rings):
    """整圈一起对：→ 函数(时刻) = 那时震动晚多少秒。"""
    m = Match()
    for u in rings:
        m.add(u, passes)
    if len(m.log) < 3:
        return lambda x: 0.
    p, d = np.array(sorted(m.log)).T
    # 比换环时刻早 .15 秒以上，是换环记晚了，不是震动来得早
    d = np.maximum(-.15, [np.median(d[max(0, i - 1):i + 2]) for i in range(len(d))])
    return lambda x: float(np.interp(x, p + d, d))


TWIST = .5                         # 弧度：机头偏离操纵该有的样子这么多，只能是撞的
JOLT = 60.                         # .1 秒里速度变得比这还快（摇杆最多十几）：是被弹开的


def pin(R, i, lo=0):
    """震动说撞了，但它在串流里排队，能晚零点几秒，人已经弹出去好几个单位。看它前后哪一刻速度突然变了，那才是碰上的地方；
    没有明显突变（正面顶住、轻擦）就照震动的。lo：不许早过这一行（上一下撞击）。"""
    t, V = R[:, 0], R[:, 10:12]
    a, b = max(lo + 1, int(np.searchsorted(t, t[i] - .5))), int(np.searchsorted(t, t[i] + .1))
    if b - a < 3:
        return i
    q = np.arange(a, b)
    j = np.clip(np.searchsorted(t, t[q] - .1), 0, len(t) - 1)
    dv = np.hypot(*(V[q] - V[j]).T) / np.maximum(t[q] - t[j], .05)
    m = q[dv.argmax()]
    return min(i, max(lo + 1, int(np.searchsorted(t, t[m] - .1)))) if dv.max() > JOLT else i


def stamp(rows, Q):
    """把整圈的撞击和过环记到飞行记录里，供落地后学习。没收到过震动（没开震动、没接手柄）就原样返回。"""
    R = np.asarray(rows, float)
    if not len(R) or R.shape[1] != BUMP or not len(Q) or np.asarray(Q)[:, 1:].max() < RISE:
        return R
    r, h = decode(Q)
    lag = late(R[np.flatnonzero(np.diff(R[:, 6]) > 0) + 1, 0], r)
    C = np.zeros((len(R), 2))
    last = 0
    for u, top, _ in h:
        i = int(np.searchsorted(R[:, 0], u - lag(u)))
        if 0 < i < len(R):
            i = last = pin(R, i, last)
            C[i, 0] = max(C[i, 0], top)
    for u in r:
        i = int(np.searchsorted(R[:, 0], u - lag(u)))
        if i < len(R):
            C[i, 1] = 1
    return masked(np.hstack([R, C]))


def masked(R):
    """环后面紧跟着柱子时，过环的震动把撞击的盖住了：机头被狠狠拧过去、却没记到撞。按拧的时刻补上。"""
    from .smooth import kicked
    if len(R) < 60:
        return R
    t = R[:, 0]
    h, r = t[R[:, BUMP] > 0], t[R[:, RING] > 0]
    for a, _, d in kicked(R):
        if d > TWIST and ((t[a] - r > -.3) & (t[a] - r < .6)).any() and not (np.abs(h - t[a]) < .7).any():
            R[a, BUMP] = HARD
    return R

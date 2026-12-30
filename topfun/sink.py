"""坠毁那一刻到底在哪，是撞毁的还是沉下去的。

入水以后画面还会照常亮一秒多，计时器一直在，然后变雪花；撞毁的计时器先消失，机体再翻滚近一秒才变雪花。
所以不用认水：看雪花开始前半秒，右下角“标准时间”那块白底标签还在不在就行（夜里读不出数字也认得出这块标签）。
每帧只存一小块图，坠毁以后才算。
"""
from __future__ import annotations

from collections import deque

import cv2
import numpy as np

ON = True                              # 总开关；关掉和以前完全一样
WET = 1.1                              # 入水到变雪花多少秒
DEAD = .9                              # 撞毁到变雪花多少秒：看不清标签时用
SAME, GONE = .6, .75                   # 标签和平时像到多少算还在（半秒里的中位）、单独一帧算还在
STEP, NEAR, FAR, MOST = .8, 3., 8., 1.6        # 每入水一次抬多少；离入水点多近全抬、多远不抬；最多抬多少
ROOM = .3                              # 环心往上最多到这里：环内半径约 .8，减去机身还要留余量
AGAIN = 4.                             # 离以前的入水点这么近就算同一处


def bit(f):
    """画面右下一小块，每行每列都按 360 行的疏密取。"""
    H, W = f.shape[:2]
    k = max(1, H // 360)
    y, x = int(.6 * H), int(.5 * W)
    return f[y:y + 60 * k:k, x:x + 120 * k:k].copy()


def snow(c):
    """是不是断了信号的雪花：没有颜色、横条纹很密。c 是 bit 取的小块。"""
    c = c.astype(np.int16)
    g = c.mean(2)
    v, h = np.abs(np.diff(g, axis=0)).mean(), np.abs(np.diff(g, axis=1)).mean()
    return bool((c.max(2) - c.min(2)).mean() < 9 and v > 4 and v > 2. * h)


class Tag:
    """盯着计时器标签。push 每帧调一次；坠毁以后 judge 给出 (哪一刻, 是不是沉下去的)。"""

    def __init__(self):
        self.box, self.boxes, self.ref = None, deque(maxlen=40), []
        self.q: deque = deque(maxlen=600)         # (时刻, 看雪花的小块, 标签那一小块)
        self.n = 0

    def push(self, t, f, hud, bad):
        self.n += 1
        p = None
        good = hud.present and not bad and hud.known is not None and hud.known[1] == hud.box      # 标准时间也读得出来，才真是那块标签
        if good:
            x, y, w, h = hud.box
            if self.box is None:
                self.boxes.append((x + w, y, h, f.shape[0]))
                if len(self.boxes) >= 12:         # 标签左半边常和背景连成一片：右边和高度最稳，宽按固定比例
                    r, y, h, _ = np.median(self.boxes, 0)
                    self.box = int(r - 3.5 * h), int(y), int(r), int(y + h)
        if self.box is not None:
            x0, y0, x1, y1 = self.box
            p = cv2.resize(f[y0:y1, x0:x1], (48, 12), interpolation=cv2.INTER_AREA).min(2)
            if good and self.n % 5 == 0 and len(self.ref) < 60:
                self.ref.append(p)
        self.q.append((t, bit(f), p))

    def look(self):
        """→ (各帧时刻, 标签和平时有多像)；没认清过标签返回 None。"""
        if len(self.ref) < 5:
            return None

        def unit(a):
            a = np.asarray(a, np.float32).reshape(len(a), -1)
            a = a - a.mean(1, keepdims=True)
            return a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-6)
        r = unit([np.median(np.array(self.ref), 0)])[0]
        k = [(t, p) for t, _, p in self.q if p is not None]
        return (np.array([t for t, _ in k]), unit([p for _, p in k]) @ r) if k else None

    def start(self):
        """雪花从哪一刻开始（灰屏判断要晚 .1～.4 秒）；没有雪花（黑屏、断线）返回 None。"""
        w = [x[0] for x in self.q if snow(x[1])]
        if len(w) < 3 or self.q[-1][0] - w[-1] > 1.6:      # 平常飞时个别画面也像雪花（几十圈里有几圈）：只认最后这一阵
            return None
        i = len(w) - 1
        while i > 0 and w[i] - w[i - 1] < .5:     # 雪花一阵密一阵疏，隔半秒以内都算连着
            i -= 1
        return w[i]

    def judge(self):
        on = self.start()
        if on is None:
            return None
        v = self.look()
        if v is None:
            return on - DEAD, False
        t, c = v
        a, b = (t > on - .5) & (t < on - .03), (t > on - 1.7) & (t < on - .4) & (c > GONE)
        if a.any() and np.median(c[a]) > SAME:
            return on - WET, True
        return float(t[b].max()) if b.any() else on - DEAD, False


def need(xy, k, dips):
    """第 k 段这些位置至少要比示范高多少（0 = 不管）。dips：[(环号, x, y, 入过几次水)]。"""
    up = np.zeros(len(xy))
    for r, x, y, n in dips:
        if abs(k - r) < 2:                        # 只管前后相邻的几段：别处从上面、下面路过的不算
            up = np.maximum(up, min(MOST, STEP * n) * np.clip((FAR - np.hypot(xy[:, 0] - x, xy[:, 1] - y)) / (FAR - NEAR), 0, 1))
    return up


def raised(q, w, k, dips, rings):
    """第 k 段要飞的线 q（xyz）在入过水的地方不许低于“示范 w + 要抬的”。本来就更高的不动，所以不会越抬越高。
    rings：两头环的位置，环附近不许抬到环外。"""
    L = [np.concatenate([[0], np.cumsum(np.hypot(*np.diff(x[:, :2], axis=0).T))]) for x in (q, w)]
    g = np.unique(np.r_[L[0], np.arange(0, L[0][-1], 1.)])
    p = np.column_stack([np.interp(g, L[0], c) for c in q.T])
    up = need(p[:, :2], k, dips)
    if not up.any():
        return q
    z = np.interp(g / (L[0][-1] + 1e-9), L[1] / (L[1][-1] + 1e-9), w[:, 2]) + up
    for c in rings:
        z = np.minimum(z, c[2] + ROOM + .5 * np.maximum(0., np.hypot(p[:, 0] - c[0], p[:, 1] - c[1]) - 1.5))      # 离环越近越低，斜着接到环里
    up[[0, -1]] = 0.                              # 环心那一点不动
    p[:, 2] = np.where(up > 0, np.maximum(p[:, 2], z), p[:, 2])
    return p


def lift(w, m, k, dips, rings, f):
    """第 k 段示范 w 按学来的偏移 m（[[比例, 左右, 高低]]）挪过以后，沿路 f（0～1）处又因为入过水多抬了多少。"""
    L = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(w[:, :2], axis=0).T))])
    g = np.unique(np.r_[L, np.arange(0, L[-1], 1.)])
    q = np.column_stack([np.interp(g, L, c) for c in w.T])
    q[:, 2] += np.interp(g / (L[-1] + 1e-9), m[:, 0], m[:, 2])
    r = raised(q, w, k, dips, rings)
    G = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(r[:, :2], axis=0).T))])
    return np.interp(f * L[-1], G, r[:, 2]) - np.interp(f * L[-1], g, q[:, 2])


def place(hits, rings, o=(0., 0.)):
    """撞点记录里入过水的那些 → [(段, x, y, 几次)]。"""
    return [(h[0], rings[h[0]][0] + h[1] + o[0], rings[h[0]][1] + h[2] + o[1], -h[4]) for h in hits if h[4] < 0 and h[0] in rings]


def spot(rows, at):
    """at 那一刻在哪：[正飞第几段, 相对那一段终点环的 x, y, z]。用当时的环位置，之后位置再怎么跳都不影响。"""
    r = next((r for r in reversed(rows) if r[0] <= at), None)
    if r is None:
        return None
    h = [int(r[6]), *(float(r[a] - r[b]) for a, b in ((7, 12), (8, 13), (14, 17)))]
    return h if all(np.isfinite(h)) else None


def note(hits, h, spot):
    """记一次入水：hits 里次数写成负数（-1 = 一次）。离以前的入水点近就加一次。spot：把一条记录变成绝对位置的函数。"""
    for q in hits:
        if q[4] < 0 and abs(q[0] - h[0]) < 2 and np.hypot(*(spot(q) - spot(h))[:2]) < AGAIN:
            q[4] -= 1
            return hits
    return hits + [[*h[:4], -1]]

"""右下角计时器的数字识别。

数字模板存在 digits.npz（每个数字一张 12x20 的小图），只认 0-9，
不读“标准时间 / PAR TIME”这些文字，所以和游戏语言无关。
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

import cv2
import numpy as np

GW, GH = 12, 20
_FILE = Path(__file__).with_name("digits.npz")


def label_box(frame: np.ndarray):
    """返回“标准时间”白底标签在原图里的 (x, y, w, h)，找不到返回 None。"""
    h, w = frame.shape[:2]
    y0, x0 = int(.80 * h), int(.78 * w)
    sub = cv2.cvtColor(frame[y0:, x0:], cv2.COLOR_BGR2HSV)
    k = h / 540
    white = cv2.inRange(sub, (0, 0, 168), (180, 40, 255))
    ker = lambda a, b: np.ones((max(1, round(a * k)), max(1, round(b * k))), np.uint8)
    solid = cv2.morphologyEx(white, cv2.MORPH_CLOSE, ker(5, 6))
    solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, ker(7, 15))
    cs, _ = cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in cs:
        x, y, bw, bh = cv2.boundingRect(c)
        if not (0.022 * h < bh < 0.055 * h and 1.7 < bw / bh < 6.0):
            continue
        if cv2.contourArea(c) < 0.8 * bw * bh:
            continue
        lab = sub[y:y + bh, x:x + bw, 2]
        if not 0.05 < float((lab < 120).mean()) < 0.6:
            continue
        right = sub[y:y + bh, x + bw + 2:min(sub.shape[1], x + bw + int(3.2 * bh)), 2]
        if right.size == 0 or not 0.06 < float((right > 165).mean()) < 0.6:
            continue
        # 标准时间写在深色底板上；计时数字那一行右边是场景，不会这么暗
        dark = float(np.median(right))
        if dark < 105 and (best is None or dark < best[0]):
            best = dark, (x + x0, y + y0, bw, bh)
    return best and best[1]


def _glyphs(gray: np.ndarray, hmin: float, hmax: float):
    """切出一行数字，返回 [(x, 12x20 图)]；要求正好 7 个等高数字（MMSSmmm）。"""
    best = None
    for thr in (200, 180, 215, 160, 230, 240):
        b = (gray > thr).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(b)
        items = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if hmin <= h <= hmax and w <= .8 * h and area > .15 * w * h:
                items.append((x, y, w, h, i))
        if len(items) < 7:
            continue
        # 取 y 与高度一致的一组
        med = np.median([t[1] for t in items])
        mh = np.median([t[3] for t in items])
        items = sorted(t for t in items if abs(t[1] - med) <= .15 * mh and abs(t[3] - mh) <= .15 * mh)
        if len(items) != 7:
            continue
        gl = []
        for x, y, w, h, i in items:
            g = np.zeros((h, int(round(h * .6))), np.float32)
            m = (lab[y:y + h, x:x + w] == i) * np.clip((gray[y:y + h, x:x + w].astype(np.float32) - 120) / 110, 0, 1)
            off = (g.shape[1] - w) // 2
            if off < 0:
                m, w, off = m[:, -off:-off + g.shape[1]], g.shape[1], 0
            g[:, off:off + m.shape[1]] = m
            gl.append((x, cv2.resize(g, (GW, GH), interpolation=cv2.INTER_AREA)))
        best = gl
        break
    return best


def rows(frame: np.ndarray, box):
    """(计时行灰度图, 标准时间行灰度图)，统一缩放到标签高 48 像素。"""
    x, y, w, h = box
    H, W = frame.shape[:2]
    k = 48 / h

    def crop(xa, ya, xb, yb):
        xa, ya, xb, yb = [int(round(v)) for v in (xa, ya, xb, yb)]
        c = frame[max(0, ya):min(H, yb), max(0, xa):min(W, xb)]
        g = c.min(2)  # 数字是纯白，取最小通道能压掉彩色背景
        return cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    right = x + w + 4.8 * h  # 不同 HUD 尺寸下数字区宽度不同，取宽一点
    return crop(x - 1.2 * h, y - 2.0 * h, right, y - .15 * h), \
        crop(x + w + .02 * h, y, right, y + h)


class Digits:
    def __init__(self, file=_FILE):
        self.t = np.load(file)["t"] if Path(file).exists() else None
        if self.t is not None:
            t = self.t.reshape(len(self.t), -1)   # 每 10 张一套字体：英文版、中文版
            t = t - t.mean(1, keepdims=True)
            self.n = t / np.linalg.norm(t, axis=1, keepdims=True)

    def classify(self, g):
        v = g.reshape(-1) - g.mean()
        s = (self.n @ (v / (np.linalg.norm(v) + 1e-6))).reshape(-1, 10).max(0)
        o = np.argsort(s)[::-1]
        return int(o[0]), float(s[o[0]]), float(s[o[0]] - s[o[1]])

    def read(self, gray, hmin, hmax):
        gl = _glyphs(gray, hmin, hmax)
        if gl is None or self.t is None:
            return None
        ds = []
        for _, g in gl:
            d, s, gap = self.classify(g)
            if s < .72 or gap < .02:
                return None
            ds.append(d)
        m, s = ds[0] * 10 + ds[1], ds[2] * 10 + ds[3]
        if s >= 60 or m > 9:
            return None
        return m * 60 + s + (ds[4] * 100 + ds[5] * 10 + ds[6]) / 1000


class HudReader:
    """逐帧读 HUD，并维护“画面时间 → 比赛用时”的偏移，抗单帧误读。"""

    def __init__(self):
        self.d = Digits()
        self.known = None                         # 标签上次在哪：它在屏幕上的位置是固定的
        self.reset()

    def reset(self):
        self.par_votes: deque = deque(maxlen=15)
        self.read_log: deque = deque(maxlen=180)   # (墙钟, 读数)
        self.box = None
        self.present = False

    guess = False                                  # 这一帧的计时器是照老位置猜的，没有真看到标签

    def update(self, frame, t):
        box = label_box(frame)
        self.guess = box is None
        if box is not None:
            tm, pr = rows(frame, box)
            p = self.d.read(pr, 22, 44)
            if p is not None:
                self.known = frame.shape, box
        elif self.known is not None and self.known[0] == frame.shape:
            # 浅色地面上白底标签和背景连成一片：照老位置读，深色底上的标准时间读得出来才算数
            box = self.known[1]
            tm, pr = rows(frame, box)
            p = self.d.read(pr, 22, 44)
            if p is None:
                box = None
        self.present = box is not None
        if box is None:
            return None
        self.box = box
        v = self.d.read(tm, 40, 80)
        if p is not None and abs(p - round(p)) < 1e-6 and 40 <= p <= 200:
            self.par_votes.append(int(p))
        if v is not None:
            self.read_log.append((t, v))
        return v

    @property
    def par(self):
        if len(self.par_votes) < 2:
            return None
        vals, n = np.unique(self.par_votes, return_counts=True)
        return int(vals[n.argmax()]) if n.max() >= 2 else None

    def elapsed(self, now):
        """正在计时则返回外推到 now 的用时。"""
        rs = [(t, v) for t, v in self.read_log if now - t < 3]
        if len(rs) < 3:
            return None
        return float(np.median([v - t for t, v in rs])) + now

    def running(self, now):
        rs = [(t, v) for t, v in self.read_log if now - t < .6]
        if len(rs) < 2:
            return None
        dt, dv = rs[-1][0] - rs[0][0], rs[-1][1] - rs[0][1]
        if dt < .12:
            return None
        return dv > .4 * dt

    def frozen(self, now, span=.9):
        """冻结的最终成绩：同一个值持续了 span 秒以上。"""
        rs = [(t, v) for t, v in self.read_log if now - t < span + 1.5]
        if len(rs) < 6 or now - rs[-1][0] > .5:
            return None
        last, first, n = rs[-1][1], rs[-1][0], 0
        for t, v in reversed(rs):
            if v != last:
                break
            first, n = t, n + 1
        return last if n >= 6 and rs[-1][0] - first >= span else None

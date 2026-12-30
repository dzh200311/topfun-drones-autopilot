"""画面识别：圆环、方位条、HUD 计时器、视角、黑屏。

所有坐标都归一化：x、y 除以画面宽、高；半径除以画面高。
识别只依赖颜色和形状，不读文字，所以游戏语言无所谓。
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np
from numba import njit

from .control import FOCAL

W, H = 960, 540  # 内部处理分辨率
HORIZON_FPV = 0.460

# 圆环内外径之比（从实机画面量得约 0.78），取环带中线采样
MID = 0.89


@dataclass
class Ring:
    x: float
    y: float
    r: float  # 外半径 / 画面高
    score: float
    clipped: bool = False


@dataclass
class Observation:
    t: float
    ring: Ring | None = None          # 当前目标（粉色）
    next_ring: Ring | None = None     # 再下一个（白色）
    rings: list[Ring] = field(default_factory=list)
    compass: float | None = None      # 当前目标方位角，度，右为正（仅第三人称有）
    fpv: bool = False
    hud: bool = False                 # 右下角计时器是否在
    timer_sig: np.ndarray | None = None
    black: bool = False
    gray: bool = False                # 坠毁后的去色画面
    motion: float = 0.0
    next_deg: float | None = None     # 下一环的方位角（方位条上的灰点）
    marker: tuple | None = None       # 目标不在视野内时，屏幕边缘的粉色小圆点 (x, y)


@dataclass
class VisionConfig:
    pink_lo: tuple[int, int, int] = (143, 28, 135)
    pink_hi: tuple[int, int, int] = (177, 190, 255)
    min_r_px: float = 5.0


# 方位条是非线性的：|x|/半宽 -> 角度。实机标定：同一帧里相邻字母相差 90°，中段再用粉环的画面位置定
_COMPASS_X = np.array([0.0000, 0.0784, 0.1568, 0.2352, 0.3136, 0.3921, 0.4705, 0.5489, 0.6273, 0.7057, 0.7841, 0.8625, 0.9409, 1.0])
_COMPASS_DEG = np.array([0.0, 6.1, 12.4, 19.2, 26.1, 33.4, 41.3, 48.9, 58.1, 68.3, 80.1, 94.2, 113.4, 135.7])


def compass_to_deg(u: float) -> float:
    return math.copysign(float(np.interp(abs(u), _COMPASS_X, _COMPASS_DEG)), u)


def deg_to_compass(d: float) -> float:
    return math.copysign(float(np.interp(abs(d), _COMPASS_DEG, _COMPASS_X)), d)


_ANG = np.linspace(0, 2 * math.pi, 72, endpoint=False)
_COS, _SIN = np.cos(_ANG), np.sin(_ANG)


def _sample(mask: np.ndarray, cx, cy, a, b, rot, k):
    """沿椭圆（按 k 缩放）采样 mask，返回画面内的布尔值与可见比例。"""
    c, s = math.cos(rot), math.sin(rot)
    ex, ey = a * k * _COS, b * k * _SIN
    px = np.rint(cx + ex * c - ey * s).astype(int)
    py = np.rint(cy + ex * s + ey * c).astype(int)
    ok = (px >= 0) & (px < mask.shape[1]) & (py >= 0) & (py < mask.shape[0])
    if not ok.any():
        return np.zeros(0, bool), 0.0
    return mask[py[ok], px[ok]] > 0, float(ok.mean())


def _fit_circle(pts: np.ndarray):
    x, y = pts[:, 0].astype(float), pts[:, 1].astype(float)
    a = np.column_stack([x, y, np.ones_like(x)])
    sol, *_ = np.linalg.lstsq(a, x * x + y * y, rcond=None)
    cx, cy = sol[0] / 2, sol[1] / 2
    r2 = sol[2] + cx * cx + cy * cy
    return cx, cy, math.sqrt(max(r2, 1e-6))


def _score(mask, cx, cy, a, b, rot):
    band, vis = _sample(mask, cx, cy, a, b, rot, MID)
    if band.size < 14:
        return 0.0, vis
    hole, _ = _sample(mask, cx, cy, a, b, rot, 0.66)
    outer, _ = _sample(mask, cx, cy, a, b, rot, 1.17)
    s = band.mean() - 0.7 * (hole.mean() if hole.size else 0) \
        - 0.7 * (outer.mean() if outer.size else 0)
    return float(s), vis


def find_rings(mask: np.ndarray, min_r: float, min_score=0.55, top=None) -> list[Ring]:
    h, w = mask.shape
    out: list[Ring] = []
    # 小核闭运算：补上被栏杆、天线切断的细缝
    m = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if top and len(contours) > top:
        contours = sorted(contours, key=len, reverse=True)[:top]
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if max(bw, bh) < 2 * min_r or len(c) < 12:
            continue
        clipped = x <= 1 or y <= 1 or x + bw >= w - 1 or y + bh >= h - 1
        cands = []
        p = c[:, 0, :]
        inside = (p[:, 0] > 2) & (p[:, 0] < w - 3) & (p[:, 1] > 2) & (p[:, 1] < h - 3)
        p = p[inside]
        if len(p) >= 12:
            # 被画面边缘裁切、或被柱子切断的弧：轮廓同时含内外缘，
            # 先整体拟合，再只留外侧点重拟合，得到外圆
            cx, cy, r = _fit_circle(p)
            for _ in range(4):
                d = np.hypot(p[:, 0] - cx, p[:, 1] - cy)
                keep = p[d > r * 0.97]
                if len(keep) < 10:
                    break
                cx, cy, r = _fit_circle(keep)
            cands.append((cx, cy, r, r, 0.0))
        if not clipped:
            hull = cv2.convexHull(c)
            (cx, cy), r = cv2.minEnclosingCircle(hull)
            cands.append((cx, cy, r, r, 0.0))
            if len(hull) >= 5:
                (ex, ey), (d1, d2), ang = cv2.fitEllipse(hull)
                if min(d1, d2) > 0.35 * max(d1, d2):
                    cands.append((ex, ey, d1 / 2, d2 / 2, math.radians(ang)))
        best = None
        for cx, cy, a, b, rot in cands:
            r = max(a, b)
            if r < min_r or r > 1.6 * h:
                continue
            s, vis = _score(mask, cx, cy, a, b, rot)
            if vis < 0.22:
                continue
            if best is None or s > best[0]:
                best = (s, cx, cy, r)
        if best and best[0] >= min_score:
            s, cx, cy, r = best
            out.append(Ring(cx / w, cy / h, r / h, s, clipped))
    return out


def _annulus(r: float) -> np.ndarray:
    n = int(math.ceil(r * 1.35)) * 2 + 1
    c = n // 2
    yy, xx = np.mgrid[:n, :n]
    d = np.hypot(xx - c, yy - c) / r
    band = np.clip((d - .74) * r, 0, 1) * np.clip((1.02 - d) * r, 0, 1)
    return cv2.GaussianBlur((band * 255).astype(np.uint8), (3, 3), 0)


_OFF = np.array([[[round(q * math.sin(t)), round(q * math.cos(t))] for t in np.arange(16) * 2 * math.pi / 16]
                 for q in range(13)], np.int64)


@njit(cache=True)
def _dot(lab, y0, y1, x0, x1, line, off):
    """方位条上最像粉点的位置：(得分, 列)；没有就是 (0, -1)。"""
    best, at = 0., -1
    c, rim = np.empty(16), np.empty(16)
    for y in range(y0, y1):
        for x in range(x0, x1):
            lo, hi, mid = 255., 0., 0.
            for i in range(16):
                c[i] = lab[y + off[3, i, 0], x + off[3, i, 1], 0]
                lo, hi, mid = min(lo, c[i]), max(hi, c[i]), mid + c[i] / 16
            if lo <= 120:
                continue
            a1 = a7 = a12 = eo = rm = 0.
            m1 = m3 = m4 = 255.
            for i in range(16):
                q = float(lab[y + off[1, i, 0], x + off[1, i, 1], 1])
                a1, m1 = a1 + q / 16, min(m1, q)
                m3 = min(m3, float(lab[y + off[3, i, 0], x + off[3, i, 1], 1]))
                m4 = min(m4, float(lab[y + off[4, i, 0], x + off[4, i, 1], 1]))
                a7 += lab[y + off[7, i, 0], x + off[7, i, 1], 1] / 16
                a12 += lab[y + off[12, i, 0], x + off[12, i, 1], 1] / 16
                eo += min(lab[y + off[7, i, 0], x + off[7, i, 1], 0], lab[y + off[11, i, 0], x + off[11, i, 1], 0]) / 16
                rim[i] = lab[y + off[8, i, 0], x + off[8, i, 1], 0]
                rm += rim[i] / 16
            s = 0.
            # 圆点：心部均匀明亮、边缘偏粉
            pink = a7 - .6 * a12 - .4 * a1
            if line and lo > 185 and hi - lo < 45 and pink > 2.5:
                s = pink + .05 * (mid - eo)
            # 实机串流里是实心粉点：整个圆面 a 通道都高，外面立刻降下来
            disc = min(m1, m4) - a12
            if disc > (11 if line else 18):
                s = max(s, disc)
            # 黄昏：天空也是粉的，靠“亮粉实心 + 一圈更暗的边”认
            if a1 > 168 and m3 > 160 and lo > 150 and hi - lo < 26:
                n = 0
                for i in range(16):
                    n += rim[i] < mid - 16
                if n / 16 > .85:
                    s = max(s, .4 * (mid - rm))
            if s > best:
                best, at = s, x
    return best, at


class Vision:
    # 模板匹配在 480x270 上做，半径 4.6~30 像素（约 0.017~0.11 画面高）
    _TPL = [(r, _annulus(r)) for r in 4.6 * 1.17 ** np.arange(12)]
    _POOL = ThreadPoolExecutor(6)
    _TOP = ThreadPoolExecutor(4)           # 上面那个池子里的活还会再用自己，分开才不会互相等死

    is_finish = finish = False

    def __init__(self, cfg: VisionConfig | None = None):
        self.cfg = cfg or VisionConfig()
        self._prev_small = None

    def match_small_rings(self, img, thr=0.50) -> tuple[list[Ring], list[Ring]]:
        """亮度上找小圆环，再按 a 通道分成 粉(当前) / 白(下一个)。"""
        im = cv2.resize(img, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        lab = cv2.cvtColor(im, cv2.COLOR_BGR2LAB)
        a, light = lab[..., 1].astype(np.float32), g.astype(np.float32)
        h, w = g.shape
        found = []

        def one(item):
            r, tpl = item
            res, got = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED), []
            for _ in range(3):
                _, v, _, (px, py) = cv2.minMaxLoc(res)
                if v < thr:
                    break
                k = int(r)
                res[max(0, py - k):py + k + 1, max(0, px - k):px + k + 1] = -1
                got.append((v, px + tpl.shape[1] // 2, py + tpl.shape[0] // 2, r))
            return got
        for got in self._POOL.map(one, self._TPL):
            found += got
        found.sort(reverse=True)
        pink, white, used = [], [], []
        for v, cx, cy, r in found:
            if any(math.hypot(cx - x, cy - y) < max(r, q) for x, y, q in used):
                continue
            if cy > .80 * h and cx > .78 * w:
                continue

            def at(ch, k):
                X = np.clip(np.rint(cx + r * k * _COS).astype(int), 0, w - 1)
                Y = np.clip(np.rint(cy + r * k * _SIN).astype(int), 0, h - 1)
                return ch[Y, X]
            band, hole, out = at(light, MID), at(light, .60), at(light, 1.22)
            # 环带要真的整圈都比两侧亮，排除树叶、窗格之类的碰巧匹配
            around = float((band > np.maximum(hole, out) + 6).mean())
            if around < 0.55 or band.mean() < 80:
                continue
            used.append((cx, cy, r))
            da = float(at(a, MID).mean() - .5 * (at(a, .60).mean() + at(a, 1.35).mean()))
            ring = Ring(cx / w, cy / h, r / h, float(v))
            if da > 2.0 and at(a, MID).mean() > 132:
                pink.append(ring)
            elif abs(at(a, MID).mean() - 128) < 4.5 and band.mean() > 130 and v > .6:
                white.append(ring)
        return pink, white

    # ---- 掩膜 ----
    def pink_mask(self, hsv):
        return cv2.inRange(hsv, self.cfg.pink_lo, self.cfg.pink_hi)

    def _graded(self, img, pink, base):
        a = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[..., 1]

        half = cv2.resize(np.where(pink > 0, a, 0).astype(np.uint8), (W // 2, H // 2), interpolation=cv2.INTER_AREA)

        def one(k):
            return [(r.score, k, r) for r in find_rings(cv2.inRange(half, k, 255), self.cfg.min_r_px * .7, .22, 7)]
        out = []
        far = lambda r: all(math.hypot((r.x - q.x) * W / H, r.y - q.y) > .6 * max(r.r, q.r) for q in out)
        cand = [(r.score + .03, 0, r) for r in base] + sum(self._POOL.map(one, (156, 163, 170, 177)), [])
        for _, k, r in sorted(cand, key=lambda c: -c[0])[:8]:
            if not far(r):
                continue
            if k:                          # 半分辨率找到的，回到全分辨率在附近精修
                m = int(1.3 * r.r * H) + 6
                x0, x1 = max(0, int(r.x * W) - m), min(W, int(r.x * W) + m)
                y0, y1 = max(0, int(r.y * H) - m), min(H, int(r.y * H) + m)
                sub = cv2.bitwise_and(pink, cv2.inRange(a, k, 255))[y0:y1, x0:x1]
                fine = find_rings(sub, self.cfg.min_r_px, .22, 3)
                if not fine:
                    continue
                q = max(fine, key=lambda f: f.score)
                h, w = sub.shape
                X, Y, R = x0 + q.x * w, y0 + q.y * h, q.r * h
                r = Ring(X / W, Y / H, R / H, q.score, X - R < 2 or Y - R < 2 or X + R > W - 3 or Y + R > H - 3)
                if not far(r):
                    continue
            out.append(r)
        return out

    # ---- 主入口 ----
    def analyze(self, frame: np.ndarray, t: float, want_next=True) -> Observation:
        ob = Observation(t)
        img = frame if frame.shape[:2] == (H, W) else \
            cv2.resize(frame, (W, H), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (96, 54),
                           interpolation=cv2.INTER_AREA).astype(np.float32)
        ob.black = float(np.percentile(small, 98)) < 14
        ob.gray = not ob.black and float(np.percentile(hsv[::4, ::4, 1], 90)) < 60
        if self._prev_small is not None:
            ob.motion = float(np.abs(small[:44] - self._prev_small[:44]).mean())
        self._prev_small = small
        if ob.black:
            return ob

        ob.hud, ob.timer_sig = self.read_hud(img, hsv)
        # 互不相关的几项同时做，结果和一项项做完全一样，只是早几毫秒
        fpv, mark = self._TOP.submit(self.is_fpv, img), self._TOP.submit(self.find_marker, img)
        comp = self._TOP.submit(self.read_compass, frame)
        grey = self._TOP.submit(lambda: self.read_grey(img, comp.result()))

        pink = self.pink_mask(hsv)
        pink[:, :][self._hud_box(pink)] = 0
        allr = find_rings(pink, self.cfg.min_r_px, .22, 25)
        if (pink > 0).mean() > .04:        # 黄昏的天空、红墙也落在粉色范围里：逐级提高门槛，把更艳的环分离出来
            allr = self._graded(img, pink, allr)
        ob.rings = [r for r in allr if r.score >= .55]
        whites: list[Ring] = []
        whole = [r for r in ob.rings if not r.clipped and r.r < 0.42]
        if not whole:
            pk, whites = self.match_small_rings(img)
            if not whole:
                ob.rings += [r for r in pk if not any(
                    math.hypot((r.x - q.x) * W / H, r.y - q.y) < .5 * q.r and r.r > .5 * q.r
                    for q in ob.rings)]
        ob.next_ring = max(whites, key=lambda r: r.score, default=None)
        ob.compass = comp.result()
        self.finish = self.is_finish
        ob.ring = self.pick(ob)
        if ob.ring is None and ob.compass is not None:      # 被柱子、屋檐挡掉一半的环：方位对得上才认
            part = [r for r in allr if r.r < .45 and abs(math.degrees(math.atan(
                (r.x - .5) * W / H / FOCAL)) - ob.compass) < 5 and .1 < r.y < .95]
            if part:
                ob.ring = max(part, key=lambda r: r.score)
                ob.ring.clipped = True                      # 当作被裁切的环，降低权重
        if ob.ring is None and ob.compass is not None and self.finish:
            ob.ring = self.find_finish(pink, ob.compass)
        ob.next_deg = grey.result()
        if want_next and ob.next_deg is not None and abs(ob.next_deg) < 48:
            r = self.find_next(img, ob.next_deg, ob.ring)
            ob.next_ring = r or (ob.next_ring if ob.next_ring and abs(
                math.degrees(math.atan((ob.next_ring.x - .5) * W / H / FOCAL)) - ob.next_deg) < 5 else None)
        ob.fpv, ob.marker = fpv.result(), mark.result()
        return ob

    # 方位条上的灰点：半径约 4.2 像素（960 宽），边缘有一圈更暗
    _k = np.hypot(*np.mgrid[-7:8, -7:8])
    _DOT = (np.clip(4.7 - _k, 0, 1) * 255).astype(np.float32), (_k < 6.1).astype(np.float32)
    del _k

    def read_grey(self, img, pink=None):
        """下一环的方位角。灰点很淡，所以要求位置、圆形、暗边都对得上。"""
        x0, y0 = W // 3, 20
        g = cv2.cvtColor(img[y0 + 2:y0 + 19, x0:W - x0], cv2.COLOR_BGR2GRAY).astype(np.float32)
        r = cv2.matchTemplate(g, self._DOT[0], cv2.TM_CCOEFF_NORMED, mask=self._DOT[1])
        r = np.nan_to_num(r, nan=-1, posinf=-1, neginf=-1)            # 圆心在第 29~31 行
        q, xs = r.max(0), np.arange(r.shape[1]) + 7 + x0
        q[np.abs(xs - W / 2) > .1495 * W + 2] = -1
        if pink is not None:
            q[np.abs(xs - (W / 2 + .1495 * W * deg_to_compass(pink))) < 8] = -1
        for _ in range(3):
            j = int(q.argmax())
            if q[j] < .64:
                return None
            cx, cy = int(xs[j]), int(r[:, j].argmax()) + 9 + y0
            p = img[cy - 2:cy + 3, cx - 2:cx + 3].reshape(-1, 3).astype(np.float32)
            a = np.arange(12) * math.pi / 6
            far = img[np.rint(cy + 8 * np.sin(a)).astype(int), np.rint(cx + 8 * np.cos(a)).astype(int)].mean(0)
            rim = img[np.rint(cy + 5.2 * np.sin(a)).astype(int), np.rint(cx + 5.2 * np.cos(a)).astype(int)].mean()
            m = p.mean(0)
            if p.mean(1).std() < 11 and p.mean() - rim > 7 and 55 < p.mean() < 185 \
                    and m[2] - m[1] < max(30, .8 * (far[2] - far[1])):      # 半透明的灰，会带上背景的颜色
                return compass_to_deg((cx - W / 2) / (.1495 * W))
            q[max(0, j - 5):j + 6] = -1
        return None

    _TPN = [(r, _annulus(r)) for r in 6.0 * 1.16 ** np.arange(13)]

    def find_next(self, img, deg, cur=None, thr=.40):
        """在灰点方位对应的窄竖条里找灰色圆环（全分辨率，远处的环只有几个像素）。"""
        cx = (.5 + math.tan(math.radians(deg)) * FOCAL * H / W) * W
        a, b = int(max(0, cx - 78)), int(min(W, cx + 78))
        if b - a < 60:
            return None
        im = img[int(.09 * H):int(.86 * H), a:b]
        y0 = int(.09 * H)
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        A = cv2.cvtColor(im, cv2.COLOR_BGR2LAB)[..., 1].astype(np.float32)
        G, best = g.astype(np.float32), None
        for r, tpl in self._TPN:
            if cur is not None and r > 1.5 * cur.r * H or tpl.shape[1] >= g.shape[1]:
                continue
            n = tpl.shape[0] // 2
            w = 16 + .3 * r                                # 方位读数约 ±2 度：只匹配这几列
            c0 = max(0, math.ceil(cx - w - a) - n)
            c1 = min(g.shape[1], math.floor(cx + w - a) + n + 1)
            if c1 - c0 < tpl.shape[1]:
                continue
            res = cv2.matchTemplate(g[:, c0:c1], tpl, cv2.TM_CCOEFF_NORMED)
            for _ in range(3):
                _, v, _, (px, py) = cv2.minMaxLoc(res)
                if v < thr or best and v < best[0]:
                    break
                k = int(r)
                res[max(0, py - k):py + k + 1, max(0, px - k):px + k + 1] = -1
                X, Y = px + c0 + n, py + n

                def at(ch, q):
                    return ch[np.clip(np.rint(Y + r * q * _SIN).astype(int), 0, g.shape[0] - 1),
                              np.clip(np.rint(X + r * q * _COS).astype(int), 0, g.shape[1] - 1)]
                if cur is not None and math.hypot(X + a - cur.x * W, Y + y0 - cur.y * H) < .6 * cur.r * H:
                    continue
                band, hole, out = at(G, MID), at(G, .60), at(G, 1.22)
                hA, oA = at(A, .60), at(A, 1.22)
                if (band > np.maximum(hole, out) + 3).mean() < .52 or abs(at(A, MID).mean() - 128) > max(6, .6 * abs(np.r_[hA, oA].mean() - 128)) \
                        or band.std() > 38:
                    continue
                best = (v, Ring((X + a) / W, (Y + y0) / H, r / H, float(v)))
        return best and best[1]

    @staticmethod
    def find_marker(img):
        h, w = img.shape[:2]
        if not cv2.inRange(img[int(.11 * h):], (146, 111, 236), (199, 164, 255)).any():
            return None                    # 圆点中心必须是这种颜色，整幅都没有就不用找
        a = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[..., 1]
        m = (a > 163).astype(np.uint8)
        m[:int(.11 * h)] = 0
        m[int(.8 * h):, int(.8 * w):] = 0
        n, _, st, c = cv2.connectedComponentsWithStats(m)
        best = None
        for i in range(1, n):
            _, _, bw, bh, ar = st[i]
            if 5 <= bw <= 11 and 5 <= bh <= 11 and abs(bw - bh) <= 2 and ar > .62 * bw * bh:
                x, y = c[i]
                b, g, r = img[int(round(y)), int(round(x))]
                if r > 235 and 110 < g < 165 and 145 < b < 200 and (best is None or ar > best[0]):
                    best = (ar, x / w, y / h)
        return best and (float(best[1]), float(best[2]))

    @staticmethod
    def _hud_box(m):
        h, w = m.shape
        return (slice(int(.80 * h), h), slice(int(.80 * w), w))

    @staticmethod
    def pick(ob: Observation) -> Ring | None:
        """同屏有两个粉环时，近处那个是刚穿过、正在消失的，要选小而完整的。"""
        rs = ob.rings
        if not rs:
            return None
        whole = [r for r in rs if not r.clipped]
        big = [r for r in rs if r.clipped]
        if whole and big:
            return max(whole, key=lambda r: r.score)
        if len(whole) > 1:
            near = max(whole, key=lambda r: r.r)
            rest = [r for r in whole if r is not near]
            if near.r > 0.42:
                return max(rest, key=lambda r: r.score)
            return near
        return max(rs, key=lambda r: r.score)

    # ---- HUD ----
    @staticmethod
    def read_hud(img, hsv):
        """找右下角“标准时间”白底标签；返回(是否存在, 计时数字区二值图)。"""
        h, w = img.shape[:2]
        y0, x0 = int(.80 * h), int(.78 * w)
        sub = hsv[y0:, x0:]
        white = cv2.inRange(sub, (0, 0, 168), (180, 40, 255))
        solid = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((5, 9), np.uint8))
        solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((7, 15), np.uint8))
        cs, _ = cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            x, y, bw, bh = cv2.boundingRect(c)
            if not (0.022 * h < bh < 0.055 * h and 1.7 < bw / bh < 6.0):
                continue
            if cv2.contourArea(c) < 0.8 * bw * bh:
                continue
            # 标签里有深色字
            lab = sub[y:y + bh, x:x + bw, 2]
            dark = float((lab < 110).mean())
            if not 0.05 < dark < 0.6:
                continue
            # 标签右侧是深底白字的标准时间
            rx0, rx1 = x + bw + 2, min(sub.shape[1], x + bw + int(3.2 * bh))
            right = sub[y:y + bh, rx0:rx1, 2]
            if right.size == 0 or not 0.06 < float((right > 165).mean()) < 0.6:
                continue
            # 计时数字在标签正上方
            ty1 = max(1, y - int(.25 * bh))
            ty0 = max(0, y - int(1.9 * bh))
            tx1 = min(sub.shape[1], x + bw + int(3.6 * bh))
            tx0 = max(0, tx1 - int(6.2 * bh))
            tm = sub[ty0:ty1, tx0:tx1, 2]
            if tm.size == 0:
                return True, None
            sig = cv2.resize((tm > 190).astype(np.uint8) * 255, (96, 24),
                             interpolation=cv2.INTER_AREA)
            return True, sig
        return False, None

    @staticmethod
    def is_fpv(img) -> bool:
        """第一人称两侧有等间距刻度尺（x≈0.331 与 0.671）。"""
        h, w = img.shape[:2]
        hits = 0
        for cx in (0.3305, 0.6715):
            best, x0 = 0.0, int(cx * w) - 14
            g = cv2.cvtColor(img[int(.15 * h):int(.75 * h), x0:x0 + 30], cv2.COLOR_BGR2GRAY).astype(np.float32)
            for dx in (-2, -1, 0, 1, 2):
                xc = 14 + dx
                col = g[:, xc - 2:xc + 3].mean(1)
                side = (g[:, xc - 12:xc - 9].mean(1) + g[:, xc + 10:xc + 13].mean(1)) / 2
                d = np.clip(col - side, -60, 60)
                d -= d.mean()
                n = len(d)
                e = np.abs(np.fft.rfft(d * np.hanning(n))) ** 2
                f = 0.0278 * h                      # 刻度间距
                k = n / f
                lo, hi = int(k * .93), int(math.ceil(k * 1.07)) + 1
                total = e[2:].sum() + 1e-6
                harm = e[int(2 * k * .95):int(2 * k * 1.05) + 2].sum()
                best = max(best, (e[lo:hi].sum() + harm) / total * min(1, d.std() / 6))
            hits += best > 0.30
        if hits == 2:
            return True
        # 背景太花时刻度尺看不清，再看准星：画面中央一小段水平亮线
        y, x0, x1 = round(HORIZON_FPV * h), int(.4865 * w), int(.5145 * w)
        g = cv2.cvtColor(img[y - 9:y + 10, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        best = max(float((g[k] - np.maximum(g[k - 4], g[k + 4]) > 10).mean()) for k in range(7, 12))
        return best > .75

    def find_finish(self, pink, deg):
        """终点环里是棋盘格，又常被柱子、行人挡住：在方位附近把粉色碎块合起来拟合外圆。"""
        cx = (.5 + math.tan(math.radians(max(-60, min(60, deg)))) * FOCAL * H / W) * W
        m = pink.copy()
        m[:int(.10 * H)] = 0
        n, lb, st, ct = cv2.connectedComponentsWithStats(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)))
        big = [i for i in range(1, n) if st[i][4] > 25 and abs(ct[i][0] - cx) < 60 + st[i][2] / 2]
        if not big:
            return None
        i0 = max(big, key=lambda i: st[i][4])
        s0 = max(st[i0][2], st[i0][3])
        keep = [i for i in big if math.hypot(*(ct[i] - ct[i0])) < 1.2 * s0 + 6]
        x = min(st[i][0] for i in keep), max(st[i][0] + st[i][2] for i in keep)
        y = min(st[i][1] for i in keep), max(st[i][1] + st[i][3] for i in keep)
        w, h = x[1] - x[0], y[1] - y[0]
        r = max(w, h) / 2
        if r < self.cfg.min_r_px or r > .45 * H or min(w, h) < .55 * max(w, h):
            return None
        yc = y[1] - r if h < w else (y[0] + y[1]) / 2      # 上缘先被屋檐挡住，以下缘为准
        X = (x[0] + x[1]) / 2 / W
        if abs(math.degrees(math.atan((X - .5) * W / H / FOCAL)) - deg) > 6:
            return None
        return Ring(X, yc / H, r / H, .4, True)

    # ---- 方位条 ----
    @staticmethod
    def _finish_icon(L, a, yc, x0, x1):
        """终点在方位条上是粉框方块，里面有深色棋盘格（1920 宽下边长约 28）。"""
        y0, x0 = yc - 18, x0 - 12
        A, B = a[y0:yc + 19, x0:x1 + 12], L[y0:yc + 19, x0:x1 + 12]
        m = cv2.morphologyEx((A > 143).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        n, _, st, _ = cv2.connectedComponentsWithStats(m)
        for i in range(1, n):
            x, y, w, h, ar = st[i]
            if 23 <= w <= 34 and 22 <= h <= 34 and ar > .7 * w * h and abs(y + h / 2 - 18) < 6:
                c = B[y + h // 4:y + h - h // 4, x + w // 4:x + w - w // 4]
                if .12 < float((c < 90).mean()) < .9:
                    return x0 + x + (w - 1) / 2
        return None

    @staticmethod
    def read_compass(frame):
        """第三人称顶部方位条。先确认水平亮线存在，再在线下方找粉边白心的圆点。

        在 1920 宽的坐标系里做（圆点半径只有约 9 像素，缩小后会丢）。
        """
        h0, w0 = frame.shape[:2]
        strip = frame[:int(.078 * h0)]
        k = 1920 / w0
        if abs(k - 1) > .01:
            strip = cv2.resize(strip, None, fx=k, fy=k,
                               interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        half, cx = 287, 960
        x0, x1 = cx - half + 6, cx + half - 6
        if strip.shape[0] < 76:
            return None
        strip = strip[:, x0 - 20:x1 + 20]      # 只算方位条附近，后面的横坐标都从这里数
        off, x0, x1 = x0 - 20, 20, x1 - x0 + 20
        v = strip[23:49, x0:x1].max(2).astype(np.int16)
        up, dn = v[5:21] - v[:16], v[5:21] - v[10:26]
        fr = (np.minimum(up, dn) > 5).mean(1)
        best_row, best_frac = 28 + int(fr.argmax()), float(fr.max())
        # 整行亮线：背景乱时占比会掉到 0.4 左右，但必须明显高于其它行
        line = best_frac > max(.36, 3 * float(np.median(fr)) + .12)
        if not line:
            best_row = 35      # 亮线被天空吃掉时用固定位置，但只信很明确的实心粉点
        lab = cv2.cvtColor(strip, cv2.COLOR_BGR2LAB)
        L, a = lab[..., 0], lab[..., 1]
        yc = best_row + 25
        sc, at = _dot(lab, yc - 3, min(yc + 4, strip.shape[0] - 11), x0 - 4, x1 + 4, line, _OFF)
        best = (sc, float(at) + off if at >= 0 else None)
        if best[1] is None or best[0] < 3.5:
            at = Vision._finish_icon(L, a, yc, x0, x1)
            best = (0.0, None if at is None else at + off)
            Vision.is_finish = best[1] is not None
            if best[1] is None:
                return None
        else:
            Vision.is_finish = False
        return compass_to_deg(float(np.clip((best[1] - cx) / half, -1, 1)))

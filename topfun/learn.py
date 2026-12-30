"""跨多次尝试的学习：每条赛道存一份 json，记录各环位置（地图）、起始朝向，
以及在哪些环失败过、该环的速度上限与穿环高度。"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from . import alt, arms, check, probe, sink, tunnel
from .control import ASPECT, FOCAL, HORIZON_FPV as CY, Tune, depth
from .disk import store


MAPS = Path(__file__).with_name("maps")
LEARNT = ("legs", "size", "close", "entry", "strange", "near", "lev", "aim", "turn", "way", "arms", "armed", "tried", "tunes", "crashes", "doubt", "extra")      # 按段记的


def split_first(j, lead):
    """录像地图漏了第一个环：补上，后面的编号整体后移。lead 是起跑时量到的 (多远, 偏机头几度, 多高)，
    示范路线在那么远的地方断开，按比例挪到环上。j 是地图的 json，返回新的一份。"""
    B, (d, side, z) = np.array(j["rings"]["0"], float), lead
    a = np.radians((j["psi0"] or 0.) + side)
    W = np.array([d * np.cos(a), d * np.sin(a), z])

    def cut(P, t):
        """路线在离起点 d 处断开：(断点, 断点的时刻, 前半截的点数)"""
        r = np.hypot(*P[:, :2].T)
        i = int(np.argmax(r >= d)) if (r >= d).any() else len(P) - 1
        i = max(1, i)
        f = float(np.clip((d - r[i - 1]) / (r[i] - r[i - 1] + 1e-9), 0, 1))
        return P[i - 1] + f * (P[i] - P[i - 1]), float(t[i - 1] + f * (t[i] - t[i - 1])), i

    def rel(P, a, b):
        f = ((P - a) @ (b - a)) / ((b - a) @ (b - a))
        return f, P - a - f[:, None] * (b - a)

    up = lambda D: {str(int(k) + 1): v for k, v in D.items() if int(k)}
    v = j["paths"]["0"]
    w = np.array(v[1], float)
    P = np.vstack([np.zeros(3), w[:, :1] * B + w[:, 1:], B])
    w, tw, i = cut(P, np.linspace(0, v[0], len(P)))
    P[:i] += np.linspace(0, 1, i)[:, None] * (W - w)
    P[i:] += np.linspace(1, 0, len(P) - i)[:, None] * (W - w)
    out = dict(j, rings={"0": W.tolist(), "1": j["rings"]["0"], **up(j["rings"])},
               count={"0": 1, "1": j["count"].get("0", 1), **up(j["count"])}, paths=up(j["paths"]))
    Z = np.zeros(3)
    for k, q, a, b, t in (("0", P[1:i], Z, W, tw), ("1", P[i:-1], W, B, v[0] - tw)):
        f, e = rel(q, a, b) if len(q) else (np.zeros(0), np.zeros((0, 3)))
        out["paths"][k] = [round(t, 2), np.column_stack([f, e]).tolist() or [[.5, 0., 0., 0.]], *v[2:3]]
    F = np.array(j.get("flight", {}).get("0", []), float)
    if len(F) > 5:
        P = np.column_stack([F[:, 1:2] * B[:2] + F[:, 2:4], np.zeros(len(F))])
        w, tw, i = cut(P, F[:, 0])
        i = min(max(i, 2), len(F) - 2)
        P[:i] += np.linspace(0, 1, i)[:, None] * ((W - w) * (1, 1, 0))
        P[i:] += np.linspace(1, 0, len(P) - i)[:, None] * ((W - w) * (1, 1, 0))
        fl, h = up(j["flight"]), np.degrees(np.arctan2(B[1], B[0]))
        for k, q, a, b, t0 in (("0", slice(0, i), Z, W, 0.), ("1", slice(i, None), W, B, F[i, 0])):
            a, b = a * (1, 1, 0), b * (1, 1, 0)
            f, e = rel(P[q], a, b)
            g = F[q, 4] + h - np.degrees(np.arctan2(*(b - a)[1::-1]))
            fl[k] = np.column_stack([F[q, 0] - t0, f, e[:, :2], (g + 180) % 360 - 180]).tolist()
        out["flight"] = fl
    return out


def closing(rows):
    """{环: 一直按着前进靠近它时，按常见大小算出的距离每秒缩短多少}"""
    R, o = np.asarray(rows, float), {}
    if len(R) < 30:
        return o
    t, s = R[:, 0], R[:, 6].astype(int)
    go, st = (R[:, 2] > .5) & (abs(R[:, 3]) < .5), t.copy()
    for i in range(1, len(t)):
        if go[i] and t[i] - t[i - 1] < .15:
            st[i] = st[i - 1]
    x, y, r = R[:, 18], R[:, 19], R[:, 20]
    ok = (t - st > .7) & np.isfinite(r) & (r > .022) & (r < .25) & (abs(x - .5) < .38) & (y > .12) & (y < .85)
    d = FOCAL / np.where(ok, r, 1.) * np.hypot(1, (x - .5) * ASPECT / FOCAL)
    for k in set(s[ok].tolist()):
        m = np.flatnonzero(ok & (s == k))
        if len(m) < 9 or t[m[-1]] - t[m[0]] < .45:
            continue
        i, j = np.triu_indices(len(m), 4)
        u = t[m][j] - t[m][i]
        if (u > .25).sum() < 6:
            continue
        b = float(np.median(((d[m][j] - d[m][i])[u > .25]) / u[u > .25]))       # 两两斜率取中位：个别认错的帧不影响
        e = d[m] - b * t[m]
        if b < -5 and np.median(abs(e - np.median(e))) < .5:
            o[k] = -b
    return o

LAST = 1.33               # 终点环是常见大小的几倍（12 场里 11 场量出来都大，中位 1.33）


PUSH = .5                      # 障碍比撞的那一刻机身中心更靠甩头那侧这么多，见 pushes

class Profile:
    """一条赛道的积累，存成 json，可以手改。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.tunes: dict[int, Tune] = {}
        self.crashes: dict[int, int] = {}
        self.best: float | None = None
        self.passed = False
        self.attempts = 0
        self.rings: dict[int, list] = {}
        self.count: dict[int, int] = {}
        self.psi0: float | None = None
        self.psi_conf = 0.0
        self.hits: list = []          # 撞停过的地方，见 Nav.contact
        self.paths: dict[int, list] = {}      # 每一段干净飞过的路线，见 Nav._leg
        self.legs: dict[int, list] = {}       # 每个环相对上一个环的偏移，最近 9 次干净飞过时量的
        self.size: dict[int, float] = {}      # 各环大小
        self.close: dict[int, list] = {}      # 每圈靠近各环时读数每秒缩短多少，见 small
        self.entry: dict[int, list] = {}      # 每圈进各段时机头和这段方向差多少弧度、这段飞了几秒：[[秒, 弧度]]
        self.strange: dict[int, list] = {}    # 和地图差很多的测量，攒够三次一致的才用，见 _sane
        self.near: dict[int, list] = {}       # 刚过上一环时直接量到的到这一环的距离
        self.free: list = []                  # 每圈沿路哪里过得去、哪里会碰，见 tunnel
        self.jobs: list = []                  # 后台还在算的圈，见 try_out
        self.refilled: dict = {}              # 重算过的旧圈 {起飞时刻: 当时缺哪些段}
        self.lev: dict[int, list] = {}        # 看着环飞的时候，画面上的高度和地图差多少
        self.aim: dict[int, list] = {}        # 刚过上一环时量到的方向和地图差几度
        self.arms: dict[int, list] = {}       # 每段试过的线和各自多花的秒数，见 arms.py
        self.armed: dict[int, int] = {}       # 这圈各段用的是第几条
        self.tried: dict[int, dict] = {}      # 老撞的段压低、抬高各试得怎样，见 probe.py
        self.trying: dict[int, int] = {}      # 这圈各段往哪边试
        self.way: dict[int, list] = {}        # 每段方向和地图差几度，见 direct
        self.bent: list = []                  # 改过方向的段：[第几圈, 段, 度数]
        self.turn: dict[int, list] = {}       # 同上，但环不在画面里，只能看方位条
        self.doubt: dict[int, int] = {}
        self.hist: list = []                  # 每圈各段用了几秒，见 lap / worse / stalled
        self.gone: list = []                  # 删掉过哪些环（按删的先后）
        self.turned: list = []                # 按方位条改过方向的段：不再退回录像原图
        self.firm: set = set()                # 方向已经核实过的段，见 align
        self.fixed = 0.                       # 上次删重复环是什么时候：更早的记录编号不一样，不能用，见 _twin
        self.votes: dict[int, list] = {}      # 每圈说某个环不存在(1)/存在(-1)，见 phantom
        self.mark = self.rest = 0             # 上一次退回、上一次先放一放，是在第几圈之后
        self.extra: dict[int, int] = {}       # 地图上像是多出来的环，见 Nav._extra
        self.laps = 0                         # 地图齐了以后又学习着飞了几次
        self.complete = False
        self.flight = {}                      # 示范每一刻在哪、朝哪：只在自带地图里有
        self.alt: dict[int, dict] = {}        # 换过路线的段：换之前的线、撞的比例、用时，见 swap
        self.lead: list | None = None         # 录像地图漏了第一个环：它在哪，见 first
        src = self.path if self.path.exists() else MAPS / self.path.name       # 没飞过就用程序自带的录像地图
        if src.exists():
            j = json.loads(src.read_text("utf8"))
            self.tunes = {int(k): Tune(**v) for k, v in j["tunes"].items()}
            self.crashes = {int(k): v for k, v in j["crashes"].items()}
            self.best, self.passed, self.attempts = j["best"], j["passed"], j["attempts"]
            self.rings = {int(k): v for k, v in j.get("rings", {}).items()}
            self.count = {int(k): v for k, v in j.get("count", {}).items()}
            self.psi0, self.complete = j.get("psi0"), j.get("complete", False)
            self.psi_conf = j.get("psi_conf", 0.0)
            self.hits = j.get("hits", [])
            self.laps = j.get("laps", 0)
            self.legs = {int(k): v for k, v in j.get("legs", {}).items()}
            self.paths = {int(k): v for k, v in j.get("paths", {}).items()}
            self.size = {int(k): v for k, v in j.get("size", {}).items()}
            self.near = {int(k): v for k, v in j.get("near", {}).items()}
            self.close = {int(k): v for k, v in j.get("close", {}).items()}
            self.entry = {int(k): v for k, v in j.get("entry", {}).items()}
            self.strange = {int(k): v for k, v in j.get("strange", {}).items()}
            self.aim = {int(k): v for k, v in j.get("aim", {}).items()}
            self.turn = {int(k): v for k, v in j.get("turn", {}).items()}
            self.way = {int(k): v for k, v in j.get("way", {}).items()}
            self.arms = {int(k): v for k, v in j.get("arms", {}).items()}
            self.armed = {int(k): v for k, v in j.get("armed", {}).items()}
            self.tried = {int(k): v for k, v in j.get("tried", {}).items()}
            self.bent = j.get("bent", [])
            self.lev = {int(k): v for k, v in j.get("lev", {}).items()}
            self.lead = j.get("lead")
            self.hist, self.mark = [{int(k): v for k, v in h.items()} for h in j.get("hist", [])], j.get("mark", 0)
            self.rest = j.get("rest", 0)
            self.gone = j.get("gone", [])
            self.votes = {int(k): v for k, v in j.get("votes", {}).items()}
            self.fixed = j.get("fixed", 0.)
            self.turned = j.get("turned", [])
            self.alt = {int(k): v for k, v in j.get("alt", {}).items()}
            self.extra = {int(k): v for k, v in j.get("extra", {}).items()}
            for v in self.paths.values():         # 始终以原始示范为准，偏移另外学
                if len(v) > 3:
                    v[1] = [list(q) for q in v[3]]
            if self.side.exists():
                self.free = [{int(k): v for k, v in d.items()} for d in json.loads(self.side.read_text("utf8"))]

        if self.complete and self.rings:          # 终点环比别的大一圈：按常见大小算会以为它更近
            k = max(self.rings)
            if k not in self.size:
                self.size[k] = LAST
                self.near[k] = [round(d * LAST, 1) for d in self.near.get(k, [])]
            m, a = np.median(self.near.get(k) or [0.]), float(np.linalg.norm(np.array(self.rings[k]) - self.rings[k - 1])) if k - 1 in self.rings else 0.
            if len(self.near.get(k, [])) >= 3 and a > 1 and m / a > 1.08 and np.std(self.near[k]) < .15 * m:
                self._rescale(k, float(m / a), force=True)      # 地图上这一段也是按常见大小量的，跟着拉长
        self.healed = self.heal() if self.path.exists() else []
        self._flight()

    def _native(self):
        """录像地图里每一段的走向 {段: 向量}：和自己飞出来的无关，可以拿来当裁判。编号对不上时返回空的。"""
        if getattr(self, "nat", None) is None or self.nat[0] != (len(self.gone), len(self.rings)):
            f, d = MAPS / self.path.name, {}
            if f.exists():
                j = json.loads(f.read_text("utf8"))
                if self.lead:
                    j = split_first(j, self.lead)
                r = [np.array(j["rings"][str(k)][:3], float) for k in range(len(j["rings"]))]
                for k in self.gone:
                    if k < len(r):
                        r.pop(k)
                if len(r) >= len(self.rings):
                    d = {k: r[k] - r[k - 1] for k in range(1, len(r))}
                    c = [self._apart(d[k], np.array(self.rings[k]) - self.rings[k - 1]) for k in d if k in self.rings and k - 1 in self.rings]
                    if len(c) > 5 and np.median(np.abs(c)) > 12:      # 整体都对不上：不是同一套编号
                        d = {}
            self.nat = (len(self.gone), len(self.rings)), d
        return self.nat[1]

    def _dim(self):
        """录像地图里方向没把握的段：示范者刚过环那半秒，方位条上的字母大半没看清，朝向是接着上次看清的猜的。
        这种段两成错 12 度以上；看清的段 680 个里只有 8 个，没有一个超过 20 度。编号跟着删环、补环挪。"""
        f = MAPS / self.path.name
        d = set(json.loads(f.read_text("utf8")).get("dim", ())) if f.exists() else set()
        if self.lead:
            d = {k + 1 for k in d}
        for k in self.gone:
            d = {i - (i > k) for i in d if i != k}
        return d

    @staticmethod
    def _apart(a, b):
        """b 比 a 转过去几度（平面上）。"""
        return float(np.degrees(np.angle(complex(*b[:2]) / (complex(*a[:2]) + 1e-9))))

    def heal(self):
        """某一段和录像原图差得很远、却没有几次干净飞过的实测撑腰：是学坏了。图错了就每圈必撞，一撞又不许再量，
        自己永远改不回来，所以退回原图，按错图学的东西也一起丢掉。"""
        if not self.complete:
            return []
        m, j, out, E = self._native(), None, [], None
        for k in sorted(m):
            if k not in self.rings or k - 1 not in self.rings or len(self.legs.get(k, [])) >= 3 or k in self.turned:
                continue
            n, now, q = m[k], np.array(self.rings[k]) - self.rings[k - 1], self.near.get(k, [])
            if np.hypot(*(now - n)[:2]) < .2 * np.hypot(*n[:2]) + 1.5:
                continue
            if q and abs(np.median(q) - np.linalg.norm(now)) < abs(np.median(q) - np.linalg.norm(n)):
                continue                              # 画面里直接量到的长短支持现在的图
            if E is None:
                E = [check.bearings(R, self.rings) for R in self._recent()]
            e = [b[k] for b in E if k in b]
            if len(e) >= 2 and abs(np.median(e)) < 6:
                continue                              # 最近几圈的方位条说现在的方向是对的
            r = self._apart(now, n)
            if len(e) >= 2 and abs(r) > 25 and abs(np.median(e)) < .5 * abs((np.median(e) - r + 180) % 360 - 180):
                continue                              # 现在的还差几度，但退回去差得更远：draper_3 第 10 段差 9 度，被退成差 120 度
            for i in self.rings:
                if i >= k:
                    self.rings[i] = (np.array(self.rings[i]) + n - now).tolist()
            for d in (self.legs, self.aim, self.turn, self.way, self.arms, self.armed, self.tried, self.entry, self.strange, self.tunes, self.paths, self.close, self.alt):
                d.pop(k, None)
            for lap in self.free:
                lap.pop(k, None)
            j = j or json.loads((MAPS / self.path.name).read_text("utf8"))
            if not self.gone and not self.lead and str(k) in j.get("paths", {}):
                self.paths[k] = j["paths"][str(k)]
            out.append(k)
        return out

    def _flight(self):
        if (MAPS / self.path.name).exists():
            j = json.loads((MAPS / self.path.name).read_text("utf8"))
            if self.lead:
                j = split_first(j, self.lead)
            f, n = {int(k): np.array(v, float) for k, v in j.get("flight", {}).items()}, len(j["rings"])
            for k in self.gone:                   # 后来删掉的环，示范也跟着挪号
                f, n = {**{i: v for i, v in f.items() if i < k}, **{i - 1: v for i, v in f.items() if i > k + 1}}, n - 1
            for i, v in self.alt.items():         # 换了路的段，示范的朝向也不能照搬：按新路自己的走向和用时来
                if v["state"] >= 0 and i in f and i in self.paths and i in self.rings and i - 1 in self.rings:
                    u, P = (np.array(self.rings[i]) - self.rings[i - 1])[:2], np.array(self.paths[i][1], float)
                    d = np.gradient(P[:, :1] * u + P[:, 1:3], axis=0)
                    e = np.unwrap(np.arctan2(d[:, 1], d[:, 0])) - math.atan2(u[1], u[0])
                    f[i] = np.column_stack([P[:, 0] * self.paths[i][0], P[:, :3], np.degrees(e - 2 * np.pi * np.round(np.median(e) / (2 * np.pi)))])
            self.flight = f if len(self.rings) <= n else {}      # 环比地图还多：不知道从哪错开的，宁可不照示范
            return j

    def odd_first(self, d, side):
        """起跑时量到的第一个环，比地图里的近得多：要么录像里漏了它，要么只是把它记远了。"""
        if self.lead or not (MAPS / self.path.name).exists() or 0 not in self.rings or len(self.paths.get(0, ())) < 3:
            return False
        far = float(np.hypot(*self.rings[0][:2]))
        return 5 < d < .65 * far and far - d > 10 and abs(side) <= 25

    def far_first(self, d, side, z):
        """起跑时量到的第一个环，比地图里的远得多：录像的开头截掉了一段。整张图往前挪，改了返回 True。"""
        if not (MAPS / self.path.name).exists() or 0 not in self.rings or 1 not in self.rings or self.lead or abs(side) > 25:
            return False
        M = {k: np.array(v, float) for k, v in self.rings.items()}
        a = np.radians((self.psi0 or 0.) + side)
        W = np.array([d * np.cos(a), d * np.sin(a), z])
        if d - np.hypot(*M[0][:2]) < max(8., .4 * d) or np.linalg.norm((W - M[1])[:2]) < .2 * d + 1:      # 后一种是多记了一个，不是截掉
            return False
        self.rings = {k: (v + W - M[0]).tolist() for k, v in M.items()}
        self.legs.pop(0, None)
        self.save()
        return True

    def first(self, d, side, z, nxt=None):
        """第一个环离起点 d、偏机头 side 度、高 z；nxt：穿过它以后下一环在哪个方位（度）。
        朝着地图里的第一个环，就是录像漏了一个：补上。朝着地图里的第二个环，就是第一个环记远了：挪过来。改了返回 True。"""
        if not self.odd_first(d, side):
            return False
        if nxt is not None and 1 in self.rings:
            a = np.radians((self.psi0 or 0.) + side)
            W, M = np.array([d * np.cos(a), d * np.sin(a), z]), {k: np.array(v, float) for k, v in self.rings.items()}
            off = lambda v: abs((np.degrees(np.arctan2(v[1], v[0])) - nxt + 180) % 360 - 180)
            if off(M[1] - M[0]) < off(M[0] - W):
                self.rings = {k: (v + W - M[0]).tolist() for k, v in M.items()}
                self.legs.pop(0, None)
                self.save()
                return True
        self.lead = [round(float(x), 1) for x in (d, side, z)]
        self.fixed = time.time() + 20
        j = self._flight()
        up = lambda D: {k + (k > 0): v for k, v in D.items() if k}             # 负数是标记（tunnel.SURE），不跟着挪
        a = np.radians((self.psi0 or 0.) + side)
        self.rings = {0: [float(d * np.cos(a)), float(d * np.sin(a)), float(z)], **{k + 1: v for k, v in self.rings.items()}}
        self.count = {0: 1, **{k + 1: v for k, v in self.count.items()}}
        self.paths = {int(k): v for k, v in j["paths"].items()}
        for n in ("tunes", "crashes", "legs", "size", "close", "entry", "strange", "near", "lev", "aim", "turn", "way", "doubt", "arms", "armed", "tried"):
            setattr(self, n, up(getattr(self, n)))
        self.free, self.jobs = [up(q) for q in self.free], []
        self.hits = [[h[0] + 1, *h[1:]] for h in self.hits if h[0]]
        if self.side.exists():
            store(self.side, json.dumps(self.free))
        self.save()
        return True

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        store(self.path, json.dumps({
            "best": self.best, "passed": self.passed, "attempts": self.attempts,
            "crashes": self.crashes, "psi0": self.psi0, "psi_conf": round(self.psi_conf, 3), "complete": self.complete, "laps": self.laps, "lead": self.lead,
            "rings": {k: [round(float(x), 2) for x in v] for k, v in sorted(self.rings.items())},
            "count": self.count, "hits": [[h[0], *(round(float(x), 2) for x in h[1:4]), int(h[4])] for h in self.hits],
            "legs": {k: [[round(x, 2) for x in q] for q in v] for k, v in sorted(self.legs.items())},
            "paths": {k: [round(v[0], 2), [[round(x, 3) for x in p] for p in v[1]], *v[2:3], *([[[round(x, 3) for x in p] for p in v[3]]] if len(v) > 3 else [])] for k, v in sorted(self.paths.items())},
            "size": self.size, "close": {k: v for k, v in sorted(self.close.items())}, "entry": {k: v for k, v in sorted(self.entry.items())}, "strange": self.strange, "extra": self.extra,
            "near": {k: v for k, v in sorted(self.near.items())}, "aim": {k: v for k, v in sorted(self.aim.items())}, "turn": {k: v for k, v in sorted(self.turn.items())}, "way": self.way, "arms": self.arms, "armed": self.armed, "tried": self.tried, "bent": self.bent,
            "lev": {k: v for k, v in sorted(self.lev.items())}, "hist": self.hist, "mark": self.mark, "rest": self.rest, "votes": self.votes, "fixed": self.fixed, "turned": self.turned, "gone": self.gone, "alt": self.alt,
            "tunes": {k: vars(v) for k, v in self.tunes.items()}}, ensure_ascii=False, indent=1))

    def learn(self, nav, finished=False):
        """把这次飞出来的地图存下来。nav 里已经和旧地图融合过，并修正了多记/漏记。"""
        m = {k: np.array(p) for k, p in nav.map.items()}
        if finished and nav.have and nav.seen:
            m[nav.i] = np.array(nav.target())
        old = {k: np.array(p) for k, p in (nav.clean or {}).items()}     # 碰到东西之后自己的位置不准：已有的环用之前的
        off = {k: np.array(self.rings[k]) - self.rings[k - 1] for k in self.rings if k - 1 in self.rings}
        cut = nav.renum if nav.renum is not None else 10 ** 9
        if self.complete and cut < 10 ** 9:       # 飞完过的地图不轻易改编号：两次都这么说才信
            self.doubt[cut] = self.doubt.get(cut, 0) + 1
            if self.doubt[cut] < 2:
                m = {k: p for k, p in m.items() if k < cut}
            else:
                self.complete, self.doubt = False, {}
        if cut < 10 ** 9 and not self.complete:
            self.fixed = time.time() + 20         # 编号变了
            self.legs = {k: v for k, v in self.legs.items() if k < cut}
            off = {k: v for k, v in off.items() if k < cut}
        if not self.complete:
            last = nav.i if finished else 10 ** 9 if not nav.blocks else min(nav.blocks) - 1
            n = max([k for k in m if k <= last], default=-1)
        else:
            n = max(self.rings)
        for k, v in nav.legs.items():
            q = self.near.get(k, [])
            if len(q) >= 3 and abs(np.linalg.norm(v) / np.median(q) - 1) > .15:
                continue                          # 和画面直接量的长短对不上：多半只是在重复地图自己的错
            if k < cut and self._sane(k, v):
                self.legs[k] = (self.legs.get(k, []) + [[float(x) for x in v]])[-9:]
                if k in self.tunes:               # 这一段干净飞过了：慢慢把速度放回去
                    self.tunes[k].scale = min(1.0, self.tunes[k].scale + .05)
        for k in nav.twice:
            self.extra[k] = self.extra.get(k, 0) + 1
        self.extra = {k: v for k, v in self.extra.items() if not self.legs.get(k)}       # 干净飞过的环一定存在
        rings, p = {}, np.zeros(3)
        for k in range(n + 1):                    # 每一段用多次飞行的中位数，再一段段接起来
            v, q = self.legs.get(k, []), next((q for q in (old, m) if k in q and (k == 0 or k - 1 in q)), None)
            if len(v) >= 3:
                d = np.median(v, 0)
            elif v:                               # 样本少：听最近一次的
                d = np.array(v[-1])
            elif k in off and self.complete:
                d = off[k]
            elif k in off and nav.conf.get(k, 0) == 0:
                d = off[k]
            elif q is not None:
                d = q[k] - (q[k - 1] if k else 0)
            elif k == 0 and 0 in self.rings:
                d = np.array(self.rings[0])
            else:
                break
            p = p + d
            rings[k] = p.tolist()
        self.count = {k: max(len(self.legs.get(k, [])), min(1, int(nav.conf.get(k, 0)) if k in old or nav.clean is None else 0),
                             self.count.get(k, 0) if self.complete else 0) for k in rings}
        self.rings = rings
        if not self.complete:
            self.tunes = {k: v for k, v in self.tunes.items() if k in nav.tunes or k < nav.i}
        for k, v in nav.paths.items():
            if k in self.rings and k < cut:
                if len(self.paths.get(k, ())) < 3:
                    self.paths[k] = v

    def _sane(self, k, v):
        """新量到的一段和地图差很多：要么地图记错，要么这圈数错了环，量的是别的段。连着三次量到同样的才信。"""
        if k - 1 not in self.rings or k not in self.rings or not (MAPS / self.path.name).exists():
            return True
        leg = lambda j: np.array(self.rings[j][:2]) - self.rings[j - 1][:2]
        v, n, m = np.array(v, float), float(np.hypot(*leg(k))), self._native().get(k)
        odd = m is not None and len(self.legs.get(k, [])) < 3 and np.hypot(*(v - m)[:2]) > .2 * np.hypot(*m[:2]) + 1.5      # 头两次量到的就离录像很远：先攒着
        if not odd and np.hypot(*(v[:2] - leg(k))) < .3 * n + 3:
            full = lambda j: np.array(self.rings[j]) - self.rings[j - 1]          # 平面上像，高度却像隔壁那段：也是数错了
            return abs(v[2] - full(k)[2]) < 2.2 or not any(
                np.linalg.norm(v - full(j)) < .1 * np.hypot(*v[:2]) + 1 for j in (k - 2, k - 1, k + 1, k + 2)
                if j in self.rings and j - 1 in self.rings)
        if any(np.hypot(*(v[:2] - leg(j))) < .1 * np.hypot(*v[:2]) + 1 for j in range(k - 4, k + 5) if j != k and j in self.rings and j - 1 in self.rings):
            return False                          # 和前后哪一段一模一样：就是数错了
        q = [x for x in self.strange.get(k, []) if np.linalg.norm(np.array(x) - v) < .12 * np.hypot(*v[:2]) + 1.5] + [v.tolist()]
        self.strange[k] = q
        if len(q) < 3:
            return False
        self.strange.pop(k)
        self.legs[k] = q[:-1]
        return True

    def _forget(self, k):
        """这一段的路线不好，忘掉；高手示范的留着，出事多半是没跟准。"""
        if len(self.paths.get(k, ())) < 3:
            self.paths.pop(k, None)

    def todo(self):
        """还有几段没有干净飞过。"""
        return sum(k not in self.paths for k in self.rings)

    def set_heading(self, psi, conf):
        """每条赛道的起始朝向固定不变：新读数和存档矛盾时，听可信度高的。
        更正时存下来的地图也要跟着转，否则会和新的坐标系对不上。"""
        if self.psi0 is not None:
            if self.psi_conf > 0 and abs((psi - self.psi0 + 180) % 360 - 180) < 4:
                self.psi_conf = max(self.psi_conf, conf)
                return
            if conf <= self.psi_conf + (.1 if self.legs else 0.):
                return
            if sum(len(v) >= 2 for v in self.legs.values()) > len(self.rings) / 3:
                return                            # 这张图已经一圈圈飞通了，起飞那一下的读数不能再把它整个转走
        if self.psi0 is not None:
            self.fixed = time.time()              # 以前的飞行记录是旧坐标系的，别再拿来核对方向
            a = np.radians(psi - self.psi0)
            c, s = np.cos(a), np.sin(a)
            self.rings = {k: [c * p[0] - s * p[1], s * p[0] + c * p[1], p[2]] for k, p in self.rings.items()}
            self.hits = [[h[0], c * h[1] - s * h[2], s * h[1] + c * h[2], *h[3:]] for h in self.hits]
            self.paths = {k: [v[0], [[f, c * x - s * y, s * x + c * y, z] for f, x, y, z in v[1]], *v[2:3],
                              *([[[f, c * x - s * y, s * x + c * y, z] for f, x, y, z in v[3]]] if len(v) > 3 else [])] for k, v in self.paths.items()}
            self.legs = {k: [[c * x - s * y, s * x + c * y, z] for x, y, z in v] for k, v in self.legs.items()}
        self.psi0, self.psi_conf = psi, conf

    def redirect(self, psi, conf):
        """自带地图的起跑方向记错了：之前按错的方向飞，学到的都不能要；从原图重来，开头几段转到 psi。返回改没改。"""
        if not (MAPS / self.path.name).exists() or self.passed or sum(len(v) >= 3 for v in self.legs.values()) > len(self.rings) / 2:
            return False                          # 照这张图已经顺利飞过大半圈，图没错，是字母认错了
        n = self.attempts
        for f in (self.path, self.side):
            if f.exists():
                os.replace(f, f.with_name(f.name + ".old"))
        self.__init__(self.path)
        self.attempts, self.psi_conf = n, 0.
        dim = self._dim()
        k = next((k for k in sorted(self.rings) if k and k not in dim), None) if dim else None
        if k is None:
            self.set_heading(psi, max(conf, .5))
        else:                                     # 看清过方位条的段是按绝对方向量的，起跑记错只连累它前面那几段
            turn = float((psi - (self.psi0 or 0.) + 180) % 360 - 180)
            for j in range(k):
                self._rotate(j, turn)
            self.psi0, self.psi_conf, self.fixed = psi, max(conf, .5), time.time()
            self.turned = sorted({*self.turned, *range(k)})      # 登记过，heal 才不会退回录像原图
        self.save()
        return True

    def _spot(self, h):
        return np.array(self.rings[h[0]]) + h[1:4]

    def _hit(self, h):
        if h[0] not in self.rings:
            return
        for q in self.hits:                       # 又撞在老地方：加重
            if q[0] in self.rings and q[4] >= 0 and np.linalg.norm((self._spot(q) - self._spot(h))[:2]) < 1.0:
                q[4] += 1
                return
        self.hits = [q for q in self.hits if q[4] < 0] + ([q for q in self.hits if q[4] >= 0] + [[*h, 0]])[-40:]

    def _expire(self, nav, lost):
        """忘掉没用的撞点：这次从它身上直接穿过去了没事，或者没碰到东西却在它旁边停住、迷路。"""
        tr = np.array([p for t, p, _ in nav.trail if t < nav.touch0 - .5] or [[1e9] * 3])
        self.hits = [h for h in self.hits if h[0] not in self.rings or h[4] < 0 or
                     np.linalg.norm(tr - self._spot(h), axis=1).min() > .7 and
                     not (lost and np.linalg.norm(nav.pos() - self._spot(h)) < 6)]

    def _retry(self, k):
        n = self.crashes[k] = self.crashes.get(k, 0) + 1
        t = self.tunes.setdefault(k, Tune())
        t.scale = max(.8, 1 - .05 * n)
        t.oy = (.0, .35, -.2, .55, .15)[n % 5]    # 环可能半截被栏杆或屋檐挡着：换个高度穿
        if n % 3 == 0:                            # 照着记下的路线还老出事：路线不好，忘掉
            self._forget(k)

    @property
    def side(self):
        return self.path.with_name(self.path.stem + ".free.json")

    def ripe(self):
        """每段都飞过几次了：可以认真冲成绩，赶不上就提前重开。"""
        return all(sum(k in d for d in self.free) >= 5 for k in list(self.rings)[:-1])

    def shifts(self):
        """这次沿路各处要在示范线上偏多少。"""
        d = {}
        for lap in self.free:
            for k, v in lap.items():
                d.setdefault(k, []).extend(v)
        if len(self.free) < 2:
            return {}
        base = tunnel.solve(self.trust(), self.rings, self.paths)
        self.mine = {k: self._swing(k, v, base.get(k)) for k, v in tunnel.own(self.free, self.rings, self.paths).items()}
        z = tunnel.centre({**base, **self.mine}, d, self.rings, self.paths)
        new = {**tunnel.proven(self.free, self.rings, self.paths, z), **{k: v for k, v in self.told().items() if k in z}}
        self.mine = {**self.mine, **new}
        self.spots = {k: v for k, v in tunnel.posts(self.free, self.pushes()).items() if k not in new}
        out = tunnel.funnel(tunnel.aside({**z, **new}, self.spots, self.rings, self.paths), self.rings, self.paths)
        told = self.told()
        for k in out:                             # 算出来的线只是候选：试过的线里有成绩更好的就用那条
            if k in told or not len(out[k]):
                continue
            A = self.arms.setdefault(k, [])
            i = self.armed[k] = arms.choose(A, self.armed.get(k), [[round(float(x), 3) for x in q] for q in out[k]])
            if not arms.same(A[i][0], out[k]):
                self.mine[k] = A[i][0]            # 避障地图也得认这条线，不然会把它往回推
                self.spots.pop(k, None)
            out[k] = A[i][0]
        for k, (s0, x) in tunnel.cheap(self.free, self.over(), self.pushes(), out, self.rings, self.paths).items():
            if k not in told:
                L = tunnel._length(tunnel.route(self.rings, self.paths[k], k))[-1]
                self.mine[k] = out[k] = tunnel.through(out[k], L, s0, x)
                self.spots.pop(k, None)
                self.armed.pop(k, None)           # 这圈飞的不是记着的那条，成绩别记到它名下
        return out

    def _swing(self, k, line, base, a=8., b=14.):
        """照自己飞过的轨迹瞄时，刚过环那几个单位不照抄：那里偏多少是上一段的惯性甩出来的，不是瞄出来的，
        照着瞄会甩得更远。"""
        L = float(tunnel._length(tunnel.route(self.rings, self.paths[k], k))[-1])
        q = np.array(base if base else [[0., 0., 0.], [1., 0., 0.]], float)
        out = []
        for f, x, h in line:
            w = min(max((f * L - a) / (b - a), 0.), 1.)
            out.append([f, round(w * x + (1 - w) * float(np.interp(f, q[:, 0], q[:, 1])), 2), h])
        return out

    def told(self):
        """看过录像后定死的线，写在地图文件的 lines 里：{段: [[沿路比例, 偏右, 偏高], ...]}。学偏了的段用它压住。"""
        f = MAPS / self.path.name
        j = json.loads(f.read_text("utf8")) if f.exists() else {}
        return {int(k): v for k, v in j.get("lines", {}).items()}

    def trust(self):
        """各圈的样本合在一起，第五列是每个样本算几成：有了震动真值的段，靠猜的少算。"""
        sure, e = {k for lap in self.free if tunnel.SURE in lap for k in lap}, {}
        push, loss = self.pushes(), self.losses()
        for lap in self.free:
            for k, v in lap.items():
                w = 1. if tunnel.SURE in lap or k not in sure else tunnel.GUESS
                cost = loss.get(lap[tunnel.SURE][0][0]) if tunnel.SURE in lap else None
                d = push.get(lap[tunnel.SURE][0][0], {}).get(k, 0.) if tunnel.SURE in lap else 0.
                s0 = min((q[0] for q in v if q[3] > 0), default=0.)
                b = cost.get(k, 1.) if cost else 1.
                e.setdefault(k, []).extend([q[0], q[1] + (d if q[3] > 0 and q[0] < s0 + 2. else 0.), q[2], b * (q[3] > 0), w] for q in v)
        return e

    def losses(self):
        """{那圈开头时刻: {段: 这次撞击算多重}}，按多花的时间算。
        轻擦一下不耽误，卡在柱子后面要好几秒：两侧都常撞时该走损失小的那侧。"""
        return {t0: {k: .5 + e / 6. for k, e in d.items()} for t0, d in self.over().items()}

    def over(self):
        """{那圈开头时刻: {段: 比平时顺利时多花几秒}}"""
        self.pushes()
        T, o = {t0: d for t0, d in self._took.values() if d}, {}
        for k in {k for d in T.values() for k in d}:
            v = [d[k] for d in T.values() if k in d]
            if len(v) >= 4:
                b = float(np.percentile(v, 15))
                for t0, d in T.items():
                    if k in d:
                        o.setdefault(t0, {})[k] = min(max(d[k] - b, 0.), 8.)
        return o

    def pushes(self):
        """每圈各段第一下撞，障碍在哪一侧：挂住哪一侧，机头就往哪一侧甩。返回 {那圈开头时刻: {段: 障碍比机身偏右多少}}。"""
        memo, took = (self.__dict__.setdefault(n, {}) for n in ("_push", "_took"))
        for f in sorted((self.path.parent.parent / "logs").glob(self.path.stem + "_*.npy"), key=os.path.getmtime)[-40:]:
            if f in memo:
                continue
            R = np.load(f)
            memo[f] = took[f] = 0., {}
            if R.ndim != 2 or len(R) < 30 or R.shape[1] < 31:
                continue
            t, g, psi, o = R[:, 0], R[:, 6].astype(int), np.degrees(np.unwrap(R[:, 9])), {}
            for i in np.flatnonzero(R[:, 30] > 0):
                if g[i] in o:
                    continue
                a, b, c, d = np.interp(t[i] + np.array([-.35, -.1, -.03, .15]), t, psi)
                x = d - c - (b - a) / .25 * .18 * .5             # 撞之前本来就在转的那部分不算
                o[int(g[i])] = PUSH * float(np.sign(x)) if abs(x) > 15 else 0.
            memo[f] = float(t[0]), o
            at = {int(k): float(t[np.argmax(g >= k)]) for k in range(int(g.max()) + 1)}
            took[f] = float(t[0]), {k: at[k + 1] - at[k] for k in at if k + 1 in at}
        return dict(memo.values())

    def danger(self, shift):
        self.collect()
        return tunnel.danger(self.trust(), self.rings, self.paths, shift, getattr(self, "mine", ()), getattr(self, "spots", {}))

    def enter(self, rows):
        """记下这一圈进每一段时机头朝哪、这一段用了多久。"""
        R = np.asarray(rows, float)
        if len(R) < 30:
            return
        g = R[:, 6].astype(int)
        c = np.flatnonzero(np.diff(g)) + 1
        for a, b in zip(c, c[1:]):
            k = int(g[a])
            if g[b] != k + 1 or g[a - 1] != k - 1 or b - a < 8 or k not in self.rings or k - 1 not in self.rings:
                continue
            u = np.array(self.rings[k]) - self.rings[k - 1]
            if np.hypot(u[0], u[1]) > 5:
                h = (R[a, 9] - math.atan2(u[1], u[0]) + math.pi) % (2 * math.pi) - math.pi
                self.entry[k] = (self.entry.get(k, []) + [[round(float(R[b, 0] - R[a, 0]), 2), round(float(h), 3)]])[-30:]

    def stances(self):
        """{段: 进这一段时机头最好偏多少弧度}：取飞得最快的三分之一的中位；快的几圈各不相同，说明朝哪都行，不管。"""
        o = {}
        for k, v in self.entry.items():
            if len(v) >= 6:
                h = np.array(sorted(v)[:max(3, len(v) // 3)])[:, 1]
                m = float(np.median(h))
                if np.median(np.abs(h - m)) < .14:
                    o[k] = m
        return o

    def small(self, rows, vmax=14.76):
        """有的环比别的小，按常见大小算会以为它更远。飞机全速就那么快：一直按着前进靠近它时，
        读数每秒缩短得比全速还多，多出来的比例就是它小了多少。只用画面上的读数，不用自己估的速度和位置，
        所以以前记错了也会自己改回来。"""
        for k, v in closing(rows).items():
            if k not in self.rings:
                continue
            self.close[k] = (self.close.get(k, []) + [round(v, 1)])[-15:]
            if len(self.close[k]) < 3:
                continue
            q, old = float(np.percentile(self.close[k], 60)), self.size.get(k, 1.)
            top = LAST if k == max(self.rings) else 1.
            new = round(max(.5, vmax / q), 3) if q > vmax * 1.075 / top else top
            if abs(new - old) < .05:
                continue
            self.size.pop(k, None)
            if new != 1:
                self.size[k] = new
            self.near[k] = [round(d * new / old, 1) for d in self.near.get(k, [])]     # 以前量的距离跟着换算；地图由 ruler 去对

    def direct(self, rows, bends=None):
        """每段的真实方向，飞一圈就能量到半度左右：上一环一直看得见、对得上，说明朝向是准的；刚过环的几帧里新环在哪就是哪。
        和地图差得多就是地图错了，马上改；等朝向被拧过再量，只会量出地图自己的错。
        bends：这一圈飞着就改过方向、照改过的飞也真穿过去了的段，不用再等下一圈。"""
        R = np.asarray(rows, float)
        if len(R) < 30:
            return
        t, s, deg = R[:, 0], R[:, 6].astype(int), np.degrees(np.unwrap(R[:, 9]))
        jump = np.r_[False, (abs(np.diff(deg)) > 7) & (abs(np.diff(deg)) > 190 * np.maximum(np.diff(t), 1e-3))]
        with np.errstate(all="ignore"):
            see = np.arctan((R[:, 18] - .5) * ASPECT / FOCAL)
            far = np.where(R[:, 20] > .012, FOCAL / R[:, 20] / np.cos(see), np.nan)
        done = {}
        for a in np.flatnonzero(np.diff(s) == 1) + 1:
            k = int(s[a])
            pre = (t > t[a] - 1.2) & (t < t[a])
            m = pre & (s == k - 1) & np.isfinite(far)
            if k in done or k not in self.rings or k - 1 not in self.rings or jump[pre].any() or m.sum() < 6 or far[m].min() > 4.5:
                continue
            e = np.arctan2(R[m, 13] - R[m, 8], R[m, 12] - R[m, 7]) - R[m, 9] - see[m]
            if np.median(np.abs((e + np.pi) % (2 * np.pi) - np.pi)) > np.radians(5):
                continue
            j = np.arange(a, len(t))
            j = j[(t[j] < t[a] + .7) & (s[j] == k)]
            w = np.flatnonzero(jump[j] | np.r_[False, np.hypot(*np.diff(R[j, 7:9], axis=0).T) > 1.5])
            j = j[:w[0]] if len(w) else j
            if len(j) < 4 or np.isfinite(far[j]).sum() < 4:
                continue
            dt, b = np.diff(t[j], prepend=t[j[0]]), R[j, 9] + see[j]
            p = np.c_[np.cumsum(dt * R[j, 10]) + far[j] * np.cos(b), np.cumsum(dt * R[j, 11]) + far[j] * np.sin(b)][np.isfinite(far[j])]
            q = np.median(p, 0)
            if np.median(np.linalg.norm(p - q, axis=1)) < .08 * np.hypot(*q) + .5:
                done[k] = q
        for k, q in sorted(done.items()):
            v = (np.array(self.rings[k]) - self.rings[k - 1])[:2]
            c = float(np.degrees(np.angle(complex(*q) / complex(*v))))
            e = self.way[k] = (self.way.get(k, []) + [round(c, 1)])[-5:]
            r = float(np.hypot(*q) / np.hypot(*v))
            if self._astray(k, c, e):
                continue
            if abs(c) > 6 and .7 < r < 1.4 and (len(e) > 1 and abs(e[-1] - e[-2]) < 5 or self._plain(e) or abs((bends or {}).get(k, 1e9) - c) < 5):      # 偶尔会量错（刚撞过、整圈朝向飘了）：两圈说法一致才改
                c = float(np.median(e[-3:])) if self._plain(e) else c if k in (bends or {}) else (e[-1] + e[-2]) / 2
                self.legs.pop(k, None)            # 以前量的都是拧过朝向之后的，不能信
                self.near.pop(k, None)
                self._rotate(k, c)
                self.way[k] = [round(x - c, 1) for x in e]
                self.hits = [h for h in self.hits if h[0] != k]
                self.bent.append([self.laps, k, round(c, 1)])
        for k, c in sorted((bends or {}).items()):
            if k not in done and k in self.rings and k - 1 in self.rings:      # 新环一直在画面外，只有方位条的读数：照它飞也穿过去了，就是对的
                now, v = self.legs.pop(k, []), (np.array(self.rings[k]) - self.rings[k - 1])[:2]
                if len(now) and abs(np.degrees(np.angle(complex(*now[-1][:2]) / complex(*v)))) < 6:
                    self.legs[k] = now            # 圈末已经按飞过的样子改好了
                    continue
                e = self.way[k] = (self.way.get(k, []) + [round(c, 1)])[-5:]
                if self._astray(k, c, e):
                    continue
                if self._plain(e):
                    c = float(np.median(e[-3:]))
                if len(e) < 2 or abs(e[-1] - e[-2]) > 8 and not self._plain(e):       # 只有一圈这么说：多半是撞过以后位置估歪了，下圈再看
                    continue
                self.near.pop(k, None)
                self._rotate(k, c)
                self.way[k] = [0.]
                self.hits = [h for h in self.hits if h[0] != k]
                self.bent.append([self.laps, k, round(c, 1)])

    def _astray(self, k, c, e):
        """要把第 k 段转 c 度，却离录像地图更远：多半是撞歪了、数错了环才量成这样。连着四圈都这么说才信；朝录像靠的照旧两圈就改。
        以前两圈就改，对的段被转歪十几个单位，要再飞二三十圈才转回来。"""
        if len(self.legs.get(k, [])) >= 5 and abs(c) < 12:       # 干净飞过好几次，差几度是量的误差
            return True
        if k in self.firm:                        # 最近几圈的方位条已经核实过，轮不到单圈的量法来改（见 align）
            return True
        n = self._native().get(k)
        if n is None or abs(c) <= 6 or self._plain(e):
            return False
        a = self._apart(n, np.array(self.rings[k]) - self.rings[k - 1])
        b = (a + c + 180) % 360 - 180
        return abs(b) > abs(a) + 2 and (len(e) < 4 or np.ptp(e[-4:]) > 6)

    def settle(self):
        """方向错的证据已经够了、只是没等到新读数的段：开飞前就改。返回改了哪几段。"""
        out = []
        for k, e in sorted(self.way.items()):
            if self._plain(e) and k > 0 and k in self.rings and k - 1 in self.rings and not self.legs.get(k):      # 干净飞过的段已经按实飞改了，旧读数是对着旧地图量的
                c = float(np.median(e[-3:]))
                self.legs.pop(k, None)
                self.near.pop(k, None)
                self._rotate(k, c)
                self.way[k] = [0.]
                self.hits = [h for h in self.hits if h[0] != k]
                self.bent.append([self.laps, k, round(c, 1)])
                out.append(k)
        if out:
            self.save()
        return out

    @staticmethod
    def _plain(e):
        """连着两圈都说偏了三十度以上、彼此只差四分之一以内：角度这么大不会是量的误差，就是录像里记错了。"""
        q = np.asarray(e[-3:], float)
        if len(q) == 3 and (q.min() > 30 or q.max() < -30):       # 大小不一、但三圈都往同一边偏这么多：也是错的，先按中位数改
            return True
        q = q[-2:]
        m = abs(float(np.median(q))) if len(q) == 2 else 0.
        return m > 30 and abs(q).min() > 25 and np.ptp(q) < .25 * m

    def ruler(self, rows):
        """地图上每段多长，用刚过上一环时看到的环有多大直接核对：对不上就是以前记错了，按量到的改。"""
        R = np.asarray(rows, float)
        if len(R) < 30:
            return
        s = R[:, 6].astype(int)
        for k in range(1, int(s.max()) + 1):
            i = np.flatnonzero(s == k)
            if k not in self.rings or k - 1 not in self.rings or len(i) < 5 or i[0] == 0 or s[i[0] - 1] != k - 1:
                continue
            q = R[i]
            q = q[(q[:, 0] - q[0, 0] < .5) & np.isfinite(q[:, 20]) & (q[:, 20] < .16)]
            close = len(q) >= 3
            if close:
                v = np.hypot(q[:, 10], q[:, 11])
                d = depth(q[:, 18], q[:, 19], q[:, 20]) * np.hypot(1, (q[:, 18] - .5) * ASPECT / FOCAL) * self.size.get(k, 1.) + np.minimum(v, 14.) * (q[:, 0] - R[i[0], 0])
                self.near[k] = (self.near.get(k, []) + [round(float(np.median(d)), 1)])[-9:]
                m, a = np.median(self.near[k]), np.linalg.norm(np.array(self.rings[k]) - self.rings[k - 1])
                n = self._native().get(k)
                r = float(np.linalg.norm(n)) / m if n is not None else 0.
                # 画面量的和录像给的说法一致，就按它们改，哪怕已经“干净飞过”很多次：那是拿地图量的，图错了它也跟着错
                sure = .85 < r < 1.18 and abs(a / m - 1) > .12
                ok = not self.legs.get(k) or n is not None and abs(m - np.linalg.norm(n)) < .6 * abs(a - np.linalg.norm(n))
                if len(self.near[k]) >= (3 if ok else 6) and abs(a / m - 1) > .08 and np.std(self.near[k]) < .15 * m:
                    self._rescale(k, float(m / a), sure, self.size.get(k, 1.) > 1.)
            # 方向也核对：从上一环飞到现在的位移 + 眼前环的方位和距离
            j = np.arange(i[0], i[-1] + 1)
            j = j[(R[j, 0] - R[i[0], 0] < .9) & (s[j] == k)]
            w = np.flatnonzero(np.hypot(*np.diff(R[j, 7:9], axis=0).T) > 1.5)
            j = j[:w[0] + 1] if len(w) else j      # 位置被改过：只用改之前的画面
            if len(j) < 6:
                continue
            t, q = R[j, 0], R[j]
            X = np.array([np.concatenate([[0], np.cumsum(np.diff(t) * (q[1:, c] + q[:-1, c]) / 2)]) for c in (10, 11)]).T
            g = np.isfinite(q[:, 20]) & (q[:, 20] < .2) & (q[:, 20] > .015)
            v = (np.array(self.rings[k]) - self.rings[k - 1])[:2]
            if g.sum() < 3:                       # 环根本不在画面里：看方位条。整段偏了一大截（录像里段内的急转没记到）才算数
                h, L = np.isfinite(q[:, 21]) & (abs(q[:, 21]) < 125) & (t - t[0] > .1), float(np.hypot(*v))
                if h.sum() < 6 or L < 25:
                    continue
                b = q[h, 9] + np.radians(q[h, 21])
                o, z = X[h], np.c_[np.cos(b), np.sin(b)]
                y = (o * z).sum(1)
                w = o + z * (-y + np.sqrt(np.maximum(0, y * y + L * L - (o * o).sum(1))))[:, None]      # 方位线上离上一环 L 远的那一点
                c = np.degrees(np.angle(np.array([complex(*x) for x in w]) / complex(*v)))
                if np.ptp(c) < 6:                 # 偶尔一两圈对不上是撞歪、数错环；连着三圈都偏同一个大角度才是图错了
                    self.turn[k] = (self.turn.get(k, []) + [round(float(np.median(c)), 1)])[-5:]
                    e = self.turn[k][-3:]
                    if len(e) == 3 and np.ptp(e) < 8 and abs(np.median(e)) > 45 and not self._astray(k, float(np.median(e)), self.turn[k]):
                        self._rotate(k, float(np.median(e)))
                continue
            if not close:
                continue
            u = (q[g, 18] - .5) * ASPECT / FOCAL
            e, b = depth(q[g, 18], q[g, 19], q[g, 20]) * np.hypot(1, u) * self.size.get(k, 1.), q[g, 9] + np.arctan(u)
            w = np.median(X[g] + np.c_[e * np.cos(b), e * np.sin(b)], 0)
            c = np.degrees(np.angle(complex(*w) / complex(*v)))
            self.aim[k] = (self.aim.get(k, []) + [round(float(c), 1)])[-9:]
            c = float(np.median(self.aim[k]))
            if len(self.aim[k]) >= (2 if abs(c) > 7 else 3) and abs(c) > 3 and np.median(np.abs(np.array(self.aim[k]) - c)) < .4 * abs(c) + 1 \
                    and not self._astray(k, c, self.aim[k]):
                self._rotate(k, c)

    def level(self, rows):
        """环的高度用画面核对：滤波器太信地图时，错的高度会一直自己证明自己，每圈都从环上面飞过去。"""
        R = np.asarray(rows, float)
        if len(R) < 30:
            return
        s, D = R[:, 6].astype(int), {}
        for k in range(int(s.max()) + 1):
            q = R[(s == k) & np.isfinite(R[:, 18])]
            d = np.hypot(q[:, 12] - q[:, 7], q[:, 13] - q[:, 8])
            g = (d > 4.5) & (d < 14) & (q[:, 20] < .2)
            if k in self.rings and g.sum() >= 4:
                D[k] = float(np.median(-(q[g, 19] - CY) / FOCAL * d[g] - (q[g, 17] - q[g, 14])))
        if len(D) < 6:
            return
        a = float(np.median(list(D.values())))
        for k, v in D.items():
            self.lev[k] = (self.lev.get(k, []) + [round(v - a, 2)])[-9:]
            m = float(np.median(self.lev[k]))
            if len(self.lev[k]) >= 3 and abs(m) > 1. and np.median(np.abs(np.array(self.lev[k]) - m)) < .5 * abs(m):
                self._raise(k, m)

    def _raise(self, k, d):
        """第 k 环其实高 d：它和后面的环一起挪（后面的高度都是相对它量的）。"""
        for v in self.legs.get(k, []):
            v[2] += d
        for j in self.rings:
            if j >= k:
                self.rings[j] = [*self.rings[j][:2], self.rings[j][2] + d]
        self.lev.pop(k, None)

    def _rotate(self, k, deg):
        """第 k 段的方向记错了：转过去，后面的环整体跟着平移。以前在这一段记的蹭碰位置都不算数了。"""
        if len(self.legs.get(k, [])) >= 3:        # 已经干净飞过几次，量得比这里准：撞歪之后算出来的角度不能信
            return
        a = np.array(self.rings[k - 1]) if k else np.zeros(3)
        v, c, n = np.array(self.rings[k]) - a, np.cos(np.radians(deg)), np.sin(np.radians(deg))
        d = np.array([v[0] * c - v[1] * n, v[0] * n + v[1] * c, v[2]]) - v
        for j in self.rings:
            if j >= k:
                self.rings[j] = (np.array(self.rings[j]) + d).tolist()
        for q in self.paths.get(k, [0, []])[1:4:2]:        # 示范线的弯也跟着转
            for u in q:
                u[1], u[2] = u[1] * c - u[2] * n, u[1] * n + u[2] * c
        self.aim.pop(k, None)
        self.entry.pop(k, None)
        self.turn.pop(k, None)
        self.way.pop(k, None)
        self.arms.pop(k, None)
        for d in (self.armed, self.alt):          # 换之前的线没跟着转，退不回去了
            d.pop(k, None)
        self.legs.pop(k, None)
        for lap in self.free:
            lap.pop(k, None)

    def _rescale(self, k, f, sure=False, force=False):
        """第 k 环其实近一些：地图上这一段按比例缩短。sure：有独立证据，以前“干净量到”的一概不算。
        force：环的大小改过，以前“干净量到”的段长都是按错的大小量的，跟着一起换算，不能拿来挡着不改。"""
        if sure:
            self.legs.pop(k, None)
            self.count[k] = min(1, self.count.get(k, 0))
            self.entry.pop(k, None)
            for lap in self.free:                 # 位置是按错的地图记的
                lap.pop(k, None)
        if len(self.legs.get(k, [])) >= 3 and not force:
            return
        if force and not sure:
            for lap in self.free:                 # 通道样本记的是沿路多远
                for q in lap.get(k, []):
                    q[0] = round(q[0] * f, 1)
        a = np.array(self.rings[k - 1]) if k else np.zeros(3)
        d = (np.array(self.rings[k]) - a) * (f - 1)
        self.legs[k] = [[x * f for x in v] for v in self.legs.get(k, [])]
        for j in self.rings:
            if j >= k:
                self.rings[j] = (np.array(self.rings[j]) + d).tolist()

    def try_out(self, rows):
        """飞完一圈：另开一个低优先级进程慢慢算（要几秒），算好了下一圈起飞前收进来。"""
        if len(rows) < 100:
            return
        self._job(rows)
        for R in self.gaps():
            self._job(R)

    def gaps(self, n=3):
        """以前飞的圈里缺了段的（当时地图还没画到那里，或者那段地图后来改过、样本清掉了）：找回飞行记录，按现在的地图重算。"""
        d, out = self.path.parent.parent / "logs", []
        want = {}
        for lap in self.free:
            if tunnel.SURE in lap:
                t, m = lap[tunnel.SURE][0][0], frozenset(set(self.rings) - set(lap))
                if m and self.refilled.get(t) != m:
                    want[t] = m
        for f in sorted(d.glob(f"{self.path.stem}_???.npy"), reverse=True)[:20] if want else ():
            try:
                R = np.load(f)
            except (OSError, ValueError):
                continue
            if R.ndim != 2 or R.shape[1] < 31 or len(R) < 100:
                continue
            t = min(want, key=lambda x: abs(x - R[0, 0]))
            if abs(t - R[0, 0]) > .01:
                continue
            m = want.pop(t)
            self.refilled[t] = m
            if m & {int(k) for k, c in zip(*np.unique(R[:, 6], return_counts=True)) if c >= 8}:      # 那圈确实飞过这一段
                out.append(R)
            if len(out) == n or not want:
                break
        return out

    def _job(self, rows):
        d = Path(tempfile.mkdtemp(prefix="topfun_"))
        np.save(d / "lap.npy", np.asarray(rows, float))
        if not self.path.exists():
            self.save()
        shutil.copy(self.path, d / "prof.json")
        env = dict(os.environ, NUMBA_NUM_THREADS="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        subprocess.Popen([sys.executable, "-m", "topfun.smooth", str(d / "lap.npy"), str(d / "prof.json"), str(d / "out.json")],
                         cwd=Path(__file__).resolve().parent.parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=0x4000 | 0x08000000 if os.name == "nt" else 0)
        self.jobs.append(d)

    def finish(self, limit=20.):
        """退出前等后台那一圈算完再收，免得白飞。"""
        end = time.time() + limit
        while self.jobs and time.time() < end:
            self.collect()
            if self.jobs:
                time.sleep(.2)

    def collect(self):
        """把后台算好的收进来。"""
        for d in list(self.jobs):
            f = d / "out.json"
            if not f.exists():
                continue
            q = {int(k): v for k, v in json.loads(f.read_text("utf8")).items()}
            self.jobs.remove(d)
            shutil.rmtree(d, ignore_errors=True)
            if q:
                old = [i for i, x in enumerate(self.free) if tunnel.SURE in q and tunnel.SURE in x and
                       abs(x[tunnel.SURE][0][0] - q[tunnel.SURE][0][0]) < .01]
                if old:                               # 旧圈重算的：只补缺的段
                    self.free[old[0]].update({k: v for k, v in q.items() if k not in self.free[old[0]]})
                else:
                    self.free = (self.free + [q])[-60:]
                self.side.parent.mkdir(parents=True, exist_ok=True)
                store(self.side, json.dumps(self.free))

    # ---- 看住自己：越学越差就退回，学不动就先换一场 ----
    def _keep(self, n):
        return self.path.parent.parent / "keep" / self.path.stem / f"{n:03d}.json"

    def lap(self, rows):
        """记下这一圈各段用时，并把学完这一圈的档案留一份。"""
        t, g = np.array([r[0] for r in rows], float), np.array([r[6] for r in rows], int)
        at = {k: float(t[np.argmax(g >= k)]) for k in range(int(g.max()) + 1)}
        self.hist = (self.hist + [{k: round(at[k + 1] - at[k], 2) for k in at if k + 1 in at}])[-400:]
        self._tally()
        self._tested(rows)
        self.save()
        f = self._keep(len(self.hist))
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.path, f)
        if self.side.exists():
            shutil.copy(self.side, f.with_suffix(".free"))
        i = self.path.with_suffix(".ilc.json")
        if i.exists():
            shutil.copy(i, f.with_suffix(".ilc"))
        for old in sorted(f.parent.glob("*.*"))[:-180]:
            old.unlink()

    def probe(self, skip):
        """这圈哪几段主动压低（抬高）试一下。试的圈成绩不记到那条线名下。"""
        wet = {h[0] for h in self.hits if h[4] < 0}      # 入过水的段不试，压低了会掉下去
        self.trying, spots = probe.plan(self.tried, self.free, self.rings, self.paths, {*skip, *wet}, len(self.hist))
        return spots

    def _tested(self, rows):
        now, self.trying = self.trying, {}
        if now and len(rows[0]) > 30:
            H = [{int(k): v for k, v in h.items()} for h in self.hist[-60:]]
            late = {k: v - float(np.percentile([h[k] for h in H if k in h], 15)) for k, v in H[-1].items()}
            probe.note(self.tried, now, late, {int(r[6]) for r in rows if r[30] > 0})

    def _tally(self):
        """把这圈各段多花的时间记到用的那条线名下。上一段出了大事的不算：是被带歪的。"""
        H = [{int(k): v for k, v in h.items()} for h in self.hist[-60:]]
        late = {}
        for k, v in H[-1].items():
            late[k] = v - float(np.percentile([h[k] for h in H if k in h], 15))
            A, i = self.arms.get(k, []), self.armed.get(k)
            if i is not None and i < len(A) and late.get(k - 1, 0.) < 2.5 and not self.trying.get(k):
                A[i][1] = (A[i][1] + [round(min(max(late[k], 0.), arms.WORST), 1)])[-8:]

    def expect(self):
        """照最近几圈每段的一般用时，整圈大概要多少秒；没飞过的段按示范多算四分之一。"""
        T = 0.
        for k in self.rings:
            q = [h.get(k, h.get(str(k))) for h in self.hist[-6:]]
            q = [x for x in q if x is not None]
            d = self.paths.get(k)
            T += float(np.median(q)) if q else 1.25 * d[0] if d else 2.5
        return T

    def pace(self, par, n=12, over=11., lead=1.2, slack=.5):
        """练够了以后：{段: 飞完这一段时，计时器超过多少就该重开}。没练够返回 None。
        从终点往回倒推：接着飞的达标机会，减去“同样时间拿来重来能得到的机会”，不到零就重开。
        所以越靠后越宽：只剩二十秒时，很小的机会也值得飞完。用时取每段最近 30 次的真实记录。
        over 是重开到起飞的秒数；画面计时器比记录的第一段早走 lead 秒；slack 是读数抖动的余量。"""
        K = sorted(self.rings)
        if len(self.hist) < n or not K:
            return None
        H, d, dt = [{int(k): v for k, v in h.items()} for h in self.hist], self.paths.get(K[-1]), []
        for k in K:
            v = [h[k] for h in H if k in h][-30:]         # 每段各取最近 30 次：老在前面重开的话，后面几段没几个样本
            if k == K[-1]:                        # 最后一段到终点线，记录里没有
                v = [d[0] if d else 2.]
            elif len(v) < 5:
                return None
            dt.append(np.array(v, float) + (lead if k == K[0] else 0.))
        g = np.arange(0., par + .1, .1)

        def solve(R):
            V, out = (g < par).astype(float), {}
            for k, v in zip(K[::-1], dt[::-1]):
                on = np.flatnonzero(V > 0)
                out[k] = min(float(g[on[-1]]) + slack, par) if len(on) else 1e9
                W = np.interp(g[:, None] + v[None], g, V, right=0.) - R * v[None]
                V = np.maximum(W.mean(1), 0.)
            return V[0], out

        lo, hi = 0., .1
        for _ in range(14):                       # 重来的行情 R（每秒的达标机会）：正好让“从头飞一圈”不赚不亏
            R = (lo + hi) / 2
            lo, hi = (R, hi) if solve(R)[0] > R * over else (lo, R)
        return solve(lo)[1]

    def phantom(self, rows):
        """地图里有没有不存在的环：三圈都这么说、没有一圈反对，就删掉。返回删了哪一个，没有返回 None。"""
        k = self._twin(rows)
        if k is not None:
            return k
        for k, (s, v) in check.votes(rows, self.rings).items():
            self.votes[k] = self.votes.get(k, []) + [[s, *([round(float(x), 2) for x in v] if v is not None else [])]]
        for k, q in sorted(self.votes.items()):
            v = [x[1:] for x in q if x[0] > 0 and len(x) == 3]
            if sum(x[0] > 0 for x in q) >= 3 and not any(x[0] < 0 for x in q) and len(v) >= 2 and 0 < k < max(self.rings):
                self.drop(k, np.median(v, 0))
                return k
        self.save()
        return None

    def _recent(self, rows=(), n=12):
        """最近 n 圈的原始记录，新的在后；rows 是刚飞完、可能还没存盘的这一圈。编号变过的以前那些不算。"""
        laps = []
        for f in sorted((self.path.parent.parent / "logs").glob(self.path.stem + "_*.npy"), key=os.path.getmtime)[-n:]:
            if os.path.getmtime(f) > self.fixed:
                R = np.load(f)
                if len(R) and not (len(rows) and abs(R[0][0] - rows[0][0]) < 1e-3):
                    laps.append(R)
        return laps + ([np.asarray(rows, float)] if len(rows) else [])

    def align(self, rows=()):
        """用最近十几圈的方位条核对每段的方向（见 check.bearings），错了就转过来，哪怕已经“干净飞过”很多次：
        那是拿地图量的，图错了它也跟着错。返回 [(段, 度)]。
        录像里方向本来就没把握的段（_dim）一圈就改：22 条飞熟的赛道重放，头一圈后偏 12 度以上的段 45 → 30；有把握的段一圈的读数一多半是误量，照旧等两三圈。
        两圈一致偏 12 度以上，5168 次里 4 次。"""
        E, out, self.firm, dim, sure = {}, [], set(), self._dim() - set(self.turned), set()
        for R in self._recent(rows):
            last, b = R[:, 6].max(), check.bearings(R, self.rings)
            b = {k: d for k, d in b.items() if k not in check.slid(b, self.rings)}
            for k, d in b.items():
                E.setdefault(k, []).append(d)
                if k in dim and k < last - 2:     # 一圈就信的：后面还好好过了几环，附近有把握的段也对得上（没数错环）
                    q = [abs(b[j]) for j in sorted(b, key=lambda j: abs(j - k)) if j not in dim][:3]
                    if len(q) > 1 and np.median(q) < 8:
                        sure.add(k)
        for k, v in sorted(E.items()):
            q = np.array(v[-6:])
            m = float(np.median(q))
            near = np.abs(q - m) < max(4., .25 * abs(m))      # 偶尔一个离谱的读数不算数，但要绝大多数说法一致
            same = near.sum() >= max(1 if k in sure else 2, .7 * len(q))
            q = q[near]
            if len(q) >= 3 and same:
                self.firm.add(k)
            if same and 90 > abs(m) > (8. if len(q) >= 3 or k in sure else 12. if len(q) == 2 else 999.):
                self.legs.pop(k, None)
                self._rotate(k, m)
                self.way[k] = [0.]
                self.hits = [h for h in self.hits if h[0] != k]
                self.bent.append([self.laps, k, round(m, 1)])
                self.turned = sorted({*self.turned, k})
                out.append((k, round(m)))
        if out:
            self.save()
        return out

    def _twin(self, rows=()):
        """录像里一个环记成了两个（第 k、k+1）。手柄是真值：最近十来圈里至少两圈只震一次，还比震了两次的圈多得多
        （多记的环会让后面整个错开一号，那种圈里它也会像真的一样震两次，所以不能一票否决），
        而且画面里直接量到的距离也更像“上一环直接到第 k+1 环”，就删掉第 k 环，学过的都留着，顺移一号。"""
        k = check.ghost(self._recent(rows, 40), self.rings)  # 只看手柄震动和方位条，不看程序数的环号：两圈就能认出来。
        if k is not None:
            self.drop(k, (np.array(self.rings[k + 1], float) - self.rings[k - 1])[:2], keep=True)
            return k
        n = {}
        for R in self._recent(rows):
            for k, s in check.twins(R, {k: v[0] for k, v in self.paths.items() if v}).items():
                n.setdefault(k, []).append(s)
        for k, v in sorted(n.items()):
            q, yes = self.near.get(k, []), v.count(1)
            if yes < 2 or yes < 3 * v.count(-1) or not 0 < k < max(self.rings) - 1 or len(q) < 3:
                continue
            a, b, c = (np.array(self.rings[i], float) for i in (k - 1, k, k + 1))
            m = float(np.median(q))
            if abs(m - np.linalg.norm(c - a)) < min(.25 * m, .5 * abs(m - np.linalg.norm(b - a))):
                self.drop(k, (c - a)[:2], keep=True)
                return k
        return None

    def drop(self, k, d, keep=False):
        """删掉第 k 环，后面的编号减一；d：从第 k-1 环到真正的下一环。后面那些段学到的都错了位，不要了。
        keep：飞的时候编号一直是对的，后面学到的都留着，跟着挪一号，只丢掉合起来的这一段。"""
        self.finish()
        full = {n: dict(getattr(self, n)) for n in LEARNT}
        laps, hist, hits, bent = self.free, self.hist, self.hits, self.bent
        R = {i: np.array(v, float) for i, v in self.rings.items()}
        off = R[k - 1] + [*d, R[k + 1][2] - R[k - 1][2]] - R[k + 1]
        self.rings = {**{i: v.tolist() for i, v in R.items() if i < k}, **{i - 1: (v + off).tolist() for i, v in R.items() if i > k}}

        def shift(m):
            return {**{i: v for i, v in m.items() if i < k}, **{i - 1: v for i, v in m.items() if i > k}}
        self.count, self.paths = shift(self.count), shift(self.paths)
        self.turned = [i - (i > k) for i in self.turned if i != k]
        self.gone = [*self.gone, k]
        self._flight()
        if k in self.paths:                       # 合起来的这一段没有示范，先按直线飞
            z = [[f, 0., 0., 0.] for f in (.2, .4, .6, .8)]
            self.paths[k] = [round(float(np.hypot(*d)) / 12.5 + .3, 2), z, "demo", [list(q) for q in z]]
        for n in LEARNT:
            setattr(self, n, {i: v for i, v in getattr(self, n).items() if i < k})
        self.hits = [h for h in self.hits if h[0] < k]
        self.bent = [b for b in self.bent if b[1] < k]
        self.free = [q for q in ({i: v for i, v in m.items() if i < k} for m in self.free) if q]

        def move(m):                              # 合起来的一段（k、k+1 → k）不要，后面的减一；负数是标记，不动
            return {i - (i > k): v for i, v in m.items() if i not in (k, k + 1)}
        if keep:
            for n in LEARNT:
                setattr(self, n, move(full[n]))
            self.free = [move(m) for m in laps]
            self.hits = [[h[0] - (h[0] > k), *h[1:]] for h in hits if h[0] not in (k, k + 1)]
            self.bent = [[b[0], b[1] - (b[1] > k), *b[2:]] for b in bent if b[1] not in (k, k + 1)]
        i = self.path.with_suffix(".ilc.json")     # 逐圈修正也按编号记
        if i.exists():
            c = json.loads(i.read_text("utf8"))
            c = {n: {str(a): v for a, v in (move if keep else lambda m: {a: v for a, v in m.items() if a < k})({int(a): v for a, v in m.items()}).items()}
                 for n, m in c.items()}
            store(i, json.dumps(c))
        if self.side.exists():
            store(self.side, json.dumps(self.free))
        self.alt = {}
        self.hist, self.votes, self.mark, self.rest = [], {}, 0, 0      # 编号变了，以前的各段用时对不上了
        self.fixed = time.time() + 20         # 刚飞完的这一圈可能还没存盘
        if keep:                                  # 合起来的一段，用时也合起来
            for h in hist:
                h = {int(i): v for i, v in h.items()}
                q = {i - (i > k): v for i, v in h.items() if i not in (k, k + 1)}
                if k in h and k + 1 in h:
                    q[k] = round(h[k] + h[k + 1], 2)
                self.hist.append(q)
        self.save()

    def _slips(self):
        """每圈 {段: 有没有明显多花时间}；各段正常用时取历来的 20% 分位。"""
        a = {}
        for h in self.hist:
            for k, s in h.items():
                a.setdefault(k, []).append(s)
        b = {k: float(np.quantile(v, .2)) for k, v in a.items() if len(v) >= 3}
        end = max(self.rings, default=0) - 1
        # 提前重开的圈总是停在刚出事的地方：最后两段不算，不然重开得越勤看着越差
        H = [h if not h or max(h) >= end else {k: s for k, s in h.items() if k < max(h) - 1} for h in self.hist]
        return [{k: s > b[k] + .8 for k, s in h.items() if k in b} for h in H]

    def _errs(self):
        """每圈 (明显多花时间的段数, 段数)。"""
        return np.array([(sum(h.values()), len(h)) for h in self._slips()], float).reshape(-1, 2)

    def worse(self, w=5, z0=3.2):
        """最近几圈明显比以前最好的那几圈差（不是手气）：返回那时是第几圈，否则 None。"""
        e, n = self._slips(), len(self.hist)
        if n - self.mark < 2 * w:
            return None
        full = [(sum(h.values()), i) for i, h in enumerate(self.hist) if len(h) >= .95 * (len(self.rings) - 1)]
        if len(full) > 1 and min(full)[1] >= n - w:       # 最快的一圈就在最近几圈里：没有变差
            return None

        def rate(i, j, only):
            v = [x for h in e[i:j] for k, x in h.items() if k in only]
            return float(sum(v)), float(len(v))
        legs = lambda i, j: {k for h in e[i:j] for k in h}
        q, now = [], legs(n - w, n)
        for j in range(self.mark + w, n - w + 1):         # 只比两边都飞过的段：半路重开的圈只有前半程，前半程容易，直接比会显得更好
            K = now & legs(j - w, j)
            b, c = rate(j - w, j, K), rate(n - w, n, K)
            if b[1] >= 25 and c[1] >= 20:
                q.append((*b, j, c))
        if not q:
            return None
        b = max(q, key=lambda x: x[3][0] / x[3][1] - x[0] / x[1])
        cur = b[3]
        p1, p0, p = cur[0] / cur[1], b[0] / b[1], (cur[0] + b[0]) / (cur[1] + b[1])
        z = (p1 - p0) / max((p * (1 - p) * (1 / cur[1] + 1 / b[1])) ** .5, 1e-6)
        # 会飞的赛道出错本来就少，不等到四分之一的段都出错：比最好时多六成就算（12 场历史里只触发过 4 次）
        return b[2] if z > z0 and p1 > .25 or z > 2. and p1 > 1.6 * p0 else None

    def stalled(self, w=6):
        """飞了二十来圈，出错还很多，也不见少：多半是地图有错，再飞也没用。"""
        e = self._errs()
        if len(e) - max(self.mark, self.rest) < 20:
            return False
        a, b = e[-w:].sum(0), e[-2 * w:-w].sum(0)
        return bool(min(a[1], b[1]) > 20 and a[0] / a[1] > .25 and a[0] / a[1] > .8 * b[0] / b[1])

    def back(self, n):
        """换回学完第 n 圈时的档案；成绩、圈数和历史照旧。成了返回新的档案，那份找不到就返回 None。"""
        f = self._keep(n)
        self.finish()
        if not f.exists():
            self.mark = len(self.hist)
            self.save()
            return None
        j = json.loads(f.read_text("utf8"))
        j.update(best=self.best, passed=self.passed, attempts=self.attempts, hist=self.hist, mark=len(self.hist), rest=self.rest)
        # 撞过哪里、哪条线飞出过什么成绩是事实，图没变的段都留着，不跟着退（以前一退就把后来的全扔了，又去走老路）
        old, turn = {int(k): np.array(v, float) for k, v in j["rings"].items()}, abs(((j["psi0"] or 0.) - (self.psi0 or 0.) + 180) % 360 - 180)
        kept = set() if j.get("gone", []) != self.gone or j.get("lead") != self.lead or turn > .5 else {
            k for k in old if k in self.rings and (not k or k - 1 in old and k - 1 in self.rings) and
            np.linalg.norm(old[k] - (old[k - 1] if k else 0) - (np.array(self.rings[k]) - (self.rings[k - 1] if k else 0))) < 1.}
        for n in ("arms", "armed", "tried"):
            j[n] = {**{k: v for k, v in j.get(n, {}).items() if int(k) not in kept}, **{str(k): v for k, v in getattr(self, n).items() if k in kept}}
        dips = [h for h in self.hits if h[4] < 0 and h[0] in kept]
        if dips:                                  # 哪里入过水也是事实
            j["hits"] = [h for h in j.get("hits", []) if h[4] >= 0] + dips
        store(self.path, json.dumps(j, ensure_ascii=False, indent=1))
        i, good = self.path.with_suffix(".ilc.json"), {}                # 逐圈修正也换回那时的；后来锁住的干净线留着
        if i.exists():
            good = json.loads(i.read_text("utf8")).get("good", {})
        i.unlink(missing_ok=True)
        c = {"c": {}, "n": {}, "key": {}}
        if f.with_suffix(".ilc").exists():
            c = json.loads(f.with_suffix(".ilc").read_text("utf8"))
        if good or c["c"]:
            c["good"] = {**c.get("good", {}), **good}
            store(i, json.dumps(c))
        s = f.with_suffix(".free")
        if len(kept) > len(old) / 2:
            q = [{k: v for k, v in lap.items() if k in kept or k < 0} for lap in self.free]
            store(self.side, json.dumps([lap for lap in q if any(k >= 0 for k in lap)]))
        elif s.exists():
            shutil.copy(s, self.side)
        elif self.side.exists():
            self.side.unlink()
        return Profile(self.path)

    def swap(self, rows=()):
        """照示范线飞几乎圈圈撞、却有几圈没撞的都走了同一条别的路：换上去试几圈，没明显变好就换回来，见 alt。
        返回 [(段, 1 换上 / 2 留下 / -1 换回)]。"""
        laps, out = self._recent(rows, 60), []
        if not self.complete or not laps:
            return out
        R0, now, told = {k: np.array(v, float) for k, v in self.rings.items()}, float(laps[-1][0][0]), self.told()

        def put(k, t, pts):
            old = self.paths[k]
            self.paths[k] = [t, pts, *old[2:3], *([[list(q) for q in pts]] if len(old) > 3 else [])]
            for d in (self.arms, self.armed, self.tried, self.entry):
                d.pop(k, None)
            for lap in self.free:                 # 通道样本是相对旧线记的，后台会按新线重算
                lap.pop(k, None)
        for k, a in list(self.alt.items()):
            if a["state"] or k not in self.paths:
                continue
            i = next((i for i, R in enumerate(laps) if abs(R[0][0] - a["t0"]) < 1e-3), -1)
            v = alt.verdict(a["base"], a["was"], [alt.cut(R, k, R0, self.paths[k]) for R in laps[i + 1:]], a.get("mean"))
            if v:
                a["state"], a["end"] = v, now
                out.append((k, 2 if v > 0 else -1))
            if v < 0:
                put(k, *a["old"])
        if not any(a["state"] == 0 for a in self.alt.values()):          # 一次只试一段，好坏才分得清
            for k in sorted(self.paths):
                was = self.alt.get(k)
                if was and (was["state"] > 0 or was.get("kind", 0) > 0) or k in told or k not in R0 or k - 1 not in R0:
                    continue
                q = [R for R in laps if len(R) and R.shape[1] > 30 and R[:, 6].max() > k and (R[:, 6] == k).sum() >= 10]
                if len(q) < alt.MANY or np.mean([(R[R[:, 6] == k, 30] > 0).any() for R in q[-alt.LAST:]]) < alt.RATE:
                    continue
                v = [x for x in (alt.cut(R, k, R0, self.paths[k]) for R in q) if x]
                new = alt.pick(v)
                if new and was:                   # 整条换过、没成：第二次只换常撞那一截的高度
                    new = alt.height(v, new, self.paths[k], R0, k)
                if new:
                    old = self.paths[k]
                    if was:                       # 上次试飞的圈不算“换之前”：慢的混进来，这次就容易假过关
                        T = [float(R[0][0]) for R in q]
                        i = next((i for i, x in enumerate(T) if abs(x - was["t0"]) < 1e-3), None)
                        j = next((j for j, x in enumerate(T) if abs(x - was.get("end", -1.)) < 1e-3), None if i is None else min(i + alt.TRY, len(T) - 1))
                        v = [x for n, x in enumerate(alt.cut(R, k, R0, old) for R in q) if x and not (i is not None and i < n <= j)]
                    self.alt[k] = {"old": [old[0], [list(p) for p in (old[3] if len(old) > 3 else old[1])]], "t0": now, "state": 0, "kind": int(bool(was)),
                                   "mean": round(float(np.mean([x["t"] for x in v[-alt.LAST:]])), 2),
                                   "base": round(float(np.mean([x["hit"] for x in v[-alt.MANY:]])), 2), "was": round(float(np.median([x["t"] for x in v if x["hit"]])), 2)}
                    put(k, *new)
                    out.append((k, 1))
                    break
        if out:
            self._flight()
            self.save()
            store(self.side, json.dumps(self.free))
        return out

    def after(self, result: str, nav, time: float | None, par: float | None, finished=False):
        index = nav.i
        self.attempts += 1
        bad = dict(nav.blocks)
        self.laps += self.complete and index > len(self.rings) // 2
        if self.complete:                     # 哪一段比应有的时间多花了 2 秒以上：多半蹭到东西了
            for (t0, i, _), (t1, j, _) in zip(nav.pass_log, nav.pass_log[1:]):
                if j == i + 1 and i in nav.map and j in nav.map:
                    d = float(np.linalg.norm(np.array(nav.map[j]) - nav.map[i]))
                    if t1 - t0 > d / 7.5 + 2.0:
                        bad.setdefault(j, 1)
        self.learn(nav, finished)
        fresh = nav.touches and abs(nav.touch_t - nav.stop_t) < 1.5
        grave = getattr(nav, "grave", None)
        if grave and grave[1] and grave[0][0] in self.rings:
                # 沉到水里的不是撞点：记下来，下一圈这里飞高一点
            if nav.touches and nav.touch_t > nav.stop_t - .1:
                nav.touches.pop()                 # 沉在水里不动，也会被当成碰到东西
            self.hits = sink.note(self.hits, grave[0], self._spot)
        elif result == "crash" and not fresh:     # 真坠毁一定碰到了东西；“卡住”要有接触的证据才算
            nav.touches += [h for h in [nav.crash_spot(nav.stop_t)] if h is not None]
        self._expire(nav, result == "stuck" and not fresh)
        for h in nav.touches:
            self._hit(h)
        if finished:
            self.complete = True
        for k, v in nav.lift.items():         # 这个环换到这个高度才穿过去：记住
            if k < index:
                self.tunes.setdefault(k, Tune()).oy = v - .1
                self._forget(k)
        for k in bad:                         # 被挡过、或明显拖了时间的航段：下次慢一点
            if k < index:
                self._retry(k)
        if result in ("crash", "stuck"):
            # 刚过环就停住：多半是那个弯切进去撞的，两个环都要改
            if nav.pass_log and nav.stop_t - nav.pass_log[-1][0] < 1.8 and index > 0:
                self._retry(index - 1)
            self._retry(index)
        elif result == "slow" and finished:  # 飞完但超时：把收过的油门放回去
            for t in self.tunes.values():
                t.scale = min(1.0, t.scale + .08)
        if time is not None and (finished or result == "pass"):      # 超时截止的不算成绩
            self.best = time if self.best is None else min(self.best, time)
        if result == "pass":
            self.passed = True
        self.save()

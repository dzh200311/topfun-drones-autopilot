"""逐圈修正（迭代学习控制）：参考线不动，每圈量“实际飞在线的哪边、高了还是低了”，下一圈把瞄准的线往反方向挪一点。

真机数据：跟线误差里约一半是每圈都一样的（downtown_2 左右 49%、高低 52%），这一半可以提前补掉；另一半是随机的，补不掉。
和 tunnel 的分工：tunnel 选“该走哪条线”，这里只管“要瞄哪里才真的飞在那条线上”。

用法（见 REPORT.md）：
    起飞前  nav.shift、nav.risk 都设好之后：  ilc = Ilc(prof.path); ilc.apply(nav)
    落地后  prof.after(...) 之前：            ilc.learn(rows)
"""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np
from . import sink, tunnel, vert
from .disk import store

N = 20                                   # 每段沿路分几格
S = np.linspace(.025, .975, N)
GAIN = .4                                # 每圈补掉误差的几成：随机的那一半不能追
LIMR, LIMH = .5, .5                      # 左右、高低最多补多少
ENDR, ENDH = .4, .8                      # 到环那一刻只许补上限的几成。高低原来也是 .4：200 段里 72 段顶满，其中 86% 还差着（平均 .20），没顶满的只差 .09
SLOW = 5.5                               # 比这慢就是出事了，从出事前 LEAD 秒起都不学
LEAD = .8
HURT = .3                                # 震动说这段每圈有三成以上会撞：剩下没撞的圈偏向一边（贴着障碍的那边全被剔掉了），照它们补会一圈圈补到障碍上去
SHY = .75                                # 常撞的段：每圈只补平时的这么多。撞的圈也算（取第一次撞之前那截），不会只剩下偏向一边的圈
BEFORE = .12                             # 震动说撞了：从撞之前这么久起不算
LOCK = 6                                 # 一段连着这么多圈没撞：把当时瞄的线整条锁住，计划线、修正都不再动它
LOW = 3                                  # 一段里“线在升、飞机低着头撞上”有这么多圈、又占四分之一以上：这段提前爬
WAVE = 4.5                               # 沿路按这么宽抹平


def _smooth(x, L):
    """只留变化慢的部分。飞机从推杆到见效要两三百毫秒，波长短于二十来个单位的修正补上去时已经反相，
    会一圈圈越补越大，飞成来回画龙。L：这一段多长。"""
    d = (S[:, None] - S[None]) * max(L, 1.) / WAVE
    K = np.exp(-.5 * d * d)
    return K @ x / K.sum(1)


def _hurt(free):
    """老撞的段：有震动真值的最近十圈里，至少飞过三次、撞的占 HURT 以上。"""
    n, b = {}, {}
    for lap in [q for q in free if tunnel.SURE in q][-10:]:
        for k, v in lap.items():
            if k != tunnel.SURE and len(v):
                n[k] = n.get(k, 0) + 1
                b[k] = b.get(k, 0) + any(q[3] > 0 for q in v)
    return {k for k in n if n[k] >= 3 and b[k] >= HURT * n[k]}


def _streak(free):
    """{段: 到最近一圈为止，连着几圈没撞}，只看有震动真值的圈。"""
    o, done = {}, set()
    for lap in [q for q in free if tunnel.SURE in q][::-1]:
        for k, v in lap.items():
            if k != tunnel.SURE and len(v) and k not in done:
                if any(q[3] > 0 for q in v):
                    done.add(k)
                else:
                    o[k] = o.get(k, 0) + 1
    return o


def low_hits(R):
    """{段: 0 没撞 / 1 撞了 / 2 低着头撞的}：每段只看第一次撞，撞过以后高度就乱了。"""
    R = np.asarray(R, float)
    if R.ndim != 2 or len(R) < 40 or R.shape[1] < 32:
        return {}
    q, h = R[:, 6].astype(int), R[:, 30] > 0
    on = h & ~np.r_[False, h[:-1]]
    out = {}
    for k in np.unique(q[q > 0]):
        j = np.flatnonzero(on & (q == k))
        out[int(k)] = int(len(j) > 0)
        if not len(j):
            continue
        j = j[0]
        a, b = max(0, j - 25), max(0, j - 45)
        d, line = R[a:max(a, j - 3), 14] - R[a:max(a, j - 3), 26], R[b:j + 1, 26]
        if len(d) > 8 and q[a] == k and np.isfinite(d).any() and np.isfinite(line[[0, -1]]).all() and \
                np.nanmin(d) < -1 and np.nanmax(line) - np.nanmin(line) > 1.5 and line[-1] > line[0]:
            out[int(k)] = 2
    return out


class Ilc:
    def __init__(self, path, out=None, free=()):
        """free：各圈的撞击记录（Profile.free），用来认出老撞的段。"""
        self.hurt, self.streak = _hurt(free), _streak(free)
        self.good, self.aim = {}, {}                          # {段: [线[2][N], 锁住以后飞了几圈, 撞了几圈]}、这一圈瞄的线
        self.file = Path(out) if out else Path(path).with_suffix(".ilc.json")
        self.c, self.n, self.key = {}, {}, {}
        self.rise = None                                      # {段: [飞过几圈, 撞, 低着头撞, 开了没有（-1 试过没用）, 开了以后几圈, 撞]}
        if self.file.exists():
            j = json.loads(self.file.read_text("utf8"))
            self.c = {int(k): np.array(v, float) for k, v in j["c"].items()}      # {段: [左右[N], 高低[N]]}
            self.n = {int(k): v for k, v in j["n"].items()}
            self.key = {int(k): v for k, v in j["key"].items()}
            self.good = {int(k): [np.array(v[0], float), *v[1:]] for k, v in j.get("good", {}).items()}
            self.rise = {int(k): v for k, v in j["rise"].items()} if "rise" in j else None
        if self.rise is None:
            self._recall(Path(path))
        self.base = None

    # ---- 起飞前 ----
    def apply(self, nav):
        """记住这一圈真正想飞的线，再把瞄准的线挪过去。地图改过、线大改过的段从头学。"""
        self.rings = {k: np.array(v, float) for k, v in nav.map.items()}
        self.paths = {k: v for k, v in nav.paths.items() if len(v) > 2}
        self.base = {k: np.array(v, float) for k, v in nav.shift.items() if len(v)}
        self.dips, self.verts = getattr(nav, "dips", []), getattr(nav, "verts", {})
        nav.shift, nav.risk = dict(nav.shift), dict(nav.risk)
        for k in list(self.c):
            now = self._key(k)
            old = bool(now) and k in self.key and max(abs(a - b) for a, b in zip(now, self.key[k])) > .8
            if now is None or old:
                self.good.pop(k, None)
            if now is None or old:
                for d in (self.c, self.n, self.key):
                    d.pop(k, None)
        for k, m in self.base.items():
            q = np.array([np.interp(S, m[:, 0], m[:, 1]), np.interp(S, m[:, 0], m[:, 2])])
            if k in self.good:
                self.c[k] = np.clip(self.good[k][0] - q, -1., 1.)      # 锁住的线减去现在的计划线
                self.key.setdefault(k, self._key(k))
            self.aim[k] = q + self.c.get(k, 0.)
        for k, c in self.c.items():
            if k not in self.base:
                continue
            m = self.base[k].copy()
            L = float(np.hypot(*(self.rings[k] - self.rings[k - 1])[:2]))
            c = [_smooth(x, L) for x in c]                    # 以前学的里面可能有波浪
            r, h = np.interp(m[:, 0], S, c[0]), np.interp(m[:, 0], S, c[1])
            m[:, 1] += r
            m[:, 2] += h
            nav.shift[k] = m.tolist()
            if k in nav.risk:                    # 左右由规划器照危险图选：整张图跟着挪
                C = np.asarray(nav.risk[k], float)
                f, x = np.linspace(0, 1, len(C)), np.arange(C.shape[1]) * tunnel.DR
                q = np.interp(f, S, c[0])
                nav.risk[k] = np.array([np.interp(x - d, x, row) for row, d in zip(C, q)])
        nav.rise = {k for k, v in self.rise.items() if v[3] == 1}
        nav.routes = {}
        if hasattr(nav, "table"):
            del nav.table
        return self

    def _recall(self, path):
        """老档案没记过这个：从最近的飞行记录里数一遍，只做一次。"""
        self.rise = {}
        for f in sorted((path.parent.parent / "logs").glob(path.stem + "_[0-9]*.npy"))[-15:]:
            try:
                self._count(np.load(f), False)
            except (OSError, ValueError, EOFError):
                pass
        self._count([])

    def _count(self, rows, on=True):
        """数低着头撞的；够多就开，开了十圈撞得不比以前少就关掉，不再试。on=False：只数不开（那时还没这个办法）。"""
        for k, b in low_hits(rows).items():
            v = self.rise.setdefault(k, [0, 0, 0, 0, 0, 0])
            if v[3] == 1:
                v[4] += 1
                v[5] += b > 0
                if v[4] >= 10 and v[5] / v[4] > .8 * v[1] / max(v[0], 1):
                    v[3] = -1
            else:
                v[0] += 1
                v[1] += b > 0
                v[2] += b == 2

        for v in self.rise.values() if on else ():
            if v[3] == 0 and v[2] >= LOW and v[2] >= .25 * v[0]:
                v[3] = 1

    def _key(self, k):
        """这一段的长短、方向和线的样子：变了就说明以前量的误差不算数了。"""
        if k not in self.rings or k - 1 not in self.rings or k not in self.base:
            return None
        d, m = self.rings[k] - self.rings[k - 1], self.base[k]
        return [round(float(x), 2) for x in (*d, *np.interp([.2, .5, .8], m[:, 0], m[:, 1]), *np.interp([.2, .5, .8], m[:, 0], m[:, 2]))]

    # ---- 落地后 ----
    def errors(self, rows):
        """{段: (左右误差[N], 高低误差[N])}，没量到的格是 nan；正 = 偏右 / 偏高。"""
        R = np.asarray(rows, float)
        out = {}
        if self.base is None or len(R) < 40:
            return out
        g, t, v = R[:, 6].astype(int), R[:, 0], np.hypot(R[:, 10], R[:, 11])
        slow = t[(v < SLOW) & (t > t[0] + 3)]
        for k in np.unique(g):
            if k < 1 or k not in self.base or k not in self.paths or k not in self.rings or k - 1 not in self.rings:
                continue
            j = np.flatnonzero(g == k)
            q = slow[slow > t[j[0]] - 1.5]        # 刚撞过进来的、撞之前那一小截都不算
            u = j[R[j, 30] > 0] if R.shape[1] > 31 else []
            if len(u) and (not len(q) or t[u[0]] < q[0] + .1):       # 知道是哪一刻撞的：撞之前的全算
                if len(q) and q[0] < t[j[0]]:
                    continue
                j = j[t[j] < t[u[0]] - BEFORE]
                q = t[u[:1]]
            elif len(q):
                if q[0] < t[j[0]]:
                    continue
                j = j[t[j] < q[0] - LEAD]
            if len(j) < 6:
                continue
            e = j[-1] if len(q) else np.flatnonzero(g == k)[-1]
            o = self.rings[k] - np.array([R[e, 12], R[e, 13], R[e, 17]])
            w = tunnel.route(self.rings, self.paths[k], k)
            if w is None:
                continue
            L = float(tunnel._length(w)[-1])
            s, r, h = tunnel.project(w, R[j, 7:9] + o[:2], R[j, 14] + o[2])
            m = self.base[k]
            if self.dips:                         # 入过水的地方本来就要飞高，别当成偏高又压回去
                h = h - sink.lift(w, m, k, sink.place(self.dips, self.rings), (self.rings[k - 1], self.rings[k]), s / L)
            if k in self.verts:                   # 同上
                h = h - vert.lift(w, m, self.verts[k], (self.rings[k - 1], self.rings[k]), s / L)
            r, h, s = r - np.interp(s / L, m[:, 0], m[:, 1]), h - np.interp(s / L, m[:, 0], m[:, 2]), s / L
            i = np.argsort(s)
            s, r, h = s[i], r[i], h[i]
            ok = (S >= s[0] - .05) & (S <= s[-1] + .05) & (np.abs(np.interp(S, s, r)) < 2.)
            if ok.sum() > 3:
                out[int(k)] = tuple(np.where(ok, np.interp(S, s, x), np.nan) for x in (r, h))
        return out

    def learn(self, rows, save=True):
        E = self.errors(rows)
        self._lock(np.asarray(rows, float))
        self._count(rows)
        for k, (r, h) in E.items():
            if k in self.good or k in self.hurt and np.asarray(rows).shape[-1] < 32:
                continue
            gain = GAIN * (SHY if k in self.hurt else 1.)
            c = self.c.get(k, np.zeros((2, N)))
            n = self.n.get(k, 0)
            L = float(np.hypot(*(self.rings[k] - self.rings[k - 1])[:2]))
            for z, (e, lim) in enumerate(((r, LIMR), (h, LIMH))):
                e = np.clip(np.where(np.isnan(e), 0., e), -1., 1.)
                b = _smooth(c[z] - gain * e, L)
                end = np.minimum(1., (ENDH if z else ENDR) + np.minimum(S, 1 - S) * 4)        # 环附近少挪：偏多了会从框边擦过
                c[z] = np.clip(b, -lim * end, lim * end)
            self.c[k], self.n[k], self.key[k] = c, n + 1, self._key(k)
        if save:
            good = {k: [np.round(v[0], 3).tolist(), *v[1:]] for k, v in self.good.items()}
            store(self.file, json.dumps({"c": {k: np.round(v, 3).tolist() for k, v in self.c.items()}, "n": self.n, "key": self.key, "good": good, "rise": {k: [int(x) for x in v] for k, v in self.rise.items()}}))
        return E

    def _lock(self, R):
        """连着 LOCK 圈没撞的段锁住；锁住以后飞过四圈、又有 HURT 以上会撞，才放开重学。"""
        if R.ndim < 2 or R.shape[1] < 32 or not (R[:, 31] > 0).any():
            return                                            # 没有震动真值，不知道撞没撞
        g = R[:, 6].astype(int)
        for k in np.unique(g)[:-1]:                           # 最后一段没飞完
            k, hit = int(k), bool((R[g == k, 30] > 0).any())
            if k in self.good:
                q = self.good[k]
                q[1], q[2] = q[1] + 1, q[2] + hit
                if q[1] >= 4 and q[2] >= HURT * q[1]:
                    for d in (self.good, self.c, self.n, self.key):
                        d.pop(k, None)
            elif not hit and k in self.aim and k in self.paths and k - 1 in self.rings and min(self.streak.get(k, 0), self.n.get(k, 0)) + 1 >= LOCK:
                self.good[k] = [self.aim[k].copy(), 0, 0]
                self.key.setdefault(k, self._key(k))

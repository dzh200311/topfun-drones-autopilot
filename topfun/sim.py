"""离线模拟器：用来验证识别 + 控制 + 流程能不能闭环跑通。

它按实机画面的样子渲染（粉环/白环、第一人称刻度尺、方位条、计时器），
并带有串流延迟、机体惯性、障碍物、坠机重来、结算菜单。
它不是 GTA6 的赛道复刻，模拟里通过不代表实机一定通过。
"""
from __future__ import annotations

import math
from collections import deque

import cv2
import numpy as np

from .control import FOCAL, horizon
from .hud import Digits
from .nav import Dyn, advance
from .vision import deg_to_compass

W, H = 1280, 720


def make_course(seed, n=26, turn=.8, dz=3.0, gap=(12, 28)):
    r = np.random.default_rng(seed)
    p, h, out = np.array([0., 0., 6.]), 0.0, []
    for _ in range(n):
        h += r.uniform(-turn, turn)
        p = p + np.array([math.cos(h), math.sin(h), 0]) * r.uniform(*gap)
        p[2] = np.clip(p[2] + r.uniform(-dz, dz), 2, 16)
        out.append((p.copy(), h))
    return out


class Sim:
    def __init__(self, seed=0, par=60.0, n=26, latency=.2, yaw_rate=1.0, climb=1.0, speed=15.4, drag=1.0, tilt=1.0,
                 pillars=10, fps=45, noise=3.0, menus=3, turn=.8, gap=(2.2, 4)):
        self.rings = make_course(seed, n, turn)
        self.lat, self.sp = latency, speed
        # 与飞控内置模型的偏差倍率：转速、升降、极速、阻尼、倾斜惯性
        d = Dyn()
        self.dyn = Dyn(W=d.W * yaw_rate, Az=d.Az * climb, k=d.k * drag, kb=d.kb * drag, A=speed * d.k * drag,
                       t1=d.t1 * tilt, t2=d.t2 * tilt).vec()
        self.chan = [max(0., L * latency / .2 - latency * .4) for L in (d.Lh, d.Ly, d.Lz)]
        self.par, self.fps, self.noise = par, fps, noise
        self.rng = np.random.default_rng(seed + 99)
        self.d = Digits()
        self.t = 0.0
        self.cmd = (0., 0., 0., 0.)
        self.cq: deque = deque()
        self.held: dict = {}
        self.fpv_pref = True
        self.events: list = []
        self.course_no = 0
        self.pillars = []
        for _ in range(pillars):            # 贴着航线放柱子，直线能过，画大弧会撞
            i = int(self.rng.integers(1, n - 1))
            a, b = self.rings[i][0], self.rings[i + 1][0]
            u = b - a
            side = np.array([-u[1], u[0]]) / np.hypot(u[0], u[1])
            q = a[:2] + u[:2] * self.rng.uniform(.3, .7) + side * self.rng.choice((-1, 1)) * self.rng.uniform(*gap)
            self.pillars.append((q[0], q[1], .5, 14.0))
        yy, xx = np.mgrid[0:H, 0:W]
        self.tex = self.rng.normal(0, noise, (H, W, 1)).astype(np.float32)
        self._reset("countdown")

    # ---- 时钟 / 手柄接口 ----
    def now(self):
        return self.t

    def fly(self, forward=0., yaw=0., climb=0., strafe=0.):
        self.cmd = tuple(float(np.clip(v, -1, 1)) for v in (forward, yaw, climb, strafe))

    def neutral(self):
        self.cmd = (0., 0., 0., 0.)

    def button(self, name, down):
        if down:
            self.held[name] = self.t
            if name == "triangle" and self.state == "race":
                self.fpv_pref = not self.fpv_pref
            if self.state == "menu":
                if name == "square":
                    self._reset("countdown")
                elif name in ("cross", "circle"):
                    self.events.append(name)
                    self.course_no += 1
                    self._reset("countdown")
        else:
            self.held.pop(name, None)

    def tap_async(self, name, hold=.12):
        self.button(name, True)
        self.button(name, False)

    # ---- 世界 ----
    def _reset(self, state):
        self.state, self.ts = state, self.t
        p, h = self.rings[0]
        self.yaw = h
        self.pos = p - np.array([math.cos(h), math.sin(h), 0]) * 12
        self.vel = np.zeros(3)
        self.q, self.zb = np.zeros(5), 0.0
        self.k = 0
        self.clock = 0.0
        self.final = None

    def step(self, dt):
        self.cq.append((self.t, self.cmd))
        now = [(0, 0, 0, 0)] * 3
        for k, L in enumerate(self.chan):              # 平移、转向、升降各有各的延迟（实机标定），再减去画面那一段
            for t, v in reversed(self.cq):
                if t <= self.t - L:
                    now[k] = v
                    break
        while len(self.cq) > 1 and self.cq[1][0] <= self.t - max(self.chan):
            self.cq.popleft()
        f, sd, y, c = now[0][0], now[0][3], now[1][1], now[2][2]
        if self.state == "countdown" and self.t - self.ts > 3.2:
            self.state, self.ts = "race", self.t
        elif self.state == "crash" and self.t - self.ts > 3.5:
            self._reset("countdown")
        elif self.state == "done" and self.t - self.ts > 3.0:
            self.state = "menu"
        if self.state != "race":
            return
        if "square" in self.held and self.t - self.held["square"] > 1.0:
            self.held.clear()
            self.events.append("restart")
            return self._reset("countdown")
        self.clock += dt
        old = self.pos.copy()
        X = np.concatenate([self.pos[:2], [self.yaw], self.vel[:2], self.q, [self.pos[2], self.vel[2], self.zb]])
        advance(X, f, sd, y, c, self.dyn, dt)
        self.pos, self.yaw = np.array([X[0], X[1], X[10]]), X[2]
        self.vel, self.q, self.zb = np.array([X[3], X[4], X[11]]), X[5:10].copy(), X[12]
        rp, rh = self.rings[self.k]
        nrm = np.array([math.cos(rh), math.sin(rh), 0])
        a, b = (old - rp) @ nrm, (self.pos - rp) @ nrm
        near = np.linalg.norm(self.pos - rp) < .8
        if (a < 0) != (b < 0) or near:
            q = self.pos if near else old + (self.pos - old) * (a / (a - b))
            if np.linalg.norm(q - rp) < 1.15:        # 实机：离环心 1.4 擦过不算
                self.k += 1
                if self.k == len(self.rings):
                    self.state, self.ts, self.final = "done", self.t, self.clock
                    self.events.append(("finish", self.clock))
                    self.k -= 1
                    return
        hit = self.pos[2] < .3 or any(math.hypot(self.pos[0] - x, self.pos[1] - y) < r + .25 and self.pos[2] < h
                                      for x, y, r, h in self.pillars)
        if hit:
            self.state, self.ts = "crash", self.t
            self.events.append(("crash", self.k))

    # ---- 渲染 ----
    def _view(self):
        fp = self.fpv_pref and self.state == "race"
        cam, pitch = self.pos.copy(), 0.0
        if not fp:
            cam = cam - np.array([math.cos(self.yaw), math.sin(self.yaw), 0]) * 2.2 + np.array([0, 0, .5])
        return fp, cam

    def _proj(self, P, cam, hz):
        d = np.atleast_2d(P) - cam
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        x, y = d[:, 0] * c + d[:, 1] * s, -d[:, 0] * s + d[:, 1] * c
        return x, np.column_stack([W / 2 + y / np.maximum(x, .05) * FOCAL * H,
                                   hz * H - d[:, 2] / np.maximum(x, .05) * FOCAL * H])

    def render(self):
        if self.state == "crash" and self.t - self.ts > 2.2 or self.state == "countdown" and self.t - self.ts < .3:
            return np.zeros((H, W, 3), np.uint8)
        fp, cam = self._view()
        hz = horizon(math.hypot(*self.vel[:2])) if fp else .42
        im = np.empty((H, W, 3), np.float32)
        y = np.arange(H)[:, None] / H
        im[:] = np.where(y < hz, np.array([205., 175, 140]) - 60 * y, np.array([70., 95, 95]) + 40 * (y - hz))[:, None, :]
        im = im.clip(0, 255).astype(np.uint8)
        for g in range(-8, 9):                                # 地面网格
            for ax in (0, 1):
                o = np.round(self.pos[:2] / 8) * 8
                a, b = np.zeros((2, 40)), np.linspace(-64, 64, 40)
                L = np.zeros((40, 3))
                L[:, ax], L[:, 1 - ax] = o[ax] + b, o[1 - ax] + g * 8
                x, p = self._proj(L, cam, hz)
                ok = x > .6
                if ok.sum() > 1:
                    cv2.polylines(im, [p[ok].astype(np.int32)], False, (55, 75, 75), 2)
        items = []
        for x0, y0, r, h in self.pillars:
            items.append((math.hypot(x0 - cam[0], y0 - cam[1]), "p", (x0, y0, r, h)))
        for j, col in ((self.k + 1, "w"), (self.k, "k")):
            if j < len(self.rings):
                items.append((np.linalg.norm(self.rings[j][0] - cam), col, j))
        for _, kind, v in sorted(items, key=lambda q: -q[0]):
            if kind == "p":
                x0, y0, r, h = v
                x, p = self._proj(np.array([[x0, y0, 0], [x0, y0, h]]), cam, hz)
                if x[0] > .8:
                    w = r / x[0] * FOCAL * H
                    cv2.rectangle(im, (int(p[1, 0] - w), int(p[1, 1])), (int(p[0, 0] + w), int(p[0, 1])), (60, 66, 72), -1)
            else:
                self._ring(im, v, cam, hz, kind == "k" and self.state != "countdown")
        im = np.clip(im + self.tex[:, ::(1 if int(self.t * 30) % 2 else -1)], 0, 255).astype(np.uint8)
        if self.state == "crash":
            g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
            im = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        if fp:
            for cx in (.3305, .6715):
                off = (self.pos[2] * 7) % (.0278 * H)
                for i in range(20):
                    yy = int(.17 * H + off + i * .0278 * H)
                    cv2.line(im, (int(cx * W) - 5, yy), (int(cx * W) + 5, yy), (250, 250, 250), 2)
            cv2.line(im, (int(.484 * W), int(.46 * H)), (int(.516 * W), int(.46 * H)), (255, 255, 255), 2)
        if self.state == "race":
            self._compass(im)
        if self.state in ("race", "done", "crash"):
            self._hud(im, self.final if self.final else self.clock)
        return cv2.GaussianBlur(im, (3, 3), 0)

    def _ring(self, im, j, cam, hz, pink):
        p, h = self.rings[j]
        right, up = np.array([-math.sin(h), math.cos(h), 0]), np.array([0, 0, 1.])
        t = np.linspace(0, 2 * math.pi, 64)
        c = (200, 160, 238) if pink else (225, 225, 225)
        polys = []
        for r in (1.0, .78):
            P = p + r * (np.cos(t)[:, None] * right + np.sin(t)[:, None] * up)
            x, q = self._proj(P, cam, hz)
            if x.min() < .25:
                return
            polys.append(np.clip(q, -9000, 9000).astype(np.int32))
        cv2.fillPoly(im, polys, c, cv2.LINE_AA)
        ch = np.array([[-.35, -.1], [0, .2], [.35, -.1], [.35, -.3], [0, 0], [-.35, -.3]])
        x, q = self._proj(p + ch[:, :1] * right + ch[:, 1:] * up, cam, hz)
        cv2.fillPoly(im, [np.clip(q, -9000, 9000).astype(np.int32)], c, cv2.LINE_AA)

    def _compass(self, im):
        k = W / 1920
        cv2.line(im, (int((960 - 287) * k), int(35 * k)), (int((960 + 287) * k), int(35 * k)), (150, 225, 240), 2)
        for j, core, edge in ((self.k + 1, (150, 150, 150), (110, 110, 110)), (self.k, (180, 110, 250), (170, 100, 245))):
            if j < len(self.rings):
                d = self.rings[j][0] - self.pos
                a = math.degrees((math.atan2(d[1], d[0]) - self.yaw + math.pi) % (2 * math.pi) - math.pi)
                x = (960 + 287 * deg_to_compass(a)) * k
                cv2.circle(im, (int(round(x)), int(round(60 * k))), max(2, round(9 * k)), edge, -1, cv2.LINE_AA)
                cv2.circle(im, (int(round(x)), int(round(60 * k))), max(1, round(6 * k)), core, -1, cv2.LINE_AA)

    def _hud(self, im, sec):
        x, y, w, h = int(.855 * W), int(.93 * H), int(.056 * W), int(.036 * H)
        cv2.rectangle(im, (x, y), (int(.985 * W), y + h), (25, 25, 25), -1)
        cv2.rectangle(im, (x, y), (x + w, y + h), (235, 235, 235), -1)
        for i in range(5):
            cv2.rectangle(im, (x + 6 + i * 12, y + 6), (x + 11 + i * 12, y + h - 6), (30, 30, 30), -1)

        def text(s, x0, y0, gh, right):
            ms = f"{int(s // 60):02d}{int(s % 60):02d}{int(round(s * 1000)) % 1000:03d}"
            gw, cx = int(gh * .55), x0
            for i, ch in enumerate(ms):
                g = cv2.resize(self.d.t[-10 + int(ch)], (gw, gh), interpolation=cv2.INTER_CUBIC).clip(0, 1)[..., None]
                roi = im[y0:y0 + gh, cx:cx + gw]
                if roi.shape[:2] == g.shape[:2]:
                    roi[:] = (roi * .55 * (1 - g) + 255 * g).astype(np.uint8)
                cx += gw + (5 if i in (1, 3) else 1)
        text(self.par, x + w + 14, y + 4, h - 8, 0)
        text(sec, x + 6, y - int(1.35 * h), int(1.15 * h), 0)

    # ---- 采集接口 ----
    def grab(self):
        """推进一帧并返回画面；渲染→看到 占总延迟的 40%。"""
        if not hasattr(self, "fq"):
            self.fq = deque()
        for _ in range(3):
            self.step(1 / self.fps / 3)
            self.t += 1 / self.fps / 3
        self.fq.append((self.t, self.render()))
        while len(self.fq) > 1 and self.fq[1][0] <= self.t - self.lat * .4:
            self.fq.popleft()
        return self.fq[0][1], self.t

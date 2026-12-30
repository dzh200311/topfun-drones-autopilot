"""比赛流程：等计时器 → 飞 → 判断结果 → 按键重试/下一场。

只看画面信号（计时器、黑屏、去色），不读文字。
结算菜单：✕ 下一场，□ 重试，○ 退出；比赛中长按 □ 重开。
"""
from __future__ import annotations

import json
import random
import threading
import time
import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from .check import miscount
from .tunnel import worn
from .ilc import Ilc
from .disk import store
from .shake import BUMP, RING, Feel, stamp
from .compass import Heading, HeadTracker
from .ear import Ear
from .control import ASPECT, FOCAL
from .courses import BY_ID, race_from_par
from .gyro import Gyro
from .hud import HudReader
from .learn import Profile
from .ocr import Ocr
from . import nav as _nav, probe, sink, vert, wall
from .nav import LOITER_T, STILL_T, Dyn, Nav, wrap, warm
from .vision import Vision


cv2.setNumThreads(6)                       # 几件事同时在算，OpenCV 默认开满所有核只会互相抢：24 线程每帧 34 毫秒，6 线程 19 毫秒
_POOL = ThreadPoolExecutor(3)

FAMILIAR = 2              # 一段飞到过几圈才算熟，不熟的轻推慢飞
BACK_T = 1.4              # 一次后退换路最长这么久
ICE = 10.                 # 一段里画面静止累计这么久：夹死了，连转向都没反应，旧记录里再没出来过
ZTRY = None         # None = 不试
SEEN_GAP = .8             # 环断了这么久才又看见，就不算一直看着它
NEARER_T = 3.             # 看得见环却这么久没靠近，就当中间有东西挡着
EYE_T = 2.5               # 从菜单进场开局是第三人称：认出第一人称之前不拿环量高低远近，最多等这么久
SOFT = .6                 # 轻推几成：极速和加速都是全推的六成，拐弯半径也小


class Stop(Exception):
    pass


class Renew(Stop):
    """程序更新了：飞完这一圈、数据存好之后退出，由外面用新程序在原地接着飞。"""

    def __init__(self, site):
        super().__init__(site)
        self.site = site


class Runner:

    def __init__(self, src, pad, data: Path, say=print, should_stop=lambda: False, on_frame=None):
        self.src, self.pad, self.data, self.say = src, pad, Path(data), say
        self.should_stop, self.on_frame = should_stop, on_frame
        self.vision, self.hud = Vision(), HudReader()
        self.compass = self.vision.compass = Heading()
        self.track = HeadTracker(self.compass, Gyro())
        self.dyn = self._load_dyn()
        self.nav = None
        self.pre, self.rows, self.move_t = [], [], 0.0
        self.last_frame, self.flying, self.ready = None, False, (None, None)
        self.fpv = deque(maxlen=24)
        self.n = 0
        self.ocr = None
        self.ear, self.heard = None, deque(maxlen=16)      # 听过环提示音；最近的过环有没有都对上声音

    # ---- 存取 ----
    def _load_dyn(self):
        f = self.data / "dyn.json"
        return Dyn(**json.loads(f.read_text("utf8"))) if f.exists() else Dyn()

    # ---- 基础 ----
    def frame(self):
        if self.should_stop():
            raise Stop
        f, t = self.src.grab()
        # 读计时器、量转角和认环互不相关：同时做，结果和一项项做完全一样，每帧早十来毫秒出手
        live = getattr(self.src, "live", False)
        jobs = [_POOL.submit(self.hud.update, f, t)] if live else []
        self.ready = (None, None)
        if live and self.flying:
            jobs += [_POOL.submit(self.track.g.prep, f, t), _POOL.submit(self.vision.compass.maps, f)]
        ob = self.vision.analyze(f, t)
        self.n += 1
        self.last_frame = f
        if live:
            jobs = [j.result() for j in jobs]
            self.ready = tuple(jobs[1:]) or (None, None)
        else:
            self.hud.update(f, t)
        if not ob.black:
            self.fpv.append(ob.fpv)
        if self.on_frame:
            self.on_frame(f, ob, self)
        return ob

    def wait(self, sec):
        end = self.src.now() + sec
        while self.src.now() < end:
            self.frame()

    def tap(self, name, hold=.12):
        self.pad.button(name, True)
        self.wait(hold)
        self.pad.button(name, False)

    # ---- 等开跑 ----
    view_t = -1e9             # 倒计时里按过 △ 切第一人称的时刻

    @staticmethod
    def _third(f):
        """倒计时画面上的提示是不是“第一人称 △”（说明现在是第三人称，按了才切过去）。从菜单进场才有提示，没有就是 False。
        切过以后提示变成“第三人称 △”。看第二个字：“一”只有中间一横，“三”上下还各有一横。底色太亮分不清时返回 None。"""
        from .menu import icons
        v = icons(f).get("triangle")
        if not v or v[1] or not .79 < v[0] < .84:
            return False
        H, W = f.shape[:2]
        k = H / 1080
        g = cv2.cvtColor(f[int(round(866 * k)):int(round(899 * k)), int(round(W - 188 * k)):int(round(W - 78 * k))], cv2.COLOR_BGR2GRAY)
        r = np.percentile(cv2.resize(g, (110, 33))[:, 33:51], 20, axis=1)
        up, mid, low = r[4:12].max(), r[13:20].max(), r[21:30].max()
        if mid < 150:
            return None
        if max(up, low) < .75 * mid:
            return True
        return False if min(up, low) > .85 * mid and r[[0, 1, 31, 32]].max() < .75 * mid else None

    def wait_start(self, timeout, countdown=False, prof=None) -> bool:
        """等到计时器开始走。countdown=True 表示确定在无人机倒计时里，提前推住油门。"""
        self.flying = False
        self.hud.reset()
        self.vision.compass.begin()
        self.pre: list = []
        t0 = self.src.now()
        since, self.since = self.since or t0, None      # 倒计时是什么时候开始的：换程序后第一圈，读档案已经用掉一截
        gone, look, hint, taps = False, 0, 0, 0
        while self.src.now() - t0 < timeout:
            ob = self.frame()
            now = self.src.now()
            # 等开跑以后再切，镜头要晃一秒多才稳，头几个环的高度会量错，整圈往地上压
            # 只认提示上的字：栏杆、管子的竖线会被当成第一人称的刻度，字认不清时才看刻度
            look += 1
            if countdown and taps < 3 and look % 3 == 0 and now - self.view_t > 1. and not (ob.black or ob.gray):
                w = self._third(self.last_frame)
                hint = hint + 1 if w or w is None and not ob.fpv else 0
                if hint == 3:
                    self.pad.tap_async("triangle")
                    self.view_t, hint, taps = now, 0, taps + 1
                    self.fpv.clear()
            gone |= not self.hud.present
            if ob.black or ob.gray:               # 黑屏之后才是新一次的起点
                self.vision.compass.begin()
            else:
                self.vision.compass.add(self.last_frame)
            # 重开后旧计时器还会亮一两秒，只认刚起步的读数
            if self.hud.running(ob.t) and self.hud.read_log[-1][1] < 5:
                return True
            if countdown and gone and not ob.black and not ob.gray and not self.hud.present and now - since > 2:
                f, s = 1.0, 0.0
                if prof and 0 in prof.rings and prof.psi0 is not None:
                    a = np.arctan2(prof.rings[0][1], prof.rings[0][0]) - np.radians(prof.psi0)
                    c, d = float(np.cos(a)), float(np.sin(a))      # 斜推效率低，取最接近的单方向
                    f, s = (float(np.sign(c)), 0.) if abs(c) >= abs(d) else (0., float(np.sign(d)))
                self.pad.fly(f, 0., 0., s)
                self.pre = [(f, s)]
        self.pad.neutral()
        return False

    def heading(self, ob):
        """这一帧的绝对朝向与标准差（度）。"""
        nav = self.nav
        a = nav.s[2]
        nav.predict(ob.t)
        c, s = np.cos(nav.s[2]), np.sin(nav.s[2])
        v = (nav.s[4] * c - nav.s[3] * s, -nav.z[1], nav.s[3] * c + nav.s[4] * s)
        tr = self.track
        if nav.turned:                            # 飞控看着环发现朝向错了
            tr.f.turn(np.degrees(nav.turned), 3.)
            nav.turned = 0.
        r = tr.update(self.last_frame, ob.t, nav.s[2] - a, v, nav.d.W * nav.q[4], (ob.compass, ob.next_deg), nav.i, nav.aim(ob),
                      (nav.drift(nav.i), nav.drift(nav.i + 1)), self.ready)
        if tr.kick:
            nav.kick(tr.kick)
        else:
            nav.s[2] += tr.extra
        if tr.rate is not None:                   # 转速也跟着实测走，规划才知道现在真正转得多快
            nav.q[4] += .35 * (np.clip(tr.rate / nav.d.W, -1.1, 1.1) - nav.q[4])
        return r

    def _aligned(self, prof, rows=()):
        bent = prof.align(rows)
        if bent:
            self.say("  地图方向记错了，按最近几圈实测改正：" + "，".join(f"第 {k} 段转 {d:+d} 度" for k, d in bent))
        for k, w in prof.swap(rows):
            self.say(f"  第 {k} 段" + {1: "照示范线飞几乎圈圈撞，换成自己没撞过的那条路试几圈", 2: "换的路确实少撞，留下", -1: "换的路没有更好，换回示范线"}[w])

    def _bias(self, site, prof, save=False):
        """方位条字母的偏差按地点存；攒够数据后更新，起始朝向随之重读。"""
        f = self.data / "sites.json"
        j = json.loads(f.read_text("utf8")) if f.exists() else {}
        old = j.get(site)
        if not save:
            self.compass.pairs = [[], []]
            self.compass.set_bias(*(old or (0., 0.)))
            return
        new = self.compass.solve_bias()
        if new and (old is None or max(abs(new[0] - old[0]), abs(new[1] - old[1])) > 1.5):
            j[site] = [round(x, 2) for x in new]
            store(f, json.dumps(j))
            self.compass.set_bias(*new)
            prof.psi_conf = 0.0
            prof.save()
            self.say(f"  方位条已校准：{j[site]}")

    @staticmethod
    def _escape(n, dt, over=False):
        """第 n 次脱困、开始 dt 秒后该按什么（前, 侧, 升）；None = 退完了。同一处再卡就换方向：头顶可能就是木板，不能老往上顶。"""
        if n <= 1:
            return (-1., 0., float(dt < (.6 if over else .35))) if dt < (.45 if over else .9) else None
        if n % 4 == 0:                            # 试了三回都不行，多半钻到桌椅、棚子底下了：顺着来路长退，出来再升高
            return (-1., 0., 0.) if dt < 1.7 else (0., 0., 1.) if dt < 2.9 else None
        if dt >= 1.3:
            return None
        k = (n - 2) % 4
        if k == 0:                                # 护栏、箱子这类：退一点，升高，从上面过去
            return -float(dt < .4), 0., 1.
        return (-1., 0., -float(dt < .6)) if k == 1 else (-float(dt < .7), 0. if dt < .4 else -1. if k == 2 else 1., 0.)

    @staticmethod
    def _coming(q, t, i, span=.5, speed=5.):
        """看着第 i 环，最近半秒它是不是在稳稳靠近（每秒近 speed 以上）。"""
        w = np.array([(u, d) for u, k, d in q if k == i and u > t - span])
        if len(w) < 10 or t - w[-1, 0] > .12 or np.ptp(w[:, 0]) < .3:
            return False
        n = len(w) // 3
        return bool(-np.polyfit(w[:, 0] - t, w[:, 1], 1)[0] > speed and np.median(w[:n, 1]) - np.median(w[-n:, 1]) > .8)

    @staticmethod
    def _still(pics, t):
        """画面刚才一直在动、最近半秒却几乎不动：返回停住的时刻，否则 None。"""
        new, old = [m for q, m in pics if q > t - .5], [m for q, m in pics if t - 2 < q <= t - .5]
        if len(new) >= 8 and len(old) >= 15 and max(new) < min(2.0, .35 * float(np.median(old))):
            return t - .5
        return None

    def _result(self, f):
        """结算画面上“已完成”下面的成绩（秒）；不是结算画面返回 None。"""
        if self.ocr is None:
            self.ocr = Ocr()
        ts = [t.s for t in self.ocr.read(f, (.35, .1, .65, .32))]
        if not any(w in s.upper() for s in ts for w in ("完成", "失败", "COMPLETE", "FINISHED", "BEATEN", "FAILED")):
            return None
        v = [v for t, v in self.hud.read_log if self.src.now() - t < 6]      # 右下角停住的计时器有逐位校验，比识别文字可靠
        if len(v) > 5 and v.count(v[-1]) > 5:
            return v[-1]
        m = next((m for m in (re.search(r"(\d\d)\D(\d\d)\D(\d{3})", s.replace(" ", "")) for s in ts) if m), None)
        return m and int(m[1]) * 60 + int(m[2]) + int(m[3]) / 1000

    def stalled(self, prof, nav, done, now):
        """计时器停住，是断网还是冲线。飞完过的地图：还差 4 环以上、
        画面上又没写“已完成”，就是断网。"""
        if not prof.complete or nav.i >= len(prof.rings) - 4:
            return False
        if now - self.stall_t > .8:
            if now - self.stall_t > 3. or done != self.stall_v:
                self.stall_on, self.stall_v = now, done        # 从这时起停住的
            self.stall_t, self.stall = now, self._result(self.last_frame) is None
        return self.stall

    stall_t, stall, stall_on, stall_v = -1e9, True, -1e9, None
    finish_only = (2,)        # 这些场（从 0 数）飞完就算过，不要求达标；run.py --par 改成空的
    easy = False
    since = None              # 倒计时已经开始的时刻，见 wait_start
    cuts = 0                  # 连着几圈提前重开了：到 2 就老老实实飞完一圈，不然后半程永远练不到
    live_t, live_w = -1e9, None

    # ---- 飞一次 ----
    ahead = None

    def _prepare(self, prof):
        """这一圈要飞的线、危险图、高低要让开的段。飞过的圈越多算得越久（一百来圈要一秒多），得在按重开之前就算好：
        以前是开赛那一刻才算，机子没人管方向，冲过头错过第 1 环。中间地图变了（起跑方向改过）就重算。"""
        key = id(prof), prof.psi0, len(prof.free), repr(prof.rings), repr(prof.paths), len(prof.hits)
        if self.ahead is None or self.ahead[0] != key:
            shift = prof.shifts()
            risk = prof.danger(shift)
            verts = vert.spots(prof.free, prof.rings, prof.paths) if vert.ON else {}
            if probe.ON:
                verts = {k: v for k, v in verts.items() if not probe.better(prof.tried.get(k, {}), -1)}      # 实际试过压低更好的，不听猜的
                verts = {**prof.probe(verts), **verts}
            key = id(prof), prof.psi0, len(prof.free), repr(prof.rings), repr(prof.paths), len(prof.hits)
            self.walls = Runner._walls(self, prof)
            self.ahead = key, (shift, risk, verts)
        return self.ahead[1]

    walls = {}, {}

    def _walls(self, prof):
        """老撞的段里，哪一侧过了哪条线就撞，见 wall。算不成就不立。"""
        if not wall.ON:
            return {}, {}
        try:
            w = wall.find(prof.free)
            return w, wall.lengths(prof.rings, prof.paths, w)
        except Exception as e:
            self.say(f"    没能找撞的边界：{e!r}")
            return {}, {}

    def _early(self, prof):
        """提前算；算不成就算了，起飞时照老办法再算。"""
        try:
            return self._prepare(prof)
        except Exception as e:
            self.ahead = None
            if hasattr(prof, "free"):
                self.say(f"    没能提前算好要飞的线：{e!r}")

    def fly_once(self, par, prof):
        """返回 (结果, 用时, Nav)。结果：finish / crash / slow / stuck / late"""
        src, pad, hud = self.src, self.pad, self.hud
        self.fpv.clear()
        start = last_hud = src.now()
        fpv_t = None
        feel = Feel(pad, start)
        go = hud.read_log[-1][0] - hud.read_log[-1][1]      # 画面时钟下的起跑时刻
        psi0, lead = self.vision.compass.settle()          # 起飞前叠加读出的朝向；读不准才用以前的
        ref = prof.psi0 if any(len(v) > 2 for v in prof.paths.values()) else None
        if psi0 is not None and (ref is None or abs((psi0 - ref + 180) % 360 - 180) < 15):
            prof.set_heading(psi0, lead)          # 录像里起跑朝哪是知道的；天太亮时会认错字母，差太多的先不信
            odd = None
        else:
            odd = None if psi0 is None or lead < .3 else (psi0, float((psi0 - ref + 180) % 360 - 180))      # 飞起来画面转着看也这么说，就是录像里记错了
        psi0 = prof.psi0
        if getattr(src, "live", False) and ZTRY:           # 只在真机上对照；模拟、测试照旧
            self.arm = not getattr(self, "arm", random.random() < .5)
            _nav.ZN = ZTRY if self.arm else None
        nav = self.nav = Nav(self.dyn, prof.rings, np.radians(psi0 or 0.0), prof.tunes, prof.count, prof.hits, prof.paths)
        nav.t = go
        nav.analog = getattr(self.pad, "analog", False)
        nav.shift, nav.risk, nav.verts = self._prepare(prof)
        self.ahead = None
        nav.size, nav.extra = prof.size, prof.extra
        if nav.verts:
            self.say("    高低要让开的段：" + "，".join(f"{k}（{'更高' if v[0][2] > 0 else '更低'}）" for k, v in nav.verts.items()))
        nav.past = {}
        for l in prof.free:
            for j, v in l.items():
                nav.past.setdefault(j, []).extend(v)
        nav.stance = prof.stances()
        nav.flight = prof.flight
        self.bumps = []
        self.knocks = 0
        self.ilc = Ilc(prof.path, free=getattr(prof, "free", ())).apply(nav)          # 每圈都往同一边偏的那一半误差，提前补掉
        if self.walls[0]:                         # 修正量会把整张图左右挪，墙得在它后面立
            nav.risk = wall.put(nav.risk, *self.walls)
            self.say("    立墙的段：" + "，".join(f"{k}（{v[0]:.0f} 处{'右' if v[1] > 0 else '左'} {v[1] * v[2]:+.1f}，界外撞 {v[3]:.0%} 界内 {v[4]:.0%}）" for k, w in sorted(self.walls[0].items()) for v in w))
        nav.sure = {k for k, v in prof.way.items() if min(map(abs, v)) < 6}
        for f, s in self.pre or [(0., 0.)]:
            nav.sent(go - 9, f, s, 0., 0.)
        psi_ok, sure = psi0 is not None, 0
        if self.ear is None and getattr(src, "live", False):
            self.ear = Ear()
        if self.ear:
            self.ear.poll()
        nav.heard = self.heard
        self.nav = nav
        self.track.start(psi0)
        self.flying = True
        bad: deque = deque(maxlen=90)
        tag = sink.Tag() if sink.ON and getattr(src, "live", False) else None
        moves: deque = deque(maxlen=90)
        trail: deque = deque()
        last_toggle = max(start - 1.2, self.view_t)                  # 新场地默认第三人称：开局半秒认不到第一人称的刻度就切
        eye = False                                # 这一圈认出过第一人称没有
        moved_t, moved_p = start, nav.pos()
        freeze, last_ok, clean = 0.0, go, None
        led = any(len(v) > 2 for v in prof.paths.values())            # 路线来自录像
        # 后半程飞到过的圈数太少就别半路重开：总在前面重来，后面永远练不熟
        last_leg, seen_n = max(prof.rings, default=0), {}
        for l in prof.free:
            for j in l:
                seen_n[j] = seen_n.get(j, 0) + 1
        for j in prof.rings:                       # 地图改过的段样本会清掉，但那里已经飞熟了
            seen_n[j] = max(seen_n.get(j, 0), sum(j in h for h in prof.hist))
        seen_to = max(prof.legs, default=-1)       # 干净飞到过的最远一段
        # 三个阶段：探路（没飞熟的段轻推慢飞，不重开，把整条看一遍）→ 练习（全速，还是不重开）→ 冲分（估着能达标了，赶不上才重开）
        good = {j for l in prof.free for j, v in l.items() if j >= 0 and v and not any(q[3] > 0 for q in v)}      # 有一圈从头到尾没碰过：一圈就算熟
        new = {j for j in prof.rings if seen_n.get(j, 0) < FAMILIAR and j not in good}
        if getattr(pad, "soft", False):
            nav.gear = {j: SOFT for j in (prof.rings if self.easy else new)}
        guess = prof.expect()
        pace = None if self.easy or new or self.cuts >= 2 or not prof.complete or guess > 1.1 * par else prof.pace(self.hud.par or par)
        sprint = not self.easy and len(new) <= 1 and prof.complete and guess < 1.05 * par or pace is not None
        learning = not sprint
        hard = max(worn(prof.free), default=-1) if sprint else -1      # 前面还有圈圈撞的段：不过这一关成绩上不去，提前重开就老也练不到它
        self.say(f"    {'冲分' if sprint else '探路' if new or self.easy else '练习'}：轻推 {len(nav.gear)} 段 / 共 {len(prof.rings)} 段，估计整圈 {guess:.0f} 秒")
        explore, escapes, back_t, tries = learning or led or self.easy, 0, -1.0, [-1, 0, 0.]      # 还有航段没干净飞过：蹭停了也退开接着飞，把后面的先学了
        slip_t = dead_t = seen_t = src.now()
        ice, ice_i, ice_t, stir_t = 0., -1, src.now(), src.now()      # 这一段里画面一动不动累计多久
        look_t, near = 0., []
        near_i, near_r, near_at, looks = -1, 0., start, deque(maxlen=40)
        glimpse, shoved = (-1, 0.), -1            # 上次看得见当前环：(第几环, 时刻)；哪一段已经倒回去看过
        odd1, turns, near_t = None, [], -1e9
        come: deque = deque(maxlen=40)            # (画面时刻, 第几环, 画面里量到的距离)
        pics: deque = deque(maxlen=150)           # (画面时刻, 画面变化量)
        while True:
            ob = self.frame()
            now = src.now()
            if hud.present:
                last_hud = now
                if not (ob.black or ob.gray):
                    last_ok, clean = ob.t, None
                elif clean is None:               # 画面刚出事：之后认到的环不能再改地图
                    clean = nav.clean_map()
            bad.append((now, ob.black or ob.gray))
            if tag is not None:
                tag.push(ob.t, self.last_frame, hud, ob.black or ob.gray)
            badness = np.mean([b for t, b in bad if now - t < .7])
            moves.append((now, ob.motion))
            alive = sum(m > .8 for t, m in moves if now - t < .9) >= 4
            done = hud.frozen(ob.t, .9 if alive else 2.5)      # 画面整个不动多半是网络卡顿，多等一会
            if done is not None and self.stalled(prof, nav, done, now):      # 环还差得多、计时器却停了：断网，不是冲线
                pad.neutral()
                nav.sent(now, 0., 0., 0., 0.)
                if now - self.stall_on > 12.:
                    raise RuntimeError("画面停住十几秒，多半是串流断了：这一圈不算，也不记成绩")
                continue
            if done is not None and badness < .5 and getattr(src, "fresh", True):
                pad.neutral()
                return "finish", done, nav
            if done is not None and badness >= .5 and now - look_t > .8:      # 终点一带本来就灰蒙蒙的，和坠毁的灰屏分不开：看有没有写“已完成”
                look_t = now
                tm = self._result(self.last_frame)
                if tm:
                    pad.neutral()
                    return "finish", tm, nav
            gone = now - last_hud
            if gone > 1.2 and nav.i >= max(nav.map, default=99) and now - look_t > 1.:      # 结算画面底色浅时计时器读不出来
                look_t = now
                tm = self._result(self.last_frame)
                if tm:
                    pad.neutral()
                    return "finish", tm, nav
            if gone > .7 and badness > .4 or gone > 8:      # 浅色地面上会有几秒读不出计时器，画面没变黑就不算
                pad.neutral()
                tm = None if ob.black else self._result(self.last_frame)
                if tm:
                    return "finish", tm, nav
                nav.stop_t = min(nav.stop_t, last_ok)      # 之后估计位置还会往前滑，撞点要取画面出事的那一刻
                try:
                    v = tag and tag.judge()
                    h = v and sink.spot(self.rows, v[0])
                    if h:
                        nav.stop_t, nav.grave = v[0], (h, v[1], v[0])
                        self.say(f"    {'沉到水里' if v[1] else '撞毁'}：第 {h[0]} 段，比画面断掉早 {tag.start() - v[0]:.1f} 秒" + ("，下一圈这里飞高一点" if v[1] else ""))
                except Exception as e:                    # 认不出就按原来的办法，别耽误飞
                    self.say(f"    坠毁时刻没认出来：{e!r}")
                nav.clean = nav.clean or clean
                return "crash", None, nav
            el = hud.elapsed(ob.t)
            lim = hud.par or par
            thin = bool(lim) and len(prof.free) >= 5 and nav.i < last_leg and sum(min(seen_n.get(j, 0), 20) for j in range(nav.i, last_leg + 1)) < 20 * (last_leg + 1 - nav.i) * .9 and el and el < 1.4 * lim
            if el and lim and el > (6. * lim if self.easy or nav.gear else 2.5 * lim if learning else 1.4 * lim if thin or nav.i <= hard else lim + 6):
                pad.neutral()
                return "slow", el, nav

            # 地图齐了之后：按最乐观的速度也赶不上标准时间，就别浪费时间，直接重来
            fresh = learning and seen_to < max(prof.rings, default=0) - 1 and nav.i > seen_to - 7      # 再往前就是没见过的地段：飞过去看，比重来有用
            if el and lim and sprint and self.cuts < 2 and not fresh and not thin and nav.i > hard and nav.i in nav.map and nav.i < last_leg and el + nav.remaining_time() > lim + 5:
                pad.neutral()
                return "late", None, nav

            if pace and el and lim and nav.i > max(2, hard) and el > pace.get(nav.i, 1e9) and nav.remaining_time() > 10:      # 接着飞不如重来划算；只剩几秒就飞完，最后几段也得练
                pad.neutral()
                return "late", None, nav

            # 画面卡住（网络抖动）时先松杆
            freeze = 0.0 if getattr(src, "fresh", True) else freeze + 1
            if freeze >= 2:
                pad.neutral()
                nav.sent(now, 0., 0., 0., 0.)
                continue

            if ob.black:
                nav.predict(ob.t)
            else:
                psi, sd = self.heading(ob)
                if odd and now - start < 5 and sd < 2 and abs((psi - np.degrees(nav.s[2]) - odd[1] + 180) % 360 - 180) < 15:
                    if prof.redirect(odd[0], lead):
                        pad.neutral()
                        return "map", None, nav
                    odd = None
                if not psi_ok:                   # 起飞前没读出朝向：边飞边认，稳了再把整个坐标系转正
                    sure = sure + 1 if sd < 3 else 0
                    if sure >= 10:
                        nav.rotate(wrap(np.radians(psi) - nav.s[2]))
                        psi_ok = True
                        prof.set_heading(np.degrees(nav.psi0) % 360, .3)
                elif sd < 2:
                    nav.heading_check(psi)
                w = self.track.g.way
                if psi_ok and w is not None and w[0] == ob.t and w[3] > .5:
                    nav.sideslip(w[1], w[2])
                # 第三人称的镜头在机身后上方，环看着大两成、低一截：照第一人称去量，会以为自己飞高了、离得近，一起飞就往地上按
                eye = eye or sum(self.fpv) >= 3 or now - start > EYE_T
                nav.observe(ob if eye or ob.fpv else replace(ob, ring=None, next_ring=None), psi if psi_ok and sd < 15 else None, sd)

            # 视角：始终用第一人称
            # 飞起来并认出过第一人称以后，视角不会自己变；逆光时刻度线会认不出一阵，半秒就去按反而切成第三人称，环距全错
            if ob.fpv and el and el > 1:
                fpv_t = now
            if len(self.fpv) >= 24 and now - last_toggle > 1.5 and sum(self.fpv) == 0 and (fpv_t is None or now - fpv_t > 3.2):
                pad.tap_async("triangle")
                self.fpv.clear()
                last_toggle = now

            if led and nav.i == 0 and el and el < .9 and len(near) < 99:       # 录像地图可能漏了第一个环：一眼就能量出来
                if ob.ring is not None and not ob.ring.clipped:
                    near.append((FOCAL / ob.ring.r, np.degrees(np.arctan((ob.ring.x - .5) * ASPECT / FOCAL)),
                                 float(nav.z[0]) + (.475 - ob.ring.y) / ob.ring.r))         # 起跑时是第三人称，地平线在 .475
                if len(near) >= 5:
                    d = np.median(near, 0)
                    if np.ptp([q[0] for q in near]) < .25 * d[0] and prof.far_first(*d):
                        pad.neutral()
                        return "map", None, nav
                    odd1 = d if np.ptp([q[0] for q in near]) < .25 * d[0] and prof.odd_first(*d[:2]) else None
                    near = [None] * 99
            if odd1 is not None:                  # 第一个环比地图里近得多：穿过去以后看下一环在哪边，才知道是漏了一个还是记远了
                if ob.ring is not None and not ob.ring.clipped and FOCAL / ob.ring.r < 9 and not turns:
                    near_t = ob.t
                if ob.compass is not None and abs(ob.compass) < 110 and .3 < ob.t - near_t < 2. and (ob.ring is None or FOCAL / ob.ring.r > 9):
                    turns.append(np.degrees(nav.view()) + ob.compass)
                if len(turns) >= 6:
                    if prof.first(*odd1, float(np.median(np.unwrap(turns, period=360)))):
                        pad.neutral()
                        return "map", None, nav
                    odd1 = None
            rang, bump = feel.poll(ob.t)
            self.bumps += bump
            for q in bump:
                if isinstance(q, (tuple, list)) and nav.knock(q[0] - nav.sync.lag, q[1]):
                    self.knocks += 1
            nav.hurt = [q[0] if isinstance(q, (tuple, list)) else q for q in self.bumps]
            if feel.n:                                # 手柄的震动是游戏直接发的：比听声音早，也不会听漏
                nav.feel(rang, ob.t)
            elif self.ear:
                nav.listen([e[0] for e in self.ear.poll() if e[1] == "ring" and e[0] > start + .5], ob.t)
            # 卡住：3 秒没挪窝
            if np.linalg.norm(nav.pos() - moved_p) > 2.0:
                moved_t, moved_p = now, nav.pos()
            nav.stop_t = moved_t
            pics.append((ob.t, ob.motion))
            if ob.ring is not None and nav.last_ring == ob.t:
                come.append((ob.t, nav.i, FOCAL / ob.ring.r / np.cos(np.arctan((ob.ring.x - .5) * ASPECT / FOCAL)) ** 2))
            # 飞控以为在飞、画面却只剩转动：正顶着东西
            g = self.track.g.slip
            sp = float(np.hypot(*nav.s[3:5]))
            seen_t = ob.t if ob.ring is not None else seen_t       # 看得见环时估计自己会纠正
            if ob.t - seen_t < .4 or ob.t - g[0] > .2 or g[1] > .13 or sp < 4.5 or ob.gray or now - max(start, back_t) < 1.2:
                slip_t = ob.t
            if ob.motion > 1.5 or ob.gray:
                stir_t = ob.t
            ice = 0. if ice_i != nav.i else ice + (min(.1, max(0., ob.t - ice_t)) if ob.t - stir_t > .4 and not self._coming(come, ob.t, nav.i) else 0.)
            ice_i, ice_t = nav.i, ob.t
            if ob.motion > 1.5 or ob.gray or now - back_t < .9 or now - start < 2.5:      # 刚起飞还没动起来，画面本来就不动
                dead_t = ob.t
            elif ob.t - dead_t > .8 and self._coming(come, ob.t, nav.i):
                dead_t = ob.t                         # 夜里整个画面都暗，满速飞变化也很小：环在稳稳变大就没卡住
            elif ob.t - dead_t > .8 and explore and el and el > 2.5:      # 画面一动不动：整个卡死在夹角里，自己估的速度再大也是假的
                c = [q[4] for q in nav.cmds if now - 2.2 < q[0] < now - .8]
                nav.wall(dead_t - .1, now)
                back_t, slip_t, moved_t, dead_t = now, ob.t, now, ob.t
                self._again(nav, tries, now)
                if c and np.mean(c) > .15:                    # 是往上顶到天花板、横梁底下的：退着往下走，再升只会顶得更紧
                    tries[1], nav.home, nav.homed, nav.over_t = 3, [], False, now - 2.
            if ob.t - slip_t > STILL_T and explore and el and el > 2.5:
                nav.wall(slip_t - .3, now)
                back_t, slip_t, moved_t = now, ob.t, now
                self._again(nav, tries, now)
            # 一直按着前进、位置却在原地晃（贴着护栏蹭，画面在动，上面那条认不出来）
            trail.append((now, *nav.s[:2], nav.i, self.nav.cmds[-1][1] if nav.cmds else 0.))
            while now - trail[0][0] > LOITER_T + .05:
                trail.popleft()
            if explore and el and el > 4 and now - max(start, back_t) > LOITER_T and now - trail[0][0] > LOITER_T - .1 and trail[0][3] == nav.i:
                w = np.array(trail)
                if np.hypot(*(w[::max(1, len(w) // 8), 1:3] - w[-1, 1:3]).T).max() < 4 and (w[:, 4] > .5).mean() > .7:
                    nav.wall(ob.t - 1., now)
                    back_t, slip_t, moved_t = now, ob.t, now
                    self._again(nav, tries, now)
            # 顶着东西连撞三下、环又被挡住了：别再推，倒回上次看得见环的地方。每段只用一次，再不行走原来的办法
            if ob.ring is not None and nav.last_ring == ob.t:
                glimpse = nav.i, ob.t
            since = nav.pass_log[-1][0] if nav.pass_log else start
            w = [u for u in nav.hurt if u > max(back_t, since)][-3:]
            jam = len(w) == 3 and w[2] - w[0] < 2.6 and np.mean([q[1] > .3 for q in nav.cmds if q[0] > w[0]] or [0]) > .8
            if not jam and ob.t - glimpse[1] > 1.5:       # 没连着撞，但看丢以后东碰西碰已经三下：同样是瞎闯
                w = [u for u in nav.hurt if u > max(glimpse[1], since)][-1:] * (sum(u > max(glimpse[1], since) for u in nav.hurt) >= 3)
                jam = bool(w)
            if explore and el and el > 2.5 and shoved != nav.i and glimpse[0] == nav.i and .4 < ob.t - glimpse[1] and not nav.home and jam and now - w[-1] < .8:
                shoved = nav.i
                nav.wall(w[0] - .1, now)
                if nav.lookback(now, glimpse[1], w[0]):
                    nav.homed = True
                    back_t = slip_t = moved_t = now
                    self.say(f"    {el:.0f} 秒：第 {nav.i} 环被挡住还在连撞，倒回 {ob.t - glimpse[1]:.1f} 秒前看得见它的地方")
            # 看得见环、却好几秒没靠近：中间隔着护栏、柱子。看见的远近是画面量的，自己位置估乱了也准
            if ob.ring is not None and nav.last_ring == ob.t:
                rr = FOCAL / ob.ring.r / np.cos(np.arctan((ob.ring.x - .5) * ASPECT / FOCAL)) ** 2
                if near_i != nav.i or rr < near_r - .8 or self._lost(looks, ob.t, near_at, nav.hurt) or now - back_t < (BACK_T if tries[1] % 4 else 3.):      # 正在后退：退完从新位置重新算，不然追不回来，又判没靠近
                    near_i, near_r, near_at = nav.i, rr, ob.t
                    looks.clear()
                looks.append(ob.t)
                if explore and el and el > 2.5 and ob.t - near_at > NEARER_T and now - back_t > NEARER_T and len(looks) > 8 and looks[-8] > ob.t - 1:
                    nav.wall(ob.t - .1, now)
                    if tries[0] != len(nav.pass_log):          # 直接从“升高翻过去”开始试
                        tries[:] = [len(nav.pass_log), 1, float(nav.z[0])]
                    back_t, slip_t, moved_t, near_at = now, ob.t, now, ob.t
                    self._again(nav, tries, now)
                    self.say(f"    {el:.0f} 秒：第 {nav.i} 环看得见却几秒没靠近，换路翻过去（第 {tries[1] - 1} 次）")
            if ob.motion > 2.0 and np.hypot(*nav.s[3:5]) > 3:
                self.move_t = now
            stuck = now - max(moved_t, start) > 2.0 or now - max(self.move_t, start) > 2.5 and \
                np.hypot(*nav.s[3:5]) > 3
            if np.hypot(*nav.s[3:5]) > 3 and not ob.gray:
                nav.contact(ob.t, ob.t - now + self.move_t if now - max(self.move_t, start) > 2.5 else self._still(pics, ob.t))
            else:
                nav.contact(ob.t)
            if nav.blocked:
                stuck, nav.blocked = True, False
            # 撞上或迷路之后，这次的时间和之后记的地图都没用了：马上重开，每次把地图往后推几环
            last = nav.pass_log[-1][0] if nav.pass_log else start
            if hud.frozen(ob.t, .2) is not None and len(nav.pass_log) > 3:
                stuck = False                 # 计时器停了：多半已经冲线，等确认
                last = now
            if explore and stuck and el and el > 1.5 and escapes < (6 if sprint else 40) and now - last < (22 if sprint else 45):
                if now - max(moved_t, back_t) > 3.0:             # 撞完有两三秒推不动，先等它缓过来
                    escapes, back_t = escapes + 1, now
                    moved_t = self.move_t = now
                    nav.bump()
                    self._again(nav, tries, now)
                stuck = False
            if stuck and el and el > 1.5 or now - last > (45 if learning else 22 if explore else 11) or ice > ICE:
                pad.neutral()
                if now - self.move_t > 1.0:       # 画面停住的时刻比估计位置停住的更准
                    nav.stop_t = min(nav.stop_t, self.move_t)
                return "stuck", None, nav
            f, s, yaw, climb = nav.decide(now)
            clear = ob.ring is not None and nav.last_ring == ob.t
            rush = nav.homing(now, clear, FOCAL / ob.ring.r / np.cos(np.arctan((ob.ring.x - .5) * ASPECT / FOCAL)) ** 2 if clear else 99.) if explore or sprint else None
            home = nav.retrace(now) if nav.home and not rush else None
            if rush:
                f, s, yaw, climb = rush
                out, back_t, moved_t, slip_t, near_at = None, now - 9., now, ob.t, ob.t
                trail.clear()
            elif home or nav.homed:                 # 倒回去的时候不算卡住；倒完直接接着飞，不再另外后退
                out = home
                if home:
                    back_t = moved_t = now
            else:
                out = self._escape(tries[1], now - back_t, now < nav.over_t)
            if out:                               # 退开，再重新规划
                f, s, climb = out
            pad.fly(f, yaw, climb, s)
            nav.sent(now, f, s, yaw, climb)
            self.rows.append((ob.t, now, f, s, yaw, climb, nav.i, *nav.s, *nav.z,
                              *((ob.ring.x, ob.ring.y, ob.ring.r) if ob.ring else (np.nan,) * 3),
                              np.nan if ob.compass is None else ob.compass, nav.last_ring == ob.t, nav.tgo, el or np.nan, ob.motion, *nav.line))
            self._live(prof, lim)

    def _live(self, prof, par):
        """给调试页面（viz/）写一份此刻的状态，每秒 10 次；写不成就算了，不能耽误飞。"""
        r = self.rows[-1]
        if r[1] - self.live_t < .04 or self.live_w is not None and self.live_w.is_alive():
            return
        self.live_t = r[1]
        v = [None if x is None or x != x else round(float(x), 3) for x in r]
        nav_analog = bool(getattr(self.nav, "analog", False))
        j = dict(t=time.time(), site=prof.path.stem, ring=int(r[6]), x=v[7], y=v[8], z=v[14], psi=v[9], vx=v[10], vy=v[11], tx=v[12], ty=v[13],
                 tz=v[17], vz=v[15], zl=v[26], analog=nav_analog, keys=v[2:6], timer=v[24], par=par, seen=None if v[20] is None else v[18:21], compass=v[21])

        def write():
            try:
                (self.data / "live.tmp").write_text(json.dumps(j), "utf8")
                (self.data / "live.tmp").replace(self.data / "live.json")
            except OSError:
                pass
        self.live_w = threading.Thread(target=write, daemon=True)
        self.live_w.start()

    @staticmethod
    def _lost(looks, t, since, hurt):
        """环刚才断过、现在又看见了：看不见的那几秒不能算“看着它却没靠近”，从现在起重新计时。
        期间撞过东西的不算：隔着护栏时环本来就时隐时现，照旧换路。"""
        return bool(looks) and t - looks[-1] > SEEN_GAP and not any(u > since for u in hurt)

    @staticmethod
    def _again(nav, tries, now):
        """记下这是同一段里第几次卡住。高度不动：以为“顶着东西按升降不算数”而退回去，118 次里改坏了 105 次。"""
        n = len(nav.pass_log)
        if tries[0] != n:
            tries[:] = [n, 0, float(nav.z[0])]
        tries[1] += 1
        if not getattr(nav, "homed", False) and nav.retreat(now, tries[1]):      # 偏出去老远：沿来路倒回示范线；倒过一次还卡，下一次换别的办法
            nav.homed = True
            return
        nav.homed = False
        since = nav.pass_log[-1][0] if nav.pass_log else -1e9
        if tries[1] in (2, 3) and sum(u > since + .5 for u in getattr(nav, "hurt", ())) >= 6:      # 退过一回，还在同一处撞个不停：短退出不来，直接长退，见 _escape
            tries[1] = 4
        if tries[1] == 1 and nav.over_t < now + 1.:   # 头一次就短退、抬高（同样卡死的，78% 能脱身；光往后退 42%）
            nav.over_t, nav.over_n, nav.over_z = now + 1.5, 1, None
        to = nav.target() if nav.have else nav.pos()
        up = float(nav.z[0] - to[2])
        if nav.high():                            # 已经比环高出一截，再往上只会越爬越远：换成退着往下
            tries[1] += (3 - tries[1]) % 4
            nav.over_t, nav.over_z = now - 2., None
        if tries[1] > 1:
            tries[2] = float(nav.z[0])
            nav.over_z = None
            nav.over_t -= 2.0                     # 规划器也别再往上翻
            if tries[1] % 4 == 2:                 # 这一次专门从上面翻，见 _escape
                g = to[:2] - nav.pos()[:2]      # 环还远就多保持一会：越过去一半路再降，不然又落在同一个屋顶上
                nav.over_t = now + 1.3 + min(4.5, max(1.3, .5 * float(np.hypot(*g)) / 8.))
                nav.over_z = tries[2] + max(1.5, min(3. if tries[1] < 5 else 5., 4.5 - up))

    # ---- 结算 ----
    def menu(self, name):
        """等结算画面的按键提示出现后再按。"""
        t0 = self.src.now()
        while self.src.now() - t0 < 9:
            self.frame()
            if not self.hud.present and self.src.now() - t0 > 1.5:
                break
        self.wait(1.0)
        self.tap(name)

    def restart(self):
        """长按 □ 重开：按住直到画面变灰/变黑为止，不靠固定时长。"""
        for _ in range(3):
            self.pad.neutral()
            self.pad.button("square", True)
            t0, n = self.src.now(), 0
            dull = self.frame().gray              # 眼前的景物本来就灰：变灰说明不了什么，按到变黑，或者按满 3.5 秒
            while self.src.now() - t0 < (3.5 if dull else 4) and n < 3:
                ob = self.frame()
                n = n + 1 if ob.gray and not dull or ob.black else 0
            self.pad.button("square", False)
            if n >= 3 or dull:
                return True
            self.wait(.8)
        return False

    def again(self, race_idx):
        self.restart()

    # ---- 一条赛道反复飞到过 ----
    def run_race(self, site: str, race_idx: int, max_tries: int, countdown: bool) -> bool:
        par = float(BY_ID[site][2][race_idx][1])
        self.easy = race_idx in self.finish_only
        prof = Profile(self.data / "profiles" / f"{site}_{race_idx + 1}.json")
        prof.settle()
        gone = prof._twin()                       # 以前飞过的圈已经能证明哪个环是重复记的：开飞前就删
        if gone is not None:
            self.say(f"  地图里的第 {gone + 1} 个环其实不存在，已删掉")
        self._aligned(prof)
        self._bias(site, prof)
        t0 = self.src.now()
        warm(self.dyn, prof, np.radians(prof.psi0 or 0.), self._early(prof))
        if countdown and self.src.now() - t0 > 2:     # 第一次要编译二十来秒，倒计时早过了
            self.again(race_idx)
        elif countdown:
            self.since = t0
        for k in range(1, max_tries + 1):
            if not self.wait_start(16 if countdown else 600, countdown, prof):
                if countdown:                 # 没等到倒计时，可能按键没吃到
                    self.say("  没等到倒计时，再按一次重试键")
                    self.again(race_idx)
                    continue
                return False
            self.rows, self.move_t = [], self.src.now()
            try:
                res, tm, nav = self.fly_once(par, prof)
                self.cuts = self.cuts + 1 if res == "late" else 0
            except Stop:                      # 中途停止也把认过的环存下来
                if self.nav is not None and self.nav.i > 3:
                    prof.learn(self.nav)
                    prof.save()
                self._save_log(site, race_idx)
                raise
            if res == "map":
                self.say("  录像地图和实际对不上（漏了第一个环，或起跑方向记错），已改好，重新开始")
                self.again(race_idx)
                countdown = True
                continue
            self._save_log(site, race_idx)
            bad = miscount(self.rows, prof.rings)
            if bad:
                nav.split_t = min(nav.split_t, bad[1] - .05)
                nav.legs = {k: v for k, v in nav.legs.items() if k < bad[0]}
                self.say(f"    按手柄震动核对：第 {bad[0] + 1} 环起多数了一个，后面的不拿来学")
            if self.ear:
                self.say(f"    提示音：最近 {len(self.heard)} 次过环对上 {sum(self.heard)} 次 {self.ear.err or ''}")
            seen = race_from_par(site, self.hud.par)
            if seen is not None and seen != race_idx:
                raise RuntimeError(f"画面上的标准时间对应第 {seen + 1} 场，不是第 {race_idx + 1} 场，"
                                   f"请用 --race {seen + 1} 重新启动")
            end = res == "finish"
            if end:
                res = "pass" if tm < par else "slow"
            rows = [q for q in self.rows if q[0] <= getattr(nav, "split_t", 1e18)]      # 后来发现数错了环：从错的那一刻起都不学
            if getattr(nav, "grave", None):       # 坠毁以后位置全是推算出来的，也不学
                rows = [q for q in rows if q[0] <= nav.grave[2] + .3]
            rows = rows if len(rows) > 200 or len(rows) == len(self.rows) else None
            if nav.renum is None and rows:
                prof.try_out(rows)
            if nav.renum is None and rows and not nav.gear:      # 慢飞时偏的和全速不一样，不能拿来修正
                self.ilc.learn(rows)
            prof.after(res, nav, tm, par, finished=end)
            self.say(f"  第 {k} 次：{ {'pass': '通过', 'slow': '飞完了，没到标准时间' if end else '超时', 'crash': '坠毁', 'stuck': '卡住', 'late': '赶不上，提前重开'}[res]}"
                     f"，穿过 {nav.i} 环" + (f"，用时 {tm:.3f}s" if tm else "") + f" / 标准 {par:.0f}s")
            self._jot(k, res, end, nav.i, tm, par)
            if rows:
                prof.small(rows)
                prof.enter(rows)
            if nav.renum is None and rows:
                prof.direct(rows, {k: v for k, v in nav.bends.items() if k < nav.i})
                prof.ruler(rows)
                prof.level(rows)
                self._aligned(prof, rows)
            self._bias(site, prof, True)
            if res == "pass" or end and self.easy:
                return True
            gone = prof.phantom(rows) if rows and nav.renum is None else None
            if gone is not None:
                self.say(f"  地图里的第 {gone + 1} 个环其实不存在，已删掉")
            elif rows:
                prof.lap(rows)
                good = prof.worse() or prof.stalled() and prof.worse(z0=2.) or None      # 学不动了，先看以前是不是更好
                old = prof.back(good) if good else None
                if old:
                    prof = old
                    self._bias(site, prof)
                    self.say(f"  最近几圈明显比第 {good} 圈那会儿差：退回那时学到的，重新来")
            if (self.data / "renew").exists():    # 放一个叫 renew 的空文件，就在两圈之间换新程序
                self.pad.neutral()
                prof.finish()
                (self.data / "renew").unlink(missing_ok=True)
                self.say("  这一圈的数据已存好，换新程序接着飞")
                raise Renew(site)
            if prof.stalled():
                prof.rest = len(prof.hist)            # 下次回来重新数
                prof.finish()
                prof.save()
                self.say("  二十来圈了还是老出错，也不见少：多半是地图有错，先放一放")
                return False
            self._early(prof)
            countdown = True
            if end:
                self.menu("square")
            elif res in ("slow", "stuck", "late"):
                self.restart()
            # crash：游戏会自动黑屏重来，什么都不用按
        return False

    def _jot(self, k, res, end, rings, tm, par):
        """这一圈的结果和飞行记录记在一起，仪表盘直接读，不用拿文字日志对时间。"""
        w = {"pass": "通过", "slow": "飞完了，没到标准时间" if end else "超时", "crash": "坠毁", "stuck": "卡住", "late": "赶不上，提前重开"}
        try:
            with open(self.data / "results.jsonl", "a", encoding="utf8") as f:
                f.write(json.dumps({"lap": self.saved, "try": int(k), "res": w[res], "rings": int(rings), "done": bool(end),
                                    "time": round(float(tm), 3) if tm else None, "par": float(par), "at": round(time.time(), 1)}, ensure_ascii=False) + "\n")
        except Exception as e:
            self.say(f"    结果没记成：{e!r}")

    def _save_log(self, site, race_idx):
        d = self.data / "logs"
        d.mkdir(parents=True, exist_ok=True)
        n = len(list(d.glob(f"{site}_{race_idx + 1}_*.npy")))
        q = [x for x in list(getattr(getattr(self.pad, "g", None), "shakes", ())) if self.rows and x[0] > self.rows[0][0] - 1]
        R = stamp(self.rows, np.array(q, float).reshape(-1, 3))
        self.rows = [tuple(x) for x in R]
        if hasattr(self, "arm"):
            with open(self.data / "ab_height.csv", "a", encoding="utf8") as f:
                f.write(f"{site}_{race_idx + 1},{n},{int(self.arm)}\n")
        np.save(d / f"{site}_{race_idx + 1}_{n:03d}.npy", R)
        self.saved = f"{site}_{race_idx + 1}_{n:03d}"
        d = self.data / "shakes"
        d.mkdir(exist_ok=True)
        np.save(d / f"{site}_{race_idx + 1}_{n:03d}.npy", np.array(q, float).reshape(-1, 3))
        try:                                      # 每次重算的计划：(时刻 环 状态时刻 还要几秒 代价 近处模式 x y 朝向 vx vy) ＋ 按键序列
            L, d = getattr(self.nav, "plan_log", []), self.data / "plans"
            if L:
                d.mkdir(exist_ok=True)
                w = max(len(x[-1]) for x in L)
                np.savez_compressed(d / f"{site}_{race_idx + 1}_{n:03d}.npz", s=np.array([x[:-1] for x in L], float),
                                    p=np.array([np.frombuffer(x[-1].ljust(w, b"\xff"), np.int8) for x in L]))
        except Exception as e:
            self.say(f"    计划没记成：{e!r}")
        if R.ndim == 2 and R.shape[1] > RING:
            self.say(f"    手柄震动：过环 {int(R[:, RING].sum())} 次，程序数了 {self.nav.i} 次；撞 {int((R[:, BUMP] > 0).sum())} 次，其中重撞 {int((R[:, BUMP] >= 95).sum())} 次；撞后重推位置 {self.knocks} 次")

    def run_site(self, site: str, first=0, max_tries=40, countdown=False):
        results = []
        for i in range(first, 3):
            name, par = BY_ID[site][2][i]
            self.say(f"[{BY_ID[site][1]}] 第 {i + 1} 场 {name}"
                     f"（标准 {par // 60}:{par % 60:02d}）")
            ok = self.run_race(site, i, max_tries, countdown)
            results.append(ok)
            if not ok:
                break
            self.menu("cross" if i < 2 else "circle")
            countdown = True
        self.pad.neutral()
        return results

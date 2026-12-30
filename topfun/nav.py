"""定位 + 环位地图 + 轨迹规划。

坐标系：世界系 x 朝北、y 朝东、z 朝上，长度单位是“圆环外半径”。每次比赛起点相同，
所以把起点当原点，环的位置可以跨多次尝试累积下来（见 learn.Profile），越飞越熟。

无人机模型见 Dyn（实机按键脉冲标定）。串流有延迟，规划前先把这段时间推算过去。
键盘映射只有“全推/松开”，而游戏会滤掉很短的点按，所以直接规划“按哪些键、按多久”。
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass

import numpy as np
from numba import njit

from . import sink, tunnel, vert
from .shake import Match
from .dyn import Dyn, advance
from .count import Counter
from .plan import NO_REF, REF, climb as plan_climb, CELL, COMBO, STEP, SUB, TUNE, beam, detour, field, paint, polish, rest_time, trim, detours

from .control import ASPECT, FOCAL, depth, horizon

RAD = math.pi / 180


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


NAN3 = np.full(3, np.nan)
BEAM, DEPTH, LOOK = 450, 20, 6       # 束宽、推几步（每步 0.15 秒）、最多看几个目标点
WZ = 15.                              # 过环时高度误差的权重
RISE, EARLY = 3.5, 1.2              # 航线往后升得比每秒 RISE 还陡，就提前爬，最多比航线高出 EARLY；0 = 不提前
SHORT = .8                           # 要提前爬的段：松手停下来还差一秒后的航线这么多，就不许松手
MORE = 2                              # 代价图比规划目标多画几段
KEEP = .05                            # 新方案要好过旧方案多少秒才换
VMAX = 99.                            # 有示范路线时的限速
HALF = .5                             # 示范路线两边多宽不罚
WD = .3                              # 有示范路线时，偏离走廊的代价
CAP = .2                              # 偏得再远，每飞 1 单位也只罚这么多秒：偏出去就直接朝环飞，别刹车挪回航线
QUICK = False
BACK = 1.6                            # 漏环后最多退多久再穿
VIA, VIAR = .7, .9                    # 示范路线偏离直线多少就设拐点；离拐点多近算经过
SLIP = .07                            # 画面测向的误差（弧度），相邻帧之间还有相关，取大一点
BEHIND = 1.5                         # 目标偏到机头侧后方多少弧度算在身后
SIGHT = True                        # 看得见整个环时，朝它直飞的那一条算空的；自己飞过几圈以后就跟学到的通道走，直飞反而容易离开它
STRAY = 2.5                         # 横着偏出示范线这么远、环又一直看得清：学过的通道离得远，绕回去平均要多花五六秒，照样直飞
SEE = 2., 1.5                         # 漏环回头时，环不在画面里每弧度每秒罚多少；离环多近就不管
PATIENT = True                       # 撞后有耐心：晚点才后退、晚点才认定卡住。False = 以前的阈值（真机对比用）
SLOW, JAM = 5., 2.5 if PATIENT else 1.2      # 比这还慢就是撞停了；停了这么久才后退
# 画面像是只剩转动 / 在原地晃，多久才算卡住、去脱困。
STILL_T, LOITER_T = (1.5, 5.) if PATIENT else (.6, 3.)
SGA, SGB = .035, .15                  # 测距误差：按距离的比例 + 固定
SKIP = True                           # 画面没更新时不当成新的观测
ZN = None                      # 高度：升降速度每根号秒会乱走多少（固定 + 按升降速度的比例）、看得见整个环时画面量的高度误差打几折（贴边被裁掉一截的不打折：近处斜着看会把高差放大）。None = 原来的
QV, QA = 3., 0.                     # 速度的过程噪声（倍数）；观测连着偏一边时再放大多少
GROW = (.45, 4.)                      # 刚换环时环还在“长大”，这么久之内测距只信几分之一
WP = .831                             # 规划时假设转向只有几成力：留出余量，晚了一点也转得过来
NP, SWITCH, HOLD = 3, .03, 3           # 平时细修能用的平移方向（前、前左、前右），换一次平移键罚多少秒，一按至少几格（每格 .05 秒）
TRIM = 10                             # 有真摇杆时，再把摇杆量连续微调几轮
KEYS3 = np.array([-1., 0., 1.])
LEVELS = np.array([-1., -.4, 0., .4, 1.])     # 有真扳机时升降先粗试这几档，再连续微调
POLISH = 6                            # 束搜索之后再细修几轮
WAIT, SURE, SLOWP, SEEK = .35, 35., 5., 1.       # 算着穿过了、方位条却没指下一环：最多等多久；差多少度以内算指着；这之前慢过多少就当没穿过
OFFLINE = 9.                          # 离选定的线多远（或几乎肯定要从环旁边错过）时，细修可以用上收油、侧推、刹车；9 = 不用
RETREAT = 1.8                         # 卡住时偏出示范线这么远，就沿来路倒回去
STUCK = .8                            # 顶着东西多久没动就换高度
IDLE = 1.2                                      # 停着不动又不推前进，最多忍这么久
EASE = 99.                            # 照现在的方向会飞进常撞的地方、而选定的线不经过那里：先收到这个速度，把线跟准再加速；99 = 不收（模拟里每圈慢 18 秒，真机三圈也没少撞，关掉）
BLIND = .8                             # 这么久没看见环，就不许只凭推算的位置判过环，见 _blind
REAR = 100.                          # 方位条说目标偏出机头这么多度，就不信屏幕上下边的小圆点：那是从身后绕过去的，不表示在正上方或正下方；None = 照样信，和以前完全一样
JAMMED = 2.2                         # 过环震动最晚多久才认得出
HITR = .75                           # 规划时离环心多近算穿过（实机 1.15）


def _dseg(p, S):
    """点到一串线段的最近距离。"""
    a, u = S[:, :2], S[:, 2:4] - S[:, :2]
    f = np.clip(((p - a) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
    return float(np.hypot(*(a + f[:, None] * u - p).T).min())


KNOCK, PUSH = ((85, 110), (.73, .34)), .3        # 撞击强度 → 速度剩几成；撞后推力剩几成

class Nav:
    hop = .1
    up = .1              # 贴着环心连线飞：那是设计好的通道，上面可能有屋檐，下面有栏杆

    """一次飞行的状态。rings: 地图 {序号: [x, y, z]}，可以是空的（第一次飞）。"""

    def __init__(self, dyn: Dyn, rings=None, psi0=0.0, tunes=None, conf=None, hits=None, paths=None):
        self.paths = dict(paths or {})            # 每一段干净飞过的路线：{环号: [用时, [[比例, dx, dy], ...]]}
        self.size: dict = {}                      # 各环大小（1 = 常见大小）
        self.stance: dict = {}                    # {段: 以前飞得快的那几圈，进这一段时机头和这一段方向差多少弧度}
        self.book = None                         # 起飞时的地图留一份底，见 _where
        self.counter, self.count_t, self.count_i, self.split_t = Counter(), -1e9, 0, 1e18      # 环号上次核对上的时刻；从哪一刻起数错过
        self.agree_t = -1e9                      # 上次方位条和自己估的方向对得上（或看得见环）是什么时候
        self.risk: dict = {}                      # 沿路各处偏多少有多危险，见 tunnel.danger
        self.shift: dict = {}                     # 每段沿路各处在示范路线上再偏多少，见 tunnel
        self.flight: dict = {}                    # {段: 示范每一刻的 [时刻 沿弦比例 偏x 偏y 朝向]}，见 _leg_ref
        self.refs: dict = {}
        self.routes: dict = {}                    # 示范路线展开后的缓存，见 _route
        self.line = (np.nan,) * 4                 # 此刻升降在跟的高度、预计的高度、有几段用学来的线、沿路走到哪（记日志用）
        self.prog, self.prog_i = 0., -1           # 沿示范路线走了多远、在哪一段
        self.dirt = -1e9                          # 最近一次疑似碰到东西的时刻
        self.legs: dict = {}                      # 本次干净飞过的航段：{环号: 这个环相对上一个环的偏移}
        self.pass_prev = np.zeros(3)
        self.face, self.faced = None, 0           # 方位条和地图矛盾：(时刻, 要转过去看的相对方位)
        self.pend = None                          # 算着已经穿过、等方位条点头：[环号, 从何时起, 是不是按位置算的, 点头几帧, 判定没过, 对着看了几帧]
        self.redos: dict = {}                     # 没穿过、退回去重穿的次数
        self.lift: dict = {}                      # 重穿时换的高度
        self.away = -1e9                          # 在这之前先退开
        self.renum = None                         # 本次从第几环起改过编号（多记或漏记了环）
        self.grid = (-1e9, (-1, 0, (0., 0.)), None)
        self.hits = hits or []                    # 以前撞停的地方：[离得最近的环序号, 相对那个环的 x, y, z]
        self.dips = [h for h in self.hits if h[4] < 0] if sink.ON else []      # 入过水的地方：线要抬高一点，见 sink
        self.verts: dict = {}                     # 老撞、高低分得开的地方：{段: [(沿路多远, 比示范高多少, 往上还是往下)]}，见 vert
        self.grave = None                         # 这次坠毁：(在哪, 是不是沉下去的, 哪一刻)
        self.trail: deque = deque(maxlen=9000)    # (时刻, 位置, 速度)，留住整次飞行
        self.back = False                         # 漏了环，正在退回去
        self.bias, self.old = 0., None            # 测距和预计连着差多少（几倍标准差）；上一帧的环
        self.plan_log: list = []
        self.trace_x = deque(maxlen=160)          # 最近两三秒的（时刻, 状态），见 knock
        self.dv = np.zeros(2)                     # 最近的观测把速度往下拽了多少，见 contact
        self.kicks: list = []
        self.touches: list = []                   # 本次真碰到东西的地方，格式同 hits（没有最后的次数）
        self.touch_t = self.touch0 = 1e9          # 最近一次 / 第一次碰到的时刻
        self.clean = None                         # 第一次碰到之前的地图：之后自己的位置不可信
        self.d = dyn
        self.D = dyn.vec()
        self.q = np.zeros(5)                      # 倾角与转向的内部状态 bf bs af as yb
        self.plan, self.plan_t = None, -1e9       # 正在执行的按键序列（每 0.05 秒一格）和它的起点时刻
        self.gear: dict[int, float] = {}         # 段 → 平移只推几成（没飞熟的地方轻推慢飞），没写的全推
        self.analog, self.U = False, None         # 手柄能不能推一半；连续微调过的方案 [前 侧 转]
        self.key = 1                              # 当前按键组合的编号（1 = 全松）
        self.slow_t = 1e18                       # 最后一次飞得还快是什么时候
        self.key_t = -1e9                        # 现在的平移键是什么时候按下的
        self.yq: deque = deque(maxlen=60)         # 已经排好、还没到时候按的转向键 (时刻, 键)
        self.ukey = self.ykey = 0.0
        self.map = {int(i): np.array(p, float) for i, p in (rings or {}).items()}
        self.known = set(self.map)
        self.conf = dict(conf or {})
        self.tunes = tunes or {}
        self.cmds: deque = deque(maxlen=600)       # (t, f, s, yaw, climb)
        self.i = 0
        self.t = None
        # 状态：x y psi vx vy mx my | z vz zb mz
        self.s = np.zeros(7)
        self.s[2] = self.psi0 = psi0             # 起飞时的朝向
        self.P = np.diag([.05, .05, (2 * RAD) ** 2, .01, .01, 0., 0.])
        self.z = np.zeros(4)
        self.Pz = np.diag([.05, .01, 0., 0.])
        self.have = False
        self.last_ring = -1e9
        self.near_t = -1e9
        self.prev = np.zeros(3)
        self.alt: list = []
        self.flown = {}                           # 有示范的航段这次干净飞过的路线：相对上一环的点列
        self.over_z = None
        self.los = self.los0 = -1e9              # 上次完整看见当前环的时刻、这一回从什么时候起一直看得见
        self.gone = None                          # 亲眼看着从身边过去的上一环：[环号, 最后看到多远, 时刻, 之后飞了多远, 看见远处粉环几次]
        self.saw = None                           # 最后一次看清当前环：[环号, 多远, 时刻, 之后飞了多远]，见 _seek
        self.close = None                         # 亲眼看到离当前环最近的一次：[环号, 距离, 时刻, 之后飞了多远, 看见远处粉环几次]
        self.obs_t = -1e9
        self.points = deque(maxlen=200)          # (时刻, 方位条指着的世界方向)，见 _leapt
        self.strip = deque(maxlen=120)           # 过环后方位条离这一环、离刚穿过那一环各差几度
        self.idle_t, self.go_t = 1e18, -1e9     # 从什么时候起停着不推前进；直接朝目标飞到什么时候
        self.ways, self.ways_t, self.past = None, 0., {}      # 卡住时轮流试的高度；每段以前飞过的位置
        self.over_t, self.over_n = -1e9, 0        # 正在翻越障碍，到什么时候为止
        self.homed = False
        self.looked = -1                          # 哪一段专门倒回去找过环：重新看见就马上对准飞，见 lookback
        self.block: list = []                     # 当前段里直接朝环飞、没过去的位置
        self.clear = 0                            # 当前环连着看清了几帧
        self.dash, self.dashes, self.dash_t = None, [-1, 0], -1e9       # 环就在眼前直接过去：[开始, 上次看见, 上次靠近, 那时多远, 时限]；[第几段, 用了几回]；上回结束的时刻
        self.after = None                         # 刚过环时方位条的方向：[过环时刻, 飞出多远 xy, 对号差几度[], 错一格差几度[]]，见 _slipped
        self.owe, self.slips = None, 0            # 哪一刻有一环没震、凭方位条放行；连着几环的方向都像错了一格
        self.home, self.home_t = [], -1e9         # 正在沿来路倒回示范线，见 retreat
        self.los_i = -1
        self.rise = set()                         # 要提前爬的段，见 _early
        self.hyp, self.hyp_t, self.hyp_bad = {}, -1e9, -1e9          # 该飞第几环：各种假设和方位条差多少
        self.sure: set = set()                    # 方向核实过的航段
        self.fresh = None                         # 刚清清楚楚穿过上一环：[这一段, 时刻, 新环在哪…, 再下一环的方位…, 亲眼看见几次]，见 _bend
        self.bends: dict = {}                     # 飞行中当场改过方向的段：度数
        self.turned, self.turn_t = 0., -1e9       # 刚把朝向改了多少弧度，见 _snap
        self.snaps: list = []                     # 位置纠正记录：(时刻, 当时以为的环, 实际的环, 差多少)
        self.jump = 0
        self.tgo = 9.0
        self.mute = None
        self.sync, self.steps = Match(), deque(maxlen=160)      # 震动和画面对表；最近几秒在哪，见 feel
        self.unsure = None                        # 没震却当成穿过了的环：(下一环号, 过环时刻, 那个环的位置)，见 feel
        self.rung, self.judged, self.heard = [], 0, []      # 听到的过环提示音，见 listen
        self.pass_log: list = []
        self.prov = None
        self.nxt: list = []
        self.nb = None                            # 下一环的世界方位（灰点）(时刻, 弧度)
        self.nudge = None
        self.seen0 = 0
        self.seen = 0                             # 当前目标亲眼看到过几帧
        self.gate, self.odd = None, 0
        self.extra: dict = {}                     # 以前几圈里，第 k 环像是多出来的有几次（只含从没干净飞过的）
        self.twice: set = set()                   # 这一圈里像是多出来的环
        self.blocked = False                      # 该到环了却一直没看到：多半被东西挡住
        self.blocks: dict = {}                    # 环序号 → 被挡次数
        self.miss = self.pas = self.undo = self.over = 0
        self.below = -1e9
        self.ok_t = 0.0                           # 最近一次方位条/圆环与预期相符的时刻
        self.stop_t = 1e9                         # 最近一次还在正常移动的时刻
        self.unp = 0
        self.lost = 0                             # 连续几次“该到却没到”
        self.off_psi: list = []
        self.dbg = None
        if 0 in self.map:
            self._load_target(0)

    # ---- 目标切换 ----
    def _load_target(self, i, pos=None, sig=None):
        if pos is None:
            c = self.conf.get(i, 1)                 # 见过的次数越多越可信
            pos, sig = self.map[i], np.full(3, 4.0 if c == 0 else (2.0 if self.demo(i) else 1.0) if c == 1 else .6 if c == 2 else .35 if c < 5 else .2)     # 录像量出来的段长会差一两个单位；实飞量过几次后中位数能准到 0.1，看见环时该修正的是自己的位置
        self.s[5:7] = pos[:2]
        self.P[5:7, :] = 0
        self.P[:, 5:7] = 0
        self.P[5, 5], self.P[6, 6] = sig[0] ** 2, sig[1] ** 2
        self.z[3] = pos[2]
        self.Pz[3, :] = 0
        self.Pz[:, 3] = 0
        self.Pz[3, 3] = sig[2] ** 2
        self.have = True

    def target(self):
        return np.array([self.s[5], self.s[6], self.z[3]]) if self.have else None

    def pos(self):
        return np.array([self.s[0], self.s[1], self.z[0]])

    def _slipped(self, ob, t, dt):
        """环号是不是多数了一个：过环后 .35 秒里，方位条的方向像地图的下一段，还是像错一格的那一段（见 check.which）。
        连着两环都像错一格，或者之前有一环没震就放行、现在一环像错一格：当场挪回来，位置也跟着挪。"""
        i = self.i
        if self.book is None or not self.pass_log or self.pass_log[-1][1] != i - 1 or not self.demo(i):
            return
        M, tp = self.book[0], self.pass_log[-1][0]
        if any(k not in M for k in (i, i - 1, i - 2)):
            return
        a = self.after
        if a is None or a[0] != tp:
            if t > tp + .15:
                return
            a = self.after = [tp, np.zeros(2), [], []]
        elif a[2] is None:
            return
        a[1] = a[1] + self.s[3:5] * dt
        if t <= tp + .35:
            if ob.compass is not None and abs(ob.compass) < 115:
                h = self.view() + ob.compass * RAD
                for q, d in ((a[2], M[i] - M[i - 1]), (a[3], M[i - 1] - M[i - 2])):
                    q.append(math.degrees(wrap(h - math.atan2(d[1] - a[1][1], d[0] - a[1][0]))))
            return
        x, y = a[2:]
        if self.rung and len(self.rung) >= i - 1:  # 前面的环都震过，只可能是刚过的这个多数了：等它的震动认出来（要 .62 秒）再说
            if len(self.rung) >= i:               # 震的次数够了：一个没多数，是地图这几段的方向不准
                a[2], self.slips, self.owe = None, 0, None
                return
            if t < tp + max(0., self.sync.lag) + .9:
                return
        a[2] = None
        if len(x) < 5:
            return
        x, y = abs(float(np.median(x))), abs(float(np.median(y)))
        if x + 12 < y:
            self.slips, self.owe = 0, None
        elif y + 12 < x:
            self.slips += 1
            if self.slips >= 2 or self.owe is not None:
                self._shift_back(t, a[1])

    def _shift_back(self, t, d):
        """多数了一环：刚穿过的其实是第 i-2 环。d：穿过以后飞出去多远。"""
        k, M = self.i - 1, self.book[0]
        tp = self.pass_log[-1][0]
        bad = self.owe if self.owe is not None else self.pass_log[-min(3, len(self.pass_log))][0]
        self.split_t = min(self.split_t, bad - .05)       # 从那时起的飞行都安错了段，不拿来学
        self.legs = {q: x for q, x in self.legs.items() if any(q == y[1] and y[0] < bad - .05 for y in self.pass_log)}
        self.bends = {q: x for q, x in self.bends.items() if q in self.legs}
        self.map, self.conf, self.known, self.paths, self.tunes = {q: x.copy() for q, x in M.items()}, dict(self.book[1]), set(self.book[2]), *self.book[3:]
        self.pass_log.pop()
        if self.pass_log:
            self.pass_log[-1] = (tp, k - 1, "挪号")
        self.judged = min(self.judged, len(self.pass_log))
        self.i = k
        self.s[:2] = M[k - 1][:2] + d
        self.z[0] = M[k - 1][2]
        self._load_target(k)
        self.prev, self.pass_prev = M[k - 1].copy(), (M[k - 2] if k - 2 in M else M[k - 1]).copy()
        for j, q in ((0, 1.), (1, 1.), (3, 1.), (4, 1.)):
            self.P[j, j] += q
        self.Pz[0, 0] += .5
        self.last_ring = self.ok_t = self.count_t = self.dirt = t
        self.count_i = k
        self.away, self.seen, self.seen0 = -1e9, 1, 0
        self.nxt, self.nb, self.pend, self.unsure, self.gone, self.fresh, self.mute = [], None, None, None, None, None, None
        self.alt, self.hyp, self.hyp_t, self.plan, self.unp, self.face, self.faced = [], {}, t, None, 0, None, 0
        self.owe, self.slips = None, 0
        self.snaps.append((round(t, 2), k + 1, k, -5.))

    def _hasty(self, t):
        """上一环刚过，还不到示范用时的四成又说过了下一环：16 次里手柄 16 次都只震了一次。"""
        return self.sync.n >= 3 and self.demo(self.i) and len(self.pass_log) > 0 and self.pass_log[-1][1] == self.i - 1 \
            and t - self.pass_log[-1][0] < .4 * self.paths[self.i][0]

    def _blind(self, t):
        """蒙着飞了一阵、手柄也没响：位置是推算的，不能凭它说穿过了。5039 次过环里，不到 .7 秒没看见环的误判 .5%，
        .7～1.5 秒的 29%，超过 1.5 秒的 83%。真穿过了手柄马上会响，那时 feel 再算。"""
        q = max(self.last_ring, self.pass_log[-1][0] if self.pass_log else -1e9)
        return self.sync.n >= 3 and t - q > BLIND and not any(abs(u - t) < .8 for u in self.rung[-3:])

    def _advance(self, t, pos=None, sig=None, why=""):
        if why in ("几何", "方位", "到位", "远环") and (self._blind(t) or self._hasty(t)):
            return
        self.near_t, self.pend = -1e9, None
        c = self.close
        self.gone = [*c[:4], 0] if c is not None and c[0] == self.i and t - c[2] < 1. else None
        if self.have and self.seen < 4 and self.i not in self.known:
            # 从没看清过的目标不算数，只把目标换成新的猜测
            if pos is not None:
                self._load_target(self.i, pos, sig)
            return
        self.seen0, self.seen = self.seen, 0
        if self.have:
            here = self.target()
            if self.i in self.known and self.seen0 >= 4:      # 自己的位置会慢慢漂：后面的环跟着整体平移，相对位置不变
                d = here - self.map[self.i]
                if np.linalg.norm(d) < 6:
                    for k in self.known:
                        if k > self.i:
                            self.map[k] = self.map[k] + d
            self.map[self.i] = here
            self.conf[self.i] = self.conf.get(self.i, 0) + 1
            if self.seen0 >= 4 and (self.i == 0 or self.pass_log and self.pass_log[-1][1] == self.i - 1 and self.i - 1 in self.map
                                    and self.dirt < self.pass_log[-1][0] - .2):
                self.legs[self.i] = here - (self.map[self.i - 1] if self.i else 0)
            self._leg(t)
            self.pass_prev, self.prev = self.prev.copy(), self.target()
        else:
            self.prev = self.pos()
        q = self.pass_log[-1][0] if self.pass_log else -1e9
        good = self.gone is not None and self.seen0 >= 6 and t - max(self.dirt, self.turn_t, q) > 1. \
            and self.demo(self.i + 1) and self.i + 1 in self.map and self.i + 1 not in self.sure
        self.fresh = [self.i + 1, t, [], [], 0] if good else None
        self.pass_log.append((t, self.i, why))
        self.gate, self.odd = self.pos(), 0       # 穿环那一刻在哪，见 _extra
        self.i += 1
        self.mute = None
        guess = self._nxt_med()
        self.nxt, self.nb = [], None
        if guess is not None and (pos is None or sig[0] > 5):   # 之前已经看到过这个环
            pos, sig = guess, np.array([2., 2., 1.2])
        if self.i in self.known:
            self._load_target(self.i)
        elif pos is not None:
            self._load_target(self.i, pos, sig)
        else:
            self.have = False

    def _align(self, W, sig, r):
        """看到的环和地图里的当前环对不上：可能地图多记或漏记了环，就地修正后面的编号。"""
        if self.demo(self.i):                     # 地图和路线来自示范，环数不会错：只可能是整体错位，后面的一起平移
            d = np.array(W) - self.map[self.i]
            if np.linalg.norm(d) > 6:             # 差得离谱的是误检，不是定位漂移
                return
            for k in [k for k in self.known if k >= self.i]:
                self.map[k] = self.map[k] + d
            return self._load_target(self.i, W, sig)
        tol = 3.0 + .15 * r
        ks = sorted(k for k in self.known if k >= self.i)
        hit = next((k for k in ks[1:5] if np.linalg.norm(self.map[k] - W) < tol), None)
        if hit is not None or ks and self.i in self.known and self._which(W) == 0:
            self.renum = min(self.i, 1e9 if self.renum is None else self.renum)
        if hit is not None:                       # 多记了 self.i..hit-1
            d = hit - self.i
            for D in (self.map, self.conf):
                for k in ks:
                    if k + d in D:
                        D[k] = D[k + d]
                    else:
                        D.pop(k, None)
            self.known = {k for k in self.known if k in self.map}
        elif ks and self.i in self.known and self._which(W) == 1:
            d = np.array(W) - self.map[self.i]    # 地图从这里起整体错位：后面的一起平移
            for k in ks:
                self.map[k] = self.map[k] + d
        elif ks and self.i in self.known and self._which(W) == 0 and \
                np.linalg.norm(self.map[self.i] - W) > 7 + .15 * r:
            for D in (self.map, self.conf):       # 漏记了一个：后面的整体后移
                for k in reversed(ks):
                    if k in D:
                        D[k + 1] = D[k]
            self.known |= {k + 1 for k in ks}
            self.map[self.i], self.conf[self.i] = np.array(W), 0
        else:
            self.map[self.i] = np.array(W)
        if hit is not None or ks:
            self.tunes = {k: v for k, v in self.tunes.items() if k < self.i}
            self.paths = {k: v for k, v in self.paths.items() if k < self.i}
        self._load_target(self.i, W, sig)

    def _left(self, k, t):
        """第 k 环刚才还亲眼看着就在身边，没飞多远，看到的粉环却在远处：不可能还是它，它已经穿过去了。"""
        c = self.gone
        return c is not None and c[0] == k and c[4] >= 3 and t - c[2] < 6

    def _could(self, k):
        """手柄震过几次就是穿过了几个环：猜的环号离这个数更远，就一定是猜错了。没有震动时不管。"""
        n = len(self.rung)
        if self.sync.n < 3:                       # 表还没对好也有个上限：环只能一个个穿
            return not n or k - n <= max(3, self.i - n)
        return abs(k - n) <= max(1, abs(self.i - n))

    def _where(self, ob, ring, t):
        """撞懵之后可能连飞到第几环都数错，而且错开好几个。用画面里的赛道形状重新认（见 count.py），认出来就改过来。"""
        a, b, v = ob.compass, ob.next_deg, self.view()
        if self.book is None or ring is None or ring.clipped or a is None or b is None or abs(b) > 105 or abs(a - b) < 3:
            return False
        w = self._body(ring, -1)[0]                # 先按常见大小算，各环大小在 add 里再乘
        w = np.array([w[0] * math.cos(v) - w[1] * math.sin(v), w[0] * math.sin(v) + w[1] * math.cos(v), w[2]])
        if not 4 < np.hypot(*w[:2]) < 60:
            return False
        M, i = self.book[0], self.i
        self.counter.add(t, w, v + b * RAD, M, i, self.size, np.array([self.s[3], self.s[4], self.z[1]]))
        one = self.counter.slip()                 # 连着三段都明明白白像隔壁的环：就差一格
        g = (i + one, 9., 9.) if one and 0 <= i + one < len(M) else self.counter.best(i)
        if g is None:
            return False
        k, m, c = g
        if k == i:
            if c > 1.5:
                self.count_t, self.count_i = t, i
            return False
        if m < (3.5 if k > i + 1 else 5.) or c < 2.5 or k < i and len(self.pass_log) < i - k:
            return False
        if not one and k < self.count_i and t - self.count_t < 20:       # 刚才还确认过在第 count_i 环：穿过了的不会变成没穿过
            return False
        self.counter.lean = []
        if not self._could(k):
            return False
        self.snaps.append((round(t, 2), i, k, 301 if one else 300))
        self.split_t = min(self.split_t, self.count_t)
        self.legs = {q: x for q, x in self.legs.items() if any(q == y[1] and y[0] <= self.count_t for y in self.pass_log)}
        self.bends = {q: x for q, x in self.bends.items() if q in self.legs}
        self.map, self.conf, self.known, self.paths, self.tunes = {q: x.copy() for q, x in M.items()}, dict(self.book[1]), set(self.book[2]), *self.book[3:]
        self.clean = self.clean or self.clean_map()
        self.lost, self.blocks = 0, {}
        while self.i < k:
            self.seen, self.dirt = 9, t            # 按穿过算，但这几段量到的不要
            self._load_target(self.i)
            self._advance(t, why="重新认环")
        while self.i > k:
            self._redo(self.map[self.i - 1].copy(), t)
        self._load_target(k)
        d = self.pos() + w * self.size.get(k, 1.) - self.map[k]
        self.s[:2] -= d[:2]
        self.z[0] -= d[2]
        self.s[3:5] *= .5
        for j, q in ((0, 1.), (1, 1.), (3, 9.), (4, 9.)):
            self.P[j, j] += q
        self.last_ring = self.ok_t = self.count_t = self.dirt = t
        self.count_i = k
        self.away, self.seen = -1e9, 1
        self.alt, self.hyp, self.hyp_t, self.plan, self.unp, self.face, self.faced = [], {}, t, None, 0, None, 0
        return True

    def _doubt(self, ob, ring, t, dist):
        """方位条和自己估的方向一直对不上、又看不见环：别再往自己以为的方向顶，先转到方位条指的方向看一眼。"""
        a = ob.compass
        if a is None or not self.have or not self.book is not None:
            return False
        b = math.degrees(wrap(math.atan2(self.s[6] - self.s[1], self.s[5] - self.s[0]) - self.view()))
        bad = abs(b) < 85 if abs(a) >= 125 else abs((a - b + 180) % 360 - 180) > 45
        if ring is not None or not bad or dist < 3 or t - (self.pass_log[-1][0] if self.pass_log else 0) < 1. or t - self.agree_t > 5:
            if not (bad and ring is None and dist >= 3) or t - self.agree_t > 5:
                self.agree_t = t
            return False
        if t - self.agree_t < 1.2:
            return False
        self.face = (t, a * RAD)
        if abs(a) < 20 and t - self.agree_t > 1.6:        # 正对着了还是看不见：照这个方向飞过去
            self._relocate(a * RAD, dist)
            self.face, self.plan, self.agree_t = None, None, t
        return True

    def _pair(self, ob, t):
        """方位条同时指着当前环和下一环，地图又可信：两个方位一对，就知道该飞第几环、自己在哪。返回 True 表示刚改过。"""
        a, b, i, v = ob.compass, ob.next_deg, self.i, self.view()
        if a is None or not self.have or i not in self.map:
            self.hyp = {}
            return False
        off = self._off()
        g = b if b is not None else None if self.nb is None or t - self.nb[0] > 1 else math.degrees(wrap(self.nb[1] - v))
        r = ob.ring if abs(a) < 60 else None      # 灰点常和粉点叠在一起读不到：用刚才读到的
        far = float(np.hypot(1, (r.x - .5) * ASPECT / FOCAL) * depth(r.x, r.y, r.r)) if r is not None and not r.clipped and \
            abs(math.degrees(math.atan((r.x - .5) * ASPECT / FOCAL)) - a) < 8 else None

        def miss(k, m, deg):
            d = m[:2] - self.s[:2]
            p = math.degrees(wrap(math.atan2(d[1], d[0]) - v))
            e = max(0., 100 - abs(p)) if abs(deg) >= 110 else abs((p - deg + 180) % 360 - 180)
            return min(4., e / (9 + math.degrees(math.atan2(1.3, np.linalg.norm(d) + .01))))
        new = {}
        for k in (i - 1, i, i + 1, i + 2):
            if k not in self.map or k != i and not self._could(k) or k > i and self.mute == i or k == i - 1 and (not self.pass_log or self._rang() or t - self.pass_log[-1][0] > 10 or self._left(k, t)):
                continue
            m = self.target() if k == i else self.map[k] + (off if k > i else 0.)
            q = [miss(k, m, a)]
            if g is not None and k + 1 in self.map:
                q.append(miss(k + 1, self.map[k + 1] + off, g))
            if far is not None:                   # 看得见环：大小就是距离
                q.append(min(4., abs(np.linalg.norm(m[:2] - self.s[:2]) - far * self.size.get(k, 1.)) / (1.5 + .15 * far)))
            e = sum(q) / len(q)
            if len(q) < 2 and k != i:
                e = max(e, 1.5)                   # 只有一个方位，不足以换环
            new[k] = .88 * self.hyp.get(k, 1.) + .12 * e
        self.hyp = new
        if t - self.hyp_t < .5 or t - (self.pass_log[-1][0] if self.pass_log else 0) < .25 or new[i] < 1.8:
            self.hyp_bad = t if new[i] < 1.8 else self.hyp_bad
            return False
        k = min(new, key=new.get)
        if k != i and new[k] < .7:
            self.snaps.append((round(t, 2), i, k, round(new[i], 1)))
            self.hyp, self.hyp_t = {}, t
            if k > i:
                while self.i < k:
                    self._advance(t, why="双方位")
            else:
                self._redo(self.map[k].copy(), t)
                self.away = t + BACK if np.linalg.norm(self.map[k][:2] - self.s[:2]) < 3 else -1e9
            self.unp, self.face, self.plan = 0, None, None
            return True
        if t - self.hyp_bad < .5 or b is None or max(abs(a), abs(b)) > 105:
            return False
        best = None                               # 哪个环都对不上：位置错了，用两条方位线求交点
        for k in new:
            if k + 1 not in self.map or k > i and self.mute == i:
                continue
            m, n = self.map[k][:2], self.map[k + 1][:2]
            A = np.array([[math.cos(v + a * RAD), -math.cos(v + b * RAD)], [math.sin(v + a * RAD), -math.sin(v + b * RAD)]])
            if abs(np.linalg.det(A)) < .25:
                continue
            q = np.linalg.solve(A, m - n)
            p = m - q[0] * A[:, 0]
            e = np.linalg.norm(p - self.s[:2])
            if q.min() > .5 and q[0] < 45 and e < 20 and (best is None or e < best[0]):
                best = e, k, p
        if best is None:
            return False
        e, k, p = best
        self.snaps.append((round(t, 2), i, k, round(100 + e, 1)))
        self.hyp, self.hyp_t = {}, t
        if k > i:
            while self.i < k:
                self._advance(t, why="双方位")
        elif k < i:
            self._redo(self.map[k].copy(), t)
            self.away = -1e9
        else:
            self._load_target(i)
        self.s[:2] = p
        for j, q in ((0, 2.), (1, 2.), (3, 9.), (4, 9.)):
            self.P[j, j] += q
        self.alt, self.plan, self.unp, self.face, self.ok_t = [], None, 0, None, t
        return True

    def _bend(self, W, b, t):
        """刚看着穿过上一环、一路没碰没拧：朝向和位置都信得过。这时新环不在地图说的方向上，错的是地图，把后面整个转过去；
        去拧自己的朝向，就会照着错方向往墙上飞。返回 True 表示这一帧先别拿去修正位置。"""
        f = self.fresh
        if f is None:
            return False
        if f[0] != self.i or t - f[1] > .8 or self.dirt > f[1]:
            self.fresh = None
            return False
        o = self.prev[:2]
        u, w = self.target()[:2] - o, W[:2] - o
        a = wrap(math.atan2(w[1], w[0]) - math.atan2(u[1], u[0]))
        if not f[2] and abs(a) < 8 * RAD:
            self.fresh = None                     # 方向没错
            return False
        f[2].append(W)
        f[4] += b is not None
        if self.nb is not None and t - self.nb[0] < .1:
            f[3].append((*self.s[:2], self.nb[1]))
        if len(f[2]) < 5:
            return True
        self.fresh = None
        Q = np.array(f[2])
        m = np.median(Q, 0)
        n, L = float(np.hypot(*(m - self.prev)[:2])), float(np.hypot(*u))
        a = wrap(math.atan2(m[1] - o[1], m[0] - o[0]) - math.atan2(u[1], u[0]))
        if abs(a) < 8 * RAD or n < 6 or not .75 < n / L < 1.35 or np.median(np.hypot(*(Q - m)[:, :2].T)) > .06 * n + .4:
            return False
        i, c, s = self.i, math.cos(a), math.sin(a)
        d = m - self.map[i]
        if i + 1 in self.map:                     # 环数错了也会对不上：转过去以后，再下一环的方位（灰点）也得说得通
            q = (self.map[i + 1] + d)[:2]
            e = [abs(wrap(math.atan2(q[1] - y, q[0] - x) - g)) for x, y, g in f[3]]
            if e and np.median(e) > 14 * RAD or not e and not .87 < n / L < 1.15:
                return False
        if abs(m[2] - self.target()[2]) < 2.5:
            d[2] = 0.                             # 远处的环量不准高低，差得不多就信地图
        for k in [k for k in self.map if k >= i]:
            self.map[k] = self.map[k] + d
        v = self.paths[i]
        self.paths = {**self.paths, i: [[[q[0], q[1] * c - q[2] * s, q[1] * s + q[2] * c, *q[3:]] for q in x] if isinstance(x, list) else x for x in v]}
        if i in self.flight:
            F = np.array(self.flight[i], float)
            F[:, 2:4] = F[:, 2:4] @ np.array([[c, s], [-s, c]])
            self.flight = {**self.flight, i: F}
        self.hits = [h for h in self.hits if h[0] != i]
        self.routes.pop(i, None)
        self.refs.pop(i, None)
        self._load_target(i, self.map[i], np.array([.8 + .05 * n, .8 + .05 * n, 1.]))
        self.bends[i] = round(math.degrees(a), 1)
        self.snaps.append((round(t, 2), i, i, round(300 + abs(math.degrees(a)), 1)))
        self.last_ring = self.ok_t = t
        self.alt, self.plan, self.jump = [], None, 0
        return True

    def _aside(self, deg, t):
        """同 _bend，新环还在画面外：按方位条的方向、地图上的段长估它在哪。"""
        o, p, a = self.prev[:2], self.s[:2], self.view() + deg * RAD
        L, u = float(np.hypot(*(self.target()[:2] - o))), np.array([math.cos(a), math.sin(a)])
        q = p - o
        k = q @ u
        h = k * k - q @ q + L * L
        return h > 0 and self._bend(np.r_[p + (math.sqrt(h) - k) * u, self.target()[2]], None, t)

    def _snap(self, W, b, sg, t, near):
        """地图可信时，看到的环和预计的对不上，错的是自己的位置：可能没穿过上一环，可能被东西挡住了没走那么远。
        在“上一环 / 这一环 / 下一环”里挑最说得通的，把自己的位置改过来。"""
        self.alt = [q for q in self.alt if t - q[0] < .6 and np.linalg.norm(q[1] - W) < .2 * b[0] + 1.5]
        self.alt.append((t, W))
        n, i = len(self.alt), self.i
        if n < 3:
            return
        W = np.median([q[1] for q in self.alt], 0)
        e = {i: np.linalg.norm(W - self.target())}
        if i - 1 in self.map and self.pass_log and not self._rang() and t - self.pass_log[-1][0] < 8 and not self._left(i - 1, t):
            e[i - 1] = np.linalg.norm(W - self.map[i - 1] - self._off() * 0) + .5
        if near and i + 1 in self.map and self.mute != i:
            e[i + 1] = np.linalg.norm(W - self.map[i + 1] - self._off())
        k = min(e, key=e.get)
        if k == i + 1 and e[k] < 6 + .1 * b[0]:
            self._advance(t, why="新环")
            self.last_ring, self.alt = t, []
            return
        if n < 7 or e[k] > 30:
            return
        self.snaps.append((round(t, 2), i, k, round(float(e[k]), 1)))
        if k == i - 1:
            back = self.map[k].copy()
            d = W - back
            self._redo(back, t)
            self.away = t + (.9 if b[0] < 4 else 0.)
        else:
            k, d = i, W - self.target()
            h, w = self.target()[:2] - self.s[:2], W[:2] - self.s[:2]
            a, n, m = wrap(math.atan2(h[1], h[0]) - math.atan2(w[1], w[0])), np.hypot(*h), np.hypot(*w)
            if t - self.turn_t > 3 and n > 6 and abs(a) < .6 and abs(m - n) < .15 * n + 1.5 and n * abs(math.sin(a)) > 1.5:
                self.s[2] += a                    # 远近对、方向不对：半秒里不可能横移这么多，是朝向错了
                self.P[2, 2] += (4 * RAD) ** 2
                self.turned, self.turn_t = a, t
                self.last_ring = self.ok_t = t
                self.alt = []
                return
        self.s[:2] -= d[:2]
        self.z[0] -= d[2]
        self.s[3:5] *= .5
        self.P[0, 0] += 1.
        self.P[1, 1] += 1.
        self.P[3, 3] += 9.
        self.P[4, 4] += 9.
        self.last_ring = self.ok_t = t
        self.alt, self.plan, self.unp, self.face, self.faced = [], None, 0, None, 0

    def _beyond(self, W, b, t):
        """刚才环就在眼前，没飞多远，粉环却跑到远处去了：那只能是下一个环，这一环已经过了。"""
        c, i = self.close, self.i
        if c is None or i + 1 not in self.map or np.hypot(b[0], b[1]) < c[1] + 1.4 * c[3] + 3.5:
            return False
        a, d = np.linalg.norm(W[:2] - self.target()[:2]), W - self.map[i + 1] - self._off()
        n = float(np.linalg.norm(d[:2]))
        if a < 6 or n > a:
            return False
        c[4] += 1
        if c[4] < 3:
            return True
        self.snaps.append((round(t, 2), i, i + 1, round(200 + n, 1)))
        self._advance(t, why="远环")
        if self.fresh is not None and self._bend(W, b, t):    # 地图这一段还没核实过：先看是不是地图错
            return True
        if 1.5 < n < 15:                          # 位置也按看到的这一环摆正
            self.s[:2] -= d[:2]
            for j, q in ((0, 1.), (1, 1.), (3, 4.), (4, 4.)):
                self.P[j, j] += q
        self.ok_t, self.alt, self.plan, self.unp, self.face, self.faced = t, [], None, 0, None, 0
        return True

    def _extra(self, ob, t):
        """刚穿过环，方位条指的却完全不是地图上的这一环，正好是“站在这一环看下一环”的方向：这一环不存在，或者刚才穿的就是它。"""
        i = self.i
        if self.gate is None or not self.pass_log or not .15 < t - self.pass_log[-1][0] < 1.2 or i + 1 not in self.map or not self.demo(i):
            return
        if ob.ring is not None:
            self.odd = 0
            return
        if ob.compass is None:
            return
        v, m = self.target()[:2] - self.s[:2], self.map[i]
        n = self.gate[:2] + self.map[i + 1][:2] - m[:2] - self.s[:2]
        a = self.view() + ob.compass * RAD
        e0, e1 = (abs(wrap(a - math.atan2(q[1], q[0]))) for q in (v, n))
        self.odd = self.odd + 1 if e0 > 45 * RAD and e1 < 15 * RAD and abs(ob.compass) < 125 and np.hypot(*v) > 4 else 0
        if self.odd < 8:
            return
        self.twice.add(i)
        if not self.extra.get(i):                 # 上一个环没穿中时也会这样：头一回只记下来，两圈都这么说才跳
            self.gate = None
            return
        g = self.gate
        self.snaps.append((round(t, 2), i, i + 1, round(300 + e0 / RAD, 1)))
        self._advance(t, why="多环")
        self.s[:2] += self.map[i][:2] - g[:2]
        self.z[0] += self.map[i][2] - g[2]
        for j in (0, 1):
            self.P[j, j] += 2.0
        self.gate, self.ok_t, self.plan = None, t, None

    def _which(self, W):
        """地图和亲眼所见对不上，是哪种错：0 漏记了一环，1 后面整体错位，2 只有这一环记错。看灰点（下一环方位）支持谁。"""
        n, old = self.map.get(self.i + 1), self.map[self.i]
        gap = np.linalg.norm(old - W)
        if n is None:
            return 0 if gap > 14 else 2
        if self.nb is None or self.t - self.nb[0] > 1.0:
            return 1 if gap < 14 else 0
        return int(np.argmin([abs(wrap(math.atan2(*(p - self.s[:2])[::-1]) - self.nb[1]))
                              for p in (old[:2], (n + np.array(W) - old)[:2], n[:2])]))

    # ---- 预测 ----
    def _cmd(self, t):
        for c in reversed(self.cmds):
            if c[0] <= t:
                return c
        return (0., 0., 0., 0., 0.)

    def _inputs(self, t):
        a, b, c = self._cmd(t - self.d.Lh), self._cmd(t - self.d.Ly), self._cmd(t - self.d.Lz)
        y, q = b[3], t - self.d.Ly
        if self.cmds and q > self.cmds[-1][0]:        # 转向比平移见效快，所以是排队晚按的
            for u, v in self.yq:
                if self.cmds[-1][0] < u <= q:
                    y = v
        return a[1], a[2], y, c[4]

    def _full(self):
        return np.concatenate([self.s[:5], self.q, self.z[:3]])

    def view(self):
        return self.s[2]

    def predict(self, t):
        if self.t is None:
            self.t = t
            return
        T = t - self.t
        if T <= 0:
            return
        n = max(1, int(math.ceil(T / .02)))
        dt = T / n
        X = self._full()
        psi = X[2]
        for k in range(n):
            u = self._inputs(self.t + (k + .5) * dt)
            advance(X, *u, self.D, dt)
        self.s[:5], self.q, self.z[:3] = X[:5], X[5:10], X[10:13]
        F = np.eye(7)
        kk = self.d.k if u[0] or u[1] else self.d.kb
        e = math.exp(-kk * T)
        F[0, 3] = F[1, 4] = (1 - e) / kk
        F[3, 3] = F[4, 4] = e
        sp = np.hypot(self.s[3], self.s[4])
        F[3, 2], F[4, 2] = -self.s[4] * .5 * T, self.s[3] * .5 * T
        qv = (2.0 + .15 * sp) ** 2 * T * .25 * (QV + QA * min(1., max(0., abs(self.bias) - .7)))
        w = abs(X[2] - psi) / T
        self.dv *= e * math.exp(-T / .8)
        self.P = F @ self.P @ F.T + np.diag([1e-4, 1e-4, ((.6 + 6 * w) * RAD) ** 2 * T, qv, qv, 0, 0])
        G = np.eye(4)
        G[0, 1] = T
        G[1, 1] = math.exp(-(self.d.kz if u[3] * self.z[1] > 0 else self.d.kzb) * T)
        G[0, 2] = G[2, 0] = G[1, 2] = G[2, 1] = G[2, 2] = 0
        qz = 1. + .35 * abs(self.z[1]) if ZN is None else ZN[0] + ZN[1] * abs(self.z[1])
        self.Pz = G @ self.Pz @ G.T + np.diag([1e-4, qz ** 2 * T, 0, 0])
        self.t = t
        self.trace_x.append((t, self._full()))

    # ---- 更新 ----
    def _upd(self, H, r, R, gate=None):
        S = H @ self.P @ H.T + R
        Si = np.linalg.inv(S)
        if gate is not None and float(r @ Si @ r) > gate:
            return False
        K = self.P @ H.T @ Si
        d = K @ r
        self.s = self.s + d
        self.dv -= d[3:5]
        self.P = (np.eye(7) - K @ H) @ self.P
        self.P = (self.P + self.P.T) / 2
        return True

    def sideslip(self, a, sd):
        """画面量出来的飞行方向（相对机头，弧度）：看不见环时全靠它压住横漂。"""
        c, n = math.cos(self.s[2]), math.sin(self.s[2])
        vx, vy = self.s[3], self.s[4]
        sp = math.hypot(vx, vy)
        if sp < 4 or sd > 6 * RAD:
            return False
        e = wrap(a - (math.atan2(vy, vx) - self.s[2]))
        H = np.zeros((1, 7))
        H[0, 2], H[0, 3], H[0, 4] = -1., -vy / sp ** 2, vx / sp ** 2
        return self._upd(H, np.array([e]), np.array([[(1.5 * sd) ** 2 + SLIP ** 2]]), 25)

    def _body(self, ring, k=None):
        """圆环观测 → 机体系 (前, 右, 上) 与各自标准差。k：第几环（各环大小不全一样）。"""
        a = float(depth(ring.x, ring.y, ring.r)) * self.size.get(self.i if k is None else k, 1.)
        right, up = (ring.x - .5) * ASPECT / FOCAL * a, (horizon(math.hypot(self.s[3], self.s[4])) - ring.y) / FOCAL * a
        ph = self.d.roll * self.q[3]              # 侧倾把画面转了一点，转回来
        right, up = right - ph * up, up + ph * right
        sg = np.array([SGA * a + SGB, .015 * a + .08 + .04 * abs(right), .02 * a + .15 + .04 * abs(up)])
        if self.pass_log and self.t - self.pass_log[-1][0] < GROW[0]:
            sg[0] *= GROW[1]
        self.whole = not ring.clipped
        if ring.clipped:
            sg *= 3
        return np.array([a, right, up]), sg

    def _world(self, b):
        c, s = math.cos(self.view()), math.sin(self.view())
        return np.array([self.s[0] + c * b[0] - s * b[1], self.s[1] + s * b[0] + c * b[1], self.z[0] + b[2]])

    def _ring_update(self, b, sg):
        c, s = math.cos(self.view()), math.sin(self.view())
        dx, dy = self.s[5] - self.s[0], self.s[6] - self.s[1]
        h = np.array([c * dx + s * dy, -s * dx + c * dy])
        H = np.zeros((2, 7))
        H[0, 0], H[0, 1], H[0, 5], H[0, 6] = -c, -s, c, s
        H[1, 0], H[1, 1], H[1, 5], H[1, 6] = s, -c, -s, c
        H[0, 2], H[1, 2] = h[1], -h[0]
        e = b[:2] - h
        n = float(np.clip(e[0] / math.sqrt(H[0] @ self.P @ H[0] + sg[0] ** 2), -4, 4))
        if not self._upd(H, e, np.diag(sg[:2] ** 2), 16):
            self.bias = .7 * self.bias + .3 * n
            return False
        self.bias = .8 * self.bias + .2 * n
        if getattr(self, "whole", False):
            if self.t - self.los > .25 or self.los_i != self.i:
                self.los0, self.los_i = self.t, self.i
            self.los = self.t
        Hz = np.array([-1., 0, 0, 1])
        rz = b[2] - (self.z[3] - self.z[0])
        S = Hz @ self.Pz @ Hz + (ZN[2] * sg[2] if ZN is not None and getattr(self, "whole", False) else sg[2]) ** 2
        self.zbad = 0 if rz * rz / S < 20 else getattr(self, "zbad", 0) + 1
        if self.zbad >= 4:                        # 连着几帧都说高度不对：是地图上这个环的高度记错了
            self.Pz[3, 3] += 4.
            S += 4.
        if rz * rz / S < 20:
            K = self.Pz @ Hz / S
            self.z = self.z + K * rz
            self.Pz = (np.eye(4) - np.outer(K, Hz)) @ self.Pz
        return True

    def rotate(self, a):
        """整个世界系绕起点转 a（第一次飞、读出绝对朝向之后用）。"""
        c, s = math.cos(a), math.sin(a)
        R = np.array([[c, -s], [s, c]])
        for i in (0, 3, 5):
            self.s[i:i + 2] = R @ self.s[i:i + 2]
        self.s[2] += a
        self.psi0 += a
        T = np.eye(7)
        for i in (0, 3, 5):
            T[i:i + 2, i:i + 2] = R
        self.P = T @ self.P @ T.T
        self.paths = {k: [v[0], [[f, *(R @ (x, y)).tolist(), z] for f, x, y, z in v[1]], *v[2:]] for k, v in self.paths.items()}
        for v in self.legs.values():
            v[:2] = R @ v[:2]
        for p in list(self.map.values()) + [self.prev] + self.nxt + list((self.clean or {}).values()):
            p[:2] = R @ p[:2]

    def clean_map(self):
        """眼下可信的地图：穿过的环，加上亲眼看清了的当前目标。"""
        m = {k: p.copy() for k, p in self.map.items()}
        if self.have and self.seen > 3:
            m[self.i] = self.target()
        return m

    def contact(self, t, still=None):
        """有没有真碰到东西。只认两种证据：该飞得快、画面却停了（still = 画面停住的时刻）；
        或者看着环测出来的速度，远低于这些按键本该有的速度。悬停、迷路都不算。"""
        v, w = self.s[3:5], self.s[3:5] + self.dv
        sp, sw = float(np.hypot(*v)), float(np.hypot(*w))
        if still is None and not (sw > 4 and sp < .45 * sw):
            return False
        if abs(t - self.touch_t) > 3.0:           # 蹭着东西的几秒里只算一次
            h = self.crash_spot(t if still is None else still, w)
            if h is not None:
                self.touches.append(h)
            if self.clean is None:
                self.clean, self.touch0 = self.clean_map(), t if still is None else still
        self.touch_t = self.dirt = t
        return True

    def crash_spot(self, at, w=None):
        """at 时刻碰到的位置，记成相对最近那个环的偏移（环的位置每次都会重新对准，绝对坐标会漂）。"""
        past = [(p, v) for t, p, v in self.trail if t <= at + .1]
        if not past or not self.map:
            return None
        p, v = past[-1]
        v = v if w is None else w
        p = p + np.array([*v / (np.linalg.norm(v) + 1e-6) * .5, 0.])           # 东西在机头前面一点
        ks = [k for k in self.map if k <= self.i and self.conf.get(k, 0) + (k == self.i and self.seen > 3) > 0]
        if not ks:
            return None
        k = min(ks, key=lambda k: np.linalg.norm(self.map[k] - p))
        return [int(k), *map(float, p - self.map[k])]

    def _leg(self, t):
        """刚穿过第 self.i 个环：这一段要是没碰到东西，就把飞过的路线记下来，以后照着飞。"""
        k = self.i
        t0 = self.pass_log[-1][0] if self.pass_log else -1e9
        a, b = (self.map[k - 1] if k - 1 in self.map else self.prev)[:2], self.map[k][:2]
        za, zb = (self.map[k - 1] if k - 1 in self.map else self.prev)[2], self.map[k][2]
        pts = [p for u, p, _ in self.trail if t0 <= u <= t]
        if len(pts) < 5 or self.dirt > t0 - .2 or self.pass_log and self.pass_log[-1][1] != k - 1:
            return
        took = t - (t0 if self.pass_log else next(u for u, _, _ in self.trail))
        if self.demo(k):                          # 有高手示范的航段不拿自己的路线去换，只用来慢慢校正，见 Profile.refine
            if took < self.paths[k][0] + .8:
                self.flown[k] = [(p - np.array([*a, za])).tolist() for p in pts]
            return
        if took > np.linalg.norm(b - a) / 5 + 1.5 or k in self.paths and self.paths[k][0] < took:
            return
        out, last = [], None
        for p in pts:
            z, p = p[2], p[:2]
            if last is None or np.linalg.norm(p - last) > 1.0:
                f = float(np.clip((p - a) @ (b - a) / ((b - a) @ (b - a) + 1e-9), 0, 1))
                out.append([f, *(p - a - f * (b - a)).tolist(), float(z - za - f * (zb - za))])
                last = p
        self.paths[k] = [float(took), out]

    def demo(self, k):
        """第 k 段有没有高手示范的路线。"""
        return len(self.paths.get(k, ())) > 2

    def _off(self):
        """当前环的实测位置比地图偏了多少：偏的是自己的定位，示范路线和后面的环都跟着平移。"""
        if not self.demo(self.i) or self.i not in self.map or not self.have:
            return np.zeros(3)
        return np.round((self.target() - self.map[self.i]) * 10) / 10

    def _route(self, k):
        """第 k 段的示范路线：(点列 xyz, 累计路程, 必须经过的拐点的下标)；没有示范返回 None。"""
        v = self.paths.get(k)
        if v is None or len(v) < 3 or k > 0 and k - 1 not in self.map or k not in self.map:
            return None
        o = self._off() if k >= self.i else 0.
        a, b = (self.map[k - 1] if k else np.zeros(3)) + o, self.map[k] + o
        key = (*a, *b)
        c = self.routes.get(k)
        if c is None or c[0] != key:
            q = np.array(v[1], float)
            q = a + q[:, :1] * (b - a) + q[:, 1:]
            w = q = np.vstack([a, q, b])
            q = self._shifted(k, q)
            if self.dips:
                q = sink.raised(q, w, k, sink.place(self.dips, self.map, o if k >= self.i else (0., 0.)), (a, b))
            if k in self.verts:
                q = vert.raised(q, w, self.verts[k], (a, b))
            L = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q[:, :2], axis=0).T))])
            via, st = [], [(0, len(q) - 1)]
            while st:                             # 逐次取离折线最远的点，直到都在 VIA 以内
                i, j = st.pop()
                if j - i < 2:
                    continue
                u = q[j, :2] - q[i, :2]
                w = q[i + 1:j, :2] - q[i, :2]
                f = np.clip(w @ u / (u @ u + 1e-9), 0, 1)
                d = np.hypot(*(w - f[:, None] * u).T)
                m = int(d.argmax())
                if d[m] > VIA:
                    m += i + 1
                    if 1.5 < L[m] < L[-1] - 1.5:
                        via.append(m)
                    st += [(i, m), (m, j)]
            self.routes[k] = c = (key, (q, L, sorted(via)))
        return c[1]

    def _shifted(self, k, q):
        """按学到的通道把示范线逐点挪一挪，见 tunnel。两端和相邻段取中间值，保证接得上。"""
        m, a, b = (self.shift.get(i) for i in (k, k - 1, k + 1))
        if not m:
            return q
        m = np.array(m, float)
        e0 = (m[0, 1:] + np.array(a[-1][1:])) / 2 if a else m[0, 1:]
        e1 = (m[-1, 1:] + np.array(b[0][1:])) / 2 if b else m[-1, 1:]
        f, D = np.r_[0, m[:, 0], 1], np.vstack([e0, m[:, 1:], e1])
        s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q[:, :2], axis=0).T))])
        g = np.unique(np.r_[s, np.arange(0, s[-1], 2.)])        # 点太稀的地方补几个
        q = np.column_stack([np.interp(g, s, c) for c in q.T])
        n = np.gradient(q[:, :2], axis=0)
        n = np.column_stack([-n[:, 1], n[:, 0]]) / (np.hypot(*n.T)[:, None] + 1e-9)
        g = g / (s[-1] + 1e-9)
        if k not in self.risk:                   # 有危险图时左右由规划器自己选
            q[:, :2] += n * np.interp(g, f, D[:, 0])[:, None]
        q[:, 2] += np.interp(g, f, D[:, 1])
        return q

    def _along(self, k, p):
        """位置 p 在第 k 段示范路线上走了多远：只在已走过的附近往前找，绕圈的路线不会认错。"""
        q, L, _ = self._route(k)
        at = self.prog if self.prog_i == k else 0.
        A, u = q[:-1, :2], np.diff(q[:, :2], axis=0)
        f = np.clip(((p - A) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
        d, l = np.hypot(*(A + f[:, None] * u - p).T), L[:-1] + f * np.diff(L)
        d = d + np.where(l < at - 1.5, 9., 0.) + .25 * np.maximum(0, l - at - 4.)
        return float(l[int(d.argmin())])

    def _astray(self, k, s):
        """照现在的速度方向再飞 .6 秒，会不会进到常撞的地方（选定的线本身不经过的才算；两边都窄、线上也常撞的，收油没用）。"""
        C, m = self.risk.get(k), self.shift.get(k)
        if C is None or not m:
            return False
        q, L, _ = self._route(k)
        A, u = q[:-1, :2], np.diff(q[:, :2], axis=0)
        n2, m = (u * u).sum(1) + 1e-9, np.array(m, float)
        for h in (.15, .3, .45, .6):
            p = s[:2] + h * s[3:5]
            f = np.clip(((p - A) * u).sum(1) / n2, 0, 1)
            e = p - A - f[:, None] * u
            j = int((e * e).sum(1).argmin())
            g = L[j] + f[j] * (L[j + 1] - L[j])
            if g > L[-1] - .5:
                return False
            r = float(e[j, 1] * u[j, 0] - e[j, 0] * u[j, 1]) / math.sqrt(n2[j])
            w = float(np.interp(g / (L[-1] + 1e-9), m[:, 0], m[:, 1]))
            a = int(round(g / (L[-1] + 1e-9) * (len(C) - 1)))
            M = C.shape[1] // 2
            x, y = (float(C[a, int(np.clip(round(v / tunnel.DR) + M, 0, C.shape[1] - 1))]) for v in (r, w))
            if abs(r - w) > .5 and x > .3 and x > y + .15:
                return True
        return False

    def _dodge(self, k, now):
        """顶着东西不动：换个高度。通道只管左右，横梁、棚沿、桌面这类要上下躲。
        先去这一带以前干净飞过的高度，没有记录就上下各试一次。返回目标高度。"""
        if self.ways is None:
            z, c = float(self.z[0]), []
            q = self._route(k)
            S = np.asarray(self.past.get(k, []), float)
            if q is not None and len(S):
                q, L, _ = q
                A, u = q[:-1, :2], np.diff(q[:, :2], axis=0)
                f = np.clip(((self.s[:2] - A) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
                e = self.s[:2] - A - f[:, None] * u
                j = int((e * e).sum(1).argmin())
                g = L[j] + f[j] * (L[j + 1] - L[j])
                r = float(e[j, 1] * u[j, 0] - e[j, 0] * u[j, 1]) / (math.hypot(*u[j]) + 1e-9)
                m = np.array(self.shift.get(k) or [[0., 0., 0.]], float)
                x = g / (L[-1] + 1e-9)
                base = float(np.interp(g, L, q[:, 2]) - np.interp(x, m[:, 0], m[:, 2]))      # 样本的高低是相对示范线的
                W = np.exp(-.5 * (((S[:, 0] - g - 1.5) / 1.2) ** 2 + ((S[:, 1] - r) / .6) ** 2))
                for h in np.arange(-1.6, 1.7, .4):
                    K = W * np.exp(-.5 * ((S[:, 2] - h) / .25) ** 2)
                    n = float(K[S[:, 3] == 0].sum())
                    if n > 1.5 and abs(base + h - z) > .35:
                        c.append((float((K.sum() - n + .3) / (K.sum() + 1.)), base + h))
            up = 1. if self.ukey <= 0 else -1.          # 正往上顶就先往下，反过来也一样
            self.ways = [h for _, h in sorted(c)[:1]] + [z + .9 * up, z - .9 * up]
            self.ways_t = now
        return self.ways[int((now - self.ways_t) / .8) % len(self.ways)]

    def _adrift(self, k, s, m, d3):
        """偏得多厉害：离选定的线多远；快到环时，照现在的方向飞过去会离环心多远。"""
        q, L, _ = self._route(k)
        A, u = q[:-1, :2], np.diff(q[:, :2], axis=0)
        f = np.clip(((s[:2] - A) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
        e = float(np.hypot(*(A + f[:, None] * u - s[:2]).T).min())
        v = math.hypot(s[3], s[4])
        if d3 < 7 and v > 4:
            e = max(e, abs((m[0] - s[0]) * s[4] - (m[1] - s[1]) * s[3]) / v)
        return e

    def _segs(self, k, a, b):
        """第 k 段（环 k-1 在 a，环 k 在 b）的走廊：干净飞过就沿那条路线，否则沿直线。"""
        if k not in self.paths:
            return [(*a, *b, 1.0, 0.)]
        r = self._route(k)
        if r is not None:
            return [(*u[:2], *v[:2], HALF, 1.) for u, v in zip(r[0], r[0][1:])]
        q = [a + f * (b - a) + (x, y) for f, x, y, _ in self.paths[k][1]] + [b]
        return [(*u, *v, .7, 1.) for u, v in zip(q, q[1:])]

    def _vias(self, k, at):
        r = self._route(k)
        return [] if r is None else [r[0][j, :2] for j in r[2] if r[1][j] > at + .4]

    def _ahead_vias(self, k, p, m):
        """当前段还没过的拐点。已经偏出航线、拐点又不在去环的方向上，就不要了：绕回去比直接飞慢得多。"""
        r, v = self._route(k), self._vias(k, self.prog)
        if not v or r[1][-1] > 1.4 * np.linalg.norm(r[0][-1, :2] - r[0][0, :2]):       # 示范是绕着大弯过去的，直飞会撞
            return v
        A, u = r[0][:-1, :2], np.diff(r[0][:, :2], axis=0)
        f = np.clip(((p - A) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
        if np.hypot(*(A + f[:, None] * u - p).T).min() < 1.2:
            return v
        d = (m - p) / (np.linalg.norm(m - p) + 1e-6)
        return [q for q in v if (q - p) @ d > .7 * np.linalg.norm(q - p) + .3]

    def _leg_ref(self, k):
        """第 k 段示范的 [x y vx vy 朝向 段内时刻]。环的位置改过，示范跟着转、跟着挪。"""
        F = self.flight.get(k)
        if F is None or k not in self.map or k and k - 1 not in self.map:
            return None
        o = self._off() if k >= self.i else np.zeros(3)
        a, b = ((self.map[k - 1] if k else np.zeros(3)) + o)[:2], (self.map[k] + o)[:2]
        key = (*a, *b)
        c = self.refs.get(k)
        if c is None or c[0] != key:
            u, w = b - a, (F[:, 1] - F[0, 1]) / (F[-1, 1] - F[0, 1] + 1e-9)
            e = np.linspace(0, 1, len(F))[:, None]
            q = a + np.clip(w, -.3, 1.3)[:, None] * u + F[:, 2:4] - (1 - e) * F[0, 2:4] - e * F[-1, 2:4]
            v = np.gradient(q, F[:, 0], axis=0) if len(F) > 2 else np.repeat(u[None] / F[-1, 0], len(F), 0)
            v *= np.minimum(1, 14.7 / (np.hypot(*v.T) + 1e-6))[:, None]
            self.refs[k] = c = key, np.column_stack([q, v, F[:, 4] * RAD + math.atan2(u[1], u[0]), F[:, 0]])
        return c[1]

    def _ref(self, i, way):
        """示范轨迹上从上一环到最后一个目标的一截，第 6 列换成到终点还剩几秒；J[n]…J[n+1] 是飞向第 n 个目标时可以比的范围。"""
        if not self.flight or not REF.any():
            return NO_REF
        Q, J, k, T = [], [0], i, 0.
        for p, _, v in way:
            if v < 0:                             # 路标不单独分段：J 先占位，后面填
                J.append(-1)
                continue
            r = self._leg_ref(k)
            if r is None:
                if k - 1 != max(self.map, default=-9) or not Q:
                    return NO_REF
                e = Q[-1][-1]                     # 过了终点：照原速往前冲
                u = e[2:4] / (np.hypot(*e[2:4]) + 1e-6)
                L = np.linspace(0, 15., 16)
                r = np.column_stack([e[:2] + L[:, None] * u, np.repeat(u[None] * 14.5, 16, 0), np.full(16, e[4]), L / 14.5])
            r = r.copy()
            r[:, 5] += T
            T = r[-1, 5]
            Q.append(r)
            J.append(sum(map(len, Q)) - 1)
            k += 1
        Q = np.vstack(Q)
        Q[:, 5] = T - Q[:, 5]
        for j, (p, _, v) in enumerate(way):
            if v < 0:                             # 路标：范围内离它最近的那一刻
                hi = next(x for x in J[j + 2:] if x >= 0)
                J[j + 1] = J[j] + int(np.hypot(*(Q[J[j]:hi + 1, :2] - p).T).argmin())
        return Q, np.array(J, np.int64)

    def _lanes(self, i, n):
        """从上一段到往后 n 段的示范线，配上各自的危险图；缺一段就不用这种图。"""
        W = []
        if not self.risk:
            return None
        if not hasattr(self, "table"):
            self.row = {k: j for j, k in enumerate(sorted(self.risk))}
            m = max(len(c) for c in self.risk.values())
            self.table = np.array([np.pad(self.risk[k], ((0, m - len(self.risk[k])), (0, 0)), "edge") for k in sorted(self.risk)])
        for k in range(i - 1, i + n):
            r = self._route(k) if k in self.risk else None
            if r is None:
                if k in self.map and k >= i:
                    return None
                continue
            q, e = r[0], (len(self.risk[k]) - 1) * r[1] / r[1][-1]
            W += [(*a[:2], *b[:2], u, v, self.row[k]) for a, b, u, v in zip(q, q[1:], e, e[1:])]
        return np.array(W, float) if W else None

    def _field(self, now, i, way, s, W):
        """航线走廊 + 撞过的地方 → 代价图，隔一会儿或换目标时重算。"""
        key, to = (i, len(W), tuple(W[0])), W[0]
        if now - self.grid[0] < .3 and self.grid[1][:2] == key[:2] and np.hypot(*(W[0] - self.grid[1][2])) < .8:
            return self.grid[2]
        S, a = [(*s[:2], *to, .8, 0.)], way[0]
        for k, b in enumerate(way[1:], i):
            S += self._segs(k, a, b)
            a = b
        if i - 1 in self.map and (i == 1 or i - 2 in self.map):       # 刚过环时还在上一段的尾巴上
            S += self._segs(i - 1, self.map[i - 2][:2] if i > 1 else np.zeros(2), self.map[i - 1][:2])
        S = np.array(S, float)
        lo, hi = np.minimum(S[:, :2].min(0), S[:, 2:4].min(0)) - 5, np.maximum(S[:, :2].max(0), S[:, 2:4].max(0)) + 5
        if (hi - lo).max() > 400 * CELL:          # 几段长的连在一起，图装不下：先保证罩住自己和当前这个环，后面的能装几个装几个
            q = np.array([s[:2], to, *W[1:]])
            for x in (0, 1):
                m = max(j for j in range(2, len(q) + 1) if j == 2 or np.ptp(q[:j, x]) < 400 * CELL - 10)
                lo[x] = max(lo[x], min(q[:m, x].min() - 5, hi[x] - 400 * CELL))
                lo[x] = max(lo[x], q[:m, x].max() + 5 - 400 * CELL)
        n = np.minimum(np.ceil((hi - lo) / CELL), 400).astype(int)
        H = [(*(self.map[h[0]][:2] + h[1:3]), .7 + .3 * min(3, h[4])) for h in self.hits if h[0] in self.map and h[4] >= 0]
        if self.demo(i):                          # 人就是从这条线飞过去的，跟紧它就行；躲旧撞点反而会被推到另一边的柱子上
            H = []
        lanes = self._lanes(i, len(way) - 1) if self.demo(i) else None
        if lanes is not None:
            # 每个目标环各用一张图，只画它前后那几段：几段路线常在同一处上下交叠，
            # 画在一起的话，飞着这一段会被后面某一段的通道勾走
            legs, r = [], 0
            for w in W:
                legs.append(i + r)
                r += r + 1 < len(way) and np.hypot(*(w - way[r + 1])) < .01
            done, L = {}, []
            for k in legs:
                if k not in done:
                    q = [self.row[j] for j in (k - 1, k, k + 1) if j in self.row]
                    m = lanes[np.isin(lanes[:, 6], q)]
                    G = paint(m if len(m) else lanes, self.table, lo[0], lo[1], n[0], n[1], tunnel.TOP, tunnel.DR)      # 走廊外面不能比走廊里的陌生处便宜
                    self._open_end(G, lo, i, W)
                    if SIGHT and k == self.i and self._direct(s):
                        self._sight(G, lo, s)
                    done[k] = G
                L.append(done[k])
            self.grid = (now, key, (detours(np.array(L), W, lo[0], lo[1], self.gear.get(i, 1.) * self.D[2] / self.D[3]), float(lo[0]), float(lo[1])))
            return self.grid[2]
        G = field(S, np.array(H, float).reshape(-1, 3), lo[0], lo[1], n[0], n[1], WD if self.demo(i) else .15, .15, CAP if self.demo(i) else 1.)
        self._open_end(G, lo, i, W)
        self.grid = (now, key, (detour(G, W, lo[0], lo[1], self.gear.get(i, 1.) * self.D[2] / self.D[3]), float(lo[0]), float(lo[1])))
        return self.grid[2]

    def _direct(self, s):
        """现在能不能不管通道、朝看得见的环直飞：还没学出通道，或者已经偏出去很远、环又看清了好一会儿。"""
        if not self.shift:
            return True
        if self.home or self.los_i != self.i or self.t - self.los > .25 or self.los - self.los0 < .25:
            return False
        r = self._route(self.i)
        if r is None:
            return False
        A, u = r[0][:-1, :2], np.diff(r[0][:, :2], axis=0)
        f = np.clip(((s[:2] - A) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
        return float(np.hypot(*(s[:2] - A - f[:, None] * u).T).min()) > STRAY

    def _sight(self, G, lo, s):
        """整个环都看得见，说明中间没有东西挡着：从现在的位置朝它直飞的这一条是空的，不必绕回示范线上去。"""
        a, b = s[:2], self.target()[:2]
        u = b - a
        d = float(np.hypot(*u))
        if self.t - self.los > .25 or d < 3:
            return
        x = lo[0] + CELL * (np.arange(G.shape[0]) + .5)[:, None] - a[0]
        y = lo[1] + CELL * (np.arange(G.shape[1]) + .5)[None, :] - a[1]
        f = np.clip((x * u[0] + y * u[1]) / (d * d), 0, 1)
        e = np.hypot(x - f * u[0], y - f * u[1])
        np.minimum(G, np.where(e < 1., .01 + CAP * np.maximum(0, e - .4), 1e9), out=G)
        c = self.risk.get(self.i)                 # 这一段撞过不少回：多半很窄，自己的位置又没那么准，盯着环飞才不会蹭到
        if c is not None:
            m = c.shape[1] // 2
            if (c[:, m - 7:m + 8].max(1) > .2).mean() > .12:
                G += np.where((f < 1 - 2.5 / d) & (f > 0), .15 * np.clip((e - .4) / .6, 0, 1), 0.)

    def _open_end(self, G, lo, i, W):
        """终点环后面随便飞：示范路线到终点为止，不放开的话“冲过终点”会显得很贵，飞机就停在终点前面不走了。"""
        e = max(self.known, default=-1)
        if e not in self.map or np.hypot(*(W[-1] - self.map[e][:2])) < 1 or len(W) < 2 or np.hypot(*(W[-2] - self.map[e][:2])) > 1:      # 终点还没进规划范围
            return
        a, b = self.map[e][:2], W[-1]
        x = lo[0] + CELL * (np.arange(G.shape[0]) + .5)[:, None]
        y = lo[1] + CELL * (np.arange(G.shape[1]) + .5)[None, :]
        u = np.clip(((x - a[0]) * (b - a)[0] + (y - a[1]) * (b - a)[1]) / ((b - a) @ (b - a)), 0, 1)
        G[np.hypot(x - a[0] - u * (b - a)[0], y - a[1] - u * (b - a)[1]) < 3 * u + .5] = 0.

    def heading_guess(self):
        return math.degrees(self.s[2]) % 360

    def observe(self, ob, psi=None, sd=1.2):
        """ob: 画面识别结果；psi: 绝对朝向(度)或 None；sd: 它的标准差。"""
        t = ob.t
        self.predict(t)
        self.trail.append((t, self.pos(), self.s[3:5].copy()))
        if psi is not None:
            H = np.zeros((1, 7))
            H[0, 2] = 1
            self._upd(H, np.array([wrap(psi * RAD - self.view())]), np.array([[(max(1., sd) * RAD) ** 2]]), 60)
        if psi is not None and sd < 3:
            self._extra(ob, t)
        dist = math.hypot(self.s[5] - self.s[0], self.s[6] - self.s[1]) if self.have else 99.0
        if self.close is not None:
            self.close[3] += float(np.hypot(*self.s[3:5])) * min(.15, max(0., t - self.obs_t))
            if self.close[0] != self.i or t - self.close[2] > 3:
                self.close = None
        if self.saw is not None:
            self.saw[3] += float(np.hypot(*self.s[3:5])) * min(.15, max(0., t - self.obs_t))
        if self.gone is not None:
            self.gone[3] += float(np.hypot(*self.s[3:5])) * min(.15, max(0., t - self.obs_t))
        dt = min(.15, max(0., t - self.obs_t))
        self.obs_t = t
        self._slipped(ob, t, dt)
        if self.have and math.sqrt(dist ** 2 + (self.z[3] - self.z[0]) ** 2) < 3.2:
            self.near_t = t
        near = t - self.near_t < 1.2
        seen_ring = ob.ring is not None

        ring = ob.ring
        cmp_ = ob.compass if ob.compass is not None and abs(ob.compass) < 100 else None
        if ob.compass is not None and abs(ob.compass) >= 100:
            ring = None                           # 方位条说环在身后，画面里的粉色东西就不是环
        if ring is not None:
            b, sg = self._body(ring)
            brg = math.degrees(math.atan2(b[1], b[0]))
            if cmp_ is not None and abs(brg - cmp_) > (9 if b[0] > 4 else 25):
                ring = None                       # 与方位条矛盾：误检
            else:
                c = self.gone
                if c is not None and t > c[2] and np.hypot(b[0], b[1]) > c[1] + 1.4 * c[3] + 3.5:
                    c[4] += 1
        if self.book is None and len(self.paths) > 5 and all(self.demo(k) for k in self.map):
            self.book = {k: np.array(v) for k, v in self.map.items()}, dict(self.conf), set(self.known), self.paths, self.tunes
        if psi is not None and self._where(ob, ring, t) or self.demo(self.i) and self._pair(ob, t):
            return
        if self._wait(ob, t):
            return
        if self._doubt(ob, ring, t, dist):
            return
        turned = ob.compass is not None and self._unpass(ob.compass * RAD, ob.compass, t, seen_ring)
        if ring is not None:
            new = (ring.x, ring.y, ring.r)
            if SKIP and new == self.old:          # 画面没更新，还是上一帧：不是新的证据
                self.last_ring = t
                return
            self.old = new
            W = self._world(b)
            if self.have and not ring.clipped and self._bend(W, b, t):
                self.last_ring = t
                return
            ok = self.have and self._ring_update(b, sg)
            back = self.map.get(self.i - 1)
            if ok:
                self.last_ring, self.jump, self.alt = t, 0, []
                self.ok_t, self.lost = t, 0
                self.saw = [self.i, float(np.hypot(b[0], b[1])), t, 0.]
                if np.hypot(b[0], b[1]) < 4.5:
                    self.close = [self.i, float(np.hypot(b[0], b[1])), t, 0., 0]
                self.seen += 1
                if self.seen in (6, 12, 20) and self.pass_log and self.pass_log[-1][1] == self.i - 1 and \
                        self.dirt < self.pass_log[-1][0] - .2:       # 还没碰到东西就看清了：先记一笔，飞过去之后再用更准的替换
                    self.legs[self.i] = self.target() - self.prev
            elif self.demo(self.i) and self.have and self._beyond(W, b, t):
                self.last_ring = t
            elif self.demo(self.i) and self.have:
                self._snap(W, b, sg, t, near)
            elif back is not None and self.pass_log and not self._rang() and t - self.pass_log[-1][0] < 6 and \
                    np.linalg.norm(W - back) < 2.0 + .12 * b[0] and \
                    np.linalg.norm(back - self.target()) > 5 + .2 * b[0]:
                self.undo += 1                    # 看到的还是上一个环：其实没穿过，退回去
                if self.undo >= 4:
                    self._redo(back.copy(), t)
            else:
                self.alt = [q for q in self.alt if t - q[0] < .6 and np.linalg.norm(q[1] - W) < .2 * b[0] + 1.5]
                self.alt.append((t, W))
                n = len(self.alt)
                far = b[0] > dist + 3 or np.linalg.norm(W - self.target()) > 5 if self.have else True
                sig = np.array([sg[0] + .5] * 2 + [sg[2] + .3])
                if n >= 3 and near and far:
                    self._advance(t, W, sig, "新环")
                    self.last_ring = t
                elif not self.have and n >= 2:
                    self._load_target(self.i, W, sig)
                    self.last_ring = t
                elif n >= 10:
                    self._align(W, sig, b[0])
                    self.last_ring, self.alt = t, []
        elif cmp_ is not None and self.fresh is not None and self.have and self._aside(cmp_, t):
            return
        elif ob.compass is not None and not turned:
            self._vertical(ob, t, dist)
            self._compass(ob.compass, t, dist, near)
            # 已经到环的位置、看不到环也没有“在上/下方”的提示：算穿过
            if self.have and near and dist < 1.6 and ob.marker is None and t - self.below > .5:
                self.over += 1
                if self.over > 14:
                    self.over = 0
                    c = self.view() + ob.compass * RAD
                    if t - self.last_ring > 1.5 and self.i + 1 not in self.known:
                        self._block(ob.compass * RAD, dist)
                        return
                    if self._gone(ob.compass, t):
                        self._advance(t, self.pos() + np.array([14 * math.cos(c), 14 * math.sin(c), 0]),
                                      np.array([9., 9., 4.]), "到位")
            else:
                self.over = 0

        if ob.next_ring is not None and self.i + 1 not in self.known and self.have:
            b, sg = self._body(ob.next_ring, self.i + 1)
            W = self._world(b)
            if np.linalg.norm(W - self.target()) > 4:
                self.nxt = (self.nxt + [W])[-25:]
        # 几何上已经穿过却还没看到新环：下一环位置已知就直接切过去
        if ob.compass is not None and abs(ob.compass) < 115:
            self.points.append((t, self.view() + ob.compass * RAD))
        if ob.compass is not None and self.have and self.i - 1 in self.map:      # 方位条的粉点指着这一环，还是刚穿过的那一环
            self.strip.append((t, self.i, *(abs(math.degrees(wrap(math.atan2(m[1] - self.s[1], m[0] - self.s[0]) - self.view() - ob.compass * RAD)))
                                            for m in (self.target(), self.map[self.i - 1]))))
        if ob.next_deg is not None:
            self.nb = (t, self.view() + ob.next_deg * RAD)
        if self.have and near and (self.i + 1 in self.known or self._nxt_med() is not None):
            d3 = math.sqrt(dist ** 2 + (self.z[3] - self.z[0]) ** 2)
            going = (self.s[5] - self.s[0]) * self.s[3] + (self.s[6] - self.s[1]) * self.s[4]
            if d3 < 1.2 and going < 0 and t - self.ok_t < 1.5 and self._gone(ob.compass, t, True):      # 方位条也得同意，不能盲过
                self._advance(t, why="几何")

    def _gone(self, deg, t, geo=False):
        """真穿过环，方位条当帧就改指下一环（八千多次真过里 97.5%，误判里只有 8%）。没指过去就先记着，等 WAIT 秒再说。"""
        i = self.i
        if not self.demo(i) or i + 1 not in self.known:
            return True
        if deg is None:
            return i not in self.redos
        v, e = self.view(), []
        for m in (self.target(), self.map[i + 1] + self._off()):
            b = math.degrees(wrap(math.atan2(m[1] - self.s[1], m[0] - self.s[0]) - v))
            e.append(max(0., 100 - abs(b)) if abs(deg) >= 110 else abs((b - deg + 180) % 360 - 180))
        ok = e[1] < (25 if i in self.redos else SURE) and e[1] < e[0]
        p = self.pend
        if p is None or p[0] != i:
            if not ok:
                self.pend = [i, t, geo, 0, False, 0]
            return ok
        p[2], p[3] = p[2] or geo, p[3] + 1 if ok else 0
        return p[3] >= 3

    def _wait(self, ob, t):
        """正等方位条点头。返回 True 表示这一帧到此为止。"""
        p = self.pend
        if p is None or p[0] != self.i or t - p[1] > 2.5:
            self.pend = None
            return False
        q = self.pass_log[-1][0] if self.pass_log else -1e9
        u = next((u for u in self.rung[-4:] if abs(u - p[1]) < min(.65, abs(u - q))), None)
        if u is not None:                         # 听见过环提示音了：真穿过了
            self._advance(t, why="声音")
            self.pass_log[-1] = u, *self.pass_log[-1][1:]
            return False
        if ob.compass is None or p[1] == t:
            return False
        if self._gone(ob.compass, t):
            self._advance(t, why="几何" if p[2] else "方位")
            return False
        if p[4]:
            return bool(SEEK) and self._seek(ob, t, p)
        if t - p[1] < WAIT:
            return False
        if self.i in self.redos or min((float(np.hypot(*v)) for q, _, v in self.trail if q > p[1] - 1.5), default=99.) < SLOWP:
            p[4] = True                           # 刚磕碰过、慢下来过：多半是位置算错了，没穿过
        else:
            self._advance(t, why="几何" if p[2] else "方位")
        return False

    def _seek(self, ob, t, p):
        """判定没穿过：自己的位置不可信，转到方位条指的方向去看；看见环就照常对准，正对着还看不见就是贴得太近，退开再穿。"""
        a = ob.compass * RAD
        self.face = None if ob.ring is not None else (t, a)
        p[5] = p[5] + 1 if ob.ring is None and abs(ob.compass) < 50 else 0
        if p[5] < 10:
            return ob.ring is None
        i, m, c, q = self.i, self.target(), self.view() + a, self.saw
        d = q[1] - q[3] if q is not None and q[0] == i and t - q[2] < 8 else 0.
        if d > 3.5:                               # 刚才看着还远，飞过的路又不够：是被东西挡住了视线，不是贴着环
            self.s[0], self.s[1] = m[0] - d * math.cos(c), m[1] - d * math.sin(c)
            self.s[3:5] = 0
            for j in (0, 1, 3, 4):
                self.P[j, j] += 9.
            self.dirt = self.ok_t = t
            self.pend, self.face, self.plan = None, None, None
            return True
        self.s[0], self.s[1] = m[0] - 1.3 * math.cos(c), m[1] - 1.3 * math.sin(c)
        self.s[3:5] = 0
        n = self.redos[i] = self.redos.get(i, 0) + 1
        self.lift[i] = self.LIFTS[(n - 1) % len(self.LIFTS)]
        self._load_target(i, m, np.array([1.2, 1.2, 1.0]))
        self.dirt = self.last_ring = self.ok_t = t
        self.away, self.pend, self.face, self.plan = t + 1.8, None, None, None
        return True

    def _vertical(self, ob, t, dist):
        """屏幕上/下边缘的小圆点：目标在正上方或正下方，说明高度差比估计的大。"""
        k = ob.marker
        if not self.have or k is None or .2 < k[1] < .84 or not .15 < k[0] < .85:
            return
        self.below = t
        if REAR is not None and abs(ob.compass or 0.) > REAR:      # 目标在身后时圆点沿屏幕下边绕：以前当成“在正下方”，估计高度一下抬高两三个单位，接着全力下沉
            self.pas = 0
            return
        dz = self.z[0] - self.z[3]
        want = max(2.6, .75 * min(dist, 6.0)) if k[1] > .5 else -max(2.6, .55 * min(dist, 6.0))
        if dz * want < 0 or abs(dz) < abs(want):
            self.z[0] += .2 * (self.z[3] + want - self.z[0])
            self.Pz[0, 0] = max(self.Pz[0, 0], 1.0)
        self.pas = 0

    def _unpass(self, a, deg, t, seen):
        """刚穿过环，方位条却指着别处：要么其实没穿过，要么地图里下一环的位置记错了。先转过去看清楚再下结论。"""
        back = self.map.get(self.i - 1)
        if back is None or not self.pass_log or self._rang() or t - self.pass_log[-1][0] > 6 or not self.have or self._left(self.i - 1, t):
            self.face = None
            return False
        v = self.view()
        bp = wrap(math.atan2(back[1] - self.s[1], back[0] - self.s[0]) - v)
        bc = wrap(math.atan2(self.s[6] - self.s[1], self.s[5] - self.s[0]) - v)
        bad = abs(bc) < 95 * RAD if abs(deg) >= 125 else abs(wrap(a - bc)) > 35 * RAD      # 方位条到头了，只知道在身后
        self.unp = self.unp + 1 if bad else max(0, self.unp - 2)
        if QUICK and self.demo(self.i) and self.unp >= 5 and t - self.pass_log[-1][0] < 2.5 and np.linalg.norm(back[:2] - self.s[:2]) < 4 \
                and (abs(deg) >= 125 or abs(wrap(a - bc)) > 60 * RAD):
            self._redo(back.copy(), t)            # 地图可信、环就在身边：擦边没算数，直接回头补，不用先转过去看
            self.away, self.unp, self.face, self.plan = t + BACK, 0, None, None
            self.snaps.append((round(t, 2), self.i + 1, self.i, -1.))
            return True
        if self.unp < 9:
            if self.unp == 0:
                self.face = None
            return self.face is not None
        self.face = (t, a)
        if abs(deg) > 50 or seen:
            self.faced = 0
            return True
        self.faced += 1
        if self.faced < 10:
            return True
        # 已经正对着，却看不到环：按方向猜是哪一种
        self.unp, self.face, self.faced = 0, None, 0
        gap, way = float(np.linalg.norm(back[:2] - self.s[:2])), back - self.pass_prev
        if abs(wrap(a - bp)) < 30 * RAD and gap > 1 or gap < 3.5 and abs(wrap(v + a - math.atan2(way[1], way[0]))) < 35 * RAD:
            self._redo(back.copy(), t, v + a)
        elif self.demo(self.i) and self.i in self.map:
            self._load_target(self.i)             # 地图可信，回到地图上的位置
        else:
            c = v + a
            self._load_target(self.i, self.pos() + np.array([14 * math.cos(c), 14 * math.sin(c), 0]), np.array([9., 9., 3.]))
        return True

    LIFTS = (.45, -.25, .8, .1)

    def _rang(self):
        """刚穿过的这一环响过提示音：真穿过了，不用再疑心。"""
        if self.pass_log[-1][2] == "震动":          # 按震动补记的：记的是认出来的时刻，比震的时候晚
            return True
        return bool(self.rung) and any(abs(u - self.pass_log[-1][0]) < .65 for u in self.rung[-4:])

    def listen(self, rings, t):
        """rings：新听到的过环提示音（换算成画面上过环的时刻）。以为穿过了却没响：没穿过，退回去补。
        声音要晚 .8 秒才认得出来，所以只用来核对，不用来提前判。最近的过环大都对不上声音（静音、串流没声音）时不信它。"""
        self.rung += rings
        while self.judged < len(self.pass_log) and t > self.pass_log[self.judged][0] + 1.15:
            tp, i, why = self.pass_log[self.judged]
            self.judged += 1
            ok = any(abs(u - tp) < .65 for u in self.rung)
            trust = len(self.heard) >= 5 and sum(self.heard) >= .75 * len(self.heard)
            self.heard.append(ok)
            back = self.map.get(self.i - 1)
            if ok or not trust or self.judged != len(self.pass_log) or i != self.i - 1 or back is None or self.redos.get(i, 0) >= 2:
                continue
            q = [x[2:] for x in self.strip if x[1] == self.i and x[0] > tp + .1]
            if len(q) >= 5:                      # 粉点已经指着下一环：是提示音听漏了，环真穿过了
                c, b = np.median(q, 0)
                if c < 20 and b > c + 15:
                    self.snaps.append((round(t, 2), self.i, self.i, -8.))
                    continue
            self._redo(back.copy(), t)
            self.mute = self.i                    # 没响就是没过：之后不许只凭画面里的远环往下跳，要真飞过去
            self.away, self.unp, self.face, self.plan = t + BACK, 0, None, None
            self.snaps.append((round(t, 2), self.i + 1, self.i, -9.))

    def _leapt(self, u):
        """u 那一刻方位条是不是换了目标：指向突然跳开 30 度以上，跳完正好指着地图的下一段。普通撞击里跳这么多的只有 2.6%，真过环有 57%。"""
        a = [b for w, b in self.points if u - .6 < w < u - .1]
        c = [b for w, b in self.points if u + .1 < w < u + .6]
        if len(a) < 4 or len(c) < 4 or self.i not in self.map or self.i + 1 not in self.map:
            return False
        mid = lambda q: q[-1] + float(np.median([wrap(x - q[-1]) for x in q]))
        d = self.map[self.i + 1] - self.map[self.i]
        return abs(wrap(mid(c) - mid(a))) > 30 * RAD and abs(wrap(mid(c) - math.atan2(d[1], d[0]))) < 40 * RAD

    def feel(self, rings, t):
        """rings：新认出的过环震动（见 shake.py）。游戏亲口说穿没穿过：没震的退回去补，震了没数的补上。"""
        self.steps.append((t, self.s[0], self.s[1], self.i, *(self.s[5:7] if self.have else (1e9, 1e9))))
        for u in rings:
            if self.rung and u - self.sync.lag - self.rung[-1] < .75:      # 挨得太近：是撞击混进来的，不是又一个环
                continue
            if self.sync.add(u, [p[0] for p in self.pass_log]) is None and self.i in self.map and self.sync.n >= 1:
                g = self.target() if self.have else self.map[self.i]
                q = [min(math.hypot(x - g[0], y - g[1]), math.hypot(x - a, y - b) if k == self.i else 99.)     # 认出来要 .6 秒，这期间目标可能已经被挪走：按当时的目标也算
                     for w, x, y, k, a, b in self.steps if abs(w - u + self.sync.lag) < .6]
                lost = not (q and min(q) < 5.)
                if not lost or self._leapt(u - self.sync.lag):     # 当时确实就在这个环跟前；或者自己位置丢了，但方位条同时换了目标
                    self.snaps.append((round(t, 2), self.i, self.i + 1, -7.))
                    if lost:                      # 那一刻人就在环里：位置丢了正好校回来
                        at = min(self.steps, key=lambda x: abs(x[0] - u + self.sync.lag))
                        m = self.map[self.i]
                        self.s[0] += m[0] - at[1]
                        self.s[1] += m[1] - at[2]
                        self.z[0] = m[2]
                    self._load_target(self.i)
                    self.seen, self.dirt = 9, t   # 按穿过算，这一段量到的不要
                    self._advance(t, why="震动")
                    self.sync.done.append(t)
            self.rung.append(u - self.sync.lag)
        if self.unsure:                           # 没震、只凭方位条放行的：真穿过了，几秒里总该到下一环；一直没到就是放错了，退回去补
            k, tp, b = self.unsure
            if self.i != k or self.rung and self.rung[-1] > tp + .3:
                self.unsure = None
            elif t > tp + max(5., 2. * (self.paths[k][0] if self.demo(k) else 2.) + 1.5):
                self.unsure = None
                if self.seen >= 4 and self.have:  # 这几秒看见的“下一环”其实就是没穿过的这个：位置跟着它错开了一格，一起挪回来
                    d = b - self.target()
                    self.s[:2] += d[:2]
                    self.z[0] += d[2]
                self._redo(b, t)
                self.mute = self.i
                self.away, self.unp, self.face, self.plan = t + BACK, 0, None, None
                self.snaps.append((round(t, 2), self.i + 1, self.i, -6.))
                return
        if not self.pass_log or self.pass_log[-1][1] != self.i - 1 or not self.sync.silent(self.pass_log[-1][0], t):
            return
        back = self.map.get(self.i - 1)
        if back is None or self.redos.get(self.i - 1, 0) >= 3:
            return
        tp = self.pass_log[-1][0]
        q = [x[2:] for x in self.strip if x[1] == self.i and x[0] > tp + .1]
        c, b = np.median(q, 0) if len(q) >= 5 else (99., 0.)
        if c < 20 and b > c + 15:                 # 方位条已经指着下一环：真穿过了，是震动堵在串流里还没到
            self.sync.done.append(tp)
            self.owe = tp
            self.unsure = self.i, tp, back.copy()
            self.snaps.append((round(t, 2), self.i, self.i, -8.))
            return
        if t < tp + JAMMED:                       # 分不清：延迟会突然从 0 跳到 1 秒，按最晚的等
            return
        self._redo(back.copy(), t)
        self.mute = self.i
        self.away, self.unp, self.face, self.plan = t + BACK, 0, None, None
        self.snaps.append((round(t, 2), self.i + 1, self.i, -9.))

    def _redo(self, back, t, c=None):
        """其实没穿过：退回到上一个环，先退开几步，换个高度再穿。"""
        self.i -= 1
        i = self.i
        self.legs.pop(i, None)
        if not self.demo(i):
            self.paths.pop(i, None)
        self.conf[i] = max(0, self.conf.get(i, 1) - 1)
        self.pass_log.pop()
        self.judged = min(self.judged, len(self.pass_log))
        self.nxt, self.nb = [self.target()] * 4 if i + 1 not in self.known else [], None
        if c is not None:
            self.s[0], self.s[1] = back[0] - 1.3 * math.cos(c), back[1] - 1.3 * math.sin(c)
            self.s[3:5] = 0
        self._load_target(i, back, np.array([1.2, 1.2, 1.0]))
        n = self.redos[i] = self.redos.get(i, 0) + 1
        self.lift[i] = self.LIFTS[(n - 1) % len(self.LIFTS)]
        self.prev = self.pass_prev.copy()
        self.seen, self.undo, self.dirt = 4, 0, t
        self.last_ring = self.ok_t = t
        self.near_t = -1e9
        self.away = t + 1.8

    def _block(self, a, dist):
        if self.clean is None:
            self.clean = self.clean_map()
        self.blocked = True
        self.blocks[self.i] = self.blocks.get(self.i, 0) + 1
        self.lost += 1
        if self.lost >= 2 and self.i in self.known and (self.i or not self.flight):      # 还没过第一个环：一丢就整张图都没了
            # 连着两次对不上：后面的地图和自己的位置对不起来了，改回边看边飞
            self.known = {k for k in self.known if k < self.i}
            for D in (self.map, self.conf):
                for k in [k for k in D if k >= self.i]:
                    D.pop(k)
            # 路线是相对地图记的，地图没了就不能再当有示范（tunes 和档案共用一份，不能原地删）
            self.paths = {k: v for k, v in self.paths.items() if k < self.i}
            self.tunes = {k: v for k, v in self.tunes.items() if k < self.i}
            self.seen = 0
            c = self.view() + a
            self._load_target(self.i, self.pos() + np.array([14 * math.cos(c), 14 * math.sin(c), 0]),
                              np.array([9., 9., 4.]))
            return
        self._relocate(a, dist)

    def aim(self, ob):
        """按地图和自己的位置，环应该在哪个方位；减去方位条读数就是朝向。返回 (度, 标准差) 或 None。"""
        if ob.compass is None or abs(ob.compass) > 100 or not self.have or not self.demo(self.i):
            return None
        d = self.target()[:2] - self.s[:2]
        n = float(np.hypot(*d))
        if n < 4:
            return None
        return math.degrees(math.atan2(d[1], d[0])) - ob.compass, 4 + 86 / n

    def drift(self, k):
        """光是自己在移动，第 k 个环的方位每秒会变多少度（往右为正）；离得太近、方位变得又快又不准时返回 None。"""
        if not self.have:
            return 0.
        if k == self.i:
            d = self.target()[:2] - self.s[:2]
        elif k in self.map:
            d = (self.map[k] + self._off())[:2] - self.s[:2]
        else:
            return 0.
        n2 = float(d @ d)
        return math.degrees((d[1] * self.s[3] - d[0] * self.s[4]) / n2) if n2 > 9 else None

    def heading_check(self, psi):
        """不带先验读出来的可靠朝向；一直和自己的对不上就直接改过来。"""
        e = wrap(psi * RAD - self.view())
        if abs(e) < 10 * RAD:
            self.off_psi = []
            return
        self.off_psi = [x for x in self.off_psi[-7:] if abs(wrap(x - e)) < 5 * RAD] + [e]
        if len(self.off_psi) >= 6:
            self.s[2] += float(np.median(self.off_psi))
            self.P[2, 2] += (3 * RAD) ** 2
            self.off_psi = []

    def kick(self, a):
        """机头被撞偏了 a 弧度：朝向直接改过来，速度也不再可信。"""
        self.s[2] += a
        self.P[2, 2] += (.2 * a) ** 2
        for i in (3, 4):
            self.P[i, i] += min(16., (20 * a) ** 2)
        self.kicks = [k for k in self.kicks if self.t - k[0] < .5] + [(self.t, a)]
        if abs(sum(k[1] for k in self.kicks)) > 12 * RAD:
            self.dirt = self.t
        if abs(sum(k[1] for k in self.kicks)) > 25 * RAD:       # 半秒里被拧过去这么多：只能是撞的
            self.contact(self.t, self.kicks[0][0])

    def wall(self, still, now):
        """看着画面发现从 still 起就没再往前走：位置退回那一刻，然后退一点、翻过去。"""
        p = next((p for t, p, _ in reversed(self.trail) if t <= still), None)
        self.contact(self.t, still)
        self.bump()
        if p is not None and self.t - self.last_ring > .3:       # 刚看着环对准过的话位置本来就准，退回去反而错
            self.s[:2] = p[:2]
        self.over_n = self.over_n + 1 if now - self.over_t < 5 else 1
        self.over_t = now + 1.5
        r, q = self._route(self.i), np.array([*self.s[:2], self.z[0]])       # 偏离示范路线以后撞停的，才需要从上面翻过去
        off = r is None or float(np.linalg.norm((r[0] - q) * (1, 1, 1.5), axis=1).min()) > 2.2
        self.over_z = float(self.z[0]) + min(1.2 * min(3, self.over_n), max(0., 4.5 - float(self.z[0] - self.z[3])) if self.have else 9.) if off else None
        self.snaps.append((round(self.t, 2), self.i, self.i, -9.))

    def high(self):
        """已经比目标环高出一大截：再往上翻只会越爬越高，环落到镜头底下看不见，就悬在半空了。"""
        return self.have and self.z[0] - self.z[3] > (2.5 if self.t - self.last_ring < 1. else 4.)

    def _offline(self, p):
        """位置 p 离当前段示范路线多远（高低也算）；没有路线返回 None。"""
        r = self._route(self.i)
        if r is None:
            return None
        A, u = r[0][:-1], np.diff(r[0], axis=0)
        f = np.clip(((p - A) * u).sum(1) / ((u * u).sum(1) + 1e-9), 0, 1)
        return float(np.linalg.norm(p - A - f[:, None] * u, axis=1).min())

    def retreat(self, now, n=1):
        """偏出路线老远还卡住了（钻到护栏、围网后面）：沿自己飞进来的路倒回路线上，再重新往前飞。
        n：同一段第几次卡。再卡就偏得少也倒，而且倒得更远，不然又从同一根栏杆跟前出发。
        来路是刚飞过的，一定通；原地上翻、左右挪，偏 2.5 以上时只有一两成能出来。"""
        here = np.array(self.pos(), float)
        off = self._offline(here)
        again = n % 4 == 3                        # 第三次还卡在同一段：多半是没进门洞、隔着玻璃看见了环。退到上一环之前，按示范的高度重新进
        if self.high() and not again:             # 只要降下来就行，不用倒着走
            return False
        if off is None or not again and off < (RETREAT if n < 2 else RETREAT / 2) or not self.pass_log:
            return False
        way, since = [here], self.pass_log[-1][0]
        if again and self.i - 1 in self.map:
            return self._restart(now, here)
        best, end = .5 * off, 0
        for u, p, _ in reversed(self.trail):
            if u < since:
                break
            p = np.array(p, float)
            if np.linalg.norm(p - way[-1]) <= .8:
                continue
            q = np.linalg.norm(np.array(way) - p, axis=1) < .8      # 又回到来过的地方：中间那圈不用再绕
            if q.any():
                way = way[:max(1, int(q.argmax()))]
                end = min(end, len(way))
                if end == len(way):                # 选好的终点也在绕掉的那圈里
                    best, end = .5 * off, 0
            way.append(p)
            e = self._offline(p)
            if e < max(best, .7):                  # 已经在线上的，越靠后越好
                best, end = e, len(way)
            if e < .7 and np.linalg.norm(p - here) > min(6., 2. * n - 2.):
                break
        way = way[:end]
        if len(way) < 3:
            return False
        self.home, self.home_t = way[1:], now + min(6.5, 1.5 + .3 * len(way))
        self.over_t, self.over_z, self.plan = now - 2., None, None
        return True

    def lookback(self, now, seen_t, hit_t):
        """顶着东西连撞、环又被挡住了：沿来路倒回上次还看得见环的地方，从那儿再对准飞。
        看得见时撞完中位 4 秒能过环，看不见时一半 25 秒都过不去。seen_t：这一段里上次看见环的时刻；hit_t：开始连撞的时刻，那以后估的位置是顶着东西空转出来的，不算来路。"""
        here = np.array(self.pos(), float)
        way, self.looked = [here], self.i
        for u, p, _ in reversed(self.trail):
            if self.pass_log and u < self.pass_log[-1][0] or len(way) > 40:
                break
            if u > hit_t:
                continue
            p = np.array(p, float)
            if np.linalg.norm(p - way[-1]) > .8:
                way.append(p)
            if u < seen_t - .3 and np.linalg.norm(p - here) > 1.5:
                break
        if len(way) < 2:
            return False
        self.home, self.home_t = way[1:], now + min(6.5, 1.5 + .3 * len(way))
        self.over_t, self.over_z, self.plan = now - 2., None, None
        return True

    def _restart(self, now, here):
        """回到上一环跟前重新开始这一段：先沿示范线倒回上一环，再沿穿环前的来路多退两步。"""
        o, gate = self._off(), self.map[self.i - 1] + self._off()
        r, way = self._route(self.i), [here]
        if r is not None:                         # 沿示范线往回，从离自己最近的那一点起
            j = int(np.argmin(np.linalg.norm(r[0] - here, axis=1)))
            way += [np.array(p, float) for p in r[0][j::-1][::2]]
        way.append(np.array(gate, float))
        t0, last = self.pass_log[-1][0], way[-1]
        for u, p, _ in reversed(self.trail):
            if u < t0 - 1.2 or np.linalg.norm(last - gate) > 3.5:
                break
            if u < t0 and np.linalg.norm(np.array(p, float) + o - last) > .8:
                last = np.array(p, float) + o
                way.append(last)
        self.home, self.home_t = way[1:], now + min(8., 2. + .3 * len(way))
        self.over_t, self.over_z, self.plan = now - 2., None, None
        return True

    def retrace(self, now):
        """正在沿来路倒回去：返回（前, 侧, 升）；到了或者超时返回 None。"""
        if not self.home:
            return None
        s = self._ahead(now)["h"]
        p = np.array([s[0], s[1], s[10]])
        while self.home and np.linalg.norm(self.home[0] - p) < (1.6 if len(self.home) > 1 else .9):
            self.home.pop(0)
        if not self.home or now > self.home_t:
            self.home, self.plan, self.prog, self.prog_i = [], None, 0., -1      # 回到线上了：进度也从这里重新算
            return None
        d = self.home[0] - p
        a, n = math.atan2(d[1], d[0]) - s[2], math.hypot(d[0], d[1])
        g = min(1., n / 1.5)
        return g * math.cos(a), g * math.sin(a), float(np.clip(d[2] / .8, -1, 1)) if abs(d[2]) > .3 else 0.

    def homing(self, now, seen, dist):
        """这一段早该飞完了、环就在眼前看得清清楚楚：直接对准飞过去（前, 侧, 转, 升），别再后退、绕路。
        第一圈撞歪以后，环完整地摆在眼前（有时隔着十几个单位的空水面）却倒着走，一段能白绕十几秒。撞着东西、推不动、到点还没过去就作罢，换原来的脱困办法。
        seen：这一帧认准了当前环；dist：画面量的远近。"""
        t0 = self.pass_log[-1][0] if self.pass_log else None
        hit = max((u for u in getattr(self, "hurt", ())), default=-1e9)
        if self.dash and (t0 is None or self.dashes[0] != self.i or hit > self.dash[0] + .1 or now - self.dash[0] > self.dash[4]
                          or now - self.dash[1] > .9 or now - self.dash[2] > 1.5):
            self.block.append(np.array(self.pos(), float))      # 从这儿过不去：挪开之前别再这么来。换到开阔处就再试
            self.dash, self.dash_t = None, now
            self.plan = None
        if t0 is None or not self.have or self.i not in self.map:
            return None
        P = self._ahead(now)
        s, T = P["h"], self.target()
        d, dz, vz = T[:2] - np.array([s[0], s[1]]), float(T[2] - P["z"][10]), float(P["z"][11])
        r, a = math.hypot(*d), wrap(math.atan2(d[1], d[0]) - s[2])
        if self.dash is None:
            due = 1.6 * (self.paths[self.i][0] if self.demo(self.i) else 2.) + 1.
            if self.dashes[0] != self.i:
                self.dashes, self.block = [self.i, 0], []
            self.clear = 0 if not seen else self.clear + 1       # 远处的要连着看清一会儿：真没东西挡着
            if not seen or dist > 22 or r > 26 or dist > 9 and self.clear < (4 if self.looked == self.i else 12) or abs(a) > 55 * RAD or now - t0 < due or now - hit < .8 or now - self.dash_t < 1.5 or self.dashes[1] >= 8 \
                    or any(np.linalg.norm(b - self.pos()) < 2.5 for b in self.block):
                return None
            if (s[3] * d[0] + s[4] * d[1]) / max(r, .3) > max(3., min(6., .6 * r)):      # 本来就在朝环飞，一两秒就到：不接管，免得拖慢
                return None
            self.dash = [now, now, now + .6, dist, max(4., 2.5 + dist / 5.)]    # 起步、掉头要一点时间
            self.dashes[1] += 1
            self.home, self.homed, self.over_t, self.over_z = [], False, now - 2., None
        if seen:
            self.dash[1] = now
            if dist < self.dash[3] - .4:              # 画面里真的近了才算在走；自己估的速度顶着墙也有 2
                self.dash[2:4] = now, dist
        # 先把高低对齐再冲：剩下的时间不够升降就慢点
        go = min(8., 2.5 + .8 * r)
        if abs(dz) > .35:
            go = min(go, max(.6, 3. * (r - 1.) / abs(dz)))
        u = d / max(r, .3)
        e = np.array([u[0] * go - s[3], u[1] * go - s[4]]) / 5. + u * go / 14.8
        c, n = math.cos(s[2]), math.sin(s[2])
        f, q = float(np.clip(e[0] * c + e[1] * n, -1, 1)), float(np.clip(-e[0] * n + e[1] * c, -1, 1))
        return f, q, float(np.clip(a / (25 * RAD), -1, 1)) if r > 1.5 else 0., float(np.clip((2.2 * dz - vz) / 2.5, -1, 1))

    def bump(self):
        """撞停了：速度清零、位置放宽，等下一眼看到环再重新对准。"""
        self.s[3:5] = 0
        self.z[1] = 0
        for i, v in ((0, 6.), (1, 6.), (3, 9.), (4, 9.)):
            self.P[i, i] += v
        self.Pz[0, 0] += 2.0
        self.plan = None

    def knock(self, u, hit):
        """手柄说 u 时刻撞了一下（强度 hit）：撞得越重剩的速度越少，推力也要重新顶上来。
        震动晚大半秒才认得准，所以从撞的那一刻重推到现在，把差的那截补上；撞后看见过环的，位置已经自己纠正了，不动。"""
        X = next((x for t, x in reversed(self.trace_x) if t <= u), None)
        if X is None or self.t is None or not 0 < self.t - u < 2. or self.last_ring > u + .05 or np.hypot(*X[3:5]) < 4:
            return False
        c, A, B, t = float(np.interp(hit, *KNOCK)), X.copy(), X.copy(), u
        B[3:5] *= c
        B[5:9] *= PUSH
        while t < self.t - 1e-6:
            dt = min(.02, self.t - t)
            for Z in (A, B):
                advance(Z, *self._inputs(t + dt / 2), self.D, dt)
            t += dt
        d = (B - A)[[0, 1, 3, 4]]
        self.s[[0, 1, 3, 4]] += d
        self.q[:4] += (B - A)[5:9]
        for k, v in zip((0, 1, 3, 4), d):
            self.P[k, k] += (.5 * v) ** 2 + .3       # 到底剩多少差别很大：一看见环就尽快听环的
        self.plan = None
        return True

    def _relocate(self, a, dist):
        """环的位置可信、自己的位置不可信（多半是被东西挡住了）：按方位把自己挪回去。"""
        c, d = self.view() + a, (2.2 if self.t - self.below < .5 else float(np.clip(dist, 7, 14)))
        self.s[0], self.s[1] = self.s[5] - d * math.cos(c), self.s[6] - d * math.sin(c)
        self.s[3:5] = 0
        for i, v in ((0, 25.), (1, 25.), (3, 4.), (4, 4.)):
            self.P[i, :] = 0
            self.P[:, i] = 0
            self.P[i, i] = v
        self.Pz[0, :] = 0
        self.Pz[:, 0] = 0
        self.Pz[0, 0] = 4.0

    def _compass(self, deg, t, dist, near):
        """只有方位的观测；也用来尽早发现目标已经换成下一个环。"""
        a = deg * RAD
        if self.have and near and dist > 1.4 and abs(deg) < 128:
            # 目标点指的已经不是这个环了：刚穿过去
            b = wrap(math.atan2(self.s[6] - self.s[1], self.s[5] - self.s[0]) - self.view())
            tol = max(18 * RAD, math.atan2(1.3, dist))
            self.pas = self.pas + 1 if abs(wrap(a - b)) > tol and (abs(b) < 120 * RAD or abs(deg) < 100) else 0
            if self.pas >= 3:
                self.pas = 0
                if t - self.last_ring > 2.0 and self.i not in self.known:
                    self._block(a, dist)
                    return
                c = self.view() + a
                p = self.pos() + np.array([14 * math.cos(c), 14 * math.sin(c), 0])
                if self._gone(deg, t):
                    self._advance(t, p, np.array([9., 9., 4.]), "方位")
                    return
        if self.have and t - self.last_ring > .6 and t - self.near_t < 60:
            b = wrap(math.atan2(self.s[6] - self.s[1], self.s[5] - self.s[0]) - self.view())
            self.miss = self.miss + 1 if abs(wrap(a - b)) > (25 * RAD if dist > 3 else 60 * RAD) else 0
            if self.miss > 14:
                self.miss = 0
                self._block(a, dist)
                return
        if self.have and dist > 2.5 and abs(wrap(a - math.atan2(self.s[6] - self.s[1], self.s[5] - self.s[0])
                                                 + self.view())) < 25 * RAD:
            self.ok_t = t
        if abs(deg) > 100:
            return
        if not self.have:
            c = self.view() + a
            p = self.pos() + np.array([14 * math.cos(c), 14 * math.sin(c), 0])
            self._load_target(self.i, p, np.array([9., 9., 4.]))
            return
        if dist < 2.0:
            return
        dx, dy = self.s[5] - self.s[0], self.s[6] - self.s[1]
        r = wrap(a - (math.atan2(dy, dx) - self.view()))
        d2 = dist * dist
        H = np.zeros((1, 7))
        H[0, :] = [dy / d2, -dx / d2, -1, 0, 0, -dy / d2, dx / d2]
        R = np.array([[(1.5 * RAD) ** 2 + (.25 / dist) ** 2]])
        if self._upd(H, np.array([r]), R, 14):
            self.jump = 0
            if self.seen == 0 and self.i not in self.known:
                # 还没亲眼见过：方位观测定不了距离，别让它越估越近
                d = math.hypot(self.s[5] - self.s[0], self.s[6] - self.s[1])
                if d < 8:
                    c = self.view() + a
                    self.s[5:7] = self.s[0] + 8 * math.cos(c), self.s[1] + 8 * math.sin(c)
                    if t - max(self.last_ring, self.pass_log[-1][0] if self.pass_log else -1e9) > 6:
                        self.last_ring = t
                        self.blocked = True
                        self.blocks[self.i] = self.blocks.get(self.i, 0) + 1
            return
        self.jump += 1
        if self.jump >= 6:
            self.jump = 0
            if t - self.last_ring > .8 and self.i not in self.known:
                c = self.view() + a
                p = self.pos() + np.array([14 * math.cos(c), 14 * math.sin(c), 0])
                self._load_target(self.i, p, np.array([9., 9., 4.]))

    def sent(self, t, f, s, yaw, climb):
        self.cmds.append((t, f, s, yaw, climb))

    # ---- 决策 ----
    def _ahead(self, now):
        """推算到“现在按下的键开始起效”的时刻；三个通道延迟不同，各取各的。"""
        X, t, d = self._full(), self.t, self.d
        out, marks = {}, sorted(((d.Lz, "z"), (d.Ly, "y"), (d.Lh, "h")))
        for L, k in marks:
            end = now + L
            while t < end - 1e-6:
                dt = min(.02, end - t)
                advance(X, *self._inputs(t + .5 * dt), self.D, dt)
                t += dt
            out[k] = X.copy()
        return out

    def _next(self, k):
        if k in self.known:
            return self.map[k]
        if k == self.i + 1:
            m = self._nxt_med()
            if m is not None:
                return m
        return NAN3

    def remaining_time(self):
        """照示范的速度，从当前位置飞到终点还要几秒；没有示范的段按直线估。"""
        p, T = self.pos(), 0.0
        for k in range(self.i, max(self.map) + 1):
            if k in self.map:
                d = float(np.linalg.norm(self.map[k] - p))
                q = self.paths.get(k)
                a = self.map[k - 1] if k - 1 in self.map else np.zeros(3)
                T += d / 13.5 if not q else q[0] * (min(1., d / (float(np.linalg.norm(self.map[k] - a)) + 1e-6)) if k == self.i else 1.)
                p = self.map[k]
        return T

    def remaining(self):
        """按地图从当前位置飞到终点的直线路程。"""
        p, L = self.pos(), 0.0
        for k in range(self.i, max(self.map) + 1):
            if k in self.map:
                L += float(np.linalg.norm(self.map[k] - p))
                p = self.map[k]
        return L

    def _nxt_med(self):
        if len(self.nxt) >= 4:
            m = np.median(self.nxt, 0)
            if np.median(np.linalg.norm(np.array(self.nxt) - m, axis=1)) < 2.5:
                return m
        return None

    def decide(self, now):
        """返回 (前, 右, 转向, 升降)，每项都是 -1/0/1，对应直接按哪些键。"""
        if self.t is None:
            return 0., 0., 0., 0.
        P = self._ahead(now)
        s = P["h"]
        if not self.have:
            return 0., 0., 1.0 if int(now * 8) % 2 else 0., 0.
        if self.face is not None and self.t - self.face[0] < .4 or now < self.away:
            return self._look(now, P)
        m, n, off = self.target(), self._next(self.i + 1), self._off()
        n = n + off
        prev, i = self.prev.copy(), self.i
        # 按键要 0.2 秒多才见效：如果到那时已经穿过这个环，就直接为下一个环打算
        a, b = self.s[:2], s[:2]
        e = np.clip((m[:2] - a) @ (b - a) / ((b - a) @ (b - a) + 1e-9), 0, 1)
        w = self.pend is not None and self.pend[2] and not self.pend[4]      # 算着已经穿过，只等方位条点头：照穿过飞
        if (w or e < 1 and np.linalg.norm(a + e * (b - a) - m[:2]) < 1.0) and n[0] == n[0]:
            prev, i, m, n = m, i + 1, n, self.map[i + 2] + off if i + 2 in self.known else NAN3
        d3 = math.hypot(m[0] - s[0], m[1] - s[1])
        soft = self.gear.get(i, 1.)
        if d3 < 8:                                # 快到环了：下一段要慢的话现在就慢下来
            soft = min(soft, self.gear.get(i + 1, 1.))
        Ds = self.D.copy()
        Ds[2] *= soft
        unsure = math.sqrt(self.P[5, 5] + self.P[6, 6]) > 5     # 位置主要靠方位条猜的
        tune = None if self.demo(i) else self.tunes.get(i)
        unsure &= not self.demo(i)
        up = self.up + (tune.oy if tune is not None else 0.0)      # 反复失败的环：换个高度穿
        path = self.paths.get(i)
        if path is not None:                      # 干净飞过：照那次的高度飞
            up = float(np.clip(path[1][-1][3], -.5, .7))
        up = self.lift.get(i, up)
        if self.dips:
            up = max(up, min(sink.ROOM, up + float(sink.need(m[None, :2], i, sink.place(self.dips, self.map, off))[0])))
        known = n[0] == n[0]
        last = not known and self.demo(i) and i == max(self.map)      # 终点：全速冲过去
        vcap = 99.0 if known or last else 8.0
        vlim = 7.0 if unsure else VMAX if self.demo(i) else 99.0
        # 高度：栏杆、灌木、车都在低处，中途抬高一点；下一环更低时沿航段逐渐下降
        far = min(1.0, max(0.0, (d3 - 2.0) / 5.0))
        L0 = max(6.0, math.hypot(m[0] - prev[0], m[1] - prev[1]) - 6.0)
        zt = m[2] + up + self.hop * far + (prev[2] - m[2]) * min(1.0, max(0.0, (d3 - 4.0) / L0))
        route = self._route(i)
        if route is not None:
            now_l = self._along(i, s[:2])
            self.prog, self.prog_i = max(now_l, self.prog if self.prog_i == i else 0.), i
            zt = float(np.interp(now_l + .25 * math.hypot(s[3], s[4]), route[1], route[0][:, 2]))
        elif path is not None:
            q, u = np.array(path[1]), m[:2] - prev[:2]
            f = float(np.clip((s[:2] - prev[:2]) @ u / (u @ u + 1e-9), 0, 1))
            zt = prev[2] + f * (m[2] - prev[2]) + float(np.clip(np.interp(f, np.maximum.accumulate(q[:, 0]), q[:, 3]), -1.5, 2.5))
        if tune is not None:
            vlim = min(vlim, max(6.5, 13. * tune.scale)) if tune.scale < .99 else vlim
        dz = max(0., abs(m[2] + up - s[10]) - .6)
        plan_n = n[:2].copy()
        if not known:                             # 下一环未知：假设在前方直线延长处，保持前进的动力
            u = m[:2] - prev[:2]
            if np.linalg.norm(u) < 3:
                u = m[:2] - s[:2]
            if not last and self.nb is not None and self.t - self.nb[0] < 1.0:      # 只知道方位：按离当前环 14 左右估
                b = self.nb[1]
                u = s[:2] + (d3 + 14.0) * np.array([math.cos(b), math.sin(b)]) - m[:2]
            plan_n = m[:2] + u / (np.linalg.norm(u) + 1e-6) * 15.0
        way = [(q, VIAR, -1.) for q in self._ahead_vias(i, s[:2], m[:2])] + [(m[:2], HITR, vcap)]
        nv = len(way) - 1                         # 当前环前面还有几个拐点
        k, last, rings = i + 1, m[:2], [m[:2]]
        while known and (k == i + 1 or len(way) < LOOK and k in self.known):
            q = (n if k == i + 1 else self.map[k] + off)[:2]
            way += [(v, VIAR, -1.) for v in self._vias(k, 0.)] + [(q, HITR, 99.)]
            rings.append(q)
            k, last = k + 1, q
        far_ = [self.map[j][:2] + off[:2] for j in range(k, k + MORE) if known and j in self.known and k in self.known]
        if not known:
            way.append((plan_n, 3., 99.))
            rings.append(plan_n)                  # 代价图也要有这一截，不然“冲过去”算偏航，会一直等在终点前面
        elif len(way) < LOOK and i + 2 not in self.known:      # 地图到头了：假设继续往前
            u = last - m[:2]
            way.append((last + u / (np.linalg.norm(u) + 1e-6) * 15.0, 3., 99.))
            rings.append(way[-1][0])
        if self.plan is None or now - self.plan_t > .045:
            W = np.array([w[0] for w in way])
            tz = np.zeros(len(way))
            if dz > 0:
                tz[nv] = .3 + dz / 6
            b = abs(wrap(math.atan2(m[1] - s[1], m[0] - s[0]) - s[2]))
            late = self.t - (self.pass_log[-1][0] if self.pass_log else self.t)
            if b > BEHIND and (late > 1. or i in self.redos):   # 漏了环，目标在身后：只往前推要绕一大圈
                self.back = True
            elif b < .6 or i == 0:
                self.back = False
            slow = math.hypot(s[3], s[4]) < SLOW
            if not slow:
                self.slow_t = now
            # 撞完一直往前推，多半一两秒就蹭过去了；顶了 JAM 秒还不动才什么键都用
            free = i > 0 and (slow and now - self.slow_t > JAM or self.back)      # 只看近处
            K = TUNE.copy()
            if free:                              # 回头时先把环转进画面：看不见时位置是估的，横着蹭过去多半又擦边漏掉
                K[2], K[6] = SEE
            Dp = Ds.copy()
            Dp[11] *= WP
            nc, deep = (len(COMBO), 13) if free else (1, DEPTH)     # 束搜索
            np_ = len(COMBO) if free else 1 if slow else NP
            if not free and not slow and OFFLINE < 9 and route is not None and self._adrift(i, s, m, d3) > OFFLINE:
                np_ = len(COMBO)
            if EASE < 99 and not free and not slow and d3 > 3 and self._astray(i, s):
                vlim, np_ = min(vlim, EASE), max(np_, 4)
                self.eased = getattr(self, "eased", 0) + 1
            if not free:                          # 点一下就松的侧移、刹车，真机上飞出来的和算的差很远：按就按够，别频繁换
                K[7], K[8], K[9] = SWITCH, HOLD, max(0., HOLD - round((now - self.key_t) / (STEP / SUB)))
            old, e = np.full(deep * SUB, -1), int(round((now - self.plan_t) / (STEP / SUB)))
            if self.plan is not None and e < len(old) // 2 and len(self.plan) == len(old):
                old[:len(old) - e], old[len(old) - e:] = self.plan[e:], self.plan[-1]
            X = np.concatenate([s[:5], s[5:10]])
            X[5:9] /= soft                        # 规划器里一格就是现在的“推到底”
            face = np.full(len(way), 99.)         # 过每个环时机头最好朝哪
            for q, w in enumerate(way):
                if w[2] >= 0 and not free:
                    k = i + sum(1 for x in way[:q] if x[2] >= 0) + 1
                    if k in self.stance and k in self.known and k - 1 in self.map:
                        u = self.map[k] - self.map[k - 1]
                        face[q] = wrap(math.atan2(u[1], u[0]) + self.stance[k])
            arg = (np.column_stack([W, face]), prev[:2].copy(), np.array([w[1] for w in way]), tz, np.array([w[2] for w in way]),
                   (rest_time(W, prev[:2], Ds[2] / Ds[3], 1 / Ds[3] + .25), *(NO_REF if free or soft < 1 else self._ref(i, way)), REF))      # 漏环回头时离示范很远，照它估反而兜圈子
            G = self._field(now, i, [prev[:2], *rings, *far_], s, W)       # 多画两段：规划末尾飞出图外会白白减速
            self.plan, cost, self.tgo = beam(X, self.key, *arg, Dp, BEAM, deep, K, vlim, *G, old, KEEP, nc)
            if POLISH:
                c0 = cost
                if not free and self.key // 3 < NP:      # 刚按下的平移键先按够
                    lk = int(K[9])
                    self.plan[:lk] = self.key // 3 * 3 + self.plan[:lk] % 3
                self.plan, cost, self.tgo = polish(X, self.key, self.plan, *arg, Dp, K, vlim, *G, POLISH, np_)
                self.gain = getattr(self, "gain", [])
                self.gain.append(c0 - cost)
            if self.analog and not free:
                U = np.array([[*COMBO[j // 3], j % 3 - 1.] for j in self.plan])
                q = np.zeros((0, 3))
                if self.U is not None and e < len(old) // 2 and len(self.U) == len(U):
                    q = np.vstack([self.U[e:], np.repeat(self.U[-1:], e, 0)])
                u0 = np.array(self.cmds[-1][1:4]) if self.cmds else np.zeros(3)
                self.U, cost = trim(X, u0, U, q, *arg, Dp, K, vlim, *G, TRIM, 0. if not slow else 1.)
            else:
                self.U = None
            self.plan_t = now
            self.plan_log.append((now, i, self.t, self.tgo, cost, free, *s[:5], np.asarray(self.plan, np.int8).tobytes()))      # 只记不用：事后分清是计划变了还是没跟住
        else:
            cost = 0.0
        j = int(self.plan[min(len(self.plan) - 1, int((now - self.plan_t) / (STEP / SUB)))])
        f, r = COMBO[j // 3]
        y = j % 3 - 1.
        if self.U is not None and len(self.U) == len(self.plan):
            f, r, y = self.U[min(len(self.U) - 1, int((now - self.plan_t) / (STEP / SUB)))]
        # 到处都算着贵，规划器会觉得原地不动最划算，一停十几秒：停住超过 IDLE 秒就直接朝目标飞一阵，先离开这里再说
        if math.hypot(s[3], s[4]) > 1.5 or f > .3 and now > self.go_t:
            self.idle_t = now
        if now - self.idle_t > IDLE:
            self.go_t, self.idle_t = now + 1.5, now
        if now < self.go_t:
            a = wrap(math.atan2(m[1] - s[1], m[0] - s[0]) - s[2])
            f, r, y = (1. if abs(a) < .7 else 0.), 0., 0. if abs(a) < .1 else math.copysign(1., a)
            j = int(np.argmin([math.hypot(q[0] - f, q[1]) for q in COMBO])) * 3 + 1 + int(y)
        if j // 3 != self.key // 3:
            self.key_t = now
        self.key = j
        # 转向见效比平移快 Lh - Ly：晚这么久再按，两边才同时起效
        self.yq.append((now + self.d.Lh - self.d.Ly, float(y)))
        while len(self.yq) > 1 and self.yq[1][0] <= now:
            self.yq.popleft()
        self.ykey = self.yq[0][1] if self.yq[0][0] <= now else self.ykey
        # 升降：松键后很快停住，所以只看“现在松手会停在哪”
        if known and self.tgo < .3 and not nv:
            zt = m[2] + up + min(.3, max(0., n[2] - m[2]))      # 提前抬多了会从环上方越过去
        over = now < self.over_t and self.over_z is not None
        if over:
            zt = max(zt, self.over_z)
        elif now < self.over_t:
            zt += 1.3 * min(2, self.over_n)
        z = P["z"].copy()
        for _ in range(20):
            advance(z, 0., 0., 0., 0., self.D, .025)
        if route is not None and not over:
            q, L = route[0], route[1]
            if SIGHT and i == self.i and self._direct(s) and self.t - self.los < .25 and L[-1] - self.prog > 2:      # 看得见整个环：高度也拉直线过去，别等示范那样最后一刻才升
                q = q.copy()
                g = np.clip((L - self.prog) / (L[-1] - self.prog), 0, 1)
                j = L >= self.prog
                if self.dips:                     # 入过水的地方不拉直线，照抬高了的飞
                    j &= sink.need(q[:, :2], i, sink.place(self.dips, self.map, off)) == 0
                j &= i not in self.verts
                q[j, 2] = s[10] + g[j] * (m[2] + up - s[10])
            marks = [L[-1]]
            nx = self._route(i + 1)
            w = nx[0][1:] if nx is not None else n[None] if known else None
            if w is not None:
                q = np.vstack([q, w])
                L = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q[:, :2], axis=0).T))])
                marks.append(L[-1])
            z0 = P["z"]
            self.line = float(np.interp(self.prog, L, q[:, 2])), float(z0[10]), len(self.shift), self.prog
            q = self._early(q, L, marks, math.hypot(s[3], s[4]), (i in self.rise, i + 1 in self.rise))
            Xs = np.concatenate([s[:5], s[5:10]])
            Xs[5:9] /= soft
            self.ukey = float(plan_climb(Xs, self.plan[min(len(self.plan) - 1, int((now - self.plan_t) / (STEP / SUB))):],
                                         z0[10:13].copy(), Ds, np.ascontiguousarray(q), L, np.array(marks), self.prog, self.ukey if self.analog else int(self.ukey),
                                         int(round((self.d.Lh - self.d.Lz) / (STEP / SUB))), WZ, LEVELS if self.analog else KEYS3))
            if i in self.rise and self._short(q, L, marks[0], self.prog, math.hypot(s[3], s[4]), z[10]):
                self.ukey = 1.
            if self.verts:
                self.ukey = self._pull(i, z0[10:13], math.hypot(s[3], s[4]), Ds)
        else:
            self.ukey = self._press(zt - z[10], self.ukey, .32, .1)
        if i > 0 and not over and now - self.slow_t > STUCK and math.hypot(s[3], s[4]) < SLOW and not self.high():
            self.ukey = self._press(self._dodge(i, now) - z[10], self.ukey, .25, .08)
        else:
            self.ways = None
        self.dbg = (d3, cost)
        return float(f) * soft, float(r) * soft, self.ykey, self.ukey

    def _pull(self, i, Z, v, D):
        """前面有老撞、要从更高（更低）处过的地方：再晚就来不及了就先按住，不等规划器。"""
        a = self._route(i)
        for k in (i, i + 1):
            r = self._route(k) if k in self.verts else None
            for s0, h, up in self.verts[k] if r is not None and v > SLOW else ():
                w = tunnel.route(self.map, self.paths[k], k)
                S = tunnel._length(w)
                at = max(s0 - vert.BACK, .5)
                gone = a[1][-1] - self.prog       # 离当前环还有多远
                d = at / S[-1] * r[1][-1] + (gone if k > i else -self.prog)
                if not 0 < d < 1.2 * v:
                    continue
                o = self._off()[2] if k >= self.i else 0.
                goal = float(np.interp(at, S, w[:, 2])) + h + o
                if vert.press(Z, D, d / v, goal, up, gone / v if k > i else 1e9, a[0][-1, 2], self.ukey == up):
                    return up
        return self.ukey

    @staticmethod
    def _short(q, L, ring, at, v, rest):
        """现在松手会停在 rest，还够不到一秒以后航线的高度：那就一直推着，别点刹。
        爬得正快时松一下，实际少升的比模型算的多 .4～.8（两组赛道 560 次），规划器总以为点一下没关系。"""
        return float(np.interp(min(at + max(v, 8.), ring), L, q[:, 2])) - rest > SHORT

    @staticmethod
    def _early(q, L, marks, v, on=(True, True)):
        """陡坡要提前爬：从后往前推，想在后面到得了，现在至少得多高。环跟前几乎不抬，免得从环上沿过去。
        不这么做的话，刚追平航线就会松手，升速掉一半，后面的陡坡再也追不上，低着头撞坎。
        on：当前段、下一段要不要。只给低着头撞过好几次的段开（见 ilc），处处都开反而慢、也不更安全。"""
        if EARLY <= 0 or not any(on):
            return q
        k = RISE / max(v, 8.)
        cap = q[:, 2] + np.minimum(EARLY, .25 + .3 * np.abs(L[:, None] - np.array(marks)[None]).min(1))
        cap = np.where(np.where(L <= marks[0], on[0], on[1]), cap, q[:, 2])
        z = q[:, 2].copy()
        for j in range(len(z) - 2, -1, -1):
            z[j] = max(z[j], min(z[j + 1] - k * (L[j + 1] - L[j]), cap[j]))
        q = q.copy()
        q[:, 2] = z
        return q

    def _look(self, now, P):
        """转过去看清方位条指的东西；要重穿的话同时退开并换到新高度。"""
        s, d = P["h"], self.s[5:7] - self.s[:2]
        if now < self.away:
            a, dist = wrap(math.atan2(d[1], d[0]) - s[2]), float(np.linalg.norm(d))
            f = -1. if abs(a) < 50 * RAD else 0.
            if dist > (3.5 if self.demo(self.i) and abs(a) < 30 * RAD else 5):
                self.away = -1e9
            self.ukey = self._press(self.z[3] + self.lift.get(self.i, self.up) - self.z[0], self.ukey, .32, .1)
        else:
            a, v = wrap(self.face[1] - (s[2] - self.s[2])), self.s[3] * math.cos(self.s[2]) + self.s[4] * math.sin(self.s[2])
            f, self.ukey = -1. if v > 2.5 else 1. if v < -2.5 else 0., 0.
        y = 0. if abs(a) < 8 * RAD else math.copysign(1., a)
        self.U, self.plan, self.key = None, None, int(np.argmin([math.hypot(q[0] - f, q[1]) for q in COMBO])) * 3 + 1 + int(y)
        self.yq.clear()
        self.yq.append((now, y))
        self.ykey = y
        return f, 0., y, self.ukey

    @staticmethod
    def _press(e, cur, on, off):
        """带回差的开关控制：误差大于 on 才按，按住直到误差小于 off。"""
        g = math.copysign(1.0, e)
        if cur == g and abs(e) > off or abs(e) > on:
            return g
        return 0.0


def warm(dyn, prof, psi=0., ahead=None):
    """先空算几步，把规划器各条分支都编译好：头一次编译要十几秒，不能留到飞起来以后。"""
    rings = {k: np.array(v, float) for k, v in prof.rings.items()}
    if len(rings) < 4:
        rings = {k: np.array([12. * (k + 1), 3. * (k % 2), 0.]) for k in range(6)}
        nav = Nav(dyn, rings, psi, {}, {k: 1 for k in rings}, [], {})
    else:
        nav = Nav(dyn, prof.rings, psi, prof.tunes, prof.count, prof.hits, prof.paths)
        nav.shift = ahead[0] if ahead else prof.shifts()
        nav.risk = ahead[1] if ahead else prof.danger(nav.shift)
        nav.size, nav.flight, nav.stance = prof.size, prof.flight, prof.stances()
    nav.t, nav.map = 0., {k: np.array(v, float) for k, v in rings.items()}
    k, err = sorted(rings), []
    vert.press(np.zeros(3), dyn.vec(), .1, 1., 1., 0., 0., False)
    for i, turn, v, nav.analog in ((0, 0., 0., False), (k[1], 0., 10., False), (k[1], 0., 10., True), (k[1], 2.5, 10., False), (k[-2], 0., 12., False),
                                   (k[-1], 0., 12., False), (k[1], 0., 1., False)):
        try:
            nav.i = i
            nav._load_target(i)
            nav.prev = nav.map[i - 1].copy() if i else np.zeros(3)
            d = nav.map[i] - nav.prev
            a = math.atan2(d[1], d[0]) + turn
            nav.s[:5] = [*(nav.prev[:2] + .3 * d[:2]), a, v * math.cos(a), v * math.sin(a)]
            nav.z[0] = nav.map[i][2]
            nav.t += 2.
            nav.pass_log = [(nav.t - 1.5, i - 1, "")] if i else []
            nav.sent(nav.t - 1., 1., 0., 0., 0.)
            nav.decide(nav.t)
        except Exception as e:                    # 只是预热，出错也不耽误飞
            err.append(repr(e))
    return err

"""赛场外的操作：选场、付费、确认、等倒计时、结算后重试或下一场。

原则：按键之后一律看画面有没有变，不靠固定延时；画面和预想的不一样就存图停下，不乱按。
认画面只用和语言无关的东西：手柄按键图标、倒计时大字 3/2/1、标准时间的数字、黑屏。
图标和大字的形状取自真机画面（选场页、起飞提示、飞行中、倒计时）。
"""
from __future__ import annotations

import time

import cv2
import numpy as np

from .courses import BY_ID, race_from_par
from .race import Runner

ICONS = ("cross", "circle", "square", "triangle")


class MenuStop(RuntimeError):
    """画面和预想的不一样，需要人来看一眼。"""


class WrongRace(Exception):
    def __init__(self, race):
        super().__init__(f"实际开始的是第 {race + 1} 场")
        self.race = race


# ---- 认画面 ----
def _icon(name):
    """20x20 的按键图标：黑圈里的白圆盘，中间是深色符号（按 1080p 截图量的尺寸）。"""
    a = np.full((160, 160), 40, np.uint8)
    cv2.circle(a, (80, 80), 66, 250, -1)
    p = lambda *v: np.array(v, np.int32).reshape(-1, 2)
    if name == "cross":
        cv2.line(a, (46, 46), (114, 114), 40, 13)
        cv2.line(a, (114, 46), (46, 114), 40, 13)
    elif name == "circle":
        cv2.circle(a, (80, 80), 42, 40, 13)
    elif name == "square":
        cv2.polylines(a, [p(46, 46, 114, 46, 114, 114, 46, 114)], True, 40, 11)
    else:
        cv2.polylines(a, [p(80, 38, 121, 106, 39, 106)], True, 40, 13)
    return cv2.resize(a, (20, 20), interpolation=cv2.INTER_AREA)


_T = {n: _icon(n) for n in ICONS}


_DISC = np.uint8(np.hypot(*(np.mgrid[:20, :20] - 9.5)) < 8.4) * 255


def _inner(g, t):
    """只比圆盘里面：图标衬在白色背景上时，圆盘外面不是黑的，整块比会认不出来。"""
    r = np.nan_to_num(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED, mask=_DISC), nan=0., posinf=0., neginf=0.)
    r[r > 1.01] = 0
    return r


def icons(frame) -> dict:
    """右下角一列按键提示：{名字: (y, 是否带灰环)}，y 是相对画面高度。带灰环的要长按。"""
    H, W = frame.shape[:2]
    k = 684 / H                                        # 图标圆盘直径约 0.025H，缩放后正好 20x20
    y0, x0 = int(.66 * H), int(W - .10 * H)
    g = cv2.cvtColor(frame[y0:, x0:], cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    m = np.stack([np.maximum(cv2.matchTemplate(g, _T[n], cv2.TM_CCOEFF_NORMED), _inner(g, _T[n])) for n in ICONS])
    out = {}
    while True:
        i, y, x = np.unravel_index(m.argmax(), m.shape)
        if m[i, y, x] < .8:
            return out
        m[:, max(0, y - 12):y + 13] = -1               # 一行只有一个
        yy, xx = np.ogrid[:g.shape[0], :g.shape[1]]
        r = np.hypot(yy - y - 9.5, xx - x - 9.5)
        ring, edge = g[abs(r - 12) < .5], g[abs(r - 14) < .5]     # 灰环一整圈亮度都一样，外面还有一道黑边
        out[ICONS[i]] = float((y + 10) / k + y0) / H, bool(
            ring.size > 50 and 90 < np.median(ring) < 140 and ring.std() < 12 and np.median(edge) < np.median(ring) - 5)


_BIG = {3: (2046, 4095, 4095, 3999, 31, 31, 4095, 4094, 4094, 4095, 31, 31, 3999, 4095, 4095, 2046),
        2: (2046, 4095, 4095, 3999, 31, 31, 1023, 4095, 4095, 4094, 3968, 3968, 3999, 4095, 4095, 4095),
        1: (496, 1008, 1008, 2032, 496, 240, 240, 240, 240, 240, 240, 240, 504, 4095, 4095, 4095)}


def _big(rows):
    t = np.zeros((18, 14), np.uint8)
    t[1:17, 1:13] = [[v >> (11 - i) & 1 for i in range(12)] for v in rows]
    return t, cv2.dilate(t, np.ones((3, 3), np.uint8)) > 0


_BIG = {n: _big(r) for n, r in _BIG.items()}


def countdown(frame):
    """倒计时大字 3/2/1（位置固定，白字黑边），没有就返回 None。"""
    H, W = frame.shape[:2]
    c, dx, dy = W / 2, 35 / 1080 * H, 97 / 1080 * H
    y0 = 284 / 1080 * H
    m = dy / 16
    a = frame[round(y0 - m):round(y0 + dy + m), round(c - dx * 7 / 6):round(c + dx * 7 / 6)].min(2)
    a = cv2.resize(a, (14, 18), interpolation=cv2.INTER_AREA).astype(np.float32)
    best = max(((float(np.corrcoef(a[near], t[near])[0, 1]) if a[near].std() > 25 else 0.), n)
               for n, (t, near) in _BIG.items())
    return best[1] if best[0] > .72 else None


def panel_par(frame, digits):
    """选场页右下角信息框里的标准时间（秒），就是当前光标所在那一场的；没有信息框返回 None。"""
    H, W = frame.shape[:2]
    k = 1400 / H
    x0, x1 = int(W - .20 * H), int(W - .035 * H)
    for y in np.arange(.755, .875, .008):
        g = frame[int(y * H):int((y + .042) * H), x0:x1].min(2)
        g = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        v = digits.read(g, 20, 40)
        if v is not None and 40 <= v <= 200 and abs(v - round(v)) < 1e-6:
            return round(v)
    return None


# ---- 操作 ----
KEY = {"cross": "✕", "circle": "○", "square": "□", "triangle": "△"}
NAMES = {"count": "倒计时", "race": "比赛中", "select": "选场页", "result": "结算页", "pay": "付费提示",
         "black": "黑屏", "gray": "灰屏", "none": "没有按键提示", "?": "认不出"}


class SiteRunner(Runner):
    """一个地点内从选场到飞完三场。飞行部分全部沿用 Runner。"""
    DEAD = 40            # 画面连续这么多秒不更新就停

    def __init__(self, src, pad, data, **kw):
        super().__init__(src, pad, data, **kw)
        self.site = self.expect = self.last = self.par = None      # expect：正在飞第几场；last：上一次飞的是第几场
        self.s, self.ic, self.live, self.dead, self.dull = "none", {}, 0.0, 0.0, False

    # ---- 看 ----
    def frame(self):
        ob = super().frame()
        if self.expect is not None and self.hud.par_votes:
            v = list(self.hud.par_votes)
            par = max(set(v), key=v.count)
            seen = race_from_par(self.site, par)
            if seen is None and v.count(par) >= 12:
                self.expect = None
                self.fail(f"画面上的标准时间 {par} 秒不属于【{BY_ID[self.site][1]}】，地点是不是选错了？")
            if seen not in (None, self.expect) and v.count(par) >= 5:
                raise WrongRace(seen)
        return ob

    def state(self, ob) -> str:
        """这一帧是哪种画面，见 NAMES。"""
        f = self.last_frame
        self.ic, self.par = {}, None
        if ob.black:
            return "black"
        if countdown(f):
            return "count"
        ic = self.ic = icons(f)
        # 选场页的“标准时间/个人最佳”有时会被读成比赛计时：说是比赛以前，先看是不是选场页
        if self.hud.present and not ("circle" in ic and not ic["circle"][1] and len(ic) == 1 and panel_par(f, self.hud.d)):
            self.ic = {}
            return "race"
        if "circle" in ic and not ic["circle"][1] and len(ic) == 1:     # 选场页的 ○ 不带灰环
            self.par = panel_par(f, self.hud.d)
            if self.par:
                return "select"
        if len(ic.keys() & {"cross", "square", "circle"}) >= 2:
            return "result"
        if list(ic) == ["triangle"]:                    # 不带灰环的是起飞前的“第一人称”提示
            return "pay" if ic["triangle"][1] else "count" if .79 < ic["triangle"][0] < .84 else "?"
        return "gray" if ob.gray else "?" if ic else "none"

    def step(self):
        """取一帧并认画面。画面没更新时返回 None：旧画面不能证明任何事，也不计入等待时间。"""
        t = self.src.now()
        ob = self.frame()
        dt = self.src.now() - t
        if not getattr(self.src, "fresh", True):
            self.dead += dt
            if self.dead > self.DEAD:
                self.fail(f"串流画面 {self.DEAD} 秒没有更新，请检查网络和 chiaki")
            return None
        self.dead = 0.0
        self.live += min(dt, .5)
        self.s = self.state(ob)
        return self.s

    def until(self, ok, limit, need=3):
        """等到 ok(画面) 连续成立，超时返回 None。图标偶尔会漏认，所以“没有提示”要多看几帧。"""
        end, n = self.live + limit, 0
        while self.live < end:
            s = self.step()
            if s is None:
                continue
            n = n + 1 if ok(s) else 0
            if n >= (10 if s == "none" else need):
                return s
        return None

    def settle(self, limit, skip=()):
        """等到一个能确定该做什么的画面（倒计时/比赛/选场/结算/付费），并且稳定不变。"""
        end, key, n = self.live + limit, None, 0
        while self.live < end:
            s = self.step()
            if s is None:
                continue
            k = s, self.par, tuple(sorted(self.ic))
            n, key = n + 1 if k == key else 1, k
            if s == "count" or n >= 8 and s in ("race", "select", "result", "pay") and s not in skip:
                self.shot("first_" + s, once=True)
                return s
        return None

    def shot(self, tag, once=False):
        """存一张当前画面到 data/menu；once：每种只留第一张，供以后核对。"""
        d = self.data / "menu"
        p = d / (f"{tag}.png" if once else f"{tag}_{time.strftime('%m%d_%H%M%S')}.png")
        if self.last_frame is not None and not (once and p.exists()):
            d.mkdir(parents=True, exist_ok=True)
            p.write_bytes(cv2.imencode(".png", self.last_frame)[1].tobytes())
        return p

    def fail(self, msg):
        if self.pad:
            self.pad.neutral()
        raise MenuStop(f"{msg}\n  当前画面：{NAMES[self.s]}，截图：{self.shot('stop')}")

    # ---- 按 ----
    def hold(self, name, gone, limit, ring=None):
        """按住，直到画面变了就松开。画面卡住时也只按 limit 秒，不会一直按着。"""
        end, n, t0 = self.src.now() + limit, 0, self.src.now()
        ring = self.s in ("result", "pay") if ring is None else ring            # 这两种要按到圆环填满（约 2 秒）才算数，填的过程中图标会认不出来
        look = lambda: (self.s, self.ic.get(name, (0, 0))[1])      # 按上之后灰环会一圈圈填白，图标跟着变
        first, same, diff = look(), 0, 0
        self.pad.neutral()
        self.pad.button(name, True)
        try:
            while self.src.now() < end and n < 3:
                s = self.step()
                if s is not None:
                    sure = s in ("black", "count", "race", "select") or not ring or self.src.now() - t0 > 2.6
                    n = n + (1 if s != "none" else .3) if gone(s) and sure else 0
                    same, diff = same + (look() == first), diff + (look() != first)
        finally:
            self.pad.button(name, False)
        self.dull = same >= 8 and diff < 3             # 整段时间画面毫无变化：这一下没按上
        return n >= 3

    def press(self, name, limit=4.0, tries=3) -> bool:
        """按到离开当前这种画面为止。只有画面还停在原样（说明没按上）才会再按。"""
        was = self.s
        gone = lambda s: s not in (was, "?")
        for k in range(tries):
            if k:
                self.say(f"  {KEY[name]} 没有反应，再按一次")
            if self.hold(name, gone, limit) or self.until(gone, 1.5):
                return True
            s = self.settle(2)
            if s != was:
                return s is not None
            if name == "triangle" and not self.dull:   # 付费键有过反应，或者当时断流看不清：不能再付
                return False
        return False

    def running_race(self):
        """正在飞第几场：看计时器下面的标准时间。看不清返回 None。"""
        self.until(lambda s: s != "race" or len(self.hud.par_votes) >= 8, 3)
        v = list(self.hud.par_votes)
        return race_from_par(self.site, max(set(v), key=v.count)) if v else None

    def leave(self):
        """比赛中长按 ○ 退出，回到选场页。"""
        # 停着不动时“重试/退出”会滑出来，计时器跟着挪位，那一下会错认成选场页或结算页：按住时不算数，不然一松手就没退成
        # 圆环填白时图标认不出，浅色地面上计时器也认不出：没按满 2.6 秒，“没有提示”不算退出了，黑屏才算
        gone = lambda s: s not in ("race", "select", "result", "?")
        if not self.hold("circle", gone, 4, ring=True) and not self.until(lambda s: gone(s) or s == "select", 3, need=30):    # 错认的选场页维持不到半秒
            self.fail("长按 ○ 没能退出比赛")

    def choose(self, want):
        """选场页：上下移动光标，看信息框里的标准时间确认停在第 want 场。"""
        for _ in range(6):
            cur = race_from_par(self.site, self.par)
            if cur is None:
                self.fail(f"选场页上的标准时间 {self.par} 秒不属于【{BY_ID[self.site][1]}】，地点是不是选错了？")
            if cur == want:
                return
            par = self.par
            moved = lambda s: s == "select" and self.par != par
            self.hold("down" if want > cur else "up", moved, .15)
            self.until(moved, 1.5)
            if self.settle(3) != "select" and not self.until(lambda s: s == "select", 3):      # 刚退回来时会有一阵错认成比赛画面：再等等看
                self.fail("移动光标后离开了选场页")
        self.fail(f"光标移不到第 {want + 1} 场，多半还没解锁（要先通过前一场）")

    def start(self, want):
        """不管现在在哪个画面，走到第 want 场的倒计时为止。"""
        paid, ups, again, left = False, 0, 0, False
        limit = 5
        self.hud.reset()
        for n in range(10):
            s = self.settle(limit)
            limit = 45                                 # 按过键之后可能有十几秒的过场动画
            if s == "count":
                if n or self.last in (None, want):
                    return
                # 还没按过键就在倒计时：是上一场没过标准、自动重开的那一次，不是要飞的这场
                self.say("  正在倒计时的是上一场，等开跑后退回选场页")
                self.until(lambda s: s == "race", 12)
                self.leave()
                continue
            if s == "race":
                running = lambda: self.hud.running(self.src.now())
                self.until(lambda s: s != "race" or running(), 8)
                if self.s == "race":                   # 计时超过十分钟就读不出来了，照样重开
                    if running() and self.hud.read_log[-1][1] < 4:
                        return
                    if self.running_race() not in (None, want):
                        self.say("  正在飞的是别的场，长按 ○ 退回选场页")
                        self.leave()
                        continue
                    self.say("  比赛已经在进行，长按 □ 从头开始")
                    again += 1
                    if again <= 2 and self.restart():      # 画面本来就暗时，没重开也会当成重开了：第三次还在比赛里就别再按
                        continue
                    if left:
                        self.fail("长按 □ 没能重开")
                    left = True                            # 严重受损拖久了，“重试”会消失，只剩“退出”：退回选场页再进
                    self.say("  重试不了，长按 ○ 退回选场页重新进")
                    self.leave()
            elif s == "select":
                self.choose(want)
                if not self.press("cross"):
                    self.fail("在选场页按 ✕ 没有反应")
            elif s in ("result", "pay"):
                b = "triangle"                         # 其余情况都要回选场页，△ 会付一次费
                if s == "result":
                    if self.last is None:              # 刚启动，不知道是第几场的结算：开跑后看标准时间就知道了
                        b = "cross" if want and "cross" in self.ic else "square"
                    elif want - self.last in (0, 1):
                        b = "cross" if want > self.last else "square"
                if b not in self.ic:
                    self.fail(f"结算页上没有 {KEY[b]}，没法开始第 {want + 1} 场，请手动选好这一场再启动")
                if b == "triangle":
                    if paid:
                        self.fail("已经付过一次费，又回到付费提示，不再付第二次")
                    paid = True
                # 付费最多补按一次，而且只在能确定上一下没按上时，见 press
                if not self.press(b, tries=2 if b == "triangle" else 3):
                    self.fail(f"按 {KEY[b]} 没有反应")
            elif s is None and list(self.ic) == ["circle"] and not self.ic["circle"][1] and ups < 4:
                ups += 1                               # 选场页，但光标停在没解锁的场次上（没有标准时间）：往上移
                self.hold("up", lambda s: s == "select", .15)
                limit = 4
            elif s is None and not n and not self.ic:
                limit = 20                             # 坠毁或退出后有一段走回车边的动画，十秒上下，没有任何按键提示：等它演完
            else:
                self.fail("认不出现在的画面，请停在选场页、结算页或倒计时再启动")
        self.fail(f"试了 10 步还没进入第 {want + 1} 场")

    def menu(self, name):
        """代替 Runner 里按固定延时的版本：等结算页真的出现，再按到它消失。"""
        s = self.settle(15, skip=("race",))
        if s == "count":                               # 游戏自己重来了
            return
        if s == "result" and name in self.ic and self.press(name):
            return
        self.shot("result")
        if name != "square" or not self.restart():     # 认不出结算页时，长按 □ 直到黑屏也能重来
            self.fail(f"没能在结算页按 {KEY[name]}")

    def again(self, race_idx):
        """等不到倒计时：看清现在停在哪个画面，从那里重新走到倒计时。"""
        self.last = race_idx
        self.start(race_idx)

    # ---- 一个地点 ----
    def play(self, site, races, tries=15, counting=False, fixed=False, on_pass=lambda i: None) -> bool:
        """依次飞 races 里的各场。counting：已经在倒计时；fixed：只飞指定的场，开错了退回重选，两次还错就停。"""
        self.site, todo, swaps = site, list(races), 0
        try:
            while todo:
                want = todo[0]
                if not counting:
                    self.start(want)
                counting = False
                name, par = BY_ID[site][2][want]
                self.say(f"[{BY_ID[site][1]}] 第 {want + 1} 场 {name}（标准 {par // 60}:{par % 60:02d}）")
                self.expect = want
                try:
                    ok = self.run_race(site, want, tries, True)
                except WrongRace as e:
                    self.pad.neutral()
                    self.expect, self.last, swaps = None, e.race, swaps + 1
                    if fixed and swaps <= 2:
                        self.say(f"  {e}，退回选场页重新选")
                        self.leave()
                        continue
                    if fixed or e.race not in todo or swaps > 2:
                        self.fail(f"想飞第 {want + 1} 场，{e}，请手动选好再启动")
                    self.say(f"  {e}，就先飞这一场")
                    todo.remove(e.race)
                    todo.insert(0, e.race)
                    if not self.restart():
                        self.fail("长按 □ 没能重开")
                    counting = True
                    continue
                finally:
                    self.expect = None
                self.last = want
                if not ok:
                    self.say(f"  试了 {tries} 次还没过，先停下。再运行一次会接着学")
                    return False
                on_pass(todo.pop(0))
            if self.settle(15, skip=("race",)) != "result" or "circle" not in self.ic or not self.press("circle"):
                self.say("  没能自动退出结算页，请手动按 ○")
            return True
        finally:
            self.pad.neutral()

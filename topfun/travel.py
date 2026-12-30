"""自动去别的地点：退出赛场 → 手机叫“坐我行”→ 在地图里选地点 → 上车 → 跳过车程 → 走到面包车前付报名费。

全程读画面上的中文（Windows 自带文字识别），看到什么再做什么；对不上就截图停下。
一次搬家只叫一次车、只付一次报名费，不会反复花钱。
"""
from __future__ import annotations

import heapq
import math
import re
import time
from pathlib import Path

import cv2
import numpy as np

from .courses import BY_ID
from .hud import Digits
from .menu import MenuStop, icons, panel_par
from .ocr import Ocr
from .route import BACK, GO, follow

# 地图上的名字和这里叫法不同的，列出别名
ALIAS = {"waning": ("晚宁沙地", "残月沙滩", "宁沙地"), "moreau": ("墨卢锯木厂", "锯木厂"), "gellhorn": ("盖尔霍恩港", "霍恩港"),
         "millport": ("米尔波特", "米尔港", "波特"), "capri": ("卡普里", "卡布里")}


def names(site):
    return (BY_ID[site][1], *ALIAS.get(site, ()))


def like(a, b):
    """识别会错一两个字：按相同的字占多少来比。"""
    a, b = re.sub(r"[^\w]", "", a), re.sub(r"[^\w]", "", b)
    return sum(c in a for c in b) / max(1, len(b)) if a else 0.


def area(texts, site):
    """行程页“目的地”那几行是不是这个地点：写的常是街区名，只有地点名的头两三个字。"""
    q = [re.sub(r"[^\w]", "", t.s) for t in texts]
    return any(like(s, w) >= .7 or len(s) >= 2 and w.startswith(s) for s in q for w in names(site))


class Traveler:
    def __init__(self, runner, say=print):
        self.r, self.say, self.ocr = runner, say, Ocr()
        self.f = None

    def close(self):
        self.ocr.close()

    # ---- 基本动作 ----
    def look(self, box=(0, 0, 1, 1)):
        """取最新一帧并读字。"""
        self.wait(.05)
        self.txt = self.ocr.read(self.f, box)
        return self.txt

    def wait(self, sec):
        end = time.perf_counter() + sec
        while True:
            if self.r.should_stop():
                self.r.pad.neutral()
                from .race import Stop
                raise Stop
            f = self.r.src.grab()
            f = f[0] if isinstance(f, tuple) else f
            if f is not None:
                self.f = f
                self.r.last_frame = f
            if time.perf_counter() >= end and self.f is not None:
                return

    def tap(self, *keys, hold=.15, then=.6):
        for k in keys:
            self.r.pad._key(k, True)
            self.wait(hold)
            self.r.pad._key(k, False)
            self.wait(.18)
        self.wait(then)

    def push(self, sec, *keys):
        for k in keys:
            self.r.pad._key(k, True)
        self.wait(sec)
        for k in keys:
            self.r.pad._key(k, False)

    def find(self, *want, box=(0, 0, 1, 1), thr=.75, fresh=True):
        """画面上有没有这些字，返回那一行。"""
        for t in (self.look(box) if fresh else self.txt):
            if any(w in t.s or len(w) > 2 and like(t.s, w) >= thr for w in want):
                return t
        return None

    def shown(self, *want):
        """右下角有没有这些字。大块区域偶尔一个字都读不出来（背景太亮），再读一次小的。"""
        return self.find(*want, box=(.6, .55, 1, 1), thr=.99) or self.find(*want, box=(.8, .8, 1, 1), thr=.99) or "标准时间" in want and self.page()

    def page(self):
        """是不是选场页：看右下角的 ○ 和标准时间的数字，字读不出来时靠它。返回标准时间，不是就返回 None。"""
        if self.f is None:
            return None
        if not hasattr(Traveler, "_dig"):
            Traveler._dig = Digits()
        ic = icons(self.f)
        return panel_par(self.f, Traveler._dig) if list(ic) == ["circle"] and not ic["circle"][1] else None

    def until(self, *want, limit=15., box=(0, 0, 1, 1), thr=.75):
        end = time.perf_counter() + limit
        while time.perf_counter() < end:
            t = self.find(*want, box=box, thr=thr)
            if t:
                return t
            self.wait(.25)
        return None

    def fail(self, msg):
        self.r.pad.neutral()
        d = self.r.data / "menu"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"travel_{time.strftime('%m%d_%H%M%S')}.png"
        if self.f is not None:
            cv2.imencode(".png", self.f)[1].tofile(str(p))
        raise MenuStop(f"{msg}\n  画面上的字：{[t.s for t in getattr(self, 'txt', [])][:20]}\n  截图：{p}")

    # ---- 各步 ----
    def on_foot(self):
        """从比赛/结算/选场页退到街上。"""
        clear, menu = 0, getattr(self.r, "last", None) is None      # 刚飞完一场：结算页按过 ○，还有二十来秒过场才到选场页
        for _ in range(40):
            if self.shown("标准时间", "退出", "重试", "下一", "开始比赛"):
                race = any(w in t.s for t in self.txt for w in ("重试", "下一"))
                clear, menu = 0, not race                 # 从比赛里退出来，先放十来秒过场，然后一定会到选场页
                self.push(2.8, "circle")                  # 比赛中要长按，选场页短按就行，长按也认
                self.wait(3.5)
            else:
                clear += 1
                if clear >= (4 if menu else 22):
                    return
                self.wait(1.)
        self.fail("退不出赛场")

    def phone(self, site):
        """叫车去 site。"""
        miss = 0
        for k in range(10):
            if self.shown("标准时间", "重试"):      # 其实还在赛场里
                self.on_foot()
            for _ in range(5):                    # 手机已经开着、停在别的页面（比如聊天）：先一层层退到收起来
                if not self.find("返回", "滚动", "选择", box=(.8, .8, 1, 1), thr=.99):
                    break
                self.tap("circle", then=1.2)
            self.tap("up", hold=.2, then=2.)
            if not self.find("提醒", "选择", box=(.8, .8, 1, 1), thr=.99):
                self.wait(1)
                continue
            self.tap("right", "right", then=.8)
            self.tap("cross", then=2.5)
            t = self.until("新目的地", "更改目的地", "取消坐我行", limit=5, thr=.9)
            if t and "取消" in t.s:               # 上次叫的车还在：先取消，再打开一次
                self.tap("cross", then=3)
                t = self.find("新目的地", "更改目的地", thr=.9)
            if t and "更改" in t.s:               # 地图上已有标记点，直接给出了去那里的行程：改掉
                self.tap("down", "down", then=.6)
            if t:
                break
            miss += 1
            bad = self.find("无效", "接送点", "稍后再试", box=(.38, .3, .64, .95), thr=.6) or miss >= 2      # 字太小时读不出来：两次没打开也算
            for _ in range(3):                    # 有一下没按上，点进了别的：退到收起手机，重来
                if self.find("选择", "退出", "返回", box=(.8, .8, 1, 1), thr=.99):
                    self.tap("circle", then=1.2)
            if bad:                               # 离马路太远，这里叫不到车：换个方向走一段再叫
                self.say("  这里叫不到车，走开一段再试")
                self.stray(k)
        else:
            self.fail("手机里没有打开“坐我行”")
        self.tap("cross", then=3.5)
        self.tap("down", "down", then=.8)
        self.tap("right", then=1.)
        self.pick(site)

    def wet(self, far=22):
        """小地图正前方（朝上）不远处是不是水。"""
        w = self.water()
        x, y = int((self.ME[0] * 1280 - 21) / 2), int((self.ME[1] * 720 - 588) / 2)
        me = w[max(0, y - 8):y + 9, max(0, x - 8):x + 9]
        if me.mean() > .8:                        # 脚下四周全“是水”：夜里把房子认成了水，或者人已经在水里，这时不作数
            return False
        return bool(w[max(0, int(y - far)):max(0, y - 5), max(0, x - 3):x + 4].any())

    def beside(self, s, far=20):
        """小地图上自己的右边（s>0）或左边不远处是不是水。横向没有压扁，同样的格数比正前方近。"""
        w = self.water()
        x, y = int((self.ME[0] * 1280 - 21) / 2), int((self.ME[1] * 720 - 588) / 2)
        if w[max(0, y - 8):y + 9, max(0, x - 8):x + 9].mean() > .8:
            return False
        q = w[max(0, y - 3):y + 4, x + 6:x + far] if s > 0 else w[max(0, y - 3):y + 4, max(0, x - far + 1):x - 5]
        return bool(q.any())

    def sidle(self, sec, s):
        """侧着走 sec 秒，每半秒看一眼那一侧：是水就停。返回走完没有。"""
        end = time.perf_counter() + sec
        while time.perf_counter() < end:
            if self.beside(s):
                return False
            self.push(min(.5, max(.1, end - time.perf_counter())), "lx+" if s > 0 else "lx-")
        return True

    def lane(self, p, a):
        """正对着的那条路虽窄（栈桥、船闸），沿线左右各留一格都是干的：可以走。只看正前方一大片的话，桥两边的水会让人不敢上桥。"""
        if abs(a) > 8:
            return False
        w = self.water()
        x, y = (self.ME[0] * 1280 - 21) / 2, (self.ME[1] * 720 - 588) / 2
        dx, dy = (p[0] - 21) / 2 - x, (p[1] - 588) / 2 - y
        n = math.hypot(dx, dy)
        if n < 3:
            return False
        q = np.arange(3., min(n, 13.), .5)[:, None]
        for o in (-1, 0, 1):                      # 左、中、右三条线
            X, Y = (x + q * dx / n - o * dy / n).round().astype(int), (y + q * dy / n + o * dx / n).round().astype(int)
            if w[np.clip(Y, 0, 56), np.clip(X, 0, 100)].any():
                return False
        return True

    def inland(self):
        """往哪边走能到马路：小地图上的公交站；没有就朝剧情任务的粉色圆标（都在街边），走一段就行，不用走到。"""
        g = cv2.resize(self.f, (1280, 720))[570:, :260]
        h, s, v = (q.astype(int) for q in cv2.split(cv2.cvtColor(g, cv2.COLOR_BGR2HSV)))
        pink = ((h > 160) & (h < 176) & (s > 95) & (v > 170)).astype(np.uint8)
        n, _, st, c = cv2.connectedComponentsWithStats(pink, connectivity=8)
        c = [(st[i, 4], *c[i]) for i in range(1, n) if st[i, 4] > 40 and max(st[i, 2], st[i, 3]) < 26]
        far = self.kerb()
        if far:                                   # 叫到过车：它停的那边一定是马路
            return far
        bus = self.bus()
        return bus if bus else (float(max(c)[1]), float(max(c)[2]) + 570) if c else None

    def bus(self):
        """小地图上白色的公交车正面图标。"""
        f = Path(__file__).with_name("bus.png")
        if not f.exists():
            return None
        if not hasattr(Traveler, "_bus"):
            Traveler._bus = cv2.imdecode(np.fromfile(str(f), np.uint8), 0)
        g = cv2.resize(self.f, (1280, 720))[570:, :260].min(2)
        _, v, _, p = cv2.minMaxLoc(cv2.matchTemplate(g, Traveler._bus, cv2.TM_CCOEFF_NORMED))
        h, w = Traveler._bus.shape
        return (p[0] + w / 2, p[1] + 570 + h / 2) if v > .75 else None

    def stray(self, k):
        """叫不到车：朝马路那边走一段再叫。走着走着前面是水就停，绝不下水。"""
        if self.wet(12):
            self.turn(170)
            self.wait(.4)
        self.strays = getattr(self, "strays", 0) + 1
        for _ in range(8 if self.strays % 2 else 0):      # 图标可能被镜头挡在地图外：转一圈找。上回照图标走没走出去（绿篱、围栏挡着），这回往开阔处走
            if self.inland():
                self.walk(self.inland, lambda: False, 50, shy=True)
                return
            self.turn(45)
            self.wait(.4)
        gray = lambda: cv2.resize(cv2.cvtColor(self.f[int(.1 * len(self.f)):int(.75 * len(self.f))], cv2.COLOR_BGR2GRAY), (96, 54)).astype(float)
        for j in range(8):
            if not self.wet():
                go, was = 0, gray()
                self.r.pad._key("ly+", True)
                try:
                    for n in range(16):           # 走起来画面一直在变；顶着墙时只有镜头晃一下，然后就不动了
                        self.wait(.4)
                        now = gray()
                        go, was = go + 1 if np.abs(now - was).mean() > 2.5 else 0, now
                        if self.wet(14) or n > 2 and not go:
                            break
                finally:
                    self.r.pad._key("ly+", False)
                if go >= 8:
                    return
            self.turn(80)
            self.wait(.4)

    def pick(self, site):
        """地图的活动列表已经打开：找到“顶趣无人机”，再找到地点，叫车。"""
        self.seek(("顶趣无人机",), 20, "活动列表里没有找到“顶趣无人机”")
        self.tap("right", then=1.2)
        self.seek(names(site), 16, f"列表里没有【{BY_ID[site][1]}】")
        self.wait(1.5)                            # 等地图移到那里，不然会把路过的地方设成目的地
        self.call(site)

    def call(self, site):
        """光标停在地点上：设为目的地，再叫车。每一步都看到结果才算数。"""
        sure = False
        for _ in range(4):
            if not sure:                          # 地图上弹出的说明写着“顶趣无人机：地点”；行程页写的是街区名，常常对不上
                self.look((.28, 0, 1, 1))
                sure = any("顶趣" in t.s and any(like(re.split("[:：]", t.s)[-1], w) >= .7 for w in names(site)) for t in self.txt)
            self.tap("cross", then=1.)
            if self.until("呼叫", "搭乘", limit=5, thr=.9):
                if sure or any(like(t.s, w) >= .7 for t in self.txt for w in names(site)):
                    break
                for g in (1.8, 1.4, 2.2):         # 手机屏幕偏暗，那一行常常读不出来：提亮了再读
                    self.wait(.1)
                    sure = sure or area(self.ocr.read(np.clip(self.f * g, 0, 255).astype(np.uint8), (.36, .2, .64, .4)), site)
                if sure:
                    break
                self.fail("行程页上的目的地不对")
        else:
            self.fail("选了地点，却没出来叫车页")
        for _ in range(3):
            self.tap("cross", then=2.)
            if not self.find("呼叫", "搭乘", thr=.9):
                return
        self.fail("叫车按钮按不动")

    def selected(self):
        """列表里高亮的那一行（白底或亮底黑字）的文字。"""
        h, w = self.f.shape[:2]
        g = cv2.cvtColor(self.f, cv2.COLOR_BGR2GRAY)
        best = None
        for t in self.txt:
            if not t.s or t.x > .27 or not .1 < t.y < .92:
                continue
            y0, y1 = int((t.y - .012) * h), int((t.y + .012) * h)
            x0, x1 = int(t.x0 * w), int(min(1., t.x1 + .02) * w)
            v = float(np.median(g[max(0, y0):y1, x0:x1])) if x1 > x0 else 0.
            if best is None or v > best[0]:
                best = v, t
        return best

    def seek(self, want, n, err):
        """光标一格格往下移，直到高亮行就是要找的。"""
        self.seen = []
        for k in range(n + 1):
            for _ in range(6):                    # 地图刚移动时会读不出字：没读到就再读，不能跳过这一行
                self.look((0, 0, .28, 1))
                b = self.selected()
                if b and b[0] > 150:
                    break
                self.wait(.25)
            self.seen.append((b[1].s, round(b[0])) if b else None)
            if b and b[0] > 150 and any(like(b[1].s, w) >= .7 for w in want):
                return
            self.tap("down", then=.35)
        self.fail(f"{err}\n  光标经过：{self.seen}")

    def go(self, site):
        self.say(f"去【{BY_ID[site][1]}】")
        self.on_foot()
        self.road, self.strays = None, 0
        if self.r_site() in BACK and self.r_site() != site:      # 岛上叫不到车：先自己走回码头
            self.say("  先坐渡轮离开岛")
            follow(self, BACK[self.r_site()])
        for k in range(5):
            self.phone(site)
            if self.ride():
                break
            self.say("  没赶上车，先走到马路边再叫")
            self.stray(k)
        else:
            self.fail("没走到车旁边")
        if site in GO:                            # 车只送到水边，剩下的自己走
            self.until_out()
            follow(self, GO[site])
            self.walk_van(self.near)
            return
        self.walk_van()

    def r_site(self):
        return getattr(self.r, "site", None)      # 刚飞完的地点

    # ---- 小地图 ----
    ME = (.0953, .939)                            # 自己在画面上的位置；朝上就是镜头朝向

    def car(self):
        """小地图上白色的车图标，返回画面坐标（按 1280x720）。"""
        if not hasattr(Traveler, "_car"):
            b = np.fromfile(str(Path(__file__).with_name("car.png")), np.uint8)
            Traveler._car = np.float32(cv2.imdecode(b, 1).min(2))
        white = lambda a, lo, hi: np.clip((a - lo) / (hi - lo), 0, 1).astype(np.float32)      # 只比白色的部分，不受地图底色影响
        f = np.float32(cv2.resize(self.f, (1280, 720))[570:, :260].min(2))
        best = (0,)
        for hi in (150, 190):                     # 小地图是半透明的，图标有时发灰
            g = white(f, hi - 70, hi)
            for z in (.9, 1., 1.1):
                t = white(cv2.resize(Traveler._car, None, fx=z, fy=z), 130, 200)
                r = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
                q = cv2.boxFilter(g, -1, t.shape[::-1], anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)[:r.shape[0], :r.shape[1]] * t.size / t.sum()
                r[(q < .4) | (q > 1.7)] = 0       # 全黑、全白的地方相关系数没有意义
                _, v, _, p = cv2.minMaxLoc(r)
                if v > best[0]:
                    best = v, p[0] + t.shape[1] / 2, p[1] + 570 + t.shape[0] / 2
        if best[0] > .58:
            return best[1:]
        if not hasattr(Traveler, "_car2"):        # 带黑边的整个图标：背景是白地面时上面那种认不出
            Traveler._car2 = cv2.imdecode(np.fromfile(str(Path(__file__).with_name("car2.png")), np.uint8), 0)
        _, v, _, p = cv2.minMaxLoc(cv2.matchTemplate(np.uint8(f), Traveler._car2, cv2.TM_CCOEFF_NORMED))
        return (p[0] + 7.5, p[1] + 578.) if v > .6 else None

    def goal(self):
        """小地图上目的地的图标：蓝底方块，外面一圈青色弧线（别的蓝方块没有；导航路线也是青色，但不带方块）。"""
        g = cv2.resize(self.f, (1280, 720))[570:, :260].astype(int)
        b, gr, r = g[..., 0], g[..., 1], g[..., 2]
        cyan = (gr > 140) & (b > 120) & (gr - r > 60) & (abs(b - gr) < 70)
        blue = ((b > 170) & (b - r > 50) & (b - gr > 25)).astype(np.uint8)
        n, _, st, c = cv2.connectedComponentsWithStats(blue, connectivity=8)
        best = None
        for i in range(1, n):
            if st[i, 4] < 25 or max(st[i, 2], st[i, 3]) > 24:
                continue
            x, y = c[i]
            m = cyan[max(0, int(y) - 16):int(y) + 17, max(0, int(x) - 16):int(x) + 17].sum()
            if m > 12 and (best is None or m > best[0]):
                best = m, float(x), float(y) + 570
        return best[1:] if best else self.icon()

    def icon(self):
        """小地图上报名点的图标本身：走近以后导航会自己取消，外面那圈青色弧线就没了。"""
        if not hasattr(Traveler, "_van"):
            Traveler._van = cv2.imdecode(np.fromfile(str(Path(__file__).with_name("van.png")), np.uint8), 1)
        g = cv2.resize(self.f, (1280, 720))[570:, :260]
        best = (0,)
        for z in (.93, 1., 1.07):
            t = cv2.resize(Traveler._van, None, fx=z, fy=z)
            _, v, _, p = cv2.minMaxLoc(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED))
            if v > best[0]:
                best = v, p[0] + t.shape[1] / 2, p[1] + 570 + t.shape[0] / 2
        self.icon_v = best[0]
        return best[1:] if best[0] > .63 else None

    def near(self):
        """小地图上离自己最近的报名点图标，不管导航指着谁。"""
        self.icon()
        g = cv2.resize(self.f, (1280, 720))[570:, :260]
        r = cv2.matchTemplate(g, Traveler._van, cv2.TM_CCOEFF_NORMED)
        y, x = np.nonzero(r > .6)
        if not len(x):
            return self.icon()
        h, w = Traveler._van.shape[:2]
        q = [(a + w / 2, b + h / 2 + 570) for a, b in zip(x, y)]
        return min(q, key=lambda c: self.bearing(c)[1])

    def bearing(self, p):
        """小地图上一点在镜头前方偏右多少度、离多远（像素）。"""
        dx, dy = p[0] - self.ME[0] * 1280, self.ME[1] * 720 - p[1]
        return math.degrees(math.atan2(dx, dy * self.TILT)), math.hypot(dx, dy)

    TILT = 1.7                                    # 小地图是斜着看的，纵向压扁了这么多（转一圈，两个远处图标的夹角不变，量出来的）

    def north(self):
        """小地图边上的指北标记在镜头右边多少度。"""
        if not hasattr(Traveler, "_north"):        # 白天、阴天、夜里各一个样子，放大三倍竖着排
            g = cv2.imdecode(np.fromfile(str(Path(__file__).with_name("north3.png")), np.uint8), 0)
            Traveler._north = np.vsplit(g, 3)
        g = cv2.resize(cv2.resize(self.f, (1280, 720))[570:, :260].max(2), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        best = (0., None)
        for t in Traveler._north:
            r, h = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED), t.shape[0] / 2
            y, x = np.mgrid[:r.shape[0], :r.shape[1]]
            x, y = (x + h) / 3, (y + h) / 3 + 570
            r[(abs(x - 21.5) > 2) & (abs(x - 222.5) > 2) & (abs(y - 589.5) > 2) & (abs(y - 701) > 2)] = -1      # 标记只会贴在地图边框上
            _, v, _, p = cv2.minMaxLoc(r)
            best = max(best, (v, (x[p[1], p[0]], y[p[1], p[0]])), key=lambda c: c[0])
        return self.bearing(best[1])[0] if best[0] > .7 else None

    road = None                                   # 上次叫的车停在哪个方位（从正北顺时针，度）

    def kerb(self):
        """车在哪：看得见图标就用图标，顺便记下方位；图标没了（司机走了、贴着边认不出）就照记下的方位给一个远处的点。"""
        c, n = self.car(), self.north()
        if c:
            a = self.bearing(c)[0]
            if n is not None:
                self.road = a - n
            if 34 < c[0] < 210 and 600 < c[1] < 688:      # 图标在小地图里面：就在那儿
                return c
        elif self.road is None or n is None:
            return None
        else:
            a = self.road + n
        w, x0, y0 = self.water(), (self.ME[0] * 1280 - 21) / 2, (self.ME[1] * 720 - 588) / 2
        to = lambda d, k: (x0 + k * math.sin(math.radians(d)), y0 - k * math.cos(math.radians(d)) / self.TILT)
        for off in (0, 20, -20, 40, -40, 60, -60, 80, -80, 105, -105):      # 图标贴着边：还远，只知道方向。直着去是水，就偏开最少的角度
            q = [to(a + off, k) for k in range(5, 27)]
            if not any(0 <= x < 101 and 0 <= y < 57 and w[int(y), int(x)] for x, y in q):
                break
        x, y = to(a + off, 26)
        return float(np.clip(x, 2, 98)) * 2 + 21, float(np.clip(y, 2, 54)) * 2 + 588

    def water(self):
        """小地图上哪些地方是水（夜里紫色，白天青蓝色，蓝比红多四成八以上，房子最多两成；夜里房子的颜色也像水，反正都走不过去）。返回缩小一半的布尔图。"""
        m = cv2.medianBlur(cv2.resize(self.f, (1280, 720))[588:702, 21:223], 5).astype(int)
        b, g, r = m[..., 0], m[..., 1], m[..., 2]
        w = np.where(g > 75, (b - r > .32 * b) & (b - g > -3), (b - g > 18) & (b - r > 14))       # 夜里水偏紫，房子、铁路带偏灰蓝（差 13～17）
        if (g > 75).mean() < .5 and w.any():      # 夜里陆地是暗蓝色（蓝约 40），水亮一倍
            w &= b > max(50, .65 * np.percentile(b[w], 90))
        w = cv2.resize(w.astype(np.uint8), (101, 57), interpolation=cv2.INTER_AREA) > 0
        n, lab, st, _ = cv2.connectedComponentsWithStats(w.astype(np.uint8), connectivity=4)
        w = w & np.isin(lab, [i for i in range(1, n) if st[i, 4] >= 80])      # 小块是图标，不是水
        w[:3], w[-3:] = w[3], w[-4]               # 边框的颜色不算数，照里面一格的
        w[:, :3], w[:, -3:] = w[:, 3:4], w[:, -4:-3]
        return w

    def dry(self, p):
        """去 p 该先朝小地图上哪一点走：沿不下水的路找；实在没有干路，就从水面最窄的地方过。"""
        w = self.water()
        a = (int((self.ME[0] * 1280 - 21) / 2), int((self.ME[1] * 720 - 588) / 2))
        b = (int(np.clip((p[0] - 21) / 2, 1, 99)), int(np.clip((p[1] - 588) / 2, 1, 55)))
        for x, y in (a, b):                       # 自己和目的地的图标盖住了底色
            w[max(0, y - 5):y + 6, max(0, x - 5):x + 6] = False
        if not w[tuple(np.linspace(a[::-1], b[::-1], 60).round().astype(int).T)].any():
            return p                              # 直着走就行
        near = cv2.dilate(w.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        cost = np.where(w, 40., np.where(near, 4., 1.))
        best, back, heap = np.full(w.shape, np.inf), {}, [(0., a)]
        best[a[1], a[0]] = 0
        while heap:
            c, q = heapq.heappop(heap)
            if q == b:
                break
            if c > best[q[1], q[0]]:
                continue
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    x, y = q[0] + dx, q[1] + dy
                    if (dx or dy) and 0 <= x < 101 and 0 <= y < 57:
                        n = c + cost[y, x] * math.hypot(dx, dy)
                        if n < best[y, x]:
                            best[y, x], back[x, y] = n, q
                            heapq.heappush(heap, (n, (x, y)))
        way = [b]
        while way[-1] != a and way[-1] in back:
            way.append(back[way[-1]])
        way = way[::-1]
        self.way = way
        i = min(len(way) - 1, 9)                  # 先朝前面一小段走，拐角处不会抄近路下水
        return way[i][0] * 2 + 21., way[i][1] * 2 + 588.

    def turn(self, a):
        """镜头转 a 度（右为正）。"""
        self.push(max(.07, abs(a) / 185), "rx+" if a > 0 else "rx-")

    def face(self, where, tol=12, tries=8):
        see, where = where, lambda: (lambda p: p and self.dry(p))(see())
        for _ in range(tries):
            p = where()
            if p is None:
                self.turn(50)
                self.wait(.5)
                continue
            a, d = self.bearing(p)
            if abs(a) < tol or d < 5:
                return True
            self.turn(a)
            self.wait(.45)
        return False

    def walk(self, where, done, limit=60., shy=False):
        """朝 where() 走，边走边修方向；卡住先翻过去，翻不动再往旁边绕；done() 成立时停。"""
        end, lost, still, side, stuck, was, same, climbs = time.perf_counter() + limit, 0, 0, 1, 0, None, 0, 0
        round_ = close = 0
        self.wait(.05)
        self.face(where)
        pad, wets = self.r.pad, 0
        pad._key("ly+", not (shy and self.wet(11)))
        try:
            while time.perf_counter() < end:
                old = self.f
                self.wait(.45)
                if done():
                    return True
                p = to = where()
                p = p and self.dry(p)
                lost = 0 if p else lost + 1
                if lost >= 3:                     # 小地图上没有目标：站住等它出现，别闷头往前走
                    pad._key("l3", False)
                    pad._key("ly+", False)
                    self.turn(50)                 # 图标贴着小地图边缘时认不出，转一转镜头就挪开了
                    still = 0
                    continue
                a, d = self.bearing(p) if p else (0., 99.)
                # 按住左摇杆疾跑：离得远、方向正、前面一大段没水才跑；拐弯、上桥、到跟前都改回慢跑
                pad._key("l3", bool(p) and abs(a) <= 14 and d > 40 and climbs == stuck == 0 and not self.wet(22) and not self.wet(11))
                if shy and self.wet(min(11, d / 2)) and not (p and self.lane(p, a)):      # 目标比水近就不用怕。 再往前就下水了：站住，转到干的方向再走
                    pad._key("ly+", False)
                    wets += 1
                    if wets > 12:
                        return False
                    self.turn(max(-90, min(90, a)) if abs(a) > 8 else 45 if wets % 6 < 3 else -45)
                    self.wait(.4)
                    was, still, same = None, 0, 0
                    continue
                wets = 0
                pad._key("ly+", True)
                k = [cv2.resize(cv2.cvtColor(q[int(.1 * len(q)):int(.75 * len(q))], cv2.COLOR_BGR2GRAY), (96, 54)).astype(float) for q in (old, self.f)]
                still = still + 1 if np.abs(k[0] - k[1]).mean() < 2.5 else 0
                same = same + 1 if to and was and math.dist(to, was) < .8 else 0       # 画面在动（草、行人），人却没挪窝
                was = to
                close = close + 1 if p and d < 18 else 0        # 到跟前了却一直没有提示：多半贴着车身来回滑，门在另一面
                shove = self.find("猛推", box=(.7, .8, 1, 1), thr=.99)
                if (still >= 3 or same >= 4) and not shove and climbs <= (stuck if d >= 18 else 0) and not self.wet(16):      # 栏杆外面是水就绝不翻。 围栏、矮墙：正对目标，边往前走边按 ✕ 翻过去
                    climbs, still, same = climbs + 1, 0, 0
                    if abs(a) > 14:
                        pad._key("ly+", False)
                        self.turn(max(-90, min(90, a)))
                        pad._key("ly+", True)
                        self.wait(.4)
                    pad._key("cross", True)
                    self.wait(.2)
                    pad._key("cross", False)
                    self.wait(1.8)
                elif still >= 3 or same >= 4 or shove or close >= 6:     # 翻不动，或者顶在车上：退一步，侧着走一段
                    pad._key("ly+", False)
                    self.push(.5, "ly-")
                    stuck += 1                    # 左右轮着绕，一次比一次远：目标在车的另一侧时，走短了绕不过车身
                    ring = bool(p) and d < 18         # 已经贴着目标：认准一个方向绕着转，每挪一步看一眼；转够一圈还没有再换方向
                    dry = self.sidle(1.8 if ring else min(6., 1.2 * stuck), side)
                    if done():
                        return True
                    round_ = round_ + 1 if ring else 0
                    side, still, same, close = side if ring and round_ % 7 and dry else -side, 0, 0, 0
                    if self.wet(12):              # 绕到水边了：转身离开
                        self.turn(120)
                    pad._key("ly+", True)
                elif p and abs(a) > 14 and d > 4:
                    if abs(a) > 35 and d < 60:    # 离得近还边跑边转，会一直绕着目标打圈：站住转好再走
                        pad._key("ly+", False)
                    self.turn(max(-90, min(90, a)))
        finally:
            pad._key("l3", False)
            pad._key("ly+", False)
        return False

    def ride(self):
        """等车到、走过去上车、跳过车程。"""
        def prompt():
            t = self.find("司机", box=(.6, .7, 1, 1), thr=.99)      # “司机正在赶来/已到达”是通知，不是上车提示
            return t if t and not any(w in q.s for q in self.txt for w in ("赶来", "到达", "抵达", "坐我行")) and not self.door() else None
        for _ in range(3):                        # 站在面包车旁边时，△ 会先打开面包车：退开几步
            if not self.door():
                break
            self.push(2.2, "ly-")
            self.wait(.5)
        end = time.perf_counter() + 90
        while time.perf_counter() < end:
            if prompt():
                break
            if any(w in t.s for t in self.txt for w in ("没能找到", "找不到您", "附近没")):      # 司机走了、附近没有司机：这趟不收钱
                return False
            if self.car() or self.find("已到达", "已经到达", thr=.99, fresh=False) or time.perf_counter() > end - 65:
                gone = lambda: any("没能找到" in t.s for t in self.find("坐我行", box=(.7, .8, 1, 1)) and self.txt or [])
                if self.walk(self.kerb, lambda: prompt() or gone(), 60, shy=True) and not gone():
                    break
        else:
            return False
        self.tap("triangle", then=6)
        self.skip()
        return True

    def skip(self):
        """按住 L2 出现“跳过行驶过程”时按住 △。"""
        pad, paid = self.r.pad, False
        for _ in range(8):
            t = None if paid else self.find("确认", box=(.6, .7, 1, 1), thr=.99)
            if t and any("行程" in q.s for q in self.txt):       # 有时上车后要再确认一次车费；叫车时已经核对过地名
                m = re.search(r"\d+", t.s)
                if not m or int(m[0]) > 400:
                    self.fail(f"车费不对劲：{t.s}")
                self.tap("cross", then=4)
                paid = True                       # 只付一次
            pad._key("l2", True)
            self.wait(1)
            ok = self.find("跳过", "行驶过程", box=(.6, .5, 1, 1), thr=.9)
            if ok:
                self.push(2.8, "triangle")
            pad._key("l2", False)
            if ok:
                self.wait(9)
                return
            self.wait(3)
        self.fail("车上没有出现“跳过行驶过程”")

    def door(self):
        """面包车侧门的提示。"""
        return self.find("报名费", "支付报名", "顶趣无人机", box=(.27, .2, .9, .9), thr=.8)          # 左上角的说明文字里也有“报名费”，不算

    def steady(self, n=5):
        """站住了多读几次：提示是白字，压在车身的字上时常有一两次读不出来。"""
        for k in range(n):
            if k:
                self.wait(.3)
            if self.door():
                return True
        return False

    def walk_van(self, where=None):
        """下车后走到面包车侧门，付报名费（去过的地点是直接打开）。"""
        self.until_out()
        if not self.door() and not self.walk(where or self.goal, self.door, 150, shy=True):
            p = self.near()                       # 已经贴着车绕了半天还没有提示：地点关着，重进一次；离得远就是路没走通，接着走
            if p and self.bearing(p)[1] < 25:
                from .reload import reload
                reload(self)
                where = self.near
            if not self.walk(where or self.goal, self.door, 200, shy=True):
                self.fail("没走到面包车侧门")
        end, page = time.perf_counter() + 200, lambda sec: self.until("开始", "标准时间", "退出", limit=sec, box=(.5, .5, 1, 1), thr=.99)
        while time.perf_counter() < end:
            self.wait(1.2)                        # 等人站稳，提示还在晃的时候按了不算
            if not self.steady():                 # 跑过头了，提示一闪就没：往回一点点挪，再不行就重新走过去
                for key in ("ly-", "ly+", "lx-", "lx+"):
                    self.push(.35, key)
                    self.wait(.6)
                    if self.steady(3):
                        break
                else:
                    self.walk(where or self.near, self.door, 40, shy=True)
                continue
            self.push(2.6, "triangle")
            if page(6):
                break
            if not self.steady() and page(20):      # 提示没了：按上了，等页面出来；提示还在说明没付成，再按一次不会多扣钱
                break
        else:
            self.fail("没有进入选场页")
        self.say("到了，选场页已打开")

    def until_out(self):
        """等下车：小地图上有目标，且右下角没有司机的提示。"""
        self.wait(.1)
        end = time.perf_counter() + 40
        while time.perf_counter() < end:
            if self.goal() and not self.find("司机", box=(.6, .7, 1, 1), thr=.99):
                self.wait(1.5)
                return
            if self.f[:int(.03 * self.f.shape[0])].max() < 12:      # 上边一条黑：站久了的待机镜头，动一下就退出来
                self.push(.15, "ly+")
            self.wait(1)

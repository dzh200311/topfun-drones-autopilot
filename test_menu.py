"""menu.py / run.py 的测试：用假的游戏画面和手柄，不碰 chiaki。  python test_menu.py"""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

os.environ["TOPFUN_LANG"] = "zh"             # 下面核对的是中文输出
import run
from topfun import menu, race
from topfun.courses import BY_ID
from topfun.hud import Digits
from topfun.menu import MenuStop, SiteRunner
from topfun.race import Stop

H, W = 720, 1280
SITE = "buckskin"
PARS = [p for _, p in BY_ID[SITE][2]]
FPS = 20
FONT = Digits().t[-10:]
BG = cv2.GaussianBlur(np.random.default_rng(1).integers(40, 170, (H, W, 3), np.uint8), (0, 0), 3) // np.uint8([3, 1, 2])   # 带点颜色，免得被当成灰屏


class Game:
    """按已知规则走的假游戏，同时充当画面来源和手柄。"""

    def __init__(self, state="select", unlocked=1, **kw):
        self.t = self.ts = 0.0
        self.st, self.race, self.cur, self.unlocked = state, 0, 0, unlocked
        self.down, self.since, self.log, self.fresh = set(), {}, [], True
        self.closed, self.old = False, None
        self.times = []                  # 每次飞完的用时，用完后一律 50 秒
        self.deaf = {}                   # 键 -> 前几次按下不起作用
        self.start_as = None             # 选了别的场却开始这一场
        self.freeze = None               # (画面, 秒数)：进入该画面后断流
        self.paid = 0
        self.icons = ("cross", "square", "circle")
        self.__dict__.update(kw)

    # ---- 手柄 ----
    def button(self, name, on):
        if on and name not in self.down:
            self.down.add(name)
            self.log.append(name)
            self.since[name] = self.t
            if self.deaf.get(name, 0) > 0:
                self.deaf[name] -= 1
                self.since[name] = 1e9
        elif not on:
            self.down.discard(name)

    def fly(self, forward=0., yaw=0., climb=0., strafe=0.):
        (self.down.add if forward else self.down.discard)("ly+")

    def neutral(self):
        self.down.clear()

    def held(self, name):
        return self.t - self.since[name] if name in self.down else -1

    def filling(self, name):
        """按住生效时灰环会变样。"""
        return self.held(name) >= 0

    # ---- 游戏 ----
    def go(self, st):
        self.st, self.ts = st, self.t
        self.since = {k: 1e9 for k in self.since}          # 换画面后，旧的按住不算数

    def begin(self, i, st):
        self.race = i if self.start_as is None else self.start_as
        self.start_as = None
        self.go(st)

    def step(self, dt):
        self.t += dt
        el = self.t - self.ts
        s = self.st
        if s == "pay" and self.held("triangle") > 1:
            self.paid += 1
            self.go("select")
        elif s == "select":
            if self.held("down") > .05 and self.cur + 1 < self.unlocked:
                self.cur += 1
                self.since["down"] = 1e9
            elif self.held("up") > .05 and self.cur:
                self.cur -= 1
                self.since["up"] = 1e9
            elif self.held("cross") > .05:
                self.begin(self.cur, "cut")
        elif s == "walk" and el > 12:
            self.go("select")
        elif s == "cut" and el > 6 or s == "black" and el > 1.5:
            self.go("count")
        elif s == "count" and el > 3.4:
            self.go("race")
        elif s == "race":
            if self.held("square") > 1 and not getattr(self, "noretry", False):
                self.begin(self.race, "black")
            elif self.held("circle") > 1:
                self.noretry = False
                self.go("select")
        elif s == "done" and el > 3:
            self.go("result")
        elif s == "result":                                # 灰环图标：要按住约 0.8 秒
            if self.held("cross") > .8 and "cross" in self.icons:
                self.begin(self.race + 1, "black")
            elif self.held("square") > .8:
                self.begin(self.race, "black")
            elif self.held("circle") > .8:
                self.go("world")
            elif self.held("triangle") > 1 and "triangle" in self.icons:
                self.paid += 1
                self.go("select")

    # ---- 画面 ----
    def digits(self, im, sec, x, y, gh):
        gw = round(gh * .55)
        for i, c in enumerate(f"{int(sec // 60):02d}{int(sec % 60):02d}{int(sec * 1000 + .5) % 1000:03d}"):
            g = cv2.resize(FONT[int(c)], (gw, gh), interpolation=cv2.INTER_CUBIC).clip(0, 1)[..., None]
            a = im[y:y + gh, x:x + gw]
            a[:] = (a * .5 * (1 - g) + 255 * g).astype(np.uint8)
            x += gw + (5 if i in (1, 3) else 2)

    def icon(self, im, name, y, ring):
        c, d = (round(.972 * W), round(y * H)), round(20 * H / 684)
        if ring:
            cv2.circle(im, c, 15, (20, 20, 20), -1)
            cv2.circle(im, c, 14, (115, 115, 115), -1)
            cv2.circle(im, c, 11, (30, 30, 30), -1)
        t = cv2.resize(menu._T[name], (d, d), interpolation=cv2.INTER_CUBIC)
        a = im[c[1] - d // 2:c[1] - d // 2 + d, c[0] - d // 2:c[0] - d // 2 + d]
        m = np.hypot(*np.mgrid[-d / 2 + .5:d / 2, -d / 2 + .5:d / 2]) < d * .46
        a[m] = t[m][:, None]

    def render(self):
        s = self.st
        if s == "black":
            return np.zeros((H, W, 3), np.uint8)
        im = np.roll(BG, int(self.t * 40) % W, 1).copy()
        if s == "select":
            cv2.rectangle(im, (980, 566), (1259, 661), (100, 110, 120), -1)
            self.digits(im, PARS[self.cur], 1160, 575, 16)
            self.icon(im, "circle", .96, False)
        elif s == "pay":
            self.icon(im, "triangle", .96, not self.filling("triangle"))
        elif s == "count" and (self.t - self.ts) % 1.1 < .45:
            t = menu._BIG[3 - int((self.t - self.ts) / 1.1)] if self.t - self.ts < 3.3 else None
            if t:
                a = im[185:258, 612:668]
                on, near = (cv2.resize(m.astype(np.uint8), (56, 73), interpolation=cv2.INTER_NEAREST) > 0 for m in t)
                a[near], a[on] = 30, 250
        elif s in ("race", "done"):
            sec = self.final if s == "done" else self.t - self.ts + .1
            x, y, w, h = int(.855 * W), int(.93 * H), int(.056 * W), int(.036 * H)
            cv2.rectangle(im, (x, y), (int(.985 * W), y + h), (25, 25, 25), -1)
            cv2.rectangle(im, (x, y), (x + w, y + h), (235, 235, 235), -1)
            for i in range(5):
                cv2.rectangle(im, (x + 6 + i * 12, y + 6), (x + 11 + i * 12, y + h - 6), (30, 30, 30), -1)
            self.digits(im, PARS[self.race], x + w + 14, y + 4, h - 8)
            self.digits(im, sec, x + 6, y - int(1.6 * h), int(1.15 * h))
        elif s == "result":
            for i, n in enumerate(self.icons[::-1]):
                if not self.filling(n):
                    self.icon(im, n, .96 - .048 * i, True)
        return im

    def now(self):
        return self.t

    def grab(self):
        if self.freeze and self.st == self.freeze[0] and self.old is not None:
            left = self.freeze[1] - .25
            self.freeze = (self.freeze[0], left) if left > 0 else None
            self.t += .25
            self.ts += .25                                 # 断流时按键也传不过去
            self.since = {k: 1e9 for k in self.since}
            self.fresh = False
            return self.old, self.t
        self.fresh = True
        self.step(1 / FPS)
        self.old = self.render()
        return self.old, self.t

    def close(self):
        self.closed = True


class FastVision:
    """只保留黑屏和去色判断，省掉找环，测试快很多。"""

    def analyze(self, f, t):
        s = f[::16, ::16]
        black = float(np.percentile(s, 98)) < 14
        gray = not black and float(np.percentile(cv2.cvtColor(s, cv2.COLOR_BGR2HSV)[..., 1], 90)) < 60
        return SimpleNamespace(t=t, black=black, gray=gray, fpv=True, motion=1.0)


class FakeProfile:
    def lap(self, rows):
        pass

    def phantom(self, rows):
        return None

    def _twin(self, rows=()):
        return None

    def settle(self):
        return []

    def swap(self, rows=()):
        return []

    def align(self, rows=()):
        return []

    def worse(self, w=5, z0=3.2):
        return None

    def stalled(self, w=6):
        return False

    def __init__(self, path):
        self.path, self.rings, self.psi0 = path, {}, None

    def after(self, *a, **k):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"best": 50.0, "attempts": 1}), "utf8")

    def learn(self, *a):
        pass

    def try_out(self, rows, *a):
        pass

    small = enter = direct = ruler = level = try_out

    def save(self):
        pass


def fake_fly(self, par, prof):
    """代替真正的飞行：飞 3 秒后冲线，成绩取自剧本。"""
    g = self.src
    self.pad.fly(1.)
    self.wait(3)
    self.flown = getattr(self, "flown", []) + [g.race]
    g.final = g.times.pop(0) if g.times else 50.0
    g.go("done")
    self.wait(1.5)
    self.pad.neutral()
    return "finish", g.final, SimpleNamespace(i=20, renum=None, bends={})


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        for p in (mock.patch.object(race, "Profile", FakeProfile), mock.patch.object(SiteRunner, "fly_once", fake_fly),
                  mock.patch.object(race, "Vision", FastVision), mock.patch.object(race, "Heading", mock.MagicMock),
                  mock.patch.object(SiteRunner, "_bias", lambda *a: None, create=True)):      # 朝向校准与菜单无关
            p.start()
            self.addCleanup(p.stop)

    def runner(self, g, **kw):
        self.msg = []
        return SiteRunner(g, g, self.dir, say=self.msg.append, **kw)

    def stops(self, g, races, text, **kw):
        r = self.runner(g)
        with self.assertRaises(MenuStop) as e:
            r.play(SITE, races, **kw)
        self.assertIn(text, str(e.exception))
        self.assertFalse(g.down)
        self.assertTrue(list((self.dir / "menu").glob("stop_*.png")))
        return r


class Menu(Base):
    def test_states(self):
        for st, want in [("select", "select"), ("pay", "pay"), ("count", "count"), ("race", "race"),
                         ("result", "result"), ("black", "black"), ("world", "none"), ("cut", "none")]:
            r = self.runner(Game(st))
            r.site = SITE
            got = [r.step() for _ in range(4)]
            self.assertEqual(got[-1], want, st)

    def test_whole_site(self):
        g = Game()
        got = []
        r = self.runner(g)
        self.assertTrue(r.play(SITE, [0, 1, 2], on_pass=got.append))
        self.assertEqual((r.flown, got, g.st, g.paid), ([0, 1, 2], [0, 1, 2], "world", 0))
        self.assertFalse(g.down)
        self.assertTrue((self.dir / "menu" / "first_result.png").exists())

    def test_retry_when_slow(self):
        g = Game(times=[120.0, 99.0, 60.0])
        r = self.runner(g)
        self.assertTrue(r.play(SITE, [0]))
        self.assertEqual(r.flown, [0, 0, 0])
        self.assertEqual(g.log.count("square"), 2)

    def test_third_race_only_needs_finishing(self):
        g = Game(unlocked=3, times=[300.0])
        r = self.runner(g)
        self.assertTrue(r.play(SITE, [2]))
        self.assertEqual((r.flown, g.st), ([2], "world"))
        r = self.runner(Game(unlocked=3, times=[300.0, 60.0]))
        r.finish_only = ()                                 # --par：第 3 场也要达标
        self.assertTrue(r.play(SITE, [2]))
        self.assertEqual(r.flown, [2, 2])

    def test_tries_limit(self):
        g = Game(times=[120.0] * 9)
        r = self.runner(g)
        self.assertFalse(r.play(SITE, [0], tries=3))
        self.assertEqual(len(r.flown), 3)

    def test_swap_after_slow(self):
        """没过标准会自动重开本场：这时换场，不能把上一场的倒计时当成要飞的那场"""
        r = self.runner(Game(unlocked=2, times=[500.]))
        self.assertFalse(r.play(SITE, [0], 1, fixed=True))
        self.assertTrue(r.play(SITE, [1], 1, fixed=True))
        self.assertEqual(r.flown, [0, 1])

    def test_select_misread_as_race(self):
        """移动光标后有一阵把选场页错认成比赛画面：等一等再判断；真离开了还是要停"""
        for back in (True, False):
            r = self.runner(Game(unlocked=3))
            o, left = r.settle, [1]

            def settle(limit, skip=()):
                s = o(limit, skip)
                if s == "select" and "down" in r.src.log and left:
                    left.pop()
                    if not back:
                        r.src.go("race")
                    return "race"
                return s
            r.settle = settle
            if back:
                self.assertTrue(r.play(SITE, [2]))
                self.assertEqual(r.flown, [2])
            else:
                with self.assertRaises(MenuStop):
                    r.play(SITE, [2])

    def test_walk_back_to_van(self):
        """退出后走回车边的动画有十来秒，没有任何提示：等到选场页，不要停下"""
        r = self.runner(Game("walk", unlocked=2))
        self.assertTrue(r.play(SITE, [1]))
        self.assertEqual(r.flown, [1])

    def test_choose_later_race(self):
        r = self.runner(Game(unlocked=3))
        self.assertTrue(r.play(SITE, [2]))
        self.assertEqual(r.flown, [2])

    def test_locked(self):
        r = self.stops(Game(unlocked=1), [1], "没解锁")
        self.assertNotIn("cross", r.src.log)

    def test_pay_once(self):
        g = Game("pay")
        self.assertTrue(self.runner(g).play(SITE, [0]))
        self.assertEqual((g.paid, g.log.count("triangle")), (1, 1))

    def test_pay_not_registered(self):
        g = Game("pay", deaf={"triangle": 1})
        self.assertTrue(self.runner(g).play(SITE, [0]))
        self.assertEqual((g.paid, g.log.count("triangle")), (1, 2))
        g = Game("pay", deaf={"triangle": 99})
        self.stops(g, [0], "△ 没有反应")
        self.assertEqual((g.paid, g.log.count("triangle")), (0, 2))

    def test_never_pays_twice(self):
        g = Game("pay")
        go = g.go
        g.go = lambda st: go("pay" if st == "select" else st)      # 付完又回到付费提示
        self.stops(g, [0], "没有反应")
        self.assertEqual((g.paid, g.log.count("triangle")), (1, 1))
        g = Game("pay")                                             # 按住期间断流：不知道付没付，也不再付
        press = g.button
        g.button = lambda n, on: (press(n, on), on and setattr(g, "freeze", ("pay", 12)))
        self.stops(g, [0], "没有反应")
        self.assertEqual(g.log.count("triangle"), 1)

    def test_button_not_registered(self):
        g = Game(deaf={"cross": 2})
        self.assertTrue(self.runner(g).play(SITE, [0, 1]))
        self.assertTrue(any("没有反应" in m for m in self.msg))
        self.stops(Game(deaf={"cross": 99}), [0], "没有反应")

    def test_wrong_race(self):
        g = Game(unlocked=3, start_as=1)                   # 想飞 1，实际开始 2：先飞 2，再去飞 1
        r = self.stops(g, [0, 1, 2], "没有 △")              # 结算页没有 △ 时回不去选场页
        self.assertEqual(r.flown, [1])
        g = Game(unlocked=3, start_as=1, icons=("triangle", "cross", "square", "circle"))
        r = self.runner(g)
        self.assertTrue(r.play(SITE, [0, 1, 2]))
        self.assertEqual((r.flown, g.paid), ([1, 0, 2], 2))
        r = self.runner(Game(unlocked=3, start_as=1))      # 只飞指定的场：开错一次，退回选场页重选
        self.assertTrue(r.play(SITE, [0], fixed=True))
        self.assertEqual(r.flown, [0])

        class Stuck(Game):                                 # 怎么选都开成第 2 场：试两次就停，不能一直转
            def begin(self, i, st):
                self.start_as = 1
                super().begin(i, st)
        r = self.stops(Stuck(unlocked=3), [0], "实际开始的是第 2 场", fixed=True)
        self.assertFalse(hasattr(r, "flown"))

    def test_wrong_site(self):
        r = self.runner(Game())
        with self.assertRaisesRegex(MenuStop, "不属于"):
            r.play("hamlet", [0])
        r = self.runner(Game("count"))
        with self.assertRaisesRegex(MenuStop, "不属于"):
            r.play("hamlet", [0], counting=True)

    def test_freeze(self):
        for st in ("select", "cut", "count", "result"):
            g = Game(freeze=(st, 12))
            r = self.runner(g)
            self.assertTrue(r.play(SITE, [0, 1]), st)
            self.assertEqual(r.flown, [0, 1], st)
        self.stops(Game(freeze=("result", 200)), [0, 1], "没有更新")

    def test_start_mid_race_and_result(self):
        g = Game("race")
        g.ts = -20
        r = self.runner(g)
        self.assertTrue(r.play(SITE, [0]))
        self.assertIn("  比赛已经在进行，长按 □ 从头开始", self.msg)
        r = self.runner(Game("result"))                    # 停在第 1 场结算页启动，要飞第 2 场
        self.assertTrue(r.play(SITE, [1]))
        self.assertEqual(r.flown, [1])

    def test_retry_gone(self):
        g = Game("race", noretry=True)                     # “重试”没了，只剩“退出”
        g.ts = -20
        r = self.runner(g)
        self.assertTrue(r.play(SITE, [0]))
        self.assertTrue(any("退回选场页重新进" in m for m in self.msg))
        self.assertEqual((r.flown, g.paid), ([0], 0))

    def test_unknown_screen(self):
        r = self.stops(Game("world"), [0], "认不出")
        self.assertEqual(r.src.log, [])

    def test_f8_with_key_held(self):
        for key in ("cross", "ly+", "down"):
            g = Game(unlocked=3, deaf={"cross": 99} if key == "cross" else {})
            r = self.runner(g, should_stop=lambda: key in g.down)
            with self.assertRaises(Stop):
                r.play(SITE, [1])
            self.assertFalse(g.down, key)


class Cli(Base):
    def cli(self, *argv, game=None, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run.main(list(argv), data=self.dir, devices=lambda: (game, game), key=kw.pop("key", lambda vk: False), **kw)
        return code, out.getvalue()

    def test_run_and_progress(self):
        g = Game(unlocked=3)
        code, out = self.cli("鹿皮沼泽", "--race", "2", game=g)
        self.assertEqual((code, g.closed), (0, True), out)
        self.assertEqual(list(json.loads((self.dir / "progress.json").read_text("utf8"))), ["buckskin_2"])
        code, out = self.cli("buckskin", "--race", "2")
        self.assertIn("--redo", out)
        code, out = self.cli("--list")
        self.assertIn("达标 1 场，只飞完 0 场，共 42 场", out)
        g = Game(unlocked=3)                               # 已通过的跳过：1 之后要去 3，结算页的下一场是 2
        code, out = self.cli("buckskin", game=g)
        self.assertEqual(code, 1, out)
        self.assertIn("第 3 场", out)

    def test_countdown(self):
        code, out = self.cli("buckskin", "--countdown", "--race", "1", game=Game("count"))
        self.assertEqual(code, 0, out)

    def test_f8(self):
        g = Game()
        code, out = self.cli("buckskin", game=g, key=lambda vk: vk == 0x77 and "ly+" in g.down)
        self.assertEqual((code, g.down, g.closed), (2, set(), True), out)

    def test_ctrl_c_and_crash_release_keys(self):
        for err, want in ((KeyboardInterrupt, 2), (OSError("断开"), 1), (ZeroDivisionError, None)):
            g = Game()

            def boom(self, *a):
                self.pad.fly(1.)
                self.pad.button("cross", True)
                raise err
            with mock.patch.object(SiteRunner, "fly_once", boom):
                if want is None:
                    with self.assertRaises(ZeroDivisionError):
                        self.cli("buckskin", game=g)
                else:
                    self.assertEqual(self.cli("buckskin", game=g)[0], want)
            self.assertEqual((g.down, g.closed), (set(), True))

    def test_release_all(self):
        up = []
        pad = SimpleNamespace(KEYS={"a": 1, "b": 2}, down=set())
        pad.neutral = lambda: (up.extend(sorted(pad.down)), pad.down.clear())
        run.release(pad)
        self.assertEqual(up, ["a", "b"])


if __name__ == "__main__":
    unittest.main()

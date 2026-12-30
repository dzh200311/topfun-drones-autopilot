"""从菜单进场，开局一秒是第三人称：不能照第一人称去量环，一起飞就往地上按。"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

import topfun.race as race
from topfun.learn import Profile
from topfun.simfast import FastSim, fast_runner


def low(n=5):
    """真机上那场的样子：贴地起飞，第一环在 22 外、高 3。"""
    p = [(22., 0., 3.), (40., 6., 3.5), (56., 16., 4.), (70., 28., 4.), (84., 40., 4.)][:n]
    h = [0., .3, .6, .7, .7]
    return [(np.array(q), a) for q, a in zip(p, h)]


class Third(FastSim):
    """第三人称时环看着大 1.22 倍、低 .082；按下切换后 .45 秒画面才变。"""
    third = True

    def _reset(self, st):
        super()._reset(st)
        self.pos, self.yaw, self.back = np.array([0., 0., 1.]), 0., None
        self.fpv_pref = not self.third

    def button(self, name, down):
        if name == "triangle":
            if down and self.state == "race":
                self.back = self.t + .45
            return
        super().button(name, down)

    def step(self, dt):
        if self.back and self.t > self.back:
            self.fpv_pref, self.back = not self.fpv_pref, None
        super().step(dt)
        if self.state == "race" and self.k == 0:
            self.path.append((self.clock, self.pos[2]))
        elif self.state == "race" and self.k == 1 and self.first is None:
            self.first = self.clock

    def _see(self, j):
        r, b = super()._see(j)
        if r is not None and not self.fpv_pref:
            r.r *= 1.22
            r.y += .082
        return r, b


def fly(seed, third, wait=None):
    """返回（头 2 秒最低离地, 过第 0 环用时, 自己估的高度最多错多少）。wait=0 就是没有这道闸的旧样子。"""
    keep = race.EYE_T
    s = Third(seed=seed, par=200., n=5, pillars=0, fps=32)
    s.third, s.rings, s.path, s.first, est = third, low(), [], None, []
    s._reset("countdown")
    try:
        if wait is not None:
            race.EYE_T = wait
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "profiles").mkdir()
            p = Profile(d / "profiles" / "buckskin_1.json")
            p.rings = {k: (q - [0, 0, 1.]).tolist() for k, (q, _) in enumerate(low())}
            p.psi0, p.psi_conf, p.complete = 0., .4, True
            p.save()
            r = fast_runner(race.Runner, s, d, say=lambda *_: None)
            r.should_stop = lambda: s.t > 25 or s.first is not None

            def on(_, ob, me):
                if s.state == "race" and .2 < s.clock < 2 and s.k == 0 and me.flying:
                    est.append(abs(me.nav.z[0] - (s.pos[2] - 1.)))
            r.on_frame = on
            try:
                r.run_race("buckskin", 0, 1, countdown=True)
            except race.Stop:
                pass
    finally:
        race.EYE_T = keep
    return min((z for t, z in s.path if t < 2), default=9.), s.first or 99., max(est, default=9.)


class Cold(unittest.TestCase):
    def test_third_person(self):
        """改以前会被骗：高度错得多；改以后高度不错，过第一环不比第一人称慢多少。"""
        for seed in range(2):
            old, new, fp = fly(seed, True, 0.), fly(seed, True), fly(seed, False)
            self.assertGreater(old[2], 1., seed)
            self.assertLess(new[2], .6, seed)
            self.assertLess(new[1], fp[1] + .5, seed)


    def test_first_person_unchanged(self):
        """本来就是第一人称的圈，一帧都不能耽误。"""
        for seed in range(2):
            self.assertEqual(fly(seed, False, 0.), fly(seed, False), seed)


if __name__ == "__main__":
    unittest.main()

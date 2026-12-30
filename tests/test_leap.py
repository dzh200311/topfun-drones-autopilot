"""过环震动认得晚也要算穿过。"""
import unittest

import numpy as np

from topfun.dyn import Dyn
from topfun.nav import Nav


class Moved(unittest.TestCase):
    """穿环的震动 .6 秒后才认出来，这期间目标被挪走了：照样算穿过。"""
    def go(self, x):
        n = Nav(rings={0: (10., 0, 0), 1: (10., 20, 0), 2: (-10., 20, 0), 3: (-30., 20, 0)}, dyn=Dyn())
        n.t, n.i, n.have = 5., 1, True
        n._load_target(1)
        n.pass_log, n.sync.n, n.sync.done = [(1., 0, "")], 5, [1.]
        for q in range(20):
            n.s[:2] = x, 19.
            if q > 12:
                n.s[5:7] = -5., 28.
            n.feel([5.] if q == 19 else [], 5. + q * .033)
        return n.i

    def test_counts(self):
        self.assertEqual(self.go(10.), 2)

    def test_far_does_not(self):
        self.assertEqual(self.go(25.), 1)


class Stray(unittest.TestCase):
    """学出通道以后：偏出去很远、环又一直看得清，才许朝环直飞；还在线附近、刚瞥见一眼、正在倒回去，都不许。"""
    def go(self, off, seen=1., home=()):
        line = [30., [[f, 0., 0., 0.] for f in np.linspace(.1, .9, 9)], []]
        n = Nav(rings={0: (0., 0, 0), 1: (0., 30, 0)}, dyn=Dyn(), paths={1: line})
        n.i, n.have, n.t = 1, True, 9.
        n._load_target(1)
        n.shift = {1: [[.5, 0., 0.]]}
        n.s[:2], n.home = (off, 10.), list(home)
        n.los, n.los0, n.los_i = 9., 9. - seen, 1
        self.assertIsNotNone(n._route(1))
        return n._direct(n.s)

    def test_far_and_clear(self):
        self.assertTrue(self.go(6.))

    def test_otherwise_not(self):
        self.assertFalse(self.go(1.))
        self.assertFalse(self.go(6., seen=.1))
        self.assertFalse(self.go(6., home=[np.zeros(3)]))


class Early(unittest.TestCase):
    """陡坡提前爬：平的地方不动，环跟前不抬，抬多少有上限。"""
    def test_flat_and_ring(self):
        L = np.arange(0., 61., 1.)
        q = np.c_[L, 0 * L, np.interp(L, [0, 30, 50, 60], [0, 0, 8, 8])]
        z = Nav._early(q, L, [0., 50.], 16.)[:, 2] - q[:, 2]
        self.assertTrue((z >= 0).all() and z.max() <= 1.2 + 1e-9 and z.max() > .9)
        self.assertEqual(z[:20].max(), 0.)
        self.assertLessEqual(z[50], .26)
        self.assertEqual(z[52:].max(), 0.)

    def test_no_letting_go(self):
        L = np.arange(0., 61., 1.)
        q = np.c_[L, 0 * L, np.interp(L, [0, 30, 60], [0, 10, 30])]
        self.assertTrue(Nav._short(q, L, 30., 10., 16., 6.))         # 停下来在 6，一秒后要 8.7
        self.assertFalse(Nav._short(q, L, 30., 10., 16., 8.5))
        self.assertFalse(Nav._short(q, L, 30., 29., 16., 9.5))       # 环后面还要升，可环这里只要 10

    def test_gentle_untouched(self):
        L = np.arange(0., 41., 1.)
        q = np.c_[L, 0 * L, .15 * L]
        self.assertTrue(np.allclose(Nav._early(q, L, [40.], 16.), q))


class Low(unittest.TestCase):
    """提前爬只给“低着头撞过好几次”的段开；开了不管用要自己关掉。"""
    def lap(self, low, hit=True):
        R = np.zeros((200, 32))
        R[:, 0] = np.arange(200) * .021
        R[:, 6] = np.where(np.arange(200) < 60, 1, 2)
        R[:, 26] = np.interp(np.arange(200), [60, 160], [0., 6.])
        R[:, 14] = R[:, 26] - low
        R[150:153, 30] = 1. if hit else 0.
        return R

    def make(self):
        from topfun.ilc import Ilc
        return Ilc("没有这个目录/a/b/x_1.json")

    def test_on(self):
        c = self.make()
        for _ in range(3):
            c._count(self.lap(2.))
        self.assertEqual(c.rise[2][3], 1)
        self.assertEqual(c.rise[1][3], 0)

    def test_not_low(self):
        c = self.make()
        for _ in range(9):
            c._count(self.lap(.3))
        self.assertEqual(c.rise[2][3], 0)

    def test_gives_up(self):
        c = self.make()
        for _ in range(13):
            c._count(self.lap(2.))
        self.assertEqual(c.rise[2][3], -1)

    def test_keeps_when_better(self):
        c = self.make()
        for _ in range(3):
            c._count(self.lap(2.))
        for _ in range(20):
            c._count(self.lap(0., hit=False))
        self.assertEqual(c.rise[2][3], 1)


class Store(unittest.TestCase):
    """档案存到一半断掉，原来的那份不能坏。"""
    def test_cut_keeps_old(self):
        import os, tempfile
        from pathlib import Path
        from unittest import mock
        from topfun import disk
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.json"
            disk.store(f, "旧")
            with mock.patch.object(os, "fsync", side_effect=OSError):
                with self.assertRaises(OSError):
                    disk.store(f, "新")
            self.assertEqual(f.read_text("utf8"), "旧")
            disk.store(f, "新")
            self.assertEqual(f.read_text("utf8"), "新")


if __name__ == "__main__":
    unittest.main()

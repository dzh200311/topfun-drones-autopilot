"""撞的边界：python -m unittest test_wall"""
import unittest

import numpy as np

from topfun import tunnel, wall


def lap(t, x, hit=None, k=3, after=()):
    """一圈：第 k 段一直偏右 x 飞；hit 撞在沿路哪儿"""
    v = [[s, x, 0., 0] for s in np.arange(0, 21, 2.) if hit is None or s <= hit]
    v += list(after)
    if hit is not None:
        v.append([hit + tunnel.BACK, x, 0., 1])
    return {tunnel.SURE: [[t, 0., 0., 0]], k: v}


class Wall(unittest.TestCase):
    def test_right_column(self):
        F = [lap(i, 1.1 + .05 * (i % 3), 7.) for i in range(8)] + [lap(20 + i, -.2 + .1 * i) for i in range(5)]
        s, g, e, p, q, m = wall.find(F)[3][0]
        self.assertEqual(g, 1)
        self.assertTrue(.2 < e <= 1.1 and p > .9 and q < .1 and abs(s - 7) < 1, (s, e, p, q))

    def test_left_is_mirror(self):
        F = [lap(i, 1.1, 7.) for i in range(8)] + [lap(20 + i, -.2) for i in range(5)]
        M = [{k: v if k == tunnel.SURE else [[a, -b, c, d] for a, b, c, d in v] for k, v in l.items()} for l in F]
        a, b = wall.find(F)[3][0], wall.find(M)[3][0]
        self.assertEqual(a[1], -b[1])
        self.assertAlmostEqual(a[2], b[2], delta=.11)

    def test_no_edge(self):
        """哪儿都撞、或者很少撞：不立"""
        self.assertEqual(wall.find([lap(i, x, 7.) for i, x in enumerate(np.linspace(-1, 1, 12))]), {})
        self.assertEqual(wall.find([lap(i, .1 * i - .5) for i in range(12)]), {})

    def test_guess_not_used(self):
        F = [lap(i, 1.1, 7.) for i in range(8)] + [lap(20 + i, -.2) for i in range(5)]
        for l in F:
            l.pop(tunnel.SURE)
        self.assertEqual(wall.find(F), {})

    def test_after_bounce_ignored(self):
        """弹到左边以后又飞又撞，不能算左边撞"""
        F = [lap(i, 1.1, 7., after=[[9., -.3, 0., 0]]) for i in range(8)] + [lap(20 + i, -.2) for i in range(5)]
        for l in F[:8]:
            l[3].append([8., -.3, 0., 1])
        self.assertEqual(wall.find(F)[3][0][1], 1)

    def test_room(self):
        """界内的圈都贴着界飞：瞄的地方也要让出来"""
        r = (np.arange(tunnel.NR) - tunnel.NR // 2) * tunnel.DR
        for g in (1, -1):
            D = wall.put({3: np.zeros((41, tunnel.NR))}, {3: [(8., g, 1., 1., .6, .9 * g)]}, {3: 20.})[3][16]
            at = lambda x: float(np.interp(x * g, r, D))
            self.assertTrue(at(.4) < .001 < at(.8) < at(1.) < at(1.4), [at(x) for x in (.4, .8, 1., 1.4)])

    def test_two_spots(self):
        """绕开第一处以后改撞第二处：两堵都在，第一堵不能丢"""
        F = [lap(i, 1.1, 7.) for i in range(8)] + [lap(20 + i, -.2) for i in range(5)] + [lap(40 + i, -.9, 17.) for i in range(14)]
        w = wall.find(F)[3]
        self.assertEqual([(round(v[0]), v[1]) for v in w], [(7, 1), (17, -1)])

    def test_closed_gap(self):
        """左右两堵墙叠在一起堵死：总有一处不要钱"""
        D = wall.put({3: np.zeros((41, tunnel.NR))}, {3: [(8., 1, -.5, 1., 0., 0.), (9., -1, -.5, 1., 0., 0.)]}, {3: 20.})[3]
        self.assertTrue((D.min(1) < 1e-9).all() and D.max() <= tunnel.TOP)

    def test_put(self):
        r = (np.arange(tunnel.NR) - tunnel.NR // 2) * tunnel.DR
        C = {3: np.zeros((41, tunnel.NR)), 4: np.ones((41, tunnel.NR)) * .1}
        D = wall.put(C, {3: [(8., 1, .9, 1., .2, -.1)]}, {3: 20.})
        self.assertFalse(C[3].any())                               # 原来的没动
        self.assertIs(D[4], C[4])
        s = np.linspace(0, 20, 41)
        hot = (s > 4.5) & (s < 9.5)
        self.assertTrue((D[3][hot][:, r > 1.1] > .7).all() and (D[3][hot][:, abs(r) < .35] < .01).all())
        self.assertFalse(D[3][(s < 3.5) | (s > 10.5)].any())       # 别处不碰
        self.assertIs(wall.put(C, {9: [(8., 1, .9, 1., .2, 0.)]}, {})[3], C[3])


if __name__ == "__main__":
    unittest.main()

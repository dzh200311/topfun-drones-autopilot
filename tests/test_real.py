"""漏震会让后面整个错一位：单独震过、前后位置又对得上的环，不许当成多画的删掉。"""
import unittest

import numpy as np

from topfun import check


def track():
    rng = np.random.default_rng(5)
    a = np.cumsum(np.r_[0., rng.normal(0, 45, 29)]) * np.pi / 180
    return np.cumsum(np.vstack([[0, 0], np.column_stack([np.cos(a), np.sin(a)]) * 25]), 0)


def lap(P, miss=()):
    """匀速沿环飞一圈，过环震一下；miss：哪几次没认出来。"""
    n, R = 40, []
    for k in range(1, len(P)):
        v = P[k] - P[k - 1]
        for j in range(n):
            r = np.zeros(32)
            r[0] = (k - 1 + j / n) * 2.
            r[9] = np.arctan2(v[1], v[0])
            r[10:12] = v / 2.
            r[31] = j == 0 and k - 1 not in miss
            R.append(r)
    return np.array(R)


class T(unittest.TestCase):
    def setUp(self):
        self.P = track()
        self.M = {i: [*p, 0.] for i, p in enumerate(self.P)}

    def test_missed_pulse_is_not_a_ghost(self):
        laps = [lap(self.P, (9,)), lap(self.P, (9,)), lap(self.P, (17,)), lap(self.P, (17,))]
        keep, check.real = check.real, lambda *a: 0
        try:
            self.assertIsNotNone(check.ghost(laps, self.M))      # 没有反证就会误删
        finally:
            check.real = keep
        self.assertIsNone(check.ghost(laps, self.M))

    def test_ghost_still_found(self):
        for k in (6, 12, 18):
            P = np.insert(self.P, k, (self.P[k - 1] + self.P[k]) / 2 + [1., -2.], 0)
            M = {i: [*p, 0.] for i, p in enumerate(P)}
            self.assertIn(check.ghost([lap(self.P)] * 2, M), (k - 1, k, k + 1))

    def test_short(self):
        self.assertEqual(check.real([check.steps(np.zeros((0, 32)))], self.P, 5), 0)
        self.assertEqual(check.steps(np.zeros((3, 30))).shape, (0, 2))


if __name__ == "__main__":
    unittest.main()

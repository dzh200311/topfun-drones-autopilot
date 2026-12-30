"""数环错开一位的圈，不许拿来改地图方向。"""
import unittest
import numpy as np
from topfun import check

W = lambda a: (a + 180) % 360 - 180
A = [0, 20, 60, 10, 300, 350, 40, 90, 140, 100, 30]              # 各段方向
P = {i: [*p, 0.] for i, p in enumerate(np.cumsum([[20 * np.cos(np.radians(a)), 20 * np.sin(np.radians(a))] for a in A], 0))}


class T(unittest.TestCase):
    def test_shift(self):
        for s in (1, -1):
            b = {k: 1. for k in range(1, 6)} | {k: W(A[k + s] - A[k]) + 2. for k in range(6, 9)}
            self.assertEqual(check.slid(b, P), {6, 7, 8})

    def test_real_error_stays(self):
        self.assertEqual(check.slid({**{k: 1. for k in range(1, 9)}, 5: 50.}, P), set())      # 只有一段对不上：是地图错了
        self.assertEqual(check.slid({**{k: 1. for k in range(1, 9)}, 5: -30., 6: 25.}, P), set())

    def test_whole_map_off(self):
        self.assertEqual(check.slid({k: float(W(A[k + 1] - A[k])) for k in range(1, 9)}, P), set())
        self.assertEqual(check.slid({}, P), set())


if __name__ == "__main__":
    unittest.main()

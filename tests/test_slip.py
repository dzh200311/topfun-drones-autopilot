import math
import unittest
from types import SimpleNamespace as N

import numpy as np

from topfun.nav import Nav


def run(rung, late=None, slips=1):
    """过第 3 环后方向像错了一格；rung：之前已经认出的震动次数；late：过环后多久才认出最后一次震动。返回退没退、什么时候退。"""
    M = {0: [0, 10, 0], 1: [0, 20, 0], 2: [10, 20, 0], 3: [10, 30, 0], 4: [20, 30, 0]}
    M = {k: np.array(v, float) for k, v in M.items()}
    got = []
    n = N(i=4, book=(M,), pass_log=[(1., 0, ""), (2., 1, ""), (3., 2, ""), (4., 3, "")], demo=lambda k: True, after=None,
          s=np.zeros(8), view=lambda: 0., rung=[0.] * rung, sync=N(n=5, lag=0.), slips=slips, owe=None)
    n._shift_back = lambda t, d: got.append(round(t - 4., 2))
    ang = math.degrees(math.atan2(*(M[3] - M[2])[1::-1]))          # 真正的朝向像上一段
    for j in range(80):
        t = 4. + j / 50
        if late is not None and t >= 4. + late and len(n.rung) == rung:
            n.rung.append(4.)
        Nav._slipped(n, N(compass=ang), t, 0.)
        if got:
            break
    return got


class T(unittest.TestCase):
    def test_rumble_says_all_passed(self):
        self.assertEqual(run(3, late=.62), [])          # 四次都震了，方向不像是地图的错

    def test_last_one_silent(self):
        self.assertTrue(.85 < run(3)[0] < 1.)           # 等不来震动：照旧退

    def test_earlier_one_missing(self):
        self.assertLess(run(2)[0], .45)                 # 前面就少震一次：和以前一样当场退

    def test_no_rumble(self):
        self.assertLess(run(0)[0], .45)

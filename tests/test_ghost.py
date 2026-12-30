import inspect
import unittest

import numpy as np

from topfun import check
from topfun.learn import Profile


class T(unittest.TestCase):
    def setUp(self):
        self.h, check.heard = check.heard, lambda x: x

    def tearDown(self):
        check.heard = self.h

    def test_two_laps_with_a_missed_pulse(self):
        rng = np.random.default_rng(3)
        P = np.cumsum(np.vstack([[0, 0], rng.normal(0, 10, (24, 2)) + [4, 0]]), 0)
        M = {i: [*p, 0.] for i, p in enumerate(P)}
        d = np.degrees(np.arctan2(*np.diff(P, axis=0).T[::-1])).tolist()
        good, bad = d, d[:9] + d[10:]                     # 漏震一次，后面整个错一格
        self.assertIsNotNone(check.ghost([bad, bad], M))        # 只有这两圈时会误会
        self.assertIsNone(check.ghost([good] * 6 + [bad, bad], M))      # 以前的圈一起看就不会

    def test_wide_window(self):
        self.assertIn("_recent(rows, 40)", inspect.getsource(Profile._twin))

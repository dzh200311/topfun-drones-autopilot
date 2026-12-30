import unittest
from types import SimpleNamespace as N
from topfun.nav import Nav


def could(i, k, rung, synced):
    return Nav._could(N(i=i, rung=[0.] * rung, sync=N(n=synced)), k)


class T(unittest.TestCase):
    def test_moreau(self):
        self.assertFalse(could(5, 27, 4, 2))      # 真机：5 跳到 27
        self.assertFalse(could(4, 11, 4, 2))      # 真机：4 跳到 11

    def test_small(self):
        self.assertTrue(could(4, 6, 4, 2))        # 差一两格照旧允许
        self.assertTrue(could(4, 3, 4, 2))

    def test_no_rumble(self):
        self.assertTrue(could(4, 20, 0, 0))       # 没有震动：和以前一样
        self.assertTrue(could(30, 28, 5, 2))      # 震动中途断了：不拦着往回改

    def test_synced(self):
        self.assertFalse(could(10, 13, 10, 5))
        self.assertTrue(could(10, 11, 10, 5))

import unittest
from topfun.race import Runner as Race


class T(unittest.TestCase):
    def test_lost_and_clean(self):
        self.assertTrue(Race._lost([63.3, 63.5], 66.5, 63.5, []))        # 断了 3 秒，没撞过
        self.assertTrue(Race._lost([63.3, 63.5], 66.5, 63.5, [60.]))     # 撞是更早的事

    def test_blocked_behind_rail(self):
        self.assertFalse(Race._lost([63.3, 63.5], 66.5, 63.5, [65.]))    # 期间撞过：照旧换路

    def test_flicker(self):
        self.assertFalse(Race._lost([66.3], 66.5, 63.5, []))
        self.assertFalse(Race._lost([], 66.5, 63.5, []))

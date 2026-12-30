"""断网时画面和计时器停住，不能当成冲线。"""
import types, unittest
from topfun import race


def mk(text):
    r = race.Runner.__new__(race.Runner)
    r.last_frame, r.n = None, 0

    def res(f):
        r.n += 1
        return text
    r._result = res
    return r


class T(unittest.TestCase):
    P = types.SimpleNamespace(complete=True, rings={i: 0 for i in range(39)})

    def nav(self, i):
        return types.SimpleNamespace(i=i)

    def test_dropout(self):
        r = mk(None)
        self.assertTrue(r.stalled(self.P, self.nav(6), 11.994, 100.))
        self.assertTrue(r.stalled(self.P, self.nav(6), 11.994, 100.1))
        self.assertEqual(r.n, 1)                   # 认字慢，别每帧都认

    def test_clock(self):                           # 停了多久从停住那刻算；中间恢复过就重新算
        r = mk(None)
        for q in range(100, 113):
            r.stalled(self.P, self.nav(6), 11.994, float(q))
        self.assertEqual(r.stall_on, 100.)
        r.stalled(self.P, self.nav(8), 15.2, 113.)
        self.assertEqual(r.stall_on, 113.)

    def test_finish(self):
        r = mk(None)
        for i in (35, 37, 38, 39):
            self.assertFalse(r.stalled(self.P, self.nav(i), 71., 100.))

    def test_miscounted_finish(self):               # 环数漏了好几个，但画面写着“已完成”
        self.assertFalse(mk(71.).stalled(self.P, self.nav(20), 71., 100.))

    def test_new_map(self):                         # 没飞完过：不知道有几环，照旧
        self.assertFalse(mk(None).stalled(types.SimpleNamespace(complete=False, rings={0: 0}), self.nav(6), 12., 100.))


if __name__ == "__main__":
    unittest.main()

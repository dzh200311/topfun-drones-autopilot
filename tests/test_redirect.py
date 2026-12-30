import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from topfun import learn


def dirs(p):
    R = np.vstack([[0, 0, 0]] + [p.rings[k] for k in sorted(p.rings)])
    v = np.diff(R, axis=0)
    return np.degrees(np.arctan2(v[:, 1], v[:, 0])), np.hypot(v[:, 0], v[:, 1])


off = lambda a, b: abs((np.asarray(a) - b + 180) % 360 - 180)


class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)

    def test_moreau(self):
        p = learn.Profile(self.d / "moreau_1.json")
        a, n = dirs(p)
        self.assertTrue(p.redirect(93., .6))
        b, m = dirs(p)
        self.assertLess(off(b[5:], a[5:]).max(), .1)              # 看清过的段起，一点不动
        np.testing.assert_allclose(n, m, atol=.05)
        self.assertLess(off(b[:4], [93, 57, 93, 145]).max(), 40)  # 真机三圈按震动和速度量的
        self.assertAlmostEqual(p.psi0, 93.)
        q = learn.Profile(self.d / "moreau_1.json")               # 存了再读还是一样
        self.assertLess(off(dirs(q)[0], b).max(), .5)

    def test_all_dim_turns_everything(self):
        p = learn.Profile(self.d / "moreau_1.json")
        a = dirs(p)[0]
        old = learn.Profile._dim
        learn.Profile._dim = lambda s: set(range(99))
        self.addCleanup(setattr, learn.Profile, "_dim", old)
        self.assertTrue(p.redirect(93., .6))
        self.assertLess(off(dirs(p)[0], a + 112).max(), .5)

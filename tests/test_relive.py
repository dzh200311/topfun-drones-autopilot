"""程序重启时 heal() 不能把已经改对的方向退回录像里的错方向。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from topfun import learn


def heal(turn, read):
    """录像里第 5 段记错了；现在的图比录像转过 turn 度，最近几圈方位条说现在的图还差 read 度。返回退回了哪几段。"""
    old = {k: [20. * k, 0., 2.] for k in range(12)}
    c, s = np.cos(np.radians(turn)), np.sin(np.radians(turn))
    d = np.array([20 * c - 20, 20 * s, 0.])
    now = {k: (np.array(v) + (d if k >= 5 else 0)).tolist() for k, v in old.items()}
    j = dict(best=None, passed=False, attempts=0, crashes={}, psi0=0., psi_conf=1., complete=True, laps=0, rings={str(k): v for k, v in old.items()},
             count={}, hits=[], legs={}, paths={}, tunes={}, hz=1, flight={})
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "maps").mkdir()
        (t / "profiles").mkdir()
        (t / "maps" / "draper_3.json").write_text(json.dumps(j), "utf8")
        with mock.patch.object(learn, "MAPS", t / "maps"):
            p = learn.Profile(t / "profiles" / "draper_3.json")
            p.rings, p.complete, p.legs, p.near, p.turned, p.nat = now, True, {}, {}, [], None
            with mock.patch.object(p, "_recent", lambda *a, **k: [0, 1, 2]), \
                    mock.patch.object(learn.check, "bearings", lambda *a: {5: read}):
                return p.heal()


class Heal(unittest.TestCase):
    def test_keeps_fixed_direction(self):
        """draper_3 第 10 段：改过 -124 度，方位条说还差 9 度；退回去就差一百多度。"""
        self.assertEqual(heal(-124., -9.), [])

    def test_still_reverts_bad(self):
        """hamlet_2 第 4 段：被转歪了 75 度，方位条说的就是录像那个方向，照样退回。"""
        self.assertEqual(heal(75., -88.), [5])


if __name__ == "__main__":
    unittest.main()

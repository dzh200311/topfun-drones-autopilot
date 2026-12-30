import unittest
from collections import deque
import numpy as np
from topfun.race import Runner


class T(unittest.TestCase):
    def q(self,v,d0=48.,noise=.6,n=24,i=4):
        r=np.random.default_rng(1);return deque((k/48.,i,d0-v*k/48.+r.normal(0,noise)) for k in range(n))
    def test_flying(self):self.assertTrue(Runner._coming(self.q(12.),23/48.,4))
    def test_jammed(self):
        for s in range(200):
            r=np.random.default_rng(s);self.assertFalse(Runner._coming(deque((k/48.,4,30+r.normal(0,.6)) for k in range(24)),23/48.,4))
    def test_lost_or_other_ring(self):
        self.assertFalse(Runner._coming(self.q(12.),1.,4));self.assertFalse(Runner._coming(self.q(12.),23/48.,5));self.assertFalse(Runner._coming(deque(),1.,4))

import unittest
import numpy as np
from topfun.dyn import Dyn
from topfun.nav import Nav


class T(unittest.TestCase):
    def fly(self,seen=False,hit=100.,late=.65):
        n=Nav(Dyn());n.t=0.
        for i in range(1,int((2+late)/.02)):
            n.sent(i*.02,1.,0.,0.,0.);n.predict(i*.02)
            if seen and i*.02>2.3:n.last_ring=n.t
        a=n._full();self.e0=np.linalg.eigvalsh(n.P).min();r=n.knock(2.,hit);return n,a,n._full(),r
    def test_blind(self):
        n,a,b,r=self.fly();self.assertTrue(r);print('少算',round(a[0]-b[0],1),'速度',round(a[3],1),'→',round(b[3],1))
        self.assertLess(b[0],a[0]-2);self.assertLess(b[3],a[3]);self.assertGreater(b[3],0);e=np.linalg.eigvalsh(n.P).min();print('最小特征值 前后',self.e0,e);self.assertGreaterEqual(e,min(self.e0,0)-1e-6);self.assertAlmostEqual(a[2],b[2]);self.assertAlmostEqual(a[10],b[10])
    def test_light_less(self):
        h=self.fly(hit=110.);l=self.fly(hit=45.);self.assertLess(h[2][0],l[2][0])
    def test_seen_untouched(self):
        n,a,b,r=self.fly(seen=True);self.assertFalse(r);np.testing.assert_array_equal(a,b)
    def test_old_or_none(self):
        n,a,_,_=self.fly();self.assertFalse(n.knock(n.t-2.5,100.));self.assertFalse(n.knock(n.t+1,100.));self.assertFalse(Nav(Dyn()).knock(1.,100.))


if __name__=='__main__':unittest.main()

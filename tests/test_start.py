import types,unittest
from topfun.race import Runner


class T(unittest.TestCase):
    def go(self,since,run_at=3.):                 # 倒计时还剩 1.6 秒时才进来等
        r=Runner.__new__(Runner);r.t=100.;fl=[]
        class H:
            present=False;read_log=[]
            def reset(s):pass
            def running(s,t):
                s.present=t>=101.6;s.read_log=[(t,.1)];return s.present
        r.hud=H();r.src=types.SimpleNamespace(now=lambda:r.t);r.vision=types.SimpleNamespace(compass=types.SimpleNamespace(begin=lambda:None,add=lambda f:None))
        r.pad=types.SimpleNamespace(fly=lambda *a:fl.append((r.t,a)),neutral=lambda:None);r.last_frame=None;r._third=lambda f:False
        def frame():
            r.t+=.02;return types.SimpleNamespace(black=False,gray=False,fpv=True,t=r.t)
        r.frame=frame;r.since=since
        return r.wait_start(16,True,None),fl,r
    def test_loading_time_counts(self):
        ok,fl,r=self.go(98.6);self.assertTrue(ok);self.assertTrue(fl);self.assertLess(fl[0][0],101.);self.assertEqual(r.pre,[(1.,0.)]);self.assertIsNone(r.since)
    def test_normal_lap_same(self):
        ok,fl,r=self.go(None);self.assertTrue(ok);self.assertFalse(fl)


if __name__=='__main__':unittest.main()

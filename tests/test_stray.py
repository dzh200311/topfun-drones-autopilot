"""叫不到车走开：第一回照小地图图标走，第二回不再走同一条路，往画面开阔处走；换地点重新数。"""
import unittest
import numpy as np
from topfun.travel import Traveler
class Pad:
    def _key(s,*a):pass
class R:pad=Pad()
class T(unittest.TestCase):
    def test(s):
        t=Traveler.__new__(Traveler);t.r=R();log=[];rng=np.random.default_rng(0)
        t.f=np.zeros((720,1280,3),np.uint8);t.wet=lambda *a:False;t.turn=lambda a:log.append('转');t.inland=lambda:(50.,600.)
        def wait(x):t.f=rng.integers(0,255,(720,1280,3)).astype(np.uint8)
        t.wait=wait;t.walk=lambda *a,**k:log.append('图标')
        t.stray(0);s.assertEqual(log,['图标'])
        t.stray(1);s.assertEqual(log,['图标'])          # 画面一直在动：直接往前走开了，没再追图标
        t.stray(2);s.assertEqual(log,['图标','图标'])
if __name__=='__main__':unittest.main()

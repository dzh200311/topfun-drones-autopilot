import json,os,shutil,sys,tempfile,unittest
from pathlib import Path
import numpy as np
from topfun import probe,race,vert,tunnel
from topfun.learn import Profile
K=Path(__file__).with_name('data')/'fix'
def load(n):
    d=Path(tempfile.mkdtemp())
    for e in('json','free'):
        shutil.copy(K/f'{n}.{e}',d/('p.json' if e=='json' else 'p.free.json'))
    return Profile(d/'p.json')
class R:
    ahead=None
    _prepare=race.Runner._prepare
class T(unittest.TestCase):
    def test_real(s):
        """道尔顿 2 第 6 段：环在屋檐下，试过压低更好，不许再说要更高"""
        for n in('016','019','021'):
            _,_,v=R()._prepare(load(n));s.assertFalse(6 in v and v[6][0][2]>0,(n,v.get(6)))
    def test_order(s):
        """试过压低更好：不听猜的；没试出来：照旧听"""
        p=load('021');f=vert.spots
        try:
            vert.spots=lambda *a:{6:[(27.7,.8,1.)],5:[(9.,.5,1.)]}
            _,_,v=R()._prepare(p);s.assertFalse(6 in v and v[6][0][2]>0);s.assertEqual(v[5],[(9.,.5,1.)])
            q=load('021');q.tried={};_,_,v=R()._prepare(q);s.assertEqual(v[6],[(27.7,.8,1.)])
        finally:vert.spots=f
    def test_later(s):
        """躲过这里又撞上后面的，不算干净圈"""
        rings={0:[0,0,0],1:[20,0,0],2:[40,0,0],3:[60,0,0]};w=[2.,[[x,0.,0.,0.] for x in np.linspace(.05,.95,10)],0];P={k:w for k in rings}
        def lap(h,at,i):
            S=[[x,0.,h,0] for x in(.5,2.5,4.5,6.5,8.5,10.5,14.,18.) if at is None or x<at]
            return {tunnel.SURE:[[float(i),0,0,0]],2:S+([[at,0.,h,1]] if at else []),1:[[5.,0.,0.,0]]}
        low=[lap(-.4,6.,i) for i in range(4)]
        s.assertIn(2,vert.spots(low+[lap(.4,None,i+50) for i in range(5)],rings,P))
        s.assertNotIn(2,vert.spots(low+[lap(.4,15.,i+50) for i in range(9)],rings,P))
if __name__=='__main__':unittest.main()

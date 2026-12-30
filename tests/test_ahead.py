import unittest,shutil,tempfile,types,copy,time
from pathlib import Path
import numpy as np
from topfun import probe,race,vert
from topfun.learn import Profile
from topfun.nav import warm
D=Path(__file__).with_name('data');R='vicebeach_2'
C=[c for c in vars(race).values() if isinstance(c,type) and '_prepare' in vars(c)][0]
def prof():
    d=Path(tempfile.mkdtemp())/'profiles';d.mkdir()
    for e in ('json','free.json','ilc.json'):shutil.copy(D/'profiles'/f'{R}.{e}',d/f'{R}.{e}')
    return Profile(d/f'{R}.json')
def same(a,b):
    if isinstance(a,dict):return a.keys()==b.keys() and all(same(a[k],b[k]) for k in a)
    if isinstance(a,(list,tuple)):return len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    if isinstance(a,np.ndarray):return a.shape==b.shape and np.array_equal(a,b,equal_nan=True)
    return a==b or a!=a and b!=b
class A(unittest.TestCase):
    def test_same_and_fast(s):
        p=prof();q=copy.deepcopy(p);o=types.SimpleNamespace(ahead=None);f=lambda:C._prepare(o,p)
        t=time.perf_counter();a=f();t1=time.perf_counter()-t;keep=copy.deepcopy(a)
        t=time.perf_counter();b=f();t2=time.perf_counter()-t;s.assertIs(a,b);print('先算 %.2f 秒，起飞时取 %.4f 秒'%(t1,t2));s.assertLess(t2,.05)
        sh=q.shifts();s.assertTrue(same(a[0],sh));s.assertTrue(same(a[1],q.danger(sh)));v=vert.spots(q.free,q.rings,q.paths);s.assertTrue(same(a[2],{**q.probe(v),**v}));s.assertTrue(same({k:x for k,x in a[2].items() if k in v},v))
        s.assertTrue(same(a,keep))
    def test_changed_map(s):                      # 地图变了、又学了一圈、换了档案：都得重算
        p=prof();o=types.SimpleNamespace(ahead=None);n=[0];sh=p.shifts;p.shifts=lambda:n.__setitem__(0,n[0]+1) or sh()
        C._prepare(o,p);C._prepare(o,p);s.assertEqual(n[0],1)
        p.rings[3]=[p.rings[3][0]+.1,*p.rings[3][1:]];C._prepare(o,p);s.assertEqual(n[0],2)
        p.free.append(p.free[-1]);C._prepare(o,p);s.assertEqual(n[0],3)
        p.psi0+=1;C._prepare(o,p);s.assertEqual(n[0],4);C._prepare(o,p);s.assertEqual(n[0],4)
class B(unittest.TestCase):
    def test_switch_off(s):                       # 关掉主动试：和以前逐位相同
        p=prof();q=copy.deepcopy(p);probe.ON=False
        try:a=C._prepare(types.SimpleNamespace(ahead=None),p)
        finally:probe.ON=True
        s.assertTrue(same(a[2],vert.spots(q.free,q.rings,q.paths)));s.assertEqual((p.tried,p.trying),(q.tried,q.trying))
if __name__=='__main__':unittest.main()

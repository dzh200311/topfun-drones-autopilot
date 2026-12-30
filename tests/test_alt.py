import json,shutil,sys,tempfile,time,unittest
from pathlib import Path
import numpy as np
from topfun import alt,tunnel
from topfun.learn import Profile
B=Path(__file__).with_name('data')


class T(unittest.TestCase):
    def setUp(self):
        self.d=Path(tempfile.mkdtemp(dir='.'));(self.d/'profiles').mkdir();(self.d/'logs').mkdir()
        for f in (B/'profiles').glob('gellhorn_1.*'):
            shutil.copy(f,self.d/'profiles')
        for i in range(29):
            shutil.copy2(B/f'logs/gellhorn_1_{i:03d}.npy',self.d/'logs')
        j=json.loads((self.d/'profiles/gellhorn_1.json').read_text('utf8'));j['fixed']=0.;j.pop('alt',None)
        j['paths']['24']=json.loads((B.parents[1]/'topfun/maps/gellhorn_1.json').read_text('utf8'))['paths']['24']
        (self.d/'profiles/gellhorn_1.json').write_text(json.dumps(j),'utf8')
        self.p=Profile(self.d/'profiles/gellhorn_1.json')

    def tearDown(self):
        shutil.rmtree(self.d,ignore_errors=True)

    def lap(self,hit,dt=0.):                      # 造一圈：拿没撞的 003，要撞就标上
        R=np.load(B/'logs/gellhorn_1_003.npy').copy();self.n=getattr(self,'n',0)+1;R[:,0]+=1000*self.n
        m=R[:,6]==24;R[m,30]=0.
        if hit:R[np.flatnonzero(m)[20],30]=1.
        if dt:R[np.flatnonzero(m)[30]:,0]+=dt
        np.save(self.d/f'logs/gellhorn_1_{28+self.n:03d}.npy',R);time.sleep(.02);return Profile(self.d/'profiles/gellhorn_1.json')

    def test_swap_keep(self):
        old=[list(q) for q in self.p.paths[24][1]];t=time.time();o=self.p.swap();print('换线用时 %.2f 秒'%(time.time()-t),o)
        self.assertEqual(o,[(24,1)]);self.assertEqual(self.p.swap(),[])
        q=Profile(self.p.path);self.assertNotEqual(q.paths[24][1],old);self.assertEqual(q.alt[24]['state'],0)
        R0={k:np.array(v,float) for k,v in q.rings.items()};w=tunnel.route(R0,q.paths[24],24);L=tunnel._length(w)
        self.assertLess(L[-1],60);self.assertLess(np.hypot(*np.diff(w[:,:2],axis=0).T).max(),5);self.assertTrue(np.isfinite(w).all())
        z=np.interp(np.linspace(18,L[-1]-3,20),L,w[:,2])-R0[24][2];print('拱下比环高',z.round(1).tolist());self.assertLess(np.abs(z).max(),2.);F=q.flight[24];self.assertEqual(F.shape[1],5);self.assertLess(np.abs(F[:,4]).max(),75);self.assertTrue((np.diff(F[:,0])>0).all());print('朝向差',F[::4,4].round().tolist());self.assertIn(23,q.flight)
        for _ in range(3):
            self.assertEqual(self.lap(False).swap(),[])
        self.assertEqual(self.lap(False).swap(),[(24,2)]);self.assertEqual(Profile(self.p.path).swap(),[])

    def test_back(self):
        R0={k:np.array(v,float) for k,v in self.p.rings.items()};old=[list(q) for q in self.p.paths[24][1]];w0=tunnel.route(R0,self.p.paths[24],24);self.p.swap()
        self.assertEqual(self.lap(True,9.).swap(),[]);self.assertEqual(self.lap(True,9.).swap(),[(24,-1),(24,1)])      # 整条不行，接着只试高度
        q=Profile(self.p.path);self.assertEqual(q.alt[24]['kind'],1);self.assertAlmostEqual(q.alt[24]['mean'],self.p.alt[24]['mean'],delta=.01);print('基准',q.alt[24]['mean'],q.alt[24]['base']);self.assertTrue(np.allclose(q.alt[24]['old'][1],old,atol=.002))
        w=tunnel.route(R0,q.paths[24],24);L0,L=tunnel._length(w0),tunnel._length(w);x=np.arange(1,L[-1],3.);print('新高',np.round(np.interp(x,L,w[:,2])-R0[24][2],1).tolist())
        self.assertLess(np.hypot(*(np.column_stack([np.interp(x,L0,w0[:,i])-np.interp(x,L,w[:,i]) for i in(0,1)])).T).max(),.6)
        m=lambda o:[x for x in o if x[0]==24]
        for _ in range(3):self.assertEqual(m(self.lap(True,3.5).swap()),[])
        self.assertEqual(m(self.lap(True,3.5).swap()),[(24,-1)]);self.assertEqual(m(self.lap(True).swap()),[])
        self.assertTrue(np.allclose(Profile(self.p.path).paths[24][1],old,atol=.002))

    def test_verdict(self):
        L=lambda *t:[{'hit':True,'t':x} for x in t]
        self.assertEqual(alt.verdict(.92,6.73,L(5.4,6.3,5.4,6.6),6.99),1);self.assertEqual(alt.verdict(1.,7.13,L(4.5,6.2,10.4,5.3),6.7),-1)
        self.assertEqual(alt.verdict(1.,7.,L(6.8,6.9,7.,6.6),7.),-1);self.assertEqual(alt.verdict(1.,7.,L(5.,5.,5.),7.),0);self.assertEqual(alt.verdict(1.,7.,L(11.,12.),7.),-1)

    def test_others_quiet(self):                  # 别的场次不该乱换
        for n in('buckskin_1','watson_2','downtown_1','vicebeach_2','ambrosia_2'):
            if not (B.parents[1]/f'data/profiles/{n}.json').exists():continue      # 自己飞过才有
            p=Profile(B.parents[1]/f'data/profiles/{n}.json');p.save=lambda:None
            R0={k:np.array(v,float) for k,v in p.rings.items()};L=p._recent((),60)
            for k in p.paths:
                if k in R0 and k-1 in R0:self.assertIsNone(alt.pick([alt.cut(R,k,R0,p.paths[k]) for R in L]),(n,k))


if __name__=='__main__':unittest.main()

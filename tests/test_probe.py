import unittest,copy,json,shutil,tempfile
from pathlib import Path
from topfun import probe,tunnel
from topfun.learn import Profile
D=Path(__file__).with_name('data')/'profiles'
R={0:[0,0,0],1:[20,0,0],2:[40,0,0],3:[60,0,0]};W={k:1 for k in R}
def lap(hit,h=.3,n=0):return {tunnel.SURE:[[n,0,0,0]],2:[[.5,0,h,0],[2.5,0,h,0]]+([[4.,0,h,1]] if hit else [[4.,0,h,0],[9.,0,h,0]])}
def fly(P,free,cost,N=40,skip=()):                # cost(方向)->(多花,撞没撞)
    o=[]
    for n in range(N):
        now,S=probe.plan(P,free,R,W,skip,n)
        u=now.get(2);o.append(u)
        assert bool(S.get(2))==bool(u) and (not u or S[2][0][2]==u)
        if u is not None:c,h=cost(u);probe.note(P,now,{2:c},{2} if h else set())
    return o
class T(unittest.TestCase):
    def test_low_is_good(s):                      # 顶上有管子：先往下，隔一圈一试，好了就一直用
        P={};o=fly(P,[lap(1)]*6,lambda u:(.1,0) if u<0 else (3.,1));s.assertEqual(set(o[:7]),{0,-1});s.assertEqual(set(o[12:]),{-1})
        s.assertAlmostEqual(probe.plan(P,[],R,W,(),0)[1][2][0][1],-.2)
    def test_low_is_bad(s):                       # 往下更糟：头两次就停，不抬高
        P={};o=fly(P,[lap(1)]*6,lambda u:(6.,1) if u else (1.,1));s.assertEqual((o.count(-1),o.count(1)),(2,0));s.assertEqual(set(o[12:]),{0})
    def test_no_better(s):
        P={};o=fly(P,[lap(1)]*6,lambda u:(1.,1));s.assertEqual((o.count(-1),o.count(1)),(4,0));s.assertEqual(set(o[-8:]),{0})
    def test_turns_bad_later(s):                  # 留下以后又不行了：退回
        P={};fly(P,[lap(1)]*6,lambda u:(.1,0) if u<0 else (3.,1),20);o=fly(P,[],lambda u:(5.,1) if u else (1.,1),30);s.assertEqual(o[-1],0)
    def test_rare(s):                             # 撞得不够多、没有震动真值、别处在管：不试
        for L,k in(([lap(1)]*3+[lap(0)]*9,()),([lap(1)]*6,(2,)),([{2:lap(1)[2]}]*6,())):s.assertEqual(fly({},L,lambda u:(1.,1),3,k),[None]*3)
    def test_already_low(s):                      # 撞时已经比示范低：不试；放开抬高时才往上
        s.assertEqual(fly({},[lap(1,-.3)]*6,lambda u:(1.,1),5),[None]*5);probe.SIDES=(-1,1)
        try:o=fly({},[lap(1,-.3)]*6,lambda u:(1.,1),5)
        finally:probe.SIDES=(-1,)
        s.assertIn(1,o)
    def test_last(s):                             # 最后一段的震动多半是冲线，不算
        L=[{tunnel.SURE:[[0,0,0,0]],3:lap(1)[2],2:lap(1)[2]} for _ in range(6)];s.assertEqual(list(probe.places(L,R)),[2])
    def test_real(s):                             # 真档案：存了再读一样；关掉时一段不动；入过水的不试
        for r in('vicebeach_2','draper_2','waning_2','hamlet_2'):
            d=Path(tempfile.mkdtemp())/'profiles';d.mkdir()
            for e in('json','free.json','ilc.json'):
                if (D/f'{r}.{e}').exists():shutil.copy(D/f'{r}.{e}',d/f'{r}.{e}')
            p=Profile(d/f'{r}.json');a=p.probe({});q=dict(p.trying);s.assertEqual(p.probe({}),a);s.assertEqual(p.trying,q);p.save();t=Profile(d/f'{r}.json').tried
            s.assertEqual(json.dumps(t),json.dumps(p.tried));s.assertLessEqual(len(a),2);print(r,{k:(v['s'],v['h'],v['first']) for k,v in t.items()},'这圈',a)
            wet={h[0] for h in p.hits if h[4]<0};s.assertFalse(wet&set(a))
if __name__=='__main__':unittest.main()

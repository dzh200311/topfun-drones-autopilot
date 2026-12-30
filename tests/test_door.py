import sys,os;sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import unittest,numpy as np
from topfun import travel,reload as rl
from topfun.travel import Traveler
class T(Traveler):
    def __init__(s,doors=(),walks=(),near=(100,650),dist=10):
        s.d=list(doors);s.w=list(walks);s.log=[];s.n=near;s.dist=dist;s.say=s.log.append
    def wait(s,x):pass
    def push(s,x,*k):s.log.append(k)
    def until_out(s):pass
    def door(s):return s.d.pop(0) if s.d else False
    def near(s):return s.n
    def goal(s):return s.n
    def bearing(s,p):return 0,s.dist
    def walk(s,*a,**k):s.log.append('walk');return s.w.pop(0) if s.w else False
    def until(s,*a,**k):return True
    def fail(s,m):raise RuntimeError(m)
class A(unittest.TestCase):
    def setUp(s):
        s.calls=[];s.o=rl.reload;rl.reload=lambda t:s.calls.append(1) or True
    def tearDown(s):rl.reload=s.o
    def test_flicker(s):                         # 读丢两次也不走开，直接按
        t=T([True,False,False,True]);t.walk_van();s.assertEqual(t.log[0],('triangle',));s.assertFalse(s.calls)
    def test_closed(s):                          # 贴着车没提示：重进一次再走
        t=T([False,True],[False,True]);t.walk_van();s.assertEqual(len(s.calls),1);s.assertEqual(t.log[:2],['walk','walk'])
    def test_far(s):                             # 离得远不重进
        t=T([False,True],[False,True],dist=80);t.walk_van();s.assertFalse(s.calls)
    def test_once(s):
        t=T([False],[False,False]);s.assertRaises(RuntimeError,t.walk_van);s.assertEqual(len(s.calls),1)
class P(unittest.TestCase):
    """走一遍菜单：只许按到自动存档"""
    def run_menu(s,texts,rows=('保存游戏','加载游戏')):
        class M:
            def __init__(m):m.keys=[];m.page='game';m.i=0;m.f=None
            def say(m,x):pass
            def wait(m,x):m.f=m.pic()
            def pic(m):
                f=np.zeros((893,1588,3),np.uint8);f[rl.ROWS[min(m.i,5)],300]=255;return f
            def tap(m,k,hold=0,then=0):
                m.keys.append((m.page,m.i,k))
                if k=='options':m.page='main';m.i=0
                elif k in('down','up'):m.i=max(0,m.i+(1 if k=='down' else -1))
                elif k=='circle':m.page='game'
                elif k=='cross':m.page={'main':'sub','sub':'list','list':'ask','ask':'loaded'}[m.page];m.i=0
                m.f=m.pic()
            def look(m,b=(0,0,1,1)):
                X=lambda q:type('t',(),{'s':q})()
                if b==rl.SLOT:return [X(texts)]
                return [X(q) for q in {'game':[],'main':['摄影工坊'],'sub':list(rows),'list':['加载'],'ask':['加载游戏存档？'],'loaded':[]}[m.page]]
            def selected(m):return 200,type('t',(),{'s':rows[min(m.i,len(rows)-1)]})()
            def near(m):return 1,1
            def push(m,*a):pass
        m=M();m.wait(0);return m,rl.reload(m)
    def test_ok(s):
        m,r=s.run_menu('但动保存）路的尽头');s.assertTrue(r);s.assertNotIn(('sub',0,'cross'),m.keys)
    def test_other_slot(s):                      # 选中的不是自动存档：绝不确认
        m,r=s.run_menu('路的尽头（73％）');s.assertFalse(r);s.assertFalse([k for k in m.keys if k[0] in('list','ask') and k[2]=='cross'])
if __name__=='__main__':unittest.main()

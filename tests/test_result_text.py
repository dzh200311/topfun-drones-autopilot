"""结算画面的文字：中文版和英文版都要认得出“飞完了”。"""
import types,unittest
from topfun.race import Runner
def read(*lines):
    r=Runner.__new__(Runner);r.ocr=types.SimpleNamespace(read=lambda f,b:[types.SimpleNamespace(s=x) for x in lines])
    r.hud=types.SimpleNamespace(read_log=[(0,82.532)]*8);r.src=types.SimpleNamespace(now=lambda:1);return r._result(None)
class A(unittest.TestCase):
    def test_done(s):
        for t in ('已完成','比赛失败','FINISHED','—PÅR•TIMEBEATEN','Complete'):s.assertEqual(read(t,'$1,500'),82.532,t)
    def test_not_done(s):
        for t in ('','鹿皮沼泽','PAR TIME'):s.assertIsNone(read(t),t)
if __name__=='__main__':unittest.main()

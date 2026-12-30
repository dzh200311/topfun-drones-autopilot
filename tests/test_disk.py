import unittest,tempfile,threading,time
from pathlib import Path
from topfun.disk import store
class A(unittest.TestCase):
    def test_busy(s):                             # 别人读着：等它读完再换，不报错
        p=Path(tempfile.mkdtemp())/'a.json';store(p,'1');f=open(p)
        threading.Timer(.4,f.close).start();t=time.time();store(p,'2');s.assertEqual(p.read_text(),'2');s.assertGreater(time.time()-t,.2)
    def test_stuck(s):                            # 一直不放：还是要报出来，原来的内容不坏
        p=Path(tempfile.mkdtemp())/'a.json';store(p,'1')
        with open(p):
            with s.assertRaises(PermissionError):store(p,'2')
        s.assertEqual(p.read_text(),'1')
if __name__=='__main__':unittest.main()

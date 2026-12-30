import ast,unittest,inspect
from pathlib import Path
from topfun import race
def dup(src):
    o=[]
    for n in ast.walk(ast.parse(src)):
        if not isinstance(n,(ast.ClassDef,ast.Module)):continue
        seen={}
        for f in n.body:
            if isinstance(f,(ast.FunctionDef,ast.ClassDef)):
                if f.name in seen and not any(isinstance(d,ast.Attribute) and d.attr in('setter','getter','deleter') for d in getattr(f,'decorator_list',())):o.append((getattr(n,'name','文件'),f.name,seen[f.name],f.lineno))
                seen[f.name]=f.lineno
    return o
class A(unittest.TestCase):
    def test_no_duplicate(s):                    # 同一个类里重名：后写的会悄悄盖掉先写的
        r=Path(race.__file__).parent;bad=[(p.name,*x) for p in [*r.glob('*.py'),r.parent/'run.py'] if p.exists() for x in dup(p.read_text('utf8'))];s.assertEqual(bad,[])
    def test_finds(s):s.assertEqual(len(dup('class A:\n def f(s):pass\n def f(s,x):pass\n')),1)
    def test_screen_reader(s):s.assertEqual(list(inspect.signature(race.Runner._result).parameters),['self','f'])
if __name__=='__main__':unittest.main()

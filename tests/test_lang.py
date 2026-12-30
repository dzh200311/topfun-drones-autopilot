"""输出的中英对照有没有漏：从源码里把会打印出来的中文全找出来，填上假数据，逐句翻译检查。"""
import ast,contextlib,io,itertools,os,re,sys,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
import run
from topfun import lang,menu
from topfun.courses import EN,SITES,find_site
HAN=re.compile('[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]')
SINK={'say','print','input','fail','error'}
WRONG='实际开始的是第 2 场'
# 变量里也是要翻译的话时，拿真会出现的值来填；其余的一律填 7
KNOWN={'BY_ID[site][1]':['罪恶海滩'],'BY_ID[self.site][1]':['罪恶海滩'],'NAMES[self.s]':list(menu.NAMES.values()),'NAMES[r.s]':list(menu.NAMES.values()),
       'KEY[name]':list(menu.KEY.values()),'KEY[b]':list(menu.KEY.values()),'name':['Leaf Links'],'cn':['罪恶海滩'],'s[1]':['罪恶海滩'],'s[0]':['vicebeach'],'sid':['vicebeach'],
       'prog.count()':['达标 7 场，只飞完 7 场，共 42 场'],'msg':['退不出赛场','试了 10 步还没进入第 7 场'],'err':['活动列表里没有找到“顶趣无人机”','列表里没有【卡普里】'],
       "self.ear.err or ''":['',"RuntimeError('没找到 chiaki.exe')","RuntimeError('没有声音数据')"],'self.exe':['chiaki.exe'],'exe':['chiaki.exe'],'q':['nowhere'],'e!r':["ValueError('x')"]}
E_IN={'menu.py':[WRONG],'run.py':['退不出赛场\n  画面上的字：[]\n  截图：x.png','认不出现在的画面，请停在选场页、结算页或倒计时再启动\n  当前画面：黑屏，截图：x.png','没找到 chiaki 窗口','画面停住十几秒，多半是串流断了：这一圈不算，也不记成绩','x']}

def cat(parts):
    return [''.join(p) for p in itertools.islice(itertools.product(*parts),400)]
def vals(n,f):
    """一个表达式可能打印出来的几种样子。"""
    if isinstance(n,ast.Constant):return [str(n.value)]
    if isinstance(n,ast.JoinedStr):return cat([vals(v,f) for v in n.values])
    if isinstance(n,ast.FormattedValue):
        k=ast.unparse(n.value)+('!r' if n.conversion==114 else '')
        if k in KNOWN:return KNOWN[k]
        if k=='e' and f in E_IN:return E_IN[f]
        v=vals(n.value,f)
        w=n.format_spec and ''.join(str(c.value) for c in n.format_spec.values if isinstance(c,ast.Constant)) or ''
        if v==['7'] and w and w[0]!='<':v=[format(7. if w[-1] in 'f%' else 7,w)]
        return v
    if isinstance(n,ast.IfExp):return vals(n.body,f)+vals(n.orelse,f)
    if isinstance(n,ast.BinOp) and isinstance(n.op,ast.Add):return cat([vals(n.left,f),vals(n.right,f)])
    if isinstance(n,ast.Subscript) and isinstance(n.value,ast.Dict):return sum((vals(v,f) for v in n.value.values),[])
    if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='tr':return [lang.tr(v) for v in vals(n.args[0],f)]      # 先翻好再拼进去的
    if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='join' and isinstance(n.func.value,ast.Constant):
        g=n.args[0];o=vals(g.elt,f) if isinstance(g,ast.GeneratorExp) else ['7']
        return o+[n.func.value.value.join([a,b]) for a in o for b in o]
    return KNOWN.get(ast.unparse(n),['7'])
def quiet(t):
    """文件说明、函数说明这类单独放着的字符串。"""
    return {id(n.value) for n in ast.walk(t) if isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant)}
def has(n):return any(isinstance(x,ast.Constant) and isinstance(x.value,str) and HAN.search(x.value) for x in ast.walk(n))
def found(p):
    """[(行号, 样子)]"""
    t=ast.parse(p.read_text('utf8'));doc=quiet(t);o=[];seen=set()
    def add(n,args):
        if not any(map(has,args)):return
        seen.update(id(x) for a in args for x in ast.walk(a))
        o.extend((n.lineno,' '.join(v)) for v in itertools.product(*(vals(a,p.name) for a in args)))
    own={n.name for n in ast.walk(t) if isinstance(n,ast.FunctionDef) and n.name=='say'} if p.name!='run.py' else set()      # reload.py 里有个同名的 say 是读屏幕，不是打印
    for n in ast.walk(t):
        if isinstance(n,ast.Call):
            k=n.func.attr if isinstance(n.func,ast.Attribute) else getattr(n.func,'id','')
            if k in SINK and not (isinstance(n.func,ast.Name) and k in own):add(n,n.args)
            elif k=='seek':add(n,n.args[2:])
            elif k=='__init__':add(n,n.args)
            elif k in('add_argument','ArgumentParser'):
                for w in n.keywords:
                    if w.arg in('help','description'):add(n,[w.value])
        elif isinstance(n,ast.Raise) and isinstance(n.exc,ast.Call) and p.name!='server.py':add(n,n.exc.args)
    if p.name=='run.py':                          # run.py 里的中文全都是给人看的：单独的词也要有
        parts={id(x) for n in ast.walk(t) if isinstance(n,ast.JoinedStr) for x in ast.walk(n) if x is not n}
        for n in ast.walk(t):
            if isinstance(n,(ast.JoinedStr,ast.Constant)) and id(n) not in doc|seen|parts and has(n):
                o.extend((n.lineno,v) for v in vals(n,p.name) if v!='地点：')
    return o
FILES=[ROOT/'run.py',ROOT/'viz/server.py',*(p for p in sorted((ROOT/'topfun').glob('*.py')) if p.name!='lang.py')]
ALL=[(p.name,*x) for p in FILES for x in found(p)]
WORDS=[*menu.NAMES.values(),*menu.KEY.values(),*(s[1] for s in SITES)]

class A(unittest.TestCase):
    def setUp(s):
        q=mock.patch.dict(os.environ);q.start();s.addCleanup(q.stop);os.environ.pop('TOPFUN_LANG',None);s.addCleanup(lang.setup,'zh')
    def cli(s,*a):
        o=io.StringIO()
        with contextlib.redirect_stdout(o),contextlib.suppress(SystemExit):run.main(list(a))
        return o.getvalue()
    def test_finds_enough(s):                     # 找字的办法要是坏了，下面几条会白白通过
        n={f:len({l for g,l,_ in ALL if g==f}) for f in {x[0] for x in ALL}}
        for f,k in (('run.py',30),('race.py',25),('menu.py',22),('travel.py',14),('route.py',5),('wgc.py',4),('capture.py',3),('ear.py',2),('reload.py',2),('pad.py',2),('ocr.py',1)):
            s.assertGreaterEqual(n.get(f,0),k,f)
    def test_all_translated(s):
        lang.setup('en');bad=[]
        for f,l,t in [*((p.name,*x) for p in FILES for x in found(p)),*(('词',0,w) for w in WORDS)]:
            e=lang.tr(t)
            if not e.isascii():bad.append(f'{f}:{l} {t!r} → {e!r}')
        s.assertEqual(sorted(set(bad)),[])
    def test_english_side(s):
        for zh,en in lang.TABLE.items():
            s.assertTrue(en.isascii(),en);a=re.findall(r'\{\w?\}',zh)
            en.format(*a);s.assertEqual(en.count('{'),len(a),zh)
            s.assertEqual(zh[:len(zh)-len(zh.lstrip())],en[:len(en)-len(en.lstrip())],zh)      # 缩进、换行照旧
    def test_table_used(s):                       # 源码里改了话、对照表没跟着改：剩下没人用的行
        lang.setup('en');dead=[]
        T=[t for *_,t in ALL]+WORDS+['卡住','通过',WRONG];T+=[x for t in T for x in re.split('，|：|（',t)]
        rx={zh:re.compile(''.join(lang._KIND[p] if i%2 else re.escape(p) for i,p in enumerate(re.split(r'(\{\w?\})',zh))),re.S) for zh in lang.TABLE}
        for zh,r in rx.items():
            if not any(r.search(t) for t in T):dead.append(zh)
        s.assertEqual(dead,[])
    def test_chinese_same(s):
        s.assertEqual(lang.setup('zh'),'zh')
        for *_,t in ALL:s.assertIs(lang.tr(t),t)
        for a in (('收不到手柄震动：',OSError('x')),('  坐渡轮',),(3,)):
            x,y=io.StringIO(),io.StringIO();print(*a,file=x);lang.say(*a,file=y);s.assertEqual(x.getvalue(),y.getvalue())
    def test_samples(s):
        lang.setup('en')
        for zh,en in (('  第 3 次：通过，穿过 22 环，用时 83.200s / 标准 84s','  Try 3: passed, 22 rings, time 83.200s / par 84s'),
                      ('  第 3 次：飞完了，没到标准时间，穿过 22 环，用时 93.200s / 标准 84s','  Try 3: finished, par not beaten, 22 rings, time 93.200s / par 84s'),
                      ('[罪恶海滩] 第 2 场 Vice Regal Hotel（标准 1:41）','[Vice Beach] Race 2: Vice Regal Hotel (par 1:41)'),
                      ('  地图方向记错了，按最近几圈实测改正：第 3 段转 +5 度，第 12 段转 -4 度','  Map directions were wrong, corrected from recent laps: leg 3 turned +5 degrees, leg 12 turned -4 degrees'),
                      ('    高低要让开的段：3（更高），5（更低）','    Legs flown higher or lower to avoid hits: 3 (higher), 5 (lower)'),
                      ('    立墙的段：3（12 处右 +1.2，界外撞 50% 界内 10%），4（7 处左 -0.8，界外撞 60% 界内 0%）','    Legs with a virtual wall: 3 (at 12 right +1.2, hits beyond 50% inside 10%), 4 (at 7 left -0.8, hits beyond 60% inside 0%)'),
                      ('开始：卡普里，要飞第 1、3 场。按 F8 停止','Starting at Capri, race 1, 3. Press F8 to stop.')):
            s.assertEqual(lang.tr(zh),en)
        t=lang.tr("停下了：手机里没有打开“坐我行”\n  画面上的字：['标准时间，退出', '重试']\n  截图：C:\\用户\\x.png")      # 屏幕上读到的字和路径原样留着
        s.assertIn('Simplified Chinese',t);s.assertTrue(t.endswith("\n  Text on screen: ['标准时间，退出', '重试']\n  Screenshot: C:\\用户\\x.png"),t)
        s.assertEqual(lang.tr('没见过的话'),'没见过的话');s.assertEqual(lang.tr('plain'),'plain')
    def test_choice(s):
        with mock.patch.object(lang,'_system',lambda:'en'):
            s.assertEqual(lang.setup(),'en');os.environ['TOPFUN_LANG']='zh-CN';s.assertEqual(lang.setup(),'zh');s.assertEqual(lang.setup('en'),'en')
            os.environ['TOPFUN_LANG']='fr';s.assertEqual(lang.setup(),'en')
        with mock.patch.object(lang,'_system',lambda:'zh'):s.assertEqual(lang.setup(),'zh')
        s.assertIn(lang._system(),('zh','en'))
    def test_cli(s):
        for a in ('--list',),('--help',):
            zh=s.cli(*a,'--lang','zh');en=s.cli(*a,'--lang=en')
            s.assertTrue(HAN.search(zh));s.assertTrue(en.isascii(),en);s.assertGreater(len(en),500)
        s.assertIn('Simplified Chinese',' '.join(en.split()));s.assertIn('--lang',en)
        lang.setup('en')
        with mock.patch('builtins.input',side_effect=['vice beach']) as q,contextlib.redirect_stdout(io.StringIO()) as o:s.assertEqual(run.ask_site('nowhere'),'vicebeach')
        s.assertTrue(o.getvalue().isascii(),o.getvalue());s.assertTrue(q.call_args[0][0].isascii())
    def test_renew_keeps_language(s):
        class R:
            def __init__(r,*a,**k):s.assertIs(k['say'],lang.say)
            def play(r,*a,**k):raise run.Renew('capri')
        dev=lambda:(mock.MagicMock(),mock.MagicMock())
        with mock.patch.object(run,'SiteRunner',R),mock.patch.object(run,'Hotkey',mock.MagicMock()),contextlib.redirect_stdout(io.StringIO()):
            s.assertEqual(run.main(['capri','--redo','--lang','en'],data=ROOT/'no_such_dir',devices=dev),3);s.assertEqual(run.RENEW[-2:],['--lang','en'])
            s.assertEqual(run.main(['capri','--redo'],data=ROOT/'no_such_dir',devices=dev),3);s.assertNotIn('--lang',run.RENEW)
    def test_site_names(s):
        s.assertEqual(set(EN),{x[0] for x in SITES})
        for i,cn,_ in SITES:
            for q in (i,cn,EN[i],EN[i].upper(),EN[i].lower(),EN[i].replace(' ',''),EN[i].replace(' ','-'),f' {EN[i]} '):s.assertEqual(find_site(q)[0],i,q)
        s.assertEqual(find_site('Port G')[0],'gellhorn')
        for q in ('','port','island','xyz','d','罪','，'):s.assertEqual((find_site(q) or [None])[0],'vicebeach' if q=='罪' else None,q)
if __name__=='__main__':unittest.main()

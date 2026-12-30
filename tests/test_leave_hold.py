"""退出比赛要按到圆环转满：按着的时候图标和计时器常常认不出来，不能当成已经退出就松手。"""
import unittest
from topfun import menu
FILL=1.9                                          # 按住 ○ 这么久圆环才转满
class Game:
    """只管退出这一步：没按满就松手，比赛照旧；按满了黑一下，然后是走回车边的动画，最后是选场页。"""
    def __init__(s,misread):s.t=0.;s.down=None;s.out=None;s.early=False;s.misread=misread
    def now(s):return s.t
    def neutral(s):pass
    def button(s,name,on):
        assert name=='circle'
        if on:s.down=s.t
        else:
            if s.out is None:s.early=True
            s.down=None
    def look(s):
        s.t+=1/45
        if s.out is None and s.down is not None and s.t-s.down>=FILL:s.out=s.t
        if s.out is not None:
            a=s.t-s.out;return 'black' if a<.07 else 'none' if a<12 else 'select'
        return s.misread(s.t-s.down) if s.down is not None else 'race'
def leave(misread):
    g=Game(misread);r=menu.SiteRunner.__new__(menu.SiteRunner);r.src=r.pad=g;r.s='race';r.ic={};r.live=0.
    def step():
        r.live+=1/45;r.s=g.look();return r.s
    r.step=step
    def fail(m):raise AssertionError(m)
    r.fail=fail;r.leave();return g
class T(unittest.TestCase):
    def test_not_released_early(s):
        for nm,f in (('浅色地面：计时器和图标都认不出',lambda a:'none'),
                     ('圆环填白像选场页',lambda a:'none' if a<1. else 'select'),
                     ('一直认得出',lambda a:'race'),
                     ('来回跳',lambda a:('race','none','result','?')[int(a*20)%4])):
            g=leave(f);s.assertIsNotNone(g.out,nm);s.assertFalse(g.early,nm)
if __name__=='__main__':unittest.main()

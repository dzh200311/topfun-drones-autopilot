
import os
# 规划只用 6 个线程：实测 4 个和 24 个一样快，多开只会空转，把串流解码和画面采集挤卡
os.environ.setdefault("NUMBA_NUM_THREADS", "6")


def _stale():
    """编译缓存只认自己那个文件的改动时间：dyn.py 改了，别的文件里用到它的函数还会拿旧的来跑。比 dyn.py 旧的一律重编。"""
    from pathlib import Path
    d = Path(__file__).parent
    t = (d / "dyn.py").stat().st_mtime
    q = [(f, f.name.rsplit(".py", 1)[0]) for f in (d / "__pycache__").glob("*.nb[ic]") if not f.name.startswith("vision")]
    old = {n for f, n in q if f.stat().st_mtime < t}
    for f, n in q:
        if n in old:
            f.unlink(missing_ok=True)


try:
    _stale()
except OSError:
    pass

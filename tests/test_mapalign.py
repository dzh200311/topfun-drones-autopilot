"""录像里方向没把握的段（地图的 dim）：一圈就改；有把握的段照旧要两圈。python test_mapalign.py"""
import json
import tempfile
from pathlib import Path

import numpy as np

from topfun import check, learn


def make(dim, gone=()):
    d = Path(tempfile.mkdtemp())
    (d / "maps").mkdir()
    (d / "data" / "profiles").mkdir(parents=True)
    rings = {str(k): [20. * (k + 1), 0., 0.] for k in range(14)}
    j = dict(best=None, passed=False, attempts=0, crashes={}, tunes={}, psi0=0., psi_conf=.9, complete=True, laps=0, rings=rings,
             count={k: 1 for k in rings}, paths={k: [1.6, [[f, 0., 0., 0.] for f in (.2, .4, .6, .8)], "demo"] for k in rings}, flight={}, dim=dim)
    (d / "maps" / "x_1.json").write_text(json.dumps(j), "utf8")
    learn.MAPS = d / "maps"
    p = learn.Profile(d / "data" / "profiles" / "x_1.json")
    p.gone = list(gone)
    return p


def lap(last, read):
    """假的一圈：飞到第 last 环；read 是方位条量出来的 {段: 偏几度}"""
    R = np.zeros((50, 22))
    R[:, 6] = np.linspace(0, last, 50).astype(int)
    return R, read


def run(p, *laps):
    it = {id(R): r for R, r in laps}
    old, p._recent = check.bearings, lambda rows=(), n=12: [R for R, _ in laps]
    check.bearings = lambda R, rings: dict(it[id(R)])
    try:
        return p.align()
    finally:
        check.bearings = old


calm = {k: .5 for k in range(1, 12)}
assert run(make([5]), lap(12, {**calm, 5: 20.})) == [(5, 20)]                       # 没把握的段，一圈就改
assert run(make([]), lap(12, {**calm, 5: 20.})) == []                               # 有把握的段，一圈不动
assert run(make([]), lap(12, {**calm, 5: 20.}), lap(12, {**calm, 5: 20.})) == [(5, 20)]
assert run(make([5]), lap(6, {**calm, 5: 20.})) == []                               # 改完这段马上就撞了：再等一圈
assert run(make([5]), lap(12, {k: 40. for k in calm})) == []                        # 整圈都对不上：数错了环，不信
assert run(make([5]), lap(12, {**calm, 5: 20.}), lap(12, {**calm, 5: 0.})) == []    # 两圈说法不一
p = make([5])
assert run(p, lap(12, {**calm, 5: 20.})) == [(5, 20)] and run(p, lap(12, {**calm, 5: -20.})) == []      # 改过一次以后就照旧要两圈
assert make([3, 5, 8], gone=[4])._dim() == {3, 4, 7}                                # 删过环，编号跟着挪
p = make([3, 5])
p.lead = [1., 0., 0.]
assert p._dim() == {4, 6}
f = learn.MAPS / "x_1.json"                                                         # 地图里的 fixed：更早的飞行记录不用
j = json.loads(f.read_text("utf8"))
j["fixed"] = 123.
f.write_text(json.dumps(j), "utf8")
assert learn.Profile(p.path.with_name("x_1.json")).fixed == 123.
print("OK")

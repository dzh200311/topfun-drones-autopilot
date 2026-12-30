"""算一场现在真正要飞的线和代价表：直接调用飞行程序自己的 Profile.shifts()、danger()、Ilc.apply()，不另写一套。
由 server.py 启动，一次算一场，只读项目：档案先复制到系统临时目录再读。

    python viz/planworker.py 项目目录 场次 输出.json
"""
import sys

sys.dont_write_bytecode = True

import json
import os
import shutil
import tempfile
import types
from pathlib import Path

for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ[_v] = "1"

ROOT, RACE, OUT = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3])
_stub = types.ModuleType("numba")                      # 不编译，也就不会往项目里写缓存
_stub.njit = lambda *a, **k: a[0] if a and callable(a[0]) else (lambda g: g)
_stub.prange = range
sys.modules["numba"] = _stub
sys.path.insert(0, str(ROOT))

import numpy as np

import topfun.ilc as IL
import topfun.learn as LN


class Laps(type(Path())):
    """临时目录里的档案路径，但去找飞行记录时指回项目的 data/logs。"""
    @property
    def parent(self):
        p = super().parent
        return _Up(p) if p == WORK else p


class _Up(type(Path())):
    @property
    def parent(self):
        return ROOT / "data"


def main():
    for x in (".json", ".free.json", ".ilc.json"):
        f = ROOT / "data" / "profiles" / (RACE + x)
        if f.exists():
            shutil.copy(f, WORK)
    p = LN.Profile(WORK / f"{RACE}.json")
    p.path = Laps(WORK / f"{RACE}.json")               # Profile 会把传进去的路径转成普通 Path，所以读完再换
    shift = p.shifts()
    nav = types.SimpleNamespace(shift=shift, risk=p.danger(shift), paths=p.paths, map={k: np.array(v, float) for k, v in p.rings.items()})
    base = {k: [[float(x) for x in q] for q in v] for k, v in shift.items()}
    try:
        IL.Ilc(p.path, free=p.free).apply(nav)
        ilc = True
    except AttributeError:                             # 逐圈修正的接口改过：只少这一步，页面上会写明
        nav.shift, ilc = shift, False
    lines = {k: [[round(float(x), 3) for x in q] for q in v] for k, v in nav.shift.items() if len(v)}
    j = {"shift": lines, "base": base, "risk": {k: np.round(np.asarray(v, float), 4).tolist() for k, v in nav.risk.items()},
         "mine": sorted(int(k) for k in getattr(p, "mine", {})), "ilc": ilc, "logs": len(getattr(p, "_push", {}))}
    t = OUT.with_suffix(".tmp")
    t.write_text(json.dumps(j, allow_nan=False, default=float), "utf8")
    t.replace(OUT)


WORK = Path(tempfile.mkdtemp(prefix="topfun_plan_"))
try:
    main()
finally:
    shutil.rmtree(WORK, ignore_errors=True)

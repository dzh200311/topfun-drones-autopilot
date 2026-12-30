"""失败归类的计算进程，由 server.py 启动：一次算一圈，只读项目，结果写到系统临时目录。

标准输入每行一个任务 {"log", "race", "snap"(快照 json 路径或 null), "sig", "ver", "out"}，算完回一行 "@ok" 或 "@err 原因"。
算法：每圈每段第一次撞的那一刻，离飞这一圈时“选的线”多远。
numba 用空壳顶替（不编译、不往项目里写缓存），其中最慢的一步换成 server.expect_np。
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

ROOT = Path(sys.argv[1]).resolve()
_stub = types.ModuleType("numba")
_stub.njit = lambda *a, **k: a[0] if a and callable(a[0]) else (lambda g: g)
_stub.prange = range
sys.modules["numba"] = _stub
sys.path.insert(0, str(ROOT))

import numpy as np

import server
import topfun.dyn
import topfun.learn as LN
import topfun.smooth as SM
import topfun.tunnel as T

sys.modules["topfun_ro.dyn"] = topfun.dyn
T._expect = server.expect_np


def lap(job, tmp):
    race = job["race"]
    prof, side = tmp / f"{race}.json", tmp / f"{race}.free.json"
    for f in (prof, side):
        f.unlink(missing_ok=True)
    if job["snap"]:
        src, free = Path(job["snap"]), Path(job["snap"]).with_suffix(".free")
    else:
        src = ROOT / "data" / "profiles" / f"{race}.json"
        free = src.with_name(f"{race}.free.json")
    if src.exists():                                   # 没有档案时 Profile 自己会用自带的录像地图
        shutil.copy(src, prof)
    if free.exists():
        shutil.copy(free, side)
    p = LN.Profile(prof)
    z = p.shifts()
    R = np.load(job["log"])
    q = SM.clean(R, p.rings, p.size)
    if q is None:
        return {"skip": "记录太短或和地图对不上"}
    Q, H = q
    g, t, tm = Q[:, 6].astype(int), Q[:, 0], R[:, 24]
    ok = np.flatnonzero(np.isfinite(tm))
    first = float(tm[ok[0]] - (R[ok[0], 0] - R[0, 0])) if len(ok) else 0.           # 时间轴同页面上的轨迹
    out, last = [], int(g.max())
    for k in range(last + 1):
        i = np.flatnonzero(g == k)
        if len(i) < 8 or k not in p.paths:
            continue
        w = T.route(p.rings, p.paths[k], k)
        if w is None:
            continue
        hit = [a for a, b in H if g[a] == k]
        if k == last and not hit:                      # 最后一段没飞完，用时不能算；撞了的仍然列出来
            continue
        e = {"k": k, "T": None if k == last else round(float(t[i[-1]] - t[i[0]]), 3), "c": "none"}
        if hit:
            s, r, h = T.project(w, Q[i, 7:9], Q[i, 14])
            L = T._length(w)[-1]
            zz = np.array(z.get(k, [[0, 0, 0], [1, 0, 0]]), float)
            tr, th = np.interp(s / L, zz[:, 0], zz[:, 1]), np.interp(s / L, zz[:, 0], zz[:, 2])
            j = int(np.flatnonzero(i == hit[0])[0])
            dr, dh, at = float(r[j] - tr[j]), float(h[j] - th[j]), float(s[j])
            c = "line" if abs(dr) < .45 and abs(dh) < .4 else "start" if at < 4 else "lat" if abs(dr) >= .45 else "alt"
            e.update(c=c, s=round(at, 1), L=round(float(L), 1), dr=round(dr, 2), dh=round(dh, 2), nh=len(hit),
                     t=round(float(t[hit[0]] - R[0, 0]) + first, 2))
        out.append(e)
    return {"segs": out, "nhit": len(H)}


def main():
    tmp = Path(tempfile.gettempdir()) / "topfun_viz_cache" / "work" / str(os.getpid())
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        for line in sys.stdin:
            try:
                job = json.loads(line)
                res = {"ver": job["ver"], "sig": job["sig"], "snap": Path(job["snap"]).stem if job["snap"] else None, **lap(job, tmp)}
                out = Path(job["out"])
                part = out.with_suffix(".tmp")
                part.write_text(json.dumps(res, allow_nan=False, default=float), "utf8")
                part.replace(out)
                print("@ok", flush=True)
            except Exception as e:
                print("@err " + f"{type(e).__name__}: {e}".replace("\n", " ")[:200], flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

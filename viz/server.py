"""顶趣无人机遥测台：只读地看 data/ 和 topfun/maps，绝不写项目里的任何文件。

    python viz/server.py [--port 8777] [--logs 文本日志目录] [--root 项目目录] [--open]

只监听 127.0.0.1；没有页面打开时什么都不做。

实时：飞行程序每帧（10 Hz 就够）写 data/live.json，超过 2 秒没更新就当没有。字段：
    site "ambrosia_2"，ring 目标环，x y z / tx ty tz 估计位置和目标环（与 npy 记录同一坐标），psi 航向（弧度），
    vx vy vz，keys [进退, 移, 转, 升降]，timer 游戏计时，seen [x, y, r] 或 null，compass 度。NaN 要写成 null。

失败归类：有页面在看时，另起一个最低优先级的单线程进程（whyworker.py）逐圈算，结果按飞行记录缓存在系统临时目录 topfun_viz_cache。

模拟圈（可选）：data/sim/SITE_N.jsonl，每行一圈 {"sd" 种子, "T" 用时, "done" 是否飞完, "hits" 撞次数, "k" 到第几环, "tag" 名字}。
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True          # 不往项目里写 __pycache__

import argparse
import base64
import importlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")              # 算通道时只用一个线程，别和飞行程序抢

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA, MAPS, STATIC = ROOT / "data", ROOT / "topfun" / "maps", HERE / "static"
LOGS: Path | None = DATA / "rec"
LIVE = DATA / "live.json"
OBST = DATA / "obstacles"
SIM = DATA / "sim"
LOCK = threading.RLock()
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


def load_sites():
    ns: dict = {"__name__": "courses"}
    exec(compile((ROOT / "topfun" / "courses.py").read_text("utf8"), "courses.py", "exec"), ns)
    return ns["SITES"]


if "--root" in sys.argv[:-1]:                          # 赛道名在读参数之前就要用
    ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
SITES = load_sites()
RACES = {f"{s}_{i + 1}": (s, cn, i, name, par) for s, cn, rs in SITES for i, (name, par) in enumerate(rs)}
BY_CN = {cn: s for s, cn, _ in SITES}


# ---------------------------------------------------------------- 读文件：文件随时可能正在被改写
_json: dict = {}


def read_json(p: Path):
    """按修改时间缓存；读到半截就先用上一次的。"""
    try:
        st = p.stat()
    except OSError:
        return None
    sig, old = (st.st_mtime_ns, st.st_size), _json.get(p)
    if old and old[0] == sig:
        return old[1]
    for _ in range(3):
        try:
            v = json.loads(p.read_text("utf8"))
            _json[p] = (sig, v)
            return v
        except (OSError, ValueError):
            time.sleep(.03)
    return old[1] if old else None


_ends: dict = {}


def npy_ends(p: str, sig):
    """只读首尾两行：(行数, 起始时刻, 结束时刻, 最后的目标环)。"""
    if p in _ends and _ends[p][0] == sig:
        return _ends[p][1]
    out = None
    try:
        with open(p, "rb") as f:
            ver = np.lib.format.read_magic(f)
            shape, fortran, typ = (np.lib.format.read_array_header_1_0 if ver[0] == 1 else np.lib.format.read_array_header_2_0)(f)
            if len(shape) == 2 and shape[0] > 1 and not fortran:
                base, row = f.tell(), shape[1] * typ.itemsize
                a = np.frombuffer(f.read(row), typ)
                f.seek(base + (shape[0] - 1) * row)
                b = np.frombuffer(f.read(row), typ)
                out = (shape[0], float(a[0]), float(b[0]), int(b[6]))
    except (OSError, ValueError, IndexError):
        return None                                   # 还没写完，下次再读
    _ends[p] = (sig, out)
    return out


def scan_logs():
    """{race: [(圈号, 路径, (mtime_ns, size)), ...]}"""
    out: dict = {}
    try:
        with os.scandir(DATA / "logs") as it:
            for e in it:
                m = re.fullmatch(r"([a-z]+_\d)_(\d+)\.npy", e.name)
                if m and m[1] in RACES:
                    st = e.stat()
                    out.setdefault(m[1], []).append((int(m[2]), e.path, (st.st_mtime_ns, st.st_size)))
    except OSError:
        pass
    for v in out.values():
        v.sort()
    return out


# ---------------------------------------------------------------- 文本日志
_txt: dict = {}
_shift: dict = {}
HEAD = re.compile(r"\[(.+?)\] 第 (\d) 场")
LAP = re.compile(r"^\s*([\d.]+)?\s*第 (\d+) 次：(.+?)，穿过 (-?\d+) 环(?:，用时 ([\d.]+)s)?")


def text_logs():
    """每份日志解析一次：[(文件名, 开始时刻, mtime, 行, 圈次结果)]，按修改时间从旧到新。"""
    if not LOGS or not LOGS.is_dir():
        return []
    out, logs = [], None
    for d in (LOGS, LOGS / "oldtxt"):             # 旧日志整理时挪进了 oldtxt
        for e in os.scandir(d) if d.is_dir() else ():
            if not re.fullmatch(r"\w+\.txt", e.name):
                continue
            try:
                st = e.stat()
                sig = (st.st_mtime_ns, st.st_size)
                old = _txt.get(e.path)
                if not old or old[0] != sig:
                    if st.st_size > 4_000_000:
                        continue
                    lines = Path(e.path).read_text("utf8", "replace").splitlines()
                    _txt[e.path] = old = (sig, parse_text(lines, st.st_ctime), lines)
                if old[1] is not None:
                    d = _shift.get(e.path)            # 写完的日志只对一次；正在写的每次重对
                    if not d or d[0] != sig:
                        logs = logs or scan_logs()
                        d = _shift[e.path] = (sig, shift(old[1], st, logs))
                    d = d[1]
                    out.append((e.name, st.st_ctime + d, st.st_mtime, old[2], [(q[0], q[1] + d, *q[2:]) for q in old[1]] if d else old[1]))
            except OSError:
                pass
    out.sort(key=lambda q: q[2])
    return out


def shift(res, st, logs):
    """日志里的秒数不一定从文件建立时算起（赶路、重连会晚几分钟才开始计时）：和飞行记录的保存时刻对一下，差多少秒。"""
    if not res:
        return 0.
    last = res[-1][1]
    D = [(sig[0] / 1e9 - q[1], i) for i, q in enumerate(res) for _, _, sig in logs.get(q[0], []) if -8 < sig[0] / 1e9 - q[1] < st.st_mtime - last + 10]
    score = lambda d: (len({i for e, i in D if abs(e - d) < 4}), -abs(d))
    best = max((d for d, _ in D), key=score, default=0.)
    return best if score(best)[0] > score(0.)[0] else 0.


def parse_text(lines, t0):
    """真机日志里的 [(race, 绝对时刻, 第几次, 结果, 过环数, 用时)]；不是真机日志返回 None。"""
    race, res, ok = None, [], False
    for s in lines:
        m = HEAD.search(s)
        if m and m[1] in BY_CN and re.match(r"\s*[\d.]+\s", s):
            race, ok = f"{BY_CN[m[1]]}_{m[2]}", True
            continue
        m = LAP.match(s)
        if m and m[1] and race:
            done = m[3].startswith(("通过", "飞完"))      # 超时截止的圈也写了用时，但没飞完，不能算成绩
            res.append((race, t0 + float(m[1]), int(m[2]), m[3], int(m[4]), float(m[5]) if m[5] and done else None))
    return res if ok else None


def official(race):
    return [(q, f[0]) for f in text_logs() for q in f[4] if q[0] == race]


def events(n=90):
    """最近几份真机日志接起来的尾巴。"""
    out = []
    for name, t0, _, lines, _ in reversed(text_logs()):
        cur = []
        for s in lines:
            m = re.match(r"\s*([\d.]+)\s+(\S.*)", s)
            if not s.strip() or re.match(r"[\d.]+ fps|last \[", s):
                continue
            timed = m and s[:1].isdigit()
            cur.append([round(t0 + float(m[1]), 1) if timed else None, (m[2] if timed else s).strip()[:400], name])
        out = cur + out
        if len(out) >= n:
            break
    return out[-n:]


# ---------------------------------------------------------------- 地图
def path_points(rings, paths, k):
    """第 k 段示范路线上的点（含两端）。"""
    b = np.array(rings[k], float)
    a = np.array(rings.get(k - 1, [0, 0, 0]) if k else [0, 0, 0], float)
    w = np.array(paths[k][1], float).reshape(-1, 4) if k in paths and paths[k][1] else np.zeros((0, 4))
    return np.vstack([a, a + w[:, :1] * (b - a) + w[:, 1:], b])


def clean_map(j):
    if not j:
        return None
    rings = {int(k): [float(x) for x in v[:3]] for k, v in j.get("rings", {}).items()}
    paths = {int(k): [v[0], v[3], *v[2:3]] if len(v) > 3 else v for k, v in j.get("paths", {}).items()}     # 同 learn.Profile：以原始示范为准
    return {"rings": rings, "paths": paths, "psi0": j.get("psi0"), "lead": j.get("lead")}


def race_map(race):
    """(现在用的地图, 学过没有, 原始 json, 录像原图)"""
    prof, orig = read_json(DATA / "profiles" / f"{race}.json"), read_json(MAPS / f"{race}.json")
    learned = bool(prof and prof.get("rings"))
    return clean_map(prof if learned else orig), learned, (prof if learned else orig) or {}, clean_map(orig)


def corrections(cur, orig, raw, learned):
    """学过的地图比录像原图改了多少：逐段比较环到环的方向、长度、高差。整体转角（起飞朝向改正）先扣掉。"""
    if not learned or not orig or not cur:
        return None
    sh = 1 if cur["lead"] else 0                  # 补过第一个环：后面的编号整体 +1
    rows, zero = [], [0., 0., 0.]
    for k in sorted(cur["rings"]):
        o = k - sh
        if o < 0 or o not in orig["rings"] or k and k - 1 not in cur["rings"] or sh and k == 1:
            continue
        a = np.subtract(cur["rings"][k], cur["rings"][k - 1] if k else zero)
        b = np.subtract(orig["rings"][o], orig["rings"][o - 1] if o else zero)
        la, lb = np.hypot(*a[:2]), np.hypot(*b[:2])
        if la < .5 or lb < .5:
            continue
        rows.append([k, float(np.degrees(np.arctan2(a[1], a[0]) - np.arctan2(b[1], b[0]))), float(la / lb), float(a[2] - b[2])])
    if not rows:
        return None
    ang = np.radians([r[1] for r in rows])
    rot = 0.
    if cur["psi0"] is not None and orig["psi0"] is not None:
        rot = float((cur["psi0"] - orig["psi0"] + 180) % 360 - 180)
    med = float(np.degrees(np.median((ang - np.radians(rot) + np.pi) % (2 * np.pi) - np.pi))) + rot
    n = raw.get("count", {})
    return {"psi0": [orig["psi0"], cur["psi0"]], "rot": round(med, 2), "shift": sh,
            "legs": [[k, round((d - med + 180) % 360 - 180, 1), round(q, 3), round(z, 2), n.get(str(k))] for k, d, q, z in rows]}


# ---------------------------------------------------------------- 飞过的通道和据此推算的危险图
_tun: list = [None, None]


def tunnel():
    """飞行程序自己的 topfun/tunnel.py。只用里面的纯 numpy 函数，所以拿空壳顶替 numba：不编译，也不碰它的缓存目录。"""
    f = [ROOT / "topfun" / n for n in ("tunnel.py", "dyn.py")]
    sig = tuple(q.stat().st_mtime_ns for q in f)
    if _tun[0] == sig:
        return _tun[1]
    import types
    stub, pkg, old = types.ModuleType("numba"), types.ModuleType("topfun_ro"), sys.modules.get("numba")
    stub.njit = lambda *a, **k: a[0] if a and callable(a[0]) else (lambda g: g)
    stub.prange, pkg.__path__ = range, [str(ROOT / "topfun")]
    try:
        for n in ("topfun_ro.tunnel", "topfun_ro.dyn"):
            sys.modules.pop(n, None)
        sys.modules["numba"], sys.modules["topfun_ro"] = stub, pkg
        _tun[:] = [sig, importlib.import_module("topfun_ro.tunnel")]
    except Exception:
        if _tun[1] is None:                            # 源码正改到一半就先用旧的
            raise
    finally:
        sys.modules.pop("numba", None)
        if old:
            sys.modules["numba"] = old
    return _tun[1]


def expect_np(t, tk, K, psi, vx, vy, A, D, Lh, Ly):
    """tunnel._expect 的向量版：所有行同时往前推（原版没有 numba 时一圈要 5 秒）。结果由 hits_of() 抽查核对。"""
    t1, t2, Am, k, kb, g, tz, Az, kz, kzb, tw, W, tb, cy, tzo, to = D
    from numpy import abs as ab, minimum as mn, where as wh
    dyn, dt, out = sys.modules["topfun_ro.dyn"], .0125, np.zeros((len(t), 2))
    I = np.flatnonzero(A >= 0)
    if not len(I):
        return out
    a, end = A[I], t[I]
    X, T, on = np.zeros((13, len(I))), t[a] - .9, np.zeros(len(I), bool)
    find = lambda q: np.maximum(np.searchsorted(tk, q, "right") - 1, 0)
    h0, F = find(T - Lh), K.astype(float)
    push = lambda x, dr: x + (Am * m * dr[0] - wh(dr[1] * x > 0, k, kb) * x) * dt
    while True:
        go = T < end
        if not go.any():
            break
        new = ~on & (T >= t[a])
        X[2, new], X[3, new], X[4, new] = psi[a[new]], vx[a[new]], vy[a[new]]
        on |= new
        h, u = find(T - Lh), np.maximum(find(T - Ly), h0)
        f, s, y, Y = F[h, 0], F[h, 1], F[u, 2], X.copy()
        r = Y[9]
        Y[9] = r + wh(y == 0, -r * min(1., dt / tb), wh(y * r < 0, y * mn(to * dt, ab(r) + dt / tw), (y - r) * min(1., dt / tw)))
        Y[5] += (f - Y[5]) * min(1., dt / t1)
        Y[6] += (s - Y[6]) * min(1., dt / t1)
        da = (Y[5] - Y[7]) * min(1., dt / t2)
        Y[7] += da
        Y[8] += (Y[6] - Y[8]) * min(1., dt / t2)
        Y[2] += W * Y[9] * dt - cy * Y[8] * da
        c, n, lift = np.cos(Y[2]), np.sin(Y[2]), min(1.4, max(.45, 1.))      # 这里升降恒为 0，和原版一样
        p, q = Y[3] * c + Y[4] * n, -Y[3] * n + Y[4] * c
        m = lift * (1 - (1 - g) * mn(1., 2 * ab(Y[7] * Y[8]) / (Y[7] ** 2 + Y[8] ** 2 + 1e-6)))
        p, q = push(p, (Y[7], f)), push(q, (Y[8], s))
        Y[3], Y[4] = p * c - q * n, p * n + q * c
        X[:, go] = Y[:, go]
        T = T + dt
    out[I, 0], out[I, 1] = np.hypot(X[3], X[4]), X[2] - psi[a]
    return out


_hits: dict = {}


def hits_of(path, sig):
    """疑似碰撞 [[从头算的秒, 目标环], ...]，判断全由 tunnel.contacts() 做，只把里面最慢的一步换成向量版，并抽 6 行和原版对。"""
    T = tunnel()
    key = (sig, _tun[0])
    if path in _hits and _hits[path][0] == key:
        return _hits[path][1]
    a, slow = load_lap(path), getattr(T, "_slow", None) or T._expect
    T._slow, worst = slow, [0.]

    def fast(t, tk, K, psi, vx, vy, A, *q):
        E, ok = expect_np(t, tk, K, psi, vx, vy, A, *q), np.flatnonzero(A >= 0)
        if len(ok):
            i = ok[np.linspace(0, len(ok) - 1, 6).astype(int)]
            B = np.full(len(A), -1)
            B[i] = A[i]
            worst[0] = float(np.abs(slow(t, tk, K, psi, vx, vy, B, *q)[i] - E[i]).max())
        return E
    try:
        T._expect = fast
        c = T.contacts(a)
    finally:
        T._expect = slow
    tm = a[:, 24]
    ok = np.flatnonzero(np.isfinite(tm))
    first = float(tm[ok[0]] - (a[ok[0], 0] - a[0, 0])) if len(ok) else 0.
    out = {"hits": [[round(float(a[i, 0] - a[0, 0] + first), 2), int(a[j, 6])] for j, i in c]} if worst[0] < 1e-6 else \
        {"hits": None, "why": f"飞行程序的动力学改过，页面里的快速算法和它差 {worst[0]:.3g}，不显示"}
    _hits[path] = (key, out)
    return out


def free_laps(race):
    j = read_json(DATA / "profiles" / f"{race}.free.json") or []
    return [{int(k): v for k, v in d.items()} for d in j if isinstance(d, dict)]


_plan: dict = {}
PLAN_LOCK = threading.Lock()


def tables(race):
    """飞行程序现在真正要飞的线：(计划偏移, 照着飞的段, 代价表, 有没有逐圈修正)。
    由 planworker.py 直接调用飞行程序自己的函数算（约 2 秒，最低优先级），不在这里另写一套，免得程序改了页面还是老样子。"""
    fs = [DATA / "profiles" / (race + x) for x in (".json", ".free.json", ".ilc.json")] + sorted((ROOT / "topfun").glob("*.py"))
    sig = tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in fs)
    with PLAN_LOCK:
        if race in _plan and _plan[race][0] == sig:
            return _plan[race][1]
        out = Path(tempfile.gettempdir()) / "topfun_viz_cache" / f"plan_{race}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        q = subprocess.run([sys.executable, "-B", str(HERE / "planworker.py"), str(ROOT), race, str(out)], capture_output=True, timeout=60,
                           creationflags=0x40 | 0x08000000 if os.name == "nt" else 0)
        j = read_json(out) if q.returncode == 0 else None
        if not j:
            raise RuntimeError("计划线没算出来：" + (q.stderr.decode("utf8", "replace").strip().splitlines() or ["没有输出"])[-1][:160])
        n = lambda d: {int(a): b for a, b in d.items()}
        v = n(j["shift"]), set(j["mine"]), {a: np.array(b, float) for a, b in n(j["risk"]).items()}, j["ilc"]
        _plan[race] = (sig, v)
        return v


_cor: dict = {}


def corridor(race):
    with LOCK:
        cur, free, T = race_map(race)[0], free_laps(race), tunnel()
    if not cur:
        return {"legs": {}, "laps": 0}
    shift, mine, risk, ilc = tables(race)
    key = hash(json.dumps([cur, free, _tun[0], shift], default=str))
    if race in _cor and _cor[race][0] == key:
        return _cor[race][1]
    R, legs = (np.arange(T.NR) - T.NR // 2) * T.DR, {}
    for k, C in risk.items():
        L = float(T._length(T.route(cur["rings"], cur["paths"][k], k))[-1])
        s = np.linspace(0, L, len(C))
        m = np.array(shift.get(k) or [[0., 0., 0.]], float)
        h = np.interp(s / max(L, 1e-6), m[:, 0], m[:, 2])
        clean, hit, S, nl, nh = np.zeros(C.shape, int), np.zeros(C.shape, int), [], 0, 0
        for i, lap in enumerate(free):
            a = np.array(lap.get(k) or np.zeros((0, 4)), float).reshape(-1, 4)
            if not len(a):
                continue
            a = a[np.argsort(a[:, 0], kind="stable")]
            nl, nh = nl + 1, nh + bool(a[:, 3].any())
            S += [[*q[:3], int(q[3]), i] for q in a.tolist()]
            for q in a[a[:, 3] > 0]:
                hit += (np.abs(s - q[0]) <= 1.1)[:, None] & (np.abs(R - q[1]) <= .3) & (np.abs(h - q[2]) <= .7)[:, None]
            got = np.zeros(len(s), bool)               # 这一圈在哪几格是干净过去的
            r1, h1 = np.interp(s, a[:, 0], a[:, 1]), np.interp(s, a[:, 0], a[:, 2])
            for u, v in zip(a, a[1:]):
                if not u[3] and not v[3] and v[0] - u[0] <= 4.5:
                    got |= (s >= u[0] - .3) & (s <= v[0] + .3)
            clean += (got & (np.abs(h1 - h) <= .7))[:, None] & (np.abs(R - r1[:, None]) <= .2 + 1e-9)
        b = np.stack([np.round(C / T.TOP * 250), np.minimum(clean, 255), np.minimum(hit, 255)], 2).astype(np.uint8)
        legs[k] = {"L": round(L, 2), "n": len(C), "laps": nl, "hitLaps": nh, "own": k in mine, "S": S,
                   "plan": [[round(float(x), 3) for x in q] for q in shift.get(k, [])], "tab": base64.b64encode(b.tobytes()).decode()}
    out = {"legs": legs, "laps": len(free), "ilc": ilc, "nr": T.NR, "dr": T.DR, "top": T.TOP, "wide": T.WIDE}
    _cor[race] = (key, out)
    return out


def offsets(a, k, cur):
    """这一圈每一行相对示范线的 (沿路, 偏右, 偏高)，做法同 tunnel.samples：线的两端取当时估计的环位置。"""
    T, out = tunnel(), np.full((len(a), 3), np.nan)
    end = lambda i, n: np.r_[np.median(a[i[-n:], 12:14], 0), np.median(a[i[-n:], 17])]
    for q in np.unique(k):
        i, p = np.flatnonzero(k == q), np.flatnonzero(k == q - 1)
        if q not in cur["paths"] or q not in cur["rings"] or q and (q - 1 not in cur["rings"] or len(p) < 4) or len(i) < 4:
            continue
        w = T.route(cur["rings"], cur["paths"][q], q, end(p, 6) if q else np.zeros(3), end(i, 8))
        if w is not None and np.isfinite(w).all():
            out[i] = np.column_stack(T.project(w, a[i, 7:9], a[i, 14]))
    return out


# ---------------------------------------------------------------- 飞行记录
COLS = ["T", "timer", "x", "y", "z", "psi", "vx", "vy", "vz", "k", "tx", "ty", "tz", "kf", "ks", "ky", "kc",
        "sx", "sy", "sr", "comp", "acc", "tgo", "motion", "D", "age", "cs", "cr", "ch", "loop", "zl"]
_lap: dict = {}


def load_lap(path):
    a = np.load(path)
    if a.ndim != 2 or a.shape[1] < 25 or len(a) < 2:
        raise ValueError("记录不完整")
    return a


def fit(meds, R):
    """记录里的环和现在的地图对得上吗：相邻环的相对位置差（中位数，环半径）。"""
    ks = [q for q in sorted(meds) if q in R]
    if not ks:
        return 0.
    T, L = np.array([meds[q][:2] for q in ks]), np.array([R[q][:2] for q in ks])
    if len(ks) < 2:
        return float(np.hypot(*(T[0] - L[0])))
    return float(np.median(np.hypot(*(np.diff(T, axis=0) - np.diff(L, axis=0)).T)))


def medians(a, k):
    """每个目标环在这一圈里的位置（中位数）。"""
    out = {}
    for q in np.unique(k):
        v = a[k == q][:, [12, 13, 17]]
        v = v[np.isfinite(v[:, 0]) & np.isfinite(v[:, 1])]
        if len(v):
            out[int(q)] = [float(x) for x in np.median(v, 0)]
    return out


SLOW = 40                                              # 每轮处理超过这么多毫秒就算慢


def lap_facts(path, sig, meds=False):
    """一圈里和地图无关的量，每个文件只读一次：[行数, 计时, 终环, 各段用时, 处理快慢, 各环位置]。"""
    c = _lap.get(path)
    if c and c[0] == sig and (c[1] is None or not meds or c[1]["meds"] is not None):
        return c[1]
    try:
        a = load_lap(path)
    except (OSError, EOFError):
        return None                                    # 还没写完，下次再读
    except ValueError:                                 # 只有一两行的废圈；真没写完的话，写完后大小会变，会再读
        _lap[path] = (sig, None)
        return None
    k = a[:, 6].astype(int)
    dts = np.diff(a[:, 0], append=a[-1, 0])
    legs = np.bincount(np.clip(k, 0, None), np.clip(dts, 0, None), max(int(k.max()) + 1, 1))
    tm = a[:, 24]
    first = float(tm[np.isfinite(tm)][0]) if np.isfinite(tm).any() else 0.
    legs[k[0]] += first if first < 5 else 0.
    loop, lag = np.diff(a[:, 1]) * 1000, (a[:, 1] - a[:, 0]) * 1000
    loop, lag = loop[np.isfinite(loop)], lag[np.isfinite(lag)]
    pc = lambda v: [round(float(q), 1) for q in np.percentile(v, (50, 95))] if len(v) >= 50 else [None, None]
    out = {"rows": len(a), "timer": round(float(np.nanmax(tm)), 2) if np.isfinite(tm).any() else None,
           "end": int(k[-1]), "max": int(k.max()), "legs": [round(float(x), 2) for x in legs], "dur": round(float(a[-1, 0] - a[0, 0]), 1),
           "ms": [*pc(loop), round(float((loop > SLOW).mean()) * 100) if len(loop) >= 50 else None, *pc(lag)],
           "meds": medians(a, k) if meds else None}
    _lap[path] = (sig, out)
    return out


def warm():
    """后台把所有圈的摘要慢慢读一遍，读一份歇一会儿。有总览页面在看才干活。"""
    while True:
        time.sleep(.5)
        if time.time() - _seen[0] > 30:
            continue
        for v in scan_logs().values():
            for _, p, sig in v:
                if p not in _lap or _lap[p][0] != sig:
                    with LOCK:
                        lap_facts(p, sig)
                    time.sleep(.02)


_res: dict = {}


def direct():
    """飞行程序自己记下的每圈结果 data/results.jsonl：{"宾馆_1_003": {...}}，不用猜。"""
    p = DATA / "results.jsonl"
    try:
        sig = p.stat().st_mtime_ns
        if _res.get("sig") != sig:
            o = {}
            for s in p.read_text("utf8").splitlines():
                try:
                    q = json.loads(s)
                    o[q["lap"]] = {"try": q["try"], "res": q["res"], "rings": q["rings"], "time": q["time"] if q["done"] else None,
                                   "file": "results.jsonl", "at": q.get("at")}
                except (ValueError, KeyError):
                    pass
            _res.update(sig=sig, o=o)
        return _res["o"]
    except OSError:
        return {}


def match_official(off, end, mtime, lap=None):
    """这一圈的结果：先看飞行程序直接记的；老圈没有，就按写入时刻和过环数从文本日志里对，对不上就算没有。"""
    o = direct().get(lap)
    if o and abs((o["at"] or mtime) - mtime) < 60:
        return o
    best = None
    for q, name in off:
        d = abs(q[1] - mtime)
        if d < 8 and abs(q[4] - end) <= 1 and (best is None or d < best[0]):
            best = (d, {"try": q[2], "res": q[3], "rings": q[4], "time": q[5], "file": name})
    return best[1] if best else None


def race_info(race):
    s, cn, i, name, par = RACES[race]
    cur, learned, raw, orig = race_map(race)
    off, laps, seen = official(race), [], []
    demo = {k: v[0] for k, v in cur["paths"].items()} if cur else {}
    for n, path, sig in scan_logs().get(race, []):
        q = lap_facts(path, sig, True)
        if not q:
            continue
        seen.append((n, q["meds"]))
        q = {**{i: v for i, v in q.items() if i != "meds"}, "fit": round(fit(q["meds"], cur["rings"]), 1) if cur else None}
        mt = sig[0] / 1e9
        o = match_official(off, q["end"], mt, f"{race}_{n:03d}")
        done = q["end"] if not (o and o["time"]) else q["end"] + 1          # 最后一段没飞完就不算损失
        loss = [round(v - demo[j], 2) if j in demo and j < done and v > 0 else None for j, v in enumerate(q["legs"])]
        laps.append({"n": n, "at": round(mt, 1), **q, "loss": loss, "off": o})
    return {"id": race, "site": s, "cn": cn, "idx": i + 1, "name": name, "par": par, "learned": learned,
            "map": cur, "orig": orig, "hits": raw.get("hits", []) if learned else [], "tunes": raw.get("tunes", {}),
            "bent": raw.get("bent", []) or [], "attempts": raw.get("attempts"), "best": raw.get("best"),
            "corr": corrections(cur, orig, raw, learned), "prog": (read_json(DATA / "progress.json") or {}).get(race), "laps": laps,
            "obst": obstacles(race), "breaks": breaks(laps, seen)}


def breaks(laps, seen):
    """明显的断点：[圈号, 类别, 说明]。
    prog：两圈的结果写在不同的真机日志里，中间程序重启过（换程序就是重启）。没有文字记录的圈判断不了，不标。
    map：和之前各圈最后一次用的地图比，环到环的位移（向量）中位数一下子变了 1 R 以上。平时学习每圈只动 0.1～0.3 R。"""
    out, file, known, calm = [], None, {}, False
    for l, (n, m) in zip(laps, seen):
        f = l["off"] and l["off"]["file"]
        new = bool(f and file and f != file)
        if new:
            out.append([n, "prog", f"程序重启：{file} → {f}"])
        file = f or file
        v = {k: (m[k][0] - m[k - 1][0], m[k][1] - m[k - 1][1]) for k in m if k - 1 in m}
        d = [math.hypot(v[k][0] - known[k][0], v[k][1] - known[k][1]) for k in v if k in known]
        med = float(np.median(d)) if d else None
        if med is not None and med > 1 and calm and len(d) >= (3 if new else 6):
            out.append([n, "map", f"地图大改：{len(d)} 段比下来，环到环的位移中位数变了 {med:.1f} R"])
            known, calm = {}, False
        elif med is not None and len(d) >= 5:
            calm = med < .6
        known.update(v)
    return out


def obstacles(race):
    """量出来的障碍物（可选）：data/obstacles/SITE_N.json，没有这个文件就什么都不画。坐标同环。"""
    j = read_json(OBST / f"{race}.json")
    if not isinstance(j, dict) or j.get("unit", "R") != "R" or j.get("frame", "map") != "map":
        return None
    ok = lambda b: isinstance(b, dict) and all(isinstance(b.get(q), (int, float)) for q in ("x", "y", "z0", "z1", "rx", "ry"))
    B = [[round(float(b[q]), 2) for q in ("x", "y", "z0", "z1", "rx", "ry")] + [b.get("n")] for b in j.get("boxes", []) if ok(b)]
    return {"boxes": B, "laps": j.get("laps") or [], "made": j.get("made"), "by": j.get("by")}


def lap_binary(race, n):
    hit = [q for q in scan_logs().get(race, []) if q[0] == n]
    if not hit:
        return None
    a, cur = load_lap(hit[0][1]), race_map(race)[0]
    k, R = a[:, 6].astype(int), cur["rings"] if cur else {}
    old = fit(medians(a, k), R) > 3 if R else True
    P, T = a[:, [7, 8, 14]].copy(), a[:, [12, 13, 17]].copy()
    if not old:
        for q in np.unique(k):
            if q in R:                                 # 以当时的目标环为准，挪到学过的地图上
                m = k == q
                P[m] += np.array(R[q]) - T[m]
                T[m] = R[q]
    tm = a[:, 24]
    ok = np.flatnonzero(np.isfinite(tm))
    first = float(tm[ok[0]] - (a[ok[0], 0] - a[0, 0])) if len(ok) else 0.
    t = a[:, 0] - a[0, 0] + first
    demo = {q: v[0] for q, v in cur["paths"].items()} if cur else {}
    D, acc = np.full(len(a), np.nan), {}
    if demo and not old:
        prev, base = -1, 0.
        dts = np.diff(a[:, 0], prepend=a[0, 0] - max(first, 0) if first < 5 else a[0, 0])
        for j in range(len(a)):
            q = int(k[j])
            acc[q] = acc.get(q, 0.) + dts[j]
            if q != prev:
                base, prev = sum(acc.get(i, 0.) - demo[i] for i in demo if i < q and i in acc), q
            D[j] = base + max(0., acc[q] - demo.get(q, np.inf))
    mot = a[:, 25] if a.shape[1] > 25 else np.full(len(a), np.nan)
    out = np.column_stack([t, tm, P, a[:, 9], a[:, 10], a[:, 11], a[:, 15], k, T, a[:, 2:6], a[:, 18:21], a[:, 21], a[:, 22],
                           a[:, 23], mot, D, (a[:, 1] - a[:, 0]) * 1000,
                           offsets(a, k, cur) if cur and not old else np.full((len(a), 3), np.nan),
                           np.diff(a[:, 1], prepend=np.nan) * 1000,
                           a[:, 26] - a[:, 14] + P[:, 2] if a.shape[1] > 26 else np.full(len(a), np.nan)]).astype("<f4")
    return out, old


def index():
    prog, logs = read_json(DATA / "progress.json") or {}, scan_logs()
    races, newest, txt, txt_by = [], None, text_logs(), {}
    for f in txt:
        for x in f[4]:
            txt_by.setdefault(x[0], []).append(x)
    for rid, (s, cn, i, name, par) in RACES.items():
        L, busy, last = logs.get(rid, []), 0., None
        for n, p, sig in L:
            e = npy_ends(p, sig)
            busy += e[2] - e[1] if e else 0
            if newest is None or sig[0] > newest[2]:
                newest = (rid, n, sig[0])
        if L:
            last = L[-1][2][0] / 1e9
        m = read_json(DATA / "profiles" / f"{rid}.json") or read_json(MAPS / f"{rid}.json") or {}
        done = [q for q in (m.get("best"), *(x[5] for x in txt_by.get(rid, []))) if q]      # 学习数据清空过的，成绩还在文字日志里
        races.append({"id": rid, "site": s, "cn": cn, "idx": i + 1, "name": name, "par": par, "laps": len(L), "busy": round(busy),
                      "last": last, "rings": len(m.get("rings", {})), "prog": prog.get(rid), "flownBest": min(done, default=None),
                      "done": passed(prog.get(rid), i)})
    prof = 0
    try:
        prof = max((q.stat().st_mtime_ns for d in (DATA / "profiles", OBST) for q in d.glob("*.json")), default=0)
    except OSError:
        pass
    last = newest and next((lap_facts(p, sig) for n, p, sig in logs[newest[0]] if n == newest[1]), None)
    return {"races": races, "newest": newest and {"race": newest[0], "lap": newest[1], "at": newest[2] / 1e9, "ms": last and last["ms"]},
            "rev": f"{newest and newest[2]}-{prof}-{txt[-1][2] if txt else 0}", "logs": bool(LOGS and LOGS.is_dir()), "now": time.time()}


def passed(p, i):
    """算不算过：达标，或者第 3 场飞完（用户定的规则，和 run.py 默认一致）。"""
    return bool(p) and (p.get("par") is not False or i == 2)


# ---------------------------------------------------------------- 失败归类
WHY_VER, WHY_LAPS = 1, 12                              # 改了 whyworker 的算法就加版本号；看最近几圈
WHY_DIR = Path(tempfile.gettempdir()) / "topfun_viz_cache" / "why"
_why: dict = {"seen": 0., "want": [], "bad": {}}       # 最近一次有人要的时刻、排队的圈、算失败的圈


def why_file(race, n):
    return WHY_DIR / f"{race}_{n:03d}.json"


def why_cached(race, n, sig):
    j = read_json(why_file(race, n))
    return j if j and j.get("ver") == WHY_VER and j.get("sig") == list(sig) else None


def why_snap(race, path, sig):
    """飞这一圈之前最后保存的那份档案快照（按文件修改时间）；没有返回 None。"""
    e = npy_ends(path, sig)
    if not e:
        return None
    start, best = sig[0] / 1e9 - (e[2] - e[1]), None
    for f in (DATA / "keep" / race).glob("*.json"):
        try:
            t = f.stat().st_mtime
        except OSError:
            continue
        if t < start and (best is None or t > best[0]):
            best = (t, str(f))
    return best and best[1]


def why_data(race, sel):
    logs = scan_logs().get(race, [])
    pick = logs[-WHY_LAPS:]
    pick = [q for q in logs[:-WHY_LAPS] if q[0] == sel] + pick
    laps, want, err = [], [], None
    for n, path, sig in pick:
        j = why_cached(race, n, sig)
        if j:
            laps.append({"n": n, "snap": j.get("snap"), "segs": j.get("segs"), "nhit": j.get("nhit"), "skip": j.get("skip")})
            continue
        bad = _why["bad"].get(path)
        if bad and time.time() - bad[0] < 60:
            err = bad[1]
        else:
            want.append((race, n, path, sig))
    want.sort(key=lambda q: (q[1] != sel, -q[1]))       # 正在看的那圈先算，然后从新到旧
    _why["seen"], _why["want"] = time.time(), want
    return {"laps": laps, "wait": len(want), "err": err, "window": [q[0] for q in logs[-WHY_LAPS:]]}


def why_start():
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "NUMBA_NUM_THREADS": "1"}
    flags = 0x40 | 0x08000000 if os.name == "nt" else 0           # 最低优先级、不开窗口
    return subprocess.Popen([sys.executable, "-B", str(HERE / "whyworker.py"), str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=env, creationflags=flags, encoding="utf-8", errors="replace")


def why_loop():
    """一次只派一圈。8 秒没有页面来要就不派新的，两分钟没活干就让计算进程退出。"""
    child, used, code = None, 0., None
    while True:
        time.sleep(.3)
        try:
            job = None
            if time.time() - _why["seen"] < 8:
                job = next((q for q in list(_why["want"]) if not why_cached(q[0], q[1], q[3])
                            and time.time() - _why["bad"].get(q[2], (0,))[0] >= 60), None)
            now = tuple(f.stat().st_mtime_ns for f in sorted((ROOT / "topfun").glob("*.py")))
            if child and (child.poll() is not None or code != now or not job and time.time() - used > 120):
                child.stdin.close()                    # 读到结束它自己退出
                child = None
            if not job:
                continue
            race, n, path, sig = job
            if child is None:
                child, code = why_start(), now
            WHY_DIR.mkdir(parents=True, exist_ok=True)
            child.stdin.write(json.dumps({"log": path, "race": race, "snap": why_snap(race, path, sig), "sig": list(sig),
                                          "ver": WHY_VER, "out": str(why_file(race, n))}) + "\n")
            child.stdin.flush()
            while True:
                s = child.stdout.readline()
                if not s or s.startswith("@"):         # 别的输出（库的警告）跳过
                    break
            used = time.time()
            if s.startswith("@ok"):
                _why["bad"].pop(path, None)
            else:
                _why["bad"][path] = (time.time(), s[5:].strip() or "计算进程退出了")
        except Exception as e:
            _why["bad"][job[2] if job else ""] = (time.time(), f"{type(e).__name__}: {e}")
            time.sleep(2)


# ---------------------------------------------------------------- 模拟圈
_sim: dict = {}


def sim_data(race):
    p = SIM / f"{race}.jsonl"
    try:
        st = p.stat()
    except OSError:
        return {"rows": None}
    sig = (str(p), st.st_mtime_ns, st.st_size)
    if race in _sim and _sim[race][0] == sig:
        return _sim[race][1]
    num = lambda v: v if isinstance(v, (int, float)) and math.isfinite(v) else None
    rows = []
    for s in p.read_text("utf8", "replace").splitlines()[-5000:]:
        try:
            j = json.loads(s)
            rows.append([str(j.get("tag", "")), num(j.get("T")), bool(j.get("done")), num(j.get("hits")), num(j.get("k")), j.get("sd")])
        except (ValueError, AttributeError):
            pass                                       # 正在写的半行
    out = {"rows": rows, "at": st.st_mtime}
    _sim[race] = (sig, out)
    return out


# ---------------------------------------------------------------- 总览
_seen, _over = [0.], [None, None]


def poisson(n):
    """n 次事件，均值的 80% 区间（卡方分位数用 Wilson–Hilferty 近似）。"""
    q = lambda v, z: v * (1 - 2 / 9 / v + z * math.sqrt(2 / 9 / v)) ** 3 / 2
    return q(2 * n, -1.2816), q(2 * n + 2, 1.2816)


def overview():
    """14×3 的概况、时间轴、按最近速度推算还要多久。时间轴每项：[场次序号, 圈号, 起, 止, 最远环, 总环数, 用时, 结果, 处理中位, 处理95%, 滞后中位]"""
    _seen[0] = now = time.time()
    ix, logs, txt = index(), scan_logs(), text_logs()
    count = lambda: (ix["rev"], sum(1 for v in logs.values() for q in v if q[1] in _lap), sum(len(v) for v in logs.values()))
    if _over[0] != count():
        line, cells, tot, ready = [], {}, 0, 0
        new = [(p, sig) for v in logs.values() for _, p, sig in v if p not in _lap or _lap[p][0] != sig]
        for p, sig in new if len(new) < 6 else ():     # 平时只多出一两圈，当场读掉；第一次打开有几百圈，交给 warm()
            lap_facts(p, sig)
        for j, r in enumerate(ix["races"]):
            off, N, cell = [(q, f[0]) for f in txt for q in f[4] if q[0] == r["id"]], max(r["rings"] - 1, 1), []
            for n, p, sig in logs.get(r["id"], []):
                tot += 1
                c = _lap.get(p)
                if not c or c[0] != sig:
                    continue
                ready += 1
                if not c[1]:
                    continue
                q, t1 = c[1], sig[0] / 1e9
                o = match_official(off, q["end"], t1, f"{r['id']}_{n:03d}")
                cell.append([q["max"], o and o["time"]])
                line.append([j, n, round(t1 - q["dur"], 1), round(t1, 1), q["max"], N, o and o["time"], o and o["res"], *q["ms"][:2], q["ms"][3]])
            cells[r["id"]] = cell
        line.sort(key=lambda q: q[3])
        _over[:] = [count(), {"line": line, "cells": cells, "tot": tot, "ready": ready}]
    d, prog = _over[1], []
    for r in ix["races"]:
        try:
            prog.append([time.mktime(time.strptime(r["prog"]["when"], "%Y-%m-%d %H:%M")), r["id"], r["done"]])
        except (TypeError, KeyError, ValueError):
            pass
    left, begin, pace = sum(not r["done"] for r in ix["races"]), min((q[2] for q in d["line"]), default=now), []
    for h in (3, 6, 12, None):
        if h and now - begin < h * 3600 or not h and d["ready"] < d["tot"]:
            continue
        t0 = now - h * 3600 if h else begin
        n, span = sum(q[2] and q[0] >= t0 for q in prog), (now - t0) / 3600
        fly = sum(max(0, min(q[3], now) - max(q[2], t0)) for q in d["line"] if q[3] > t0) / 3600
        row = {"h": h, "span": round(span, 2), "n": n, "fly": round(fly, 2), "laps": sum(q[3] > t0 for q in d["line"]), "eta": None}
        if n >= 3 and left and d["ready"] == d["tot"]:
            a, b = poisson(n)
            row["eta"] = [round(left * span / q, 1) for q in (b, n, a)]
        pace.append(row)
    runs = [[round(f[1], 1), f[0]] for f in txt if f[1] > now - 26 * 3600]
    return {"now": now, "races": ix["races"], "line": [q for q in d["line"] if q[3] > now - 25 * 3600], "cells": d["cells"], "tot": d["tot"], "ready": d["ready"],
            "passed": sorted(prog), "left": left, "pace": pace, "runs": runs, "slow": SLOW}


# ---------------------------------------------------------------- 实时
_cpu = [0., None, None]


def cpu():
    """整机处理器占用（两次询问之间的平均，至少隔 1 秒）。飞行程序被抢了处理器，每轮就会变慢。"""
    if os.name != "nt" or time.time() - _cpu[0] < 1:
        return _cpu[2]
    import ctypes
    v = [ctypes.c_ulonglong() for _ in range(3)]
    if not ctypes.windll.kernel32.GetSystemTimes(*[ctypes.byref(q) for q in v]):
        return None
    idle, ker, usr = (q.value for q in v)                   # 内核时间里含空闲
    old, _cpu[0], _cpu[1] = _cpu[1], time.time(), (idle, ker + usr)
    if old and ker + usr > old[1]:
        _cpu[2] = round(100 * (1 - (idle - old[0]) / (ker + usr - old[1])))
    return _cpu[2]


def live():
    p = LIVE
    try:
        age = time.time() - p.stat().st_mtime
    except OSError:
        return {"ok": False, "age": None, "cpu": cpu(), "why": f"没有 {p.name}"}
    if age > 2:
        return {"ok": False, "age": round(age, 1), "cpu": cpu(), "why": f"live.json 已 {age:.0f} 秒没更新"}
    for _ in range(3):
        try:
            return {"ok": True, "age": round(age, 3), "cpu": cpu(), "d": json.loads(p.read_text("utf8"))}
        except (OSError, ValueError):
            time.sleep(.01)
    return {"ok": False, "age": round(age, 1), "cpu": cpu(), "why": "live.json 读到半截"}


class Camera:
    """实机画面：有人要才抓，4 秒没人要就停。窗口最小化时不碰它（topfun 的 find_window 会把窗口放回来）。"""

    def __init__(self):
        self.lock, self.jpg, self.t, self.asked, self.err, self.th = threading.Lock(), None, 0., 0., None, None

    def get(self):
        with self.lock:
            self.asked = time.time()
            if self.th is None or not self.th.is_alive():
                self.err, self.jpg = None, None
                self.th = threading.Thread(target=self._run, daemon=True)
                self.th.start()
        for _ in range(40):
            if self.err or self.jpg and time.time() - self.t < 1.5:
                break
            time.sleep(.05)
        return self.jpg if not self.err else None

    @staticmethod
    def _state():
        """只看不动：chiaki 窗口在不在、是不是最小化了。"""
        import ctypes as C
        from topfun.capture import WT, _exe, u32
        seen = []

        @C.WINFUNCTYPE(WT.BOOL, C.c_void_p, C.c_void_p)
        def f(h, _):
            if u32.IsWindowVisible(h):
                pid = WT.DWORD()
                u32.GetWindowThreadProcessId(h, C.byref(pid))
                if _exe(pid.value) == "chiaki.exe":
                    seen.append(bool(u32.IsIconic(h)))
            return True
        u32.EnumWindows(f, 0)
        return "没找到 chiaki 窗口" if not seen else "chiaki 窗口最小化了" if any(seen) else None

    def _run(self):
        c = None
        try:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            why = self._state()
            if why:
                raise RuntimeError(why)
            import cv2
            from topfun.capture import keep_awake
            from topfun.wgc import StreamCapture
            c = StreamCapture()
            keep_awake(False)                          # 防休眠归飞行程序管
            seq, t0 = -1, time.time()
            while time.time() - self.asked < 4:
                with c.cond:                           # 直接取最新一帧，不走 grab（它会去碰窗口）
                    fr, err, s = c.frame, c.err, c.seq
                if err:
                    raise RuntimeError(str(err))
                if fr is not None and s != seq:
                    seq = s
                    ok, b = cv2.imencode(".jpg", cv2.resize(fr[0], (640, 360), interpolation=cv2.INTER_AREA), [1, 70])
                    if ok:
                        self.jpg, self.t = b.tobytes(), time.time()
                elif fr is None and time.time() - t0 > 4:
                    raise RuntimeError("收不到画面")
                time.sleep(.07)
        except Exception as e:
            self.err = str(e) or type(e).__name__
        finally:
            if c is not None:
                c.close()


CAM = Camera()


# ---------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, body, typ="application/json; charset=utf-8", code=200, **hd):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=float).encode()
        self.send_response(code)
        for k, v in {"Content-Type": typ, "Content-Length": len(body), "Cache-Control": "no-store", **{k.replace("_", "-"): v for k, v in hd.items()}}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            self.route()
        except (ConnectionError, TimeoutError):
            pass
        except Exception as e:
            try:
                self.send({"error": f"{type(e).__name__}: {e}"}, code=500)
            except OSError:
                pass

    def route(self):
        if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return self.send({"error": "只给本机用"}, code=403)
        u = urlparse(self.path)
        q, p = {k: v[0] for k, v in parse_qs(u.query).items()}, u.path
        if p == "/api/live":
            return self.send(live())
        if p == "/api/cam.jpg":
            b = CAM.get()
            return self.send(b, "image/jpeg") if b else self.send({"error": CAM.err or "还没有画面"}, code=503)
        if p == "/api/corridor" and q.get("id") in RACES:      # 要等计算进程，不占着大锁
            return self.send(corridor(q["id"]))
        if p.startswith("/api/"):
            with LOCK:
                if p == "/api/index":
                    return self.send(index())
                if p == "/api/overview":
                    return self.send(overview())
                if p == "/api/events":
                    return self.send(events())
                if q.get("id") in RACES:
                    if p == "/api/race":
                        return self.send(race_info(q["id"]))
                    if p == "/api/why":
                        return self.send(why_data(q["id"], int(q.get("n", -1))))
                    if p == "/api/sim":
                        return self.send(sim_data(q["id"]))
                    if p == "/api/contacts":
                        hit = [v for v in scan_logs().get(q["id"], []) if v[0] == int(q.get("n", -1))]
                        if hit:
                            return self.send(hits_of(hit[0][1], hit[0][2]))
                    if p == "/api/lap":
                        r = lap_binary(q["id"], int(q.get("n", -1)))
                        if r:
                            return self.send(r[0].tobytes(), "application/octet-stream", X_Cols=",".join(COLS), X_Old=int(r[1]))
            return self.send({"error": "没有这份数据"}, code=404)
        f = (STATIC / (p.lstrip("/") or "index.html")).resolve()
        if f.parent == STATIC and f.is_file() and f.suffix in TYPES:
            return self.send(f.read_bytes(), TYPES[f.suffix])
        self.send(b"", "image/x-icon", 204 if p == "/favicon.ico" else 404)


def main():
    global LOGS, LIVE, OBST, ROOT, DATA, MAPS, SIM
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from topfun.lang import say, setup, tr
    want = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    want.add_argument("--lang", nargs="?")
    setup(want.parse_known_args()[0].lang)
    ap = argparse.ArgumentParser(description=tr("顶趣无人机遥测台"))
    ap.add_argument("--port", type=int, default=8777)
    ap.add_argument("--logs", default=str(LOGS), help=tr("真机文本日志所在文件夹；没有也能用"))
    ap.add_argument("--root", default=str(ROOT), help=tr("项目目录，默认是 viz 的上一级"))
    ap.add_argument("--live", help=tr("实时状态文件，默认 data/live.json"))
    ap.add_argument("--obstacles", help=tr("量出来的障碍物所在文件夹，默认 data/obstacles，可以没有"))
    ap.add_argument("--sim", help=tr("模拟圈结果所在文件夹，默认 data/sim，可以没有"))
    ap.add_argument("--open", action="store_true", help=tr("启动后打开浏览器"))
    ap.add_argument("--lang", choices=("zh", "en"), help=tr("命令行提示的语言：zh 中文，en 英文（网页的语言在网页右上角切换）"))
    o = ap.parse_args()
    ROOT = Path(o.root).resolve()
    DATA, MAPS = ROOT / "data", ROOT / "topfun" / "maps"
    LOGS, LIVE, OBST = Path(o.logs) if o.logs else None, Path(o.live or DATA / "live.json"), Path(o.obstacles or DATA / "obstacles")
    SIM = Path(o.sim or DATA / "sim")
    if os.name == "nt":                                # 比飞行程序低一档优先级
        import ctypes
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)
    ThreadingHTTPServer.allow_reuse_address = False
    try:
        s = ThreadingHTTPServer(("127.0.0.1", o.port), H)
    except OSError as e:
        sys.exit(f"端口 {o.port} 用不了：{e}\n换一个：python viz/server.py --port 8778")
    s.daemon_threads = True
    threading.Thread(target=warm, daemon=True).start()
    threading.Thread(target=why_loop, daemon=True).start()
    url = f"http://127.0.0.1:{o.port}/"
    say(f"遥测台 {url}   进程 {os.getpid()}   Ctrl+C 退出", flush=True)
    if not (LOGS and LOGS.is_dir()):
        say("没找到文本日志文件夹，圈次只显示飞行记录里有的内容；用 --logs 指定", flush=True)
    if o.open:
        import webbrowser
        webbrowser.open(url)
    try:
        s.serve_forever(poll_interval=1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

"""跑全部测试，每个文件单独一个进程：放在一起跑会互相改到公共的设置。 python run_tests.py

Runs every test, one process per file: in a single process they change each other's settings.
"""
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def one(job):
    name, args = job
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1", NUMBA_NUM_THREADS="1")
    t = time.time()
    r = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(f"{'ok  ' if r.returncode == 0 else 'FAIL'} {name}  {time.time() - t:.0f}s", flush=True)
    return name, r.returncode, r.stdout.decode("utf8", "replace")


def main():
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("TOPFUN_LANG", "zh")
    menu = [t.id() for g in unittest.defaultTestLoader.loadTestsFromName("test_menu") for t in g]      # 这份最慢，拆成一项一项
    jobs = [(m, ["-m", "unittest", m]) for m in menu] + [(f.name, [str(f)]) for f in sorted((ROOT / "tests").glob("test_*.py"))]
    with ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) // 2))) as p:
        out = list(p.map(one, jobs))
    bad = [(n, s) for n, c, s in out if c]
    for n, s in bad:
        print(f"\n==== {n}\n{s[-3000:]}")
    print(f"\n{len(out) - len(bad)} / {len(out)} ok")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())

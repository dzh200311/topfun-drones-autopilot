"""每段记住试过哪几条线、各自实际多花几秒，用成绩最好的那条。

通道地图每圈重算，两边差不多好时蹭一下就整条跳到另一边，永远收敛不了。"""
from __future__ import annotations

import numpy as np

G = np.linspace(0, 1, 13)
NEAR, LEVEL = .5, .4               # 处处差不到这么多（左右、高低），算同一条线
NEW, SOME = 1.5, 1.2               # 没试过的线按多花这么久算；成绩少的线往这个数靠
LAST, KEEP, WORST = 4, 6, 6.       # 只看最近几次；最多记几条；一次最多算这么久（卡死了和线没关系）


def shape(line):
    q = np.array(line, float)
    return np.c_[np.interp(G, q[:, 0], q[:, 1]), np.interp(G, q[:, 0], q[:, 2])]


def same(a, b):
    d = np.abs(shape(a) - shape(b))[2:-2]         # 两头被环限死，不用比
    return d[:, 0].max() < NEAR and d[:, 1].max() < LEVEL


def score(e):
    v = e[-LAST:]
    if len(v) == 1 and v[0] > NEW:                # 只试过一次：可能是上一段带过来的，再给一次机会
        return NEW - .1
    return (sum(v) + SOME) / (len(v) + 1)


def choose(A, i, line):
    """A: 试过的 [[线, [多花的秒]]]；i: 上圈用的第几条（没有就 None）；line: 这次算出来的线。就地更新 A，返回用第几条。"""
    j = [n for n, (q, _) in enumerate(A) if same(q, line)]
    if j:
        m = i if i in j else min(j, key=lambda n: score(A[n][1]))
        A[m][0] = line                            # 还是那条，只是细调
    elif not A or min(score(e) for _, e in A) > NEW:
        A.append([line, []])
        if len(A) > KEEP:
            A.pop(max(range(len(A) - 1), key=lambda n: score(A[n][1])))
        return len(A) - 1
    s = [score(e) if e else NEW - .1 for _, e in A]
    b = int(np.argmin(s))
    return i if i is not None and i < len(A) and s[i] < s[b] + .3 else b

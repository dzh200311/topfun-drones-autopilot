"""存档案：先写到旁边的临时文件，确定落到硬盘上了再替换原来的。断电、蓝屏时要么是旧的、要么是新的，不会变成一片零。"""
import os
import time
from pathlib import Path


def store(path, text):
    p = Path(path)
    t = p.with_name(p.name + ".new")
    with open(t, "w", encoding="utf8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    for k in range(40):                           # 别的程序正读着它时 Windows 不让换（拒绝访问），等一下就好
        try:
            return os.replace(t, p)
        except PermissionError:
            if k == 39:
                raise
            time.sleep(.05)

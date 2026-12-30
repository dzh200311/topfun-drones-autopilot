"""顶趣无人机自动驾驶：python run.py [地点] [--all] [--go] [--race 1..3] [--tries 15] [--redo] [--par] [--countdown] [--list] [--look] [--lang zh|en]"""
from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from topfun.courses import BY_ID, SITES, find_site
from topfun.lang import say, setup, tr
from topfun.menu import NAMES, MenuStop, SiteRunner
from topfun.race import Renew, Stop

DATA = Path(__file__).with_name("data")
F8 = 0x77
RENEW: list = []


# ---- 进度 ----
class Progress:
    """通过的场次存在 data/progress.json：{"buckskin_1": {"best": 83.2, "when": "..."}}"""

    strict = False            # True：第 3 场也要达标才算过（--par）

    def __init__(self, data):
        self.dir, self.file = Path(data), Path(data) / "progress.json"
        self.d = json.loads(self.file.read_text("utf8")) if self.file.exists() else {}

    def profile(self, site, i):
        try:
            return json.loads((self.dir / "profiles" / f"{site}_{i + 1}.json").read_text("utf8"))
        except (OSError, ValueError):
            return {}

    def passed(self, site, i):
        d = self.d.get(f"{site}_{i + 1}")
        return d is not None and (d.get("par", True) or not self.strict)

    def add(self, site, i):
        best = self.profile(site, i).get("best")
        self.d[f"{site}_{i + 1}"] = {"best": best, "par": best is not None and best < BY_ID[site][2][i][1], "when": time.strftime("%Y-%m-%d %H:%M")}
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), "utf8")
        tmp.replace(self.file)

    def count(self):
        n = sum(d.get("par", True) for d in self.d.values())
        return f"达标 {n} 场，只飞完 {len(self.d) - n} 场，共 {sum(len(s[2]) for s in SITES)} 场"

    def show(self):
        for sid, cn, races in SITES:
            say(f"{cn}（{sid}）")
            for i, (name, par) in enumerate(races):
                p = self.profile(sid, i)
                best = f"最好 {p['best']:.3f}s" if p.get("best") else ""
                d = self.d.get(f"{sid}_{i + 1}", {})
                state = "飞完，未达标" if d.get("par") is False else "已达标" if d else f"飞过 {p['attempts']} 次" if p.get("attempts") else "未飞"
                say(f"  {'√' if self.passed(sid, i) else ' '} {i + 1}. {name:<26} 标准 {par // 60}:{par % 60:02d}  {tr(state)} {tr(best)}")
        say(self.count())


# ---- 停止与松键 ----
class Hotkey:
    """后台每 20 毫秒看一次 F8，按过一下就记住，画面卡顿时也不会漏。出现 stop 这个文件也算按了。"""

    def __init__(self, down=None, stop=None):
        if stop is not None:
            Path(stop).unlink(missing_ok=True)    # 上次留下的不算
        if down is None:
            from topfun.capture import key_down as down
        self.hit, self.end = threading.Event(), threading.Event()

        def loop():
            while not self.end.wait(.02) and not self.hit.is_set():
                if down(F8) or stop is not None and Path(stop).exists():
                    self.hit.set()
        threading.Thread(target=loop, daemon=True).start()


def release(pad):
    """松开所有键。Ctrl+C 可能正好打断按键记录，所以不管记录，全部键都发一次松开。"""
    if hasattr(pad, "KEYS"):
        pad.down.update(pad.KEYS)
    pad.neutral()


def devices():
    from topfun.pad import KeyPad, StickPad
    from topfun.wgc import StreamCapture
    src = StreamCapture()
    try:
        return src, StickPad()                    # 42 场都是用它飞出来的
    except Exception as e:                        # 没装 vgamepad 或 ViGEmBus 驱动
        say(f"虚拟手柄用不了（{e}），改用键盘。键盘没有在真机上验收过，成绩可能差一些")
        return src, KeyPad()


# ---- 走遍各地点 ----
# 越靠前的，第 1 场的标准时间越宽裕（按实机标定的飞行模型对每条路线算出来的）
ORDER = ("watson", "hamlet", "buckskin", "ambrosia", "balsero", "downtown", "dalton", "millport", "vicebeach", "capri", "waning",
         "draper", "gellhorn", "moreau")


def tour(r, prog, here, tries, redo=False, rounds=3, say=say):
    """从 here 开始一个地点一个地点飞；某一场试够次数还不过就先去下一个地点，下一轮再来。返回是否全部通过。"""
    from topfun.travel import Traveler
    left = lambda s: [i for i in range(len(BY_ID[s][2])) if redo or not prog.passed(s, i)]
    order, done = [here, *(s for s in ORDER if s != here)], set()

    def on_pass(site):
        def f(i):
            prog.add(site, i)
            done.add((site, i))
            say(f"第 {i + 1} 场过了，已记录。{prog.count()}")
        return f
    for n in range(rounds):
        for site in order:
            todo = [i for i in left(site) if (site, i) not in done]
            if not todo:
                continue
            if site != here:
                t = Traveler(r, say)
                try:
                    t.go(site)
                except MenuStop as e:             # 这次没去成：不再为它花钱，直接去下一个地点
                    say(f"没去成【{BY_ID[site][1]}】：{e}")
                    here, r.last = None, None
                    continue
                finally:
                    t.close()
                here, r.last = site, None
            if not r.play(site, todo, tries, on_pass=on_pass(site)):
                say(f"【{BY_ID[site][1]}】先放一放，去下一个地点")
        if not any((s, i) not in done for s in order for i in left(s)):
            return True
        say(f"第 {n + 1} 轮飞完")
    return False


# ---- 主流程 ----
def ask_site(q):
    while True:
        s = q and find_site(q)
        if s:
            return s[0]
        if q:
            say(f"没有找到地点“{q}”")
        say("地点：" + "  ".join(tr(f"{s[1]}({s[0]})") for s in SITES))
        q = input(tr("现在在哪个地点？")).strip()


def want_lang(argv):
    """先看一眼 --lang：帮助文字也要用那种语言，等不到正式解析。"""
    a = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    a.add_argument("--lang", nargs="?")
    return a.parse_known_args(argv)[0].lang


def main(argv=None, data=DATA, devices=devices, key=None) -> int:
    setup(want_lang(argv))
    a = argparse.ArgumentParser(description=tr("GTA6 顶趣无人机自动驾驶，按 F8 随时停止"))
    a.add_argument("site", nargs="?", help=tr("地点中文名或英文代号，不写就会问"))
    a.add_argument("--all", action="store_true", help=tr("从现在这个地点开始，自动坐车走遍 14 个地点（会花游戏里的车费和首次报名费）"))
    a.add_argument("--go", action="store_true", help=tr("先自动坐车去这个地点再飞"))
    a.add_argument("--race", type=int, choices=(1, 2, 3), help=tr("只飞第几场"))
    a.add_argument("--tries", type=int, default=15, help=tr("每场最多飞几次（默认 15）"))
    a.add_argument("--redo", action="store_true", help=tr("已通过的也重飞"))
    a.add_argument("--par", action="store_true", help=tr("第 3 场也要达标（默认飞完就算过）"))
    a.add_argument("--countdown", action="store_true", help=tr("已经在倒计时里，跳过选场"))
    a.add_argument("--list", action="store_true", help=tr("显示 42 场的进度"))
    a.add_argument("--look", action="store_true", help=tr("只认一下当前画面并存图，不按任何键"))
    a.add_argument("--lang", choices=("zh", "en"), help=tr("输出语言：zh 中文，en 英文（默认看 TOPFUN_LANG，再看 Windows 显示语言）"))
    o = a.parse_args(argv)
    setup(o.lang)
    try:
        prog = Progress(data)
        prog.strict = o.par
    except ValueError:
        say("data/progress.json 读不出来，请改名或删掉它再运行")
        return 1
    if o.list:
        prog.show()
        return 0
    src = pad = hot = None
    try:
        if o.look:
            from topfun.wgc import StreamCapture
            src = StreamCapture()
            r = SiteRunner(src, None, data, say=say)
            for _ in range(10):
                r.step()
            say(f"当前画面：{NAMES[r.s]}，按键提示：{list(r.ic)}，标准时间：{r.par or r.hud.par}，截图：{r.shot('look')}")
            return 0
        site = ask_site(o.site)
        races = [o.race - 1] if o.race else [0, 1, 2]
        todo = [i for i in races if o.redo or not prog.passed(site, i)]
        if not todo and not o.all:
            say("这些场次都已经通过了，想重飞请加 --redo")
            return 0
        src, pad = devices()
        hot = Hotkey(key, Path(data) / "stop")
        say(f"开始：{BY_ID[site][1]}，要飞第 {'、'.join(str(i + 1) for i in todo)} 场。按 F8 停止")

        def on_pass(i):
            prog.add(site, i)
            say(f"第 {i + 1} 场通过，已记录")
        r = SiteRunner(src, pad, data, say=say, should_stop=hot.hit.is_set)
        if o.par:
            r.finish_only = ()
        if o.all:
            ok = tour(r, prog, site, max(1, o.tries), o.redo)
            prog.show()
            return 0 if ok else 1
        if o.go:
            from topfun.travel import Traveler
            t = Traveler(r, say)
            try:
                t.go(site)
            finally:
                t.close()
        ok = r.play(site, todo, max(1, o.tries), o.countdown, fixed=o.race is not None, on_pass=on_pass)
        say("这个地点飞完了，请去下一个地点" if ok and not o.race else "完成" if ok else "已停下")
        return 0 if ok else 1
    except Renew as e:
        global RENEW
        RENEW = [e.site, *(["--all"] if o.all else []), *(["--race", str(o.race)] if o.race else []),
                 *(["--redo"] if o.redo else []), *(["--par"] if o.par else []), "--tries", str(o.tries),
                 *(["--lang", o.lang] if o.lang else [])]
        return 3
    except (Stop, KeyboardInterrupt, EOFError):
        say("\n已停止，按键已全部松开")
        return 2
    except (MenuStop, RuntimeError, OSError) as e:
        say(f"停下了：{e}")
        return 1
    finally:
        old = signal.signal(signal.SIGINT, signal.SIG_IGN) if threading.current_thread() is threading.main_thread() else None
        try:
            if pad is not None:
                release(pad)
            if hot is not None:
                hot.end.set()
            if src is not None:
                src.close()
        finally:
            if old is not None:
                signal.signal(signal.SIGINT, old)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    code = main()
    if code == 3:                                 # 换了新程序：在原地接着飞
        code = subprocess.call([sys.executable, __file__, *RENEW])
    sys.exit(code)

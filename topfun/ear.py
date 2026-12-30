"""听 chiaki 的声音，实时报告“穿过一个环”和“撞到东西”。

    ear = Ear()                      # 后台线程，只录 chiaki.exe 自己的声音（进程回环），不碰窗口、不改音量
    ear.poll()                       # 上次 poll 之后新检出的 [(perf_counter 时刻, 'ring'|'hit', 置信度 0~1)]
    ear.events(since)                # 检出时刻 >= since 的全部事件；since 用上次查询时的 perf_counter，不是上个事件的时刻
    ear.close()

事件里的时刻是倒推回画面上发生的时刻（和飞行日志第 0 列同一个钟）：
  ring 比真正检出早约 0.7 秒；hit 只作辅助证据：没声音不代表没撞，时刻误差约 ±0.2 秒。
依赖同目录的 wasapi.py、ear.npz。
"""
import collections, threading, time
from pathlib import Path
import numpy as np

N, H, SR = 2048, 480, 48000
RING_LAG, HIT_LAG = .39, .31            # 提示音起点 / 撞击声最响处 比画面晚多少秒
RING_TH, HIT_TH = .3, 5.
HIT_BANDS = np.arange(36)                # 只看 7 千赫以下
HIT_SAFE = np.array([19, 23, 24, 26, 27, 28, 29, 30, 33])   # 过环提示音几乎不占的频带：两种声音撞在一起时只信这些


class Detector:
    """feed(单声道 float32, 第一个样本的时刻) → 新事件 [(时刻, 类型, 置信度)]。和录音无关，可以拿录好的声音回放。"""
    def __init__(self, npz=None):
        q = np.load(npz or Path(__file__).with_name("ear.npz"))
        self.w, self.c, self.d = q["w"].astype(np.float32), float(q["c"]), int(q["d"])
        e = np.geomspace(300, 21000, 49); f = np.fft.rfftfreq(N, 1 / SR)
        self.M = np.zeros((len(f), 48), np.float32)
        for i in range(48):
            k = np.where((f >= e[i]) & (f < e[i + 1]))[0]
            if not len(k): k = [abs(f - (e[i] * e[i + 1]) ** .5).argmin()]
            self.M[k, i] = 1 / len(k)
        self.win = np.hanning(N).astype(np.float32)
        self.span = len(range(0, self.d + 2, 2)) * 2 - 1
        self.reset()

    def reset(self):
        self.x = np.zeros(0, np.float32); self.t = None         # t：self.x[0] 的时刻
        self.F = np.zeros((1200, 48), np.float32); self.n = 0   # 最近的特征，滚动存放
        self.mu = None; self.lv = collections.deque(maxlen=12); self.cue = -9.; self.sf = collections.deque(maxlen=60)
        self.ring = self.hit = None; self.quiet = {"ring": -9., "hit": -9.}

    def feed(self, x, t):
        if self.t is None or abs(self.t + len(self.x) / SR - t) > .05:   # 断流：从头来
            self.reset(); self.t = t
        self.t += .2 * (t - self.t - len(self.x) / SR)                   # 声卡的钟和系统的钟走得不一样快，随时对表；不然攒够 .05 秒就会误当断流
        self.x = np.concatenate([self.x, x]); m = (len(self.x) - N) // H + 1
        if m <= 0: return []
        S = np.fft.rfft(np.lib.stride_tricks.sliding_window_view(self.x[:(m - 1) * H + N], N)[::H] * self.win, axis=1)
        L = np.log10((S.real ** 2 + S.imag ** 2).astype(np.float32) @ self.M + 1e-5) * 10
        out = []
        for i in range(m): out += self._step(L[i], self.t + i * H / SR)
        self.x = self.x[m * H:]; self.t += m * H / SR
        return out

    def _track(self, kind, v, t, th, hold, gap):
        """超过门槛后等到不再升高才报，返回 (最高值, 时刻)。"""
        c = getattr(self, kind)
        if c is not None:
            if v > c[0]: setattr(self, kind, (v, t))
            elif t - c[1] > hold:
                setattr(self, kind, None); self.quiet[kind] = c[1] + gap; return c
        elif v > th and t > self.quiet[kind]: setattr(self, kind, (v, t))

    def _step(self, f, t):
        if self.n == len(self.F): self.F[:200] = self.F[-200:]; self.n = 200
        F, n = self.F, self.n; F[n] = f; self.n = n = n + 1; out = []
        self.mu = f.copy() if self.mu is None else self.mu + (f - self.mu) / 300        # 约 3 秒的本底
        g = np.clip(f - self.mu, 0, 30)
        self.lv.append((float(g[HIT_BANDS].mean()), float(g[HIT_SAFE].mean())))
        if n < 120: return out
        s = n - 1 - self.span                                    # 窗起点
        base = F[s - 30:s - 5].mean(0); P = F[s:s + self.span + 1]
        r = float(((P[0::2] + P[1::2]) / 2 - base).ravel() @ self.w) - self.c
        c = self._track("ring", r, t - self.span * H / SR + .03, RING_TH, .035, .3)
        if c:
            self.cue = c[1]; out.append((c[1] - RING_LAG, "ring", float(min(1, .5 + c[0] / 2))))
        a, z = np.mean(self.lv, 0); u = t - .055; self.sf.append((u, z))
        c = self._track("hit", a, u, HIT_TH, .27, .35)      # 多等一会儿：先弄清是不是过环提示音
        if c:
            if -.05 < c[1] - self.cue < .5: c = (max([v for k, v in self.sf if abs(k - c[1]) < .1], default=0), c[1])
            if c[0] > HIT_TH: out.append((c[1] - HIT_LAG, "hit", float(min(1, .5 + (c[0] - HIT_TH) / 8))))
        return out


class Ear:
    def __init__(self, exe="chiaki.exe"):
        self.exe = exe; self.q = collections.deque(maxlen=4000); self.err = None; self.level = 0.; self.last = 0.
        self._p = 0.; self._stop = threading.Event(); self._lk = threading.Lock()
        self.th = threading.Thread(target=self._run, daemon=True); self.th.start()

    def _run(self):
        try:
            from .wasapi import Loopback, find_pid
        except Exception as e:          # 没有 comtypes 之类：不听就是了
            self.err = repr(e)
            return
        L = None; D = Detector()
        while not self._stop.is_set():
            try:
                if L is None:
                    pid = find_pid(self.exe)
                    if not pid: raise RuntimeError("没找到 " + self.exe)
                    L = Loopback(pid); self.err = None
                self._stop.wait(.03)
                b = L.read(0)
                if not b:
                    if self.last and time.perf_counter() - self.last > 3: raise RuntimeError("没有声音数据")
                    continue
                self.last = time.perf_counter()
                x = np.concatenate([u[1] for u in b]).astype(np.float32).mean(1) / 32768
                self.level = float(np.sqrt((x * x).mean()))
                ev = D.feed(x, b[0][0])
                if ev:
                    now = time.perf_counter()
                    with self._lk: self.q.extend((now, e) for e in ev)
            except Exception as e:          # chiaki 重开、设备变了：隔两秒重连
                self.err = repr(e); self.last = 0.
                if L: L.close(); L = None
                self._stop.wait(2)
        if L: L.close()

    def events(self, since=0.):
        with self._lk: return [e for t, e in self.q if t >= since]

    def poll(self):
        with self._lk:
            o = [e for t, e in self.q if t > self._p]
            if self.q: self._p = self.q[-1][0]
            return o

    def close(self):
        self._stop.set(); self.th.join(2)

"""用系统自带的 Windows.Graphics.Capture 抓取 chiaki 窗口（纯 ctypes，不装任何包）。

抓的是窗口自己的内容，被别的窗口挡住也没关系（但不能最小化）。
"""
from __future__ import annotations

import ctypes as C
import ctypes.wintypes as WT
import threading
import time
import uuid

import numpy as np

from .capture import find_window, keep_awake, u32

ole = C.WinDLL("combase")
d3d = C.WinDLL("d3d11")
dwm = C.WinDLL("dwmapi")
P = C.c_void_p


class GUID(C.Structure):
    _fields_ = [("b", C.c_ubyte * 16)]


class SIZE(C.Structure):
    _fields_ = [("w", C.c_int32), ("h", C.c_int32)]


class TEXDESC(C.Structure):
    _fields_ = [(n, C.c_uint) for n in ("w", "h", "mips", "arr", "fmt", "sc", "sq", "usage", "bind", "cpu", "misc")]


class MAPPED(C.Structure):
    _fields_ = [("data", P), ("row", C.c_uint), ("depth", C.c_uint)]


class BOX(C.Structure):
    _fields_ = [(n, C.c_uint) for n in ("l", "t", "f", "r", "b", "k")]


def guid(s):
    return GUID((C.c_ubyte * 16)(*uuid.UUID(s).bytes_le))


def call(obj, idx, *args, types=(), check=True, res=C.c_long):
    """调用 COM 对象虚表里第 idx 个方法。"""
    vt = C.cast(obj, C.POINTER(C.POINTER(P)))[0]
    r = C.WINFUNCTYPE(res, P, *types)(vt[idx])(obj, *args)
    if check and res is C.c_long and r < 0:
        raise OSError(f"COM 调用失败 #{idx}: 0x{r & 0xffffffff:08x}")
    return r


def release(obj):
    if obj:
        call(obj, 2, res=C.c_ulong)


def qi(obj, iid):
    out = P()
    call(obj, 0, C.byref(guid(iid)), C.byref(out), types=(P, P))
    return out


def factory(name, iid):
    h, out = P(), P()
    ole.WindowsCreateString.argtypes = [C.c_wchar_p, C.c_uint, P]
    ole.WindowsCreateString(name, len(name), C.byref(h))
    ole.RoGetActivationFactory.argtypes = [P, P, P]
    r = ole.RoGetActivationFactory(h, C.byref(guid(iid)), C.byref(out))
    if r < 0:
        raise OSError(f"{name}: 0x{r & 0xffffffff:08x}")
    return out


class StreamCapture:
    def __init__(self, exe="chiaki.exe"):
        self.exe, self.ok_t = exe, time.perf_counter()
        keep_awake()
        self.hwnd = find_window(exe)
        if not self.hwnd:
            raise RuntimeError(f"没找到 {exe} 的可见窗口，请先打开 chiaki-ng 并连上 PS5")
        self.cond = threading.Condition()
        self.frame = None
        self.seq = self.got = 0
        self.err = None
        self.fresh = True
        self.live = True
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    # ---- 对外接口 ----
    def now(self):
        return time.perf_counter()

    def grab(self, timeout=.25):
        """等一帧新画面；画面静止时超时返回上一帧。"""
        with self.cond:
            self.cond.wait_for(lambda: self.seq != self.got or self.err, timeout if self.frame else 4)
            if self.err:
                raise RuntimeError(f"抓取串流画面失败：{self.err}")
            if self.frame is None:
                raise RuntimeError("收不到串流画面，窗口是不是最小化了？")
            fresh, self.got = self.seq != self.got, self.seq
            self.fresh = fresh
            if fresh:
                self.ok_t = time.perf_counter()
            elif time.perf_counter() - self.ok_t > 2:      # 半天没新画面：也许窗口被最小化了，放回来
                self.ok_t = time.perf_counter()
                find_window(self.exe)
            f, t = self.frame
        return f, (t if fresh else time.perf_counter())

    def close(self):
        self.live = False
        self.th.join(1)

    # ---- 后台线程 ----
    def _crop(self, tw, th):
        """纹理里 16:9 画面的位置（去掉标题栏和黑边）。"""
        b, r, p = WT.RECT(), WT.RECT(), WT.POINT(0, 0)
        dwm.DwmGetWindowAttribute(P(self.hwnd), 9, C.byref(b), C.sizeof(b))
        u32.GetClientRect(self.hwnd, C.byref(r))
        u32.ClientToScreen(self.hwnd, C.byref(p))
        x, y, w, h = p.x - b.left, p.y - b.top, r.right, r.bottom
        if w * 9 > h * 16:
            nw = h * 16 // 9
            x, w = x + (w - nw) // 2, nw
        else:
            nh = w * 9 // 16
            y, h = y + (h - nh) // 2, nh
        x, y = max(0, x), max(0, y)
        return x, y, min(w, tw - x), min(h, th - y)

    def _run(self):
        try:
            self._loop()
        except Exception as e:  # 线程里的错误交给 grab 抛出
            with self.cond:
                self.err = e
                self.cond.notify_all()

    def _loop(self):
        ole.RoInitialize(1)
        dev, ctx, insp = P(), P(), P()
        r = d3d.D3D11CreateDevice(None, 1, None, 0x20, None, 0, 7, C.byref(dev), None, C.byref(ctx))
        if r < 0:
            raise OSError(f"D3D11CreateDevice 0x{r & 0xffffffff:08x}")
        dxgi = qi(dev, "54ec77fa-1377-44e6-8c32-88fd5f44c84c")
        d3d.CreateDirect3D11DeviceFromDXGIDevice.argtypes = [P, P]
        d3d.CreateDirect3D11DeviceFromDXGIDevice(dxgi, C.byref(insp))
        rtdev = qi(insp, "A37624AB-8D5F-4650-9D3E-9EAE3D9BC670")

        interop = factory("Windows.Graphics.Capture.GraphicsCaptureItem", "3628E81B-3CAC-4C60-B7F4-23CE0E0C3356")
        item = P()
        call(interop, 3, P(self.hwnd), C.byref(guid("79C3F95B-31F7-4EC2-A464-632EF5D30760")), C.byref(item),
             types=(P, P, P))
        size = SIZE()
        call(item, 7, C.byref(size), types=(P,))
        st = factory("Windows.Graphics.Capture.Direct3D11CaptureFramePool", "589B103F-6BBC-5DF5-A991-02E28B3B66D5")
        pool, sess = P(), P()
        call(st, 6, rtdev, 87, 2, size, C.byref(pool), types=(P, C.c_int, C.c_int, SIZE, P))
        call(pool, 10, item, C.byref(sess), types=(P, P))
        for iid in ("2C39AE40-7D2E-5044-804E-8B6799D4CF9E", "F2CDD966-22AE-5EA1-9596-3A289344C3BE"):
            try:                                     # 不录鼠标、不要黄框；老系统没有就算了
                s2 = qi(sess, iid)
                call(s2, 7, 0, types=(C.c_ubyte,))
                release(s2)
            except OSError:
                pass
        call(sess, 6)
        stage, desc = P(), None
        try:
            while self.live:
                fr = P()
                call(pool, 7, C.byref(fr), types=(P,))
                if not fr:
                    time.sleep(.001)
                    continue
                # 只要最新一帧
                while True:
                    nx = P()
                    call(pool, 7, C.byref(nx), types=(P,))
                    if not nx:
                        break
                    self._close(fr)
                    fr = nx
                ts, cs, surf = C.c_int64(), SIZE(), P()
                call(fr, 7, C.byref(ts), types=(P,))
                call(fr, 8, C.byref(cs), types=(P,))
                call(fr, 6, C.byref(surf), types=(P,))
                acc, tex = qi(surf, "A9B3D012-3DF2-4EE3-B8D1-8695F457D3C1"), P()
                call(acc, 3, C.byref(guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")), C.byref(tex), types=(P, P))
                d = TEXDESC()
                call(tex, 10, C.byref(d), types=(P,), res=None)
                x, y, w, h = self._crop(min(d.w, cs.w), min(d.h, cs.h))
                if w >= 320 and h >= 180:
                    if desc != (w, h):
                        release(stage)
                        stage = P()
                        nd = TEXDESC(w, h, 1, 1, d.fmt, 1, 0, 3, 0, 0x20000, 0)
                        call(dev, 5, C.byref(nd), None, C.byref(stage), types=(P, P, P))
                        desc = (w, h)
                    call(ctx, 46, stage, 0, 0, 0, 0, tex, 0, C.byref(BOX(x, y, 0, x + w, y + h, 1)),
                         types=(P, C.c_uint, C.c_uint, C.c_uint, C.c_uint, P, C.c_uint, P), res=None)
                    m = MAPPED()
                    call(ctx, 14, stage, 0, 1, 0, C.byref(m), types=(P, C.c_uint, C.c_int, C.c_uint, P))
                    a = np.ctypeslib.as_array(C.cast(m.data, C.POINTER(C.c_ubyte)), (h, m.row))
                    img = a[:, :w * 4].reshape(h, w, 4)[:, :, :3].copy()
                    call(ctx, 15, stage, 0, types=(P, C.c_uint), res=None)
                    with self.cond:
                        self.frame = img, ts.value / 1e7
                        self.seq += 1
                        self.cond.notify_all()
                for o in (tex, acc, surf):
                    release(o)
                self._close(fr)
                if (cs.w, cs.h) != (size.w, size.h) and cs.w > 0 and cs.h > 0:   # 窗口大小变了
                    size = SIZE(cs.w, cs.h)
                    call(pool, 6, rtdev, 87, 2, size, types=(P, C.c_int, C.c_int, SIZE))
        finally:
            for o in (sess, pool):           # 只关闭不释放：系统线程可能还在用，进程退出时自然回收
                self._close(o, keep=True)
            time.sleep(.05)

    @staticmethod
    def _close(o, keep=False):
        c = qi(o, "30D5A829-7FA4-4026-83BB-D75BAE4EA99E")
        call(c, 6)
        release(c)
        if not keep:
            release(o)

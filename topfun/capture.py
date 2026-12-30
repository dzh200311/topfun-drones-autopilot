"""抓取 chiaki-ng 串流窗口的画面（纯 ctypes，无额外依赖）。

抓的是屏幕合成后的像素，所以窗口必须可见、不能被遮挡或最小化。
"""
from __future__ import annotations

import ctypes as C
import ctypes.wintypes as WT
import os
import time

import numpy as np

u32 = C.WinDLL("user32", use_last_error=True)
g32 = C.WinDLL("gdi32", use_last_error=True)
k32 = C.WinDLL("kernel32", use_last_error=True)
for f, res, args in [
    (u32.GetDC, C.c_void_p, [C.c_void_p]),
    (u32.ReleaseDC, C.c_int, [C.c_void_p, C.c_void_p]),
    (u32.GetClientRect, WT.BOOL, [C.c_void_p, C.POINTER(WT.RECT)]),
    (u32.ClientToScreen, WT.BOOL, [C.c_void_p, C.POINTER(WT.POINT)]),
    (u32.IsWindowVisible, WT.BOOL, [C.c_void_p]),
    (u32.IsIconic, WT.BOOL, [C.c_void_p]),
    (u32.GetWindowThreadProcessId, WT.DWORD, [C.c_void_p, C.POINTER(WT.DWORD)]),
    (u32.GetAsyncKeyState, C.c_short, [C.c_int]),
    (g32.CreateCompatibleDC, C.c_void_p, [C.c_void_p]),
    (g32.CreateDIBSection, C.c_void_p, [C.c_void_p, C.c_void_p, C.c_uint, C.POINTER(C.c_void_p), C.c_void_p, WT.DWORD]),
    (g32.SelectObject, C.c_void_p, [C.c_void_p, C.c_void_p]),
    (g32.DeleteObject, WT.BOOL, [C.c_void_p]),
    (g32.DeleteDC, WT.BOOL, [C.c_void_p]),
    (g32.BitBlt, WT.BOOL, [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int, C.c_void_p, C.c_int, C.c_int, WT.DWORD]),
    (k32.OpenProcess, C.c_void_p, [WT.DWORD, WT.BOOL, WT.DWORD]),
    (k32.CloseHandle, WT.BOOL, [C.c_void_p]),
    (k32.QueryFullProcessImageNameW, WT.BOOL, [C.c_void_p, WT.DWORD, WT.LPWSTR, C.POINTER(WT.DWORD)]),
]:
    f.restype, f.argtypes = res, args
try:
    u32.SetProcessDpiAwarenessContext(C.c_void_p(-4))
except Exception:
    pass


def key_down(vk: int) -> bool:
    return bool(u32.GetAsyncKeyState(vk) & 0x8000)


def _exe(pid):
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    buf, n = C.create_unicode_buffer(512), WT.DWORD(512)
    ok = k32.QueryFullProcessImageNameW(h, 0, buf, C.byref(n))
    k32.CloseHandle(h)
    return os.path.basename(buf.value).lower() if ok else ""


def keep_awake(on=True):
    """程序运行期间不让电脑自动休眠、关屏；退出后系统自动恢复原样。"""
    k32.SetThreadExecutionState(0x80000003 if on else 0x80000000)


def find_window(exe="chiaki.exe"):
    """返回该程序最大的可见窗口句柄。最小化的窗口截不到画面：先放回桌面（垫在最底下，不抢焦点）。"""
    best = [0, None]

    @C.WINFUNCTYPE(WT.BOOL, C.c_void_p, C.c_void_p)
    def wake(hwnd, _):
        if u32.IsWindowVisible(hwnd) and u32.IsIconic(hwnd):
            pid = WT.DWORD()
            u32.GetWindowThreadProcessId(hwnd, C.byref(pid))
            if _exe(pid.value) == exe:
                u32.ShowWindow(C.c_void_p(hwnd), 4)
                u32.SetWindowPos(C.c_void_p(hwnd), C.c_void_p(1), 0, 0, 0, 0, 0x13)
                time.sleep(.5)
        return True
    u32.EnumWindows(wake, 0)

    @C.WINFUNCTYPE(WT.BOOL, C.c_void_p, C.c_void_p)
    def cb(hwnd, _):
        if u32.IsWindowVisible(hwnd) and not u32.IsIconic(hwnd):
            pid = WT.DWORD()
            u32.GetWindowThreadProcessId(hwnd, C.byref(pid))
            r = WT.RECT()
            u32.GetClientRect(hwnd, C.byref(r))
            if r.right * r.bottom > best[0] and _exe(pid.value) == exe:
                best[:] = [r.right * r.bottom, hwnd]
        return True
    u32.EnumWindows(cb, 0)
    return best[1]


class _BMI(C.Structure):
    _fields_ = [("size", WT.DWORD), ("w", C.c_long), ("h", C.c_long), ("planes", WT.WORD),
                ("bits", WT.WORD), ("comp", WT.DWORD), ("img", WT.DWORD), ("xp", C.c_long),
                ("yp", C.c_long), ("used", WT.DWORD), ("imp", WT.DWORD), ("pal", WT.DWORD * 3)]


class WindowCapture:
    def __init__(self, exe="chiaki.exe"):
        self.exe = exe
        self.hwnd = find_window(exe)
        if not self.hwnd:
            raise RuntimeError(f"没找到 {exe} 的可见窗口，请先打开 chiaki-ng 并连上 PS5")
        self.sdc = u32.GetDC(None)
        self.mdc = g32.CreateCompatibleDC(self.sdc)
        self.size = None
        self.bmp = None

    def rect(self):
        """画面区域（屏幕坐标）。chiaki 会把 16:9 画面居中，去掉黑边。"""
        r, p = WT.RECT(), WT.POINT(0, 0)
        u32.GetClientRect(self.hwnd, C.byref(r))
        u32.ClientToScreen(self.hwnd, C.byref(p))
        w, h = r.right, r.bottom
        if w < 320 or h < 180 or u32.IsIconic(self.hwnd):
            raise RuntimeError("串流窗口太小或被最小化了")
        if w * 9 > h * 16:
            nw = h * 16 // 9
            return p.x + (w - nw) // 2, p.y, nw, h
        nh = w * 9 // 16
        return p.x, p.y + (h - nh) // 2, w, nh

    def grab(self):
        x, y, w, h = self.rect()
        if (w, h) != self.size:
            if self.bmp:
                g32.DeleteObject(self.bmp)
            bi = _BMI(C.sizeof(_BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = C.c_void_p()
            self.bmp = g32.CreateDIBSection(self.sdc, C.byref(bi), 0, C.byref(bits), None, 0)
            g32.SelectObject(self.mdc, self.bmp)
            self.buf = np.ctypeslib.as_array(C.cast(bits, C.POINTER(C.c_uint8)), (h, w, 4))
            self.size = (w, h)
        t = time.perf_counter()
        if not g32.BitBlt(self.mdc, 0, 0, w, h, self.sdc, x, y, 0x00CC0020):
            raise RuntimeError("抓屏失败")
        return self.buf[:, :, :3].copy(), t

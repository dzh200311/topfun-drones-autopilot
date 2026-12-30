"""进程回环录音（只录指定进程的声音）。纯 ctypes/comtypes，不依赖别的包。"""
import ctypes as C, time, threading
from ctypes import wintypes as W
import comtypes
from comtypes import GUID, IUnknown, COMMETHOD, HRESULT, COMObject

class WAVEFORMATEX(C.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", W.WORD), ("nChannels", W.WORD), ("nSamplesPerSec", W.DWORD), ("nAvgBytesPerSec", W.DWORD),
                ("nBlockAlign", W.WORD), ("wBitsPerSample", W.WORD), ("cbSize", W.WORD)]
class ACTPARAMS(C.Structure):
    _fields_ = [("type", C.c_int), ("pid", W.DWORD), ("mode", C.c_int)]
class PROPVARIANT(C.Structure):
    _fields_ = [("vt", W.WORD), ("r1", W.WORD), ("r2", W.WORD), ("r3", W.WORD), ("cb", W.ULONG), ("p", C.c_void_p)]

class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Initialize", (["in"], C.c_int), (["in"], W.DWORD), (["in"], C.c_longlong), (["in"], C.c_longlong),
                  (["in"], C.POINTER(WAVEFORMATEX)), (["in"], C.c_void_p)),
        COMMETHOD([], HRESULT, "GetBufferSize", (["in"], C.POINTER(C.c_uint32))),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["in"], C.POINTER(C.c_longlong))),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["in"], C.POINTER(C.c_uint32))),
        COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], C.c_int), (["in"], C.c_void_p), (["in"], C.c_void_p)),
        COMMETHOD([], HRESULT, "GetMixFormat", (["in"], C.c_void_p)),
        COMMETHOD([], HRESULT, "GetDevicePeriod", (["in"], C.c_void_p), (["in"], C.c_void_p)),
        COMMETHOD([], HRESULT, "Start"), COMMETHOD([], HRESULT, "Stop"), COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], W.HANDLE)),
        COMMETHOD([], HRESULT, "GetService", (["in"], C.POINTER(GUID)), (["in"], C.POINTER(C.c_void_p)))]
class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetBuffer", (["in"], C.POINTER(C.c_void_p)), (["in"], C.POINTER(C.c_uint32)), (["in"], C.POINTER(W.DWORD)),
                  (["in"], C.POINTER(C.c_uint64)), (["in"], C.POINTER(C.c_uint64))),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], C.c_uint32)),
        COMMETHOD([], HRESULT, "GetNextPacketSize", (["in"], C.POINTER(C.c_uint32)))]
class IAsyncOp(IUnknown):
    _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    _methods_ = [COMMETHOD([], HRESULT, "GetActivateResult", (["in"], C.POINTER(C.c_long)), (["in"], C.POINTER(C.c_void_p)))]
class IHandler(IUnknown):
    _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted", (["in"], C.POINTER(IAsyncOp), "op"))]
class IAgileObject(IUnknown):
    _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    _methods_ = []
class Handler(COMObject):
    _com_interfaces_ = [IHandler, IAgileObject]
    def __init__(self):
        super().__init__(); self.ev = threading.Event()
    def ActivateCompleted(self, this, op=None):
        self.ev.set(); return 0

RATE = 48000

def find_pid(name="chiaki.exe"):
    class PE(C.Structure):
        _fields_ = [("dwSize", W.DWORD), ("u", W.DWORD), ("pid", W.DWORD), ("heap", C.c_size_t), ("mod", W.DWORD), ("thr", W.DWORD),
                    ("ppid", W.DWORD), ("pri", W.LONG), ("fl", W.DWORD), ("exe", W.WCHAR * 260)]
    k = C.WinDLL("kernel32"); k.CreateToolhelp32Snapshot.restype = W.HANDLE
    h = W.HANDLE(k.CreateToolhelp32Snapshot(2, 0)); e = PE(); e.dwSize = C.sizeof(PE)
    ok = k.Process32FirstW(h, C.byref(e)); r = None
    while ok:
        if e.exe.lower() == name: r = e.pid
        ok = k.Process32NextW(h, C.byref(e))
    k.CloseHandle(h)
    return r

class Loopback:
    """read() → [(首样本 perf_counter, int16 数组 n×2, flags)]，没有新数据时返回空表。"""
    def __init__(self, pid):
        try: comtypes.CoInitializeEx(0)     # 多线程套间；已初始化成别的模式也能用
        except OSError: pass
        ap = ACTPARAMS(1, pid, 0)           # PROCESS_LOOPBACK, INCLUDE_TREE
        pv = PROPVARIANT(); pv.vt = 65; pv.cb = C.sizeof(ap); pv.p = C.addressof(ap)
        h = Handler(); op = C.POINTER(IAsyncOp)()
        f = C.WinDLL("mmdevapi").ActivateAudioInterfaceAsync
        f.argtypes = [C.c_wchar_p, C.POINTER(GUID), C.c_void_p, C.c_void_p, C.c_void_p]; f.restype = C.c_long
        hp = h.QueryInterface(IHandler)
        r = f("VAD\\Process_Loopback", C.byref(IAudioClient._iid_), C.byref(pv), C.cast(hp, C.c_void_p), C.byref(op))
        if r: raise OSError(f"activate {r & 0xffffffff:#x}")
        if not h.ev.wait(5): raise TimeoutError("activate")
        hr = C.c_long(); u = C.c_void_p()
        op.GetActivateResult(C.byref(hr), C.byref(u))
        if hr.value: raise OSError(f"activate result {hr.value & 0xffffffff:#x}")
        self._keep = (h, hp, op, ap)
        self.cl = C.cast(u, C.POINTER(IAudioClient))
        wf = WAVEFORMATEX(1, 2, RATE, RATE * 4, 4, 16, 0)
        self.cl.Initialize(0, 0x20000 | 0x80000000 | 0x40000, 0, 0, C.byref(wf), None)  # LOOPBACK|AUTOCONVERT|EVENT
        k = C.WinDLL("kernel32"); k.CreateEventW.restype = W.HANDLE
        self.k = k; self.ev = W.HANDLE(k.CreateEventW(None, 0, 0, None))
        self.cl.SetEventHandle(self.ev)
        p = C.c_void_p(); self.cl.GetService(C.byref(IAudioCaptureClient._iid_), C.byref(p))
        self.cc = C.cast(p, C.POINTER(IAudioCaptureClient))
        self.cl.Start()
    def read(self, wait=.1):
        import numpy as np
        self.k.WaitForSingleObject(self.ev, int(wait * 1000))
        out = []; n = C.c_uint32()
        while True:
            self.cc.GetNextPacketSize(C.byref(n))
            if not n.value: return out
            d = C.c_void_p(); fl = W.DWORD(); a = C.c_uint64(); q = C.c_uint64()
            self.cc.GetBuffer(C.byref(d), C.byref(n), C.byref(fl), C.byref(a), C.byref(q))
            now = time.perf_counter()
            x = np.zeros((n.value, 2), np.int16) if fl.value & 2 or not d.value else \
                np.ctypeslib.as_array(C.cast(d, C.POINTER(C.c_int16)), (n.value, 2)).copy()
            self.cc.ReleaseBuffer(n.value)
            out.append((q.value / 1e7, x, fl.value, now))
    def close(self):
        try: self.cl.Stop()
        except Exception: pass

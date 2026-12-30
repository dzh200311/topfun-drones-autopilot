"""虚拟手柄。用 Xbox 360 协议：SDL 能直接识别，chiaki-ng 会按
A=✕ B=○ X=□ Y=△ 映射成 PS5 按键，且窗口不在前台也收得到。"""
from __future__ import annotations

import ctypes
import math
import threading
from collections import deque
import time

import numpy as np

from .lang import say

QUIET = True                               # 飞行用 Windows 界面不理的那种手柄，见 QuietPad；关掉就是原来的 Xbox 手柄
BUTTONS = {"cross": "A", "circle": "B", "square": "X", "triangle": "Y",
           "options": "START", "l1": "LEFT_SHOULDER", "r1": "RIGHT_SHOULDER",
           "up": "DPAD_UP", "down": "DPAD_DOWN", "left": "DPAD_LEFT", "right": "DPAD_RIGHT"}


def _c(v, lo=-1.0, hi=1.0):
    return max(lo, min(hi, float(v)))


# 游戏的摇杆不是线性的（真机脉冲实测）：先按整体幅度扣掉死区，再每个轴近似取平方；转向和扳机查表
DEAD, POW, SIDE = .2, 1.9, .51             # SIDE：斜推时每个轴剩下的力，和 dyn.Dyn.g 是同一个数
YAW = (0., .09, .24, .49, .64, .80, 1.), (.19, .25, .35, .5, .65, .8, 1.)          # 想要的力度，摇杆该推多少
# 升、降两个扳机的脾气不一样：下压推到三成多就有八成力，上升要推到一半以后才上来。
RISE = (0., .1, .28, .48, .92, 1.), (.12, .3, .45, .55, .69, 1.)
SINK = (0., .2, .4, .75, .9, 1.), (.12, .22, .29, .36, .55, 1.)


def _table(v, t):
    a = abs(_c(v))
    return 0. if a < .02 else math.copysign(float(np.interp(a, *t)), v)


def stick(f, s):
    """飞控要的前后、左右力度（-1~1，和键盘“全推”同一把尺）→ 左摇杆该推到哪。"""
    f, s = _c(f), _c(s)
    if abs(f) < .02 and abs(s) < .02:
        return 0., 0.
    m = 1 - (1 - SIDE) * min(1., 2 * abs(f * s) / (f * f + s * s))
    x, y = (math.copysign(abs(v * m) ** (1 / POW), v) for v in (f, s))
    r = math.hypot(x, y)
    k = (DEAD + (1 - DEAD) * min(1., r)) / r
    return x * k, y * k


class ViGEmPad:
    soft = True                                    # 平移能轻推
    analog = True                                  # 四个轴都能推到任意位置

    def __init__(self):
        import vgamepad as vg  # 需要 ViGEmBus 驱动
        self._vg = vg
        self.lock = threading.RLock()
        self.g = self._open(vg)
        self.shakes: deque = deque(maxlen=20000)   # 游戏发来的震动：(时刻, 大马达, 小马达)，0–255

        def shake(client, target, large_motor, small_motor, led_number, user_data):
            self.shakes.append((time.perf_counter(), large_motor, small_motor))
        try:
            self.g.register_notification(callback_function=shake)
        except Exception as e:                     # 收不到震动不影响飞
            say("收不到手柄震动：", e)
        self.g.reset()
        self.g.update()
        time.sleep(1.5)                            # 等 chiaki 认到新手柄

    def _open(self, vg):
        return vg.VX360Gamepad()

    def _send(self, lx, ly, rx, r2, l2):
        self.g.left_joystick_float(_c(lx), _c(ly))
        self.g.right_joystick_float(_c(rx), 0.0)
        self.g.right_trigger_float(_c(r2, 0))
        self.g.left_trigger_float(_c(l2, 0))

    def fly(self, forward=0.0, yaw=0.0, climb=0.0, strafe=0.0):
        """forward/strafe → 左摇杆，yaw → 右摇杆水平（右为正），climb>0 → R2，<0 → L2。力度都是换算前的。"""
        f, s = stick(forward, strafe)
        y, c = _table(yaw, YAW), _table(climb, RISE if climb > 0 else SINK)
        with self.lock:
            self._send(s, f, y, c, -c)
            self.g.update()

    def button(self, name, down: bool):
        b = getattr(self._vg.XUSB_BUTTON, "XUSB_GAMEPAD_" + BUTTONS[name])
        with self.lock:
            (self.g.press_button if down else self.g.release_button)(b)
            self.g.update()

    def tap_async(self, name, hold=0.12):
        """按下后由定时器松开，不阻塞飞行循环。"""
        self.button(name, True)
        threading.Timer(hold, self.button, (name, False)).start()

    def neutral(self):
        with self.lock:
            self.g.reset()
            self.g.update()

    def close(self):
        self.neutral()


class QuietPad(ViGEmPad):
    """同样的操作，换成虚拟 PS4 手柄。Windows 的设置、开始菜单、商店会响应 Xbox 手柄（和普通 PS4 手柄），
    飞的时候推摇杆，用户那边的界面就自己乱跳。05C5 这个型号 SDL（chiaki）当 PS4 手柄用、震动也给，Windows 界面不理它。"""
    ID = 0x054C, 0x05C5
    BUTTONS = {"cross": "CROSS", "circle": "CIRCLE", "square": "SQUARE", "triangle": "TRIANGLE", "options": "OPTIONS",
               "l1": "SHOULDER_LEFT", "r1": "SHOULDER_RIGHT"}
    WAYS = {"up": "NORTH", "down": "SOUTH", "left": "WEST", "right": "EAST"}

    def _open(self, vg):
        return vg.VDS4Gamepad(*self.ID)

    def _send(self, lx, ly, rx, r2, l2):
        u = lambda v: 128 + round(127 * _c(v))        # PS4 手柄的摇杆往上推是变小
        self.g.left_joystick(u(lx), u(-ly))
        self.g.right_joystick(u(rx), 128)
        self.g.right_trigger_float(_c(r2, 0))
        self.g.left_trigger_float(_c(l2, 0))

    def button(self, name, down: bool):
        with self.lock:
            if name in self.WAYS:
                self.g.directional_pad(getattr(self._vg.DS4_DPAD_DIRECTIONS, "DS4_BUTTON_DPAD_" + (self.WAYS[name] if down else "NONE")))
            else:
                b = getattr(self._vg.DS4_BUTTONS, "DS4_BUTTON_" + self.BUTTONS[name])
                (self.g.press_button if down else self.g.release_button)(b)
            self.g.update()


class KeyPad:
    soft = False
    """不装驱动：把按键消息直接投递给 chiaki 窗口，走它的默认键盘映射，窗口被挡住也有效。

    键盘只有“全推 / 松开”，而且游戏会滤掉几十毫秒的点按，所以不做占空比，
    由飞控直接规划每个键按多久。
    """
    # chiaki-ng 默认键位：名字 -> (虚拟键码, 是否扩展键)
    KEYS = {"cross": (0x0D, 0), "circle": (0x08, 0), "square": (0xDC, 0), "triangle": (0x43, 0),
            "left": (0x25, 1), "up": (0x26, 1), "right": (0x27, 1), "down": (0x28, 1),
            "l1": (0x32, 0), "r1": (0x33, 0), "options": (0x4F, 0), "l3": (0x35, 0),
            "lx+": (0xDD, 0), "lx-": (0xDB, 0), "ly+": (0x2D, 1), "ly-": (0x2E, 1),
            "rx+": (0xBB, 0), "rx-": (0xBD, 0), "r2": (0x34, 0), "l2": (0x31, 0)}

    def __init__(self, exe="chiaki.exe"):
        from .capture import find_window
        self.u = ctypes.WinDLL("user32")
        self.u.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        self.hwnd = find_window(exe)
        if not self.hwnd:
            raise RuntimeError("没找到 chiaki 窗口")
        self.down: set = set()
        self.log: list = []               # (时刻, 键, 按下/松开)：真正发出去的按键
        self.lock = threading.RLock()

    def _key(self, name, on):
        with self.lock:
            if on == (name in self.down):
                return
            (self.down.add if on else self.down.discard)(name)
            vk, ext = self.KEYS[name]
            lp = 1 | (self.u.MapVirtualKeyW(vk, 0) << 16) | (ext << 24)
            if not on:
                lp |= 0xC0000000
                lp = ctypes.c_int32(lp).value
            self.u.PostMessageW(self.hwnd, 0x100 if on else 0x101, vk, lp)
            self.log.append((time.perf_counter(), name, on))

    AXES = {"ly": ("ly+", "ly-"), "lx": ("lx+", "lx-"), "rx": ("rx+", "rx-"), "tr": ("r2", "l2")}

    def fly(self, forward=0.0, yaw=0.0, climb=0.0, strafe=0.0):
        """每个轴只有 全推/松开；按多久由飞控决定。"""
        for a, v in (("ly", forward), ("lx", strafe), ("rx", yaw), ("tr", climb)):
            pos, neg = self.AXES[a]
            self._key(neg if v > 0 else pos, False)
            self._key(pos, v > .5)
            self._key(neg, v < -.5)

    def button(self, name, down):
        self._key(name, down)

    def tap_async(self, name, hold=0.12):
        self.button(name, True)
        threading.Timer(hold, self.button, (name, False)).start()

    def neutral(self):
        for k in list(self.down):
            self._key(k, False)

    def close(self):
        self.neutral()
        for k in ("ly-", "lx-"):          # 松键的消息偶尔会丢，人就一直往前走：反方向各点一下，把摇杆归零
            self._key(k, True)
            time.sleep(.04)
            self._key(k, False)
            time.sleep(.04)


class StickPad(KeyPad):
    """飞行用虚拟手柄（四个轴都能推一半），菜单、走路照旧用键盘消息。"""
    analog = True
    soft = True

    def __init__(self, exe="chiaki.exe"):
        super().__init__(exe)
        self.g = (QuietPad if QUIET else ViGEmPad)()

    def fly(self, forward=0.0, yaw=0.0, climb=0.0, strafe=0.0):
        self.g.fly(forward, yaw, climb, strafe)

    def neutral(self):
        super().neutral()
        self.g.neutral()

    def close(self):
        self.g.close()
        super().close()

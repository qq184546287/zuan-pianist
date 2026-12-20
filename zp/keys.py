# -*- coding: utf-8 -*-
"""Windows 键名表、虚拟键工具与 SendInput 封装（仅依赖标准库）。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t

# ---------------------------------------------------------------- 虚拟键名称表
VK_NAMES: dict[int, str] = {
    0x08: "退格", 0x09: "Tab", 0x0C: "Clear", 0x0D: "回车", 0x10: "Shift", 0x11: "Ctrl",
    0x12: "Alt", 0x13: "Pause", 0x14: "CapsLock", 0x1B: "Esc", 0x20: "空格",
    0x21: "PgUp", 0x22: "PgDn", 0x23: "End", 0x24: "Home", 0x25: "←", 0x26: "↑",
    0x27: "→", 0x28: "↓", 0x2C: "PrtSc", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "LWin", 0x5C: "RWin", 0x5D: "Menu",
    0x5F: "Sleep", 0x90: "NumLock", 0x91: "ScrollLock",
    0xA0: "LShift", 0xA1: "RShift", 0xA2: "LCtrl", 0xA3: "RCtrl", 0xA4: "LAlt", 0xA5: "RAlt",
    0xAD: "静音", 0xAE: "音量-", 0xAF: "音量+", 0xB0: "下一曲", 0xB1: "上一曲",
    0xB2: "停止", 0xB3: "播放/暂停",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`",
    0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'", 0xE2: "\\",
}
for _i in range(10):
    VK_NAMES[0x30 + _i] = str(_i)
    VK_NAMES[0x60 + _i] = "Num%d" % _i
for _i in range(26):
    VK_NAMES[0x41 + _i] = chr(0x41 + _i)
for _i in range(1, 25):
    VK_NAMES[0x6F + _i] = "F%d" % _i
VK_NAMES.update({0x6A: "Num*", 0x6B: "Num+", 0x6C: "Num,", 0x6D: "Num-", 0x6E: "Num.", 0x6F: "Num/"})

NAME_TO_VK: dict[str, int] = {}
for _vk, _name in VK_NAMES.items():
    NAME_TO_VK.setdefault(_name, _vk)

# 不能作为物理映射键的键
MODIFIER_VKS = frozenset({0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5})
RESERVED_VKS = frozenset({0x1B, 0x77, 0x78})  # Esc / F8 / F9
VK_ESCAPE = 0x1B
VK_F8 = 0x77
VK_F9 = 0x78

# 扩展键（方向键、编辑键区、右修饰键等）
EXTENDED_VKS = frozenset({
    0xA3, 0xA5, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E,
    0x5B, 0x5C, 0x5D, 0x6F, 0x90,
})


def vk_name(vk: int) -> str:
    return VK_NAMES.get(int(vk), "VK_%02X" % int(vk))


def is_valid_mapping_key(vk: int) -> bool:
    """能否作为物理映射键：排除保留键、纯修饰键。"""
    vk = int(vk)
    return 0 < vk < 255 and vk not in RESERVED_VKS and vk not in MODIFIER_VKS


def vk_for_letter(ch: str) -> int:
    return ord(ch.upper())


# ---------------------------------------------------------------- SendInput
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001

user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short


def send_keys(vks, up: bool = False) -> int:
    """通过 SendInput 发送一组按键的按下或抬起。返回成功注入的事件数。"""
    vks = [int(v) for v in vks if v]
    if not vks:
        return 0
    arr = (INPUT * len(vks))()
    for i, vk in enumerate(vks):
        arr[i].type = INPUT_KEYBOARD
        arr[i].ki.wVk = vk
        arr[i].ki.wScan = user32.MapVirtualKeyW(vk, 0) & 0xFF
        flags = KEYEVENTF_KEYUP if up else 0
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        arr[i].ki.dwFlags = flags
        arr[i].ki.time = 0
        arr[i].ki.dwExtraInfo = 0
    try:
        return int(user32.SendInput(len(vks), ctypes.cast(arr, ctypes.c_void_p), ctypes.sizeof(INPUT)))
    except Exception:
        return 0


def combo_mod_down() -> bool:
    """Ctrl / Alt / Win 任一按住时返回 True（此时不拦截映射键，保证系统组合键可用）。"""
    for vk in (0x11, 0x12, 0x5B, 0x5C):
        try:
            if user32.GetAsyncKeyState(vk) & 0x8000:
                return True
        except Exception:
            pass
    return False


# ---------------------------------------------------------------- 低级键盘钩子 API
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


LLKHF_INJECTED = 0x10

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), ctypes.c_void_p, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, WPARAM, LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

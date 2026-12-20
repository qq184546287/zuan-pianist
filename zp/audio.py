# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 本地试听音效：优先系统 MIDI 波表，失败时回退到内置软件合成器。"""
from __future__ import annotations

import ctypes
import math
import threading
import time
from ctypes import wintypes

winmm = ctypes.WinDLL("winmm", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

# ============================================================ MIDI 后端
winmm.midiOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ULONG_PTR, ULONG_PTR, wintypes.UINT]
winmm.midiOutOpen.restype = wintypes.UINT
winmm.midiOutClose.argtypes = [ctypes.c_void_p]
winmm.midiOutClose.restype = wintypes.UINT
winmm.midiOutShortMsg.argtypes = [ctypes.c_void_p, wintypes.DWORD]
winmm.midiOutShortMsg.restype = wintypes.UINT


class MidiSynth:
    """通过 Windows MIDI（GM 钢琴音色）发声，支持复音，几乎不占 CPU。"""

    def __init__(self):
        self._h = ctypes.c_void_p()
        self.ok = False
        try:
            res = winmm.midiOutOpen(ctypes.byref(self._h), 0xFFFFFFFF, 0, 0, 0)  # MIDI_MAPPER
            if res != 0:
                res = winmm.midiOutOpen(ctypes.byref(self._h), 0, 0, 0, 0)
            if res == 0:
                self.ok = True
                self._short(0xC0, 0)            # 通道 0：Acoustic Grand Piano
                self._short(0xB0, 7, 110)       # 主音量
                self._short(0xB0, 10, 64)       # 声像居中
        except Exception:
            self.ok = False

    def _short(self, status: int, d1: int = 0, d2: int = 0):
        if not self.ok:
            return
        try:
            winmm.midiOutShortMsg(self._h, status | (d1 << 8) | (d2 << 16))
        except Exception:
            pass

    def note_on(self, midi: int, velocity: int = 100):
        self._short(0x90, midi, velocity)

    def note_off(self, midi: int):
        self._short(0x80, midi, 0)

    def close(self):
        if self.ok:
            try:
                winmm.midiOutClose(self._h)
            except Exception:
                pass
            self.ok = False


# ============================================================ 软件合成后端（waveOut）
_SR = 44100
_N = 512                 # 每缓冲帧数（约 11.6ms）
_BUFS = 4                # 缓冲个数
_TABLE_BITS = 11
_TABLE_SIZE = 1 << _TABLE_BITS
_TABLE_MASK = _TABLE_SIZE - 1
WHDR_DONE = 0x00000001


class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ULONG_PTR),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ULONG_PTR),
    ]


winmm.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(_WAVEFORMATEX), ULONG_PTR, ULONG_PTR, wintypes.DWORD]
winmm.waveOutOpen.restype = wintypes.UINT
winmm.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
winmm.waveOutPrepareHeader.restype = wintypes.UINT
winmm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
winmm.waveOutWrite.restype = wintypes.UINT
winmm.waveOutReset.argtypes = [ctypes.c_void_p]
winmm.waveOutReset.restype = wintypes.UINT
winmm.waveOutClose.argtypes = [ctypes.c_void_p]
winmm.waveOutClose.restype = wintypes.UINT
winmm.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
winmm.waveOutUnprepareHeader.restype = wintypes.UINT


def _make_table():
    harmonics = ((1, 1.0), (2, 0.48), (3, 0.24), (4, 0.13), (5, 0.07), (6, 0.04), (7, 0.02))
    total = sum(a for _, a in harmonics)
    table = []
    for i in range(_TABLE_SIZE):
        x = 2.0 * math.pi * i / _TABLE_SIZE
        table.append(sum(a * math.sin(h * x) for h, a in harmonics) / total)
    return table


_TABLE = _make_table()


class _Voice:
    __slots__ = ("midi", "phase", "inc", "env", "decay", "released")

    def __init__(self, midi: int):
        freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        self.midi = midi
        self.phase = 0.0
        self.inc = _TABLE_SIZE * freq / _SR
        self.env = 0.85
        self.decay = 0.999972     # 按住时自然衰减
        self.released = False


class SoftSynth:
    """纯标准库软件合成器：波表钢琴音色 + 复音 + waveOut 流式播放（MIDI 不可用时的后备）。"""

    def __init__(self):
        self.ok = False
        self._hwo = ctypes.c_void_p()
        self._lock = threading.Lock()
        self._voices: list[_Voice] = []
        self._running = False
        self._thread = None
        self._bufs = [(ctypes.c_short * _N)() for _ in range(_BUFS)]
        self._hdrs = (_WAVEHDR * _BUFS)()
        try:
            fmt = _WAVEFORMATEX()
            fmt.wFormatTag = 1
            fmt.nChannels = 1
            fmt.nSamplesPerSec = _SR
            fmt.wBitsPerSample = 16
            fmt.nBlockAlign = 2
            fmt.nAvgBytesPerSec = _SR * 2
            fmt.cbSize = 0
            res = winmm.waveOutOpen(ctypes.byref(self._hwo), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)
            if res != 0:
                return
            for i in range(_BUFS):
                hdr = self._hdrs[i]
                hdr.lpData = ctypes.cast(self._bufs[i], ctypes.c_void_p)
                hdr.dwBufferLength = _N * 2
                hdr.dwFlags = 0
                winmm.waveOutPrepareHeader(self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
                hdr.dwFlags |= WHDR_DONE
            self._running = True
            self._thread = threading.Thread(target=self._loop, name="ZPSoftSynth", daemon=True)
            self._thread.start()
            self.ok = True
        except Exception:
            self.ok = False

    # ---- 对外接口
    def note_on(self, midi: int, velocity: int = 100):
        if not self.ok:
            return
        with self._lock:
            self._voices = [v for v in self._voices if v.midi != midi or v.released]
            if len(self._voices) >= 24:
                self._voices.pop(0)
            self._voices.append(_Voice(midi))

    def note_off(self, midi: int):
        with self._lock:
            for v in self._voices:
                if v.midi == midi:
                    v.released = True

    def close(self):
        if not self.ok:
            return
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=0.5)
        try:
            winmm.waveOutReset(self._hwo)
            for i in range(_BUFS):
                winmm.waveOutUnprepareHeader(self._hwo, ctypes.byref(self._hdrs[i]), ctypes.sizeof(_WAVEHDR))
            winmm.waveOutClose(self._hwo)
        except Exception:
            pass
        self.ok = False

    # ---- 内部
    def _loop(self):
        while self._running:
            for i in range(_BUFS):
                hdr = self._hdrs[i]
                if hdr.dwFlags & WHDR_DONE:
                    self._fill(i)
                    hdr.dwFlags &= ~WHDR_DONE
                    hdr.dwBufferLength = _N * 2
                    hdr.dwBytesRecorded = 0
                    winmm.waveOutWrite(self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
            time.sleep(0.003)

    def _fill(self, idx: int):
        buf = self._bufs[idx]
        with self._lock:
            voices = [v for v in self._voices if v.env > 0.0012]
            self._voices = voices
        if not voices:
            ctypes.memset(buf, 0, _N * 2)
            return
        table = _TABLE
        mask = _TABLE_MASK
        out = [0.0] * _N
        for v in voices:
            ph = v.phase
            inc = v.inc
            env = v.env
            dec = 0.997 if v.released else v.decay
            for i in range(_N):
                out[i] += table[int(ph) & mask] * env
                ph += inc
                env *= dec
            v.phase = ph % _TABLE_SIZE
            v.env = env
        scale = 32767.0 * 0.82
        for i in range(_N):
            s = int(out[i] * scale)
            if s > 32767:
                s = 32767
            elif s < -32767:
                s = -32767
            buf[i] = s


# ============================================================ 统一入口
class SoundEngine:
    """统一音效接口；backend 为 'midi' / 'synth' / 'none'。"""

    def __init__(self):
        self.enabled = True
        self.backend = "none"
        self._impl = None
        try:
            m = MidiSynth()
            if m.ok:
                self._impl = m
                self.backend = "midi"
        except Exception:
            pass
        if self._impl is None:
            try:
                s = SoftSynth()
                if s.ok:
                    self._impl = s
                    self.backend = "synth"
            except Exception:
                self._impl = None

    @property
    def available(self) -> bool:
        return self._impl is not None

    def backend_label(self) -> str:
        return {"midi": "系统 MIDI 波表", "synth": "内置合成器", "none": "不可用"}.get(self.backend, "不可用")

    def note_on(self, midi: int, velocity: int = 100):
        if not self.enabled or self._impl is None:
            return
        try:
            self._impl.note_on(midi, velocity)
        except Exception:
            pass

    def note_off(self, midi: int):
        # 即使音效已关闭也要释放，避免关开关时留下挂起的音符
        if self._impl is None:
            return
        try:
            self._impl.note_off(midi)
        except Exception:
            pass

    def close(self):
        if self._impl is not None:
            try:
                self._impl.close()
            except Exception:
                pass
            self._impl = None

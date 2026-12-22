# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 全局键盘映射引擎、录制与回放调度。"""
from __future__ import annotations

import ctypes
import heapq
import queue
import threading
import time
from ctypes import wintypes

from . import keys
from .model import NOTE_SET, note_to_midi


# ============================================================ 回放计划
def build_schedule(events, mapping):
    """把事件序列编译成回放计划。

    参数
    ----
    events : 可迭代的事件字典，至少含 ``t``（秒）与 ``vk``（物理键）；可带 ``notes`` 快照。
             有 ``notes`` 快照时直接使用（录制回放 / 预设歌曲编配），否则按 ``mapping[vk]`` 解析。
    mapping : {物理键 vk: [音名, ...]} —— 乐谱 / 当前映射

    回放时发送的键就是事件本身的物理键 vk（每个按键的输出与原本的按键一致，不做任何替换）；
    本地音由解析出的 notes 决定。

    返回 ``[(相对时间秒, (物理键 vk, ...), (MIDI 音高, ...)), ...]``，已去掉无音事件，
    时间基准归零（第一个可播放事件 t=0），按时间稳定排序。
    """
    parsed = []
    for idx, ev in enumerate(events or ()):
        try:
            t = float(ev.get("t", 0.0))
            vk = int(ev.get("vk", 0))
        except Exception:
            continue
        if not (0 < vk < 256):
            continue
        if t < 0:
            t = 0.0
        notes = ev.get("notes")
        if not notes:
            notes = (mapping or {}).get(vk, ())
        notes = tuple(n for n in notes if n in NOTE_SET)
        if not notes:
            continue
        parsed.append((t, idx, vk, notes))
    if not parsed:
        return []
    parsed.sort(key=lambda x: (x[0], x[1]))
    t0 = parsed[0][0]
    plan = []
    for t, _idx, vk, notes in parsed:
        midis = tuple(note_to_midi(n) for n in notes)
        plan.append((round(t - t0, 4), (vk,), midis))
    return plan


# ============================================================ 回放线程
class Playback:
    """按时间线回放回放计划；可随时停止。音频与按键注入在独立线程中执行。"""

    def __init__(self, engine, send_fn=None, hold_ms: float = 28.0):
        self.engine = engine
        self._send = send_fn or keys.send_keys
        self.hold = max(0.005, hold_ms / 1000.0)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def is_playing(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    def start(self, schedule, speed: float = 1.0) -> bool:
        if self.is_playing():
            return False
        if not schedule:
            return False
        speed = max(0.1, min(4.0, float(speed or 1.0)))
        plan = [(t / speed, outs, midis) for (t, outs, midis) in schedule]
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(plan,), name="ZPPlayback", daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()

    def join(self, timeout: float = 1.0):
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)

    # ---- 内部
    def _sound(self, midis, on: bool):
        snd = getattr(self.engine, "sound", None)
        if snd is None or not getattr(self.engine, "local_sound", True):
            return
        for m in midis:
            try:
                if on:
                    snd.note_on(m)
                else:
                    snd.note_off(m)
            except Exception:
                pass

    def _wait_until(self, target: float) -> bool:
        """等待到 perf_counter 的 target；被 stop 时返回 False。"""
        while True:
            if self._stop.is_set():
                return False
            rem = target - time.perf_counter()
            if rem <= 0:
                return True
            if rem > 0.003:
                time.sleep(min(rem - 0.0015, 0.02))
            # 最后 3ms 自旋，保证节拍精度

    def _run(self, plan):
        eng = self.engine
        eng.set_playback_active(True)
        heap = []  # (release_time, seq, keys, midis)
        seq = 0
        idx = 0
        n = len(plan)
        start = time.perf_counter()
        try:
            while True:
                if self._stop.is_set():
                    break
                t_ev = plan[idx][0] if idx < n else None
                t_rel = heap[0][0] if heap else None
                if t_ev is None and t_rel is None:
                    break
                if t_ev is not None and (t_rel is None or t_ev <= t_rel):
                    if not self._wait_until(start + t_ev):
                        break
                    _t, down_keys, midis = plan[idx]
                    idx += 1
                    if down_keys:
                        self._send(down_keys, False)
                    self._sound(midis, True)
                    heapq.heappush(heap, (time.perf_counter() - start + self.hold, seq, down_keys, midis))
                    seq += 1
                else:
                    rel_t, _s, down_keys, midis = heap[0]
                    if not self._wait_until(start + rel_t):
                        break
                    heapq.heappop(heap)
                    if down_keys:
                        self._send(down_keys, True)
                    still = set()
                    for e in heap:
                        still.update(e[3])
                    for m in midis:
                        if m not in still:
                            self._sound((m,), False)
        except Exception:
            pass
        finally:
            # 停止 / 结束时释放所有尚未抬起的按键与音符
            while heap:
                _rel, _s, down_keys, midis = heapq.heappop(heap)
                try:
                    if down_keys:
                        self._send(down_keys, True)
                    self._sound(midis, False)
                except Exception:
                    pass
            eng.set_playback_active(False)
            self._thread = None
            try:
                eng.q.put(("playback_done",))
            except Exception:
                pass


# ============================================================ 键盘引擎
class Engine:
    """全局低级键盘钩子 + 映射 + 录制状态机。

    ``handle(vk, is_up, injected)`` 是纯决策函数（钩子线程调用，也可直接单测）：
    返回 True 表示吞掉该物理按键事件，False 表示放行。
    正常运行时一律放行（保留按键原本功能），仅在按键捕获时临时吞掉被按下的键。
    程序**不替换、不额外注入任何按键**：每个按键的输出与原本的按键一致。
    """

    def __init__(self, sound=None, clock=None, mod_down=None, event_queue=None):
        self.sound = sound
        self._clock = clock or time.perf_counter
        self._mod_down = mod_down or keys.combo_mod_down
        self.q: queue.Queue = event_queue if event_queue is not None else queue.Queue()

        # 运行状态（GUI 线程与钩子线程共享，简单赋值在 GIL 下是原子的）
        self.enabled = False
        self.playback_active = False
        self.practice_active = False   # 练习模式：上报每次物理按键（("practice_key", vk)）
        self.recording = False
        self.local_sound = True
        self.capture = None            # None | ("phys",)

        # 绑定快照（整体替换引用，钩子线程读取无需加锁）
        self._phys: list[tuple[str, ...]] = [()] * 256

        self._rec_base = 0.0
        self._pressed: set[int] = set()           # 当前按下的物理键（用于屏蔽自动重复）
        self._active_notes: dict[int, tuple[str, ...]] = {}   # 物理键 -> 正在发声的音
        self._capture_swallow_up: set[int] = set()

        # 钩子线程
        self._hook = None
        self._hook_thread: threading.Thread | None = None
        self._hook_ready = threading.Event()
        self._hook_tid = 0
        self._hook_cb = None

    # ---------------------------------------------------------- 绑定与状态
    def update_bindings(self, mapping):
        arr: list[tuple[str, ...]] = [()] * 256
        for vk, notes in (mapping or {}).items():
            try:
                vk = int(vk)
            except Exception:
                continue
            if 0 < vk < 256:
                clean = tuple(n for n in (notes or ()) if n in NOTE_SET)
                if clean:
                    arr[vk] = clean
        self._phys = arr

    def set_enabled(self, value: bool):
        self.enabled = bool(value)

    def toggle_enabled(self) -> bool:
        self.enabled = not self.enabled
        return self.enabled

    def set_playback_active(self, value: bool):
        self.playback_active = bool(value)

    def set_practice_active(self, value: bool):
        self.practice_active = bool(value)

    def set_capture(self, capture):
        """capture 为 None / ("phys",)。"""
        self.capture = capture
        if capture is None:
            self._capture_swallow_up.clear()

    def start_recording(self):
        self._rec_base = self._clock()
        self.recording = True

    def stop_recording(self):
        self.recording = False

    # ---------------------------------------------------------- 发声
    def _sound_notes(self, notes, on: bool):
        snd = self.sound
        if snd is None or not self.local_sound:
            return
        for n in notes:
            try:
                if on:
                    snd.note_on(note_to_midi(n))
                else:
                    snd.note_off(note_to_midi(n))
            except Exception:
                pass

    # ---------------------------------------------------------- 核心决策
    def handle(self, vk: int, is_up: bool, injected: bool = False) -> bool:
        """处理一次物理按键事件；返回 True 表示吞掉该事件。

        正常运行时**从不吞键**：原按键照常传给当前窗口（保留按键原本的功能，输出与原本按键一致）。
        已映射按键在「按下」时只叠加触发本地音与录制，**不发送、不替换任何按键**。
        只有按键捕获（添加物理键映射）期间，才会临时吞掉被按下的键。
        """
        if injected or vk <= 0 or vk > 255:
            return False

        # ---------- 捕获模式（模态：等待玩家按下要绑定的键；仅此时吞键）
        cap = self.capture
        if cap is not None:
            if is_up:
                self._pressed.discard(vk)
                if vk in self._capture_swallow_up:
                    self._capture_swallow_up.discard(vk)
                    return True
                return False
            if vk in keys.MODIFIER_VKS:
                self._pressed.add(vk)
                return False
            self._capture_swallow_up.add(vk)
            self._pressed.add(vk)
            if vk == keys.VK_ESCAPE:
                self.capture = None
                self.q.put(("capture_cancelled",))
                return True
            if vk in keys.RESERVED_VKS:
                return True  # 捕获时忽略 F8 / F9
            self.capture = None
            self.q.put(("capture_phys", vk))
            return True

        # 捕获结束时对应的抬起事件也要吞掉（避免目标窗口收到“无按下”的抬键）
        if is_up and vk in self._capture_swallow_up:
            self._capture_swallow_up.discard(vk)
            self._pressed.discard(vk)
            return True

        # ---------- F8：切换启用 / 旁路（不吞键，F8 本身照常传给当前窗口）
        if vk == keys.VK_F8:
            if not is_up:
                if vk not in self._pressed:
                    self._pressed.add(vk)
                    self.enabled = not self.enabled
                    self.q.put(("enabled", self.enabled))
            else:
                self._pressed.discard(vk)
            return False

        # ---------- 回放 / 练习期间：F9 / Esc 请求停止（同样不吞键，照常传递）
        if (self.playback_active or self.practice_active) and vk in (keys.VK_F9, keys.VK_ESCAPE):
            if not is_up:
                if vk not in self._pressed:
                    self._pressed.add(vk)
                    self.q.put(("stop_playback",))
            else:
                self._pressed.discard(vk)
            return False

        # ---------- 抬起：释放本地音；原按键照常放行
        if is_up:
            self._pressed.discard(vk)
            notes = self._active_notes.pop(vk, None)
            if notes is not None:
                self._sound_notes(notes, False)
            return False

        # ---------- 按下：原按键始终放行，满足条件时叠加触发钢琴音
        was_down = vk in self._pressed
        self._pressed.add(vk)
        if self.playback_active:
            return False
        if was_down:
            return False  # 自动重复：原按键照常重复，钢琴音不重复触发
        if self._mod_down():
            return False  # Ctrl / Alt / Win 组合键不触发映射（按键本身照常生效）
        if self.practice_active:
            # 练习模式：把每一次物理按键上报给界面判定（无论是否已映射 / 是否开启本地音效）
            self.q.put(("practice_key", vk))
        if not self.enabled:
            return False
        notes = self._phys[vk]
        if not notes:
            return False

        # 只叠加本地音与录制：不注入任何按键，输出 = 物理键本身
        self._sound_notes(notes, True)
        self._active_notes[vk] = tuple(notes)
        if self.recording:
            t = self._clock() - self._rec_base
            self.q.put(("record", round(t, 4), vk, tuple(notes)))
        return False

    # ---------------------------------------------------------- 钩子线程
    def start_hook(self) -> bool:
        if self._hook_thread is not None and self._hook_thread.is_alive():
            return True
        self._hook_ready.clear()
        self._hook_thread = threading.Thread(target=self._hook_main, name="ZPHook", daemon=True)
        self._hook_thread.start()
        self._hook_ready.wait(2.0)
        return self._hook is not None

    def _hook_main(self):
        self._hook_tid = int(keys.kernel32.GetCurrentThreadId())
        self._hook_cb = keys.HOOKPROC(self._hook_proc)
        hmod = keys.kernel32.GetModuleHandleW(None)
        self._hook = keys.user32.SetWindowsHookExW(keys.WH_KEYBOARD_LL, self._hook_cb, hmod, 0)
        if not self._hook:
            err = ctypes.get_last_error()
            self.q.put(("hook_error", int(err)))
            self._hook_ready.set()
            return
        self.q.put(("hook_ready",))
        self._hook_ready.set()
        msg = wintypes.MSG()
        try:
            while True:
                r = keys.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
                keys.user32.TranslateMessage(ctypes.byref(msg))
                keys.user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            try:
                keys.user32.UnhookWindowsHookEx(self._hook)
            except Exception:
                pass
            self._hook = None

    def _hook_proc(self, code, wparam, lparam):
        if code < 0:
            return keys.user32.CallNextHookEx(None, code, wparam, lparam)
        try:
            kb = ctypes.cast(lparam, ctypes.POINTER(keys.KBDLLHOOKSTRUCT)).contents
            injected = bool(kb.flags & keys.LLKHF_INJECTED)
            is_up = wparam in (keys.WM_KEYUP, keys.WM_SYSKEYUP)
            if self.handle(int(kb.vkCode), is_up, injected):
                return 1
        except Exception:
            pass
        return keys.user32.CallNextHookEx(None, code, wparam, lparam)

    # ---------------------------------------------------------- 释放与关闭
    def release_all(self):
        """释放所有正在发声的音符（关闭 / 出错恢复时调用）。不涉及任何按键注入。"""
        for vk, notes in list(self._active_notes.items()):
            try:
                self._sound_notes(notes, False)
            except Exception:
                pass
        self._active_notes.clear()
        self._pressed.clear()
        self._capture_swallow_up.clear()

    def shutdown(self):
        self.recording = False
        self.playback_active = False
        self.practice_active = False
        self.capture = None
        tid = self._hook_tid
        if tid:
            try:
                keys.user32.PostThreadMessageW(tid, keys.WM_QUIT, 0, 0)
            except Exception:
                pass
        t = self._hook_thread
        if t is not None and t.is_alive():
            t.join(timeout=1.0)
        self._hook_thread = None
        self._hook_tid = 0
        self.release_all()

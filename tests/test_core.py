# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 核心逻辑单元测试（不依赖图形界面）。

运行： .venv\\Scripts\\python.exe -m unittest tests.test_core -v
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

_TEST_TMP_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_test_tmp")
os.makedirs(_TEST_TMP_BASE, exist_ok=True)
tempfile.tempdir = _TEST_TMP_BASE
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from zp import keys  # noqa: E402
from zp import score as score_mod  # noqa: E402
from zp.engine import Engine, Playback, build_schedule  # noqa: E402
from zp.model import (  # noqa: E402
    CHORD_BY_LABEL, CHORD_PRESETS, NOTES, default_mapping, match_chord, note_to_midi, notes_label,
)

A = 0x41
B = 0x42
K = 0x4B
Z = 0x5A
X = 0x58
C = 0x43
D = 0x44
E = 0x45
F = 0x46
G = 0x47
V = 0x56


class FakeSound:
    def __init__(self):
        self.on = []
        self.off = []
        self.events = []

    def note_on(self, m, vel=100):
        self.on.append(m)
        self.events.append(("on", m))

    def note_off(self, m):
        self.off.append(m)
        self.events.append(("off", m))


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


class TestModelAndKeys(unittest.TestCase):
    def test_notes(self):
        self.assertEqual(len(NOTES), 21)
        self.assertEqual(note_to_midi("C3"), 48)
        self.assertEqual(note_to_midi("C4"), 60)
        self.assertEqual(note_to_midi("B5"), 83)
        self.assertEqual(notes_label([]), "未选音")
        self.assertEqual(notes_label(["C4", "E4"]), "C4 · E4")

    def test_default_layout(self):
        m = default_mapping()
        self.assertEqual(m[ord("Z")], ["C3"])
        self.assertEqual(m[ord("U")], ["B5"])
        self.assertEqual(m[0x20], ["C4", "E4", "G4"])
        for vk in m:
            self.assertTrue(keys.is_valid_mapping_key(vk))
        self.assertFalse(hasattr(score_mod, "parse_outputs"))
        self.assertFalse(hasattr(score_mod, "outputs_to_dict"))

    def test_key_names_and_validity(self):
        self.assertEqual(keys.vk_name(0x41), "A")
        self.assertEqual(keys.vk_name(0x20), "空格")
        self.assertEqual(keys.vk_name(0x25), "←")
        self.assertEqual(keys.vk_name(0x7B), "F12")
        self.assertEqual(keys.vk_name(0xFE), "VK_FE")
        self.assertFalse(keys.is_valid_mapping_key(0x1B))   # Esc
        self.assertFalse(keys.is_valid_mapping_key(0x77))   # F8
        self.assertFalse(keys.is_valid_mapping_key(0x78))   # F9
        self.assertFalse(keys.is_valid_mapping_key(0xA2))   # LCtrl
        self.assertFalse(keys.is_valid_mapping_key(0x10))   # Shift
        self.assertFalse(keys.is_valid_mapping_key(0x5B))   # LWin
        self.assertTrue(keys.is_valid_mapping_key(0x20))    # 空格允许
        self.assertTrue(keys.is_valid_mapping_key(0x7A))    # F11 允许
        self.assertFalse(hasattr(keys, "is_valid_output_key"))

    def test_chord_presets(self):
        self.assertGreaterEqual(len(CHORD_PRESETS), 20)
        labels = [label for label, _notes in CHORD_PRESETS]
        self.assertEqual(len(labels), len(set(labels)), "和弦标签不能重复")
        note_set = set(NOTES)
        for label, notes in CHORD_PRESETS:
            self.assertIn(label, CHORD_BY_LABEL)
            self.assertIn(len(notes), (3, 4), label)
            self.assertTrue(set(notes) <= note_set, label)
            # 和弦音在 21 键音阶内按从低到高排列
            self.assertEqual(list(notes), sorted(notes, key=NOTES.index), label)
            self.assertEqual(match_chord(list(notes)), label)
        self.assertEqual(CHORD_BY_LABEL["C4 大三和弦 · C4 E4 G4"], ("C4", "E4", "G4"))
        self.assertEqual(CHORD_BY_LABEL["G3 属七和弦 · G3 B3 D4 F4"], ("G3", "B3", "D4", "F4"))
        self.assertEqual(CHORD_BY_LABEL["B3 减三和弦 · B3 D4 F4"], ("B3", "D4", "F4"))
        self.assertIsNone(match_chord(["C4", "E4"]))
        self.assertIsNone(match_chord([]))
        self.assertIsNone(match_chord(["C3", "E4", "G4"]))


class TestEngineHandle(unittest.TestCase):
    """核心决策：正常运行时原按键一律放行（透传），已映射键只叠加本地音与录制，不注入 / 不替换任何按键。"""

    def setUp(self):
        self.sent = []
        self.sound = FakeSound()
        self.clock = FakeClock(100.0)
        self.mod_down = False
        self.engine = Engine(
            sound=self.sound,
            clock=self.clock,
            mod_down=lambda: self.mod_down,
        )
        self.engine.update_bindings({A: ["C4", "E4"], B: ["D4"], 0x20: ["C4", "E4", "G4"]})
        self.engine.set_enabled(True)

    def test_one_key_many_notes_passthrough(self):
        # 返回 False = 不吞键，原按键照常传给目标窗口；输出即原按键，不额外发送任何按键
        self.assertFalse(self.engine.handle(A, False))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [60, 64])               # 本地音叠加
        # 自动重复：原按键照常重复，但钢琴音不重复触发
        self.assertFalse(self.engine.handle(A, False))
        self.assertEqual(self.sound.on, [60, 64])
        self.assertFalse(self.engine.handle(A, True))           # 抬起也放行，并释放本地音
        self.assertEqual(self.sound.off, [60, 64])
        self.assertEqual(self.engine._active_notes, {})

    def test_output_always_equals_original_key(self):
        # 无论映射 1 对 1、1 对多还是映射到别的音，都不会注入任何按键
        self.engine.update_bindings({A: ["C4"]})
        self.assertFalse(self.engine.handle(A, False))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [60])
        self.assertFalse(self.engine.handle(A, True))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.off, [60])
        self.sound.on.clear(); self.sound.off.clear()
        self.engine.update_bindings({A: ["C4", "E4"]})
        self.assertFalse(self.engine.handle(A, False))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [60, 64])
        self.assertFalse(self.engine.handle(A, True))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.off, [60, 64])

    def test_chord_no_injection(self):
        self.assertFalse(self.engine.handle(0x20, False))       # 空格：原空格照常输入
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [60, 64, 67])           # 本地叠加和弦
        self.assertFalse(self.engine.handle(0x20, True))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.off, [60, 64, 67])

    def test_unmapped_and_disabled(self):
        self.assertFalse(self.engine.handle(K, False))
        self.assertFalse(self.engine.handle(K, True))
        self.engine.set_enabled(False)
        self.assertFalse(self.engine.handle(A, False))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [])
        self.engine.handle(A, True)

    def test_injected_ignored(self):
        self.assertFalse(self.engine.handle(A, False, injected=True))
        self.assertFalse(self.engine.handle(A, True, injected=True))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [])

    def test_modifier_combo_passthrough_without_trigger(self):
        self.mod_down = True
        self.assertFalse(self.engine.handle(A, False))
        self.assertFalse(self.engine.handle(A, True))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [])

    def test_f8_toggle_no_swallow_and_no_repeat(self):
        self.engine.set_enabled(False)
        self.assertFalse(self.engine.handle(keys.VK_F8, False))   # F8 本身照常传给目标窗口
        self.assertTrue(self.engine.enabled)
        self.assertEqual(drain(self.engine.q), [("enabled", True)])
        self.assertFalse(self.engine.handle(keys.VK_F8, False))   # 按住重复不再次切换
        self.assertTrue(self.engine.enabled)
        self.assertEqual(drain(self.engine.q), [])
        self.assertFalse(self.engine.handle(keys.VK_F8, True))
        self.assertFalse(self.engine.handle(keys.VK_F8, False))
        self.assertFalse(self.engine.enabled)
        self.assertEqual(drain(self.engine.q), [("enabled", False)])

    def test_recording_uses_clock(self):
        self.clock.t = 100.0
        self.engine.start_recording()
        self.clock.t = 100.5
        self.assertFalse(self.engine.handle(A, False))
        self.clock.t = 100.75
        self.assertFalse(self.engine.handle(A, False))   # 重复按下不记录
        self.clock.t = 100.9
        self.assertFalse(self.engine.handle(B, False))
        msgs = drain(self.engine.q)
        self.assertEqual(msgs[0], ("record", 0.5, A, ("C4", "E4")))
        self.assertEqual(msgs[1], ("record", 0.9, B, ("D4",)))
        self.assertEqual(len(msgs), 2)
        self.engine.handle(A, True)
        self.engine.stop_recording()
        self.clock.t = 101.5
        self.engine.handle(B, True)
        self.engine.handle(B, False)
        self.assertEqual(drain(self.engine.q), [])

    def test_recording_still_records_without_injection(self):
        # 不注入任何按键，但本地音与录制照常
        self.engine.update_bindings({A: ["C4"]})
        self.engine.start_recording()
        self.clock.t = 101.25
        self.assertFalse(self.engine.handle(A, False))
        self.assertEqual(self.sent, [])
        self.assertEqual(drain(self.engine.q), [("record", 1.25, A, ("C4",))])

    def test_recording_not_when_disabled_or_passthrough(self):
        self.engine.start_recording()
        self.clock.t = 101.0
        self.engine.handle(K, False)     # 未映射
        self.mod_down = True
        self.engine.handle(A, False)     # 组合键不触发
        self.assertEqual(drain(self.engine.q), [])
        self.engine.handle(A, True)

    def test_capture_phys(self):
        self.engine.set_capture(("phys",))
        self.assertTrue(self.engine.handle(K, False))     # 捕获时临时吞键
        self.assertIsNone(self.engine.capture)
        self.assertEqual(drain(self.engine.q), [("capture_phys", K)])
        self.assertTrue(self.engine.handle(K, True))      # 抬起也被吞
        self.assertFalse(self.engine.handle(K, False))    # 捕获结束后恢复普通放行

    def test_capture_esc_cancel_and_modifier_pass(self):
        self.engine.set_capture(("phys",))
        self.assertFalse(self.engine.handle(0xA0, False))  # LShift 放行、不打断
        self.assertIsNotNone(self.engine.capture)
        self.engine.handle(0xA0, True)
        self.assertTrue(self.engine.handle(0x1B, False))   # Esc 取消
        self.assertIsNone(self.engine.capture)
        self.assertTrue(self.engine.handle(0x1B, True))
        self.assertEqual(drain(self.engine.q), [("capture_cancelled",)])

    def test_capture_ignores_reserved(self):
        self.engine.set_capture(("phys",))
        self.assertTrue(self.engine.handle(keys.VK_F8, False))
        self.assertIsNotNone(self.engine.capture)
        self.assertEqual(self.engine.enabled, True)
        self.assertTrue(self.engine.handle(keys.VK_F8, True))
        self.assertTrue(self.engine.handle(keys.VK_F9, False))
        self.assertTrue(self.engine.handle(keys.VK_F9, True))
        self.assertIsNotNone(self.engine.capture)
        self.assertTrue(self.engine.handle(K, False))
        self.assertEqual(drain(self.engine.q), [("capture_phys", K)])

    def test_playback_active_passthrough_and_stop_keys(self):
        self.engine.set_playback_active(True)
        self.assertFalse(self.engine.handle(A, False))    # 回放中物理键照常放行，不触发映射
        self.assertFalse(self.engine.handle(A, True))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [])
        # 回放中 F9 / Esc 请求停止，但同样不吞键
        self.assertFalse(self.engine.handle(keys.VK_F9, False))
        self.assertFalse(self.engine.handle(keys.VK_ESCAPE, False))
        self.assertEqual(drain(self.engine.q), [("stop_playback",), ("stop_playback",)])
        self.assertFalse(self.engine.handle(keys.VK_F9, True))
        self.assertFalse(self.engine.handle(keys.VK_ESCAPE, True))
        self.engine.set_playback_active(False)
        self.assertEqual(self.engine._pressed, set())
        self.assertFalse(self.engine.handle(keys.VK_F9, False))   # 非回放时 F9 是普通按键
        self.assertFalse(self.engine.handle(keys.VK_ESCAPE, False))
        self.assertEqual(drain(self.engine.q), [])
        self.engine.handle(keys.VK_F9, True)
        self.engine.handle(keys.VK_ESCAPE, True)
        self.sound.on.clear()
        self.assertFalse(self.engine.handle(A, False))            # 回放结束后映射恢复
        self.assertEqual(self.sent, [])
        self.assertEqual(self.sound.on, [60, 64])
        self.engine.handle(A, True)

    def test_release_all(self):
        self.engine.handle(A, False)
        self.engine.handle(B, False)
        self.engine.release_all()
        self.assertEqual(self.sound.off, [60, 64, 62])
        self.assertEqual(self.engine._active_notes, {})
        self.assertEqual(self.engine._pressed, set())
        self.assertEqual(self.sent, [])
        self.engine.handle(A, True)
        self.assertEqual(self.sent, [])

    def test_every_key_sends_nothing(self):
        # 所有映射都只叠加本地音：不发送、不替换任何按键
        self.engine.update_bindings(default_mapping())
        for vk in list(default_mapping().keys()):
            self.assertFalse(self.engine.handle(vk, False))
            self.assertFalse(self.engine.handle(vk, True))
        self.assertEqual(self.sent, [])
        self.assertTrue(self.sound.on)
        self.assertEqual(self.sound.on, self.sound.off)


class TestBuildSchedule(unittest.TestCase):
    def test_record_events_snapshot_and_original_keys(self):
        events = [
            {"t": 5.0, "vk": K},                            # 无快照、mapping 无 K：跳过，不计入时间基准
            {"t": 5.2, "vk": A, "notes": ("C4", "E4")},
            {"t": 5.1, "vk": B, "notes": ("D4", "C4")},     # 排序后最先，作为时间零点
            {"t": 5.3, "vk": A, "notes": ("C4",)},
        ]
        mapping = {A: ["G4"], B: ["D4"]}  # 快照优先，不受 mapping 影响
        plan = build_schedule(events, mapping)
        self.assertEqual(plan[0], (0.0, (B,), (note_to_midi("D4"), note_to_midi("C4"))))
        self.assertEqual(plan[1], (0.1, (A,), (60, 64)))
        self.assertEqual(plan[2], (0.2, (A,), (60,)))
        self.assertEqual(len(plan), 3)

    def test_score_events_use_mapping_and_send_original_key(self):
        events = [{"t": 0.0, "vk": A}, {"t": 0.25, "vk": B}, {"t": 0.5, "vk": 0x5A}]
        mapping = {A: ["C4", "E4"], B: ["G4"]}   # Z 未映射 -> 跳过
        plan = build_schedule(events, mapping)
        self.assertEqual(plan, [(0.0, (A,), (60, 64)), (0.25, (B,), (67,))])

    def test_empty(self):
        self.assertEqual(build_schedule([], {}), [])
        self.assertEqual(build_schedule([{"t": 1, "vk": A}], {}), [])
        self.assertEqual(build_schedule(None, None), [])


class TestPlaybackThread(unittest.TestCase):
    def _engine(self):
        sent = []
        sound = FakeSound()

        def send(vks, up=False):
            sent.append((time.perf_counter(), tuple(vks), up))
            return len(vks)

        eng = Engine(sound=sound, mod_down=lambda: False)
        return eng, sent, sound

    def test_playback_order_and_release(self):
        eng, sent, sound = self._engine()
        plan = [(0.0, (Z,), (60,)), (0.09, (X,), (64,))]
        pb = Playback(eng, send_fn=lambda vks, up=False: sent.append((time.perf_counter(), tuple(vks), up)) or len(vks), hold_ms=20)
        self.assertTrue(pb.start(plan, speed=1.0))
        self.assertFalse(pb.start(plan, speed=1.0))  # 正在播放时拒绝重复启动
        msg = eng.q.get(timeout=2.0)
        self.assertEqual(msg, ("playback_done",))
        self.assertFalse(eng.playback_active)
        # 顺序：Z down, Z up, X down, X up（按时间）
        self.assertEqual([(v, up) for _, v, up in sent], [((Z,), False), ((Z,), True), ((X,), False), ((X,), True)])
        t0 = sent[0][0]
        self.assertGreaterEqual(sent[2][0] - t0, 0.075)
        self.assertLess(sent[2][0] - t0, 0.3)
        self.assertEqual(sound.events, [("on", 60), ("off", 60), ("on", 64), ("off", 64)])

    def test_speed_scaling(self):
        eng, sent, _sound = self._engine()
        plan = [(0.0, (Z,), (60,)), (0.10, (X,), (64,))]
        pb = Playback(eng, send_fn=lambda vks, up=False: sent.append((time.perf_counter(), tuple(vks), up)) or len(vks), hold_ms=10)
        pb.start(plan, speed=2.0)
        self.assertEqual(eng.q.get(timeout=2.0), ("playback_done",))
        gap = sent[2][0] - sent[0][0]
        self.assertGreaterEqual(gap, 0.035)
        self.assertLess(gap, 0.2)

    def test_stop_releases_pending_keys(self):
        eng, sent, _sound = self._engine()
        plan = [(0.0, (Z, X), (60, 64)), (0.5, (C,), (67,)), (1.0, (D,), (69,))]
        pb = Playback(eng, send_fn=lambda vks, up=False: sent.append((time.perf_counter(), tuple(vks), up)) or len(vks), hold_ms=400)
        pb.start(plan, speed=1.0)
        time.sleep(0.08)
        pb.stop()
        self.assertEqual(eng.q.get(timeout=2.0), ("playback_done",))
        self.assertFalse(pb.is_playing())
        self.assertFalse(eng.playback_active)
        downs = [v for _, v, up in sent if not up]
        ups = [v for _, v, up in sent if up]
        self.assertEqual(downs, [(Z, X)])
        self.assertEqual(ups, [(Z, X)])
        self.assertEqual(_sound.events, [("on", 60), ("on", 64), ("off", 60), ("off", 64)])

    def test_empty_schedule_rejected(self):
        eng, _sent, _sound = self._engine()
        pb = Playback(eng)
        self.assertFalse(pb.start([], 1.0))


class TestScoreIO(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zptest_")
        self.path = os.path.join(self.tmp, "sub", "测试乐谱.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip(self):
        mapping = {A: ["C4", "E4"], B: ["D4"], 0x20: ["C4", "E4", "G4"]}
        events = [
            {"t": 10.0, "vk": A, "notes": ("C4", "E4")},
            {"t": 10.25, "vk": B, "notes": ("D4",)},
            {"t": 10.5, "vk": A, "notes": ("C4", "E4")},
            {"t": 10.75, "vk": 0x20, "notes": ("C4", "E4", "G4")},
        ]
        n = score_mod.save_score(self.path, "小星星", mapping, events)
        self.assertEqual(n, 4)
        self.assertTrue(os.path.exists(self.path))
        # 原始文件内容检查
        with open(self.path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["format"], score_mod.FORMAT)
        self.assertEqual(raw["name"], "小星星")
        self.assertEqual(raw["events"][0], {"t": 0.0, "vk": A, "key": "A"})
        self.assertEqual(raw["events"][1]["t"], 0.25)
        self.assertNotIn("notes", raw["events"][0])       # 序列里不存快照，回放按乐谱映射解析
        self.assertNotIn("outputs", raw)                  # 已移除输出键替换功能：不再写 outputs
        self.assertEqual(raw["mapping"], [
            {"vk": 0x20, "key": "空格", "notes": ["C4", "E4", "G4"]},
            {"vk": A, "key": "A", "notes": ["C4", "E4"]},
            {"vk": B, "key": "B", "notes": ["D4"]},
        ])
        # 读回：不存在 outputs 字段
        sc = score_mod.load_score(self.path)
        self.assertEqual(sc.name, "小星星")
        self.assertEqual(sc.mapping, mapping)
        self.assertFalse(hasattr(sc, "outputs"))
        self.assertEqual(sc.events, [{"t": 0.0, "vk": A}, {"t": 0.25, "vk": B}, {"t": 0.5, "vk": A}, {"t": 0.75, "vk": 0x20}])
        self.assertAlmostEqual(sc.duration, 0.75)
        plan = sc.schedule()
        self.assertEqual(len(plan), 4)
        # 每个事件发送的按键就是事件本身的物理键（不替换输出）
        self.assertEqual([p[1] for p in plan], [(A,), (B,), (A,), (0x20,)])
        self.assertEqual(plan[0][2], (note_to_midi("C4"), note_to_midi("E4")))
        self.assertEqual(plan[3][2], (note_to_midi("C4"), note_to_midi("E4"), note_to_midi("G4")))

    def test_events_sorted_and_normalized(self):
        events = [{"t": 3.0, "vk": B}, {"t": 1.0, "vk": A}, {"t": 2.0, "vk": A}]
        score_mod.save_score(self.path, "", {A: ["C4"], B: ["D4"]}, events)
        sc = score_mod.load_score(self.path)
        self.assertEqual(sc.events, [{"t": 0.0, "vk": A}, {"t": 1.0, "vk": A}, {"t": 2.0, "vk": B}])

    def test_legacy_outputs_field_ignored(self):
        # 旧版乐谱里的 outputs 字段被忽略：加载成功，回放仍发送原始按键
        data = {
            "format": score_mod.FORMAT, "version": 1, "name": "旧谱",
            "mapping": {str(A): ["C4"]},
            "outputs": {"C4": 0x31},
            "events": [{"t": 0, "vk": A}],
        }
        p = os.path.join(self.tmp, "old.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f)
        sc = score_mod.load_score(p)
        self.assertFalse(hasattr(sc, "outputs"))
        plan = sc.schedule()
        self.assertEqual(plan, [(0.0, (A,), (60,))])

    def test_invalid_files(self):
        cases = {
            "bad.json": "{not json",
            "wrong.json": json.dumps({"format": "other", "version": 1}),
            "nofmt.json": json.dumps({"foo": 1}),
            "high.json": json.dumps({"format": score_mod.FORMAT, "version": 99, "mapping": [], "events": []}),
            "nomap.json": json.dumps({"format": score_mod.FORMAT, "version": 1, "events": []}),
            "emptymap.json": json.dumps({"format": score_mod.FORMAT, "version": 1, "mapping": [{"vk": 0x1B, "notes": ["C4"]}], "events": []}),
            "badevents.json": json.dumps({"format": score_mod.FORMAT, "version": 1, "mapping": [{"vk": A, "notes": ["C4"]}], "events": "oops"}),
            "list.json": "[1,2,3]",
        }
        for fn, content in cases.items():
            p = os.path.join(self.tmp, fn)
            with open(p, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(score_mod.ScoreError, msg=fn):
                score_mod.load_score(p)
        with self.assertRaises(score_mod.ScoreError):
            score_mod.load_score(os.path.join(self.tmp, "missing.json"))

    def test_parse_mapping_variants(self):
        m = score_mod.parse_mapping([
            {"vk": A, "notes": ["C4", "C4", "X9", 5]},
            {"key": "B", "notes": ["D4"]},
            {"key": "Esc", "notes": ["C4"]},       # 保留键丢弃
            {"vk": 0xA2, "notes": ["C4"]},         # 修饰键丢弃
            {"vk": 300, "notes": ["C4"]},          # 越界丢弃
            {"vk": A, "notes": []},                # 空音 丢弃
            "junk",
        ])
        self.assertEqual(m, {A: ["C4"], B: ["D4"]})
        m2 = score_mod.parse_mapping({"65": ["C4"], "66": "D4", "67": ["NOPE"], "junk": ["C4"]})
        self.assertEqual(m2, {65: ["C4"], 66: ["D4"]})
        with self.assertRaises(score_mod.ScoreError):
            score_mod.parse_mapping("oops")


class TestTextDisplay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zptxt_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_text_from_events_letters_numbers_symbols_and_enter(self):
        evs = [{"t": i * 0.1, "vk": vk} for i, vk in enumerate(score_mod.text_to_vks("hello world\nthis is true music"))]
        self.assertEqual(score_mod.text_from_events(evs), "hello world\nthis is true music")
        # 字母大写输入也显示为小写；数字（主键盘 + 小键盘）与符号保留
        mixed = [{"vk": ord("H")}, {"vk": ord("I")}, {"vk": 0x31}, {"vk": 0x42},
                 {"vk": 0xBA}, {"vk": 0xBB}, {"vk": 0xBC}, {"vk": 0xBD}, {"vk": 0xBE},
                 {"vk": 0xBF}, {"vk": 0xC0}, {"vk": 0xDB}, {"vk": 0xDC}, {"vk": 0xDD},
                 {"vk": 0xDE}, {"vk": 0x0D}, {"vk": 0x20}]
        self.assertEqual(score_mod.text_from_events(mixed), "hi1b;=,-./`[\\]'\n ")
        # 方向键、功能键、修饰键、Tab、退格等不显示
        noise = [{"vk": 0x7B}, {"vk": 0x25}, {"vk": 0xA0}, {"vk": 0x09}, {"vk": 0x08},
                 {"vk": 0x41}, {"vk": 0x0D}, {"vk": 0x42}]
        self.assertEqual(score_mod.text_from_events(noise), "a\nb")
        self.assertEqual(score_mod.text_from_events([]), "")
        self.assertEqual(score_mod.vk_to_text_char(0x7B), "")
        self.assertEqual(score_mod.vk_to_text_char(999), "")

    def test_saved_score_has_text_and_loads_property(self):
        path = os.path.join(self.tmp, "text.json")
        evs = [{"t": i * 0.1, "vk": vk} for i, vk in enumerate(score_mod.text_to_vks("ab 12, ok\nx=1;"))]
        mapping = {vk: ["C4"] for vk in {e["vk"] for e in evs}}
        score_mod.save_score(path, "文本测试", mapping, evs)
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["text"], "ab 12, ok\nx=1;")
        sc = score_mod.load_score(path)
        self.assertEqual(sc.text, "ab 12, ok\nx=1;")


class TestScoreLibrary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zplib_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_file(self, name, text):
        from zp.library import score_from_text
        sc = score_from_text(name, text)
        path = os.path.join(self.tmp, "src", name + ".json")
        score_mod.save_score(path, name, sc.mapping, sc.events)
        return path, sc

    def test_presets_are_poem_and_code_and_fully_playable(self):
        from zp.library import (
            PRESET_CODE_ID, PRESET_CODE_TEXT, PRESET_POEM_ID, PRESET_POEM_TEXT,
            ScoreLibrary, _ODE_MELODY, _TWINKLE_MELODY, preset_scores,
        )
        from zp.model import note_to_midi
        items = dict(preset_scores())
        self.assertEqual(set(items), {PRESET_POEM_ID, PRESET_CODE_ID})
        poem = items[PRESET_POEM_ID]
        code = items[PRESET_CODE_ID]
        self.assertEqual(poem.text, PRESET_POEM_TEXT)
        self.assertEqual(poem.text, "golden\nmystic\nwarmth\nwarmth\ngolden\nmystic.")
        self.assertEqual(len(poem.text.splitlines()), 6)
        self.assertEqual(code.text, PRESET_CODE_TEXT)
        self.assertEqual(code.text, "result=ignored+replace+wyoming")
        self.assertEqual(len(code.text.splitlines()), 1)
        self.assertEqual(len(poem.events), 42)
        self.assertEqual(len(code.events), 30)
        for sc, melody in ((poem, _TWINKLE_MELODY), (code, _ODE_MELODY)):
            self.assertGreater(len(sc.events), 20)
            self.assertEqual(len(sc.events), len(sc.text))         # 每个字符 = 一次按键事件 = 一个旋律音
            times = [ev["t"] for ev in sc.events]
            self.assertTrue(all(a < b for a, b in zip(times, times[1:])), "存在同时按下多个按键的事件")
            self.assertEqual(len(set(times)), len(times))
            # 关键：事件不再带逐事件音快照，同一个物理键永远只对应 mapping 里同一组音
            self.assertTrue(all("notes" not in ev for ev in sc.events))
            self.assertEqual(len(sc.mapping), len({ev["vk"] for ev in sc.events if ev["vk"] in sc.mapping}))
            for vk, notes in sc.mapping.items():
                self.assertGreaterEqual(len(notes), 3, "和弦应绑定在单个按键上")
                self.assertLessEqual(len(notes), len(set(notes)), "和弦内不应有重复音")
                self.assertTrue(set(notes) <= set(NOTES))
            # 照着文本按键：每个字符按键触发固定和弦；未映射字符（如换行）是休止
            plan = sc.schedule()
            self.assertEqual(len(plan), sum(1 for ev in sc.events if ev["vk"] in sc.mapping))
            self.assertEqual([p[1] for p in plan], [(ev["vk"],) for ev in sc.events if ev["vk"] in sc.mapping])
            top_notes = [max(sc.mapping[vk], key=note_to_midi) for vk in (ev["vk"] for ev in sc.events) if vk in sc.mapping]
            self.assertEqual(top_notes, [n for ev, n in zip(sc.events, melody) if ev["vk"] in sc.mapping])
            # 回放计划每个时刻只发送 1 个按键
            for entry in plan:
                self.assertEqual(len(entry[1]), 1)
            self.assertEqual(len({e[0] for e in plan}), len(plan))
        # 已映射字符出现的位置必须始终落在同一个和弦类；未映射字符（休止）不参与
        for sc, melody in ((poem, _TWINKLE_MELODY), (code, _ODE_MELODY)):
            seen = {}
            for ch, note in zip(sc.text, melody):
                vk = score_mod.text_to_vks(ch)[0]
                if vk not in sc.mapping:
                    continue
                if ch in seen:
                    self.assertEqual(seen[ch], note, "字符 %r 在不同位置对应不同和弦" % ch)
                seen[ch] = note
        self.assertEqual(poem.song, "小星星")
        self.assertEqual(code.song, "欢乐颂")
        self.assertEqual(len(poem.schedule()), 37)     # 5 个换行是休止（未映射）
        self.assertEqual(len(code.schedule()), 30)     # 代码全部 30 个字符都有固定和弦
        lib = ScoreLibrary(data_dir=self.tmp)
        entries = lib.entries()
        self.assertEqual([e.kind for e in entries], ["preset", "preset"])
        self.assertEqual([e.id for e in entries], [PRESET_POEM_ID, PRESET_CODE_ID])
        self.assertEqual(lib.load(PRESET_POEM_ID).text, poem.text)
        self.assertEqual(lib.load(PRESET_CODE_ID).text, code.text)
        self.assertFalse(lib.remove(PRESET_POEM_ID))

    def test_import_remembered_dedup_and_remove(self):
        from zp.library import ScoreLibrary
        p1, sc1 = self._make_file("乐谱一", "hello world\nthis is true music")
        p2, sc2 = self._make_file("乐谱二", "select 1")
        lib = ScoreLibrary(data_dir=self.tmp)
        e1, s1 = lib.add_file(p1, kind="imported")
        self.assertEqual(s1.text, "hello world\nthis is true music")
        self.assertEqual([e.id for e in lib.entries()[2:]], [e1.id])
        self.assertTrue(os.path.isfile(lib.stored_path(e1)))
        # 原文件删除后，乐谱库副本仍可读取
        os.remove(p1)
        lib2 = ScoreLibrary(data_dir=self.tmp)      # 模拟重启：从 library.json 重新加载
        self.assertEqual(lib2.entries()[-1].id, e1.id)
        self.assertEqual(lib2.entries()[-1].name, "乐谱一")
        reloaded = lib2.load(e1.id)
        self.assertEqual(reloaded.text, "hello world\nthis is true music")
        self.assertEqual(reloaded.path, p1)
        # 同一路径重复导入不会产生重复条目
        p1b, _ = self._make_file("乐谱一", "hello world\nthis is true music")
        lib2.add_file(p1b, kind="imported")
        # 不同路径（p1b）算新条目；再导入同一路径则更新
        n_before = len(lib2.entries())
        lib2.add_file(p1b, kind="imported")
        self.assertEqual(len(lib2.entries()), n_before)
        # 新导入的排在最前
        e_new, _ = lib2.add_file(p2, kind="imported")
        self.assertEqual(lib2.entries()[2].id, e_new.id)
        self.assertEqual(lib2.entries()[0].kind, "preset")
        # 删除
        self.assertTrue(lib2.remove(e_new.id))
        self.assertFalse(os.path.exists(lib2.stored_path(e_new)))
        self.assertIsNone(lib2.get_entry(e_new.id))
        self.assertEqual(len(lib2.entries()), 3)
        # 导出记录也能记住
        e_exp, _ = lib2.add_file(p2, kind="exported")
        lib3 = ScoreLibrary(data_dir=self.tmp)
        self.assertEqual(lib3.entries()[2].kind, "exported")
        self.assertEqual(lib3.load(e_exp.id).text, "select 1")

    def test_corrupt_index_falls_back_to_presets(self):
        from zp.library import ScoreLibrary
        os.makedirs(self.tmp, exist_ok=True)
        with open(os.path.join(self.tmp, "library.json"), "w", encoding="utf-8") as f:
            f.write("{broken")
        lib = ScoreLibrary(data_dir=self.tmp)
        self.assertEqual(len(lib.entries()), 2)
        self.assertEqual([e.kind for e in lib.entries()], ["preset", "preset"])


class TestConfig(unittest.TestCase):
    def test_save_load_and_corrupt(self):
        from zp import config as cfg_mod
        tmp = tempfile.mkdtemp(prefix="zpcfg_")
        try:
            with mock.patch.object(cfg_mod, "data_dir", return_value=tmp):
                cfg = cfg_mod.Config()
                cfg.mapping = {A: ["C4", "E4"]}
                cfg.local_sound = False
                cfg.speed = 1.25
                cfg.precount = 0
                cfg.save()
                self.assertTrue(os.path.exists(os.path.join(tmp, "config.json")))
                with open(os.path.join(tmp, "config.json"), "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self.assertNotIn("outputs", raw)       # 不再保存输出键布局
                cfg2 = cfg_mod.Config().load()
                self.assertEqual(cfg2.mapping, {A: ["C4", "E4"]})
                self.assertFalse(cfg2.local_sound)
                self.assertEqual(cfg2.speed, 1.25)
                self.assertEqual(cfg2.precount, 0)
                # 损坏的配置退回默认值
                with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
                    f.write("{broken")
                cfg3 = cfg_mod.Config().load()
                self.assertEqual(cfg3.mapping, default_mapping())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_schemes_save_load(self):
        from zp import config as cfg_mod
        tmp = tempfile.mkdtemp(prefix="zpcfg_")
        try:
            with mock.patch.object(cfg_mod, "data_dir", return_value=tmp):
                cfg = cfg_mod.Config()
                cfg.schemes = [
                    {"name": "我的和弦方案", "mapping": {A: ["C4", "E4"], 0x20: ["C4", "E4", "G4"]}},
                    {"name": "低音方案", "mapping": {ord("Z"): ["C3"]}},
                ]
                cfg.save()
                with open(os.path.join(tmp, "config.json"), "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self.assertEqual(raw["schemes"][0]["name"], "我的和弦方案")
                self.assertIn({"vk": A, "key": "A", "notes": ["C4", "E4"]}, raw["schemes"][0]["mapping"])
                self.assertIn({"vk": 0x20, "key": "空格", "notes": ["C4", "E4", "G4"]}, raw["schemes"][0]["mapping"])
                cfg2 = cfg_mod.Config().load()
                self.assertEqual(cfg2.schemes, cfg.schemes)
                # 旧配置没有 schemes 字段 → 空列表
                legacy = {"version": 2, "mapping": [{"vk": A, "notes": ["C4"]}]}
                with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
                    json.dump(legacy, f)
                cfg3 = cfg_mod.Config().load()
                self.assertEqual(cfg3.schemes, [])
                # 损坏的方案条目会被跳过
                dirty = {"mapping": [], "schemes": [
                    {"name": "", "mapping": []},
                    {"name": "有效方案", "mapping": [{"vk": A, "notes": ["C4"]}]},
                    {"name": "坏映射", "mapping": 12345},
                    "not-a-dict",
                ]}
                with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
                    json.dump(dirty, f)
                cfg4 = cfg_mod.Config().load()
                self.assertEqual(len(cfg4.schemes), 1)
                self.assertEqual(cfg4.schemes[0]["name"], "有效方案")
                self.assertEqual(cfg4.schemes[0]["mapping"], {A: ["C4"]})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_legacy_outputs_ignored(self):
        from zp import config as cfg_mod
        tmp = tempfile.mkdtemp(prefix="zpcfg_")
        try:
            with mock.patch.object(cfg_mod, "data_dir", return_value=tmp):
                legacy = {"version": 1, "mapping": [{"vk": A, "notes": ["C4"]}],
                          "outputs": {"C4": {"vk": 0x31, "key": "1"}}}
                with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
                    json.dump(legacy, f)
                cfg = cfg_mod.Config().load()
                self.assertEqual(cfg.mapping, {A: ["C4"]})
                self.assertFalse(hasattr(cfg, "outputs"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_empty_mapping_persists(self):
        from zp import config as cfg_mod
        tmp = tempfile.mkdtemp(prefix="zpcfg_")
        try:
            with mock.patch.object(cfg_mod, "data_dir", return_value=tmp):
                cfg = cfg_mod.Config()
                cfg.mapping = {}
                cfg.save()
                cfg2 = cfg_mod.Config().load()
                self.assertEqual(cfg2.mapping, {})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestAudioBackend(unittest.TestCase):
    def test_sound_engine_basic(self):
        from zp.audio import SoundEngine
        s = SoundEngine()
        try:
            self.assertIn(s.backend, ("midi", "synth", "none"))
            s.note_on(60)
            time.sleep(0.05)
            s.note_off(60)
            s.enabled = False
            s.note_on(64)
            s.note_off(64)
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

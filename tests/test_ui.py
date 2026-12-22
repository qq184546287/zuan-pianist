# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 界面层集成测试（真实窗口对象 + 引擎钩子，不弹真实对话框、不真实注入按键）。

运行： .venv\\Scripts\\python.exe -m unittest tests.test_ui -v
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

_TEST_TMP_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_test_tmp")
os.makedirs(_TEST_TMP_BASE, exist_ok=True)
tempfile.tempdir = _TEST_TMP_BASE
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from zp import keys  # noqa: E402
from zp.model import default_mapping  # noqa: E402
from zp.score import load_score, save_score  # noqa: E402

A, S, D, K, L, NINE = 0x41, 0x53, 0x44, 0x4B, 0x4C, 0x39


def ensure_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        app.setApplicationName("祖安钢琴师测试")
    return app


class UIBase(unittest.TestCase):
    TRAY_ENABLED = False

    @classmethod
    def setUpClass(cls):
        cls.app = ensure_app()
        from zp.ui_theme import apply_app_style
        apply_app_style(cls.app)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zpui_")
        self._old_env = {k: os.environ.get(k) for k in ("ZP_DATA_DIR", "ZP_SCORES_DIR")}
        os.environ["ZP_DATA_DIR"] = os.path.join(self.tmp, "data")
        os.environ["ZP_SCORES_DIR"] = os.path.join(self.tmp, "scores")
        from zp.ui_main import MainWindow
        self.sent = []
        self.win = MainWindow(tray_enabled=self.TRAY_ENABLED)
        self.win.playback._send = lambda vks, up=False: (self.sent.append((tuple(vks), up)) or len(vks))
        self.win.engine.local_sound = False
        self.win.sound.enabled = False
        self.assertTrue(self._wait(lambda: self.win._hook_ok, 3.0), "全局键盘钩子未能就绪")
        # 防止任何未显式 mock 的对话框 / 文件框阻塞测试
        self.alerts = []
        self._patches = [
            mock.patch("zp.ui_main.ask_confirm", return_value=False),
            mock.patch("zp.ui_main.show_alert", side_effect=lambda *a, **k: self.alerts.append(a)),
            mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=("", "")),
            mock.patch("zp.ui_main.QFileDialog.getSaveFileName", return_value=("", "")),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(getattr(self, "_patches", [])):
            try:
                p.stop()
            except Exception:
                pass
        try:
            self.win._force_quit = True
            if not getattr(self.win, "_closing", False):
                self.win.close()
            self._pump(0.05)
        except Exception:
            pass
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pump(self, seconds=0.05):
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.004)
        self.app.processEvents()

    def _wait(self, cond, timeout=2.0):
        end = time.time() + timeout
        while time.time() < end:
            self.app.processEvents()
            if cond():
                return True
            time.sleep(0.005)
        self.app.processEvents()
        return bool(cond())

    def _press(self, vk, hold=0.02):
        """模拟一次物理按键：直接调用引擎决策函数（与真实钩子走同一路径）。"""
        self.assertFalse(self.win.engine.handle(vk, False))   # 正常运行时原按键始终放行
        self.app.processEvents()
        time.sleep(hold)
        self.assertFalse(self.win.engine.handle(vk, True))
        self.app.processEvents()

    def _select_key(self, vk):
        self.win._on_keyboard_key(vk)
        self.app.processEvents()


class TestBasicUI(UIBase):
    def test_initial_state(self):
        w = self.win
        self.assertEqual(len(w.mapping), 22)
        self.assertEqual(len(w.keyboard_widget.mapped_keys()), 22)
        self.assertFalse(hasattr(w, "map_tree"))
        self.assertEqual(w._selected_vk, A)
        self.assertEqual(w.keyboard_widget._selected, A)
        self.assertTrue(w.key_buttons["C4"].isChecked())
        self.assertFalse(w.key_buttons["E4"].isChecked())
        self.assertEqual(w.chord_combo.currentData(), None)      # A 只有 C4 → 自定义
        self.assertTrue(w.chord_combo.isEnabled())
        self.assertTrue(w.enable_btn.isEnabled())
        self.assertEqual(w.enable_btn.property("on"), False)
        self.assertFalse(w.stop_btn.isEnabled())
        self.assertFalse(w.play_all_btn.isEnabled())
        self.assertFalse(w.play_sel_btn.isEnabled())
        self.assertTrue(w.rec_btn.isEnabled())
        self.assertFalse(w.lib_view_btn.isEnabled())
        self.assertEqual(w.rec_badge.text(), "0 个事件")
        self.assertIn("在左侧选择一份乐谱", w.lib_name_label.text())
        self.assertEqual(w.cfg.schemes, [])
        self.assertEqual(w.scheme_list.count(), 0)
        self.assertEqual(w.scheme_badge.text(), "0 个方案")
        self.assertFalse(w.scheme_apply_btn.isEnabled())
        self.assertFalse(w.scheme_rename_btn.isEnabled())
        self.assertFalse(w.scheme_delete_btn.isEnabled())
        self.assertTrue(w.scheme_save_btn.isEnabled())
        self.assertFalse(hasattr(w, "score_title"))
        self.assertFalse(hasattr(w, "score_play_btn"))
        self.assertTrue(w.main_page.isAncestorOf(w.scheme_list))
        self.assertTrue(os.path.isdir(os.environ["ZP_DATA_DIR"]))
        # 录制与回放不在主界面，导入乐谱不在主界面
        self.assertFalse(w.main_page.isAncestorOf(w.rec_btn))
        self.assertFalse(w.main_page.isAncestorOf(w.rec_tree))
        self.assertTrue(w.record_page.isAncestorOf(w.rec_btn))
        self.assertTrue(w.record_page.isAncestorOf(w.rec_tree))
        self.assertFalse(hasattr(w, "import_btn"))
        self.assertTrue(w.score_page.isAncestorOf(w.lib_import_btn))
        self.assertFalse(w.main_page.isAncestorOf(w.lib_import_btn))

    def test_piano_multiselect_one_to_many(self):
        w = self.win
        w.key_buttons["E4"].click()
        self._pump(0.03)
        self.assertEqual(w.mapping[A], ["C4", "E4"])
        self.assertEqual(w.engine._phys[A], ("C4", "E4"))
        self.assertTrue(w.key_buttons["E4"].isChecked())
        self.assertEqual(w.edit_count.text(), "2 个音")
        self.assertIsNone(w.chord_combo.currentData())          # 不是完整和弦 → 自定义
        # 再加 G4 → 三音（恰好是 C4 大三和弦 → 和声下拉自动匹配）
        w.key_buttons["G4"].click()
        self._pump(0.02)
        self.assertEqual(w.mapping[A], ["C4", "E4", "G4"])
        self.assertEqual(w.chord_combo.currentData(), "C4 大三和弦 · C4 E4 G4")
        # 取消 C4、E4
        w.key_buttons["C4"].click(); self._pump(0.02)
        w.key_buttons["E4"].click(); self._pump(0.02)
        self.assertEqual(w.mapping[A], ["G4"])
        self.assertIsNone(w.chord_combo.currentData())
        # 取消最后一个音 → 空列表，仍保留在映射里但不触发
        w.key_buttons["G4"].click(); self._pump(0.02)
        self.assertEqual(w.mapping[A], [])
        self.assertEqual(w.engine._phys[A], ())
        self.assertEqual(w.edit_count.text(), "未选音")
        self.assertIn(A, w.keyboard_widget.mapped_keys())
        # 配置已持久化（空音不保存）
        self.assertNotIn(A, w.cfg.mapping)

    def test_add_capture_delete(self):
        w = self.win
        self.assertTrue(w.add_btn.isEnabled())
        w.add_btn.click()
        self._pump(0.02)
        self.assertEqual(w._capture, ("phys",))
        self.assertEqual(w.add_btn.text(), "请按键…")
        self.assertFalse(w.add_btn.isEnabled())
        # 物理按下 K → 被吞，并进入队列
        self.assertTrue(w.engine.handle(K, False))
        self._pump(0.05)
        self.assertIsNone(w._capture)
        self.assertIn(K, w.mapping)
        self.assertEqual(w.mapping[K], [])
        self.assertEqual(w._selected_vk, K)
        self.assertEqual(w.add_btn.text(), "＋ 添加按键")
        self.assertTrue(w.engine.handle(K, True))     # 抬起也被吞
        # 为 K 选音 G4
        w.key_buttons["G4"].click(); self._pump(0.02)
        self.assertEqual(w.mapping[K], ["G4"])
        self.assertTrue(w.key_buttons["G4"].isChecked())
        self.assertIn("物理键 K", w.sel_chip.text())
        # 删除
        self.assertTrue(w.del_btn.isEnabled())
        w.del_btn.click(); self._pump(0.03)
        self.assertNotIn(K, w.mapping)
        self.assertEqual(len(w.mapping), 22)
        self.assertEqual(w._selected_vk, A)
        self.assertEqual(w.keyboard_widget._selected, A)
        # 物理按 K 现在放行
        self.assertFalse(w.engine.handle(K, False))
        w.engine.handle(K, True)

    def test_capture_esc_cancel_and_modifier_passthrough(self):
        w = self.win
        w.add_btn.click(); self._pump(0.02)
        self.assertEqual(w._capture, ("phys",))
        # 修饰键不打断捕获
        self.assertFalse(w.engine.handle(0xA2, False)); self.win.engine.handle(0xA2, True)
        self._pump(0.03)
        self.assertEqual(w._capture, ("phys",))
        # Esc 取消（捕获模式下临时吞键）
        self.assertTrue(w.engine.handle(keys.VK_ESCAPE, False))
        self._pump(0.05)
        self.assertIsNone(w._capture)
        self.assertEqual(w.add_btn.text(), "＋ 添加按键")
        self.assertIn("已取消", w.status_label.text())
        self.assertTrue(w.engine.handle(keys.VK_ESCAPE, True))

    def test_f8_toggle_from_hook(self):
        w = self.win
        self.assertFalse(w.engine.handle(keys.VK_F8, False))   # F8 同样不吞键，照常传给目标窗口
        self._pump(0.05)
        self.assertTrue(w.engine.enabled)
        self.assertEqual(w.enable_btn.property("on"), True)
        self.assertIn("已启用", w.enable_btn.text())
        self.assertIn("已启用映射", w.status_label.text())
        self.assertIn("原按键照常生效", w.status_label.text())
        self.assertFalse(w.engine.handle(keys.VK_F8, True))
        self.assertFalse(w.engine.handle(keys.VK_F8, False))
        self._pump(0.05)
        self.assertFalse(w.engine.enabled)
        self.assertEqual(w.enable_btn.property("on"), False)
        self.assertFalse(w.engine.handle(keys.VK_F8, True))
        self.assertIn("仅作为普通键盘", w.status_label.text())
        # 点击顶栏按钮切换
        w.enable_btn.click(); self._pump(0.03)
        self.assertTrue(w.engine.enabled)
        w.enable_btn.click(); self._pump(0.03)
        self.assertFalse(w.engine.enabled)


class TestRecordPlaybackUI(UIBase):
    def _record_demo(self):
        w = self.win
        w.precount_chk.setChecked(False)
        self._pump(0.02)
        self.assertEqual(w.cfg.precount, 0)
        w.rec_btn.click()
        self._pump(0.03)
        self.assertTrue(w.engine.recording)
        self.assertTrue(w.engine.enabled)     # 自动启用
        self.assertEqual(w.rec_btn.property("recording"), True)
        self.assertIn("停止录制", w.rec_btn.text())
        self._press(A, 0.03)
        self._press(S, 0.03)
        self._press(0x20, 0.03)              # 空格和弦 C4 E4 G4
        self._pump(0.05)
        self.assertEqual(len(w.record_events), 3)
        self.assertEqual(w.rec_tree.topLevelItemCount(), 3)
        self.assertEqual(w.record_events[0]["notes"], ("C4",))
        self.assertEqual(w.record_events[2]["notes"], ("C4", "E4", "G4"))
        self.assertNotIn("outs", w.record_events[2])
        self.assertEqual(self.sent, [])          # 正常演奏不注入任何按键：输出即原按键
        self.assertEqual(w.rec_badge.text(), "3 个事件")
        # 停止
        w.rec_btn.click(); self._pump(0.03)
        self.assertFalse(w.engine.recording)
        self.assertEqual(w.rec_btn.property("recording"), False)
        self.assertEqual(w.rec_btn.text(), "● 开始录制")
        self.assertTrue(w.play_all_btn.isEnabled())
        self.assertFalse(w.play_sel_btn.isEnabled())

    def test_record_select_playback(self):
        w = self.win
        self._record_demo()
        self.assertFalse(w.play_sel_btn.isEnabled())
        # 选中第 1~2 个事件（A、S）
        w.rec_tree.topLevelItem(0).setSelected(True)
        w.rec_tree.topLevelItem(1).setSelected(True)
        self._pump(0.05)
        self.assertTrue(w.play_sel_btn.isEnabled())
        self.assertIn("已选 2 个事件", w.rec_info.text())
        self.sent.clear()
        w.play_sel_btn.click()
        self._pump(0.03)
        self.assertTrue(w._is_busy_playback())
        self.assertTrue(w.stop_btn.isEnabled())
        self.assertFalse(w.play_all_btn.isEnabled())
        self.assertFalse(w.rec_btn.isEnabled())
        self.assertTrue(self._wait(lambda: not w._is_busy_playback(), 3.0))
        self._pump(0.05)
        downs = [v for v, up in self.sent if not up]
        ups = [v for v, up in self.sent if up]
        self.assertEqual(sorted(downs), sorted([(A,), (S,)]))       # C4 输出键 A(65)，D4 输出键 S(83)
        self.assertEqual(sorted(ups), sorted(downs))
        self.assertIn("回放结束", w.status_label.text())
        self.assertFalse(w.stop_btn.isEnabled())

    def test_playback_all_and_f9_stop(self):
        w = self.win
        self._record_demo()
        self.sent.clear()
        w.play_all_btn.click(); self._pump(0.03)
        self.assertTrue(self._wait(lambda: not w._is_busy_playback(), 3.0))
        self._pump(0.05)
        downs = [v for v, up in self.sent if not up]
        self.assertEqual(len(downs), 3)
        self.assertEqual(len([v for v, up in self.sent if up]), 3)
        # 构造一段较长的演奏，回放中按 F9 停止（F9 被吞掉并转成 stop_playback）
        w._reset_record_list()
        w._handle_record_event(0.0, A, ("C4",))
        w._handle_record_event(1.5, S, ("D4",))
        self._pump(0.03)
        self.sent.clear()
        w.play_all_btn.click(); self._pump(0.03)
        self.assertTrue(w._is_busy_playback())
        self.assertFalse(w.engine.handle(keys.VK_F9, False))  # F9 不吞键，仅触发停止
        self.assertTrue(self._wait(lambda: not w._is_busy_playback(), 2.0))
        self._pump(0.05)
        self.assertIn("回放已停止", w.status_label.text())
        self.assertEqual([v for v, up in self.sent if not up], [(A,)])
        self.assertEqual([v for v, up in self.sent if up], [(A,)])
        w.engine.handle(keys.VK_F9, True)
        self.assertFalse(w.engine.playback_active)

    def test_precount_overlay_and_cancel(self):
        w = self.win
        self._record_demo()
        w.precount_chk.setChecked(True)
        self._pump(0.02)
        self.assertEqual(w.cfg.precount, 2)
        self.sent.clear()
        w.play_all_btn.click(); self._pump(0.03)
        self.assertTrue(w._is_busy_playback())
        self.assertFalse(w.overlay.isHidden())
        self.assertEqual(w.ov_num.text(), "2")
        self.assertTrue(w.stop_btn.isEnabled())
        self.assertEqual(self.sent, [])       # 倒计时期间不发送
        # Esc 取消（不吞键，仅触发停止回放）
        self.assertFalse(w.engine.handle(keys.VK_ESCAPE, False))
        self._pump(0.05)
        self.assertFalse(w._is_busy_playback())
        self.assertTrue(w.overlay.isHidden())
        self.assertFalse(w.engine.playback_active)
        self.assertIn("已取消回放", w.status_label.text())
        w.engine.handle(keys.VK_ESCAPE, True)
        self.assertEqual(self.sent, [])
        # 再次开始，等待倒计时结束并完成回放
        w.play_all_btn.click(); self._pump(0.02)
        self._wait(lambda: not w._is_busy_playback(), 5.0)
        self._pump(0.05)
        self.assertTrue(w.overlay.isHidden())
        self.assertEqual(len([v for v, up in self.sent if not up]), 3)
        # Shift 多选不连续事件 → 按首尾时间段回放
        w.precount_chk.setChecked(False); self._pump(0.02)
        w.rec_tree.clearSelection(); self._pump(0.02)
        w.rec_tree.topLevelItem(0).setSelected(True)
        w.rec_tree.topLevelItem(2).setSelected(True)
        self._pump(0.03)
        self.assertIn("不连续", w.rec_info.text())
        self.assertEqual(w._selected_record_range(), (0, 2, 2))

    def test_clear_records_and_reset_on_new_record(self):
        w = self.win
        self._record_demo()          # 结束时已停止录制，共 3 个事件
        self.assertEqual(len(w.record_events), 3)
        self.assertFalse(w.engine.recording)
        with mock.patch("zp.ui_main.ask_confirm", return_value=True) as m:
            w.rec_clear_btn.click(); self._pump(0.03)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(w.record_events, [])
        self.assertEqual(w.rec_tree.topLevelItemCount(), 0)
        self.assertEqual(w.rec_badge.text(), "0 个事件")
        self.assertFalse(w.play_all_btn.isEnabled())
        # 再次录制后，尝试重新录制：取消确认 → 保留原记录
        self._record_demo()
        self.assertEqual(len(w.record_events), 3)
        with mock.patch("zp.ui_main.ask_confirm", return_value=False):
            w.rec_btn.click(); self._pump(0.03)
        self.assertEqual(len(w.record_events), 3)
        self.assertFalse(w.engine.recording)
        # 确认清空 → 清空并开始录制
        with mock.patch("zp.ui_main.ask_confirm", return_value=True):
            w.rec_btn.click(); self._pump(0.03)
        self.assertTrue(w.engine.recording)
        self.assertEqual(len(w.record_events), 0)
        self.assertEqual(w.rec_tree.topLevelItemCount(), 0)
        w.rec_btn.click(); self._pump(0.02)


class TestScoreUI(UIBase):
    def _make_score(self):
        path = os.path.join(self.tmp, "乐谱A.json")
        mapping = {K: ["G4", "B4"], L: ["C5"], A: ["C4"]}
        events = [{"t": 0.0, "vk": K}, {"t": 0.10, "vk": L}, {"t": 0.20, "vk": A}]
        save_score(path, "乐谱A", mapping, events)
        return path, mapping

    def test_play_score_uses_embedded_mapping(self):
        w = self.win
        path, mapping = self._make_score()
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click()
            self._pump(0.05)
        self.assertIsNotNone(w.score)
        self.assertEqual(w.score.name, "乐谱A")
        self.assertEqual(w.lib_name_label.text(), "《乐谱A》")
        self.assertTrue(w.lib_play_btn.isEnabled())
        self.assertTrue(w.lib_apply_btn.isEnabled())
        self.assertFalse(w.lib_restore_btn.isEnabled())
        self.assertIn("已加载乐谱《乐谱A》", w.status_label.text())
        # 当前映射没变（导入不自动应用）
        self.assertEqual(w.mapping[A], ["C4"])
        self.assertNotIn(K, w.mapping)
        # 回放乐谱：发送的按键就是乐谱事件里的原始按键本身（输出不替换），本地音按乐谱映射播放
        w.precount_chk.setChecked(False); self._pump(0.02)
        w.engine.local_sound = False
        self.sent.clear()
        w.lib_play_btn.click(); self._pump(0.03)
        self.assertTrue(self._wait(lambda: not w._is_busy_playback(), 3.0))
        self._pump(0.05)
        downs = [v for v, up in self.sent if not up]
        self.assertEqual(downs, [(K,), (L,), (A,)])
        self.assertEqual(len([v for v, up in self.sent if up]), 3)
        # 回放计划里的本地音来自乐谱映射：K→G4,B4；L→C5；A→C4
        plan = w.score.schedule()
        self.assertEqual(plan[0][2], (67, 71))
        self.assertEqual(plan[1][2], (72,))
        self.assertEqual(plan[2][2], (60,))

    def test_apply_and_restore_one_click(self):
        w = self.win
        path, mapping = self._make_score()
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click(); self._pump(0.05)
        before_mapping = {vk: list(v) for vk, v in w.mapping.items()}
        # 一键应用：没有确认弹窗（若弹出会阻塞测试）
        w.lib_apply_btn.click(); self._pump(0.05)
        self.assertEqual(w.mapping, mapping)
        self.assertEqual(w.engine._phys[K], ("G4", "B4"))
        self.assertEqual(len(w._restore_stack), 1)
        self.assertTrue(w.lib_restore_btn.isEnabled())
        self.assertIn("已应用乐谱 / 方案映射", w.map_state.text())
        self.assertIn("应用《乐谱A》前的映射", w.map_state.text())
        # 保存到配置（不再有 outputs 字段）
        with open(os.path.join(os.environ["ZP_DATA_DIR"], "config.json"), "r", encoding="utf-8") as f:
            import json
            cfg = json.load(f)
        self.assertNotIn("outputs", cfg)
        self.assertIn({"vk": K, "key": "K", "notes": ["G4", "B4"]}, cfg["mapping"])
        # 一键还原
        w.lib_restore_btn.click(); self._pump(0.05)
        self.assertEqual(w.mapping, before_mapping)
        self.assertEqual(len(w._restore_stack), 0)
        self.assertFalse(w.lib_restore_btn.isEnabled())
        self.assertIn("已还原为应用《乐谱A》前的映射", w.status_label.text())
        # 连续应用两次 → 逐步还原
        w.lib_apply_btn.click(); self._pump(0.03)
        w.lib_apply_btn.click(); self._pump(0.03)
        self.assertEqual(len(w._restore_stack), 2)
        w.lib_restore_btn.click(); self._pump(0.03)
        self.assertEqual(w.mapping, mapping)
        self.assertEqual(len(w._restore_stack), 1)
        w.lib_restore_btn.click(); self._pump(0.03)
        self.assertEqual(w.mapping, before_mapping)
        self.assertFalse(w.lib_restore_btn.isEnabled())

    def test_export_recording_to_score(self):
        w = self.win
        w.precount_chk.setChecked(False); self._pump(0.02)
        w.rec_btn.click(); self._pump(0.02)
        self._press(A, 0.03)
        self._press(S, 0.03)
        w.rec_btn.click(); self._pump(0.03)
        self.assertEqual(len(w.record_events), 2)
        # 修改映射后再导出：乐谱应记录导出时的当前映射
        self._select_key(A)
        w.key_buttons["E4"].click(); self._pump(0.02)   # A → C4,E4
        out_path = os.path.join(self.tmp, "导出", "我的乐谱")
        alerts = []
        with mock.patch("zp.ui_main.QFileDialog.getSaveFileName", return_value=(out_path, "")), \
             mock.patch("zp.ui_main.show_alert", side_effect=lambda *a, **k: alerts.append(a)):
            w.export_btn.click(); self._pump(0.05)
        self.assertTrue(os.path.exists(out_path + ".json"), "未自动补全 .json 后缀")
        self.assertEqual(len(alerts), 1)
        self.assertIn("导出成功", alerts[0][1])
        sc = load_score(out_path + ".json")
        self.assertEqual(sc.name, "我的乐谱")
        self.assertEqual(sc.mapping[A], ["C4", "E4"])
        self.assertEqual(len(sc.events), 2)
        self.assertFalse(hasattr(sc, "outputs"))
        import json as _json
        with open(out_path + ".json", "r", encoding="utf-8") as fh:
            self.assertNotIn("outputs", _json.load(fh))
        self.assertIn("已导出乐谱", w.status_label.text())

    def test_export_empty_shows_notice(self):
        w = self.win
        alerts = []
        with mock.patch("zp.ui_main.show_alert", side_effect=lambda *a, **k: alerts.append(a)):
            w.export_btn.click(); self._pump(0.03)
        self.assertEqual(len(alerts), 1)
        self.assertIn("没有可导出的内容", alerts[0][1])

    def test_import_invalid_score(self):
        w = self.win
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("{broken")
        alerts = []
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(bad, "")), \
             mock.patch("zp.ui_main.show_alert", side_effect=lambda *a, **k: alerts.append(a)):
            w.lib_import_btn.click(); self._pump(0.05)
        self.assertIsNone(w.score)
        self.assertEqual(len(alerts), 1)
        self.assertIn("导入乐谱失败", alerts[0][1])
        self.assertIn("导入失败", w.status_label.text())

    def test_no_output_replacement_ui(self):
        # 替换输出的功能与各页面的输出键列都已移除
        w = self.win
        self.assertFalse(hasattr(w, "outputs"))
        self.assertFalse(hasattr(w, "output_layout_btn"))
        self.assertFalse(hasattr(w, "_assign_output"))
        self.assertFalse(hasattr(w, "_open_output_dialog"))
        self.assertTrue(hasattr(w, "keyboard_widget"))
        self.assertFalse(hasattr(w, "map_tree"))
        self.assertFalse(hasattr(w, "import_btn"))
        import zp.ui_dialogs as dlg_mod
        self.assertFalse(hasattr(dlg_mod, "OutputLayoutDialog"))
        from zp import ui_widgets, keys as k
        self.assertFalse(hasattr(k, "is_valid_output_key"))
        self.assertFalse(hasattr(ui_widgets.PianoKeyButton("C4"), "output_label"))

    def test_score_viewer_page(self):
        w = self.win
        path, mapping = self._make_score()
        import json as _json
        with open(path, encoding="utf-8") as fh:
            raw = _json.load(fh)
        raw["events"].append({"t": 0.30, "vk": 0x5A, "key": "Z"})   # 映射里没有 Z → 无对应音
        with open(path, "w", encoding="utf-8") as f:
            _json.dump(raw, f, ensure_ascii=False)
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click(); self._pump(0.05)
        self.assertTrue(w.lib_view_btn.isEnabled())
        from zp.ui_viewer import ScoreViewerDialog
        dlg = ScoreViewerDialog(w.score, w)
        try:
            self.assertEqual(dlg.tabs.count(), 4)
            self.assertEqual([dlg.tabs.tabText(i) for i in range(4)],
                             ["音序总览", "按键输入列表", "按键映射", "文本显示"])
            # 文本显示：K/L/A/Z 对应 k/l/a/z（K→G4·B4、L→C5、A→C4 均不影响文本）
            self.assertEqual(dlg.text_content, "klaz")
            self.assertEqual(dlg.text_edit.toPlainText(), "klaz")
            self.assertEqual(len(dlg.rows), 4)
            self.assertEqual(dlg.playable, 3)
            self.assertEqual(dlg.skipped, 1)
            self.assertIn("可回放事件 3 / 4", dlg.meta_label.text())
            self.assertNotIn("输出键", dlg.meta_label.text())
            self.assertIn("1 个按键在乐谱映射中没有对应音", dlg.footer_label.text())
            m = dlg.model
            self.assertEqual(m.rowCount(), 4)
            self.assertEqual(m.columnCount(), 5)
            self.assertEqual([m.headerData(c, Qt.Horizontal, Qt.DisplayRole) for c in range(5)],
                             ["#", "时间 (s)", "间隔 (s)", "物理键", "触发的音"])
            self.assertEqual([m.data(m.index(0, c)) for c in range(5)], ["1", "0.000", "—", "K", "G4 · B4"])
            self.assertEqual(m.data(m.index(1, 4)), "C5")
            self.assertEqual(m.data(m.index(1, 2)), "0.100")
            self.assertEqual(m.data(m.index(2, 4)), "C4")
            self.assertEqual(m.data(m.index(3, 4)), "— 无对应音")
            # 默认选中第一次输入
            self.assertEqual(dlg.table.currentIndex().row(), 0)
            self.assertEqual(dlg.roll._selected, 0)
            self.assertIn("第 1 次输入", dlg.detail_label.text())
            self.assertIn("物理键 K", dlg.detail_label.text())
            # 选中列表第 3 行 → 联动音条与详情
            dlg.table.selectRow(2); self._pump(0.03)
            self.assertEqual(dlg.roll._selected, 2)
            self.assertIn("第 3 次输入", dlg.detail_label.text())
            self.assertIn("音 C4", dlg.detail_label.text())
            self.assertNotIn("输出键", dlg.detail_label.text())
            # 点击音条（命中检测 + 信号联动）
            dlg.roll.resize(900, 430); self._pump(0.02)
            x = dlg.roll.event_x(1)
            self.assertEqual(dlg.roll.hit_event(x), 1)
            self.assertEqual(dlg.roll.hit_event(x + 300), -1)
            dlg.roll.eventClicked.emit(1); self._pump(0.03)
            self.assertEqual(dlg.table.currentIndex().row(), 1)
            self.assertEqual(dlg.roll._selected, 1)
            self.assertIn("第 2 次输入", dlg.detail_label.text())
            # 无对应音的事件详情
            dlg._select_event(3, from_table=False); self._pump(0.02)
            self.assertIn("没有对应的音", dlg.detail_label.text())
            # 按键映射页：只有「物理键 / 触发的音」两列，没有输出键布局
            self.assertEqual(dlg.map_tree.columnCount(), 2)
            self.assertEqual(dlg.map_tree.topLevelItemCount(), 3)
            self.assertEqual([dlg.map_tree.headerItem().text(i) for i in range(2)], ["物理键", "触发的音"])
            self.assertFalse(hasattr(dlg, "output_labels"))
        finally:
            dlg.close()

    def test_score_viewer_empty_events(self):
        w = self.win
        path = os.path.join(self.tmp, "映射谱.json")
        save_score(path, "只有映射", {K: ["G4"]}, [])
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click(); self._pump(0.05)
        self.assertTrue(w.lib_view_btn.isEnabled())
        self.assertFalse(w.lib_play_btn.isEnabled())
        from zp.ui_viewer import ScoreViewerDialog
        dlg = ScoreViewerDialog(w.score, w)
        try:
            self.assertEqual(len(dlg.rows), 0)
            self.assertEqual(dlg.model.rowCount(), 0)
            self.assertEqual(dlg.roll._note_events, [])
            self.assertIn("没有按键事件", dlg.detail_label.text())
            self.assertIn("只包含映射", dlg.footer_label.text())
            self.assertEqual(dlg.map_tree.topLevelItemCount(), 1)
            self.assertEqual(dlg.roll.hit_event(100), -1)
        finally:
            dlg.close()

    def test_roll_large_score_guard(self):
        from zp.ui_viewer import PianoRollWidget
        roll = PianoRollWidget()
        roll.resize(900, 430)
        n = PianoRollWidget.MAX_EVENTS + 1
        rows = [(i * 0.01, A, ("C4",), 0.01) for i in range(n)]
        roll.set_data(rows, n * 0.01)
        self.assertEqual(roll._too_many, n)
        self.assertEqual(roll._note_events, [])
        self.assertEqual(roll.hit_event(100), -1)
        self.assertFalse(roll.grab().isNull())      # 走一遍绘制分支，确认不崩溃

    def test_open_score_viewer_modal_flow(self):
        w = self.win
        path, mapping = self._make_score()
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click(); self._pump(0.05)
        res = {}

        def drive():
            m = self.app.activeModalWidget()
            res["type"] = type(m).__name__ if m is not None else None
            if m is not None:
                res["tabs"] = m.tabs.count()
                res["rows"] = m.model.rowCount()
                m.close_btn.click()

        QTimer.singleShot(200, drive)
        QTimer.singleShot(3000, lambda: (self.app.activeModalWidget() is not None and self.app.activeModalWidget().reject()))
        w.lib_view_btn.click()
        self._pump(0.05)
        self.assertEqual(res.get("type"), "ScoreViewerDialog")
        self.assertEqual(res.get("tabs"), 4)
        self.assertEqual(res.get("rows"), 3)


class TestScoreLibraryUI(UIBase):
    def _item_by_id(self, lst, eid):
        for i in range(lst.count()):
            it = lst.item(i)
            if it.data(0x0100) == eid:      # Qt.UserRole
                return it
        return None

    def test_library_page_presets_detail_and_text(self):
        from zp.library import (
            PRESET_CODE_ID, PRESET_CODE_TEXT, PRESET_POEM_ID, PRESET_POEM_TEXT,
        )
        w = self.win
        w.nav_scores_btn.click(); self._pump(0.05)
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertEqual(w.nav_scores_btn.property("current"), True)
        self.assertEqual(w.nav_main_btn.property("current"), False)
        self.assertEqual(w.lib_list.count(), 2)
        self.assertEqual(w.lib_list.item(0).data(0x0100), PRESET_POEM_ID)
        self.assertEqual(w.lib_list.item(1).data(0x0100), PRESET_CODE_ID)
        self.assertFalse(w.lib_play_btn.isEnabled())
        self.assertFalse(w.lib_delete_btn.isEnabled())
        # 选择诗歌预设：右侧显示信息 + 文本显示（诗）
        w.lib_list.setCurrentRow(0); self._pump(0.05)
        self.assertEqual(w.score.name, "小星星（诗歌）")
        self.assertIn("小星星（诗歌）", w.lib_name_label.text())
        self.assertEqual(w.lib_kind_badge.text(), "内置预设")
        self.assertIn("回放曲目《小星星》", w.lib_meta_label.text())
        expected_poem = PRESET_POEM_TEXT.lower()
        self.assertEqual(w.score.text, expected_poem)
        self.assertEqual(w.lib_text_edit.toPlainText(), expected_poem)
        self.assertIn("golden", w.lib_text_edit.toPlainText())
        self.assertIn("mystic", w.lib_text_edit.toPlainText())
        self.assertIn("warmth", w.lib_text_edit.toPlainText())
        self.assertEqual(w.lib_name_label.text(), "《小星星（诗歌）》")
        self.assertTrue(w.lib_play_btn.isEnabled())
        self.assertTrue(w.lib_view_btn.isEnabled())
        self.assertTrue(w.lib_apply_btn.isEnabled())
        self.assertFalse(w.lib_delete_btn.isEnabled())     # 预设不可删除
        # 选择代码预设：文本显示为代码
        w.lib_list.setCurrentRow(1); self._pump(0.05)
        self.assertEqual(w.score.name, "SQL 查询（代码）")
        expected_code = PRESET_CODE_TEXT.lower()
        self.assertEqual(w.lib_text_edit.toPlainText(), expected_code)
        self.assertIn("result=ignored+replace+wyoming", w.lib_text_edit.toPlainText())
        self.assertEqual(w.lib_name_label.text(), "《SQL 查询（代码）》")
        self.assertIn("回放曲目《欢乐颂》", w.lib_meta_label.text())
        # 预设的查看页面也带文本显示标签页
        from zp.ui_viewer import ScoreViewerDialog
        dlg = ScoreViewerDialog(w.score, w)
        try:
            self.assertEqual(dlg.tabs.count(), 4)
            self.assertEqual(dlg.tabs.tabText(3), "文本显示")
            self.assertEqual(dlg.text_content, expected_code)
            self.assertEqual(dlg.text_edit.toPlainText(), expected_code)
        finally:
            dlg.close()
        # 切回主界面
        w.nav_main_btn.click(); self._pump(0.03)
        self.assertEqual(w.pages.currentIndex(), 0)
        self.assertEqual(w.nav_main_btn.property("current"), True)

    def test_import_added_to_library_and_remembered_after_restart(self):
        from zp.library import score_from_text
        w = self.win
        path = os.path.join(self.tmp, "记忆乐谱.json")
        sc0 = score_from_text("记忆乐谱", "hello world\nthis is true music")
        save_score(path, "记忆乐谱", sc0.mapping, sc0.events)
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click(); self._pump(0.05)
        self.assertEqual(w.lib_list.count(), 3)
        self.assertIsNotNone(w._current_lib_id)
        self.assertEqual(w.lib_text_edit.toPlainText(), "hello world\nthis is true music")
        # 切换到乐谱库页面：导入的乐谱处于选中状态
        w._show_page(1); self._pump(0.03)
        self.assertEqual(w.lib_list.currentItem().data(0x0100), w._current_lib_id)
        # 模拟重启：新窗口（同一数据目录）仍能从乐谱库读到这份乐谱
        from zp.ui_main import MainWindow
        w2 = MainWindow(tray_enabled=False)
        try:
            self.assertTrue(self._wait(lambda: w2._hook_ok, 3.0))
            self.assertEqual(w2.lib_list.count(), 3)
            w2._show_page(1); self._pump(0.03)
            item = self._item_by_id(w2.lib_list, w._current_lib_id)
            self.assertIsNotNone(item, "重启后乐谱库没有记住导入的乐谱")
            w2.lib_list.setCurrentItem(item); self._pump(0.05)
            self.assertEqual(w2.lib_text_edit.toPlainText(), "hello world\nthis is true music")
            self.assertEqual(w2.score.name, "记忆乐谱")
            self.assertTrue(w2.lib_play_btn.isEnabled())
        finally:
            w2._force_quit = True
            w2.close()
            self._pump(0.05)

    def test_library_delete_imported_entry(self):
        from zp.library import score_from_text
        w = self.win
        path = os.path.join(self.tmp, "待删除.json")
        sc0 = score_from_text("待删除", "abc")
        save_score(path, "待删除", sc0.mapping, sc0.events)
        with mock.patch("zp.ui_main.QFileDialog.getOpenFileName", return_value=(path, "")):
            w.lib_import_btn.click(); self._pump(0.05)
        self.assertEqual(w.lib_list.count(), 3)
        self.assertTrue(w.lib_delete_btn.isEnabled())
        self.assertTrue(os.path.exists(path))
        with mock.patch("zp.ui_main.ask_confirm", return_value=True):
            w.lib_delete_btn.click(); self._pump(0.05)
        self.assertEqual(w.lib_list.count(), 2)
        self.assertIsNone(w.score)
        self.assertTrue(os.path.exists(path), "删除乐谱库记录不应删除原文件")


class TestKeyboardChordUI(UIBase):
    def test_keyboard_widget_click_selects_key(self):
        from PySide6.QtTest import QTest
        w = self.win
        w.resize(1280, 860)
        w.show()
        self._pump(0.08)
        kb = w.keyboard_widget
        rect_a = kb.key_rect(A)
        rect_s = kb.key_rect(S)
        self.assertIsNotNone(rect_a)
        self.assertIsNotNone(rect_s)
        self.assertEqual(kb.hit_test(rect_s.center()), S)
        self.assertEqual(kb.hit_test(rect_a.center()), A)
        # 点击 S → 选中 S，下方琴键显示 S 触发的 D4
        QTest.mouseClick(kb, Qt.LeftButton, pos=rect_s.center().toPoint())
        self._pump(0.05)
        self.assertEqual(w._selected_vk, S)
        self.assertEqual(kb._selected, S)
        self.assertEqual(w.sel_chip.text(), "物理键 S")
        self.assertTrue(w.key_buttons["D4"].isChecked())
        self.assertFalse(w.key_buttons["C4"].isChecked())
        # 点击尚未映射的 CapsLock → 选中但未映射；下方琴键仍可用，点 C4 自动建立映射
        caps = 0x14
        self.assertNotIn(caps, w.mapping)
        QTest.mouseClick(kb, Qt.LeftButton, pos=kb.key_rect(caps).center().toPoint())
        self._pump(0.05)
        self.assertEqual(w._selected_vk, caps)
        self.assertEqual(w.edit_count.text(), "未映射")
        self.assertTrue(w.key_buttons["C4"].isEnabled())
        self.assertFalse(w.del_btn.isEnabled())
        w.key_buttons["C4"].click(); self._pump(0.03)
        self.assertEqual(w.mapping[caps], ["C4"])
        self.assertTrue(w.del_btn.isEnabled())
        # 修饰键（Shift）不可选中
        QTest.mouseClick(kb, Qt.LeftButton, pos=kb.key_rect(0xA0).center().toPoint())
        self._pump(0.03)
        self.assertEqual(w._selected_vk, caps)

    def test_chord_dropdown_applies_and_syncs(self):
        w = self.win
        # 空格默认 = C4 E4 G4 → 下拉自动匹配 C4 大三和弦
        w._on_keyboard_key(0x20); self._pump(0.03)
        self.assertEqual(w.chord_combo.currentData(), "C4 大三和弦 · C4 E4 G4")
        # 选择和声下拉：G3 属七和弦
        label = "G3 属七和弦 · G3 B3 D4 F4"
        idx = w.chord_combo.findData(label)
        self.assertGreater(idx, 0)
        w.chord_combo.setCurrentIndex(idx); self._pump(0.05)
        self.assertEqual(w.mapping[0x20], ["G3", "B3", "D4", "F4"])
        self.assertEqual(w.engine._phys[0x20], ("G3", "B3", "D4", "F4"))
        for n in ("G3", "B3", "D4", "F4"):
            self.assertTrue(w.key_buttons[n].isChecked(), n)
        self.assertEqual(w.edit_count.text(), "4 个音")
        self.assertEqual(w.chord_combo.currentData(), label)
        self.assertIn("已套用", w.status_label.text())
        import json
        with open(os.path.join(os.environ["ZP_DATA_DIR"], "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertIn({"vk": 0x20, "key": "空格", "notes": ["G3", "B3", "D4", "F4"]}, cfg["mapping"])
        # 手动取消一个音 → 下拉回到「自定义」
        w.key_buttons["D4"].click(); self._pump(0.03)
        self.assertEqual(w.mapping[0x20], ["G3", "B3", "F4"])
        self.assertIsNone(w.chord_combo.currentData())
        # 未映射键直接套用和弦 → 自动建立映射
        w._on_keyboard_key(0x14); self._pump(0.03)
        self.assertNotIn(0x14, w.mapping)
        label2 = "C4 大三和弦 · C4 E4 G4"
        w.chord_combo.setCurrentIndex(w.chord_combo.findData(label2)); self._pump(0.05)
        self.assertEqual(w.mapping[0x14], ["C4", "E4", "G4"])
        self.assertEqual(w.edit_count.text(), "3 个音")
        self.assertEqual(w.keyboard_widget._selected, 0x14)

    def test_record_page_and_navigation(self):
        w = self.win
        self.assertEqual(w.pages.count(), 4)
        self.assertEqual(w.pages.widget(0), w.main_page)
        self.assertEqual(w.pages.widget(1), w.score_page)
        self.assertEqual(w.pages.widget(2), w.record_page)
        self.assertEqual(w.pages.widget(3), w.practice_page)
        self.assertFalse(w.main_page.isAncestorOf(w.rec_btn))
        self.assertFalse(w.main_page.isAncestorOf(w.rec_tree))
        self.assertFalse(w.main_page.isAncestorOf(w.rec_badge))
        w.nav_record_btn.click(); self._pump(0.05)
        self.assertEqual(w.pages.currentIndex(), 2)
        self.assertEqual(w.nav_record_btn.property("current"), True)
        self.assertEqual(w.nav_main_btn.property("current"), False)
        self.assertEqual(w.nav_scores_btn.property("current"), False)
        # 录制按钮在录制页上照常工作
        w.precount_chk.setChecked(False); self._pump(0.02)
        w.rec_btn.click(); self._pump(0.03)
        self.assertTrue(w.engine.recording)
        self._press(A, 0.03)
        self._pump(0.05)
        self.assertEqual(len(w.record_events), 1)
        self.assertEqual(w.rec_tree.topLevelItemCount(), 1)
        w.rec_btn.click(); self._pump(0.03)
        self.assertFalse(w.engine.recording)
        # 切回主界面：录制控件仍只在录制页
        w.nav_main_btn.click(); self._pump(0.03)
        self.assertEqual(w.pages.currentIndex(), 0)
        self.assertEqual(w.nav_main_btn.property("current"), True)
        self.assertEqual(w.nav_record_btn.property("current"), False)
        # 乐谱库页仍可导入，主界面乐谱块没有导入按钮
        w.nav_scores_btn.click(); self._pump(0.03)
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertTrue(w.lib_import_btn.isEnabled())
        self.assertFalse(hasattr(w, "import_btn"))
        # 原主界面乐谱栏的功能全部在乐谱库页面：回放 / 查看 / 应用 / 还原 / 导出
        for name in ("lib_play_btn", "lib_view_btn", "lib_apply_btn", "lib_restore_btn", "export_btn"):
            self.assertTrue(w.score_page.isAncestorOf(getattr(w, name)), name)
            self.assertFalse(w.main_page.isAncestorOf(getattr(w, name)), name)


class TestMappingSchemeUI(UIBase):
    def _save_scheme(self, name):
        with mock.patch("zp.ui_main.ask_text", return_value=name):
            self.win.scheme_save_btn.click()
            self._pump(0.05)

    def test_save_named_scheme_and_persist_after_restart(self):
        w = self.win
        # 先改一下当前映射：A → C4 · E4
        w.key_buttons["E4"].click(); self._pump(0.03)
        self._save_scheme("  我的和弦方案  ")
        self.assertEqual(len(w.cfg.schemes), 1)
        self.assertEqual(w.cfg.schemes[0]["name"], "我的和弦方案")
        self.assertEqual(w.cfg.schemes[0]["mapping"][A], ["C4", "E4"])
        self.assertEqual(w.cfg.schemes[0]["mapping"][0x20], ["C4", "E4", "G4"])
        self.assertEqual(w.scheme_list.count(), 1)
        self.assertEqual(w.scheme_badge.text(), "1 个方案")
        self.assertIn("我的和弦方案", w.scheme_list.item(0).text())
        self.assertIn("22 个按键", w.scheme_list.item(0).text())
        self.assertEqual(w.scheme_list.currentRow(), 0)
        self.assertTrue(w.scheme_apply_btn.isEnabled())
        self.assertTrue(w.scheme_rename_btn.isEnabled())
        self.assertTrue(w.scheme_delete_btn.isEnabled())
        self.assertIn("已保存按键映射方案《我的和弦方案》", w.status_label.text())
        import json
        with open(os.path.join(os.environ["ZP_DATA_DIR"], "config.json"), encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["schemes"][0]["name"], "我的和弦方案")
        self.assertIn({"vk": A, "key": "A", "notes": ["C4", "E4"]}, raw["schemes"][0]["mapping"])
        # 模拟重启：方案仍在列表中且可应用
        from zp.ui_main import MainWindow
        w2 = MainWindow(tray_enabled=False)
        try:
            self.assertTrue(self._wait(lambda: w2._hook_ok, 3.0))
            self.assertEqual(w2.scheme_list.count(), 1)
            self.assertEqual(w2.scheme_badge.text(), "1 个方案")
            self.assertIn("我的和弦方案", w2.scheme_list.item(0).text())
            w2.scheme_list.setCurrentRow(0); self._pump(0.03)
            w2.scheme_apply_btn.click(); self._pump(0.05)
            self.assertEqual(w2.mapping[A], ["C4", "E4"])
            self.assertEqual(w2.engine._phys[A], ("C4", "E4"))
        finally:
            w2._force_quit = True
            w2.close()
            self._pump(0.05)

    def test_save_cancel_empty_and_duplicate_overwrite(self):
        w = self.win
        # 取消命名 → 不保存
        with mock.patch("zp.ui_main.ask_text", return_value=None):
            w.scheme_save_btn.click(); self._pump(0.03)
        self.assertEqual(w.cfg.schemes, [])
        # 名称为空 / 全空白 → 不保存
        with mock.patch("zp.ui_main.ask_text", return_value="   "):
            w.scheme_save_btn.click(); self._pump(0.03)
        self.assertEqual(w.cfg.schemes, [])
        self._save_scheme("方案一")
        self.assertEqual(len(w.cfg.schemes), 1)
        # 修改映射后用同名保存 → 确认覆盖
        w.key_buttons["E4"].click(); self._pump(0.03)
        with mock.patch("zp.ui_main.ask_text", return_value="方案一"), \
             mock.patch("zp.ui_main.ask_confirm", return_value=False):
            w.scheme_save_btn.click(); self._pump(0.03)
        self.assertEqual(len(w.cfg.schemes), 1)
        self.assertEqual(w.cfg.schemes[0]["mapping"][A], ["C4"])
        with mock.patch("zp.ui_main.ask_text", return_value="方案一"), \
             mock.patch("zp.ui_main.ask_confirm", return_value=True) as m:
            w.scheme_save_btn.click(); self._pump(0.03)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(len(w.cfg.schemes), 1)
        self.assertEqual(w.cfg.schemes[0]["mapping"][A], ["C4", "E4"])
        self.assertIn("覆盖方案《方案一》", w.status_label.text())
        # 当前没有任何有效映射 → 不能保存
        with mock.patch("zp.ui_main.ask_confirm", return_value=True):
            w.clear_map_btn.click(); self._pump(0.03)
        with mock.patch("zp.ui_main.ask_text") as at:
            w.scheme_save_btn.click(); self._pump(0.03)
        self.assertEqual(at.call_count, 0)
        self.assertEqual(len(w.cfg.schemes), 1)
        self.assertIn("没有可保存", w.status_label.text())

    def test_apply_scheme_backup_and_restore_in_library(self):
        w = self.win
        self._save_scheme("默认方案")
        saved = {int(k): list(v) for k, v in w.mapping.items()}
        # 改动当前映射
        w.key_buttons["E4"].click(); self._pump(0.03)
        self.assertEqual(w.mapping[A], ["C4", "E4"])
        changed = {int(k): list(v) for k, v in w.mapping.items()}
        w.scheme_list.setCurrentRow(0); self._pump(0.03)
        self.assertFalse(w.lib_restore_btn.isEnabled())
        w.scheme_apply_btn.click(); self._pump(0.05)
        self.assertEqual(w.mapping, saved)
        self.assertEqual(w.engine._phys[A], ("C4",))
        self.assertEqual(len(w._restore_stack), 1)
        self.assertIn("已应用方案《默认方案》", w.status_label.text())
        self.assertIn("应用方案《默认方案》", w.map_state.text())
        self.assertTrue(w.lib_restore_btn.isEnabled())
        # 方案保存的是快照：应用后再改映射不会影响方案本身
        w.key_buttons["E4"].click(); self._pump(0.03)
        self.assertEqual(w.cfg.schemes[0]["mapping"][A], ["C4"])
        # 还原原映射（按钮在乐谱库页面）→ 回到应用方案前改过的映射
        w.lib_restore_btn.click(); self._pump(0.05)
        self.assertEqual(w.mapping, changed)
        self.assertFalse(w.lib_restore_btn.isEnabled())
        self.assertIn("已还原为应用方案《默认方案》前", w.status_label.text())

    def test_update_rename_delete_scheme(self):
        w = self.win
        self._save_scheme("旧名字")
        w.key_buttons["E4"].click(); self._pump(0.03)
        # 更新所选
        with mock.patch("zp.ui_main.ask_confirm", return_value=True):
            w.scheme_update_btn.click(); self._pump(0.03)
        self.assertEqual(w.cfg.schemes[0]["mapping"][A], ["C4", "E4"])
        self.assertIn("更新方案《旧名字》", w.status_label.text())
        # 重命名
        with mock.patch("zp.ui_main.ask_text", return_value="新名字"):
            w.scheme_rename_btn.click(); self._pump(0.03)
        self.assertEqual(w.cfg.schemes[0]["name"], "新名字")
        self.assertIn("新名字", w.scheme_list.item(0).text())
        self.assertIn("重命名为《新名字》", w.status_label.text())
        # 重命名为已存在的名称 → 提示且不改名
        self._save_scheme("另一个方案")
        self.assertEqual(len(w.cfg.schemes), 2)
        w.scheme_list.setCurrentRow(0); self._pump(0.03)
        alerts = []
        with mock.patch("zp.ui_main.ask_text", return_value="另一个方案"), \
             mock.patch("zp.ui_main.show_alert", side_effect=lambda *a, **k: alerts.append(a)):
            w.scheme_rename_btn.click(); self._pump(0.03)
        self.assertEqual(len(alerts), 1)
        self.assertIn("名称已存在", alerts[0][1])
        self.assertEqual(w.cfg.schemes[0]["name"], "新名字")
        # 删除：取消 → 保留；确认 → 删除且当前映射不变
        cur_before = {int(k): list(v) for k, v in w.mapping.items()}
        with mock.patch("zp.ui_main.ask_confirm", return_value=False):
            w.scheme_delete_btn.click(); self._pump(0.03)
        self.assertEqual(len(w.cfg.schemes), 2)
        with mock.patch("zp.ui_main.ask_confirm", return_value=True):
            w.scheme_delete_btn.click(); self._pump(0.03)
        self.assertEqual(len(w.cfg.schemes), 1)
        self.assertEqual(w.cfg.schemes[0]["name"], "另一个方案")
        self.assertEqual(w.scheme_list.count(), 1)
        self.assertEqual(w.scheme_badge.text(), "1 个方案")
        self.assertEqual(w.mapping, cur_before)
        self.assertIn("已删除按键映射方案《新名字》", w.status_label.text())

    def test_text_prompt_dialog(self):
        from zp.ui_dialogs import TextPromptDialog
        dlg = TextPromptDialog(self.win, "标题", "说明", "默认名", "保存")
        try:
            self.assertEqual(dlg.value(), "默认名")
            self.assertTrue(dlg.ok_btn.isEnabled())
            dlg.edit.setText("   ")
            self.assertFalse(dlg.ok_btn.isEnabled())
            dlg.edit.setText("  新方案  ")
            self.assertTrue(dlg.ok_btn.isEnabled())
            self.assertEqual(dlg.value(), "新方案")
        finally:
            dlg.close()


class TestPracticeUI(UIBase):
    """练习模式页面：选乐谱 → 临时应用乐谱映射 → 按文本逐键弹奏 → 判定 / 统计 / 恢复原映射。"""

    def _open_practice(self, entry_index: int | None = None):
        w = self.win
        w.nav_practice_btn.click()
        self._pump(0.08)
        self.assertEqual(w.pages.currentIndex(), 3)
        if entry_index is not None:
            w.practice_combo.setCurrentIndex(entry_index)
            self._pump(0.08)
        return w

    def test_practice_page_and_default_preset(self):
        w = self.win
        # 初始未进入练习页：未选择乐谱、开始按钮不可用
        self.assertEqual(w.pages.count(), 4)
        self.assertEqual(w.pages.widget(3), w.practice_page)
        self.assertTrue(w.practice_page.isAncestorOf(w.practice_text))
        self.assertTrue(w.practice_page.isAncestorOf(w.practice_keyboard))
        self.assertFalse(w.practice_start_btn.isEnabled())
        self.assertFalse(w.practice_stop_btn.isEnabled())
        self.assertFalse(w.main_page.isAncestorOf(w.practice_text))
        self.assertEqual(w.practice_state_badge.text(), "未开始")

        self._open_practice()
        self.assertEqual(w.nav_practice_btn.property("current"), True)
        self.assertEqual(w.nav_main_btn.property("current"), False)
        self.assertEqual(w.nav_scores_btn.property("current"), False)
        self.assertEqual(w.nav_record_btn.property("current"), False)
        # 下拉框：2 份内置预设，默认选中第一份（小星星（诗歌））
        self.assertEqual(w.practice_combo.count(), 2)
        self.assertEqual(w.practice_combo.currentData(), "preset_poem")
        self.assertEqual(w.practice_score_badge.text(), "2 份可选")
        sc = w.practice_score
        self.assertEqual(sc.name, "小星星（诗歌）")
        self.assertIn("小星星", w.practice_title.text())
        self.assertIn("42 个可弹字符", w.practice_meta.text())
        self.assertEqual(w.practice_progress_badge.text(), "0 / 42")
        sess = w.practice_session
        self.assertEqual(sess.total, 42)
        self.assertEqual(w.practice_text.tokens(), [s.char for s in sess.steps])
        self.assertEqual(w.practice_text.index, 0)
        self.assertFalse(w.practice_text.flash)
        # 左侧显示乐谱按键配置；右侧键盘按乐谱映射高亮
        map_text = w.practice_map_edit.toPlainText()
        self.assertIn("A  →  G3 · B3 · D4 · G4", map_text)
        self.assertEqual(w.practice_map_info.text(), "共 %d 键" % len(sc.mapping))
        self.assertEqual(w.practice_keyboard._mapping, {int(k): list(v) for k, v in sc.mapping.items()})
        self.assertIsNone(w.practice_keyboard._selected)
        # 未开始：不碰引擎与用户映射
        self.assertFalse(w.practice_running)
        self.assertFalse(w.engine.practice_active)
        self.assertFalse(w.engine.enabled)
        self.assertTrue(w.practice_start_btn.isEnabled())
        self.assertFalse(w.practice_stop_btn.isEnabled())
        self.assertTrue(w.practice_combo.isEnabled())
        self.assertIn("开始练习", w.practice_next.text())

    def test_start_applies_score_mapping_then_restores_after_completion(self):
        w = self._open_practice()
        w.show(); self._pump(0.05)
        sc = w.practice_score
        sess = w.practice_session
        orig_mapping = {k: list(v) for k, v in w.mapping.items()}
        self.assertFalse(w.engine.enabled)

        w.practice_start_btn.click(); self._pump(0.05)
        self.assertTrue(w.practice_running)
        self.assertTrue(w.engine.practice_active)
        self.assertTrue(w.engine.enabled)                       # 自动启用映射以发声
        self.assertEqual(w.practice_state_badge.text(), "进行中")
        self.assertEqual(w.practice_badge.text(), "进行中")
        self.assertFalse(w.practice_start_btn.isEnabled())
        self.assertTrue(w.practice_stop_btn.isEnabled())
        self.assertFalse(w.practice_combo.isEnabled())
        # 引擎绑定了乐谱配置，但用户保存的映射完全没变（也不改配置文件里的 mapping）
        self.assertEqual(w.engine._phys[0x41], tuple(sc.mapping[0x41]))
        self.assertEqual(w.engine._phys[0x47], tuple(sc.mapping[0x47]))
        self.assertEqual(w.mapping, orig_mapping)
        self.assertEqual(w.cfg.mapping, {k: list(v) for k, v in orig_mapping.items() if v})
        # 下一步提示与键盘高亮
        first = sess.steps[0]
        self.assertEqual(w.practice_keyboard._selected, first.vk)
        self.assertIn("下一个按键：%s" % first.key, w.practice_next.text())
        self.assertIn("→", w.practice_next.text())

        # 按错：不前进、错误 +1、当前字符闪红、状态栏提示
        wrong_vk = 0x51                                        # Q 不在小星星映射里
        self.assertNotIn(wrong_vk, sc.mapping)
        self._press(wrong_vk, 0.01); self._pump(0.06)
        self.assertEqual(sess.index, 0)
        self.assertEqual(sess.errors, 1)
        self.assertEqual(w.practice_text.index, 0)
        self.assertTrue(w.practice_text.flash)
        self.assertEqual(w.practice_keyboard._selected, first.vk)
        self.assertIn("弹错", w.status_label.text())
        self.assertIn("错误 1 次", w.practice_stats.text())
        self.assertEqual(w.practice_progress_badge.text(), "0 / 42")
        self._pump(0.25)
        self.assertFalse(w.practice_text.flash)                # 闪红自动恢复

        # 逐键弹对：每对一个前进一步，键盘高亮跟着走
        for i, step in enumerate(list(sess.steps)):
            self._press(step.vk, 0.008); self._pump(0.04)
            if i == 0:
                self.assertEqual(w.practice_text.index, 1)
                self.assertFalse(w.practice_text.flash)
                self.assertIn("弹对了", w.status_label.text())
                self.assertEqual(w.practice_keyboard._selected, sess.steps[1].vk)
            if i == 4:
                self.assertEqual(w.practice_progress_badge.text(), "5 / 42")

        # 全部弹完：完成结算 + 自动恢复原映射与映射开关
        self.assertTrue(sess.finished)
        self.assertFalse(sess.running)
        self.assertFalse(w.practice_running)
        self.assertFalse(w.engine.practice_active)
        self.assertFalse(w.engine.enabled)                     # 恢复为练习前的旁路状态
        self.assertEqual(w.enable_btn.property("on"), False)
        self.assertEqual(w.engine._phys[0x41], tuple(orig_mapping[A]))
        self.assertEqual(w.engine._phys[0x4B], ())              # K：恢复为原映射（未映射）
        self.assertEqual(w.mapping, orig_mapping)
        self.assertEqual(w.practice_state_badge.text(), "已完成")
        self.assertEqual(w.practice_progress_badge.text(), "42 / 42")
        self.assertEqual(w.practice_text.index, 42)
        self.assertEqual(sess.errors, 1)
        self.assertAlmostEqual(sess.accuracy, 100.0 * 42 / 43, places=3)
        self.assertFalse(w.practice_result.isHidden())
        result = w.practice_result.text()
        self.assertIn("完成《小星星（诗歌）》", result)
        self.assertIn("错误 1 次", result)
        self.assertIn("评级 A", result)
        self.assertIn("正确率", w.practice_stats.text())
        self.assertIn("42 / 42", w.practice_stats.text())
        self.assertIn("全部 42 个按键已弹完", w.practice_next.text())
        self.assertTrue(w.practice_start_btn.isEnabled())
        self.assertIn("重新开始", w.practice_start_btn.text())
        self.assertFalse(w.practice_stop_btn.isEnabled())
        self.assertTrue(w.practice_combo.isEnabled())
        self.assertEqual(w.practice_keyboard._mapping, {int(k): list(v) for k, v in sc.mapping.items()})
        self.assertIsNone(w.practice_keyboard._selected)
        self.assertIn("评级 A", w.status_label.text())

    def test_manual_stop_hotkeys_and_restore_previous_enabled(self):
        w = self.win
        w.enable_btn.click(); self._pump(0.05)                 # 练习前：映射已启用
        self.assertTrue(w.engine.enabled)
        orig_mapping = {k: list(v) for k, v in w.mapping.items()}
        self._open_practice()
        sc = w.practice_score
        sess = w.practice_session

        # 手动结束：停在 2 / 42，恢复为「启用」状态
        w.practice_start_btn.click(); self._pump(0.05)
        for step in sess.steps[:2]:
            self._press(step.vk, 0.008); self._pump(0.045)
        self.assertEqual(sess.index, 2)
        w.practice_stop_btn.click(); self._pump(0.06)
        self.assertFalse(w.practice_running)
        self.assertFalse(sess.running)
        self.assertFalse(sess.finished)
        self.assertFalse(w.engine.practice_active)
        self.assertTrue(w.engine.enabled)                      # 恢复为练习前的启用状态
        self.assertTrue(w.enable_btn.property("on"))
        self.assertEqual(w.engine._phys[0x41], tuple(orig_mapping[A]))
        self.assertEqual(w.practice_state_badge.text(), "已结束")
        self.assertEqual(w.practice_text.index, 2)
        self.assertEqual(w.practice_progress_badge.text(), "2 / 42")
        self.assertIn("已结束练习", w.practice_result.text())
        self.assertIn("完成 2 / 42", w.practice_result.text())
        self.assertTrue(w.practice_start_btn.isEnabled())
        self.assertIn("重新开始", w.practice_start_btn.text())
        self.assertIn("暂停在 2 / 42", w.practice_next.text())
        self.assertIsNone(w.practice_keyboard._selected)

        # Esc 结束：全局钩子上报 stop_playback → 界面结束练习（不吞键）
        w.practice_start_btn.click(); self._pump(0.05)
        self.assertTrue(w.practice_running)
        self._press(keys.VK_ESCAPE, 0.01); self._pump(0.12)
        self.assertFalse(w.practice_running)
        self.assertFalse(w.engine.practice_active)
        self.assertTrue(w.engine.enabled)
        self.assertEqual(w.practice_state_badge.text(), "未开始")   # 还没按对/按错任何键

        # F9 结束
        w.practice_start_btn.click(); self._pump(0.05)
        step = w.practice_session.steps[0]
        self._press(step.vk, 0.008); self._pump(0.045)
        self.assertEqual(w.practice_session.index, 1)
        self._press(keys.VK_F9, 0.01); self._pump(0.12)
        self.assertFalse(w.practice_running)
        self.assertEqual(w.practice_state_badge.text(), "已结束")
        self.assertEqual(w.engine._phys[0x41], tuple(orig_mapping[A]))

        # 练习中离开页面：自动结束并恢复映射
        w.practice_start_btn.click(); self._pump(0.05)
        self.assertTrue(w.practice_running)
        w.nav_main_btn.click(); self._pump(0.06)
        self.assertEqual(w.pages.currentIndex(), 0)
        self.assertFalse(w.practice_running)
        self.assertFalse(w.engine.practice_active)
        self.assertEqual(w.engine._phys[0x41], tuple(orig_mapping[A]))
        self.assertTrue(w.engine.enabled)
        self.assertEqual(w.practice_keyboard._mapping, {int(k): list(v) for k, v in sc.mapping.items()})
        self.assertTrue(w.scheme_save_btn.isEnabled())         # 其他页面操作恢复可用

    def test_switch_score_and_library_entry(self):
        w = self._open_practice()
        # 切换到第 2 份预设（SQL 查询（代码））
        w.practice_combo.setCurrentIndex(1); self._pump(0.08)
        self.assertEqual(w.practice_score_id, "preset_code")
        sc = w.practice_score
        self.assertEqual(sc.name, "SQL 查询（代码）")
        self.assertIn("SQL 查询", w.practice_title.text())
        self.assertEqual(w.practice_session.total, 30)
        self.assertEqual(w.practice_progress_badge.text(), "0 / 30")
        self.assertEqual(w.practice_text.tokens(), list(sc.text))
        self.assertEqual(w.practice_text.tokens()[:6], list("result"))
        self.assertIn("Num+  →  G3 · B3 · D4", w.practice_map_edit.toPlainText())
        self.assertEqual(w.practice_state_badge.text(), "未开始")
        self.assertTrue(w.practice_result.isHidden())
        self.assertEqual(w.practice_keyboard._mapping, {int(k): list(v) for k, v in sc.mapping.items()})

        # 乐谱库页：未选择时「练习乐谱」不可用；选中后跳转到练习模式并带上所选乐谱
        w2 = self.win
        w2._show_page(1); self._pump(0.06)
        self.assertFalse(w2.lib_practice_btn.isEnabled())
        w2.lib_list.setCurrentRow(1); self._pump(0.08)          # SQL 查询（代码）
        self.assertTrue(w2.lib_practice_btn.isEnabled())
        w2.lib_practice_btn.click(); self._pump(0.08)
        self.assertEqual(w2.pages.currentIndex(), 3)
        self.assertEqual(w2.practice_combo.currentData(), "preset_code")
        self.assertEqual(w2.practice_score.name, "SQL 查询（代码）")
        self.assertEqual(w2.practice_session.total, 30)
        self.assertTrue(w2.practice_start_btn.isEnabled())

        # 回到乐谱库选另一份：练习页跟随所选乐谱
        w2._show_page(1); self._pump(0.06)
        w2.lib_list.setCurrentRow(0); self._pump(0.08)          # 小星星（诗歌）
        w2.lib_practice_btn.click(); self._pump(0.08)
        self.assertEqual(w2.practice_combo.currentData(), "preset_poem")
        self.assertEqual(w2.practice_session.total, 42)

        # 练习进行中切换下拉（程序化触发）会先结束当前练习并恢复映射
        orig = {k: list(v) for k, v in w2.mapping.items()}
        w2.practice_start_btn.click(); self._pump(0.05)
        self.assertTrue(w2.practice_running)
        w2.practice_combo.setCurrentIndex(1); self._pump(0.08)
        self.assertFalse(w2.practice_running)
        self.assertFalse(w2.engine.practice_active)
        self.assertEqual(w2.engine._phys[0x41], tuple(orig[A]))
        self.assertEqual(w2.practice_score.name, "SQL 查询（代码）")

    def test_wrong_key_does_not_advance_and_s_perfect_run(self):
        w = self._open_practice(1)                              # SQL 查询（共 30 键）
        sess = w.practice_session
        w.practice_start_btn.click(); self._pump(0.05)
        sc = w.practice_score
        # 未映射的键（如 K）按错：错误 +1
        self.assertNotIn(0x4B, sc.mapping)
        self._press(0x4B, 0.008); self._pump(0.06)
        self.assertEqual(sess.errors, 1)
        self.assertEqual(sess.index, 0)
        self.assertTrue(w.practice_text.flash)
        self._pump(0.25)
        self.assertFalse(w.practice_text.flash)
        # 带着 1 次错误把剩余 30 键全部弹对 → 完成后结算为 A 级
        for step in list(sess.steps):
            self._press(step.vk, 0.008); self._pump(0.04)
        self.assertTrue(sess.finished)
        self.assertFalse(w.practice_running)
        self.assertEqual(sess.errors, 1)
        self.assertIn("评级 A", w.practice_result.text())
        self.assertIn("重新开始", w.practice_start_btn.text())
        w.practice_start_btn.click(); self._pump(0.05)
        self.assertEqual((sess.index, sess.errors), (0, 0))
        self.assertEqual(w.practice_progress_badge.text(), "0 / 30")
        self.assertTrue(w.practice_result.isHidden())
        self.assertTrue(w.practice_text.tokens() == list(sc.text))
        for step in list(sess.steps):
            self._press(step.vk, 0.008); self._pump(0.04)
        self.assertTrue(sess.finished)
        self.assertEqual(sess.errors, 0)
        self.assertEqual(sess.rating(), "S")
        self.assertIn("评级 S", w.practice_result.text())
        self.assertIn("完美", w.practice_result.text())
        self.assertIn("正确率 100.0%", w.practice_stats.text())
        self.assertIn("错误 0 次", w.practice_stats.text())
        self.assertIn("进度 30 / 30", w.practice_stats.text())
        self.assertEqual(w.practice_state_badge.text(), "已完成")


class TestTrayBackground(UIBase):
    TRAY_ENABLED = True

    def setUp(self):
        from PySide6.QtWidgets import QSystemTrayIcon
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.skipTest("当前环境没有系统托盘")
        super().setUp()

    def test_close_hides_to_tray_and_keeps_running(self):
        w = self.win
        self.assertIsNotNone(w._tray)
        w.show(); self._pump(0.12)
        self.assertTrue(w.isVisible())
        # 关闭窗口 → 隐藏到托盘，不退出、不卸载钩子
        w.close(); self._pump(0.15)
        self.assertFalse(w.isVisible())
        self.assertFalse(w._closing)
        self.assertTrue(w._tray_hint_shown)
        self.assertTrue(w.engine._hook_thread is not None and w.engine._hook_thread.is_alive())
        self.assertIsNotNone(w.engine._hook)
        # 后台仍在工作：F8 切换、录制继续
        self.assertFalse(w.engine.handle(keys.VK_F8, False)); w.engine.handle(keys.VK_F8, True)
        self._pump(0.05)
        self.assertTrue(w.engine.enabled)
        self.assertEqual(w.enable_btn.property("on"), True)
        self.assertIn("已启用映射", w.tray_toggle_act.text())
        w.precount_chk.setChecked(False); self._pump(0.02)
        w._start_recording(); self._pump(0.04)
        self.assertTrue(w.engine.recording)
        self._press(A, 0.02)
        self._pump(0.08)
        self.assertEqual(len(w.record_events), 1)
        w._stop_recording(quiet=True); self._pump(0.03)
        # 从托盘恢复窗口
        w.show_from_tray(); self._pump(0.12)
        self.assertTrue(w.isVisible())
        # 托盘菜单切换启用 / 旁路
        self.assertTrue(w.tray_toggle_act.isEnabled())
        w.tray_toggle_act.trigger(); self._pump(0.05)
        self.assertFalse(w.engine.enabled)
        self.assertNotIn("已启用映射", w.tray_toggle_act.text())
        w.tray_toggle_act.trigger(); self._pump(0.05)
        self.assertTrue(w.engine.enabled)
        # 回放中托盘“停止回放”可用
        w._start_record_playback(False); self._pump(0.03)
        self._pump(0.03)
        # 关闭 2 秒准备避免等待
        if w._is_busy_playback():
            self.assertTrue(w.tray_stop_act.isEnabled() or w._precount_left > 0)
            w._request_stop_playback(); self._wait(lambda: not w._is_busy_playback(), 2.0)
        # 真正退出
        w.quit_application(); self._pump(0.15)
        self.assertTrue(w._closing)
        self.assertIsNone(w.engine._hook_thread)
        self.assertIsNone(w.engine._hook)
        self.assertFalse(w._tray.isVisible())


if __name__ == "__main__":
    unittest.main(verbosity=2)

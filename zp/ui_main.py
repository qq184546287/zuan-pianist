# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 主窗口。"""
from __future__ import annotations

import ctypes
import os
import queue
import time
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSizePolicy, QStackedWidget, QSystemTrayIcon, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import APP_NAME, APP_TAGLINE, __version__, keys
from .audio import SoundEngine
from .config import Config, scores_dir
from .engine import Engine, Playback, build_schedule
from .library import KIND_LABELS, ScoreLibrary
from .model import (
    CHORD_BY_LABEL, CHORD_PRESETS, NOTES, NOTE_SET, OCTAVE_GROUPS, default_mapping, match_chord, notes_label,
)
from .practice import PracticeSession, RATING_TITLES, mapping_lines
from .score import Score, ScoreError, load_score, save_score
from .ui_dialogs import ask_confirm, ask_text, show_alert
from .ui_theme import MUTED, make_logo_pixmap, repolish
from .ui_viewer import ScoreViewerDialog
from .ui_widgets import KeyboardWidget, PianoKeyButton, PracticeTextView

_KEEP = object()


class MainWindow(QMainWindow):
    def __init__(self, tray_enabled: bool | None = None):
        super().__init__()
        # ---------------- 托盘 / 后台运行开关（ZP_NO_TRAY=1 或 tray_enabled=False 可关闭）
        if tray_enabled is None:
            tray_enabled = os.environ.get("ZP_NO_TRAY", "") != "1"
        self._tray_enabled = bool(tray_enabled) and QSystemTrayIcon.isSystemTrayAvailable()
        self._tray = None
        self._tray_menu = None
        self._tray_hint_shown = False
        self._force_quit = False

        # ---------------- 模型与后端
        self.cfg = Config().load()
        self.mapping: dict[int, list[str]] = {int(vk): list(notes) for vk, notes in self.cfg.mapping.items()}
        self.sound = SoundEngine()
        self.engine = Engine(sound=self.sound)
        self.engine.local_sound = bool(self.cfg.local_sound) and self.sound.available
        self.sound.enabled = self.engine.local_sound
        self.engine.update_bindings(self.mapping)
        self.playback = Playback(self.engine)

        self.record_events: list[dict] = []
        self.score: Score | None = None
        self.score_schedule: list = []
        self.library = ScoreLibrary()
        self._current_lib_id: str | None = None      # 主界面当前乐谱对应的乐谱库记录
        self._detail_entry_id: str | None = None     # 乐谱库页面右侧正在显示的记录
        self._lib_score: Score | None = None         # 乐谱库页面右侧正在显示的乐谱
        self._restore_stack: list[tuple[dict, str]] = []   # 应用乐谱映射前的备份（可连续还原）
        self._selected_vk: int | None = None
        self._refreshing_editor = False
        self._capture = None                  # None | ("phys",)
        self._hook_ok = False
        self._hook_error = None
        self._precount_left = 0
        self._pending_play = None             # (schedule, speed, label)
        self._play_total = 0.0
        self._play_started = 0.0
        self._stop_requested = False
        self._rec_ui_start = 0.0
        self._closing = False

        # ---------------- 练习模式
        self.practice_score: Score | None = None       # 当前选中的练习乐谱
        self.practice_score_id: str | None = None      # 对应的乐谱库记录 id
        self.practice_session: PracticeSession | None = None
        self.practice_running = False
        self._practice_prev_enabled = False            # 进入练习前的映射启用状态
        self._practice_flash_serial = 0

        # ---------------- 界面
        self._build_ui()
        self._connect_signals()
        self._apply_initial_values()
        self.resize(1280, 860)
        self.setMinimumSize(1180, 780)
        self._center_on_screen()

        # ---------------- 定时器
        self._precount_timer = QTimer(self)
        self._precount_timer.setInterval(1000)
        self._precount_timer.timeout.connect(self._precount_tick)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(25)
        self._poll_timer.timeout.connect(self._poll_events)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(200)
        self._tick_timer.timeout.connect(self._tick_states)

        self._refresh_mapping_ui(None)
        self._refresh_score_ui()
        self._refresh_scheme_ui(None)
        self._refresh_library_ui(None)
        self._refresh_record_ui()
        self._update_record_button()
        self._refresh_controls()
        self._set_status("正在启动全局键盘钩子…", "info")

        self._poll_timer.start()
        self._tick_timer.start()
        self.engine.start_hook()
        self._init_tray()

    # ============================================================ 构建界面
    def _card(self, title: str):
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 13)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.setContentsMargins(0, 0, 0, 0)
        bar = QFrame()
        bar.setObjectName("AccentBar")
        bar.setFixedSize(3, 14)
        tl = QLabel(title)
        tl.setObjectName("CardTitle")
        head.addWidget(bar)
        head.addWidget(tl)
        v.addLayout(head)
        return card, v, head

    def _build_ui(self):
        self.setWindowTitle(APP_NAME)
        try:
            from PySide6.QtGui import QIcon
            self.setWindowIcon(QIcon(make_logo_pixmap(128)))
        except Exception:
            pass
        self.root = QWidget()
        self.root.setObjectName("Root")
        self.setCentralWidget(self.root)
        outer = QVBoxLayout(self.root)
        outer.setContentsMargins(20, 14, 20, 10)
        outer.setSpacing(11)

        # ---------------- 顶栏
        header = QWidget()
        h = QHBoxLayout(header)
        h.setContentsMargins(4, 2, 4, 2)
        h.setSpacing(8)
        logo = QLabel()
        logo.setFixedSize(46, 46)
        logo.setPixmap(make_logo_pixmap(46))
        logo.setStyleSheet("background: transparent;")
        h.addWidget(logo)
        tt = QVBoxLayout()
        tt.setSpacing(1)
        tt.setContentsMargins(0, 0, 0, 0)
        title = QLabel(APP_NAME)
        title.setObjectName("AppTitle")
        tagline = QLabel(APP_TAGLINE + "   ·   v" + __version__)
        tagline.setObjectName("AppTagline")
        tt.addWidget(title)
        tt.addWidget(tagline)
        h.addLayout(tt)
        h.addSpacing(16)
        nav = QHBoxLayout()
        nav.setSpacing(2)
        nav.setContentsMargins(0, 0, 0, 0)
        self.nav_main_btn = QPushButton("演奏主界面")
        self.nav_main_btn.setObjectName("NavButton")
        self.nav_main_btn.setProperty("current", True)
        self.nav_main_btn.setCursor(Qt.PointingHandCursor)
        self.nav_main_btn.setFocusPolicy(Qt.NoFocus)
        self.nav_main_btn.setToolTip("按键映射（虚拟键盘）与映射编辑、当前乐谱")
        self.nav_scores_btn = QPushButton("乐谱库")
        self.nav_scores_btn.setObjectName("NavButton")
        self.nav_scores_btn.setProperty("current", False)
        self.nav_scores_btn.setCursor(Qt.PointingHandCursor)
        self.nav_scores_btn.setFocusPolicy(Qt.NoFocus)
        self.nav_scores_btn.setToolTip("导入 / 查看 / 回放乐谱：内置预设与曾经导入过的乐谱")
        self.nav_record_btn = QPushButton("录制与回放")
        self.nav_record_btn.setObjectName("NavButton")
        self.nav_record_btn.setProperty("current", False)
        self.nav_record_btn.setCursor(Qt.PointingHandCursor)
        self.nav_record_btn.setFocusPolicy(Qt.NoFocus)
        self.nav_record_btn.setToolTip("录制已映射按键的触发、按时间段回放或回放全部")
        self.nav_practice_btn = QPushButton("练习模式")
        self.nav_practice_btn.setObjectName("NavButton")
        self.nav_practice_btn.setProperty("current", False)
        self.nav_practice_btn.setCursor(Qt.PointingHandCursor)
        self.nav_practice_btn.setFocusPolicy(Qt.NoFocus)
        self.nav_practice_btn.setToolTip("练习模式：使用乐谱自带的按键映射，照着乐谱文本逐键弹奏")
        nav.addWidget(self.nav_main_btn)
        nav.addWidget(self.nav_scores_btn)
        nav.addWidget(self.nav_record_btn)
        nav.addWidget(self.nav_practice_btn)
        h.addLayout(nav)
        h.addStretch(1)

        self.sound_chk = QCheckBox("本地音效")
        self.sound_chk.setFocusPolicy(Qt.NoFocus)
        self.sound_chk.setCursor(Qt.PointingHandCursor)
        self.sound_chk.setToolTip("开启后，映射弹奏与回放的同时会用本机音效试听")
        if not self.sound.available:
            self.sound_chk.setEnabled(False)
            self.sound_chk.setToolTip("未检测到可用的音频输出设备，本地音效不可用（按键发送功能不受影响）")
        h.addWidget(self.sound_chk)
        h.addSpacing(4)

        self.enable_btn = QPushButton("▶ 启用映射  ·  F8")
        self.enable_btn.setObjectName("EnableButton")
        self.enable_btn.setProperty("on", False)
        self.enable_btn.setCursor(Qt.PointingHandCursor)
        self.enable_btn.setFocusPolicy(Qt.NoFocus)
        self.enable_btn.setMinimumWidth(204)
        self.enable_btn.setToolTip("启用后：按下的已映射物理按键仍然照常生效（输出与原按键一致），同时叠加触发本地钢琴音并录制。\n随时可以按 F8 启用 / 旁路。")
        h.addWidget(self.enable_btn)

        self.stop_btn = QPushButton("■ 停止回放  F9")
        self.stop_btn.setObjectName("StopButton")
        self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.setFocusPolicy(Qt.NoFocus)
        self.stop_btn.setMinimumWidth(156)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setToolTip("立即停止当前回放（倒计时准备阶段也可以取消）")
        h.addWidget(self.stop_btn)
        outer.addWidget(header)

        # ---------------- 演奏主界面页：上 = 按键映射（虚拟键盘），下 = 映射编辑 + 当前乐谱
        self.main_page = QWidget()
        self.main_page.setObjectName("StackPage")
        mp = QVBoxLayout(self.main_page)
        mp.setContentsMargins(0, 0, 0, 0)
        mp.setSpacing(11)

        self._build_mapping_card(mp)
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        bottom.setContentsMargins(0, 0, 0, 0)
        self._build_edit_card(bottom)
        self._build_scheme_card(bottom)
        mp.addLayout(bottom, 1)

        # ---------------- 底栏（所有页面共用）
        footer = QWidget()
        f = QHBoxLayout(footer)
        f.setContentsMargins(6, 0, 6, 0)
        f.setSpacing(8)
        self.status_dot = QLabel("●")
        self.status_dot.setFixedWidth(10)
        self.status_dot.setAlignment(Qt.AlignCenter)
        self.status_label = QLabel("")
        self.status_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        f.addWidget(self.status_dot)
        f.addWidget(self.status_label, 1)
        self.backend_label = QLabel("")
        self.backend_label.setObjectName("Hint")
        self.backend_label.setToolTip("本地试听音效后端")
        f.addWidget(self.backend_label)
        sep = QLabel("|")
        sep.setObjectName("Hint")
        f.addWidget(sep)
        hot = QLabel("F8 启用 / 旁路  ·  F9 停止回放  ·  Esc 取消捕获")
        hot.setObjectName("Hint")
        f.addWidget(hot)

        # ---------------- 页面栈：演奏主界面 / 乐谱库 / 录制与回放 / 练习模式
        self.score_page = self._build_score_page()
        self.record_page = self._build_record_page()
        self.practice_page = self._build_practice_page()
        self.pages = QStackedWidget()
        self.pages.setObjectName("Pages")
        self.pages.addWidget(self.main_page)
        self.pages.addWidget(self.score_page)
        self.pages.addWidget(self.record_page)
        self.pages.addWidget(self.practice_page)
        outer.addWidget(self.pages, 1)
        outer.addWidget(footer)

        # ---------------- 回放准备遮罩（覆盖整个窗口内容）
        self.overlay = QWidget(self.root)
        self.overlay.setObjectName("Overlay")
        self.overlay.setAttribute(Qt.WA_StyledBackground, True)
        self.overlay.hide()
        ov = QVBoxLayout(self.overlay)
        ov.setContentsMargins(20, 20, 20, 20)
        ov.setSpacing(4)
        ov.addStretch(1)
        self.ov_title = QLabel("准 备 回 放")
        self.ov_title.setObjectName("OverlayTitle")
        self.ov_title.setAlignment(Qt.AlignCenter)
        self.ov_num = QLabel("3")
        self.ov_num.setObjectName("OverlayNum")
        self.ov_num.setAlignment(Qt.AlignCenter)
        self.ov_desc = QLabel("")
        self.ov_desc.setObjectName("OverlayDesc")
        self.ov_desc.setAlignment(Qt.AlignCenter)
        self.ov_sub = QLabel("请切换到要演奏的窗口  ·  按 F9 或 Esc 取消")
        self.ov_sub.setObjectName("OverlaySub")
        self.ov_sub.setAlignment(Qt.AlignCenter)
        ov.addWidget(self.ov_title)
        ov.addWidget(self.ov_num, 0, Qt.AlignHCenter)
        ov.addWidget(self.ov_desc)
        ov.addSpacing(6)
        ov.addWidget(self.ov_sub)
        ov.addStretch(1)

    # ------------------------------------------------------------ 卡片：按键映射
    def _build_mapping_card(self, parent_layout):
        card, v, head = self._card("按键映射")
        self.map_badge = QLabel("0 个按键")
        self.map_badge.setObjectName("Badge")
        head.addSpacing(2)
        head.addWidget(self.map_badge)
        head.addStretch(1)
        tip = QLabel("按 F8 启用后叠加生效")
        tip.setObjectName("Hint")
        head.addWidget(tip)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        tools.setContentsMargins(0, 0, 0, 0)
        self.add_btn = QPushButton("＋ 添加按键")
        self.add_btn.setCursor(Qt.PointingHandCursor)
        self.add_btn.setToolTip("捕获键盘上的任意按键，把它变成一个钢琴触发键")
        self.del_btn = QPushButton("删除")
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.setToolTip("删除当前选中的物理按键映射")
        self.restore_map_btn = QPushButton("恢复默认")
        self.restore_map_btn.setCursor(Qt.PointingHandCursor)
        self.restore_map_btn.setToolTip("恢复默认按键映射")
        self.clear_map_btn = QPushButton("清空")
        self.clear_map_btn.setCursor(Qt.PointingHandCursor)
        self.clear_map_btn.setToolTip("清空全部按键映射")
        for b in (self.add_btn, self.del_btn, self.restore_map_btn, self.clear_map_btn):
            b.setFocusPolicy(Qt.NoFocus)
        tools.addWidget(self.add_btn)
        tools.addWidget(self.del_btn)
        tools.addWidget(self.restore_map_btn)
        tools.addStretch(1)
        tools.addWidget(self.clear_map_btn)
        v.addLayout(tools)

        self.keyboard_widget = KeyboardWidget()
        self.keyboard_widget.setToolTip("高亮 = 已映射 · 金色 = 当前选中；点击键盘上的按键，在下方选择和声或琴键")
        v.addWidget(self.keyboard_widget)

        self.map_hint = QLabel("金色按键为当前选中，高亮按键为已映射。点击键盘上的按键后，在下方选择和声或点击琴键设置它触发的音（可多选，1 对多）。")
        self.map_hint.setObjectName("Hint")
        self.map_hint.setWordWrap(True)
        v.addWidget(self.map_hint)
        parent_layout.addWidget(card, 0)

    # ------------------------------------------------------------ 卡片：录制与回放
    def _build_record_card(self, parent_layout):
        card, v, head = self._card("录制列表")
        self.rec_badge = QLabel("0 个事件")
        self.rec_badge.setObjectName("Badge")
        head.addSpacing(2)
        head.addWidget(self.rec_badge)
        head.addStretch(1)
        sp = QLabel("速度")
        sp.setObjectName("Hint")
        head.addWidget(sp)
        self.speed_combo = QComboBox()
        self.speed_combo.setFocusPolicy(Qt.NoFocus)
        self.speed_combo.setCursor(Qt.PointingHandCursor)
        for label, val in (("0.5×", 0.5), ("0.75×", 0.75), ("1.0×", 1.0), ("1.25×", 1.25), ("1.5×", 1.5), ("2.0×", 2.0)):
            self.speed_combo.addItem(label, val)
        self.speed_combo.setFixedWidth(76)
        self.speed_combo.setToolTip("回放速度（只影响回放，不改变录制内容）")
        head.addWidget(self.speed_combo)
        self.precount_chk = QCheckBox("2 秒准备")
        self.precount_chk.setFocusPolicy(Qt.NoFocus)
        self.precount_chk.setCursor(Qt.PointingHandCursor)
        self.precount_chk.setToolTip("回放前留出 2 秒倒计时，方便切换到游戏 / 聊天窗口（F9 或 Esc 可取消）")
        head.addSpacing(4)
        head.addWidget(self.precount_chk)
        v.addLayout(head)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)
        ctrl.setContentsMargins(0, 0, 0, 0)
        self.rec_btn = QPushButton("● 开始录制")
        self.rec_btn.setObjectName("RecButton")
        self.rec_btn.setProperty("recording", False)
        self.rec_btn.setCursor(Qt.PointingHandCursor)
        self.rec_btn.setFocusPolicy(Qt.NoFocus)
        self.rec_btn.setToolTip("记录已映射按键的触发（原按键仍照常生效）；若映射未启用会自动启用")
        ctrl.addWidget(self.rec_btn)
        self.rec_clear_btn = QPushButton("清空")
        self.rec_clear_btn.setCursor(Qt.PointingHandCursor)
        self.rec_clear_btn.setFocusPolicy(Qt.NoFocus)
        self.rec_clear_btn.setToolTip("清空当前录制列表")
        ctrl.addWidget(self.rec_clear_btn)
        ctrl.addStretch(1)
        self.play_sel_btn = QPushButton("▶ 回放所选")
        self.play_sel_btn.setProperty("kind", "accent")
        self.play_sel_btn.setCursor(Qt.PointingHandCursor)
        self.play_sel_btn.setFocusPolicy(Qt.NoFocus)
        self.play_sel_btn.setToolTip("只回放选中事件对应的时间段（按住 Shift / Ctrl 可多选）")
        ctrl.addWidget(self.play_sel_btn)
        self.play_all_btn = QPushButton("▶ 回放全部")
        self.play_all_btn.setProperty("kind", "accent")
        self.play_all_btn.setCursor(Qt.PointingHandCursor)
        self.play_all_btn.setFocusPolicy(Qt.NoFocus)
        self.play_all_btn.setToolTip("按录制时的节奏回放全部事件")
        ctrl.addWidget(self.play_all_btn)
        v.addLayout(ctrl)

        self.rec_tree = QTreeWidget()
        self.rec_tree.setColumnCount(4)
        self.rec_tree.setHeaderLabels(["#", "时间 (s)", "物理键", "触发的音"])
        self.rec_tree.setRootIsDecorated(False)
        self.rec_tree.setUniformRowHeights(True)
        self.rec_tree.setAlternatingRowColors(True)
        self.rec_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.rec_tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rec_tree.setFocusPolicy(Qt.NoFocus)
        self.rec_tree.setIndentation(0)
        self.rec_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rec_tree.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        rh = self.rec_tree.header()
        rh.setStretchLastSection(False)
        rh.setHighlightSections(False)
        rh.setSectionsClickable(False)
        rh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        rh.setSectionResizeMode(0, QHeaderView.Fixed)
        rh.setSectionResizeMode(1, QHeaderView.Fixed)
        rh.setSectionResizeMode(2, QHeaderView.Fixed)
        rh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.rec_tree.setColumnWidth(0, 46)
        self.rec_tree.setColumnWidth(1, 82)
        self.rec_tree.setColumnWidth(2, 92)
        self.rec_tree.setMinimumHeight(80)
        v.addWidget(self.rec_tree, 1)

        self.rec_info = QLabel("还没有录制 · 启用映射后点击「开始录制」记下你的演奏。")
        self.rec_info.setObjectName("Hint")
        v.addWidget(self.rec_info)
        parent_layout.addWidget(card, 1)

    # ------------------------------------------------------------ 页面：录制与回放
    def _build_record_page(self):
        page = QWidget()
        page.setObjectName("StackPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(11)

        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 4, 2)
        head.setSpacing(8)
        bar = QFrame()
        bar.setObjectName("AccentBar")
        bar.setFixedSize(3, 16)
        title = QLabel("录制与回放")
        title.setObjectName("PageTitle")
        head.addWidget(bar)
        head.addWidget(title)
        head.addStretch(1)
        tip = QLabel("录制已映射按键的触发 · 在列表按住 Shift 可多选任意一段回放 · 速度与 2 秒准备倒计时只影响回放")
        tip.setObjectName("Hint")
        head.addWidget(tip)
        v.addLayout(head)

        self._build_record_card(v)
        return page

    # ------------------------------------------------------------ 页面：练习模式
    def _build_practice_page(self):
        page = QWidget()
        page.setObjectName("StackPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(11)

        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 4, 2)
        head.setSpacing(8)
        bar = QFrame()
        bar.setObjectName("AccentBar")
        bar.setFixedSize(3, 16)
        title = QLabel("练习模式")
        title.setObjectName("PageTitle")
        self.practice_badge = QLabel("未开始")
        self.practice_badge.setObjectName("Badge")
        head.addWidget(bar)
        head.addWidget(title)
        head.addSpacing(2)
        head.addWidget(self.practice_badge)
        head.addStretch(1)
        tip = QLabel("使用乐谱自带的按键映射 · 照着乐谱文本逐键弹奏 · 弹对自动前进，弹错计数不前进")
        tip.setObjectName("Hint")
        head.addWidget(tip)
        v.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.setContentsMargins(0, 0, 0, 0)

        # ---- 左：选择练习乐谱 + 乐谱按键配置
        lcard, lv, lhead = self._card("练习乐谱")
        self.practice_score_badge = QLabel("0 份可选")
        self.practice_score_badge.setObjectName("Badge")
        lhead.addSpacing(2)
        lhead.addWidget(self.practice_score_badge)
        lhead.addStretch(1)

        self.practice_combo = QComboBox()
        self.practice_combo.setFocusPolicy(Qt.NoFocus)
        self.practice_combo.setCursor(Qt.PointingHandCursor)
        self.practice_combo.setMaxVisibleItems(14)
        self.practice_combo.setToolTip("从乐谱库选择要练习的乐谱（内置预设与导入 / 导出的乐谱）")
        lv.addWidget(self.practice_combo)

        self.practice_meta = QLabel("选择一份乐谱后即可开始练习。")
        self.practice_meta.setObjectName("ScoreMeta")
        self.practice_meta.setWordWrap(True)
        lv.addWidget(self.practice_meta)

        map_head = QHBoxLayout()
        map_head.setSpacing(8)
        map_title = QLabel("乐谱按键配置")
        map_title.setObjectName("GroupTitle")
        self.practice_map_info = QLabel("")
        self.practice_map_info.setObjectName("Hint")
        map_head.addWidget(map_title)
        map_head.addStretch(1)
        map_head.addWidget(self.practice_map_info)
        lv.addLayout(map_head)

        self.practice_map_edit = QPlainTextEdit()
        self._style_score_text_edit(self.practice_map_edit)
        self.practice_map_edit.setPlaceholderText("（这份乐谱没有按键映射）")
        self.practice_map_edit.setMinimumHeight(150)
        lv.addWidget(self.practice_map_edit, 1)

        lhint = QLabel("开始练习时会临时把这份乐谱的按键映射应用到键盘（不改动你保存的映射），结束练习或离开页面后自动恢复原映射与映射开关。")
        lhint.setObjectName("Hint")
        lhint.setWordWrap(True)
        lv.addWidget(lhint)
        lcard.setMinimumWidth(300)
        lcard.setMaximumWidth(400)
        body.addWidget(lcard, 4)

        # ---- 右：弹奏练习
        rcard, rv, rhead = self._card("弹奏练习")
        self.practice_state_badge = QLabel("未开始")
        self.practice_state_badge.setObjectName("Badge")
        self.practice_progress_badge = QLabel("0 / 0")
        self.practice_progress_badge.setObjectName("Badge")
        rhead.addSpacing(2)
        rhead.addWidget(self.practice_state_badge)
        rhead.addStretch(1)
        rhead.addWidget(self.practice_progress_badge)

        self.practice_title = QLabel("在左侧选择一份乐谱")
        self.practice_title.setObjectName("ScoreTitle")
        self.practice_title.setWordWrap(True)
        rv.addWidget(self.practice_title)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)
        ctrl.setContentsMargins(0, 0, 0, 0)
        self.practice_start_btn = QPushButton("▶ 开始练习")
        self.practice_start_btn.setProperty("kind", "accent")
        self.practice_start_btn.setCursor(Qt.PointingHandCursor)
        self.practice_start_btn.setFocusPolicy(Qt.NoFocus)
        self.practice_start_btn.setToolTip("临时应用乐谱的按键映射，并开始跟着乐谱文本弹奏")
        self.practice_stop_btn = QPushButton("■ 结束练习")
        self.practice_stop_btn.setCursor(Qt.PointingHandCursor)
        self.practice_stop_btn.setFocusPolicy(Qt.NoFocus)
        self.practice_stop_btn.setToolTip("结束本次练习并恢复原按键映射与映射开关（练习中按 F9 或 Esc 也可以结束）")
        self.practice_stop_btn.setEnabled(False)
        ctrl.addWidget(self.practice_start_btn)
        ctrl.addWidget(self.practice_stop_btn)
        ctrl.addStretch(1)
        ctrl_tip = QLabel("练习中按 F9 / Esc 结束")
        ctrl_tip.setObjectName("Hint")
        ctrl.addWidget(ctrl_tip)
        rv.addLayout(ctrl)

        self.practice_stats = QLabel("进度 0 / 0  ·  正确率 100.0%  ·  错误 0 次  ·  用时 0.0 秒")
        self.practice_stats.setObjectName("PracticeStats")
        rv.addWidget(self.practice_stats)

        self.practice_text = PracticeTextView()
        self.practice_text.setToolTip("照着高亮的字符弹奏：金色 = 当前要弹的字符，绿色 = 已弹对，灰色 = 待弹")
        rv.addWidget(self.practice_text, 1)

        self.practice_next = QLabel("点击「开始练习」，照着乐谱文本依次按下键盘上的对应按键。")
        self.practice_next.setObjectName("PracticeNext")
        self.practice_next.setWordWrap(True)
        rv.addWidget(self.practice_next)

        self.practice_result = QLabel("")
        self.practice_result.setObjectName("PracticeResult")
        self.practice_result.setWordWrap(True)
        self.practice_result.setVisible(False)
        rv.addWidget(self.practice_result)

        self.practice_keyboard = KeyboardWidget()
        self.practice_keyboard.setToolTip("乐谱的按键映射：亮金色 = 下一个要按的键，暗金色 = 乐谱里映射的键")
        rv.addWidget(self.practice_keyboard)

        self.practice_key_hint = QLabel("键盘按乐谱配置高亮：金色 = 下一个要按的键，暗金 = 乐谱里映射的键。")
        self.practice_key_hint.setObjectName("Hint")
        self.practice_key_hint.setWordWrap(True)
        rv.addWidget(self.practice_key_hint)

        body.addWidget(rcard, 6)
        v.addLayout(body, 1)
        return page

    # ------------------------------------------------------------ 卡片：映射编辑
    def _build_edit_card(self, parent_layout):
        card, v, head = self._card("映射编辑")
        self.sel_chip = QLabel("未选择按键")
        self.sel_chip.setObjectName("KeyChip")
        self.sel_chip.setProperty("active", False)
        head.addSpacing(2)
        head.addWidget(self.sel_chip)
        head.addStretch(1)
        self.edit_count = QLabel("")
        self.edit_count.setObjectName("Hint")
        head.addWidget(self.edit_count)

        self.edit_hint = QLabel("")
        self.edit_hint.setObjectName("Hint")
        self.edit_hint.setWordWrap(True)
        self.edit_hint.setMinimumHeight(30)
        v.addWidget(self.edit_hint)

        # 和声下拉：一键为当前物理键套用整组和弦音
        chord_row = QHBoxLayout()
        chord_row.setSpacing(8)
        chord_row.setContentsMargins(0, 0, 0, 0)
        chord_lbl = QLabel("和声")
        chord_lbl.setObjectName("GroupTitle")
        self.chord_combo = QComboBox()
        self.chord_combo.setFocusPolicy(Qt.NoFocus)
        self.chord_combo.setCursor(Qt.PointingHandCursor)
        self.chord_combo.setMinimumWidth(240)
        self.chord_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.chord_combo.setMaxVisibleItems(16)
        self.chord_combo.setToolTip("选择常用和弦，一键为当前选中的物理键设置整组和弦音；也可以直接在下方琴键逐个点选（自定义）")
        self.chord_combo.addItem("自定义（逐个点击下方琴键选音）", None)
        for label, _notes in CHORD_PRESETS:
            self.chord_combo.addItem(label, label)
        chord_row.addWidget(chord_lbl)
        chord_row.addWidget(self.chord_combo, 1)
        chord_tip = QLabel("选和弦自动套用全部和弦音")
        chord_tip.setObjectName("Hint")
        chord_row.addWidget(chord_tip)
        v.addLayout(chord_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.setContentsMargins(0, 2, 0, 2)
        self.key_buttons: dict[str, PianoKeyButton] = {}
        for r, (group_name, notes) in enumerate(OCTAVE_GROUPS):
            gl = QLabel(group_name)
            gl.setObjectName("OctaveLabel")
            gl.setFixedWidth(30)
            grid.addWidget(gl, r, 0)
            for c, note in enumerate(notes):
                btn = PianoKeyButton(note)
                btn.clicked.connect(lambda checked=False, n=note: self._on_piano_clicked(n))
                self.key_buttons[note] = btn
                grid.addWidget(btn, r, c + 1)
        for c in range(1, 8):
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.setContentsMargins(0, 2, 0, 0)
        legend = QLabel("映射只叠加本地音与录制，不替换按键")
        legend.setObjectName("Hint")
        foot.addWidget(legend)
        foot.addStretch(1)
        v.addLayout(foot)
        v.addStretch(1)
        parent_layout.addWidget(card, 11)

    # ------------------------------------------------------------ 卡片：按键映射方案
    def _build_scheme_card(self, parent_layout):
        card, v, head = self._card("按键映射方案")
        self.scheme_badge = QLabel("0 个方案")
        self.scheme_badge.setObjectName("Badge")
        head.addSpacing(2)
        head.addWidget(self.scheme_badge)
        head.addStretch(1)
        tip = QLabel("保存当前映射并命名，随时一键切换")
        tip.setObjectName("Hint")
        head.addWidget(tip)

        self.scheme_list = QListWidget()
        self.scheme_list.setObjectName("ScoreList")
        self.scheme_list.setFocusPolicy(Qt.NoFocus)
        self.scheme_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.scheme_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scheme_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.scheme_list.setSpacing(4)
        self.scheme_list.setMinimumHeight(96)
        v.addWidget(self.scheme_list, 1)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        row1.setContentsMargins(0, 0, 0, 0)
        self.scheme_save_btn = QPushButton("＋ 保存当前映射…")
        self.scheme_save_btn.setProperty("kind", "accent")
        self.scheme_save_btn.setCursor(Qt.PointingHandCursor)
        self.scheme_save_btn.setFocusPolicy(Qt.NoFocus)
        self.scheme_save_btn.setToolTip("把当前按键映射保存为一个方案，并给它起个名字（同名方案可选择覆盖）")
        self.scheme_update_btn = QPushButton("更新所选")
        self.scheme_update_btn.setCursor(Qt.PointingHandCursor)
        self.scheme_update_btn.setFocusPolicy(Qt.NoFocus)
        self.scheme_update_btn.setToolTip("用当前按键映射覆盖列表中选中的方案")
        row1.addWidget(self.scheme_save_btn)
        row1.addWidget(self.scheme_update_btn)
        row1.addStretch(1)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.setContentsMargins(0, 0, 0, 0)
        self.scheme_apply_btn = QPushButton("应用方案")
        self.scheme_apply_btn.setProperty("kind", "accent")
        self.scheme_apply_btn.setCursor(Qt.PointingHandCursor)
        self.scheme_apply_btn.setFocusPolicy(Qt.NoFocus)
        self.scheme_apply_btn.setToolTip("把选中的方案应用到当前键盘（自动备份原映射，可在乐谱库页面一键还原）")
        self.scheme_rename_btn = QPushButton("重命名…")
        self.scheme_rename_btn.setCursor(Qt.PointingHandCursor)
        self.scheme_rename_btn.setFocusPolicy(Qt.NoFocus)
        self.scheme_rename_btn.setToolTip("修改选中方案的名称")
        self.scheme_delete_btn = QPushButton("删除")
        self.scheme_delete_btn.setCursor(Qt.PointingHandCursor)
        self.scheme_delete_btn.setFocusPolicy(Qt.NoFocus)
        self.scheme_delete_btn.setToolTip("删除选中的方案（不会改变当前正在使用的映射）")
        row2.addWidget(self.scheme_apply_btn)
        row2.addWidget(self.scheme_rename_btn)
        row2.addStretch(1)
        row2.addWidget(self.scheme_delete_btn)
        v.addLayout(row2)

        self.scheme_hint = QLabel("保存时会记下当前全部按键映射；应用方案前会自动备份当前映射，可在「乐谱库」页面点「还原原映射」恢复。")
        self.scheme_hint.setObjectName("Hint")
        self.scheme_hint.setWordWrap(True)
        v.addWidget(self.scheme_hint)
        parent_layout.addWidget(card, 10)

    # ------------------------------------------------------------ 页面：乐谱库
    @staticmethod
    def _style_score_text_edit(edit: QPlainTextEdit):
        edit.setObjectName("ScoreText")
        edit.setReadOnly(True)
        edit.setFocusPolicy(Qt.NoFocus)
        edit.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        edit.setPlaceholderText("（这份乐谱的输入序列中没有可显示的文本字符）")
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPixelSize(14)
        edit.setFont(font)

    def _build_score_page(self):
        page = QWidget()
        page.setObjectName("StackPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(11)

        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 4, 2)
        head.setSpacing(8)
        bar = QFrame()
        bar.setObjectName("AccentBar")
        bar.setFixedSize(3, 16)
        title = QLabel("乐谱库")
        title.setObjectName("PageTitle")
        self.lib_count_label = QLabel("0 份乐谱")
        self.lib_count_label.setObjectName("Badge")
        head.addWidget(bar)
        head.addWidget(title)
        head.addSpacing(2)
        head.addWidget(self.lib_count_label)
        head.addStretch(1)
        tip = QLabel("导入过的乐谱会自动记住（重启后仍在）· 右侧显示乐谱信息与文本显示")
        tip.setObjectName("Hint")
        head.addWidget(tip)
        v.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.setContentsMargins(0, 0, 0, 0)

        # ---- 左：乐谱列表
        lcard, lv, lhead = self._card("乐谱列表")
        lhint = QLabel("选择一份乐谱查看右侧信息")
        lhint.setObjectName("Hint")
        lhead.addSpacing(2)
        lhead.addWidget(lhint)
        lhead.addStretch(1)
        self.lib_import_btn = QPushButton("导入乐谱…")
        self.lib_import_btn.setCursor(Qt.PointingHandCursor)
        self.lib_import_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_import_btn.setToolTip("导入 .json 乐谱：自动记入乐谱库（复制副本），下次启动仍保留")
        lhead.addWidget(self.lib_import_btn)

        self.lib_list = QListWidget()
        self.lib_list.setObjectName("ScoreList")
        self.lib_list.setFocusPolicy(Qt.NoFocus)
        self.lib_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lib_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lib_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lib_list.setSpacing(4)
        lv.addWidget(self.lib_list, 1)
        lhint2 = QLabel("内置 2 份预设乐谱；导入 / 导出的乐谱会复制到 data\\score_library 并记住，原文件移走也不影响。")
        lhint2.setObjectName("Hint")
        lhint2.setWordWrap(True)
        lv.addWidget(lhint2)
        lcard.setMinimumWidth(300)
        lcard.setMaximumWidth(420)
        body.addWidget(lcard, 4)

        # ---- 右：乐谱信息
        rcard, rv, rhead = self._card("乐谱信息")
        self.lib_kind_badge = QLabel("未选择")
        self.lib_kind_badge.setObjectName("Badge")
        rhead.addSpacing(2)
        rhead.addWidget(self.lib_kind_badge)
        rhead.addStretch(1)
        rv.addLayout(rhead)

        self.lib_name_label = QLabel("在左侧选择一份乐谱")
        self.lib_name_label.setObjectName("ScoreTitle")
        self.lib_name_label.setWordWrap(True)
        rv.addWidget(self.lib_name_label)
        self.lib_meta_label = QLabel("左侧列出内置预设与曾经导入 / 导出的乐谱；选择后这里会显示事件数、时长、映射数量与文本显示。")
        self.lib_meta_label.setObjectName("ScoreMeta")
        self.lib_meta_label.setWordWrap(True)
        self.lib_meta_label.setMinimumHeight(34)
        rv.addWidget(self.lib_meta_label)
        self.lib_source_label = QLabel("")
        self.lib_source_label.setObjectName("Hint")
        self.lib_source_label.setWordWrap(True)
        rv.addWidget(self.lib_source_label)

        text_head = QHBoxLayout()
        text_head.setSpacing(8)
        text_title = QLabel("文本显示")
        text_title.setObjectName("GroupTitle")
        self.lib_text_info = QLabel("只显示输入序列中的字母、数字、符号与回车")
        self.lib_text_info.setObjectName("Hint")
        text_head.addWidget(text_title)
        text_head.addStretch(1)
        text_head.addWidget(self.lib_text_info)
        rv.addLayout(text_head)

        self.lib_text_edit = QPlainTextEdit()
        self._style_score_text_edit(self.lib_text_edit)
        self.lib_text_edit.setMinimumHeight(170)
        rv.addWidget(self.lib_text_edit, 1)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        btns.setContentsMargins(0, 0, 0, 0)
        self.lib_play_btn = QPushButton("▶ 回放乐谱")
        self.lib_play_btn.setProperty("kind", "accent")
        self.lib_play_btn.setCursor(Qt.PointingHandCursor)
        self.lib_play_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_play_btn.setToolTip("按乐谱内嵌的映射与按键序列直接回放")
        self.lib_practice_btn = QPushButton("练习乐谱")
        self.lib_practice_btn.setProperty("kind", "accent")
        self.lib_practice_btn.setCursor(Qt.PointingHandCursor)
        self.lib_practice_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_practice_btn.setToolTip("进入练习模式：使用这份乐谱的按键映射，照着乐谱文本逐键弹奏")
        self.lib_view_btn = QPushButton("查看乐谱")
        self.lib_view_btn.setCursor(Qt.PointingHandCursor)
        self.lib_view_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_view_btn.setToolTip("打开乐谱查看页面：音序总览、按键输入列表、按键映射、文本显示")
        self.lib_apply_btn = QPushButton("应用乐谱映射")
        self.lib_apply_btn.setCursor(Qt.PointingHandCursor)
        self.lib_apply_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_apply_btn.setToolTip("把乐谱的按键映射应用到当前键盘（自动备份原映射）")
        self.lib_restore_btn = QPushButton("还原原映射")
        self.lib_restore_btn.setCursor(Qt.PointingHandCursor)
        self.lib_restore_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_restore_btn.setToolTip("恢复到应用乐谱映射 / 方案之前备份的布局（可连续还原）")
        self.lib_delete_btn = QPushButton("删除乐谱")
        self.lib_delete_btn.setCursor(Qt.PointingHandCursor)
        self.lib_delete_btn.setFocusPolicy(Qt.NoFocus)
        self.lib_delete_btn.setToolTip("从乐谱库删除这份导入 / 导出的乐谱（内置预设不可删除）")
        btns.addWidget(self.lib_play_btn)
        btns.addWidget(self.lib_practice_btn)
        btns.addWidget(self.lib_view_btn)
        btns.addWidget(self.lib_apply_btn)
        btns.addWidget(self.lib_restore_btn)
        btns.addStretch(1)
        btns.addWidget(self.lib_delete_btn)
        rv.addLayout(btns)

        export_row = QHBoxLayout()
        export_row.setSpacing(8)
        export_row.setContentsMargins(0, 0, 0, 0)
        self.export_btn = QPushButton("导出当前录制…")
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.setFocusPolicy(Qt.NoFocus)
        self.export_btn.setToolTip("把当前录制（或选中片段）连同当前按键映射导出为乐谱，分享给别人")
        export_hint = QLabel("把「录制与回放」页面里的当前录制（或选中片段）连同当前映射导出为乐谱")
        export_hint.setObjectName("Hint")
        export_row.addWidget(self.export_btn)
        export_row.addWidget(export_hint, 1)
        rv.addLayout(export_row)

        self.map_state = QLabel("")
        self.map_state.setObjectName("MapState")
        self.map_state.setProperty("active", False)
        self.map_state.setWordWrap(True)
        self.map_state.setMinimumHeight(30)
        rv.addWidget(self.map_state)

        body.addWidget(rcard, 6)
        v.addLayout(body, 1)
        return page

    # ============================================================ 信号与初始值
    def _connect_signals(self):
        self.enable_btn.clicked.connect(lambda checked=False: self._on_enable_clicked())
        self.stop_btn.clicked.connect(lambda checked=False: self._request_stop_playback())
        self.sound_chk.toggled.connect(self._on_sound_toggled)
        self.add_btn.clicked.connect(lambda checked=False: self._on_add_clicked())
        self.del_btn.clicked.connect(lambda checked=False: self._on_delete_clicked())
        self.restore_map_btn.clicked.connect(lambda checked=False: self._on_restore_default_mapping())
        self.clear_map_btn.clicked.connect(lambda checked=False: self._on_clear_mapping())
        self.keyboard_widget.keyClicked.connect(self._on_keyboard_key)
        self.chord_combo.currentIndexChanged.connect(self._on_chord_selected)
        self.rec_tree.itemSelectionChanged.connect(self._on_record_selection_changed)
        self.rec_btn.clicked.connect(lambda checked=False: self._on_record_clicked())
        self.rec_clear_btn.clicked.connect(lambda checked=False: self._on_clear_records())
        self.play_sel_btn.clicked.connect(lambda checked=False: self._start_record_playback(True))
        self.play_all_btn.clicked.connect(lambda checked=False: self._start_record_playback(False))
        self.export_btn.clicked.connect(lambda checked=False: self._export_score())
        self.scheme_save_btn.clicked.connect(lambda checked=False: self._on_scheme_save())
        self.scheme_update_btn.clicked.connect(lambda checked=False: self._on_scheme_update())
        self.scheme_apply_btn.clicked.connect(lambda checked=False: self._on_scheme_apply())
        self.scheme_rename_btn.clicked.connect(lambda checked=False: self._on_scheme_rename())
        self.scheme_delete_btn.clicked.connect(lambda checked=False: self._on_scheme_delete())
        self.scheme_list.currentRowChanged.connect(lambda _row: self._refresh_controls())
        self.scheme_list.itemDoubleClicked.connect(lambda _item: self._on_scheme_apply())
        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)
        self.precount_chk.toggled.connect(self._on_precount_changed)
        self.nav_main_btn.clicked.connect(lambda checked=False: self._show_page(0))
        self.nav_scores_btn.clicked.connect(lambda checked=False: self._show_page(1))
        self.nav_record_btn.clicked.connect(lambda checked=False: self._show_page(2))
        self.nav_practice_btn.clicked.connect(lambda checked=False: self._show_page(3))
        self.practice_combo.currentIndexChanged.connect(self._on_practice_score_changed)
        self.practice_start_btn.clicked.connect(lambda checked=False: self._start_practice())
        self.practice_stop_btn.clicked.connect(lambda checked=False: self._stop_practice())
        self.lib_import_btn.clicked.connect(lambda checked=False: self._import_score())
        self.lib_play_btn.clicked.connect(lambda checked=False: self._start_score_playback())
        self.lib_practice_btn.clicked.connect(lambda checked=False: self._practice_from_library())
        self.lib_view_btn.clicked.connect(lambda checked=False: self._open_score_viewer())
        self.lib_apply_btn.clicked.connect(lambda checked=False: self._apply_score_mapping())
        self.lib_restore_btn.clicked.connect(lambda checked=False: self._restore_mapping())
        self.lib_delete_btn.clicked.connect(lambda checked=False: self._delete_library_entry())
        self.lib_list.currentItemChanged.connect(self._on_library_current_changed)

    def _apply_initial_values(self):
        self.backend_label.setText("本地音效：" + self.sound.backend_label())
        self.sound_chk.blockSignals(True)
        self.sound_chk.setChecked(bool(self.engine.local_sound))
        self.sound_chk.blockSignals(False)
        idx = self.speed_combo.findData(float(self.cfg.speed))
        if idx < 0:
            vals = [float(self.speed_combo.itemData(i)) for i in range(self.speed_combo.count())]
            idx = min(range(len(vals)), key=lambda i: abs(vals[i] - float(self.cfg.speed)))
        self.speed_combo.blockSignals(True)
        self.speed_combo.setCurrentIndex(idx)
        self.speed_combo.blockSignals(False)
        self.cfg.speed = float(self.speed_combo.currentData())
        self.precount_chk.blockSignals(True)
        self.precount_chk.setChecked(self.cfg.precount > 0)
        self.precount_chk.blockSignals(False)

    def _center_on_screen(self):
        try:
            geo = QApplication.primaryScreen().availableGeometry()
            w, h = self.width(), self.height()
            x = geo.x() + max(0, (geo.width() - w) // 2)
            y = geo.y() + max(0, (geo.height() - h) // 2 - 8)
            self.move(x, y)
        except Exception:
            pass

    # ============================================================ 基础刷新
    def _set_status(self, text: str, kind: str = "info"):
        colors = {"info": "#aeb8cc", "ok": "#4fe0a8", "warn": "#f5c24f", "error": "#ff7a80"}
        color = colors.get(kind, colors["info"])
        dot = {"info": "#6e7890", "ok": "#35d69a", "warn": "#f5c24f", "error": "#ff5d62"}.get(kind, "#6e7890")
        self.status_dot.setStyleSheet("color: %s; font-size: 11px; background: transparent;" % dot)
        self.status_label.setStyleSheet("color: %s; font-size: 12px; background: transparent;" % color)
        self.status_label.setText(text)

    def _save_config(self):
        self.cfg.mapping = {int(vk): list(notes) for vk, notes in self.mapping.items() if notes}
        self.cfg.local_sound = bool(self.engine.local_sound)
        self.cfg.save()

    @staticmethod
    def _map_sort_key(vk: int):
        name = keys.vk_name(vk)
        if len(name) == 1 and name.isalpha():
            return (0, name)
        if len(name) == 1 and name.isdigit():
            return (1, name)
        return (2, name)

    def _refresh_enable_ui(self):
        on = bool(self.engine.enabled)
        if bool(self.enable_btn.property("on")) != on:
            self.enable_btn.setProperty("on", on)
            repolish(self.enable_btn)
        text = "● 已启用映射  ·  F8 旁路" if on else "▶ 启用映射  ·  F8"
        if self.enable_btn.text() != text:
            self.enable_btn.setText(text)

    def _refresh_mapping_ui(self, target_vk=_KEEP):
        target = self._selected_vk if target_vk is _KEEP else target_vk
        if target is not None and not keys.is_valid_mapping_key(target):
            target = None
        ordered = sorted(self.mapping.keys(), key=self._map_sort_key)
        if target is None and ordered:
            target = ordered[0]
        self._selected_vk = target
        self.map_badge.setText("%d 个按键" % len(self.mapping))
        self.keyboard_widget.set_state(self.mapping, target)
        self._refresh_editor()
        self._refresh_controls()

    def _refresh_editor(self):
        vk = self._selected_vk
        mapped = vk is not None and vk in self.mapping
        if vk is None:
            self.sel_chip.setText("未选择按键")
            if bool(self.sel_chip.property("active")):
                self.sel_chip.setProperty("active", False)
                repolish(self.sel_chip)
            self.edit_hint.setText("点击上方键盘上的按键选中它，然后在下方选择和声或点击琴键选择它触发的音。")
            self.edit_count.setText("")
            notes = []
        else:
            name = keys.vk_name(vk)
            notes = self.mapping.get(vk) or []
            self.sel_chip.setText("物理键 %s" % name)
            if not bool(self.sel_chip.property("active")):
                self.sel_chip.setProperty("active", True)
                repolish(self.sel_chip)
            if not mapped:
                self.edit_hint.setText("「%s」尚未映射 —— 在下方选择和声或点击琴键，即可为它添加映射。" % name)
                self.edit_count.setText("未映射")
            elif notes:
                self.edit_hint.setText("已选 %d 个音：%s。点击琴键可继续添加或取消（1 对多），也可以直接用上方「和声」下拉一键套用和弦。" % (len(notes), notes_label(notes)))
                self.edit_count.setText("%d 个音" % len(notes))
            else:
                self.edit_hint.setText("这个按键还没有选择触发的音 —— 在下方点击一个或多个琴键，或选择和声，它才会生效。")
                self.edit_count.setText("未选音")
        note_set = set(notes)
        for note, btn in self.key_buttons.items():
            want = note in note_set
            if btn.isChecked() != want:
                btn.setChecked(want)
            btn.update()
        self._refreshing_editor = True
        try:
            idx = 0
            if notes:
                label = match_chord(notes)
                if label:
                    found = self.chord_combo.findData(label)
                    if found >= 0:
                        idx = found
            self.chord_combo.setCurrentIndex(idx)
        finally:
            self._refreshing_editor = False

    def _refresh_controls(self):
        busy = self._is_busy_playback()
        capturing = self._capture is not None
        practicing = bool(self.practice_running)
        idle = (not busy) and (not capturing) and (not practicing)
        has_events = bool(self.record_events)
        sel = self._selected_record_range() is not None
        recording = bool(self.engine.recording)

        self._refresh_enable_ui()
        self.enable_btn.setEnabled(self._hook_ok and not capturing)
        self.add_btn.setEnabled(self._hook_ok and idle)
        self.del_btn.setEnabled(idle and self._selected_vk is not None and self._selected_vk in self.mapping)
        self.restore_map_btn.setEnabled(idle)
        self.clear_map_btn.setEnabled(idle and bool(self.mapping))
        self.keyboard_widget.setEnabled(idle)
        keys_enabled = idle and (self._selected_vk is not None) and keys.is_valid_mapping_key(self._selected_vk)
        for btn in self.key_buttons.values():
            if btn.isEnabled() != keys_enabled:
                btn.setEnabled(keys_enabled)
        self.chord_combo.setEnabled(keys_enabled)

        self.rec_btn.setEnabled(idle and self._hook_ok)   # 录制依赖全局键盘钩子
        self.rec_clear_btn.setEnabled(idle and (not recording) and has_events)
        self.play_sel_btn.setEnabled(idle and sel and has_events)
        self.play_all_btn.setEnabled(idle and has_events)
        self.stop_btn.setEnabled(busy)
        self.speed_combo.setEnabled(idle)
        self.precount_chk.setEnabled(idle)
        # 乐谱库页面的按钮
        has_lib = self._lib_score is not None and self._lib_score is self.score
        detail_entry = self.library.get_entry(self._detail_entry_id) if self._detail_entry_id else None
        self.lib_import_btn.setEnabled(idle)
        self.lib_play_btn.setEnabled(idle and has_lib and bool(self.score_schedule))
        self.lib_practice_btn.setEnabled(
            idle and self._lib_score is not None and bool(self._lib_score.events)
        )
        self.lib_view_btn.setEnabled(idle and self._lib_score is not None)
        self.lib_apply_btn.setEnabled(idle and has_lib and bool(self._lib_score.mapping))
        self.lib_restore_btn.setEnabled(idle and bool(self._restore_stack))
        self.lib_delete_btn.setEnabled(idle and detail_entry is not None and not detail_entry.is_preset)
        self.export_btn.setEnabled(idle)
        # 练习模式
        has_practice = (
            self.practice_score is not None
            and self.practice_session is not None
            and bool(self.practice_session.steps)
        )
        self.practice_combo.setEnabled(idle and self.practice_combo.count() > 0)
        self.practice_start_btn.setEnabled(idle and has_practice)
        self.practice_stop_btn.setEnabled(practicing)
        # 按键映射方案（主界面）
        has_scheme = self._selected_scheme_index() is not None
        has_mapping = any(self.mapping.values())
        self.scheme_save_btn.setEnabled(idle)
        self.scheme_update_btn.setEnabled(idle and has_scheme and has_mapping)
        self.scheme_apply_btn.setEnabled(idle and has_scheme)
        self.scheme_rename_btn.setEnabled(idle and has_scheme)
        self.scheme_delete_btn.setEnabled(idle and has_scheme)
        self.sound_chk.setEnabled(self.sound.available and not capturing)
        self._refresh_tray_menu()

    # ============================================================ 引擎消息轮询
    def _poll_events(self):
        if self._closing:
            return
        try:
            for _ in range(300):
                msg = self.engine.q.get_nowait()
                try:
                    self._dispatch(msg)
                except Exception as exc:  # 保证界面不因单条消息崩溃
                    self._set_status("处理事件时出错：%s" % exc, "error")
        except queue.Empty:
            pass

    def _dispatch(self, msg):
        kind = msg[0]
        if kind == "hook_ready":
            self._hook_ok = True
            self._refresh_controls()
            self._set_status("就绪 · 全局键盘钩子已就绪，按 F8 或点击「启用映射」开始弹奏。", "info")
        elif kind == "hook_error":
            self._hook_ok = False
            self._hook_error = msg[1]
            self._refresh_controls()
            self._set_status("全局键盘钩子安装失败（错误码 %s）：按键映射与全局热键不可用" % msg[1], "error")
            QTimer.singleShot(0, self._show_hook_error)
        elif kind == "enabled":
            self._on_engine_enabled(bool(msg[1]))
        elif kind == "capture_phys":
            self._handle_capture_phys(int(msg[1]))
        elif kind == "capture_cancelled":
            self._handle_capture_cancelled()
        elif kind == "record":
            self._handle_record_event(msg[1], int(msg[2]), tuple(msg[3]))
        elif kind == "practice_key":
            self._handle_practice_key(int(msg[1]))
        elif kind == "stop_playback":
            if self.practice_running:
                self._stop_practice()
            else:
                self._request_stop_playback()
        elif kind == "playback_done":
            self._on_playback_done()

    def _show_hook_error(self):
        if self._closing:
            return
        show_alert(
            self, "键盘钩子不可用",
            "全局键盘钩子安装失败（错误码 %s）。\n\n"
            "物理按键映射、F8 / F9 全局热键将不可用；映射编辑、回放与乐谱导入导出仍然可以使用。\n\n"
            "可能原因：安全软件拦截了键盘钩子。" % self._hook_error,
            "error",
        )

    # ============================================================ 启用 / 旁路
    def _on_enable_clicked(self):
        if not self._hook_ok or self._capture is not None:
            return
        self.engine.set_enabled(not self.engine.enabled)
        self._on_engine_enabled(self.engine.enabled)

    def _on_engine_enabled(self, enabled: bool):
        self._refresh_enable_ui()
        if self.practice_running:
            if enabled:
                self._set_status("练习中 · 声音已开启：弹对的键会按乐谱映射发声（F8 可切换旁路，按键计数不受影响）。", "warn")
            else:
                self._set_status("练习中 · 已旁路本地音效：仍会记录你按下的键并判定对错，只是不发声（再按 F8 恢复声音）。", "warn")
        elif self.engine.recording:
            if enabled:
                self._set_status("正在录制 · 映射已启用：按下的已映射按键照常生效，同时被记录并触发钢琴音（F8 可旁路）。", "warn")
            else:
                self._set_status("录制中 · 映射已旁路：按键照常使用，但不会被记录（再按 F8 可恢复启用）。", "warn")
        elif enabled:
            self._set_status("已启用映射 · 原按键照常生效，同时叠加触发钢琴音（Ctrl / Alt / Win 组合键不触发）；再按 F8 旁路。", "ok")
        else:
            self._set_status("已旁路 · 仅作为普通键盘使用，所有按键功能保持不变。", "info")
        self._refresh_controls()

    # ============================================================ 映射编辑
    def _on_keyboard_key(self, vk: int):
        try:
            vk = int(vk)
        except Exception:
            return
        if not keys.is_valid_mapping_key(vk):
            return
        if self._is_busy_playback() or self._capture is not None:
            return
        self._selected_vk = vk
        self._refresh_mapping_ui(vk)
        name = keys.vk_name(vk)
        if vk in self.mapping:
            notes = self.mapping.get(vk) or []
            if notes:
                self._set_status("已选中物理键「%s」→ %s —— 在下方选择和声或点击琴键调整它触发的音。" % (name, notes_label(notes)), "info")
            else:
                self._set_status("已选中物理键「%s」（尚未选音）—— 在下方选择和声或点击琴键为它选择触发的音。" % name, "warn")
        else:
            self._set_status("已选中物理键「%s」（尚未映射）—— 在下方选择和声或点击琴键即可为它添加映射。" % name, "info")

    def _on_chord_selected(self, _idx):
        if self._refreshing_editor:
            return
        label = self.chord_combo.currentData()
        if not label:
            return
        if self._is_busy_playback() or self._capture is not None:
            self._refresh_editor()
            return
        vk = self._selected_vk
        if vk is None or not keys.is_valid_mapping_key(vk):
            self._refresh_editor()
            self._set_status("请先在上方键盘上选择一个物理按键，再选择和声。", "warn")
            return
        notes = list(CHORD_BY_LABEL.get(label, ()))
        if not notes:
            self._refresh_editor()
            return
        self.mapping[vk] = notes
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(vk)
        name = keys.vk_name(vk)
        self._set_status("%s → %s（已套用 %s）。" % (name, notes_label(notes), label), "ok")

    def _on_piano_clicked(self, note: str):
        if self._is_busy_playback() or self._capture is not None:
            self._refresh_editor()
            return
        vk = self._selected_vk
        if vk is None or not keys.is_valid_mapping_key(vk):
            self._set_status("请先在上方键盘上选择或添加一个物理按键，再为它选择触发的音。", "warn")
            self._refresh_editor()
            return
        if vk not in self.mapping:
            self.mapping[vk] = []
        notes = list(self.mapping.get(vk, []))
        if note in notes:
            notes.remove(note)
        else:
            notes.append(note)
        picked = set(notes)
        notes = [n for n in NOTES if n in picked]
        self.mapping[vk] = notes
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(vk)
        name = keys.vk_name(vk)
        if not notes:
            self._set_status("%s 当前没有选择任何音，不会触发；可以继续点击琴键，或点击「删除」移除这个映射。" % name, "warn")
        elif note in notes and len(notes) == 1:
            self._set_status("%s → %s（输出与原本按键一致）。" % (name, note), "ok")
        elif note in notes:
            self._set_status("%s → %s（1 对 %d 多音）。" % (name, notes_label(notes), len(notes)), "ok")
        else:
            self._set_status("已取消 %s，%s 现在触发 %s。" % (note, name, notes_label(notes)), "info")

    def _on_add_clicked(self):
        self._begin_capture()

    def _on_delete_clicked(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        vk = self._selected_vk
        if vk is None or vk not in self.mapping:
            return
        del self.mapping[vk]
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(None)
        self._set_status("已删除物理键「%s」的映射（可按「恢复默认」重置全部映射）。" % keys.vk_name(vk), "info")

    def _on_restore_default_mapping(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        if not ask_confirm(
            self, "恢复默认映射",
            "将把按键映射恢复为默认布局：\n\n"
            "低音 ZXCVBNM → C3 ~ B3\n中音 ASDFGHJ → C4 ~ B4\n高音 QWERTYU → C5 ~ B5\n"
            "并附带「空格 = C4 · E4 · G4 和弦」示例。\n\n"
            "当前自定义的按键映射会被覆盖。",
            yes_text="恢复默认", no_text="取消",
        ):
            return
        self.mapping = default_mapping()
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(None)
        self._set_status("已恢复默认按键映射（空格 = C4 · E4 · G4 和弦示例）。", "ok")

    def _on_clear_mapping(self):
        if self._is_busy_playback() or self._capture is not None or not self.mapping:
            return
        if not ask_confirm(
            self, "清空按键映射",
            "确定清空全部 %d 个按键映射吗？\n\n清空后启用映射不会触发任何音；之后可随时「恢复默认」。" % len(self.mapping),
            yes_text="清空映射", no_text="取消", danger=True,
        ):
            return
        self.mapping = {}
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(None)
        self._set_status("已清空全部按键映射。点击「恢复默认」可重置为默认布局。", "info")

    # ============================================================ 捕获按键
    def _begin_capture(self) -> bool:
        if not self._hook_ok:
            self._set_status("全局键盘钩子不可用，无法捕获键盘按键。", "error")
            return False
        if self._is_busy_playback():
            self._set_status("回放进行中，请先等待结束或按 F9 停止，再绑定按键。", "warn")
            return False
        if self._capture is not None:
            return False
        cap = ("phys",)
        self._capture = cap
        self.engine.set_capture(cap)
        self.add_btn.setText("请按键…")
        self._set_status("请按下键盘上要绑定的物理按键…（按 Esc 取消；Shift / Ctrl / Alt 放行）", "warn")
        self._refresh_controls()
        return True

    def _finish_capture_ui(self):
        self._capture = None
        if self.add_btn.text() != "＋ 添加按键":
            self.add_btn.setText("＋ 添加按键")
        self._refresh_controls()

    def _cancel_capture(self):
        if self._capture is None:
            return
        self.engine.set_capture(None)
        self._finish_capture_ui()

    def _handle_capture_phys(self, vk: int):
        if self._capture is None or self._capture[0] != "phys":
            return
        self._finish_capture_ui()
        existed = vk in self.mapping
        if not existed:
            self.mapping[vk] = []
            self._save_config()
            self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(vk)
        name = keys.vk_name(vk)
        if existed:
            self._set_status("「%s」已经存在映射，已为你选中；在下方选择和声或点击琴键即可调整它触发的音。" % name, "info")
        else:
            self._set_status("已添加物理键「%s」—— 请在下方选择和声或点击琴键，为它选择 1 个或多个音。" % name, "ok")

    def _handle_capture_cancelled(self):
        if self._capture is None:
            return
        self._finish_capture_ui()
        self._set_status("已取消绑定。", "info")

    # ============================================================ 乐谱查看
    def _open_score_viewer(self):
        if self._is_busy_playback() or self._capture is not None or self.score is None:
            return
        dlg = ScoreViewerDialog(self.score, self)
        dlg.exec()

    # ============================================================ 录制
    def _record_duration(self) -> float:
        return float(self.record_events[-1]["t"]) if self.record_events else 0.0

    def _update_record_button(self):
        rec = bool(self.engine.recording)
        if bool(self.rec_btn.property("recording")) != rec:
            self.rec_btn.setProperty("recording", rec)
            repolish(self.rec_btn)
        if rec:
            el = max(0.0, time.perf_counter() - self._rec_ui_start)
            self.rec_btn.setText("■ 停止录制  %d:%02d" % (int(el) // 60, int(el) % 60))
        elif self.rec_btn.text() != "● 开始录制":
            self.rec_btn.setText("● 开始录制")

    def _on_record_clicked(self):
        if self.engine.recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self):
        if not self._hook_ok:
            self._set_status("全局键盘钩子不可用，无法录制物理按键。", "error")
            return
        if self._is_busy_playback() or self._capture is not None:
            return
        if self.record_events:
            if not ask_confirm(
                self, "开始新的录制",
                "开始新的录制会清空当前录制列表（%d 个事件，时长 %.2f 秒）。\n\n是否继续？" % (len(self.record_events), self._record_duration()),
                yes_text="清空并开始录制", no_text="取消", danger=True,
            ):
                return
            self._reset_record_list()
        auto = False
        if not self.engine.enabled:
            self.engine.set_enabled(True)
            auto = True
            self._refresh_enable_ui()
        self._rec_ui_start = time.perf_counter()
        self.engine.start_recording()
        self._update_record_button()
        if auto:
            self._set_status("已自动启用映射并开始录制 · 按下的已映射按键照常生效，同时记录触发；完成后点「停止录制」。", "warn")
        else:
            self._set_status("正在录制 · 按下的已映射按键照常生效，同时记录触发（原按键功能不变；F8 旁路期间不记录）；完成后点「停止录制」。", "warn")
        self._refresh_controls()

    def _stop_recording(self, quiet: bool = False):
        if not self.engine.recording:
            return
        self.engine.stop_recording()
        self._update_record_button()
        if not quiet:
            n = len(self.record_events)
            if n:
                self._set_status("录制已停止：%d 个事件，时长 %.2f 秒。可在列表中按住 Shift 多选一段后点「回放所选」，或「回放全部」。" % (n, self._record_duration()), "ok")
            else:
                self._set_status("录制已停止，但没有记录到事件（映射未启用或没有按下已映射的按键）。", "warn")
        self._refresh_controls()

    def _handle_record_event(self, t, vk: int, notes: tuple):
        ev = {"t": round(float(t), 4), "vk": vk, "notes": notes}
        self.record_events.append(ev)
        idx = len(self.record_events) - 1
        item = QTreeWidgetItem([str(idx + 1), "%.3f" % ev["t"], keys.vk_name(vk), notes_label(notes)])
        item.setData(0, Qt.UserRole, idx)
        try:
            item.setTextAlignment(0, Qt.AlignRight | Qt.AlignVCenter)
            item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        except Exception:
            pass
        self.rec_tree.addTopLevelItem(item)
        self.rec_tree.scrollToBottom()
        self.rec_badge.setText("%d 个事件" % len(self.record_events))
        if not self.rec_tree.selectedItems():
            self._update_rec_info()
        self._refresh_controls()

    def _refresh_record_ui(self):
        self.rec_badge.setText("%d 个事件" % len(self.record_events))
        self._update_rec_info()

    def _reset_record_list(self):
        self.record_events.clear()
        self.rec_tree.clear()
        self.rec_badge.setText("0 个事件")
        self._update_rec_info()
        self._refresh_controls()

    def _on_clear_records(self):
        if self.engine.recording or self._is_busy_playback() or not self.record_events:
            return
        if not ask_confirm(
            self, "清空录制",
            "确定清空当前录制列表的 %d 个事件吗？\n\n此操作不可撤销（已导出的乐谱文件不受影响）。" % len(self.record_events),
            yes_text="清空录制", no_text="取消", danger=True,
        ):
            return
        self._reset_record_list()
        self._set_status("已清空录制列表。", "info")

    def _selected_record_range(self):
        sel = self.rec_tree.selectedItems()
        if not sel:
            return None
        idxs = []
        for it in sel:
            try:
                idxs.append(int(it.data(0, Qt.UserRole)))
            except Exception:
                pass
        idxs = [i for i in sorted(set(idxs)) if 0 <= i < len(self.record_events)]
        if not idxs:
            return None
        return (idxs[0], idxs[-1], len(idxs))

    def _on_record_selection_changed(self):
        self._update_rec_info()
        self._refresh_controls()

    def _update_rec_info(self):
        n = len(self.record_events)
        if n == 0:
            self.rec_info.setText("还没有录制 · 启用映射后点击「开始录制」记下你的演奏。")
            return
        rng = self._selected_record_range()
        if rng:
            lo, hi, cnt = rng
            t0 = float(self.record_events[lo]["t"])
            t1 = float(self.record_events[hi]["t"])
            if cnt == hi - lo + 1:
                self.rec_info.setText("已选 %d 个事件 · 时间段 %.3f → %.3f 秒（时长 %.2f 秒）· 点「回放所选」只播这一段" % (cnt, t0, t1, t1 - t0))
            else:
                self.rec_info.setText("已选 %d 行（不连续）→ 按首尾 %.3f → %.3f 秒回放（共 %d 个事件）" % (cnt, t0, t1, hi - lo + 1))
        else:
            self.rec_info.setText("共 %d 个事件 · 总时长 %.2f 秒 · 在列表按住 Shift 可多选任意一段回放" % (n, self._record_duration()))

    # ============================================================ 回放
    def _is_busy_playback(self) -> bool:
        return self._precount_left > 0 or self._pending_play is not None or self.playback.is_playing()

    def _start_record_playback(self, use_selection: bool):
        if self._is_busy_playback() or self._capture is not None:
            return
        if not self.record_events:
            return
        if use_selection:
            rng = self._selected_record_range()
            if rng is None:
                self._set_status("请先在录制列表中选择要回放的事件（按住 Shift 或拖动可多选）。", "warn")
                return
            lo, hi, cnt = rng
            events = self.record_events[lo:hi + 1]
            label = "录制片段（%d 个事件）" % (hi - lo + 1)
        else:
            events = self.record_events
            label = "全部录制（%d 个事件）" % len(events)
        schedule = build_schedule(events, self.mapping)
        if not schedule:
            self._set_status("所选内容里没有可播放的音（检查按键映射）。", "warn")
            return
        self._start_playback(schedule, label)

    def _start_score_playback(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        if self.score is None:
            return
        if not self.score_schedule:
            self._set_status("这份乐谱没有可播放的按键事件。", "warn")
            return
        self._start_playback(self.score_schedule, "乐谱《%s》" % self.score.name)

    def _start_playback(self, schedule, label: str):
        if self.engine.recording:
            self._stop_recording(quiet=True)
        speed = float(self.cfg.speed or 1.0)
        self._pending_play = (schedule, speed, label)
        self._stop_requested = False
        self.engine.set_playback_active(True)
        pre = int(self.cfg.precount or 0)
        if pre > 0:
            self._precount_left = pre
            self.ov_desc.setText(label)
            self.ov_num.setText(str(pre))
            self.overlay.setGeometry(self.root.rect())
            self.overlay.show()
            self.overlay.raise_()
            self._precount_timer.start()
            self._set_status("准备回放%s · 请切换到要演奏的窗口（%d 秒后开始；按 F9 或 Esc 取消）" % (label, pre), "warn")
        else:
            self._launch_pending_playback()
        self._refresh_controls()

    def _precount_tick(self):
        if self._precount_left <= 0:
            self._precount_timer.stop()
            return
        self._precount_left -= 1
        if self._precount_left > 0:
            self.ov_num.setText(str(self._precount_left))
        else:
            self._precount_timer.stop()
            self._launch_pending_playback()

    def _launch_pending_playback(self):
        self._precount_timer.stop()
        self._precount_left = 0
        self.overlay.hide()
        pending = self._pending_play
        if pending is None:
            self.engine.set_playback_active(False)
            self._refresh_controls()
            return
        self._pending_play = None
        schedule, speed, label = pending
        ok = self.playback.start(schedule, speed)
        if not ok:
            self.engine.set_playback_active(False)
            self._set_status("无法开始回放（上一次回放可能尚未结束）。", "error")
            self._refresh_controls()
            return
        self._play_total = float(schedule[-1][0]) / max(0.1, speed)
        self._play_started = time.perf_counter()
        self._update_play_button()
        self._set_status("正在回放%s · 按 F9 或 Esc 停止（回放期间物理按键照常使用）" % label, "ok")
        self._refresh_controls()

    def _update_play_button(self):
        if self.playback.is_playing():
            el = max(0.0, min(self._play_total, time.perf_counter() - self._play_started))
            self.stop_btn.setText("■ 停止回放  %.1f/%.1fs" % (el, self._play_total))
        elif self.stop_btn.text() != "■ 停止回放  F9":
            self.stop_btn.setText("■ 停止回放  F9")

    def _tick_states(self):
        if self._closing:
            return
        if self.engine.recording:
            self._update_record_button()
        if self.playback.is_playing():
            self._update_play_button()
        if self.practice_running and self.practice_session is not None:
            self._refresh_practice_stats()

    def _request_stop_playback(self):
        if self._precount_left > 0 or self._pending_play is not None:
            self._precount_timer.stop()
            self._pending_play = None
            self._precount_left = 0
            self.overlay.hide()
            self.engine.set_playback_active(False)
            self._set_status("已取消回放。", "info")
            self._refresh_controls()
            return
        if self.playback.is_playing():
            self._stop_requested = True
            self.playback.stop()
            self._set_status("正在停止回放…", "warn")

    def _on_playback_done(self):
        self._precount_timer.stop()
        self._precount_left = 0
        self._pending_play = None
        self.overlay.hide()
        self.stop_btn.setText("■ 停止回放  F9")
        if self._stop_requested:
            self._set_status("回放已停止。", "info")
        else:
            self._set_status("回放结束。", "ok")
        self._stop_requested = False
        self._refresh_controls()

    # ============================================================ 速度 / 准备 / 音效
    def _on_speed_changed(self, _idx):
        val = self.speed_combo.currentData()
        if val:
            self.cfg.speed = float(val)
            self._save_config()

    def _on_precount_changed(self, checked):
        self.cfg.precount = 2 if checked else 0
        self._save_config()

    def _on_sound_toggled(self, checked):
        self.engine.local_sound = bool(checked)
        self.sound.enabled = bool(checked)
        self._save_config()
        if checked:
            self._set_status("本地音效已开启（%s）。" % self.sound.backend_label(), "info")
        else:
            self._set_status("本地音效已关闭：回放仍会发送按键，但本机不发声。", "info")

    # ============================================================ 按键映射方案（保存 / 命名 / 应用）
    @staticmethod
    def _scheme_summary(scheme) -> str:
        mapping = scheme.get("mapping") or {}
        total_notes = sum(len(v or []) for v in mapping.values())
        return "%d 个按键 · %d 个音" % (len(mapping), total_notes)

    def _scheme_item_text(self, scheme) -> str:
        return "%s\n%s" % (scheme.get("name") or "未命名方案", self._scheme_summary(scheme))

    def _scheme_tooltip(self, scheme) -> str:
        mapping = scheme.get("mapping") or {}
        lines = ["方案：%s" % (scheme.get("name") or "未命名方案"), "共 %d 个按键" % len(mapping)]
        for i, vk in enumerate(sorted(mapping.keys(), key=self._map_sort_key)):
            if i >= 24:
                lines.append("… 其余 %d 个按键" % (len(mapping) - 24))
                break
            lines.append("%s → %s" % (keys.vk_name(vk), notes_label(mapping.get(vk))))
        return "\n".join(lines)

    def _selected_scheme_index(self) -> int | None:
        row = self.scheme_list.currentRow()
        if 0 <= row < len(self.cfg.schemes):
            return row
        return None

    def _refresh_scheme_ui(self, select_index=None):
        schemes = self.cfg.schemes
        self.scheme_list.blockSignals(True)
        self.scheme_list.clear()
        for scheme in schemes:
            item = QListWidgetItem(self._scheme_item_text(scheme))
            item.setSizeHint(QSize(0, 56))
            item.setToolTip(self._scheme_tooltip(scheme))
            self.scheme_list.addItem(item)
        if select_index is not None and 0 <= select_index < len(schemes):
            self.scheme_list.setCurrentRow(select_index)
        self.scheme_list.blockSignals(False)
        self.scheme_badge.setText("%d 个方案" % len(schemes))
        self._refresh_controls()

    def _mapping_snapshot(self) -> dict[int, list[str]]:
        return {int(vk): list(notes) for vk, notes in self.mapping.items() if notes}

    def _on_scheme_save(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        if not any(self.mapping.values()):
            self._set_status("当前没有可保存的按键映射（至少为一个物理键选择触发的音）。", "warn")
            return
        default = "方案 %d" % (len(self.cfg.schemes) + 1)
        name = ask_text(
            self, "保存按键映射方案",
            "为当前按键映射起个名字（最多 40 个字符）：",
            default=default, ok_text="保存",
        )
        if name is None:
            return
        name = str(name).strip()[:40]
        if not name:
            return
        snapshot = self._mapping_snapshot()
        existing = next((i for i, s in enumerate(self.cfg.schemes) if s.get("name") == name), None)
        if existing is not None:
            if not ask_confirm(
                self, "覆盖方案",
                "已存在同名方案《%s》，是否用当前映射覆盖它？" % name,
                yes_text="覆盖保存", no_text="取消", danger=True,
            ):
                return
            self.cfg.schemes[existing] = {"name": name, "mapping": snapshot}
            self._save_config()
            self._refresh_scheme_ui(existing)
            self._set_status("已用当前映射覆盖方案《%s》（%d 个按键）。" % (name, len(snapshot)), "ok")
            return
        self.cfg.schemes.append({"name": name, "mapping": snapshot})
        self._save_config()
        self._refresh_scheme_ui(len(self.cfg.schemes) - 1)
        self._set_status("已保存按键映射方案《%s》（%d 个按键）。" % (name, len(snapshot)), "ok")

    def _on_scheme_update(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        idx = self._selected_scheme_index()
        if idx is None:
            self._set_status("请先在列表中选择一个按键映射方案。", "warn")
            return
        if not any(self.mapping.values()):
            self._set_status("当前没有可保存的按键映射（至少为一个物理键选择触发的音）。", "warn")
            return
        scheme = self.cfg.schemes[idx]
        name = scheme.get("name") or "未命名方案"
        if not ask_confirm(
            self, "更新方案",
            "用当前按键映射覆盖方案《%s》吗？" % name,
            yes_text="覆盖更新", no_text="取消", danger=True,
        ):
            return
        scheme["mapping"] = self._mapping_snapshot()
        self._save_config()
        self._refresh_scheme_ui(idx)
        self._set_status("已用当前映射更新方案《%s》（%d 个按键）。" % (name, len(scheme["mapping"])), "ok")

    def _on_scheme_apply(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        idx = self._selected_scheme_index()
        if idx is None:
            self._set_status("请先在列表中选择一个按键映射方案。", "warn")
            return
        scheme = self.cfg.schemes[idx]
        name = scheme.get("name") or "未命名方案"
        mapping = {int(vk): list(notes) for vk, notes in (scheme.get("mapping") or {}).items()}
        if not mapping:
            self._set_status("方案《%s》里没有有效的按键映射。" % name, "warn")
            return
        self._restore_stack.append((
            {int(vk): list(v) for vk, v in self.mapping.items()},
            "应用方案《%s》前的映射" % name,
        ))
        self.mapping = mapping
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(None)
        self._refresh_score_ui()
        self._refresh_controls()
        self._set_status("已应用方案《%s》（%d 个按键）。原映射已备份，可在「乐谱库」页面点「还原原映射」恢复。" % (name, len(self.mapping)), "ok")

    def _on_scheme_rename(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        idx = self._selected_scheme_index()
        if idx is None:
            self._set_status("请先在列表中选择一个按键映射方案。", "warn")
            return
        scheme = self.cfg.schemes[idx]
        old_name = scheme.get("name") or "未命名方案"
        name = ask_text(
            self, "重命名按键映射方案",
            "新的方案名称（最多 40 个字符）：",
            default=old_name, ok_text="重命名",
        )
        if name is None:
            return
        name = str(name).strip()[:40]
        if not name or name == old_name:
            return
        if any(i != idx and s.get("name") == name for i, s in enumerate(self.cfg.schemes)):
            show_alert(self, "名称已存在", "已存在名为《%s》的方案，请换一个名称。" % name, "warn")
            return
        scheme["name"] = name
        self._save_config()
        self._refresh_scheme_ui(idx)
        self._set_status("已将方案《%s》重命名为《%s》。" % (old_name, name), "ok")

    def _on_scheme_delete(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        idx = self._selected_scheme_index()
        if idx is None:
            self._set_status("请先在列表中选择一个按键映射方案。", "warn")
            return
        name = self.cfg.schemes[idx].get("name") or "未命名方案"
        if not ask_confirm(
            self, "删除按键映射方案",
            "确定删除方案《%s》吗？\n\n只会删除保存的方案，不会改变当前正在使用的按键映射。" % name,
            yes_text="删除", no_text="取消", danger=True,
        ):
            return
        del self.cfg.schemes[idx]
        self._save_config()
        remaining = len(self.cfg.schemes)
        self._refresh_scheme_ui(min(idx, remaining - 1) if remaining else None)
        self._set_status("已删除按键映射方案《%s》（当前映射未改变）。" % name, "info")

    # ============================================================ 乐谱
    def _refresh_score_ui(self):
        self._refresh_map_state()

    # ============================================================ 乐谱库页面
    def _show_page(self, index: int):
        index = index if index in (0, 1, 2, 3) else 0
        prev = self.pages.currentIndex()
        if prev == 3 and index != 3 and self.practice_running:
            self._stop_practice(quiet=True)
        self.pages.setCurrentIndex(index)
        self._update_nav_buttons()
        if index == 1:
            self._refresh_library_ui(self._current_lib_id)
            cur = self.lib_list.currentItem()
            if cur is not None:
                self._on_library_current_changed(cur, None)
        elif index == 2:
            self._refresh_record_ui()
        elif index == 3:
            select_id = self.practice_score_id or self._current_lib_id
            self._refresh_practice_combo(select_id)
            self._refresh_practice_ui()
        self._refresh_controls()

    def _update_nav_buttons(self):
        idx = self.pages.currentIndex()
        for btn, on in (
            (self.nav_main_btn, idx == 0),
            (self.nav_scores_btn, idx == 1),
            (self.nav_record_btn, idx == 2),
            (self.nav_practice_btn, idx == 3),
        ):
            if bool(btn.property("current")) != on:
                btn.setProperty("current", on)
                repolish(btn)

    @staticmethod
    def _library_item_text(entry) -> str:
        tag = KIND_LABELS.get(entry.kind, entry.kind)
        if entry.kind == "preset":
            second = "%s · %d 个事件 · %.2f 秒" % (tag, entry.events, entry.duration)
        else:
            when = entry.imported_at.replace("T", " ")[:16] if entry.imported_at else "—"
            second = "%s · %s · %d 个事件" % (tag, when, entry.events)
        return "%s\n%s" % (entry.name, second)

    @staticmethod
    def _library_tooltip(entry) -> str:
        tag = KIND_LABELS.get(entry.kind, entry.kind)
        lines = ["《%s》" % entry.name, tag]
        if entry.kind == "preset":
            lines.append("程序内置预设乐谱")
        else:
            lines.append("来源：%s" % (entry.source or "—"))
            if entry.imported_at:
                lines.append("时间：%s" % entry.imported_at.replace("T", " ")[:16])
        return "\n".join(lines)

    def _refresh_library_ui(self, select_id=None):
        """刷新左侧乐谱列表（内置预设 + 导入 / 导出记录）。"""
        entries = self.library.entries()
        self.lib_list.blockSignals(True)
        self.lib_list.clear()
        target = -1
        for i, entry in enumerate(entries):
            item = QListWidgetItem(self._library_item_text(entry))
            item.setData(Qt.UserRole, entry.id)
            item.setSizeHint(QSize(0, 56))
            item.setToolTip(self._library_tooltip(entry))
            self.lib_list.addItem(item)
            if select_id is not None and entry.id == select_id:
                target = i
        if target >= 0:
            self.lib_list.setCurrentRow(target)
        self.lib_list.blockSignals(False)
        n_preset = sum(1 for e in entries if e.is_preset)
        self.lib_count_label.setText("共 %d 份 · 预设 %d" % (len(entries), n_preset))
        if target < 0:
            self._detail_entry_id = None
            self._lib_score = None
            self._show_library_detail(None, None)

    def _show_library_detail(self, entry, score, error: str = ""):
        """更新右侧乐谱信息面板（名称、元信息、来源与文本显示）。"""
        if entry is None:
            self.lib_kind_badge.setText("未选择")
            self.lib_name_label.setText("在左侧选择一份乐谱")
            self.lib_meta_label.setText(
                "左侧列出内置预设与曾经导入 / 导出的乐谱；选择后这里会显示事件数、时长、映射数量与文本显示。"
            )
            self.lib_source_label.setText("")
            self.lib_source_label.setToolTip("")
            self.lib_text_edit.setPlainText("")
            self.lib_text_info.setText("只显示输入序列中的字母、数字、符号与回车")
            return
        self.lib_kind_badge.setText(KIND_LABELS.get(entry.kind, entry.kind))
        self.lib_name_label.setText("《%s》" % entry.name)
        if score is None:
            self.lib_meta_label.setText("无法读取这份乐谱：%s" % (error or "文件损坏或已丢失"))
            self.lib_source_label.setText("来源：%s" % (entry.source or "—"))
            self.lib_source_label.setToolTip(entry.source or "")
            self.lib_text_edit.setPlainText("")
            self.lib_text_info.setText("")
            return
        self.lib_name_label.setText("《%s》" % score.name)
        self.lib_meta_label.setText(
            "%d 个按键事件 · 时长 %.2f 秒 · 按键映射 %d 键%s"
            % (len(score.events), score.duration, len(score.mapping),
               (" · 回放曲目《%s》" % score.song) if score.song else "")
        )
        when = entry.imported_at.replace("T", " ")[:16] if entry.imported_at else "—"
        if entry.kind == "preset":
            self.lib_source_label.setText("来源：程序内置预设（随程序提供，不可删除）")
        else:
            action = "导出" if entry.kind == "exported" else "导入"
            self.lib_source_label.setText("来源：%s  ·  %s于 %s" % (entry.source or "—", action, when))
        self.lib_source_label.setToolTip(entry.source or "")
        text = score.text
        self.lib_text_edit.setPlainText(text)
        if text:
            lines = text.count("\n") + 1
            self.lib_text_info.setText("共 %d 个字符 · %d 行 · 仅显示字母、数字、符号与回车" % (len(text), lines))
        else:
            self.lib_text_info.setText("没有可显示的文本字符")

    def _on_library_current_changed(self, current, previous=None):
        """左侧列表选中某份乐谱：读取并显示到右侧，同时设为当前乐谱。"""
        if current is None:
            if self._detail_entry_id is not None:
                self._detail_entry_id = None
                self._lib_score = None
                self._show_library_detail(None, None)
                self._refresh_controls()
            return
        entry_id = current.data(Qt.UserRole)
        if not entry_id:
            return
        entry = self.library.get_entry(entry_id)
        if entry is None:
            return
        if self._detail_entry_id == entry_id and self._lib_score is not None:
            if self.score is not self._lib_score:
                self._current_lib_id = entry_id
                self._set_current_score(self._lib_score)
            return
        try:
            sc = self.library.load(entry_id)
        except ScoreError as exc:
            self._detail_entry_id = entry_id
            self._lib_score = None
            self._current_lib_id = entry_id
            self._show_library_detail(entry, None, str(exc))
            self._set_status("无法打开乐谱《%s》：%s" % (entry.name, exc), "error")
            self._refresh_controls()
            return
        self._detail_entry_id = entry_id
        self._lib_score = sc
        self._current_lib_id = entry_id
        self._show_library_detail(entry, sc)
        self._set_current_score(sc)
        if entry.kind == "preset":
            desc = "内置预设乐谱《%s》" % sc.name
        else:
            desc = "乐谱《%s》" % sc.name
        self._set_status("已选择%s：%d 个按键事件，时长 %.2f 秒。可回放、查看或应用到当前键盘。" % (
            desc, len(sc.events), sc.duration), "info")

    def _delete_library_entry(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        eid = self._detail_entry_id
        entry = self.library.get_entry(eid) if eid else None
        if entry is None or entry.is_preset:
            return
        if not ask_confirm(
            self, "删除乐谱",
            "确定从乐谱库中删除《%s》吗？\n\n会删除乐谱库中保存的副本与记忆记录（不会删除你原来的文件）。" % entry.name,
            yes_text="删除", no_text="取消", danger=True,
        ):
            return
        was_current = (self._current_lib_id == eid and self.score is self._lib_score)
        self.library.remove(eid)
        if self._current_lib_id == eid:
            self._current_lib_id = None
        self._detail_entry_id = None
        self._lib_score = None
        if was_current:
            self._set_current_score(None)
        self._refresh_library_ui(None)
        self._refresh_controls()
        self._set_status("已从乐谱库删除《%s》（原文件未受影响）。" % entry.name, "info")

    def _refresh_map_state(self):
        if self._restore_stack:
            _m, label = self._restore_stack[-1]
            extra = ("（可连续还原 %d 步）" % len(self._restore_stack)) if len(self._restore_stack) > 1 else ""
            self.map_state.setText("当前已应用乐谱 / 方案映射 · 最近备份：%s · 点「还原原映射」一键恢复%s" % (label, extra))
        else:
            self.map_state.setText("应用乐谱映射或按键映射方案前会自动备份当前映射，可随时点「还原原映射」一键恢复。")
        want = bool(self._restore_stack)
        if bool(self.map_state.property("active")) != want:
            self.map_state.setProperty("active", want)
            repolish(self.map_state)

    def _import_score(self):
        if self._is_busy_playback() or self._capture is not None:
            return
        start_dir = self.cfg.last_import_dir if os.path.isdir(self.cfg.last_import_dir) else scores_dir()
        path, _sel = QFileDialog.getOpenFileName(self, "导入乐谱", start_dir, "祖安钢琴师乐谱 (*.json);;所有文件 (*.*)")
        if not path:
            return
        folder = os.path.dirname(os.path.abspath(path))
        try:
            sc = load_score(path)
        except ScoreError as exc:
            self._set_status("导入失败：%s" % exc, "error")
            show_alert(self, "导入乐谱失败", "无法导入所选文件：\n\n%s" % exc, "error")
            return
        self.cfg.last_import_dir = folder
        self._save_config()
        # 记入乐谱库（复制副本 + 持久化索引），下次启动仍在左侧列表中
        entry = None
        try:
            entry, sc = self.library.add_file(path, kind="imported", score=sc)
        except Exception as exc:
            self._set_status("乐谱已加载，但未能写入乐谱库：%s" % exc, "warn")
        self._set_current_score(sc)
        if entry is not None:
            self._current_lib_id = entry.id
            self._detail_entry_id = entry.id
            self._lib_score = sc
            self._show_library_detail(entry, sc)
        self._refresh_library_ui(self._current_lib_id)
        self._refresh_controls()
        n = len(sc.events)
        playable = len(self.score_schedule)
        if n == 0:
            msg = "已加载乐谱《%s》：只包含映射，没有按键事件（可用于「应用乐谱映射」）。" % sc.name
        else:
            msg = "已加载乐谱《%s》：%d 个按键事件，时长 %.2f 秒。" % (sc.name, n, sc.duration)
            if playable < n:
                msg += " 其中 %d 个事件在乐谱映射里没有对应音，回放时会跳过。" % (n - playable)
        if entry is not None:
            msg += " 已记入乐谱库（可在「乐谱库」页面查看）。"
        self._set_status(msg + " 点「回放乐谱」试听，或「应用乐谱映射」把它用到你的键盘上。", "ok")

    def _set_current_score(self, sc: Score | None):
        """把某份乐谱设为当前乐谱（主界面乐谱卡片与回放 / 查看 / 应用映射共用）。"""
        self.score = sc
        self.score_schedule = sc.schedule() if sc is not None else []
        self._refresh_score_ui()
        self._refresh_controls()

    def _export_score(self):
        if self._is_busy_playback() or self._capture is not None:
            self._set_status("回放进行中，请等回放结束后再导出乐谱。", "warn")
            return
        if not self.record_events:
            show_alert(
                self, "没有可导出的内容",
                "当前录制列表是空的。\n\n请先点击「开始录制」录一段演奏，再导出为乐谱。\n导出会把当前录制序列与当前按键映射一起写入乐谱文件。",
                "info",
            )
            return
        if not any(notes for notes in self.mapping.values()):
            show_alert(
                self, "无法导出",
                "当前没有任何有效的按键映射。\n\n乐谱需要同时记录按键映射与按键序列；请先在左侧为至少一个物理键选择触发的音，再导出。",
                "warn",
            )
            return
        events = self.record_events
        rng = self._selected_record_range()
        if rng is not None:
            lo, hi, cnt = rng
            t0 = float(self.record_events[lo]["t"])
            t1 = float(self.record_events[hi]["t"])
            box = QMessageBox(self)
            box.setWindowTitle("导出范围")
            box.setIcon(QMessageBox.Question)
            box.setText("当前选中了 %d 行事件（时间段 %.3f → %.3f 秒）。\n\n要导出哪部分？" % (cnt, t0, t1))
            b_sel = box.addButton("仅导出所选（%d 个事件）" % (hi - lo + 1), QMessageBox.AcceptRole)
            b_all = box.addButton("导出全部（%d 个事件）" % len(self.record_events), QMessageBox.ActionRole)
            b_cancel = box.addButton("取消", QMessageBox.RejectRole)
            box.setDefaultButton(b_sel)
            box.setEscapeButton(b_cancel)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_sel:
                events = self.record_events[lo:hi + 1]
            elif clicked is b_all:
                events = self.record_events
            else:
                return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        init_dir = self.cfg.last_export_dir if os.path.isdir(self.cfg.last_export_dir) else scores_dir()
        default_path = os.path.join(init_dir, "乐谱_%s.json" % stamp)
        path, _sel = QFileDialog.getSaveFileName(self, "导出乐谱", default_path, "祖安钢琴师乐谱 (*.json);;所有文件 (*.*)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            count = save_score(path, name, self.mapping, events, speed=self.cfg.speed)
        except Exception as exc:
            self._set_status("导出失败：%s" % exc, "error")
            show_alert(self, "导出失败", "无法写入乐谱文件：\n\n%s" % exc, "error")
            return
        self.cfg.last_export_dir = os.path.dirname(os.path.abspath(path))
        self._save_config()
        # 导出的乐谱也记入乐谱库，方便以后直接选择 / 回放
        try:
            self.library.add_file(path, kind="exported")
        except Exception:
            pass
        self._refresh_library_ui(self._current_lib_id)
        self._refresh_controls()
        self._set_status("已导出乐谱：%s（%d 个按键事件，含按键映射）" % (path, count), "ok")
        mapped = sum(1 for v in self.mapping.values() if v)
        show_alert(
            self, "导出成功",
            "乐谱已导出到：\n%s\n\n包含：\n· 按键事件 %d 个\n· 按键映射 %d 键\n\n别人导入这份乐谱后，可以一键回放，或者「应用乐谱映射」使用你的按键布局。"
            % (path, count, mapped),
            "info",
        )

    def _apply_score_mapping(self):
        """一键应用乐谱的按键映射（自动把当前布局压入还原栈）。"""
        if self._is_busy_playback() or self._capture is not None:
            return
        sc = self.score
        if sc is None or not sc.mapping:
            return
        self._restore_stack.append((
            {int(vk): list(v) for vk, v in self.mapping.items()},
            "应用《%s》前的映射" % sc.name,
        ))
        self.mapping = {int(vk): list(notes) for vk, notes in sc.mapping.items()}
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(None)
        self._refresh_score_ui()
        self._refresh_controls()
        self._set_status("已应用乐谱《%s》的按键映射。原映射已备份，点「还原原映射」一键恢复。" % sc.name, "ok")

    def _restore_mapping(self):
        """一键还原为应用乐谱映射前备份的布局（可连续撤销多次应用）。"""
        if self._is_busy_playback() or self._capture is not None or not self._restore_stack:
            return
        mapping, label = self._restore_stack.pop()
        self.mapping = {int(vk): list(v) for vk, v in mapping.items()}
        self._save_config()
        self.engine.update_bindings(self.mapping)
        self._refresh_mapping_ui(None)
        self._refresh_score_ui()
        self._refresh_controls()
        if self._restore_stack:
            self._set_status("已还原为%s；还有 %d 个更早的备份可继续还原。" % (label, len(self._restore_stack)), "ok")
        else:
            self._set_status("已还原为%s。" % label, "ok")

    # ============================================================ 练习模式
    def _practice_from_library(self):
        """乐谱库页面的「练习乐谱」：带着所选乐谱跳到练习模式页面。"""
        if self._is_busy_playback() or self._capture is not None:
            return
        eid = self._detail_entry_id
        if not eid:
            self._set_status("请先在乐谱列表中选择一份乐谱。", "warn")
            return
        self.practice_score_id = eid
        self._show_page(3)

    def _refresh_practice_combo(self, select_id=None):
        """刷新练习乐谱下拉框（内置预设 + 乐谱库导入 / 导出记录）。"""
        entries = self.library.entries()
        self.practice_combo.blockSignals(True)
        self.practice_combo.clear()
        target = -1
        for i, entry in enumerate(entries):
            tag = KIND_LABELS.get(entry.kind, entry.kind)
            self.practice_combo.addItem("%s（%s · %d 个事件）" % (entry.name, tag, entry.events), entry.id)
            if select_id is not None and entry.id == select_id:
                target = i
        if target < 0 and entries:
            target = 0
        if target >= 0:
            self.practice_combo.setCurrentIndex(target)
        self.practice_combo.blockSignals(False)
        self.practice_score_badge.setText("%d 份可选" % len(entries))
        if target >= 0:
            self._load_practice_score(entries[target].id)
        else:
            self._set_practice_score(None)

    def _load_practice_score(self, entry_id: str):
        if self.practice_running:
            self._stop_practice(quiet=True)
        entry = self.library.get_entry(entry_id) if entry_id else None
        if entry is None:
            self.practice_score_id = None
            self._set_practice_score(None)
            return
        try:
            sc = self.library.load(entry_id)
        except ScoreError as exc:
            self.practice_score_id = None
            self._set_practice_score(None)
            self._set_status("无法打开练习乐谱《%s》：%s" % (entry.name, exc), "error")
            return
        self.practice_score_id = entry_id
        self._set_practice_score(sc)

    def _set_practice_score(self, sc: Score | None):
        """把某份乐谱设为当前练习乐谱（只重建练习会话，不改动当前键盘映射）。"""
        self.practice_score = sc
        self.practice_session = PracticeSession(sc) if sc is not None else None
        self.practice_result.setVisible(False)
        self.practice_result.setText("")
        if sc is None:
            self.practice_title.setText("在左侧选择一份乐谱")
            self.practice_meta.setText("乐谱库中没有可用的乐谱。")
            self.practice_map_info.setText("")
            self.practice_map_edit.setPlainText("")
            self.practice_text.set_content([])
            self.practice_keyboard.set_state({}, None)
            self._set_practice_state("未开始")
            self._refresh_practice_ui()
            self._refresh_controls()
            return
        sess = self.practice_session
        steps = sess.steps if sess is not None else []
        extra = (" · 回放曲目《%s》" % sc.song) if sc.song else ""
        self.practice_title.setText("《%s》" % sc.name)
        self.practice_meta.setText(
            "%d 个按键事件 · %d 个可弹字符 · 时长 %.2f 秒%s"
            % (len(sc.events), len(steps), sc.duration, extra)
        )
        lines = mapping_lines(sc.mapping)
        self.practice_map_info.setText("共 %d 键" % len(lines))
        self.practice_map_edit.setPlainText("\n".join(lines))
        self.practice_map_edit.setPlaceholderText("（这份乐谱没有按键映射）")
        self.practice_text.set_content([s.char for s in steps])
        self.practice_keyboard.set_state(sc.mapping, None)
        self._set_practice_state("未开始")
        self._refresh_practice_ui()
        self._refresh_controls()

    def _on_practice_score_changed(self, idx: int):
        if idx < 0:
            return
        entry_id = self.practice_combo.itemData(idx)
        if entry_id is None:
            return
        if entry_id == self.practice_score_id and self.practice_score is not None:
            return
        if self.practice_running:
            self._stop_practice(quiet=True)
        self._load_practice_score(str(entry_id))

    def _set_practice_state(self, text: str):
        self.practice_state_badge.setText(text)
        self.practice_badge.setText(text)

    @staticmethod
    def _practice_token_label(token: str) -> str:
        if token == "␣":
            return "「空格」"
        if token == "↵":
            return "「回车」"
        if token.startswith("‹"):
            return token
        return "「%s」" % token

    def _refresh_practice_stats(self):
        sess = self.practice_session
        if sess is None:
            self.practice_progress_badge.setText("0 / 0")
            self.practice_stats.setText("进度 0 / 0  ·  正确率 100.0%  ·  错误 0 次  ·  用时 0.0 秒")
            return
        self.practice_progress_badge.setText("%d / %d" % (sess.index, sess.total))
        self.practice_stats.setText(
            "进度 %d / %d  ·  正确率 %.1f%%  ·  错误 %d 次  ·  用时 %.1f 秒"
            % (sess.index, sess.total, sess.accuracy, sess.errors, sess.elapsed())
        )

    def _refresh_practice_ui(self):
        sess = self.practice_session
        sc = self.practice_score
        self._refresh_practice_stats()
        if sess is None or sc is None:
            self.practice_next.setText("请先在左侧选择一份包含按键事件的乐谱。")
            if not self.practice_running:
                self.practice_keyboard.set_state({}, None)
                self.practice_start_btn.setText("▶ 开始练习")
            return
        mapping = sc.mapping or {}
        total = sess.total
        if self.practice_running and sess.current is not None:
            cur = sess.current
            notes_text = " · ".join(cur.notes) if cur.notes else "无音"
            self.practice_next.setText(
                "下一个按键：%s   %s  →  %s" % (cur.key, self._practice_token_label(cur.char), notes_text)
            )
            self.practice_keyboard.set_state(mapping, cur.vk)
            self.practice_start_btn.setText("▶ 开始练习")
        elif sess.finished:
            self.practice_next.setText(
                "全部 %d 个按键已弹完 —— 可点「重新开始」再练一次，或在左侧换一份乐谱。" % total
            )
            self.practice_keyboard.set_state(mapping, None)
            self.practice_start_btn.setText("↻ 重新开始")
        else:
            if sess.index > 0:
                self.practice_next.setText(
                    "练习已暂停在 %d / %d —— 点「重新开始」重新计时并从头弹奏。" % (sess.index, total)
                )
                self.practice_start_btn.setText("↻ 重新开始")
            else:
                self.practice_next.setText("点击「开始练习」，照着乐谱文本依次按下键盘上的对应按键。")
                self.practice_start_btn.setText("▶ 开始练习")
            self.practice_keyboard.set_state(mapping, None)

    def _restore_practice_engine(self):
        """结束 / 完成练习：恢复练习前的按键映射、钩子映射与启用状态。"""
        self.engine.set_practice_active(False)
        self.engine.update_bindings(self.mapping)
        self.engine.set_enabled(self._practice_prev_enabled)
        self._refresh_enable_ui()

    def _start_practice(self):
        if self._is_busy_playback() or self._capture is not None or self.practice_running:
            return
        sc = self.practice_score
        sess = self.practice_session
        if sc is None or sess is None or not sess.steps:
            self._set_status("请先在左侧选择一份包含按键事件的乐谱。", "warn")
            return
        if self.engine.recording:
            self._stop_recording(quiet=True)
        self._practice_flash_serial += 1
        self._practice_prev_enabled = bool(self.engine.enabled)
        # 临时把乐谱自带的按键映射绑定到引擎（不改动 self.mapping / 用户配置）
        self.engine.update_bindings(sc.mapping)
        self.engine.set_practice_active(True)
        if not self.engine.enabled:
            self.engine.set_enabled(True)
            self._refresh_enable_ui()
        sess.start()
        self.practice_running = True
        self.practice_result.setVisible(False)
        self.practice_result.setText("")
        self.practice_text.set_state(0, False)
        self._set_practice_state("进行中")
        self._refresh_practice_ui()
        self._refresh_controls()
        first = sess.current
        self._set_status(
            "练习开始 · 已临时应用乐谱《%s》的按键映射（不改动你保存的映射）· 请按 %s 键开始，F9 / Esc 结束。"
            % (sc.name, first.key), "warn",
        )

    def _stop_practice(self, quiet: bool = False):
        if not self.practice_running:
            return
        self.practice_running = False
        self._practice_flash_serial += 1
        sess = self.practice_session
        if sess is not None:
            sess.stop()
        self._restore_practice_engine()
        if sess is not None:
            self.practice_text.set_state(sess.index, False)
        touched = sess is not None and (sess.index > 0 or sess.errors > 0)
        self._set_practice_state("已结束" if touched else "未开始")
        self._refresh_practice_ui()
        self._refresh_controls()
        if not quiet and sess is not None:
            self.practice_result.setText(
                "已结束练习：完成 %d / %d 个按键 · 正确率 %.1f%% · 错误 %d 次。"
                % (sess.index, sess.total, sess.accuracy, sess.errors)
            )
            self.practice_result.setVisible(True)
            self._set_status(
                "已结束练习 · 已恢复原按键映射与映射开关（进度 %d / %d）。" % (sess.index, sess.total), "info"
            )

    def _complete_practice(self):
        sess = self.practice_session
        sc = self.practice_score
        if sess is None or not sess.finished:
            return
        self.practice_running = False
        self._practice_flash_serial += 1
        self._restore_practice_engine()
        self.practice_text.set_state(sess.total, False)
        self._set_practice_state("已完成")
        s = sess.summary()
        rating = s["rating"]
        rating_title = RATING_TITLES.get(rating, "")
        name = sc.name if sc is not None else "乐谱"
        line = "完成《%s》！用时 %.1f 秒 · 正确率 %.1f%% · 错误 %d 次 · 评级 %s%s" % (
            name, s["elapsed"], s["accuracy"], s["errors"], rating,
            ("（%s）" % rating_title) if rating_title else "",
        )
        self.practice_result.setText(line)
        self.practice_result.setVisible(True)
        self._refresh_practice_ui()
        self._refresh_controls()
        self._set_status(line + " · 原按键映射已恢复。", "ok")

    def _handle_practice_key(self, vk: int):
        sess = self.practice_session
        if not self.practice_running or sess is None:
            return
        verdict = sess.handle_key(vk)
        if verdict == "ignored":
            return
        if verdict == "finished":
            self._complete_practice()
            return
        if verdict == "correct":
            self.practice_text.set_state(sess.index, False)
            self._refresh_practice_ui()
            cur = sess.current
            self._set_status(
                "弹对了！进度 %d / %d → 接下来按 %s 键（%s）。"
                % (sess.index, sess.total, cur.key, self._practice_token_label(cur.char)), "ok",
            )
            return
        # 按错：不前进、错误 +1，当前字符短暂闪红
        self.practice_text.set_state(sess.index, True)
        self._refresh_practice_ui()
        cur = sess.current
        self._practice_flash_serial += 1
        serial = self._practice_flash_serial
        QTimer.singleShot(170, lambda s=serial: self._clear_practice_flash(s))
        self._set_status(
            "弹错了：你按的是 %s，应该按 %s 键弹%s（累计错误 %d 次）。"
            % (keys.vk_name(vk), cur.key, self._practice_token_label(cur.char), sess.errors), "warn",
        )

    def _clear_practice_flash(self, serial: int):
        if self._closing or serial != self._practice_flash_serial:
            return
        sess = self.practice_session
        if self.practice_running and sess is not None:
            self.practice_text.set_state(sess.index, False)

    # ============================================================ 系统托盘（后台运行）
    def _init_tray(self):
        if not self._tray_enabled:
            return
        try:
            icon = QIcon()
            for sz in (16, 24, 32, 48, 64, 128):
                icon.addPixmap(make_logo_pixmap(sz))
            if icon.isNull():
                return
            tray = QSystemTrayIcon(icon, self)
            tray.setToolTip(APP_NAME)
            menu = QMenu(self)
            menu.setObjectName("TrayMenu")
            self.tray_show_act = menu.addAction("显示主窗口")
            self.tray_show_act.triggered.connect(lambda checked=False: self.show_from_tray())
            menu.addSeparator()
            self.tray_toggle_act = menu.addAction("启用映射（F8）")
            self.tray_toggle_act.triggered.connect(lambda checked=False: self._tray_toggle_enabled())
            self.tray_stop_act = menu.addAction("停止回放（F9）")
            self.tray_stop_act.triggered.connect(lambda checked=False: self._request_stop_playback())
            menu.addSeparator()
            self.tray_quit_act = menu.addAction("退出程序")
            self.tray_quit_act.triggered.connect(lambda checked=False: self.quit_application())
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_tray_activated)
            self._tray = tray
            self._tray_menu = menu
            tray.show()
            self._refresh_tray_menu()
        except Exception:
            self._tray = None
            self._tray_menu = None

    def _refresh_tray_menu(self):
        tray = getattr(self, "_tray", None)
        if tray is None:
            return
        try:
            self.tray_toggle_act.setText("● 已启用映射 · 点击旁路" if self.engine.enabled else "启用映射（F8）")
            self.tray_toggle_act.setEnabled(self._hook_ok)
            self.tray_stop_act.setEnabled(self._is_busy_playback())
            tray.setToolTip("%s · %s · 按 F8 切换" % (APP_NAME, "已启用映射" if self.engine.enabled else "旁路中"))
        except Exception:
            pass

    def _tray_toggle_enabled(self):
        if not self._hook_ok or self._capture is not None:
            return
        self.engine.set_enabled(not self.engine.enabled)
        self._on_engine_enabled(self.engine.enabled)

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self.show_from_tray()

    def show_from_tray(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        try:
            self.raise_()
            self.activateWindow()
        except Exception:
            pass
        try:
            hwnd = int(self.winId())
            ctypes.windll.user32.ShowWindow(hwnd, 9)       # SW_RESTORE
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def quit_application(self):
        """真正退出程序（托盘菜单「退出程序」调用）。"""
        self._force_quit = True
        self._closing = False
        self.close()

    # ============================================================ 窗口事件
    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            if hasattr(self, "overlay"):
                self.overlay.setGeometry(self.root.rect())
        except Exception:
            pass

    def closeEvent(self, event):
        if self._closing:
            event.accept()
            return
        # 后台运行：有托盘且不是真正退出时，关闭窗口 = 隐藏到托盘
        tray = getattr(self, "_tray", None)
        if tray is not None and not getattr(self, "_force_quit", False):
            if self._capture is not None:
                try:
                    self._cancel_capture()
                except Exception:
                    pass
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                try:
                    tray.showMessage(
                        APP_NAME + " 仍在后台运行",
                        "按键映射、录制与回放继续生效。\n按 F8 启用 / 旁路；双击托盘图标重新打开窗口，右键托盘图标可退出程序。",
                        QSystemTrayIcon.Information, 3500,
                    )
                except Exception:
                    pass
            return
        self._closing = True
        try:
            self._poll_timer.stop()
            self._tick_timer.stop()
            self._precount_timer.stop()
        except Exception:
            pass
        try:
            self._cancel_capture()
        except Exception:
            pass
        try:
            if self.practice_running:
                self._stop_practice(quiet=True)
        except Exception:
            pass
        try:
            self.playback.stop()
            self.playback.join(0.8)
        except Exception:
            pass
        try:
            self.engine.stop_recording()
            self.engine.set_playback_active(False)
            self._save_config()
            self.engine.shutdown()
        except Exception:
            pass
        try:
            self.sound.close()
        except Exception:
            pass
        tray = getattr(self, "_tray", None)
        if tray is not None:
            try:
                tray.hide()
            except Exception:
                pass
        event.accept()
        try:
            QApplication.instance().quit()
        except Exception:
            pass

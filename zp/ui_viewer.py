# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 乐谱查看页面：音序总览（钢琴卷帘）、按键输入列表、按键映射、文本显示。"""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTableView, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QToolTip,
)

from . import keys
from .model import NOTES, NOTE_SET, OCTAVE_GROUPS, notes_label
from .score import Score, text_from_events

_NOTE_INDEX = {n: i for i, n in enumerate(NOTES)}
_ROW_COLORS = ("#58a6ff", "#f5c24f", "#ff8d7a")   # 低 / 中 / 高


def resolve_score_rows(score: Score):
    """把乐谱事件解析为查看用行：[(t, vk, notes, gap), ...]。

    包含全部按键事件；在乐谱映射中找不到音（且没有音快照）的事件 notes 为空（回放时会被跳过）。
    每个按键的输出与原本的按键一致，因此不再有输出键字段。
    """
    rows = []
    prev_t = None
    for ev in score.events:
        try:
            t = float(ev.get("t", 0.0))
            vk = int(ev.get("vk", 0))
        except Exception:
            continue
        raw_notes = ev.get("notes")
        if isinstance(raw_notes, (list, tuple)) and raw_notes:
            # 逐事件音快照优先（预设歌曲编配 / 录制快照）
            notes = tuple(n for n in raw_notes if n in NOTE_SET)
        else:
            notes = tuple(n for n in score.mapping.get(vk, ()) if n in NOTE_SET)
        gap = None if prev_t is None else max(0.0, t - prev_t)
        rows.append((t, vk, notes, gap))
        prev_t = t
    return rows


def _elide(text: str, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _mapping_sort_key(vk: int):
    name = keys.vk_name(vk)
    if len(name) == 1 and name.isalpha():
        return (0, name)
    if len(name) == 1 and name.isdigit():
        return (1, name)
    return (2, name)


# ============================================================ 按键输入列表模型
class EventTableModel(QAbstractTableModel):
    HEADERS = ("#", "时间 (s)", "间隔 (s)", "物理键", "触发的音")

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self._rows = rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole and 0 <= section < len(self.HEADERS):
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = index.row()
        c = index.column()
        if r < 0 or r >= len(self._rows):
            return None
        t, vk, notes, gap = self._rows[r]
        if role == Qt.DisplayRole:
            if c == 0:
                return str(r + 1)
            if c == 1:
                return "%.3f" % t
            if c == 2:
                return "—" if gap is None else "%.3f" % gap
            if c == 3:
                return keys.vk_name(vk)
            if c == 4:
                return notes_label(notes) if notes else "— 无对应音"
        elif role == Qt.TextAlignmentRole:
            if c in (0, 1, 2):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        elif role == Qt.ToolTipRole:
            if notes:
                return "第 %d 次输入 · %.3f 秒\n物理键 %s → 音 %s" % (
                    r + 1, t, keys.vk_name(vk), notes_label(notes))
            return "第 %d 次输入 · %.3f 秒 · 物理键 %s\n该按键在乐谱映射中没有对应的音，回放时会跳过。" % (
                r + 1, t, keys.vk_name(vk))
        return None


# ============================================================ 钢琴卷帘（音序总览）
class PianoRollWidget(QWidget):
    """21 行钢琴卷帘：横轴时间，纵轴音高；每个按键事件画成对应音高的音符条。"""

    eventClicked = Signal(int)
    MAX_EVENTS = 8000          # 超过后不在音序图里绘制（避免超大乐谱导致卡顿），改看按键输入列表
    LEFT = 42
    RIGHT = 16
    TOP = 12
    BOTTOM = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._duration = 1.0
        self._scale_dur = 1.04
        self._selected = -1
        self._hover = -1
        self._note_events = []      # [(row_idx, t)]
        self._too_many = 0
        self._bar_w = 6.0
        self.setMinimumHeight(420)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, rows, duration: float):
        self._rows = list(rows)
        self._duration = max(0.1, float(duration or 0.0))
        self._scale_dur = self._duration * 1.04
        all_notes = [(i, float(r[0])) for i, r in enumerate(self._rows) if r[2]]
        self._too_many = len(all_notes) if len(all_notes) > self.MAX_EVENTS else 0
        self._note_events = [] if self._too_many else all_notes
        self._selected = -1
        self._hover = -1
        min_w = int(self._duration * 44) + self.LEFT + self.RIGHT
        self.setMinimumWidth(max(560, min(min_w, 20000)))
        self.update()

    def set_selected(self, idx: int):
        idx = int(idx)
        if idx != self._selected:
            self._selected = idx
            self.update()

    # ---- 几何
    def _plot_w(self) -> float:
        return max(1.0, self.width() - self.LEFT - self.RIGHT)

    def _plot_h(self) -> float:
        return max(1.0, self.height() - self.TOP - self.BOTTOM)

    def _row_h(self) -> float:
        return self._plot_h() / 21.0

    def _x_for(self, t: float) -> float:
        return self.LEFT + (max(0.0, float(t)) / self._scale_dur) * self._plot_w()

    def _bar_width(self) -> float:
        plot_w = self._plot_w()
        n = max(len(self._rows), 1)
        return max(4.0, min(9.0, plot_w / max(70.0, float(n)) * 0.8))

    @staticmethod
    def _nice_step(duration: float, target: int = 9) -> float:
        raw = max(duration / float(target), 0.05)
        for s in (0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0,
                  120.0, 300.0, 600.0, 1800.0, 3600.0):
            if s >= raw:
                return s
        return 3600.0

    def hit_event(self, x: float, y: float = 0.0) -> int:
        """返回横坐标 x 附近（18px 内）最近的音符事件行号；没有则 -1。"""
        if not self._note_events:
            return -1
        bw = self._bar_width()
        best = -1
        best_d = None
        for idx, t in self._note_events:
            cx = self._x_for(t) + bw / 2.0
            d = abs(cx - x)
            if best_d is None or d < best_d:
                best_d = d
                best = idx
        if best_d is not None and best_d <= 18.0:
            return best
        return -1

    def event_x(self, idx: int) -> float:
        """事件音符条的中心 x 坐标（供测试与定位使用）。"""
        if 0 <= idx < len(self._rows):
            return self._x_for(self._rows[idx][0]) + self._bar_width() / 2.0
        return -1.0

    def _tooltip_for(self, idx: int) -> str:
        if idx < 0 or idx >= len(self._rows):
            return ""
        t, vk, notes, _gap = self._rows[idx]
        return "第 %d 次输入 · %.3f 秒\n物理键 %s → 音 %s" % (
            idx + 1, t, keys.vk_name(vk), notes_label(notes))

    # ---- 鼠标交互
    def mouseMoveEvent(self, event):
        pos = event.position()
        idx = self.hit_event(pos.x(), pos.y())
        if idx != self._hover:
            self._hover = idx
            self.update()
        if idx >= 0:
            QToolTip.showText(event.globalPosition().toPoint(), self._tooltip_for(idx), self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover = -1
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position()
            idx = self.hit_event(pos.x(), pos.y())
            if idx >= 0:
                self.set_selected(idx)
                self.eventClicked.emit(idx)
                event.accept()
                return
        super().mousePressEvent(event)

    # ---- 绘制
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        p.fillRect(self.rect(), QColor("#10141d"))

        left, right, top, bottom = float(self.LEFT), float(self.RIGHT), float(self.TOP), float(self.BOTTOM)
        plot_w = self._plot_w()
        plot_h = self._plot_h()
        rh = plot_h / 21.0

        # 八度分组交替底色与横向行线
        for i in range(21):
            y = top + (20 - i) * rh
            if (i // 7) == 1:
                p.fillRect(QRectF(left, y, plot_w, rh), QColor(255, 255, 255, 6))
            p.setPen(QPen(QColor(255, 255, 255, 9), 1.0))
            p.drawLine(QPointF(left, y + rh), QPointF(left + plot_w, y + rh))
        for i in (7, 14):
            y = top + (20 - i) * rh
            p.setPen(QPen(QColor("#2c374f"), 1.0))
            p.drawLine(QPointF(left, y), QPointF(left + plot_w, y))
        p.setPen(QPen(QColor("#232c3e"), 1.0))
        p.drawLine(QPointF(left, top), QPointF(left, top + plot_h))

        # 音名标签
        for i, note in enumerate(NOTES):
            y = top + (20 - i) * rh
            f = QFont(self.font())
            f.setPixelSize(10)
            f.setBold(note[0] == "C")
            p.setFont(f)
            p.setPen(QColor("#8b97b0") if note[0] == "C" else QColor("#626d84"))
            p.drawText(QRectF(2.0, y, left - 8.0, rh), Qt.AlignRight | Qt.AlignVCenter, note)

        # 时间刻度
        step = self._nice_step(self._duration, 9)
        t = 0.0
        while t <= self._duration + 1e-9:
            x = self._x_for(t)
            p.setPen(QPen(QColor(255, 255, 255, 14), 1.0))
            p.drawLine(QPointF(x, top), QPointF(x, top + plot_h))
            lab = ("%.1f" % t) if step < 1 else ("%d" % int(round(t)))
            f = QFont(self.font())
            f.setPixelSize(10)
            p.setFont(f)
            p.setPen(QColor("#6f7a92"))
            p.drawText(QRectF(x - 28.0, top + plot_h + 5.0, 56.0, bottom - 6.0),
                       Qt.AlignHCenter | Qt.AlignVCenter, lab + "s")
            t += step
        p.setPen(QPen(QColor("#2a3449"), 1.0))
        p.drawLine(QPointF(left, top + plot_h), QPointF(left + plot_w, top + plot_h))

        if not self._note_events:
            f = QFont(self.font())
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(QColor("#7c879f"))
            if self._too_many:
                msg = "按键事件过多（%d 个，音序图仅绘制 %d 个以内），请切换「按键输入列表」查看完整输入" % (self._too_many, self.MAX_EVENTS)
            else:
                msg = "这份乐谱没有可绘制的按键事件"
            p.drawText(QRectF(left, top, plot_w, plot_h), Qt.AlignCenter | Qt.TextWordWrap, msg)
            p.end()
            return

        bw = self._bar_width()
        # 选中事件的竖直播放指示线
        if 0 <= self._selected < len(self._rows):
            px = self._x_for(self._rows[self._selected][0]) + bw / 2.0
            p.setPen(QPen(QColor(255, 224, 138, 110), 1.0, Qt.DashLine))
            p.drawLine(QPointF(px, top), QPointF(px, top + plot_h))

        # 音符条
        for idx, row in enumerate(self._rows):
            t, vk, notes, _gap = row
            if not notes:
                continue
            x = self._x_for(t)
            selected = (idx == self._selected)
            hover = (idx == self._hover)
            for n in notes:
                i = _NOTE_INDEX.get(n)
                if i is None:
                    continue
                y = top + (20 - i) * rh + 1.5
                bh = max(4.0, rh - 3.0)
                color = QColor(_ROW_COLORS[0 if i < 7 else (1 if i < 14 else 2)])
                if selected:
                    color = color.lighter(125)
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawRoundedRect(QRectF(x, y, bw, bh), 2.2, 2.2)
                if selected:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor("#ffffff"), 1.4))
                    p.drawRoundedRect(QRectF(x - 0.6, y - 0.6, bw + 1.2, bh + 1.2), 2.6, 2.6)
                elif hover:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(255, 255, 255, 150), 1.0))
                    p.drawRoundedRect(QRectF(x - 0.5, y - 0.5, bw + 1.0, bh + 1.0), 2.5, 2.5)
        p.end()


# ============================================================ 乐谱查看页面
class ScoreViewerDialog(QDialog):
    """乐谱查看页面：四个标签页 —— 音序总览 / 按键输入列表 / 按键映射 / 文本显示。"""

    def __init__(self, score: Score, parent=None):
        super().__init__(parent)
        self.score = score
        self.rows = resolve_score_rows(score)
        self.playable = sum(1 for r in self.rows if r[2])
        self.skipped = len(self.rows) - self.playable
        self._syncing = False

        self.setObjectName("ViewerDialog")
        self.setWindowTitle("乐谱查看 · " + score.name)
        self.setModal(True)
        self.resize(1040, 760)
        self.setMinimumSize(900, 640)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(9)

        # ---------------- 头部
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("乐谱查看")
        title.setObjectName("DialogTitle")
        head.addWidget(title)
        badge = QLabel("%d 个事件" % len(self.rows))
        badge.setObjectName("Badge")
        head.addSpacing(2)
        head.addWidget(badge)
        head.addStretch(1)
        src_name = os.path.basename(score.path) if score.path else "内置预设"
        src = QLabel("来源：" + _elide(src_name, 36))
        src.setObjectName("Hint")
        src.setToolTip(score.path or "")
        head.addWidget(src)
        root.addLayout(head)

        line2 = QHBoxLayout()
        line2.setSpacing(12)
        name_lbl = QLabel("《%s》" % _elide(score.name, 36))
        name_lbl.setObjectName("ScoreTitle")
        name_lbl.setToolTip(score.name)
        line2.addWidget(name_lbl)
        self.meta_label = QLabel(
            "时长 %.2f 秒 · 可回放事件 %d / %d · 按键映射 %d 键%s"
            % (score.duration, self.playable, len(self.rows), len(score.mapping),
               (" · 回放曲目《%s》" % score.song) if score.song else "")
        )
        self.meta_label.setObjectName("ScoreMeta")
        line2.addWidget(self.meta_label)
        line2.addStretch(1)
        root.addLayout(line2)

        # ---------------- 标签页
        self.tabs = QTabWidget()
        self.tabs.setObjectName("ViewerTabs")
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.addTab(self._build_roll_tab(), "音序总览")
        self.tabs.addTab(self._build_table_tab(), "按键输入列表")
        self.tabs.addTab(self._build_mapping_tab(), "按键映射")
        self.tabs.addTab(self._build_text_tab(), "文本显示")
        root.addWidget(self.tabs, 1)

        # ---------------- 底栏
        foot = QHBoxLayout()
        foot.setSpacing(8)
        if self.rows:
            txt = "共 %d 个按键事件 · 可回放 %d 个" % (len(self.rows), self.playable)
            if self.skipped:
                txt += " · %d 个按键在乐谱映射中没有对应音，回放时跳过" % self.skipped
        else:
            txt = "这份乐谱只包含映射，没有按键事件。"
        self.footer_label = QLabel(txt)
        self.footer_label.setObjectName("Hint")
        foot.addWidget(self.footer_label, 1)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setProperty("kind", "primary")
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setFocusPolicy(Qt.NoFocus)
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

        # 默认选中第一次输入
        if self.rows:
            self._select_event(0, from_table=False)

    # ------------------------------------------------------------ 标签页 1：音序总览
    def _build_roll_tab(self):
        page = QWidget()
        page.setObjectName("ViewerPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(9)

        self.roll = PianoRollWidget()
        self.roll.set_data(self.rows, self.score.duration)
        self.roll.eventClicked.connect(self._on_roll_clicked)
        scroll = QScrollArea()
        scroll.setObjectName("RollScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setWidget(self.roll)
        v.addWidget(scroll, 1)

        legend_row = QHBoxLayout()
        legend_row.setSpacing(8)
        legend = QLabel(
            '<span style="color:#58a6ff">●</span> 低音 C3–B3&nbsp;&nbsp;&nbsp;'
            '<span style="color:#f5c24f">●</span> 中音 C4–B4&nbsp;&nbsp;&nbsp;'
            '<span style="color:#ff8d7a">●</span> 高音 C5–B5'
        )
        legend.setObjectName("Hint")
        legend.setTextFormat(Qt.RichText)
        legend_row.addWidget(legend)
        legend_row.addStretch(1)
        tip = QLabel("点击音条可定位该次输入 · 悬停查看详情")
        tip.setObjectName("Hint")
        legend_row.addWidget(tip)
        v.addLayout(legend_row)

        detail_card = QFrame()
        detail_card.setObjectName("InnerCard")
        dv = QHBoxLayout(detail_card)
        dv.setContentsMargins(12, 8, 12, 8)
        self.detail_label = QLabel("")
        self.detail_label.setObjectName("ViewerDetail")
        self.detail_label.setWordWrap(True)
        dv.addWidget(self.detail_label, 1)
        v.addWidget(detail_card)

        if self.rows:
            self.detail_label.setText("点击上方音条或切换「按键输入列表」，可查看每次输入的时间、物理键与触发的音。")
        else:
            self.detail_label.setText("这份乐谱没有按键事件；可在「按键映射」查看它自带的按键布局。")
        return page

    # ------------------------------------------------------------ 标签页 2：按键输入列表
    def _build_table_tab(self):
        page = QWidget()
        page.setObjectName("ViewerPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        self.model = EventTableModel(self.rows, self)
        self.table = QTableView()
        self.table.setObjectName("ViewerTable")
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        vh = self.table.verticalHeader()
        vh.setVisible(False)
        vh.setDefaultSectionSize(30)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setStretchLastSection(False)
        hh.setSectionsClickable(False)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(1, 96)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 110)
        self.table.selectionModel().currentRowChanged.connect(self._on_table_row_changed)
        v.addWidget(self.table, 1)

        hint = QLabel("选中一行即可查看该次输入，并同步高亮「音序总览」中的音条；「— 无对应音」表示该按键在乐谱映射中没有对应的音，回放时会跳过。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        return page

    # ------------------------------------------------------------ 标签页 3：按键映射
    def _build_mapping_tab(self):
        page = QWidget()
        page.setObjectName("ViewerPage")
        lv = QVBoxLayout(page)
        lv.setContentsMargins(12, 12, 12, 12)
        lv.setSpacing(8)

        lh = QHBoxLayout()
        lh.setSpacing(8)
        lt = QLabel("按键映射（乐谱自带）")
        lt.setObjectName("GroupTitle")
        lh.addWidget(lt)
        lb = QLabel("%d 键" % len(self.score.mapping))
        lb.setObjectName("Badge")
        lh.addWidget(lb)
        lh.addStretch(1)
        lv.addLayout(lh)

        tree = QTreeWidget()
        tree.setColumnCount(2)
        tree.setHeaderLabels(["物理键", "触发的音"])
        tree.setRootIsDecorated(False)
        tree.setUniformRowHeights(True)
        tree.setAlternatingRowColors(True)
        tree.setSelectionMode(QAbstractItemView.NoSelection)
        tree.setFocusPolicy(Qt.NoFocus)
        tree.setIndentation(0)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tree.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        th = tree.header()
        th.setStretchLastSection(False)
        th.setHighlightSections(False)
        th.setSectionsClickable(False)
        th.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        th.setSectionResizeMode(0, QHeaderView.Fixed)
        th.setSectionResizeMode(1, QHeaderView.Stretch)
        tree.setColumnWidth(0, 110)
        for vk in sorted(self.score.mapping.keys(), key=_mapping_sort_key):
            notes = [n for n in self.score.mapping.get(vk, []) if n in NOTE_SET]
            if not notes:
                continue
            QTreeWidgetItem(tree, [keys.vk_name(vk), notes_label(notes)])
        lv.addWidget(tree, 1)
        self.map_tree = tree

        note_lbl = QLabel("回放乐谱时，程序会发送按键序列里的原始按键本身（每个按键的输出与原本的按键一致，不做替换），同时按这张映射表播放本地音。")
        note_lbl.setObjectName("Hint")
        note_lbl.setWordWrap(True)
        lv.addWidget(note_lbl)
        return page

    # ------------------------------------------------------------ 标签页 4：文本显示
    def _build_text_tab(self):
        page = QWidget()
        page.setObjectName("ViewerPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        self.text_content = text_from_events(self.score.events)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("文本显示")
        title.setObjectName("GroupTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.text_info = QLabel("")
        self.text_info.setObjectName("Hint")
        head.addWidget(self.text_info)
        v.addLayout(head)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setObjectName("ScoreText")
        self.text_edit.setReadOnly(True)
        self.text_edit.setFocusPolicy(Qt.NoFocus)
        self.text_edit.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.text_edit.setPlaceholderText("这份乐谱的按键序列中没有可显示的文本字符（只显示字母、数字、符号与回车）。")
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPixelSize(14)
        self.text_edit.setFont(font)
        self.text_edit.setPlainText(self.text_content)
        v.addWidget(self.text_edit, 1)

        hint = QLabel("只显示输入序列中的字母（统一为小写）、数字、符号、空格与回车（回车显示为换行）；方向键、功能键、修饰键等其它按键不显示。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self._update_text_info()
        return page

    def _update_text_info(self):
        n = len(self.text_content)
        lines = self.text_content.count("\n") + (1 if self.text_content else 0)
        if n:
            self.text_info.setText("共 %d 个字符 · %d 行" % (n, lines))
        else:
            self.text_info.setText("没有可显示的文本字符")

    # ------------------------------------------------------------ 选择与联动
    def _on_table_row_changed(self, current, previous=None):
        if self._syncing or not current.isValid():
            return
        self._select_event(int(current.row()), from_table=True)

    def _on_roll_clicked(self, idx: int):
        self._select_event(int(idx), from_table=False)

    def _select_event(self, idx: int, from_table: bool):
        if idx < 0 or idx >= len(self.rows):
            return
        self._syncing = True
        try:
            if not from_table:
                self.table.selectRow(idx)
                self.table.scrollTo(self.model.index(idx, 0), QAbstractItemView.PositionAtCenter)
        finally:
            self._syncing = False
        self.roll.set_selected(idx)
        self._update_detail(idx)

    def _update_detail(self, idx: int):
        t, vk, notes, gap = self.rows[idx]
        base = "第 %d 次输入 · %.3f 秒 · 物理键 %s" % (idx + 1, t, keys.vk_name(vk))
        if gap is not None:
            base += "（距上一次输入 +%.3f 秒）" % gap
        if notes:
            base += "  →  音 %s" % notes_label(notes)
        else:
            base += "  →  在乐谱映射中没有对应的音（回放时跳过）"
        self.detail_label.setText(base)

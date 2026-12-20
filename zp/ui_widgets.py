# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 自绘控件。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from . import keys


class PianoKeyButton(QPushButton):
    """21 键音阶里的单个琴键：显示音名，点击为当前物理键选择 / 取消触发的音。"""

    def __init__(self, note: str, parent=None):
        super().__init__(parent)
        self.note = note
        self._hover = False
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMinimumWidth(62)
        self.setFixedHeight(54)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 11.0, 11.0)

        checked = self.isChecked()
        enabled = self.isEnabled()
        hover = self._hover and enabled

        if checked:
            grad = QLinearGradient(0.0, 0.0, 0.0, h)
            grad.setColorAt(0.0, QColor("#ffe594"))
            grad.setColorAt(1.0, QColor("#efb03a"))
            painter.fillPath(path, grad)
            painter.setPen(QPen(QColor("#fff2cc"), 1.2))
            painter.drawPath(path)
            painter.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
            painter.drawLine(14.0, 3.2, w - 14.0, 3.2)
            note_color = QColor("#211604")
        else:
            if not enabled:
                painter.fillPath(path, QColor("#171c27"))
                painter.setPen(QPen(QColor("#222939"), 1.0))
                painter.drawPath(path)
                note_color = QColor("#5a647a")
            else:
                if hover:
                    grad = QLinearGradient(0.0, 0.0, 0.0, h)
                    grad.setColorAt(0.0, QColor("#323e5b"))
                    grad.setColorAt(1.0, QColor("#232d44"))
                    painter.fillPath(path, grad)
                    painter.setPen(QPen(QColor("#536590"), 1.0))
                else:
                    painter.fillPath(path, QColor("#1c2333"))
                    painter.setPen(QPen(QColor("#2d3850"), 1.0))
                painter.drawPath(path)
                note_color = QColor("#eef2fa")

        font = QFont(self.font())
        font.setPixelSize(19)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(note_color)
        painter.drawText(QRectF(0.0, 0.0, w, h), Qt.AlignHCenter | Qt.AlignVCenter, self.note)
        painter.end()


# ---------------------------------------------------------------- 虚拟键盘（物理按键）
# 每行 15 个单位宽度；元素为 (VK, 显示名, 宽度单位)
_KEYBOARD_ROWS = (
    (
        (0xC0, "`", 1.0), (0x31, "1", 1.0), (0x32, "2", 1.0), (0x33, "3", 1.0),
        (0x34, "4", 1.0), (0x35, "5", 1.0), (0x36, "6", 1.0), (0x37, "7", 1.0),
        (0x38, "8", 1.0), (0x39, "9", 1.0), (0x30, "0", 1.0), (0xBD, "-", 1.0),
        (0xBB, "=", 1.0), (0x08, "Bksp", 2.0),
    ),
    (
        (0x09, "Tab", 1.5), (0x51, "Q", 1.0), (0x57, "W", 1.0), (0x45, "E", 1.0),
        (0x52, "R", 1.0), (0x54, "T", 1.0), (0x59, "Y", 1.0), (0x55, "U", 1.0),
        (0x49, "I", 1.0), (0x4F, "O", 1.0), (0x50, "P", 1.0), (0xDB, "[", 1.0),
        (0xDD, "]", 1.0), (0xDC, "\\", 1.5),
    ),
    (
        (0x14, "Caps", 1.75), (0x41, "A", 1.0), (0x53, "S", 1.0), (0x44, "D", 1.0),
        (0x46, "F", 1.0), (0x47, "G", 1.0), (0x48, "H", 1.0), (0x4A, "J", 1.0),
        (0x4B, "K", 1.0), (0x4C, "L", 1.0), (0xBA, ";", 1.0), (0xDE, "'", 1.0),
        (0x0D, "Enter", 2.25),
    ),
    (
        (0xA0, "Shift", 2.25), (0x5A, "Z", 1.0), (0x58, "X", 1.0), (0x43, "C", 1.0),
        (0x56, "V", 1.0), (0x42, "B", 1.0), (0x4E, "N", 1.0), (0x4D, "M", 1.0),
        (0xBC, ",", 1.0), (0xBE, ".", 1.0), (0xBF, "/", 1.0), (0xA1, "Shift", 2.75),
    ),
    (
        (0xA2, "Ctrl", 1.25), (0x5B, "Win", 1.25), (0xA4, "Alt", 1.25),
        (0x20, "空格", 6.25),
        (0xA5, "Alt", 1.25), (0x5C, "Win", 1.25), (0x5D, "Menu", 1.25), (0xA3, "Ctrl", 1.25),
    ),
)
_KEYBOARD_UNITS = 15.0


class KeyboardWidget(QWidget):
    """虚拟键盘：高亮显示已映射的物理键，点击按键发出 keyClicked(vk)。"""

    keyClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mapping: dict[int, list[str]] = {}
        self._selected: int | None = None
        self._hover: int | None = None
        self._rects: dict[int, QRectF] = {}
        self._labels: dict[int, str] = {}
        for row in _KEYBOARD_ROWS:
            for vk, label, _units in row:
                self._labels[int(vk)] = label
        self._layout_size: tuple[int, int] = (-1, -1)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(192)
        self.setMinimumWidth(720)

    # ------------------------------------------------------------ 状态
    def set_state(self, mapping: dict, selected_vk: int | None):
        self._mapping = {int(k): list(v or []) for k, v in (mapping or {}).items()}
        self._selected = int(selected_vk) if selected_vk is not None else None
        self.update()

    def mapped_keys(self) -> list[int]:
        return [vk for vk in self._labels if vk in self._mapping]

    # ------------------------------------------------------------ 布局 / 命中
    def _compute_layout(self):
        w = float(max(self.width(), 1))
        h = float(max(self.height(), 1))
        margin = 8.0
        gap = 5.0
        rows = len(_KEYBOARD_ROWS)
        kh = max(8.0, (h - margin * 2 - gap * (rows - 1)) / rows)
        usable = w - margin * 2 - gap * (_KEYBOARD_UNITS - 1.0)
        unit = max(1.0, usable / _KEYBOARD_UNITS)
        rects: dict[int, QRectF] = {}
        for r, row in enumerate(_KEYBOARD_ROWS):
            x = margin
            y = margin + r * (kh + gap)
            for vk, _label, units in row:
                kw = units * unit + (units - 1.0) * gap
                rects[int(vk)] = QRectF(x, y, kw, kh)
                x += kw + gap
        self._rects = rects
        self._layout_size = (int(w), int(h))

    def _ensure_layout(self):
        size = (int(max(self.width(), 1)), int(max(self.height(), 1)))
        if size != self._layout_size:
            self._compute_layout()

    def key_rect(self, vk: int) -> QRectF | None:
        self._ensure_layout()
        r = self._rects.get(int(vk))
        return QRectF(r) if r is not None else None

    def hit_test(self, pos) -> int | None:
        self._ensure_layout()
        for vk, rect in self._rects.items():
            if rect.contains(pos):
                return vk
        return None

    # ------------------------------------------------------------ 事件
    def resizeEvent(self, event):
        self._compute_layout()
        super().resizeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            vk = self.hit_test(event.position())
            if vk is not None and keys.is_valid_mapping_key(vk):
                self.keyClicked.emit(int(vk))
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        vk = self.hit_test(event.position()) if self.isEnabled() else None
        if vk is not None and not keys.is_valid_mapping_key(vk):
            vk = None
        if vk != self._hover:
            self._hover = vk
            self.setCursor(Qt.PointingHandCursor if vk is not None else Qt.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover is not None:
            self._hover = None
            self.update()
        super().leaveEvent(event)

    # ------------------------------------------------------------ 绘制
    @staticmethod
    def _short_notes(notes) -> str:
        notes = list(notes or [])
        if not notes:
            return "未选音"
        text = " ".join(notes)
        if len(text) > 10:
            return " ".join(notes[:2]) + "+%d" % max(0, len(notes) - 2)
        return text

    def paintEvent(self, event):
        self._ensure_layout()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        enabled = self.isEnabled()
        for vk, rect in self._rects.items():
            label = self._labels.get(vk, keys.vk_name(vk))
            valid = keys.is_valid_mapping_key(vk)
            mapped = vk in self._mapping
            notes = self._mapping.get(vk) or []
            selected = valid and self._selected == vk
            hover = valid and enabled and self._hover == vk
            w, h = rect.width(), rect.height()
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)

            sub = ""
            if not valid or not enabled:
                fill = QColor("#12161f")
                border = QColor("#1b2230")
                text_color = QColor("#475168")
                sub_color = QColor("#39425a")
            elif selected:
                grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
                grad.setColorAt(0.0, QColor("#ffe594"))
                grad.setColorAt(1.0, QColor("#efb03a"))
                painter.fillPath(path, grad)
                painter.setPen(QPen(QColor("#fff2cc"), 1.6))
                painter.drawPath(path)
                text_color = QColor("#211604")
                sub_color = QColor("#4a3208")
                sub = self._short_notes(notes) if mapped else ""
            elif mapped:
                painter.fillPath(path, QColor("#2b2414"))
                painter.setPen(QPen(QColor("#8f6d2c"), 1.1))
                painter.drawPath(path)
                text_color = QColor("#ffe08a")
                sub_color = QColor("#d9b55e")
                sub = self._short_notes(notes)
            elif hover:
                grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
                grad.setColorAt(0.0, QColor("#323e5b"))
                grad.setColorAt(1.0, QColor("#232d44"))
                painter.fillPath(path, grad)
                painter.setPen(QPen(QColor("#536590"), 1.1))
                painter.drawPath(path)
                text_color = QColor("#eef2fa")
                sub_color = QColor("#9fb0d0")
            else:
                painter.fillPath(path, QColor("#1b2231"))
                painter.setPen(QPen(QColor("#2e3950"), 1.0))
                painter.drawPath(path)
                text_color = QColor("#e6ecf8")
                sub_color = QColor("#8f9bb5")

            if not valid or not enabled:
                # 已选中的按键在禁用时也保留一点提示
                if selected:
                    text_color = QColor("#8a7444")
                if mapped and notes:
                    sub = self._short_notes(notes)
            elif not mapped and not selected:
                sub = ""

            show_sub = bool(sub) and w >= 40.0
            font = QFont(self.font())
            font.setBold(True)
            if show_sub:
                font.setPixelSize(13 if w >= 52 else 11)
                painter.setFont(font)
                painter.setPen(text_color)
                painter.drawText(QRectF(rect.left(), rect.top() + h * 0.08, w, h * 0.48),
                                 Qt.AlignHCenter | Qt.AlignVCenter, label)
                sub_font = QFont(self.font())
                sub_font.setPixelSize(10)
                painter.setFont(sub_font)
                painter.setPen(sub_color)
                painter.drawText(QRectF(rect.left() + 2.0, rect.top() + h * 0.52, w - 4.0, h * 0.40),
                                 Qt.AlignHCenter | Qt.AlignVCenter, sub)
            else:
                font.setPixelSize(13 if w >= 34 else 11)
                painter.setFont(font)
                painter.setPen(text_color)
                painter.drawText(rect, Qt.AlignHCenter | Qt.AlignVCenter, label)
        painter.end()

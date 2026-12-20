# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 通用消息框（统一深色风格、中文按钮）。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)


# ============================================================ 消息框辅助
def ask_confirm(parent, title: str, text: str, yes_text: str = "确定", no_text: str = "取消", danger: bool = False) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    yes_btn = box.addButton(yes_text, QMessageBox.AcceptRole)
    no_btn = box.addButton(no_text, QMessageBox.RejectRole)
    box.setDefaultButton(no_btn)
    box.setEscapeButton(no_btn)
    box.exec()
    return box.clickedButton() is yes_btn


def show_alert(parent, title: str, text: str, kind: str = "info"):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    if kind == "error":
        box.setIcon(QMessageBox.Critical)
    elif kind == "warn":
        box.setIcon(QMessageBox.Warning)
    else:
        box.setIcon(QMessageBox.Information)
    ok_btn = box.addButton("知道了", QMessageBox.AcceptRole)
    box.setDefaultButton(ok_btn)
    box.setEscapeButton(ok_btn)
    box.exec()


# ============================================================ 文本输入框（命名 / 重命名）
class TextPromptDialog(QDialog):
    """统一的深色风格单行文本输入对话框（名称为空时禁用确定按钮）。"""

    def __init__(self, parent, title: str, label: str, default: str = "", ok_text: str = "确定"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(400)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        lbl = QLabel(label)
        lbl.setObjectName("DlgHint")
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        self.edit = QLineEdit(self)
        self.edit.setMaxLength(40)
        self.edit.setText(default)
        self.edit.selectAll()
        v.addWidget(self.edit)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.setFocusPolicy(Qt.NoFocus)
        cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton(ok_text)
        self.ok_btn.setProperty("kind", "primary")
        self.ok_btn.setFocusPolicy(Qt.NoFocus)
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self._accept)
        row.addWidget(cancel_btn)
        row.addWidget(self.ok_btn)
        v.addLayout(row)
        self.edit.textChanged.connect(self._sync_ok)
        self._sync_ok(self.edit.text())

    def _sync_ok(self, text: str):
        self.ok_btn.setEnabled(bool(str(text or "").strip()))

    def _accept(self):
        if self.edit.text().strip():
            self.accept()

    def value(self) -> str:
        return self.edit.text().strip()


def ask_text(parent, title: str, label: str, default: str = "", ok_text: str = "确定") -> str | None:
    """弹出文本输入框；取消或空文本返回 None。"""
    dlg = TextPromptDialog(parent, title, label, default, ok_text)
    if dlg.exec() == QDialog.Accepted:
        return dlg.value() or None
    return None

# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 界面主题（配色、QSS 与图标绘制）。"""
from __future__ import annotations

from string import Template

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import QApplication, QWidget

BG = "#0d1017"
PANEL = "#151a25"
INSET = "#10141d"
BORDER = "#242c3f"
TEXT = "#edf0f7"
TEXT_2 = "#a0aac0"
MUTED = "#6e7890"
GOLD = "#f5c24f"
GOLD_LIGHT = "#ffe08a"
GREEN = "#35d69a"
RED = "#ff5d62"

_QSS = Template(r"""
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"; font-size: 13px; color: $TEXT; }
QWidget#Root { background-color: $BG; }
QDialog { background-color: #10141d; }
QToolTip { background-color: #222a3b; color: $TEXT; border: 1px solid #3c4965; padding: 5px 8px; font-size: 12px; }

QFrame#Card { background-color: $PANEL; border: 1px solid $BORDER; border-radius: 14px; }
QFrame#InnerCard { background-color: #171d2b; border: 1px solid #273147; border-radius: 12px; }
QFrame#AccentBar { background-color: $GOLD; border: none; border-radius: 1px; }

QLabel { background: transparent; color: $TEXT; }
QLabel#AppTitle { font-size: 24px; font-weight: 800; color: #f7f9fd; }
QLabel#AppTagline { font-size: 11px; color: $MUTED; }
QLabel#CardTitle { font-size: 15px; font-weight: 700; color: #f1f4fa; }
QLabel#Badge { background-color: #1c2434; border: 1px solid #2c374e; border-radius: 10px; padding: 2px 9px; color: #96a2bc; font-size: 11px; }
QLabel#Hint { color: $MUTED; font-size: 11px; }
QLabel#Muted { color: $TEXT_2; font-size: 12px; }
QLabel#ScoreTitle { font-size: 16px; font-weight: 700; color: #f3f6fb; }
QLabel#ScoreMeta { color: #8d98b0; font-size: 12px; }
QLabel#OctaveLabel { color: #7b869e; font-size: 11px; font-weight: 600; }
QLabel#KeyChip { background-color: #1a2130; border: 1px dashed #36425c; border-radius: 9px; padding: 2px 10px; color: #7d89a2; font-size: 12px; font-weight: 600; }
QLabel#KeyChip[active="true"] { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffe08a, stop:1 #f0b23c); border: 1px solid #ffe9b5; color: #211604; font-weight: 800; }
QLabel#MapState { color: $MUTED; font-size: 11px; }
QLabel#MapState[active="true"] { color: $GOLD; }
QLabel#DialogTitle { font-size: 18px; font-weight: 800; color: #f7f9fd; }
QLabel#DialogSub { font-size: 12px; color: #8d98b0; }
QLabel#DlgHint { font-size: 12px; color: #8e99b2; }
QLabel#DlgHint[state="error"] { color: #ff7a80; }
QLabel#DlgHint[state="ok"] { color: #4fe0a8; }
QLabel#DlgHint[state="warn"] { color: $GOLD; }
QLabel#KeyCap { background-color: #0f141e; border: 1px solid #2c3853; border-radius: 7px; padding: 5px 8px; color: #ffd77a; font-size: 13px; font-weight: 800; }
QLabel#KeyCap[capturing="true"] { border: 1px solid $GOLD; background-color: #241d10; }

/* ---------------- 普通按钮（默认幽灵按钮） */
QPushButton { background-color: #1c2333; border: 1px solid #2b354b; border-radius: 8px; padding: 6px 12px; color: #d7deee; font-size: 12px; font-weight: 500; outline: none; }
QPushButton:hover { background-color: #252f45; border-color: #44547a; color: #ffffff; }
QPushButton:pressed { background-color: #182030; }
QPushButton:disabled { background-color: #161b26; border-color: #222939; color: #5a6379; }

QPushButton[kind="primary"] { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffe08a, stop:1 #f0b23c); border: 1px solid #ffe9b5; color: #201605; font-weight: 800; padding: 7px 18px; }
QPushButton[kind="primary"]:hover { background-color: #ffeaab; border-color: #fff3d6; color: #201605; }
QPushButton[kind="primary"]:pressed { background-color: #e8ab36; }
QPushButton[kind="primary"]:disabled { background-color: #29271f; border-color: #3a3527; color: #6f674f; }

QPushButton[kind="ghost"] { background-color: transparent; border: 1px solid transparent; color: #93a0ba; padding: 6px 10px; }
QPushButton[kind="ghost"]:hover { background-color: #1c2435; border-color: #2b354b; color: #e8ecf5; }
QPushButton[kind="ghost"]:disabled { background-color: transparent; border-color: transparent; color: #4a5367; }

QPushButton[kind="accent"] { background-color: #2c2211; border: 1px solid #866628; color: #ffdf8c; font-weight: 700; }
QPushButton[kind="accent"]:hover { background-color: #3a2d16; border-color: #c1923b; color: #fff0c8; }
QPushButton[kind="accent"]:pressed { background-color: #20190d; }
QPushButton[kind="accent"]:disabled { background-color: #17191f; border-color: #262831; color: #5e5a50; }

/* ---------------- 顶栏主按钮 */
QPushButton#EnableButton { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffe08a, stop:1 #eeb03a); border: 1px solid #ffeab7; border-radius: 22px; color: #1f1504; font-size: 14px; font-weight: 800; padding: 0px 24px; min-height: 44px; }
QPushButton#EnableButton:hover { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffeab0, stop:1 #f7c053); border-color: #fff3d6; }
QPushButton#EnableButton:pressed { background-color: #e8ab36; }
QPushButton#EnableButton[on="true"] { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #5ceeb9, stop:1 #20b27c); border-color: #a6f9db; color: #04160e; }
QPushButton#EnableButton[on="true"]:hover { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #77f4c7, stop:1 #2ac48c); border-color: #c4fdea; }
QPushButton#EnableButton:disabled { background-color: #1a1f2b; border-color: #2a3245; color: #5e6980; }

QPushButton#StopButton { background-color: #2a171b; border: 1px solid #5c2b34; border-radius: 22px; color: #ff9aa0; font-size: 13px; font-weight: 700; padding: 0px 18px; min-height: 42px; }
QPushButton#StopButton:hover { background-color: #381d23; border-color: #8c3a47; color: #ffd0d2; }
QPushButton#StopButton:pressed { background-color: #231317; }
QPushButton#StopButton:disabled { background-color: #161b25; border-color: #242b3a; color: #4f596f; }

/* ---------------- 录制按钮 */
QPushButton#RecButton { background-color: #241820; border: 1px solid #5a2a36; color: #ff9ea2; font-weight: 600; padding: 6px 14px; min-width: 138px; }
QPushButton#RecButton:hover { background-color: #301e28; border-color: #8f3d4f; color: #ffc4c7; }
QPushButton#RecButton:pressed { background-color: #1d1319; }
QPushButton#RecButton[recording="true"] { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff6f73, stop:1 #de3f46); border: 1px solid #ffa2a5; color: #ffffff; font-weight: 700; }
QPushButton#RecButton[recording="true"]:hover { background-color: #ff7f83; border-color: #ffc2c4; color: #ffffff; }
QPushButton#RecButton:disabled { background-color: #191a20; border-color: #262a34; color: #5a5f6c; }

/* ---------------- 复选框 / 下拉框 */
QCheckBox { color: #b9c3d8; spacing: 7px; font-size: 12px; background: transparent; }
QCheckBox:hover { color: #e3e9f4; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 5px; border: 1px solid #3a4662; background-color: #131926; }
QCheckBox::indicator:hover { border-color: #5b6d93; }
QCheckBox::indicator:checked { background-color: $GOLD; border-color: #ffe8a8; }
QCheckBox::indicator:checked:hover { background-color: #ffd36b; }
QCheckBox::indicator:disabled { border-color: #2a3245; background-color: #151a25; }
QCheckBox::indicator:checked:disabled { background-color: #554e3b; border-color: #554e3b; }
QCheckBox:disabled { color: #596277; }

QComboBox { background-color: #1a2130; border: 1px solid #2b354b; border-radius: 8px; padding: 4px 8px 4px 10px; color: #d7deee; font-size: 12px; min-height: 24px; outline: none; }
QComboBox:hover { border-color: #44547a; background-color: #1f2839; }
QComboBox:disabled { color: #596277; border-color: #222939; background-color: #161b26; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background-color: #1a2130; border: 1px solid #3a4662; selection-background-color: $GOLD; selection-color: #1a1304; outline: none; padding: 4px; color: #d7deee; }

/* ---------------- 文本输入框 */
QLineEdit { background-color: #10141d; border: 1px solid #2b354b; border-radius: 8px; padding: 7px 10px; color: #eef2fa; font-size: 13px; selection-background-color: $GOLD; selection-color: #1c1304; outline: none; }
QLineEdit:hover { border-color: #44547a; }
QLineEdit:focus { border-color: $GOLD; background-color: #121822; }

/* ---------------- 列表 */
QTreeWidget { background-color: #10141d; alternate-background-color: #121722; border: 1px solid #222a3c; border-radius: 10px; outline: none; padding: 2px; }
QTreeWidget::item { height: 31px; padding: 0px 6px; border: none; color: #d9e0ee; font-size: 12px; }
QTreeWidget::item:hover { background-color: #1a2233; }
QTreeWidget::item:selected { background-color: #f5c24f; color: #1c1304; }
QTreeWidget::item:selected:hover { background-color: #ffd36b; color: #1c1304; }
QHeaderView::section { background-color: #171d2b; color: #8c98b1; border: none; border-bottom: 1px solid #242d40; padding: 6px 8px; font-size: 11px; font-weight: 700; }

/* ---------------- 滚动条 */
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px 1px 2px 1px; }
QScrollBar::handle:vertical { background: #2c374f; border-radius: 3px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #40507a; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { height: 0px; background: transparent; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }

/* ---------------- 原生消息框（跟随深色主题） */
QMessageBox { background-color: #171d29; }
QMessageBox QLabel { color: #e9edf6; font-size: 13px; background: transparent; }
QMessageBox QPushButton { min-width: 86px; min-height: 30px; background-color: #212a3d; border: 1px solid #35415c; border-radius: 8px; padding: 5px 14px; color: #dfe5f2; font-size: 13px; font-weight: 600; }
QMessageBox QPushButton:hover { background-color: #2a3650; border-color: #4d6090; color: #ffffff; }
QMessageBox QPushButton:default { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffe08a, stop:1 #f0b23c); border-color: #ffe9b5; color: #201605; font-weight: 800; }
QMessageBox QPushButton:default:hover { background-color: #ffeaab; color: #201605; }

/* ---------------- 回放准备遮罩 */
QWidget#Overlay { background-color: rgba(5, 7, 12, 236); }
QLabel#OverlayTitle { color: $GOLD; font-size: 16px; font-weight: 700; letter-spacing: 6px; }
QLabel#OverlayNum { color: #ffe08a; font-size: 128px; font-weight: 900; }
QLabel#OverlayDesc { color: #eef1f8; font-size: 18px; font-weight: 700; }
QLabel#OverlaySub { color: #8f9bb5; font-size: 12px; }

/* ---------------- 托盘右键菜单 */
QMenu { background-color: #1a2130; border: 1px solid #3a4662; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 6px; color: #d7deee; font-size: 12px; background-color: transparent; }
QMenu::item:selected { background-color: #2a3650; color: #ffffff; }
QMenu::item:disabled { color: #5a6379; }
QMenu::separator { height: 1px; background-color: #2c374e; margin: 5px 8px; }

/* ---------------- 页面切换（演奏主界面 / 乐谱库） */
QWidget#StackPage { background-color: transparent; }
QStackedWidget#Pages { background-color: transparent; }
QLabel#PageTitle { font-size: 19px; font-weight: 800; color: #f7f9fd; }
QPushButton#NavButton { background-color: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0px; padding: 8px 14px; color: #8d98b0; font-size: 13px; font-weight: 700; }
QPushButton#NavButton:hover { color: #e8ecf5; background-color: transparent; }
QPushButton#NavButton[current="true"] { color: #ffd77a; border-bottom: 2px solid #f5c24f; }

/* ---------------- 乐谱库列表与文本显示 */
QListWidget#ScoreList { background-color: #10141d; border: 1px solid #222a3c; border-radius: 10px; outline: none; padding: 4px; color: #d9e0ee; font-size: 12px; }
QListWidget#ScoreList::item { padding: 8px 10px; border-radius: 8px; color: #d9e0ee; border: 1px solid transparent; }
QListWidget#ScoreList::item:hover { background-color: #1a2233; }
QListWidget#ScoreList::item:selected { background-color: #f5c24f; color: #1c1304; }
QPlainTextEdit#ScoreText { background-color: #0b0f16; border: 1px solid #222a3c; border-radius: 10px; padding: 10px 12px; color: #e6ecf8; selection-background-color: #f5c24f; selection-color: #1c1304; }

/* ---------------- 乐谱查看页面 */
QDialog#ViewerDialog { background-color: #0d1017; }
QWidget#ViewerPage { background-color: transparent; }
QTabWidget::pane { border: 1px solid #222a3c; border-radius: 10px; background-color: #10141d; top: -1px; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: #8d98b0; padding: 8px 16px; margin-right: 2px; border: none; border-bottom: 2px solid transparent; font-size: 13px; font-weight: 600; min-width: 72px; }
QTabBar::tab:hover { color: #e2e8f4; }
QTabBar::tab:selected { color: #ffd77a; border-bottom: 2px solid #f5c24f; }
QTableView { background-color: #10141d; alternate-background-color: #121722; border: 1px solid #222a3c; border-radius: 10px; color: #d9e0ee; font-size: 12px; gridline-color: #1c2434; outline: none; selection-background-color: #f5c24f; selection-color: #1c1304; }
QTableView::item { padding: 0px 6px; border: none; }
QTableView::item:hover { background-color: #1a2233; }
QTableView::item:selected { background-color: #f5c24f; color: #1c1304; }
QTableView::item:selected:hover { background-color: #ffd36b; color: #1c1304; }
QScrollArea#RollScroll { background-color: #10141d; border: 1px solid #222a3c; border-radius: 10px; }
QScrollArea#RollScroll > QWidget > QWidget { background-color: #10141d; }
QLabel#ViewerDetail { color: #eef2fa; font-size: 13px; font-weight: 600; }
QLabel#GroupTitle { color: #d6deee; font-size: 13px; font-weight: 700; }
QLabel#GroupRange { color: #77839c; font-size: 11px; font-weight: 600; }

/* ---------------- 练习模式 */
QLabel#PracticeStats { color: #dbe3f3; font-size: 13px; font-weight: 700; }
QLabel#PracticeNext { color: #ffd77a; font-size: 13px; font-weight: 700; }
QLabel#PracticeResult { background-color: #11241e; border: 1px solid #2b6654; border-radius: 8px; padding: 6px 10px; color: #84f2c9; font-size: 12px; font-weight: 700; }
QLabel#KeyMini { background-color: #0f141e; border: 1px solid #2c3853; border-radius: 6px; padding: 2px 6px; color: #ffd77a; font-size: 12px; font-weight: 800; }
""")

QSS = _QSS.substitute(
    BG=BG, PANEL=PANEL, INSET=INSET, BORDER=BORDER, TEXT=TEXT, TEXT_2=TEXT_2,
    MUTED=MUTED, GOLD=GOLD, GOLD_LIGHT=GOLD_LIGHT, GREEN=GREEN, RED=RED,
)


def apply_app_style(app: QApplication):
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Base, QColor(INSET))
    pal.setColor(QPalette.AlternateBase, QColor("#121722"))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor("#1c2333"))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor(GOLD))
    pal.setColor(QPalette.HighlightedText, QColor("#1a1304"))
    pal.setColor(QPalette.ToolTipBase, QColor("#222a3b"))
    pal.setColor(QPalette.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.PlaceholderText, QColor(MUTED))
    pal.setColor(QPalette.Link, QColor(GOLD))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#5a6379"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#5a6379"))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#5a6379"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)


def repolish(widget: QWidget):
    """动态属性变化后重新应用样式。"""
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
    except Exception:
        pass


def make_logo_pixmap(size: int = 46) -> QPixmap:
    """绘制应用 Logo：金色圆角徽章 + 钢琴键。"""
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    r = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    path = QPainterPath()
    path.addRoundedRect(r, size * 0.27, size * 0.27)
    g = QLinearGradient(0, 0, 0, size)
    g.setColorAt(0.0, QColor("#ffe392"))
    g.setColorAt(1.0, QColor("#e7a02a"))
    p.fillPath(path, g)
    p.setPen(QPen(QColor("#fff2cf"), 1.0))
    p.drawPath(path)

    # 五个白键（深色）与三个黑键
    ix = size * 0.17
    iy = size * 0.24
    iw = size * 0.66
    ih = size * 0.52
    n = 5
    gap = size * 0.022
    kw = iw / n
    for i in range(n):
        x = ix + i * kw + gap / 2.0
        w = kw - gap
        kp = QPainterPath()
        kp.addRoundedRect(QRectF(x, iy, w, ih), size * 0.055, size * 0.055)
        p.fillPath(kp, QColor("#fff8e9"))
    for frac in (1.0, 2.0, 4.0):
        cx = ix + frac * kw
        bw = kw * 0.52
        bp = QPainterPath()
        bp.addRoundedRect(QRectF(cx - bw / 2.0, iy, bw, ih * 0.58), size * 0.04, size * 0.04)
        p.fillPath(bp, QColor("#1c1406"))
    p.end()
    return pm


def app_icon_from_pixmap() -> QPixmap:
    """用于窗口图标的较大 Logo（多尺寸由 Qt 缩放）。"""
    pm = QPixmap(128, 128)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    small = make_logo_pixmap(128)
    p.drawPixmap(0, 0, small)
    p.end()
    return pm

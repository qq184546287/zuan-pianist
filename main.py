# -*- coding: utf-8 -*-
"""祖安钢琴师 —— 程序入口。

直接运行：  python main.py
打包后：    祖安钢琴师.exe
"""
from __future__ import annotations

import os
import sys


def _bootstrap_path():
    """支持从任意工作目录运行（例如双击 .py 或在 IDE 里启动）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)


def _fatal(title: str, message: str):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    except Exception:
        try:
            sys.stderr.write(message + "\n")
        except Exception:
            pass


def main() -> int:
    _bootstrap_path()
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication
    except Exception as exc:
        _fatal("祖安钢琴师 · 缺少依赖",
               "无法加载图形界面库 PySide6：\n%s\n\n"
               "请运行打包好的「祖安钢琴师.exe」，或在项目目录执行：\n"
               "  .venv\\Scripts\\python.exe -m pip install -r requirements.txt" % exc)
        return 1
    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName("祖安钢琴师")
    app.setApplicationDisplayName("祖安钢琴师")
    app.setOrganizationName("ZuanPianist")

    try:
        from zp.ui_theme import apply_app_style
        from zp.ui_main import MainWindow
        apply_app_style(app)
        window = MainWindow()
        window.show()
    except Exception:
        import traceback
        detail = traceback.format_exc()
        _fatal("祖安钢琴师 · 启动失败", "程序启动时发生错误：\n\n" + detail[-1500:])
        return 1
    return int(app.exec())


if __name__ == "__main__":
    sys.exit(main())

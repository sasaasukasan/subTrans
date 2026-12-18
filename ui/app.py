"""GUI bootstrap: dark theme, DPI awareness, single window."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from core import config as cfgmod
from ui import icons as iconmod
from ui.main_window import MainWindow
from ui.state import AppState

DARK_QSS = """
QWidget { background:#0d1117; color:#dfe3e8; font-size:12px; }
QLabel { background:transparent; }
QPushButton { background:#1d2530; border:1px solid #2b3542; border-radius:7px;
              padding:6px 14px; color:#dfe3e8; }
QPushButton:hover { background:#232d3a; }
QPushButton:pressed { background:#161d26; }
QPushButton:disabled { color:#5c6675; border-color:#20262e; }
QPushButton:default { border-color:#3d7eff; }
QTableWidget { background:#0f1318; alternate-background-color:#121821;
               border:1px solid #232a33; border-radius:8px;
               gridline-color:#1a212b; selection-background-color:#1d2a3a; }
QHeaderView::section { background:#141a22; color:#9aa4b2; border:none;
                       border-bottom:1px solid #232a33; padding:6px; }
QCheckBox { spacing:6px; }
QSplitter::handle { background:#1a212b; }
QTextEdit, QPlainTextEdit { selection-background-color:#2b4a6f; }
QScrollBar:vertical { background:#0f1318; width:10px; }
QScrollBar::handle:vertical { background:#2a3340; border-radius:5px; min-height:30px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; }
"""


def apply_theme(app):
    """Fusion + the dark sheet; shared by the app and by UI self-tests."""
    app.setApplicationName("subTrans")
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 9))
    return app


def apply_dark_titlebar(win) -> bool:
    """把系统标题栏染成深色（Win10 1809+ 的 DWMWA_USE_IMMERSIVE_DARK_MODE）。

    Win10 只支持"深/浅"二选一；Win11 22H2+ 还能用属性 35/36 指定任意色。
    失败时静默返回 False，窗口照常可用。
    """
    import ctypes
    try:
        hwnd = int(win.winId())
        value = ctypes.c_int(1)
        ret = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(value), ctypes.sizeof(value))
        return ret == 0
    except Exception:
        return False


def _initial_page(argv):
    for i, a in enumerate(argv or []):
        if a == "--page" and i + 1 < len(argv):
            return str(argv[i + 1])
        if a.startswith("--page="):
            return a.split("=", 1)[1]
    return ""


def run(argv=None):
    # Qt 6 already sets PER_MONITOR_AWARE_V2; calling SetProcessDpiAwareness(2)
    # first makes Qt's own call fail and can upset the COM apartment.
    app = apply_theme(QApplication(argv or sys.argv))

    cfg = cfgmod.ensure()
    state = AppState(cfg)
    win = MainWindow(state)
    app.setWindowIcon(iconmod.make_icon())
    # 深色标题栏必须在 show() 之前设：Win10 上 show 之后再调 DwmSetWindowAttribute
    # 会返回 S_OK 但界面不变（实测 A/B 对比确认），winId() 会先建好原生窗口。
    win.ensurePolished()
    apply_dark_titlebar(win)
    try:
        import os as _os
        import sys as _sys
        import time as _time
        _exe = _sys.executable if getattr(_sys, "frozen", False) else __file__
        _stamp = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_os.path.getmtime(_exe)))
        from ui.overlay_window import _alog
        _alog(f"start pid={_os.getpid()} build={_stamp} frozen={getattr(_sys, 'frozen', False)}")
    except Exception:
        pass
    win.show()
    state.pages = win.pages
    page = _initial_page(argv or sys.argv)
    if page:
        win.goto(page)
    return app.exec()

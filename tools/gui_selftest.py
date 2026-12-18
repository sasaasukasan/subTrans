"""GUI end-to-end self test (no clicks needed).

    python tools/gui_selftest.py

1. shows a fake game window ("FAKEGAME") with one English line where a VN
   would put its text box,
2. points subTrans at it and starts the real pipeline,
3. saves out/selftest_ui.png (app window) and out/selftest_screen.png,
4. prints every event so the console shows OCR + translation.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from core import config as cfgmod, window as winmod  # noqa: E402
from ui import app as uiapp  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.state import AppState  # noqa: E402

LINE = "I thought to let go of this memory when I came to the academy, but the closer I got with you, the more I came to see her in you."


class FakeGame(QWidget):
    """Dark background + one white line at ~82% height."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("FAKEGAME")
        self.setGeometry(20, 40, 1280, 720)
        self.setStyleSheet("background:#121a22;")

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#121a22"))
        ja = os.environ.get("FAKEGAME_LANG", "en").lower() == "ja"
        p.setFont(QFont("Yu Gothic" if ja else "Microsoft YaHei UI", 13))
        p.setPen(QColor("#ffffff"))
        r = self.rect()
        p.drawText(r.adjusted(60, int(r.height() * 0.80), -60, -10),
                   Qt.AlignHCenter | Qt.TextWordWrap,
                   "彼女はつまずきながら、リッカの方へと歩いていった。" if ja else LINE)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(uiapp.DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 9))

    cfg = cfgmod.ensure()
    state = AppState(cfg)
    win = MainWindow(state)
    state.pages = win.pages
    fake = FakeGame()
    fake.show()
    win.show()

    events = []

    def on_event(ev):
        events.append(ev)
        t = ev.get("type")
        if t == "log":
            print("LOG", ev.get("msg"))
        elif t == "caption":
            print("CAP", "temp" if ev.get("provisional") else "final",
                  ev.get("text"), ev.get("ms"), "ms")

    state.event.connect(on_event)

    def step_pick():
        winmod.to_front(int(fake.winId()))
        hwnd = int(fake.winId())
        print("fake hwnd", hwnd, winmod.describe(hwnd))
        state.select_window(hwnd, "FAKEGAME")
        win.pages['dashboard'].refresh_windows()
        win.pages['dashboard'].update_region()
        print("region px:", state.region_pixels())

    def step_start():
        print("start ->", state.start())

    def step_shot():
        win.grab().save(os.path.join(HERE, "out", "selftest_ui.png"))
        import mss
        import numpy as np
        with mss.mss() as sct:
            img = np.array(sct.grab(sct.monitors[1]))[:, :, :3]
        import cv2
        cv2.imwrite(os.path.join(HERE, "out", "selftest_screen.png"), img)
        print("saved selftest_ui.png / selftest_screen.png")

    def step_finish():
        print("stopping")
        state.stop()
        QTimer.singleShot(1200, app.quit)

    QTimer.singleShot(1200, step_pick)
    QTimer.singleShot(2200, step_start)
    QTimer.singleShot(9000, step_shot)
    QTimer.singleShot(11000, step_finish)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

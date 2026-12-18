"""Check the style page's 屏幕预览 button: it must show the real overlay
(same window, same geometry rules) and hide it again after the timeout."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(HERE)

import mss  # noqa: E402
import numpy as np  # noqa: E402
import cv2  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import ui.app as A  # noqa: E402
from core import config as cfgmod  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.state import AppState  # noqa: E402

OUT = os.path.join(HERE, "out")


def shot(name):
    with mss.MSS() as s:
        img = np.array(s.grab(s.monitors[1]))[:, :, :3]
    cv2.imwrite(os.path.join(OUT, name), img)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(A.DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 9))
    state = AppState(cfgmod.ensure())
    win = MainWindow(state)
    win.show()
    win.goto("style")
    page = win.pages["style"]

    def go():
        page.sp_size.setValue(40)
        page.sp_stroke.setValue(3)
        page.bt_fg.set_color("#ffe08a")
        page._changed()
        page.ed_sample.setText(page.SAMPLE_LONG)
        page._try_on_screen()
        app.processEvents()
        QTimer.singleShot(900, lambda: (shot("try_overlay.png"),
                                        print("[try] overlay visible",
                                              win.overlay.isVisible(),
                                              "size_px", win.overlay.size_px(),
                                              "text", win.overlay._text[:20])))
        QTimer.singleShot(6500, lambda: (shot("try_overlay_after.png"),
                                         print("[try] after timeout visible",
                                               win.overlay.isVisible()),
                                         app.quit()))

    QTimer.singleShot(1000, go)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

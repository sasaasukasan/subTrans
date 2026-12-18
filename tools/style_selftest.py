"""Self test for the P2 style page: render it, then drive the controls and
verify the caption style actually reaches the overlay window."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(HERE)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import ui.app as A  # noqa: E402
from core import config as cfgmod  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.state import AppState  # noqa: E402

OUT = os.path.join(HERE, "out")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(A.DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 9))
    state = AppState(cfgmod.ensure())
    win = MainWindow(state)
    win.resize(1180, 780)
    win.show()

    page = win.pages["style"]
    win.goto("style")

    def shots():
        win.grab().save(os.path.join(OUT, "style_page.png"))
        page.canvas.grab().save(os.path.join(OUT, "style_preview.png"))

        before = win.overlay._h
        page.sp_size.setValue(44)
        page.sp_stroke.setValue(4)
        page.cb_align.setCurrentText("left")
        page.sp_yoff.setValue(-40)
        app.processEvents()
        after = win.overlay._h
        st = page.collect()
        print("[style] size", st["font_size"], "stroke", st["stroke_width"],
              "align", st["text_align"], "yoff", st["y_offset"])
        print("[style] overlay height", before, "->", after)
        print("[style] cfg saved size", state.cfg["overlay"]["font_size"],
              "stroke", state.cfg["overlay"]["stroke_width"])

        # long text -> 3 lines, check wrapping + window height fits max_lines
        page.ed_sample.setText(page.SAMPLE_MULTI)
        app.processEvents()
        lines = win.overlay._lines
        print("[style] sample lines", len(lines), lines[:2])
        page.canvas.grab().save(os.path.join(OUT, "style_preview_long.png"))
        win.grab().save(os.path.join(OUT, "style_page_after.png"))

        page.btn_default.click()
        app.processEvents()
        print("[style] reset ->", page.collect()["font_size"], page.collect()["stroke_width"])
        app.quit()

    QTimer.singleShot(1200, shots)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

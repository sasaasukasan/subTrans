"""Same as pause_hide_live but logs every pipeline event to a file."""
import os, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from core import config as cfgmod, win_utils
from ui import app as uiapp
from ui.main_window import MainWindow
from ui.state import AppState

LINE = "I thought to let go of this memory when I came to the academy."
LOG = open(os.path.join(HERE, "out", "pause_events.log"), "w", encoding="utf-8")


def note(*a):
    print(*a, file=LOG, flush=True)


class FakeGame(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FAKEGAME")
        self.setGeometry(30, 50, 1280, 720)
        self.setStyleSheet("background:#101820;")

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101820"))
        p.setFont(QFont("Microsoft YaHei UI", 15))
        p.setPen(QColor("#ffffff"))
        r = self.rect()
        p.drawText(r.adjusted(60, int(r.height() * 0.87), -60, -10),
                   Qt.AlignHCenter | Qt.TextWordWrap, LINE)


def main():
    win_utils.set_dpi_aware()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(uiapp.DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 9))
    state = AppState(cfgmod.ensure())
    win = MainWindow(state)
    win.show()
    game = FakeGame()
    game.show()
    game.raise_()
    game.activateWindow()

    seen = []
    state.event.connect(lambda ev: (seen.append(ev), note("EV", ev.get("type"), ev.get("value") or ev.get("text") or ev.get("msg") or "")))

    def step1():
        hwnd = int(game.winId())
        note("select:", state.select_window(hwnd, "FAKEGAME"), "start:", state.start())
        game.raise_(); game.activateWindow()

    def step2():
        note("t7 running:", state.is_running(), "overlay:", win.overlay.isVisible(),
             "last:", (state.last_caption or "")[:30])
        note("state events:", [e.get("value") for e in seen if e.get("type") == "state"])

    def step3():          # switch away from the game
        win.show(); win.raise_(); win.activateWindow()

    def check_hidden():
        note("left game -> overlay visible:", win.overlay.isVisible())

    def step4():          # back into the game
        game.raise_(); game.activateWindow()

    def check_back():
        note("back in game -> overlay visible:", win.overlay.isVisible(),
             "last:", (state.last_caption or "")[:30])

    def step5():
        state.stop()

    def check_stop():
        note("stopped -> overlay visible:", win.overlay.isVisible())
        note("SCENES:", [e.get("value") for e in seen if e.get("type") == "state"])
        LOG.close()
        app.exit(0)

    QTimer.singleShot(900, step1)
    QTimer.singleShot(7000, step2)
    QTimer.singleShot(7600, step3)
    QTimer.singleShot(9800, check_hidden)
    QTimer.singleShot(10400, step4)
    QTimer.singleShot(12600, check_back)
    QTimer.singleShot(13200, step5)
    QTimer.singleShot(14200, check_stop)
    app.exec()


main()

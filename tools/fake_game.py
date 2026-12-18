# -*- coding: utf-8 -*-
"""A separate-process fake game window, used by tools/restart_test.py."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QApplication, QWidget

LINE = ("I thought to let go of this memory when I came to the academy, "
        "but the closer I got with you, the more I came to see her in you.")
# FAKEGAME_LANG=ja 时换成日语台词（用 Yu Gothic 渲染）
LINE_JA = "彼女はつまずきながら、リッカの方へと歩いていった。"
LANG = os.environ.get("FAKEGAME_LANG", "en").lower()


class FakeGame(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FAKEGAME")
        self.setGeometry(30, 50, 1280, 720)
        self.setStyleSheet("background:#101820;")

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101820"))
        ja = LANG == "ja"
        p.setFont(QFont("Yu Gothic" if ja else "Microsoft YaHei UI", 15))
        p.setPen(QColor("#ffffff"))
        r = self.rect()
        p.drawText(r.adjusted(60, int(r.height() * 0.84), -60, -10),
                   Qt.AlignHCenter | Qt.TextWordWrap, LINE_JA if ja else LINE)


def main():
    app = QApplication(sys.argv)
    w = FakeGame()
    w.show()
    w.raise_()
    w.activateWindow()
    print("HWND", int(w.winId()), flush=True)
    app.exec()


if __name__ == "__main__":
    main()

"""Full-screen dimmed overlay for picking the subtitle region with the mouse.

The screen is grabbed once with mss and shown as the background, so the user
drags over a frozen picture - that keeps the selection stable even for animated
game scenes.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from core import win_utils


def grab_desktop():
    """(QImage, QRect) of the whole virtual desktop, or (None, QRect())."""
    import mss
    with mss.mss() as s:
        mon = s.monitors[0]          # [0] = union of every monitor
        img = np.array(s.grab(mon))[:, :, :3]      # BGR
    rect = QRect(int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"]))
    rgb = np.ascontiguousarray(img[:, :, ::-1])
    qimg = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888)
    return qimg.copy(), rect


class RegionSelector(QWidget):
    finished = Signal(object)      # dict(x, y, w, h) in screen pixels, or None
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self._bg, self._vrect = grab_desktop()
        # Qt geometry is in logical pixels, the mss rect is physical: lay the
        # window over the real screen and remember the ratio for the result.
        scr = QGuiApplication.screenAt(self._vrect.center()) or QGuiApplication.primaryScreen()
        self._dpr = float(scr.devicePixelRatio()) if scr else 1.0
        self._origin = scr.geometry().topLeft() if scr else QPoint(0, 0)
        if self._bg is None:
            self._vrect = QRect(0, 0, 1, 1)
        self.setGeometry(scr.geometry() if scr else QRect(0, 0, 640, 480))
        self._start = None
        self._cur = None
        self._done = False

    # --------------------------------------------------------------- events
    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self._finish(None)
        elif ev.key() in (Qt.Key_Return, Qt.Key_Enter) and self._start and self._cur:
            self._select()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._start = ev.position().toPoint()
            self._cur = self._start
            self.update()

    def mouseMoveEvent(self, ev):
        if self._start is not None:
            self._cur = ev.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._start is not None:
            self._cur = ev.position().toPoint()
            self._select()

    # --------------------------------------------------------------- helpers
    def _rect(self):
        if not self._start or not self._cur:
            return QRect()
        return QRect(self._start, self._cur).normalized()

    def _select(self):
        r = self._rect()
        if r.width() < 20 or r.height() < 10:
            self._start = self._cur = None
            self.update()
            return
        x = self._vrect.left() + int(round(r.x() * self._dpr))
        y = self._vrect.top() + int(round(r.y() * self._dpr))
        self._finish({"x": x, "y": y,
                      "w": int(round(r.width() * self._dpr)),
                      "h": int(round(r.height() * self._dpr))})

    def _finish(self, result):
        if self._done:
            return
        self._done = True
        try:
            if result:
                self.finished.emit(result)
            else:
                self.cancelled.emit()
        finally:
            self.close()

    # --------------------------------------------------------------- paint
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        if self._bg is not None:
            p.setOpacity(0.75)
            p.drawImage(QRect(0, 0, self.width(), self.height()), self._bg)
            p.setOpacity(1.0)
        r = self._rect()
        if r.width() > 1:
            p.setPen(QPen(QColor(0, 0, 0, 160), 4))
            p.drawRect(r.adjusted(-2, -2, 2, 2))
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.drawRect(r)
            label = f"{r.width()} × {r.height()}   +{r.x()}, +{r.y()}"
            p.fillRect(r.x(), max(0, r.y() - 26), 190, 24, QColor(0, 0, 0, 190))
            p.setPen(QColor(235, 235, 235))
            p.drawText(r.x() + 6, max(16, r.y() - 8), label)
        # instructions
        p.fillRect(0, 0, self.width(), 34, QColor(0, 0, 0, 170))
        p.setPen(QColor(235, 235, 235))
        p.drawText(12, 23, "拖动框选字幕区域 · 松开即确认 · Esc 取消")
        p.end()

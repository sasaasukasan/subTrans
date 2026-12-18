"""应用图标：优先用 assets/icon.png（用户可替换），没有就现画。"""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient,
                           QPainter, QPixmap)


def _base_dir() -> str:
    try:
        from core.config import bundle_dir
        return bundle_dir()
    except Exception:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_icon(size: int = 64) -> QIcon:
    """优先读 assets/icon.png → icon.ico → subTrans.ico，都没有就画一个「译」。"""
    for name in ("icon.png", "icon.ico", "subTrans.ico"):
        path = os.path.join(_base_dir(), "assets", name)
        if os.path.exists(path):
            icon = QIcon(path)
            if not icon.isNull():
                return icon

    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    r = QRectF(2, 2, size - 4, size - 4)
    grad = QLinearGradient(r.topLeft(), r.bottomRight())
    grad.setColorAt(0.0, QColor("#2f6df6"))
    grad.setColorAt(1.0, QColor("#1b3fa8"))
    p.setBrush(QBrush(grad))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(r, size * 0.24, size * 0.24)
    p.setPen(QColor("#ffffff"))
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(int(size * 0.56))
    f.setBold(True)
    p.setFont(f)
    p.drawText(r, Qt.AlignCenter, "译")
    p.end()
    return QIcon(pm)

"""一次性实验：对比「show 之前设 DWM 深色」和「show 之后设」在 Win10 上的效果。"""
import ctypes

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QWidget


def set_dark(widget):
    hwnd = int(widget.winId())
    v = ctypes.c_int(1)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(hwnd), 20, ctypes.byref(v), 4)


app = QApplication([])

a = QWidget(); a.setWindowTitle("DarkBar-A-before"); a.resize(360, 120)
a.setStyleSheet("background:#101418;color:#e6e6e6")
QLabel("show 之前设属性", a).move(12, 40)
print("A before show:", set_dark(a))
a.show()

b = QWidget(); b.setWindowTitle("DarkBar-B-after"); b.resize(360, 120)
b.setStyleSheet("background:#101418;color:#e6e6e6")
QLabel("show 之后设属性", b).move(12, 40)
b.show()
print("B after show:", set_dark(b))

QTimer.singleShot(25000, app.quit)
app.exec()

"""Overlay must be hidden whenever the tracked game is not the foreground window."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication
from core import win_utils
from ui.state import AppState
from ui.main_window import MainWindow

win_utils.set_dpi_aware()
app = QApplication([])
state = AppState()
win = MainWindow(state)
win.show()
app.processEvents()

print("pages:", list(win.pages))
assert "game" not in win.pages, "game page should be gone"

# pretend the game window is our own app so placing works
hwnd = int(win.winId())
state.select_window(hwnd, "subTrans")
app.processEvents()

win.on_event({"type": "caption", "text": "六花，你没事吧？", "provisional": False, "ms": 800})
app.processEvents()
print("visible after caption:", win.overlay.isVisible())
assert win.overlay.isVisible()

win.on_event({"type": "state", "value": "paused"})
app.processEvents()
print("visible when paused:", win.overlay.isVisible())
assert not win.overlay.isVisible(), "overlay must hide when the game is not in front"

win.on_event({"type": "state", "value": "running"})
app.processEvents()
print("visible when resumed:", win.overlay.isVisible())
assert win.overlay.isVisible(), "overlay must come back with the last caption"

win.on_event({"type": "state", "value": "idle"})
app.processEvents()
print("visible when stopped:", win.overlay.isVisible())
assert not win.overlay.isVisible()

# a "place" request while not running must not resurrect it
win.on_event({"type": "place"})
app.processEvents()
print("visible after place while idle:", win.overlay.isVisible())
assert not win.overlay.isVisible()

win.close()
print("HIDE-ON-PAUSE OK")

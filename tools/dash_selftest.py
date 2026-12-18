"""Headless check of the reworked dashboard (combo + region picker flow)."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QApplication

from core import config as cfgmod
from core import win_utils
from ui.state import AppState
from ui.main_window import MainWindow

win_utils.set_dpi_aware()
app = QApplication([])
state = AppState()
win = MainWindow(state)
win.resize(1180, 780)
win.show()
app.processEvents()
win.goto("dashboard")
page = win.pages["dashboard"]
print("NAV pages:", list(win.pages))
assert "region" not in win.pages, "region page should be gone"

print("combo items:", page.cb_window.count())
assert page.cb_window.count() > 0
page.refresh_windows()
print("first item:", page.cb_window.itemText(0))
page.cb_window.setCurrentIndex(0)
page._on_combo(0)
app.processEvents()
print("has_window:", state.has_window(), "combo idx:", page.cb_window.currentIndex())
assert state.has_window()

# button order inside the flow row: 框选区域, 开始识别, 停止
row = page.btn_pick_reg.parentWidget().layout()
order = [page.btn_pick_reg, page.btn_start, page.btn_stop]
texts = [b.text() for b in order]
print("button texts:", texts)
assert texts == ["框选区域", "开始识别", "停止"]

# region picker: window hides, selector returns a rect, window comes back
before = dict(state.cfg["region"])
page._pick_region()
app.processEvents()
time.sleep(0.3)
app.processEvents()
print("main hidden during pick:", not win.isVisible())
assert not win.isVisible(), "main window should hide while framing"
assert page._selector is not None
sel = page._selector
sel._start, sel._cur = QPoint(120, 120), QPoint(520, 300)
sel._select()
app.processEvents()
time.sleep(0.2)
app.processEvents()
print("main visible after pick:", win.isVisible())
assert win.isVisible()
print("region now:", state.cfg["region"])
assert state.cfg["region"] != before
assert "区域" in page.k_region.text()
print("region label:", page.k_region.text())

page._reset_region()
app.processEvents()
print("after reset:", state.cfg["region"])
assert abs(state.cfg["region"]["y0"] - 0.755) < 1e-6

page._test_ocr()
app.processEvents()
print("test-ocr status:", page.k_status.text()[:60])
assert "测试识别" in page.k_status.text() or "失败" in page.k_status.text()

win.close()
print("DASHBOARD OK")

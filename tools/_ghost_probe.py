"""真实输入 + 快速连续移动：验证拖动时边框是否跟手。

跑法：.venv\\Scripts\\python.exe tools/_ghost_probe.py
"""
import ctypes
import sys
import threading
import time

sys.path.insert(0, ".")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from core import config as cfgmod
from core import win_utils

win_utils.set_dpi_aware()
u = ctypes.windll.user32

app = QApplication([])
from ui.app import DARK_QSS  # noqa: E402
app.setStyleSheet(DARK_QSS)
from ui.main_window import MainWindow  # noqa: E402
from ui.state import AppState  # noqa: E402

st = AppState(cfgmod.ensure())
w = MainWindow(st)
w.state.pipeline.window = (1, "FLY", (100, 100, 1920, 1080))
w.overlay.set_text("Mayuri：我本以为来到学园后就能放下这段记忆，可越是和你亲近，就越是在你身上看到她的影子。")
w.place_overlay()
w.setWindowTitle("ghost-probe")
w.resize(300, 120)
w.move(20, 20)
w.show()

SW, SH = 2240, 1400
log = []
ghost_samples = []
base = {"x": 0, "y": 0}


def move_to(x, y):
    u.mouse_event(0x0001 | 0x8000, int(x * 65535 / SW), int(y * 65535 / SH), 0, 0)


def sender():
    """后台线程快速连续移动（模拟人手快速拖拽）。"""
    for i in range(1, 61):
        move_to(base["x"] + i * 3, base["y"] + i * 2)
        time.sleep(0.006)


def sample():
    g = w.overlay.ghost
    ghost_samples.append((round(time.monotonic() % 100, 2), g.isVisible(), g.pos().x(), g.pos().y()))


_timer = None
_counts = {"n": 0}
_seen = {}
_orig = None


def start():
    global _orig
    _orig = w.overlay._on_global_mouse

    def counting(msg, px, py):
        _counts["n"] = _counts.get("n", 0) + 1
        _seen[msg] = _seen.get(msg, 0) + 1
        return _orig(msg, px, py)

    _orig_refresh = w.overlay._refresh_rect

    def counting_refresh():
        _counts["tick"] = _counts.get("tick", 0) + 1
        return _orig_refresh()

    w.overlay._refresh_rect = counting_refresh
    w.overlay._on_global_mouse = counting
    if w.overlay._hook is not None:
        w.overlay._hook._on_event = counting
    w.overlay.set_unlocked(True)
    r = w.overlay._phys_rect()
    base["x"], base["y"] = r[0] + 80, r[1] + 60
    move_to(base["x"], base["y"])
    time.sleep(0.05)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    log.append(f"press at {base['x']},{base['y']} rect={r}")
    threading.Thread(target=sender, daemon=True).start()
    global _timer
    _timer = QTimer()
    _timer.timeout.connect(sample)
    _timer.start(30)
    log.append(f"hook ok={w.overlay._hook.ok if w.overlay._hook else None}")


def finish():
    u.mouse_event(0x0004, 0, 0, 0, 0)
    log.append(f"after release overlay={w.overlay._phys_rect()} ghost_visible={w.overlay.ghost.isVisible()}")
    print("\n".join(log))
    log.append(f"msg types={_seen}")
    log.append(f"hook events={_counts['n']} tick={_counts.get('tick', 0)} rect_cache={w.overlay._rect_phys}")
    print("\n".join(log))
    print("ghost 采样(前8条):", ghost_samples[:8])
    print("ghost 采样(后4条):", ghost_samples[-4:])
    app.quit()


QTimer.singleShot(900, start)
QTimer.singleShot(1600, finish)
app.exec()

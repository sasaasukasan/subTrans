"""P3 integration test: change translation settings while the pipeline runs.

Starts the real pipeline against a fake game window, waits for a caption, then
hits "保存并应用" on the translate page and checks that the MT backend was
rebuilt without stopping OCR, and that the new glossary is in effect.

    python tools/translate_apply_test.py
"""
from __future__ import annotations

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(HERE)

from PySide6.QtWidgets import QApplication  # noqa: E402

from core import config as cfgmod, win_utils, window as winmod  # noqa: E402
from tools.gui_selftest import FakeGame  # noqa: E402
from ui import app as uiapp  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.state import AppState  # noqa: E402


def pump(app, seconds):
    t = time.time() + seconds
    while time.time() < t:
        app.processEvents()
        time.sleep(0.02)


def main():
    app = uiapp.apply_theme(QApplication(sys.argv[:1]))
    state = AppState(cfgmod.ensure())
    win = MainWindow(state)
    state.pages = win.pages
    win_utils.set_dpi_aware()
    fake = FakeGame()
    from PySide6.QtCore import Qt
    fake.setWindowFlag(Qt.WindowStaysOnTopHint, True)   # stay above this window
    fake.move(20, 300)
    fake.show()
    win.show()
    pump(app, 0.8)

    events = []
    state.event.connect(lambda ev: events.append(ev))

    # point at the fake window and its subtitle band (client rect is physical
    # pixels; Qt widget geometry is logical, so never mix the two)
    hwnd = int(fake.winId())
    cx, cy, cw, ch = win_utils.client_rect(hwnd)
    state.select_window(hwnd, "FAKEGAME")
    state.set_region_pixels(cx + 40, cy + int(ch * 0.70), cw - 80, int(ch * 0.28))
    pump(app, 0.3)

    # the pipeline pauses when the game is not foreground: get out of its way
    win.hide()
    winmod.to_front(hwnd)
    assert state.start(), "pipeline failed to start"
    print("started; waiting for the first caption…")

    t0 = time.time()
    first = None
    while time.time() - t0 < 40:
        pump(app, 0.2)
        caps = [e for e in events if e.get("type") == "caption" and not e.get("provisional")]
        if caps:
            first = caps[-1]
            break
    assert first, "no final caption within 40s"
    print("caption 1:", first.get("text"))

    # ---- change settings while running
    page = win.pages["translate"]   # stays hidden: the fake game owns the screen
    before_backend = state.cfg["translate"].get("backend")
    page.cb_backend.setCurrentIndex(page.cb_backend.findData("auto"))
    page.sp_ctx.setValue(5)
    page.chk_partial.setChecked(False)
    page.tb.setRowCount(0)
    page._add_row("Rikka", "六花")
    n_events = len(events)
    page._apply()
    pump(app, 1.5)

    new_events = events[n_events:]
    reloaded = [e for e in new_events if e.get("type") == "log"
                and "已应用新设置" in str(e.get("msg", ""))]
    print("backend before/after:", before_backend, "->", state.cfg["translate"].get("backend"))
    print("reload log:", reloaded[0]["msg"] if reloaded else "(none)")
    assert state.is_running(), "pipeline must keep running"
    assert reloaded, "expected a '[mt] backend=…（已应用新设置）' log line"
    assert state.cfg["glossary"].get("Rikka") == "六花"

    disk = json.load(open(os.path.join(HERE, "config", "config.json"), encoding="utf-8"))
    assert disk["glossary"]["Rikka"] == "六花"
    assert disk["translate"]["api"]["context_lines"] == 5
    assert disk["translate"]["backend"] == "auto"
    print("disk config updated: OK")

    # ---- OCR must still work after the reload
    fake.update()
    t1 = time.time()
    got_after = False
    last_ocr = [None]
    while time.time() - t1 < 30:
        pump(app, 0.2)
        ocr_logs = [e for e in events if e.get("type") == "log" and "[ocr]" in str(e.get("msg", ""))]
        if ocr_logs and ocr_logs[-1] is not last_ocr[0]:
            last_ocr[0] = ocr_logs[-1]
            got_after = True
            break
    assert got_after, "OCR stopped after reloading translation"
    print("OCR still running after reload: OK")

    state.stop()
    pump(app, 0.5)
    win.close()
    print("DONE")


if __name__ == "__main__":
    main()

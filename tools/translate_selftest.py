"""P3 self-test: render the translate page, run a real API probe, save settings.

Usage:  python tools/translate_selftest.py [--no-net]
Produces out/translate_page.png and out/translate_probe.png, prints assertions.
"""
from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402

from core import config as cfgmod  # noqa: E402
from ui.app import apply_theme  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.state import AppState  # noqa: E402

NO_NET = "--no-net" in sys.argv


def pump(app, seconds):
    t = time.time() + seconds
    while time.time() < t:
        app.processEvents()
        time.sleep(0.02)


def main():
    cfg = cfgmod.ensure()
    app = apply_theme(QApplication(sys.argv[:1]))
    state = AppState(cfg)
    win = MainWindow(state)
    win.resize(1180, 800)
    win.show()
    win.goto("translate")
    pump(app, 0.8)

    page = win.pages["translate"]
    print("page:", type(page).__name__)
    print("glossary rows:", page.tb.rowCount())
    print("backend:", page.cb_backend.currentData())
    print("model:", page.cb_model.currentText())
    print("key source:", page.lbl_key_src.text())
    print("partial enabled:", page.chk_partial.isChecked(),
          "min_chars:", page.sp_partial_chars.value(),
          "enabled(widget):", page.sp_partial_chars.isEnabled())
    win.grab().save(os.path.join(ROOT, "out", "translate_page.png"))

    # --- backend switch toggles the right widgets on/off
    page.cb_backend.setCurrentIndex(page.cb_backend.findData("torch"))
    pump(app, 0.1)
    assert page.ed_model.isEnabled() and not page.ed_base.isEnabled(), "torch should need model_dir only"
    page.cb_backend.setCurrentIndex(page.cb_backend.findData("api"))
    pump(app, 0.1)
    assert page.ed_base.isEnabled() and not page.ed_model.isEnabled(), "api should hide model_dir"
    page.cb_backend.setCurrentIndex(page.cb_backend.findData("auto"))
    pump(app, 0.1)
    assert page.ed_base.isEnabled() and page.ed_model.isEnabled(), "auto needs both"
    print("backend switching: OK")

    # --- partial toggle disables the threshold spin
    page.chk_partial.setChecked(False)
    pump(app, 0.1)
    assert not page.sp_partial_chars.isEnabled()
    page.chk_partial.setChecked(True)
    pump(app, 0.1)
    assert page.sp_partial_chars.isEnabled()
    print("partial toggle: OK")

    # --- glossary editing
    n0 = page.tb.rowCount()
    page._add_row("Miyako", "京子")
    page.tb.selectRow(page.tb.rowCount() - 1)
    pump(app, 0.1)
    tr, gl = page.collect()
    assert gl.get("Miyako") == "京子", gl
    page._del_rows()
    pump(app, 0.1)
    assert page.tb.rowCount() == n0, "delete row should restore count"
    print("glossary add/delete: OK")

    # --- real probe
    if not NO_NET:
        page._test()
        t0 = time.time()
        while page._probe is not None and page._probe.isRunning() and time.time() - t0 < 40:
            app.processEvents()
            time.sleep(0.05)
        app.processEvents()
        text = page.lbl_test.text()
        print("probe:", text.replace("\n", " | "))
        win.grab().save(os.path.join(ROOT, "out", "translate_probe.png"))

    # --- save path: write through AppState and read back from disk
    page.ed_key.setText("sk-selftest-fake")
    page.cb_backend.setCurrentIndex(page.cb_backend.findData("api"))
    page.sp_ctx.setValue(3)
    page._add_row("Rikka", "里香")
    page._apply()
    pump(app, 0.2)
    disk = json.load(open(os.path.join(ROOT, "config", "config.json"), encoding="utf-8"))
    print("saved backend:", disk["translate"]["backend"],
          "ctx:", disk["translate"]["api"]["context_lines"],
          "key:", disk["translate"]["api"]["api_key"][:12] + "…",
          "glossary Rikka:", disk["glossary"].get("Rikka"))
    assert disk["translate"]["backend"] == "api"
    assert disk["translate"]["api"]["context_lines"] == 3
    assert disk["glossary"].get("Rikka") == "里香"
    print("save: OK")

    page._reset()
    pump(app, 0.2)
    print("after reset backend:", page.cb_backend.currentData(),
          "ctx:", page.sp_ctx.value(),
          "key:", page.ed_key.text() or "(empty)")

    win.close()
    print("DONE")


if __name__ == "__main__":
    main()

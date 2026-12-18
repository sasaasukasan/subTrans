# -*- coding: utf-8 -*-
"""Regression test: stop -> start (three rounds) and auto-stop on game exit.

The fake game runs in its own process (tools/fake_game.py) so that terminating
it looks exactly like the player closing the game: window gone + pid dead.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from core import config as cfgmod, win_utils
from ui import app as uiapp
from ui.main_window import MainWindow
from ui.state import AppState

OUT = os.path.join(HERE, "out", "restart_events.log")
LOG = open(OUT, "w", encoding="utf-8")


def note(*a):
    print(*a, file=LOG, flush=True)


def main():
    win_utils.set_dpi_aware()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(uiapp.DARK_QSS)
    app.setFont(QFont("Microsoft YaHei UI", 9))

    cfg = cfgmod.ensure()
    cfg["dedup"]["hold_ms"] = 400
    cfg["dedup"]["hold_no_end_ms"] = 600
    state = AppState(cfg)
    win = MainWindow(state)
    win.show()

    game = subprocess.Popen([sys.executable, os.path.join(HERE, "tools", "fake_game.py")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    time.sleep(3.5)
    hwnd = 0
    for _ in range(20):
        wins = [w for w in win_utils.find_windows("FAKEGAME")]
        if wins:
            hwnd = int(wins[0][0])
            break
        time.sleep(0.3)
    note("fake game hwnd:", hwnd, "pid:", game.pid)
    if not hwnd:
        note("ABORT: fake game window not found")
        game.kill()
        app.quit()
        return

    events = []

    def on_event(ev):
        ev = dict(ev)
        ev["_t"] = time.time()
        events.append(ev)

    state.event.connect(on_event)
    rounds = []

    def caps(t0):
        return [e for e in events if e.get("type") == "caption" and e["_t"] >= t0]

    def do_start(n):
        events.clear()
        win_utils.bring_to_front(hwnd)
        t0 = time.time()
        ok = state.start()
        note(f"[{n}] start -> {ok} running={state.is_running()} err={state.last_error!r}")
        rounds.append({"n": n, "start": ok})
        return t0

    def check(n, t0, nxt):
        c = caps(t0)
        rounds[-1]["captions"] = len(c)
        rounds[-1]["last"] = (c[-1]["text"][:34] if c else "")
        note(f"[{n}] captions={len(c)} last={rounds[-1]['last']!r} "
             f"frames={state.pipeline._frames}")
        nxt()

    def stop_then(cb):
        state.stop()
        note(f"    stop() returned, running={state.is_running()}")
        QTimer.singleShot(2200, cb)

    def r1():
        note("select_window:", state.select_window(hwnd, "FAKEGAME"))
        t0 = do_start(1)
        QTimer.singleShot(6000, lambda: check(1, t0, lambda: stop_then(r2)))

    def r2():
        note(f"    after stop: running={state.is_running()} thread={state.pipeline.thread} "
             f"source={state.pipeline.source} mt={state.pipeline.mt}")
        t0 = do_start(2)
        QTimer.singleShot(6000, lambda: check(2, t0, lambda: stop_then(r3)))

    def r3():
        t0 = do_start(3)
        QTimer.singleShot(6000, lambda: check(3, t0, lambda: kill_game()))

    def kill_game():
        note("--- killing the fake game process (simulates closing the game) ---")
        game.terminate()
        try:
            game.wait(timeout=3)
        except Exception:
            game.kill()
        QTimer.singleShot(4000, after_kill)

    def after_kill():
        st = [e for e in events if e.get("type") == "state"]
        note("state events tail:", [(e.get("value"), e.get("msg")) for e in st][-4:])
        note("running:", state.is_running(),
             "thread_alive:", bool(state.pipeline.thread and state.pipeline.thread.is_alive()),
             "exit_reason:", state.pipeline.exit_reason,
             "overlay_visible:", win.overlay.isVisible())
        ok = (state.pipeline.exit_reason == "游戏已退出"
              and not state.is_running()
              and not (state.pipeline.thread and state.pipeline.thread.is_alive()))
        note("SUMMARY", {"rounds": rounds, "auto_stop_ok": ok,
                         "reason": state.pipeline.exit_reason})
        note("RESULT", "PASS" if ok and all(r.get("captions") for r in rounds) else "FAIL")
        LOG.flush()
        app.quit()

    QTimer.singleShot(1200, r1)
    QTimer.singleShot(75_000, app.quit)
    app.exec()
    try:
        if game.poll() is None:
            game.kill()
    except Exception:
        pass
    LOG.close()
    print(open(OUT, encoding="utf-8").read())


if __name__ == "__main__":
    main()

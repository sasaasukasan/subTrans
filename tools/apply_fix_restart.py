# -*- coding: utf-8 -*-
"""One-off patch: restartable stop/start, auto-stop on game exit, drop the
"try on screen" button.  Kept in tools/ so the change is auditable."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def patch(rel, pairs):
    p = ROOT / rel
    s = p.read_text(encoding="utf-8")
    for old, new in pairs:
        if old not in s:
            raise SystemExit(f"anchor not found in {rel}:\n{old[:90]}")
        s = s.replace(old, new, 1)
    p.write_text(s, encoding="utf-8")
    print("patched", rel)


# ---------------------------------------------------------------- win_utils
p = ROOT / "core/win_utils.py"
s = p.read_text(encoding="utf-8")
if "def pid_alive(" not in s:
    s += '''

def pid_alive(pid) -> bool:
    """True while the process still exists (also handles exited-but-not-reaped)."""
    if not pid:
        return False
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
    if not h:
        return False
    try:
        return k32.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT
    finally:
        k32.CloseHandle(h)
'''
    p.write_text(s, encoding="utf-8")
    print("patched core/win_utils.py")

# ---------------------------------------------------------------- translate
patch("core/translate.py", [(
    "    def translate(self, text",
    '''    def reset_context(self):
        """Forget the dialogue context and the cache (called when a run stops)."""
        try:
            self._recent.clear()
        except Exception:
            pass
        try:
            self.cache.d.clear()
        except Exception:
            pass

    def translate(self, text''',
)])

# ---------------------------------------------------------------- pipeline
patch("core/pipeline.py", [
    (
        '        self.last_error = ""\n        # per-line state',
        '        self.last_error = ""\n        self.exit_reason = ""\n        self.pid = 0\n        # per-line state',
    ),
    (
        '        self.window = (hwnd, title or win_utils._title(hwnd), rect)\n        self.recompute_box()',
        '        self.window = (hwnd, title or win_utils._title(hwnd), rect)\n'
        '        try:\n            self.pid = win_utils.window_pid(hwnd)\n'
        '        except Exception:\n            self.pid = 0\n'
        '        self.recompute_box()',
    ),
    (
        '''    def start(self, once=False):
        if self.running:
            return False
        if self.window is None and not self.locate(quiet=False):
            self.emit("state", value="waiting",
                      msg="等待 %s…" % (self.cfg["window"].get("title_contains") or "游戏窗口"))
            return False
        self.stopping.clear()
        self.running = True
        self.thread = threading.Thread(target=self._run, args=(once,), daemon=True)
        self.thread.start()
        return True

    def stop(self, timeout=3.0):
        if not self.running:
            return
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout)
''',
        '''    def start(self, once=False):
        """Start the loop; False when it cannot run (see self.last_error)."""
        t = self.thread
        if t is not None and t.is_alive():
            if self.running:
                return False
            self.stopping.set()          # leftover run: ask it to leave, then wait
            t.join(0.8)
            if t.is_alive():
                self.last_error = "上一次识别还在收尾，请等一秒再点开始"
                self.log("error", f"[run] {self.last_error}")
                return False
        self.thread = None
        if self.window and not win_utils.is_window(self.window[0]):
            self.window = None
        if self.window is None and not self.locate(quiet=False):
            self.last_error = "没找到游戏窗口：先在首页选一个，并让游戏保持在前台"
            self.emit("state", value="waiting",
                      msg="等待 %s…" % (self.cfg["window"].get("title_contains") or "游戏窗口"))
            return False
        self.last_error = ""
        self.exit_reason = ""
        self.stopping.clear()
        self._reset_session()            # a second run must start from zero
        self.running = True
        self.thread = threading.Thread(target=self._run, args=(once,), daemon=True,
                                       name="pipeline")
        self.thread.start()
        return True

    def stop(self, timeout=1.5):
        """Ask the loop to exit and leave the object restartable.

        Never call this on the Qt main thread: one WinOCR call can hold the loop
        for a few hundred ms, so `ui.state.stop()` runs it on a worker thread.
        """
        self.stopping.set()
        t = self.thread
        joined = True
        if t is not None and t.is_alive():
            t.join(timeout)
            joined = not t.is_alive()
        if joined:
            self._release()
            self.thread = None
            self.running = False
        else:
            self.log("error", "[run] 停止超时：识别线程仍在收尾")
        return joined

    def _release(self):
        """Drop capture/OCR/translation objects; safe to call repeatedly."""
        src, self.source = self.source, None
        if src is not None:
            try:
                src.close()
            except Exception:
                pass
        mt, self.mt = self.mt, None
        if mt is not None:
            try:
                mt.stop()
            except Exception:
                pass
        self.ocr = None
        self.translator = None
        self._reset_session()

    def _reset_session(self):
        """Wipe every per-session buffer so a restart behaves like a first run."""
        self.prev_sig = None
        self.last_text = ""
        self.speaker = None
        self.committed = ""
        self.last_ocr_t = 0.0
        self.last_partial_en = ""
        self.last_partial_zh = ""
        self.partial_text = ""
        self.partial_seq = 0
        self.partial_count = 0
        self.partial_t = 0.0
        self.shown_seq = 0
        self.promote = None
        self.mt_seq = 0
        self.pending_settle = 0.0
        self.last_relocate = 0.0
        self._frames = 0
        self._ocr_ms = 0.0
        self._mt_ms = 0.0
        self._partials = 0
        self._paused = False
        if self.settler:
            self.settler.reset()
        if self.translator is not None:
            try:
                self.translator.reset_context()
            except Exception:
                pass

    def _auto_stop(self, reason):
        """Stop the loop because the game went away (called from the loop)."""
        if self.exit_reason:
            return
        self.exit_reason = reason
        self.log("watch", f"[watch] {reason}，自动停止识别")
        self.stopping.set()
''',
    ),
    (
        '''        finally:
            self.running = False
            if self.source:
                try:
                    self.source.close()
                except Exception:
                    pass
            if self.mt:
                self.mt.stop()
''',
        '''        finally:
            self.running = False
            self._release()
''',
    ),
    (
        '''        if self.mt:
            r = self._wait_final(20)
            if r:
                self._caption(r[1], r[2], r[3], r[4])
        self.emit("state", value="idle")''',
        '''        if self.mt:
            r = self._wait_final(20)
            if r:
                self._caption(r[1], r[2], r[3], r[4])
        self.emit("state", value="idle", msg=self.exit_reason)''',
    ),
    (
        '''    def _tick(self, once, sig_threshold, force_busy, force_idle):
        # 1. follow the game window (start late / move / resize / restart)
        self._watch()''',
        '''    def _tick(self, once, sig_threshold, force_busy, force_idle):
        if self.source is None or self.stopping.is_set():
            return
        # 1. follow the game window (start late / move / resize / restart)
        self._watch()''',
    ),
    (
        '''        hwnd = self.window[0] if self.window else 0
        if not hwnd or not win_utils.is_window(hwnd) or win_utils.is_minimized(hwnd):''',
        '''        hwnd = self.window[0] if self.window else 0
        gone = bool(hwnd) and not win_utils.is_window(hwnd)
        if gone and self.pid and not win_utils.pid_alive(self.pid):
            self._auto_stop("游戏已退出")
            return
        if not hwnd or gone or win_utils.is_minimized(hwnd):''',
    ),
])

# ---------------------------------------------------------------- ui/state
patch("ui/state.py", [
    ("import os\n", "import os\nimport threading\n"),
    (
        '''    def start(self):
        if self.pipeline.start():
            self.status.emit("识别中…")
            return True
        return False

    def stop(self):
        self.pipeline.stop()
        if self.overlay:
            self.overlay.hide()
        self.status.emit("已停止")
''',
        '''    def start(self):
        """Start the loop; False when it could not start (reason in last_error)."""
        self.last_error = ""
        self.last_caption = ""
        if self.pipeline.start():
            self.status.emit("识别中…")
            return True
        self.last_error = self.pipeline.last_error or "无法开始识别"
        return False

    def stop(self):
        """Stop without freezing the UI: the join happens on a worker thread."""
        if self.overlay:
            self.overlay.hide()
        self.last_caption = ""
        t = self.pipeline.thread
        if not self.pipeline.running and not (t is not None and t.is_alive()):
            self.status.emit("已停止")
            return
        self.status.emit("正在停止…")

        def work():
            ok = self.pipeline.stop()
            self.status.emit("已停止" if ok else "已停止（识别线程仍在收尾）")

        threading.Thread(target=work, daemon=True, name="stop").start()
''',
    ),
    (
        "    def show_overlay_sample(self, text, seconds=5.0):\n"
        '        """Put sample text on the real subtitle window for a few seconds."""\n'
        "        has = self.pipeline.window is not None\n"
        '        self.event.emit({"type": "sample", "text": str(text), "seconds": float(seconds)})\n'
        "        return has\n\n",
        "",
    ),
])

# ---------------------------------------------------------------- dashboard
patch("ui/pages/dashboard.py", [
    (
        '''            self.k_status.setText({"running": "运行中", "paused": "已暂停（游戏不在前台）",
                                   "idle": "已停止", "error": "出错", "waiting": "等待窗口"
                                   }.get(v, v))''',
        '''            label = {"running": "运行中", "paused": "已暂停（游戏不在前台）",
                     "idle": "已停止", "error": "出错", "waiting": "等待窗口"}.get(v, v)
            msg = ev.get("msg") or ""
            if msg and v != "running":
                label = f"{label}（{msg}）"
            self.k_status.setText(label)''',
    ),
    (
        '''            self.k_status.setText("没找到游戏窗口：先在上面选一个，并让游戏保持在前台")''',
        '''            self.k_status.setText(getattr(self.state, "last_error", "")
                                  or "没找到游戏窗口：先在上面选一个，并让游戏保持在前台")''',
    ),
])

# ---------------------------------------------------------------- style page
patch("ui/pages/style_page.py", [
    ('        self.btn_try = QPushButton("在屏幕上试一下")\n', ""),
    ("        head.addWidget(self.btn_try)\n", ""),
    ("        self.btn_try.clicked.connect(self._try_on_screen)\n", ""),
    ('        self.hint = QLabel("改动立即生效并自动保存；字幕窗没在跑时用「在屏幕上试一下」看真实效果。")',
     '        self.hint = QLabel("改动立即生效并自动保存；右边的预览就是游戏里的样子。")'),
    ('            "改动立即生效并自动保存；字幕窗没在跑时用「在屏幕上试一下」看真实效果。"))',
     '            "改动立即生效并自动保存；右边的预览就是游戏里的样子。"))'),
])

p = ROOT / "ui/pages/style_page.py"
s = p.read_text(encoding="utf-8")
start = s.find("    # ---------------------------------------------------------------- screen test")
end = s.find("    def ", start + 10)
if start != -1 and end != -1:
    s = s[:start] + s[end:]
    p.write_text(s, encoding="utf-8")
    print("removed _try_on_screen")
else:
    print("NOTE: _try_on_screen block not found")

# ---------------------------------------------------------------- main window
patch("ui/main_window.py", [
    ('''        elif t == "sample":
            self._show_sample(ev.get("text", ""), float(ev.get("seconds", 5.0)))
''', ""),
])

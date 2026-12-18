"""Shared application state: config, pipeline, overlay, and the Qt signal bridge.

Pages talk to `AppState`; `AppState` talks to `Pipeline`. Nothing else creates
threads, so there is exactly one place where the pipeline meets Qt.
"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QObject, Signal

from core import config as cfgmod
from core.pipeline import Pipeline


class AppState(QObject):
    # raw pipeline events (dicts); pages filter what they care about
    event = Signal(object)
    # high level status line for the status bar
    status = Signal(str)

    def set_overlay_unlocked(self, unlocked: bool) -> None:
        cb = getattr(self, "overlay_unlock_cb", None)
        if cb is not None:
            cb(bool(unlocked))

    def __init__(self, cfg=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg or cfgmod.ensure()
        self.pipeline = Pipeline(self.cfg, emit=self.event.emit)
        self.overlay = None
        self.overlay_unlock_cb = None       # 由主窗挂上 overlay.set_unlocked
        self.window_info = None      # dict from the pipeline "window" event
        self.last_caption = ""
        self.last_error = ""
        self.last_caption_provisional = False

    # ------------------------------------------------------------ windows
    def select_window(self, hwnd, title=""):
        ok = self.pipeline.set_window(hwnd, title)
        if ok:
            self.window_info = {"hwnd": int(hwnd), "title": title,
                                "client": list(self.pipeline.window[2]),
                                "box": self.pipeline.box}
            self.cfg["window"]["hwnd"] = int(hwnd)
            cfgmod.save(self.cfg)
            self.status.emit(f"已选择窗口：{title}（{self.pipeline.window[2][2]}×{self.pipeline.window[2][3]}）")
            self.event.emit({"type": "window", "hwnd": int(hwnd), "title": title,
                             "client": list(self.pipeline.window[2]), "box": self.pipeline.box})
        return ok

    def has_window(self):
        return self.pipeline.window is not None

    # ------------------------------------------------------------ region
    def set_region_pixels(self, x, y, w, h):
        """Store a screen-space rectangle as normalised client-area fractions."""
        if not self.pipeline.window:
            return False
        cx, cy, cw, ch = self.pipeline.window[2]
        if cw <= 0 or ch <= 0:
            return False
        x0 = max(0.0, min(1.0, (x - cx) / float(cw)))
        y0 = max(0.0, min(1.0, (y - cy) / float(ch)))
        x1 = max(0.0, min(1.0, (x + w - cx) / float(cw)))
        y1 = max(0.0, min(1.0, (y + h - cy) / float(ch)))
        if x1 - x0 < 0.01 or y1 - y0 < 0.01:
            return False
        self.cfg["region"] = {"x0": round(x0, 4), "y0": round(y0, 4),
                              "x1": round(x1, 4), "y1": round(y1, 4)}
        cfgmod.save(self.cfg)
        self.pipeline.recompute_box()
        if self.window_info is not None:
            self.window_info["box"] = self.pipeline.box
        self.status.emit(f"识别区域已更新：x {x0:.3f}–{x1:.3f}  y {y0:.3f}–{y1:.3f}")
        return True

    def region_pixels(self):
        return self.pipeline.region_pixels()

    # ------------------------------------------------------------ overlay style
    def set_overlay_style(self, style, save=True):
        """Live-apply a subtitle style; pages edit it, the window redraws."""
        if not isinstance(style, dict):
            return
        cur = self.cfg.setdefault("overlay", {})
        cur.update(style)
        if save:
            cfgmod.save(self.cfg)
        self.event.emit({"type": "style", "style": dict(cur)})

    def set_ui_options(self, ui, save=True):
        """Tray / close-to-tray options; MainWindow rebuilds the tray from this."""
        cur = self.cfg.setdefault("ui", {})
        cur.update(ui or {})
        if save:
            cfgmod.save(self.cfg)
        self.event.emit({"type": "ui_opts", "ui": dict(cur)})
        return dict(cur)

    def apply_src_language(self, value):
        """Persist the OCR/source language (auto|en|ja)."""
        self.cfg.setdefault("ocr", {})["language"] = str(value or "auto")
        cfgmod.save(self.cfg)
        self.event.emit({"type": "log", "level": "info",
                          "msg": f"[ocr] 源语言设置 -> {self.cfg['ocr']['language']}"})
        pip = getattr(self, "pipeline", None)
        if pip is not None and hasattr(pip, "apply_src_language"):
            pip.apply_src_language(self.cfg["ocr"]["language"])

    def apply_translate_settings(self, translate, glossary):
        """Persist backend/API/glossary changes and hot-reload translation.

        OCR is untouched; only the translation worker is rebuilt, so an active
        session keeps running with the new backend and glossary.
        """
        if isinstance(translate, dict):
            self.cfg["translate"] = dict(translate)
        if isinstance(glossary, dict):
            self.cfg["glossary"] = dict(glossary)
        cfgmod.save(self.cfg)
        self.pipeline.apply_glossary(self.cfg.get("glossary") or {})
        if self.pipeline.running:
            self.pipeline.reload_translator()
        self.event.emit({"type": "translate", "backend": self.cfg["translate"].get("backend")})
        return True

    # ------------------------------------------------------------ run control
    def start(self):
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

    def is_running(self):
        return self.pipeline.running

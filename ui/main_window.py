"""主窗口：左侧导航 + 页面栈 + 字幕窗调度。"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QStackedWidget, QVBoxLayout,
                               QWidget)

from ui import icons as iconmod
from ui.overlay_window import OverlayWindow
from ui.pages.dashboard import Dashboard
from ui.pages.log_page import LogPage
from ui.pages.style_page import StylePage
from ui.pages.translate_page import TranslatePage
from ui.state import AppState

# no icon glyphs: they render as tofu boxes in the default Windows fonts
NAV = [("dashboard", "首页", ""),
       ("style", "显示样式", ""), ("translate", "翻译设置", ""),
       ("log", "日志", "")]

# id -> (config key, callback name); ids must stay stable while registered

class Placeholder(QWidget):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        label = QLabel(text)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet("color:#6b7480;font-size:13px;")
        lay.addWidget(label)


# 界面整体缩放：基准 1180×780，按 0.75 显示（想改大小只动这一个数）
UI_SCALE = 0.75
BASE_W, BASE_H = 1180, 780
BASE_NAV_W = 150


class MainWindow(QWidget):
    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("subTrans")
        self.resize(int(BASE_W * UI_SCALE), int(BASE_H * UI_SCALE))
        self.setWindowIcon(iconmod.make_icon())

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- sidebar
        side = QWidget()
        side.setFixedWidth(int(BASE_NAV_W * UI_SCALE))
        side.setStyleSheet("background:#12161c;")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 16, 10, 10)
        sl.setSpacing(6)
        brand = QLabel("subTrans")
        brand.setFont(QFont("Microsoft YaHei UI", 13, QFont.Bold))
        brand.setStyleSheet("color:#e8eef7;padding:2px 6px 10px 6px;")
        sl.addWidget(brand)
        self.nav = QListWidget()
        self.nav.setStyleSheet(
            "QListWidget{background:transparent;border:none;outline:none;}"
            "QListWidget::item{color:#a9b3c1;padding:9px 10px;border-radius:7px;}"
            "QListWidget::item:selected{background:#1d2530;color:#ffffff;}"
            "QListWidget::item:hover{background:#171d26;}")
        for key, name, icon in NAV:
            it = QListWidgetItem(f"  {name}")
            it.setData(Qt.UserRole, key)
            self.nav.addItem(it)
        sl.addWidget(self.nav, 1)
        ver_text = "v1.0 · P0–P5"
        try:                      # 打包版把构建时间写进左下角，肉眼就能确认跑的是哪个版本
            import os as _os
            import sys as _sys
            import time as _time
            if getattr(_sys, "frozen", False):
                _stamp = _time.strftime("%m-%d %H:%M", _time.localtime(_os.path.getmtime(_sys.executable)))
                ver_text = f"v1.0 · build {_stamp}"
        except Exception:
            pass
        ver = QLabel(ver_text)
        ver.setStyleSheet("color:#5c6675;padding-left:6px;")
        sl.addWidget(ver)
        root.addWidget(side)

        # ---- pages
        self.stack = QStackedWidget()
        self.pages = {}
        self.pages["dashboard"] = Dashboard(state, goto=self.goto)
        self.pages["style"] = StylePage(state)
        self.pages["translate"] = TranslatePage(state)
        self.pages["log"] = LogPage()
        for key, _name, _icon in NAV:
            self.stack.addWidget(self.pages[key])
        root.addWidget(self.stack, 1)

        # ---- subtitle overlay
        self.overlay = OverlayWindow(state.cfg.get("overlay", {}))
        self.state.overlay_unlock_cb = self.overlay.set_unlocked
        self.overlay.drag_finished.connect(self._on_overlay_drag)
        self.overlay.geometry_changed.connect(self._after_overlay_flags)
        state.overlay = self.overlay

        # ---- wiring
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        state.event.connect(self.on_event)
        state.status.connect(self.pages["log"].info)



    def show_main(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_run(self):
        if self.state.is_running():
            self.state.stop()
        else:
            self.state.start()

    def toggle_overlay(self):
        if self.overlay.isVisible():
            self.overlay.hide()
        elif self.state.last_caption:
            self.overlay.set_text(self.state.last_caption, provisional=False)
            self.place_overlay()
        else:
            self.state.status.emit("字幕窗还没有内容：先点「开始识别」")

    def _clear_window_selection(self):
        """退出时忘掉选过的进程：下次启动首页显示「选择一个进程」，不会自动选回上次那个。"""
        try:
            win_cfg = self.state.cfg.setdefault("window", {})
            win_cfg["hwnd"] = 0
            win_cfg["title_contains"] = ""
            win_cfg["process"] = ""
            from core import config as cfgmod
            cfgmod.save(self.state.cfg)
        except Exception:
            pass

    def quit_app(self):
        try:
            self.state.stop()
        except Exception:
            pass
        self.overlay.clear()
        self._clear_window_selection()
        QApplication.quit()

    def closeEvent(self, ev):  # noqa: N802 (Qt API)
        """点 × 直接退出（不再有托盘/最小化那一套）。"""
        ev.accept()
        self.quit_app()

    # ------------------------------------------------------------- helpers
    def goto(self, key):
        for i, (k, _n, _c) in enumerate(NAV):
            if k == key:
                self.nav.setCurrentRow(i)
                return

    def apply_style(self, style=None):
        """Re-apply the subtitle style and, if visible, re-place the window."""
        st = style if style is not None else self.state.cfg.get("overlay", {})
        self.overlay.set_style(dict(st))
        if self.overlay.isVisible():
            self.place_overlay()

    def _on_overlay_drag(self, dx, dy):
        """拖动结束：把位移折进 overlay.x_offset / y_offset 并存盘。"""
        st = self.state.cfg.setdefault("overlay", {})
        st["x_offset"] = int(st.get("x_offset", 0)) + int(dx)
        st["y_offset"] = int(st.get("y_offset", -12)) + int(dy)
        from core import config as cfgmod
        cfgmod.save(self.state.cfg)
        self.place_overlay()
        self.on_event({"type": "log", "level": "info",
                       "msg": f"字幕位置已保存：水平 {st['x_offset']} / 垂直 {st['y_offset']} 物理像素"})

    def _after_overlay_flags(self):
        if self.overlay and self.overlay.isVisible():
            self.place_overlay()

    def place_overlay(self):
        p = self.state.pipeline
        if not p.window or not self.overlay:
            return False
        if self.overlay.is_dragging():
            return True          # 正在拖：别把窗口拽回去
        x, y, w, h = p.window[2]
        st = self.state.cfg.get("overlay", {})
        ov_w = min(int(st.get("width", 1380)), max(320, w - 40))
        self.overlay.set_style(dict(st, width=ov_w))
        ow, oh = self.overlay.size_px()
        box_top = y + int(h * self.state.cfg["region"]["y0"])
        px = x + (w - ow) // 2 + int(st.get("x_offset", 0))
        py = max(0, box_top - oh + int(st.get("y_offset", -12)))
        self.overlay.place(px, py)
        return True

    # backwards compatible name used by older call sites
    _place_overlay = place_overlay

    # ------------------------------------------------------------- events
    def on_event(self, ev):
        t = ev.get("type")
        dashboard = self.pages["dashboard"]
        if t == "log":
            self.pages["log"].append(ev.get("level", "info"), ev.get("msg", ""))
            return
        if t == "caption_delta":
            # 流式增量：先用灰字铺上，定稿的 caption 会覆盖
            if not self.overlay.isVisible():
                self.place_overlay()
            self.overlay.set_text(ev.get("text", ""), provisional=True)
            self.place_overlay()
            return
        if t == "caption":
            if not self.overlay.isVisible():
                self.place_overlay()
            self.overlay.set_text(ev.get("text", ""), ev.get("provisional", False))
            if not ev.get("provisional"):
                self.state.last_caption = ev.get("text", "")
            self.place_overlay()
        elif t == "style":
            self.apply_style(ev.get("style"))
        elif t == "window":
            self._place_overlay()
            self.state.window_info = ev
        elif t == "state":
            v = ev.get("value")
            if v in ("paused", "idle", "error"):
                self.overlay.hide()
            elif v == "running" and self.state.last_caption:
                self.overlay.set_text(self.state.last_caption)
                self._place_overlay()
        elif t == "place":
            # after the region picker the overlay was hidden: bring it back,
            # but never while the game is not in front
            if not self.state.is_running():
                return
            if self.state.last_caption:
                if not self.overlay.isVisible():
                    self.overlay.set_text(self.state.last_caption)
                self._place_overlay()
        dashboard.on_event(ev)

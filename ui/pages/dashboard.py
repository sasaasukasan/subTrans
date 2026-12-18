"""首页：选窗口 → 框选区域 → 开始识别（按使用顺序排的流程）。"""
from __future__ import annotations

import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea,
                               QSizePolicy, QTextBrowser, QVBoxLayout, QWidget)

from core import window as winmod
from ui.region_selector import RegionSelector

DEFAULT_REGION = {"x0": 0.08, "y0": 0.755, "x1": 0.92, "y1": 0.93}


def winmod_windows_has(hwnd):
    """这个 hwnd 现在还存在于窗口列表里吗。"""
    try:
        return any(int(w["hwnd"]) == int(hwnd) for w in winmod.list_windows())
    except Exception:
        return False


class _ProcCombo(QComboBox):
    """展开下拉框前先执行一个回调：首页用它保证「还没选进程时」先拉一遍最新列表。"""

    before_popup = None

    def showPopup(self):
        cb = self.before_popup
        if cb is not None:
            try:
                cb()
            except Exception:
                pass
        super().showPopup()


class Dashboard(QWidget):
    def __init__(self, state, goto, parent=None):
        super().__init__(parent)
        self.state = state
        self._goto = goto
        self._selector = None
        self._entries = []          # combo row -> (hwnd, title, process)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        head = QLabel("实时字幕翻译")
        head.setStyleSheet("font-size:17px;font-weight:600;")
        lay.addWidget(head)

        # ---- 1. 选窗口
        row1 = QHBoxLayout()
        lab = QLabel("选择进程")
        lab.setStyleSheet("color:#8a94a3;")
        self.cb_window = _ProcCombo()
        self.cb_window.before_popup = self._before_popup
        self.cb_window.setMinimumWidth(240)   # 320 × 0.75
        self.cb_window.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.cb_window.setMaxVisibleItems(14)
        self.cb_window.setToolTip("列出当前可见窗口；选中的窗口要在前台，抓屏才能看到")
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setFixedWidth(64)
        row1.addWidget(lab)
        row1.addWidget(self.cb_window, 1)
        row1.addWidget(self.btn_refresh)
        lay.addLayout(row1)

        # ---- 2. 框选区域 / 3. 开始 / 停止（按流程从左到右）
        row2 = QHBoxLayout()
        self.btn_pick_reg = QPushButton("框选区域")
        self.btn_start = QPushButton("开始识别")
        self.btn_stop = QPushButton("停止")
        self.btn_start.setStyleSheet("QPushButton{padding:8px 20px;font-weight:600;}")
        self.btn_stop.setStyleSheet("QPushButton{padding:8px 20px;}")
        for b in (self.btn_pick_reg, self.btn_start, self.btn_stop):
            b.setMinimumHeight(34)
        self.btn_stop.setEnabled(False)
        row2.addWidget(self.btn_pick_reg)
        row2.addWidget(self.btn_start)
        row2.addWidget(self.btn_stop)
        row2.addStretch(1)
        lay.addLayout(row2)

        # ---- region summary + tiny tools
        row3 = QHBoxLayout()
        self.k_region = QLabel("区域：—")
        self.k_region.setStyleSheet("color:#8a94a3;font-size:12px;")
        self.btn_reset_region = QPushButton("恢复默认区域")
        for b in (self.btn_reset_region,):
            b.setFlat(True)
            b.setStyleSheet("QPushButton{color:#7f8b99;padding:0 4px;font-size:12px;}"
                            "QPushButton:hover{color:#c9d1d9;}")
            b.setVisible(False)          # 暂时从首页隐藏，实现保留
        row3.addWidget(self.k_region, 1)
        row3.addWidget(self.btn_reset_region)
        lay.addLayout(row3)

        # ---- status / timings
        info = QHBoxLayout()
        self.k_status = QLabel("未启动")
        self.k_perf = QLabel("OCR — · 翻译 —")
        for w in (self.k_status, self.k_perf):
            w.setStyleSheet("color:#c9d1d9;font-size:12px;")
        info.addWidget(QLabel("状态"))
        info.addWidget(self.k_status)
        info.addSpacing(18)
        info.addWidget(self.k_perf)
        info.addStretch(1)
        lay.addLayout(info)

        # ---- 字幕识别历史（原文在上、译文在下；每段上方一条半透明细线）
        self.history = QScrollArea()
        self.history.setWidgetResizable(True)
        self.history.setMinimumHeight(200)
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.history.setStyleSheet(
            "QScrollArea{background:#0f1318;border:1px solid #232a33;border-radius:8px;}"
            "QScrollArea > QWidget > QWidget{background:transparent;}")
        self._hist_host = QWidget()
        self._hist_layout = QVBoxLayout(self._hist_host)
        self._hist_layout.setContentsMargins(12, 4, 12, 10)
        self._hist_layout.setSpacing(0)
        self._hist_empty = QLabel("开始识别后，这里按时间顺序列出每句的原文和译文")
        self._hist_empty.setAlignment(Qt.AlignCenter)
        self._hist_empty.setStyleSheet("color:#5f6a77;font-size:13px;padding:60px 0;")
        self._hist_layout.addWidget(self._hist_empty)
        self._hist_layout.addStretch(1)
        self.history.setWidget(self._hist_host)
        self._hist_rows = []            # 最多保留 HIST_MAX 条
        # 是否"粘"在底部：滚动条一旦滚到底就粘住，新内容自动跟随；用户往上翻则松开
        self._hist_stick = True
        sb = self.history.verticalScrollBar()
        sb.valueChanged.connect(self._on_hist_scrolled)
        sb.rangeChanged.connect(self._on_hist_range)
        lay.addWidget(self.history, 1)

        self.btn_refresh.clicked.connect(self.refresh_windows)
        self.cb_window.activated.connect(self._on_combo)
        self.btn_pick_reg.clicked.connect(self._pick_region)
        self.btn_start.clicked.connect(self._start)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_reset_region.clicked.connect(self._reset_region)

        self.refresh_windows()

    # ------------------------------------------------------------- windows
    def _before_popup(self):
        """还没选进程时，展开列表前先刷新一次，保证新开的游戏也能被看到。"""
        cur = int(self.state.cfg.get("window", {}).get("hwnd") or 0)
        running = getattr(self.state.pipeline, "window", None)
        if cur == 0 and not running:
            self.refresh_windows(keep=False)

    def refresh_windows(self, keep=True):
        cur = self.state.cfg.get("window", {}).get("hwnd")
        i = self.cb_window.currentIndex()
        if keep and 0 <= i < len(self._entries) and self._entries[i]:
            cur = self._entries[i][0]
        wins = winmod.list_windows()
        self._entries = []
        self.cb_window.blockSignals(True)
        self.cb_window.clear()
        for w in wins:
            x, y, cw, ch = w["client"]
            title = w.get("title") or "(无标题)"
            proc = w.get("process") or ""
            label = f"{title}   ·   {proc}   ·   {cw}×{ch}"
            self.cb_window.addItem(label)
            self._entries.append((int(w["hwnd"]), title, proc))
        if not self._entries:
            self.cb_window.addItem("没有可选窗口（先打开游戏）")
            self.cb_window.setCurrentIndex(0)
            self.cb_window.blockSignals(False)
            return
        idx = next((i for i, e in enumerate(self._entries) if e[0] == cur), -1)
        if idx < 0 and self.state.pipeline.window:
            idx = next((i for i, e in enumerate(self._entries)
                        if e[0] == int(self.state.pipeline.window[0])), -1)
        if idx < 0:
            # no saved/known window: show a prompt instead of silently picking one
            self.cb_window.insertItem(0, "选择一个进程")
            self._entries.insert(0, None)
            idx = 0
        self.cb_window.setCurrentIndex(idx)
        self.cb_window.blockSignals(False)

    def _on_combo(self, index):
        if index < 0 or index >= len(self._entries):
            return
        entry = self._entries[index]
        if entry is None:          # the "choose a window…" prompt row
            self.k_status.setText("从下拉框里选一个窗口")
            return
        hwnd, title, _proc = entry
        if self.state.select_window(hwnd, title):
            self.k_status.setText("已选择窗口")
            if self.state.is_running():
                self.state.status.emit("窗口已更换，识别继续")

    # ------------------------------------------------------------- region
    def _pick_region(self):
        if not self.state.has_window():
            self.k_status.setText("先在上面选一个进程")
            return
        win = self.window()
        was_visible = win.isVisible() if win else False
        ov = self.state.overlay
        ov_visible = bool(ov and ov.isVisible())
        if ov_visible:
            ov.hide()
        if was_visible:
            win.hide()
        # let the window actually disappear before grabbing the desktop
        QTimer.singleShot(150, lambda: self._open_selector(was_visible, ov_visible))

    def _open_selector(self, was_visible, ov_visible):
        self._selector = RegionSelector(self)
        self._selector.finished.connect(
            lambda r: self._on_region(r, was_visible, ov_visible))
        self._selector.cancelled.connect(
            lambda: self._restore_after_pick(was_visible, ov_visible))
        self._selector.showFullScreen()
        self._selector.raise_()
        self._selector.activateWindow()

    def _on_region(self, rect, was_visible, ov_visible):
        self._restore_after_pick(was_visible, ov_visible)
        if not rect:
            return
        if self.state.set_region_pixels(rect["x"], rect["y"], rect["w"], rect["h"]):
            self.update_region()
        else:
            self.k_status.setText("区域太小，重新框选")

    def _restore_after_pick(self, was_visible, ov_visible):
        self._selector = None
        win = self.window()
        if was_visible and win is not None:
            win.show()
            win.raise_()
            win.activateWindow()
        self.state.event.emit({"type": "place"})
        self.update_region()

    def _reset_region(self):
        self.state.cfg["region"] = dict(DEFAULT_REGION)
        from core import config as cfgmod
        cfgmod.save(self.state.cfg)
        self.state.pipeline.recompute_box()
        if self.state.window_info is not None:
            self.state.window_info["box"] = self.state.pipeline.box
        self.update_region()
        self.state.status.emit("识别区域已恢复默认（字幕框所在位置）")

    # ------------------------------------------------------------- 识别历史
    HIST_MAX = 200

    def _make_row(self, stamp, speaker, en, zh):
        """一条历史：1px 半透明白线 + 时间戳 + 原文 + 译文（文字可选中复制）。"""
        row = QWidget()
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 8, 0, 8)
        v.setSpacing(3)
        # 分隔线用 1×1 半透明白图拉伸而成（约 10% 白；rgba 直接画线在 Qt 里会被画成不透明）
        line = QLabel()
        pix = QImage(1, 1, QImage.Format_ARGB32)
        pix.fill(QColor(255, 255, 255, 26))
        line.setPixmap(QPixmap.fromImage(pix))
        line.setScaledContents(True)
        line.setFixedHeight(1)
        v.addWidget(line)
        lab_t = QLabel(stamp)
        lab_t.setStyleSheet("color:#5f6a77;font-size:11px;")
        lab_en = QLabel(f"{speaker}  {en}" if speaker else en)
        lab_en.setStyleSheet("color:#9aa4b1;font-size:12px;")
        lab_zh = QLabel(f"{speaker}：{zh}" if (speaker and zh) else zh)
        lab_zh.setStyleSheet("color:#9aa4b1;font-size:15px;")
        for lab in (lab_t, lab_en, lab_zh):
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(lab_t)
        v.addWidget(lab_en)
        v.addWidget(lab_zh)
        return row

    def _scroll_to_bottom(self):
        sb = self.history.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_hist_scrolled(self, value):
        sb = self.history.verticalScrollBar()
        self._hist_stick = value >= sb.maximum() - 8

    def _on_hist_range(self, _lo, hi):
        """内容变高时，如果仍粘在底部就跟着滚下去（插入 widget 后高度是异步更新的）。"""
        if self._hist_stick:
            self.history.verticalScrollBar().setValue(hi)

    def add_history(self, ts, speaker, en, zh, ms=0):
        """追加一条：时间戳 / 原文 / 译文（原文在上、译文在下）。"""
        if not (en or zh):
            return
        stamp = time.strftime("%H:%M:%S", time.localtime(ts))
        sb = self.history.verticalScrollBar()
        self._hist_stick = sb.value() >= sb.maximum() - 8
        self._hist_empty.setVisible(False)
        row = self._make_row(stamp, speaker, en, zh)
        self._hist_layout.insertWidget(self._hist_layout.count() - 1, row)
        self._hist_rows.append(row)
        while len(self._hist_rows) > self.HIST_MAX:
            old = self._hist_rows.pop(0)
            old.setParent(None)
            old.deleteLater()
        if self._hist_stick:
            QTimer.singleShot(0, self._scroll_to_bottom)

    def clear_history(self):
        for row in self._hist_rows:
            row.setParent(None)
            row.deleteLater()
        self._hist_rows = []
        self._hist_empty.setVisible(True)

    def update_region(self):
        r = self.state.cfg["region"]
        pct = f"x {r['x0'] * 100:.0f}%–{r['x1'] * 100:.0f}%   y {r['y0'] * 100:.0f}%–{r['y1'] * 100:.0f}%"
        px = self.state.region_pixels()
        if px:
            l, t, rr, b = px
            self.k_region.setText(f"区域（窗口内百分比 {pct}）→ 屏幕 {rr - l}×{b - t} @ ({l},{t})")
        else:
            self.k_region.setText(f"区域（窗口内百分比 {pct}）")

    # ------------------------------------------------------------- control
    def _start(self):
        if not self.state.has_window():
            hwnd = int(self.state.cfg.get("window", {}).get("hwnd") or 0)
            if hwnd:
                self.state.select_window(hwnd)
        if self.state.start():
            self.btn_start.setEnabled(False)
            self.btn_stop.setEnabled(True)
        elif self.state.is_running():
            self.btn_start.setEnabled(False)
            self.btn_stop.setEnabled(True)
        else:
            self.k_status.setText(getattr(self.state, "last_error", "")
                                  or "没找到游戏窗口：先在上面选一个，并让游戏保持在前台")

    def _stop(self):
        self.state.stop()
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.k_status.setText("已停止")

    # ------------------------------------------------------------- events
    def showEvent(self, ev):
        super().showEvent(ev)
        self.update_region()
        self.refresh_windows()

    def on_event(self, ev):
        t = ev.get("type")
        if t == "state":
            v = ev.get("value")
            label = {"running": "运行中", "paused": "已暂停（游戏不在前台）",
                     "idle": "已停止", "error": "出错", "waiting": "等待窗口"}.get(v, v)
            msg = ev.get("msg") or ""
            if msg and v != "running":
                label = f"{label}（{msg}）"
            self.k_status.setText(label)
            if v in ("idle", "error"):
                self.btn_start.setEnabled(True)
                self.btn_stop.setEnabled(False)
            elif v in ("running", "paused", "waiting"):
                self.btn_start.setEnabled(False)
                self.btn_stop.setEnabled(True)
        elif t == "window_gone":
            # 游戏真的关了：清掉失效的 hwnd，重新拉一遍窗口列表
            from core import config as cfgmod
            win = self.state.cfg.setdefault("window", {})
            win["hwnd"] = 0
            cfgmod.save(self.state.cfg)
            if self.state.pipeline.window and not winmod_windows_has(int(self.state.pipeline.window[0])):
                self.state.pipeline.window = None
            self._entries = []
            self.refresh_windows(keep=False)
            self.k_status.setText("游戏已退出，已自动停止")
            self.update_region()
        elif t == "window":
            hwnd = ev.get("hwnd")
            for i, e in enumerate(self._entries):
                if e and e[0] == hwnd:
                    if self.cb_window.currentIndex() != i:
                        self.cb_window.blockSignals(True)
                        self.cb_window.setCurrentIndex(i)
                        self.cb_window.blockSignals(False)
                    break
            self.update_region()
        elif t == "frame":
            if ev.get("text"):
                self.k_perf.setText(f"OCR {ev.get('ocr_ms')} ms")
        elif t == "history":
            self.add_history(ev.get("ts") or time.time(), ev.get("speaker") or "",
                             ev.get("en") or "", ev.get("zh") or "", ev.get("ms") or 0)
        elif t == "stats":
            self.k_perf.setText(
                f"OCR {ev.get('ocr_ms', 0):.0f} ms · 翻译 {ev.get('mt_ms', 0):.0f} ms · "
                f"帧 {ev.get('frames', 0)}")

"""The subtitle window: a frameless, always-on-top Qt window that draws outlined
text above the game's dialogue box.

Locked (default) the window is click-through: the game gets every mouse event.
Unlocked it accepts the mouse, so you can drag the caption anywhere; while the
left button is held the panel fades in a dim background as feedback, and the
new position is saved as an offset from the OCR region (so it survives region
changes and game restarts).

Layout and painting live in `ui/caption_render.py` so the style page's preview
is pixel-identical to what the game shows.
"""
from __future__ import annotations

from PySide6.QtCore import (Property, QEasingCurve, QPoint, QPropertyAnimation, QRect,
                            QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ui import caption_render as R

_BASE_FLAGS = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
CLICK_THROUGH = _BASE_FLAGS | Qt.WindowTransparentForInput


def _alog(msg):
    """通用启动/交互日志：<数据目录>/app.log，用来确认"到底跑的是哪个构建"。"""
    try:
        import datetime
        import os
        from core import config as cfgmod
        with open(os.path.join(cfgmod.data_dir(), "app.log"), "a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3] + " " + str(msg) + chr(10))
    except Exception:
        pass


class LockButton(QWidget):
    """字幕框正上方的小圆钮：悬停渐显，点一下切换"可拖动"。

    它必须是一个独立的顶层窗口——字幕框锁定时是鼠标穿透的，收不到 hover，
    没法在自己身上长出这个按钮。
    """

    clicked = Signal()

    SIZE = 26

    def __init__(self, parent=None):
        # 注意：这里不能再带 WindowTransparentForInput，否则按钮点不动
        super().__init__(parent, _BASE_FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.SIZE, self.SIZE)
        self._unlocked = False
        self._hover = False
        self._opacity = 0.0
        self.setWindowOpacity(0.0)
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def set_unlocked(self, unlocked: bool):
        self._unlocked = bool(unlocked)
        self.update()

    def set_hover(self, hover: bool):
        self._hover = bool(hover)
        self.update()

    def fade_to(self, visible: bool):
        target = 1.0 if visible else 0.0
        if abs(self.windowOpacity() - target) < 0.02:
            return
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(target)
        self._anim.start()
        if visible:
            self.show()

    def _anim_finished_placeholder(self):  # pragma: no cover - Qt callback
        pass

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        bg = QColor(18, 24, 31, 235 if self._hover or self._unlocked else 210)
        p.setPen(QPen(QColor(255, 255, 255, 55 if not self._unlocked else 110), 1))
        p.setBrush(bg)
        p.drawRoundedRect(r, 8, 8)
        # 简单的挂锁图形：锁体 + 锁梁（解锁时锁梁向右上抬起）
        c = QColor("#e6edf5") if not self._unlocked else QColor("#7fd0ff")
        p.setPen(QPen(c, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        body = r.adjusted(7, 11, -7, -6)
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(body, 2.5, 2.5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        arch = QRect(body.left() + 1, body.top() - 7, body.width() - 2, 12)
        path = QPainterPath()
        if self._unlocked:
            path.moveTo(arch.left() + 1, arch.bottom() - 1)
            path.arcTo(arch, 180, -110)
        else:
            path.moveTo(arch.left(), arch.bottom())
            path.arcTo(arch, 180, -180)
        p.drawPath(path)
        p.end()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            _alog("lock button clicked")
            self.clicked.emit()
            ev.accept()



# ---------------------------------------------------------------- 全局鼠标钩子
# 半透明分层窗口的命中测试由系统按 alpha 决定，Qt 的 WA_TransparentForMouseEvents
# 取消后还不一定清掉 WS_EX_TRANSPARENT，实测在真实鼠标下依然收不到事件。
# 所以解锁后不再依赖窗口收事件：装一个 WH_MOUSE_LL 钩子，直接看全局鼠标坐标，
# 落在字幕框内就自己起拖动。这样与窗口样式、alpha 全部无关。
import ctypes as _ct
from ctypes import wintypes as _wt


class _MSLLHOOKSTRUCT(_ct.Structure):
    _fields_ = [("pt", _wt.POINT), ("mouseData", _wt.DWORD), ("flags", _wt.DWORD),
                ("time", _wt.DWORD), ("dwExtraInfo", _ct.c_void_p)]


class _MouseHook:
    WH_MOUSE_LL = 14
    WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202

    def __init__(self, on_event):
        self._on_event = on_event
        user32 = _ct.windll.user32
        self._proc_type = _ct.WINFUNCTYPE(_ct.c_ssize_t, _ct.c_int, _ct.c_ulonglong, _ct.c_void_p)
        self._proc = self._proc_type(self._callback)
        user32.SetWindowsHookExW.restype = _ct.c_void_p
        user32.SetWindowsHookExW.argtypes = [_ct.c_int, self._proc_type, _ct.c_void_p, _ct.c_uint]
        user32.CallNextHookEx.argtypes = [_ct.c_void_p, _ct.c_int, _ct.c_ulonglong, _ct.c_void_p]
        user32.UnhookWindowsHookEx.argtypes = [_ct.c_void_p]
        self._handle = user32.SetWindowsHookExW(self.WH_MOUSE_LL, self._proc, None, 0)
        self._user32 = user32

    @property
    def ok(self):
        return bool(self._handle)

    def _callback(self, n_code, w_param, l_param):
        try:
            if n_code == 0:
                data = _ct.cast(l_param, _ct.POINTER(_MSLLHOOKSTRUCT)).contents
                swallow = self._on_event(int(w_param), int(data.pt.x), int(data.pt.y))
                if swallow:
                    return 1
        except Exception:
            pass
        return self._user32.CallNextHookEx(None, n_code, w_param, l_param)

    def close(self):
        if self._handle:
            try:
                self._user32.UnhookWindowsHookEx(self._handle)
            except Exception:
                pass
            self._handle = None


class _MouseHookThread:
    """在**独立线程**里装 WH_MOUSE_LL 并跑自己的消息循环。

    低层钩子回调由系统在"装钩子的线程"上同步调用。挂在 GUI 线程时，
    鼠标一动回调就刷满消息队列，Qt 的定时器被饿死——表现为"拖动时边框不跟"。
    换成专职线程后，GUI 线程的 16ms 定时器可以正常跑。
    """

    WH_MOUSE_LL = 14
    WM_QUIT = 0x0012
    WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202

    def __init__(self, on_event):
        import threading
        self._on_event = on_event
        self._tid = None
        self._handle = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="mouse-hook", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)

    @property
    def ok(self):
        return bool(self._handle)

    def _run(self):
        import ctypes
        from ctypes import wintypes as wt
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        self._tid = int(k.GetCurrentThreadId())
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_ulonglong, ctypes.c_void_p)
        self._proc = proc_type(self._callback)
        u.SetWindowsHookExW.restype = ctypes.c_void_p
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, ctypes.c_void_p, ctypes.c_uint]
        u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulonglong, ctypes.c_void_p]
        u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        u.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
        u.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        self._handle = u.SetWindowsHookExW(self.WH_MOUSE_LL, self._proc, None, 0)
        self._ready.set()
        msg = wt.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        if self._handle:
            u.UnhookWindowsHookEx(ctypes.c_void_p(self._handle))
            self._handle = None

    def _callback(self, n_code, w_param, l_param):
        try:
            if n_code == 0:
                data = _ct.cast(l_param, _ct.POINTER(_MSLLHOOKSTRUCT)).contents
                if self._on_event(int(w_param), int(data.pt.x), int(data.pt.y)):
                    return 1
        except Exception:
            pass
        return _ct.windll.user32.CallNextHookEx(None, n_code, w_param, l_param)

    def close(self):
        try:
            if self._tid:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._tid, self.WM_QUIT, 0, 0)
            self._thread.join(1.5)
        except Exception:
            pass


class _DragGhost(QWidget):
    """拖动时跟随鼠标的细边框（不跟随内容），松手才把字幕窗移过去。"""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect().adjusted(1, 1, -2, -2)
        p.setPen(QPen(QColor(127, 208, 255, 210), 2))
        p.setBrush(QColor(127, 208, 255, 16))
        p.drawRoundedRect(r, 8, 8)
        p.end()


class OverlayWindow(QWidget):
    drag_finished = Signal(int, int)     # 拖动结束：物理像素位移
    unlock_changed = Signal(bool)
    geometry_changed = Signal()          # 窗口 flags 变了，需要重新 place

    def __init__(self, style: dict):
        super().__init__(None, CLICK_THROUGH)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._style = dict(style or {})
        self._text = ""
        self._provisional = False
        self._lines = []
        self._unlocked = False
        self._dim = 0.0
        self._drag_from = QPoint()
        self._drag_win = QPoint()
        self._dragging = False
        scr = QGuiApplication.primaryScreen()
        self._dpr = float(scr.devicePixelRatio()) if scr else 1.0
        self._apply_size()

        # 底色加深动画（按住左键时）
        self._dim_anim = QPropertyAnimation(self, b"dim", self)
        self._dim_anim.setDuration(120)
        self._dim_anim.setEasingCurve(QEasingCurve.OutCubic)

        # 正上方的解锁小钮
        self.btn = LockButton()
        self.btn.clicked.connect(self.toggle_unlock)

        # 全局鼠标钩子（解锁后拖拽用，见 _on_global_mouse）
        self._hook = None
        self._drag_origin = QPoint(0, 0)
        self._hook_down = False
        self._drag_pending = None
        self._drag_thread = None
        self._drag_win_phys = None
        self._last_move_log = 0.0
        self._ghost_q = None
        self._ghost_logged = False
        self._pending_show = False
        self._rect_phys = (0, 0, 0, 0)
        self._pending_finish = None
        self.ghost = _DragGhost()
        self._ghost_timer = QTimer(self)
        self._ghost_timer.setInterval(16)        # ~60fps；所有窗口操作都在这里做
        self._ghost_timer.timeout.connect(self._tick_drag)
        self._ghost_timer.start()

        # 悬停检测（窗口本身穿透时收不到 hover，只能轮询光标）
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(120)
        self._hover_timer.timeout.connect(self._poll_hover)
        self._hover_timer.start()

    # ------------------------------------------------------------- 拖动反馈
    def get_dim(self):
        return self._dim

    def set_dim(self, value):
        self._dim = max(0.0, min(1.0, float(value)))
        self.update()

    dim = Property(float, get_dim, set_dim)

    # ------------------------------------------------------------- 解锁状态
    def is_unlocked(self):
        return self._unlocked

    def is_dragging(self):
        return self._dragging or bool(getattr(self, "_hook_down", False))

    def toggle_unlock(self):
        self.set_unlocked(not self._unlocked)

    # ---------------------------------------------------------- 全局钩子拖拽
    def _dbg(self, msg):
        # 调试日志：<数据目录>/drag.log（真实鼠标路径无法在测试里模拟，只能留痕）
        try:
            import datetime
            import os
            from core import config as cfgmod
            path = os.path.join(cfgmod.data_dir(), 'drag.log')
            with open(path, 'a', encoding='utf-8') as f:
                f.write(datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3] + ' ' + str(msg) + chr(10))
        except Exception:
            pass

    def _refresh_rect(self):
        """在 GUI 线程刷新物理矩形缓存。

        钩子回调现在跑在独立线程里，**绝对不能**在回调里碰 QWidget
        （geometry()/pos()/hide() 都是 GUI 线程私有），否则会报
        "Cannot create children for a parent in a different thread" 并静默失效。
        """
        try:
            dpr = self._dpr
            g = self.geometry()
            self._rect_phys = (int(g.x() * dpr), int(g.y() * dpr),
                               int((g.x() + g.width()) * dpr), int((g.y() + g.height()) * dpr))
        except Exception:
            pass

    def _phys_rect(self):
        dpr = self._dpr
        g = self.geometry()
        return (int(g.x() * dpr), int(g.y() * dpr),
                int((g.x() + g.width()) * dpr), int((g.y() + g.height()) * dpr))

    def _install_hook(self):
        if self._hook is not None:
            return
        self._hook = _MouseHookThread(self._on_global_mouse)
        self._dbg('hook installed ok=%s rect=%s' % (self._hook.ok, self._phys_rect()))

    def _uninstall_hook(self):
        if self._hook is not None:
            self._hook.close()
            self._hook = None
            self._dbg('hook removed')

    def _tick_drag(self):
        """拖动状态机：窗口的 show/hide/move 一律在这里做。

        低层钩子回调里不要碰任何窗口操作（Windows 会把它们推迟到回调返回后，
        Qt 的 show() 更可能直接不生效），所以回调只改标志位，这里落地。
        """
        self._refresh_rect()
        if self._pending_show:
            self._pending_show = False
            self.btn.hide()
            self.ghost.setGeometry(self.geometry())
            self.ghost.show()
            self.ghost.raise_()
            self._animate(1.0)
        if self._hook_down and self._ghost_q is not None:
            import time as _t
            now = _t.monotonic()
            if self._ghost_logged is False or now - self._last_move_log > 0.3:
                self._last_move_log = now
                self._dbg('ghost (%d,%d)' % self._ghost_q)
            self._ghost_logged = True
            dx = self._ghost_q[0] - self._drag_from.x()
            dy = self._ghost_q[1] - self._drag_from.y()
            dpr = self._dpr
            self.ghost.move(int((self._drag_win_phys[0] + dx) / dpr),
                            int((self._drag_win_phys[1] + dy) / dpr))
        if self._pending_finish is not None:
            px, py = self._pending_finish
            self._pending_finish = None
            self._finish_drag(px, py)

    def _finish_drag(self, px, py):
        self.ghost.hide()
        self._ghost_q = None
        delta = QPoint(px, py) - self._drag_from
        dpr = self._dpr
        self.move(int((self._drag_win_phys[0] + delta.x()) / dpr),
                  int((self._drag_win_phys[1] + delta.y()) / dpr))
        self._position_button()
        self.btn.show()
        self._animate(0.0)
        self._dbg('finish (%d,%d) delta=(%d,%d)' % (px, py, delta.x(), delta.y()))
        self.drag_finished.emit(delta.x(), delta.y())

    def _on_global_mouse(self, msg, px, py):
        # 低层钩子回调每秒几百次：只记状态，窗口操作全部交给 16ms 的 _tick_drag
        if msg == _MouseHook.WM_LBUTTONDOWN:
            x0, y0, x1, y1 = self._rect_phys
            if not (x0 <= px <= x1 and y0 <= py <= y1):
                return False
            self._hook_down = True
            self._drag_from = QPoint(px, py)
            self._drag_win_phys = (x0, y0)
            self._ghost_q = None
            self._ghost_logged = False
            self._pending_finish = None
            self._pending_show = True
            self._dbg('down (%d,%d) rect=%s' % (px, py, self._rect_phys))
            return True
        if msg == _MouseHook.WM_MOUSEMOVE and self._hook_down:
            self._ghost_q = (px, py)
            return True
        if msg == _MouseHook.WM_LBUTTONUP and self._hook_down:
            self._hook_down = False
            self._pending_finish = (px, py)
            return True
        return False

    # --------------------------------------------------- Windows 原生拖动
    def nativeEvent(self, etype, message):
        """解锁时把整个客户区当成标题栏（HTCAPTION），拖动完全交给系统做。

        这样按住鼠标拖动时窗口由 DefWindowProc 的模态拖拽循环移动，帧率跟系统一致，
        不依赖 Qt 事件循环/定时器，也就不会出现"松手才动"。
        """
        try:
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
        except Exception:
            return super().nativeEvent(etype, message)
        WM_NCHITTEST, WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE = 0x0084, 0x0231, 0x0232
        if msg.message == WM_NCHITTEST and self._unlocked:
            return True, 2                      # HTCAPTION
        if msg.message == WM_ENTERSIZEMOVE and self._unlocked:
            self.btn.hide()
        elif msg.message == WM_EXITSIZEMOVE and self._unlocked:
            dx = self.x() - self._drag_origin.x()
            dy = self.y() - self._drag_origin.y()
            self._drag_origin = QPoint(self.x(), self.y())
            if dx or dy:
                self.drag_finished.emit(int(round(dx * self._dpr)), int(round(dy * self._dpr)))
                self._dbg('system drag dx=%d dy=%d -> geo=%s' % (dx, dy, self.geometry()))
            self._position_button()
            if self._unlocked:
                self.btn.show()
        return super().nativeEvent(etype, message)

    def _apply_input_transparency(self, transparent: bool):
        """Qt 把 WA_TransparentForMouseEvents 映射成 WS_EX_TRANSPARENT，但**取消属性时
        不会把样式位去掉**（实测解锁后 exstyle 仍带 0x20，窗口继续吃不到鼠标）。
        这里直接改窗口样式位，再 SWP_FRAMECHANGED 让系统重新计算。"""
        try:
            import ctypes
            u = ctypes.windll.user32
            u.GetWindowLongPtrW.restype = ctypes.c_long
            u.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u.SetWindowLongPtrW.restype = ctypes.c_long
            u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            hwnd = int(self.winId())
            GWL_EXSTYLE, WS_EX_TRANSPARENT = -20, 0x00000020
            style = u.GetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE) & 0xFFFFFFFF
            style = (style | WS_EX_TRANSPARENT) if transparent else (style & ~WS_EX_TRANSPARENT)
            u.SetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE, ctypes.c_long(style))
            SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = \
                0x1, 0x2, 0x4, 0x10, 0x20
            u.SetWindowPos(ctypes.c_void_p(hwnd), 0, 0, 0, 0, 0,
                           SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        except Exception:
            pass

    def set_unlocked(self, unlocked: bool):
        unlocked = bool(unlocked)
        if unlocked == self._unlocked:
            return
        self._unlocked = unlocked
        flags = _BASE_FLAGS if unlocked else CLICK_THROUGH
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, not unlocked)
        self.show()
        self._apply_input_transparency(not unlocked)
        if unlocked:
            # 系统级拖动：解锁后 WM_NCHITTEST 返回 HTCAPTION，由 Windows 自己拖窗口，
            # 不装钩子、不跑定时器（钩子方案在真机上会被事件循环吞掉，边框不动）
            self._drag_origin = QPoint(self.x(), self.y())
            self._uninstall_hook()
        else:
            self._uninstall_hook()
        self._dbg('set_unlocked(%s) geo=%s visible=%s' % (unlocked, self.geometry(), self.isVisible()))
        self.geometry_changed.emit()
        self.btn.set_unlocked(unlocked)
        if unlocked:
            self.btn.fade_to(True)
        self.update()
        self.unlock_changed.emit(unlocked)

    # ------------------------------------------------------------- 悬停/小钮
    def _poll_hover(self):
        if not self.isVisible():
            self.btn.fade_to(False)
            return
        pos = QCursor.pos()
        near = self.geometry().adjusted(-8, -8, 44, 8).contains(pos)
        over_btn = self.btn.isVisible() and self.btn.geometry().contains(pos)
        want = self._unlocked or near or over_btn
        self.btn.set_hover(over_btn)
        self.btn.fade_to(want)
        if want and self.btn.windowOpacity() <= 0.01:
            self.btn.show()

    def _position_button(self):
        if not hasattr(self, "btn"):     # __init__ 里 _apply_size() 早于按钮创建
            return
        g = self.geometry()
        # 贴在字幕框右侧、垂直居中，留 8px 间隙
        x = g.right() + 8
        y = g.center().y() - self.btn.SIZE // 2
        # 别跑出屏幕（字幕贴右边时按钮会翻到左侧）
        scr = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
        if scr is not None:
            sg = scr.availableGeometry()
            if x + self.btn.SIZE > sg.right():
                x = g.left() - 8 - self.btn.SIZE
            y = max(sg.top() + 4, min(y, sg.bottom() - self.btn.SIZE - 4))
        self.btn.move(x, y)
        self.btn.raise_()

    # ------------------------------------------------------------- public
    def set_style(self, style: dict):
        self._style = dict(style or {})
        self._apply_size()
        self._relayout()
        self.update()

    def set_text(self, text: str, provisional: bool = False):
        self._text = text or ""
        self._provisional = bool(provisional)
        self._relayout()
        if self._text:
            self.show()
        self.update()

    def clear(self):
        self._text = ""
        self._lines = []
        self.btn.fade_to(False)
        if self._unlocked:          # 隐藏前先上锁：卸钩子、恢复穿透
            self.set_unlocked(False)
        self.hide()

    def place(self, x: int, y: int):
        """x, y are *physical* screen pixels (win32 space)."""
        self.move(int(round(x / self._dpr)), int(round(y / self._dpr)))
        self._position_button()

    def size_px(self):
        return int(round(self._w * self._dpr)), int(round(self._h * self._dpr))

    def line_count(self):
        return len(self._lines)

    # ------------------------------------------------------------- layout
    def _apply_size(self):
        w_px = int(self._style.get("width", 1380))
        self._w = max(160, int(round(w_px / self._dpr)))
        self._h = R.caption_height(self._style, self._dpr)
        self.resize(self._w, self._h)
        self._position_button()

    def _relayout(self):
        self._lines = R.layout_lines(self._text, self._style, self._dpr, self._w)

    # ------------------------------------------------------------- painting
    def paintEvent(self, _ev):
        p = QPainter(self)
        rect = QRect(0, 0, self.width(), self.height())
        radius = int(self._style.get("radius", 10))
        # 解锁时铺一层很淡的底色：
        #   1) 视觉上提示"现在是可拖动状态"；
        #   2) 关键 —— Windows 的分层窗口（translucent）只有 alpha>0 的像素才吃鼠标，
        #      纯透明区域点不到。不加这层，字幕下方一片空白就永远按不下去。
        if self._unlocked:
            alpha = 0.12 + 0.45 * self._dim
            bg = QColor(8, 12, 16)
            bg.setAlphaF(min(1.0, alpha))
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(rect, radius, radius)
        if self._lines:
            # 背景样式照常画（draw_caption 里按 transparent/alpha 决定画不画）
            R.draw_caption(p, rect, self._lines, self._style, self._dpr,
                           provisional=self._provisional)
        p.end()

    # ------------------------------------------------------------- 拖动
    def _animate(self, target):
        self._dim_anim.stop()
        self._dim_anim.setStartValue(self._dim)
        self._dim_anim.setEndValue(float(target))
        self._dim_anim.start()

    def mousePressEvent(self, ev):
        if self._hook is not None:      # 钩子接管时不再走 QWidget 路径，避免双倍位移
            return
        if not self._unlocked or ev.button() != Qt.LeftButton:
            ev.ignore()
            return
        self._dragging = True
        # 用事件里的全局坐标，不用 QCursor.pos()：光标被系统改位/多屏时更稳，
        # 也便于自动化测试直接投递事件。
        self._drag_from = ev.globalPosition().toPoint()
        self._drag_win = self.pos()
        self._animate(1.0)
        ev.accept()

    def mouseMoveEvent(self, ev):
        if self._hook is not None:
            return
        if not self._dragging:
            return
        delta = ev.globalPosition().toPoint() - self._drag_from
        self.move(self._drag_win + delta)
        self._position_button()
        ev.accept()

    def mouseReleaseEvent(self, ev):
        if self._hook is not None:
            return
        if not self._dragging:
            return
        self._dragging = False
        self._animate(0.0)
        delta = ev.globalPosition().toPoint() - self._drag_from
        self.drag_finished.emit(int(round(delta.x() * self._dpr)),
                                int(round(delta.y() * self._dpr)))
        ev.accept()

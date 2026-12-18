"""Window discovery for the picker: enumerate top-level windows with enough
metadata to recognise a game window (process, title, class, client rect).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

from . import win_utils

user32 = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

# shells, hidden host windows and the like are never the game
SKIP_CLASSES = {"progman", "workerw", "shell_traywnd", "windows.ui.core.corewindow",
                "windows.ui.composition.desktopwindowcontentbridge"}
SKIP_PROCESSES = {"textinputhost.exe", "searchhost.exe", "shellexperiencehost.exe",
                  "startmenuexperiencehost.exe"}
SKIP_TITLES = {"program manager", "microsoft text input application"}


def list_windows(min_w: int = 200, min_h: int = 120, include_self: bool = False):
    """Visible, titled, reasonably sized top-level windows, game-likes first."""
    out = []
    self_pid = ctypes.windll.kernel32.GetCurrentProcessId()

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = win_utils._title(hwnd)
        if not title:
            return True
        pid = win_utils.window_pid(hwnd)
        if pid == self_pid and not include_self:
            return True  # our own Qt windows (self test passes include_self=True)
        r = win_utils.client_rect(hwnd)
        if not r or r[2] < min_w or r[3] < min_h:
            return True
        cls = win_utils.class_name(hwnd)
        proc = win_utils.process_name(pid)
        if cls.lower() in SKIP_CLASSES or proc.lower() in SKIP_PROCESSES:
            return True
        if title.strip().lower() in SKIP_TITLES:
            return True
        out.append({
            "hwnd": int(hwnd),
            "title": title,
            "class": cls,
            "pid": pid,
            "process": proc,
            "client": [int(v) for v in r],
            "minimized": bool(win_utils.is_minimized(hwnd)),
        })
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    # biggest first: the game window is usually by far the largest one
    out.sort(key=lambda w: -(w["client"][2] * w["client"][3]))
    return out


def describe(hwnd):
    """(hwnd, title, (x, y, w, h)) or None."""
    if not win_utils.is_window(hwnd):
        return None
    return (int(hwnd), win_utils._title(hwnd), win_utils.client_rect(hwnd))


def find(title_contains="", process="", min_w=640, min_h=400):
    win = win_utils.pick_window(title_contains or "", process=process or None,
                                min_w=min_w, min_h=min_h)
    if not win:
        return None
    hwnd, title, rect = win
    return {"hwnd": int(hwnd), "title": title, "client": [int(v) for v in rect],
            "process": win_utils.process_name(win_utils.window_pid(hwnd))}


def to_front(hwnd):
    return bool(win_utils.bring_to_front(hwnd))


def is_foreground(hwnd):
    return bool(win_utils.is_foreground(hwnd))


def grab_box(box):
    """One-shot screen grab of (l, t, r, b) in screen pixels -> BGR ndarray."""
    from . import capture
    src = capture.Capture("auto")
    try:
        return src.grab(tuple(int(v) for v in box))
    finally:
        src.close()

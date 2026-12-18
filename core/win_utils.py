"""Win32 helpers: DPI awareness, window lookup, client rects."""
import ctypes
import os
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def set_dpi_aware() -> None:
    """Make win32 coords physical pixels so screenshots line up 1:1."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def _title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if not n:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def find_windows(title_contains: str):
    out = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @enum_proc
    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            title = _title(hwnd)
            if title and title_contains.lower() in title.lower():
                out.append((hwnd, title))
        return True

    user32.EnumWindows(cb, 0)
    return out


def client_rect(hwnd):
    """(x, y, w, h) of the client area in physical screen pixels."""
    rc = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    pt = POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return pt.x, pt.y, rc.right - rc.left, rc.bottom - rc.top


_BAD_CLASSES = {"consolewindowclass", "cascadia_hosting_window_class",
                "pseudoconsolewindow", "windowsterminal"}


def class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_pid(hwnd) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def process_name(pid: int) -> str:
    """Image file name (lower case) of a pid, "" when it cannot be read."""
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(1024)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        k.CloseHandle(h)


def pick_window(title_contains: str, process: str | None = None,
                min_w: int = 200, min_h: int = 200) -> tuple | None:
    """Best visible window for `title_contains`.

    Exact title beats a prefix, a prefix beats a substring; console/terminal
    windows and our own process are ignored (a terminal titled
    "flowers-subtrans" must not be mistaken for the game "FLOWERS").
    """
    needle = (title_contains or "").lower()
    me = os.getpid()
    best = None
    best_key = None
    for hwnd, title in find_windows(title_contains):
        low = title.strip().lower()
        if class_name(hwnd).lower() in _BAD_CLASSES or window_pid(hwnd) == me:
            continue
        minimized = is_minimized(hwnd)
        r = (window_rect(hwnd) if minimized else client_rect(hwnd))
        if not r:
            continue
        if not minimized and (r[2] < min_w or r[3] < min_h):
            continue
        if low == needle:
            rank = 3
        elif low.startswith(needle):
            rank = 2
        else:
            rank = 1
        want = (process or "").lower()
        by_proc = 1 if want and want in process_name(window_pid(hwnd)) else 0
        key = (by_proc, rank, 0 if minimized else 1, r[2] * r[3])
        if best_key is None or key > best_key:
            best_key = key
            best = (hwnd, title, client_rect(hwnd) or r)
    return best


def window_rect(hwnd):
    """(x, y, w, h) of the whole window (valid even while minimized)."""
    rc = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    return (rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top)


def is_window(hwnd) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def is_minimized(hwnd) -> bool:
    return bool(user32.IsIconic(hwnd))


def make_click_through(top_hwnd) -> None:
    ex = user32.GetWindowLongW(top_hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(top_hwnd, GWL_EXSTYLE,
                          ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)


def foreground_hwnd():
    return user32.GetForegroundWindow()


def foreground_title() -> str:
    return _title(foreground_hwnd())


def is_foreground(hwnd) -> bool:
    """True when hwnd (or one of its popups/child windows) has focus."""
    fg = foreground_hwnd()
    if not fg:
        return False
    if fg == hwnd:
        return True
    # popups owned by the game (e.g. a modal settings dialog) also count
    root = user32.GetAncestor(fg, 3)  # GA_ROOT
    return root == hwnd


def bring_to_front(hwnd) -> bool:
    """Try to activate the window; returns whether it ended up in the foreground."""
    if is_minimized(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # games react to a plain SetForegroundWindow by staying iconic;
        # SwitchToThisWindow is what actually un-minimises them
        user32.SwitchToThisWindow(hwnd, True)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    return is_foreground(hwnd)


def window_at_point(x, y) -> int:
    """Root window that owns the pixel (x, y) - click-through windows skipped."""
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    h = user32.WindowFromPoint(POINT(int(x), int(y)))
    if not h:
        return 0
    root = user32.GetAncestor(h, 2)  # GA_ROOT
    return root or h


def covers_point(hwnd, x, y) -> bool:
    """True when `hwnd` is the window actually visible at that screen point.

    Screen capture sees whatever is on top, so the foreground check alone is not
    enough: a topmost window (or a window that grabbed focus back) can sit above
    the game while the game still reports itself as foreground.
    """
    return window_at_point(x, y) == hwnd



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

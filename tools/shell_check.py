"""只读检查：explorer.exe 是否在跑、桌面/任务栏窗口是否还在、shell 是否响应。

不结束任何进程，不发送任何会改变状态的消息。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.windll.user32

TH32CS_SNAPPROCESS = 0x00000002


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def processes_named(name: str):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == -1:
        return []
    pe = PROCESSENTRY32W()
    pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    out = []
    ok = k32.Process32FirstW(snap, ctypes.byref(pe))
    while ok:
        if pe.szExeFile.lower() == name.lower():
            out.append((int(pe.th32ProcessID), int(pe.th32ParentProcessID), int(pe.cntThreads)))
        ok = k32.Process32NextW(snap, ctypes.byref(pe))
    k32.CloseHandle(snap)
    return out


WM_NULL = 0x0000
SMTO_ABORTIFHUNG = 0x0002


def window_state(cls_name: str):
    hwnd = u32.FindWindowW(cls_name, None)
    if not hwnd:
        return None
    resp = ctypes.c_ulong(0)
    r = u32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, 1500,
                                ctypes.byref(resp))
    return {"hwnd": hwnd, "visible": bool(u32.IsWindowVisible(hwnd)), "responsive": bool(r)}


def main() -> int:
    exps = processes_named("explorer.exe")
    print(f"explorer.exe 进程: {len(exps)} 个")
    for pid, ppid, threads in exps:
        print(f"  pid={pid} parent={ppid} threads={threads}")

    checks = {
        "Progman（桌面图标层）": "Progman",
        "WorkerW（壁纸层）": "WorkerW",
        "Shell_TrayWnd（任务栏）": "Shell_TrayWnd",
        "TrayNotifyWnd（托盘区）": "TrayNotifyWnd",
    }
    print("shell 窗口:")
    for label, cls in checks.items():
        st = window_state(cls)
        if st is None:
            print(f"  {label}: 不存在")
        else:
            print(f"  {label}: hwnd={st['hwnd']} visible={st['visible']} "
                  f"responsive={st['responsive']}")

    desk_hwnd = u32.GetDesktopWindow()
    print(f"桌面窗口 GetDesktopWindow: {desk_hwnd}")
    sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
    print(f"屏幕: {sw}x{sh}")
    print("结论:", "explorer 在" if exps else "explorer 不在")
    return 0


if __name__ == "__main__":
    sys.exit(main())

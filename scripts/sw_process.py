"""@brief 只读枚举 SolidWorks PID 与可识别版本；无需新增依赖或守护进程。"""
import ctypes
from ctypes import wintypes
import os


def solidworks_processes():
    """@brief 返回 PID→年份；枚举失败返回 None，避免猜测进程所有权。"""
    if os.name != "nt":
        return None

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD),
            ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
            ("name", wintypes.WCHAR * 260)]

    api = ctypes.windll.kernel32
    api.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    api.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    api.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    api.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    snapshot = api.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        return None
    result = {}
    entry = Entry()
    entry.dwSize = ctypes.sizeof(Entry)
    try:
        valid = api.Process32FirstW(snapshot, ctypes.byref(entry))
        if not valid:
            return None
        while valid:
            if entry.name.casefold() == "sldworks.exe":
                year = None
                handle = api.OpenProcess(0x1000, False, entry.pid)
                if handle:
                    try:
                        buffer = ctypes.create_unicode_buffer(32768)
                        size = wintypes.DWORD(len(buffer))
                        if api.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                            import win32api
                            version = win32api.GetFileVersionInfo(buffer.value, "\\")
                            major = version["FileVersionMS"] >> 16
                            year = major if 2000 <= major <= 2035 else major + 1992 if 18 <= major <= 43 else None
                    except Exception:
                        pass
                    finally:
                        api.CloseHandle(handle)
                result[int(entry.pid)] = year
            valid = api.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        api.CloseHandle(snapshot)
    return result


def inspect_solidworks_windows(processes=None):
    """Inspect top-level windows and modal dialogs for running SLDWORKS.exe PIDs.

    Returns ``{pid: {"year": int|None, "has_visible_window": bool,
    "window_titles": [str], "modal_dialogs": [str]}}`` on Windows, or ``{}`` elsewhere.
    """
    if os.name != "nt":
        return {}
    procs = solidworks_processes() if processes is None else processes
    if not procs:
        return {}

    info = {
        int(pid): {
            "year": year,
            "has_visible_window": False,
            "window_titles": [],
            "modal_dialogs": [],
        }
        for pid, year in procs.items()
    }

    user32 = ctypes.windll.user32
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    def _callback(hwnd, _lparam):
        pid_val = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid_int = int(pid_val.value)
        if pid_int not in info:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls_name = cls_buf.value

        title_len = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if title_len > 0:
            title_buf = ctypes.create_unicode_buffer(title_len + 1)
            user32.GetWindowTextW(hwnd, title_buf, title_len + 1)
            title = title_buf.value.strip()

        entry = info[pid_int]
        entry["has_visible_window"] = True
        if title:
            entry["window_titles"].append(title)
        if cls_name == "#32770":
            entry["modal_dialogs"].append(title or "<untitled dialog>")
        return True

    user32.EnumWindows(EnumWindowsProc(_callback), 0)
    return info


def find_zombie_solidworks_pids(processes=None):
    """Return SLDWORKS.exe PIDs that have no visible top-level window."""
    windows = inspect_solidworks_windows(processes=processes)
    return [pid for pid, meta in windows.items() if not meta.get("has_visible_window")]


def detect_solidworks_modal_dialogs(pid=None):
    """Return list of ``{"pid": int, "title": str}`` for visible #32770 modal dialogs."""
    windows = inspect_solidworks_windows()
    dialogs = []
    for proc_pid, meta in windows.items():
        if pid is not None and int(proc_pid) != int(pid):
            continue
        for title in meta.get("modal_dialogs", []):
            dialogs.append({"pid": proc_pid, "title": title})
    return dialogs


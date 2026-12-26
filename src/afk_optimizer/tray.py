"""
Zero-dependency Win32 System Tray controller & balloon notifications.

Runs a tiny hidden Win32 message-only window on a daemon thread using
`Shell_NotifyIconW`. Provides:
  - Tooltip updates (AFK status & GPU temperature)
  - Right-click context menu (Open, Toggle AFK, Abort Shutdown, Exit)
  - Native Windows tray balloon notifications (`NIF_INFO`)
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading
from typing import Callable, Optional

from .theme import get_app_icon_path


WM_DESTROY = 0x0002
WM_NULL = 0x0000
WM_USER = 0x0400
WM_APP_TRAY = WM_USER + 20
WM_LBUTTONDBLCLK = 0x0203
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

NIIF_NONE = 0x00000000
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
NIIF_ERROR = 0x00000003

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040
IDI_APPLICATION = 32512

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
TPM_RIGHTBUTTON = 0x0002

CMD_OPEN = 1001
CMD_TOGGLE_AFK = 1002
CMD_ABORT_SHUTDOWN = 1003
CMD_EXIT = 1004


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", _GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.DefWindowProcW.restype = ctypes.c_ssize_t
_shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
_shell32.Shell_NotifyIconW.restype = wintypes.BOOL
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE
_user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
_user32.LoadImageW.restype = wintypes.HANDLE
_user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
_user32.LoadIconW.restype = wintypes.HICON
_user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
_user32.RegisterClassW.restype = wintypes.ATOM
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.DestroyWindow.restype = wintypes.BOOL
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostMessageW.restype = wintypes.BOOL
_user32.PostQuitMessage.argtypes = [ctypes.c_int]
_user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.GetMessageW.restype = wintypes.BOOL
_user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.CreatePopupMenu.restype = wintypes.HMENU
_user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
_user32.DestroyMenu.argtypes = [wintypes.HMENU]
_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p
]
_user32.TrackPopupMenu.restype = wintypes.BOOL


class SystemTrayController:
    """Thread-safe Win32 System Tray icon controller."""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_toggle_afk: Callable[[], None],
        on_abort_shutdown: Callable[[], None],
        on_exit: Callable[[], None],
        is_afk_active: Callable[[], bool],
        is_shutdown_pending: Callable[[], bool],
        tooltip: str = "Taskbar Hero AFK Optimizer",
    ) -> None:
        self._on_open = on_open
        self._on_toggle_afk = on_toggle_afk
        self._on_abort_shutdown = on_abort_shutdown
        self._on_exit = on_exit
        self._is_afk_active = is_afk_active
        self._is_shutdown_pending = is_shutdown_pending
        self._tooltip = tooltip[:127]

        self._hwnd: Optional[int] = None
        self._hicon: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._started = False
        self._stopped = False
        self._wndproc_ref: Optional[WNDPROC] = None
        self._class_name = f"TBH_AFK_Tray_{id(self)}"
        self._icon_id = 1

    @property
    def is_running(self) -> bool:
        return bool(self._started and not self._stopped and self._hwnd)

    def start(self, timeout: float = 2.0) -> bool:
        if self._started:
            return self.is_running
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return self.is_running

    def _load_icon(self) -> Optional[int]:
        ico_path = get_app_icon_path()
        if ico_path is not None:
            handle = _user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if handle:
                return int(handle)
        fallback = _user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
        return int(fallback) if fallback else None

    def _make_nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd or 0
        nid.uID = self._icon_id
        nid.uFlags = flags
        nid.uCallbackMessage = WM_APP_TRAY
        if self._hicon:
            nid.hIcon = self._hicon
        nid.szTip = self._tooltip[:127]
        return nid

    def _show_context_menu(self) -> None:
        if not self._hwnd:
            return
        menu = _user32.CreatePopupMenu()
        if not menu:
            return
        try:
            _user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "Mở Taskbar Hero AFK Optimizer")
            afk_label = "Quay về trạng thái ban đầu" if self._is_afk_active() else "Bật chế độ treo máy"
            _user32.AppendMenuW(menu, MF_STRING, CMD_TOGGLE_AFK, afk_label)
            if self._is_shutdown_pending():
                _user32.AppendMenuW(menu, MF_STRING, CMD_ABORT_SHUTDOWN, "Hủy tắt máy")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, "Thoát hẳn")

            pt = wintypes.POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            _user32.SetForegroundWindow(self._hwnd)
            cmd = _user32.TrackPopupMenu(
                menu,
                TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
                pt.x,
                pt.y,
                0,
                self._hwnd,
                None,
            )
            _user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)

            if cmd == CMD_OPEN:
                self._on_open()
            elif cmd == CMD_TOGGLE_AFK:
                self._on_toggle_afk()
            elif cmd == CMD_ABORT_SHUTDOWN:
                self._on_abort_shutdown()
            elif cmd == CMD_EXIT:
                self._on_exit()
        finally:
            _user32.DestroyMenu(menu)

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_APP_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONDBLCLK, WM_LBUTTONUP):
                self._on_open()
            elif event == WM_RBUTTONUP:
                self._show_context_menu()
            return 0
        if msg == WM_DESTROY:
            _user32.PostQuitMessage(0)
            return 0
        return int(_user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def _run_loop(self) -> None:
        hinst = _kernel32.GetModuleHandleW(None)
        self._wndproc_ref = WNDPROC(self._wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name
        _user32.RegisterClassW(ctypes.byref(wc))

        hwnd = _user32.CreateWindowExW(0, self._class_name, self._class_name, 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            self._ready.set()
            return

        self._hwnd = int(hwnd)
        self._hicon = self._load_icon()
        nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        ok = bool(_shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self._started = ok
        self._ready.set()
        if not ok:
            _user32.DestroyWindow(self._hwnd)
            self._hwnd = None
            return

        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

        if self._hwnd:
            rm_nid = self._make_nid(0)
            _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(rm_nid))
            self._hwnd = None

    def update_tooltip(self, text: str) -> None:
        clean = (text or "Taskbar Hero AFK Optimizer")[:127]
        if clean == self._tooltip and self.is_running:
            return
        self._tooltip = clean
        if not self.is_running:
            return
        nid = self._make_nid(NIF_TIP)
        _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def notify(self, title: str, message: str, severity: str = "info") -> bool:
        if not self.is_running:
            return False
        nid = self._make_nid(NIF_INFO)
        nid.szInfoTitle = (title or "Taskbar Hero AFK Optimizer")[:63]
        nid.szInfo = (message or "")[:255]
        if severity == "warning":
            nid.dwInfoFlags = NIIF_WARNING
        elif severity == "error":
            nid.dwInfoFlags = NIIF_ERROR
        elif severity == "none":
            nid.dwInfoFlags = NIIF_NONE
        else:
            nid.dwInfoFlags = NIIF_INFO
        return bool(_shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._hwnd:
            nid = self._make_nid(0)
            _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            _user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
            _user32.DestroyWindow(self._hwnd)
            self._hwnd = None

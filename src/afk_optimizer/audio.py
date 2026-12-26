"""
Zero-dependency Windows Core Audio COM wrappers for exact mute & restore.

Supports:
  - Per-process audio session muting via WASAPI (`IAudioSessionManager2` +
    `IAudioSessionControl2` + `ISimpleAudioVolume`)
  - System master endpoint muting (`IAudioEndpointVolume`)
  - Atomic snapshot & exact restoration of pre-AFK mute state.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from typing import Any, Iterator, Optional


COINIT_MULTITHREADED = 0x0
CLSCTX_ALL = 23
S_OK = 0
S_FALSE = 1
RPC_E_CHANGED_MODE = -2147417850
E_RENDER = 0
E_MULTIMEDIA = 1


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_string(cls, text: str) -> "GUID":
        cleaned = text.strip().strip("{}").replace("-", "")
        d1 = int(cleaned[0:8], 16)
        d2 = int(cleaned[8:12], 16)
        d3 = int(cleaned[12:16], 16)
        d4 = (ctypes.c_ubyte * 8)(*[int(cleaned[16 + i * 2 : 18 + i * 2], 16) for i in range(8)])
        return cls(d1, d2, d3, d4)


CLSID_MMDeviceEnumerator = GUID.from_string("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = GUID.from_string("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioEndpointVolume = GUID.from_string("5CDF2C82-841E-4546-9722-0CF74078229A")
IID_IAudioSessionManager2 = GUID.from_string("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = GUID.from_string("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
IID_ISimpleAudioVolume = GUID.from_string("87CE5498-68D6-44E5-9215-6DA47EF883D8")

_ole32 = ctypes.WinDLL("ole32")
_ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_ole32.CoInitializeEx.restype = ctypes.c_long
_ole32.CoUninitialize.argtypes = []
_ole32.CoUninitialize.restype = None
_ole32.CoCreateInstance.argtypes = [
    ctypes.POINTER(GUID),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_void_p),
]
_ole32.CoCreateInstance.restype = ctypes.c_long


@contextmanager
def _com_context() -> Iterator[None]:
    hr = int(_ole32.CoInitializeEx(None, COINIT_MULTITHREADED))
    should_uninit = hr in (S_OK, S_FALSE)
    if not should_uninit and hr != RPC_E_CHANGED_MODE:
        raise OSError(f"CoInitializeEx thất bại (HRESULT=0x{hr & 0xFFFFFFFF:08X})")
    try:
        yield
    finally:
        if should_uninit:
            _ole32.CoUninitialize()


def _vtable_fn(ptr: ctypes.c_void_p, slot: int, restype: Any, *argtypes: Any) -> Any:
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    func_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return func_type(vtable[slot])


def _com_release(ptr: Optional[ctypes.c_void_p]) -> None:
    if ptr and ptr.value:
        try:
            release = _vtable_fn(ptr, 2, wintypes.ULONG)
            release(ptr)
        except Exception:
            pass


def _com_qi(ptr: ctypes.c_void_p, iid: GUID) -> Optional[ctypes.c_void_p]:
    qi = _vtable_fn(ptr, 0, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
    out = ctypes.c_void_p()
    hr = qi(ptr, ctypes.byref(iid), ctypes.byref(out))
    if hr == S_OK and out.value:
        return out
    return None


def _get_default_render_device() -> Optional[ctypes.c_void_p]:
    enum_ptr = ctypes.c_void_p()
    hr = _ole32.CoCreateInstance(
        ctypes.byref(CLSID_MMDeviceEnumerator),
        None,
        CLSCTX_ALL,
        ctypes.byref(IID_IMMDeviceEnumerator),
        ctypes.byref(enum_ptr),
    )
    if hr != S_OK or not enum_ptr.value:
        return None
    try:
        dev_ptr = ctypes.c_void_p()
        get_def = _vtable_fn(
            enum_ptr, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
        )
        hr = get_def(enum_ptr, E_RENDER, E_MULTIMEDIA, ctypes.byref(dev_ptr))
        return dev_ptr if (hr == S_OK and dev_ptr.value) else None
    finally:
        _com_release(enum_ptr)


def _activate_interface(dev_ptr: ctypes.c_void_p, iid: GUID) -> Optional[ctypes.c_void_p]:
    out = ctypes.c_void_p()
    activate = _vtable_fn(
        dev_ptr,
        3,
        ctypes.c_long,
        ctypes.POINTER(GUID),
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    )
    hr = activate(dev_ptr, ctypes.byref(iid), CLSCTX_ALL, None, ctypes.byref(out))
    return out if (hr == S_OK and out.value) else None


def get_master_mute() -> Optional[bool]:
    """Read current Windows master render endpoint mute state (read-only)."""
    try:
        with _com_context():
            dev = _get_default_render_device()
            if not dev:
                return None
            try:
                ep = _activate_interface(dev, IID_IAudioEndpointVolume)
                if not ep:
                    return None
                try:
                    muted = wintypes.BOOL(False)
                    get_mute = _vtable_fn(ep, 15, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
                    if get_mute(ep, ctypes.byref(muted)) == S_OK:
                        return bool(muted.value)
                    return None
                finally:
                    _com_release(ep)
            finally:
                _com_release(dev)
    except Exception:
        return None


def _set_master_mute(mute: bool) -> Optional[bool]:
    """Set Windows master mute state and return previous mute state, or None on error."""
    with _com_context():
        dev = _get_default_render_device()
        if not dev:
            return None
        try:
            ep = _activate_interface(dev, IID_IAudioEndpointVolume)
            if not ep:
                return None
            try:
                prev = wintypes.BOOL(False)
                get_mute = _vtable_fn(ep, 15, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
                set_mute = _vtable_fn(ep, 14, ctypes.c_long, wintypes.BOOL, ctypes.c_void_p)
                if get_mute(ep, ctypes.byref(prev)) != S_OK:
                    return None
                if set_mute(ep, wintypes.BOOL(mute), None) != S_OK:
                    return None
                return bool(prev.value)
            finally:
                _com_release(ep)
        finally:
            _com_release(dev)


def _iter_and_update_process_sessions(
    target_map: dict[int, bool],
) -> dict[int, bool]:
    """
    For each audio render session whose PID is in `target_map`, snapshot its
    current mute state and apply the desired mute value from `target_map[pid]`.
    Returns {pid: previous_mute_state}.
    """
    previous: dict[int, bool] = {}
    if not target_map:
        return previous
    with _com_context():
        dev = _get_default_render_device()
        if not dev:
            return previous
        try:
            mgr = _activate_interface(dev, IID_IAudioSessionManager2)
            if not mgr:
                return previous
            try:
                ses_enum = ctypes.c_void_p()
                get_enum = _vtable_fn(mgr, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                if get_enum(mgr, ctypes.byref(ses_enum)) != S_OK or not ses_enum.value:
                    return previous
                try:
                    count = ctypes.c_int(0)
                    get_cnt = _vtable_fn(ses_enum, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
                    get_ses = _vtable_fn(ses_enum, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
                    if get_cnt(ses_enum, ctypes.byref(count)) != S_OK:
                        return previous

                    for i in range(int(count.value)):
                        ctrl = ctypes.c_void_p()
                        if get_ses(ses_enum, i, ctypes.byref(ctrl)) != S_OK or not ctrl.value:
                            continue
                        try:
                            ctrl2 = _com_qi(ctrl, IID_IAudioSessionControl2)
                            if not ctrl2:
                                continue
                            try:
                                pid = wintypes.DWORD(0)
                                get_pid = _vtable_fn(ctrl2, 14, ctypes.c_long, ctypes.POINTER(wintypes.DWORD))
                                if get_pid(ctrl2, ctypes.byref(pid)) != S_OK:
                                    continue
                                pid_int = int(pid.value)
                                if pid_int not in target_map:
                                    continue
                                vol = _com_qi(ctrl, IID_ISimpleAudioVolume)
                                if not vol:
                                    continue
                                try:
                                    prev_b = wintypes.BOOL(False)
                                    get_m = _vtable_fn(vol, 6, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
                                    set_m = _vtable_fn(vol, 5, ctypes.c_long, wintypes.BOOL, ctypes.c_void_p)
                                    if get_m(vol, ctypes.byref(prev_b)) == S_OK:
                                        if set_m(vol, wintypes.BOOL(target_map[pid_int]), None) == S_OK:
                                            previous[pid_int] = bool(prev_b.value)
                                finally:
                                    _com_release(vol)
                            finally:
                                _com_release(ctrl2)
                        finally:
                            _com_release(ctrl)
                finally:
                    _com_release(ses_enum)
            finally:
                _com_release(mgr)
        finally:
            _com_release(dev)
    return previous


def mute_master_audio() -> tuple[bool, Optional[dict[str, Any]], str]:
    """Mute the system default output device and return an atomic restore snapshot."""
    try:
        prev = _set_master_mute(True)
        if prev is None:
            return False, None, "Không thể tắt âm thanh toàn hệ thống qua Core Audio."
        snap = {"mode": "master", "prev_muted": bool(prev)}
        return True, snap, "Đã tắt âm thanh toàn hệ thống (đã lưu trạng thái gốc)."
    except Exception as exc:
        return False, None, f"Lỗi Core Audio khi tắt âm hệ thống: {exc}"


def mute_process_audio(pids: list[int]) -> tuple[bool, Optional[dict[str, Any]], str]:
    """Mute audio sessions belonging to `pids` and return an atomic restore snapshot."""
    targets = {int(p): True for p in pids if p}
    if not targets:
        return False, None, "Không có tiến trình game đang chạy để tắt âm thanh riêng."
    try:
        prev_map = _iter_and_update_process_sessions(targets)
        if not prev_map:
            return False, None, "Chưa thấy phiên âm thanh của game (sẽ tự tắt khi có âm thanh)."
        snap = {"mode": "app", "prev_sessions": {str(k): bool(v) for k, v in prev_map.items()}}
        return True, snap, f"Đã tắt âm thanh riêng của game (PID: {', '.join(str(k) for k in prev_map)})."
    except Exception as exc:
        return False, None, f"Lỗi Core Audio khi tắt âm game: {exc}"


def restore_audio_mute(snapshot: Optional[dict[str, Any]]) -> tuple[bool, str]:
    """Restore audio mute state to its exact pre-AFK snapshot."""
    if not snapshot:
        return True, "Không có trạng thái âm thanh cần khôi phục."
    mode = snapshot.get("mode")
    try:
        if mode == "master":
            prev = bool(snapshot.get("prev_muted", False))
            res = _set_master_mute(prev)
            if res is None:
                return False, "Không thể khôi phục âm thanh toàn hệ thống."
            return True, f"Đã khôi phục âm thanh toàn hệ thống ({'Tắt tiếng' if prev else 'Bật tiếng'})."
        if mode == "app":
            raw = snapshot.get("prev_sessions") or {}
            targets = {int(k): bool(v) for k, v in raw.items()}
            _iter_and_update_process_sessions(targets)
            return True, "Đã khôi phục âm thanh riêng của game về trạng thái gốc."
        return True, "Không có thay đổi âm thanh cần khôi phục."
    except Exception as exc:
        return False, f"Lỗi Core Audio khi khôi phục âm thanh: {exc}"

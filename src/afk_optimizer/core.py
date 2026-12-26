"""
Core optimization & exact state-restoration engine for Taskbar Hero AFK Optimizer.

Designed for Windows 10/11 laptops (including Intel Hybrid P/E-Core CPUs and
NVIDIA discrete GPUs) to keep temperatures, fan wear, and power consumption low
during long AFK sessions.

Safety Guarantees:
1. Never modifies the user's original Power Plan; clones it to a dedicated
   'TaskbarHero AFK' plan so Lid Close Action and AC Display Timeout remain untouched.
2. Saves an atomic snapshot (state_backup.json) BEFORE applying any change, and never
   overwrites an active backup if AFK Mode is already enabled.
3. Every change has an exact inverse restore step. Uses non-permanent flags where
   possible (e.g., ChangeDisplaySettingsW(..., 0), nvidia-smi -lgc) so even an
   unexpected reboot safely reverts hardware to factory defaults.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional


# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------

if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
    SRC_DIR = PROJECT_ROOT
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    SRC_DIR = PROJECT_ROOT / "src"

DATA_DIR = PROJECT_ROOT / "data"
CONFIG_FILE = DATA_DIR / "config.json"
BACKUP_FILE = DATA_DIR / "state_backup.json"
LOG_FILE = DATA_DIR / "afk_optimizer.log"

AFK_PLAN_NAME = "TaskbarHero AFK"

# Windows Power Management GUIDs
SUB_PROCESSOR = "54533251-82be-4824-96c1-47b60b740d00"
GUID_PERFBOOSTMODE = "be337238-0d82-4146-a960-4f3749d470c7"
GUID_PROCTHROTTLEMAX = "bc5038f7-23e0-4960-96da-33abaf5935ec"
GUID_PROCTHROTTLEMIN = "893dee8e-2bef-41e0-89c6-b55d0929964c"
GUID_PERFEPP = "36687f9e-e3a5-4dbf-b1dc-15eb381c6863"
GUID_PERFEPP1 = "36687f9e-e3a5-4dbf-b1dc-15eb381c6864"

# Process access & Win32 constants
PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

IDLE_PRIORITY_CLASS = 0x00000040
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
NORMAL_PRIORITY_CLASS = 0x00000020
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
HIGH_PRIORITY_CLASS = 0x00000080

PROCESS_POWER_THROTTLING_INFO = 4
PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

DM_DISPLAYFREQUENCY = 0x00400000
ENUM_CURRENT_SETTINGS = -1
DISP_CHANGE_SUCCESSFUL = 0
DISP_CHANGE_RESTART = 1

HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
SMTO_ABORTIFHUNG = 0x0002

VIDEO_TECH_LABELS = {
    0: "VGA",
    4: "DVI",
    5: "HDMI",
    10: "DisplayPort",
    11: "eDP",
    13: "UDI nội bộ",
    15: "Không dây",
    2147483648: "Màn hình tích hợp",
}
INTERNAL_VIDEO_TECHS = {11, 13, 2147483648}

LIVELY_STORE_AUMID = "12030rocksdanister.LivelyWallpaper_97hta09mmv6hy!App"

CREATE_NO_WINDOW = 0x08000000


# ---------------------------------------------------------------------------
# Win32 Structures & API Bindings (64-bit safe)
# ---------------------------------------------------------------------------

class SYSTEM_CPU_SET_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("Id", wintypes.DWORD),
        ("Group", wintypes.WORD),
        ("LogicalProcessorIndex", wintypes.BYTE),
        ("CoreIndex", wintypes.BYTE),
        ("LastLevelCacheIndex", wintypes.BYTE),
        ("NumaNodeIndex", wintypes.BYTE),
        ("EfficiencyClass", wintypes.BYTE),
        ("AllFlags", wintypes.BYTE),
        ("Reserved", wintypes.DWORD),
        ("AllocationTag", ctypes.c_uint64),
    ]


class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
    _fields_ = [
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    ]


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", wintypes.LONG),
        ("dmPositionY", wintypes.LONG),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
kernel32.GetPriorityClass.restype = wintypes.DWORD

kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.SetPriorityClass.restype = wintypes.BOOL

kernel32.GetProcessAffinityMask.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(ctypes.c_size_t),
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.GetProcessAffinityMask.restype = wintypes.BOOL

kernel32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
kernel32.SetProcessAffinityMask.restype = wintypes.BOOL

kernel32.SetProcessInformation.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
]
kernel32.SetProcessInformation.restype = wintypes.BOOL

kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
kernel32.SetThreadExecutionState.restype = wintypes.DWORD

kernel32.GetSystemCpuSetInformation.argtypes = [
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG),
    wintypes.HANDLE,
    wintypes.ULONG,
]
kernel32.GetSystemCpuSetInformation.restype = wintypes.BOOL

user32.EnumDisplaySettingsW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(DEVMODEW),
]
user32.EnumDisplaySettingsW.restype = wintypes.BOOL

user32.ChangeDisplaySettingsW.argtypes = [
    ctypes.POINTER(DEVMODEW),
    wintypes.DWORD,
]
user32.ChangeDisplaySettingsW.restype = wintypes.LONG

user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_size_t),
]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t


# ---------------------------------------------------------------------------
# Configuration Dataclass
# ---------------------------------------------------------------------------

@dataclass
class OptimizerConfig:
    target_process_name: str = "TaskBarHero.exe"

    # Layer 1: CPU Power Plan
    enable_cpu_power_plan: bool = True
    cpu_max_state_percent: int = 50  # 35 - 75% (Turbo Boost is disabled)

    # Layer 2: TaskBarHero Process (E-Cores + EcoQoS + Priority)
    enable_process_optimize: bool = True
    ecore_count: int = 4             # Number of E-cores assigned (2 - 8)
    enable_ecoqos: bool = True

    # Layer 3: GPU Clock Limit & Game FPS Cap (NVIDIA GPU)
    enable_gpu_clock_lock: bool = True
    gpu_min_clock_mhz: int = 180
    gpu_max_clock_mhz: int = 480     # 300 - 900 MHz
    game_fps_mode: str = "cap_30"    # "cap_30" (limit to 30 FPS) or "keep" (keep original FPS)
    target_game_fps: int = 30

    # Layer 4: Display (Refresh Rate + Brightness ONLY; NEVER touches AC display timeout!)
    display_profile_mode: str = "auto"   # "auto", "laptop", or "external"
    enable_refresh_rate_drop: bool = True
    target_refresh_rate_hz: int = 60
    enable_brightness_drop: bool = True
    target_brightness_percent: int = 5
    enable_external_standby_on_afk: bool = False  # Soft-standby external display without HPD disconnect

    # Layer 5: Background GPU Apps & Custom Apps
    enable_stop_lively: bool = True
    enable_stop_discord: bool = False
    enable_stop_edge: bool = False
    custom_background_apps: list[str] = field(default_factory=list)

    # Layer 5b: Audio Mute
    audio_mute_mode: str = "app"         # "none", "app", or "master"

    # Layer 6: Keep-Awake & 2-Tier Active Safety Guard
    enable_keep_awake: bool = True
    thermal_alert_temp_c: int = 72
    enable_thermal_emergency: bool = True
    thermal_emergency_temp_c: int = 82
    thermal_emergency_hold_sec: int = 20
    thermal_emergency_shutdown: bool = False
    enable_battery_guard: bool = True
    battery_guard_min_pct: int = 20

    # Layer 7: Scheduled Auto-Restore, Macro Stop & Safe Shutdown
    timer_mode: str = "countdown"       # "countdown" or "clock"
    timer_hours: int = 6
    timer_minutes: int = 0
    timer_clock_hour: int = 6
    timer_clock_minute: int = 30
    timer_shutdown_after_restore: bool = True
    timer_graceful_close_game: bool = True
    timer_shutdown_delay_sec: int = 30
    enable_stop_macro_on_restore: bool = True
    macro_exe_path: str = ""            # Path or executable name, e.g. tinytask.exe

    # Presets & UI Preferences
    preset_name: str = "custom"         # "day", "night", or "custom"
    minimize_to_tray_on_close: bool = True
    ui_theme: str = "dark"              # "dark" or "light"

    def save(self, path: Optional[Path] = None) -> None:
        _atomic_write_json(path or CONFIG_FILE, asdict(self))

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "OptimizerConfig":
        target = path or CONFIG_FILE
        if not target.exists():
            cfg = cls()
            cfg.save(target)
            return cfg
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            valid = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in data.items() if k in valid}
            return cls(**filtered)
        except Exception:
            return cls()


# ---------------------------------------------------------------------------
# Utility Helpers
# ---------------------------------------------------------------------------

def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin(
    module_args: Optional[list[str]] = None,
    script_path: Optional[str] = None,
    extra_args: Optional[list[str]] = None,
) -> bool:
    """Request UAC elevation to relaunch this package, frozen exe, or script as Administrator."""
    if getattr(sys, "frozen", False):
        args = extra_args or []
        param_str = " ".join(f'"{a}"' if " " in a else a for a in args)
        rc = shell32.ShellExecuteW(None, "runas", sys.executable, param_str, str(PROJECT_ROOT), 1)
        return rc > 32

    if module_args:
        # Ensure src/ is on sys.path even if PYTHONPATH is not preserved by UAC
        mod_name = "afk_optimizer"
        cli_argv = list(module_args)
        if len(cli_argv) >= 2 and cli_argv[0] == "-m":
            mod_name = cli_argv[1]
            cli_argv = cli_argv[2:]
        bootstrap = (
            f"import runpy, sys; "
            f"sys.path.insert(0, {str(SRC_DIR)!r}); "
            f"sys.argv = [{mod_name!r}, *{cli_argv!r}]; "
            f"runpy.run_module({mod_name!r}, run_name='__main__')"
        )
        param_str = f'-c "{bootstrap.replace(chr(34), chr(92) + chr(34))}"'
        exe = sys.executable
        if mod_name == "afk_optimizer":
            pyw = Path(sys.executable).with_name("pythonw.exe")
            if pyw.exists():
                exe = str(pyw)
        rc = shell32.ShellExecuteW(None, "runas", exe, param_str, str(PROJECT_ROOT), 1)
        return rc > 32

    target = script_path or os.path.abspath(sys.argv[0])
    args = [f'"{target}"']
    if extra_args:
        args.extend(f'"{a}"' if " " in a else a for a in extra_args)
    param_str = " ".join(args)
    rc = shell32.ShellExecuteW(None, "runas", sys.executable, param_str, str(PROJECT_ROOT), 1)
    return rc > 32


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _run_cmd(args: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return -1, "", f"Không tìm thấy lệnh: {args[0]}"
    except subprocess.TimeoutExpired:
        return -2, "", f"Hết thời gian thực thi: {' '.join(args)}"
    except Exception as exc:
        return -3, "", str(exc)


def _run_ps(script: str, timeout: int = 15) -> tuple[int, str, str]:
    return _run_cmd(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        timeout=timeout,
    )


def append_log(message: str) -> str:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass
    return line


def get_log_file_signature() -> tuple[int, int]:
    """Return (mtime_ns, size_bytes) of LOG_FILE for lightweight change detection."""
    try:
        st = LOG_FILE.stat()
        return int(st.st_mtime_ns), int(st.st_size)
    except OSError:
        return (0, 0)


def read_log_file(max_lines: int = 1000) -> str:
    """Read existing log history from LOG_FILE (up to the latest max_lines)."""
    try:
        if not LOG_FILE.exists():
            return ""
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        if max_lines > 0 and len(lines) > max_lines:
            lines = lines[-max_lines:]
        return "\n".join(lines) + ("\n" if lines else "")
    except Exception:
        return ""


def clear_log_file() -> None:
    """Truncate LOG_FILE cleanly."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        LOG_FILE.write_text("", encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Hardware & System Introspection
# ---------------------------------------------------------------------------

def get_cpu_topology() -> dict[str, list[int]]:
    """
    Query exact Intel Hybrid P-Core / E-Core logical processor indices via
    Win32 GetSystemCpuSetInformation.
    On Intel 12/13/14th gen Hybrid CPUs:
      EfficiencyClass == 0 -> E-Cores (power-efficient)
      EfficiencyClass > 0  -> P-Cores (performance)
    """
    needed = wintypes.ULONG(0)
    kernel32.GetSystemCpuSetInformation(None, 0, ctypes.byref(needed), None, 0)
    if needed.value == 0:
        total = os.cpu_count() or 4
        return {"e_cores": list(range(total)), "p_cores": [], "all": list(range(total))}

    buf = (ctypes.c_byte * needed.value)()
    ok = kernel32.GetSystemCpuSetInformation(buf, needed.value, ctypes.byref(needed), None, 0)
    if not ok:
        total = os.cpu_count() or 4
        return {"e_cores": list(range(total)), "p_cores": [], "all": list(range(total))}

    entries: list[tuple[int, int]] = []
    offset = 0
    while offset < needed.value:
        info = SYSTEM_CPU_SET_INFORMATION.from_buffer(buf, offset)
        if info.Size == 0:
            break
        if info.Type == 0:
            entries.append((int(info.LogicalProcessorIndex), int(info.EfficiencyClass)))
        offset += info.Size

    classes = sorted({eff for _, eff in entries})
    all_cpus = sorted(idx for idx, _ in entries)
    if len(classes) <= 1:
        return {"e_cores": all_cpus, "p_cores": [], "all": all_cpus}

    min_class = classes[0]
    e_cores = sorted(idx for idx, eff in entries if eff == min_class)
    p_cores = sorted(idx for idx, eff in entries if eff > min_class)
    return {"e_cores": e_cores, "p_cores": p_cores, "all": all_cpus}


def get_active_power_scheme() -> tuple[Optional[str], str]:
    rc, out, _ = _run_cmd(["powercfg", "/getactivescheme"])
    if rc != 0:
        return None, "Không rõ"
    m = re.search(r"([0-9a-fA-F-]{36})\s*\((.+?)\)", out)
    if m:
        return m.group(1).lower(), m.group(2).strip()
    m2 = re.search(r"([0-9a-fA-F-]{36})", out)
    return (m2.group(1).lower(), "Không rõ") if m2 else (None, "Không rõ")


def list_power_schemes() -> dict[str, str]:
    """Return mapping {guid_lower: friendly_name}."""
    rc, out, _ = _run_cmd(["powercfg", "/list"])
    schemes: dict[str, str] = {}
    if rc != 0:
        return schemes
    for line in out.splitlines():
        m = re.search(r"([0-9a-fA-F-]{36})\s*\((.+?)\)", line)
        if m:
            schemes[m.group(1).lower()] = m.group(2).strip()
    return schemes


def get_current_display_mode() -> Optional[dict[str, int]]:
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return None
    return {
        "width": int(dm.dmPelsWidth),
        "height": int(dm.dmPelsHeight),
        "refresh_rate": int(dm.dmDisplayFrequency),
        "bits_per_pel": int(dm.dmBitsPerPel),
    }


def get_supported_refresh_rates(width: int, height: int) -> list[int]:
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    rates: set[int] = set()
    idx = 0
    while user32.EnumDisplaySettingsW(None, idx, ctypes.byref(dm)):
        if int(dm.dmPelsWidth) == width and int(dm.dmPelsHeight) == height:
            rates.add(int(dm.dmDisplayFrequency))
        idx += 1
    return sorted(rates)


def set_display_refresh_rate(target_hz: int, prefer_highest_fallback: bool = False) -> tuple[bool, str]:
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return False, "Không đọc được chế độ màn hình hiện tại."

    current_hz = int(dm.dmDisplayFrequency)
    if current_hz == target_hz:
        return True, f"Màn hình đang ở {target_hz} Hz."

    supported = get_supported_refresh_rates(int(dm.dmPelsWidth), int(dm.dmPelsHeight))
    if target_hz not in supported:
        if not supported:
            return False, f"Không tìm thấy tần số quét hỗ trợ cho {dm.dmPelsWidth}x{dm.dmPelsHeight}."
        if prefer_highest_fallback:
            # Restoring after display changed (e.g. unplugged 240Hz external -> 180Hz laptop)
            target_hz = supported[-1]
        else:
            candidates = [r for r in supported if r >= target_hz]
            target_hz = candidates[0] if candidates else supported[0]

    dm.dmFields = DM_DISPLAYFREQUENCY
    dm.dmDisplayFrequency = target_hz
    # flags=0 => dynamic session change; auto-reverts to registry default on unexpected reboot!
    res = user32.ChangeDisplaySettingsW(ctypes.byref(dm), 0)
    if res in (DISP_CHANGE_SUCCESSFUL, DISP_CHANGE_RESTART):
        return True, f"Đã đổi tần số quét: {current_hz} Hz -> {target_hz} Hz."
    return False, f"ChangeDisplaySettingsW thất bại (mã lỗi {res})."


def parse_display_connections(tech_codes: list[int], brightness_available: bool = False) -> dict[str, Any]:
    """Classify active displays into internal_only, external_only, or dual."""
    internal_codes = [c for c in tech_codes if c in INTERNAL_VIDEO_TECHS]
    external_codes = [c for c in tech_codes if c not in INTERNAL_VIDEO_TECHS]

    has_internal = bool(internal_codes) or (brightness_available and not external_codes)
    has_external = bool(external_codes)
    ext_labels = [VIDEO_TECH_LABELS.get(c, "Màn rời") for c in external_codes]
    ext_conn = ext_labels[0] if ext_labels else ""
    external_is_dp = 10 in external_codes

    if has_external and has_internal:
        mode = "dual"
        label = f"Đa màn hình ({ext_conn})" if ext_conn else "Đa màn hình"
        conn = ext_conn or "eDP"
    elif has_external:
        mode = "external_only"
        label = f"Màn rời ({ext_conn})" if ext_conn else "Chỉ màn hình rời"
        conn = ext_conn or "External"
    elif has_internal:
        mode = "internal_only"
        label = "Màn hình laptop"
        conn = "eDP"
    else:
        mode = "unknown"
        label = "Không rõ"
        conn = ""

    return {
        "mode": mode,
        "label": label,
        "connection": conn,
        "has_internal": has_internal,
        "has_external": has_external,
        "external_is_dp": external_is_dp,
    }


def detect_display_profile() -> dict[str, Any]:
    """Detect whether system is currently using laptop panel, external monitor only, or dual displays."""
    ps = (
        "$p = Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorConnectionParams -ErrorAction SilentlyContinue "
        "| Where-Object { $_.Active -eq $true } | ForEach-Object { [int64]$_.VideoOutputTechnology }; "
        "$br = $null -ne (Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue | Select-Object -First 1); "
        "@{ techs = @($p); has_br = $br } | ConvertTo-Json -Compress"
    )
    rc, out, _ = _run_ps(ps, timeout=8)
    if rc == 0 and out:
        try:
            parsed = json.loads(out)
            raw_techs = parsed.get("techs", [])
            if isinstance(raw_techs, int):
                raw_techs = [raw_techs]
            techs = [int(t) for t in raw_techs if t is not None]
            return parse_display_connections(techs, bool(parsed.get("has_br")))
        except Exception:
            pass
    return parse_display_connections([], get_brightness() is not None)


def resolve_effective_display_mode(config_mode: str, detected: dict[str, Any]) -> str:
    """Resolve user setting ('auto', 'laptop', 'external') into effective mode."""
    if config_mode == "external":
        return "external_only"
    if config_mode == "laptop":
        return "internal_only"
    return str(detected.get("mode") or "internal_only")


def put_monitor_standby() -> tuple[bool, str]:
    """
    Put monitor(s) into soft standby via WM_SYSCOMMAND SC_MONITORPOWER=2 without
    modifying Windows AC display timeout (VIDEOIDLE) and without triggering
    DisplayPort/HDMI hardware disconnect (HPD).
    """
    result = ctypes.c_size_t(0)
    ok = user32.SendMessageTimeoutW(
        HWND_BROADCAST,
        WM_SYSCOMMAND,
        SC_MONITORPOWER,
        2,
        SMTO_ABORTIFHUNG,
        2000,
        ctypes.byref(result),
    )
    if ok:
        return True, "Đã đưa màn hình vào chế độ ngủ (Standby) mà không ngắt kết nối cổng hình."
    return False, "Không gửi được tín hiệu Standby cho màn hình."


def get_brightness() -> Optional[int]:
    rc, out, _ = _run_ps(
        "(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue | Select-Object -First 1).CurrentBrightness",
        timeout=8,
    )
    if rc == 0 and out.strip().isdigit():
        return int(out.strip())
    return None


def set_brightness(level: int) -> tuple[bool, str]:
    level = max(0, min(100, int(level)))
    rc, _, err = _run_ps(
        f"$m = Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | Select-Object -First 1; "
        f"Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{ Timeout = [uint32]1; Brightness = [byte]{level} }} | Out-Null",
        timeout=8,
    )
    if rc == 0:
        return True, f"Đã đặt độ sáng màn hình về {level}%."
    return False, f"Không đổi được độ sáng màn hình: {err}"


def find_processes_by_name(exe_name: str) -> list[dict[str, Any]]:
    """Return list of {'pid': int, 'name': str, 'path': str} matching exe_name (case-insensitive)."""
    stem = exe_name.lower().removesuffix(".exe")
    ps = (
        f"Get-CimInstance Win32_Process -Filter \"Name='{stem}.exe'\" -ErrorAction SilentlyContinue | "
        f"Select-Object ProcessId, Name, ExecutablePath | ConvertTo-Json -Compress"
    )
    rc, out, _ = _run_ps(ps, timeout=10)
    if rc != 0 or not out:
        return []
    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            parsed = [parsed]
        return [
            {
                "pid": int(p["ProcessId"]),
                "name": str(p.get("Name") or ""),
                "path": str(p.get("ExecutablePath") or ""),
            }
            for p in parsed
            if p.get("ProcessId") is not None
        ]
    except Exception:
        return []


def get_process_state(pid: int) -> Optional[dict[str, int]]:
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        prio = int(kernel32.GetPriorityClass(handle))
        proc_mask = ctypes.c_size_t(0)
        sys_mask = ctypes.c_size_t(0)
        ok = kernel32.GetProcessAffinityMask(handle, ctypes.byref(proc_mask), ctypes.byref(sys_mask))
        if not ok:
            return None
        return {
            "pid": pid,
            "priority_class": prio or NORMAL_PRIORITY_CLASS,
            "affinity_mask": int(proc_mask.value),
            "system_mask": int(sys_mask.value),
        }
    finally:
        kernel32.CloseHandle(handle)


def apply_process_optimization(
    pid: int,
    affinity_mask: int,
    priority_class: int,
    enable_ecoqos: bool,
) -> tuple[bool, str]:
    handle = kernel32.OpenProcess(PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        return False, f"Không mở được tiến trình PID {pid} (Win32 error {err})."
    try:
        notes: list[str] = []
        if affinity_mask > 0:
            if kernel32.SetProcessAffinityMask(handle, ctypes.c_size_t(affinity_mask)):
                notes.append(f"Affinity=0x{affinity_mask:X}")
            else:
                notes.append(f"Affinity thất bại (err {ctypes.get_last_error()})")

        if priority_class:
            if kernel32.SetPriorityClass(handle, priority_class):
                notes.append(f"Priority=0x{priority_class:X}")
            else:
                notes.append(f"Priority thất bại (err {ctypes.get_last_error()})")

        throttling = PROCESS_POWER_THROTTLING_STATE()
        throttling.Version = PROCESS_POWER_THROTTLING_CURRENT_VERSION
        throttling.ControlMask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        throttling.StateMask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED if enable_ecoqos else 0
        if kernel32.SetProcessInformation(
            handle,
            PROCESS_POWER_THROTTLING_INFO,
            ctypes.byref(throttling),
            ctypes.sizeof(throttling),
        ):
            notes.append("EcoQoS=ON" if enable_ecoqos else "EcoQoS=OFF")
        else:
            notes.append(f"EcoQoS lỗi ({ctypes.get_last_error()})")

        return True, f"PID {pid}: " + ", ".join(notes)
    finally:
        kernel32.CloseHandle(handle)


def set_keep_awake(enable: bool) -> bool:
    flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if enable else ES_CONTINUOUS
    res = kernel32.SetThreadExecutionState(flags)
    return res != 0


# ---------------------------------------------------------------------------
# Power Plan Layer (Preserves VIDEOIDLE & LIDACTION 100%)
# ---------------------------------------------------------------------------

def ensure_afk_power_plan(base_guid: str, max_cpu_percent: int) -> tuple[Optional[str], str]:
    """
    Create (or update) a dedicated 'TaskbarHero AFK' power scheme cloned from base_guid.
    Strictly preserves Turn off display (AC) and Close lid action from the base scheme.
    Modifies ONLY CPU processor power management parameters on the AFK plan.
    """
    max_cpu_percent = max(25, min(95, int(max_cpu_percent)))
    schemes = list_power_schemes()
    afk_guid: Optional[str] = None
    for guid, name in schemes.items():
        if name.strip().lower() == AFK_PLAN_NAME.lower():
            afk_guid = guid
            break

    if not afk_guid:
        rc, out, err = _run_cmd(["powercfg", "/duplicatescheme", base_guid])
        if rc != 0:
            return None, f"Không nhân bản được Power Plan: {err or out}"
        m = re.search(r"([0-9a-fA-F-]{36})", out)
        if not m:
            return None, f"Không đọc được GUID của Power Plan mới: {out}"
        afk_guid = m.group(1).lower()
        _run_cmd(["powercfg", "/changename", afk_guid, AFK_PLAN_NAME, "Dedicated low-power AFK plan for Taskbar Hero"])

    # Configure ONLY CPU settings (never touch SUB_VIDEO / VIDEOIDLE or SUB_BUTTONS / LIDACTION!)
    commands = [
        # Disable Turbo Boost (AC & DC)
        ["powercfg", "/setacvalueindex", afk_guid, SUB_PROCESSOR, GUID_PERFBOOSTMODE, "0"],
        ["powercfg", "/setdcvalueindex", afk_guid, SUB_PROCESSOR, GUID_PERFBOOSTMODE, "0"],
        # Cap Maximum Processor State
        ["powercfg", "/setacvalueindex", afk_guid, SUB_PROCESSOR, GUID_PROCTHROTTLEMAX, str(max_cpu_percent)],
        ["powercfg", "/setdcvalueindex", afk_guid, SUB_PROCESSOR, GUID_PROCTHROTTLEMAX, str(max_cpu_percent)],
        # Min Processor State = 5%
        ["powercfg", "/setacvalueindex", afk_guid, SUB_PROCESSOR, GUID_PROCTHROTTLEMIN, "5"],
        ["powercfg", "/setdcvalueindex", afk_guid, SUB_PROCESSOR, GUID_PROCTHROTTLEMIN, "5"],
        # Max Energy Performance Preference = 100 (most power-saving)
        ["powercfg", "/setacvalueindex", afk_guid, SUB_PROCESSOR, GUID_PERFEPP, "100"],
        ["powercfg", "/setdcvalueindex", afk_guid, SUB_PROCESSOR, GUID_PERFEPP, "100"],
        ["powercfg", "/setacvalueindex", afk_guid, SUB_PROCESSOR, GUID_PERFEPP1, "100"],
        ["powercfg", "/setdcvalueindex", afk_guid, SUB_PROCESSOR, GUID_PERFEPP1, "100"],
    ]
    for cmd in commands:
        _run_cmd(cmd)

    rc, out, err = _run_cmd(["powercfg", "/setactive", afk_guid])
    if rc != 0:
        return afk_guid, f"Không chuyển sang Power Plan AFK được: {err or out}"
    return afk_guid, f"Đã kích hoạt Power Plan '{AFK_PLAN_NAME}' (Tắt Turbo Boost, Max CPU={max_cpu_percent}%, giữ nguyên thời gian chờ màn hình & đóng nắp)."


def restore_power_plan(original_guid: str) -> tuple[bool, str]:
    rc, out, err = _run_cmd(["powercfg", "/setactive", original_guid])
    if rc == 0:
        _, name = get_active_power_scheme()
        return True, f"Đã khôi phục Power Plan gốc: {name} ({original_guid})."
    return False, f"Không khôi phục được Power Plan {original_guid}: {err or out}"


# ---------------------------------------------------------------------------
# GPU Layer (NVIDIA GPU)
# ---------------------------------------------------------------------------

def lock_gpu_clocks(min_mhz: int, max_mhz: int) -> tuple[bool, str]:
    min_mhz = max(180, int(min_mhz))
    max_mhz = max(min_mhz + 60, min(1500, int(max_mhz)))
    rc, out, err = _run_cmd(["nvidia-smi", "-lgc", f"{min_mhz},{max_mhz}"])
    if rc == 0:
        return True, f"Đã khóa xung GPU NVIDIA trong khoảng {min_mhz}–{max_mhz} MHz."
    return False, f"Không khóa được xung GPU (cần quyền Admin): {err or out}"


def reset_gpu_clocks() -> tuple[bool, str]:
    rc, out, err = _run_cmd(["nvidia-smi", "-rgc"])
    _run_cmd(["nvidia-smi", "-rmc"])  # Safety reset in case memory clocks were ever locked
    if rc == 0:
        return True, "Đã mở khóa xung GPU NVIDIA về mặc định hãng."
    return False, f"Không mở khóa được xung GPU: {err or out}"


# ---------------------------------------------------------------------------
# Per-Application FPS Limit via NVIDIA Driver Settings (nvapi64.dll DRS)
# ---------------------------------------------------------------------------

NVAPI_UNICODE_STRING_MAX = 2048
NVDRS_SETTING_ID_FRL_FPS = 0x10835002
NVDRS_SETTING_ID_FRL_BG_FPS = 0x10835004
NVDRS_DWORD_TYPE = 0


class _NVDRS_PROFILE_V1(ctypes.Structure):
    _fields_ = [
        ("version", wintypes.DWORD),
        ("profileName", wintypes.WCHAR * NVAPI_UNICODE_STRING_MAX),
        ("gpuSupport", wintypes.DWORD),
        ("isPredefined", wintypes.DWORD),
        ("numOfApps", wintypes.DWORD),
        ("numOfSettings", wintypes.DWORD),
    ]


class _NVDRS_APPLICATION_V1(ctypes.Structure):
    _fields_ = [
        ("version", wintypes.DWORD),
        ("isPredefined", wintypes.DWORD),
        ("appName", wintypes.WCHAR * NVAPI_UNICODE_STRING_MAX),
        ("userFriendlyName", wintypes.WCHAR * NVAPI_UNICODE_STRING_MAX),
        ("launcher", wintypes.WCHAR * NVAPI_UNICODE_STRING_MAX),
    ]


class _NVDRS_SETTING_UNION(ctypes.Union):
    _fields_ = [
        ("u32Value", wintypes.DWORD),
        ("wszValue", wintypes.WCHAR * NVAPI_UNICODE_STRING_MAX),
    ]


class _NVDRS_SETTING_V1(ctypes.Structure):
    _fields_ = [
        ("version", wintypes.DWORD),
        ("settingName", wintypes.WCHAR * NVAPI_UNICODE_STRING_MAX),
        ("settingId", wintypes.DWORD),
        ("settingType", ctypes.c_int),
        ("settingLocation", ctypes.c_int),
        ("isCurrentPredefined", wintypes.DWORD),
        ("isPredefinedValid", wintypes.DWORD),
        ("predefinedValue", _NVDRS_SETTING_UNION),
        ("currentValue", _NVDRS_SETTING_UNION),
    ]


def _nv_ver(struct_cls: type[ctypes.Structure], ver: int = 1) -> int:
    return ctypes.sizeof(struct_cls) | (ver << 16)


class _NvDrsClient:
    """Minimal safe wrapper around nvapi64.dll Driver Settings (DRS) API."""

    def __init__(self) -> None:
        self._dll = ctypes.WinDLL("nvapi64.dll")
        self._qi = self._dll.nvapi_QueryInterface
        self._qi.argtypes = [ctypes.c_uint32]
        self._qi.restype = ctypes.c_void_p

        init_fn = self._fn(0x0150E828, ctypes.c_int)
        if init_fn() != 0:
            raise OSError("NvAPI_Initialize thất bại.")

        self.create_session = self._fn(0x0694D52E, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
        self.destroy_session = self._fn(0xDAD9CFF8, ctypes.c_int, ctypes.c_void_p)
        self.load_settings = self._fn(0x375DBD6B, ctypes.c_int, ctypes.c_void_p)
        self.save_settings = self._fn(0xFCBC7E14, ctypes.c_int, ctypes.c_void_p)
        self.find_profile_by_name = self._fn(
            0x7E4A9A0B, ctypes.c_int, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)
        )
        self.find_app_by_name = self._fn(
            0xEEE566B2,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(_NVDRS_APPLICATION_V1),
        )
        self.create_profile = self._fn(
            0xCC176068,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.POINTER(_NVDRS_PROFILE_V1),
            ctypes.POINTER(ctypes.c_void_p),
        )
        self.create_app = self._fn(
            0x4347A9DE,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(_NVDRS_APPLICATION_V1),
        )
        self.get_setting = self._fn(
            0x73BF8338,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_NVDRS_SETTING_V1),
        )
        self.set_setting = self._fn(
            0x577DD202,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(_NVDRS_SETTING_V1),
        )
        self.delete_setting = self._fn(
            0xE4A26362, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD
        )

    def _fn(self, fid: int, restype: Any, *argtypes: Any) -> Any:
        addr = self._qi(fid)
        if not addr:
            raise OSError(f"Không tìm thấy NvAPI function 0x{fid:08X}.")
        return ctypes.CFUNCTYPE(restype, *argtypes)(addr)


def apply_game_fps_limit(exe_name: str, target_fps: int) -> tuple[bool, Optional[dict[str, Any]], str]:
    """
    Cap per-application Max Frame Rate & Background Max Frame Rate for exe_name
    via NVIDIA DRS. Returns (ok, snapshot_for_restore, status_message).
    """
    target_fps = max(15, min(240, int(target_fps)))
    exe_lower = exe_name.strip().lower()
    profile_name = "TaskBarHero"

    try:
        drs = _NvDrsClient()
    except Exception as exc:
        return False, None, f"Không khả dụng NVIDIA DRS để giới hạn FPS ({exc})."

    sess = ctypes.c_void_p()
    if drs.create_session(ctypes.byref(sess)) != 0:
        return False, None, "Không tạo được phiên NVIDIA DRS."

    try:
        if drs.load_settings(sess) != 0:
            return False, None, "Không đọc được cấu hình NVIDIA DRS."

        h_prof = ctypes.c_void_p()
        app_info = _NVDRS_APPLICATION_V1()
        app_info.version = _nv_ver(_NVDRS_APPLICATION_V1, 1)

        rc_find = drs.find_app_by_name(sess, exe_lower, ctypes.byref(h_prof), ctypes.byref(app_info))
        if rc_find != 0:
            rc_p = drs.find_profile_by_name(sess, profile_name, ctypes.byref(h_prof))
            if rc_p != 0:
                new_prof = _NVDRS_PROFILE_V1()
                new_prof.version = _nv_ver(_NVDRS_PROFILE_V1, 1)
                new_prof.profileName = profile_name
                if drs.create_profile(sess, ctypes.byref(new_prof), ctypes.byref(h_prof)) != 0:
                    return False, None, "Không tạo được NVIDIA profile cho TaskBarHero."

            new_app = _NVDRS_APPLICATION_V1()
            new_app.version = _nv_ver(_NVDRS_APPLICATION_V1, 1)
            new_app.appName = exe_lower
            new_app.userFriendlyName = exe_name
            rc_add = drs.create_app(sess, h_prof, ctypes.byref(new_app))
            if rc_add not in (0, -163):  # -163 = already exists
                return False, None, f"Không gắn được {exe_name} vào NVIDIA profile (mã {rc_add})."

        # Snapshot original FRL_FPS and FRL_BACKGROUND_FPS before modifying
        snapshot: dict[str, Any] = {"exe_name": exe_lower, "prev_settings": {}}
        for sid in (NVDRS_SETTING_ID_FRL_FPS, NVDRS_SETTING_ID_FRL_BG_FPS):
            cur = _NVDRS_SETTING_V1()
            cur.version = _nv_ver(_NVDRS_SETTING_V1, 1)
            if drs.get_setting(sess, h_prof, sid, ctypes.byref(cur)) == 0 and cur.isCurrentPredefined == 0:
                snapshot["prev_settings"][str(sid)] = int(cur.currentValue.u32Value)
            else:
                snapshot["prev_settings"][str(sid)] = None

        # Apply target FPS to both foreground and background limits
        for sid in (NVDRS_SETTING_ID_FRL_FPS, NVDRS_SETTING_ID_FRL_BG_FPS):
            setting = _NVDRS_SETTING_V1()
            setting.version = _nv_ver(_NVDRS_SETTING_V1, 1)
            setting.settingId = sid
            setting.settingType = NVDRS_DWORD_TYPE
            setting.currentValue.u32Value = target_fps
            rc_set = drs.set_setting(sess, h_prof, ctypes.byref(setting))
            if rc_set != 0:
                return False, None, f"Không đặt được giới hạn {target_fps} FPS (mã {rc_set})."

        rc_save = drs.save_settings(sess)
        if rc_save != 0:
            return False, None, f"Không lưu được NVIDIA DRS (mã {rc_save})."

        return True, snapshot, f"Đã giới hạn {exe_name} tối đa {target_fps} FPS (NVIDIA Profile)."
    finally:
        drs.destroy_session(sess)


def restore_game_fps_limit(snapshot: Optional[dict[str, Any]]) -> tuple[bool, str]:
    """Restore TaskBarHero.exe FPS limit to its exact pre-AFK NVIDIA DRS state."""
    if not snapshot:
        return True, "Không có thay đổi giới hạn FPS cần khôi phục."

    exe_lower = str(snapshot.get("exe_name") or "taskbarhero.exe")
    prev_settings = snapshot.get("prev_settings") or {}

    try:
        drs = _NvDrsClient()
    except Exception as exc:
        return False, f"Không mở được NVIDIA DRS để khôi phục FPS ({exc})."

    sess = ctypes.c_void_p()
    if drs.create_session(ctypes.byref(sess)) != 0:
        return False, "Không tạo được phiên NVIDIA DRS để khôi phục FPS."

    try:
        if drs.load_settings(sess) != 0:
            return False, "Không đọc được NVIDIA DRS để khôi phục FPS."

        h_prof = ctypes.c_void_p()
        app_info = _NVDRS_APPLICATION_V1()
        app_info.version = _nv_ver(_NVDRS_APPLICATION_V1, 1)
        if drs.find_app_by_name(sess, exe_lower, ctypes.byref(h_prof), ctypes.byref(app_info)) != 0:
            return True, "Không tìm thấy NVIDIA profile của game (đã ở mặc định)."

        for sid_str, prev_val in prev_settings.items():
            sid = int(sid_str)
            if prev_val is None:
                drs.delete_setting(sess, h_prof, sid)
            else:
                setting = _NVDRS_SETTING_V1()
                setting.version = _nv_ver(_NVDRS_SETTING_V1, 1)
                setting.settingId = sid
                setting.settingType = NVDRS_DWORD_TYPE
                setting.currentValue.u32Value = int(prev_val)
                drs.set_setting(sess, h_prof, ctypes.byref(setting))

        rc_save = drs.save_settings(sess)
        if rc_save != 0:
            return False, f"Không lưu được khôi phục FPS NVIDIA DRS (mã {rc_save})."
        return True, "Đã khôi phục giới hạn FPS của TaskBarHero về trạng thái gốc."
    finally:
        drs.destroy_session(sess)


# ---------------------------------------------------------------------------
# Background GPU Apps Layer
# ---------------------------------------------------------------------------

def stop_background_app(app_key: str) -> Optional[dict[str, Any]]:
    """
    If the specified background app is currently running, cleanly stop it
    and return restore metadata. Returns None if not running.
    """
    if app_key == "lively":
        lively_procs = find_processes_by_name("Lively.exe")
        mpv_procs = find_processes_by_name("mpv.exe")
        if not lively_procs and not mpv_procs:
            return None
        _run_cmd(["taskkill", "/IM", "Lively.exe", "/T", "/F"])
        _run_cmd(["taskkill", "/IM", "mpv.exe", "/F"])
        return {
            "key": "lively",
            "label": "Lively Wallpaper",
            "launch_type": "store_aumid",
            "target": LIVELY_STORE_AUMID,
        }

    if app_key == "discord":
        procs = find_processes_by_name("Discord.exe")
        if not procs:
            return None
        exe_path = next((p["path"] for p in procs if p["path"]), "")
        _run_cmd(["taskkill", "/IM", "Discord.exe", "/F"])
        return {
            "key": "discord",
            "label": "Discord",
            "launch_type": "exe",
            "target": exe_path,
        }

    if app_key == "edge":
        procs = find_processes_by_name("msedge.exe")
        if not procs:
            return None
        exe_path = next((p["path"] for p in procs if p["path"]), "")
        _run_cmd(["taskkill", "/IM", "msedge.exe", "/F"])
        return {
            "key": "edge",
            "label": "Microsoft Edge",
            "launch_type": "exe",
            "target": exe_path,
        }

    return None


PROTECTED_PROCESS_NAMES: frozenset[str] = frozenset({
    "system",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "winlogon.exe",
    "explorer.exe",
    "dwm.exe",
    "taskmgr.exe",
    "taskbarhero.exe",
    "anydesk.exe",
    "teamviewer.exe",
    "teamviewer_service.exe",
    "rustdesk.exe",
    "mstsc.exe",
    "parsec.exe",
    "parsecd.exe",
    "sunshine.exe",
    "ultraviewer_desktop.exe",
})


def is_protected_process_name(name_or_path: str) -> bool:
    """Return True if process is critical OS/game/remote-desktop and must never be auto-closed."""
    name = Path((name_or_path or "").strip().strip('"')).name.lower()
    if name and not name.endswith(".exe") and name != "system":
        name += ".exe"
    return name in PROTECTED_PROCESS_NAMES


def stop_custom_background_app(exe_or_path: str) -> Optional[dict[str, Any]]:
    """Safely stop a user-configured background `.exe` and return metadata to relaunch it."""
    raw = (exe_or_path or "").strip().strip('"')
    if not raw or is_protected_process_name(raw):
        return None
    exe_name = Path(raw).name
    if not exe_name.lower().endswith(".exe"):
        exe_name += ".exe"
    procs = find_processes_by_name(exe_name)
    if not procs:
        return None
    exe_path = next((p["path"] for p in procs if p.get("path")), "")
    if not exe_path and ("\\" in raw or "/" in raw) and os.path.exists(raw):
        exe_path = raw
    _run_cmd(["taskkill", "/IM", exe_name, "/T", "/F"])
    return {
        "key": f"custom:{exe_name.lower()}",
        "label": exe_name,
        "launch_type": "exe",
        "target": exe_path,
    }


def restart_background_app(entry: dict[str, Any]) -> tuple[bool, str]:
    label = entry.get("label", entry.get("key", "App"))
    launch_type = entry.get("launch_type")
    target = entry.get("target", "")
    try:
        if launch_type == "store_aumid" and target:
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{target}"],
                creationflags=CREATE_NO_WINDOW,
            )
            return True, f"Đã mở lại {label}."
        if launch_type == "exe" and target and os.path.exists(target):
            subprocess.Popen([target], creationflags=CREATE_NO_WINDOW)
            return True, f"Đã mở lại {label}."
        return False, f"Không tìm thấy đường dẫn để mở lại {label}."
    except Exception as exc:
        return False, f"Lỗi khi mở lại {label}: {exc}"


# ---------------------------------------------------------------------------
# Macro Stop, Graceful Game Close & Safe Windows Shutdown
# ---------------------------------------------------------------------------

def stop_macro_process(macro_path_or_name: str, wait_seconds: int = 3) -> tuple[bool, str]:
    """
    Stop a running macro tool (e.g., tinytask.exe or full path to executable).
    Tries gentle close first; if still running (common during active playback loops),
    terminates it so it cannot interfere with restore or shutdown.
    """
    raw = (macro_path_or_name or "").strip().strip('"')
    if not raw:
        return False, "Chưa cấu hình đường dẫn/tên file app Macro."

    exe_name = Path(raw).name
    if not exe_name.lower().endswith(".exe"):
        exe_name += ".exe"

    procs = find_processes_by_name(exe_name)
    if not procs:
        return True, f"App Macro ({exe_name}) hiện không chạy."

    # Match exact executable path if a full path was provided and readable, else stop by name
    target_path_norm = os.path.normcase(os.path.normpath(raw)) if ("\\" in raw or "/" in raw) else ""
    matched_pids = [
        p["pid"]
        for p in procs
        if not target_path_norm
        or not p.get("path")
        or os.path.normcase(os.path.normpath(p["path"])) == target_path_norm
    ]
    if not matched_pids:
        return True, f"Không tìm thấy tiến trình Macro khớp đường dẫn ({exe_name})."

    # Attempt gentle close first
    for pid in matched_pids:
        _run_cmd(["taskkill", "/PID", str(pid)])

    deadline = time.monotonic() + max(1, int(wait_seconds))
    while time.monotonic() < deadline:
        remaining = {p["pid"] for p in find_processes_by_name(exe_name)}
        if not (remaining & set(matched_pids)):
            return True, f"Đã tắt app Macro ({exe_name}) thành công."
        time.sleep(0.3)

    # Force stop if still looping playback
    for pid in matched_pids:
        _run_cmd(["taskkill", "/PID", str(pid), "/T", "/F"])
    return True, f"Đã dừng hẳn app Macro ({exe_name}) để tránh thao tác nhầm."


def graceful_close_process(exe_name: str, wait_seconds: int = 10) -> tuple[bool, str]:
    """
    Send a gentle WM_CLOSE signal (taskkill WITHOUT /F) so the game can save
    progress cleanly and Steam can sync before Windows shuts down.
    """
    procs = find_processes_by_name(exe_name)
    if not procs:
        return True, f"{exe_name} không đang chạy."

    _run_cmd(["taskkill", "/IM", exe_name])
    deadline = time.monotonic() + max(2, int(wait_seconds))
    while time.monotonic() < deadline:
        if not find_processes_by_name(exe_name):
            return True, f"Đã đóng {exe_name} nhẹ nhàng để game lưu dữ liệu an toàn."
        time.sleep(0.5)

    return False, f"{exe_name} chưa tự thoát sau {wait_seconds}s (Windows sẽ gửi yêu cầu đóng an toàn khi tắt máy)."


def initiate_safe_shutdown(delay_seconds: int = 30) -> tuple[bool, str]:
    """
    Trigger a standard clean Windows shutdown (NO /f force flag) with a grace period
    so all apps and Steam Cloud can flush safely and the user can still cancel via shutdown /a.
    """
    delay = max(10, min(300, int(delay_seconds)))
    comment = f"Taskbar Hero AFK Optimizer: Da khoi phuc trang thai goc. May se tat an toan sau {delay} giay."
    rc, out, err = _run_cmd(["shutdown", "/s", "/t", str(delay), "/c", comment])
    if rc == 0:
        return True, f"Đã lên lịch tắt máy an toàn sau {delay} giây (có thể bấm 'Hủy tắt máy' để dừng)."
    return False, f"Không thể gửi lệnh tắt máy: {err or out}"


def abort_shutdown() -> tuple[bool, str]:
    """Cancel a pending Windows shutdown (shutdown /a)."""
    rc, out, err = _run_cmd(["shutdown", "/a"])
    if rc == 0:
        return True, "Đã hủy lệnh tắt máy thành công (shutdown /a)."
    return False, f"Không có lệnh tắt máy đang chờ hoặc không thể hủy: {err or out}"


# ---------------------------------------------------------------------------
# Live Telemetry Reader
# ---------------------------------------------------------------------------

def _parse_nv_float(raw: str) -> Optional[float]:
    s = (raw or "").strip()
    if not s or "n/a" in s.lower() or "not supported" in s.lower():
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_nv_int(raw: str) -> Optional[int]:
    val = _parse_nv_float(raw)
    return int(round(val)) if val is not None else None


def read_telemetry(target_process_name: str = "TaskBarHero.exe") -> dict[str, Any]:
    from . import sysinfo

    data: dict[str, Any] = {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "gpu_name": None,
        "gpu_driver": None,
        "gpu_temp_c": None,
        "gpu_power_w": None,
        "gpu_power_limit_w": None,
        "gpu_pstate": "N/A",
        "gpu_clock_mhz": None,
        "gpu_mem_clock_mhz": None,
        "gpu_util_pct": None,
        "gpu_mem_util_pct": None,
        "gpu_vram_used_mb": None,
        "gpu_vram_total_mb": None,
        "gpu_fan_pct": None,
        "gpu_pcie_gen": None,
        "gpu_pcie_width": None,
        "cpu_total_pct": None,
        "cpu_perf_pct": None,
        "cpu_clock_mhz": None,
        "cpu_temp_c": None,
        "ram_total_mb": None,
        "ram_used_mb": None,
        "ram_avail_mb": None,
        "ram_used_pct": None,
        "pagefile_total_mb": None,
        "pagefile_used_mb": None,
        "uptime_sec": None,
        "tbh_running": False,
        "tbh_pid": None,
        "tbh_ram_mb": None,
        "tbh_cpu_thread_pct": None,
        "tbh_priority": None,
        "tbh_affinity": None,
        "display_hz": None,
        "display_res": "N/A",
        "display_profile": None,
        "brightness_pct": None,
        "power_plan_name": "N/A",
        "battery_pct": None,
        "battery_full_mwh": None,
        "battery_design_mwh": None,
        "battery_health_pct": None,
        "battery_cycle_count": None,
        "battery_online": None,
        "battery_charging": None,
        "battery_discharging": None,
        "battery_rate_w": None,
        "battery_voltage_mv": None,
        "battery_life_sec": None,
        "battery_saver": False,
        "disks": [],
    }

    # 0. Ultra-fast Win32 metrics (zero subprocess overhead)
    try:
        mem = sysinfo.get_memory_status()
        data["ram_total_mb"] = mem["total_mb"]
        data["ram_used_mb"] = mem["used_mb"]
        data["ram_avail_mb"] = mem["avail_mb"]
        data["ram_used_pct"] = mem["used_pct"]
        data["pagefile_total_mb"] = mem["pagefile_total_mb"]
        data["pagefile_used_mb"] = mem["pagefile_used_mb"]
        data["uptime_sec"] = sysinfo.get_system_uptime_seconds()
        pwr = sysinfo.get_system_power_status()
        if pwr["ac_online"] is not None:
            data["battery_online"] = pwr["ac_online"]
        if pwr["battery_pct"] is not None:
            data["battery_pct"] = pwr["battery_pct"]
        data["battery_charging"] = pwr["battery_charging"]
        data["battery_life_sec"] = pwr["battery_life_sec"]
        data["battery_saver"] = pwr["battery_saver"]
        data["disks"] = sysinfo.get_logical_disks()
    except Exception:
        pass

    # 1. GPU telemetry (fast single nvidia-smi call)
    rc, out, _ = _run_cmd(
        [
            "nvidia-smi",
            "--query-gpu=temperature.gpu,power.draw,pstate,clocks.current.graphics,clocks.current.memory,utilization.gpu,memory.used,memory.total,name,driver_version,power.limit,utilization.memory,fan.speed,pcie.link.gen.current,pcie.link.width.current",
            "--format=csv,noheader,nounits",
        ],
        timeout=6,
    )
    if rc == 0 and out:
        parts = [p.strip() for p in out.splitlines()[0].split(",")]
        if len(parts) >= 8:
            data["gpu_temp_c"] = _parse_nv_int(parts[0])
            pw = _parse_nv_float(parts[1])
            data["gpu_power_w"] = round(pw, 1) if pw is not None else None
            data["gpu_pstate"] = parts[2]
            data["gpu_clock_mhz"] = _parse_nv_int(parts[3])
            data["gpu_mem_clock_mhz"] = _parse_nv_int(parts[4])
            data["gpu_util_pct"] = _parse_nv_int(parts[5])
            data["gpu_vram_used_mb"] = _parse_nv_int(parts[6])
            data["gpu_vram_total_mb"] = _parse_nv_int(parts[7])
        if len(parts) >= 15:
            data["gpu_name"] = parts[8] or None
            data["gpu_driver"] = parts[9] or None
            pl = _parse_nv_float(parts[10])
            data["gpu_power_limit_w"] = round(pl, 1) if pl is not None else None
            data["gpu_mem_util_pct"] = _parse_nv_int(parts[11])
            data["gpu_fan_pct"] = _parse_nv_int(parts[12])
            data["gpu_pcie_gen"] = _parse_nv_int(parts[13])
            data["gpu_pcie_width"] = _parse_nv_int(parts[14])

    # 2. Display mode & Power plan (pure Win32 + fast powercfg)
    dm = get_current_display_mode()
    if dm:
        data["display_hz"] = dm["refresh_rate"]
        data["display_res"] = f"{dm['width']}x{dm['height']}"
    _, plan_name = get_active_power_scheme()
    data["power_plan_name"] = plan_name

    # 3. Single batched PowerShell query for CPU%, TaskBarHero, Brightness, Battery & Thermal
    stem = target_process_name.removesuffix(".exe")
    ps = f"""
$res = @{{}}
$cpu = Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'" -ErrorAction SilentlyContinue
if ($cpu) {{
  $res.cpu_total_pct = [math]::Round([double]$cpu.PercentProcessorUtility, 1)
  $res.cpu_perf_pct = [math]::Round([double]$cpu.PercentProcessorPerformance, 1)
}}
$cpui = Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
if ($cpui) {{
  $res.cpu_clock_mhz = [int]$cpui.CurrentClockSpeed
}}
$tz = Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction SilentlyContinue | Select-Object -First 1
if ($tz -and $tz.CurrentTemperature -gt 2800) {{
  $res.cpu_temp_raw = [int]$tz.CurrentTemperature
}}
$p = Get-Process -Name '{stem}' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($p) {{
  $res.tbh_running = $true
  $res.tbh_pid = $p.Id
  $res.tbh_ram_mb = [math]::Round($p.WorkingSet64 / 1MB, 0)
}} else {{
  $res.tbh_running = $false
}}
$pp = Get-CimInstance Win32_PerfFormattedData_PerfProc_Process -Filter "Name='{stem}'" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($pp) {{
  $res.tbh_cpu_thread_pct = [math]::Round([double]$pp.PercentProcessorTime, 1)
}}
$br = Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue | Select-Object -First 1
if ($br) {{ $res.brightness_pct = [int]$br.CurrentBrightness }}
$conns = Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorConnectionParams -ErrorAction SilentlyContinue | Where-Object {{ $_.Active -eq $true }} | ForEach-Object {{ [int64]$_.VideoOutputTechnology }}
$res.display_techs = @($conns)
$bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bat) {{ $res.battery_pct = [int]$bat.EstimatedChargeRemaining }}
$bd = Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bd) {{ $res.battery_design_mwh = [int]$bd.DesignedCapacity }}
$bf = Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bf) {{ $res.battery_full_mwh = [int]$bf.FullChargedCapacity }}
$bc = Get-CimInstance -Namespace root/wmi -ClassName BatteryCycleCount -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bc) {{ $res.battery_cycle_count = [int]$bc.CycleCount }}
$bs = Get-CimInstance -Namespace root/wmi -ClassName BatteryStatus -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bs) {{
  $res.battery_online = [bool]$bs.PowerOnline
  $res.battery_charging = [bool]$bs.Charging
  $res.battery_discharging = [bool]$bs.Discharging
  $res.battery_charge_rate_mw = [int]$bs.ChargeRate
  $res.battery_discharge_rate_mw = [int]$bs.DischargeRate
  $res.battery_voltage_mv = [int]$bs.Voltage
}}
$res | ConvertTo-Json -Compress
"""
    rc, out, _ = _run_ps(ps, timeout=10)
    if rc == 0 and out:
        try:
            parsed = json.loads(out)
            raw_techs = parsed.pop("display_techs", [])
            if isinstance(raw_techs, int):
                raw_techs = [raw_techs]
            techs = [int(t) for t in raw_techs if t is not None]

            raw_temp = parsed.pop("cpu_temp_raw", None)
            if raw_temp is not None:
                c_val = round((float(raw_temp) - 2732.0) / 10.0, 1)
                if 15.0 <= c_val <= 115.0:
                    data["cpu_temp_c"] = c_val

            chg_mw = parsed.pop("battery_charge_rate_mw", 0) or 0
            dis_mw = parsed.pop("battery_discharge_rate_mw", 0) or 0
            if chg_mw > 0:
                data["battery_rate_w"] = round(chg_mw / 1000.0, 1)
            elif dis_mw > 0:
                data["battery_rate_w"] = round(dis_mw / 1000.0, 1)

            for k, v in parsed.items():
                if k in data:
                    data[k] = v
            data["display_profile"] = parse_display_connections(techs, data["brightness_pct"] is not None)
        except Exception:
            pass

    # Derive battery health % if design & full charged available
    if data.get("battery_design_mwh") and data.get("battery_full_mwh"):
        if int(data["battery_design_mwh"]) > 0:
            hp = min(100.0, (int(data["battery_full_mwh"]) / int(data["battery_design_mwh"])) * 100.0)
            data["battery_health_pct"] = round(hp, 1)

    # Estimate CPU clock from base clock * perf % if CIM CurrentClockSpeed missing
    if data["cpu_clock_mhz"] is None and data["cpu_perf_pct"] is not None:
        base_mhz = sysinfo.get_cpu_registry_info().get("base_clock_mhz")
        if base_mhz:
            data["cpu_clock_mhz"] = int(round(base_mhz * (float(data["cpu_perf_pct"]) / 100.0)))

    # Enrich running TaskBarHero process state via fast Win32 query
    if data.get("tbh_running") and data.get("tbh_pid"):
        try:
            st = get_process_state(int(data["tbh_pid"]))
            if st:
                data["tbh_priority"] = sysinfo.format_priority_name(st.get("priority_class"))
                data["tbh_affinity"] = sysinfo.format_affinity_summary(st.get("affinity_mask"), get_cpu_topology())
        except Exception:
            pass

    return data


# ---------------------------------------------------------------------------
# Master Optimizer Controller (Atomic Backup -> Enable AFK -> Exact Restore)
# ---------------------------------------------------------------------------

class AFKOptimizerEngine:
    def __init__(self, config: Optional[OptimizerConfig] = None) -> None:
        self.config = config or OptimizerConfig.load()

    def load_backup(self) -> Optional[dict[str, Any]]:
        if not BACKUP_FILE.exists():
            return None
        try:
            return json.loads(BACKUP_FILE.read_text(encoding="utf-8"))
        except Exception:
            return None

    def is_afk_active(self) -> bool:
        b = self.load_backup()
        return bool(b and b.get("active") is True)

    def enable_afk(self, log_cb: Optional[Callable[[str], None]] = None) -> tuple[bool, list[str]]:
        logs: list[str] = []

        def emit(msg: str) -> None:
            formatted = append_log(msg)
            logs.append(formatted)
            if log_cb:
                log_cb(formatted)

        if self.is_afk_active():
            emit("Chế độ AFK đang bật sẵn (không ghi đè bản sao lưu trạng thái gốc).")
            return True, logs

        emit("=== BẮT ĐẦU BẬT CHẾ ĐỘ TỐI ƯU TREO MÁY (AFK MODE) ===")
        cfg = self.config

        # 1. Capture exact pre-AFK system snapshot BEFORE changing anything
        orig_guid, orig_plan_name = get_active_power_scheme()
        orig_display = get_current_display_mode()
        orig_brightness = get_brightness()
        detected_profile = detect_display_profile()
        effective_display_mode = resolve_effective_display_mode(cfg.display_profile_mode, detected_profile)
        tbh_procs = find_processes_by_name(cfg.target_process_name)
        tbh_snapshots: list[dict[str, int]] = []
        for p in tbh_procs:
            st = get_process_state(p["pid"])
            if st:
                tbh_snapshots.append(st)

        backup: dict[str, Any] = {
            "active": True,
            "activated_at": datetime.now().isoformat(timespec="seconds"),
            "original_power_scheme_guid": orig_guid,
            "original_power_scheme_name": orig_plan_name,
            "afk_power_scheme_guid": None,
            "original_display": orig_display,
            "original_display_profile": detected_profile,
            "effective_display_mode": effective_display_mode,
            "original_brightness": orig_brightness,
            "taskbarhero_original": tbh_snapshots,
            "gpu_clocks_locked": False,
            "game_fps_snapshot": None,
            "stopped_apps": [],
            "keep_awake_set": False,
            "applied": {
                "power_plan": False,
                "process": False,
                "gpu_clocks": False,
                "game_fps": False,
                "refresh_rate": False,
                "brightness": False,
                "external_standby": False,
                "audio_mute": False,
            },
            "audio_mute_snapshot": None,
        }
        # Persist snapshot immediately so even an interruption can restore cleanly
        _atomic_write_json(BACKUP_FILE, backup)
        emit(
            f"Đã lưu trạng thái gốc: Ngõ ra='{detected_profile['label']}', Plan='{orig_plan_name}', "
            f"Màn hình={orig_display['refresh_rate'] if orig_display else '?'} Hz"
            + (f", Độ sáng={orig_brightness}%." if orig_brightness is not None else " (màn rời).")
        )

        # Layer 1: Dedicated AFK CPU Power Plan (VIDEOIDLE & LIDACTION untouched!)
        if cfg.enable_cpu_power_plan and orig_guid:
            afk_guid, msg = ensure_afk_power_plan(orig_guid, cfg.cpu_max_state_percent)
            backup["afk_power_scheme_guid"] = afk_guid
            backup["applied"]["power_plan"] = bool(afk_guid)
            emit(msg)
        else:
            emit("Bỏ qua Power Plan CPU (đang tắt trong cấu hình).")

        # Layer 2: Optimize TaskBarHero process (E-Cores + Below Normal + EcoQoS)
        if cfg.enable_process_optimize:
            if tbh_procs:
                topo = get_cpu_topology()
                e_cores = topo["e_cores"]
                count = max(1, min(len(e_cores), int(cfg.ecore_count)))
                chosen_cores = e_cores[:count]
                mask = 0
                for c in chosen_cores:
                    mask |= (1 << c)
                any_ok = False
                for p in tbh_procs:
                    ok, msg = apply_process_optimization(
                        pid=p["pid"],
                        affinity_mask=mask,
                        priority_class=BELOW_NORMAL_PRIORITY_CLASS,
                        enable_ecoqos=cfg.enable_ecoqos,
                    )
                    any_ok = any_ok or ok
                    emit(f"Tối ưu {cfg.target_process_name} (E-Cores {chosen_cores}): {msg}")
                backup["applied"]["process"] = any_ok
            else:
                emit(f"Chưa thấy {cfg.target_process_name} đang chạy (sẽ áp dụng khi game mở).")
        else:
            emit("Bỏ qua tối ưu tiến trình TaskBarHero.")

        # Layer 3: Lock NVIDIA GPU Clocks
        if cfg.enable_gpu_clock_lock:
            ok, msg = lock_gpu_clocks(cfg.gpu_min_clock_mhz, cfg.gpu_max_clock_mhz)
            backup["gpu_clocks_locked"] = ok
            backup["applied"]["gpu_clocks"] = ok
            emit(msg)
        else:
            emit("Bỏ qua khóa xung GPU.")

        # Layer 3b: Per-app Game FPS Cap (30 FPS vs Keep Original)
        if cfg.game_fps_mode == "cap_30":
            ok_fps, fps_snap, msg_fps = apply_game_fps_limit(cfg.target_process_name, cfg.target_game_fps)
            backup["game_fps_snapshot"] = fps_snap
            backup["applied"]["game_fps"] = ok_fps
            emit(msg_fps)
        else:
            emit("Giữ nguyên FPS gốc của TaskBarHero (theo cài đặt).")

        # Layer 4: Refresh Rate & Brightness (adapts cleanly to Laptop vs External Monitor!)
        if cfg.enable_refresh_rate_drop and orig_display:
            ok, msg = set_display_refresh_rate(cfg.target_refresh_rate_hz, prefer_highest_fallback=False)
            backup["applied"]["refresh_rate"] = ok
            emit(msg)

        if effective_display_mode == "external_only":
            emit(
                f"Chế độ {detected_profile['label']}: bỏ qua độ sáng WMI màn laptop "
                "(đèn nền màn laptop đã tắt khi gập nắp)."
            )
            if detected_profile.get("external_is_dp"):
                emit(
                    "Lưu ý DisplayPort: bấm tắt nút nguồn cứng có thể làm ngắt tín hiệu HPD; "
                    "nên bật tùy chọn Standby mềm trong Cài đặt."
                )
        elif cfg.enable_brightness_drop and orig_brightness is not None:
            ok, msg = set_brightness(cfg.target_brightness_percent)
            backup["applied"]["brightness"] = ok
            emit(msg)

        emit("Giữ nguyên 100% thời gian chờ màn hình khi sạc (AC) và hành động đóng nắp (Close Lid).")

        # Layer 5: Stop selected background GPU apps
        apps_to_stop: list[str] = []
        if cfg.enable_stop_lively:
            apps_to_stop.append("lively")
        if cfg.enable_stop_discord:
            apps_to_stop.append("discord")
        if cfg.enable_stop_edge:
            apps_to_stop.append("edge")

        for key in apps_to_stop:
            stopped = stop_background_app(key)
            if stopped:
                backup["stopped_apps"].append(stopped)
                emit(f"Đã tạm tắt app nền ngốn GPU: {stopped['label']}.")

        # Layer 5c: Stop user-configured custom background apps (skip protected ones)
        seen_keys = {str(e.get("key", "")).lower() for e in backup["stopped_apps"]}
        for custom_app in cfg.custom_background_apps:
            if is_protected_process_name(custom_app):
                emit(f"Bỏ qua tiến trình được bảo vệ: {custom_app}.")
                continue
            stopped_c = stop_custom_background_app(custom_app)
            if stopped_c and str(stopped_c.get("key", "")).lower() not in seen_keys:
                seen_keys.add(str(stopped_c.get("key", "")).lower())
                backup["stopped_apps"].append(stopped_c)
                emit(f"Đã tạm tắt app nền tùy chỉnh: {stopped_c['label']}.")

        # Layer 5d: Audio Mute (per-app TaskBarHero.exe or master system endpoint)
        mute_mode = str(cfg.audio_mute_mode or "none").lower()
        if mute_mode in ("app", "master"):
            from . import audio

            if mute_mode == "master":
                ok_m, m_snap, msg_m = audio.mute_master_audio()
            else:
                ok_m, m_snap, msg_m = audio.mute_process_audio([p["pid"] for p in tbh_procs])
            backup["audio_mute_snapshot"] = m_snap
            backup["applied"]["audio_mute"] = ok_m
            emit(msg_m)

        # Layer 6: Keep system awake (prevents accidental Modern Standby S0 sleep)
        if cfg.enable_keep_awake:
            if set_keep_awake(True):
                backup["keep_awake_set"] = True
                emit("Đã bật chống Sleep hệ thống (ES_SYSTEM_REQUIRED).")

        # Optional soft Standby for external monitor (avoids DisplayPort/HDMI power-button disconnect)
        if effective_display_mode == "external_only" and cfg.enable_external_standby_on_afk:
            ok_sb, msg_sb = put_monitor_standby()
            backup["applied"]["external_standby"] = ok_sb
            emit(msg_sb)

        _atomic_write_json(BACKUP_FILE, backup)
        if effective_display_mode == "external_only":
            emit("=== HOÀN TẤT BẬT AFK MODE (CHẾ ĐỘ MÀN RỜI) — BẠN CÓ THỂ TẮT MÀN HÌNH RỜI AN TOÀN ===")
        else:
            emit("=== HOÀN TẤT BẬT AFK MODE — BẠN CÓ THỂ ĐÓNG NẮP MÁY AN TOÀN ===")
        return True, logs

    def disable_afk(
        self,
        log_cb: Optional[Callable[[str], None]] = None,
        restart_stopped_apps: bool = True,
    ) -> tuple[bool, list[str]]:
        logs: list[str] = []

        def emit(msg: str) -> None:
            formatted = append_log(msg)
            logs.append(formatted)
            if log_cb:
                log_cb(formatted)

        backup = self.load_backup()
        if not backup or not backup.get("active"):
            # Still perform safe baseline resets if requested manually
            emit("Không thấy trạng thái AFK đang bật trong state_backup.json.")
            return False, logs

        emit("=== BẮT ĐẦU KHÔI PHỤC TRẠNG THÁI BAN ĐẦU (NORMAL MODE) ===")
        applied = backup.get("applied", {})

        # 0. Stop configured Macro app first so it cannot click during restore
        if self.config.enable_stop_macro_on_restore and self.config.macro_exe_path.strip():
            _, m_msg = stop_macro_process(self.config.macro_exe_path)
            emit(m_msg)

        # 1. Release keep-awake flag
        if backup.get("keep_awake_set"):
            set_keep_awake(False)
            emit("Đã tắt cờ chống Sleep (ES_CONTINUOUS).")

        # 2. Unlock GPU clocks & restore Game FPS limit
        if backup.get("gpu_clocks_locked") or applied.get("gpu_clocks"):
            _, msg = reset_gpu_clocks()
            emit(msg)

        if applied.get("game_fps") or backup.get("game_fps_snapshot"):
            _, msg_fps = restore_game_fps_limit(backup.get("game_fps_snapshot"))
            emit(msg_fps)

        # 3. Restore original Power Plan
        orig_guid = backup.get("original_power_scheme_guid")
        if orig_guid:
            _, msg = restore_power_plan(orig_guid)
            emit(msg)

        # 4. Restore TaskBarHero process Priority, Affinity & disable EcoQoS
        topo = get_cpu_topology()
        full_mask = 0
        for c in topo["all"]:
            full_mask |= (1 << c)

        restored_pids: set[int] = set()
        for snap in backup.get("taskbarhero_original", []):
            pid = int(snap["pid"])
            ok, msg = apply_process_optimization(
                pid=pid,
                affinity_mask=int(snap.get("affinity_mask") or full_mask),
                priority_class=int(snap.get("priority_class") or NORMAL_PRIORITY_CLASS),
                enable_ecoqos=False,
            )
            if ok:
                restored_pids.add(pid)
                emit(f"Khôi phục tiến trình gốc: {msg}")

        # Also catch any newly-restarted TaskBarHero PID if it restarted during AFK
        for p in find_processes_by_name(self.config.target_process_name):
            if p["pid"] not in restored_pids:
                ok, msg = apply_process_optimization(
                    pid=p["pid"],
                    affinity_mask=full_mask,
                    priority_class=NORMAL_PRIORITY_CLASS,
                    enable_ecoqos=False,
                )
                if ok:
                    emit(f"Khôi phục tiến trình hiện tại: {msg}")

        # 5. Restore Display Refresh Rate (smart fallback to highest Hz if monitor changed!)
        orig_display = backup.get("original_display")
        if applied.get("refresh_rate") and orig_display and orig_display.get("refresh_rate"):
            _, msg = set_display_refresh_rate(int(orig_display["refresh_rate"]), prefer_highest_fallback=True)
            emit(msg)

        # 6. Restore Brightness (only if internal panel brightness is currently available)
        orig_brightness = backup.get("original_brightness")
        if applied.get("brightness") and orig_brightness is not None:
            if get_brightness() is not None:
                _, msg = set_brightness(int(orig_brightness))
                emit(msg)
            else:
                emit("Bỏ qua khôi phục độ sáng WMI vì hiện đang dùng màn hình rời.")

        # 6b. Restore Audio Mute snapshot (exact pre-AFK mute state)
        if applied.get("audio_mute") or backup.get("audio_mute_snapshot"):
            from . import audio

            _, msg_aud = audio.restore_audio_mute(backup.get("audio_mute_snapshot"))
            emit(msg_aud)

        # 7. Restart stopped background apps (skip if shutting down immediately)
        if restart_stopped_apps:
            for entry in backup.get("stopped_apps", []):
                _, msg = restart_background_app(entry)
                emit(msg)
        elif backup.get("stopped_apps"):
            emit("Bỏ qua mở lại app nền vì máy sắp tắt ngay sau đây.")

        # Mark backup inactive (preserve history for auditability)
        backup["active"] = False
        backup["restored_at"] = datetime.now().isoformat(timespec="seconds")
        _atomic_write_json(BACKUP_FILE, backup)

        emit("=== ĐÃ KHÔI PHỤC 100% TRẠNG THÁI BAN ĐẦU ===")
        return True, logs

    def restore_and_safe_shutdown(
        self,
        log_cb: Optional[Callable[[str], None]] = None,
        delay_seconds: Optional[int] = None,
        close_game_gracefully: Optional[bool] = None,
    ) -> tuple[bool, list[str]]:
        """
        Safe scheduled shutdown sequence:
        1. Restore full pre-AFK system state (Power Plan, GPU clocks, Display, Process).
        2. Gently close TaskBarHero.exe (WM_CLOSE, no force-kill) so save data flushes.
        3. Wait briefly for Steam Cloud/disk flush, then invoke clean Windows shutdown.
        """
        logs: list[str] = []

        def emit(msg: str) -> None:
            formatted = append_log(msg)
            logs.append(formatted)
            if log_cb:
                log_cb(formatted)

        emit("=== ĐẾN GIỜ HẸN: KHÔI PHỤC TỐI ƯU & TẮT MÁY AN TOÀN ===")

        # Step 0: Always stop configured Macro first before touching windows/game
        if self.config.enable_stop_macro_on_restore and self.config.macro_exe_path.strip():
            _, m_msg = stop_macro_process(self.config.macro_exe_path)
            emit(m_msg)

        # Step 1: Restore system state if AFK Mode is active
        if self.is_afk_active():
            # Macro was already stopped in Step 0; disable_afk will see it's no longer running
            _, rlogs = self.disable_afk(log_cb=log_cb, restart_stopped_apps=False)
            logs.extend(rlogs)
        else:
            set_keep_awake(False)
            emit("AFK Mode đã tắt sẵn — tiếp tục quy trình tắt máy an toàn.")

        # Step 2: Gracefully close TaskBarHero so game saves progress cleanly
        should_close_game = (
            self.config.timer_graceful_close_game
            if close_game_gracefully is None
            else close_game_gracefully
        )
        if should_close_game:
            _, msg = graceful_close_process(self.config.target_process_name, wait_seconds=10)
            emit(msg)
            # Short pause so Steam Cloud can upload save file cleanly
            time.sleep(2)

        # Step 3: Clean Windows shutdown with grace period
        delay = self.config.timer_shutdown_delay_sec if delay_seconds is None else delay_seconds
        ok, msg = initiate_safe_shutdown(delay_seconds=delay)
        emit(msg)
        return ok, logs

    def execute_emergency_protection(
        self,
        reason: str,
        do_shutdown: bool = False,
        log_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[bool, list[str]]:
        """
        Emergency protection sequence (thermal critical or AC loss low battery):
        Stop Macro -> Restore System -> Gracefully close TaskBarHero -> Optional Safe Shutdown.
        """
        logs: list[str] = []

        def emit(msg: str) -> None:
            formatted = append_log(msg)
            logs.append(formatted)
            if log_cb:
                log_cb(formatted)

        emit(f"=== KÍCH HOẠT BẢO VỆ KHẨN CẤP: {reason} ===")

        if self.config.enable_stop_macro_on_restore and self.config.macro_exe_path.strip():
            _, m_msg = stop_macro_process(self.config.macro_exe_path)
            emit(m_msg)

        if self.is_afk_active():
            _, rlogs = self.disable_afk(log_cb=log_cb, restart_stopped_apps=False)
            logs.extend(rlogs)
        else:
            set_keep_awake(False)

        _, c_msg = graceful_close_process(self.config.target_process_name, wait_seconds=10)
        emit(c_msg)
        time.sleep(2)

        if do_shutdown:
            ok, s_msg = initiate_safe_shutdown(delay_seconds=self.config.timer_shutdown_delay_sec)
            emit(s_msg)
            return ok, logs

        emit("=== HOÀN TẤT BẢO VỆ KHẨN CẤP (ĐÃ KHÔI PHỤC & ĐÓNG NHẸ GAME) ===")
        return True, logs

    def reapply_process_if_active(self, log_cb: Optional[Callable[[str], None]] = None) -> None:
        """If TaskBarHero.exe is launched or restarted while AFK Mode is active, optimize & mute it too."""
        if not self.is_afk_active() or not self.config.enable_process_optimize:
            return
        backup = self.load_backup() or {}
        known_pids = {int(s["pid"]) for s in backup.get("taskbarhero_original", [])}
        procs = find_processes_by_name(self.config.target_process_name)
        if not procs:
            return
        new_procs = [p for p in procs if p["pid"] not in known_pids]
        if not new_procs:
            return

        topo = get_cpu_topology()
        e_cores = topo["e_cores"]
        count = max(1, min(len(e_cores), int(self.config.ecore_count)))
        chosen = e_cores[:count]
        mask = 0
        for c in chosen:
            mask |= (1 << c)

        for p in new_procs:
            st = get_process_state(p["pid"])
            if st:
                backup.setdefault("taskbarhero_original", []).append(st)
            ok, msg = apply_process_optimization(
                pid=p["pid"],
                affinity_mask=mask,
                priority_class=BELOW_NORMAL_PRIORITY_CLASS,
                enable_ecoqos=self.config.enable_ecoqos,
            )
            if ok:
                line = append_log(f"Phát hiện {self.config.target_process_name} mới chạy -> đã tối ưu (E-Cores {chosen}): {msg}")
                if log_cb:
                    log_cb(line)

        if str(self.config.audio_mute_mode or "none").lower() == "app":
            from . import audio

            ok_m, m_snap, msg_m = audio.mute_process_audio([p["pid"] for p in new_procs])
            if ok_m and m_snap:
                existing = backup.get("audio_mute_snapshot") or {"mode": "app", "prev_sessions": {}}
                if existing.get("mode") == "app":
                    existing.setdefault("prev_sessions", {}).update(m_snap.get("prev_sessions") or {})
                    backup["audio_mute_snapshot"] = existing
                    backup.setdefault("applied", {})["audio_mute"] = True
                line = append_log(msg_m)
                if log_cb:
                    log_cb(line)
        _atomic_write_json(BACKUP_FILE, backup)


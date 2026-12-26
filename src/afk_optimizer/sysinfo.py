"""
Zero-dependency hardware & system introspection for Taskbar Hero AFK Optimizer.

Combines fast Win32 ctypes APIs (zero subprocess overhead for live metrics),
`winreg`, `nvidia-smi`, and a single batched CIM/PowerShell query for static
hardware specifications with full graceful fallback when CIM is unavailable.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
import platform
import socket
import subprocess
from typing import Any, Optional
import winreg


CREATE_NO_WINDOW = 0x08000000
DRIVE_FIXED = 3
DISPLAY_DEVICE_ACTIVE = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004
ENUM_CURRENT_SETTINGS = -1

PRIORITY_LABELS: dict[int, str] = {
    0x00000040: "Idle (Thấp nhất)",
    0x00004000: "Below Normal (Dưới TB)",
    0x00000020: "Normal (Bình thường)",
    0x00008000: "Above Normal (Trên TB)",
    0x00000080: "High (Cao)",
    0x00000100: "Realtime (Thời gian thực)",
}

VIDEO_TECH_LABELS: dict[int, str] = {
    0: "VGA",
    4: "DVI",
    5: "HDMI",
    10: "DisplayPort",
    11: "eDP",
    13: "UDI nội bộ",
    15: "Không dây",
    2147483648: "Màn hình tích hợp",
}


# ---------------------------------------------------------------------------
# Win32 Structures (64-bit safe)
# ---------------------------------------------------------------------------

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wintypes.BYTE),
        ("BatteryFlag", wintypes.BYTE),
        ("BatteryLifePercent", wintypes.BYTE),
        ("SystemStatusFlag", wintypes.BYTE),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


class _DEVMODEW(ctypes.Structure):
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


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)

_kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
_kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL

_kernel32.GetTickCount64.argtypes = []
_kernel32.GetTickCount64.restype = ctypes.c_uint64

_kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
_kernel32.GetSystemPowerStatus.restype = wintypes.BOOL

_kernel32.GetLogicalDrives.argtypes = []
_kernel32.GetLogicalDrives.restype = wintypes.DWORD

_kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetDriveTypeW.restype = wintypes.UINT

_kernel32.GetDiskFreeSpaceExW.argtypes = [
    wintypes.LPCWSTR,
    ctypes.POINTER(ctypes.c_uint64),
    ctypes.POINTER(ctypes.c_uint64),
    ctypes.POINTER(ctypes.c_uint64),
]
_kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL

_kernel32.GetVolumeInformationW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPWSTR,
    wintypes.DWORD,
]
_kernel32.GetVolumeInformationW.restype = wintypes.BOOL

_user32.EnumDisplayDevicesW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(DISPLAY_DEVICEW),
    wintypes.DWORD,
]
_user32.EnumDisplayDevicesW.restype = wintypes.BOOL

_user32.EnumDisplaySettingsW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(_DEVMODEW),
]
_user32.EnumDisplaySettingsW.restype = wintypes.BOOL


# ---------------------------------------------------------------------------
# Internal Subprocess Helpers
# ---------------------------------------------------------------------------

def _run_cmd(args: list[str], timeout: int = 10) -> tuple[int, str, str]:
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
    except Exception as exc:
        return -1, "", str(exc)


def _run_ps(script: str, timeout: int = 12) -> tuple[int, str, str]:
    return _run_cmd(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        timeout=timeout,
    )


def _parse_opt_float(raw: str) -> Optional[float]:
    s = (raw or "").strip()
    if not s or "n/a" in s.lower() or "not supported" in s.lower():
        return None
    for tok in ("MHz", "W", "MiB", "MB", "%"):
        s = s.replace(tok, "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _parse_opt_int(raw: str) -> Optional[int]:
    val = _parse_opt_float(raw)
    return int(round(val)) if val is not None else None


# ---------------------------------------------------------------------------
# Fast Win32 Live Functions (Zero PowerShell Overhead)
# ---------------------------------------------------------------------------

def get_memory_status() -> dict[str, Any]:
    """Return physical RAM & pagefile stats via Win32 GlobalMemoryStatusEx."""
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return {
            "total_mb": None,
            "avail_mb": None,
            "used_mb": None,
            "used_pct": None,
            "pagefile_total_mb": None,
            "pagefile_used_mb": None,
        }
    total_mb = round(st.ullTotalPhys / (1024 * 1024))
    avail_mb = round(st.ullAvailPhys / (1024 * 1024))
    used_mb = max(0, total_mb - avail_mb)
    used_pct = round((used_mb / total_mb) * 100.0, 1) if total_mb > 0 else float(st.dwMemoryLoad)

    pf_total_mb = round(st.ullTotalPageFile / (1024 * 1024))
    pf_avail_mb = round(st.ullAvailPageFile / (1024 * 1024))
    pf_used_mb = max(0, pf_total_mb - pf_avail_mb)
    return {
        "total_mb": int(total_mb),
        "avail_mb": int(avail_mb),
        "used_mb": int(used_mb),
        "used_pct": float(used_pct),
        "pagefile_total_mb": int(pf_total_mb),
        "pagefile_used_mb": int(pf_used_mb),
    }


def get_system_uptime_seconds() -> int:
    """Return seconds since last Windows boot via Win32 GetTickCount64."""
    try:
        return int(_kernel32.GetTickCount64() // 1000)
    except Exception:
        return 0


def format_uptime(seconds: Optional[int]) -> str:
    """Format uptime seconds cleanly as 'X ngày HH:MM:SS' or 'HH:MM:SS'."""
    if seconds is None or seconds < 0:
        return "—"
    sec = int(seconds)
    days, rem = divmod(sec, 86400)
    hrs, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days} ngày {hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


def get_system_power_status() -> dict[str, Any]:
    """Return AC/Battery status via Win32 GetSystemPowerStatus."""
    st = SYSTEM_POWER_STATUS()
    if not _kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return {
            "ac_online": None,
            "battery_pct": None,
            "battery_charging": None,
            "battery_present": False,
            "battery_life_sec": None,
            "battery_saver": False,
        }
    ac_online: Optional[bool]
    if st.ACLineStatus == 1:
        ac_online = True
    elif st.ACLineStatus == 0:
        ac_online = False
    else:
        ac_online = None

    battery_present = (st.BatteryFlag != 255) and not bool(st.BatteryFlag & 128)
    battery_charging = bool(st.BatteryFlag & 8) if battery_present else None
    battery_pct = int(st.BatteryLifePercent) if (battery_present and st.BatteryLifePercent <= 100) else None
    life_sec = int(st.BatteryLifeTime) if (battery_present and st.BatteryLifeTime != 0xFFFFFFFF) else None
    battery_saver = bool(st.SystemStatusFlag & 1)
    return {
        "ac_online": ac_online,
        "battery_pct": battery_pct,
        "battery_charging": battery_charging,
        "battery_present": battery_present,
        "battery_life_sec": life_sec,
        "battery_saver": battery_saver,
    }


def get_logical_disks() -> list[dict[str, Any]]:
    """Return fixed logical drives (C:, D:, ...) with capacity/free/used_pct via Win32."""
    disks: list[dict[str, Any]] = []
    mask = int(_kernel32.GetLogicalDrives())
    for i in range(26):
        if not (mask & (1 << i)):
            continue
        letter = chr(ord("A") + i)
        root = f"{letter}:\\"
        if _kernel32.GetDriveTypeW(root) != DRIVE_FIXED:
            continue
        free_avail = ctypes.c_uint64(0)
        total_bytes = ctypes.c_uint64(0)
        total_free = ctypes.c_uint64(0)
        if not _kernel32.GetDiskFreeSpaceExW(
            root,
            ctypes.byref(free_avail),
            ctypes.byref(total_bytes),
            ctypes.byref(total_free),
        ):
            continue
        label_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(64)
        _kernel32.GetVolumeInformationW(root, label_buf, 260, None, None, None, fs_buf, 63)

        total_gb = total_bytes.value / (1024 ** 3)
        free_gb = total_free.value / (1024 ** 3)
        used_gb = max(0.0, total_gb - free_gb)
        used_pct = (used_gb / total_gb) * 100.0 if total_gb > 0 else 0.0
        disks.append(
            {
                "drive": f"{letter}:",
                "label": label_buf.value or "Local Disk",
                "fs": fs_buf.value or "",
                "total_gb": round(total_gb, 1),
                "used_gb": round(used_gb, 1),
                "free_gb": round(free_gb, 1),
                "used_pct": round(used_pct, 1),
            }
        )
    return disks


def get_cpu_registry_info() -> dict[str, Any]:
    """Read CPU brand name and nominal MHz directly from Windows registry."""
    info: dict[str, Any] = {"name": "", "base_clock_mhz": None}
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            try:
                name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                info["name"] = " ".join(str(name).split())
            except OSError:
                pass
            try:
                mhz, _ = winreg.QueryValueEx(key, "~MHz")
                info["base_clock_mhz"] = int(mhz)
            except OSError:
                pass
    except OSError:
        pass
    return info


def get_system_dpi_scale_pct() -> int:
    """Return system DPI scaling percentage (100, 125, 150, ...)."""
    try:
        fn = getattr(_user32, "GetDpiForSystem", None)
        if fn is not None:
            fn.argtypes = []
            fn.restype = wintypes.UINT
            dpi = int(fn())
            if dpi > 0:
                return int(round((dpi / 96.0) * 100.0))
    except Exception:
        pass
    return 100


def get_all_display_devices() -> list[dict[str, Any]]:
    """Enumerate all active displays, their current resolution, Hz, color depth, and supported Hz."""
    displays: list[dict[str, Any]] = []
    dpi_pct = get_system_dpi_scale_pct()
    dev = DISPLAY_DEVICEW()
    dev.cb = ctypes.sizeof(DISPLAY_DEVICEW)
    idx = 0
    while _user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dev), 0):
        idx += 1
        if not (dev.StateFlags & DISPLAY_DEVICE_ACTIVE):
            continue
        dev_name = str(dev.DeviceName)
        adapter_name = str(dev.DeviceString)
        primary = bool(dev.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE)

        mon_name = ""
        mon = DISPLAY_DEVICEW()
        mon.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if _user32.EnumDisplayDevicesW(dev_name, 0, ctypes.byref(mon), 0):
            mon_name = str(mon.DeviceString or "")

        dm = _DEVMODEW()
        dm.dmSize = ctypes.sizeof(_DEVMODEW)
        if not _user32.EnumDisplaySettingsW(dev_name, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
            continue

        width = int(dm.dmPelsWidth)
        height = int(dm.dmPelsHeight)
        hz = int(dm.dmDisplayFrequency)
        bpp = int(dm.dmBitsPerPel)

        rates: set[int] = set()
        m_idx = 0
        probe = _DEVMODEW()
        probe.dmSize = ctypes.sizeof(_DEVMODEW)
        while _user32.EnumDisplaySettingsW(dev_name, m_idx, ctypes.byref(probe)):
            if int(probe.dmPelsWidth) == width and int(probe.dmPelsHeight) == height:
                rates.add(int(probe.dmDisplayFrequency))
            m_idx += 1

        displays.append(
            {
                "device_name": dev_name,
                "monitor_name": mon_name or adapter_name or "Màn hình",
                "adapter_name": adapter_name,
                "primary": primary,
                "width": width,
                "height": height,
                "refresh_rate": hz,
                "bits_per_pel": bpp,
                "dpi_scale_pct": dpi_pct,
                "supported_hz": sorted(rates),
            }
        )
    return displays


def format_priority_name(priority_class: Optional[int]) -> str:
    """Map Win32 priority class integer to readable Vietnamese label."""
    if not priority_class:
        return "—"
    return PRIORITY_LABELS.get(int(priority_class), f"0x{int(priority_class):X}")


def format_affinity_summary(mask: Optional[int], topo: dict[str, list[int]]) -> str:
    """Summarize a process affinity mask against P-Core / E-Core topology."""
    if not mask or mask <= 0:
        return "—"
    all_cores = topo.get("all") or []
    p_cores = set(topo.get("p_cores") or [])
    e_cores = set(topo.get("e_cores") or [])

    active_indices = [c for c in all_cores if mask & (1 << c)] if all_cores else [
        i for i in range(64) if mask & (1 << i)
    ]
    if all_cores and len(active_indices) == len(all_cores):
        return f"Toàn bộ {len(all_cores)} luồng (0x{mask:X})"

    p_cnt = sum(1 for c in active_indices if c in p_cores)
    e_cnt = sum(1 for c in active_indices if c in e_cores)
    if p_cnt > 0 and e_cnt > 0:
        return f"{p_cnt} P-Core + {e_cnt} E-Core (0x{mask:X})"
    if e_cnt > 0:
        return f"{e_cnt} E-Core (0x{mask:X})"
    if p_cnt > 0:
        return f"{p_cnt} P-Core (0x{mask:X})"
    return f"{len(active_indices)} luồng (0x{mask:X})"


# ---------------------------------------------------------------------------
# Static Hardware Snapshot (runs once on startup or manual refresh)
# ---------------------------------------------------------------------------

def _query_nvidia_static() -> Optional[dict[str, Any]]:
    rc, out, _ = _run_cmd(
        [
            "nvidia-smi",
            "--query-gpu=name,driver_version,clocks.max.graphics,clocks.max.memory,memory.total,pcie.link.gen.max,pcie.link.width.max,power.default_limit",
            "--format=csv,noheader,nounits",
        ],
        timeout=6,
    )
    if rc != 0 or not out:
        return None
    parts = [p.strip() for p in out.splitlines()[0].split(",")]
    if len(parts) < 8:
        return None
    return {
        "vendor": "NVIDIA",
        "name": parts[0],
        "driver_version": parts[1],
        "max_graphics_mhz": _parse_opt_int(parts[2]),
        "max_memory_mhz": _parse_opt_int(parts[3]),
        "vram_total_mb": _parse_opt_int(parts[4]),
        "pcie_gen_max": _parse_opt_int(parts[5]),
        "pcie_width_max": _parse_opt_int(parts[6]),
        "power_default_w": _parse_opt_float(parts[7]),
    }


def _query_windows_registry_os() -> dict[str, str]:
    res = {
        "os_caption": platform.platform(),
        "os_version": platform.version(),
        "os_build": "",
    }
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
        ) as key:
            prod = ""
            disp = ""
            build = ""
            try:
                prod, _ = winreg.QueryValueEx(key, "ProductName")
            except OSError:
                pass
            try:
                disp, _ = winreg.QueryValueEx(key, "DisplayVersion")
            except OSError:
                pass
            try:
                build, _ = winreg.QueryValueEx(key, "CurrentBuildNumber")
            except OSError:
                pass
            try:
                ubr, _ = winreg.QueryValueEx(key, "UBR")
                if build:
                    build = f"{build}.{ubr}"
            except OSError:
                pass
            if build:
                res["os_build"] = str(build)
            # Windows 11 still writes "Windows 10" into ProductName on some builds
            try:
                build_num = int(str(build).split(".")[0]) if build else 0
            except ValueError:
                build_num = 0
            if prod and build_num >= 22000:
                prod = str(prod).replace("Windows 10", "Windows 11")
            if prod:
                res["os_caption"] = f"{prod} {disp}".strip()
    except OSError:
        pass
    return res


def read_static_hardware_info(
    topo: Optional[dict[str, list[int]]] = None,
    display_profile: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Collect full static hardware & OS snapshot using zero third-party deps."""
    mem = get_memory_status()
    cpu_reg = get_cpu_registry_info()
    os_reg = _query_windows_registry_os()
    nv_gpu = _query_nvidia_static()
    displays = get_all_display_devices()
    logical_disks = get_logical_disks()

    if topo is None:
        topo = {"p_cores": [], "e_cores": list(range(os.cpu_count() or 4)), "all": list(range(os.cpu_count() or 4))}

    info: dict[str, Any] = {
        "collected_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "system": {
            "manufacturer": "",
            "model": "",
            "bios_version": "",
            "os_caption": os_reg["os_caption"],
            "os_version": os_reg["os_version"],
            "os_build": os_reg["os_build"],
            "hostname": socket.gethostname(),
            "arch": platform.machine() or "AMD64",
        },
        "cpu": {
            "name": cpu_reg["name"] or platform.processor() or "Không rõ",
            "base_clock_mhz": cpu_reg["base_clock_mhz"],
            "max_clock_mhz": None,
            "physical_cores": None,
            "logical_processors": len(topo.get("all") or []) or (os.cpu_count() or 0),
            "p_cores_count": len(topo.get("p_cores") or []),
            "e_cores_count": len(topo.get("e_cores") or []),
            "l2_cache_kb": None,
            "l3_cache_kb": None,
        },
        "memory": {
            "total_gb": round((mem["total_mb"] or 0) / 1024.0, 1) if mem["total_mb"] else None,
            "slots_used": 0,
            "speed_mhz": None,
            "modules": [],
        },
        "gpus": [nv_gpu] if nv_gpu else [],
        "displays": displays,
        "display_profile": display_profile,
        "battery": {
            "present": get_system_power_status()["battery_present"],
            "manufacturer": "",
            "design_capacity_mwh": None,
            "full_charged_mwh": None,
            "health_pct": None,
            "wear_pct": None,
            "cycle_count": None,
        },
        "disks": {
            "physical": [],
            "logical": logical_disks,
        },
        "network": [],
    }

    # Single batched CIM/PowerShell query for BIOS, RAM sticks, iGPU, battery wear, NVMe, and network
    ps = r"""
$out = @{}
$cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue
if ($cs) {
  $out.manufacturer = [string]$cs.Manufacturer
  $out.model = [string]$cs.Model
}
$bios = Get-CimInstance Win32_BIOS -ErrorAction SilentlyContinue
if ($bios) {
  $out.bios_version = [string]$bios.SMBIOSBIOSVersion
}
$os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
if ($os) {
  $out.os_caption = [string]$os.Caption
  $out.os_version = [string]$os.Version
  $out.os_build = [string]$os.BuildNumber
}
$cpu = Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
if ($cpu) {
  $out.cpu_name = [string]$cpu.Name
  $out.cpu_cores = [int]$cpu.NumberOfCores
  $out.cpu_threads = [int]$cpu.NumberOfLogicalProcessors
  $out.cpu_max_mhz = [int]$cpu.MaxClockSpeed
  $out.cpu_l2_kb = [int]$cpu.L2CacheSize
  $out.cpu_l3_kb = [int]$cpu.L3CacheSize
}
$rams = @(Get-CimInstance Win32_PhysicalMemory -ErrorAction SilentlyContinue | ForEach-Object {
  @{
    capacity_gb = [math]::Round([double]$_.Capacity / 1GB, 1)
    speed_mhz = if ($_.ConfiguredClockSpeed) { [int]$_.ConfiguredClockSpeed } else { [int]$_.Speed }
    manufacturer = ([string]$_.Manufacturer).Trim()
    part_number = ([string]$_.PartNumber).Trim()
  }
})
$out.ram_modules = $rams
$gpus = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object {
  @{
    name = [string]$_.Name
    driver_version = [string]$_.DriverVersion
    vram_total_mb = if ($_.AdapterRAM) { [math]::Round([double]$_.AdapterRAM / 1MB, 0) } else { $null }
  }
})
$out.wmi_gpus = $gpus
$bs = Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bs) {
  $out.bat_design = [int]$bs.DesignedCapacity
  $out.bat_mfg = ([string]$bs.ManufactureName).Trim()
}
$bf = Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bf) { $out.bat_full = [int]$bf.FullChargedCapacity }
$bc = Get-CimInstance -Namespace root/wmi -ClassName BatteryCycleCount -ErrorAction SilentlyContinue | Select-Object -First 1
if ($bc) { $out.bat_cycles = [int]$bc.CycleCount }
$pd = @(Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object {
  @{
    name = [string]$_.FriendlyName
    media_type = [string]$_.MediaType
    bus_type = [string]$_.BusType
    health_status = [string]$_.HealthStatus
    size_gb = [math]::Round([double]$_.Size / 1GB, 1)
  }
})
$out.phys_disks = $pd
$nets = @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | ForEach-Object {
  $ip = (Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress
  @{
    name = [string]$_.Name
    description = [string]$_.InterfaceDescription
    status = [string]$_.Status
    link_speed = [string]$_.LinkSpeed
    ipv4 = [string]$ip
  }
})
$out.network = $nets
$out | ConvertTo-Json -Depth 4 -Compress
"""
    rc, out, _ = _run_ps(ps, timeout=14)
    if rc == 0 and out:
        try:
            parsed = json.loads(out)
            if parsed.get("manufacturer"):
                info["system"]["manufacturer"] = str(parsed["manufacturer"]).strip()
            if parsed.get("model"):
                info["system"]["model"] = str(parsed["model"]).strip()
            if parsed.get("bios_version"):
                info["system"]["bios_version"] = str(parsed["bios_version"]).strip()
            if parsed.get("os_caption"):
                info["system"]["os_caption"] = str(parsed["os_caption"]).strip()
            if parsed.get("os_version"):
                info["system"]["os_version"] = str(parsed["os_version"]).strip()
            if parsed.get("os_build") and not info["system"]["os_build"]:
                info["system"]["os_build"] = str(parsed["os_build"]).strip()

            if parsed.get("cpu_name"):
                info["cpu"]["name"] = " ".join(str(parsed["cpu_name"]).split())
            if parsed.get("cpu_cores"):
                info["cpu"]["physical_cores"] = int(parsed["cpu_cores"])
            if parsed.get("cpu_threads"):
                info["cpu"]["logical_processors"] = int(parsed["cpu_threads"])
            if parsed.get("cpu_max_mhz"):
                info["cpu"]["max_clock_mhz"] = int(parsed["cpu_max_mhz"])
            if parsed.get("cpu_l2_kb"):
                info["cpu"]["l2_cache_kb"] = int(parsed["cpu_l2_kb"])
            if parsed.get("cpu_l3_kb"):
                info["cpu"]["l3_cache_kb"] = int(parsed["cpu_l3_kb"])

            ram_modules = parsed.get("ram_modules") or []
            if isinstance(ram_modules, dict):
                ram_modules = [ram_modules]
            if ram_modules:
                info["memory"]["modules"] = ram_modules
                info["memory"]["slots_used"] = len(ram_modules)
                speeds = [m.get("speed_mhz") for m in ram_modules if m.get("speed_mhz")]
                if speeds:
                    info["memory"]["speed_mhz"] = int(max(speeds))

            wmi_gpus = parsed.get("wmi_gpus") or []
            if isinstance(wmi_gpus, dict):
                wmi_gpus = [wmi_gpus]
            nv_name_low = (nv_gpu.get("name") or "").lower() if nv_gpu else ""
            for g in wmi_gpus:
                g_name = str(g.get("name") or "").strip()
                if not g_name:
                    continue
                if nv_name_low and (g_name.lower() in nv_name_low or nv_name_low in g_name.lower()):
                    continue
                info["gpus"].append(
                    {
                        "vendor": "Integrated/Other",
                        "name": g_name,
                        "driver_version": str(g.get("driver_version") or ""),
                        "vram_total_mb": g.get("vram_total_mb"),
                        "max_graphics_mhz": None,
                        "max_memory_mhz": None,
                        "pcie_gen_max": None,
                        "pcie_width_max": None,
                        "power_default_w": None,
                    }
                )

            bat_design = parsed.get("bat_design")
            bat_full = parsed.get("bat_full")
            bat_cycles = parsed.get("bat_cycles")
            if parsed.get("bat_mfg"):
                info["battery"]["manufacturer"] = str(parsed["bat_mfg"])
            if bat_design and int(bat_design) > 0:
                info["battery"]["design_capacity_mwh"] = int(bat_design)
                info["battery"]["present"] = True
            if bat_full and int(bat_full) > 0:
                info["battery"]["full_charged_mwh"] = int(bat_full)
                info["battery"]["present"] = True
            if bat_design and bat_full and int(bat_design) > 0:
                health = min(100.0, (int(bat_full) / int(bat_design)) * 100.0)
                info["battery"]["health_pct"] = round(health, 1)
                info["battery"]["wear_pct"] = round(max(0.0, 100.0 - health), 1)
            if bat_cycles is not None:
                info["battery"]["cycle_count"] = int(bat_cycles)

            phys = parsed.get("phys_disks") or []
            if isinstance(phys, dict):
                phys = [phys]
            info["disks"]["physical"] = [d for d in phys if isinstance(d, dict) and d.get("name")]

            nets = parsed.get("network") or []
            if isinstance(nets, dict):
                nets = [nets]
            info["network"] = [n for n in nets if isinstance(n, dict) and n.get("name")]
        except Exception:
            pass

    return info


# ---------------------------------------------------------------------------
# Hardware & Telemetry Report Formatter
# ---------------------------------------------------------------------------

def format_hardware_report(
    static_info: Optional[dict[str, Any]],
    telemetry: Optional[dict[str, Any]],
    topo: Optional[dict[str, list[int]]] = None,
) -> str:
    """Format a clean Vietnamese Markdown/text report of static specs & live metrics."""
    s = static_info or {}
    t = telemetry or {}
    sys_info = s.get("system") or {}
    cpu_info = s.get("cpu") or {}
    mem_info = s.get("memory") or {}
    bat_info = s.get("battery") or {}
    gpus = s.get("gpus") or []
    displays = s.get("displays") or []
    disks_phys = (s.get("disks") or {}).get("physical") or []
    disks_log = t.get("disks") or (s.get("disks") or {}).get("logical") or []
    nets = s.get("network") or []

    lines: list[str] = [
        "# Báo cáo thông số hệ thống — Taskbar Hero AFK Optimizer",
        f"Thời gian xuất: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## Hệ thống & Windows",
        f"- Máy: {(sys_info.get('manufacturer') or '')} {(sys_info.get('model') or '—')}".strip(),
        f"- Hostname: {sys_info.get('hostname') or '—'} | Kiến trúc: {sys_info.get('arch') or '—'}",
        f"- Hệ điều hành: {sys_info.get('os_caption') or '—'} (Build {sys_info.get('os_build') or '—'})",
        f"- BIOS: {sys_info.get('bios_version') or '—'}",
        f"- Thời gian hoạt động (Uptime): {format_uptime(t.get('uptime_sec'))}",
        f"- Power Plan hiện tại: {t.get('power_plan_name') or '—'}",
        "",
        "## Bộ xử lý (CPU)",
        f"- Chip: {cpu_info.get('name') or '—'}",
        f"- Nhân / Luồng: {cpu_info.get('physical_cores') or '—'} nhân / {cpu_info.get('logical_processors') or '—'} luồng "
        f"(P-Core: {cpu_info.get('p_cores_count', len((topo or {}).get('p_cores', [])))}, "
        f"E-Core: {cpu_info.get('e_cores_count', len((topo or {}).get('e_cores', [])))})",
        f"- Xung cơ bản / tối đa: {cpu_info.get('base_clock_mhz') or '—'} MHz / {cpu_info.get('max_clock_mhz') or '—'} MHz",
        f"- Cache L2 / L3: {cpu_info.get('l2_cache_kb') or '—'} KB / {cpu_info.get('l3_cache_kb') or '—'} KB",
        f"- Tải CPU / Hiệu năng: {t.get('cpu_total_pct') if t.get('cpu_total_pct') is not None else '—'}% / "
        f"{t.get('cpu_perf_pct') if t.get('cpu_perf_pct') is not None else '—'}%",
        f"- Nhiệt độ CPU (ACPI): {str(t['cpu_temp_c']) + ' °C' if t.get('cpu_temp_c') is not None else 'Không hỗ trợ cảm biến native'}",
        "",
        "## Bộ nhớ (RAM)",
        f"- Đang dùng: {t.get('ram_used_mb') or '—'} / {t.get('ram_total_mb') or '—'} MB ({t.get('ram_used_pct') or '—'}%)",
        f"- Pagefile: {t.get('pagefile_used_mb') or '—'} / {t.get('pagefile_total_mb') or '—'} MB",
    ]
    modules = mem_info.get("modules") or []
    if modules:
        lines.append(f"- Cấu hình thanh RAM ({len(modules)} khe):")
        for idx, m in enumerate(modules, 1):
            lines.append(
                f"  - Khe {idx}: {m.get('capacity_gb', '?')} GB @ {m.get('speed_mhz', '?')} MT/s "
                f"({m.get('manufacturer', '')} {m.get('part_number', '')})".rstrip()
            )

    lines.extend(["", "## Đồ họa (GPU)"])
    if gpus:
        for g in gpus:
            lines.append(f"- {g.get('name', 'GPU')} (Driver: {g.get('driver_version') or '—'})")
    if t.get("gpu_temp_c") is not None:
        lines.append(
            f"- Trực tiếp: {t.get('gpu_temp_c')} °C | {t.get('gpu_power_w') or '—'} W | "
            f"P-State: {t.get('gpu_pstate') or '—'} | Tải GPU: {t.get('gpu_util_pct') or '—'}% | "
            f"Xung Core: {t.get('gpu_clock_mhz') or '—'} MHz | VRAM: {t.get('gpu_vram_used_mb') or '—'}/{t.get('gpu_vram_total_mb') or '—'} MB"
        )
        if t.get("gpu_pcie_gen") is not None:
            lines.append(f"- PCIe hiện tại: Gen {t.get('gpu_pcie_gen')} x{t.get('gpu_pcie_width') or '?'}")

    lines.extend(["", "## Màn hình"])
    prof = t.get("display_profile") or s.get("display_profile")
    if isinstance(prof, dict):
        lines.append(f"- Ngõ ra: {prof.get('label') or '—'}")
    for d in displays:
        hz_list = ", ".join(f"{r}Hz" for r in (d.get("supported_hz") or []))
        tag = " [Chính]" if d.get("primary") else ""
        lines.append(
            f"- {d.get('monitor_name', 'Màn hình')}{tag}: {d.get('width')}x{d.get('height')} @ {d.get('refresh_rate')} Hz, "
            f"{d.get('bits_per_pel')}-bit, DPI {d.get('dpi_scale_pct', 100)}%"
            + (f" (Hỗ trợ: {hz_list})" if hz_list else "")
        )
    if t.get("brightness_pct") is not None:
        lines.append(f"- Độ sáng màn laptop: {t.get('brightness_pct')}%")

    lines.extend(["", "## Pin & Nguồn điện"])
    ac_txt = "Đang cắm sạc (AC)" if t.get("battery_online") is True else (
        "Đang dùng pin" if t.get("battery_online") is False else "Không rõ"
    )
    lines.append(f"- Nguồn: {ac_txt} | Pin: {t.get('battery_pct') if t.get('battery_pct') is not None else '—'}%")
    design = t.get("battery_design_mwh") or bat_info.get("design_capacity_mwh")
    full = t.get("battery_full_mwh") or bat_info.get("full_charged_mwh")
    health = t.get("battery_health_pct") if t.get("battery_health_pct") is not None else bat_info.get("health_pct")
    cycles = t.get("battery_cycle_count") if t.get("battery_cycle_count") is not None else bat_info.get("cycle_count")
    if design or full:
        lines.append(
            f"- Dung lượng: Thiết kế {design/1000:.1f} Wh / Sạc đầy {full/1000:.1f} Wh" if (design and full)
            else f"- Sạc đầy: {(full or 0)/1000:.1f} Wh"
        )
    if health is not None:
        lines.append(f"- Sức khỏe pin: {health}% (chai {round(max(0.0, 100.0 - health), 1)}%) | Chu kỳ: {cycles if cycles is not None else '—'}")
    if t.get("battery_rate_w") is not None:
        lines.append(f"- Công suất sạc/xả: {t.get('battery_rate_w'):.1f} W")

    lines.extend(["", "## Lưu trữ & Mạng"])
    for pd in disks_phys:
        lines.append(f"- Ổ vật lý: {pd.get('name')} ({pd.get('media_type') or '?'}, {pd.get('size_gb')} GB, {pd.get('health_status') or '?'})")
    for ld in disks_log:
        lines.append(f"- Phân vùng {ld.get('drive')} ({ld.get('label', '')}): trống {ld.get('free_gb')} / {ld.get('total_gb')} GB ({ld.get('used_pct')}% đã dùng)")
    for n in nets:
        lines.append(f"- Mạng {n.get('name')}: IPv4 {n.get('ipv4') or '—'} | Tốc độ {n.get('link_speed') or '—'}")

    lines.extend(["", "## Tiến trình TaskBarHero.exe"])
    if t.get("tbh_running"):
        lines.append(
            f"- Đang chạy (PID {t.get('tbh_pid')}) | RAM {t.get('tbh_ram_mb')} MB | CPU {t.get('tbh_cpu_thread_pct')}% | "
            f"Priority: {t.get('tbh_priority') or '—'} | Affinity: {t.get('tbh_affinity') or '—'}"
        )
    else:
        lines.append("- Hiện chưa chạy")

    return "\n".join(lines)

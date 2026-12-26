# Taskbar Hero AFK Optimizer

> A lightweight, zero-dependency Windows 10/11 hardware-protection tool designed for long **TBH: Task Bar Hero** AFK sessions (overnight or away from desk). Cuts CPU/GPU temperatures, fan wear, and power draw while guaranteeing **100% atomic restoration** back to your original system state with a single click.

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.10%2B%20(Zero%20Dependencies)-3776AB?style=flat-square&logo=python)
![Version](https://img.shields.io/badge/Version-1.2.0-63B587?style=flat-square)
![Architecture](https://img.shields.io/badge/Layout-src%2F%20Package-5B9BD5?style=flat-square)

---

## Disclaimer, Warnings & Important Notes

> [!WARNING]
> **Use at Your Own Risk — Hardware & Thermal Responsibility**
> This tool modifies Windows Power Plans, CPU performance limits, NVIDIA GPU clock caps, per-app FPS limits, display refresh rates, and scheduled system shutdowns. While all changes are session-safe or atomically backed up before applying, **thermal designs, cooling capability, and driver behavior vary across laptops**. Always monitor your CPU/GPU temperatures during initial runs and never block laptop intake vents.

> [!CAUTION]
> **Closed-Lid & Scheduled Shutdown Warnings**
> - **Closed-lid airflow:** Some laptops draw intake air through the keyboard deck or vent heat upward toward the screen. Always place the laptop on a hard, flat surface with the rear elevated if running closed-lid, and keep an eye on temperatures.
> - **Scheduled shutdown (`shutdown /s /t 30`):** Ensure all unsaved work in other applications is saved before enabling the auto-shutdown timer.
> - **Macro automation:** If you pair AFK sessions with a macro tool (e.g., `tinytask.exe`), configure it under **Macro** so it stops automatically before system restoration or shutdown — otherwise active mouse/keyboard playback may click unintended windows.

> [!IMPORTANT]
> **No Game Memory Modification & Required Privileges**
> - This utility **never** reads, patches, hooks, or injects into game memory or game files; it exclusively uses official Windows APIs (`powercfg`, Win32 `ctypes`, WMI) and official NVIDIA interfaces (`nvidia-smi`, `nvapi64.dll` DRS).
> - **Administrator privileges** are required for NVIDIA GPU clock capping (`nvidia-smi -lgc`) and Power Plan management.
> - For external **DisplayPort** monitors, pressing the physical monitor power button may trigger an HPD disconnect; enable **Standby màn rời (Soft Standby)** in Settings instead.

---

## Why This Tool?

Although **TBH: Task Bar Hero** is a compact pixel idle RPG sitting on your Windows taskbar, it runs on the **Unity Engine** and continuously composites overlays through the Windows Desktop Window Manager (DWM). On modern laptops — especially gaming laptops running in **dGPU-Only** mode with high-refresh-rate displays — leaving the game running for 8–12 hours a day often causes:

* The CPU to stay in **Turbo Boost** continuously for a single background thread.
* The discrete NVIDIA GPU to remain stuck in mid-level performance states (**P4**), drawing 15–25 W unnecessarily.
* Background GPU apps such as live wallpapers (**Lively Wallpaper**) to keep rendering video frames even with the laptop lid closed.

**Taskbar Hero AFK Optimizer** automates every hardware-saving layer inside a modern **Windows 11 Settings / Microsoft PowerToys (WinUI 3 Fluent)** desktop interface — featuring Dark & Light Mica themes, 60 FPS animated controls and page transitions, live settings search, a custom app icon, full snapshot backup, and exact one-click restoration.

---

## Key Features

| Optimization Layer | When AFK Mode Is Enabled | When Restored to Normal |
| :--- | :--- | :--- |
| **Dedicated CPU Power Plan** | Clones your active plan into `TaskbarHero AFK`, disables Turbo Boost (`PERFBOOSTMODE = 0`), caps Max CPU (`35%–75%`, default `50%`), and sets `PERFEPP = 100%`. **Never modifies AC display timeout or lid-close action.** | Switches back to your exact original Power Plan (e.g., `Balanced`). |
| **E-Core Affinity & EcoQoS** | Queries Intel Hybrid CPU topology via Win32 `GetSystemCpuSetInformation`, pins `TaskBarHero.exe` to efficiency cores (E-Cores), lowers priority to `Below Normal`, and enables Windows 11 **EcoQoS**. | Restores original Affinity Mask, Priority Class, and disables EcoQoS. |
| **NVIDIA GPU Clock & Game FPS Cap** *(Admin / DRS)* | Caps GPU graphics clocks via `nvidia-smi -lgc 180,<max>` (default `480 MHz`) and lets you choose between **30 FPS cap** (via NVIDIA DRS profile for `TaskBarHero.exe`) or **Keep original FPS**. | Fully unlocks GPU clocks (`nvidia-smi -rgc`) and restores original per-app FPS profile settings. |
| **Smart Display Management** | **Auto-detects** Laptop eDP vs External HDMI/DisplayPort displays. Drops refresh rate to **`60 Hz`** (preserving resolution & DPI so macro coordinates never shift), lowers laptop brightness, or triggers optional **soft Standby** on external monitors without touching AC display timeout. | Restores original refresh rate (with automatic fallback to highest supported Hz if monitors were unplugged/switched) and original brightness. |
| **Background GPU App Pause** | Temporarily closes **Lively Wallpaper** (default) and optionally `Discord` / `Microsoft Edge`. Never interferes with remote desktop software. | Automatically relaunches only the apps that were running prior to AFK mode. |
| **Keep-Awake & 2-Tier Active Safety** | Asserts `ES_SYSTEM_REQUIRED` to prevent Modern Standby (S0) sleep when closing the lid. Tier 1 thermal alerts warn via log/toast/tray; Tier 2 emergency protection (sustained overheat or AC power loss + low battery) stops Macro → restores hardware → gently closes `TaskBarHero.exe` (+ optional safe shutdown). | Releases `ES_SYSTEM_REQUIRED` (`ES_CONTINUOUS`). |
| **System Specs Tab & Live Sparklines** | Dedicated **Thông số hệ thống** page with full static specs (OS/BIOS, CPU P/E-Core & cache, RAM sticks, GPU/driver/PCIe, displays & supported Hz, battery health/wear/cycles, disks, network, game process), 4 live 15-minute Sparkline charts, and 1-click Markdown report copy. | Always live. |
| **Presets, Custom Apps & Audio Mute** | 1-click **Day / Night / Custom** presets, custom `.exe` background app list (protected OS/remote-desktop blocklist), and exact Core Audio mute/restore (per-app `TaskBarHero.exe` or master endpoint). | Restores exact mute state & relaunches closed apps. |
| **System Tray & Session History** | Pure Win32 System Tray (`Shell_NotifyIconW`) keeps monitoring & timers running when minimized, plus balloon notifications, live session summary (duration, GPU Min/Avg/Max, Wh & estimated savings), and 20-session history (`data/session_history.json`). | Full exit via Tray right-click menu. |
| **Scheduled Restore, Macro Stop & Safe Shutdown** | Supports **Countdown** (`2 / 4 / 6 / 8 / 12h` presets or custom) and **Clock Time** (`HH:MM`). Executes in strict safe order: **Stop Macro → Restore System → Gently close `TaskBarHero.exe` → Clean Windows shutdown with 30s cancel window**. | Automatically cancels active schedules if you restore manually early. |

---

## Requirements

* **OS:** Windows 10 / Windows 11 (64-bit).
* **Python:** Python 3.10+ (pure standard library + `tkinter` + Win32 `ctypes` — **zero third-party `pip` runtime dependencies**).
* **GPU (optional):** NVIDIA driver with `nvidia-smi` in `PATH` for GPU telemetry and clock limiting.
* **Administrator Privileges:** Recommended for GPU clock capping and Power Plan management (all `.bat` launchers and the standalone `.exe` request UAC elevation automatically).

---

## Installation & Usage

### 1. Clone the Repository
```bash
git clone https://github.com/<your-username>/taskbarhero_afk_optimizer.git
cd taskbarhero_afk_optimizer
```

### 2. Launch the Desktop App (Recommended)
Double-click **`Start_AFK_Optimizer.bat`** in the project root (automatically elevates to Administrator and opens the GUI with no console window).

Or run directly via Python:
```powershell
$env:PYTHONPATH = "src"
python -m afk_optimizer
```

### 3. Command-Line Interface (CLI) & Task Scheduler
* **Enable AFK Mode:** run `scripts\afk_on.bat` or:
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli on
  ```
* **Restore Original State:** run `scripts\afk_off.bat` or:
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli off
  ```
* **Restore & Safe Shutdown (30s grace period):**
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli off --shutdown --delay 30
  ```
* **Print Live Status & Telemetry (JSON):**
  ```powershell
  $env:PYTHONPATH = "src"
  python -m afk_optimizer.cli status
  # Include full static hardware specs:
  python -m afk_optimizer.cli status --full
  ```

### 4. Build Standalone Windows Executable (`.exe`)
Requires `pyinstaller` (`pip install pyinstaller`):
```powershell
scripts\build.bat
```
The compiled standalone executable is generated at `build\TaskbarHero_AFK_Optimizer.exe` (excluded from Git via `.gitignore`).

### 5. Run Automated Tests
```powershell
python -m unittest discover -s tests -v
```

---

## Project Structure

```text
taskbarhero_afk_optimizer/
├── src/
│   └── afk_optimizer/
│       ├── __init__.py          # Package version (1.2.0)
│       ├── __main__.py          # Entry point for `python -m afk_optimizer`
│       ├── entry.py             # Entry point for PyInstaller standalone build
│       ├── core.py              # Hardware optimizer, telemetry & atomic restore engine
│       ├── sysinfo.py           # Zero-dependency static/live system specs & report formatter
│       ├── audio.py             # Pure ctypes Windows Core Audio COM mute/restore wrappers
│       ├── sessions.py          # Presets, SessionTracker/history & 2-tier ActiveSafetyGuard
│       ├── tray.py              # Pure Win32 Shell_NotifyIconW tray icon & notifications
│       ├── theme.py             # WinUI 3 Dark/Light palettes, fonts, DWM & app icon helpers
│       ├── animator.py          # Unified 60 FPS animation engine & easing curves
│       ├── ui.py                # Windows 11 Settings / PowerToys Fluent desktop interface
│       ├── widgets.py           # Animated Fluent controls (NavRail, Expander, Slider, Toggle, etc.)
│       ├── cli.py               # Unified CLI (`on`, `off`, `status`)
│       └── assets/
│           └── app_icon.ico     # Multi-resolution Windows app icon (16–256 px)
├── scripts/
│   ├── afk_on.bat               # 1-click Admin shortcut: enable AFK mode
│   ├── afk_off.bat              # 1-click Admin shortcut: restore original state
│   ├── build.bat                # 1-click PyInstaller build script -> build/
│   └── generate_icon.py         # Generates src/afk_optimizer/assets/app_icon.ico
├── tests/
│   ├── test_core.py             # Core engine, display profiles & shutdown order tests
│   ├── test_cli.py              # CLI commands & elevation tests
│   ├── test_widgets.py          # Custom WinUI widget tests
│   └── test_ui.py               # Desktop GUI, timer, macro & log sync tests
├── data/                        # (gitignored) Local config.json, state_backup.json & logs
├── build/                       # (gitignored) Compiled standalone .exe & build artifacts
├── Start_AFK_Optimizer.bat      # Main 1-click Admin GUI launcher
├── pyproject.toml               # Standard Python src-layout package configuration
├── .gitignore                   # Excludes local data/, build/, caches & secrets
└── README.md
```

---

## Hardware Safety Guarantees

1. **Atomic State Snapshot (`data/state_backup.json`):** Captures your exact pre-AFK configuration before touching any setting, and refuses to overwrite an active snapshot if AFK mode is already enabled.
2. **Original Power Plan Untouched:** All CPU throttling applies exclusively to the cloned `TaskbarHero AFK` scheme; your default `Balanced` plan and AC display timeout (`VIDEOIDLE`) are never altered.
3. **Crash & Power-Loss Safe:** Refresh rate changes (`ChangeDisplaySettingsW` with `flags=0`) and NVIDIA clock caps (`nvidia-smi -lgc`) are session-scoped — an unexpected reboot automatically reverts hardware to factory defaults.
4. **Save-Safe Scheduled Shutdown:** Always executes **Stop Macro → Restore Hardware → Gentle `TaskBarHero.exe` Close (no `/F`) → Disk/Cloud Sync Pause → Clean `shutdown /s /t 30` (no `/f`)**.

---

## Tips for Macro & Closed-Lid AFK Sessions

* Enable **AFK Mode** first and wait ~3 seconds before starting your macro so the `60 Hz` switch completes cleanly.
* Elevate the rear of the laptop on a flat, hard surface to keep bottom intake vents unobstructed while the lid is closed.
* Ensure Windows is configured with `Close lid action (Plugged in) = Do nothing` and no automatic Lock Screen (Windows blocks macro input when locked).
* Configure your macro executable (e.g., `tinytask.exe`) in the **Macro** section so it automatically stops before restoring or shutting down.

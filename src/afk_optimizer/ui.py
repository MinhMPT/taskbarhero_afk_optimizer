"""
Taskbar Hero AFK Optimizer — Main Desktop Interface (WinUI 3 Fluent Redesign).

Authentic Windows 11 Settings / Microsoft PowerToys experience built purely on
tkinter + Win32 ctypes (zero third-party runtime dependencies), featuring:
  - Seamless Mica-style Dark & Light themes with native Windows 11 DWM chrome
  - Sliding accent NavigationView rail & real-time settings search
  - SettingsCard / SettingsExpander hierarchy with rotating chevrons
  - Unified 60 FPS animation engine (page transitions, switches, sliders,
    segmented controls, thermal horizon bar, momentum scroll, and toast alerts)
"""

from __future__ import annotations

from collections import deque
import ctypes
from datetime import datetime, timedelta
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any, Optional

from .animator import AnimationEngine, ease_out_cubic, lerp
from .core import (
    AFKOptimizerEngine,
    OptimizerConfig,
    abort_shutdown,
    append_log,
    clear_log_file,
    get_cpu_topology,
    get_log_file_signature,
    is_admin,
    is_protected_process_name,
    read_log_file,
    read_telemetry,
    relaunch_as_admin,
    set_keep_awake,
    stop_macro_process,
)
from .sessions import (
    ActiveSafetyGuard,
    PRESET_VALUES,
    SessionTracker,
    apply_preset_to_config,
    clear_session_history,
    detect_preset_name,
    load_session_history,
)
from .sysinfo import format_hardware_report, format_uptime, read_static_hardware_info
from .tray import SystemTrayController
from .theme import (
    DARK_THEME,
    FontSet,
    ICONS,
    ThemePalette,
    apply_win11_window_style,
    apply_window_icon,
    get_theme,
    resolve_fonts,
    set_windows_app_id,
)
from .widgets import (
    AppEmblem,
    FluentCard,
    FluentEntry,
    FluentInfoBar,
    FluentNavigationRail,
    FluentNumberBox,
    FluentPageHeader,
    FluentSearchBox,
    FluentSlider,
    RoundedButton,
    SegmentedControl,
    SettingsCard,
    SettingsExpander,
    SmoothScrollFrame,
    SparklineChart,
    StatusPulseDot,
    ThermalHorizonBar,
    ToastBanner,
    ToggleSwitch,
)


# Enable crisp HiDPI rendering and explicit Taskbar AppUserModelID on Windows 10/11
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
set_windows_app_id()


class AFKOptimizerApp:
    """Windows 11 Settings / PowerToys style desktop app for Taskbar Hero AFK Optimizer."""

    def __init__(self, root: tk.Tk, enable_tray: Optional[bool] = None) -> None:
        self.root = root
        self.root.title("Taskbar Hero AFK Optimizer")
        apply_window_icon(self.root)
        self.root.geometry("1060x820")
        self.root.minsize(920, 720)

        self.config = OptimizerConfig.load()
        self.theme: ThemePalette = get_theme(self.config.ui_theme)
        self.fonts: FontSet = resolve_fonts(self.root)
        self.animator = AnimationEngine(self.root)
        setattr(self.root, "_afk_animator", self.animator)

        self.root.configure(bg=self.theme.bg_mica)
        apply_win11_window_style(self.root, self.theme)

        self.engine = AFKOptimizerEngine(self.config)
        self.admin_mode = is_admin()
        self.busy = False
        self.stop_event = threading.Event()
        self.thermal_warned = False
        self.current_page = "control"

        # Timer state
        self.timer_target_dt: Optional[datetime] = None
        self.timer_triggered = False
        self.shutdown_pending = False

        # Runtime caches (preserved across theme switches)
        self._last_telemetry: dict[str, Any] = {}
        self._static_hardware: dict[str, Any] = {}
        self._static_refreshing: bool = False
        self._spark_history: dict[str, deque[float]] = {
            "gpu_temp": deque(maxlen=300),
            "gpu_power": deque(maxlen=300),
            "cpu_pct": deque(maxlen=300),
            "ram_pct": deque(maxlen=300),
        }
        self._last_event_text: str = ""
        self._raw_log_text: str = ""
        self._log_file_sig: tuple[int, int] = (-1, -1)
        self._log_query: str = ""
        self._settings_query: str = ""
        self._custom_apps: list[str] = list(self.config.custom_background_apps)
        self._session_tracker = SessionTracker()
        self._safety_guard = ActiveSafetyGuard()
        self._emergency_running = False
        self._tray_notified_hide = False
        self._applying_preset = False
        self._tray: Optional[SystemTrayController] = None
        use_tray = (self.root.state() != "withdrawn") if enable_tray is None else bool(enable_tray)

        if self.engine.is_afk_active():
            bkp = self.engine.load_backup() or {}
            self._session_tracker.start(started_at=bkp.get("activated_at"))

        self.topo = get_cpu_topology()
        self.max_ecores = max(1, len(self.topo["e_cores"]))

        # Bound Tk variables
        self.var_cpu_plan = tk.BooleanVar(value=self.config.enable_cpu_power_plan)
        self.var_cpu_max = tk.IntVar(value=self.config.cpu_max_state_percent)

        self.var_proc_opt = tk.BooleanVar(value=self.config.enable_process_optimize)
        self.var_ecore_count = tk.IntVar(value=min(self.config.ecore_count, self.max_ecores))
        self.var_ecoqos = tk.BooleanVar(value=self.config.enable_ecoqos)

        self.var_gpu_lock = tk.BooleanVar(value=self.config.enable_gpu_clock_lock)
        self.var_gpu_max_mhz = tk.IntVar(value=self.config.gpu_max_clock_mhz)
        self.var_game_fps_mode = tk.StringVar(value=self.config.game_fps_mode)

        self.var_display_mode = tk.StringVar(value=self.config.display_profile_mode)
        self.var_refresh_drop = tk.BooleanVar(value=self.config.enable_refresh_rate_drop)
        self.var_brightness_drop = tk.BooleanVar(value=self.config.enable_brightness_drop)
        self.var_brightness_val = tk.IntVar(value=self.config.target_brightness_percent)
        self.var_ext_standby = tk.BooleanVar(value=self.config.enable_external_standby_on_afk)

        self.var_stop_lively = tk.BooleanVar(value=self.config.enable_stop_lively)
        self.var_stop_discord = tk.BooleanVar(value=self.config.enable_stop_discord)
        self.var_stop_edge = tk.BooleanVar(value=self.config.enable_stop_edge)

        self.var_keep_awake = tk.BooleanVar(value=self.config.enable_keep_awake)
        self.var_thermal_limit = tk.IntVar(value=self.config.thermal_alert_temp_c)
        self.var_thermal_emg_en = tk.BooleanVar(value=self.config.enable_thermal_emergency)
        self.var_thermal_emg_temp = tk.IntVar(value=self.config.thermal_emergency_temp_c)
        self.var_thermal_emg_hold = tk.StringVar(value=str(self.config.thermal_emergency_hold_sec))
        self.var_thermal_emg_sd = tk.BooleanVar(value=self.config.thermal_emergency_shutdown)
        self.var_bat_guard_en = tk.BooleanVar(value=self.config.enable_battery_guard)
        self.var_bat_guard_min = tk.IntVar(value=self.config.battery_guard_min_pct)

        self.var_audio_mute = tk.StringVar(value=self.config.audio_mute_mode)
        self.var_preset = tk.StringVar(value=detect_preset_name(self.config))
        self.var_min_to_tray = tk.BooleanVar(value=self.config.minimize_to_tray_on_close)

        self.var_timer_mode = tk.StringVar(value=self.config.timer_mode)
        self.var_timer_hours = tk.StringVar(value=str(self.config.timer_hours))
        self.var_timer_minutes = tk.StringVar(value=str(self.config.timer_minutes))
        self.var_clock_hour = tk.StringVar(value=f"{self.config.timer_clock_hour:02d}")
        self.var_clock_minute = tk.StringVar(value=f"{self.config.timer_clock_minute:02d}")
        self.var_timer_shutdown = tk.BooleanVar(value=self.config.timer_shutdown_after_restore)
        self.var_timer_close_game = tk.BooleanVar(value=self.config.timer_graceful_close_game)
        self.var_stop_macro = tk.BooleanVar(value=self.config.enable_stop_macro_on_restore)
        self.var_macro_path = tk.StringVar(value=self.config.macro_exe_path)

        self.var_ui_theme = tk.StringVar(value=self.theme.name)
        self.var_log_filter = tk.StringVar(value="all")

        # Per-build widget registries
        self._root_container: Optional[tk.Frame] = None
        self._setting_switches: list[ToggleSwitch] = []
        self._setting_controls: list[Any] = []
        self._setting_groups: list[tuple[tk.Label, list[tk.Widget]]] = []
        self._timer_switches: list[ToggleSwitch] = []
        self._timer_buttons: list[RoundedButton] = []
        self._timer_controls: list[Any] = []
        self._scroll_frames: dict[str, SmoothScrollFrame] = {}
        self._page_headers: dict[str, FluentPageHeader] = {}
        self._stage_size: tuple[int, int] = (792, 820)
        self._page_sizes: dict[str, tuple[int, int]] = {}
        self._resize_after_id: Optional[str] = None
        self._was_zoomed: bool = False
        self._timer_after_id: Optional[str] = None
        self._label_cache: dict[int, tuple[str, Optional[str]]] = {}
        self.sys_labels: dict[str, tk.Label] = {}
        self.spark_charts: dict[str, SparklineChart] = {}
        self._sys_ram_list: Optional[tk.Frame] = None
        self._sys_disp_list: Optional[tk.Frame] = None
        self._sys_disk_list: Optional[tk.Frame] = None
        self._sys_net_list: Optional[tk.Frame] = None
        self._sys_gpu_list: Optional[tk.Frame] = None
        self._sys_history_list: Optional[tk.Frame] = None
        self._custom_apps_list: Optional[tk.Frame] = None

        self._build_layout()
        self._switch_page("control", animate=False)
        self._sync_mode_ui()
        self._sync_timer_ui()
        self._refresh_custom_apps_ui()
        self._refresh_session_history_ui()

        if use_tray:
            self._init_tray()

        # Load full persisted log history from data/afk_optimizer.log immediately on startup
        self._reload_log_from_file(force=True)

        if self.engine.is_afk_active() and self.config.enable_keep_awake:
            set_keep_awake(True)
            backup = self.engine.load_backup() or {}
            self._set_last_event(
                f"Chế độ treo máy đang bật từ {backup.get('activated_at', '?')}. "
                "Chọn Quay về trạng thái ban đầu bất cứ lúc nào."
            )
        elif not self._last_event_text:
            self._set_last_event(
                f"Sẵn sàng với {len(self.topo['p_cores'])} luồng hiệu năng và {len(self.topo['e_cores'])} nhân tiết kiệm."
            )

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Destroy>", self._on_root_destroy, add="+")
        self.root.report_callback_exception = self._handle_tk_exception

        self.telemetry_thread = threading.Thread(target=self._telemetry_loop, daemon=True)
        self.telemetry_thread.start()
        self._refresh_static_hardware(silent=True)
        self._timer_after_id = self.root.after(1000, self._timer_tick)

    # ------------------------------------------------------------------
    # Theme Rebuild & Chrome Helpers
    # ------------------------------------------------------------------

    def _on_theme_change(self, theme_name: str) -> None:
        resolved = get_theme(theme_name)
        if resolved.name == self.theme.name:
            return
        self._apply_theme(resolved.name)

    def _toggle_theme_quick(self) -> None:
        next_name = "light" if self.theme.is_dark else "dark"
        self.var_ui_theme.set(next_name)
        self._apply_theme(next_name)

    def _apply_theme(self, theme_name: str) -> None:
        saved_page = self.current_page
        saved_event = self._last_event_text
        saved_telemetry = dict(self._last_telemetry)
        saved_log_text = self._raw_log_text
        saved_settings_q = self._settings_query

        self.animator.cancel_all()
        self._cancel_stage_resize()
        self.theme = get_theme(theme_name)
        self.config.ui_theme = self.theme.name
        self.config.save()

        self.root.configure(bg=self.theme.bg_mica)
        apply_win11_window_style(self.root, self.theme)

        if self._root_container is not None:
            self._root_container.destroy()
            self._root_container = None

        self._setting_switches.clear()
        self._setting_controls.clear()
        self._setting_groups.clear()
        self._timer_switches.clear()
        self._timer_buttons.clear()
        self._timer_controls.clear()
        self._scroll_frames.clear()
        self._page_headers.clear()
        self._page_sizes.clear()
        self._label_cache.clear()
        self.sys_labels.clear()
        self.spark_charts.clear()

        self._build_layout()
        self._switch_page(saved_page, animate=False)
        self._sync_mode_ui()
        self._sync_timer_ui()
        self._refresh_custom_apps_ui()
        self._refresh_session_history_ui()
        self._refresh_live_session_ui()

        if saved_log_text:
            self._raw_log_text = saved_log_text
            self._render_log_view()
        if saved_event:
            self._set_last_event(saved_event)
        if self._static_hardware:
            self._render_static_hardware(self._static_hardware)
        for key, chart in self.spark_charts.items():
            chart.set_history(list(self._spark_history.get(key, ())))
        if saved_telemetry:
            self._update_telemetry_ui(saved_telemetry, record_spark=False)
        if saved_settings_q:
            self._filter_settings(saved_settings_q)

        label = "Chế độ sáng" if not self.theme.is_dark else "Chế độ tối"
        self._toast(f"Đã chuyển sang {label}", severity="info")

    def _toast(self, message: str, severity: str = "info") -> None:
        try:
            self.toast.show(message, severity=severity)
        except Exception:
            pass

    def _section_heading(self, parent: tk.Widget, text: str, pady: tuple[int, int] = (18, 8)) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            font=self.fonts.f_body(10, "bold"),
            fg=self.theme.ink_primary,
            bg=self.theme.bg_stage,
            anchor="w",
        )
        lbl.pack(fill=tk.X, pady=pady)
        return lbl

    # ------------------------------------------------------------------
    # Shell Layout: Seamless Mica Navigation Pane + Layered Stage
    # ------------------------------------------------------------------

    def _build_layout(self) -> None:
        t = self.theme
        shell = tk.Frame(self.root, bg=t.bg_mica)
        shell.pack(fill=tk.BOTH, expand=True)
        self._root_container = shell

        # Left NavigationView Pane (268px)
        rail = tk.Frame(shell, bg=t.bg_mica, width=268)
        rail.pack(side=tk.LEFT, fill=tk.Y)
        rail.pack_propagate(False)

        # Crisp 1px vertical separator
        tk.Frame(shell, bg=t.border_divider, width=1).pack(side=tk.LEFT, fill=tk.Y)

        # Right Layered Content Stage
        self.stage = tk.Frame(shell, bg=t.bg_stage)
        self.stage.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self._pages_host = tk.Frame(self.stage, bg=t.bg_stage)
        self._pages_host.pack(fill=tk.BOTH, expand=True)
        self._pages_host.bind("<Configure>", self._on_pages_host_configure)

        self._build_rail(rail)

        # Pages (control, system & settings use SmoothScrollFrame; log fills height)
        ctrl_scroll = SmoothScrollFrame(self._pages_host, theme=t, animator=self.animator)
        sys_scroll = SmoothScrollFrame(self._pages_host, theme=t, animator=self.animator)
        set_scroll = SmoothScrollFrame(self._pages_host, theme=t, animator=self.animator)
        log_frame = tk.Frame(self._pages_host, bg=t.bg_stage)

        self._scroll_frames["control"] = ctrl_scroll
        self._scroll_frames["system"] = sys_scroll
        self._scroll_frames["settings"] = set_scroll
        self.pages: dict[str, tk.Frame] = {
            "control": ctrl_scroll,
            "system": sys_scroll,
            "settings": set_scroll,
            "log": log_frame,
        }
        # Pre-place pages with explicit pixel dims so window resize only re-layouts the active page!
        pw, ph = self._stage_size
        for k, frame in self.pages.items():
            frame.place(x=0, y=0, width=pw, height=ph)
            self._page_sizes[k] = (pw, ph)

        ctrl_inner = tk.Frame(ctrl_scroll.content, bg=t.bg_stage, padx=30, pady=24)
        ctrl_inner.pack(fill=tk.BOTH, expand=True)
        self._build_control_page(ctrl_inner)

        sys_inner = tk.Frame(sys_scroll.content, bg=t.bg_stage, padx=30, pady=24)
        sys_inner.pack(fill=tk.BOTH, expand=True)
        self._build_system_page(sys_inner)

        set_inner = tk.Frame(set_scroll.content, bg=t.bg_stage, padx=30, pady=24)
        set_inner.pack(fill=tk.BOTH, expand=True)
        self._build_settings_page(set_inner)

        log_inner = tk.Frame(log_frame, bg=t.bg_stage, padx=30, pady=24)
        log_inner.pack(fill=tk.BOTH, expand=True)
        self._build_log_page(log_inner)

        # Floating WinUI ToastBanner on top of stage
        self.toast = ToastBanner(self.stage, theme=t, fonts=self.fonts, animator=self.animator)

    def _build_rail(self, rail: tk.Frame) -> None:
        t = self.theme
        f = self.fonts
        inner = tk.Frame(rail, bg=t.bg_mica, padx=16, pady=20)
        inner.pack(fill=tk.BOTH, expand=True)

        # Brand Header
        brand = tk.Frame(inner, bg=t.bg_mica)
        brand.pack(fill=tk.X, pady=(0, 16))
        self.app_emblem = AppEmblem(brand, size=36, theme=t, fonts=f, parent_bg=t.bg_mica)
        self.app_emblem.pack(side=tk.LEFT, padx=(2, 11))

        brand_txt = tk.Frame(brand, bg=t.bg_mica)
        brand_txt.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            brand_txt,
            text="Taskbar Hero",
            font=f.f_display(13, "bold"),
            fg=t.ink_primary,
            bg=t.bg_mica,
            anchor="w",
        ).pack(fill=tk.X)

        status_row = tk.Frame(brand_txt, bg=t.bg_mica)
        status_row.pack(fill=tk.X, pady=(1, 0))
        self.status_dot = StatusPulseDot(status_row, theme=t, animator=self.animator, parent_bg=t.bg_mica, size=10)
        self.status_dot.pack(side=tk.LEFT, padx=(0, 5))
        self.lbl_rail_status = tk.Label(
            status_row,
            text="Chế độ bình thường",
            font=f.f_body(8),
            fg=t.ink_muted,
            bg=t.bg_mica,
            anchor="w",
        )
        self.lbl_rail_status.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Settings Search Box (PowerToys / Windows 11 Settings style)
        self.settings_search = FluentSearchBox(
            inner,
            placeholder="Tìm kiếm cài đặt...",
            on_change=self._on_settings_search,
            theme=t,
            fonts=f,
        )
        self.settings_search.pack(fill=tk.X, pady=(0, 16))

        # NavigationView Rail with sliding vertical accent pill
        self.nav_rail = FluentNavigationRail(
            inner,
            items=[
                ("control", ICONS["home"], "Tổng quan"),
                ("system", ICONS["system"], "Thông số hệ thống"),
                ("settings", ICONS["settings"], "Cài đặt phần cứng"),
                ("log", ICONS["log"], "Nhật ký hoạt động"),
            ],
            on_select=lambda key: self._switch_page(key, animate=True),
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_mica,
        )
        self.nav_rail.pack(fill=tk.X)

        # Quiet hardware topology caption
        tk.Frame(inner, bg=t.border_divider, height=1).pack(fill=tk.X, pady=(18, 14))
        topo_card = FluentCard(inner, theme=t, padx=12, pady=10, bg_color=t.bg_card_secondary, border_color=t.border_divider)
        topo_card.pack(fill=tk.X)
        tk.Label(
            topo_card,
            text="Cấu hình CPU phát hiện",
            font=f.f_body(8, "bold"),
            fg=t.ink_muted,
            bg=t.bg_card_secondary,
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            topo_card,
            text=f"{len(self.topo['p_cores'])} luồng hiệu năng, {len(self.topo['e_cores'])} nhân tiết kiệm",
            font=f.f_body(9),
            fg=t.ink_secondary,
            bg=t.bg_card_secondary,
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 0))

        # Bottom Utility Footer (Theme switch + Admin badge/action)
        bottom = tk.Frame(inner, bg=t.bg_mica)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)

        theme_icon = ICONS["light"] if t.is_dark else ICONS["dark"]
        theme_lbl = "Chuyển sang giao diện sáng" if t.is_dark else "Chuyển sang giao diện tối"
        RoundedButton(
            bottom,
            text=theme_lbl,
            command=self._toggle_theme_quick,
            bg_color=t.bg_mica,
            hover_color=t.bg_nav_hover,
            fg_color=t.ink_secondary,
            border_color=t.border_divider,
            height=36,
            radius=6,
            font=f.f_body(9),
            parent_bg=t.bg_mica,
            align="left",
            icon=theme_icon,
            icon_font=f.f_icon(11),
            theme=t,
            animator=self.animator,
        ).pack(fill=tk.X, pady=(0, 8))

        if self.admin_mode:
            badge = tk.Frame(bottom, bg=t.sage_bg, highlightbackground=t.sage_border, highlightthickness=1, padx=10, pady=7)
            badge.pack(fill=tk.X)
            if f.icon:
                tk.Label(badge, text=ICONS["shield"], font=f.f_icon(10), fg=t.sage, bg=t.sage_bg).pack(side=tk.LEFT, padx=(0, 7))
            tk.Label(
                badge,
                text="Quyền quản trị viên",
                font=f.f_body(8, "bold"),
                fg=t.sage,
                bg=t.sage_bg,
                anchor="w",
            ).pack(side=tk.LEFT)
        else:
            RoundedButton(
                bottom,
                text="Mở lại bằng quyền quản trị",
                command=self._elevate_now,
                bg_color=t.amber,
                hover_color=t.amber_hover,
                fg_color="#111111",
                height=38,
                radius=6,
                font=f.f_body(9, "bold"),
                parent_bg=t.bg_mica,
                icon=ICONS["shield"],
                icon_font=f.f_icon(10),
                theme=t,
                animator=self.animator,
            ).pack(fill=tk.X)

    # ------------------------------------------------------------------
    # Page 1: Tổng quan (Dashboard + Hero Toggle + Telemetry Grid + Timer + Macro)
    # ------------------------------------------------------------------

    def _build_control_page(self, page: tk.Frame) -> None:
        t = self.theme
        f = self.fonts

        # Page Title (Retained-mode FluentPageHeader with smooth entrance)
        hdr_ctrl = FluentPageHeader(
            page,
            title="Tổng quan",
            subtitle="Tối ưu phần cứng an toàn, bảo vệ nhiệt độ GPU/CPU và khôi phục chính xác 100%.",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        hdr_ctrl.pack(fill=tk.X, pady=(0, 14))
        self._page_headers["control"] = hdr_ctrl

        # Hero Status & Master Action Card
        self.hero_card = FluentCard(page, theme=t, padx=20, pady=18)
        self.hero_card.pack(fill=tk.X)

        hero_top = tk.Frame(self.hero_card, bg=t.bg_card)
        hero_top.pack(fill=tk.X)

        hero_left = tk.Frame(hero_top, bg=t.bg_card)
        hero_left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 18))

        title_row = tk.Frame(hero_left, bg=t.bg_card)
        title_row.pack(fill=tk.X)
        self._lbl_hero_icon = tk.Label(
            title_row,
            text=ICONS["power"] if f.icon else "◉",
            font=f.f_icon(15) if f.icon else f.f_display(14, "bold"),
            fg=t.accent,
            bg=t.bg_card,
        )
        self._lbl_hero_icon.pack(side=tk.LEFT, padx=(0, 10))
        self.lbl_hero_title = tk.Label(
            title_row,
            text="Chế độ bình thường",
            font=f.f_display(16, "bold"),
            fg=t.ink_primary,
            bg=t.bg_card,
            anchor="w",
        )
        self.lbl_hero_title.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.lbl_hero_desc = tk.Label(
            hero_left,
            text="Giảm xung CPU, khóa xung GPU, hạ màn hình về 60 Hz và giữ nguyên thời gian chờ màn hình khi sạc.",
            font=f.f_body(9),
            fg=t.ink_secondary,
            bg=t.bg_card,
            anchor="w",
            justify=tk.LEFT,
            wraplength=390,
        )
        self.lbl_hero_desc.pack(fill=tk.X, pady=(6, 0))

        self.btn_master = RoundedButton(
            hero_top,
            text="Bật chế độ treo máy",
            command=self._on_master_toggle,
            bg_color=t.accent,
            hover_color=t.accent_hover,
            pressed_color=t.accent_pressed,
            fg_color=t.ink_on_accent,
            border_color=t.accent,
            height=48,
            width=232,
            radius=6,
            font=f.f_body(10, "bold"),
            parent_bg=t.bg_card,
            icon=ICONS["power"],
            icon_font=f.f_icon(11),
            theme=t,
            animator=self.animator,
        )
        self.btn_master.pack(side=tk.RIGHT, anchor="center")

        tk.Frame(self.hero_card, bg=t.border_divider, height=1).pack(fill=tk.X, pady=(16, 12))

        self.thermal_bar = ThermalHorizonBar(
            self.hero_card,
            parent_bg=t.bg_card,
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        self.thermal_bar.pack(fill=tk.X)

        # Quick Preset selector + Live Session summary strip
        preset_row = tk.Frame(self.hero_card, bg=t.bg_card)
        preset_row.pack(fill=tk.X, pady=(12, 0))
        tk.Label(
            preset_row,
            text="Cấu hình nhanh:",
            font=f.f_body(8, "bold"),
            fg=t.ink_muted,
            bg=t.bg_card,
        ).pack(side=tk.LEFT, padx=(0, 8))
        seg_hero_preset = SegmentedControl(
            preset_row,
            variable=self.var_preset,
            options=[("day", "Ban ngày"), ("night", "Đêm siêu mát"), ("custom", "Tùy chỉnh")],
            command=self._on_preset_selected,
            height=28,
            segment_width=94,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card,
        )
        seg_hero_preset.pack(side=tk.LEFT)
        self._setting_controls.append(seg_hero_preset)

        self.lbl_live_session = tk.Label(
            preset_row,
            text="",
            font=f.f_body(8),
            fg=t.amber,
            bg=t.bg_card,
            anchor="e",
        )
        self.lbl_live_session.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(10, 0))

        # Live Telemetry 4-Tile Grid
        self._section_heading(page, "Thông số phần cứng trực tiếp", pady=(18, 8))
        grid = tk.Frame(page, bg=t.bg_stage)
        grid.pack(fill=tk.X)
        for col in range(4):
            grid.columnconfigure(col, weight=1, uniform="tile")

        self.metric_labels: dict[str, tk.Label] = {}

        # Tile 1: GPU
        tile_gpu = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_gpu.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self._tile_header(tile_gpu, ICONS["gpu"], "Đồ họa GPU")
        self.metric_labels["gpu_temp"] = self._tile_primary(tile_gpu, "—")
        self.metric_labels["gpu_power"] = self._tile_kv(tile_gpu, "Công suất")
        self.metric_labels["gpu_clock"] = self._tile_kv(tile_gpu, "Xung nhịp")
        self.metric_labels["gpu_vram"] = self._tile_kv(tile_gpu, "VRAM")
        self.metric_labels["gpu_pstate_util"] = self._tile_kv(tile_gpu, "P-State / Tải")

        # Tile 2: CPU & Game
        tile_cpu = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_cpu.grid(row=0, column=1, sticky="nsew", padx=6)
        self._tile_header(tile_cpu, ICONS["cpu"], "CPU & Game")
        self.metric_labels["cpu_perf"] = self._tile_primary(tile_cpu, "—")
        self.metric_labels["cpu_total"] = self._tile_kv(tile_cpu, "Tải CPU")
        self.metric_labels["sys_ram"] = self._tile_kv(tile_cpu, "RAM hệ thống")
        self.metric_labels["game_state"] = self._tile_kv(tile_cpu, "TaskBarHero")

        # Tile 3: Display
        tile_disp = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_disp.grid(row=0, column=2, sticky="nsew", padx=6)
        self._tile_header(tile_disp, ICONS["display"], "Màn hình")
        self.metric_labels["display_hz"] = self._tile_primary(tile_disp, "—")
        self.metric_labels["display_out"] = self._tile_kv(tile_disp, "Ngõ ra")
        self.metric_labels["display_res"] = self._tile_kv(tile_disp, "Độ phân giải")

        # Tile 4: Power & Battery
        tile_pwr = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_pwr.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        self._tile_header(tile_pwr, ICONS["battery"], "Nguồn & Pin")
        self.metric_labels["battery"] = self._tile_primary(tile_pwr, "—")
        self.metric_labels["power_plan"] = self._tile_kv(tile_pwr, "Power Plan")
        self.metric_labels["battery_health"] = self._tile_kv(tile_pwr, "Sức khỏe pin")

        # Section: Scheduled Safe Shutdown Expander
        self._section_heading(page, "Tự động hóa", pady=(18, 8))

        timer_exp = SettingsExpander(
            page,
            title="Hẹn giờ tắt máy an toàn",
            subtitle="Chưa đặt lịch",
            icon=ICONS["timer"],
            expanded=True,
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        timer_exp.pack(fill=tk.X, pady=(0, 8))

        # Keep direct reference for status text updates
        self.lbl_timer_status = tk.Label(
            timer_exp.control_frame,
            text="Chưa đặt lịch",
            font=f.f_body(9, "bold"),
            fg=t.ink_muted,
            bg=t.bg_card,
        )
        self.lbl_timer_status.pack(side=tk.LEFT, padx=(0, 12))

        self.btn_timer_toggle = RoundedButton(
            timer_exp.control_frame,
            text="Bật hẹn giờ",
            command=self._on_timer_toggle,
            bg_color=t.bg_control,
            hover_color=t.bg_control_hover,
            fg_color=t.ink_primary,
            border_color=t.accent,
            height=34,
            width=126,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_card,
            theme=t,
            animator=self.animator,
        )
        self.btn_timer_toggle.pack(side=tk.LEFT)

        self.btn_abort_shutdown = RoundedButton(
            timer_exp.control_frame,
            text="Hủy tắt máy",
            command=self._on_abort_shutdown,
            bg_color=t.coral,
            hover_color=t.coral_hover,
            fg_color="#FFFFFF",
            border_color=t.coral,
            height=34,
            width=116,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_card,
            theme=t,
            animator=self.animator,
        )

        # Row 1: Quick duration presets
        r_presets = timer_exp.add_row(
            "Chọn nhanh thời gian",
            "Đặt chế độ đếm ngược chỉ với một chạm.",
        )
        for hrs in (2, 4, 6, 8, 12):
            b = RoundedButton(
                r_presets,
                text=f"{hrs}h",
                command=lambda h=hrs: self._apply_preset_hours(h),
                bg_color=t.bg_control,
                hover_color=t.bg_control_hover,
                fg_color=t.ink_primary,
                border_color=t.border_control,
                height=30,
                width=48,
                radius=6,
                font=f.f_body(9, "bold"),
                parent_bg=t.bg_card_secondary,
                theme=t,
                animator=self.animator,
            )
            b.pack(side=tk.LEFT, padx=(4, 0))
            self._timer_buttons.append(b)

        # Row 2: Countdown vs Clock Time selector
        r_mode = timer_exp.add_row(
            "Chế độ hẹn giờ",
            "Chọn đếm ngược theo khoảng thời gian hoặc đúng giờ trong ngày.",
        )
        seg_tmode = SegmentedControl(
            r_mode,
            variable=self.var_timer_mode,
            options=[("countdown", "Đếm ngược"), ("clock", "Đúng giờ")],
            command=lambda _v: self._save_config(),
            height=30,
            segment_width=86,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        seg_tmode.pack(side=tk.LEFT, padx=(0, 12))
        self._timer_controls.append(seg_tmode)

        nb_h = FluentNumberBox(r_mode, self.var_timer_hours, 0, 24, width=3, command=self._save_config, theme=t, fonts=f)
        nb_h.pack(side=tk.LEFT)
        tk.Label(r_mode, text="g", font=f.f_body(8), fg=t.ink_muted, bg=t.bg_card_secondary).pack(side=tk.LEFT, padx=(3, 6))
        nb_m = FluentNumberBox(r_mode, self.var_timer_minutes, 0, 59, width=3, command=self._save_config, theme=t, fonts=f)
        nb_m.pack(side=tk.LEFT)
        tk.Label(r_mode, text="p", font=f.f_body(8), fg=t.ink_muted, bg=t.bg_card_secondary).pack(side=tk.LEFT, padx=(3, 12))

        nb_ch = FluentNumberBox(r_mode, self.var_clock_hour, 0, 23, width=3, fmt="%02.0f", command=self._save_config, theme=t, fonts=f)
        nb_ch.pack(side=tk.LEFT)
        tk.Label(r_mode, text=":", font=f.f_body(9, "bold"), fg=t.ink_secondary, bg=t.bg_card_secondary).pack(side=tk.LEFT, padx=2)
        nb_cm = FluentNumberBox(r_mode, self.var_clock_minute, 0, 59, width=3, fmt="%02.0f", command=self._save_config, theme=t, fonts=f)
        nb_cm.pack(side=tk.LEFT)
        self._timer_controls.extend([nb_h, nb_m, nb_ch, nb_cm])

        # Row 3: Shutdown after restore
        r_sd = timer_exp.add_row(
            "Tắt máy sau khi khôi phục",
            "Giữ khoảng chờ an toàn 30 giây để bạn có thể hủy nếu cần.",
        )
        sw_sd = ToggleSwitch(r_sd, self.var_timer_shutdown, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_sd.pack(side=tk.RIGHT)
        self._timer_switches.append(sw_sd)

        # Row 4: Graceful close game
        r_cg = timer_exp.add_row(
            "Đóng nhẹ TaskBarHero để lưu tiến độ",
            "Gửi lệnh đóng bình thường (không force-kill) trước khi tắt máy.",
        )
        sw_cg = ToggleSwitch(r_cg, self.var_timer_close_game, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_cg.pack(side=tk.RIGHT)
        self._timer_switches.append(sw_cg)

        # Macro Expander
        macro_exp = SettingsExpander(
            page,
            title="Ứng dụng Macro",
            subtitle="Tự động dừng công cụ Macro trước khi khôi phục hoặc tắt máy.",
            icon=ICONS["macro"],
            expanded=True,
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        macro_exp.pack(fill=tk.X, pady=(0, 12))
        tk.Label(
            macro_exp.control_frame,
            text="Tự dừng khi kết thúc",
            font=f.f_body(8),
            fg=t.ink_secondary,
            bg=t.bg_card,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ToggleSwitch(
            macro_exp.control_frame,
            self.var_stop_macro,
            command=self._save_config,
            parent_bg=t.bg_card,
            theme=t,
            animator=self.animator,
        ).pack(side=tk.RIGHT)

        r_mc = macro_exp.add_row("Đường dẫn tệp thực thi", "Ví dụ: tinytask.exe hoặc chọn trực tiếp tệp .exe.")
        ent_mc = FluentEntry(
            r_mc,
            variable=self.var_macro_path,
            theme=t,
            fonts=f,
            on_focus_out=self._save_config,
        )
        ent_mc.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        ent_mc.configure(width=230)

        RoundedButton(
            r_mc,
            text="Chọn tệp",
            command=self._browse_macro_exe,
            bg_color=t.bg_control,
            hover_color=t.bg_control_hover,
            fg_color=t.ink_primary,
            border_color=t.border_control,
            height=34,
            width=96,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_card_secondary,
            icon=ICONS["folder"],
            icon_font=f.f_icon(10),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.LEFT, padx=(0, 6))

        RoundedButton(
            r_mc,
            text="Dừng ngay",
            command=self._on_stop_macro_now,
            bg_color=t.amber_bg,
            hover_color=t.amber_border,
            fg_color=t.amber,
            border_color=t.amber_border,
            height=34,
            width=102,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_card_secondary,
            icon=ICONS["stop"],
            icon_font=f.f_icon(9),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.RIGHT)

        # Quiet Last-Event Strip
        ev_card = FluentCard(page, theme=t, padx=14, pady=9, bg_color=t.bg_card_secondary, border_color=t.border_divider)
        ev_card.pack(fill=tk.X, pady=(4, 4))
        if f.icon:
            tk.Label(ev_card, text=ICONS["info"], font=f.f_icon(10), fg=t.ink_muted, bg=t.bg_card_secondary).pack(side=tk.LEFT, padx=(0, 8))
        self.lbl_last_event = tk.Label(
            ev_card,
            text="",
            font=f.f_body(8),
            fg=t.ink_muted,
            bg=t.bg_card_secondary,
            anchor="w",
        )
        self.lbl_last_event.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _tile_header(self, parent: tk.Widget, icon: str, title: str) -> None:
        t = self.theme
        f = self.fonts
        hdr = tk.Frame(parent, bg=t.bg_card)
        hdr.pack(fill=tk.X, pady=(0, 6))
        if f.icon:
            tk.Label(hdr, text=icon, font=f.f_icon(11), fg=t.accent, bg=t.bg_card).pack(side=tk.LEFT, padx=(0, 6))
        tk.Label(hdr, text=title, font=f.f_body(8, "bold"), fg=t.ink_muted, bg=t.bg_card, anchor="w").pack(side=tk.LEFT)

    def _tile_primary(self, parent: tk.Widget, text: str) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            font=self.fonts.f_display(15, "bold"),
            fg=self.theme.ink_primary,
            bg=self.theme.bg_card,
            anchor="w",
        )
        lbl.pack(fill=tk.X, pady=(0, 6))
        return lbl

    def _tile_kv(self, parent: tk.Widget, key: str) -> tk.Label:
        t = self.theme
        r = tk.Frame(parent, bg=t.bg_card)
        r.pack(fill=tk.X, pady=1)
        tk.Label(r, text=key, font=self.fonts.f_body(8), fg=t.ink_muted, bg=t.bg_card).pack(side=tk.LEFT)
        val = tk.Label(r, text="—", font=self.fonts.f_body(8, "bold"), fg=t.ink_secondary, bg=t.bg_card)
        val.pack(side=tk.RIGHT)
        return val

    # ------------------------------------------------------------------
    # Page: Thông số hệ thống (Full Hardware Specs + Live Sparklines)
    # ------------------------------------------------------------------

    def _sys_kv(self, parent: tk.Widget, key_id: str, label: str, default: str = "—") -> tk.Label:
        t = self.theme
        row = tk.Frame(parent, bg=t.bg_card_secondary, padx=20, pady=6)
        row.pack(fill=tk.X)
        tk.Label(row, text=label, font=self.fonts.f_body(9), fg=t.ink_muted, bg=t.bg_card_secondary, anchor="w").pack(side=tk.LEFT)
        val = tk.Label(
            row,
            text=default,
            font=self.fonts.f_body(9, "bold"),
            fg=t.ink_primary,
            bg=t.bg_card_secondary,
            anchor="e",
            justify=tk.RIGHT,
            wraplength=460,
        )
        val.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(16, 0))
        self.sys_labels[key_id] = val
        return val

    def _build_system_page(self, page: tk.Frame) -> None:
        t = self.theme
        f = self.fonts

        # Top header with Refresh + Copy Report buttons
        hdr_row = tk.Frame(page, bg=t.bg_stage)
        hdr_row.pack(fill=tk.X, pady=(0, 12))

        hdr_sys = FluentPageHeader(
            hdr_row,
            title="Thông số hệ thống",
            subtitle="Cấu hình phần cứng đầy đủ, cảm biến trực tiếp và biểu đồ lịch sử ~15 phút gần nhất.",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        hdr_sys.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._page_headers["system"] = hdr_sys

        btn_box = tk.Frame(hdr_row, bg=t.bg_stage)
        btn_box.pack(side=tk.RIGHT, anchor="s", pady=(0, 6))

        RoundedButton(
            btn_box,
            text="Làm mới phần cứng",
            command=lambda: self._refresh_static_hardware(silent=False),
            bg_color=t.bg_control,
            hover_color=t.bg_control_hover,
            fg_color=t.ink_primary,
            border_color=t.border_control,
            height=34,
            width=150,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_stage,
            icon=ICONS["refresh"],
            icon_font=f.f_icon(10),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.LEFT, padx=(0, 6))

        RoundedButton(
            btn_box,
            text="Sao chép báo cáo",
            command=self._copy_hardware_report,
            bg_color=t.accent_subtle,
            hover_color=t.bg_card_hover,
            fg_color=t.accent,
            border_color=t.accent,
            height=34,
            width=142,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_stage,
            icon=ICONS["copy"],
            icon_font=f.f_icon(10),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.LEFT)

        # 2x2 Live Sparkline Grid
        self._section_heading(page, "Biểu đồ trực tiếp (~15 phút gần nhất)", pady=(4, 8))
        sg = tk.Frame(page, bg=t.bg_stage)
        sg.pack(fill=tk.X, pady=(0, 8))
        sg.columnconfigure(0, weight=1, uniform="sp")
        sg.columnconfigure(1, weight=1, uniform="sp")

        c_temp = SparklineChart(sg, "Nhiệt độ GPU", " °C", line_color=t.amber, y_min=25.0, y_max=95.0, theme=t, fonts=f, parent_bg=t.bg_stage)
        c_temp.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 10))
        c_pwr = SparklineChart(sg, "Công suất GPU", " W", line_color=t.accent, y_min=0.0, y_max=None, decimals=1, theme=t, fonts=f, parent_bg=t.bg_stage)
        c_pwr.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 10))
        c_cpu = SparklineChart(sg, "Tải CPU", "%", line_color=t.sage, y_min=0.0, y_max=100.0, decimals=1, theme=t, fonts=f, parent_bg=t.bg_stage)
        c_cpu.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        c_ram = SparklineChart(sg, "Bộ nhớ RAM", "%", line_color=t.coral_text if t.is_dark else t.coral, y_min=0.0, y_max=100.0, decimals=1, theme=t, fonts=f, parent_bg=t.bg_stage)
        c_ram.grid(row=1, column=1, sticky="nsew", padx=(6, 0))

        self.spark_charts = {
            "gpu_temp": c_temp,
            "gpu_power": c_pwr,
            "cpu_pct": c_cpu,
            "ram_pct": c_ram,
        }

        # Detailed Hardware Expanders (8 groups)
        self._section_heading(page, "Chi tiết phần cứng & hệ thống", pady=(14, 8))

        # 1. System & Windows
        exp_sys = SettingsExpander(page, "Hệ thống & Windows", "Model máy, BIOS, phiên bản Windows và thời gian hoạt động.", icon=ICONS["system"], expanded=True, theme=t, fonts=f, animator=self.animator)
        exp_sys.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_sys.body_frame, "sys_model", "Hãng / Model")
        self._sys_kv(exp_sys.body_frame, "sys_bios", "Phiên bản BIOS")
        self._sys_kv(exp_sys.body_frame, "sys_os", "Hệ điều hành")
        self._sys_kv(exp_sys.body_frame, "sys_host", "Hostname / Kiến trúc")
        self._sys_kv(exp_sys.body_frame, "sys_uptime", "Thời gian hoạt động (Uptime)")
        self._sys_kv(exp_sys.body_frame, "sys_collected", "Lần quét phần cứng tĩnh")

        # 2. CPU
        exp_cpu = SettingsExpander(page, "Bộ xử lý (CPU)", "Cấu trúc P-Core / E-Core, cache, xung nhịp và tải hiện tại.", icon=ICONS["cpu"], expanded=True, theme=t, fonts=f, animator=self.animator)
        exp_cpu.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_cpu.body_frame, "cpu_name", "Tên vi xử lý")
        self._sys_kv(exp_cpu.body_frame, "cpu_cores", "Số nhân / Luồng")
        self._sys_kv(exp_cpu.body_frame, "cpu_topo", "Phân bổ P-Core / E-Core", f"{len(self.topo['p_cores'])} P-Core / {len(self.topo['e_cores'])} E-Core")
        self._sys_kv(exp_cpu.body_frame, "cpu_clocks_spec", "Xung cơ bản / Tối đa")
        self._sys_kv(exp_cpu.body_frame, "cpu_cache", "Bộ nhớ đệm L2 / L3")
        self._sys_kv(exp_cpu.body_frame, "cpu_live", "Tải CPU / Hiệu năng / Xung hiện tại")
        self._sys_kv(exp_cpu.body_frame, "cpu_temp", "Nhiệt độ CPU (ACPI)")

        # 3. RAM
        exp_ram = SettingsExpander(page, "Bộ nhớ (RAM)", "Dung lượng sử dụng, Pagefile và chi tiết từng thanh RAM.", icon=ICONS["memory"], expanded=True, theme=t, fonts=f, animator=self.animator)
        exp_ram.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_ram.body_frame, "ram_usage", "RAM đang dùng / Tổng")
        self._sys_kv(exp_ram.body_frame, "ram_avail", "RAM còn trống")
        self._sys_kv(exp_ram.body_frame, "ram_pagefile", "Pagefile (Đã dùng / Tổng)")
        self._sys_kv(exp_ram.body_frame, "ram_speed", "Tốc độ Bus / Số khe đang dùng")
        self._sys_ram_list = tk.Frame(exp_ram.body_frame, bg=t.bg_card_secondary)
        self._sys_ram_list.pack(fill=tk.X, pady=(0, 6))

        # 4. GPU
        exp_gpu = SettingsExpander(page, "Đồ họa (GPU)", "Card rời NVIDIA, driver, công suất, PCIe và iGPU.", icon=ICONS["gpu"], expanded=True, theme=t, fonts=f, animator=self.animator)
        exp_gpu.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_gpu.body_frame, "gpu_name", "GPU chính (NVIDIA)")
        self._sys_kv(exp_gpu.body_frame, "gpu_driver", "Phiên bản Driver")
        self._sys_kv(exp_gpu.body_frame, "gpu_temp_pstate", "Nhiệt độ / P-State")
        self._sys_kv(exp_gpu.body_frame, "gpu_power", "Công suất / Giới hạn")
        self._sys_kv(exp_gpu.body_frame, "gpu_clocks", "Xung Core / VRAM (Hiện tại / Tối đa)")
        self._sys_kv(exp_gpu.body_frame, "gpu_util", "Mức tải GPU / Memory Controller")
        self._sys_kv(exp_gpu.body_frame, "gpu_vram", "Bộ nhớ VRAM")
        self._sys_kv(exp_gpu.body_frame, "gpu_pcie_fan", "PCIe Link / Quạt")
        self._sys_gpu_list = tk.Frame(exp_gpu.body_frame, bg=t.bg_card_secondary)
        self._sys_gpu_list.pack(fill=tk.X, pady=(0, 6))

        # 5. Displays
        exp_disp = SettingsExpander(page, "Màn hình", "Ngõ ra đang kết nối, tần số quét hỗ trợ, độ sâu màu và DPI.", icon=ICONS["display"], expanded=False, theme=t, fonts=f, animator=self.animator)
        exp_disp.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_disp.body_frame, "disp_profile", "Hồ sơ ngõ ra")
        self._sys_kv(exp_disp.body_frame, "disp_bright", "Độ sáng màn laptop (WMI)")
        self._sys_disp_list = tk.Frame(exp_disp.body_frame, bg=t.bg_card_secondary)
        self._sys_disp_list.pack(fill=tk.X, pady=(0, 6))

        # 6. Battery & Power
        exp_bat = SettingsExpander(page, "Pin & Nguồn điện", "Trạng thái AC/Pin, độ chai pin, chu kỳ sạc và công suất sạc/xả.", icon=ICONS["battery"], expanded=True, theme=t, fonts=f, animator=self.animator)
        exp_bat.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_bat.body_frame, "bat_source", "Nguồn điện / Trạng thái")
        self._sys_kv(exp_bat.body_frame, "bat_pct_time", "Mức pin / Thời lượng ước tính")
        self._sys_kv(exp_bat.body_frame, "bat_rate", "Công suất sạc/xả / Điện áp")
        self._sys_kv(exp_bat.body_frame, "bat_cap", "Dung lượng Thiết kế / Sạc đầy")
        self._sys_kv(exp_bat.body_frame, "bat_health", "Sức khỏe pin / Độ chai / Chu kỳ")
        self._sys_kv(exp_bat.body_frame, "bat_plan", "Power Plan hiện hành")

        # 7. Storage & Network
        exp_io = SettingsExpander(page, "Lưu trữ & Mạng", "Ổ cứng vật lý, phân vùng trống và kết nối mạng đang hoạt động.", icon=ICONS["disk"], expanded=False, theme=t, fonts=f, animator=self.animator)
        exp_io.pack(fill=tk.X, pady=(0, 6))
        self._sys_disk_list = tk.Frame(exp_io.body_frame, bg=t.bg_card_secondary)
        self._sys_disk_list.pack(fill=tk.X, pady=(4, 4))
        self._sys_net_list = tk.Frame(exp_io.body_frame, bg=t.bg_card_secondary)
        self._sys_net_list.pack(fill=tk.X, pady=(0, 6))

        # 8. TaskBarHero Process
        exp_proc = SettingsExpander(page, "Tiến trình TaskBarHero.exe", "Thông số PID, RAM, CPU, độ ưu tiên và ghim nhân của game.", icon=ICONS["ecore"], expanded=True, theme=t, fonts=f, animator=self.animator)
        exp_proc.pack(fill=tk.X, pady=(0, 6))
        self._sys_kv(exp_proc.body_frame, "proc_status", "Trạng thái / PID")
        self._sys_kv(exp_proc.body_frame, "proc_res", "RAM / CPU tiến trình")
        self._sys_kv(exp_proc.body_frame, "proc_prio", "Mức ưu tiên (Priority)")
        self._sys_kv(exp_proc.body_frame, "proc_aff", "Ghim nhân (Affinity)")
        self._sys_kv(exp_proc.body_frame, "proc_eco", "Chế độ tiết kiệm EcoQoS")

        # 9. AFK Session Summary & 20-Session History
        exp_hist = SettingsExpander(
            page,
            "Thống kê phiên & Lịch sử treo máy",
            "Ghi nhận nhiệt độ GPU, công suất trung bình, điện năng Wh & mức tiết kiệm (tối đa 20 phiên).",
            icon=ICONS["history"],
            expanded=True,
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_hist.pack(fill=tk.X, pady=(0, 12))
        RoundedButton(
            exp_hist.control_frame,
            text="Xóa lịch sử",
            command=self._clear_session_history_ui,
            bg_color=t.coral_bg,
            hover_color=t.coral_border,
            fg_color=t.coral_text,
            border_color=t.coral_border,
            height=28,
            width=94,
            radius=6,
            font=f.f_body(8, "bold"),
            parent_bg=t.bg_card,
            theme=t,
            animator=self.animator,
        ).pack(side=tk.RIGHT)
        self._sys_kv(exp_hist.body_frame, "sess_current", "Phiên hiện tại", "Chưa bật AFK")
        self._sys_history_list = tk.Frame(exp_hist.body_frame, bg=t.bg_card_secondary)
        self._sys_history_list.pack(fill=tk.X, pady=(4, 6))

    def _refresh_static_hardware(self, silent: bool = False) -> None:
        if self._static_refreshing:
            return
        self._static_refreshing = True

        def worker() -> None:
            try:
                info = read_static_hardware_info(
                    topo=self.topo,
                    display_profile=self._last_telemetry.get("display_profile"),
                )
                def apply() -> None:
                    self._static_hardware = info
                    self._static_refreshing = False
                    if not self.stop_event.is_set() and self.root.winfo_exists():
                        self._render_static_hardware(info)
                        if not silent:
                            self._toast("Đã cập nhật thông số phần cứng", "success")
                if not self.stop_event.is_set():
                    self.root.after(0, apply)
            except Exception:
                self._static_refreshing = False

        threading.Thread(target=worker, daemon=True).start()

    def _rebuild_dynamic_rows(self, container: Optional[tk.Frame], rows: list[tuple[str, str]]) -> None:
        if container is None or not container.winfo_exists():
            return
        for child in container.winfo_children():
            child.destroy()
        t = self.theme
        for label, value in rows:
            r = tk.Frame(container, bg=t.bg_card_secondary, padx=20, pady=4)
            r.pack(fill=tk.X)
            tk.Label(r, text=label, font=self.fonts.f_body(8), fg=t.ink_muted, bg=t.bg_card_secondary, anchor="w").pack(side=tk.LEFT)
            tk.Label(r, text=value, font=self.fonts.f_body(8, "bold"), fg=t.ink_secondary, bg=t.bg_card_secondary, anchor="e", wraplength=420, justify=tk.RIGHT).pack(side=tk.RIGHT, padx=(12, 0))

    def _render_static_hardware(self, info: dict[str, Any]) -> None:
        if not self.sys_labels:
            return
        s_sys = info.get("system") or {}
        s_cpu = info.get("cpu") or {}
        s_mem = info.get("memory") or {}
        s_bat = info.get("battery") or {}
        gpus = info.get("gpus") or []
        displays = info.get("displays") or []
        disks_phys = (info.get("disks") or {}).get("physical") or []
        disks_log = (info.get("disks") or {}).get("logical") or []
        nets = info.get("network") or []

        def put(key: str, text: str) -> None:
            lbl = self.sys_labels.get(key)
            if lbl is not None:
                self._set_label_if_changed(lbl, text)

        model = f"{s_sys.get('manufacturer', '')} {s_sys.get('model', '')}".strip() or "—"
        put("sys_model", model)
        put("sys_bios", s_sys.get("bios_version") or "—")
        os_txt = f"{s_sys.get('os_caption') or '—'}"
        if s_sys.get("os_build"):
            os_txt += f" (Build {s_sys['os_build']})"
        put("sys_os", os_txt)
        put("sys_host", f"{s_sys.get('hostname') or '—'}  |  {s_sys.get('arch') or '—'}")
        put("sys_collected", info.get("collected_at") or "—")

        put("cpu_name", s_cpu.get("name") or "—")
        put("cpu_cores", f"{s_cpu.get('physical_cores') or '—'} nhân / {s_cpu.get('logical_processors') or '—'} luồng")
        put("cpu_topo", f"{s_cpu.get('p_cores_count', len(self.topo['p_cores']))} P-Core / {s_cpu.get('e_cores_count', len(self.topo['e_cores']))} E-Core")
        base = s_cpu.get("base_clock_mhz")
        mx = s_cpu.get("max_clock_mhz")
        put("cpu_clocks_spec", f"{base or '—'} MHz / {mx or '—'} MHz")
        l2 = s_cpu.get("l2_cache_kb")
        l3 = s_cpu.get("l3_cache_kb")
        put("cpu_cache", f"L2: {f'{l2/1024:.1f} MB' if l2 else '—'}  |  L3: {f'{l3/1024:.1f} MB' if l3 else '—'}")

        speed = s_mem.get("speed_mhz")
        slots = s_mem.get("slots_used") or 0
        put("ram_speed", f"{speed} MT/s  ({slots} khe đang dùng)" if speed else (f"{slots} khe đang dùng" if slots else "—"))
        ram_rows = [
            (
                f"Khe RAM {i}",
                f"{m.get('capacity_gb', '?')} GB  @  {m.get('speed_mhz', '?')} MT/s"
                + (f"  ({m.get('manufacturer')})" if m.get("manufacturer") else ""),
            )
            for i, m in enumerate(s_mem.get("modules") or [], 1)
        ]
        self._rebuild_dynamic_rows(self._sys_ram_list, ram_rows)

        nv = next((g for g in gpus if g.get("vendor") == "NVIDIA"), None)
        if nv:
            put("gpu_name", nv.get("name") or "—")
            put("gpu_driver", nv.get("driver_version") or "—")
        other_gpu_rows = [
            (f"GPU phụ ({g.get('vendor', 'Other')})", f"{g.get('name', '—')}  (Driver {g.get('driver_version') or '—'})")
            for g in gpus
            if g.get("vendor") != "NVIDIA"
        ]
        self._rebuild_dynamic_rows(self._sys_gpu_list, other_gpu_rows)

        disp_rows = []
        for d in displays:
            tag = " [Chính]" if d.get("primary") else ""
            hz_list = ", ".join(str(r) for r in (d.get("supported_hz") or []))
            disp_rows.append(
                (
                    f"{d.get('monitor_name', 'Màn hình')}{tag}",
                    f"{d.get('width')}x{d.get('height')} @ {d.get('refresh_rate')} Hz · {d.get('bits_per_pel')}-bit · DPI {d.get('dpi_scale_pct', 100)}%"
                    + (f"\nHỗ trợ: {hz_list} Hz" if hz_list else ""),
                )
            )
        self._rebuild_dynamic_rows(self._sys_disp_list, disp_rows)

        disk_rows = [
            (f"Ổ vật lý: {pd.get('name')}", f"{pd.get('media_type') or '?'} · {pd.get('size_gb')} GB · {pd.get('health_status') or '?'}")
            for pd in disks_phys
        ]
        for ld in disks_log:
            disk_rows.append(
                (f"Phân vùng {ld.get('drive')} ({ld.get('label', '')})", f"Trống {ld.get('free_gb')} / {ld.get('total_gb')} GB ({ld.get('used_pct')}% đã dùng)")
            )
        self._rebuild_dynamic_rows(self._sys_disk_list, disk_rows)

        net_rows = [
            (f"Mạng: {n.get('name')}", f"IPv4 {n.get('ipv4') or '—'} · {n.get('link_speed') or '—'}")
            for n in nets
        ]
        if not net_rows:
            net_rows = [("Mạng", "Không phát hiện adapter đang kết nối")]
        self._rebuild_dynamic_rows(self._sys_net_list, net_rows)

        # Fallback battery design/health from static info if live telemetry lacks it
        if s_bat.get("design_capacity_mwh") and s_bat.get("full_charged_mwh"):
            put("bat_cap", f"{s_bat['design_capacity_mwh']/1000:.1f} Wh / {s_bat['full_charged_mwh']/1000:.1f} Wh")
        if s_bat.get("health_pct") is not None:
            cyc = s_bat.get("cycle_count")
            put("bat_health", f"{s_bat['health_pct']}% (chai {s_bat.get('wear_pct', 0)}%)  |  {cyc if cyc is not None else '—'} chu kỳ")

    def _copy_hardware_report(self) -> None:
        report = format_hardware_report(self._static_hardware, self._last_telemetry, self.topo)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(report)
            self._toast("Đã sao chép báo cáo cấu hình vào bộ nhớ tạm", "success")
        except Exception:
            self._toast("Không sao chép được báo cáo cấu hình", "error")

    # ------------------------------------------------------------------
    # Page 2: Cài đặt phần cứng (Authentic Windows 11 Settings Cards)
    # ------------------------------------------------------------------

    def _build_settings_page(self, page: tk.Frame) -> None:
        t = self.theme
        f = self.fonts

        hdr_set = FluentPageHeader(
            page,
            title="Cài đặt phần cứng",
            subtitle="Mọi thay đổi tự động lưu vào config.json và áp dụng trong lần kích hoạt tiếp theo.",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        hdr_set.pack(fill=tk.X, pady=(0, 12))
        self._page_headers["settings"] = hdr_set

        self.settings_infobar = FluentInfoBar(
            page,
            title="Sẵn sàng tùy chỉnh",
            message="Tất cả thay đổi chỉ tác động lên phiên treo máy và luôn giữ nguyên Power Plan gốc của Windows.",
            severity="info",
            theme=t,
            fonts=f,
        )
        self.settings_infobar.pack(fill=tk.X, pady=(0, 8))

        card_preset = SettingsCard(
            page,
            title="Bộ cấu hình nhanh (Preset)",
            subtitle="Chọn Treo ban ngày (cân bằng) hoặc Treo đêm siêu mát (tiết kiệm tối đa). Chỉnh tay sẽ tự chuyển sang Tùy chỉnh.",
            icon=ICONS["preset"],
            search_keywords="preset ban ngay dem sieu mat cau hinh nhanh",
            theme=t,
            fonts=f,
        )
        card_preset.pack(fill=tk.X, pady=(0, 6))
        seg_set_preset = SegmentedControl(
            card_preset.control_frame,
            variable=self.var_preset,
            options=[("day", "Ban ngày"), ("night", "Đêm mát"), ("custom", "Tùy chỉnh")],
            command=self._on_preset_selected,
            height=32,
            segment_width=82,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card,
        )
        seg_set_preset.pack(side=tk.RIGHT)
        self._setting_controls.append(seg_set_preset)

        self._lbl_settings_empty = tk.Label(
            page,
            text="Không tìm thấy cài đặt phù hợp với từ khóa.",
            font=f.f_body(10),
            fg=t.ink_muted,
            bg=t.bg_stage,
            pady=28,
        )

        # Group 1: Bộ xử lý (CPU)
        h_cpu = self._section_heading(page, "Bộ xử lý (CPU)", pady=(14, 8))
        g_cpu: list[tk.Widget] = []

        exp_cpu = SettingsExpander(
            page,
            title="Giới hạn hiệu năng CPU",
            subtitle="Tắt Turbo Boost bằng Power Plan riêng, giữ nguyên thời gian chờ màn hình khi sạc và đóng nắp.",
            icon=ICONS["cpu"],
            expanded=True,
            search_keywords="cpu turbo power plan xung nhip",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_cpu.pack(fill=tk.X, pady=(0, 6))
        sw_cpu = ToggleSwitch(exp_cpu.control_frame, self.var_cpu_plan, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_cpu.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_cpu)

        r_cpu_max = exp_cpu.add_row("Trạng thái CPU tối đa", "Khuyến nghị 45–55% để giảm mạnh nhiệt độ mà vẫn mượt.")
        self.lbl_cpu_max_val = tk.Label(
            r_cpu_max, text=f"{self.var_cpu_max.get()}%", font=f.f_body(9, "bold"), fg=t.accent, bg=t.bg_card_secondary, width=5, anchor="e"
        )
        self.lbl_cpu_max_val.pack(side=tk.RIGHT)
        sl_cpu = FluentSlider(
            r_cpu_max,
            variable=self.var_cpu_max,
            from_=35,
            to=75,
            resolution=1,
            width=164,
            command=lambda v: (self.lbl_cpu_max_val.config(text=f"{int(v)}%"), self._save_config()),
            theme=t,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        sl_cpu.pack(side=tk.RIGHT, padx=(0, 8))
        self._setting_controls.append(sl_cpu)
        g_cpu.append(exp_cpu)

        exp_ec = SettingsExpander(
            page,
            title="Chạy TaskBarHero trên nhân tiết kiệm",
            subtitle="Ghim game sang E-Core và giảm ưu tiên, không tác động tới ứng dụng Macro.",
            icon=ICONS["ecore"],
            expanded=True,
            search_keywords="ecore e-core affinity ecoqos taskBarHero nhan tiet kiem",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_ec.pack(fill=tk.X, pady=(0, 6))
        sw_proc = ToggleSwitch(exp_ec.control_frame, self.var_proc_opt, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_proc.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_proc)

        r_ec_cnt = exp_ec.add_row("Số nhân E-Core phân bổ", f"Tối đa {self.max_ecores} nhân trên CPU này.")
        nb_ec = FluentNumberBox(r_ec_cnt, self.var_ecore_count, 2, max(2, self.max_ecores), width=4, command=self._save_config, theme=t, fonts=f)
        nb_ec.pack(side=tk.RIGHT)
        self._setting_controls.append(nb_ec)

        r_eco = exp_ec.add_row("Bật Windows EcoQoS", "Đặt chế độ hiệu suất điện năng thấp cho tiến trình game.")
        sw_eco = ToggleSwitch(r_eco, self.var_ecoqos, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_eco.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_eco)
        g_cpu.append(exp_ec)
        self._setting_groups.append((h_cpu, g_cpu))

        # Group 2: Đồ họa (GPU)
        h_gpu = self._section_heading(page, "Đồ họa (GPU)", pady=(14, 8))
        g_gpu: list[tk.Widget] = []

        exp_gpu = SettingsExpander(
            page,
            title="Giới hạn xung nhịp GPU NVIDIA",
            subtitle="Khóa trần xung đồ họa để giảm nhiệt và công suất, tự mở khóa khi khôi phục.",
            icon=ICONS["gpu"],
            expanded=True,
            search_keywords="gpu nvidia clock mhz xung nhip khoa xung",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_gpu.pack(fill=tk.X, pady=(0, 6))
        sw_gpu = ToggleSwitch(exp_gpu.control_frame, self.var_gpu_lock, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_gpu.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_gpu)

        r_gpu_mhz = exp_gpu.add_row("Trần xung GPU", "Khuyến nghị 420–510 MHz khi treo game 2D.")
        self.lbl_gpu_mhz_val = tk.Label(
            r_gpu_mhz, text=f"{self.var_gpu_max_mhz.get()} MHz", font=f.f_body(9, "bold"), fg=t.accent, bg=t.bg_card_secondary, width=8, anchor="e"
        )
        self.lbl_gpu_mhz_val.pack(side=tk.RIGHT)
        sl_gpu = FluentSlider(
            r_gpu_mhz,
            variable=self.var_gpu_max_mhz,
            from_=300,
            to=900,
            resolution=30,
            width=164,
            command=lambda v: (self.lbl_gpu_mhz_val.config(text=f"{int(v)} MHz"), self._save_config()),
            theme=t,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        sl_gpu.pack(side=tk.RIGHT, padx=(0, 8))
        self._setting_controls.append(sl_gpu)
        g_gpu.append(exp_gpu)

        card_fps = SettingsCard(
            page,
            title="Giới hạn FPS của TaskBarHero",
            subtitle="Chọn giữ nguyên FPS gốc hoặc giới hạn 30 FPS qua NVIDIA Profile khi treo máy.",
            icon=ICONS["fps"],
            search_keywords="fps frame rate 30 nvidia profile",
            theme=t,
            fonts=f,
        )
        card_fps.pack(fill=tk.X, pady=(0, 6))
        seg_fps = SegmentedControl(
            card_fps.control_frame,
            variable=self.var_game_fps_mode,
            options=[("keep", "Giữ nguyên"), ("cap_30", "30 FPS")],
            command=lambda _v: self._save_config(),
            height=32,
            segment_width=90,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card,
        )
        seg_fps.pack(side=tk.RIGHT)
        self._setting_controls.append(seg_fps)
        g_gpu.append(card_fps)
        self._setting_groups.append((h_gpu, g_gpu))

        # Group 3: Màn hình
        h_disp = self._section_heading(page, "Màn hình", pady=(14, 8))
        g_disp: list[tk.Widget] = []

        exp_dm = SettingsExpander(
            page,
            title="Chế độ màn hình",
            subtitle="Tự nhận diện màn laptop hay màn rời HDMI/DisplayPort.",
            icon=ICONS["display"],
            expanded=True,
            search_keywords="display monitor hdmi displayport laptop man hinh standby",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_dm.pack(fill=tk.X, pady=(0, 6))
        seg_dm = SegmentedControl(
            exp_dm.control_frame,
            variable=self.var_display_mode,
            options=[("auto", "Tự động"), ("laptop", "Laptop"), ("external", "Màn rời")],
            command=lambda _v: self._save_config(),
            height=32,
            segment_width=76,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card,
        )
        seg_dm.pack(side=tk.RIGHT)
        self._setting_controls.append(seg_dm)

        r_sb = exp_dm.add_row(
            "Standby mềm cho màn rời",
            "Đưa màn hình vào chế độ chờ mà không ngắt kết nối cổng HDMI/DP (tránh lỗi HPD).",
        )
        sw_sb = ToggleSwitch(r_sb, self.var_ext_standby, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_sb.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_sb)
        g_disp.append(exp_dm)

        exp_hz = SettingsExpander(
            page,
            title="Hạ tần số quét và độ sáng màn hình",
            subtitle="Chuyển về 60 Hz không đổi độ phân giải hay tọa độ chuột, không sửa timeout màn hình AC.",
            icon=ICONS["brightness"],
            expanded=True,
            search_keywords="60hz refresh rate hz tan so quet do sang brightness",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_hz.pack(fill=tk.X, pady=(0, 6))
        sw_hz = ToggleSwitch(exp_hz.control_frame, self.var_refresh_drop, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_hz.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_hz)

        r_br = exp_hz.add_row("Giảm độ sáng màn laptop", "Tự khôi phục độ sáng gốc khi tắt chế độ treo máy.")
        sw_br = ToggleSwitch(r_br, self.var_brightness_drop, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_br.pack(side=tk.RIGHT, padx=(10, 0))
        self._setting_switches.append(sw_br)

        self.lbl_br_val = tk.Label(
            r_br, text=f"{self.var_brightness_val.get()}%", font=f.f_body(9, "bold"), fg=t.accent, bg=t.bg_card_secondary, width=4, anchor="e"
        )
        self.lbl_br_val.pack(side=tk.RIGHT)
        sl_br = FluentSlider(
            r_br,
            variable=self.var_brightness_val,
            from_=0,
            to=30,
            resolution=1,
            width=124,
            command=lambda v: (self.lbl_br_val.config(text=f"{int(v)}%"), self._save_config()),
            theme=t,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        sl_br.pack(side=tk.RIGHT, padx=(0, 6))
        self._setting_controls.append(sl_br)
        g_disp.append(exp_hz)
        self._setting_groups.append((h_disp, g_disp))

        # Group 4: Ứng dụng nền & An toàn hệ thống
        h_sys = self._section_heading(page, "Ứng dụng nền & An toàn hệ thống", pady=(14, 8))
        g_sys: list[tk.Widget] = []

        exp_apps = SettingsExpander(
            page,
            title="Tạm đóng ứng dụng chạy nền",
            subtitle="Tắt Lively Wallpaper và mở lại khi khôi phục. Không đóng phần mềm điều khiển từ xa.",
            icon=ICONS["apps"],
            expanded=True,
            search_keywords="lively wallpaper discord edge background app ung dung nen",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_apps.pack(fill=tk.X, pady=(0, 6))
        sw_lv = ToggleSwitch(exp_apps.control_frame, self.var_stop_lively, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_lv.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_lv)

        r_dc = exp_apps.add_row("Discord", "Tạm đóng Discord khi bật chế độ treo máy.")
        sw_dc = ToggleSwitch(r_dc, self.var_stop_discord, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_dc.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_dc)

        r_ed = exp_apps.add_row("Microsoft Edge", "Tạm đóng Edge khi bật chế độ treo máy.")
        sw_ed = ToggleSwitch(r_ed, self.var_stop_edge, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_ed.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_ed)

        r_cust = exp_apps.add_row("Ứng dụng nền tùy chỉnh (.exe)", "Thêm các file .exe bạn muốn tự tắt khi treo máy và tự mở lại khi khôi phục.")
        btn_add_app = RoundedButton(
            r_cust,
            text="Thêm ứng dụng",
            command=self._add_custom_app,
            bg_color=t.bg_control,
            hover_color=t.bg_control_hover,
            fg_color=t.ink_primary,
            border_color=t.border_control,
            height=30,
            width=126,
            radius=6,
            font=f.f_body(8, "bold"),
            parent_bg=t.bg_card_secondary,
            icon=ICONS["add"],
            icon_font=f.f_icon(9),
            theme=t,
            animator=self.animator,
        )
        btn_add_app.pack(side=tk.RIGHT)
        self._setting_controls.append(btn_add_app)

        self._custom_apps_list = tk.Frame(exp_apps.body_frame, bg=t.bg_card_secondary)
        self._custom_apps_list.pack(fill=tk.X, pady=(0, 6))
        g_sys.append(exp_apps)

        card_audio = SettingsCard(
            page,
            title="Tắt âm thanh khi treo máy",
            subtitle="Tự lưu và khôi phục chính xác trạng thái tắt tiếng gốc qua Windows Core Audio.",
            icon=ICONS["mute"],
            search_keywords="audio mute am thanh tat tieng loa game",
            theme=t,
            fonts=f,
        )
        card_audio.pack(fill=tk.X, pady=(0, 6))
        seg_audio = SegmentedControl(
            card_audio.control_frame,
            variable=self.var_audio_mute,
            options=[("none", "Không tắt"), ("app", "Chỉ Game"), ("master", "Hệ thống")],
            command=lambda _v: self._save_config(),
            height=32,
            segment_width=82,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card,
        )
        seg_audio.pack(side=tk.RIGHT)
        self._setting_controls.append(seg_audio)
        g_sys.append(card_audio)

        exp_safe = SettingsExpander(
            page,
            title="Giữ máy tỉnh & Bảo vệ chủ động 2 tầng",
            subtitle="Chặn Modern Standby, bảo vệ quá nhiệt khẩn cấp và tự tắt an toàn khi mất điện / pin yếu.",
            icon=ICONS["shield"],
            expanded=True,
            search_keywords="keep awake sleep modern standby thermal temp nhiet do canh bao pin mat dien",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_safe.pack(fill=tk.X, pady=(0, 6))
        sw_ka = ToggleSwitch(exp_safe.control_frame, self.var_keep_awake, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_ka.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_ka)

        r_th = exp_safe.add_row("Ngưỡng cảnh báo nhiệt GPU (Tầng 1)", "Ghi log, hiện thông báo và cảnh báo khi đạt mốc này.")
        self.lbl_th_val = tk.Label(
            r_th, text=f"{self.var_thermal_limit.get()} °C", font=f.f_body(9, "bold"), fg=t.accent, bg=t.bg_card_secondary, width=6, anchor="e"
        )
        self.lbl_th_val.pack(side=tk.RIGHT)
        sl_th = FluentSlider(
            r_th,
            variable=self.var_thermal_limit,
            from_=60,
            to=88,
            resolution=1,
            width=150,
            command=lambda v: (self.lbl_th_val.config(text=f"{int(v)} °C"), self._save_config()),
            theme=t,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        sl_th.pack(side=tk.RIGHT, padx=(0, 8))
        self._setting_controls.append(sl_th)

        r_emg = exp_safe.add_row("Bảo vệ quá nhiệt khẩn cấp (Tầng 2)", "Duy trì quá nóng liên tục sẽ tự dừng Macro → Khôi phục → Đóng nhẹ game.")
        sw_emg = ToggleSwitch(r_emg, self.var_thermal_emg_en, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_emg.pack(side=tk.RIGHT, padx=(10, 0))
        self._setting_switches.append(sw_emg)

        nb_hold = FluentNumberBox(r_emg, self.var_thermal_emg_hold, 10, 60, width=3, command=self._save_config, theme=t, fonts=f)
        nb_hold.pack(side=tk.RIGHT, padx=(4, 0))
        tk.Label(r_emg, text="giây", font=f.f_body(8), fg=t.ink_muted, bg=t.bg_card_secondary).pack(side=tk.RIGHT, padx=(2, 6))
        self._setting_controls.append(nb_hold)

        self.lbl_emg_val = tk.Label(
            r_emg, text=f"{self.var_thermal_emg_temp.get()} °C", font=f.f_body(9, "bold"), fg=t.coral_text if t.is_dark else t.coral, bg=t.bg_card_secondary, width=5, anchor="e"
        )
        self.lbl_emg_val.pack(side=tk.RIGHT)
        sl_emg = FluentSlider(
            r_emg,
            variable=self.var_thermal_emg_temp,
            from_=75,
            to=92,
            resolution=1,
            width=110,
            command=lambda v: (self.lbl_emg_val.config(text=f"{int(v)} °C"), self._save_config()),
            theme=t,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        sl_emg.pack(side=tk.RIGHT, padx=(0, 6))
        self._setting_controls.append(sl_emg)

        r_emg_sd = exp_safe.add_row("Tắt máy sau khi bảo vệ khẩn cấp", "Mặc định chỉ khôi phục và đóng nhẹ game; bật nếu muốn tắt hẳn máy.")
        sw_emg_sd = ToggleSwitch(r_emg_sd, self.var_thermal_emg_sd, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_emg_sd.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_emg_sd)

        r_bat = exp_safe.add_row("Bảo vệ mất điện / pin yếu", "Khi mất sạc AC và pin tụt dưới ngưỡng, tự dừng Macro → Khôi phục → Tắt máy an toàn.")
        sw_bat = ToggleSwitch(r_bat, self.var_bat_guard_en, command=self._save_config, parent_bg=t.bg_card_secondary, theme=t, animator=self.animator)
        sw_bat.pack(side=tk.RIGHT, padx=(10, 0))
        self._setting_switches.append(sw_bat)

        self.lbl_bat_val = tk.Label(
            r_bat, text=f"{self.var_bat_guard_min.get()}%", font=f.f_body(9, "bold"), fg=t.amber, bg=t.bg_card_secondary, width=4, anchor="e"
        )
        self.lbl_bat_val.pack(side=tk.RIGHT)
        sl_bat = FluentSlider(
            r_bat,
            variable=self.var_bat_guard_min,
            from_=10,
            to=50,
            resolution=5,
            width=120,
            command=lambda v: (self.lbl_bat_val.config(text=f"{int(v)}%"), self._save_config()),
            theme=t,
            animator=self.animator,
            parent_bg=t.bg_card_secondary,
        )
        sl_bat.pack(side=tk.RIGHT, padx=(0, 6))
        self._setting_controls.append(sl_bat)

        g_sys.append(exp_safe)
        self._setting_groups.append((h_sys, g_sys))

        # Group 5: Giao diện & Khay hệ thống (Always unlocked — safe to change anytime)
        h_ui = self._section_heading(page, "Giao diện & Khay hệ thống", pady=(14, 8))
        card_theme = SettingsCard(
            page,
            title="Chủ đề ứng dụng",
            subtitle="Chọn giao diện tối hoặc sáng theo phong cách Windows 11 Settings.",
            icon=ICONS["theme"],
            search_keywords="theme dark light mau sac giao dien chu de",
            theme=t,
            fonts=f,
        )
        card_theme.pack(fill=tk.X, pady=(0, 6))
        SegmentedControl(
            card_theme.control_frame,
            variable=self.var_ui_theme,
            options=[("dark", "Tối"), ("light", "Sáng")],
            command=self._on_theme_change,
            height=32,
            segment_width=76,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_card,
        ).pack(side=tk.RIGHT)

        card_tray = SettingsCard(
            page,
            title="Thu nhỏ xuống khay hệ thống khi đóng",
            subtitle="Khi bấm nút X, ứng dụng sẽ ẩn gọn vào System Tray để tiếp tục theo dõi nhiệt độ & hẹn giờ.",
            icon=ICONS["tray"],
            search_keywords="tray system tray khay he thong thu nho dong cua so",
            theme=t,
            fonts=f,
        )
        card_tray.pack(fill=tk.X, pady=(0, 12))
        ToggleSwitch(
            card_tray.control_frame,
            self.var_min_to_tray,
            command=self._save_config,
            parent_bg=t.bg_card,
            theme=t,
            animator=self.animator,
        ).pack(side=tk.RIGHT)
        self._setting_groups.append((h_ui, [card_theme, card_tray]))

    def _on_settings_search(self, query: str) -> None:
        self._settings_query = query
        if query and self.current_page != "settings":
            self._switch_page("settings", animate=True)
        self._filter_settings(query)

    def _filter_settings(self, query: str) -> None:
        q = query.strip().lower()
        total_visible = 0
        for heading, cards in self._setting_groups:
            visible_in_group = 0
            for card in cards:
                text = getattr(card, "search_text", "")
                matched = (not q) or (q in text)
                if matched:
                    card.pack(fill=tk.X, pady=(0, 6))
                    visible_in_group += 1
                    total_visible += 1
                else:
                    card.pack_forget()
            if visible_in_group > 0:
                heading.pack(before=next(c for c in cards if c.winfo_manager() == "pack"), fill=tk.X, pady=(14, 8))
            else:
                heading.pack_forget()

        if q and total_visible == 0:
            self._lbl_settings_empty.pack(fill=tk.X)
        else:
            self._lbl_settings_empty.pack_forget()

    # ------------------------------------------------------------------
    # Page 3: Nhật ký hoạt động (Filterable Fluent Log Viewer)
    # ------------------------------------------------------------------

    def _build_log_page(self, page: tk.Frame) -> None:
        t = self.theme
        f = self.fonts

        hdr = tk.Frame(page, bg=t.bg_stage)
        hdr.pack(fill=tk.X, pady=(0, 12))

        hdr_log = FluentPageHeader(
            hdr,
            title="Nhật ký hoạt động",
            subtitle="Tự động đồng bộ trực tiếp từ data/afk_optimizer.log.",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        hdr_log.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._page_headers["log"] = hdr_log

        actions = tk.Frame(hdr, bg=t.bg_stage)
        actions.pack(side=tk.RIGHT, anchor="s")

        RoundedButton(
            actions,
            text="Sao chép",
            command=self._copy_log,
            bg_color=t.bg_control,
            hover_color=t.bg_control_hover,
            fg_color=t.ink_primary,
            border_color=t.border_control,
            height=34,
            width=98,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_stage,
            icon=ICONS["copy"],
            icon_font=f.f_icon(10),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.LEFT, padx=(0, 6))

        RoundedButton(
            actions,
            text="Làm mới",
            command=lambda: (self._reload_log_from_file(force=True), self._toast("Đã tải lại nhật ký", "info")),
            bg_color=t.bg_control,
            hover_color=t.bg_control_hover,
            fg_color=t.ink_primary,
            border_color=t.border_control,
            height=34,
            width=96,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_stage,
            icon=ICONS["refresh"],
            icon_font=f.f_icon(10),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.LEFT, padx=(0, 6))

        RoundedButton(
            actions,
            text="Xóa nhật ký",
            command=self._clear_log,
            bg_color=t.coral_bg,
            hover_color=t.coral_border,
            fg_color=t.coral_text,
            border_color=t.coral_border,
            height=34,
            width=112,
            radius=6,
            font=f.f_body(9, "bold"),
            parent_bg=t.bg_stage,
            icon=ICONS["delete"],
            icon_font=f.f_icon(10),
            theme=t,
            animator=self.animator,
        ).pack(side=tk.LEFT)

        # Filter Toolbar
        bar = tk.Frame(page, bg=t.bg_stage)
        bar.pack(fill=tk.X, pady=(0, 12))

        SegmentedControl(
            bar,
            variable=self.var_log_filter,
            options=[("all", "Tất cả"), ("warn", "Cảnh báo & Lỗi"), ("restore", "Khôi phục")],
            command=lambda _v: self._render_log_view(),
            height=32,
            segment_width=102,
            theme=t,
            fonts=f,
            animator=self.animator,
            parent_bg=t.bg_stage,
        ).pack(side=tk.LEFT)

        log_search = FluentSearchBox(
            bar,
            placeholder="Lọc dòng nhật ký...",
            on_change=self._on_log_search,
            theme=t,
            fonts=f,
        )
        log_search.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(14, 0))

        # Log Surface Card
        log_wrap = tk.Frame(page, bg=t.bg_card, highlightbackground=t.border_card, highlightthickness=1)
        log_wrap.pack(fill=tk.BOTH, expand=True)

        self.txt_log = tk.Text(
            log_wrap,
            font=f.f_mono(9),
            bg=t.bg_card,
            fg=t.ink_secondary,
            insertbackground=t.ink_primary,
            selectbackground=t.accent_subtle,
            selectforeground=t.ink_primary,
            relief=tk.FLAT,
            padx=16,
            pady=14,
            state=tk.DISABLED,
            wrap=tk.WORD,
            spacing1=2,
            spacing3=2,
        )
        self.txt_log.tag_configure("ts", foreground=t.ink_muted)
        self.txt_log.tag_configure("warn", foreground=t.amber)
        self.txt_log.tag_configure("error", foreground=t.coral_text)
        self.txt_log.tag_configure("ok", foreground=t.sage)

        sb = tk.Scrollbar(
            log_wrap,
            command=self.txt_log.yview,
            bg=t.bg_card,
            troughcolor=t.bg_card,
            activebackground=t.ink_muted,
            highlightthickness=0,
            bd=0,
            width=10,
        )
        self.txt_log.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 2), pady=2)
        self.txt_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def _on_log_search(self, query: str) -> None:
        self._log_query = query
        self._render_log_view()

    def _filter_log_lines(self, content: str) -> list[str]:
        mode = str(self.var_log_filter.get())
        q = self._log_query.strip().lower()
        lines = content.splitlines()
        out: list[str] = []
        for ln in lines:
            low = ln.lower()
            if mode == "warn" and not any(k in low for k in ("cảnh báo", "lỗi", "thất bại", "error", "warning")):
                continue
            if mode == "restore" and not any(k in low for k in ("khôi phục", "mở khóa", "tắt máy", "hủy")):
                continue
            if q and q not in low:
                continue
            out.append(ln)
        return out

    def _insert_styled_line(self, line: str) -> None:
        low = line.lower()
        tag = ""
        if any(k in low for k in ("lỗi", "thất bại", "error")):
            tag = "error"
        elif any(k in low for k in ("cảnh báo", "warning", "hủy")):
            tag = "warn"
        elif any(k in low for k in ("khôi phục", "đã bật", "đã tắt", "hoàn tất", "thành công", "ok")):
            tag = "ok"

        if line.startswith("[") and "]" in line:
            split_idx = line.index("]") + 1
            self.txt_log.insert(tk.END, line[:split_idx], "ts")
            if tag:
                self.txt_log.insert(tk.END, line[split_idx:] + "\n", tag)
            else:
                self.txt_log.insert(tk.END, line[split_idx:] + "\n")
        else:
            if tag:
                self.txt_log.insert(tk.END, line + "\n", tag)
            else:
                self.txt_log.insert(tk.END, line + "\n")

    def _render_log_view(self) -> None:
        if not hasattr(self, "txt_log"):
            return
        mode = str(self.var_log_filter.get())
        q = self._log_query.strip()
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        if self._raw_log_text:
            lines = self._raw_log_text.splitlines() if (mode == "all" and not q) else self._filter_log_lines(self._raw_log_text)
            for ln in lines:
                self._insert_styled_line(ln)
            self.txt_log.see(tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _copy_log(self) -> None:
        text = self.txt_log.get("1.0", tk.END).strip()
        if not text:
            self._toast("Nhật ký hiện đang trống", "warning")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self._toast("Đã sao chép nhật ký vào bộ nhớ tạm", "success")
        except Exception:
            self._toast("Không sao chép được nhật ký", "error")

    # ------------------------------------------------------------------
    # Navigation & Smooth Page Entrance Transition
    # ------------------------------------------------------------------

    def _cancel_stage_resize(self) -> None:
        if self._resize_after_id is not None:
            try:
                self.root.after_cancel(self._resize_after_id)
            except tk.TclError:
                pass
            self._resize_after_id = None

    def _flush_stage_resize(self) -> None:
        self._resize_after_id = None
        if self.stop_event.is_set():
            return
        try:
            if self.root.winfo_exists():
                self._sync_page_size(self.current_page, immediate=True)
        except tk.TclError:
            pass

    def _on_pages_host_configure(self, e: tk.Event) -> None:
        w, h = int(e.width), int(e.height)
        if w < 50 or h < 50:
            return
        new_size = (w, h)
        if new_size == self._stage_size:
            return
        self._stage_size = new_size
        try:
            is_zoomed = self.root.state() == "zoomed"
        except tk.TclError:
            is_zoomed = self._was_zoomed
        zoom_changed = is_zoomed != self._was_zoomed
        self._was_zoomed = is_zoomed

        if not self.root.winfo_viewable() or zoom_changed:
            self._cancel_stage_resize()
            self._sync_page_size(self.current_page, immediate=True)
            return

        # Trailing debounce during interactive mouse drag-resize for native 120 FPS border dragging
        self._cancel_stage_resize()
        try:
            self._resize_after_id = self.root.after(85, self._flush_stage_resize)
        except tk.TclError:
            self._resize_after_id = None

    def _sync_page_size(self, key: str, immediate: bool = True) -> None:
        frame = self.pages.get(key)
        if frame is None:
            return
        if self._page_sizes.get(key) == self._stage_size:
            return
        if immediate:
            sf = self._scroll_frames.get(key)
            if sf is not None:
                sf.prepare_immediate_resize()
        w, h = self._stage_size
        frame.place_configure(x=0, y=0, width=w, height=h)
        self._page_sizes[key] = (w, h)

    def _switch_page(self, key: str, animate: bool = True) -> None:
        if key not in self.pages:
            return
        changed = key != self.current_page
        self.current_page = key
        self.nav_rail.select(key, animate=animate)

        if key == "log":
            self._reload_log_from_file()

        # Sync geometry of target page lazily before raising (zero-tear + fast resize)
        self._sync_page_size(key)
        self.pages[key].tkraise()
        tk.Misc.tkraise(self.toast)

        if key == "system":
            for chart in self.spark_charts.values():
                chart.redraw_if_dirty()

        if animate and changed:
            hdr = self._page_headers.get(key)
            if hdr is not None:
                hdr.play_entrance()

        sf = self._scroll_frames.get(key)
        if sf is not None and changed:
            sf.scroll_to_top(animate=False)

    # ------------------------------------------------------------------
    # Safe Variable Parsing & Config Persistence
    # ------------------------------------------------------------------

    @staticmethod
    def _safe_int(var: tk.Variable, default: int, lo: int, hi: int) -> int:
        """Safely parse base-10 integer from Tk variables (avoids Tcl '08'/'09' octal error)."""
        try:
            raw = str(var.get()).strip()
            val = int(float(raw)) if "." in raw else int(raw, 10)
        except Exception:
            val = default
        return max(lo, min(hi, val))

    def _handle_tk_exception(self, exc_type: Any, exc_val: Any, _exc_tb: Any) -> None:
        self._append_log(f"Lỗi giao diện ({exc_type.__name__}): {exc_val}", persist=True)

    def _save_config(self) -> None:
        self.config.enable_cpu_power_plan = bool(self.var_cpu_plan.get())
        self.config.cpu_max_state_percent = self._safe_int(self.var_cpu_max, 50, 35, 75)
        self.config.enable_process_optimize = bool(self.var_proc_opt.get())
        self.config.ecore_count = self._safe_int(self.var_ecore_count, 4, 1, self.max_ecores)
        self.config.enable_ecoqos = bool(self.var_ecoqos.get())
        self.config.enable_gpu_clock_lock = bool(self.var_gpu_lock.get())
        self.config.gpu_max_clock_mhz = self._safe_int(self.var_gpu_max_mhz, 480, 300, 900)
        self.config.game_fps_mode = str(self.var_game_fps_mode.get())
        self.config.display_profile_mode = str(self.var_display_mode.get())
        self.config.enable_refresh_rate_drop = bool(self.var_refresh_drop.get())
        self.config.enable_brightness_drop = bool(self.var_brightness_drop.get())
        self.config.target_brightness_percent = self._safe_int(self.var_brightness_val, 5, 0, 30)
        self.config.enable_external_standby_on_afk = bool(self.var_ext_standby.get())
        self.config.enable_stop_lively = bool(self.var_stop_lively.get())
        self.config.enable_stop_discord = bool(self.var_stop_discord.get())
        self.config.enable_stop_edge = bool(self.var_stop_edge.get())
        self.config.custom_background_apps = list(self._custom_apps)
        self.config.audio_mute_mode = str(self.var_audio_mute.get())
        self.config.enable_keep_awake = bool(self.var_keep_awake.get())
        self.config.thermal_alert_temp_c = self._safe_int(self.var_thermal_limit, 68, 60, 88)
        self.config.enable_thermal_emergency = bool(self.var_thermal_emg_en.get())
        self.config.thermal_emergency_temp_c = self._safe_int(self.var_thermal_emg_temp, 82, 75, 92)
        self.config.thermal_emergency_hold_sec = self._safe_int(self.var_thermal_emg_hold, 20, 10, 60)
        self.config.thermal_emergency_shutdown = bool(self.var_thermal_emg_sd.get())
        self.config.enable_battery_guard = bool(self.var_bat_guard_en.get())
        self.config.battery_guard_min_pct = self._safe_int(self.var_bat_guard_min, 20, 10, 50)
        self.config.timer_mode = str(self.var_timer_mode.get())
        self.config.timer_hours = self._safe_int(self.var_timer_hours, 6, 0, 24)
        self.config.timer_minutes = self._safe_int(self.var_timer_minutes, 0, 0, 59)
        self.config.timer_clock_hour = self._safe_int(self.var_clock_hour, 6, 0, 23)
        self.config.timer_clock_minute = self._safe_int(self.var_clock_minute, 30, 0, 59)
        self.config.timer_shutdown_after_restore = bool(self.var_timer_shutdown.get())
        self.config.timer_graceful_close_game = bool(self.var_timer_close_game.get())
        self.config.enable_stop_macro_on_restore = bool(self.var_stop_macro.get())
        self.config.macro_exe_path = str(self.var_macro_path.get()).strip()
        self.config.minimize_to_tray_on_close = bool(self.var_min_to_tray.get())
        if not self._applying_preset:
            detected = detect_preset_name(self.config)
            self.config.preset_name = detected
            if str(self.var_preset.get()) != detected:
                self.var_preset.set(detected)
        self.config.ui_theme = self.theme.name
        self.config.save()

    # ------------------------------------------------------------------
    # Presets, Custom Background Apps & Session History UI Helpers
    # ------------------------------------------------------------------

    def _on_preset_selected(self, preset_key: str) -> None:
        if preset_key not in PRESET_VALUES or self.engine.is_afk_active():
            return
        self._applying_preset = True
        try:
            apply_preset_to_config(self.config, preset_key)
            self.var_cpu_plan.set(self.config.enable_cpu_power_plan)
            self.var_cpu_max.set(self.config.cpu_max_state_percent)
            if hasattr(self, "lbl_cpu_max_val"):
                self.lbl_cpu_max_val.config(text=f"{self.config.cpu_max_state_percent}%")
            self.var_proc_opt.set(self.config.enable_process_optimize)
            self.var_ecoqos.set(self.config.enable_ecoqos)
            self.var_gpu_lock.set(self.config.enable_gpu_clock_lock)
            self.var_gpu_max_mhz.set(self.config.gpu_max_clock_mhz)
            if hasattr(self, "lbl_gpu_mhz_val"):
                self.lbl_gpu_mhz_val.config(text=f"{self.config.gpu_max_clock_mhz} MHz")
            self.var_game_fps_mode.set(self.config.game_fps_mode)
            self.var_refresh_drop.set(self.config.enable_refresh_rate_drop)
            self.var_brightness_drop.set(self.config.enable_brightness_drop)
            self.var_brightness_val.set(self.config.target_brightness_percent)
            if hasattr(self, "lbl_br_val"):
                self.lbl_br_val.config(text=f"{self.config.target_brightness_percent}%")
            self.var_ext_standby.set(self.config.enable_external_standby_on_afk)
            self.var_stop_lively.set(self.config.enable_stop_lively)
            self.var_stop_discord.set(self.config.enable_stop_discord)
            self.var_stop_edge.set(self.config.enable_stop_edge)
            self.var_audio_mute.set(self.config.audio_mute_mode)
            self.var_preset.set(preset_key)
            self.config.save()
        finally:
            self._applying_preset = False
        label = "Treo ban ngày" if preset_key == "day" else "Treo đêm siêu mát"
        self._toast(f"Đã áp dụng preset: {label}", "success")

    def _add_custom_app(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn ứng dụng nền muốn tạm đóng khi AFK",
            filetypes=[("Tệp thực thi", "*.exe"), ("Tất cả tệp", "*.*")],
        )
        if not chosen:
            return
        if is_protected_process_name(chosen):
            messagebox.showwarning(
                "Tiến trình được bảo vệ",
                "Không thể thêm tiến trình hệ thống, game hoặc phần mềm điều khiển từ xa.",
            )
            return
        norm = chosen.strip()
        if any(a.lower() == norm.lower() for a in self._custom_apps):
            self._toast("Ứng dụng này đã có trong danh sách", "info")
            return
        self._custom_apps.append(norm)
        self._save_config()
        self._refresh_custom_apps_ui()
        self._toast("Đã thêm ứng dụng nền tùy chỉnh", "success")

    def _remove_custom_app(self, app_path: str) -> None:
        self._custom_apps = [a for a in self._custom_apps if a != app_path]
        self._save_config()
        self._refresh_custom_apps_ui()

    def _refresh_custom_apps_ui(self) -> None:
        container = self._custom_apps_list
        if container is None or not container.winfo_exists():
            return
        for child in container.winfo_children():
            child.destroy()
        t = self.theme
        if not self._custom_apps:
            tk.Label(
                container,
                text="Chưa thêm ứng dụng tùy chỉnh nào.",
                font=self.fonts.f_body(8),
                fg=t.ink_muted,
                bg=t.bg_card_secondary,
                anchor="w",
                padx=20,
                pady=4,
            ).pack(fill=tk.X)
            return
        for app_path in list(self._custom_apps):
            row = tk.Frame(container, bg=t.bg_card_secondary, padx=20, pady=3)
            row.pack(fill=tk.X)
            tk.Label(
                row,
                text=app_path,
                font=self.fonts.f_body(8),
                fg=t.ink_secondary,
                bg=t.bg_card_secondary,
                anchor="w",
            ).pack(side=tk.LEFT, fill=tk.X, expand=True)
            btn_rm = RoundedButton(
                row,
                text="Xóa",
                command=lambda p=app_path: self._remove_custom_app(p),
                bg_color=t.coral_bg,
                hover_color=t.coral_border,
                fg_color=t.coral_text,
                border_color=t.coral_border,
                height=24,
                width=52,
                radius=5,
                font=self.fonts.f_body(8, "bold"),
                parent_bg=t.bg_card_secondary,
                theme=t,
                animator=self.animator,
            )
            btn_rm.pack(side=tk.RIGHT)
            btn_rm.set_enabled(not self.engine.is_afk_active())

    def _refresh_live_session_ui(self) -> None:
        if not hasattr(self, "lbl_live_session"):
            return
        if not self._session_tracker.active:
            self._set_label_if_changed(self.lbl_live_session, "")
            if "sess_current" in self.sys_labels:
                self._set_label_if_changed(self.sys_labels["sess_current"], "Chưa bật AFK")
            return
        snap = self._session_tracker.snapshot()
        dur = format_uptime(snap["duration_sec"])
        t_avg = f"{snap['gpu_temp_avg']}°C" if snap["gpu_temp_avg"] is not None else "—"
        p_avg = f"{snap['gpu_power_avg_w']}W" if snap["gpu_power_avg_w"] is not None else "—"
        wh = f"{snap['energy_wh']:.2f} Wh"
        saved = f" (tiết kiệm ~{snap['saved_wh']:.2f} Wh)" if snap.get("saved_wh") else ""
        self._set_label_if_changed(self.lbl_live_session, f"Phiên: {dur} · TB {t_avg} · {p_avg} · {wh}")
        if "sess_current" in self.sys_labels:
            t_range = f"{snap['gpu_temp_min']}–{snap['gpu_temp_max']} °C" if snap["gpu_temp_min"] is not None else "—"
            self._set_label_if_changed(
                self.sys_labels["sess_current"],
                f"{dur}  |  GPU {t_range} (TB {t_avg})  |  {p_avg}  |  {wh}{saved}",
            )

    def _refresh_session_history_ui(self) -> None:
        container = self._sys_history_list
        if container is None or not container.winfo_exists():
            return
        for child in container.winfo_children():
            child.destroy()
        history = load_session_history()
        t = self.theme
        if not history:
            tk.Label(
                container,
                text="Chưa có lịch sử phiên treo máy nào được ghi nhận.",
                font=self.fonts.f_body(8),
                fg=t.ink_muted,
                bg=t.bg_card_secondary,
                anchor="w",
                padx=20,
                pady=6,
            ).pack(fill=tk.X)
            return
        for item in history[:20]:
            started = str(item.get("started_at") or "—").replace("T", " ")
            dur = format_uptime(item.get("duration_sec"))
            t_avg = f"{item.get('gpu_temp_avg')}°C" if item.get("gpu_temp_avg") is not None else "—"
            p_avg = f"{item.get('gpu_power_avg_w')}W" if item.get("gpu_power_avg_w") is not None else "—"
            wh = f"{item.get('energy_wh', 0):.2f} Wh"
            saved = f" · Tiết kiệm {item['saved_wh']:.2f} Wh" if item.get("saved_wh") else ""
            reason = str(item.get("end_reason") or "manual")
            self._rebuild_one_history_row(container, started, f"{dur} · TB {t_avg} · {p_avg} · {wh}{saved} ({reason})")

    def _rebuild_one_history_row(self, container: tk.Frame, left: str, right: str) -> None:
        t = self.theme
        r = tk.Frame(container, bg=t.bg_card_secondary, padx=20, pady=3)
        r.pack(fill=tk.X)
        tk.Label(r, text=left, font=self.fonts.f_body(8), fg=t.ink_muted, bg=t.bg_card_secondary, anchor="w").pack(side=tk.LEFT)
        tk.Label(r, text=right, font=self.fonts.f_body(8, "bold"), fg=t.ink_secondary, bg=t.bg_card_secondary, anchor="e").pack(side=tk.RIGHT)

    def _clear_session_history_ui(self) -> None:
        clear_session_history()
        self._refresh_session_history_ui()
        self._toast("Đã xóa lịch sử phiên treo máy", "info")

    # ------------------------------------------------------------------
    # AFK Mode State Sync & Async Toggle
    # ------------------------------------------------------------------

    def _sync_mode_ui(self) -> None:
        t = self.theme
        active = self.engine.is_afk_active()
        self.app_emblem.set_active(active)

        if active:
            backup = self.engine.load_backup() or {}
            since = backup.get("activated_at", "")
            orig_plan = backup.get("original_power_scheme_name", "Balanced")
            orig_hz = (backup.get("original_display") or {}).get("refresh_rate", 180)
            orig_br = backup.get("original_brightness")
            prof_lbl = (backup.get("original_display_profile") or {}).get("label", "Màn hình")
            br_part = f", độ sáng {orig_br}%" if orig_br is not None else ""

            self.lbl_rail_status.config(text="Đang treo máy (AFK)", fg=t.amber)
            self.status_dot.set_state(t.amber, pulse=True)
            self.hero_card.configure(highlightbackground=t.amber_border)
            self._lbl_hero_icon.config(fg=t.amber)
            self.lbl_hero_title.config(text="Chế độ treo máy đang bật", fg=t.ink_primary)
            self.lbl_hero_desc.config(
                text=f"Kích hoạt lúc {since} ({prof_lbl}). Khi tắt sẽ khôi phục {orig_plan}, {orig_hz} Hz{br_part} và mở khóa GPU.",
                fg=t.amber,
            )
            self.btn_master.set_style(
                text="Quay về trạng thái ban đầu",
                bg_color=t.coral,
                hover_color=t.coral_hover,
                fg_color="#FFFFFF",
                border_color=t.coral,
                icon=ICONS["refresh"],
            )
            self.settings_infobar.update_content(
                "Cài đặt phần cứng đang tạm khóa",
                "Chế độ treo máy đang bật. Hãy khôi phục về trạng thái ban đầu trước khi chỉnh sửa để bảo toàn dữ liệu snapshot.",
                severity="warning",
            )
        else:
            self.lbl_rail_status.config(text="Chế độ bình thường", fg=t.ink_muted)
            self.status_dot.set_state(t.sage, pulse=False)
            self.hero_card.configure(highlightbackground=t.border_card)
            self._lbl_hero_icon.config(fg=t.accent)
            self.lbl_hero_title.config(text="Chế độ bình thường", fg=t.ink_primary)
            self.lbl_hero_desc.config(
                text="Giảm xung CPU, khóa xung GPU, hạ màn hình về 60 Hz và giữ nguyên thời gian chờ màn hình khi sạc.",
                fg=t.ink_secondary,
            )
            self.btn_master.set_style(
                text="Bật chế độ treo máy",
                bg_color=t.accent,
                hover_color=t.accent_hover,
                fg_color=t.ink_on_accent,
                border_color=t.accent,
                icon=ICONS["power"],
            )
            self.settings_infobar.update_content(
                "Sẵn sàng tùy chỉnh",
                "Tất cả thay đổi chỉ tác động lên phiên treo máy và luôn giữ nguyên Power Plan gốc của Windows.",
                severity="info",
            )
            self.thermal_warned = False

        for sw in self._setting_switches:
            sw.set_enabled(not active)
        for ctrl in self._setting_controls:
            if hasattr(ctrl, "set_enabled"):
                ctrl.set_enabled(not active)
            else:
                try:
                    ctrl.configure(state=tk.DISABLED if active else tk.NORMAL)
                except Exception:
                    pass

    def _on_master_toggle(self) -> None:
        if self.busy:
            return
        self._save_config()
        currently_active = self.engine.is_afk_active()
        if currently_active and self.timer_target_dt is not None:
            self.timer_target_dt = None
            self.timer_triggered = False
            self._append_log("Đã tự hủy hẹn giờ vì bạn đã khôi phục thủ công.")
            self._sync_timer_ui()

        self.busy = True
        self.btn_master.set_enabled(False)
        self.btn_master.set_loading(True)
        self.btn_master.set_style(
            text="Đang khôi phục..." if currently_active else "Đang tối ưu..."
        )

        def worker() -> None:
            def ui_log(line: str) -> None:
                self.root.after(0, lambda l=line: self._append_log(l, persist=False))

            try:
                if currently_active:
                    self.engine.disable_afk(log_cb=ui_log)
                else:
                    self.engine.enable_afk(log_cb=ui_log)
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._append_log(f"Lỗi thực thi: {e}", persist=True))
            finally:
                self.root.after(0, self._finish_toggle)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_toggle(self) -> None:
        self.busy = False
        self.btn_master.set_loading(False)
        self.btn_master.set_enabled(True)
        active = self.engine.is_afk_active()
        if active:
            backup = self.engine.load_backup() or {}
            if not self._session_tracker.active:
                self._session_tracker.start(started_at=backup.get("activated_at"))
            self._safety_guard.reset()
            self._toast("Đã bật chế độ treo máy an toàn", "success")
        else:
            if self._session_tracker.active:
                snap = self._session_tracker.finish(reason="manual")
                if snap:
                    self._append_log(
                        f"Tổng kết phiên: {format_uptime(snap['duration_sec'])}, "
                        f"GPU TB {snap['gpu_temp_avg']}°C, {snap['gpu_power_avg_w']}W, {snap['energy_wh']:.2f} Wh."
                    )
            self._safety_guard.reset()
            self._toast("Đã khôi phục 100% trạng thái ban đầu", "success")
        self._sync_mode_ui()
        self._refresh_custom_apps_ui()
        self._refresh_live_session_ui()
        self._refresh_session_history_ui()

    # ------------------------------------------------------------------
    # Timer & Macro Controls
    # ------------------------------------------------------------------

    def _browse_macro_exe(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn tệp thực thi của ứng dụng Macro",
            filetypes=[("Tệp thực thi", "*.exe"), ("Tất cả tệp", "*.*")],
        )
        if chosen:
            self.var_macro_path.set(chosen)
            self._save_config()
            self._append_log(f"Đã chọn ứng dụng Macro: {chosen}")
            self._toast("Đã cập nhật đường dẫn Macro", "info")

    def _on_stop_macro_now(self) -> None:
        self._save_config()
        ok, msg = stop_macro_process(self.config.macro_exe_path)
        self._append_log(msg)
        self._toast(msg if len(msg) <= 46 else "Đã gửi lệnh dừng Macro", "success" if ok else "warning")

    def _apply_preset_hours(self, hours: int) -> None:
        self.var_timer_mode.set("countdown")
        self.var_timer_hours.set(str(hours))
        self.var_timer_minutes.set("0")
        self._save_config()
        self._toast(f"Đã chọn đếm ngược {hours} giờ", "info")

    def _sync_timer_ui(self) -> None:
        t = self.theme
        running = self.timer_target_dt is not None
        if running:
            self.btn_timer_toggle.set_style(
                text="Hủy hẹn giờ",
                bg_color=t.amber,
                hover_color=t.amber_hover,
                fg_color="#111111",
                border_color=t.amber,
            )
        else:
            self.btn_timer_toggle.set_style(
                text="Bật hẹn giờ",
                bg_color=t.bg_control,
                hover_color=t.bg_control_hover,
                fg_color=t.ink_primary,
                border_color=t.accent,
            )
            if not self.shutdown_pending:
                self.lbl_timer_status.config(text="Chưa đặt lịch", fg=t.ink_muted)

        for sw in self._timer_switches:
            sw.set_enabled(not running)
        for b in self._timer_buttons:
            b.set_enabled(not running)
        for ctrl in self._timer_controls:
            if hasattr(ctrl, "set_enabled"):
                ctrl.set_enabled(not running)
            else:
                try:
                    ctrl.configure(state=tk.DISABLED if running else tk.NORMAL)
                except Exception:
                    pass

        if self.shutdown_pending:
            self.btn_abort_shutdown.pack(side=tk.LEFT, padx=(8, 0))
        else:
            self.btn_abort_shutdown.pack_forget()

    def _on_timer_toggle(self) -> None:
        if self.timer_target_dt is not None:
            self.timer_target_dt = None
            self.timer_triggered = False
            self._append_log("Đã hủy hẹn giờ tự động.")
            self._sync_timer_ui()
            self._toast("Đã hủy hẹn giờ", "info")
            return

        self._save_config()
        now = datetime.now()
        if self.config.timer_mode == "countdown":
            total_mins = self.config.timer_hours * 60 + self.config.timer_minutes
            if total_mins <= 0:
                messagebox.showwarning("Thời gian chưa hợp lệ", "Chọn thời gian đếm ngược lớn hơn 0 phút.")
                return
            target = now + timedelta(minutes=total_mins)
        else:
            target = now.replace(
                hour=self.config.timer_clock_hour,
                minute=self.config.timer_clock_minute,
                second=0,
                microsecond=0,
            )
            if target <= now:
                target += timedelta(days=1)

        self.timer_target_dt = target
        self.timer_triggered = False
        action_txt = (
            "tắt Macro, khôi phục và tắt máy an toàn"
            if self.config.timer_shutdown_after_restore
            else "tắt Macro và khôi phục trạng thái ban đầu"
        )
        self._append_log(f"Đã đặt lịch lúc {target.strftime('%H:%M %d/%m')} sẽ {action_txt}.")
        self._sync_timer_ui()
        self._update_timer_label()
        self._toast(f"Đã hẹn giờ lúc {target.strftime('%H:%M')}", "success")

    def _update_timer_label(self) -> None:
        if self.timer_target_dt is None:
            return
        remaining = max(0, int((self.timer_target_dt - datetime.now()).total_seconds()))
        hrs, rem = divmod(remaining, 3600)
        mins, secs = divmod(rem, 60)
        act = "tắt máy" if self.config.timer_shutdown_after_restore else "khôi phục"
        self.lbl_timer_status.config(
            text=f"Còn {hrs:02d}:{mins:02d}:{secs:02d} sẽ {act} ({self.timer_target_dt.strftime('%H:%M')})",
            fg=self.theme.amber,
        )

    def _cancel_timer_loop(self) -> None:
        if self._timer_after_id is not None:
            try:
                self.root.after_cancel(self._timer_after_id)
            except tk.TclError:
                pass
            self._timer_after_id = None

    def _on_root_destroy(self, e: tk.Event) -> None:
        if e.widget is self.root:
            self.stop_event.set()
            self._cancel_timer_loop()
            self._cancel_stage_resize()
            if self._tray is not None:
                self._tray.stop()
            self.animator.cancel_all()

    def _timer_tick(self) -> None:
        self._timer_after_id = None
        if self.stop_event.is_set():
            return
        self._reload_log_from_file()
        if self.timer_target_dt is not None and not self.timer_triggered:
            self._update_timer_label()
            if datetime.now() >= self.timer_target_dt:
                self.timer_triggered = True
                self.timer_target_dt = None
                self._execute_scheduled_action()
        try:
            if self.root.winfo_exists():
                self._timer_after_id = self.root.after(1000, self._timer_tick)
        except tk.TclError:
            pass

    def _execute_scheduled_action(self) -> None:
        self._save_config()
        do_shutdown = self.config.timer_shutdown_after_restore
        self.busy = True
        self.btn_master.set_enabled(False)
        self.btn_master.set_loading(True)
        self.btn_master.set_style(text="Đang thực thi lịch hẹn...")
        self.lbl_timer_status.config(
            text="Đang khôi phục và chuẩn bị tắt máy..." if do_shutdown else "Đang khôi phục trạng thái ban đầu...",
            fg=self.theme.coral_text if do_shutdown else self.theme.sage,
        )

        def worker() -> None:
            def ui_log(line: str) -> None:
                self.root.after(0, lambda l=line: self._append_log(l, persist=False))

            shutdown_ok = False
            try:
                if do_shutdown:
                    shutdown_ok, _ = self.engine.restore_and_safe_shutdown(
                        log_cb=ui_log,
                        delay_seconds=self.config.timer_shutdown_delay_sec,
                        close_game_gracefully=self.config.timer_graceful_close_game,
                    )
                else:
                    if self.engine.is_afk_active():
                        self.engine.disable_afk(log_cb=ui_log, restart_stopped_apps=True)
                    else:
                        self.root.after(0, lambda: self._append_log("Đến giờ hẹn: chế độ treo máy đã tắt sẵn.", persist=True))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._append_log(f"Lỗi thực thi hẹn giờ: {e}", persist=True))
            finally:
                def done() -> None:
                    self.busy = False
                    self.btn_master.set_loading(False)
                    self.btn_master.set_enabled(True)
                    self.shutdown_pending = bool(do_shutdown and shutdown_ok)
                    if not self.engine.is_afk_active() and self._session_tracker.active:
                        self._session_tracker.finish(reason="timer_shutdown" if do_shutdown else "timer_restore")
                    self._safety_guard.reset()
                    self._sync_mode_ui()
                    self._sync_timer_ui()
                    self._refresh_custom_apps_ui()
                    self._refresh_live_session_ui()
                    self._refresh_session_history_ui()
                    if self.shutdown_pending:
                        self.lbl_timer_status.config(
                            text=f"Tắt sau {self.config.timer_shutdown_delay_sec}s — bấm Hủy tắt máy để dừng",
                            fg=self.theme.coral_text,
                        )
                self.root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_abort_shutdown(self) -> None:
        ok, msg = abort_shutdown()
        self._append_log(msg)
        if ok:
            self.shutdown_pending = False
            self._sync_timer_ui()
            self.lbl_timer_status.config(text="Đã hủy lệnh tắt máy", fg=self.theme.sage)
            self._toast("Đã hủy lệnh tắt máy", "success")

    def _elevate_now(self) -> None:
        if relaunch_as_admin(module_args=["-m", "afk_optimizer"]):
            self.stop_event.set()
            self.root.destroy()
        else:
            messagebox.showwarning("Quyền quản trị", "Không thể mở lại bằng quyền quản trị vì hộp thoại UAC đã bị hủy.")

    # ------------------------------------------------------------------
    # Logging & Events
    # ------------------------------------------------------------------

    def _set_last_event(self, text: str) -> None:
        clean = text.strip()
        self._last_event_text = clean
        short = clean if len(clean) <= 92 else clean[:89] + "..."
        self.lbl_last_event.config(text=short)

    def _reload_log_from_file(self, force: bool = False) -> None:
        sig = get_log_file_signature()
        if not force and sig == self._log_file_sig:
            return
        self._log_file_sig = sig
        content = read_log_file()
        self._raw_log_text = content
        self._render_log_view()
        if content:
            last_lines = [ln for ln in content.splitlines() if ln.strip()]
            if last_lines:
                self._set_last_event(last_lines[-1])

    def _append_log(self, text: str, persist: bool = True) -> None:
        line = append_log(text) if persist else text
        self._log_file_sig = get_log_file_signature()
        self._raw_log_text += line + "\n"
        mode = str(self.var_log_filter.get())
        if mode == "all" and not self._log_query.strip():
            self.txt_log.configure(state=tk.NORMAL)
            self._insert_styled_line(line)
            self.txt_log.see(tk.END)
            self.txt_log.configure(state=tk.DISABLED)
        else:
            self._render_log_view()
        self._set_last_event(line)

    def _clear_log(self) -> None:
        clear_log_file()
        self._log_file_sig = get_log_file_signature()
        self._raw_log_text = ""
        self._render_log_view()
        self._set_last_event("")
        self._toast("Đã xóa toàn bộ nhật ký", "info")

    # ------------------------------------------------------------------
    # Telemetry Loop
    # ------------------------------------------------------------------

    def _telemetry_loop(self) -> None:
        tick = 0
        while not self.stop_event.is_set():
            try:
                t = read_telemetry(self.config.target_process_name)
                if tick % 3 == 0 and self.engine.is_afk_active():
                    self.engine.reapply_process_if_active(
                        log_cb=lambda l: self.root.after(0, lambda line=l: self._append_log(line, persist=False))
                    )
                self.root.after(0, lambda data=t: self._update_telemetry_ui(data))
            except Exception:
                pass
            tick += 1
            for _ in range(30):
                if self.stop_event.is_set():
                    break
                time.sleep(0.1)

    def _set_label_if_changed(self, lbl: tk.Label, text: str, fg: Optional[str] = None) -> None:
        key = id(lbl)
        sig = (text, fg)
        if self._label_cache.get(key) == sig:
            return
        self._label_cache[key] = sig
        if fg is not None:
            lbl.config(text=text, fg=fg)
        else:
            lbl.config(text=text)

    def _update_telemetry_ui(self, t: dict[str, Any], record_spark: bool = True) -> None:
        self._last_telemetry = dict(t)
        pal = self.theme
        temp = t.get("gpu_temp_c")
        pwr = t.get("gpu_power_w")
        clk = t.get("gpu_clock_mhz")
        vram_u = t.get("gpu_vram_used_mb")
        vram_t = t.get("gpu_vram_total_mb")
        pstate = t.get("gpu_pstate")
        gpu_util = t.get("gpu_util_pct")
        cpu_total = t.get("cpu_total_pct")
        ram_pct = t.get("ram_used_pct")

        # Update sparkline histories (kept across theme switches)
        if record_spark:
            for s_key, s_val in (
                ("gpu_temp", temp),
                ("gpu_power", pwr),
                ("cpu_pct", cpu_total),
                ("ram_pct", ram_pct),
            ):
                if s_val is not None:
                    self._spark_history[s_key].append(float(s_val))
                    chart = self.spark_charts.get(s_key)
                    if chart is not None:
                        chart.push(float(s_val))

        self.thermal_bar.update_reading(temp, pwr, self.config.thermal_alert_temp_c)

        if temp is not None:
            t_color = pal.sage if temp <= 48 else (pal.amber if temp < self.config.thermal_alert_temp_c else (pal.coral_text if pal.is_dark else pal.coral))
            self._set_label_if_changed(self.metric_labels["gpu_temp"], f"{temp} °C", t_color)
        else:
            self._set_label_if_changed(self.metric_labels["gpu_temp"], "Không có", pal.ink_muted)

        # Record session metrics & evaluate 2-tier Active Safety Guard
        afk_active = self.engine.is_afk_active()
        self._session_tracker.record(t)
        self._refresh_live_session_ui()

        for evt in self._safety_guard.evaluate(t, afk_active, self.config):
            self._handle_safety_event(evt)

        if self._tray is not None and self._tray.is_running:
            state_lbl = "Đang treo máy" if afk_active else "Bình thường"
            t_lbl = f" · GPU {temp}°C" if temp is not None else ""
            self._tray.update_tooltip(f"Taskbar Hero AFK — {state_lbl}{t_lbl}")

        self._set_label_if_changed(self.metric_labels["gpu_power"], f"{pwr} W" if pwr is not None else "—")
        self._set_label_if_changed(self.metric_labels["gpu_clock"], f"{clk} MHz" if clk is not None else "—")
        self._set_label_if_changed(
            self.metric_labels["gpu_vram"],
            f"{vram_u}/{vram_t} MB" if (vram_u is not None and vram_t is not None) else "—",
        )
        if "gpu_pstate_util" in self.metric_labels:
            ps_txt = f"{pstate or '—'}"
            if gpu_util is not None:
                ps_txt += f" / {gpu_util}%"
            self._set_label_if_changed(self.metric_labels["gpu_pstate_util"], ps_txt)

        cpu_perf = t.get("cpu_perf_pct")
        self._set_label_if_changed(
            self.metric_labels["cpu_perf"],
            f"{cpu_perf} %" if cpu_perf is not None else "—",
            pal.sage if (cpu_perf is not None and cpu_perf <= 100) else pal.ink_primary,
        )
        if "cpu_total" in self.metric_labels:
            self._set_label_if_changed(self.metric_labels["cpu_total"], f"{cpu_total}%" if cpu_total is not None else "—")
        if "sys_ram" in self.metric_labels:
            ram_u = t.get("ram_used_mb")
            ram_tot = t.get("ram_total_mb")
            if ram_u is not None and ram_tot is not None:
                self._set_label_if_changed(self.metric_labels["sys_ram"], f"{ram_u/1024:.1f}/{ram_tot/1024:.0f} GB ({ram_pct}%)")
            else:
                self._set_label_if_changed(self.metric_labels["sys_ram"], "—")

        if t.get("tbh_running"):
            ram = t.get("tbh_ram_mb")
            self._set_label_if_changed(
                self.metric_labels["game_state"],
                f"Đang chạy ({ram} MB)" if ram is not None else "Đang chạy",
                pal.sage,
            )
        else:
            self._set_label_if_changed(self.metric_labels["game_state"], "Chưa mở", pal.ink_muted)

        prof = t.get("display_profile")
        if isinstance(prof, dict) and prof.get("label"):
            self._set_label_if_changed(
                self.metric_labels["display_out"],
                str(prof["label"]),
                pal.accent if prof.get("mode") == "external_only" else pal.ink_secondary,
            )
        else:
            self._set_label_if_changed(self.metric_labels["display_out"], "—", pal.ink_muted)

        hz = t.get("display_hz")
        br = t.get("brightness_pct")
        disp_txt = f"{hz} Hz" if hz is not None else "—"
        if br is not None:
            disp_txt += f" / {br}%"
        self._set_label_if_changed(
            self.metric_labels["display_hz"],
            disp_txt,
            pal.accent if hz == 60 else pal.ink_primary,
        )
        if "display_res" in self.metric_labels:
            self._set_label_if_changed(self.metric_labels["display_res"], str(t.get("display_res") or "—"))

        self._set_label_if_changed(self.metric_labels["power_plan"], str(t.get("power_plan_name") or "—"))

        bat_pct = t.get("battery_pct")
        bat_full = t.get("battery_full_mwh")
        if bat_pct is not None:
            b_txt = f"{bat_pct}%"
            if bat_full:
                b_txt += f" ({bat_full / 1000:.0f} Wh)"
            self._set_label_if_changed(self.metric_labels["battery"], b_txt, pal.sage)
        else:
            self._set_label_if_changed(self.metric_labels["battery"], "—", pal.ink_muted)

        if "battery_health" in self.metric_labels:
            bh = t.get("battery_health_pct")
            if bh is None:
                bh = (self._static_hardware.get("battery") or {}).get("health_pct")
            ac_online = t.get("battery_online")
            ac_lbl = "AC" if ac_online is True else ("Pin" if ac_online is False else "")
            if bh is not None:
                self._set_label_if_changed(self.metric_labels["battery_health"], f"{bh}% ({ac_lbl})" if ac_lbl else f"{bh}%")
            else:
                self._set_label_if_changed(self.metric_labels["battery_health"], ac_lbl or "—")

        # Update detailed System Info page live labels
        if self.sys_labels:
            def sput(key: str, text: str, fg: Optional[str] = None) -> None:
                lbl = self.sys_labels.get(key)
                if lbl is not None:
                    self._set_label_if_changed(lbl, text, fg)

            sput("sys_uptime", format_uptime(t.get("uptime_sec")))

            cpu_clk = t.get("cpu_clock_mhz")
            sput("cpu_live", f"{cpu_total if cpu_total is not None else '—'}%  |  {cpu_perf if cpu_perf is not None else '—'}%  |  {f'{cpu_clk} MHz' if cpu_clk else '—'}")
            cpu_tc = t.get("cpu_temp_c")
            sput("cpu_temp", f"{cpu_tc} °C" if cpu_tc is not None else "Không hỗ trợ cảm biến native")

            ram_u = t.get("ram_used_mb")
            ram_tot = t.get("ram_total_mb")
            ram_av = t.get("ram_avail_mb")
            sput("ram_usage", f"{ram_u} / {ram_tot} MB ({ram_pct}%)" if (ram_u is not None and ram_tot is not None) else "—")
            sput("ram_avail", f"{ram_av} MB ({ram_av/1024:.1f} GB)" if ram_av is not None else "—")
            pf_u = t.get("pagefile_used_mb")
            pf_t = t.get("pagefile_total_mb")
            sput("ram_pagefile", f"{pf_u} / {pf_t} MB" if (pf_u is not None and pf_t is not None) else "—")

            if t.get("gpu_name"):
                sput("gpu_name", str(t["gpu_name"]))
            if t.get("gpu_driver"):
                sput("gpu_driver", str(t["gpu_driver"]))
            sput("gpu_temp_pstate", f"{f'{temp} °C' if temp is not None else '—'}  |  {pstate or '—'}")
            plim = t.get("gpu_power_limit_w")
            sput("gpu_power", f"{f'{pwr} W' if pwr is not None else '—'}  /  {f'{plim} W' if plim is not None else '—'}")
            nv_static = next((g for g in (self._static_hardware.get("gpus") or []) if g.get("vendor") == "NVIDIA"), {})
            max_c = nv_static.get("max_graphics_mhz")
            mem_c = t.get("gpu_mem_clock_mhz")
            sput("gpu_clocks", f"{clk or '—'} MHz / {mem_c or '—'} MHz" + (f"  (Max {max_c} MHz)" if max_c else ""))
            mem_util = t.get("gpu_mem_util_pct")
            sput("gpu_util", f"{gpu_util if gpu_util is not None else '—'}%  |  Mem Ctrl: {mem_util if mem_util is not None else '—'}%")
            sput("gpu_vram", f"{vram_u}/{vram_t} MB" if (vram_u is not None and vram_t is not None) else "—")
            gen = t.get("gpu_pcie_gen")
            wid = t.get("gpu_pcie_width")
            fan = t.get("gpu_fan_pct")
            sput("gpu_pcie_fan", f"PCIe Gen {gen} x{wid}" if gen else "PCIe —" + (f"  |  Quạt {fan}%" if fan is not None else "  |  Quạt N/A"))

            sput("disp_profile", str(prof["label"]) if isinstance(prof, dict) else "—")
            sput("disp_bright", f"{br}%" if br is not None else "Không áp dụng (màn rời)")

            ac_online = t.get("battery_online")
            chg = t.get("battery_charging")
            src_txt = "Cắm sạc (AC)" if ac_online is True else ("Đang dùng pin" if ac_online is False else "Không rõ")
            if chg:
                src_txt += " · Đang sạc"
            elif t.get("battery_discharging"):
                src_txt += " · Đang xả"
            sput("bat_source", src_txt)
            life = t.get("battery_life_sec")
            sput("bat_pct_time", f"{bat_pct if bat_pct is not None else '—'}%" + (f"  (Còn {format_uptime(life)})" if life else ""))
            rate = t.get("battery_rate_w")
            volt = t.get("battery_voltage_mv")
            sput("bat_rate", f"{f'{rate:.1f} W' if rate is not None else '—'}  |  {f'{volt/1000:.2f} V' if volt else '—'}")
            design = t.get("battery_design_mwh") or (self._static_hardware.get("battery") or {}).get("design_capacity_mwh")
            full_m = bat_full or (self._static_hardware.get("battery") or {}).get("full_charged_mwh")
            if design and full_m:
                sput("bat_cap", f"{design/1000:.1f} Wh / {full_m/1000:.1f} Wh")
            elif full_m:
                sput("bat_cap", f"— / {full_m/1000:.1f} Wh")
            bh = t.get("battery_health_pct")
            if bh is None:
                bh = (self._static_hardware.get("battery") or {}).get("health_pct")
            cyc = t.get("battery_cycle_count")
            if cyc is None:
                cyc = (self._static_hardware.get("battery") or {}).get("cycle_count")
            if bh is not None:
                sput("bat_health", f"{bh}% (chai {round(max(0.0, 100.0 - bh), 1)}%)  |  {cyc if cyc is not None else '—'} chu kỳ")
            sput("bat_plan", str(t.get("power_plan_name") or "—"))

            if t.get("tbh_running"):
                sput("proc_status", f"Đang chạy (PID {t.get('tbh_pid') or '—'})", pal.sage)
                sput("proc_res", f"RAM {t.get('tbh_ram_mb') or '—'} MB  |  CPU {t.get('tbh_cpu_thread_pct') or '—'}%")
                sput("proc_prio", str(t.get("tbh_priority") or "—"))
                sput("proc_aff", str(t.get("tbh_affinity") or "—"))
                sput("proc_eco", "Đang bật (AFK)" if (self.engine.is_afk_active() and self.config.enable_ecoqos) else "Tắt")
            else:
                sput("proc_status", "Chưa mở", pal.ink_muted)
                sput("proc_res", "—")
                sput("proc_prio", "—")
                sput("proc_aff", "—")
                sput("proc_eco", "—")

    # ------------------------------------------------------------------
    # Active Safety Guard & System Tray Lifecycle
    # ------------------------------------------------------------------

    def _handle_safety_event(self, evt: dict[str, Any]) -> None:
        etype = evt.get("type")
        if etype == "thermal_warn":
            self.thermal_warned = True
            msg = f"Cảnh báo nhiệt độ GPU đạt {evt['temp_c']} °C (vượt ngưỡng {evt['threshold_c']} °C)."
            self._append_log(msg)
            self._toast(msg, "warning")
            if self._tray is not None:
                self._tray.notify("Cảnh báo nhiệt độ GPU", msg, severity="warning")
        elif etype == "thermal_emergency":
            msg = f"QUÁ NHIỆT KHẨN CẤP: GPU >= {evt['threshold_c']} °C trong {evt['hold_sec']}s — tự bảo vệ!"
            self._append_log(msg)
            if self._tray is not None:
                self._tray.notify("Bảo vệ quá nhiệt khẩn cấp", msg, severity="error")
            self._trigger_emergency("Quá nhiệt GPU khẩn cấp", do_shutdown=self.config.thermal_emergency_shutdown, reason_key="thermal_emergency")
        elif etype == "ac_lost":
            msg = f"Phát hiện mất nguồn sạc AC! Đang chạy pin ({evt.get('battery_pct')}%)."
            self._append_log(msg)
            self._toast(msg, "warning")
            if self._tray is not None:
                self._tray.notify("Mất nguồn sạc AC", msg, severity="warning")
        elif etype == "ac_restored":
            msg = f"Đã có nguồn sạc AC trở lại (pin {evt.get('battery_pct')}%)."
            self._append_log(msg)
            self._toast(msg, "success")
            if self._tray is not None:
                self._tray.notify("Đã kết nối lại nguồn AC", msg, severity="info")
        elif etype == "battery_critical":
            msg = f"Pin yếu ({evt['battery_pct']}% <= {evt['min_pct']}%) khi mất sạc — tự khôi phục & tắt máy an toàn!"
            self._append_log(msg)
            if self._tray is not None:
                self._tray.notify("Pin yếu — Tắt máy an toàn", msg, severity="error")
            self._trigger_emergency("Pin yếu khi mất nguồn AC", do_shutdown=True, reason_key="battery_critical")

    def _trigger_emergency(self, reason: str, do_shutdown: bool, reason_key: str) -> None:
        if self._emergency_running or self.busy:
            return
        self._emergency_running = True
        self.busy = True
        self.btn_master.set_enabled(False)
        self.btn_master.set_loading(True)

        def worker() -> None:
            def ui_log(line: str) -> None:
                self.root.after(0, lambda l=line: self._append_log(l, persist=False))

            sd_ok = False
            try:
                sd_ok, _ = self.engine.execute_emergency_protection(
                    reason=reason,
                    do_shutdown=do_shutdown,
                    log_cb=ui_log,
                )
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._append_log(f"Lỗi bảo vệ khẩn cấp: {e}", persist=True))
            finally:
                def done() -> None:
                    self._emergency_running = False
                    self.busy = False
                    self.btn_master.set_loading(False)
                    self.btn_master.set_enabled(True)
                    if self._session_tracker.active:
                        self._session_tracker.finish(reason=reason_key)
                    self.shutdown_pending = bool(do_shutdown and sd_ok)
                    self._sync_mode_ui()
                    self._sync_timer_ui()
                    self._refresh_custom_apps_ui()
                    self._refresh_live_session_ui()
                    self._refresh_session_history_ui()
                self.root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _init_tray(self) -> None:
        try:
            tray = SystemTrayController(
                on_open=lambda: self.root.after(0, self._show_from_tray),
                on_toggle_afk=lambda: self.root.after(0, self._on_master_toggle),
                on_abort_shutdown=lambda: self.root.after(0, self._on_abort_shutdown),
                on_exit=lambda: self.root.after(0, self._exit_app_completely),
                is_afk_active=self.engine.is_afk_active,
                is_shutdown_pending=lambda: self.shutdown_pending,
            )
            if tray.start():
                self._tray = tray
        except Exception:
            self._tray = None

    def _show_from_tray(self) -> None:
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    def _on_close(self) -> None:
        should_hide = (
            self._tray is not None
            and self._tray.is_running
            and (
                self.engine.is_afk_active()
                or self.timer_target_dt is not None
                or self.config.minimize_to_tray_on_close
            )
        )
        if should_hide:
            self.root.withdraw()
            if not self._tray_notified_hide and self._tray is not None:
                self._tray_notified_hide = True
                self._tray.notify(
                    "Taskbar Hero AFK Optimizer",
                    "Ứng dụng đang chạy gọn dưới khay hệ thống. Nhấn chuột phải vào biểu tượng để mở lại hoặc thoát hẳn.",
                    severity="info",
                )
            return
        self._exit_app_completely()

    def _exit_app_completely(self) -> None:
        if self.timer_target_dt is not None:
            if not messagebox.askyesno(
                "Hẹn giờ đang chạy",
                f"Lịch tự động sẽ chạy lúc {self.timer_target_dt.strftime('%H:%M')}.\n"
                "Đóng cửa sổ sẽ hủy lịch hẹn này. Bạn muốn tiếp tục đóng không?",
            ):
                return
            self.timer_target_dt = None
        if self.engine.is_afk_active():
            ans = messagebox.askyesnocancel(
                "Chế độ treo máy đang bật",
                "Chế độ tối ưu treo máy hiện đang bật.\n\n"
                "Chọn Yes để quay về trạng thái ban đầu rồi thoát.\n"
                "Chọn No để giữ nguyên chế độ treo máy và thoát.\n"
                "Chọn Cancel để ở lại.",
            )
            if ans is None:
                return
            if ans is True:
                self.engine.disable_afk()
                if self._session_tracker.active:
                    self._session_tracker.finish(reason="exit_restore")
        self.stop_event.set()
        self._cancel_timer_loop()
        if self._tray is not None:
            self._tray.stop()
        self.animator.cancel_all()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    AFKOptimizerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

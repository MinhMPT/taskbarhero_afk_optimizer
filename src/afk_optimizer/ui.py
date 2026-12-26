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
    read_log_file,
    read_telemetry,
    relaunch_as_admin,
    set_keep_awake,
    stop_macro_process,
)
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
    FluentSearchBox,
    FluentSlider,
    RoundedButton,
    SegmentedControl,
    SettingsCard,
    SettingsExpander,
    SmoothScrollFrame,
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

    def __init__(self, root: tk.Tk) -> None:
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
        self._last_event_text: str = ""
        self._raw_log_text: str = ""
        self._log_file_sig: tuple[int, int] = (-1, -1)
        self._log_query: str = ""
        self._settings_query: str = ""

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

        self._build_layout()
        self._switch_page("control", animate=False)
        self._sync_mode_ui()
        self._sync_timer_ui()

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
        self.root.report_callback_exception = self._handle_tk_exception

        self.telemetry_thread = threading.Thread(target=self._telemetry_loop, daemon=True)
        self.telemetry_thread.start()
        self.root.after(1000, self._timer_tick)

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

        self._build_layout()
        self._switch_page(saved_page, animate=False)
        self._sync_mode_ui()
        self._sync_timer_ui()

        if saved_log_text:
            self._raw_log_text = saved_log_text
            self._render_log_view()
        if saved_event:
            self._set_last_event(saved_event)
        if saved_telemetry:
            self._update_telemetry_ui(saved_telemetry)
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

        self._build_rail(rail)

        # Pages (control & settings use SmoothScrollFrame; log fills height)
        ctrl_scroll = SmoothScrollFrame(self._pages_host, theme=t, animator=self.animator)
        set_scroll = SmoothScrollFrame(self._pages_host, theme=t, animator=self.animator)
        log_frame = tk.Frame(self._pages_host, bg=t.bg_stage)

        self._scroll_frames["control"] = ctrl_scroll
        self._scroll_frames["settings"] = set_scroll
        self.pages: dict[str, tk.Frame] = {
            "control": ctrl_scroll,
            "settings": set_scroll,
            "log": log_frame,
        }

        ctrl_inner = tk.Frame(ctrl_scroll.content, bg=t.bg_stage, padx=30, pady=24)
        ctrl_inner.pack(fill=tk.BOTH, expand=True)
        self._build_control_page(ctrl_inner)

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

        # Page Title
        tk.Label(
            page,
            text="Tổng quan",
            font=f.f_display(22, "bold"),
            fg=t.ink_primary,
            bg=t.bg_stage,
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            page,
            text="Tối ưu phần cứng an toàn, bảo vệ nhiệt độ GPU/CPU và khôi phục chính xác 100%.",
            font=f.f_body(9),
            fg=t.ink_muted,
            bg=t.bg_stage,
            anchor="w",
        ).pack(fill=tk.X, pady=(3, 18))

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

        # Tile 2: CPU & Game
        tile_cpu = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_cpu.grid(row=0, column=1, sticky="nsew", padx=6)
        self._tile_header(tile_cpu, ICONS["cpu"], "CPU & Game")
        self.metric_labels["cpu_perf"] = self._tile_primary(tile_cpu, "—")
        self.metric_labels["game_state"] = self._tile_kv(tile_cpu, "TaskBarHero")

        # Tile 3: Display
        tile_disp = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_disp.grid(row=0, column=2, sticky="nsew", padx=6)
        self._tile_header(tile_disp, ICONS["display"], "Màn hình")
        self.metric_labels["display_hz"] = self._tile_primary(tile_disp, "—")
        self.metric_labels["display_out"] = self._tile_kv(tile_disp, "Ngõ ra")

        # Tile 4: Power & Battery
        tile_pwr = FluentCard(grid, theme=t, padx=14, pady=12)
        tile_pwr.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        self._tile_header(tile_pwr, ICONS["battery"], "Nguồn & Pin")
        self.metric_labels["battery"] = self._tile_primary(tile_pwr, "—")
        self.metric_labels["power_plan"] = self._tile_kv(tile_pwr, "Power Plan")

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
    # Page 2: Cài đặt phần cứng (Authentic Windows 11 Settings Cards)
    # ------------------------------------------------------------------

    def _build_settings_page(self, page: tk.Frame) -> None:
        t = self.theme
        f = self.fonts

        tk.Label(
            page,
            text="Cài đặt phần cứng",
            font=f.f_display(22, "bold"),
            fg=t.ink_primary,
            bg=t.bg_stage,
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            page,
            text="Mọi thay đổi tự động lưu vào config.json và áp dụng trong lần kích hoạt tiếp theo.",
            font=f.f_body(9),
            fg=t.ink_muted,
            bg=t.bg_stage,
            anchor="w",
        ).pack(fill=tk.X, pady=(3, 14))

        self.settings_infobar = FluentInfoBar(
            page,
            title="Sẵn sàng tùy chỉnh",
            message="Tất cả thay đổi chỉ tác động lên phiên treo máy và luôn giữ nguyên Power Plan gốc của Windows.",
            severity="info",
            theme=t,
            fonts=f,
        )
        self.settings_infobar.pack(fill=tk.X, pady=(0, 8))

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
        g_sys.append(exp_apps)

        exp_safe = SettingsExpander(
            page,
            title="Giữ máy tỉnh & Cảnh báo nhiệt độ",
            subtitle="Chặn Windows Modern Standby tự ngủ khi gập nắp và cảnh báo nếu GPU vượt ngưỡng.",
            icon=ICONS["shield"],
            expanded=True,
            search_keywords="keep awake sleep modern standby thermal temp nhiet do canh bao",
            theme=t,
            fonts=f,
            animator=self.animator,
        )
        exp_safe.pack(fill=tk.X, pady=(0, 6))
        sw_ka = ToggleSwitch(exp_safe.control_frame, self.var_keep_awake, command=self._save_config, parent_bg=t.bg_card, theme=t, animator=self.animator)
        sw_ka.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_ka)

        r_th = exp_safe.add_row("Ngưỡng cảnh báo nhiệt GPU", "Ghi cảnh báo vào nhật ký khi nhiệt độ đạt mốc này.")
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
        g_sys.append(exp_safe)
        self._setting_groups.append((h_sys, g_sys))

        # Group 5: Giao diện (Always unlocked — safe to change anytime)
        h_ui = self._section_heading(page, "Giao diện", pady=(14, 8))
        card_theme = SettingsCard(
            page,
            title="Chủ đề ứng dụng",
            subtitle="Chọn giao diện tối hoặc sáng theo phong cách Windows 11 Settings.",
            icon=ICONS["theme"],
            search_keywords="theme dark light mau sac giao dien chu de",
            theme=t,
            fonts=f,
        )
        card_theme.pack(fill=tk.X, pady=(0, 12))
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
        self._setting_groups.append((h_ui, [card_theme]))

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

        title_box = tk.Frame(hdr, bg=t.bg_stage)
        title_box.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            title_box,
            text="Nhật ký hoạt động",
            font=f.f_display(22, "bold"),
            fg=t.ink_primary,
            bg=t.bg_stage,
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            title_box,
            text="Tự động đồng bộ trực tiếp từ data/afk_optimizer.log.",
            font=f.f_body(9),
            fg=t.ink_muted,
            bg=t.bg_stage,
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 0))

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

    def _switch_page(self, key: str, animate: bool = True) -> None:
        if key not in self.pages:
            return
        changed = key != self.current_page
        self.current_page = key
        self.nav_rail.select(key, animate=animate)

        if key == "log":
            self._reload_log_from_file()

        for k, frame in self.pages.items():
            if k != key:
                frame.place_forget()

        target_frame = self.pages[key]
        self.animator.cancel("page_enter")

        if animate and changed and self.root.winfo_viewable():
            target_frame.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0, y=18)

            def slide(t: float) -> None:
                y_off = int(round(lerp(18.0, 0.0, t)))
                target_frame.place_configure(y=y_off)

            self.animator.animate("page_enter", 185, slide, ease_out_cubic)
        else:
            target_frame.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0, y=0)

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
        self.config.enable_keep_awake = bool(self.var_keep_awake.get())
        self.config.thermal_alert_temp_c = self._safe_int(self.var_thermal_limit, 68, 60, 88)
        self.config.timer_mode = str(self.var_timer_mode.get())
        self.config.timer_hours = self._safe_int(self.var_timer_hours, 6, 0, 24)
        self.config.timer_minutes = self._safe_int(self.var_timer_minutes, 0, 0, 59)
        self.config.timer_clock_hour = self._safe_int(self.var_clock_hour, 6, 0, 23)
        self.config.timer_clock_minute = self._safe_int(self.var_clock_minute, 30, 0, 59)
        self.config.timer_shutdown_after_restore = bool(self.var_timer_shutdown.get())
        self.config.timer_graceful_close_game = bool(self.var_timer_close_game.get())
        self.config.enable_stop_macro_on_restore = bool(self.var_stop_macro.get())
        self.config.macro_exe_path = str(self.var_macro_path.get()).strip()
        self.config.ui_theme = self.theme.name
        self.config.save()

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
        self._sync_mode_ui()
        if self.engine.is_afk_active():
            self._toast("Đã bật chế độ treo máy an toàn", "success")
        else:
            self._toast("Đã khôi phục 100% trạng thái ban đầu", "success")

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

    def _timer_tick(self) -> None:
        if self.stop_event.is_set():
            return
        self._reload_log_from_file()
        if self.timer_target_dt is not None and not self.timer_triggered:
            self._update_timer_label()
            if datetime.now() >= self.timer_target_dt:
                self.timer_triggered = True
                self.timer_target_dt = None
                self._execute_scheduled_action()
        self.root.after(1000, self._timer_tick)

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
                    self._sync_mode_ui()
                    self._sync_timer_ui()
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

    def _update_telemetry_ui(self, t: dict[str, Any]) -> None:
        self._last_telemetry = dict(t)
        pal = self.theme
        temp = t.get("gpu_temp_c")
        pwr = t.get("gpu_power_w")
        clk = t.get("gpu_clock_mhz")
        vram_u = t.get("gpu_vram_used_mb")
        vram_t = t.get("gpu_vram_total_mb")

        self.thermal_bar.update_reading(temp, pwr, self.config.thermal_alert_temp_c)

        if temp is not None:
            t_color = pal.sage if temp <= 48 else (pal.amber if temp < self.config.thermal_alert_temp_c else (pal.coral_text if pal.is_dark else pal.coral))
            self.metric_labels["gpu_temp"].config(text=f"{temp} °C", fg=t_color)
            if temp >= self.config.thermal_alert_temp_c and not self.thermal_warned and self.engine.is_afk_active():
                self.thermal_warned = True
                self._append_log(f"Cảnh báo nhiệt độ GPU đạt {temp} °C (vượt ngưỡng {self.config.thermal_alert_temp_c} °C).")
        else:
            self.metric_labels["gpu_temp"].config(text="Không có", fg=pal.ink_muted)

        self.metric_labels["gpu_power"].config(text=f"{pwr} W" if pwr is not None else "—")
        self.metric_labels["gpu_clock"].config(text=f"{clk} MHz" if clk is not None else "—")
        self.metric_labels["gpu_vram"].config(
            text=f"{vram_u}/{vram_t} MB" if (vram_u is not None and vram_t is not None) else "—"
        )

        cpu_perf = t.get("cpu_perf_pct")
        self.metric_labels["cpu_perf"].config(
            text=f"{cpu_perf} %" if cpu_perf is not None else "—",
            fg=pal.sage if (cpu_perf is not None and cpu_perf <= 100) else pal.ink_primary,
        )

        if t.get("tbh_running"):
            ram = t.get("tbh_ram_mb")
            self.metric_labels["game_state"].config(
                text=f"Đang chạy ({ram} MB)" if ram is not None else "Đang chạy",
                fg=pal.sage,
            )
        else:
            self.metric_labels["game_state"].config(text="Chưa mở", fg=pal.ink_muted)

        prof = t.get("display_profile")
        if isinstance(prof, dict) and prof.get("label"):
            self.metric_labels["display_out"].config(
                text=str(prof["label"]),
                fg=pal.accent if prof.get("mode") == "external_only" else pal.ink_secondary,
            )
        else:
            self.metric_labels["display_out"].config(text="—", fg=pal.ink_muted)

        hz = t.get("display_hz")
        br = t.get("brightness_pct")
        disp_txt = f"{hz} Hz" if hz is not None else "—"
        if br is not None:
            disp_txt += f" / {br}%"
        self.metric_labels["display_hz"].config(
            text=disp_txt,
            fg=pal.accent if hz == 60 else pal.ink_primary,
        )

        self.metric_labels["power_plan"].config(text=str(t.get("power_plan_name") or "—"))

        bat_pct = t.get("battery_pct")
        bat_full = t.get("battery_full_mwh")
        if bat_pct is not None:
            b_txt = f"{bat_pct}%"
            if bat_full:
                b_txt += f" ({bat_full / 1000:.0f} Wh)"
            self.metric_labels["battery"].config(text=b_txt, fg=pal.sage)
        else:
            self.metric_labels["battery"].config(text="—", fg=pal.ink_muted)

    def _on_close(self) -> None:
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
        self.stop_event.set()
        self.animator.cancel_all()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    AFKOptimizerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

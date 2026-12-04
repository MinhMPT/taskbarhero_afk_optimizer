"""
Taskbar Hero AFK Optimizer — Main Desktop Interface.

Asymmetric two-pane WinUI 3 neutral-gray layout grounded in quiet hardware
protection: a flush pewter navigation & telemetry rail on the left paired with
a spacious anodized-gray control stage on the right.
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
from .widgets import (
    ACCENT_AMBER,
    ACCENT_AMBER_HOVER,
    ACCENT_BLUE,
    ACCENT_BLUE_HOVER,
    ACCENT_CORAL,
    ACCENT_CORAL_HOVER,
    ACCENT_SAGE,
    CONTROL_BG,
    CONTROL_HOVER,
    HAIRLINE,
    INK_MUTED,
    INK_ON_ACCENT,
    INK_PRIMARY,
    INK_SECONDARY,
    INPUT_BG,
    RAIL_BG,
    STAGE_BG,
    RoundedButton,
    ThermalHorizonBar,
    ToggleSwitch,
)


# Enable crisp HiDPI rendering on Windows 10/11
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _apply_win11_titlebar(root: tk.Tk) -> None:
    """Blend native Windows 11 titlebar cleanly into the neutral-gray backdrop."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        dwmapi = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        # DWMWA_CAPTION_COLOR = 35 (COLORREF 0x00BBGGRR for #232528)
        caption = ctypes.c_int(0x00282523)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        text = ctypes.c_int(0x00F5F2F0)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
    except Exception:
        pass


class AFKOptimizerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Taskbar Hero AFK Optimizer")
        self.root.geometry("980x765")
        self.root.minsize(880, 710)
        self.root.configure(bg=STAGE_BG)
        _apply_win11_titlebar(self.root)

        self.config = OptimizerConfig.load()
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

        self._setting_switches: list[ToggleSwitch] = []
        self._setting_tk_widgets: list[tk.Widget] = []
        self._timer_switches: list[ToggleSwitch] = []
        self._timer_buttons: list[RoundedButton] = []
        self._timer_tk_widgets: list[tk.Widget] = []
        self._log_file_sig: tuple[int, int] = (-1, -1)

        self._build_layout()
        self._switch_page("control")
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
        elif not self.lbl_last_event.cget("text"):
            self._set_last_event(
                f"Sẵn sàng với {len(self.topo['p_cores'])} luồng hiệu năng và {len(self.topo['e_cores'])} nhân tiết kiệm."
            )

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.report_callback_exception = self._handle_tk_exception

        self.telemetry_thread = threading.Thread(target=self._telemetry_loop, daemon=True)
        self.telemetry_thread.start()
        self.root.after(1000, self._timer_tick)

    # ------------------------------------------------------------------
    # Asymmetric Two-Pane Layout
    # ------------------------------------------------------------------

    def _divider(self, parent: tk.Widget, bg: str = HAIRLINE, pady: tuple[int, int] = (14, 14)) -> tk.Frame:
        line = tk.Frame(parent, bg=bg, height=1)
        line.pack(fill=tk.X, pady=pady)
        return line

    def _build_layout(self) -> None:
        # Left WinUI Navigation & Telemetry Rail
        rail = tk.Frame(self.root, bg=RAIL_BG, width=264)
        rail.pack(side=tk.LEFT, fill=tk.Y)
        rail.pack_propagate(False)

        # Vertical structural hairline between rail and stage
        tk.Frame(self.root, bg=HAIRLINE, width=1).pack(side=tk.LEFT, fill=tk.Y)

        # Right Main Stage
        self.stage = tk.Frame(self.root, bg=STAGE_BG, padx=28, pady=24)
        self.stage.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self._build_rail(rail)

        self.pages: dict[str, tk.Frame] = {
            "control": tk.Frame(self.stage, bg=STAGE_BG),
            "settings": tk.Frame(self.stage, bg=STAGE_BG),
            "log": tk.Frame(self.stage, bg=STAGE_BG),
        }
        self._build_control_page(self.pages["control"])
        self._build_settings_page(self.pages["settings"])
        self._build_log_page(self.pages["log"])

    def _build_rail(self, rail: tk.Frame) -> None:
        inner = tk.Frame(rail, bg=RAIL_BG, padx=18, pady=22)
        inner.pack(fill=tk.BOTH, expand=True)

        # Brand / Subject Title
        tk.Label(
            inner,
            text="Taskbar Hero",
            font=("Segoe UI", 16, "bold"),
            fg=INK_PRIMARY,
            bg=RAIL_BG,
            anchor="w",
        ).pack(fill=tk.X)
        self.lbl_rail_status = tk.Label(
            inner,
            text="Đang hoạt động bình thường",
            font=("Segoe UI", 9),
            fg=INK_MUTED,
            bg=RAIL_BG,
            anchor="w",
        )
        self.lbl_rail_status.pack(fill=tk.X, pady=(2, 18))

        # Navigation buttons (WinUI NavigationView style with left indicator bar)
        self.nav_buttons: dict[str, RoundedButton] = {}
        for key, label in [
            ("control", "Điều khiển chính"),
            ("settings", "Cài đặt phần cứng"),
            ("log", "Nhật ký"),
        ]:
            btn = RoundedButton(
                inner,
                text=label,
                command=lambda k=key: self._switch_page(k),
                bg_color=RAIL_BG,
                hover_color="#2D3036",
                fg_color=INK_SECONDARY,
                height=42,
                radius=8,
                font=("Segoe UI", 10, "bold"),
                parent_bg=RAIL_BG,
                align="left",
            )
            btn.pack(fill=tk.X, pady=(0, 6))
            self.nav_buttons[key] = btn

        self._divider(inner, bg="#32353B", pady=(14, 14))

        # Live Hardware Readout (flush tabular rows — clean, quiet, scannable)
        tk.Label(
            inner,
            text="Thông số trực tiếp",
            font=("Segoe UI", 10, "bold"),
            fg=INK_PRIMARY,
            bg=RAIL_BG,
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 10))

        self.metric_labels: dict[str, tk.Label] = {}
        rows = [
            ("gpu_temp", "Nhiệt độ GPU"),
            ("gpu_power", "Công suất GPU"),
            ("gpu_clock", "Xung nhịp GPU"),
            ("gpu_vram", "Bộ nhớ VRAM"),
            ("cpu_perf", "Xung nhịp CPU"),
            ("game_state", "TaskBarHero"),
            ("display_out", "Ngõ ra hình"),
            ("display_hz", "Màn hình"),
            ("power_plan", "Chế độ nguồn"),
            ("battery", "Pin"),
        ]
        for key, caption in rows:
            r = tk.Frame(inner, bg=RAIL_BG)
            r.pack(fill=tk.X, pady=3)
            tk.Label(r, text=caption, font=("Segoe UI", 9), fg=INK_MUTED, bg=RAIL_BG).pack(side=tk.LEFT)
            val = tk.Label(r, text="—", font=("Segoe UI", 9, "bold"), fg=INK_PRIMARY, bg=RAIL_BG)
            val.pack(side=tk.RIGHT)
            self.metric_labels[key] = val

        # Bottom Admin Action / Status
        bottom = tk.Frame(inner, bg=RAIL_BG)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)
        if self.admin_mode:
            tk.Label(
                bottom,
                text="Đang chạy với quyền quản trị",
                font=("Segoe UI", 9),
                fg=ACCENT_SAGE,
                bg=RAIL_BG,
                anchor="w",
            ).pack(fill=tk.X)
        else:
            RoundedButton(
                bottom,
                text="Mở lại bằng quyền quản trị",
                command=self._elevate_now,
                bg_color=ACCENT_AMBER,
                hover_color=ACCENT_AMBER_HOVER,
                fg_color=INK_ON_ACCENT,
                height=42,
                radius=8,
                font=("Segoe UI", 9, "bold"),
                parent_bg=RAIL_BG,
            ).pack(fill=tk.X)

    # ------------------------------------------------------------------
    # Page 1: Primary Control, Thermal Gauge, Timer & Macro
    # ------------------------------------------------------------------

    def _build_control_page(self, page: tk.Frame) -> None:
        # Centerpiece: State Headline + Precision Thermal Horizon + Big Toggle
        self.lbl_hero_title = tk.Label(
            page,
            text="Chế độ bình thường",
            font=("Segoe UI", 20, "bold"),
            fg=INK_PRIMARY,
            bg=STAGE_BG,
            anchor="w",
        )
        self.lbl_hero_title.pack(fill=tk.X)

        self.lbl_hero_desc = tk.Label(
            page,
            text="Giảm xung CPU, khóa xung GPU, hạ màn hình về 60 Hz và giữ nguyên thời gian chờ màn hình khi sạc.",
            font=("Segoe UI", 10),
            fg=INK_SECONDARY,
            bg=STAGE_BG,
            anchor="w",
            wraplength=620,
            justify=tk.LEFT,
        )
        self.lbl_hero_desc.pack(fill=tk.X, pady=(4, 14))

        self.thermal_bar = ThermalHorizonBar(page, parent_bg=STAGE_BG)
        self.thermal_bar.pack(fill=tk.X, pady=(0, 16))

        self.btn_master = RoundedButton(
            page,
            text="Bật chế độ treo máy",
            command=self._on_master_toggle,
            bg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            fg_color=INK_ON_ACCENT,
            height=62,
            radius=10,
            font=("Segoe UI", 13, "bold"),
            parent_bg=STAGE_BG,
        )
        self.btn_master.pack(fill=tk.X)

        self._divider(page, pady=(20, 16))

        # Section: Safe Scheduled Shutdown
        t_hdr = tk.Frame(page, bg=STAGE_BG)
        t_hdr.pack(fill=tk.X, pady=(0, 10))
        tk.Label(
            t_hdr,
            text="Hẹn giờ tắt máy an toàn",
            font=("Segoe UI", 12, "bold"),
            fg=INK_PRIMARY,
            bg=STAGE_BG,
        ).pack(side=tk.LEFT)
        self.lbl_timer_status = tk.Label(
            t_hdr,
            text="Chưa đặt lịch",
            font=("Segoe UI", 10, "bold"),
            fg=INK_MUTED,
            bg=STAGE_BG,
        )
        self.lbl_timer_status.pack(side=tk.RIGHT)

        # Quick duration buttons (big, easy to tap)
        preset_row = tk.Frame(page, bg=STAGE_BG)
        preset_row.pack(fill=tk.X, pady=(0, 12))
        for hrs in (2, 4, 6, 8, 12):
            b = RoundedButton(
                preset_row,
                text=f"{hrs} giờ",
                command=lambda h=hrs: self._apply_preset_hours(h),
                bg_color=CONTROL_BG,
                hover_color=CONTROL_HOVER,
                fg_color=INK_PRIMARY,
                border_color=HAIRLINE,
                height=40,
                width=92,
                radius=8,
                font=("Segoe UI", 9, "bold"),
                parent_bg=STAGE_BG,
            )
            b.pack(side=tk.LEFT, padx=(0, 8))
            self._timer_buttons.append(b)

        # Countdown vs Clock Time selector
        mode_row = tk.Frame(page, bg=STAGE_BG)
        mode_row.pack(fill=tk.X, pady=(0, 12))

        rb_cd = tk.Radiobutton(
            mode_row, text="Đếm ngược", variable=self.var_timer_mode, value="countdown",
            font=("Segoe UI", 10), fg=INK_PRIMARY, bg=STAGE_BG,
            activebackground=STAGE_BG, activeforeground=INK_PRIMARY, selectcolor=INPUT_BG,
            command=self._save_config,
        )
        rb_cd.pack(side=tk.LEFT)
        self._timer_tk_widgets.append(rb_cd)

        sp_h = tk.Spinbox(
            mode_row, from_=0, to=24, textvariable=self.var_timer_hours, width=4,
            font=("Segoe UI", 11, "bold"), bg=INPUT_BG, fg=INK_PRIMARY,
            buttonbackground=CONTROL_BG, insertbackground=INK_PRIMARY, relief=tk.FLAT,
            command=self._save_config,
        )
        sp_h.pack(side=tk.LEFT, padx=(8, 4), ipady=4)
        self._timer_tk_widgets.append(sp_h)
        tk.Label(mode_row, text="giờ", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.LEFT, padx=(0, 8))

        sp_m = tk.Spinbox(
            mode_row, from_=0, to=59, textvariable=self.var_timer_minutes, width=4,
            font=("Segoe UI", 11, "bold"), bg=INPUT_BG, fg=INK_PRIMARY,
            buttonbackground=CONTROL_BG, insertbackground=INK_PRIMARY, relief=tk.FLAT,
            command=self._save_config,
        )
        sp_m.pack(side=tk.LEFT, padx=(0, 4), ipady=4)
        self._timer_tk_widgets.append(sp_m)
        tk.Label(mode_row, text="phút", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.LEFT, padx=(0, 20))

        rb_clk = tk.Radiobutton(
            mode_row, text="Đúng giờ", variable=self.var_timer_mode, value="clock",
            font=("Segoe UI", 10), fg=INK_PRIMARY, bg=STAGE_BG,
            activebackground=STAGE_BG, activeforeground=INK_PRIMARY, selectcolor=INPUT_BG,
            command=self._save_config,
        )
        rb_clk.pack(side=tk.LEFT)
        self._timer_tk_widgets.append(rb_clk)

        sp_ch = tk.Spinbox(
            mode_row, from_=0, to=23, format="%02.0f", textvariable=self.var_clock_hour, width=4,
            font=("Segoe UI", 11, "bold"), bg=INPUT_BG, fg=INK_PRIMARY,
            buttonbackground=CONTROL_BG, insertbackground=INK_PRIMARY, relief=tk.FLAT,
            command=self._save_config,
        )
        sp_ch.pack(side=tk.LEFT, padx=(8, 3), ipady=4)
        self._timer_tk_widgets.append(sp_ch)
        tk.Label(mode_row, text=":", font=("Segoe UI", 11, "bold"), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.LEFT)

        sp_cm = tk.Spinbox(
            mode_row, from_=0, to=59, format="%02.0f", textvariable=self.var_clock_minute, width=4,
            font=("Segoe UI", 11, "bold"), bg=INPUT_BG, fg=INK_PRIMARY,
            buttonbackground=CONTROL_BG, insertbackground=INK_PRIMARY, relief=tk.FLAT,
            command=self._save_config,
        )
        sp_cm.pack(side=tk.LEFT, padx=(3, 0), ipady=4)
        self._timer_tk_widgets.append(sp_cm)

        # Timer switches
        sw_row = tk.Frame(page, bg=STAGE_BG)
        sw_row.pack(fill=tk.X, pady=(0, 14))

        sw_sd = ToggleSwitch(sw_row, self.var_timer_shutdown, command=self._save_config, parent_bg=STAGE_BG)
        sw_sd.pack(side=tk.LEFT)
        self._timer_switches.append(sw_sd)
        tk.Label(sw_row, text="Tắt máy sau khi khôi phục (chờ 30 giây)", font=("Segoe UI", 9), fg=INK_PRIMARY, bg=STAGE_BG).pack(side=tk.LEFT, padx=(8, 22))

        sw_cg = ToggleSwitch(sw_row, self.var_timer_close_game, command=self._save_config, parent_bg=STAGE_BG)
        sw_cg.pack(side=tk.LEFT)
        self._timer_switches.append(sw_cg)
        tk.Label(sw_row, text="Đóng nhẹ TaskBarHero để lưu tiến độ", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.LEFT, padx=(8, 0))

        # Big Timer Action Buttons
        t_btns = tk.Frame(page, bg=STAGE_BG)
        t_btns.pack(fill=tk.X)

        self.btn_timer_toggle = RoundedButton(
            t_btns,
            text="Bật hẹn giờ",
            command=self._on_timer_toggle,
            bg_color=CONTROL_BG,
            hover_color=CONTROL_HOVER,
            fg_color=INK_PRIMARY,
            border_color=ACCENT_BLUE,
            height=48,
            width=220,
            radius=9,
            font=("Segoe UI", 10, "bold"),
            parent_bg=STAGE_BG,
        )
        self.btn_timer_toggle.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.btn_abort_shutdown = RoundedButton(
            t_btns,
            text="Hủy tắt máy",
            command=self._on_abort_shutdown,
            bg_color=ACCENT_CORAL,
            hover_color=ACCENT_CORAL_HOVER,
            fg_color="#FFFFFF",
            height=48,
            width=190,
            radius=9,
            font=("Segoe UI", 10, "bold"),
            parent_bg=STAGE_BG,
        )

        self._divider(page, pady=(20, 16))

        # Section: Macro Auto-Stop
        m_hdr = tk.Frame(page, bg=STAGE_BG)
        m_hdr.pack(fill=tk.X, pady=(0, 10))
        tk.Label(
            m_hdr,
            text="Ứng dụng Macro",
            font=("Segoe UI", 12, "bold"),
            fg=INK_PRIMARY,
            bg=STAGE_BG,
        ).pack(side=tk.LEFT)

        m_sw_box = tk.Frame(m_hdr, bg=STAGE_BG)
        m_sw_box.pack(side=tk.RIGHT)
        tk.Label(m_sw_box, text="Tự dừng khi kết thúc", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.LEFT, padx=(0, 8))
        ToggleSwitch(m_sw_box, self.var_stop_macro, command=self._save_config, parent_bg=STAGE_BG).pack(side=tk.RIGHT)

        m_row = tk.Frame(page, bg=STAGE_BG)
        m_row.pack(fill=tk.X)

        ent_mc = tk.Entry(
            m_row,
            textvariable=self.var_macro_path,
            font=("Segoe UI", 10),
            bg=INPUT_BG,
            fg=INK_PRIMARY,
            insertbackground=INK_PRIMARY,
            relief=tk.FLAT,
            highlightbackground=HAIRLINE,
            highlightthickness=1,
        )
        ent_mc.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=9, padx=(0, 10))
        ent_mc.bind("<FocusOut>", lambda _e: self._save_config())

        RoundedButton(
            m_row,
            text="Chọn tệp",
            command=self._browse_macro_exe,
            bg_color=CONTROL_BG,
            hover_color=CONTROL_HOVER,
            fg_color=INK_PRIMARY,
            border_color=HAIRLINE,
            height=42,
            width=106,
            radius=8,
            font=("Segoe UI", 9, "bold"),
            parent_bg=STAGE_BG,
        ).pack(side=tk.LEFT, padx=(0, 8))

        RoundedButton(
            m_row,
            text="Dừng ngay",
            command=self._on_stop_macro_now,
            bg_color="#473A2B",
            hover_color="#594835",
            fg_color=ACCENT_AMBER,
            border_color="#63503A",
            height=42,
            width=114,
            radius=8,
            font=("Segoe UI", 9, "bold"),
            parent_bg=STAGE_BG,
        ).pack(side=tk.RIGHT)

        # Single quiet last-event line at bottom
        self.lbl_last_event = tk.Label(
            page,
            text="",
            font=("Segoe UI", 9),
            fg=INK_MUTED,
            bg=STAGE_BG,
            anchor="w",
        )
        self.lbl_last_event.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))

    # ------------------------------------------------------------------
    # Page 2: Clean Flat WinUI Settings Rows (No Boxed Card Clutter)
    # ------------------------------------------------------------------

    def _build_settings_page(self, page: tk.Frame) -> None:
        tk.Label(
            page,
            text="Cài đặt phần cứng",
            font=("Segoe UI", 18, "bold"),
            fg=INK_PRIMARY,
            bg=STAGE_BG,
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            page,
            text="Mọi thay đổi tự động lưu. Cài đặt tạm khóa khi chế độ treo máy đang bật để bảo toàn dữ liệu khôi phục.",
            font=("Segoe UI", 9),
            fg=INK_MUTED,
            bg=STAGE_BG,
            anchor="w",
        ).pack(fill=tk.X, pady=(3, 14))

        # Setting 1: CPU Power Plan
        r1 = self._make_flat_setting(
            page,
            "Giới hạn hiệu năng CPU",
            "Tắt Turbo Boost bằng Power Plan riêng, giữ nguyên thời gian chờ màn hình khi sạc và đóng nắp.",
            self.var_cpu_plan,
        )
        self.lbl_cpu_max_val = tk.Label(r1, text=f"{self.var_cpu_max.get()}%", font=("Segoe UI", 9, "bold"), fg=ACCENT_BLUE, bg=STAGE_BG, width=5)
        self.lbl_cpu_max_val.pack(side=tk.RIGHT)
        sc_cpu = tk.Scale(
            r1, from_=35, to=75, orient=tk.HORIZONTAL, variable=self.var_cpu_max,
            showvalue=False, bg=STAGE_BG, fg=INK_PRIMARY, troughcolor=INPUT_BG,
            highlightthickness=0, bd=0, length=130, sliderlength=15,
            command=lambda v: (self.lbl_cpu_max_val.config(text=f"{int(float(v))}%"), self._save_config()),
        )
        sc_cpu.pack(side=tk.RIGHT, padx=(4, 4))
        self._setting_tk_widgets.append(sc_cpu)

        # Setting 2: Process E-Core
        r2 = self._make_flat_setting(
            page,
            "Chạy TaskBarHero trên nhân tiết kiệm",
            "Ghim game sang E-Core và giảm ưu tiên, không tác động tới ứng dụng Macro.",
            self.var_proc_opt,
        )
        sw_eco = ToggleSwitch(r2, self.var_ecoqos, command=self._save_config, parent_bg=STAGE_BG)
        sw_eco.pack(side=tk.RIGHT)
        self._setting_switches.append(sw_eco)
        tk.Label(r2, text="EcoQoS", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.RIGHT, padx=(10, 6))
        sp_ec = tk.Spinbox(
            r2, from_=2, to=self.max_ecores, textvariable=self.var_ecore_count, width=3,
            font=("Segoe UI", 10, "bold"), bg=INPUT_BG, fg=INK_PRIMARY,
            buttonbackground=CONTROL_BG, insertbackground=INK_PRIMARY, relief=tk.FLAT,
            command=self._save_config,
        )
        sp_ec.pack(side=tk.RIGHT, ipady=2)
        tk.Label(r2, text="Số nhân", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.RIGHT, padx=(0, 6))
        self._setting_tk_widgets.append(sp_ec)

        # Setting 3: GPU Clock Lock
        r3 = self._make_flat_setting(
            page,
            "Giới hạn xung nhịp GPU",
            "Khóa trần xung GPU NVIDIA để giảm nhiệt và công suất, tự mở khóa khi khôi phục.",
            self.var_gpu_lock,
        )
        self.lbl_gpu_mhz_val = tk.Label(r3, text=f"{self.var_gpu_max_mhz.get()} MHz", font=("Segoe UI", 9, "bold"), fg=ACCENT_BLUE, bg=STAGE_BG, width=8)
        self.lbl_gpu_mhz_val.pack(side=tk.RIGHT)
        sc_gpu = tk.Scale(
            r3, from_=300, to=900, resolution=30, orient=tk.HORIZONTAL, variable=self.var_gpu_max_mhz,
            showvalue=False, bg=STAGE_BG, fg=INK_PRIMARY, troughcolor=INPUT_BG,
            highlightthickness=0, bd=0, length=120, sliderlength=15,
            command=lambda v: (self.lbl_gpu_mhz_val.config(text=f"{int(float(v))} MHz"), self._save_config()),
        )
        sc_gpu.pack(side=tk.RIGHT, padx=(4, 4))
        self._setting_tk_widgets.append(sc_gpu)

        # Setting 4a: Display Profile (Auto / Laptop / External) + Soft Standby
        dm_row = tk.Frame(page, bg=STAGE_BG, pady=7)
        dm_row.pack(fill=tk.X)
        dm_left = tk.Frame(dm_row, bg=STAGE_BG)
        dm_left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))
        tk.Label(dm_left, text="Chế độ màn hình", font=("Segoe UI", 10, "bold"), fg=INK_PRIMARY, bg=STAGE_BG, anchor="w").pack(anchor="w")
        tk.Label(
            dm_left,
            text="Tự nhận diện màn laptop hay màn rời HDMI/DisplayPort; tùy chọn đưa màn rời vào Standby mềm.",
            font=("Segoe UI", 9),
            fg=INK_MUTED,
            bg=STAGE_BG,
            anchor="w",
            wraplength=340,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(1, 0))

        dm_right = tk.Frame(dm_row, bg=STAGE_BG)
        dm_right.pack(side=tk.RIGHT)
        sw_sb = ToggleSwitch(dm_right, self.var_ext_standby, command=self._save_config, parent_bg=STAGE_BG)
        sw_sb.pack(side=tk.RIGHT, padx=(6, 0))
        self._setting_switches.append(sw_sb)
        tk.Label(dm_right, text="Standby màn rời", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.RIGHT, padx=(10, 4))
        for val, lbl in [("external", "Màn rời"), ("laptop", "Laptop"), ("auto", "Tự động")]:
            rb = tk.Radiobutton(
                dm_right,
                text=lbl,
                variable=self.var_display_mode,
                value=val,
                font=("Segoe UI", 9),
                fg=INK_PRIMARY,
                bg=STAGE_BG,
                activebackground=STAGE_BG,
                activeforeground=INK_PRIMARY,
                selectcolor=INPUT_BG,
                command=self._save_config,
            )
            rb.pack(side=tk.RIGHT, padx=(4, 0))
            self._setting_tk_widgets.append(rb)
        self._divider(page, pady=(2, 2))

        # Setting 4b: Display Refresh Rate & Brightness
        r4 = self._make_flat_setting(
            page,
            "Hạ tần số quét và độ sáng màn hình",
            "Chuyển về 60 Hz không đổi độ phân giải hay tọa độ chuột, không sửa timeout màn hình AC.",
            self.var_refresh_drop,
        )
        self.lbl_br_val = tk.Label(r4, text=f"{self.var_brightness_val.get()}%", font=("Segoe UI", 9, "bold"), fg=ACCENT_BLUE, bg=STAGE_BG, width=4)
        self.lbl_br_val.pack(side=tk.RIGHT)
        sc_br = tk.Scale(
            r4, from_=0, to=30, orient=tk.HORIZONTAL, variable=self.var_brightness_val,
            showvalue=False, bg=STAGE_BG, fg=INK_PRIMARY, troughcolor=INPUT_BG,
            highlightthickness=0, bd=0, length=75, sliderlength=14,
            command=lambda v: (self.lbl_br_val.config(text=f"{int(float(v))}%"), self._save_config()),
        )
        sc_br.pack(side=tk.RIGHT, padx=(4, 4))
        sw_br = ToggleSwitch(r4, self.var_brightness_drop, command=self._save_config, parent_bg=STAGE_BG)
        sw_br.pack(side=tk.RIGHT, padx=(4, 4))
        self._setting_switches.append(sw_br)
        tk.Label(r4, text="Độ sáng", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.RIGHT)
        self._setting_tk_widgets.append(sc_br)

        # Setting 5: Background Apps
        r5 = self._make_flat_setting(
            page,
            "Tạm đóng ứng dụng chạy nền",
            "Tắt Lively Wallpaper và mở lại khi khôi phục. Không đóng phần mềm điều khiển từ xa.",
            self.var_stop_lively,
        )
        for var, txt in [(self.var_stop_edge, "Edge"), (self.var_stop_discord, "Discord")]:
            sw_a = ToggleSwitch(r5, var, command=self._save_config, parent_bg=STAGE_BG)
            sw_a.pack(side=tk.RIGHT)
            self._setting_switches.append(sw_a)
            tk.Label(r5, text=txt, font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.RIGHT, padx=(10, 6))

        # Setting 6: Keep-Awake & Thermal Alert
        r6 = self._make_flat_setting(
            page,
            "Giữ máy tỉnh khi gập nắp",
            "Chặn Windows Modern Standby tự ngủ và cảnh báo nếu nhiệt độ GPU vượt ngưỡng.",
            self.var_keep_awake,
            show_divider=False,
        )
        sp_th = tk.Spinbox(
            r6, from_=60, to=88, textvariable=self.var_thermal_limit, width=4,
            font=("Segoe UI", 10, "bold"), bg=INPUT_BG, fg=INK_PRIMARY,
            buttonbackground=CONTROL_BG, insertbackground=INK_PRIMARY, relief=tk.FLAT,
            command=self._save_config,
        )
        sp_th.pack(side=tk.RIGHT, ipady=2)
        tk.Label(r6, text="Cảnh báo (°C)", font=("Segoe UI", 9), fg=INK_SECONDARY, bg=STAGE_BG).pack(side=tk.RIGHT, padx=(0, 6))
        self._setting_tk_widgets.append(sp_th)

    def _make_flat_setting(
        self,
        parent: tk.Frame,
        title: str,
        subtitle: str,
        var: tk.BooleanVar,
        show_divider: bool = True,
    ) -> tk.Frame:
        row = tk.Frame(parent, bg=STAGE_BG, pady=8)
        row.pack(fill=tk.X)

        left = tk.Frame(row, bg=STAGE_BG)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 12))
        tk.Label(left, text=title, font=("Segoe UI", 10, "bold"), fg=INK_PRIMARY, bg=STAGE_BG, anchor="w").pack(anchor="w")
        tk.Label(left, text=subtitle, font=("Segoe UI", 9), fg=INK_MUTED, bg=STAGE_BG, anchor="w", wraplength=355, justify=tk.LEFT).pack(anchor="w", pady=(1, 0))

        right = tk.Frame(row, bg=STAGE_BG)
        right.pack(side=tk.RIGHT)
        sw = ToggleSwitch(right, var, command=self._save_config, parent_bg=STAGE_BG)
        sw.pack(side=tk.RIGHT, padx=(14, 0))
        self._setting_switches.append(sw)

        if show_divider:
            self._divider(parent, pady=(2, 2))
        return right

    # ------------------------------------------------------------------
    # Page 3: Activity Log
    # ------------------------------------------------------------------

    def _build_log_page(self, page: tk.Frame) -> None:
        hdr = tk.Frame(page, bg=STAGE_BG)
        hdr.pack(fill=tk.X, pady=(0, 12))

        tk.Label(
            hdr,
            text="Nhật ký hoạt động",
            font=("Segoe UI", 18, "bold"),
            fg=INK_PRIMARY,
            bg=STAGE_BG,
        ).pack(side=tk.LEFT)

        RoundedButton(
            hdr,
            text="Xóa nhật ký",
            command=self._clear_log,
            bg_color=CONTROL_BG,
            hover_color=CONTROL_HOVER,
            fg_color=INK_PRIMARY,
            border_color=HAIRLINE,
            height=40,
            width=124,
            radius=8,
            font=("Segoe UI", 9, "bold"),
            parent_bg=STAGE_BG,
        ).pack(side=tk.RIGHT)

        log_wrap = tk.Frame(page, bg=INPUT_BG, highlightbackground=HAIRLINE, highlightthickness=1)
        log_wrap.pack(fill=tk.BOTH, expand=True)

        self.txt_log = tk.Text(
            log_wrap,
            font=("Consolas", 9),
            bg=INPUT_BG,
            fg="#D6D9DE",
            insertbackground=INK_PRIMARY,
            relief=tk.FLAT,
            padx=14,
            pady=12,
            state=tk.DISABLED,
            wrap=tk.WORD,
        )
        sb = tk.Scrollbar(log_wrap, command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.txt_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    # ------------------------------------------------------------------
    # Navigation & State Sync
    # ------------------------------------------------------------------

    def _switch_page(self, key: str) -> None:
        self.current_page = key
        if key == "log":
            self._reload_log_from_file()
        for k, frame in self.pages.items():
            if k == key:
                frame.pack(fill=tk.BOTH, expand=True)
            else:
                frame.pack_forget()
        for k, btn in self.nav_buttons.items():
            if k == key:
                btn.set_style(
                    bg_color="#30333A",
                    hover_color="#30333A",
                    fg_color=INK_PRIMARY,
                    left_indicator=ACCENT_BLUE,
                )
            else:
                btn.set_style(
                    bg_color=RAIL_BG,
                    hover_color="#2B2E34",
                    fg_color=INK_SECONDARY,
                    left_indicator=None,
                )

    @staticmethod
    def _safe_int(var: tk.Variable, default: int, lo: int, hi: int) -> int:
        """Safely parse base-10 integer from Tk variables (avoids Tcl '08'/'09' octal error and empty-field crash)."""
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
        self.config.save()

    def _sync_mode_ui(self) -> None:
        active = self.engine.is_afk_active()
        if active:
            backup = self.engine.load_backup() or {}
            since = backup.get("activated_at", "")
            orig_plan = backup.get("original_power_scheme_name", "Balanced")
            orig_hz = (backup.get("original_display") or {}).get("refresh_rate", 180)
            orig_br = backup.get("original_brightness")
            prof_lbl = (backup.get("original_display_profile") or {}).get("label", "Màn hình")
            br_part = f", độ sáng {orig_br}%" if orig_br is not None else ""
            self.lbl_rail_status.config(text="Đang bật chế độ treo máy", fg=ACCENT_AMBER)
            self.lbl_hero_title.config(text="Chế độ treo máy đang bật", fg=INK_PRIMARY)
            self.lbl_hero_desc.config(
                text=f"Kích hoạt lúc {since} ({prof_lbl}). Khi tắt sẽ khôi phục {orig_plan}, {orig_hz} Hz{br_part} và mở khóa GPU.",
                fg=ACCENT_AMBER,
            )
            self.btn_master.set_style(
                text="Quay về trạng thái ban đầu",
                bg_color=ACCENT_CORAL,
                hover_color=ACCENT_CORAL_HOVER,
                fg_color="#FFFFFF",
                border_color=ACCENT_CORAL,
            )
        else:
            self.lbl_rail_status.config(text="Đang hoạt động bình thường", fg=INK_MUTED)
            self.lbl_hero_title.config(text="Chế độ bình thường", fg=INK_PRIMARY)
            self.lbl_hero_desc.config(
                text="Giảm xung CPU, khóa xung GPU, hạ màn hình về 60 Hz và giữ nguyên thời gian chờ màn hình khi sạc.",
                fg=INK_SECONDARY,
            )
            self.btn_master.set_style(
                text="Bật chế độ treo máy",
                bg_color=ACCENT_BLUE,
                hover_color=ACCENT_BLUE_HOVER,
                fg_color=INK_ON_ACCENT,
                border_color=ACCENT_BLUE,
            )
            self.thermal_warned = False

        for sw in self._setting_switches:
            sw.set_enabled(not active)
        wstate = tk.DISABLED if active else tk.NORMAL
        for w in self._setting_tk_widgets:
            try:
                w.configure(state=wstate)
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
        self.btn_master.set_style(
            text="Đang khôi phục trạng thái ban đầu..." if currently_active else "Đang bật chế độ treo máy..."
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
        self.btn_master.set_enabled(True)
        self._sync_mode_ui()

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

    def _on_stop_macro_now(self) -> None:
        self._save_config()
        _, msg = stop_macro_process(self.config.macro_exe_path)
        self._append_log(msg)

    def _apply_preset_hours(self, hours: int) -> None:
        self.var_timer_mode.set("countdown")
        self.var_timer_hours.set(str(hours))
        self.var_timer_minutes.set("0")
        self._save_config()

    def _sync_timer_ui(self) -> None:
        running = self.timer_target_dt is not None
        if running:
            self.btn_timer_toggle.set_style(
                text="Hủy hẹn giờ",
                bg_color=ACCENT_AMBER,
                hover_color=ACCENT_AMBER_HOVER,
                fg_color=INK_ON_ACCENT,
                border_color=ACCENT_AMBER,
            )
        else:
            self.btn_timer_toggle.set_style(
                text="Bật hẹn giờ",
                bg_color=CONTROL_BG,
                hover_color=CONTROL_HOVER,
                fg_color=INK_PRIMARY,
                border_color=ACCENT_BLUE,
            )
            if not self.shutdown_pending:
                self.lbl_timer_status.config(text="Chưa đặt lịch", fg=INK_MUTED)

        for sw in self._timer_switches:
            sw.set_enabled(not running)
        for b in self._timer_buttons:
            b.set_enabled(not running)
        wstate = tk.DISABLED if running else tk.NORMAL
        for w in self._timer_tk_widgets:
            try:
                w.configure(state=wstate)
            except Exception:
                pass

        if self.shutdown_pending:
            self.btn_abort_shutdown.pack(side=tk.RIGHT, padx=(10, 0))
        else:
            self.btn_abort_shutdown.pack_forget()

    def _on_timer_toggle(self) -> None:
        if self.timer_target_dt is not None:
            self.timer_target_dt = None
            self.timer_triggered = False
            self._append_log("Đã hủy hẹn giờ tự động.")
            self._sync_timer_ui()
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

    def _update_timer_label(self) -> None:
        if self.timer_target_dt is None:
            return
        remaining = max(0, int((self.timer_target_dt - datetime.now()).total_seconds()))
        hrs, rem = divmod(remaining, 3600)
        mins, secs = divmod(rem, 60)
        act = "tắt máy" if self.config.timer_shutdown_after_restore else "khôi phục"
        self.lbl_timer_status.config(
            text=f"Còn {hrs:02d}:{mins:02d}:{secs:02d} sẽ {act} ({self.timer_target_dt.strftime('%H:%M')})",
            fg=ACCENT_AMBER,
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
        self.btn_master.set_style(text="Đang thực thi lịch hẹn...")
        self.lbl_timer_status.config(
            text="Đang khôi phục và chuẩn bị tắt máy..." if do_shutdown else "Đang khôi phục trạng thái ban đầu...",
            fg=ACCENT_CORAL if do_shutdown else ACCENT_SAGE,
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
                    self.btn_master.set_enabled(True)
                    self.shutdown_pending = bool(do_shutdown and shutdown_ok)
                    self._sync_mode_ui()
                    self._sync_timer_ui()
                    if self.shutdown_pending:
                        self.lbl_timer_status.config(
                            text=f"Máy sẽ tắt sau {self.config.timer_shutdown_delay_sec} giây, bấm Hủy tắt máy để dừng",
                            fg=ACCENT_CORAL,
                        )
                self.root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_abort_shutdown(self) -> None:
        ok, msg = abort_shutdown()
        self._append_log(msg)
        if ok:
            self.shutdown_pending = False
            self._sync_timer_ui()
            self.lbl_timer_status.config(text="Đã hủy lệnh tắt máy", fg=ACCENT_SAGE)

    def _elevate_now(self) -> None:
        if relaunch_as_admin(module_args=["-m", "afk_optimizer"]):
            self.stop_event.set()
            self.root.destroy()
        else:
            messagebox.showwarning("Quyền quản trị", "Không thể mở lại bằng quyền quản trị vì hộp thoại UAC đã bị hủy.")

    def _set_last_event(self, text: str) -> None:
        clean = text.strip()
        short = clean if len(clean) <= 84 else clean[:81] + "..."
        self.lbl_last_event.config(text=short)

    def _reload_log_from_file(self, force: bool = False) -> None:
        sig = get_log_file_signature()
        if not force and sig == self._log_file_sig:
            return
        self._log_file_sig = sig
        content = read_log_file()
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        if content:
            self.txt_log.insert(tk.END, content)
            self.txt_log.see(tk.END)
            last_lines = [ln for ln in content.splitlines() if ln.strip()]
            if last_lines:
                self._set_last_event(last_lines[-1])
        self.txt_log.configure(state=tk.DISABLED)

    def _append_log(self, text: str, persist: bool = True) -> None:
        line = append_log(text) if persist else text
        self._log_file_sig = get_log_file_signature()
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.insert(tk.END, line + "\n")
        self.txt_log.see(tk.END)
        self.txt_log.configure(state=tk.DISABLED)
        self._set_last_event(line)

    def _clear_log(self) -> None:
        clear_log_file()
        self._log_file_sig = get_log_file_signature()
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        self.txt_log.configure(state=tk.DISABLED)
        self._set_last_event("")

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
        temp = t.get("gpu_temp_c")
        pwr = t.get("gpu_power_w")
        clk = t.get("gpu_clock_mhz")
        vram_u = t.get("gpu_vram_used_mb")
        vram_t = t.get("gpu_vram_total_mb")

        self.thermal_bar.update_reading(temp, pwr, self.config.thermal_alert_temp_c)

        if temp is not None:
            t_color = ACCENT_SAGE if temp <= 48 else (ACCENT_AMBER if temp < self.config.thermal_alert_temp_c else ACCENT_CORAL)
            self.metric_labels["gpu_temp"].config(text=f"{temp} °C", fg=t_color)
            if temp >= self.config.thermal_alert_temp_c and not self.thermal_warned and self.engine.is_afk_active():
                self.thermal_warned = True
                self._append_log(f"Cảnh báo nhiệt độ GPU đạt {temp} °C (vượt ngưỡng {self.config.thermal_alert_temp_c} °C).")
        else:
            self.metric_labels["gpu_temp"].config(text="Không có", fg=INK_MUTED)

        self.metric_labels["gpu_power"].config(text=f"{pwr} W" if pwr is not None else "—")
        self.metric_labels["gpu_clock"].config(text=f"{clk} MHz" if clk is not None else "—")
        self.metric_labels["gpu_vram"].config(
            text=f"{vram_u}/{vram_t} MB" if (vram_u is not None and vram_t is not None) else "—"
        )

        cpu_perf = t.get("cpu_perf_pct")
        self.metric_labels["cpu_perf"].config(
            text=f"{cpu_perf} %" if cpu_perf is not None else "—",
            fg=ACCENT_SAGE if (cpu_perf is not None and cpu_perf <= 100) else INK_PRIMARY,
        )

        if t.get("tbh_running"):
            ram = t.get("tbh_ram_mb")
            self.metric_labels["game_state"].config(
                text=f"Đang chạy ({ram} MB)" if ram is not None else "Đang chạy",
                fg=ACCENT_SAGE,
            )
        else:
            self.metric_labels["game_state"].config(text="Chưa mở", fg=INK_MUTED)

        prof = t.get("display_profile")
        if isinstance(prof, dict) and prof.get("label"):
            self.metric_labels["display_out"].config(
                text=str(prof["label"]),
                fg=ACCENT_BLUE if prof.get("mode") == "external_only" else INK_PRIMARY,
            )
        else:
            self.metric_labels["display_out"].config(text="—", fg=INK_MUTED)

        hz = t.get("display_hz")
        br = t.get("brightness_pct")
        disp_txt = f"{hz} Hz" if hz is not None else "—"
        if br is not None:
            disp_txt += f" / {br}%"
        self.metric_labels["display_hz"].config(
            text=disp_txt,
            fg=ACCENT_BLUE if hz == 60 else INK_PRIMARY,
        )

        self.metric_labels["power_plan"].config(text=str(t.get("power_plan_name") or "—"))

        bat_pct = t.get("battery_pct")
        bat_full = t.get("battery_full_mwh")
        if bat_pct is not None:
            b_txt = f"{bat_pct}%"
            if bat_full:
                b_txt += f" ({bat_full / 1000:.0f} Wh)"
            self.metric_labels["battery"].config(text=b_txt, fg=ACCENT_SAGE)
        else:
            self.metric_labels["battery"].config(text="—", fg=INK_MUTED)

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
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    AFKOptimizerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

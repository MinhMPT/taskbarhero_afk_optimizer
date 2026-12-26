"""
WinUI 3 / Windows 11 Settings & PowerToys Fluent Design System tokens.

Zero external dependencies: pure dataclasses, tkinter.font inspection, and
safe Win32 DWM attribute calls for native rounded corners & caption blending.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from pathlib import Path
import sys
import tkinter as tk
import tkinter.font as tkfont
from typing import Optional


@dataclass(frozen=True)
class ThemePalette:
    """Semantic WinUI 3 Fluent color tokens for a surface theme."""

    name: str
    is_dark: bool

    # Window & Surface hierarchy (Mica backdrop -> Card -> Secondary -> Control)
    bg_mica: str
    bg_stage: str
    bg_card: str
    bg_card_secondary: str
    bg_card_hover: str
    bg_control: str
    bg_control_hover: str
    bg_control_pressed: str
    bg_nav_hover: str
    bg_nav_selected: str
    bg_input: str
    bg_input_focus: str
    bg_track: str

    # Borders & Hairlines
    border_card: str
    border_control: str
    border_divider: str
    border_focus: str

    # Typography
    ink_primary: str
    ink_secondary: str
    ink_muted: str
    ink_disabled: str
    ink_on_accent: str

    # Brand Accent (Windows 11 SystemAccentColor)
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_subtle: str

    # Semantic Status
    sage: str
    sage_bg: str
    sage_border: str

    amber: str
    amber_hover: str
    amber_bg: str
    amber_border: str

    coral: str
    coral_hover: str
    coral_text: str
    coral_bg: str
    coral_border: str

    # DWM Native Window COLORREF (0x00BBGGRR)
    dwm_caption_colorref: int
    dwm_text_colorref: int
    dwm_border_colorref: int


DARK_THEME = ThemePalette(
    name="dark",
    is_dark=True,
    bg_mica="#202020",
    bg_stage="#202020",
    bg_card="#2B2B2B",
    bg_card_secondary="#262626",
    bg_card_hover="#323232",
    bg_control="#343434",
    bg_control_hover="#3E3E3E",
    bg_control_pressed="#2C2C2C",
    bg_nav_hover="#2D2D2D",
    bg_nav_selected="#2D2D2D",
    bg_input="#252525",
    bg_input_focus="#1F1F1F",
    bg_track="#3C3C3C",
    border_card="#383838",
    border_control="#454545",
    border_divider="#323232",
    border_focus="#FFFFFF",
    ink_primary="#FFFFFF",
    ink_secondary="#D0D0D0",
    ink_muted="#9E9E9E",
    ink_disabled="#6E6E6E",
    ink_on_accent="#000000",
    accent="#60CDFF",
    accent_hover="#78D6FF",
    accent_pressed="#4CC2FF",
    accent_subtle="#1E3240",
    sage="#6CCB5F",
    sage_bg="#203322",
    sage_border="#355336",
    amber="#F7C348",
    amber_hover="#FFCE5C",
    amber_bg="#38301D",
    amber_border="#594B26",
    coral="#C42B1C",
    coral_hover="#D93B2C",
    coral_text="#FF99A4",
    coral_bg="#3D2022",
    coral_border="#633236",
    dwm_caption_colorref=0x00202020,
    dwm_text_colorref=0x00FFFFFF,
    dwm_border_colorref=0x00383838,
)

LIGHT_THEME = ThemePalette(
    name="light",
    is_dark=False,
    bg_mica="#F3F3F3",
    bg_stage="#F3F3F3",
    bg_card="#FFFFFF",
    bg_card_secondary="#FAFAFA",
    bg_card_hover="#F6F6F6",
    bg_control="#FBFBFB",
    bg_control_hover="#F3F3F3",
    bg_control_pressed="#EBEBEB",
    bg_nav_hover="#EAEAEA",
    bg_nav_selected="#EAEAEA",
    bg_input="#FFFFFF",
    bg_input_focus="#FFFFFF",
    bg_track="#D9D9D9",
    border_card="#E5E5E5",
    border_control="#D6D6D6",
    border_divider="#EAEAEA",
    border_focus="#1A1A1A",
    ink_primary="#1A1A1A",
    ink_secondary="#525252",
    ink_muted="#6E6E6E",
    ink_disabled="#A0A0A0",
    ink_on_accent="#FFFFFF",
    accent="#0067C0",
    accent_hover="#1975C5",
    accent_pressed="#005A9E",
    accent_subtle="#E6F2FB",
    sage="#0F7B0F",
    sage_bg="#DFF6DD",
    sage_border="#B4DFB1",
    amber="#9D5D00",
    amber_hover="#B56B00",
    amber_bg="#FFF4CE",
    amber_border="#E6CFA0",
    coral="#C42B1C",
    coral_hover="#D93B2C",
    coral_text="#C42B1C",
    coral_bg="#FDE7E9",
    coral_border="#F1B8BE",
    dwm_caption_colorref=0x00F3F3F3,
    dwm_text_colorref=0x001A1A1A,
    dwm_border_colorref=0x00DCDCDC,
)

THEMES: dict[str, ThemePalette] = {
    "dark": DARK_THEME,
    "light": LIGHT_THEME,
}


def get_theme(name: Optional[str]) -> ThemePalette:
    """Resolve theme name to a ThemePalette, safely falling back to DARK_THEME."""
    if not name:
        return DARK_THEME
    return THEMES.get(str(name).strip().lower(), DARK_THEME)


# ---------------------------------------------------------------------------
# Typography & Segoe Fluent Icons
# ---------------------------------------------------------------------------

ICONS: dict[str, str] = {
    "home": "\uE80F",
    "settings": "\uE713",
    "log": "\uE8A5",
    "search": "\uE721",
    "power": "\uE7E8",
    "timer": "\uE916",
    "macro": "\uE768",
    "cpu": "\uE950",
    "ecore": "\uE945",
    "gpu": "\uE9D9",
    "fps": "\uEC4A",
    "display": "\uE7F4",
    "brightness": "\uE706",
    "apps": "\uE71D",
    "shield": "\uE9CA",
    "theme": "\uE790",
    "dark": "\uE708",
    "light": "\uE706",
    "copy": "\uE8C8",
    "refresh": "\uE72C",
    "delete": "\uE74D",
    "info": "\uE946",
    "warning": "\uE7BA",
    "check": "\uE73E",
    "folder": "\uE838",
    "stop": "\uE71A",
    "close": "\uE711",
    "chevron_down": "\uE70D",
    "chevron_up": "\uE70E",
    "battery": "\uE83F",
    "bolt": "\uE945",
    "system": "\uE9D2",
    "memory": "\uE964",
    "disk": "\uEDA2",
    "network": "\uE968",
    "audio": "\uE767",
    "mute": "\uE74F",
    "preset": "\uE9E9",
    "history": "\uE81C",
    "add": "\uE710",
    "tray": "\uE921",
}


@dataclass(frozen=True)
class FontSet:
    display: str
    body: str
    mono: str
    icon: Optional[str]

    def f_display(self, size: int, weight: str = "bold") -> tuple[str, int, str]:
        return (self.display, size, weight)

    def f_body(self, size: int = 9, weight: str = "normal") -> tuple[str, int] | tuple[str, int, str]:
        if weight == "normal":
            return (self.body, size)
        return (self.body, size, weight)

    def f_mono(self, size: int = 9, weight: str = "normal") -> tuple[str, int] | tuple[str, int, str]:
        if weight == "normal":
            return (self.mono, size)
        return (self.mono, size, weight)

    def f_icon(self, size: int = 12) -> Optional[tuple[str, int]]:
        if not self.icon:
            return None
        return (self.icon, size)


_CACHED_FONTS: Optional[FontSet] = None


def resolve_fonts(root: Optional[tk.Misc] = None) -> FontSet:
    """Detect best native Windows 11 typography & icon font family once."""
    global _CACHED_FONTS
    if _CACHED_FONTS is not None:
        return _CACHED_FONTS

    try:
        families = set(tkfont.families(root)) if root is not None else set(tkfont.families())
    except Exception:
        families = set()

    def pick(candidates: list[str], fallback: Optional[str]) -> Optional[str]:
        for name in candidates:
            if name in families:
                return name
        return fallback

    display = pick(["Segoe UI Variable Display", "Segoe UI"], "Segoe UI") or "Segoe UI"
    body = pick(["Segoe UI Variable Text", "Segoe UI"], "Segoe UI") or "Segoe UI"
    mono = pick(["Cascadia Mono", "Consolas"], "Consolas") or "Consolas"
    icon = pick(["Segoe Fluent Icons", "Segoe MDL2 Assets"], None)

    result = FontSet(display=display, body=body, mono=mono, icon=icon)
    if families:
        _CACHED_FONTS = result
    return result


# ---------------------------------------------------------------------------
# Native Windows 11 DWM Chrome Integration
# ---------------------------------------------------------------------------

def apply_win11_window_style(root: tk.Tk, theme: ThemePalette) -> None:
    """Apply native Windows 11 rounded corners, border, and caption colors via DWM."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        dwmapi = ctypes.windll.dwmapi

        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark_val = ctypes.c_int(1 if theme.is_dark else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))

        # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))

        # DWMWA_BORDER_COLOR = 34
        border = ctypes.c_int(theme.dwm_border_colorref)
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), ctypes.sizeof(border))

        # DWMWA_CAPTION_COLOR = 35
        caption = ctypes.c_int(theme.dwm_caption_colorref)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))

        # DWMWA_TEXT_COLOR = 36
        text = ctypes.c_int(theme.dwm_text_colorref)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Application Icon & Windows Taskbar Identity
# ---------------------------------------------------------------------------

def get_app_icon_path() -> Optional[Path]:
    """Locate bundled `app_icon.ico` in source checkout or PyInstaller frozen exe."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(getattr(sys, "_MEIPASS"))
        candidates.append(meipass / "afk_optimizer" / "assets" / "app_icon.ico")
    candidates.append(Path(__file__).resolve().parent / "assets" / "app_icon.ico")
    for path in candidates:
        if path.is_file():
            return path
    return None


def set_windows_app_id(app_id: str = "TaskbarHero.AFKOptimizer") -> None:
    """Bind an explicit AppUserModelID so Windows Taskbar displays our app icon."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def apply_window_icon(root: tk.Tk) -> bool:
    """Apply the official multi-resolution .ico to the root window and child dialogs."""
    ico_path = get_app_icon_path()
    if ico_path is None:
        return False
    try:
        root.iconbitmap(default=str(ico_path))
        return True
    except Exception:
        try:
            root.iconbitmap(str(ico_path))
            return True
        except Exception:
            return False

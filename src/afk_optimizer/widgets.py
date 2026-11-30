"""
Custom WinUI-inspired tactile widgets (pure tkinter, zero external dependencies).

Design tokens:
  - backdrop_rail : #232528  (pewter neutral gray)
  - surface_stage : #2B2D31  (anodized neutral gray)
  - surface_ctrl  : #36393F  (raised tactile control)
  - hairline      : #3D4047  (structural divider)
  - accent_cool   : #5B9BD5  (precision steel blue)
  - accent_stop   : #C96A5B  (muted coral restore)
  - accent_safe   : #63B587  (calm sage green)
"""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable, Optional


# ---------------------------------------------------------------------------
# Design Tokens
# ---------------------------------------------------------------------------

RAIL_BG = "#232528"
STAGE_BG = "#2B2D31"
CONTROL_BG = "#36393F"
CONTROL_HOVER = "#42464D"
INPUT_BG = "#202225"
HAIRLINE = "#3D4047"

INK_PRIMARY = "#F0F2F5"
INK_SECONDARY = "#B5BAC1"
INK_MUTED = "#878D96"
INK_ON_ACCENT = "#111418"

ACCENT_BLUE = "#5B9BD5"
ACCENT_BLUE_HOVER = "#6EA8DF"
ACCENT_CORAL = "#C96A5B"
ACCENT_CORAL_HOVER = "#D6796A"
ACCENT_SAGE = "#63B587"
ACCENT_AMBER = "#D9A441"
ACCENT_AMBER_HOVER = "#E5B254"


def _rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


class RoundedButton(tk.Canvas):
    """Large, tactile WinUI rounded button with accessible contrast and focus ring."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Optional[Callable[[], None]] = None,
        bg_color: str = CONTROL_BG,
        hover_color: str = CONTROL_HOVER,
        fg_color: str = INK_PRIMARY,
        border_color: Optional[str] = None,
        height: int = 44,
        width: Optional[int] = None,
        radius: int = 8,
        font: tuple[Any, ...] = ("Segoe UI", 10, "bold"),
        parent_bg: str = STAGE_BG,
        align: str = "center",
        left_indicator: Optional[str] = None,
    ) -> None:
        super().__init__(
            parent,
            height=height,
            width=width or 120,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._text = text
        self._command = command
        self._bg_color = bg_color
        self._hover_color = hover_color
        self._fg_color = fg_color
        self._border_color = border_color
        self._radius = radius
        self._font = font
        self._align = align
        self._left_indicator = left_indicator
        self._hovered = False
        self._focused = False
        self._disabled = False

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Return>", lambda _e: self._invoke())
        self.bind("<space>", lambda _e: self._invoke())
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def set_style(
        self,
        text: Optional[str] = None,
        bg_color: Optional[str] = None,
        hover_color: Optional[str] = None,
        fg_color: Optional[str] = None,
        border_color: Optional[str] = None,
        left_indicator: Optional[str] = None,
    ) -> None:
        if text is not None:
            self._text = text
        if bg_color is not None:
            self._bg_color = bg_color
        if hover_color is not None:
            self._hover_color = hover_color
        if fg_color is not None:
            self._fg_color = fg_color
        if border_color is not None:
            self._border_color = border_color
        self._left_indicator = left_indicator
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._redraw()

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _on_enter(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._hovered = True
            self._redraw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._redraw()

    def _invoke(self) -> None:
        if not self._disabled and self._command:
            self._command()

    def _on_click(self, e: tk.Event) -> None:
        if self._disabled:
            return
        w, h = self.winfo_width(), self.winfo_height()
        if 0 <= e.x <= w and 0 <= e.y <= h:
            self._invoke()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(self.cget("width")))
        h = max(self.winfo_height(), int(self.cget("height")))
        if w < 4 or h < 4:
            return

        if self._disabled:
            fill = "#303237"
            fg = INK_MUTED
            outline = "#3A3D43"
        else:
            fill = self._hover_color if self._hovered else self._bg_color
            fg = self._fg_color
            outline = INK_PRIMARY if self._focused else (self._border_color or fill)

        pts = _rounded_rect_points(1, 1, w - 1, h - 1, self._radius)
        self.create_polygon(pts, smooth=True, splinesteps=24, fill=fill, outline=outline, width=1)

        if self._left_indicator and not self._disabled:
            bar_h = max(14, h - 20)
            y0 = (h - bar_h) / 2
            self.create_rectangle(3, y0, 6, y0 + bar_h, fill=self._left_indicator, outline="")

        if self._align == "left":
            self.create_text(18, h / 2, text=self._text, fill=fg, font=self._font, anchor="w")
        else:
            self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)


class ToggleSwitch(tk.Canvas):
    """Clean WinUI 3 pill toggle switch with keyboard focus support."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.BooleanVar,
        command: Optional[Callable[[], None]] = None,
        parent_bg: str = STAGE_BG,
    ) -> None:
        super().__init__(
            parent,
            width=46,
            height=24,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._var = variable
        self._command = command
        self._disabled = False
        self._hovered = False
        self._focused = False

        self.bind("<ButtonRelease-1>", lambda _e: self._toggle())
        self.bind("<space>", lambda _e: self._toggle())
        self.bind("<Return>", lambda _e: self._toggle())
        self.bind("<Enter>", lambda _e: self._set_state(hovered=True))
        self.bind("<Leave>", lambda _e: self._set_state(hovered=False))
        self.bind("<FocusIn>", lambda _e: self._set_state(focused=True))
        self.bind("<FocusOut>", lambda _e: self._set_state(focused=False))
        self._var.trace_add("write", lambda *_: self._redraw())
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._redraw()

    def _set_state(self, hovered: Optional[bool] = None, focused: Optional[bool] = None) -> None:
        if hovered is not None:
            self._hovered = hovered
        if focused is not None:
            self._focused = focused
        self._redraw()

    def _toggle(self) -> None:
        if self._disabled:
            return
        self._var.set(not self._var.get())
        if self._command:
            self._command()

    def _redraw(self) -> None:
        self.delete("all")
        on = bool(self._var.get())
        if self._disabled:
            track_fill = "#3A3D43" if on else "#26282C"
            track_outline = "#484C54"
            thumb_fill = "#787D86"
        elif on:
            track_fill = ACCENT_BLUE_HOVER if self._hovered else ACCENT_BLUE
            track_outline = INK_PRIMARY if self._focused else track_fill
            thumb_fill = INK_ON_ACCENT
        else:
            track_fill = "#34373D" if self._hovered else "#26282C"
            track_outline = INK_PRIMARY if self._focused else "#8A909A"
            thumb_fill = "#D4D7DC"

        pts = _rounded_rect_points(1, 1, 45, 23, 11)
        self.create_polygon(pts, smooth=True, splinesteps=24, fill=track_fill, outline=track_outline, width=1.2)
        cx = 34 if on else 12
        r = 7.2 if (self._hovered and not self._disabled) else 6.6
        self.create_oval(cx - r, 12 - r, cx + r, 12 + r, fill=thumb_fill, outline="")


class ThermalHorizonBar(tk.Canvas):
    """
    Precision horizontal thermal instrument bar (25 °C -> 90 °C).
    The single visual focal gauge on the main stage showing live GPU temperature
    against the user's thermal alert threshold.
    """

    def __init__(self, parent: tk.Widget, parent_bg: str = STAGE_BG) -> None:
        super().__init__(
            parent,
            height=42,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
        )
        self._temp_c: Optional[int] = None
        self._power_w: Optional[float] = None
        self._threshold_c: int = 68
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    def update_reading(
        self,
        temp_c: Optional[int],
        power_w: Optional[float],
        threshold_c: int,
    ) -> None:
        self._temp_c = temp_c
        self._power_w = power_w
        self._threshold_c = max(55, min(88, int(threshold_c)))
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 240)
        bar_y1, bar_y2 = 22, 32
        min_t, max_t = 25.0, 90.0

        # Header text row above bar (Sentence case, clean spacing, no middle dots)
        if self._temp_c is not None:
            left_txt = f"Nhiệt độ GPU hiện tại: {self._temp_c} °C"
            if self._power_w is not None:
                left_txt += f"   ({self._power_w} W)"
        else:
            left_txt = "Đang đọc cảm biến nhiệt độ GPU"

        self.create_text(0, 8, text=left_txt, fill=INK_SECONDARY, font=("Segoe UI", 9), anchor="w")
        self.create_text(
            w, 8,
            text=f"Ngưỡng cảnh báo {self._threshold_c} °C",
            fill=INK_MUTED,
            font=("Segoe UI", 9),
            anchor="e",
        )

        # Machined track background
        track_pts = _rounded_rect_points(0, bar_y1, w, bar_y2, 5)
        self.create_polygon(track_pts, smooth=True, splinesteps=16, fill=INPUT_BG, outline=HAIRLINE, width=1)

        # Active temperature fill
        if self._temp_c is not None:
            ratio = max(0.03, min(1.0, (self._temp_c - min_t) / (max_t - min_t)))
            fill_w = max(10.0, w * ratio)
            if self._temp_c <= 48:
                bar_color = ACCENT_SAGE
            elif self._temp_c < self._threshold_c:
                bar_color = ACCENT_AMBER
            else:
                bar_color = ACCENT_CORAL
            fill_pts = _rounded_rect_points(1, bar_y1 + 1, fill_w, bar_y2 - 1, 4)
            self.create_polygon(fill_pts, smooth=True, splinesteps=16, fill=bar_color, outline="")

        # Threshold marker tick
        t_ratio = max(0.05, min(0.98, (self._threshold_c - min_t) / (max_t - min_t)))
        tx = w * t_ratio
        self.create_line(tx, bar_y1 - 3, tx, bar_y2 + 3, fill=INK_PRIMARY, width=1.5)

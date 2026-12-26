"""
Authentic WinUI 3 / Windows 11 Settings & PowerToys animated widgets.

Pure tkinter + zero external runtime dependencies, backed by the unified 60 FPS
`AnimationEngine` in `afk_optimizer.animator` and semantic tokens in
`afk_optimizer.theme`.

Backward-compatible module constants and constructor APIs for `RoundedButton`,
`ToggleSwitch`, and `ThermalHorizonBar` are fully preserved.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any, Callable, Optional

from .animator import (
    AnimationEngine,
    clamp01,
    ease_in_cubic,
    ease_out_back,
    ease_out_cubic,
    ease_out_expo,
    lerp,
    lerp_color,
)
from .theme import DARK_THEME, FontSet, ICONS, ThemePalette, resolve_fonts


# ---------------------------------------------------------------------------
# Backward-Compatible Design Token Aliases (mapped from DARK_THEME)
# ---------------------------------------------------------------------------

RAIL_BG = DARK_THEME.bg_mica
STAGE_BG = DARK_THEME.bg_stage
CONTROL_BG = DARK_THEME.bg_control
CONTROL_HOVER = DARK_THEME.bg_control_hover
INPUT_BG = DARK_THEME.bg_input
HAIRLINE = DARK_THEME.border_card

INK_PRIMARY = DARK_THEME.ink_primary
INK_SECONDARY = DARK_THEME.ink_secondary
INK_MUTED = DARK_THEME.ink_muted
INK_ON_ACCENT = DARK_THEME.ink_on_accent

ACCENT_BLUE = DARK_THEME.accent
ACCENT_BLUE_HOVER = DARK_THEME.accent_hover
ACCENT_CORAL = DARK_THEME.coral
ACCENT_CORAL_HOVER = DARK_THEME.coral_hover
ACCENT_SAGE = DARK_THEME.sage
ACCENT_AMBER = DARK_THEME.amber
ACCENT_AMBER_HOVER = DARK_THEME.amber_hover


# ---------------------------------------------------------------------------
# Exact Geometric Rounded Rectangle Helper
# ---------------------------------------------------------------------------

def rounded_rect_points(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    steps: int = 6,
) -> list[float]:
    """Return polygon vertices for a geometrically exact rounded rectangle."""
    w = max(0.0, x2 - x1)
    h = max(0.0, y2 - y1)
    rad = max(0.0, min(r, w / 2.0, h / 2.0))
    if rad <= 0.1:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    pts: list[float] = []
    corners = [
        (x2 - rad, y1 + rad, -math.pi / 2.0, 0.0),          # top-right
        (x2 - rad, y2 - rad, 0.0, math.pi / 2.0),           # bottom-right
        (x1 + rad, y2 - rad, math.pi / 2.0, math.pi),       # bottom-left
        (x1 + rad, y1 + rad, math.pi, 3.0 * math.pi / 2.0), # top-left
    ]
    for cx, cy, start, end in corners:
        for i in range(steps + 1):
            ang = start + (end - start) * (i / steps)
            pts.append(cx + rad * math.cos(ang))
            pts.append(cy + rad * math.sin(ang))
    return pts


def draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    fill: str,
    outline: str = "",
    width: float = 1.0,
    steps: int = 6,
    tags: tuple[str, ...] | str = (),
) -> int:
    pts = rounded_rect_points(x1, y1, x2, y2, r, steps=steps)
    return canvas.create_polygon(
        pts,
        smooth=False,
        fill=fill,
        outline=outline if outline else fill,
        width=width if outline else 0,
        tags=tags,
    )


def _get_animator(widget: tk.Misc, animator: Optional[AnimationEngine]) -> AnimationEngine:
    if animator is not None:
        return animator
    root = widget.winfo_toplevel()
    cached = getattr(root, "_afk_animator", None)
    if isinstance(cached, AnimationEngine):
        return cached
    eng = AnimationEngine(root)
    setattr(root, "_afk_animator", eng)
    return eng


# ---------------------------------------------------------------------------
# App Emblem (Vector geometric shield + bolt on Canvas)
# ---------------------------------------------------------------------------

class AppEmblem(tk.Canvas):
    """Crisp geometric app icon badge for the navigation pane header."""

    def __init__(
        self,
        parent: tk.Widget,
        size: int = 34,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        parent_bg: Optional[str] = None,
    ) -> None:
        bg = parent_bg or theme.bg_mica
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        self._size = size
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._active = False
        self._redraw()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        s = self._size
        t = self._theme
        fill = t.amber if self._active else t.accent
        draw_rounded_rect(self, 1, 1, s - 1, s - 1, 8, fill=fill, outline=fill)
        # Subtle inner top sheen
        draw_rounded_rect(self, 3, 2, s - 3, s * 0.42, 6, fill=lerp_color(fill, "#FFFFFF", 0.22))
        if self._fonts.icon:
            self.create_text(
                s / 2,
                s / 2 + 0.5,
                text=ICONS["bolt"],
                fill=t.ink_on_accent,
                font=self._fonts.f_icon(max(11, int(s * 0.44))),
            )
        else:
            cx, cy = s / 2, s / 2
            self.create_polygon(
                [cx + 1, cy - 8, cx - 5, cy + 1, cx, cy + 1, cx - 1, cy + 8, cx + 5, cy - 1, cx, cy - 1],
                fill=t.ink_on_accent,
                outline="",
            )


# ---------------------------------------------------------------------------
# Status Pulse Dot (Static normal, subtle breathing glow when AFK active)
# ---------------------------------------------------------------------------

class StatusPulseDot(tk.Canvas):
    """Tiny status dot that breathes softly when AFK mode is active."""

    def __init__(
        self,
        parent: tk.Widget,
        theme: ThemePalette = DARK_THEME,
        animator: Optional[AnimationEngine] = None,
        parent_bg: Optional[str] = None,
        size: int = 12,
    ) -> None:
        bg = parent_bg or theme.bg_mica
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        self._size = size
        self._theme = theme
        self._parent_bg = bg
        self._animator = _get_animator(self, animator)
        self._color = theme.ink_muted
        self._pulsing = False
        self._phase = 0.0
        self._key = f"pulse_dot_{id(self)}"
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key)

    def set_state(self, color: str, pulse: bool = False) -> None:
        self._color = color
        if pulse and not self._pulsing:
            self._pulsing = True
            self._animator.loop(self._key, self._on_tick, respect_reduced_motion=True)
        elif not pulse and self._pulsing:
            self._pulsing = False
            self._animator.cancel(self._key)
            self._phase = 0.0
        self._redraw()

    def _on_tick(self, elapsed: float) -> bool:
        if not self.winfo_exists() or not self._pulsing:
            return False
        self._phase = elapsed
        self._redraw()
        return True

    def _redraw(self) -> None:
        self.delete("all")
        s = self._size
        c = s / 2.0
        if self._pulsing:
            wave = 0.5 + 0.5 * math.sin(self._phase * (2.0 * math.pi / 2.4))
            ring_r = lerp(3.4, s / 2.0 - 0.6, wave)
            ring_color = lerp_color(self._parent_bg, self._color, lerp(0.45, 0.12, wave))
            self.create_oval(c - ring_r, c - ring_r, c + ring_r, c + ring_r, fill=ring_color, outline="")
        self.create_oval(c - 3.2, c - 3.2, c + 3.2, c + 3.2, fill=self._color, outline="")


# ---------------------------------------------------------------------------
# RoundedButton (Smooth Hover/Press Fade + Indeterminate Loading Bar)
# ---------------------------------------------------------------------------

class RoundedButton(tk.Canvas):
    """Tactile WinUI 3 rounded button with smooth color cross-fade and loading bar."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Optional[Callable[[], None]] = None,
        bg_color: str = CONTROL_BG,
        hover_color: str = CONTROL_HOVER,
        fg_color: str = INK_PRIMARY,
        border_color: Optional[str] = None,
        pressed_color: Optional[str] = None,
        height: int = 44,
        width: Optional[int] = None,
        radius: int = 6,
        font: tuple[Any, ...] = ("Segoe UI", 10, "bold"),
        parent_bg: str = STAGE_BG,
        align: str = "center",
        left_indicator: Optional[str] = None,
        icon: Optional[str] = None,
        icon_font: Optional[tuple[str, int]] = None,
        theme: ThemePalette = DARK_THEME,
        animator: Optional[AnimationEngine] = None,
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
        self._pressed_color = pressed_color or lerp_color(bg_color, "#000000", 0.14)
        self._fg_color = fg_color
        self._border_color = border_color
        self._radius = radius
        self._font = font
        self._align = align
        self._left_indicator = left_indicator
        self._icon = icon
        self._icon_font = icon_font
        self._theme = theme
        self._animator = _get_animator(self, animator)

        self._hover_t = 0.0
        self._press_t = 0.0
        self._focused = False
        self._disabled = False
        self._loading = False
        self._load_phase = 0.0

        self._anim_hover_key = f"btn_hover_{id(self)}"
        self._anim_press_key = f"btn_press_{id(self)}"
        self._anim_load_key = f"btn_load_{id(self)}"

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Return>", lambda _e: self._invoke())
        self.bind("<space>", lambda _e: self._invoke())
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._anim_hover_key)
        self._animator.cancel(self._anim_press_key)
        self._animator.cancel(self._anim_load_key)

    def set_style(
        self,
        text: Optional[str] = None,
        bg_color: Optional[str] = None,
        hover_color: Optional[str] = None,
        fg_color: Optional[str] = None,
        border_color: Optional[str] = None,
        left_indicator: Optional[str] = None,
        pressed_color: Optional[str] = None,
        icon: Optional[str] = None,
    ) -> None:
        if text is not None:
            self._text = text
        if bg_color is not None:
            self._bg_color = bg_color
            if pressed_color is None:
                self._pressed_color = lerp_color(bg_color, "#000000", 0.14)
        if hover_color is not None:
            self._hover_color = hover_color
        if pressed_color is not None:
            self._pressed_color = pressed_color
        if fg_color is not None:
            self._fg_color = fg_color
        if border_color is not None:
            self._border_color = border_color
        if icon is not None:
            self._icon = icon
        self._left_indicator = left_indicator
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        if self._disabled:
            self._hover_t = 0.0
            self._press_t = 0.0
            self._animator.cancel(self._anim_hover_key)
            self._animator.cancel(self._anim_press_key)
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._redraw()

    def set_loading(self, active: bool) -> None:
        """Show/hide a smooth WinUI 3 indeterminate progress bar along the bottom edge."""
        if active == self._loading:
            return
        self._loading = active
        if active:
            self._load_phase = 0.0
            self._animator.loop(self._anim_load_key, self._tick_loading, respect_reduced_motion=False)
        else:
            self._animator.cancel(self._anim_load_key)
        self._redraw()

    def _tick_loading(self, elapsed: float) -> bool:
        if not self.winfo_exists() or not self._loading:
            return False
        self._load_phase = (elapsed * 0.95) % 1.0
        self._redraw()
        return True

    def _animate_hover(self, target: float, duration_ms: int = 135) -> None:
        start = self._hover_t
        if abs(target - start) < 0.005:
            self._hover_t = target
            self._redraw()
            return

        def frame(t: float) -> None:
            self._hover_t = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._anim_hover_key, duration_ms, frame, ease_out_cubic)

    def _animate_press(self, target: float, duration_ms: int = 85) -> None:
        start = self._press_t
        if abs(target - start) < 0.005:
            self._press_t = target
            self._redraw()
            return

        def frame(t: float) -> None:
            self._press_t = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._anim_press_key, duration_ms, frame, ease_out_cubic)

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _on_enter(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._animate_hover(1.0, 130)

    def _on_leave(self, _e: tk.Event) -> None:
        self._animate_hover(0.0, 150)
        self._animate_press(0.0, 90)

    def _on_press(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._animate_press(1.0, 70)

    def _on_release(self, e: tk.Event) -> None:
        self._animate_press(0.0, 110)
        if self._disabled:
            return
        w, h = self.winfo_width(), self.winfo_height()
        if 0 <= e.x <= w and 0 <= e.y <= h:
            self._invoke()

    def _invoke(self) -> None:
        if not self._disabled and self._command:
            self._command()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        h = max(self.winfo_height(), int(float(self.cget("height"))))
        if w < 4 or h < 4:
            return

        t = self._theme
        if self._disabled:
            fill = t.bg_card_hover if self._loading else lerp_color(t.bg_mica, t.bg_control, 0.55)
            fg = t.ink_secondary if self._loading else t.ink_disabled
            outline = t.border_card
        else:
            base = lerp_color(self._bg_color, self._hover_color, self._hover_t)
            fill = lerp_color(base, self._pressed_color, self._press_t)
            fg = self._fg_color
            outline = t.border_focus if self._focused else (self._border_color or fill)

        draw_rounded_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=fill, outline=outline, width=1)

        if self._left_indicator and not self._disabled:
            bar_h = max(14, h - 22)
            y0 = (h - bar_h) / 2.0
            draw_rounded_rect(self, 3, y0, 6.2, y0 + bar_h, 1.6, fill=self._left_indicator)

        cy = h / 2.0 + (0.5 if self._press_t > 0.4 else 0.0)
        use_icon = bool(self._icon and self._icon_font)

        if self._align == "left":
            x = 16
            if use_icon:
                self.create_text(x + 6, cy, text=self._icon, fill=fg, font=self._icon_font, anchor="w")
                x += 26
            self.create_text(x, cy, text=self._text, fill=fg, font=self._font, anchor="w")
        else:
            if use_icon:
                # Approximate horizontal offset to center icon + text pair visually
                text_px = max(24, len(self._text) * 6.8)
                total = 22 + text_px
                start_x = max(12.0, (w - total) / 2.0)
                self.create_text(start_x + 7, cy, text=self._icon, fill=fg, font=self._icon_font, anchor="center")
                self.create_text(start_x + 22, cy, text=self._text, fill=fg, font=self._font, anchor="w")
            else:
                self.create_text(w / 2.0, cy, text=self._text, fill=fg, font=self._font)

        if self._loading:
            seg_w = max(40.0, w * 0.36)
            sx = -seg_w + (w + seg_w) * ease_out_cubic(self._load_phase)
            cx1 = max(3.0, sx)
            cx2 = min(w - 3.0, sx + seg_w)
            if cx2 > cx1 + 2:
                draw_rounded_rect(self, cx1, h - 4.5, cx2, h - 1.5, 1.5, fill=t.accent)


# ---------------------------------------------------------------------------
# ToggleSwitch (Animated Glide + Hover Expand + Press Pill Stretch)
# ---------------------------------------------------------------------------

class ToggleSwitch(tk.Canvas):
    """Authentic WinUI 3 pill toggle switch with spring thumb glide & stretch."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.BooleanVar,
        command: Optional[Callable[[], None]] = None,
        parent_bg: str = STAGE_BG,
        theme: ThemePalette = DARK_THEME,
        animator: Optional[AnimationEngine] = None,
    ) -> None:
        super().__init__(
            parent,
            width=44,
            height=22,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._var = variable
        self._command = command
        self._theme = theme
        self._animator = _get_animator(self, animator)
        self._disabled = False
        self._hovered = False
        self._pressed = False
        self._focused = False

        self._pos = 1.0 if bool(variable.get()) else 0.0
        self._hover_t = 0.0
        self._press_t = 0.0
        self._key_pos = f"sw_pos_{id(self)}"
        self._key_hover = f"sw_hov_{id(self)}"
        self._key_press = f"sw_prs_{id(self)}"

        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<space>", lambda _e: self._toggle())
        self.bind("<Return>", lambda _e: self._toggle())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Destroy>", self._on_destroy)

        self._trace_id = self._var.trace_add("write", self._on_var_write)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_pos)
        self._animator.cancel(self._key_hover)
        self._animator.cancel(self._key_press)
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _on_var_write(self, *_: Any) -> None:
        target = 1.0 if bool(self._var.get()) else 0.0
        start = self._pos
        if abs(target - start) < 0.005:
            self._pos = target
            self._redraw()
            return

        def frame(t: float) -> None:
            self._pos = lerp(start, target, t)
            self._redraw()

        self._animator.animate(
            self._key_pos,
            185,
            frame,
            easing=lambda u: ease_out_back(u, overshoot=0.95),
        )

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        if self._disabled:
            self._hovered = False
            self._pressed = False
            self._hover_t = 0.0
            self._press_t = 0.0
            self._animator.cancel(self._key_hover)
            self._animator.cancel(self._key_press)
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._redraw()

    def _set_hover(self, hovered: bool) -> None:
        if self._disabled and hovered:
            return
        self._hovered = hovered
        start = self._hover_t
        target = 1.0 if hovered else 0.0

        def frame(t: float) -> None:
            self._hover_t = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._key_hover, 110, frame, ease_out_cubic)
        if not hovered and self._pressed:
            self._set_press(False)

    def _set_press(self, pressed: bool) -> None:
        self._pressed = pressed
        start = self._press_t
        target = 1.0 if pressed else 0.0

        def frame(t: float) -> None:
            self._press_t = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._key_press, 80, frame, ease_out_cubic)

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _on_press(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._set_press(True)

    def _on_release(self, e: tk.Event) -> None:
        was_pressed = self._pressed
        self._set_press(False)
        if self._disabled:
            return
        if was_pressed and 0 <= e.x <= 44 and 0 <= e.y <= 22:
            self._toggle()

    def _toggle(self) -> None:
        if self._disabled:
            return
        self._var.set(not self._var.get())
        if self._command:
            self._command()

    def _redraw(self) -> None:
        self.delete("all")
        t = self._theme
        p = clamp01(self._pos)

        off_fill = lerp_color(t.bg_input, t.bg_control_hover, self._hover_t * 0.55)
        on_fill = lerp_color(t.accent, t.accent_hover, self._hover_t)
        off_outline = t.ink_muted if t.is_dark else "#858585"
        on_outline = on_fill

        if self._disabled:
            track_fill = lerp_color(t.bg_input, t.bg_track, p)
            track_outline = t.border_control
            thumb_fill = t.ink_disabled
        else:
            track_fill = lerp_color(off_fill, on_fill, p)
            track_outline = t.border_focus if self._focused else lerp_color(off_outline, on_outline, p)
            off_thumb = lerp_color(t.ink_secondary, t.ink_primary, self._hover_t)
            thumb_fill = lerp_color(off_thumb, t.ink_on_accent, p)

        draw_rounded_rect(self, 1, 1, 43, 21, 10, fill=track_fill, outline=track_outline, width=1.1)

        # Thumb glides from cx=11 -> cx=33 with slight overshoot and stretches on press
        cx = lerp(11.0, 33.0, self._pos)
        r = lerp(6.0, 7.0, self._hover_t)
        stretch = 2.6 * self._press_t
        tx1 = max(3.5, cx - r - stretch)
        tx2 = min(40.5, cx + r + stretch)
        ty1 = 11.0 - r
        ty2 = 11.0 + r
        draw_rounded_rect(self, tx1, ty1, tx2, ty2, r, fill=thumb_fill)


# ---------------------------------------------------------------------------
# ThermalHorizonBar (Smooth Animated Temperature & Color Gauge)
# ---------------------------------------------------------------------------

class ThermalHorizonBar(tk.Canvas):
    """
    Precision horizontal thermal gauge (25 °C -> 90 °C) with smooth 320ms
    animated bar travel and live color morphing across Sage / Amber / Coral.
    """

    def __init__(
        self,
        parent: tk.Widget,
        parent_bg: str = STAGE_BG,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        animator: Optional[AnimationEngine] = None,
    ) -> None:
        super().__init__(parent, height=44, bg=parent_bg, highlightthickness=0, bd=0)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._animator = _get_animator(self, animator)

        self._temp_c: Optional[int] = None
        self._power_w: Optional[float] = None
        self._threshold_c: int = 68

        self._anim_ratio = 0.0
        self._anim_color = theme.sage
        self._key = f"thermal_{id(self)}"

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Destroy>", lambda _e: self._animator.cancel(self._key))
        self._redraw()

    def _target_color(self, temp_c: Optional[int]) -> str:
        t = self._theme
        if temp_c is None:
            return t.ink_muted
        if temp_c <= 48:
            return t.sage
        if temp_c < self._threshold_c:
            return t.amber
        return t.coral_text if t.is_dark else t.coral

    def update_reading(
        self,
        temp_c: Optional[int],
        power_w: Optional[float],
        threshold_c: int,
    ) -> None:
        self._temp_c = temp_c
        self._power_w = power_w
        self._threshold_c = max(55, min(88, int(threshold_c)))

        if temp_c is None:
            target_ratio = 0.0
        else:
            target_ratio = max(0.03, min(1.0, (temp_c - 25.0) / 65.0))
        target_color = self._target_color(temp_c)

        start_ratio = self._anim_ratio
        start_color = self._anim_color

        if abs(target_ratio - start_ratio) < 0.004 and target_color == start_color:
            self._anim_ratio = target_ratio
            self._anim_color = target_color
            self._redraw()
            return

        def frame(t: float) -> None:
            self._anim_ratio = lerp(start_ratio, target_ratio, t)
            self._anim_color = lerp_color(start_color, target_color, t)
            self._redraw()

        self._animator.animate(self._key, 320, frame, ease_out_cubic)

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 240)
        t = self._theme
        bar_y1, bar_y2 = 24, 34

        if self._temp_c is not None:
            left_txt = f"Nhiệt độ GPU: {self._temp_c} °C"
            if self._power_w is not None:
                left_txt += f"   ({self._power_w:.1f} W)"
        else:
            left_txt = "Đang đọc cảm biến nhiệt độ GPU..."

        self.create_text(
            0, 9,
            text=left_txt,
            fill=t.ink_secondary,
            font=self._fonts.f_body(9, "bold"),
            anchor="w",
        )
        self.create_text(
            w, 9,
            text=f"Ngưỡng cảnh báo {self._threshold_c} °C",
            fill=t.ink_muted,
            font=self._fonts.f_body(9),
            anchor="e",
        )

        # Rounded machined track
        draw_rounded_rect(self, 0, bar_y1, w, bar_y2, 5, fill=t.bg_track, outline=t.border_card, width=1)

        # Animated active fill
        if self._anim_ratio > 0.005:
            fill_w = max(10.0, w * self._anim_ratio)
            draw_rounded_rect(self, 1, bar_y1 + 1, min(w - 1, fill_w), bar_y2 - 1, 4, fill=self._anim_color)
            if fill_w > 18:
                sheen = lerp_color(self._anim_color, "#FFFFFF", 0.25)
                draw_rounded_rect(self, 3, bar_y1 + 2, min(w - 3, fill_w - 2), bar_y1 + 4.5, 1.5, fill=sheen)

        # Threshold marker line + top indicator triangle
        t_ratio = max(0.05, min(0.98, (self._threshold_c - 25.0) / 65.0))
        tx = w * t_ratio
        self.create_line(tx, bar_y1 - 3, tx, bar_y2 + 3, fill=t.ink_primary, width=1.6)
        self.create_polygon(
            [tx - 3.5, bar_y1 - 5.5, tx + 3.5, bar_y1 - 5.5, tx, bar_y1 - 1.5],
            fill=t.ink_primary,
            outline="",
        )


# ---------------------------------------------------------------------------
# FluentNavigationRail (Single-Canvas WinUI 3 NavView + Sliding Pill)
# ---------------------------------------------------------------------------

class FluentNavigationRail(tk.Canvas):
    """Windows 11 Settings NavigationView item list with sliding accent indicator."""

    ITEM_H = 40
    ITEM_GAP = 4

    def __init__(
        self,
        parent: tk.Widget,
        items: list[tuple[str, str, str]],  # (key, icon_glyph, label)
        on_select: Callable[[str], None],
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        animator: Optional[AnimationEngine] = None,
        parent_bg: Optional[str] = None,
    ) -> None:
        self._items = list(items)
        self._on_select = on_select
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        bg = parent_bg or theme.bg_mica
        total_h = len(self._items) * (self.ITEM_H + self.ITEM_GAP)
        super().__init__(parent, height=total_h, bg=bg, highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self._animator = _get_animator(self, animator)

        self._selected_key = self._items[0][0] if self._items else ""
        self._hovered_key: Optional[str] = None
        self._hover_t: dict[str, float] = {k: 0.0 for k, _, _ in self._items}
        self._badges: dict[str, tuple[str, str]] = {}

        init_idx = 0
        self._ind_y = self._item_cy(init_idx)
        self._ind_h = 16.0
        self._focused = False

        self._key_ind = f"nav_ind_{id(self)}"
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Up>", lambda _e: self._step(-1))
        self.bind("<Down>", lambda _e: self._step(1))
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_ind)
        self._animator.cancel_prefix(f"nav_h_{id(self)}_")

    def _item_top(self, idx: int) -> float:
        return idx * (self.ITEM_H + self.ITEM_GAP)

    def _item_cy(self, idx: int) -> float:
        return self._item_top(idx) + self.ITEM_H / 2.0

    def _index_of(self, key: str) -> int:
        for i, (k, _, _) in enumerate(self._items):
            if k == key:
                return i
        return 0

    def _hit_test(self, y: float) -> Optional[str]:
        for i, (k, _, _) in enumerate(self._items):
            y1 = self._item_top(i)
            if y1 <= y <= y1 + self.ITEM_H:
                return k
        return None

    def set_badge(self, key: str, text: str, color: str) -> None:
        if text:
            self._badges[key] = (text, color)
        else:
            self._badges.pop(key, None)
        self._redraw()

    def select(self, key: str, animate: bool = True) -> None:
        if not any(k == key for k, _, _ in self._items):
            return
        self._selected_key = key
        target_y = self._item_cy(self._index_of(key))
        start_y = self._ind_y

        if not animate or abs(target_y - start_y) < 0.5:
            self._ind_y = target_y
            self._ind_h = 16.0
            self._redraw()
            return

        travel = abs(target_y - start_y)

        def frame(t: float) -> None:
            self._ind_y = lerp(start_y, target_y, t)
            # Signature WinUI stretch peak mid-flight
            stretch = math.sin(clamp01(t) * math.pi) * min(16.0, travel * 0.25)
            self._ind_h = 16.0 + stretch
            self._redraw()

        self._animator.animate(self._key_ind, 220, frame, ease_out_expo)

    def _animate_item_hover(self, key: str, target: float) -> None:
        start = self._hover_t.get(key, 0.0)
        anim_key = f"nav_h_{id(self)}_{key}"

        def frame(t: float) -> None:
            self._hover_t[key] = lerp(start, target, t)
            self._redraw()

        self._animator.animate(anim_key, 125, frame, ease_out_cubic)

    def _on_motion(self, e: tk.Event) -> None:
        hit = self._hit_test(e.y)
        if hit == self._hovered_key:
            return
        if self._hovered_key is not None:
            self._animate_item_hover(self._hovered_key, 0.0)
        self._hovered_key = hit
        if hit is not None:
            self._animate_item_hover(hit, 1.0)
            self.configure(cursor="hand2")
        else:
            self.configure(cursor="arrow")

    def _on_leave(self, _e: tk.Event) -> None:
        if self._hovered_key is not None:
            self._animate_item_hover(self._hovered_key, 0.0)
            self._hovered_key = None

    def _on_click(self, e: tk.Event) -> None:
        hit = self._hit_test(e.y)
        if hit is not None:
            self.select(hit, animate=True)
            self._on_select(hit)

    def _step(self, delta: int) -> None:
        idx = (self._index_of(self._selected_key) + delta) % len(self._items)
        key = self._items[idx][0]
        self.select(key, animate=True)
        self._on_select(key)

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 180)
        t = self._theme

        for i, (key, icon, label) in enumerate(self._items):
            y1 = self._item_top(i) + 1
            y2 = y1 + self.ITEM_H - 2
            cy = (y1 + y2) / 2.0
            is_sel = key == self._selected_key
            ht = self._hover_t.get(key, 0.0)

            if is_sel:
                bg_fill = lerp_color(t.bg_nav_selected, t.bg_card_hover, ht * 0.45)
                draw_rounded_rect(self, 2, y1, w - 2, y2, 6, fill=bg_fill)
                if self._focused:
                    draw_rounded_rect(self, 2, y1, w - 2, y2, 6, fill="", outline=t.border_focus, width=1)
            elif ht > 0.01:
                bg_fill = lerp_color(t.bg_mica, t.bg_nav_hover, ht)
                draw_rounded_rect(self, 2, y1, w - 2, y2, 6, fill=bg_fill)

            fg = t.ink_primary if is_sel else lerp_color(t.ink_secondary, t.ink_primary, ht)
            icon_color = t.accent if is_sel else fg

            if self._fonts.icon:
                self.create_text(22, cy, text=icon, fill=icon_color, font=self._fonts.f_icon(12), anchor="center")
                text_x = 42
            else:
                text_x = 18

            self.create_text(
                text_x,
                cy,
                text=label,
                fill=fg,
                font=self._fonts.f_body(9, "bold" if is_sel else "normal"),
                anchor="w",
            )

            badge = self._badges.get(key)
            if badge:
                btxt, bcol = badge
                self.create_text(
                    w - 14,
                    cy,
                    text=btxt,
                    fill=bcol,
                    font=self._fonts.f_body(8, "bold"),
                    anchor="e",
                )

        # Sliding vertical WinUI accent indicator pill
        hy = self._ind_h / 2.0
        draw_rounded_rect(self, 2.5, self._ind_y - hy, 5.8, self._ind_y + hy, 1.6, fill=t.accent)


# ---------------------------------------------------------------------------
# FluentSlider (Replaces native tk.Scale with smooth WinUI 3 slider)
# ---------------------------------------------------------------------------

class FluentSlider(tk.Canvas):
    """Smooth WinUI 3 horizontal slider with animated hover/press thumb dot."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.IntVar,
        from_: int = 0,
        to: int = 100,
        resolution: int = 1,
        width: int = 156,
        command: Optional[Callable[[int], None]] = None,
        theme: ThemePalette = DARK_THEME,
        animator: Optional[AnimationEngine] = None,
        parent_bg: Optional[str] = None,
    ) -> None:
        bg = parent_bg or theme.bg_card_secondary
        super().__init__(parent, width=width, height=28, bg=bg, highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self._var = variable
        self._min = int(from_)
        self._max = int(to)
        self._step = max(1, int(resolution))
        self._command = command
        self._theme = theme
        self._animator = _get_animator(self, animator)

        self._disabled = False
        self._dragging = False
        self._hovered = False
        self._pressed = False
        self._focused = False

        self._pos = self._val_to_ratio(self._safe_val())
        self._dot_scale = 0.0   # 0 idle, 1 hover
        self._press_t = 0.0     # 0 idle, 1 pressed

        self._key_pos = f"sl_pos_{id(self)}"
        self._key_dot = f"sl_dot_{id(self)}"
        self._key_prs = f"sl_prs_{id(self)}"

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Left>", lambda _e: self._nudge(-self._step))
        self.bind("<Right>", lambda _e: self._nudge(self._step))
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Destroy>", self._on_destroy)
        self._trace_id = self._var.trace_add("write", self._on_var_write)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_pos)
        self._animator.cancel(self._key_dot)
        self._animator.cancel(self._key_prs)
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _safe_val(self) -> int:
        try:
            v = int(float(str(self._var.get()).strip()))
        except Exception:
            v = self._min
        return max(self._min, min(self._max, v))

    def _val_to_ratio(self, val: float) -> float:
        span = max(1, self._max - self._min)
        return clamp01((val - self._min) / span)

    def _x_to_val(self, x: float) -> int:
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        pad = 11.0
        ratio = clamp01((x - pad) / max(1.0, w - 2.0 * pad))
        raw = self._min + ratio * (self._max - self._min)
        snapped = self._min + round((raw - self._min) / self._step) * self._step
        return max(self._min, min(self._max, int(snapped)))

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        if self._disabled:
            self._hovered = False
            self._dragging = False
            self._dot_scale = 0.0
            self._press_t = 0.0
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._redraw()

    def _on_var_write(self, *_: Any) -> None:
        if self._dragging:
            return
        target = self._val_to_ratio(self._safe_val())
        start = self._pos
        if abs(target - start) < 0.002:
            self._pos = target
            self._redraw()
            return

        def frame(t: float) -> None:
            self._pos = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._key_pos, 140, frame, ease_out_cubic)

    def _set_hover(self, hovered: bool) -> None:
        if self._disabled and hovered:
            return
        self._hovered = hovered
        start = self._dot_scale
        target = 1.0 if hovered else 0.0
        self._animator.animate(
            self._key_dot,
            120,
            lambda t: (setattr(self, "_dot_scale", lerp(start, target, t)), self._redraw()),
            ease_out_cubic,
        )

    def _set_press(self, pressed: bool) -> None:
        self._pressed = pressed
        start = self._press_t
        target = 1.0 if pressed else 0.0
        self._animator.animate(
            self._key_prs,
            90,
            lambda t: (setattr(self, "_press_t", lerp(start, target, t)), self._redraw()),
            ease_out_cubic,
        )

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _nudge(self, delta: int) -> None:
        if self._disabled:
            return
        new_val = max(self._min, min(self._max, self._safe_val() + delta))
        self._apply_val(new_val, animate=True)

    def _apply_val(self, val: int, animate: bool) -> None:
        target = self._val_to_ratio(val)
        if not animate:
            self._animator.cancel(self._key_pos)
            self._pos = target
        else:
            start = self._pos
            self._animator.animate(
                self._key_pos,
                145,
                lambda t: (setattr(self, "_pos", lerp(start, target, t)), self._redraw()),
                ease_out_cubic,
            )
        if self._safe_val() != val:
            self._var.set(val)
        if self._command:
            self._command(val)
        self._redraw()

    def _on_press(self, e: tk.Event) -> None:
        if self._disabled:
            return
        self.focus_set()
        self._dragging = True
        self._set_press(True)
        self._apply_val(self._x_to_val(e.x), animate=True)

    def _on_drag(self, e: tk.Event) -> None:
        if self._disabled or not self._dragging:
            return
        self._apply_val(self._x_to_val(e.x), animate=False)

    def _on_release(self, _e: tk.Event) -> None:
        self._dragging = False
        self._set_press(False)

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        cy = 14.0
        pad = 11.0
        track_w = max(10.0, w - 2.0 * pad)
        tx = pad + track_w * clamp01(self._pos)
        t = self._theme

        # Track
        draw_rounded_rect(self, pad, cy - 2.0, w - pad, cy + 2.0, 2.0, fill=t.bg_track)
        fill_col = t.ink_disabled if self._disabled else (t.accent_hover if self._hovered else t.accent)
        if tx > pad + 2.0:
            draw_rounded_rect(self, pad, cy - 2.0, tx, cy + 2.0, 2.0, fill=fill_col)

        # Thumb outer ring & inner accent dot
        outer_r = 9.0
        inner_r = lerp(4.6, 6.2, self._dot_scale) - 1.2 * self._press_t
        outer_fill = t.bg_control_hover if t.is_dark else "#FFFFFF"
        outer_outline = t.border_focus if self._focused else t.border_control
        self.create_oval(tx - outer_r, cy - outer_r, tx + outer_r, cy + outer_r, fill=outer_fill, outline=outer_outline, width=1.1)
        self.create_oval(tx - inner_r, cy - inner_r, tx + inner_r, cy + inner_r, fill=fill_col, outline="")


# ---------------------------------------------------------------------------
# SegmentedControl (Smooth Gliding Pill Selector)
# ---------------------------------------------------------------------------

class SegmentedControl(tk.Canvas):
    """WinUI 3 pill segmented selector with smoothly sliding active thumb."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.StringVar,
        options: list[tuple[str, str]],  # [(value, label), ...]
        command: Optional[Callable[[str], None]] = None,
        height: int = 32,
        segment_width: Optional[int] = None,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        animator: Optional[AnimationEngine] = None,
        parent_bg: Optional[str] = None,
    ) -> None:
        self._items = list(options)
        self._var = variable
        self._command = command
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._height = height
        self._disabled = False
        self._focused = False
        self._hover_idx = -1

        if segment_width is None:
            longest = max((len(lbl) for _, lbl in self._items), default=6)
            segment_width = max(68, int(longest * 7.6 + 24))
        self._seg_w = segment_width
        total_w = self._seg_w * max(1, len(self._items)) + 6

        bg = parent_bg or theme.bg_card
        super().__init__(parent, width=total_w, height=height, bg=bg, highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self._animator = _get_animator(self, animator)

        self._pill_idx = float(self._current_index())
        self._key_pill = f"seg_{id(self)}"

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Left>", lambda _e: self._step(-1))
        self.bind("<Right>", lambda _e: self._step(1))
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Destroy>", lambda _e: (self._animator.cancel(self._key_pill), self._remove_trace()))
        self._trace_id = self._var.trace_add("write", self._on_var_write)
        self._redraw()

    def _remove_trace(self) -> None:
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _current_index(self) -> int:
        cur = str(self._var.get())
        for i, (val, _) in enumerate(self._items):
            if val == cur:
                return i
        return 0

    def _on_var_write(self, *_: Any) -> None:
        self._animate_to(self._current_index())

    def _animate_to(self, idx: int) -> None:
        target = float(idx)
        start = self._pill_idx
        if abs(target - start) < 0.005:
            self._pill_idx = target
            self._redraw()
            return

        def frame(t: float) -> None:
            self._pill_idx = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._key_pill, 190, frame, ease_out_cubic)

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        if self._disabled:
            self._hover_idx = -1
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._redraw()

    def _seg_width_actual(self) -> float:
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        return max(30.0, (w - 6.0) / max(1, len(self._items)))

    def _set_hover(self, idx: int) -> None:
        if self._hover_idx != idx:
            self._hover_idx = idx
            self._redraw()

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._redraw()

    def _on_motion(self, e: tk.Event) -> None:
        if self._disabled:
            return
        sw = self._seg_width_actual()
        idx = int((e.x - 3.0) // sw)
        if 0 <= idx < len(self._items):
            self._set_hover(idx)
        else:
            self._set_hover(-1)

    def _on_click(self, e: tk.Event) -> None:
        if self._disabled:
            return
        sw = self._seg_width_actual()
        idx = max(0, min(len(self._items) - 1, int((e.x - 3.0) // sw)))
        self._select_index(idx)

    def _step(self, delta: int) -> None:
        if self._disabled or not self._items:
            return
        idx = (self._current_index() + delta) % len(self._items)
        self._select_index(idx)

    def _select_index(self, idx: int) -> None:
        val = self._items[idx][0]
        if str(self._var.get()) != val:
            self._var.set(val)
        else:
            self._animate_to(idx)
        if self._command:
            self._command(val)

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        h = max(self.winfo_height(), self._height)
        t = self._theme
        sw = (w - 6.0) / max(1, len(self._items))

        outline = t.border_focus if self._focused else t.border_card
        draw_rounded_rect(self, 1, 1, w - 1, h - 1, 6, fill=t.bg_input, outline=outline, width=1)

        # Hover tint on unselected segment
        cur_idx = self._current_index()
        if not self._disabled and 0 <= self._hover_idx < len(self._items) and self._hover_idx != cur_idx:
            hx1 = 3.0 + self._hover_idx * sw + 1
            hx2 = hx1 + sw - 2
            draw_rounded_rect(self, hx1, 3, hx2, h - 3, 4.5, fill=t.bg_nav_hover)

        # Gliding active pill
        px1 = 3.0 + self._pill_idx * sw
        px2 = px1 + sw
        pill_fill = t.bg_track if self._disabled else (t.bg_control_hover if t.is_dark else "#FFFFFF")
        pill_border = t.border_control if not self._disabled else t.border_card
        draw_rounded_rect(self, px1, 3, px2, h - 3, 4.5, fill=pill_fill, outline=pill_border, width=1)

        # Bottom subtle accent notch on active pill (WinUI 3 signature touch)
        if not self._disabled:
            nw = min(22.0, sw * 0.38)
            ncx = (px1 + px2) / 2.0
            draw_rounded_rect(self, ncx - nw / 2.0, h - 5.2, ncx + nw / 2.0, h - 3.0, 1.1, fill=t.accent)

        for i, (_, label) in enumerate(self._items):
            cx = 3.0 + i * sw + sw / 2.0
            is_sel = i == cur_idx
            fg = t.ink_disabled if self._disabled else (t.ink_primary if is_sel else t.ink_secondary)
            self.create_text(
                cx,
                h / 2.0 - 0.5,
                text=label,
                fill=fg,
                font=self._fonts.f_body(9, "bold" if is_sel else "normal"),
            )


# ---------------------------------------------------------------------------
# Fluent Inputs (SearchBox, Entry, NumberBox) with Bottom Focus Accent Line
# ---------------------------------------------------------------------------

class FluentEntry(tk.Frame):
    """WinUI 3 text entry with crisp rounded container and 2px bottom focus accent."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.StringVar,
        placeholder: str = "",
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        on_change: Optional[Callable[[str], None]] = None,
        on_focus_out: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent, bg=theme.bg_input, highlightbackground=theme.border_control, highlightthickness=1)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._var = variable
        self._on_focus_out = on_focus_out

        self.entry = tk.Entry(
            self,
            textvariable=variable,
            font=self._fonts.f_body(9),
            bg=theme.bg_input,
            fg=theme.ink_primary,
            insertbackground=theme.ink_primary,
            relief=tk.FLAT,
            bd=0,
        )
        self.entry.pack(fill=tk.X, expand=True, padx=10, ipady=7)

        self._accent_bar = tk.Frame(self, bg=theme.border_control, height=2)
        self._accent_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", self._focus_out)
        if on_change is not None:
            self._var.trace_add("write", lambda *_: on_change(str(self._var.get())))

    def _focus_in(self, _e: tk.Event) -> None:
        t = self._theme
        self.configure(bg=t.bg_input_focus, highlightbackground=t.border_control)
        self.entry.configure(bg=t.bg_input_focus)
        self._accent_bar.configure(bg=t.accent)

    def _focus_out(self, _e: tk.Event) -> None:
        t = self._theme
        self.configure(bg=t.bg_input, highlightbackground=t.border_control)
        self.entry.configure(bg=t.bg_input)
        self._accent_bar.configure(bg=t.border_control)
        if self._on_focus_out:
            self._on_focus_out()

    def set_enabled(self, enabled: bool) -> None:
        self.entry.configure(state=tk.NORMAL if enabled else tk.DISABLED)


class FluentSearchBox(tk.Frame):
    """WinUI 3 search input with magnifying glass icon, placeholder, and clear button."""

    def __init__(
        self,
        parent: tk.Widget,
        placeholder: str = "Tìm kiếm...",
        on_change: Optional[Callable[[str], None]] = None,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
    ) -> None:
        super().__init__(parent, bg=theme.bg_input, highlightbackground=theme.border_control, highlightthickness=1)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._placeholder = placeholder
        self._on_change = on_change
        self._has_focus = False
        self._showing_placeholder = True

        top = tk.Frame(self, bg=theme.bg_input)
        top.pack(fill=tk.X, expand=True)
        self._top = top

        self._var = tk.StringVar(value="")
        self.entry = tk.Entry(
            top,
            textvariable=self._var,
            font=self._fonts.f_body(9),
            bg=theme.bg_input,
            fg=theme.ink_muted,
            insertbackground=theme.ink_primary,
            relief=tk.FLAT,
            bd=0,
        )
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 2), ipady=6)

        self._btn_clear = tk.Label(
            top,
            text=ICONS["close"] if self._fonts.icon else "×",
            font=self._fonts.f_icon(8) if self._fonts.icon else self._fonts.f_body(10),
            bg=theme.bg_input,
            fg=theme.ink_muted,
            cursor="hand2",
            padx=6,
        )
        self._btn_clear.bind("<ButtonRelease-1>", lambda _e: self.clear())

        self._lbl_icon = tk.Label(
            top,
            text=ICONS["search"] if self._fonts.icon else "⌕",
            font=self._fonts.f_icon(10) if self._fonts.icon else self._fonts.f_body(10),
            bg=theme.bg_input,
            fg=theme.ink_muted,
            padx=8,
        )
        self._lbl_icon.pack(side=tk.RIGHT)

        self._accent_bar = tk.Frame(self, bg=theme.border_control, height=2)
        self._accent_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self._set_placeholder(True)
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", self._focus_out)
        self.entry.bind("<KeyRelease>", self._on_key)
        self.entry.bind("<Escape>", lambda _e: self.clear())

    def get_query(self) -> str:
        if self._showing_placeholder:
            return ""
        return self._var.get().strip()

    def clear(self) -> None:
        self._var.set("")
        if not self._has_focus:
            self._set_placeholder(True)
        else:
            self._showing_placeholder = False
            self.entry.configure(fg=self._theme.ink_primary)
        self._btn_clear.pack_forget()
        if self._on_change:
            self._on_change("")

    def _set_placeholder(self, active: bool) -> None:
        self._showing_placeholder = active
        if active:
            self._var.set(self._placeholder)
            self.entry.configure(fg=self._theme.ink_muted)
            self._btn_clear.pack_forget()
        else:
            if self._var.get() == self._placeholder:
                self._var.set("")
            self.entry.configure(fg=self._theme.ink_primary)

    def _focus_in(self, _e: tk.Event) -> None:
        self._has_focus = True
        t = self._theme
        if self._showing_placeholder:
            self._set_placeholder(False)
        for w in (self, self._top, self.entry, self._lbl_icon, self._btn_clear):
            w.configure(bg=t.bg_input_focus)
        self._accent_bar.configure(bg=t.accent)

    def _focus_out(self, _e: tk.Event) -> None:
        self._has_focus = False
        t = self._theme
        if not self._var.get().strip():
            self._set_placeholder(True)
        for w in (self, self._top, self.entry, self._lbl_icon, self._btn_clear):
            w.configure(bg=t.bg_input)
        self._accent_bar.configure(bg=t.border_control)

    def _on_key(self, _e: tk.Event) -> None:
        if self._showing_placeholder:
            return
        q = self._var.get()
        if q:
            self._btn_clear.pack(side=tk.RIGHT, before=self._lbl_icon)
        else:
            self._btn_clear.pack_forget()
        if self._on_change:
            self._on_change(q.strip())


class FluentNumberBox(tk.Frame):
    """Compact WinUI 3 Spinbox wrapper with clean border and focus accent bar."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.Variable,
        from_: int,
        to: int,
        width: int = 4,
        fmt: Optional[str] = None,
        command: Optional[Callable[[], None]] = None,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
    ) -> None:
        super().__init__(parent, bg=theme.bg_input, highlightbackground=theme.border_control, highlightthickness=1)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)

        kwargs: dict[str, Any] = {
            "from_": from_,
            "to": to,
            "textvariable": variable,
            "width": width,
            "font": self._fonts.f_body(10, "bold"),
            "bg": theme.bg_input,
            "fg": theme.ink_primary,
            "buttonbackground": theme.bg_control,
            "insertbackground": theme.ink_primary,
            "disabledbackground": theme.bg_card_secondary,
            "disabledforeground": theme.ink_disabled,
            "relief": tk.FLAT,
            "bd": 0,
            "highlightthickness": 0,
            "justify": tk.CENTER,
        }
        if fmt is not None:
            kwargs["format"] = fmt
        if command is not None:
            kwargs["command"] = command

        self.spinbox = tk.Spinbox(self, **kwargs)
        self.spinbox.pack(fill=tk.X, padx=4, ipady=4)

        self._accent_bar = tk.Frame(self, bg=theme.border_control, height=2)
        self._accent_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.spinbox.bind("<FocusIn>", lambda _e: self._accent_bar.configure(bg=theme.accent))
        self.spinbox.bind("<FocusOut>", lambda _e: self._accent_bar.configure(bg=theme.border_control))

    def set_enabled(self, enabled: bool) -> None:
        self.spinbox.configure(state=tk.NORMAL if enabled else tk.DISABLED)


# ---------------------------------------------------------------------------
# FluentInfoBar (WinUI 3 Contextual Banner)
# ---------------------------------------------------------------------------

class FluentInfoBar(tk.Frame):
    """Authentic WinUI 3 InfoBar banner (info / warning / success / error)."""

    def __init__(
        self,
        parent: tk.Widget,
        title: str,
        message: str = "",
        severity: str = "info",
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
    ) -> None:
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        bg, border, icon_col, glyph = self._palette(severity)
        super().__init__(parent, bg=bg, highlightbackground=border, highlightthickness=1, padx=14, pady=10)

        self._lbl_icon = tk.Label(
            self,
            text=glyph if self._fonts.icon else "●",
            font=self._fonts.f_icon(12) if self._fonts.icon else self._fonts.f_body(10, "bold"),
            fg=icon_col,
            bg=bg,
        )
        self._lbl_icon.pack(side=tk.LEFT, anchor="n", padx=(0, 10), pady=1)

        text_box = tk.Frame(self, bg=bg)
        text_box.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._text_box = text_box

        self._lbl_title = tk.Label(
            text_box,
            text=title,
            font=self._fonts.f_body(9, "bold"),
            fg=theme.ink_primary,
            bg=bg,
            anchor="w",
        )
        self._lbl_title.pack(fill=tk.X)

        self._lbl_msg = tk.Label(
            text_box,
            text=message,
            font=self._fonts.f_body(9),
            fg=theme.ink_secondary,
            bg=bg,
            anchor="w",
            justify=tk.LEFT,
            wraplength=600,
        )
        if message:
            self._lbl_msg.pack(fill=tk.X, pady=(1, 0))

    def _palette(self, severity: str) -> tuple[str, str, str, str]:
        t = self._theme
        if severity == "warning":
            return t.amber_bg, t.amber_border, t.amber, ICONS["warning"]
        if severity == "success":
            return t.sage_bg, t.sage_border, t.sage, ICONS["check"]
        if severity == "error":
            return t.coral_bg, t.coral_border, t.coral_text, ICONS["warning"]
        return t.accent_subtle, lerp_color(t.accent_subtle, t.accent, 0.45), t.accent, ICONS["info"]

    def update_content(self, title: str, message: str = "", severity: str = "info") -> None:
        bg, border, icon_col, glyph = self._palette(severity)
        self.configure(bg=bg, highlightbackground=border)
        self._text_box.configure(bg=bg)
        self._lbl_icon.configure(bg=bg, fg=icon_col, text=glyph if self._fonts.icon else "●")
        self._lbl_title.configure(bg=bg, text=title)
        self._lbl_msg.configure(bg=bg, text=message)
        if message:
            self._lbl_msg.pack(fill=tk.X, pady=(1, 0))
        else:
            self._lbl_msg.pack_forget()


# ---------------------------------------------------------------------------
# FluentCard, SettingsCard & SettingsExpander (Windows 11 Settings Stack)
# ---------------------------------------------------------------------------

class FluentCard(tk.Frame):
    """Elevated WinUI 3 rounded-look surface card with crisp 1px border."""

    def __init__(
        self,
        parent: tk.Widget,
        theme: ThemePalette = DARK_THEME,
        padx: int = 16,
        pady: int = 14,
        border_color: Optional[str] = None,
        bg_color: Optional[str] = None,
    ) -> None:
        bg = bg_color or theme.bg_card
        bc = border_color or theme.border_card
        super().__init__(parent, bg=bg, highlightbackground=bc, highlightthickness=1, padx=padx, pady=pady)
        self._theme = theme


class SettingsCard(tk.Frame):
    """Authentic Windows 11 Settings / PowerToys horizontal setting card."""

    def __init__(
        self,
        parent: tk.Widget,
        title: str,
        subtitle: str = "",
        icon: Optional[str] = None,
        search_keywords: str = "",
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        padx: int = 16,
        pady: int = 14,
    ) -> None:
        super().__init__(
            parent,
            bg=theme.bg_card,
            highlightbackground=theme.border_card,
            highlightthickness=1,
            padx=padx,
            pady=pady,
        )
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self.search_text = f"{title} {subtitle} {search_keywords}".lower()

        if icon and self._fonts.icon:
            tk.Label(
                self,
                text=icon,
                font=self._fonts.f_icon(14),
                fg=theme.ink_secondary,
                bg=theme.bg_card,
                width=2,
            ).pack(side=tk.LEFT, padx=(0, 12))

        left = tk.Frame(self, bg=theme.bg_card)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 14))
        tk.Label(
            left,
            text=title,
            font=self._fonts.f_body(10, "bold"),
            fg=theme.ink_primary,
            bg=theme.bg_card,
            anchor="w",
        ).pack(fill=tk.X)
        if subtitle:
            tk.Label(
                left,
                text=subtitle,
                font=self._fonts.f_body(9),
                fg=theme.ink_muted,
                bg=theme.bg_card,
                anchor="w",
                justify=tk.LEFT,
                wraplength=420,
            ).pack(fill=tk.X, pady=(2, 0))

        self.control_frame = tk.Frame(self, bg=theme.bg_card)
        self.control_frame.pack(side=tk.RIGHT)


class SettingsExpander(tk.Frame):
    """
    Authentic Windows 11 SettingsExpander with:
      - Rotating Canvas chevron (0° <-> 180°)
      - Smooth 210ms ease-out height clipping animation
      - Separated sub-rows on `bg_card_secondary`
    """

    def __init__(
        self,
        parent: tk.Widget,
        title: str,
        subtitle: str = "",
        icon: Optional[str] = None,
        expanded: bool = True,
        search_keywords: str = "",
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        animator: Optional[AnimationEngine] = None,
    ) -> None:
        super().__init__(parent, bg=theme.bg_card, highlightbackground=theme.border_card, highlightthickness=1)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._animator = _get_animator(self, animator)
        self._expanded = bool(expanded)
        self._angle = 180.0 if self._expanded else 0.0
        self._row_count = 0
        self.search_text = f"{title} {subtitle} {search_keywords}".lower()
        self._key_exp = f"exp_{id(self)}"
        self._hovered = False

        # Header
        self.header = tk.Frame(self, bg=theme.bg_card, padx=16, pady=13, cursor="hand2")
        self.header.pack(fill=tk.X)

        clickable: list[tk.Widget] = [self.header]
        if icon and self._fonts.icon:
            li = tk.Label(
                self.header,
                text=icon,
                font=self._fonts.f_icon(14),
                fg=theme.ink_secondary,
                bg=theme.bg_card,
                width=2,
                cursor="hand2",
            )
            li.pack(side=tk.LEFT, padx=(0, 12))
            clickable.append(li)

        text_box = tk.Frame(self.header, bg=theme.bg_card, cursor="hand2")
        text_box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 12))
        clickable.append(text_box)

        lt = tk.Label(
            text_box,
            text=title,
            font=self._fonts.f_body(10, "bold"),
            fg=theme.ink_primary,
            bg=theme.bg_card,
            anchor="w",
            cursor="hand2",
        )
        lt.pack(fill=tk.X)
        clickable.append(lt)

        if subtitle:
            ls = tk.Label(
                text_box,
                text=subtitle,
                font=self._fonts.f_body(9),
                fg=theme.ink_muted,
                bg=theme.bg_card,
                anchor="w",
                justify=tk.LEFT,
                wraplength=400,
                cursor="hand2",
            )
            ls.pack(fill=tk.X, pady=(2, 0))
            clickable.append(ls)

        # Far-right rotating chevron canvas
        self._chevron = tk.Canvas(
            self.header,
            width=24,
            height=24,
            bg=theme.bg_card,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._chevron.pack(side=tk.RIGHT, padx=(8, 0))
        clickable.append(self._chevron)

        # Control slot positioned to the left of the chevron
        self.control_frame = tk.Frame(self.header, bg=theme.bg_card)
        self.control_frame.pack(side=tk.RIGHT)

        self._divider = tk.Frame(self, bg=theme.border_divider, height=1)

        # Animated clip container (holds body_frame via place so height clips cleanly)
        self._body_clip = tk.Frame(self, bg=theme.bg_card_secondary, height=0)
        self._body_clip.pack_propagate(False)

        self.body_frame = tk.Frame(self._body_clip, bg=theme.bg_card_secondary)
        self.body_frame.place(x=0, y=0, relwidth=1.0)
        self.body_frame.bind("<Configure>", self._on_body_configure)

        self._header_bg_widgets = clickable
        for w in clickable:
            w.bind("<ButtonRelease-1>", lambda _e: self.toggle())
            w.bind("<Enter>", lambda _e: self._set_header_hover(True))
            w.bind("<Leave>", lambda _e: self._set_header_hover(False))

        self.bind("<Destroy>", lambda _e: self._animator.cancel(self._key_exp))
        self._draw_chevron()
        if self._expanded:
            self._divider.pack(fill=tk.X)
            self._body_clip.pack(fill=tk.X)

    def _set_header_hover(self, hovered: bool) -> None:
        if self._hovered == hovered:
            return
        self._hovered = hovered
        bg = self._theme.bg_card_hover if hovered else self._theme.bg_card
        for w in self._header_bg_widgets:
            try:
                w.configure(bg=bg)
            except tk.TclError:
                pass
        try:
            self.control_frame.configure(bg=bg)
        except tk.TclError:
            pass

    def _on_body_configure(self, _e: tk.Event) -> None:
        if not self._expanded or self._animator.is_running(self._key_exp):
            return
        req_h = max(0, int(self.body_frame.winfo_reqheight()))
        if int(self._body_clip.cget("height")) != req_h:
            self._body_clip.configure(height=req_h)

    def _draw_chevron(self) -> None:
        c = self._chevron
        c.delete("all")
        cx, cy = 12.0, 12.0
        rad = math.radians(self._angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        # Down-pointing chevron vertices rotated around center
        pts_local = [(-4.8, -2.2), (0.0, 2.6), (4.8, -2.2)]
        coords: list[float] = []
        for px, py in pts_local:
            coords.append(cx + px * cos_a - py * sin_a)
            coords.append(cy + px * sin_a + py * cos_a)
        c.create_line(
            *coords,
            fill=self._theme.ink_secondary,
            width=1.6,
            capstyle=tk.ROUND,
            joinstyle=tk.ROUND,
        )

    def add_row(self, title: str, subtitle: str = "", icon: Optional[str] = None, padx: int = 20, pady: int = 11) -> tk.Frame:
        """Append a styled child settings row and return its right-aligned control slot."""
        self.search_text += f" {title} {subtitle}".lower()
        t = self._theme
        if self._row_count > 0:
            tk.Frame(self.body_frame, bg=t.border_divider, height=1).pack(fill=tk.X, padx=(16, 16))
        self._row_count += 1

        row = tk.Frame(self.body_frame, bg=t.bg_card_secondary, padx=padx, pady=pady)
        row.pack(fill=tk.X)

        if icon and self._fonts.icon:
            tk.Label(
                row,
                text=icon,
                font=self._fonts.f_icon(11),
                fg=t.ink_muted,
                bg=t.bg_card_secondary,
                width=2,
            ).pack(side=tk.LEFT, padx=(20, 10))
            left_pad = (0, 12)
        else:
            left_pad = (30, 12)

        left = tk.Frame(row, bg=t.bg_card_secondary)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=left_pad)
        tk.Label(
            left,
            text=title,
            font=self._fonts.f_body(9, "bold"),
            fg=t.ink_primary,
            bg=t.bg_card_secondary,
            anchor="w",
        ).pack(fill=tk.X)
        if subtitle:
            tk.Label(
                left,
                text=subtitle,
                font=self._fonts.f_body(8),
                fg=t.ink_muted,
                bg=t.bg_card_secondary,
                anchor="w",
                justify=tk.LEFT,
                wraplength=360,
            ).pack(fill=tk.X, pady=(1, 0))

        ctrl = tk.Frame(row, bg=t.bg_card_secondary)
        ctrl.pack(side=tk.RIGHT)
        return ctrl

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool, animate: bool = True) -> None:
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self.body_frame.update_idletasks()
        full_h = max(1, int(self.body_frame.winfo_reqheight()))
        start_h = max(0, int(self._body_clip.winfo_height())) if self._body_clip.winfo_ismapped() else 0
        target_h = full_h if expanded else 0
        start_ang = self._angle
        target_ang = 180.0 if expanded else 0.0

        if expanded and not self._body_clip.winfo_ismapped():
            self._divider.pack(fill=tk.X)
            self._body_clip.configure(height=0)
            self._body_clip.pack(fill=tk.X)

        def frame(t: float) -> None:
            self._angle = lerp(start_ang, target_ang, t)
            self._draw_chevron()
            ch = max(0, int(round(lerp(start_h, target_h, t))))
            self._body_clip.configure(height=ch)

        def done() -> None:
            if not self._expanded:
                self._body_clip.pack_forget()
                self._divider.pack_forget()
            else:
                self._body_clip.configure(height=max(0, int(self.body_frame.winfo_reqheight())))

        if animate:
            self._animator.animate(self._key_exp, 210, frame, ease_out_cubic, on_complete=done)
        else:
            frame(1.0)
            done()

    def toggle(self) -> None:
        self.set_expanded(not self._expanded, animate=True)


# ---------------------------------------------------------------------------
# SmoothScrollFrame (Momentum MouseWheel + Auto-Widening Fluent Scrollbar)
# ---------------------------------------------------------------------------

class SmoothScrollFrame(tk.Frame):
    """Scrollable viewport with 60 FPS damped-momentum wheel scrolling."""

    def __init__(
        self,
        parent: tk.Widget,
        theme: ThemePalette = DARK_THEME,
        animator: Optional[AnimationEngine] = None,
    ) -> None:
        super().__init__(parent, bg=theme.bg_stage)
        self._theme = theme
        self._animator = _get_animator(self, animator)

        self.canvas = tk.Canvas(self, bg=theme.bg_stage, highlightthickness=0, bd=0)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._sb_canvas = tk.Canvas(self, width=10, bg=theme.bg_stage, highlightthickness=0, bd=0)
        self._sb_canvas.pack(side=tk.RIGHT, fill=tk.Y)

        self.content = tk.Frame(self.canvas, bg=theme.bg_stage)
        self._win_id = self.canvas.create_window((0, 0), window=self.content, anchor="nw")

        self._current_frac = 0.0
        self._target_frac = 0.0
        self._sb_hover_t = 0.0
        self._sb_dragging = False
        self._drag_offset = 0.0
        self._key_scroll = f"scroll_{id(self)}"
        self._key_sb = f"sb_{id(self)}"

        self.content.bind("<Configure>", self._on_content_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self._sb_canvas.bind("<Configure>", lambda _e: self._draw_scrollbar())
        self._sb_canvas.bind("<Enter>", lambda _e: self._anim_sb_hover(1.0))
        self._sb_canvas.bind("<Leave>", lambda _e: self._anim_sb_hover(0.0))
        self._sb_canvas.bind("<ButtonPress-1>", self._on_sb_press)
        self._sb_canvas.bind("<B1-Motion>", self._on_sb_drag)
        self._sb_canvas.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_sb_dragging", False))

        self.bind_all("<MouseWheel>", self._on_mousewheel, add="+")
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_scroll)
        self._animator.cancel(self._key_sb)

    def _on_content_configure(self, _e: tk.Event) -> None:
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            self._draw_scrollbar()
        except tk.TclError:
            pass

    def _on_canvas_configure(self, e: tk.Event) -> None:
        try:
            self.canvas.itemconfigure(self._win_id, width=max(100, e.width))
            self._draw_scrollbar()
        except tk.TclError:
            pass

    def _is_descendant(self, widget: Optional[tk.Misc]) -> bool:
        cur = widget
        while cur is not None:
            if cur is self:
                return True
            if isinstance(cur, tk.Text):
                return False
            cur = getattr(cur, "master", None)
        return False

    def _max_top_frac(self) -> float:
        lo, hi = self.canvas.yview()
        return max(0.0, 1.0 - (hi - lo))

    def _on_mousewheel(self, e: tk.Event) -> None:
        try:
            if not self.winfo_exists() or not self.winfo_viewable():
                return
        except tk.TclError:
            return
        if not self._is_descendant(e.widget):
            return
        max_top = self._max_top_frac()
        if max_top <= 0.001:
            return
        bbox = self.canvas.bbox("all")
        total_h = max(1.0, float(bbox[3] - bbox[1])) if bbox else 1.0
        delta_px = (-e.delta / 120.0) * 68.0
        self._target_frac = max(0.0, min(max_top, self._target_frac + (delta_px / total_h)))
        self._start_momentum()

    def _start_momentum(self) -> None:
        if not self._animator.is_running(self._key_scroll):
            self._current_frac = self.canvas.yview()[0]
            if self._animator.reduced_motion or not self.winfo_viewable():
                self._current_frac = self._target_frac
                self.canvas.yview_moveto(self._current_frac)
                self._draw_scrollbar()
                return
            self._animator.loop(self._key_scroll, self._tick_scroll, respect_reduced_motion=True)

    def _tick_scroll(self, _elapsed: float) -> bool:
        if not self.winfo_exists():
            return False
        diff = self._target_frac - self._current_frac
        if abs(diff) < 0.0005:
            self._current_frac = self._target_frac
            self.canvas.yview_moveto(self._current_frac)
            self._draw_scrollbar()
            return False
        self._current_frac += diff * 0.24
        self.canvas.yview_moveto(self._current_frac)
        self._draw_scrollbar()
        return True

    def scroll_to_top(self, animate: bool = True) -> None:
        self._target_frac = 0.0
        if animate:
            self._start_momentum()
        else:
            self._current_frac = 0.0
            self.canvas.yview_moveto(0.0)
            self._draw_scrollbar()

    def _anim_sb_hover(self, target: float) -> None:
        start = self._sb_hover_t
        self._animator.animate(
            self._key_sb,
            130,
            lambda t: (setattr(self, "_sb_hover_t", lerp(start, target, t)), self._draw_scrollbar()),
            ease_out_cubic,
        )

    def _on_sb_press(self, e: tk.Event) -> None:
        lo, hi = self.canvas.yview()
        if hi - lo >= 0.999:
            return
        self._sb_dragging = True
        h = max(1.0, float(self._sb_canvas.winfo_height()))
        self._drag_offset = (e.y / h) - lo

    def _on_sb_drag(self, e: tk.Event) -> None:
        if not self._sb_dragging:
            return
        h = max(1.0, float(self._sb_canvas.winfo_height()))
        max_top = self._max_top_frac()
        pos = max(0.0, min(max_top, (e.y / h) - self._drag_offset))
        self._current_frac = pos
        self._target_frac = pos
        self.canvas.yview_moveto(pos)
        self._draw_scrollbar()

    def _draw_scrollbar(self) -> None:
        c = self._sb_canvas
        c.delete("all")
        lo, hi = self.canvas.yview()
        if hi - lo >= 0.995:
            return
        h = max(20.0, float(c.winfo_height()))
        y1 = max(2.0, lo * h)
        y2 = min(h - 2.0, max(y1 + 28.0, hi * h))
        thick = lerp(3.4, 6.2, self._sb_hover_t)
        x2 = 8.5
        x1 = x2 - thick
        col = lerp_color(self._theme.border_control, self._theme.ink_muted, self._sb_hover_t * 0.8)
        draw_rounded_rect(c, x1, y1, x2, y2, thick / 2.0, fill=col)


# ---------------------------------------------------------------------------
# ToastBanner (Floating Slide-Up WinUI Notification)
# ---------------------------------------------------------------------------

class ToastBanner(tk.Canvas):
    """Floating bottom-right WinUI toast notification with smooth slide-up/down."""

    def __init__(
        self,
        parent: tk.Widget,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        animator: Optional[AnimationEngine] = None,
    ) -> None:
        super().__init__(parent, width=320, height=44, bg=theme.bg_stage, highlightthickness=0, bd=0)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._animator = _get_animator(self, animator)
        self._message = ""
        self._severity = "info"
        self._offset_y = 64.0
        self._key_anim = f"toast_{id(self)}"
        self._hide_after: Optional[str] = None
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_anim)
        if self._hide_after is not None:
            try:
                self.after_cancel(self._hide_after)
            except tk.TclError:
                pass
            self._hide_after = None

    def show(self, message: str, severity: str = "info", hold_ms: int = 2400) -> None:
        self._message = message.strip()
        self._severity = severity
        if self._hide_after is not None:
            try:
                self.after_cancel(self._hide_after)
            except tk.TclError:
                pass
            self._hide_after = None

        w = max(240, min(420, int(len(self._message) * 6.8 + 64)))
        self.configure(width=w, height=42)
        self._redraw(w, 42)
        self._place_at(64.0)

        def slide_in(t: float) -> None:
            self._place_at(lerp(64.0, 0.0, t))

        self._animator.animate(self._key_anim, 200, slide_in, ease_out_cubic)
        try:
            self._hide_after = self.after(hold_ms, self.hide)
        except tk.TclError:
            pass

    def hide(self) -> None:
        if self._hide_after is not None:
            try:
                self.after_cancel(self._hide_after)
            except tk.TclError:
                pass
            self._hide_after = None
        start = self._offset_y

        def slide_out(t: float) -> None:
            self._place_at(lerp(start, 68.0, t))

        def done() -> None:
            try:
                self.place_forget()
            except tk.TclError:
                pass

        self._animator.animate(self._key_anim, 160, slide_out, ease_in_cubic, on_complete=done)

    def _place_at(self, offset_y: float) -> None:
        self._offset_y = offset_y
        try:
            self.place(relx=1.0, rely=1.0, x=-24, y=int(-18 + offset_y), anchor="se")
            self.lift()
        except tk.TclError:
            pass

    def _redraw(self, w: int, h: int) -> None:
        self.delete("all")
        t = self._theme
        if self._severity == "success":
            bg, border, icon_col, glyph = t.sage_bg, t.sage_border, t.sage, ICONS["check"]
        elif self._severity == "warning":
            bg, border, icon_col, glyph = t.amber_bg, t.amber_border, t.amber, ICONS["warning"]
        elif self._severity == "error":
            bg, border, icon_col, glyph = t.coral_bg, t.coral_border, t.coral_text, ICONS["warning"]
        else:
            bg, border, icon_col, glyph = t.bg_card_hover, t.border_control, t.accent, ICONS["info"]

        draw_rounded_rect(self, 1, 1, w - 1, h - 1, 8, fill=bg, outline=border, width=1)
        if self._fonts.icon:
            self.create_text(20, h / 2.0, text=glyph, fill=icon_col, font=self._fonts.f_icon(11))
            tx = 36
        else:
            tx = 16
        self.create_text(
            tx,
            h / 2.0,
            text=self._message,
            fill=t.ink_primary,
            font=self._fonts.f_body(9, "bold"),
            anchor="w",
        )

"""
Authentic WinUI 3 / Windows 11 Settings & PowerToys animated widgets.

Retained-mode 60 FPS architecture:
  - Every animated Canvas widget creates its primitives once on layout/configure
    and updates ONLY `coords()` and `itemconfigure()` during animation frames
    (zero `delete("all")` / GDI text re-rasterization churn).
  - `SmoothScrollFrame` uses a single shared `<MouseWheel>` dispatcher per
    toplevel, cached `winfo_reqheight()` metrics, time-based exponential momentum,
    and pixel quantization.
  - `SettingsExpander` freezes its ancestor `SmoothScrollFrame` layout during
    its 160ms ease-out-expo slide so sibling cards never trigger scroll cascades.
"""

from __future__ import annotations

import math
import time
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
# Exact Geometric Rounded Rectangle Helper (Lean 16-vertex default)
# ---------------------------------------------------------------------------

def rounded_rect_points(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    steps: int = 4,
) -> list[float]:
    """Return polygon vertices for a geometrically exact rounded rectangle."""
    w = max(0.0, x2 - x1)
    h = max(0.0, y2 - y1)
    rad = max(0.0, min(r, w / 2.0, h / 2.0))
    if rad <= 0.1:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    pts: list[float] = []
    corners = (
        (x2 - rad, y1 + rad, -math.pi / 2.0, 0.0),
        (x2 - rad, y2 - rad, 0.0, math.pi / 2.0),
        (x1 + rad, y2 - rad, math.pi / 2.0, math.pi),
        (x1 + rad, y1 + rad, math.pi, 3.0 * math.pi / 2.0),
    )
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
    steps: int = 4,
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
# App Emblem (Vector geometric badge on Canvas)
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
        self._build_items()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            t = self._theme
            fill = t.amber if active else t.accent
            sheen = lerp_color(fill, "#FFFFFF", 0.22)
            self.itemconfigure(self._bg_id, fill=fill, outline=fill)
            self.itemconfigure(self._sheen_id, fill=sheen, outline=sheen)

    def _build_items(self) -> None:
        s = self._size
        t = self._theme
        fill = t.amber if self._active else t.accent
        self._bg_id = draw_rounded_rect(self, 1, 1, s - 1, s - 1, 8, fill=fill, outline=fill)
        self._sheen_id = draw_rounded_rect(self, 3, 2, s - 3, s * 0.42, 6, fill=lerp_color(fill, "#FFFFFF", 0.22))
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
# Status Pulse Dot (Retained-Mode, throttled 30 FPS ambient breath)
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

        c = size / 2.0
        self._ring_id = self.create_oval(c, c, c, c, fill=bg, outline="", state=tk.HIDDEN)
        self._core_id = self.create_oval(c - 3.2, c - 3.2, c + 3.2, c + 3.2, fill=self._color, outline="")

        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key)

    def set_state(self, color: str, pulse: bool = False) -> None:
        self._color = color
        if pulse and not self._pulsing:
            self._pulsing = True
            self._animator.loop(
                self._key,
                self._on_tick,
                respect_reduced_motion=True,
                min_interval_s=0.032,  # 30 FPS calm breathing loop
            )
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
        c = self._size / 2.0
        self.itemconfigure(self._core_id, fill=self._color)
        if self._pulsing:
            wave = 0.5 + 0.5 * math.sin(self._phase * (2.0 * math.pi / 2.4))
            ring_r = lerp(3.4, self._size / 2.0 - 0.6, wave)
            ring_color = lerp_color(self._parent_bg, self._color, lerp(0.45, 0.12, wave))
            self.coords(self._ring_id, c - ring_r, c - ring_r, c + ring_r, c + ring_r)
            self.itemconfigure(self._ring_id, fill=ring_color, state=tk.NORMAL)
        else:
            self.itemconfigure(self._ring_id, state=tk.HIDDEN)


# ---------------------------------------------------------------------------
# RoundedButton (Retained-Mode Smooth Fade + Indeterminate Loading Bar)
# ---------------------------------------------------------------------------

class RoundedButton(tk.Canvas):
    """Tactile WinUI 3 rounded button with retained-mode hover/press fade & loader."""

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

        self._layout_size: tuple[int, int] = (0, 0)
        self._bg_id: Optional[int] = None
        self._ind_id: Optional[int] = None
        self._icon_id: Optional[int] = None
        self._text_id: Optional[int] = None
        self._load_id: Optional[int] = None
        self._base_cy = height / 2.0
        self._icon_x = 0.0
        self._text_x = 0.0
        self._last_visual: tuple[str, str, str, float] = ("", "", "", -1.0)

        self._anim_hover_key = f"btn_hover_{id(self)}"
        self._anim_press_key = f"btn_press_{id(self)}"
        self._anim_load_key = f"btn_load_{id(self)}"

        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Return>", lambda _e: self._invoke())
        self.bind("<space>", lambda _e: self._invoke())
        self.bind("<Destroy>", self._on_destroy)
        self._rebuild_geometry()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._anim_hover_key)
        self._animator.cancel(self._anim_press_key)
        self._animator.cancel(self._anim_load_key)

    def _on_configure(self, _e: tk.Event) -> None:
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        h = max(self.winfo_height(), int(float(self.cget("height"))))
        if (w, h) != self._layout_size:
            self._rebuild_geometry()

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
        layout_dirty = False
        if text is not None and text != self._text:
            self._text = text
            layout_dirty = True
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
        if icon is not None and icon != self._icon:
            self._icon = icon
            layout_dirty = True
        if left_indicator != self._left_indicator:
            self._left_indicator = left_indicator
            layout_dirty = True

        self._last_visual = ("", "", "", -1.0)
        if layout_dirty:
            self._rebuild_geometry()
        else:
            self._update_visuals()

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        if self._disabled:
            self._hover_t = 0.0
            self._press_t = 0.0
            self._animator.cancel(self._anim_hover_key)
            self._animator.cancel(self._anim_press_key)
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._last_visual = ("", "", "", -1.0)
        self._update_visuals()

    def set_loading(self, active: bool) -> None:
        if active == self._loading:
            return
        self._loading = active
        if active:
            self._load_phase = 0.0
            self._animator.loop(self._anim_load_key, self._tick_loading, respect_reduced_motion=False)
        else:
            self._animator.cancel(self._anim_load_key)
        self._last_visual = ("", "", "", -1.0)
        self._update_visuals()

    def _tick_loading(self, elapsed: float) -> bool:
        if not self.winfo_exists() or not self._loading:
            return False
        self._load_phase = (elapsed * 0.95) % 1.0
        self._update_loading_bar()
        return True

    def _animate_hover(self, target: float, duration_ms: int = 125) -> None:
        start = self._hover_t
        if abs(target - start) < 0.005:
            self._hover_t = target
            self._update_visuals()
            return

        def frame(t: float) -> None:
            self._hover_t = lerp(start, target, t)
            self._update_visuals()

        self._animator.animate(self._anim_hover_key, duration_ms, frame, ease_out_cubic)

    def _animate_press(self, target: float, duration_ms: int = 75) -> None:
        start = self._press_t
        if abs(target - start) < 0.005:
            self._press_t = target
            self._update_visuals()
            return

        def frame(t: float) -> None:
            self._press_t = lerp(start, target, t)
            self._update_visuals()

        self._animator.animate(self._anim_press_key, duration_ms, frame, ease_out_cubic)

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._update_visuals()

    def _on_enter(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._animate_hover(1.0, 120)

    def _on_leave(self, _e: tk.Event) -> None:
        self._animate_hover(0.0, 145)
        self._animate_press(0.0, 85)

    def _on_press(self, _e: tk.Event) -> None:
        if not self._disabled:
            self._animate_press(1.0, 65)

    def _on_release(self, e: tk.Event) -> None:
        self._animate_press(0.0, 100)
        if self._disabled:
            return
        w, h = self.winfo_width(), self.winfo_height()
        if 0 <= e.x <= w and 0 <= e.y <= h:
            self._invoke()

    def _invoke(self) -> None:
        if not self._disabled and self._command:
            self._command()

    def _rebuild_geometry(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        h = max(self.winfo_height(), int(float(self.cget("height"))))
        self._layout_size = (w, h)
        if w < 4 or h < 4:
            self._bg_id = None
            return

        self._bg_id = draw_rounded_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=self._bg_color, outline=self._bg_color, width=1)

        if self._left_indicator:
            bar_h = max(14, h - 22)
            y0 = (h - bar_h) / 2.0
            self._ind_id = draw_rounded_rect(self, 3, y0, 6.2, y0 + bar_h, 1.6, fill=self._left_indicator)
        else:
            self._ind_id = None

        self._base_cy = h / 2.0
        use_icon = bool(self._icon and self._icon_font)
        if self._align == "left":
            x = 16.0
            if use_icon:
                self._icon_x = x + 6.0
                self._icon_id = self.create_text(self._icon_x, self._base_cy, text=self._icon, fill=self._fg_color, font=self._icon_font, anchor="w")
                x += 26.0
            else:
                self._icon_id = None
            self._text_x = x
            self._text_id = self.create_text(self._text_x, self._base_cy, text=self._text, fill=self._fg_color, font=self._font, anchor="w")
        else:
            if use_icon:
                text_px = max(24, len(self._text) * 6.8)
                total = 22.0 + text_px
                start_x = max(12.0, (w - total) / 2.0)
                self._icon_x = start_x + 7.0
                self._text_x = start_x + 22.0
                self._icon_id = self.create_text(self._icon_x, self._base_cy, text=self._icon, fill=self._fg_color, font=self._icon_font, anchor="center")
                self._text_id = self.create_text(self._text_x, self._base_cy, text=self._text, fill=self._fg_color, font=self._font, anchor="w")
            else:
                self._icon_id = None
                self._text_x = w / 2.0
                self._text_id = self.create_text(self._text_x, self._base_cy, text=self._text, fill=self._fg_color, font=self._font)

        self._load_id = self.create_rectangle(3, h - 4, 3, h - 1.5, fill=self._theme.accent, outline="", state=tk.HIDDEN)
        self._last_visual = ("", "", "", -1.0)
        self._update_visuals()

    def _update_visuals(self) -> None:
        if self._bg_id is None:
            return
        t = self._theme
        if self._disabled:
            fill = t.bg_card_hover if self._loading else lerp_color(t.bg_mica, t.bg_control, 0.55)
            fg = t.ink_secondary if self._loading else t.ink_disabled
            outline = t.border_card
            y_off = 0.0
        else:
            base = lerp_color(self._bg_color, self._hover_color, self._hover_t)
            fill = lerp_color(base, self._pressed_color, self._press_t)
            fg = self._fg_color
            outline = t.border_focus if self._focused else (self._border_color or fill)
            y_off = 0.6 if self._press_t > 0.4 else 0.0

        sig = (fill, outline, fg, y_off)
        if sig != self._last_visual:
            self._last_visual = sig
            self.itemconfigure(self._bg_id, fill=fill, outline=outline)
            if self._ind_id is not None:
                self.itemconfigure(self._ind_id, state=tk.HIDDEN if self._disabled else tk.NORMAL)
            cy = self._base_cy + y_off
            if self._icon_id is not None:
                self.itemconfigure(self._icon_id, fill=fg)
                self.coords(self._icon_id, self._icon_x, cy)
            if self._text_id is not None:
                self.itemconfigure(self._text_id, fill=fg)
                self.coords(self._text_id, self._text_x, cy)

        self._update_loading_bar()

    def _update_loading_bar(self) -> None:
        if self._load_id is None:
            return
        if not self._loading:
            self.itemconfigure(self._load_id, state=tk.HIDDEN)
            return
        w, h = self._layout_size
        seg_w = max(40.0, w * 0.36)
        sx = -seg_w + (w + seg_w) * ease_out_cubic(self._load_phase)
        cx1 = max(3.0, sx)
        cx2 = min(w - 3.0, sx + seg_w)
        if cx2 > cx1 + 2:
            self.coords(self._load_id, cx1, h - 4.0, cx2, h - 1.5)
            self.itemconfigure(self._load_id, fill=self._theme.accent, state=tk.NORMAL)
        else:
            self.itemconfigure(self._load_id, state=tk.HIDDEN)


# ---------------------------------------------------------------------------
# ToggleSwitch (Retained-Mode Spring Glide + Hover Expand + Press Stretch)
# ---------------------------------------------------------------------------

class ToggleSwitch(tk.Canvas):
    """Authentic WinUI 3 pill toggle switch with retained-mode thumb glide."""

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

        # Persistent items (never destroyed during animation)
        self._track_id = draw_rounded_rect(self, 1, 1, 43, 21, 10, fill=theme.bg_input, outline=theme.ink_muted, width=1.1, steps=4)
        self._thumb_id = self.create_oval(5, 5, 17, 17, fill=theme.ink_secondary, outline="")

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
            175,
            frame,
            easing=lambda u: ease_out_back(u, overshoot=0.9),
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

        self._animator.animate(self._key_hover, 105, frame, ease_out_cubic)
        if not hovered and self._pressed:
            self._set_press(False)

    def _set_press(self, pressed: bool) -> None:
        self._pressed = pressed
        start = self._press_t
        target = 1.0 if pressed else 0.0

        def frame(t: float) -> None:
            self._press_t = lerp(start, target, t)
            self._redraw()

        self._animator.animate(self._key_press, 75, frame, ease_out_cubic)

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
        t = self._theme
        p = clamp01(self._pos)

        off_fill = lerp_color(t.bg_input, t.bg_control_hover, self._hover_t * 0.55)
        on_fill = lerp_color(t.accent, t.accent_hover, self._hover_t)
        off_outline = t.ink_muted if t.is_dark else "#858585"

        if self._disabled:
            track_fill = lerp_color(t.bg_input, t.bg_track, p)
            track_outline = t.border_control
            thumb_fill = t.ink_disabled
        else:
            track_fill = lerp_color(off_fill, on_fill, p)
            track_outline = t.border_focus if self._focused else lerp_color(off_outline, on_fill, p)
            off_thumb = lerp_color(t.ink_secondary, t.ink_primary, self._hover_t)
            thumb_fill = lerp_color(off_thumb, t.ink_on_accent, p)

        self.itemconfigure(self._track_id, fill=track_fill, outline=track_outline)

        cx = lerp(11.0, 33.0, self._pos)
        r = lerp(6.0, 7.0, self._hover_t)
        stretch = 2.6 * self._press_t
        tx1 = max(3.5, cx - r - stretch)
        tx2 = min(40.5, cx + r + stretch)
        self.coords(self._thumb_id, tx1, 11.0 - r, tx2, 11.0 + r)
        self.itemconfigure(self._thumb_id, fill=thumb_fill)


# ---------------------------------------------------------------------------
# ThermalHorizonBar (Retained-Mode Smooth Animated Thermal Gauge)
# ---------------------------------------------------------------------------

class ThermalHorizonBar(tk.Canvas):
    """
    Precision horizontal thermal gauge (25 °C -> 90 °C) with retained-mode
    300ms animated bar travel and smooth color morphing across Sage / Amber / Coral.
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
        self._width = 0

        self._lbl_left: Optional[int] = None
        self._lbl_right: Optional[int] = None
        self._track_id: Optional[int] = None
        self._fill_id: Optional[int] = None
        self._sheen_id: Optional[int] = None
        self._tick_line: Optional[int] = None
        self._tick_tri: Optional[int] = None

        self.bind("<Configure>", self._on_configure)
        self.bind("<Destroy>", lambda _e: self._animator.cancel(self._key))
        self._rebuild_geometry()

    def _on_configure(self, _e: tk.Event) -> None:
        w = max(self.winfo_width(), 240)
        if w != self._width:
            if self._lbl_left is None:
                self._rebuild_geometry()
            else:
                self._resize_geometry(w)

    def _resize_geometry(self, w: int) -> None:
        self._width = w
        bar_y1, bar_y2 = 24, 34
        if self._lbl_right is not None:
            self.coords(self._lbl_right, w, 9)
        if self._track_id is not None:
            self.coords(self._track_id, *rounded_rect_points(0, bar_y1, w, bar_y2, 5, steps=3))
        self._update_labels_and_tick()
        self._update_bar()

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
        self._update_labels_and_tick()

        target_ratio = 0.0 if temp_c is None else max(0.03, min(1.0, (temp_c - 25.0) / 65.0))
        target_color = self._target_color(temp_c)

        start_ratio = self._anim_ratio
        start_color = self._anim_color

        if abs(target_ratio - start_ratio) < 0.004 and target_color == start_color:
            self._anim_ratio = target_ratio
            self._anim_color = target_color
            self._update_bar()
            return

        def frame(t: float) -> None:
            self._anim_ratio = lerp(start_ratio, target_ratio, t)
            self._anim_color = lerp_color(start_color, target_color, t)
            self._update_bar()

        self._animator.animate(self._key, 300, frame, ease_out_cubic)

    def _rebuild_geometry(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 240)
        self._width = w
        t = self._theme
        bar_y1, bar_y2 = 24, 34

        self._lbl_left = self.create_text(0, 9, text="", fill=t.ink_secondary, font=self._fonts.f_body(9, "bold"), anchor="w")
        self._lbl_right = self.create_text(w, 9, text="", fill=t.ink_muted, font=self._fonts.f_body(9), anchor="e")
        self._track_id = draw_rounded_rect(self, 0, bar_y1, w, bar_y2, 5, fill=t.bg_track, outline=t.border_card, width=1, steps=3)
        self._fill_id = self.create_rectangle(1, bar_y1 + 1, 1, bar_y2 - 1, fill=self._anim_color, outline="", state=tk.HIDDEN)
        self._sheen_id = self.create_rectangle(3, bar_y1 + 2, 3, bar_y1 + 4.5, fill=t.ink_primary, outline="", state=tk.HIDDEN)
        self._tick_line = self.create_line(0, bar_y1 - 3, 0, bar_y2 + 3, fill=t.ink_primary, width=1.6)
        self._tick_tri = self.create_polygon([0, 0, 0, 0, 0, 0], fill=t.ink_primary, outline="")

        self._update_labels_and_tick()
        self._update_bar()

    def _update_labels_and_tick(self) -> None:
        if self._lbl_left is None:
            return
        if self._temp_c is not None:
            left_txt = f"Nhiệt độ GPU: {self._temp_c} °C"
            if self._power_w is not None:
                left_txt += f"   ({self._power_w:.1f} W)"
        else:
            left_txt = "Đang đọc cảm biến nhiệt độ GPU..."

        self.itemconfigure(self._lbl_left, text=left_txt)
        self.itemconfigure(self._lbl_right, text=f"Ngưỡng cảnh báo {self._threshold_c} °C")

        w = self._width
        bar_y1, bar_y2 = 24, 34
        t_ratio = max(0.05, min(0.98, (self._threshold_c - 25.0) / 65.0))
        tx = w * t_ratio
        self.coords(self._tick_line, tx, bar_y1 - 3, tx, bar_y2 + 3)
        self.coords(self._tick_tri, tx - 3.5, bar_y1 - 5.5, tx + 3.5, bar_y1 - 5.5, tx, bar_y1 - 1.5)

    def _update_bar(self) -> None:
        if self._fill_id is None:
            return
        w = self._width
        bar_y1, bar_y2 = 24, 34
        if self._anim_ratio <= 0.005:
            self.itemconfigure(self._fill_id, state=tk.HIDDEN)
            self.itemconfigure(self._sheen_id, state=tk.HIDDEN)
            return

        fill_w = min(w - 1, max(8.0, w * self._anim_ratio))
        self.coords(self._fill_id, 1, bar_y1 + 1, fill_w, bar_y2 - 1)
        self.itemconfigure(self._fill_id, fill=self._anim_color, state=tk.NORMAL)

        if fill_w > 16:
            sheen = lerp_color(self._anim_color, "#FFFFFF", 0.25)
            self.coords(self._sheen_id, 3, bar_y1 + 2, fill_w - 2, bar_y1 + 4.5)
            self.itemconfigure(self._sheen_id, fill=sheen, state=tk.NORMAL)
        else:
            self.itemconfigure(self._sheen_id, state=tk.HIDDEN)


# ---------------------------------------------------------------------------
# FluentNavigationRail (Retained-Mode WinUI 3 NavView + Sliding Accent Pill)
# ---------------------------------------------------------------------------

class FluentNavigationRail(tk.Canvas):
    """Windows 11 Settings NavigationView item list with retained-mode sliding pill."""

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

        self._ind_y = self._item_cy(0)
        self._ind_h = 16.0
        self._focused = False
        self._width = 0

        self._bg_ids: dict[str, int] = {}
        self._icon_ids: dict[str, Optional[int]] = {}
        self._label_ids: dict[str, int] = {}
        self._badge_ids: dict[str, int] = {}
        self._focus_id: Optional[int] = None
        self._ind_id: Optional[int] = None

        self._key_ind = f"nav_ind_{id(self)}"
        self.bind("<Configure>", self._on_configure)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Up>", lambda _e: self._step(-1))
        self.bind("<Down>", lambda _e: self._step(1))
        self.bind("<Destroy>", self._on_destroy)
        self._rebuild_geometry()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_ind)
        self._animator.cancel_prefix(f"nav_h_{id(self)}_")

    def _on_configure(self, _e: tk.Event) -> None:
        w = max(self.winfo_width(), 180)
        if w != self._width:
            self._rebuild_geometry()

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
        if key in self._badge_ids:
            if text:
                self.itemconfigure(self._badge_ids[key], text=text, fill=color, state=tk.NORMAL)
            else:
                self.itemconfigure(self._badge_ids[key], state=tk.HIDDEN)

    def select(self, key: str, animate: bool = True) -> None:
        if not any(k == key for k, _, _ in self._items):
            return
        self._selected_key = key
        target_y = self._item_cy(self._index_of(key))
        start_y = self._ind_y

        self._update_items()
        if not animate or abs(target_y - start_y) < 0.5:
            self._animator.cancel(self._key_ind)
            self._ind_y = target_y
            self._ind_h = 16.0
            self._update_indicator()
            return

        travel = abs(target_y - start_y)

        def frame(t: float) -> None:
            self._ind_y = lerp(start_y, target_y, t)
            stretch = math.sin(clamp01(t) * math.pi) * min(16.0, travel * 0.25)
            self._ind_h = 16.0 + stretch
            self._update_indicator()

        self._animator.animate(self._key_ind, 210, frame, ease_out_expo)

    def _animate_item_hover(self, key: str, target: float) -> None:
        start = self._hover_t.get(key, 0.0)
        anim_key = f"nav_h_{id(self)}_{key}"

        def frame(t: float) -> None:
            self._hover_t[key] = lerp(start, target, t)
            self._update_item(key)

        self._animator.animate(anim_key, 115, frame, ease_out_cubic)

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
        self._update_items()

    def _rebuild_geometry(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 180)
        self._width = w
        t = self._theme

        self._bg_ids.clear()
        self._icon_ids.clear()
        self._label_ids.clear()
        self._badge_ids.clear()

        for i, (key, icon, label) in enumerate(self._items):
            y1 = self._item_top(i) + 1
            y2 = y1 + self.ITEM_H - 2
            cy = (y1 + y2) / 2.0

            self._bg_ids[key] = draw_rounded_rect(self, 2, y1, w - 2, y2, 6, fill=t.bg_mica, outline=t.bg_mica, width=1, steps=3)
            if self._fonts.icon:
                self._icon_ids[key] = self.create_text(22, cy, text=icon, fill=t.ink_secondary, font=self._fonts.f_icon(12), anchor="center")
                text_x = 42
            else:
                self._icon_ids[key] = None
                text_x = 18

            self._label_ids[key] = self.create_text(text_x, cy, text=label, fill=t.ink_secondary, font=self._fonts.f_body(9), anchor="w")
            badge = self._badges.get(key)
            self._badge_ids[key] = self.create_text(
                w - 14, cy,
                text=badge[0] if badge else "",
                fill=badge[1] if badge else t.accent,
                font=self._fonts.f_body(8, "bold"),
                anchor="e",
                state=tk.NORMAL if badge else tk.HIDDEN,
            )

        self._ind_id = draw_rounded_rect(self, 2.5, self._ind_y - 8, 5.8, self._ind_y + 8, 1.6, fill=t.accent, steps=2)
        self._update_items()
        self._update_indicator()

    def _update_item(self, key: str) -> None:
        if key not in self._bg_ids:
            return
        t = self._theme
        is_sel = key == self._selected_key
        ht = self._hover_t.get(key, 0.0)

        if is_sel:
            bg_fill = lerp_color(t.bg_nav_selected, t.bg_card_hover, ht * 0.45)
            outline = t.border_focus if self._focused else bg_fill
        elif ht > 0.01:
            bg_fill = lerp_color(t.bg_mica, t.bg_nav_hover, ht)
            outline = bg_fill
        else:
            bg_fill = t.bg_mica
            outline = t.bg_mica

        fg = t.ink_primary if is_sel else lerp_color(t.ink_secondary, t.ink_primary, ht)
        icon_color = t.accent if is_sel else fg

        self.itemconfigure(self._bg_ids[key], fill=bg_fill, outline=outline)
        if self._icon_ids.get(key) is not None:
            self.itemconfigure(self._icon_ids[key], fill=icon_color)
        self.itemconfigure(
            self._label_ids[key],
            fill=fg,
            font=self._fonts.f_body(9, "bold" if is_sel else "normal"),
        )

    def _update_items(self) -> None:
        for key, _, _ in self._items:
            self._update_item(key)

    def _update_indicator(self) -> None:
        if self._ind_id is None:
            return
        hy = self._ind_h / 2.0
        pts = rounded_rect_points(2.5, self._ind_y - hy, 5.8, self._ind_y + hy, 1.6, steps=2)
        self.coords(self._ind_id, *pts)


# ---------------------------------------------------------------------------
# FluentPageHeader (Retained-Mode Smooth Page Entrance Title + Accent Bar)
# ---------------------------------------------------------------------------

class FluentPageHeader(tk.Canvas):
    """Single-Canvas page header with crisp 60 FPS title glide + fade entrance."""

    def __init__(
        self,
        parent: tk.Widget,
        title: str,
        subtitle: str = "",
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        animator: Optional[AnimationEngine] = None,
    ) -> None:
        h = 58 if subtitle else 38
        super().__init__(parent, height=h, bg=theme.bg_stage, highlightthickness=0, bd=0)
        self._title = title
        self._subtitle = subtitle
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._animator = _get_animator(self, animator)
        self._key = f"hdr_{id(self)}"
        self._has_sub = bool(subtitle)

        self._title_id = self.create_text(0, 17, text=title, fill=theme.ink_primary, font=self._fonts.f_display(22, "bold"), anchor="w")
        self._sub_id = (
            self.create_text(0, 44, text=subtitle, fill=theme.ink_muted, font=self._fonts.f_body(9), anchor="w")
            if self._has_sub
            else None
        )
        self._bar_id = self.create_rectangle(0, h - 2, 0, h, fill=theme.accent, outline="", state=tk.HIDDEN)
        self.bind("<Destroy>", lambda _e: self._animator.cancel(self._key))

    def play_entrance(self) -> None:
        t = self._theme
        h = 58 if self._has_sub else 38

        def frame(p: float) -> None:
            y_off = lerp(9.0, 0.0, p)
            self.coords(self._title_id, 0, 17.0 + y_off)
            self.itemconfigure(self._title_id, fill=lerp_color(t.bg_stage, t.ink_primary, p))
            if self._sub_id is not None:
                self.coords(self._sub_id, 0, 44.0 + y_off * 0.75)
                self.itemconfigure(self._sub_id, fill=lerp_color(t.bg_stage, t.ink_muted, clamp01((p - 0.12) / 0.88)))
            # Brief subtle accent hairline sweep
            if p < 0.98:
                bw = lerp(0.0, 52.0, math.sin(clamp01(p) * math.pi))
                self.coords(self._bar_id, 0, h - 2, bw, h)
                self.itemconfigure(self._bar_id, state=tk.NORMAL if bw > 1.5 else tk.HIDDEN)
            else:
                self.itemconfigure(self._bar_id, state=tk.HIDDEN)

        self._animator.animate(self._key, 190, frame, ease_out_expo)


# ---------------------------------------------------------------------------
# FluentSlider (Retained-Mode WinUI 3 Horizontal Slider)
# ---------------------------------------------------------------------------

class FluentSlider(tk.Canvas):
    """Smooth WinUI 3 horizontal slider with retained-mode thumb dot animation."""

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
        self._dot_scale = 0.0
        self._press_t = 0.0
        self._width = 0

        self._key_pos = f"sl_pos_{id(self)}"
        self._key_dot = f"sl_dot_{id(self)}"
        self._key_prs = f"sl_prs_{id(self)}"

        self._track_id: Optional[int] = None
        self._fill_id: Optional[int] = None
        self._thumb_outer: Optional[int] = None
        self._thumb_inner: Optional[int] = None

        self.bind("<Configure>", self._on_configure)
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
        self._rebuild_geometry()

    def _on_destroy(self, _e: tk.Event) -> None:
        self._animator.cancel(self._key_pos)
        self._animator.cancel(self._key_dot)
        self._animator.cancel(self._key_prs)
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass

    def _on_configure(self, _e: tk.Event) -> None:
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        if w != self._width:
            self._rebuild_geometry()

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
        w = self._width or max(self.winfo_width(), int(float(self.cget("width"))))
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
        self._update_visuals()

    def _on_var_write(self, *_: Any) -> None:
        if self._dragging:
            return
        target = self._val_to_ratio(self._safe_val())
        start = self._pos
        if abs(target - start) < 0.002:
            self._pos = target
            self._update_visuals()
            return

        def frame(t: float) -> None:
            self._pos = lerp(start, target, t)
            self._update_visuals()

        self._animator.animate(self._key_pos, 130, frame, ease_out_cubic)

    def _set_hover(self, hovered: bool) -> None:
        if self._disabled and hovered:
            return
        self._hovered = hovered
        start = self._dot_scale
        target = 1.0 if hovered else 0.0
        self._animator.animate(
            self._key_dot,
            110,
            lambda t: (setattr(self, "_dot_scale", lerp(start, target, t)), self._update_visuals()),
            ease_out_cubic,
        )

    def _set_press(self, pressed: bool) -> None:
        self._pressed = pressed
        start = self._press_t
        target = 1.0 if pressed else 0.0
        self._animator.animate(
            self._key_prs,
            80,
            lambda t: (setattr(self, "_press_t", lerp(start, target, t)), self._update_visuals()),
            ease_out_cubic,
        )

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._update_visuals()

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
                135,
                lambda t: (setattr(self, "_pos", lerp(start, target, t)), self._update_visuals()),
                ease_out_cubic,
            )
        if self._safe_val() != val:
            self._var.set(val)
        if self._command:
            self._command(val)
        self._update_visuals()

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

    def _rebuild_geometry(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        self._width = w
        cy = 14.0
        pad = 11.0
        t = self._theme
        self._track_id = draw_rounded_rect(self, pad, cy - 2.0, w - pad, cy + 2.0, 2.0, fill=t.bg_track, steps=2)
        self._fill_id = self.create_rectangle(pad, cy - 2.0, pad, cy + 2.0, fill=t.accent, outline="")
        self._thumb_outer = self.create_oval(0, 0, 0, 0, fill=t.bg_control_hover, outline=t.border_control, width=1.1)
        self._thumb_inner = self.create_oval(0, 0, 0, 0, fill=t.accent, outline="")
        self._update_visuals()

    def _update_visuals(self) -> None:
        if self._thumb_outer is None:
            return
        w = self._width
        cy = 14.0
        pad = 11.0
        track_w = max(10.0, w - 2.0 * pad)
        tx = pad + track_w * clamp01(self._pos)
        t = self._theme

        fill_col = t.ink_disabled if self._disabled else (t.accent_hover if self._hovered else t.accent)
        if tx > pad + 1.0:
            self.coords(self._fill_id, pad, cy - 2.0, tx, cy + 2.0)
            self.itemconfigure(self._fill_id, fill=fill_col, state=tk.NORMAL)
        else:
            self.itemconfigure(self._fill_id, state=tk.HIDDEN)

        outer_r = 9.0
        inner_r = max(2.5, lerp(4.6, 6.2, self._dot_scale) - 1.2 * self._press_t)
        outer_fill = t.bg_control_hover if t.is_dark else "#FFFFFF"
        outer_outline = t.border_focus if self._focused else t.border_control

        self.coords(self._thumb_outer, tx - outer_r, cy - outer_r, tx + outer_r, cy + outer_r)
        self.itemconfigure(self._thumb_outer, fill=outer_fill, outline=outer_outline)
        self.coords(self._thumb_inner, tx - inner_r, cy - inner_r, tx + inner_r, cy + inner_r)
        self.itemconfigure(self._thumb_inner, fill=fill_col)


# ---------------------------------------------------------------------------
# SegmentedControl (Retained-Mode Smooth Gliding Pill Selector)
# ---------------------------------------------------------------------------

class SegmentedControl(tk.Canvas):
    """WinUI 3 pill segmented selector with retained-mode gliding active thumb."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.StringVar,
        options: list[tuple[str, str]],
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
        self._size: tuple[int, int] = (0, 0)

        self._outer_id: Optional[int] = None
        self._hover_id: Optional[int] = None
        self._pill_id: Optional[int] = None
        self._notch_id: Optional[int] = None
        self._label_ids: list[int] = []

        self.bind("<Configure>", self._on_configure)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Left>", lambda _e: self._step(-1))
        self.bind("<Right>", lambda _e: self._step(1))
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Destroy>", lambda _e: (self._animator.cancel(self._key_pill), self._remove_trace()))
        self._trace_id = self._var.trace_add("write", self._on_var_write)
        self._rebuild_geometry()

    def _on_configure(self, _e: tk.Event) -> None:
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        h = max(self.winfo_height(), self._height)
        if (w, h) != self._size:
            self._rebuild_geometry()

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
            self._update_visuals()
            return

        def frame(t: float) -> None:
            self._pill_idx = lerp(start, target, t)
            self._update_visuals()

        self._animator.animate(self._key_pill, 175, frame, ease_out_expo)

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        if self._disabled:
            self._hover_idx = -1
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._update_visuals()

    def _seg_width_actual(self) -> float:
        w = self._size[0] or max(self.winfo_width(), int(float(self.cget("width"))))
        return max(30.0, (w - 6.0) / max(1, len(self._items)))

    def _set_hover(self, idx: int) -> None:
        if self._hover_idx != idx:
            self._hover_idx = idx
            self._update_visuals()

    def _set_focus(self, focused: bool) -> None:
        self._focused = focused
        self._update_visuals()

    def _on_motion(self, e: tk.Event) -> None:
        if self._disabled:
            return
        sw = self._seg_width_actual()
        idx = int((e.x - 3.0) // sw)
        self._set_hover(idx if 0 <= idx < len(self._items) else -1)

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

    def _rebuild_geometry(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width"))))
        h = max(self.winfo_height(), self._height)
        self._size = (w, h)
        t = self._theme
        sw = (w - 6.0) / max(1, len(self._items))

        self._outer_id = draw_rounded_rect(self, 1, 1, w - 1, h - 1, 6, fill=t.bg_input, outline=t.border_card, width=1, steps=3)
        self._hover_id = draw_rounded_rect(self, 4, 3, 4 + sw - 2, h - 3, 4.5, fill=t.bg_nav_hover, steps=3)
        self.itemconfigure(self._hover_id, state=tk.HIDDEN)
        self._pill_id = draw_rounded_rect(self, 3, 3, 3 + sw, h - 3, 4.5, fill=t.bg_control_hover, outline=t.border_control, width=1, steps=3)
        self._notch_id = self.create_rectangle(0, h - 5.0, 0, h - 3.0, fill=t.accent, outline="")

        self._label_ids = []
        for i, (_, label) in enumerate(self._items):
            cx = 3.0 + i * sw + sw / 2.0
            lid = self.create_text(cx, h / 2.0 - 0.5, text=label, fill=t.ink_secondary, font=self._fonts.f_body(9))
            self._label_ids.append(lid)

        self._update_visuals()

    def _update_visuals(self) -> None:
        if self._outer_id is None:
            return
        w, h = self._size
        t = self._theme
        sw = (w - 6.0) / max(1, len(self._items))
        cur_idx = self._current_index()

        self.itemconfigure(self._outer_id, outline=t.border_focus if self._focused else t.border_card)

        if not self._disabled and 0 <= self._hover_idx < len(self._items) and self._hover_idx != cur_idx:
            hx1 = 3.0 + self._hover_idx * sw + 1
            self.coords(self._hover_id, *rounded_rect_points(hx1, 3, hx1 + sw - 2, h - 3, 4.5, steps=3))
            self.itemconfigure(self._hover_id, state=tk.NORMAL)
        else:
            self.itemconfigure(self._hover_id, state=tk.HIDDEN)

        px1 = 3.0 + self._pill_idx * sw
        px2 = px1 + sw
        pill_fill = t.bg_track if self._disabled else (t.bg_control_hover if t.is_dark else "#FFFFFF")
        pill_border = t.border_control if not self._disabled else t.border_card
        self.coords(self._pill_id, *rounded_rect_points(px1, 3, px2, h - 3, 4.5, steps=3))
        self.itemconfigure(self._pill_id, fill=pill_fill, outline=pill_border)

        if not self._disabled:
            nw = min(22.0, sw * 0.38)
            ncx = (px1 + px2) / 2.0
            self.coords(self._notch_id, ncx - nw / 2.0, h - 5.0, ncx + nw / 2.0, h - 3.0)
            self.itemconfigure(self._notch_id, fill=t.accent, state=tk.NORMAL)
        else:
            self.itemconfigure(self._notch_id, state=tk.HIDDEN)

        for i, lid in enumerate(self._label_ids):
            is_sel = i == cur_idx
            fg = t.ink_disabled if self._disabled else (t.ink_primary if is_sel else t.ink_secondary)
            self.itemconfigure(lid, fill=fg, font=self._fonts.f_body(9, "bold" if is_sel else "normal"))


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
        self.configure(bg=t.bg_input_focus)
        self.entry.configure(bg=t.bg_input_focus)
        self._accent_bar.configure(bg=t.accent)

    def _focus_out(self, _e: tk.Event) -> None:
        t = self._theme
        self.configure(bg=t.bg_input)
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

        self._lbl_title = tk.Label(text_box, text=title, font=self._fonts.f_body(9, "bold"), fg=theme.ink_primary, bg=bg, anchor="w")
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
# SmoothScrollFrame (Shared Wheel Dispatcher + Cached Metrics + Momentum)
# ---------------------------------------------------------------------------

_WHEEL_REGISTRY: dict[int, list["SmoothScrollFrame"]] = {}


def _shared_wheel_dispatch(e: tk.Event) -> None:
    try:
        top = e.widget.winfo_toplevel()
    except Exception:
        return
    frames = _WHEEL_REGISTRY.get(id(top))
    if not frames:
        return
    for sf in list(frames):
        try:
            if not sf.winfo_exists() or not sf.winfo_viewable():
                continue
        except tk.TclError:
            continue
        if sf._is_descendant(e.widget):
            sf._handle_wheel(e)
            return


class SmoothScrollFrame(tk.Frame):
    """Scrollable viewport with time-based momentum scroll and retained-mode bar."""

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
        self._sb_thumb_id = draw_rounded_rect(self._sb_canvas, 5, 2, 8.5, 30, 1.7, fill=theme.border_control, steps=2)
        self._sb_canvas.itemconfigure(self._sb_thumb_id, state=tk.HIDDEN)

        self.content = tk.Frame(self.canvas, bg=theme.bg_stage)
        self._win_id = self.canvas.create_window((0, 0), window=self.content, anchor="nw")

        self._content_h = 1
        self._view_h = 1
        self._applied_width = 0
        self._pending_width: Optional[int] = None
        self._resize_after_id: Optional[str] = None
        self._sync_next_resize = False
        self._sb_h = 0
        self._layout_frozen = False
        self._metrics_pending = False

        self._current_px = 0.0
        self._target_px = 0.0
        self._last_drawn_px = -1
        self._last_tick_time = 0.0

        self._sb_hover_t = 0.0
        self._sb_dragging = False
        self._drag_offset = 0.0
        self._key_scroll = f"scroll_{id(self)}"
        self._key_sb = f"sb_{id(self)}"

        self.content.bind("<Configure>", lambda _e: self._schedule_metrics())
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self._sb_canvas.bind("<Configure>", self._on_sb_configure)
        self._sb_canvas.bind("<Enter>", lambda _e: self._anim_sb_hover(1.0))
        self._sb_canvas.bind("<Leave>", lambda _e: self._anim_sb_hover(0.0))
        self._sb_canvas.bind("<ButtonPress-1>", self._on_sb_press)
        self._sb_canvas.bind("<B1-Motion>", self._on_sb_drag)
        self._sb_canvas.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_sb_dragging", False))

        # Register single shared <MouseWheel> dispatcher per toplevel (no leaks!)
        top = self.winfo_toplevel()
        top_id = id(top)
        self._top_id = top_id
        if top_id not in _WHEEL_REGISTRY:
            _WHEEL_REGISTRY[top_id] = []
            top.bind_all("<MouseWheel>", _shared_wheel_dispatch, add="+")
        _WHEEL_REGISTRY[top_id].append(self)

        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, _e: tk.Event) -> None:
        if self._resize_after_id is not None:
            try:
                self.after_cancel(self._resize_after_id)
            except tk.TclError:
                pass
            self._resize_after_id = None
        self._animator.cancel(self._key_scroll)
        self._animator.cancel(self._key_sb)
        lst = _WHEEL_REGISTRY.get(self._top_id)
        if lst and self in lst:
            lst.remove(self)

    def set_layout_frozen(self, frozen: bool) -> None:
        """Pause scrollregion recalculations while a child expander animates."""
        self._layout_frozen = frozen
        if not frozen:
            self._sync_metrics()

    def _schedule_metrics(self) -> None:
        if self._layout_frozen or self._metrics_pending:
            return
        self._metrics_pending = True
        try:
            self.after_idle(self._sync_metrics)
        except tk.TclError:
            self._metrics_pending = False

    def _sync_metrics(self) -> None:
        self._metrics_pending = False
        if self._layout_frozen:
            return
        try:
            if not self.winfo_exists():
                return
            ch = max(1, int(self.content.winfo_reqheight()))
            vh = max(1, int(self.canvas.winfo_height()))
            if ch != self._content_h or vh != self._view_h:
                self._content_h = ch
                self._view_h = vh
                self.canvas.configure(scrollregion=(0, 0, max(1, int(self.canvas.winfo_width())), ch))
                max_px = self._max_px()
                if self._target_px > max_px:
                    self._target_px = max_px
                if self._current_px > max_px:
                    self._current_px = max_px
                    self.canvas.yview_moveto(self._current_px / self._content_h)
            self._draw_scrollbar()
        except tk.TclError:
            pass

    def prepare_immediate_resize(self) -> None:
        """Apply the very next canvas width change immediately (skip inner debounce)."""
        self._sync_next_resize = True

    def _apply_content_width(self, width: int) -> None:
        self._applied_width = width
        self._pending_width = None
        self.canvas.itemconfigure(self._win_id, width=width)

    def _flush_pending_width(self) -> None:
        self._resize_after_id = None
        if self._pending_width is None:
            return
        try:
            if not self.winfo_exists():
                return
            if self._pending_width != self._applied_width:
                self._apply_content_width(self._pending_width)
                self._schedule_metrics()
        except tk.TclError:
            pass

    def _on_sb_configure(self, e: tk.Event) -> None:
        h = max(1, int(e.height))
        if h != self._sb_h:
            self._sb_h = h
            self._schedule_metrics()

    def _on_canvas_configure(self, e: tk.Event) -> None:
        try:
            self._view_h = max(1, e.height)
            new_w = max(100, int(e.width))
            if new_w != self._applied_width:
                if self._applied_width == 0 or not self.winfo_viewable() or self._sync_next_resize:
                    self._sync_next_resize = False
                    if self._resize_after_id is not None:
                        try:
                            self.after_cancel(self._resize_after_id)
                        except tk.TclError:
                            pass
                        self._resize_after_id = None
                    self._apply_content_width(new_w)
                else:
                    self._pending_width = new_w
                    if self._resize_after_id is not None:
                        try:
                            self.after_cancel(self._resize_after_id)
                        except tk.TclError:
                            pass
                    self._resize_after_id = self.after(85, self._flush_pending_width)
            self._schedule_metrics()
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

    def _max_px(self) -> float:
        return max(0.0, float(self._content_h - self._view_h))

    def _handle_wheel(self, e: tk.Event) -> None:
        max_px = self._max_px()
        if max_px <= 1.0:
            return
        impulse = (-e.delta / 120.0) * 112.0
        self._target_px = max(0.0, min(max_px, self._target_px + impulse))
        self._start_momentum()

    def _start_momentum(self) -> None:
        if not self._animator.is_running(self._key_scroll):
            self._current_px = self.canvas.yview()[0] * self._content_h
            self._last_tick_time = time.perf_counter()
            if self._animator.reduced_motion or not self.winfo_viewable():
                self._current_px = self._target_px
                self._apply_scroll_px(self._current_px)
                return
            self._animator.loop(self._key_scroll, self._tick_scroll, respect_reduced_motion=True)

    def _apply_scroll_px(self, px: float) -> None:
        qpx = int(round(px))
        if qpx == self._last_drawn_px:
            return
        self._last_drawn_px = qpx
        frac = 0.0 if self._content_h <= 1 else max(0.0, min(1.0, qpx / float(self._content_h)))
        self.canvas.yview_moveto(frac)
        self._draw_scrollbar()

    def _tick_scroll(self, _elapsed: float) -> bool:
        if not self.winfo_exists():
            return False
        now = time.perf_counter()
        dt = min(0.05, max(0.001, now - self._last_tick_time))
        self._last_tick_time = now

        diff = self._target_px - self._current_px
        if abs(diff) < 0.75:
            self._current_px = self._target_px
            self._apply_scroll_px(self._current_px)
            return False

        # Frame-rate-independent exponential smoothing
        alpha = 1.0 - math.exp(-16.5 * dt)
        self._current_px += diff * alpha
        self._apply_scroll_px(self._current_px)
        return True

    def scroll_to_top(self, animate: bool = True) -> None:
        self._target_px = 0.0
        if animate:
            self._start_momentum()
        else:
            self._animator.cancel(self._key_scroll)
            self._current_px = 0.0
            self._last_drawn_px = 0
            self.canvas.yview_moveto(0.0)
            self._draw_scrollbar()

    def _anim_sb_hover(self, target: float) -> None:
        start = self._sb_hover_t
        self._animator.animate(
            self._key_sb,
            120,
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
        max_px = self._max_px()
        pos_frac = max(0.0, min(max_px / max(1.0, float(self._content_h)), (e.y / h) - self._drag_offset))
        px = pos_frac * self._content_h
        self._current_px = px
        self._target_px = px
        self._apply_scroll_px(px)

    def _draw_scrollbar(self) -> None:
        lo, hi = self.canvas.yview()
        if hi - lo >= 0.995:
            self._sb_canvas.itemconfigure(self._sb_thumb_id, state=tk.HIDDEN)
            return
        h = max(20.0, float(self._sb_canvas.winfo_height()))
        y1 = max(2.0, lo * h)
        y2 = min(h - 2.0, max(y1 + 28.0, hi * h))
        thick = lerp(3.4, 6.2, self._sb_hover_t)
        x2 = 8.5
        x1 = x2 - thick
        col = lerp_color(self._theme.border_control, self._theme.ink_muted, self._sb_hover_t * 0.8)
        self._sb_canvas.coords(self._sb_thumb_id, *rounded_rect_points(x1, y1, x2, y2, thick / 2.0, steps=2))
        self._sb_canvas.itemconfigure(self._sb_thumb_id, fill=col, outline=col, state=tk.NORMAL)


# ---------------------------------------------------------------------------
# FluentCard, SettingsCard & SettingsExpander (Zero-Cascade Smooth Expand)
# ---------------------------------------------------------------------------

class FluentCard(tk.Frame):
    """Elevated WinUI 3 surface card with crisp 1px border."""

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
        tk.Label(left, text=title, font=self._fonts.f_body(10, "bold"), fg=theme.ink_primary, bg=theme.bg_card, anchor="w").pack(fill=tk.X)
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
      - Retained-mode rotating Canvas chevron (0° <-> 180°)
      - Flicker-free hover detection across child header labels
      - 160ms ease-out-expo height clipping while freezing parent SmoothScrollFrame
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

        self.header = tk.Frame(self, bg=theme.bg_card, padx=16, pady=13, cursor="hand2")
        self.header.pack(fill=tk.X)

        clickable: list[tk.Widget] = [self.header]
        if icon and self._fonts.icon:
            li = tk.Label(self.header, text=icon, font=self._fonts.f_icon(14), fg=theme.ink_secondary, bg=theme.bg_card, width=2, cursor="hand2")
            li.pack(side=tk.LEFT, padx=(0, 12))
            clickable.append(li)

        text_box = tk.Frame(self.header, bg=theme.bg_card, cursor="hand2")
        text_box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 12))
        clickable.append(text_box)

        lt = tk.Label(text_box, text=title, font=self._fonts.f_body(10, "bold"), fg=theme.ink_primary, bg=theme.bg_card, anchor="w", cursor="hand2")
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

        self._chevron = tk.Canvas(self.header, width=24, height=24, bg=theme.bg_card, highlightthickness=0, bd=0, cursor="hand2")
        self._chevron.pack(side=tk.RIGHT, padx=(8, 0))
        self._chev_id = self._chevron.create_line(7, 10, 12, 15, 17, 10, fill=theme.ink_secondary, width=1.6, capstyle=tk.ROUND, joinstyle=tk.ROUND)
        clickable.append(self._chevron)

        self.control_frame = tk.Frame(self.header, bg=theme.bg_card)
        self.control_frame.pack(side=tk.RIGHT)

        self._divider = tk.Frame(self, bg=theme.border_divider, height=1)
        self.body_frame = tk.Frame(self, bg=theme.bg_card_secondary)

        self._header_bg_widgets = clickable
        for w in clickable:
            w.bind("<ButtonRelease-1>", lambda _e: self.toggle())
            w.bind("<Enter>", lambda _e: self._set_header_hover(True))
            w.bind("<Leave>", self._on_header_leave)

        self.bind("<Destroy>", lambda _e: self._animator.cancel(self._key_exp))
        self._draw_chevron()
        if self._expanded:
            self._divider.pack(fill=tk.X)
            self.body_frame.pack(fill=tk.X)

    def _find_scroll_parent(self) -> Optional[SmoothScrollFrame]:
        cur: Optional[tk.Misc] = self.master
        while cur is not None:
            if isinstance(cur, SmoothScrollFrame):
                return cur
            cur = getattr(cur, "master", None)
        return None

    def _is_inside_header(self, widget: Optional[tk.Misc]) -> bool:
        cur = widget
        while cur is not None:
            if cur is self.header:
                return True
            cur = getattr(cur, "master", None)
        return False

    def _on_header_leave(self, e: tk.Event) -> None:
        try:
            under = self.winfo_containing(e.x_root, e.y_root)
            if self._is_inside_header(under):
                return
        except tk.TclError:
            pass
        self._set_header_hover(False)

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

    def _draw_chevron(self) -> None:
        cx, cy = 12.0, 12.0
        rad = math.radians(self._angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        coords: list[float] = []
        for px, py in ((-4.8, -2.2), (0.0, 2.6), (4.8, -2.2)):
            coords.append(cx + px * cos_a - py * sin_a)
            coords.append(cy + px * sin_a + py * cos_a)
        self._chevron.coords(self._chev_id, *coords)

    def add_row(self, title: str, subtitle: str = "", icon: Optional[str] = None, padx: int = 20, pady: int = 11) -> tk.Frame:
        self.search_text += f" {title} {subtitle}".lower()
        t = self._theme
        if self._row_count > 0:
            tk.Frame(self.body_frame, bg=t.border_divider, height=1).pack(fill=tk.X, padx=(16, 16))
        self._row_count += 1

        row = tk.Frame(self.body_frame, bg=t.bg_card_secondary, padx=padx, pady=pady)
        row.pack(fill=tk.X)

        if icon and self._fonts.icon:
            tk.Label(row, text=icon, font=self._fonts.f_icon(11), fg=t.ink_muted, bg=t.bg_card_secondary, width=2).pack(side=tk.LEFT, padx=(20, 10))
            left_pad = (0, 12)
        else:
            left_pad = (30, 12)

        left = tk.Frame(row, bg=t.bg_card_secondary)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=left_pad)
        tk.Label(left, text=title, font=self._fonts.f_body(9, "bold"), fg=t.ink_primary, bg=t.bg_card_secondary, anchor="w").pack(fill=tk.X)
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
        start_ang = self._angle
        target_ang = 180.0 if expanded else 0.0

        # Toggle body immediately in a single layout pass (avoids 60 FPS Win32 MoveWindow storm!)
        if expanded:
            self._divider.pack(fill=tk.X)
            self.body_frame.pack(fill=tk.X)
        else:
            self.body_frame.pack_forget()
            self._divider.pack_forget()

        scroll_parent = self._find_scroll_parent()
        if scroll_parent is not None:
            scroll_parent._schedule_metrics()

        def frame(t: float) -> None:
            self._angle = lerp(start_ang, target_ang, t)
            self._draw_chevron()

        if animate:
            self._animator.animate(self._key_exp, 135, frame, ease_out_cubic)
        else:
            self._animator.cancel(self._key_exp)
            frame(1.0)

    def toggle(self) -> None:
        self.set_expanded(not self._expanded, animate=True)


# ---------------------------------------------------------------------------
# ToastBanner (Retained-Mode Floating Slide-Up Notification)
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
        super().__init__(parent, width=320, height=42, bg=theme.bg_stage, highlightthickness=0, bd=0)
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._animator = _get_animator(self, animator)
        self._message = ""
        self._severity = "info"
        self._offset_y = 64.0
        self._key_anim = f"toast_{id(self)}"
        self._hide_after: Optional[str] = None
        self._size: tuple[int, int] = (0, 0)
        self._bg_id: Optional[int] = None
        self._icon_id: Optional[int] = None
        self._text_id: Optional[int] = None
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
        h = 42
        if (w, h) != self._size:
            self.configure(width=w, height=h)
        self._redraw(w, h)
        self._place_at(64.0)

        def slide_in(t: float) -> None:
            self._place_at(lerp(64.0, 0.0, t))

        self._animator.animate(self._key_anim, 185, slide_in, ease_out_expo)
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

        self._animator.animate(self._key_anim, 150, slide_out, ease_in_cubic, on_complete=done)

    def _place_at(self, offset_y: float) -> None:
        self._offset_y = offset_y
        try:
            self.place(relx=1.0, rely=1.0, x=-24, y=int(-18 + offset_y), anchor="se")
            tk.Misc.tkraise(self)
        except tk.TclError:
            pass

    def _redraw(self, w: int, h: int) -> None:
        t = self._theme
        if self._severity == "success":
            bg, border, icon_col, glyph = t.sage_bg, t.sage_border, t.sage, ICONS["check"]
        elif self._severity == "warning":
            bg, border, icon_col, glyph = t.amber_bg, t.amber_border, t.amber, ICONS["warning"]
        elif self._severity == "error":
            bg, border, icon_col, glyph = t.coral_bg, t.coral_border, t.coral_text, ICONS["warning"]
        else:
            bg, border, icon_col, glyph = t.bg_card_hover, t.border_control, t.accent, ICONS["info"]

        if (w, h) != self._size or self._bg_id is None:
            self.delete("all")
            self._size = (w, h)
            self._bg_id = draw_rounded_rect(self, 1, 1, w - 1, h - 1, 8, fill=bg, outline=border, width=1, steps=3)
            if self._fonts.icon:
                self._icon_id = self.create_text(20, h / 2.0, text=glyph, fill=icon_col, font=self._fonts.f_icon(11))
                tx = 36
            else:
                self._icon_id = None
                tx = 16
            self._text_id = self.create_text(tx, h / 2.0, text=self._message, fill=t.ink_primary, font=self._fonts.f_body(9, "bold"), anchor="w")
        else:
            self.itemconfigure(self._bg_id, fill=bg, outline=border)
            if self._icon_id is not None:
                self.itemconfigure(self._icon_id, text=glyph, fill=icon_col)
            self.itemconfigure(self._text_id, text=self._message, fill=t.ink_primary)


# ---------------------------------------------------------------------------
# SparklineChart (Live Telemetry History Area Graph — Pure Canvas)
# ---------------------------------------------------------------------------

class SparklineChart(tk.Canvas):
    """Fluent card-style live sparkline chart with soft fill, gridlines, and Min/Avg/Max."""

    def __init__(
        self,
        parent: tk.Widget,
        title: str,
        unit: str = "",
        line_color: Optional[str] = None,
        max_points: int = 300,
        y_min: float = 0.0,
        y_max: Optional[float] = None,
        height: int = 122,
        theme: ThemePalette = DARK_THEME,
        fonts: Optional[FontSet] = None,
        parent_bg: Optional[str] = None,
        decimals: int = 0,
    ) -> None:
        bg = parent_bg or theme.bg_card
        super().__init__(parent, height=height, bg=bg, highlightthickness=0, bd=0)
        self._title = title
        self._unit = unit
        self._theme = theme
        self._fonts = fonts or resolve_fonts(parent)
        self._line_color = line_color or theme.accent
        self._max_points = max(10, int(max_points))
        self._y_min_fixed = y_min
        self._y_max_fixed = y_max
        self._decimals = decimals
        self._bg = bg
        self._values: list[float] = []
        self._size: tuple[int, int] = (0, 0)
        self._dirty: bool = False
        self._redraw_after_id: Optional[str] = None
        self._last_draw_ts: float = 0.0

        self.bind("<Configure>", self._on_configure)
        self.bind("<Map>", lambda _e: self.redraw_if_dirty())
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _e: tk.Event) -> None:
        if self._redraw_after_id is not None:
            try:
                self.after_cancel(self._redraw_after_id)
            except tk.TclError:
                pass
            self._redraw_after_id = None

    def _on_configure(self, e: tk.Event) -> None:
        size = (max(1, int(e.width)), max(1, int(e.height)))
        if size == self._size:
            return
        is_initial = self._size == (0, 0)
        self._size = size
        if not self.winfo_viewable():
            self._dirty = True
            return
        if is_initial:
            self._redraw()
            return
        self._dirty = True
        if self._redraw_after_id is not None:
            try:
                self.after_cancel(self._redraw_after_id)
            except tk.TclError:
                pass
        try:
            self._redraw_after_id = self.after(85, self._flush_redraw)
        except tk.TclError:
            self._redraw_after_id = None

    def _flush_redraw(self) -> None:
        self._redraw_after_id = None
        if self._dirty:
            try:
                if self.winfo_exists() and self.winfo_viewable():
                    self._redraw()
            except tk.TclError:
                pass

    def redraw_if_dirty(self) -> None:
        if self._dirty:
            try:
                if self.winfo_exists() and self.winfo_viewable():
                    self._redraw()
            except tk.TclError:
                pass

    def _fmt(self, val: float) -> str:
        if self._decimals > 0:
            return f"{val:.{self._decimals}f}{self._unit}"
        return f"{int(round(val))}{self._unit}"

    def push(self, value: Optional[float]) -> None:
        if value is None:
            return
        self._values.append(float(value))
        if len(self._values) > self._max_points:
            self._values = self._values[-self._max_points :]
        if self.winfo_viewable():
            self._redraw()
        else:
            self._dirty = True

    def set_history(self, values: list[float]) -> None:
        self._values = [float(v) for v in values[-self._max_points :]]
        if self.winfo_viewable():
            self._redraw()
        else:
            self._dirty = True

    def clear(self) -> None:
        self._values.clear()
        if self.winfo_viewable():
            self._redraw()
        else:
            self._dirty = True

    def _redraw(self) -> None:
        self._dirty = False
        self._last_draw_ts = time.perf_counter()
        self.delete("all")
        w = max(self.winfo_width(), 220)
        h = max(self.winfo_height(), int(float(self.cget("height"))))
        t = self._theme

        # Card surface
        draw_rounded_rect(self, 1, 1, w - 1, h - 1, 8, fill=t.bg_card, outline=t.border_card, width=1, steps=3)

        pad_x = 14.0
        top_y = 34.0
        bot_y = h - 26.0
        plot_w = max(20.0, w - 2.0 * pad_x)
        plot_h = max(18.0, bot_y - top_y)

        # Header
        self.create_text(pad_x, 16, text=self._title, fill=t.ink_muted, font=self._fonts.f_body(8, "bold"), anchor="w")
        if self._values:
            cur_val = self._values[-1]
            self.create_text(w - pad_x, 16, text=self._fmt(cur_val), fill=self._line_color, font=self._fonts.f_display(12, "bold"), anchor="e")
        else:
            self.create_text(w - pad_x, 16, text="—", fill=t.ink_muted, font=self._fonts.f_display(12, "bold"), anchor="e")

        # Subtle horizontal gridlines
        for frac in (0.0, 0.5, 1.0):
            gy = top_y + plot_h * frac
            self.create_line(pad_x, gy, w - pad_x, gy, fill=t.border_divider, width=1)

        if not self._values:
            self.create_text(w / 2.0, (top_y + bot_y) / 2.0, text="Đang chờ dữ liệu cảm biến...", fill=t.ink_muted, font=self._fonts.f_body(8))
            self.create_text(pad_x, h - 12, text="Min —   Avg —   Max —", fill=t.ink_muted, font=self._fonts.f_body(8), anchor="w")
            self.create_text(w - pad_x, h - 12, text="~15 phút", fill=t.ink_muted, font=self._fonts.f_body(8), anchor="e")
            return

        vmin = min(self._values)
        vmax = max(self._values)
        vavg = sum(self._values) / len(self._values)

        lo = self._y_min_fixed if self._y_min_fixed is not None else vmin * 0.9
        hi = self._y_max_fixed if self._y_max_fixed is not None else max(vmax * 1.15, lo + 5.0)
        if hi <= lo:
            hi = lo + 5.0

        def map_y(v: float) -> float:
            ratio = clamp01((v - lo) / (hi - lo))
            return bot_y - ratio * plot_h

        pts: list[tuple[float, float]] = []
        n = len(self._values)
        if n == 1:
            y = map_y(self._values[0])
            pts = [(pad_x, y), (pad_x + plot_w, y)]
        else:
            step_x = plot_w / (n - 1)
            for i, val in enumerate(self._values):
                pts.append((pad_x + i * step_x, map_y(val)))

        # Soft area fill
        fill_col = lerp_color(t.bg_card, self._line_color, 0.22 if t.is_dark else 0.16)
        area_coords: list[float] = [pts[0][0], bot_y]
        for px, py in pts:
            area_coords.extend([px, py])
        area_coords.extend([pts[-1][0], bot_y])
        self.create_polygon(area_coords, fill=fill_col, outline="")

        # Crisp polyline
        line_coords: list[float] = []
        for px, py in pts:
            line_coords.extend([px, py])
        self.create_line(line_coords, fill=self._line_color, width=2.0, joinstyle=tk.ROUND, capstyle=tk.ROUND)

        # Endpoint dot
        ex, ey = pts[-1]
        self.create_oval(ex - 4, ey - 4, ex + 4, ey + 4, fill=t.bg_card, outline=self._line_color, width=2)

        # Bottom summary
        stats = f"Min {self._fmt(vmin)}   ·   Avg {self._fmt(vavg)}   ·   Max {self._fmt(vmax)}"
        self.create_text(pad_x, h - 12, text=stats, fill=t.ink_muted, font=self._fonts.f_body(8), anchor="w")
        self.create_text(w - pad_x, h - 12, text=f"{n} mẫu (~{max(1, (n * 3) // 60)}p)", fill=t.ink_muted, font=self._fonts.f_body(8), anchor="e")

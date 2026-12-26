"""
Unified 60 FPS time-based animation engine for Tkinter (WinUI 3 motion curves).

Uses a single shared `root.after(16, ...)` loop for all concurrent transitions
and continuous micro-interactions, keeping CPU overhead minimal and eliminating
timer contention or TclError crashes when widgets are destroyed.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import math
import time
import tkinter as tk
from typing import Callable, Optional


# ---------------------------------------------------------------------------
# Color & Scalar Math
# ---------------------------------------------------------------------------

def clamp01(value: float) -> float:
    return 0.0 if value <= 0.0 else (1.0 if value >= 1.0 else value)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    """Parse #RRGGBB or #RGB hex string into (r, g, b)."""
    c = color.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (128, 128, 128)
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except ValueError:
        return (128, 128, 128)


def rgb_to_hex(r: float, g: float, b: float) -> str:
    ri = max(0, min(255, int(round(r))))
    gi = max(0, min(255, int(round(g))))
    bi = max(0, min(255, int(round(b))))
    return f"#{ri:02X}{gi:02X}{bi:02X}"


def lerp_color(c1: str, c2: str, t: float) -> str:
    """Linearly interpolate between two hex colors."""
    u = clamp01(t)
    if u <= 0.0:
        return c1
    if u >= 1.0:
        return c2
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return rgb_to_hex(lerp(r1, r2, u), lerp(g1, g2, u), lerp(b1, b2, u))


def blend_hex(fg: str, bg: str, alpha: float) -> str:
    """Alpha-composite foreground hex color onto opaque background hex color."""
    return lerp_color(bg, fg, alpha)


# ---------------------------------------------------------------------------
# WinUI 3 Fluent Easing Functions
# ---------------------------------------------------------------------------

def linear(t: float) -> float:
    return clamp01(t)


def ease_out_cubic(t: float) -> float:
    u = clamp01(t)
    return 1.0 - (1.0 - u) ** 3


def ease_in_cubic(t: float) -> float:
    u = clamp01(t)
    return u ** 3


def ease_in_out_cubic(t: float) -> float:
    u = clamp01(t)
    if u < 0.5:
        return 4.0 * u * u * u
    return 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


def ease_out_expo(t: float) -> float:
    u = clamp01(t)
    if u >= 1.0:
        return 1.0
    if u <= 0.0:
        return 0.0
    return 1.0 - math.pow(2.0, -10.0 * u)


def ease_out_back(t: float, overshoot: float = 1.08) -> float:
    """Subtle crisp spring settle suitable for toggle thumbs."""
    u = clamp01(t)
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    c3 = overshoot + 1.0
    m = u - 1.0
    return 1.0 + c3 * (m ** 3) + overshoot * (m ** 2)


# ---------------------------------------------------------------------------
# System Reduced-Motion Check
# ---------------------------------------------------------------------------

def is_reduced_motion() -> bool:
    """Query Windows SPI_GETCLIENTAREAANIMATION (0x1042) to honor user preference."""
    try:
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
        if ok:
            return not bool(enabled.value)
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Unified 60 FPS Animation Engine
# ---------------------------------------------------------------------------

@dataclass
class _Tween:
    key: str
    start_time: float
    duration_s: float
    on_frame: Callable[[float], None]
    easing: Callable[[float], float]
    on_complete: Optional[Callable[[], None]] = None


@dataclass
class _LoopTask:
    key: str
    start_time: float
    on_tick: Callable[[float], bool | None]


class AnimationEngine:
    """Single-timer 60 FPS animation scheduler bound to a Tkinter root window."""

    FRAME_MS = 16  # ~60 FPS

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.reduced_motion: bool = is_reduced_motion()
        self._tweens: dict[str, _Tween] = {}
        self._loops: dict[str, _LoopTask] = {}
        self._after_id: Optional[str] = None
        self._ticking = False

    def _can_animate(self) -> bool:
        try:
            if not self.root.winfo_exists():
                return False
            # Withdrawn or iconified windows run animations instantly for deterministic tests
            return bool(self.root.winfo_viewable())
        except tk.TclError:
            return False

    def animate(
        self,
        key: str,
        duration_ms: int,
        on_frame: Callable[[float], None],
        easing: Callable[[float], float] = ease_out_cubic,
        on_complete: Optional[Callable[[], None]] = None,
        respect_reduced_motion: bool = True,
    ) -> None:
        """Schedule (or replace) a time-based tween under `key`."""
        self.cancel(key)
        skip = (
            duration_ms <= 0
            or (respect_reduced_motion and self.reduced_motion)
            or not self._can_animate()
        )
        if skip:
            try:
                on_frame(1.0)
                if on_complete is not None:
                    on_complete()
            except tk.TclError:
                pass
            return

        now = time.perf_counter()
        self._tweens[key] = _Tween(
            key=key,
            start_time=now,
            duration_s=max(0.001, duration_ms / 1000.0),
            on_frame=on_frame,
            easing=easing,
            on_complete=on_complete,
        )
        self._ensure_running()

    def loop(
        self,
        key: str,
        on_tick: Callable[[float], bool | None],
        respect_reduced_motion: bool = False,
    ) -> None:
        """
        Schedule a continuous per-frame callback receiving elapsed seconds.
        Returning False from `on_tick` stops the loop cleanly.
        """
        self.cancel(key)
        if (respect_reduced_motion and self.reduced_motion) or not self._can_animate():
            return
        self._loops[key] = _LoopTask(
            key=key,
            start_time=time.perf_counter(),
            on_tick=on_tick,
        )
        self._ensure_running()

    def is_running(self, key: str) -> bool:
        return key in self._tweens or key in self._loops

    def cancel(self, key: str) -> None:
        self._tweens.pop(key, None)
        self._loops.pop(key, None)

    def cancel_prefix(self, prefix: str) -> None:
        for k in [k for k in self._tweens if k.startswith(prefix)]:
            self._tweens.pop(k, None)
        for k in [k for k in self._loops if k.startswith(prefix)]:
            self._loops.pop(k, None)

    def cancel_all(self) -> None:
        self._tweens.clear()
        self._loops.clear()
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _ensure_running(self) -> None:
        if self._after_id is not None or self._ticking:
            return
        try:
            self._after_id = self.root.after(self.FRAME_MS, self._tick)
        except tk.TclError:
            self._after_id = None

    def _tick(self) -> None:
        self._after_id = None
        self._ticking = True
        try:
            if not self.root.winfo_exists():
                self._tweens.clear()
                self._loops.clear()
                return

            now = time.perf_counter()

            # Snapshot keys so callbacks may safely add/cancel animations
            tween_items = list(self._tweens.items())
            for key, tw in tween_items:
                if self._tweens.get(key) is not tw:
                    continue
                raw_t = (now - tw.start_time) / tw.duration_s
                if raw_t >= 1.0:
                    self._tweens.pop(key, None)
                    try:
                        tw.on_frame(1.0)
                        if tw.on_complete is not None:
                            tw.on_complete()
                    except tk.TclError:
                        pass
                else:
                    eased = tw.easing(clamp01(raw_t))
                    try:
                        tw.on_frame(eased)
                    except tk.TclError:
                        self._tweens.pop(key, None)

            loop_items = list(self._loops.items())
            for key, task in loop_items:
                if self._loops.get(key) is not task:
                    continue
                elapsed = now - task.start_time
                try:
                    keep = task.on_tick(elapsed)
                    if keep is False:
                        self._loops.pop(key, None)
                except tk.TclError:
                    self._loops.pop(key, None)
        finally:
            self._ticking = False

        if self._tweens or self._loops:
            self._ensure_running()

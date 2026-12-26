"""
Unified locked-60-FPS time-based animation engine for Tkinter (WinUI 3 motion).

Key smoothness guarantees:
  - Single shared `root.after(...)` loop with adaptive deadline pacing (16.667ms)
    so frame work time never stretches the frame interval.
  - On-demand Windows high-resolution timer (`winmm.timeBeginPeriod(1)`) acquired
    only while animations are actively running and released immediately at idle.
  - First-frame start anchoring: tweens anchor `start_time` on the first executed
    tick so opening frames are never skipped after a click or layout pass.
  - Optional per-loop throttling (`min_interval_s`) for calm ambient indicators.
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
# System Reduced-Motion Check & Optional High-Res Timer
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


def _set_win_timer_period(enable: bool) -> bool:
    try:
        winmm = ctypes.windll.winmm
        if enable:
            return winmm.timeBeginPeriod(1) == 0
        winmm.timeEndPeriod(1)
        return False
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Unified Locked-60-FPS Animation Engine
# ---------------------------------------------------------------------------

@dataclass
class _Tween:
    key: str
    duration_s: float
    on_frame: Callable[[float], None]
    easing: Callable[[float], float]
    on_complete: Optional[Callable[[], None]] = None
    start_time: Optional[float] = None


@dataclass
class _LoopTask:
    key: str
    start_time: float
    on_tick: Callable[[float], bool | None]
    min_interval_s: float = 0.0
    last_run: float = 0.0


class AnimationEngine:
    """Single-timer adaptive-deadline 60 FPS animation scheduler for Tkinter."""

    FRAME_MS = 16
    FRAME_S = 1.0 / 60.0

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.reduced_motion: bool = is_reduced_motion()
        self._tweens: dict[str, _Tween] = {}
        self._loops: dict[str, _LoopTask] = {}
        self._after_id: Optional[str] = None
        self._next_deadline: Optional[float] = None
        self._ticking = False
        self._high_res_active = False

    def _can_animate(self) -> bool:
        try:
            if not self.root.winfo_exists():
                return False
            return bool(self.root.winfo_viewable())
        except tk.TclError:
            return False

    def _acquire_timer_res(self) -> None:
        if not self._high_res_active:
            self._high_res_active = _set_win_timer_period(True)

    def _release_timer_res(self) -> None:
        if self._high_res_active:
            self._high_res_active = _set_win_timer_period(False)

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
        self._tweens.pop(key, None)
        self._loops.pop(key, None)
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

        # Anchor start_time on the first _tick so opening frames are never dropped
        self._tweens[key] = _Tween(
            key=key,
            duration_s=max(0.001, duration_ms / 1000.0),
            on_frame=on_frame,
            easing=easing,
            on_complete=on_complete,
            start_time=None,
        )
        self._ensure_running()

    def loop(
        self,
        key: str,
        on_tick: Callable[[float], bool | None],
        respect_reduced_motion: bool = False,
        min_interval_s: float = 0.0,
    ) -> None:
        """
        Schedule a continuous per-frame callback receiving elapsed seconds.
        Returning False from `on_tick` stops the loop cleanly.
        """
        self._tweens.pop(key, None)
        self._loops.pop(key, None)
        if (respect_reduced_motion and self.reduced_motion) or not self._can_animate():
            return
        now = time.perf_counter()
        self._loops[key] = _LoopTask(
            key=key,
            start_time=now,
            on_tick=on_tick,
            min_interval_s=max(0.0, min_interval_s),
            last_run=0.0,
        )
        self._ensure_running()

    def is_running(self, key: str) -> bool:
        return key in self._tweens or key in self._loops

    def cancel(self, key: str) -> None:
        self._tweens.pop(key, None)
        self._loops.pop(key, None)
        if not self._tweens and not self._loops:
            self._release_timer_res()
            self._next_deadline = None

    def cancel_prefix(self, prefix: str) -> None:
        for k in [k for k in self._tweens if k.startswith(prefix)]:
            self._tweens.pop(k, None)
        for k in [k for k in self._loops if k.startswith(prefix)]:
            self._loops.pop(k, None)
        if not self._tweens and not self._loops:
            self._release_timer_res()
            self._next_deadline = None

    def cancel_all(self) -> None:
        self._tweens.clear()
        self._loops.clear()
        self._next_deadline = None
        self._release_timer_res()
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _ensure_running(self) -> None:
        if self._after_id is not None or self._ticking:
            return
        self._acquire_timer_res()
        now = time.perf_counter()
        if self._next_deadline is None or self._next_deadline < now:
            self._next_deadline = now + self.FRAME_S
            delay_ms = self.FRAME_MS
        else:
            delay_ms = max(1, int(round((self._next_deadline - now) * 1000.0)))
        try:
            self._after_id = self.root.after(delay_ms, self._tick)
        except tk.TclError:
            self._after_id = None
            self._release_timer_res()

    def _tick(self) -> None:
        self._after_id = None
        self._ticking = True
        try:
            if not self.root.winfo_exists():
                self._tweens.clear()
                self._loops.clear()
                self._release_timer_res()
                return

            now = time.perf_counter()

            # Snapshot so callbacks may safely add/cancel animations mid-frame
            tween_items = list(self._tweens.items())
            for key, tw in tween_items:
                if self._tweens.get(key) is not tw:
                    continue
                if tw.start_time is None:
                    tw.start_time = now
                    raw_t = 0.0
                else:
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
                if task.min_interval_s > 0.0 and task.last_run > 0.0:
                    if (now - task.last_run) < task.min_interval_s:
                        continue
                task.last_run = now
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
            now_end = time.perf_counter()
            if self._next_deadline is None:
                self._next_deadline = now_end + self.FRAME_S
            else:
                self._next_deadline += self.FRAME_S
                if self._next_deadline <= now_end:
                    # Resync cleanly if OS paused/missed a frame so we never spiral
                    self._next_deadline = now_end + self.FRAME_S
            self._ensure_running()
        else:
            self._next_deadline = None
            self._release_timer_res()

"""
Presets, AFK session statistics/history tracker, and 2-tier Active Safety Guard.

All state machines are pure stdlib Python so they are deterministic, lightweight,
and 100% unit-testable without touching hardware.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import time
from typing import Any, Optional

from .core import DATA_DIR, OptimizerConfig


SESSION_HISTORY_FILE = DATA_DIR / "session_history.json"
MAX_SESSION_HISTORY = 20

PRESET_LABELS: dict[str, str] = {
    "day": "Treo ban ngày",
    "night": "Treo đêm siêu mát",
    "custom": "Tùy chỉnh",
}

PRESET_VALUES: dict[str, dict[str, Any]] = {
    "day": {
        "enable_cpu_power_plan": True,
        "cpu_max_state_percent": 60,
        "enable_process_optimize": True,
        "enable_ecoqos": True,
        "enable_gpu_clock_lock": True,
        "gpu_max_clock_mhz": 600,
        "game_fps_mode": "keep",
        "enable_refresh_rate_drop": True,
        "enable_brightness_drop": True,
        "target_brightness_percent": 15,
        "enable_external_standby_on_afk": False,
        "enable_stop_lively": True,
        "enable_stop_discord": False,
        "enable_stop_edge": False,
        "audio_mute_mode": "none",
    },
    "night": {
        "enable_cpu_power_plan": True,
        "cpu_max_state_percent": 45,
        "enable_process_optimize": True,
        "enable_ecoqos": True,
        "enable_gpu_clock_lock": True,
        "gpu_max_clock_mhz": 390,
        "game_fps_mode": "cap_30",
        "enable_refresh_rate_drop": True,
        "enable_brightness_drop": True,
        "target_brightness_percent": 0,
        "enable_external_standby_on_afk": True,
        "enable_stop_lively": True,
        "audio_mute_mode": "app",
    },
}


def apply_preset_to_config(cfg: OptimizerConfig, preset_key: str) -> str:
    """Apply a named preset ('day' or 'night') onto `cfg` and return effective key."""
    values = PRESET_VALUES.get(preset_key)
    if not values:
        cfg.preset_name = "custom"
        return "custom"
    for field_name, val in values.items():
        if hasattr(cfg, field_name):
            setattr(cfg, field_name, val)
    cfg.preset_name = preset_key
    return preset_key


def detect_preset_name(cfg: OptimizerConfig) -> str:
    """Detect whether `cfg` matches 'day', 'night', or 'custom'."""
    for key in ("day", "night"):
        vals = PRESET_VALUES[key]
        if all(getattr(cfg, f, None) == v for f, v in vals.items()):
            return key
    return "custom"


# ---------------------------------------------------------------------------
# Session History Persistence
# ---------------------------------------------------------------------------

def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_session_history(path: Optional[Path] = None) -> list[dict[str, Any]]:
    target = path or SESSION_HISTORY_FILE
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)][:MAX_SESSION_HISTORY]
    except Exception:
        pass
    return []


def clear_session_history(path: Optional[Path] = None) -> None:
    target = path or SESSION_HISTORY_FILE
    try:
        _write_json_atomic(target, [])
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Live AFK Session Tracker
# ---------------------------------------------------------------------------

class SessionTracker:
    """Tracks GPU temperature, power draw, CPU load, and estimated energy savings."""

    def __init__(self) -> None:
        self._baseline_samples: deque[float] = deque(maxlen=5)
        self.active: bool = False
        self.started_at: str = ""
        self._start_ts: float = 0.0
        self._last_ts: float = 0.0
        self.baseline_power_w: Optional[float] = None
        self.gpu_temp_min: Optional[int] = None
        self.gpu_temp_max: Optional[int] = None
        self._gpu_temp_sum: float = 0.0
        self._gpu_temp_cnt: int = 0
        self._gpu_power_sum: float = 0.0
        self._gpu_power_cnt: int = 0
        self.gpu_power_max_w: Optional[float] = None
        self._cpu_sum: float = 0.0
        self._cpu_cnt: int = 0
        self.energy_wh: float = 0.0

    def record_baseline(self, telemetry: dict[str, Any]) -> None:
        pwr = telemetry.get("gpu_power_w")
        if pwr is not None:
            self._baseline_samples.append(float(pwr))

    def get_baseline_power_w(self) -> Optional[float]:
        if not self._baseline_samples:
            return None
        return round(sum(self._baseline_samples) / len(self._baseline_samples), 1)

    def start(
        self,
        started_at: Optional[str] = None,
        baseline_power_w: Optional[float] = None,
        now_ts: Optional[float] = None,
    ) -> None:
        ts = time.monotonic() if now_ts is None else float(now_ts)
        self.active = True
        self.started_at = started_at or datetime.now().isoformat(timespec="seconds")
        self._start_ts = ts
        self._last_ts = ts
        self.baseline_power_w = baseline_power_w if baseline_power_w is not None else self.get_baseline_power_w()
        self.gpu_temp_min = None
        self.gpu_temp_max = None
        self._gpu_temp_sum = 0.0
        self._gpu_temp_cnt = 0
        self._gpu_power_sum = 0.0
        self._gpu_power_cnt = 0
        self.gpu_power_max_w = None
        self._cpu_sum = 0.0
        self._cpu_cnt = 0
        self.energy_wh = 0.0

    def record(self, telemetry: dict[str, Any], now_ts: Optional[float] = None) -> None:
        if not self.active:
            self.record_baseline(telemetry)
            return
        ts = time.monotonic() if now_ts is None else float(now_ts)
        dt = max(0.0, min(60.0, ts - self._last_ts))
        self._last_ts = ts

        temp = telemetry.get("gpu_temp_c")
        if temp is not None:
            t_int = int(temp)
            self.gpu_temp_min = t_int if self.gpu_temp_min is None else min(self.gpu_temp_min, t_int)
            self.gpu_temp_max = t_int if self.gpu_temp_max is None else max(self.gpu_temp_max, t_int)
            self._gpu_temp_sum += float(t_int)
            self._gpu_temp_cnt += 1

        pwr = telemetry.get("gpu_power_w")
        if pwr is not None:
            p_f = float(pwr)
            self._gpu_power_sum += p_f
            self._gpu_power_cnt += 1
            self.gpu_power_max_w = p_f if self.gpu_power_max_w is None else max(self.gpu_power_max_w, p_f)
            if dt > 0:
                self.energy_wh += (p_f * dt) / 3600.0

        cpu = telemetry.get("cpu_total_pct")
        if cpu is not None:
            self._cpu_sum += float(cpu)
            self._cpu_cnt += 1

    def snapshot(self, now_ts: Optional[float] = None) -> dict[str, Any]:
        ts = time.monotonic() if now_ts is None else float(now_ts)
        duration_sec = int(max(0.0, ts - self._start_ts)) if self.active else 0
        temp_avg = round(self._gpu_temp_sum / self._gpu_temp_cnt, 1) if self._gpu_temp_cnt else None
        pwr_avg = round(self._gpu_power_sum / self._gpu_power_cnt, 1) if self._gpu_power_cnt else None
        cpu_avg = round(self._cpu_sum / self._cpu_cnt, 1) if self._cpu_cnt else None

        saved_wh: Optional[float] = None
        if self.baseline_power_w is not None and pwr_avg is not None and duration_sec > 0:
            saved_wh = round(max(0.0, (self.baseline_power_w - pwr_avg) * (duration_sec / 3600.0)), 3)

        return {
            "active": self.active,
            "started_at": self.started_at,
            "duration_sec": duration_sec,
            "gpu_temp_min": self.gpu_temp_min,
            "gpu_temp_avg": temp_avg,
            "gpu_temp_max": self.gpu_temp_max,
            "gpu_power_avg_w": pwr_avg,
            "gpu_power_max_w": round(self.gpu_power_max_w, 1) if self.gpu_power_max_w is not None else None,
            "cpu_avg_pct": cpu_avg,
            "energy_wh": round(self.energy_wh, 3),
            "baseline_power_w": self.baseline_power_w,
            "saved_wh": saved_wh,
        }

    def finish(
        self,
        reason: str = "manual",
        history_path: Optional[Path] = None,
        now_ts: Optional[float] = None,
    ) -> Optional[dict[str, Any]]:
        if not self.active:
            return None
        snap = self.snapshot(now_ts=now_ts)
        snap["active"] = False
        snap["ended_at"] = datetime.now().isoformat(timespec="seconds")
        snap["end_reason"] = reason
        self.active = False

        target = history_path or SESSION_HISTORY_FILE
        history = load_session_history(target)
        history.insert(0, snap)
        history = history[:MAX_SESSION_HISTORY]
        try:
            _write_json_atomic(target, history)
        except Exception:
            pass
        return snap


# ---------------------------------------------------------------------------
# 2-Tier Active Safety Guard (Thermal + AC Loss / Low Battery)
# ---------------------------------------------------------------------------

class ActiveSafetyGuard:
    """Pure state machine evaluating thermal and power/battery protection events."""

    def __init__(self) -> None:
        self._warned: bool = False
        self._emergency_since: Optional[float] = None
        self._emergency_fired: bool = False
        self._ac_lost_notified: bool = False
        self._battery_crit_fired: bool = False

    def reset(self) -> None:
        self._warned = False
        self._emergency_since = None
        self._emergency_fired = False
        self._ac_lost_notified = False
        self._battery_crit_fired = False

    def evaluate(
        self,
        telemetry: dict[str, Any],
        afk_active: bool,
        cfg: OptimizerConfig,
        now_ts: Optional[float] = None,
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        if not afk_active:
            self.reset()
            return events

        ts = time.monotonic() if now_ts is None else float(now_ts)

        # Tier 1 & Tier 2: GPU Thermal Protection
        temp = telemetry.get("gpu_temp_c")
        if temp is not None:
            t_int = int(temp)
            warn_th = int(cfg.thermal_alert_temp_c)
            if t_int >= warn_th and not self._warned:
                self._warned = True
                events.append({"type": "thermal_warn", "temp_c": t_int, "threshold_c": warn_th})
            elif t_int <= warn_th - 3:
                self._warned = False

            if cfg.enable_thermal_emergency:
                emg_th = int(cfg.thermal_emergency_temp_c)
                hold_s = max(5, int(cfg.thermal_emergency_hold_sec))
                if t_int >= emg_th:
                    if self._emergency_since is None:
                        self._emergency_since = ts
                    elif not self._emergency_fired and (ts - self._emergency_since) >= hold_s:
                        self._emergency_fired = True
                        events.append(
                            {
                                "type": "thermal_emergency",
                                "temp_c": t_int,
                                "threshold_c": emg_th,
                                "hold_sec": hold_s,
                            }
                        )
                else:
                    self._emergency_since = None
                    if t_int <= emg_th - 4:
                        self._emergency_fired = False
            else:
                self._emergency_since = None

        # Power Loss / Low Battery Protection
        ac_online = telemetry.get("battery_online")
        bat_pct = telemetry.get("battery_pct")
        if cfg.enable_battery_guard and ac_online is not None:
            if ac_online is False:
                if not self._ac_lost_notified:
                    self._ac_lost_notified = True
                    events.append({"type": "ac_lost", "battery_pct": bat_pct})
                if (
                    bat_pct is not None
                    and not self._battery_crit_fired
                    and int(bat_pct) <= int(cfg.battery_guard_min_pct)
                ):
                    self._battery_crit_fired = True
                    events.append(
                        {
                            "type": "battery_critical",
                            "battery_pct": int(bat_pct),
                            "min_pct": int(cfg.battery_guard_min_pct),
                        }
                    )
            else:
                if self._ac_lost_notified:
                    self._ac_lost_notified = False
                    self._battery_crit_fired = False
                    events.append({"type": "ac_restored", "battery_pct": bat_pct})

        return events

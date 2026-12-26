"""Unit tests for presets, SessionTracker/history, and 2-tier ActiveSafetyGuard."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer import core, sessions  # noqa: E402


class PresetsTests(unittest.TestCase):
    def test_apply_and_detect_presets(self) -> None:
        cfg = core.OptimizerConfig()
        self.assertEqual(sessions.apply_preset_to_config(cfg, "night"), "night")
        self.assertEqual(cfg.cpu_max_state_percent, 45)
        self.assertEqual(cfg.gpu_max_clock_mhz, 390)
        self.assertEqual(cfg.audio_mute_mode, "app")
        self.assertEqual(sessions.detect_preset_name(cfg), "night")

        self.assertEqual(sessions.apply_preset_to_config(cfg, "day"), "day")
        self.assertEqual(cfg.cpu_max_state_percent, 60)
        self.assertEqual(cfg.game_fps_mode, "keep")
        self.assertEqual(cfg.audio_mute_mode, "none")
        self.assertEqual(sessions.detect_preset_name(cfg), "day")

        cfg.gpu_max_clock_mhz = 510
        self.assertEqual(sessions.detect_preset_name(cfg), "custom")


class SessionTrackerTests(unittest.TestCase):
    def test_energy_stats_and_20_entry_history_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hist_path = Path(td) / "session_history.json"
            tracker = sessions.SessionTracker()

            # Baseline while AFK inactive
            tracker.record({"gpu_power_w": 30.0}, now_ts=0.0)
            tracker.record({"gpu_power_w": 20.0}, now_ts=3.0)
            self.assertEqual(tracker.get_baseline_power_w(), 25.0)

            tracker.start(started_at="2026-12-27T01:00:00", now_ts=10.0)
            tracker.record({"gpu_temp_c": 42, "gpu_power_w": 10.0, "cpu_total_pct": 12.0}, now_ts=40.0)
            tracker.record({"gpu_temp_c": 48, "gpu_power_w": 15.0, "cpu_total_pct": 18.0}, now_ts=70.0)

            snap = tracker.snapshot(now_ts=70.0)
            self.assertEqual(snap["duration_sec"], 60)
            self.assertEqual(snap["gpu_temp_min"], 42)
            self.assertEqual(snap["gpu_temp_max"], 48)
            self.assertEqual(snap["gpu_temp_avg"], 45.0)
            self.assertEqual(snap["gpu_power_avg_w"], 12.5)
            self.assertEqual(snap["cpu_avg_pct"], 15.0)
            self.assertGreater(snap["energy_wh"], 0.0)
            self.assertGreater(snap["saved_wh"], 0.0)

            tracker.finish(reason="manual", history_path=hist_path, now_ts=70.0)
            self.assertEqual(len(sessions.load_session_history(hist_path)), 1)

            # Cap at 20 entries
            for i in range(25):
                tracker.start(started_at=f"2026-12-27T02:{i:02d}:00", now_ts=float(i))
                tracker.finish(reason="test", history_path=hist_path, now_ts=float(i + 5))
            loaded = sessions.load_session_history(hist_path)
            self.assertEqual(len(loaded), 20)
            self.assertEqual(loaded[0]["started_at"], "2026-12-27T02:24:00")

            sessions.clear_session_history(hist_path)
            self.assertEqual(sessions.load_session_history(hist_path), [])


class ActiveSafetyGuardTests(unittest.TestCase):
    def test_two_tier_thermal_hold_and_hysteresis(self) -> None:
        guard = sessions.ActiveSafetyGuard()
        cfg = core.OptimizerConfig(
            thermal_alert_temp_c=70,
            enable_thermal_emergency=True,
            thermal_emergency_temp_c=82,
            thermal_emergency_hold_sec=20,
        )

        # Inactive -> no events
        self.assertEqual(guard.evaluate({"gpu_temp_c": 90}, False, cfg, now_ts=0.0), [])

        # Tier 1 warn fires once
        ev1 = guard.evaluate({"gpu_temp_c": 72}, True, cfg, now_ts=1.0)
        self.assertEqual([e["type"] for e in ev1], ["thermal_warn"])
        self.assertEqual(guard.evaluate({"gpu_temp_c": 74}, True, cfg, now_ts=2.0), [])

        # Drop below hysteresis resets warn
        guard.evaluate({"gpu_temp_c": 65}, True, cfg, now_ts=3.0)
        ev_re = guard.evaluate({"gpu_temp_c": 71}, True, cfg, now_ts=4.0)
        self.assertEqual([e["type"] for e in ev_re], ["thermal_warn"])

        # Tier 2 starts timer at 82C, fires only after 20s continuous
        self.assertEqual(guard.evaluate({"gpu_temp_c": 83}, True, cfg, now_ts=10.0), [])
        self.assertEqual(guard.evaluate({"gpu_temp_c": 84}, True, cfg, now_ts=25.0), [])
        ev_emg = guard.evaluate({"gpu_temp_c": 85}, True, cfg, now_ts=31.0)
        self.assertEqual([e["type"] for e in ev_emg], ["thermal_emergency"])
        # Does not double fire
        self.assertEqual(guard.evaluate({"gpu_temp_c": 86}, True, cfg, now_ts=40.0), [])

    def test_ac_loss_restore_and_low_battery_critical(self) -> None:
        guard = sessions.ActiveSafetyGuard()
        cfg = core.OptimizerConfig(enable_battery_guard=True, battery_guard_min_pct=20)

        ev_lost = guard.evaluate({"battery_online": False, "battery_pct": 85}, True, cfg, now_ts=1.0)
        self.assertEqual([e["type"] for e in ev_lost], ["ac_lost"])

        # AC restored before critical threshold
        ev_ok = guard.evaluate({"battery_online": True, "battery_pct": 84}, True, cfg, now_ts=5.0)
        self.assertEqual([e["type"] for e in ev_ok], ["ac_restored"])

        # AC lost again & drops to critical threshold -> triggers battery_critical
        ev_crit = guard.evaluate({"battery_online": False, "battery_pct": 18}, True, cfg, now_ts=10.0)
        types = [e["type"] for e in ev_crit]
        self.assertIn("ac_lost", types)
        self.assertIn("battery_critical", types)


if __name__ == "__main__":
    unittest.main()

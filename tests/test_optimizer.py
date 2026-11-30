"""Automated unit, safety-sequence, and GUI smoke tests for afk_optimizer."""

from __future__ import annotations

import contextlib
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer import core, ui  # noqa: E402


class OptimizerEngineTests(unittest.TestCase):
    def _base_patches(self, td_path: Path, events: list[str]) -> list[mock._patch]:
        return [
            mock.patch.object(core, "BACKUP_FILE", td_path / "state_backup.json"),
            mock.patch.object(core, "LOG_FILE", td_path / "test.log"),
            mock.patch.object(
                core,
                "get_active_power_scheme",
                return_value=("381b4222-f694-41f0-9685-ff5bb260df2e", "Balanced"),
            ),
            mock.patch.object(
                core,
                "get_current_display_mode",
                return_value={"width": 2560, "height": 1600, "refresh_rate": 180, "bits_per_pel": 32},
            ),
            mock.patch.object(core, "get_brightness", return_value=100),
            mock.patch.object(
                core,
                "find_processes_by_name",
                return_value=[{"pid": 28556, "name": "TaskBarHero.exe", "path": "TaskBarHero.exe"}],
            ),
            mock.patch.object(
                core,
                "get_process_state",
                return_value={"pid": 28556, "priority_class": 32, "affinity_mask": 0xFFFFFF, "system_mask": 0xFFFFFF},
            ),
            mock.patch.object(
                core,
                "get_cpu_topology",
                return_value={"p_cores": list(range(16)), "e_cores": list(range(16, 24)), "all": list(range(24))},
            ),
            mock.patch.object(
                core,
                "ensure_afk_power_plan",
                side_effect=lambda g, m: (events.append(f"plan_on:{m}"), ("aaaa-afk", "OK"))[1],
            ),
            mock.patch.object(
                core,
                "restore_power_plan",
                side_effect=lambda g: (events.append(f"plan_off:{g}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "apply_process_optimization",
                side_effect=lambda **kw: (events.append(f"proc:{kw['affinity_mask']:X}:{kw['enable_ecoqos']}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "lock_gpu_clocks",
                side_effect=lambda a, b: (events.append(f"gpu_on:{a}-{b}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "reset_gpu_clocks",
                side_effect=lambda: (events.append("gpu_off"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "set_display_refresh_rate",
                side_effect=lambda hz: (events.append(f"hz:{hz}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "set_brightness",
                side_effect=lambda b: (events.append(f"br:{b}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "stop_background_app",
                side_effect=lambda k: (
                    events.append(f"stop_app:{k}"),
                    {"key": k, "label": "Lively Wallpaper", "launch_type": "store_aumid", "target": core.LIVELY_STORE_AUMID},
                )[1],
            ),
            mock.patch.object(
                core,
                "restart_background_app",
                side_effect=lambda e: (events.append(f"start_app:{e['key']}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "set_keep_awake",
                side_effect=lambda en: (events.append(f"awake:{en}"), True)[1],
            ),
            mock.patch.object(
                core,
                "stop_macro_process",
                side_effect=lambda p: (events.append(f"stop_macro:{p}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "graceful_close_process",
                side_effect=lambda n, wait_seconds=10: (events.append(f"close_game:{n}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "initiate_safe_shutdown",
                side_effect=lambda delay_seconds=30: (events.append(f"shutdown:{delay_seconds}"), (True, "OK"))[1],
            ),
            mock.patch.object(core.time, "sleep"),
        ]

    def test_enable_idempotent_and_full_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            events: list[str] = []
            with contextlib.ExitStack() as stack:
                for p in self._base_patches(Path(td), events):
                    stack.enter_context(p)
                cfg = core.OptimizerConfig(macro_exe_path="tinytask.exe")
                eng = core.AFKOptimizerEngine(cfg)

                self.assertFalse(eng.is_afk_active())
                ok, _ = eng.enable_afk()
                self.assertTrue(ok)
                self.assertTrue(eng.is_afk_active())

                # Second call must be idempotent and never overwrite state_backup.json
                count_before = len(events)
                ok2, _ = eng.enable_afk()
                self.assertTrue(ok2)
                self.assertEqual(len(events), count_before)

                # Restore must revert every single setting cleanly
                ok3, _ = eng.disable_afk()
                self.assertTrue(ok3)
                self.assertFalse(eng.is_afk_active())

                self.assertIn("proc:F0000:True", events)
                self.assertIn("proc:FFFFFF:False", events)
                self.assertIn("gpu_off", events)
                self.assertIn("plan_off:381b4222-f694-41f0-9685-ff5bb260df2e", events)
                self.assertIn("hz:180", events)
                self.assertIn("br:100", events)
                self.assertIn("start_app:lively", events)
                self.assertIn("stop_macro:tinytask.exe", events)

    def test_safe_shutdown_sequence_order(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            events: list[str] = []
            with contextlib.ExitStack() as stack:
                for p in self._base_patches(Path(td), events):
                    stack.enter_context(p)
                cfg = core.OptimizerConfig(macro_exe_path="tinytask.exe")
                eng = core.AFKOptimizerEngine(cfg)
                eng.enable_afk()
                events.clear()

                ok, _ = eng.restore_and_safe_shutdown(delay_seconds=30)
                self.assertTrue(ok)
                self.assertFalse(eng.is_afk_active())
                self.assertNotIn("start_app:lively", events)

                self.assertEqual(events[0], "stop_macro:tinytask.exe")
                self.assertLess(events.index("gpu_off"), events.index("close_game:TaskBarHero.exe"))
                self.assertLess(events.index("plan_off:381b4222-f694-41f0-9685-ff5bb260df2e"), events.index("close_game:TaskBarHero.exe"))
                self.assertLess(events.index("hz:180"), events.index("close_game:TaskBarHero.exe"))
                self.assertLess(events.index("close_game:TaskBarHero.exe"), events.index("shutdown:30"))

    def test_ac_display_timeout_never_modified(self) -> None:
        src = (SRC_DIR / "afk_optimizer" / "core.py").read_text(encoding="utf-8")
        self.assertNotIn("3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e", src)
        self.assertNotIn("7516b95f-f776-4464-8c53-06167f40cc99", src)


class DesktopGuiSmokeTests(unittest.TestCase):
    def test_winui_pages_timer_and_telemetry(self) -> None:
        sample = {
            "gpu_temp_c": 42,
            "gpu_power_w": 10.1,
            "gpu_pstate": "P4",
            "gpu_clock_mhz": 240,
            "gpu_vram_used_mb": 1896,
            "gpu_vram_total_mb": 8151,
            "cpu_total_pct": 14,
            "cpu_perf_pct": 58,
            "tbh_running": True,
            "tbh_ram_mb": 590,
            "tbh_cpu_thread_pct": 50,
            "display_hz": 60,
            "brightness_pct": 5,
            "power_plan_name": "TaskbarHero AFK",
            "battery_pct": 100,
            "battery_full_mwh": 78000,
            "battery_online": True,
        }
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with mock.patch.object(core, "CONFIG_FILE", td_path / "config.json"), \
                 mock.patch.object(core, "BACKUP_FILE", td_path / "state_backup.json"), \
                 mock.patch.object(core, "LOG_FILE", td_path / "test.log"), \
                 mock.patch.object(ui, "read_telemetry", return_value=sample), \
                 mock.patch.object(ui, "abort_shutdown", return_value=(True, "Aborted")):
                root = tk.Tk()
                root.withdraw()
                gui = ui.AFKOptimizerApp(root)

                for page in ("control", "settings", "log", "control"):
                    gui._switch_page(page)
                    root.update()

                gui._apply_preset_hours(6)
                self.assertEqual(gui.var_timer_hours.get(), 6)
                gui._on_timer_toggle()
                self.assertIsNotNone(gui.timer_target_dt)
                gui._update_timer_label()
                gui._on_timer_toggle()
                self.assertIsNone(gui.timer_target_dt)

                gui.shutdown_pending = True
                gui._sync_timer_ui()
                gui._on_abort_shutdown()
                self.assertFalse(gui.shutdown_pending)

                gui._update_telemetry_ui(sample)
                root.update()
                gui.stop_event.set()
                root.destroy()


if __name__ == "__main__":
    unittest.main()

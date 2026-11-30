"""Unit & interaction smoke tests for afk_optimizer.ui."""

from __future__ import annotations

import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer import core, ui  # noqa: E402


class DesktopGuiTests(unittest.TestCase):
    def _sample_telemetry(self, external: bool = True, temp_c: int = 42) -> dict:
        prof = core.parse_display_connections([5] if external else [11], not external)
        return {
            "gpu_temp_c": temp_c,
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
            "display_hz": 240 if external else 180,
            "display_res": "1920x1080" if external else "2560x1600",
            "display_profile": prof,
            "brightness_pct": None if external else 100,
            "power_plan_name": "Balanced",
            "battery_pct": 100,
            "battery_full_mwh": 78000,
            "battery_online": True,
        }

    def test_pages_settings_timer_macro_and_telemetry_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            telem_ext = self._sample_telemetry(external=True, temp_c=42)
            telem_hot = self._sample_telemetry(external=False, temp_c=74)

            with mock.patch.object(core, "CONFIG_FILE", td_path / "config.json"), \
                 mock.patch.object(core, "BACKUP_FILE", td_path / "state_backup.json"), \
                 mock.patch.object(core, "LOG_FILE", td_path / "test.log"), \
                 mock.patch.object(ui, "read_telemetry", return_value=telem_ext), \
                 mock.patch.object(ui, "abort_shutdown", return_value=(True, "Đã hủy lệnh tắt máy")), \
                 mock.patch.object(ui, "stop_macro_process", return_value=(True, "Đã tắt Macro")) as mock_stop_macro:
                root = tk.Tk()
                root.withdraw()
                gui = ui.AFKOptimizerApp(root)

                # Switch across all 3 WinUI pages
                for page in ("control", "settings", "log", "control"):
                    gui._switch_page(page)
                    self.assertEqual(gui.current_page, page)
                    root.update()

                # Display profile mode & Standby persistence
                gui.var_display_mode.set("external")
                gui.var_ext_standby.set(True)
                gui.var_macro_path.set("tinytask.exe")
                gui._save_config()
                reloaded = core.OptimizerConfig.load()
                self.assertEqual(reloaded.display_profile_mode, "external")
                self.assertTrue(reloaded.enable_external_standby_on_afk)
                self.assertEqual(reloaded.macro_exe_path, "tinytask.exe")

                # Stop Macro Now action
                gui._on_stop_macro_now()
                mock_stop_macro.assert_called_once_with("tinytask.exe")

                # Timer presets, countdown start, label update, cancel, and clock mode
                gui._apply_preset_hours(8)
                self.assertEqual(gui.var_timer_hours.get(), 8)
                gui._on_timer_toggle()
                self.assertIsNotNone(gui.timer_target_dt)
                gui._update_timer_label()
                self.assertIn("Còn", gui.lbl_timer_status.cget("text"))
                gui._on_timer_toggle()
                self.assertIsNone(gui.timer_target_dt)

                gui.var_timer_mode.set("clock")
                gui.var_clock_hour.set(6)
                gui.var_clock_minute.set(30)
                gui._on_timer_toggle()
                self.assertIsNotNone(gui.timer_target_dt)
                self.assertEqual((gui.timer_target_dt.hour, gui.timer_target_dt.minute), (6, 30))
                gui._on_timer_toggle()

                # Abort shutdown button workflow
                gui.shutdown_pending = True
                gui._sync_timer_ui()
                gui._on_abort_shutdown()
                self.assertFalse(gui.shutdown_pending)

                # Telemetry rendering for external HDMI vs internal laptop + thermal alert
                gui._update_telemetry_ui(telem_ext)
                self.assertEqual(gui.metric_labels["display_out"].cget("text"), "Màn rời (HDMI)")
                self.assertEqual(gui.metric_labels["display_hz"].cget("text"), "240 Hz")

                with mock.patch.object(gui.engine, "is_afk_active", return_value=True):
                    gui._update_telemetry_ui(telem_hot)
                    self.assertEqual(gui.metric_labels["display_out"].cget("text"), "Màn hình laptop")
                    self.assertTrue(gui.thermal_warned)

                root.update()
                gui.stop_event.set()
                root.destroy()


if __name__ == "__main__":
    unittest.main()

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
            "gpu_vram_used_mb": 1500,
            "gpu_vram_total_mb": 8192,
            "cpu_total_pct": 14,
            "cpu_perf_pct": 58,
            "tbh_running": True,
            "tbh_ram_mb": 500,
            "tbh_cpu_thread_pct": 50,
            "display_hz": 240 if external else 180,
            "display_res": "1920x1080" if external else "2560x1600",
            "display_profile": prof,
            "brightness_pct": None if external else 100,
            "power_plan_name": "Balanced",
            "battery_pct": 100,
            "battery_full_mwh": 60000,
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

                # Display profile mode, FPS mode & Standby persistence
                gui.var_display_mode.set("external")
                gui.var_ext_standby.set(True)
                gui.var_game_fps_mode.set("keep")
                gui.var_macro_path.set("tinytask.exe")
                gui._save_config()
                reloaded = core.OptimizerConfig.load()
                self.assertEqual(reloaded.display_profile_mode, "external")
                self.assertTrue(reloaded.enable_external_standby_on_afk)
                self.assertEqual(reloaded.game_fps_mode, "keep")
                self.assertEqual(reloaded.macro_exe_path, "tinytask.exe")

                gui.var_game_fps_mode.set("cap_30")
                gui._save_config()
                self.assertEqual(core.OptimizerConfig.load().game_fps_mode, "cap_30")

                # Stop Macro Now action
                gui._on_stop_macro_now()
                mock_stop_macro.assert_called_once_with("tinytask.exe")

                # Timer presets, countdown start, label update, cancel, and clock mode
                gui._apply_preset_hours(8)
                self.assertEqual(gui.var_timer_hours.get(), "8")
                gui._on_timer_toggle()
                self.assertIsNotNone(gui.timer_target_dt)
                gui._update_timer_label()
                self.assertIn("Còn", gui.lbl_timer_status.cget("text"))
                gui._on_timer_toggle()
                self.assertIsNone(gui.timer_target_dt)

                # Regression test: leading-zero '09' and '08' (invalid Tcl octals!) and empty spinbox must NEVER crash
                gui.var_timer_mode.set("clock")
                gui.var_clock_hour.set("09")
                gui.var_clock_minute.set("08")
                gui.var_timer_hours.set("")
                gui._save_config()
                self.assertEqual(gui.config.timer_clock_hour, 9)
                self.assertEqual(gui.config.timer_clock_minute, 8)
                gui._on_timer_toggle()
                self.assertIsNotNone(gui.timer_target_dt)
                self.assertEqual((gui.timer_target_dt.hour, gui.timer_target_dt.minute), (9, 8))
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

    def test_log_autoload_on_startup_live_sync_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            log_path = td_path / "afk_optimizer.log"
            log_path.write_text(
                "[2026-11-30 06:51:28] Đã khôi phục 100% trạng thái ban đầu\n"
                "[2026-11-30 06:51:33] Đã lên lịch tắt máy an toàn sau 30 giây\n",
                encoding="utf-8",
            )
            with mock.patch.object(core, "CONFIG_FILE", td_path / "config.json"), \
                 mock.patch.object(core, "BACKUP_FILE", td_path / "state_backup.json"), \
                 mock.patch.object(core, "LOG_FILE", log_path), \
                 mock.patch.object(ui, "read_telemetry", return_value={}):
                root = tk.Tk()
                root.withdraw()
                gui = ui.AFKOptimizerApp(root)

                # Must immediately show full existing log file contents on open
                shown = gui.txt_log.get("1.0", tk.END)
                self.assertIn("06:51:28", shown)
                self.assertIn("06:51:33", shown)
                self.assertIn("06:51:33", gui.lbl_last_event.cget("text"))

                # External append (e.g. from CLI script) must sync automatically
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write("[2026-11-30 10:40:00] External CLI update\n")
                gui._reload_log_from_file()
                self.assertIn("External CLI update", gui.txt_log.get("1.0", tk.END))

                # Clear button must truncate both UI and log file
                gui._clear_log()
                self.assertEqual(gui.txt_log.get("1.0", tk.END).strip(), "")
                self.assertEqual(log_path.read_text(encoding="utf-8"), "")

                gui.stop_event.set()
                root.destroy()

    def test_theme_switch_settings_search_and_log_filters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            telem = self._sample_telemetry(external=True, temp_c=45)
            log_path = td_path / "afk_optimizer.log"
            log_path.write_text(
                "[2026-12-27 02:00:00] Đã bật chế độ treo máy\n"
                "[2026-12-27 02:10:00] Cảnh báo nhiệt độ GPU đạt 74 °C\n"
                "[2026-12-27 02:20:00] Đã khôi phục 100% trạng thái ban đầu\n",
                encoding="utf-8",
            )
            with mock.patch.object(core, "CONFIG_FILE", td_path / "config.json"), \
                 mock.patch.object(core, "BACKUP_FILE", td_path / "state_backup.json"), \
                 mock.patch.object(core, "LOG_FILE", log_path), \
                 mock.patch.object(ui, "read_telemetry", return_value=telem):
                root = tk.Tk()
                root.withdraw()
                gui = ui.AFKOptimizerApp(root)
                gui._update_telemetry_ui(telem)

                # Settings live search switches to settings page and filters cards
                gui._on_settings_search("nvidia")
                self.assertEqual(gui.current_page, "settings")
                self.assertEqual(gui._lbl_settings_empty.winfo_manager(), "")
                gui._on_settings_search("zzz_no_such_setting_xyz")
                self.assertEqual(gui._lbl_settings_empty.winfo_manager(), "pack")
                gui._on_settings_search("")
                self.assertEqual(gui._lbl_settings_empty.winfo_manager(), "")

                # Theme switch preserves page, timer, and cached telemetry
                gui._apply_preset_hours(4)
                gui._on_timer_toggle()
                saved_target = gui.timer_target_dt
                gui._switch_page("log")
                gui._apply_theme("light")
                self.assertEqual(gui.theme.name, "light")
                self.assertEqual(gui.current_page, "log")
                self.assertEqual(gui.timer_target_dt, saved_target)
                self.assertEqual(gui.metric_labels["display_out"].cget("text"), "Màn rời (HDMI)")
                self.assertEqual(core.OptimizerConfig.load().ui_theme, "light")

                gui._toggle_theme_quick()
                self.assertEqual(gui.theme.name, "dark")

                # Log filters work without mutating file
                gui.var_log_filter.set("warn")
                gui._render_log_view()
                warn_txt = gui.txt_log.get("1.0", tk.END)
                self.assertIn("Cảnh báo", warn_txt)
                self.assertNotIn("02:20:00", warn_txt)

                gui.var_log_filter.set("restore")
                gui._render_log_view()
                res_txt = gui.txt_log.get("1.0", tk.END)
                self.assertIn("khôi phục", res_txt)
                self.assertNotIn("02:10:00", res_txt)

                gui.var_log_filter.set("all")
                gui._render_log_view()
                gui._copy_log()
                self.assertIn("02:00:00", gui.txt_log.get("1.0", tk.END))

                gui._on_timer_toggle()  # cancel timer cleanly
                gui.stop_event.set()
                root.destroy()

    def test_system_page_sparklines_presets_custom_apps_and_theme_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            telem = self._sample_telemetry(external=True, temp_c=46)
            telem["ram_used_mb"] = 12000
            telem["ram_total_mb"] = 32000
            telem["ram_used_pct"] = 37.5
            telem["uptime_sec"] = 3600

            with mock.patch.object(core, "CONFIG_FILE", td_path / "config.json"), \
                 mock.patch.object(core, "BACKUP_FILE", td_path / "state_backup.json"), \
                 mock.patch.object(core, "LOG_FILE", td_path / "test.log"), \
                 mock.patch.object(ui, "read_telemetry", return_value=telem), \
                 mock.patch.object(ui, "read_static_hardware_info", return_value={"system": {"hostname": "DEMO-PC"}, "cpu": {"name": "Demo CPU"}}):
                root = tk.Tk()
                root.withdraw()
                gui = ui.AFKOptimizerApp(root, enable_tray=False)

                gui._switch_page("system", animate=False)
                self.assertEqual(gui.current_page, "system")
                gui._update_telemetry_ui(telem)
                self.assertEqual(len(gui._spark_history["gpu_temp"]), 1)
                self.assertEqual(len(gui._spark_history["ram_pct"]), 1)

                gui._copy_hardware_report()

                # Presets apply & update config cleanly
                gui._on_preset_selected("night")
                self.assertEqual(gui.config.cpu_max_state_percent, 45)
                self.assertEqual(gui.config.audio_mute_mode, "app")
                self.assertEqual(gui.var_preset.get(), "night")

                # Custom app persistence & removal
                gui._custom_apps.append("C:\\Apps\\Spotify.exe")
                gui._save_config()
                gui._refresh_custom_apps_ui()
                self.assertIn("C:\\Apps\\Spotify.exe", core.OptimizerConfig.load().custom_background_apps)
                gui._remove_custom_app("C:\\Apps\\Spotify.exe")
                self.assertEqual(core.OptimizerConfig.load().custom_background_apps, [])

                # Theme switch preserves system page + sparkline history
                gui._apply_theme("light")
                self.assertEqual(gui.current_page, "system")
                self.assertEqual(len(gui._spark_history["gpu_temp"]), 1)
                self.assertEqual(len(gui.spark_charts["gpu_temp"]._values), 1)

                # Resize only updates active page geometry; hidden pages sync lazily on switch
                class _FakeEvt:
                    def __init__(self, w: int, h: int) -> None:
                        self.width = w
                        self.height = h

                gui._on_pages_host_configure(_FakeEvt(960, 740))
                self.assertEqual(gui._page_sizes["system"], (960, 740))
                self.assertNotEqual(gui._page_sizes["settings"], (960, 740))
                self.assertNotEqual(gui._page_sizes["log"], (960, 740))
                gui._switch_page("settings", animate=False)
                self.assertEqual(gui._page_sizes["settings"], (960, 740))

                # Trailing debounce flush updates active page immediately and cancels cleanly
                gui._stage_size = (1024, 780)
                gui._flush_stage_resize()
                self.assertEqual(gui._page_sizes["settings"], (1024, 780))
                gui._cancel_stage_resize()
                self.assertIsNone(gui._resize_after_id)

                gui.stop_event.set()
                root.destroy()


if __name__ == "__main__":
    unittest.main()

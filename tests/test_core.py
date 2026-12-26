"""Comprehensive unit tests for afk_optimizer.__init__ and afk_optimizer.core."""

from __future__ import annotations

import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import afk_optimizer  # noqa: E402
from afk_optimizer import audio, core  # noqa: E402


class PackageAndConfigTests(unittest.TestCase):
    def test_package_version_is_1_2_0(self) -> None:
        self.assertEqual(afk_optimizer.__version__, "1.2.0")

    def test_config_roundtrip_and_corrupt_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            with mock.patch.object(core, "CONFIG_FILE", cfg_path):
                cfg = core.OptimizerConfig.load()
                self.assertTrue(cfg_path.exists())
                self.assertEqual(cfg.cpu_max_state_percent, 50)
                self.assertEqual(cfg.display_profile_mode, "auto")

                cfg.cpu_max_state_percent = 55
                cfg.macro_exe_path = "tinytask.exe"
                cfg.display_profile_mode = "external"
                cfg.save()

                reloaded = core.OptimizerConfig.load()
                self.assertEqual(reloaded.cpu_max_state_percent, 55)
                self.assertEqual(reloaded.macro_exe_path, "tinytask.exe")
                self.assertEqual(reloaded.display_profile_mode, "external")

                # Corrupt JSON must gracefully fall back to defaults
                cfg_path.write_text("{invalid json", encoding="utf-8")
                fallback = core.OptimizerConfig.load()
                self.assertEqual(fallback.cpu_max_state_percent, 50)


class DisplayAndMacroHelpersTests(unittest.TestCase):
    def test_parse_display_connections_all_modes(self) -> None:
        hdmi = core.parse_display_connections([5], False)
        self.assertEqual(hdmi["mode"], "external_only")
        self.assertEqual(hdmi["label"], "Màn rời (HDMI)")
        self.assertFalse(hdmi["external_is_dp"])

        dp = core.parse_display_connections([10], False)
        self.assertEqual(dp["mode"], "external_only")
        self.assertEqual(dp["label"], "Màn rời (DisplayPort)")
        self.assertTrue(dp["external_is_dp"])

        laptop = core.parse_display_connections([11], True)
        self.assertEqual(laptop["mode"], "internal_only")
        self.assertEqual(laptop["label"], "Màn hình laptop")

        dual = core.parse_display_connections([11, 5], True)
        self.assertEqual(dual["mode"], "dual")
        self.assertTrue(dual["has_internal"] and dual["has_external"])

        unknown = core.parse_display_connections([], False)
        self.assertEqual(unknown["mode"], "unknown")

    def test_resolve_effective_display_mode(self) -> None:
        detected_ext = {"mode": "external_only"}
        detected_lap = {"mode": "internal_only"}
        self.assertEqual(core.resolve_effective_display_mode("auto", detected_ext), "external_only")
        self.assertEqual(core.resolve_effective_display_mode("auto", detected_lap), "internal_only")
        self.assertEqual(core.resolve_effective_display_mode("laptop", detected_ext), "internal_only")
        self.assertEqual(core.resolve_effective_display_mode("external", detected_lap), "external_only")

    def test_stop_macro_process_gentle_and_force(self) -> None:
        ok_empty, _ = core.stop_macro_process("")
        self.assertFalse(ok_empty)

        with mock.patch.object(core, "find_processes_by_name", return_value=[]):
            ok_none, msg = core.stop_macro_process("tinytask.exe")
            self.assertTrue(ok_none)
            self.assertIn("không chạy", msg)

        # Gentle stop succeeds after first poll
        with mock.patch.object(
            core,
            "find_processes_by_name",
            side_effect=[[{"pid": 777, "name": "tinytask.exe", "path": "C:\\Tools\\tinytask.exe"}], []],
        ), mock.patch.object(core, "_run_cmd", return_value=(0, "", "")) as mock_cmd:
            ok_g, _ = core.stop_macro_process("C:\\Tools\\tinytask.exe", wait_seconds=1)
            self.assertTrue(ok_g)
            mock_cmd.assert_called_once_with(["taskkill", "/PID", "777"])

        # Force stop triggers if process remains looping
        proc_list = [{"pid": 888, "name": "tinytask.exe", "path": "C:\\Tools\\tinytask.exe"}]
        with mock.patch.object(core, "find_processes_by_name", return_value=proc_list), \
             mock.patch.object(core, "_run_cmd", return_value=(0, "", "")) as mock_cmd, \
             mock.patch.object(core.time, "monotonic", side_effect=[0.0, 2.0]), \
             mock.patch.object(core.time, "sleep"):
            ok_f, _ = core.stop_macro_process("C:\\Tools\\tinytask.exe", wait_seconds=1)
            self.assertTrue(ok_f)
            self.assertIn(mock.call(["taskkill", "/PID", "888", "/T", "/F"]), mock_cmd.call_args_list)

    def test_graceful_close_and_shutdown_wrappers(self) -> None:
        with mock.patch.object(
            core,
            "find_processes_by_name",
            side_effect=[[{"pid": 123, "name": "TaskBarHero.exe", "path": ""}], []],
        ), mock.patch.object(core, "_run_cmd", return_value=(0, "", "")) as mock_cmd:
            ok, _ = core.graceful_close_process("TaskBarHero.exe", wait_seconds=2)
            self.assertTrue(ok)
            mock_cmd.assert_called_once_with(["taskkill", "/IM", "TaskBarHero.exe"])

        with mock.patch.object(core, "_run_cmd", return_value=(0, "", "")) as mock_cmd:
            ok_sd, _ = core.initiate_safe_shutdown(delay_seconds=30)
            self.assertTrue(ok_sd)
            args = mock_cmd.call_args[0][0]
            self.assertEqual(args[:4], ["shutdown", "/s", "/t", "30"])
            self.assertNotIn("/f", args)

            ok_ab, _ = core.abort_shutdown()
            self.assertTrue(ok_ab)
            mock_cmd.assert_called_with(["shutdown", "/a"])

    def test_ac_display_timeout_never_modified_in_source(self) -> None:
        src = (SRC_DIR / "afk_optimizer" / "core.py").read_text(encoding="utf-8")
        self.assertNotIn("3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e", src)
        self.assertNotIn("7516b95f-f776-4464-8c53-06167f40cc99", src)

    def test_log_file_append_read_signature_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "afk_optimizer.log"
            with mock.patch.object(core, "LOG_FILE", log_path):
                self.assertEqual(core.read_log_file(), "")
                self.assertEqual(core.get_log_file_signature(), (0, 0))

                core.append_log("Line 1")
                core.append_log("Line 2")
                content = core.read_log_file()
                self.assertIn("Line 1", content)
                self.assertIn("Line 2", content)
                self.assertGreater(core.get_log_file_signature()[1], 0)
                self.assertEqual(len(core.read_log_file(max_lines=1).splitlines()), 1)

                core.clear_log_file()
                self.assertEqual(core.read_log_file(), "")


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
                "detect_display_profile",
                return_value={
                    "mode": "internal_only",
                    "label": "Màn hình laptop",
                    "connection": "eDP",
                    "has_internal": True,
                    "has_external": False,
                    "external_is_dp": False,
                },
            ),
            mock.patch.object(
                core,
                "find_processes_by_name",
                return_value=[{"pid": 1001, "name": "TaskBarHero.exe", "path": "TaskBarHero.exe"}],
            ),
            mock.patch.object(
                core,
                "get_process_state",
                return_value={"pid": 1001, "priority_class": 32, "affinity_mask": 0xFFFFFF, "system_mask": 0xFFFFFF},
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
                side_effect=lambda **kw: (events.append(f"proc:{kw['pid']}:{kw['affinity_mask']:X}:{kw['enable_ecoqos']}"), (True, "OK"))[1],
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
                "apply_game_fps_limit",
                side_effect=lambda exe, fps: (
                    events.append(f"fps_on:{exe}:{fps}"),
                    (True, {"exe_name": exe.lower(), "prev_settings": {}}, "OK"),
                )[1],
            ),
            mock.patch.object(
                core,
                "restore_game_fps_limit",
                side_effect=lambda snap: (events.append("fps_off"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "set_display_refresh_rate",
                side_effect=lambda hz, prefer_highest_fallback=False: (
                    events.append(f"hz:{hz}:hi={prefer_highest_fallback}"),
                    (True, "OK"),
                )[1],
            ),
            mock.patch.object(
                core,
                "set_brightness",
                side_effect=lambda b: (events.append(f"br:{b}"), (True, "OK"))[1],
            ),
            mock.patch.object(
                core,
                "put_monitor_standby",
                side_effect=lambda: (events.append("standby"), (True, "OK"))[1],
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
            mock.patch.object(
                audio,
                "mute_process_audio",
                side_effect=lambda pids: (events.append(f"mute_app:{pids}"), (True, {"mode": "app", "prev_sessions": {str(p): False for p in pids}}, "OK"))[1],
            ),
            mock.patch.object(
                audio,
                "mute_master_audio",
                side_effect=lambda: (events.append("mute_master"), (True, {"mode": "master", "prev_muted": False}, "OK"))[1],
            ),
            mock.patch.object(
                audio,
                "restore_audio_mute",
                side_effect=lambda snap: (events.append("unmute"), (True, "OK"))[1],
            ),
            mock.patch.object(core.time, "sleep"),
        ]

    def test_enable_idempotent_reapply_and_full_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            events: list[str] = []
            with contextlib.ExitStack() as stack:
                for p in self._base_patches(Path(td), events):
                    stack.enter_context(p)
                cfg = core.OptimizerConfig(macro_exe_path="tinytask.exe")
                eng = core.AFKOptimizerEngine(cfg)

                ok, _ = eng.enable_afk()
                self.assertTrue(ok)
                self.assertTrue(eng.is_afk_active())

                # Calling enable_afk twice must not overwrite snapshot
                prev = len(events)
                ok2, _ = eng.enable_afk()
                self.assertTrue(ok2)
                self.assertEqual(len(events), prev)

                # If game restarts under a new PID while AFK is active, reapply catches it
                with mock.patch.object(
                    core,
                    "find_processes_by_name",
                    return_value=[{"pid": 99999, "name": "TaskBarHero.exe", "path": "TaskBarHero.exe"}],
                ), mock.patch.object(
                    core,
                    "get_process_state",
                    return_value={"pid": 99999, "priority_class": 32, "affinity_mask": 0xFFFFFF, "system_mask": 0xFFFFFF},
                ):
                    eng.reapply_process_if_active()
                self.assertIn("proc:99999:F0000:True", events)

                ok3, _ = eng.disable_afk()
                self.assertTrue(ok3)
                self.assertFalse(eng.is_afk_active())
                self.assertIn("proc:1001:FFFFFF:False", events)
                self.assertIn("gpu_off", events)
                self.assertIn("fps_on:TaskBarHero.exe:30", events)
                self.assertIn("fps_off", events)

    def test_keep_original_fps_skips_nvidia_fps_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            events: list[str] = []
            with contextlib.ExitStack() as stack:
                for p in self._base_patches(Path(td), events):
                    stack.enter_context(p)
                cfg = core.OptimizerConfig(game_fps_mode="keep")
                eng = core.AFKOptimizerEngine(cfg)

                ok, _ = eng.enable_afk()
                self.assertTrue(ok)
                self.assertFalse(any(e.startswith("fps_on:") for e in events))

                ok2, _ = eng.disable_afk()
                self.assertTrue(ok2)
                self.assertNotIn("fps_off", events)

    def test_external_only_mode_skips_brightness_and_triggers_standby(self) -> None:
        hdmi = core.parse_display_connections([5], False)
        with tempfile.TemporaryDirectory() as td:
            events: list[str] = []
            with contextlib.ExitStack() as stack:
                for p in self._base_patches(Path(td), events):
                    stack.enter_context(p)
                stack.enter_context(mock.patch.object(core, "get_brightness", return_value=None))
                stack.enter_context(mock.patch.object(core, "detect_display_profile", return_value=hdmi))
                stack.enter_context(
                    mock.patch.object(
                        core,
                        "get_current_display_mode",
                        return_value={"width": 1920, "height": 1080, "refresh_rate": 240, "bits_per_pel": 32},
                    )
                )
                cfg = core.OptimizerConfig(display_profile_mode="auto", enable_external_standby_on_afk=True)
                eng = core.AFKOptimizerEngine(cfg)

                ok, _ = eng.enable_afk()
                self.assertTrue(ok)
                self.assertIn("hz:60:hi=False", events)
                self.assertIn("standby", events)
                self.assertFalse(any(e.startswith("br:") for e in events))

                ok2, _ = eng.disable_afk()
                self.assertTrue(ok2)
                self.assertIn("hz:240:hi=True", events)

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
                self.assertLess(events.index("hz:180:hi=True"), events.index("close_game:TaskBarHero.exe"))
                self.assertLess(events.index("close_game:TaskBarHero.exe"), events.index("shutdown:30"))

    def test_protected_process_blocklist_and_custom_apps(self) -> None:
        self.assertTrue(core.is_protected_process_name("explorer.exe"))
        self.assertTrue(core.is_protected_process_name("C:\\Games\\TaskBarHero.exe"))
        self.assertTrue(core.is_protected_process_name("AnyDesk.exe"))
        self.assertTrue(core.is_protected_process_name("rustdesk.exe"))
        self.assertFalse(core.is_protected_process_name("C:\\Apps\\Spotify.exe"))
        self.assertIsNone(core.stop_custom_background_app("explorer.exe"))

    def test_custom_apps_audio_mute_and_emergency_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            events: list[str] = []
            with contextlib.ExitStack() as stack:
                for p in self._base_patches(Path(td), events):
                    stack.enter_context(p)
                stack.enter_context(
                    mock.patch.object(
                        core,
                        "stop_custom_background_app",
                        side_effect=lambda a: (events.append(f"stop_custom:{a}"), {"key": "custom:spotify.exe", "label": "spotify.exe", "launch_type": "exe", "target": a})[1],
                    )
                )
                cfg = core.OptimizerConfig(
                    macro_exe_path="tinytask.exe",
                    custom_background_apps=["C:\\Apps\\Spotify.exe", "explorer.exe"],
                    audio_mute_mode="master",
                )
                eng = core.AFKOptimizerEngine(cfg)
                ok, _ = eng.enable_afk()
                self.assertTrue(ok)
                self.assertIn("stop_custom:C:\\Apps\\Spotify.exe", events)
                self.assertNotIn("stop_custom:explorer.exe", events)
                self.assertIn("mute_master", events)

                events.clear()
                ok_emg, _ = eng.execute_emergency_protection("Quá nhiệt GPU khẩn cấp", do_shutdown=True)
                self.assertTrue(ok_emg)
                self.assertFalse(eng.is_afk_active())
                self.assertEqual(events[0], "stop_macro:tinytask.exe")
                self.assertIn("unmute", events)
                self.assertLess(events.index("gpu_off"), events.index("close_game:TaskBarHero.exe"))
                self.assertLess(events.index("close_game:TaskBarHero.exe"), events.index("shutdown:30"))


if __name__ == "__main__":
    unittest.main()

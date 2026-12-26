"""Unit tests for afk_optimizer.cli (on, off, off --shutdown, status, elevation)."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer import cli, core  # noqa: E402


class CliTests(unittest.TestCase):
    def test_status_outputs_valid_json(self) -> None:
        fake_telem = {"gpu_temp_c": 42, "display_hz": 60}
        with mock.patch.object(cli.OptimizerConfig, "load", return_value=core.OptimizerConfig()), \
             mock.patch.object(cli.AFKOptimizerEngine, "is_afk_active", return_value=True), \
             mock.patch.object(cli, "is_admin", return_value=True), \
             mock.patch.object(cli, "read_telemetry", return_value=fake_telem):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["status"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["afk_active"])
            self.assertTrue(payload["is_admin"])
            self.assertEqual(payload["telemetry"]["gpu_temp_c"], 42)

    def test_status_full_includes_hardware(self) -> None:
        fake_telem = {"gpu_temp_c": 42, "display_profile": {"label": "Màn hình laptop"}}
        fake_hw = {"system": {"hostname": "TEST-PC"}}
        with mock.patch.object(cli.OptimizerConfig, "load", return_value=core.OptimizerConfig()), \
             mock.patch.object(cli.AFKOptimizerEngine, "is_afk_active", return_value=False), \
             mock.patch.object(cli, "is_admin", return_value=False), \
             mock.patch.object(cli, "read_telemetry", return_value=fake_telem), \
             mock.patch("afk_optimizer.sysinfo.read_static_hardware_info", return_value=fake_hw):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["status", "--full"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["hardware"]["system"]["hostname"], "TEST-PC")

    def test_on_command_no_elevate(self) -> None:
        with mock.patch.object(cli.OptimizerConfig, "load", return_value=core.OptimizerConfig()), \
             mock.patch.object(cli, "is_admin", return_value=False), \
             mock.patch.object(cli.AFKOptimizerEngine, "enable_afk", return_value=(True, [])) as mock_on:
            rc = cli.main(["on", "--no-elevate"])
            self.assertEqual(rc, 0)
            mock_on.assert_called_once()

    def test_off_command_restore_only(self) -> None:
        with mock.patch.object(cli.OptimizerConfig, "load", return_value=core.OptimizerConfig()), \
             mock.patch.object(cli, "is_admin", return_value=True), \
             mock.patch.object(cli.AFKOptimizerEngine, "disable_afk", return_value=(True, [])) as mock_off:
            rc = cli.main(["off"])
            self.assertEqual(rc, 0)
            mock_off.assert_called_once()

    def test_off_command_with_shutdown_and_delay(self) -> None:
        with mock.patch.object(cli.OptimizerConfig, "load", return_value=core.OptimizerConfig()), \
             mock.patch.object(cli, "is_admin", return_value=True), \
             mock.patch.object(cli.AFKOptimizerEngine, "restore_and_safe_shutdown", return_value=(True, [])) as mock_sd:
            rc = cli.main(["off", "--shutdown", "--delay", "45"])
            self.assertEqual(rc, 0)
            mock_sd.assert_called_once_with(log_cb=print, delay_seconds=45)

    def test_elevation_forwards_arguments_when_not_admin(self) -> None:
        with mock.patch.object(cli.OptimizerConfig, "load", return_value=core.OptimizerConfig()), \
             mock.patch.object(cli, "is_admin", return_value=False), \
             mock.patch.object(cli, "relaunch_as_admin", return_value=True) as mock_rel:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["off", "--shutdown", "--delay", "20"])
            self.assertEqual(rc, 0)
            mock_rel.assert_called_once_with(
                module_args=["-m", "afk_optimizer.cli", "off", "--no-elevate", "--shutdown", "--delay", "20"]
            )


if __name__ == "__main__":
    unittest.main()

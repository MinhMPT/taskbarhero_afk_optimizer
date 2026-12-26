"""Unit tests for zero-dependency hardware introspection (afk_optimizer.sysinfo)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer import sysinfo  # noqa: E402


class SysinfoTests(unittest.TestCase):
    def test_win32_live_helpers_return_valid_shapes(self) -> None:
        mem = sysinfo.get_memory_status()
        self.assertIn("total_mb", mem)
        self.assertGreater(mem["total_mb"], 0)
        self.assertTrue(0.0 <= mem["used_pct"] <= 100.0)

        up = sysinfo.get_system_uptime_seconds()
        self.assertGreaterEqual(up, 0)
        self.assertEqual(sysinfo.format_uptime(None), "—")
        self.assertEqual(sysinfo.format_uptime(3661), "01:01:01")
        self.assertEqual(sysinfo.format_uptime(90061), "1 ngày 01:01:01")

        pwr = sysinfo.get_system_power_status()
        self.assertIn("ac_online", pwr)
        self.assertIn("battery_present", pwr)

        disks = sysinfo.get_logical_disks()
        self.assertIsInstance(disks, list)
        if disks:
            self.assertIn("drive", disks[0])
            self.assertGreater(disks[0]["total_gb"], 0)

        displays = sysinfo.get_all_display_devices()
        self.assertIsInstance(displays, list)

    def test_priority_and_affinity_formatters(self) -> None:
        self.assertIn("Normal", sysinfo.format_priority_name(0x00000020))
        self.assertIn("Below Normal", sysinfo.format_priority_name(0x00004000))
        self.assertEqual(sysinfo.format_priority_name(None), "—")

        topo = {"p_cores": list(range(8)), "e_cores": list(range(8, 16)), "all": list(range(16))}
        self.assertIn("Toàn bộ 16 luồng", sysinfo.format_affinity_summary(0xFFFF, topo))
        self.assertIn("4 E-Core", sysinfo.format_affinity_summary(0x0F00, topo))
        self.assertIn("2 P-Core", sysinfo.format_affinity_summary(0x0003, topo))
        self.assertIn("2 P-Core + 2 E-Core", sysinfo.format_affinity_summary(0x0303, topo))

    def test_static_hardware_graceful_fallback_without_cim(self) -> None:
        with mock.patch.object(sysinfo, "_run_ps", return_value=(-1, "", "CIM unavailable")), \
             mock.patch.object(sysinfo, "_query_nvidia_static", return_value=None):
            info = sysinfo.read_static_hardware_info(
                topo={"p_cores": [0, 1], "e_cores": [2, 3], "all": [0, 1, 2, 3]}
            )
        self.assertIn("system", info)
        self.assertEqual(info["cpu"]["p_cores_count"], 2)
        self.assertEqual(info["cpu"]["e_cores_count"], 2)
        self.assertIsNotNone(info["memory"]["total_gb"])

    def test_format_hardware_report_contains_all_sections(self) -> None:
        static_info = {
            "system": {"manufacturer": "ASUS", "model": "ROG", "os_caption": "Windows 11", "os_build": "26100", "hostname": "PC"},
            "cpu": {"name": "Intel Core Ultra", "physical_cores": 16, "logical_processors": 22, "p_cores_count": 12, "e_cores_count": 10},
            "memory": {"modules": [{"capacity_gb": 16, "speed_mhz": 5600, "manufacturer": "Samsung"}]},
            "gpus": [{"name": "RTX 5060 Laptop", "driver_version": "591.86"}],
            "displays": [{"monitor_name": "Built-in", "primary": True, "width": 2560, "height": 1600, "refresh_rate": 180, "bits_per_pel": 32, "supported_hz": [60, 180]}],
            "battery": {"design_capacity_mwh": 90000, "full_charged_mwh": 85000, "health_pct": 94.4, "cycle_count": 22},
            "disks": {"physical": [{"name": "NVMe SSD", "media_type": "SSD", "size_gb": 1000, "health_status": "Healthy"}]},
            "network": [{"name": "Wi-Fi", "ipv4": "192.168.1.5", "link_speed": "1.2 Gbps"}],
        }
        telem = {
            "uptime_sec": 7200,
            "power_plan_name": "Balanced",
            "gpu_temp_c": 45,
            "gpu_power_w": 11.2,
            "gpu_pstate": "P4",
            "gpu_util_pct": 5,
            "gpu_clock_mhz": 420,
            "gpu_vram_used_mb": 1200,
            "gpu_vram_total_mb": 8151,
            "gpu_pcie_gen": 5,
            "gpu_pcie_width": 8,
            "ram_used_mb": 8000,
            "ram_total_mb": 32000,
            "ram_used_pct": 25.0,
            "battery_online": True,
            "battery_pct": 100,
            "tbh_running": True,
            "tbh_pid": 1234,
            "tbh_ram_mb": 450,
            "tbh_cpu_thread_pct": 12.0,
            "tbh_priority": "Below Normal (Dưới TB)",
            "tbh_affinity": "4 E-Core (0xF00)",
        }
        report = sysinfo.format_hardware_report(static_info, telem)
        for section in ("Hệ thống & Windows", "Bộ xử lý (CPU)", "Bộ nhớ (RAM)", "Đồ họa (GPU)", "Màn hình", "Pin & Nguồn điện", "Lưu trữ & Mạng", "TaskBarHero.exe"):
            self.assertIn(section, report)
        self.assertIn("RTX 5060 Laptop", report)
        self.assertIn("94.4%", report)


if __name__ == "__main__":
    unittest.main()

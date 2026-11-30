"""Unit tests for custom WinUI widgets in afk_optimizer.widgets."""

from __future__ import annotations

import sys
import tkinter as tk
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer.widgets import (  # noqa: E402
    ACCENT_BLUE,
    ACCENT_CORAL,
    RoundedButton,
    ThermalHorizonBar,
    ToggleSwitch,
)


class WidgetsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self) -> None:
        self.root.destroy()

    def test_rounded_button_invoke_disable_and_style(self) -> None:
        clicked = []
        btn = RoundedButton(
            self.root,
            text="Bật chế độ treo máy",
            command=lambda: clicked.append(True),
            height=48,
            width=200,
            align="left",
            left_indicator=ACCENT_BLUE,
        )
        btn.pack()
        self.root.update()

        btn._invoke()
        self.assertEqual(len(clicked), 1)

        btn.set_enabled(False)
        btn._invoke()
        self.assertEqual(len(clicked), 1)

        btn.set_enabled(True)
        btn.set_style(text="Quay về trạng thái ban đầu", bg_color=ACCENT_CORAL)
        self.root.update()
        btn._invoke()
        self.assertEqual(len(clicked), 2)

    def test_toggle_switch_state_and_disable(self) -> None:
        var = tk.BooleanVar(value=False)
        calls = []
        sw = ToggleSwitch(self.root, var, command=lambda: calls.append(var.get()))
        sw.pack()
        self.root.update()

        sw._toggle()
        self.assertTrue(var.get())
        self.assertEqual(calls, [True])

        sw.set_enabled(False)
        sw._toggle()
        self.assertTrue(var.get())
        self.assertEqual(calls, [True])

        sw.set_enabled(True)
        sw._toggle()
        self.assertFalse(var.get())
        self.assertEqual(calls, [True, False])

    def test_thermal_horizon_bar_zones_and_threshold_clamping(self) -> None:
        bar = ThermalHorizonBar(self.root)
        bar.pack(fill=tk.X)
        self.root.update()

        # Unknown reading
        bar.update_reading(None, None, 68)
        # Cool zone
        bar.update_reading(41, 9.8, 68)
        # Warm zone
        bar.update_reading(58, 18.2, 68)
        # Over threshold & out-of-range clamp
        bar.update_reading(75, 32.0, 120)
        self.assertEqual(bar._threshold_c, 88)
        bar.update_reading(30, 5.0, 20)
        self.assertEqual(bar._threshold_c, 55)
        self.root.update()


if __name__ == "__main__":
    unittest.main()

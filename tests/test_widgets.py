"""Unit tests for theme, animator, and custom WinUI 3 widgets."""

from __future__ import annotations

import sys
import tkinter as tk
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from afk_optimizer.animator import (  # noqa: E402
    AnimationEngine,
    ease_in_cubic,
    ease_in_out_cubic,
    ease_out_back,
    ease_out_cubic,
    ease_out_expo,
    hex_to_rgb,
    lerp_color,
    linear,
)
from afk_optimizer.theme import (  # noqa: E402
    DARK_THEME,
    LIGHT_THEME,
    apply_window_icon,
    get_app_icon_path,
    get_theme,
    resolve_fonts,
)
from afk_optimizer.widgets import (  # noqa: E402
    ACCENT_BLUE,
    ACCENT_CORAL,
    FluentInfoBar,
    FluentNavigationRail,
    FluentPageHeader,
    FluentSearchBox,
    FluentSlider,
    RoundedButton,
    SegmentedControl,
    SettingsExpander,
    SmoothScrollFrame,
    SparklineChart,
    StatusPulseDot,
    ThermalHorizonBar,
    ToastBanner,
    ToggleSwitch,
)


class ThemeAndAnimatorTests(unittest.TestCase):
    def test_theme_lookup_and_fallback(self) -> None:
        self.assertIs(get_theme("dark"), DARK_THEME)
        self.assertIs(get_theme("LIGHT"), LIGHT_THEME)
        self.assertIs(get_theme("unknown"), DARK_THEME)
        self.assertIs(get_theme(None), DARK_THEME)
        self.assertTrue(DARK_THEME.is_dark)
        self.assertFalse(LIGHT_THEME.is_dark)

    def test_color_math_and_easing_endpoints(self) -> None:
        self.assertEqual(hex_to_rgb("#000000"), (0, 0, 0))
        self.assertEqual(hex_to_rgb("#FFFFFF"), (255, 255, 255))
        self.assertEqual(hex_to_rgb("#F0A"), (255, 0, 170))
        self.assertEqual(lerp_color("#000000", "#FFFFFF", 0.0), "#000000")
        self.assertEqual(lerp_color("#000000", "#FFFFFF", 1.0), "#FFFFFF")
        self.assertEqual(lerp_color("#000000", "#FFFFFF", 0.5), "#808080")

        for fn in (linear, ease_out_cubic, ease_in_cubic, ease_in_out_cubic, ease_out_expo, ease_out_back):
            self.assertAlmostEqual(fn(0.0), 0.0, places=5)
            self.assertAlmostEqual(fn(1.0), 1.0, places=5)

    def test_animation_engine_completes_synchronously_when_withdrawn(self) -> None:
        root = tk.Tk()
        root.withdraw()
        try:
            eng = AnimationEngine(root)
            seen: list[float] = []
            done: list[bool] = []
            eng.animate(
                "test_tween",
                200,
                on_frame=seen.append,
                on_complete=lambda: done.append(True),
            )
            self.assertEqual(seen, [1.0])
            self.assertEqual(done, [True])
            self.assertFalse(eng.is_running("test_tween"))
            eng.cancel("test_tween")
            eng.cancel_all()
        finally:
            root.destroy()

    def test_app_icon_asset_exists_and_applies(self) -> None:
        from PIL import Image

        ico_path = get_app_icon_path()
        self.assertIsNotNone(ico_path)
        assert ico_path is not None
        self.assertTrue(ico_path.is_file())
        raw = ico_path.read_bytes()
        self.assertEqual(raw[:4], b"\x00\x00\x01\x00")
        with Image.open(ico_path) as im:
            sizes = im.info.get("sizes", set())
            self.assertIn((256, 256), sizes)
            self.assertGreaterEqual(len(sizes), 4)

        root = tk.Tk()
        root.withdraw()
        try:
            self.assertTrue(apply_window_icon(root))
        finally:
            root.destroy()


class WidgetsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.fonts = resolve_fonts(self.root)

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

        btn.set_loading(True)
        self.root.update()
        btn.set_loading(False)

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

    def test_fluent_slider_and_segmented_control(self) -> None:
        ivar = tk.IntVar(value=50)
        slider_calls: list[int] = []
        sl = FluentSlider(self.root, ivar, from_=35, to=75, resolution=5, command=slider_calls.append)
        sl.pack()
        self.root.update()

        sl._nudge(5)
        self.assertEqual(ivar.get(), 55)
        self.assertEqual(slider_calls[-1], 55)

        sl.set_enabled(False)
        sl._nudge(10)
        self.assertEqual(ivar.get(), 55)

        svar = tk.StringVar(value="auto")
        seg_calls: list[str] = []
        seg = SegmentedControl(
            self.root,
            svar,
            options=[("auto", "Tự động"), ("laptop", "Laptop"), ("external", "Màn rời")],
            command=seg_calls.append,
        )
        seg.pack()
        self.root.update()

        seg._select_index(2)
        self.assertEqual(svar.get(), "external")
        self.assertEqual(seg_calls[-1], "external")

        seg.set_enabled(False)
        seg._step(1)
        self.assertEqual(svar.get(), "external")

    def test_nav_rail_expander_search_scroll_and_toast(self) -> None:
        selected: list[str] = []
        rail = FluentNavigationRail(
            self.root,
            items=[("a", "\uE80F", "Home"), ("b", "\uE713", "Settings")],
            on_select=selected.append,
            fonts=self.fonts,
        )
        rail.pack(fill=tk.X)
        rail.select("b", animate=False)
        rail.set_badge("b", "2", "#60CDFF")
        self.root.update()

        exp = SettingsExpander(self.root, title="CPU", subtitle="Power limit", expanded=True, fonts=self.fonts)
        exp.add_row("Max state", "50%")
        exp.pack(fill=tk.X)
        self.root.update()
        self.assertTrue(exp.is_expanded)
        exp.set_expanded(False, animate=False)
        self.assertFalse(exp.is_expanded)
        exp.toggle()
        self.assertTrue(exp.is_expanded)

        info = FluentInfoBar(self.root, "Heads up", "Message", severity="warning", fonts=self.fonts)
        info.update_content("Done", "All set", severity="success")
        info.pack(fill=tk.X)

        queries: list[str] = []
        sb = FluentSearchBox(self.root, placeholder="Find...", on_change=queries.append, fonts=self.fonts)
        sb.pack(fill=tk.X)
        self.assertEqual(sb.get_query(), "")
        sb.clear()
        self.assertEqual(queries[-1], "")

        sf = SmoothScrollFrame(self.root)
        sf.pack(fill=tk.BOTH, expand=True)
        sf.set_layout_frozen(True)
        sf.set_layout_frozen(False)
        sf.scroll_to_top(animate=False)

        hdr = FluentPageHeader(self.root, title="Overview", subtitle="Status", fonts=self.fonts)
        hdr.pack(fill=tk.X)
        hdr.play_entrance()
        hdr.play_entrance()

        dot = StatusPulseDot(self.root)
        dot.set_state("#F7C348", pulse=True)
        dot.set_state("#6CCB5F", pulse=False)

        toast = ToastBanner(self.root, fonts=self.fonts)
        toast.show("Saved", severity="success", hold_ms=100)
        toast.hide()
        self.root.update()

    def test_sparkline_chart_empty_single_multi_and_clear(self) -> None:
        sp = SparklineChart(self.root, title="GPU Temp", unit=" °C", y_min=20.0, y_max=90.0, max_points=10, fonts=self.fonts)
        sp.pack(fill=tk.X)
        self.root.update()
        sp.push(None)
        sp.push(42)
        self.root.update()
        for v in range(40, 52):
            sp.push(v)
        self.assertEqual(len(sp._values), 10)
        sp.set_history([35.0, 35.0, 35.0])
        self.root.update()
        sp.clear()
        self.assertEqual(sp._values, [])
        self.root.update()

    def test_resize_avoids_thermal_rebuild_and_defers_hidden_sparkline(self) -> None:
        bar = ThermalHorizonBar(self.root)
        bar.pack(fill=tk.X)
        self.root.update()
        orig_ids = (bar._lbl_left, bar._lbl_right, bar._track_id, bar._fill_id)
        bar._resize_geometry(520)
        self.assertEqual((bar._lbl_left, bar._lbl_right, bar._track_id, bar._fill_id), orig_ids)
        self.assertEqual(bar._width, 520)

        # Hidden SparklineChart marks dirty instead of redrawing eagerly
        sp = SparklineChart(self.root, title="CPU", unit="%", fonts=self.fonts)
        sp.pack(fill=tk.X)
        self.root.update()
        sp._dirty = False
        sp.push(42.0)
        self.assertFalse(sp.winfo_viewable())
        self.assertTrue(sp._dirty)
        sp.redraw_if_dirty()
        # Still hidden so stays dirty until mapped/viewable
        self.assertTrue(sp._dirty)

        # SettingsExpander toggles body_frame directly without clip frame animation
        exp = SettingsExpander(self.root, title="Section", expanded=True, fonts=self.fonts)
        exp.add_row("Row", "Detail")
        exp.pack(fill=tk.X)
        self.assertFalse(hasattr(exp, "_body_clip"))
        self.assertEqual(exp.body_frame.winfo_manager(), "pack")
        exp.set_expanded(False, animate=False)
        self.assertEqual(exp.body_frame.winfo_manager(), "")
        exp.set_expanded(True, animate=True)
        self.assertEqual(exp.body_frame.winfo_manager(), "pack")

        sf = SmoothScrollFrame(self.root)
        sf.prepare_immediate_resize()
        self.assertTrue(sf._sync_next_resize)


if __name__ == "__main__":
    unittest.main()

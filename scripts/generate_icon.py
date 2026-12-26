"""
Generate the official multi-resolution Windows .ico for Taskbar Hero AFK Optimizer.

Matches the top-left `AppEmblem` vector widget:
  - Fluent rounded square base (#60CDFF)
  - Subtle top sheen (#83D8FF) clipped cleanly inside the rounded square
  - Crisp subtle edge border (#3FB0E6)
  - Optically centered Segoe Fluent Icons bolt glyph (\uE945) in #0B0E14
    (with crisp vector polygon fallback if SegoeIcons.ttf is unavailable)
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = PROJECT_ROOT / "src" / "afk_optimizer" / "assets" / "app_icon.ico"
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\SegoeIcons.ttf"),
    Path(r"C:\Windows\Fonts\segmdl2.ttf"),
]
BOLT_GLYPH = "\uE945"

BASE_COLOR = (0x60, 0xCD, 0xFF, 255)   # #60CDFF (DARK_THEME.accent)
SHEEN_COLOR = (0x83, 0xD8, 0xFF, 255)  # lerp(#60CDFF, #FFFFFF, 0.22)
EDGE_COLOR = (0x3F, 0xB0, 0xE6, 255)   # #3FB0E6 subtle rim for light/dark contrast
BOLT_COLOR = (0x0B, 0x0E, 0x14, 255)   # #0B0E14 high-contrast glyph


def _load_icon_font(size: int) -> Optional[ImageFont.FreeTypeFont]:
    for path in FONT_CANDIDATES:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except Exception:
                continue
    return None


def render_app_icon(canvas_size: int = 1024) -> Image.Image:
    """Render the AppEmblem icon at high resolution for crisp multi-size downsampling."""
    s = canvas_size
    pad = int(round(s * (32 / 1024)))
    radius = int(round(s * (224 / 1024)))

    # Base transparent image
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # Rounded square mask for crisp clipping of the top sheen
    mask = Image.new("L", (s, s), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([pad, pad, s - pad, s - pad], radius=radius, fill=255)

    # Layer 1: solid accent base + clipped top sheen
    body = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    body_draw = ImageDraw.Draw(body)
    body_draw.rounded_rectangle([pad, pad, s - pad, s - pad], radius=radius, fill=BASE_COLOR)

    sheen_x1 = int(round(s * (88 / 1024)))
    sheen_y1 = int(round(s * (60 / 1024)))
    sheen_x2 = int(round(s * (936 / 1024)))
    sheen_y2 = int(round(s * (430 / 1024)))
    sheen_r = int(round(s * (170 / 1024)))
    body_draw.rounded_rectangle(
        [sheen_x1, sheen_y1, sheen_x2, sheen_y2],
        radius=sheen_r,
        fill=SHEEN_COLOR,
    )

    img.paste(body, (0, 0), mask)

    # Subtle outer rim so icon edges stay crisp on both light and dark taskbars
    draw = ImageDraw.Draw(img)
    edge_w = max(1, int(round(s * (10 / 1024))))
    draw.rounded_rectangle(
        [pad, pad, s - pad, s - pad],
        radius=radius,
        outline=EDGE_COLOR,
        width=edge_w,
    )

    # Layer 2: optically centered lightning bolt
    font = _load_icon_font(int(round(s * (560 / 1024))))
    if font is not None:
        bbox = draw.textbbox((0, 0), BOLT_GLYPH, font=font)
        bx0, by0, bx1, by1 = bbox
        if (bx1 - bx0) > 10 and (by1 - by0) > 10:
            x = (s - (bx1 - bx0)) / 2.0 - bx0
            y = (s - (by1 - by0)) / 2.0 - by0
            draw.text((x, y), BOLT_GLYPH, font=font, fill=BOLT_COLOR)
            return img

    # Vector polygon fallback
    cx, cy = s / 2.0, s / 2.0
    scale = s * 0.036
    pts = [
        (cx + 1.0 * scale, cy - 8.2 * scale),
        (cx - 5.2 * scale, cy + 1.0 * scale),
        (cx - 0.1 * scale, cy + 1.0 * scale),
        (cx - 1.0 * scale, cy + 8.2 * scale),
        (cx + 5.2 * scale, cy - 1.0 * scale),
        (cx + 0.1 * scale, cy - 1.0 * scale),
    ]
    draw.polygon(pts, fill=BOLT_COLOR)
    return img


def generate_ico(out_path: Path = DEFAULT_OUT, preview_png: Optional[Path] = None) -> Path:
    master = render_app_icon(1024)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Build explicit downsampled frames with Lanczos for maximum small-size crispness
    frames = [master.resize(sz, Image.Resampling.LANCZOS) for sz in ICO_SIZES]
    frames[-1].save(
        out_path,
        format="ICO",
        sizes=ICO_SIZES,
        append_images=frames[:-1],
    )
    if preview_png is not None:
        preview_png.parent.mkdir(parents=True, exist_ok=True)
        master.resize((256, 256), Image.Resampling.LANCZOS).save(preview_png, format="PNG")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate app_icon.ico from AppEmblem design.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output .ico path")
    parser.add_argument("--preview", type=Path, default=None, help="Optional 256x256 PNG preview path")
    args = parser.parse_args()
    path = generate_ico(args.out, args.preview)
    print(f"Generated {path} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Build Android launcher variants from the hand-authored monochrome S artwork.

Run: python tools/make_icon.py [assets/icon]
The master image is kept as icon_master.png; all derived mipmaps are reproducible.
"""
import os
import sys
from PIL import Image, ImageDraw


def main(out="assets/icon"):
    master_path = os.path.join(out, "icon_master.png")
    source = Image.open(master_path).convert("RGB")
    full = source.resize((1024, 1024), Image.Resampling.LANCZOS).convert("RGBA")
    full.save(os.path.join(out, "logo.png"))

    # The master has a true black backdrop. Derive a transparent foreground for
    # Android adaptive icons while retaining the reflective gray sculpture.
    gray = source.convert("L")
    alpha = gray.point(lambda p: max(0, min(255, (p - 8) * 12)))
    foreground = source.convert("RGBA")
    foreground.putalpha(alpha)
    bounds = alpha.point(lambda p: 255 if p > 32 else 0).getbbox()
    foreground = foreground.crop(bounds) if bounds else foreground
    foreground.thumbnail((int(1024 * .84), int(1024 * .84)), Image.Resampling.LANCZOS)
    fg_canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    fg_canvas.alpha_composite(foreground, ((1024 - foreground.width) // 2, (1024 - foreground.height) // 2))
    fg_canvas.resize((432, 432), Image.Resampling.LANCZOS).save(os.path.join(out, "adaptive_fg.png"))
    Image.new("RGB", (432, 432), (0, 0, 0)).save(os.path.join(out, "adaptive_bg.png"))

    sizes = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for density, px in sizes.items():
        base = full.resize((px, px), Image.Resampling.LANCZOS)
        for name, shape in (("ic_launcher.png", "roundrect"), ("ic_launcher_round.png", "circle")):
            mask = Image.new("L", (px, px), 0)
            draw = ImageDraw.Draw(mask)
            if shape == "circle":
                draw.ellipse((0, 0, px - 1, px - 1), fill=255)
            else:
                draw.rounded_rectangle((0, 0, px - 1, px - 1), radius=round(px * .24), fill=255)
            icon = Image.new("RGBA", (px, px), (0, 0, 0, 0))
            icon.paste(base, (0, 0), mask)
            dest = os.path.join(out, "legacy", "mipmap-" + density)
            os.makedirs(dest, exist_ok=True)
            icon.save(os.path.join(dest, name))
    print("S launcher icons generated")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "assets/icon")

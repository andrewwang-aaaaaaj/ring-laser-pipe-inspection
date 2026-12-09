# -*- coding: utf-8 -*-
"""Generate the 3D scaner icon: black field + one red ring."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

S = 1024
img = Image.new("RGB", (S, S), (0, 0, 0))
d = ImageDraw.Draw(img)
cx = cy = S // 2
r = int(S * 0.355)
w = int(S * 0.062)
d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 45, 45), width=w)

# Small inner highlight keeps the ring readable at 16 px without adding text.
img.save(ASSETS / "icon_1024.png")
for size in (512, 256, 128, 64):
    img.resize((size, size), Image.LANCZOS).save(ASSETS / f"icon_{size}.png")
img.save(ASSETS / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("saved", ASSETS / "icon.ico")

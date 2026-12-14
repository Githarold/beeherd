#!/usr/bin/env python3
"""Writes icons/*.png from assets/beeherd-avatar.webp, the bee on its own white ground. The apple-touch and "any" icons
are full-bleed squares (the OS rounds them); the maskable one keeps the bee inside the 80% safe circle.
Needs Pillow, on the machine that draws the icons only: python3 deploy/make-icons.py"""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
bee = Image.open(ROOT / "assets" / "beeherd-avatar.webp").convert("RGB")
for name, size, part in (("icon-192", 192, 1), ("icon-512", 512, 1), ("apple-touch-icon", 180, 1), ("icon-maskable-512", 512, .74)):
    tile = Image.new("RGB", (size, size), bee.getpixel((0, 0)))
    b = bee.resize((round(size * part),) * 2, Image.LANCZOS)
    tile.paste(b, ((size - b.width) // 2, (size - b.height) // 2))
    tile.save(ROOT / "icons" / f"{name}.png", optimize=True)

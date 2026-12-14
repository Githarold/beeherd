#!/usr/bin/env python3
"""Writes icons/*.png: a plain hexagon in the view's accent colour (view.css --accent, light theme) on its background.
Standard library only. These are placeholders; a designer may replace the PNGs (same names and sizes) or this script.
Run from anywhere: python3 deploy/make-icons.py"""
import math, struct, sys, zlib
from pathlib import Path

BG, FG = (0xFB, 0xFB, 0xF8), (0xC9, 0x8A, 0x00)  # view.css: --bg and --accent
NORMALS = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in (0, 60, 120)]  # a pointy-top hexagon has three edge directions


def png(size, radius):
    """size x size, the hexagon's corner-to-centre distance is radius * size; its edge is anti-aliased by distance."""
    apothem, c, rows = radius * size * math.cos(math.pi / 6), size / 2, []
    for y in range(size):
        row = bytearray([0])  # filter type: none
        for x in range(size):
            d = max(abs((x + .5 - c) * nx + (y + .5 - c) * ny) for nx, ny in NORMALS) - apothem  # < 0 inside
            t = min(1, max(0, .5 - d))
            row += bytes(round(b + (f - b) * t) for b, f in zip(BG, FG))
        rows.append(bytes(row))
    chunk = lambda k, b: struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "icons"
    out.mkdir(exist_ok=True)
    # maskable: the OS may crop to a circle of 40% radius, so the hexagon stays inside it
    for name, size, radius in (("icon-192", 192, .40), ("icon-512", 512, .40), ("icon-maskable-512", 512, .30), ("apple-touch-icon", 180, .36)):
        (out / f"{name}.png").write_bytes(png(size, radius))
        print("wrote", out / f"{name}.png", file=sys.stderr)

#!/usr/bin/env python3
"""Writes icons/*.png: the wordmark's letter B (Pretendard Bold, as in view.css's h1) in white on a --fg (#111113) tile.
Standard library only: the outline of the B was read once from fonts/Pretendard-Bold.woff2 and is kept below, so no font
library is needed. The apple-touch and "any" icons are full-bleed squares (the OS rounds them); the maskable one keeps the
B inside the 80% safe circle. Run from anywhere: python3 deploy/make-icons.py"""
import struct, sys, zlib
from pathlib import Path

BG, FG = (0x11, 0x11, 0x13), (0xFF, 0xFF, 0xFF)
# Pretendard Bold "B", 2048 units per em: contours of (x, y) lines and (control x, control y, x, y) quadratic curves
B = [[(122, 1448), (698, 1448), (854, 1448, 962, 1401), (1070, 1354, 1124, 1270.5), (1178, 1187, 1178, 1076), (1178, 953, 1106.5, 873), (1035, 793, 918, 766), (918, 752), (1002, 748, 1074.5, 704), (1147, 660, 1191.5, 581.5), (1236, 503, 1236, 400), (1236, 283, 1178.5, 193), (1121, 103, 1008.5, 51.5), (896, 0, 736, 0), (122, 0)],
     [(924, 428), (924, 489, 894.5, 536), (865, 583, 811, 609.5), (757, 636, 684, 636), (422, 636), (422, 248), (676, 248), (802, 248, 863, 295.5), (924, 343, 924, 428)],
     [(874, 1028), (874, 1108, 817.5, 1156), (761, 1204, 660, 1204), (422, 1204), (422, 842), (654, 842), (717, 842, 767, 864.5), (817, 887, 845.5, 929), (874, 971, 874, 1028)]]
BOX = (122, 0, 1236, 1448)  # the glyph's bounding box
SUB = 8  # sub-scanlines per pixel


def edges(size, height):
    """The B as straight edges in pixels, `height` px tall, centred in a size x size tile (curves cut into 12 steps)."""
    s = height / (BOX[3] - BOX[1])
    ox, oy = size / 2 - s * (BOX[0] + BOX[2]) / 2, size / 2 + s * (BOX[1] + BOX[3]) / 2
    pt = lambda x, y: (ox + s * x, oy - s * y)
    out = []
    for c in B:
        cur, pts = c[0], []
        for seg in c[1:] + [c[0]]:
            if len(seg) == 2:
                pts.append(seg)
            else:
                (x0, y0), (cx, cy, x1, y1) = cur, seg
                pts += [((1 - t) ** 2 * x0 + 2 * t * (1 - t) * cx + t * t * x1, (1 - t) ** 2 * y0 + 2 * t * (1 - t) * cy + t * t * y1) for t in [i / 12 for i in range(1, 13)]]
            cur = seg[-2:]
        pts = [pt(*p) for p in [c[0][:2]] + pts]
        out += list(zip(pts, pts[1:]))
    return out


def png(size, height):
    es, rows = edges(size, height), []
    for y in range(size):
        cov = [0.0] * (size + 1)
        for k in range(SUB):
            sy = y + (k + .5) / SUB
            xs = sorted((x0 + (sy - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1) for (x0, y0), (x1, y1) in es if (y0 <= sy) != (y1 <= sy))
            w = 0
            for (xa, d), (xb, _) in zip(xs, xs[1:]):  # non-zero winding: the span between two crossings is inside while w != 0
                w += d
                if w:
                    a, b = max(xa, 0), min(xb, size)
                    for px in range(int(a), min(int(b), size - 1) + 1):
                        cov[px] += (min(b, px + 1) - max(a, px)) / SUB
        row = bytearray([0])  # filter type: none
        for px in range(size):
            t = min(1, cov[px])
            row += bytes(round(b + (f - b) * t) for b, f in zip(BG, FG))
        rows.append(bytes(row))
    chunk = lambda k, b: struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "icons"
    out.mkdir(exist_ok=True)
    # (name, size, B height as a share of the tile). Maskable: the OS may crop to a circle of radius 40% of the side;
    # at 44% height the B's corners are 28% from the centre, inside it
    for name, size, share in (("icon-192", 192, .52), ("icon-512", 512, .52), ("icon-maskable-512", 512, .44), ("apple-touch-icon", 180, .52)):
        (out / f"{name}.png").write_bytes(png(size, share * size))
        print("wrote", out / f"{name}.png", file=sys.stderr)

"""Writes a Windows .ico holding icons/icon-192.png as is (Vista and later read PNG inside ICO). Standard library only.
   python deploy/windows/make-ico.py OUT.ico"""
import struct, sys
from pathlib import Path

png = (Path(__file__).resolve().parents[2] / "icons" / "icon-192.png").read_bytes()
w, h = struct.unpack(">II", png[16:24])  # from the PNG's IHDR
assert png[:8] == b"\x89PNG\r\n\x1a\n" and w == h <= 256
Path(sys.argv[1]).write_bytes(struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(png), 22) + png)

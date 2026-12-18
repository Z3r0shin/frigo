"""Writes the app icons: a yellow post-it square on the board's background colour (standard library only).

Run from the repository folder: python tools/make_icons.py
"""
import struct
import zlib
from pathlib import Path

BACKGROUND = (0xF4, 0xEF, 0xE6)
POSTIT = (0xFF, 0xE4, 0x5C)
POSTIT_SHADE = (0xE6, 0xC8, 0x3C)
SIZES = (180, 192, 512)
OUT = Path(__file__).resolve().parent.parent / "board" / "static" / "board" / "icons"


def chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def render(size):
    margin, bottom_strip = round(size * 0.2), round(size * 0.1)
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            if margin <= x < size - margin and margin <= y < size - margin:
                row += bytes(POSTIT_SHADE if y >= size - margin - bottom_strip else POSTIT)
            else:
                row += bytes(BACKGROUND)
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        (OUT / f"icon-{size}.png").write_bytes(render(size))

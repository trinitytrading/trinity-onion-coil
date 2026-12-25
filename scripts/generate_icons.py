#!/usr/bin/env python3
"""Generate PNG / ICO / ICNS-or-PNG icons from the Trinity sailboat mark."""
from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def draw_logo(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (7, 16, 24, 255))
    d = ImageDraw.Draw(img)
    m = size / 256.0

    def xy(x, y):
        return x * m, y * m

    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(36 * m), fill=(7, 16, 24, 255))
    d.ellipse([20 * m, 20 * m, 236 * m, 236 * m], fill=(14, 28, 40, 255), outline=(62, 198, 216, 255), width=max(2, int(6 * m)))
    d.polygon([xy(128, 36), xy(168, 118), xy(88, 118)], fill=(244, 239, 228, 255))
    d.polygon([xy(128, 48), xy(156, 112), xy(128, 112)], fill=(62, 198, 216, 255))
    d.line([xy(128, 36), xy(128, 168)], fill=(224, 177, 90, 255), width=max(2, int(6 * m)))
    d.polygon([xy(62, 176), xy(194, 176), xy(178, 198), xy(78, 198)], fill=(27, 79, 102, 255), outline=(62, 198, 216, 255))
    r = 10 * m
    for cx, cy, col in ((78, 78, (62, 198, 216, 255)), (178, 78, (224, 177, 90, 255)), (128, 214, (244, 239, 228, 255))):
        d.ellipse([cx * m - r, cy * m - r, cx * m + r, cy * m + r], fill=col)
    d.line([xy(78, 78), xy(128, 214), xy(178, 78)], fill=(138, 164, 181, 255), width=max(1, int(3 * m)))
    return img


def write_icns(png_path: Path, icns_path: Path) -> None:
    """Write a minimal ICNS containing a 256px PNG (icp6) so macOS can use a custom icon."""
    png = png_path.read_bytes()
    # icns header + one icp6 chunk (256x256 PNG)
    chunk = b"icp6" + struct.pack(">I", 8 + len(png)) + png
    icns_path.write_bytes(b"icns" + struct.pack(">I", 8 + len(chunk)) + chunk)


def main():
    ASSETS.mkdir(exist_ok=True)
    master = draw_logo(256)
    png = ASSETS / "trinity-sailboat-logo.png"
    master.save(png, "PNG")
    ico = ASSETS / "trinity-sailboat-logo.ico"
    master.save(ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    write_icns(png, ASSETS / "trinity-sailboat-logo.icns")
    print(f"wrote {png.name}, {ico.name}, trinity-sailboat-logo.icns")


if __name__ == "__main__":
    main()

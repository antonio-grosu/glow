"""Fonts for text burned into the video. Inter (Debian package fonts-inter, installed in the Docker image),
DejaVu Sans as a fallback. Both cover Romanian diacritics."""
from __future__ import annotations

from functools import cache
from pathlib import Path

ROOTS = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path("/Library/Fonts"), Path.home() / ".fonts"]

# (file name, used for) in order of preference
BOLD = ["InterDisplay-Bold.otf", "Inter-Bold.otf", "DejaVuSans-Bold.ttf"]
SEMIBOLD = ["Inter-SemiBold.otf", "Inter-Medium.otf", "DejaVuSans.ttf"]

RO_TEST = "ăâîșțĂÂÎȘȚ"


def _find(names: list[str]) -> Path | None:
    for name in names:
        for root in ROOTS:
            if root.exists():
                hit = next(root.rglob(name), None)
                if hit:
                    return hit
    return None


@cache
def bold() -> Path:
    """Caption font (big, bold)."""
    p = _find(BOLD)
    if not p:
        raise FileNotFoundError("No caption font found (Inter or DejaVu Sans). Run GLOW inside Docker: see README.md.")
    return p


@cache
def semibold() -> Path:
    """Small labels (watermark)."""
    p = _find(SEMIBOLD) or bold()
    return p


def missing_glyphs(path: Path, text: str = RO_TEST) -> str:
    """Characters of `text` the font cannot draw (they would render as empty boxes)."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(path), 48)

    def draw(ch: str) -> bytes:
        im = Image.new("L", (80, 80))
        ImageDraw.Draw(im).text((10, 5), ch, font=font, fill=255)
        return im.tobytes()

    tofu = draw("")  # a private-use code point: no real font draws it, so this is the "missing" box
    return "".join(ch for ch in text if draw(ch) == tofu)

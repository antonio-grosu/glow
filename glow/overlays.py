"""Graphics burned into the clip (caption text, festival logo), drawn with Pillow as transparent PNGs.

Look follows style/beachplease_style.md: white bold sans caption with a soft shadow; small festival mark top-right
(green triangle for Beach, Please!, pink planet for NIBIRU); a discreet "EDITED WITH GLOW" at the bottom.
Sizes are designed for 1080x1920 and scale with the output width.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from glow import fonts
from glow.edl import LogoOverlay, TextOverlay

BP_GREEN = (25, 255, 60)
NIBIRU_PINK = (242, 123, 192)


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and font.getlength(trial) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


def _shadowed(size: tuple[int, int], draw_fn, k: float) -> Image.Image:
    """Draw white content with draw_fn(draw, fill) on top of a soft dark shadow."""
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(shadow), (0, 0, 0, 170), (0, round(3 * k)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10 * k))
    rim = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(rim), (0, 0, 0, 200), (0, 0))
    rim = rim.filter(ImageFilter.GaussianBlur(1.5 * k))
    top = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(top), (255, 255, 255, 255), (0, 0))
    return Image.alpha_composite(Image.alpha_composite(shadow, rim), top)


def text_png(o: TextOverlay, w: int, h: int) -> Image.Image:
    k = w / 1080
    font = ImageFont.truetype(str(fonts.bold()), round(69 * k))
    margin = round(90 * k)
    lines = _wrap(o.text, font, w - 2 * margin)
    line_h = round(69 * k * 1.18)
    block_h = line_h * len(lines)
    top = round(375 * k) if o.position == "top" else round(h * 0.70 - block_h / 2)

    def draw(d: ImageDraw.ImageDraw, fill, off):
        for i, line in enumerate(lines):
            x = (w - font.getlength(line)) / 2 + off[0]
            d.text((x, top + i * line_h + off[1]), line, font=font, fill=fill)

    return _shadowed((w, h), draw, k)


def _spaced(d: ImageDraw.ImageDraw, text: str, font, y: float, w: int, spacing: float, fill) -> None:
    widths = [font.getlength(c) for c in text]
    total = sum(widths) + spacing * (len(text) - 1)
    x = (w - total) / 2
    for c, cw in zip(text, widths, strict=True):
        d.text((x, y), c, font=font, fill=fill)
        x += cw + spacing


SS = 4  # festival marks are drawn 4x larger and scaled down, so their edges are smooth


def _triangle(size: int) -> Image.Image:
    """Beach, Please! mark: neon green inverted triangle."""
    big = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    s = size * SS
    ImageDraw.Draw(big).polygon([(0, s * 0.07), (s, s * 0.07), (s / 2, s * 0.94)], fill=BP_GREEN + (255,))
    return big.resize((size, size), Image.LANCZOS)


def _planet(size: int) -> Image.Image:
    """NIBIRU mark: a pink planet, lit from the top left."""
    s = size * SS
    yy, xx = np.mgrid[0:s, 0:s].astype(np.float32)
    c = (s - 1) / 2
    nx, ny = (xx - c) / c, (yy - c) / c
    inside = nx * nx + ny * ny <= 1.0
    nz = np.sqrt(np.clip(1.0 - nx * nx - ny * ny, 0, 1))
    light = np.clip(-0.55 * nx - 0.55 * ny + 0.63 * nz, 0, 1)          # diffuse light from the top left
    shade = 0.45 + 0.75 * light
    rgb = np.clip(np.array(NIBIRU_PINK, np.float32)[None, None, :] * shade[..., None], 0, 255)
    spec = np.clip((light - 0.82) / 0.18, 0, 1)[..., None] ** 2 * 120    # soft highlight
    rgb = np.clip(rgb + spec, 0, 255)
    a = np.where(inside, 255, 0).astype(np.uint8)
    big = Image.fromarray(np.dstack([rgb.astype(np.uint8), a]), "RGBA")
    return big.resize((size, size), Image.LANCZOS)


def logo_png(o: LogoOverlay, w: int, h: int) -> Image.Image:
    k = w / 1080
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    size = round(66 * k)
    mark = _triangle(size) if o.festival == "beachplease" else _planet(size)
    im.alpha_composite(mark, (w - round(51 * k) - size, round(58 * k)))
    small = ImageFont.truetype(str(fonts.semibold()), round(25 * k))
    _spaced(d, "EDITED WITH GLOW", small, h - round(69 * k) - round(25 * k), w, 0.32 * 25 * k, (255, 255, 255, 140))
    return im


BADGE_RED = (214, 32, 58)


def badge_png(lines: list[str], w: int, h: int) -> Image.Image:
    """A label that stays on screen for the whole clip, top left, clear of the caption and the festival mark: white
    text on a red rounded box, the first line bold, the others smaller. Used for the demo's backup copies
    ("ÎNREGISTRARE DE REZERVĂ" / "filmări simulate", scripts/make_backups.py)."""
    k = w / 1080
    faces = [ImageFont.truetype(str(fonts.bold() if i == 0 else fonts.semibold()), round((40 if i == 0 else 32) * k))
             for i in range(len(lines))]
    heights = [sum(f.getmetrics()) for f in faces]
    pad_x, pad_y, gap = round(26 * k), round(16 * k), round(6 * k)
    x0, y0 = round(40 * k), round(48 * k)
    box_w = max(f.getlength(t) for f, t in zip(faces, lines, strict=True)) + 2 * pad_x
    box_h = sum(heights) + gap * (len(lines) - 1) + 2 * pad_y
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=round(14 * k), fill=BADGE_RED + (240,))
    y = y0 + pad_y
    for face, text, line_h in zip(faces, lines, heights, strict=True):
        d.text((x0 + pad_x, y), text, font=face, fill=(255, 255, 255, 255))
        y += line_h + gap
    return im


def overlay_path(folder: Path, index: int, kind: str) -> Path:
    """Where the PNG of overlay number `index` (1-based) is written next to the clip."""
    return folder / f"overlay_{index:02d}_{kind}.png"


def write_overlays(overlays: list, w: int, h: int, folder: Path) -> list[Path]:
    """One PNG per overlay, in EDL order."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, o in enumerate(overlays, 1):
        im = text_png(o, w, h) if isinstance(o, TextOverlay) else logo_png(o, w, h)
        p = overlay_path(folder, i, o.type)
        im.save(p)
        paths.append(p)
    return paths

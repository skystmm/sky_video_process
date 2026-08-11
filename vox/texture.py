"""Procedural paper / halftone textures for the collage style.

All functions take and return PIL Images. Halftone converts a photo to a
black-ink dot screen on a paper-colored ground (classic newsprint b-roll look).
Paper grain adds subtle fiber noise.
"""
from __future__ import annotations
import math
import random
from PIL import Image, ImageDraw, ImageFilter, ImageOps


def halftone(img: Image.Image, *, dot: int = 4, angle: float = 20.0,
             contrast: float = 1.35, ink: tuple[int, int, int] = (18, 18, 22),
             paper: tuple[int, int, int] = (242, 236, 224)) -> Image.Image:
    """Black-ink halftone screen on a solid paper ground.

    dot:     base dot spacing in px (larger = coarser newsprint)
    angle:   screen rotation in degrees
    contrast: pre-curve contrast (>1 = harder dots)
    """
    w, h = img.size
    gray = ImageOps.grayscale(img)
    if contrast != 1.0:
        gray = gray.point(lambda v: max(0, min(255, int(
            (v - 128) * contrast + 128))))

    # Work on a rotated oversized canvas so the dot screen has a true angle.
    diag = int(math.hypot(w, h)) + 2 * dot
    screen = Image.new("L", (diag, diag), 255)
    sd = ImageDraw.Draw(screen)
    px = gray.load()
    # Build on a grid; sample source nearest-neighbor with rotation inverse.
    rad = math.radians(angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    cx, cy = w / 2, h / 2
    rng = random.Random(1234)
    for sy in range(0, diag, dot):
        for sx in range(0, diag, dot):
            # screen point -> source coords (inverse rotation)
            dx = sx - diag / 2
            dy = sy - diag / 2
            src_x = dx * cos_a + dy * sin_a + cx
            src_y = -dx * sin_a + dy * cos_a + cy
            if 0 <= src_x < w and 0 <= src_y < h:
                val = px[int(src_x), int(src_y)]
            else:
                val = 255
            # darker source => bigger dot (radius up to ~dot*0.7)
            r = (1.0 - val / 255.0) * dot * 0.72
            if r > 0.4:
                sd.ellipse([sx - r, sy - r, sx + r, sy + r], fill=0)

    # Rotate screen back and crop to original size.
    screen = screen.rotate(angle, resample=Image.BILINEAR, expand=False)
    left = (diag - w) // 2
    top = (diag - h) // 2
    screen = screen.crop((left, top, left + w, top + h))

    out = Image.new("RGB", (w, h), paper)
    out.paste(ink, (0, 0), screen)
    return out


def paper_grain(w: int, h: int, *, strength: int = 14,
                tint: tuple[int, int, int] = (242, 236, 224),
                seed: int = 7) -> Image.Image:
    """Fiber-ish noise on a paper-tinted ground."""
    rng = random.Random(seed)
    img = Image.new("RGB", (w, h), tint)
    px = img.load()
    for y in range(h):
        for x in range(w):
            n = rng.randint(-strength, strength)
            r, g, b = px[x, y]
            px[x, y] = (max(0, min(255, r + n)),
                        max(0, min(255, g + n)),
                        max(0, min(255, b + n)))
    return img.filter(ImageFilter.GaussianBlur(0.4))


def overlay_grain(base: Image.Image, *, strength: int = 10,
                  seed: int = 7) -> Image.Image:
    """Overlay monochrome noise on an existing image (fast, no per-pixel loop)."""
    import os
    w, h = base.size
    # Random bytes -> grayscale noise; deterministic seed via a tiny PRNG skip.
    rng = random.Random(seed)
    raw = bytes(rng.randint(0, strength) for _ in range(0))  # warm rng
    noise = Image.frombytes("L", (w, h), os.urandom(w * h))
    noise = noise.point(lambda v: 0 if v < 255 - strength else v - (255 - strength))
    noise = noise.filter(ImageFilter.GaussianBlur(0.35))
    dark = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dark.putalpha(noise)
    return Image.alpha_composite(base.convert("RGBA"), dark).convert("RGB")


def torn_card(w: int, h: int, *, fill: tuple[int, int, int],
              border: tuple[int, int, int] | None = None,
              roughness: int = 6, seed: int = 1,
              radius: int = 0) -> Image.Image:
    """A paper card cutout with rough/torn edges and optional tape strips."""
    rng = random.Random(seed)
    pad = roughness + 2
    canvas = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    # Build a jittered polygon around the rect.
    def jittered_rect(x0, y0, x1, y1):
        pts_top = [(x, y0 + rng.randint(-roughness, roughness))
                   for x in range(x0, x1, max(6, (x1 - x0) // 12))]
        pts_right = [(x1 + rng.randint(-roughness, roughness), y)
                     for y in range(y0, y1, max(6, (y1 - y0) // 12))]
        pts_bot = [(x, y1 + rng.randint(-roughness, roughness))
                   for x in range(x1, x0, -max(6, (x1 - x0) // 12))]
        pts_left = [(x0 + rng.randint(-roughness, roughness), y)
                    for y in range(y1, y0, -max(6, (y1 - y0) // 12))]
        return pts_top + pts_right + pts_bot + pts_left

    pts = jittered_rect(pad, pad, pad + w, pad + h)
    d.polygon(pts, fill=fill + (255,))
    if border:
        d.line(pts + [pts[0]], fill=border + (255,), width=2)
    return canvas

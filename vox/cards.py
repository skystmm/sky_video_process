import math
import textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from . import config


def _font(size: int, bold: bool = False, style=None) -> ImageFont.FreeTypeFont:
    fonts = style.fonts if style else None
    if fonts:
        path = (fonts.get("bold") if bold else None) or fonts.get("regular") or ""
        if path:
            return ImageFont.truetype(path, size)
    path = config.FONT_BOLD if (bold and config.FONT_BOLD) else config.FONT
    if path:
        return ImageFont.truetype(path, size)
    for sys_path in (
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    ):
        if Path(sys_path).exists():
            return ImageFont.truetype(sys_path, size)
    return ImageFont.load_default()


def _base(w: int, h: int, style):
    c = style.colors
    img = Image.new("RGB", (w, h), c["bg"])
    draw = ImageDraw.Draw(img)
    bar_h = int(style.cards.get("top_bar_height", 10))
    if bar_h > 0:
        draw.rectangle([0, 0, w, bar_h], fill=c["accent"])
    return img, draw


def _wrap(draw, text, font, max_width):
    """Greedy wrap. Treats runs of ASCII letters/digits as unbreakable
    tokens so numbers and units (e.g. '60%') stay on one line."""
    import re
    lines = []
    for paragraph in text.split("\n"):
        chunks = re.findall(r"[A-Za-z0-9%‰°+\-.]+|\s+|[^\sA-Za-z0-9]", paragraph)
        cur = ""
        for ch in chunks:
            test = cur + ch
            if draw.textlength(test, font=font) <= max_width:
                cur = test
            else:
                if cur.strip():
                    lines.append(cur.rstrip())
                cur = ch.lstrip() if ch.strip() else ""
        if cur.strip():
            lines.append(cur.rstrip())
    return lines


def _draw_centered_block(draw, text, font, w, y, fill, max_width, line_gap=16):
    lines = _wrap(draw, text, font, max_width)
    for line in lines:
        tw = draw.textlength(line, font=font)
        draw.text(((w - tw) / 2, y), line, font=font, fill=fill)
        bbox = font.getbbox(line)
        y += (bbox[3] - bbox[1]) + line_gap
    return y


def title_card(text: str, subtitle: str = "", w: int = 0, h: int = 0,
               style=None) -> Image.Image:
    from .style import load_style
    style = style or load_style()
    w, h = w or config.WIDTH, h or config.HEIGHT
    img, draw = _base(w, h, style)
    c = style.colors
    sketch = getattr(style, "name", "") == "sketch"
    f_big = _font(int(w * 0.075), bold=True, style=style)
    f_sub = _font(int(w * 0.03), style=style)

    if sketch:
        # Artistic sketch title: soft shadow, ink text, hand-drawn orange
        # wavy underline and accent dots.
        lines = _wrap(draw, text, f_big, w * 0.84)
        line_h = f_big.getbbox("国")[3] + 24
        block_h = line_h * len(lines)
        y = h * 0.30
        for line in lines:
            tw = draw.textlength(line, font=f_big)
            x = (w - tw) / 2
            draw.text((x + 5, y + 5), line, font=f_big,
                      fill=(c["muted"][0], c["muted"][1], c["muted"][2]))
            draw.text((x, y), line, font=f_big, fill=c["ink"])
            # wavy hand-drawn underline
            steps = max(20, int(tw / 14))
            prev = None
            for i in range(steps + 1):
                t = i / steps
                px = x + tw * t
                py = y + line_h - 14 + math.sin(t * math.pi * 6) * 9
                if prev:
                    draw.line([prev, (px, py)], fill=c["accent"], width=5)
                prev = (px, py)
            # accent dot at line end
            draw.ellipse([x + tw + 10, y, x + tw + 26, y + 16],
                         fill=c["accent"])
            y += line_h
    else:
        _draw_centered_block(draw, text, f_big, w, h * 0.30,
                             c["ink"], w * 0.8, line_gap=24)
    if subtitle:
        _draw_centered_block(draw, subtitle, f_sub, w, h * 0.66,
                             c["muted"], w * 0.7)
    return img


def text_card(text: str, w: int = 0, h: int = 0, style=None) -> Image.Image:
    from .style import load_style
    style = style or load_style()
    w, h = w or config.WIDTH, h or config.HEIGHT
    img, draw = _base(w, h, style)
    c = style.colors
    f = _font(int(w * 0.052), bold=True, style=style)
    if style.cards.get("quote_mark", True):
        fq = _font(int(w * 0.18), bold=True, style=style)
        draw.text((w * 0.08, h * 0.10), "“", font=fq, fill=c["accent"])
    _draw_centered_block(draw, text, f, w, h * 0.38,
                         c["ink"], w * 0.84, line_gap=20)
    return img


def bullets_card(title: str, items: list[str], w: int = 0, h: int = 0,
                 style=None) -> Image.Image:
    from .style import load_style
    style = style or load_style()
    w, h = w or config.WIDTH, h or config.HEIGHT
    img, draw = _base(w, h, style)
    c = style.colors
    f_title = _font(int(w * 0.045), bold=True, style=style)
    item_size = int(w * style.type_scale.get("bullets", 0.030))
    f_item = _font(item_size, style=style)
    draw.text((w * 0.06, h * 0.12), title, font=f_title, fill=c["accent"])
    y = h * 0.24
    left = w * 0.06
    bullet_style = style.cards.get("bullets_style", "numbered_chip")
    chip_r = int(w * 0.018)
    text_x = left + (chip_r * 2 + w * 0.02 if bullet_style == "numbered_chip"
                     else w * 0.03)
    max_text_w = w * 0.94 - text_x
    for i, item in enumerate(items, 1):
        if bullet_style == "numbered_chip":
            cy = y + chip_r
            draw.ellipse([left, cy - chip_r, left + chip_r * 2, cy + chip_r],
                         fill=c["ink"])
            f_num = _font(int(chip_r * 1.4), bold=True, style=style)
            nw = draw.textlength(str(i), font=f_num)
            draw.text((left + chip_r - nw / 2, cy - chip_r * 0.95),
                      str(i), font=f_num, fill=c["bg"])
        elif bullet_style == "dash":
            draw.text((left, y - 2), "—", font=f_item, fill=c["accent"])
        ty = y
        lines = _wrap(draw, item, f_item, max_text_w)
        for line in lines:
            draw.text((text_x, ty), line, font=f_item, fill=c["ink"])
            bbox = f_item.getbbox(line)
            ty += (bbox[3] - bbox[1]) + 10
        y = ty + int(h * 0.04)
    return img


def outro_card(text: str, w: int = 0, h: int = 0, style=None) -> Image.Image:
    from .style import load_style
    style = style or load_style()
    w, h = w or config.WIDTH, h or config.HEIGHT
    img, draw = _base(w, h, style)
    c = style.colors
    if style.cards.get("outro_band", "dark") == "dark":
        draw.rectangle([0, h * 0.18, w, h * 0.82], fill=c["ink"])
        text_fill = c["bg"]
        label_fill = c["accent"]
    else:
        draw.rectangle([0, h * 0.18, w, h * 0.82], fill=c["bg2"])
        text_fill = c["ink"]
        label_fill = c["accent"]
    f = _font(int(w * 0.06), bold=True, style=style)
    f_label = _font(int(w * 0.025), bold=True, style=style)
    draw.text((w * 0.08, h * 0.26), "TAKEAWAY", font=f_label, fill=label_fill)
    _draw_centered_block(draw, text, f, w, h * 0.42,
                         text_fill, w * 0.78, line_gap=22)
    return img


def placeholder_image(query: str, w: int = 0, h: int = 0,
                      style=None) -> Image.Image:
    from .style import load_style
    style = style or load_style()
    w, h = w or config.WIDTH, h or config.HEIGHT
    img, draw = _base(w, h, style)
    c = style.colors
    f = _font(int(w * 0.045), bold=True, style=style)
    f_sm = _font(int(w * 0.028), style=style)
    draw.rectangle([w * 0.1, h * 0.3, w * 0.9, h * 0.7],
                   outline=c["muted"], width=4)
    _draw_centered_block(draw, "画面素材", f, w, h * 0.42, c["ink"], w * 0.7)
    _draw_centered_block(draw, query, f_sm, w, h * 0.56, c["muted"], w * 0.7)
    return img


def save(img: Image.Image, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")

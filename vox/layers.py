"""Multi-layer scene renderer.

Instead of one flat PNG per scene, a `layered` scene composes:

  background   AI image / solid color / gradient, with optional Ken Burns
  kicker       small uppercase eyebrow label
  title        big headline
  body         supporting sentence(s)
  stat         giant number + label (one per scene, Vox-style data moment)
  source       tiny credit line

Each layer fades/slides in at its own `at` time (seconds from scene start).
Output is streamed as PNG frames to ffmpeg, which muxes with narration.
"""
from __future__ import annotations
import io
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from . import cards, config, texture as texture_mod


# ---------------------------------------------------------------------------
# Layer specs
# ---------------------------------------------------------------------------

@dataclass
class Layer:
    kind: str            # kicker | title | body | stat | source | bar | icon
    text: str = ""
    sub: str = ""        # stat label / body sub-text
    at: float = 0.0      # seconds (resolved from `cue` when words are available)
    cue: object = None   # raw timing spec: number(s), "word:N", "phrase:text", "NN%"
    color: tuple | None = None
    anchor: str = "center"  # center | top-left | bottom-left
    y: float | None = None  # fractional 0..1 override
    anim: str = "fade"   # fade | rise | pop | draw | count
    dur: float | None = None   # animation duration override
    # Numeric/geometry params used by stat/bar/icon:
    value: float | None = None     # count-up target (stat) or bar fraction 0..1
    start: float | None = None     # count-up start
    icon: str = ""                 # shape: circle | ring | triangle | arrow | diamond
    size: float | None = None      # icon/bar size scale or bar width fraction
    x: float | None = None         # horizontal center fraction (icon/bar)


def parse_layers(scene: dict) -> list[Layer]:
    out: list[Layer] = []
    for i, spec in enumerate(scene.get("layers", [])):
        out.append(Layer(
            kind=spec.get("type", "text"),
            text=spec.get("text", ""),
            sub=spec.get("label") or spec.get("sub", ""),
            at=float(spec.get("at", i * 0.6)) if isinstance(spec.get("at", i * 0.6), (int, float)) else 0.0,
            cue=spec.get("at", i * 0.6),
            color=tuple(spec["color"]) if spec.get("color") else None,
            anchor=spec.get("anchor", "center"),
            y=float(spec["y"]) if spec.get("y") is not None else None,
            anim=spec.get("anim", "fade"),
            dur=float(spec["dur"]) if spec.get("dur") is not None else None,
            value=float(spec["value"]) if spec.get("value") is not None else None,
            start=float(spec["start"]) if spec.get("start") is not None else None,
            icon=spec.get("icon", ""),
            size=float(spec["size"]) if spec.get("size") is not None else None,
            x=float(spec["x"]) if spec.get("x") is not None else None,
        ))
    return out


def resolve_layer_times(layers: list["Layer"], words: list | None,
                        duration: float) -> None:
    """Resolve each layer's `cue` to an absolute `at` (seconds), mutating in place.

    Cue forms (only evaluated when TTS word timings exist):
      - "word:3" / "word:-1"  -> start of the Nth word (-1 = last)
      - "phrase:text"         -> start of first word whose text contains text
      - "end"                 -> start of the last word
      - "35%"                 -> fraction of scene duration
      - number 1.2           -> literal seconds
    Unmatched cues keep the literal `at` parsed from the spec.
    """
    if not words:
        return
    norm = [w.text.strip().lower() for w in words]

    def find_phrase(needle: str) -> float | None:
        needle = needle.strip().lower()
        for i, t in enumerate(norm):
            if needle in t:
                return words[i].start
        joined = "".join(norm)
        idx = joined.find(needle)
        if idx >= 0:
            pos = 0
            for i, t in enumerate(norm):
                if pos <= idx < pos + len(t):
                    return words[i].start
                pos += len(t)
        return None

    for layer in layers:
        cue = layer.cue
        at = layer.at
        if isinstance(cue, str):
            key = cue.strip().lower()
            if key.startswith("word:"):
                try:
                    n = int(key.split(":", 1)[1])
                    at = words[n].start
                except (ValueError, IndexError):
                    pass
            elif key.startswith("phrase:"):
                t = find_phrase(key.split(":", 1)[1])
                if t is not None:
                    at = t
            elif key == "end":
                at = words[-1].start
            elif key.endswith("%"):
                try:
                    at = duration * float(key[:-1]) / 100.0
                except ValueError:
                    pass
        elif isinstance(cue, (int, float)):
            at = float(cue)
        layer.at = max(0.0, at)


# ---------------------------------------------------------------------------
# Backgrounds
# ---------------------------------------------------------------------------

def load_background(scene: dict, raw_path: Path, w: int, h: int,
                    ratio: str = "16:9", style=None) -> Image.Image:
    """Return an RGB background already cover-fit to w×h."""
    bg = scene.get("background", {}) or {}
    kind = bg.get("type", "image" if scene.get("image_prompt") else "color")

    if kind in ("image", "ai"):
        prompt = bg.get("image_prompt") or scene.get("image_prompt", "")
        # Append style mood to AI prompt when not explicitly opted out.
        if style and style.image_mood and prompt and style.name not in prompt:
            prompt = prompt + " " + style.image_mood.strip().replace("\n", " ")
        img = None
        if raw_path.exists():
            img = Image.open(raw_path).convert("RGB")
        elif prompt:
            try:
                from . import imagegen
                print(f"        🎨  AI 生图(背景): {prompt[:50]}...")
                imagegen.generate(prompt, raw_path, ratio=ratio)
                img = Image.open(raw_path).convert("RGB")
            except Exception as e:
                print(f"        ⚠️  背景图失败，回退渐变色：{e}")
        if img is not None:
            img = _fit_cover(img, w, h)
            if bg.get("halftone") or (style and style.layered.get("halftone_bg")):
                ink = tuple(style.colors.get("ink", (18, 18, 22))) if style else (18, 18, 22)
                paper = tuple(bg.get("paper") or
                              (style.colors.get("bg", (242, 236, 224)) if style else (242, 236, 224)))
                dot = int(bg.get("halftone_dot") or
                          (style.layered.get("halftone_dot", 4) if style else 4))
                img = texture_mod.halftone(img, dot=dot, ink=ink, paper=paper)
            return img

    c1 = tuple(bg.get("color", list(style.colors["bg2"]) if style else [18, 22, 30]))
    c2 = tuple(bg.get("color2", list(style.colors["bg"]) if style else [38, 45, 60]))
    return _vertical_gradient(w, h, c1, c2)


def _fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    src_ratio = img.width / img.height
    dst_ratio = w / h
    if src_ratio > dst_ratio:
        new_h = h
        new_w = int(h * src_ratio)
    else:
        new_w = w
        new_h = int(w / src_ratio)
    img = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - w) // 2
    top = (new_h - h) // 2
    return img.crop((left, top, left + w, top + h))


def _vertical_gradient(w: int, h: int, c1, c2) -> Image.Image:
    img = Image.new("RGB", (w, h), c1)
    px = img.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px_row = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
        for x in range(w):
            px[x, y] = px_row
    return img


# ---------------------------------------------------------------------------
# Easing + fade-in
# ---------------------------------------------------------------------------

def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    return 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2


def ease_step(t: float, steps: int = 4) -> float:
    """Quantized 0->1 with `steps` discrete holds — stop-motion settle."""
    if steps <= 1 or t <= 0:
        return 0.0 if t <= 0 else 1.0
    if t >= 1:
        return 1.0
    return min(1.0, math.floor(t * steps) / (steps - 1))


def ease_out_back(t: float) -> float:
    """Overshoot ease — used for playful pop-ins (icons, chips)."""
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def progress_at(elapsed: float, at: float, dur: float) -> float:
    """Clamped 0→1 animation progress starting at `at` over `dur` seconds."""
    if elapsed < at:
        return 0.0
    if elapsed >= at + dur:
        return 1.0
    return (elapsed - at) / dur


def alpha_at(elapsed: float, at: float, fade: float) -> float:
    if elapsed < at:
        return 0.0
    if elapsed >= at + fade:
        return 1.0
    return ease_out((elapsed - at) / fade)


def grow_at(elapsed: float, at: float, dur: float = 0.45) -> float:
    """0→1 draw-on progress for decorative bars, with a tiny lead over text."""
    if elapsed < at:
        return 0.0
    if elapsed >= at + dur:
        return 1.0
    t = (elapsed - at) / dur
    return 1 - (1 - t) ** 3


def slide_offset(alpha: float, kind: str) -> tuple[int, int]:
    if alpha >= 1.0:
        return (0, 0)
    d = int(30 * (1 - alpha))
    if kind == "kicker":
        return (-d, 0)
    if kind in ("source", "body"):
        return (0, d)
    return (0, d)


# ---------------------------------------------------------------------------
# Frame composition
# ---------------------------------------------------------------------------

def _font(size: int, bold: bool = False, style=None) -> ImageFont.FreeTypeFont:
    return cards._font(size, bold=bold, style=style)


def _draw_text_block(draw, text, font, xy, fill, max_w, line_gap=8,
                     align="left", max_lines: int | None = None):
    lines = cards._wrap(draw, text, font, max_w)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        # Ellipsis on the last clipped line.
        while lines and draw.textlength(lines[-1] + "…", font=font) > max_w:
            lines[-1] = lines[-1][:-1]
        if lines:
            lines[-1] = lines[-1].rstrip() + "…"
    x, y = xy
    for line in lines:
        if align == "center":
            tw = draw.textlength(line, font=font)
            draw.text((x + (max_w - tw) / 2, y), line, font=font, fill=fill)
        else:
            draw.text((x, y), line, font=font, fill=fill)
        bbox = font.getbbox(line)
        y += (bbox[3] - bbox[1]) + line_gap
    return y


def _draw_typewriter(d, text, font, xy, fill_rgb, max_w, line_gap,
                     elapsed, at, dur, cursor=True, speed=None):
    """Reveal characters left-to-right with an optional blinking cursor.

    For CJK, each character is one step; for Latin runs, words reveal as units
    so letters don't pop one-by-one.
    """
    x, y = xy
    # Tokenize into reveal units: CJK chars individually, Latin words whole.
    units = re.findall(r"[A-Za-z0-9]+(?:[:.,%'’\-][A-Za-z0-9]+)*|[一-鿿]|\s+", text)
    units = [u for u in units if u]
    n = max(1, len(units))
    # Characters per second; default reveals all in `dur`.
    cps = speed if speed else n / max(0.1, dur)
    shown = int((elapsed - at) * cps)
    shown = max(0, min(n, shown))
    visible = "".join(units[:shown])
    # Wrap and render the visible prefix.
    lines = cards._wrap(d, visible or " ", font, max_w)
    cy = y
    last_w = 0.0
    for li, ln in enumerate(lines):
        d.text((x, cy), ln, font=font, fill=fill_rgb)
        last_w = d.textlength(ln, font=font)
        bbox = font.getbbox(ln)
        cy += (bbox[3] - bbox[1]) + line_gap
    # Blinking block cursor at the end of the last line, until fully typed.
    if cursor and shown < n:
        blink = int((elapsed - at) * 2) % 2 == 0
        if blink and lines:
            ch = font.getbbox("国")
            cw, ch_h = ch[2] - ch[0], ch[3] - ch[1]
            last_y = cy - (ch[3] - ch[1]) - line_gap
            d.rectangle([x + last_w + 2, last_y,
                         x + last_w + 2 + cw * 0.5, last_y + ch_h],
                        fill=fill_rgb)
    return cy


def _render_bar(d, layer, elapsed, w, h, a, accent_col,
                text_left, text_right, style=None):
    """Horizontal indicator/progress bar that grows from 0→value at `at`.

    value: 0..1 filled fraction (default 1.0)
    y:     vertical center as fraction (default 0.62)
    size:  bar thickness in px (default 14)
    x:     horizontal left offset as fraction (default left margin)
    color: override fill; track uses a darkened version.
    """
    grow = ease_out(progress_at(elapsed, layer.at, layer.dur or 0.7))
    if grow <= 0:
        return
    target = layer.value if layer.value is not None else 1.0
    left = text_left + (layer.x or 0) * w if layer.x is not None else text_left
    right = text_right
    max_w = right - left
    thickness = int(layer.size) if layer.size else 14
    yc = (layer.y if layer.y is not None else 0.62) * h
    y0 = int(yc - thickness / 2)
    y1 = int(yc + thickness / 2)
    # Track
    track = tuple(int(c * 0.55) for c in (layer.color or accent_col))
    d.rounded_rectangle([left, y0, right, y1], radius=thickness // 2,
                        fill=track + (int(90 * a),))
    # Fill
    fill_w = int(max_w * target * grow)
    if fill_w > 0:
        col = layer.color or accent_col
        d.rounded_rectangle([left, y0, left + fill_w, y1],
                            radius=thickness // 2,
                            fill=(col[0], col[1], col[2], int(255 * a)))


def _render_icon(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A simple drawn geometric glyph that pops/draws-on at `at`.

    icon: circle | ring | triangle | arrow | diamond | plus | square | arc
    x,y:  center as fractions (default 0.5, 0.5)
    size: radius/half-size in px (default 70)
    anim: pop (scale overshoot) | draw (stroke draw-on) | fade | float | pulse
    For icon=arc, `value` sets the filled fraction 0..1 (animates draw-on).
    """
    shape = (layer.icon or "circle").lower()
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    # Idle floating bob after the entrance — a continuous, gentle sine loop.
    if layer.anim == "float" and elapsed >= layer.at:
        cy += math.sin((elapsed - layer.at) * 2.2) * (layer.size or w * 0.01) * 0.18
    base_r = int(layer.size) if layer.size else int(w * 0.05)
    col = layer.color or accent_col
    rgb = (col[0], col[1], col[2], int(255 * a))

    p = progress_at(elapsed, layer.at, layer.dur or 0.5)
    anim = (layer.anim or "pop").lower()
    if anim == "pop":
        s = ease_out_back(min(1.0, p))
        r = int(base_r * max(0.0, s))
    elif anim == "draw":
        r = int(base_r * ease_out(p))
    else:
        r = base_r
    if r <= 0:
        return

    lw = max(4, r // 8)
    if shape == "arc":
        # Progress ring: track + an arc that sweeps from -90deg clockwise.
        target = (layer.value if layer.value is not None else 0.75)
        if anim == "draw":
            frac = target * ease_out(p)
        else:
            frac = target * min(1.0, progress_at(elapsed, layer.at,
                                                 layer.dur or 0.9))
        track = tuple(int(c * 0.45) for c in col)
        d.ellipse([cx - r, cy - r, cx + r, cy + r],
                  outline=track + (int(120 * a),), width=lw)
        if frac > 0:
            d.arc([cx - r, cy - r, cx + r, cy + r],
                  start=-90, end=-90 + 360 * frac, fill=rgb, width=lw)
    elif shape == "circle":
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=rgb)
    elif shape == "ring":
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=rgb, width=lw)
    elif shape == "square":
        d.rounded_rectangle([cx - r, cy - r, cx + r, cy + r],
                            radius=r // 5, fill=rgb)
    elif shape == "diamond":
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)],
                  fill=rgb)
    elif shape == "triangle":
        d.polygon([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)], fill=rgb)
    elif shape == "arrow":
        # Right-pointing chevron.
        d.line([(cx - r, cy - r), (cx + r * 0.6, cy)], fill=rgb, width=lw)
        d.line([(cx + r * 0.6, cy), (cx - r, cy + r)], fill=rgb, width=lw)
    elif shape == "plus":
        d.line([(cx - r, cy), (cx + r, cy)], fill=rgb, width=lw)
        d.line([(cx, cy - r), (cx, cy + r)], fill=rgb, width=lw)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=rgb)

    # Continuous pulse loop after the entrance finishes.
    if layer.anim == "pulse":
        phase = (elapsed - layer.at) % 1.2
        pulse_a = int(90 * max(0.0, 1.0 - phase / 1.2))
        pr = int(base_r * (1.0 + phase / 1.2 * 0.6))
        if pr > r:
            d.ellipse([cx - pr, cy - pr, cx + pr, cy + pr],
                      outline=(col[0], col[1], col[2], pulse_a), width=lw)


def _draw_words_stagger(d, text, font, xy, fill_rgb, max_w, line_gap,
                        elapsed, at, dur, align="left", slide=18):
    """Draw words one at a time, each fading/sliding in on a stagger.

    CJK text has no spaces, so we tokenize: ASCII whitespace-delimited words
    plus each CJK character as its own token.
    """
    tokens = re.findall(r"[A-Za-z0-9]+(?:[:.,%'’\-][A-Za-z0-9]+)*|[一-鿿]|\s+",
                        text)
    tokens = [t for t in tokens if t]
    n = max(1, len(tokens))
    window = max(0.3, dur)
    per = window / n
    x, y = xy
    # First pass: wrap into lines measuring each token.
    cjk_re0 = re.compile(r"[一-鿿]")
    lines: list[list[str]] = [[]]
    line_w = 0.0
    space_w = d.textlength(" ", font=font)
    for t in tokens:
        tw = d.textlength(t, font=font)
        if t.isspace():
            line_w += space_w
            continue
        gap = 0.0
        if lines[-1] and not cjk_re0.match(lines[-1][-1]) and not cjk_re0.match(t):
            gap = space_w
        if line_w + gap + tw > max_w and lines[-1]:
            lines.append([])
            line_w = 0.0
            gap = 0.0
        lines[-1].append(t)
        line_w += gap + tw
    idx = 0
    cjk_re = cjk_re0
    for li, line_tokens in enumerate(lines):
        line_text = "".join(line_tokens)
        line_h = font.getbbox(line_text or "国")[3] - font.getbbox(line_text or "国")[1]
        # Total width: add a space only between two non-CJK tokens.
        line_total_w = 0.0
        for j, t in enumerate(line_tokens):
            line_total_w += d.textlength(t, font=font)
            if j > 0 and not cjk_re.match(line_tokens[j - 1]) and not cjk_re.match(t):
                line_total_w += space_w
        cx = x + (max_w - line_total_w) / 2 if align == "center" else x
        cy = y
        cursor = cx
        for j, t in enumerate(line_tokens):
            tw = d.textlength(t, font=font)
            if j > 0 and not cjk_re.match(line_tokens[j - 1]) and not cjk_re.match(t):
                cursor += space_w
            local = progress_at(elapsed, at + idx * per, per * 2.2)
            if local > 0:
                e = ease_out(min(1.0, local))
                alpha = int(fill_rgb[3] * e)
                col = (fill_rgb[0], fill_rgb[1], fill_rgb[2], alpha)
                d.text((cursor, cy - slide * (1 - e)), t, font=font, fill=col)
            cursor += tw
            idx += 1
        y += line_h + line_gap
    return y


def _render_highlight(d, layer, elapsed, w, h, a, highlight_col,
                      text_left, text_right, style=None):
    """A highlighter-marker stroke that wipes left→right behind a phrase.

    text:  the phrase to highlight (also drawn on top)
    value: wipe fraction 0..1 (default animates 0→1 over `dur`)
    y:     vertical center fraction (default 0.42)
    size:  marker thickness as fraction of font size (default 0.55)
    color: marker color (default style highlight)
    """
    p = ease_out(progress_at(elapsed, layer.at, layer.dur or 0.6))
    if p <= 0:
        return
    f = _font(int(w * 0.040), bold=True, style=style)
    yc = (layer.y if layer.y is not None else 0.42) * h
    text = layer.text
    tw = d.textlength(text, font=f)
    x0 = text_left
    full_w = min(tw, text_right - text_left)
    bbox = f.getbbox(text)
    th = bbox[3] - bbox[1]
    mark_h = int(th * (layer.size or 0.55))
    my0 = int(yc + th * 0.18)
    wipe_w = int(full_w * (layer.value if layer.value is not None else 1.0) * p)
    col = layer.color or highlight_col
    d.rounded_rectangle([x0, my0, x0 + wipe_w, my0 + mark_h],
                        radius=mark_h // 2,
                        fill=(col[0], col[1], col[2], int(180 * a)))
    if p > 0.6:
        ta = int(255 * a * min(1.0, (p - 0.6) / 0.4))
        d.text((x0, yc), text, font=f,
               fill=(20, 20, 28, ta))


def _render_chip(sheet, d, layer, elapsed, w, h, a, accent_col,
                 text_left, text_right, style=None):
    """A rounded-pill category tag that pops in (scale overshoot + fade).

    text:  chip label
    x,y:   top-left anchor as fractions; defaults to left margin, kicker zone
    color: fill color (default accent); text is automatically contrasting.
    size:  font size in px (default 0.022*w)
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.45)
    if p <= 0:
        return
    sp = ease_out_back(min(1.0, p))
    fs = int(layer.size) if layer.size else int(w * 0.022)
    f = _font(fs, bold=True, style=style)
    text = layer.text.upper()
    tw = d.textlength(text, font=f)
    bbox = f.getbbox(text)
    th = bbox[3] - bbox[1]
    pad_x, pad_y = int(fs * 0.7), int(fs * 0.45)
    chip_w = int(tw + 2 * pad_x)
    chip_h = int(th + 2 * pad_y)
    x0 = text_left + (layer.x or 0) * w if layer.x is not None else text_left
    y0 = h * (layer.y if layer.y is not None else 0.085)
    # Scale around the chip's top-left anchor.
    nw = max(1, int(chip_w * sp))
    nh = max(1, int(chip_h * sp))
    col = layer.color or accent_col
    alpha = int(255 * a)
    d.rounded_rectangle([x0, y0, x0 + nw, y0 + nh], radius=nh // 2,
                        fill=(col[0], col[1], col[2], alpha))
    if sp > 0.5:
        lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
        txt_col = (20, 20, 28, alpha) if lum > 140 else (255, 255, 255, alpha)
        tx = x0 + (nw - tw * sp) / 2 - bbox[0] * sp
        ty = y0 + (nh - th * sp) / 2 - bbox[1] * sp
        # Render text at full size into a tile, scale to match pop.
        tile = Image.new("RGBA", (int(tw) + 4, int(th) + 4), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((2 - bbox[0], 2 - bbox[1]), text,
                                  font=f, fill=txt_col)
        tile = tile.resize((max(1, int(tile.width * sp)),
                            max(1, int(tile.height * sp))), Image.LANCZOS)
        sheet.alpha_composite(tile, (int(tx), int(ty)))


def _render_confetti(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A one-shot particle burst from (x,y).

    x,y:    origin as fractions (default center)
    value:  number of particles (default 24)
    size:   particle radius in px (default 6)
    dur:    burst lifetime in seconds (default 1.2)
    color:  primary color; accent2/highlight are mixed in automatically.
    """
    import random
    dur = layer.dur or 1.2
    t = elapsed - layer.at
    if t < 0 or t > dur:
        return
    n = int(layer.value) if layer.value else 24
    radius = int(layer.size) if layer.size else 6
    ox = w * (layer.x if layer.x is not None else 0.5)
    oy = h * (layer.y if layer.y is not None else 0.5)
    palette = [layer.color or accent_col]
    if style and style.colors.get("accent2"):
        palette.append(style.colors["accent2"])
    if style and style.colors.get("highlight"):
        palette.append(style.colors["highlight"])
    # Deterministic per-layer seed so particles don't shimmer between frames.
    seed = int((layer.at * 1000) + n * 7 + ox + oy) & 0xffff
    rng = random.Random(seed)
    k = t / dur  # 0..1
    falloff = max(0.0, 1.0 - k)
    for i in range(n):
        ang = rng.uniform(0, 2 * math.pi)
        speed = rng.uniform(0.18, 0.42) * min(w, h)
        # Gravity + slight drag.
        dx = math.cos(ang) * speed * k
        dy = math.sin(ang) * speed * k + 0.35 * min(w, h) * k * k
        alpha = int(230 * falloff * a)
        if alpha <= 5:
            continue
        col = palette[i % len(palette)]
        pr = max(1, int(radius * (1.0 - 0.4 * k)))
        cx, cy = int(ox + dx), int(oy + dy)
        if i % 4 == 0:
            # Rotated-ish rectangle (confetti strip).
            d.rectangle([cx - pr * 2, cy - pr // 2, cx + pr * 2, cy + pr // 2],
                        fill=(col[0], col[1], col[2], alpha))
        else:
            d.ellipse([cx - pr, cy - pr, cx + pr, cy + pr],
                      fill=(col[0], col[1], col[2], alpha))


def _render_panel(d, layer, elapsed, w, h, a, ink_col,
                  text_left, text_right, style=None):
    """A translucent rounded backing plate (lower-third card) for legibility.

    Place it BEFORE text layers at the same region so text draws on top.
    y:     top edge as fraction (default 0.74)
    value: panel height as fraction of h (default 0.20)
    size:  corner radius in px (default 28)
    color: fill color (default ink/near-black)
    The panel fades + slides up on entrance.
    """
    dur = layer.dur or 0.5
    p = ease_out(progress_at(elapsed, layer.at, dur))
    if p <= 0:
        return
    top = (layer.y if layer.y is not None else 0.74) * h
    height = (layer.value if layer.value is not None else 0.20) * h
    margin = text_left * 0.6
    x0, x1 = margin, w - margin
    y1 = top + height
    slide = int(40 * (1 - p))
    radius = int(layer.size) if layer.size else 28
    base = layer.color or ink_col
    fill_alpha = int(165 * a * p)
    d.rounded_rectangle([x0, top + slide, x1, y1 + slide],
                        radius=radius,
                        fill=(base[0], base[1], base[2], fill_alpha))
    # Accent left edge.
    ac = style.colors["accent"] if style else (255, 107, 53)
    d.rounded_rectangle([x0, top + slide, x0 + 8, y1 + slide],
                        radius=4, fill=(ac[0], ac[1], ac[2], int(235 * a * p)))


def _render_spotlight(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A soft radial glow that focuses attention on a region, then fades.

    x,y:    center as fractions (default 0.5, 0.5)
    value:  radius as fraction of min(w,h) (default 0.45)
    color:  glow tint (default white); accent used for `anim: ring`
    anim:   fade (soft radial) | pulse (breathing glow loop)
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.6)
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    base_r = int((layer.value if layer.value is not None else 0.45) * min(w, h))
    intensity = ease_out(min(1.0, p))
    if layer.anim == "pulse":
        phase = (elapsed - layer.at) % 1.6
        intensity *= 0.6 + 0.4 * math.sin(phase / 1.6 * 2 * math.pi) ** 2
    col = layer.color or (255, 255, 255)
    # Build a radial gradient by stacking concentric translucent ellipses.
    steps = 18
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    peak = int(110 * a * intensity)
    for i in range(steps):
        t = i / steps
        r = int(base_r * (1.0 - t))
        alpha = int(peak * (1 - t) ** 2 / steps * 1.6)
        if alpha > 0 and r > 0:
            gd.ellipse([cx - r, cy - r, cx + r, cy + r],
                       fill=(col[0], col[1], col[2], alpha))
    sheet.alpha_composite(glow)


def _render_cornerframe(d, layer, elapsed, w, h, a, accent_col, style=None):
    """Cinematic corner brackets that draw on in sequence around a focus box.

    x,y:    center of the framed region as fractions (default 0.5, 0.5)
    value:  half-width as fraction of w (default 0.30); height tracks w*9/16
    size:   bracket arm length in px (default 60)
    anim:   draw (corners in sequence) | fade
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.8)
    if p <= 0:
        return
    half_w = (layer.value if layer.value is not None else 0.30) * w
    half_h = half_w * 9 / 16
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    x0, x1 = cx - half_w, cx + half_w
    y0, y1 = cy - half_h, cy + half_h
    arm = int(layer.size) if layer.size else 60
    lw = max(3, arm // 12)
    col = layer.color or accent_col
    rgb = (col[0], col[1], col[2], int(235 * a))

    # Four corners, each drawn across a quarter of the progress window.
    corners = [
        (x0, y0, [(0, 0), (arm, 0)], [(0, 0), (0, arm)]),                       # TL
        (x1, y0, [(-arm, 0), (0, 0)], [(0, 0), (0, arm)]),                      # TR
        (x0, y1, [(0, 0), (arm, 0)], [(0, -arm), (0, 0)]),                      # BL
        (x1, y1, [(-arm, 0), (0, 0)], [(0, -arm), (0, 0)]),                     # BR
    ]
    seq = "draw" if (layer.anim or "draw") == "draw" else "fade"
    for ci, (px, py, hseg, vseg) in enumerate(corners):
        if seq == "draw":
            local = max(0.0, min(1.0, p * 4 - ci))
        else:
            local = ease_out(p)
        if local <= 0:
            continue
        # Horizontal arm.
        hx0 = px + hseg[0][0]
        hx1 = px + hseg[0][0] + (hseg[1][0] - hseg[0][0]) * local
        d.line([(hx0, py + hseg[0][1]), (hx1, py + hseg[1][1])], fill=rgb, width=lw)
        # Vertical arm (only after horizontal mostly done, for a corner feel).
        if local > 0.4:
            vlocal = min(1.0, (local - 0.4) / 0.6)
            vy0 = py + vseg[0][1]
            vy1 = py + vseg[0][1] + (vseg[1][1] - vseg[0][1]) * vlocal
            d.line([(px + vseg[0][0], vy0), (px + vseg[1][0], vy1)], fill=rgb, width=lw)


def _render_dots(d, layer, elapsed, w, h, a, accent_col,
                 text_left, text_right, style=None):
    """A row of progress/step dots; active dot scales and fills.

    value: total number of dots (default 5)
    x,y:   first-dot anchor as fractions; defaults to left margin, 0.90
    size:  dot radius in px (default 9)
    The active index advances with `at` spacing; the last-specified index is
    taken from `start` (default value-1, i.e. all lit for a static indicator).
    For an animated count-up, set start=0 and dur to the total reveal time.
    """
    total = int(layer.value) if layer.value else 5
    active_target = int(layer.start) if layer.start is not None else total - 1
    p = ease_out(progress_at(elapsed, layer.at, layer.dur or 0.6))
    active = int(round(active_target * p))
    x0 = text_left + (layer.x or 0) * w if layer.x is not None else text_left
    yc = h * (layer.y if layer.y is not None else 0.90)
    r = int(layer.size) if layer.size else 9
    gap = r * 3
    col = layer.color or accent_col
    for i in range(total):
        cx = x0 + i * gap
        if i < active:
            d.ellipse([cx - r, yc - r, cx + r, yc + r],
                      fill=(col[0], col[1], col[2], int(235 * a)))
        elif i == active:
            # Pop the active dot.
            sp = ease_out_back(min(1.0, (elapsed - layer.at) * 3 % 1
                                   if layer.anim == "pulse" else 1.0))
            rr = r + 3 * sp
            d.ellipse([cx - rr, yc - rr, cx + rr, yc + rr],
                      fill=(col[0], col[1], col[2], int(255 * a)))
        else:
            d.ellipse([cx - r * 0.6, yc - r * 0.6, cx + r * 0.6, yc + r * 0.6],
                      fill=(col[0], col[1], col[2], int(90 * a)))


def _render_marquee(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A bottom news-ticker: a solid band with text continuously scrolling right→left.

    text:  ticker message; repeated seamlessly with a separator gap.
    y:     band top as fraction (default 0.94)
    value: band height as fraction of h (default 0.06)
    size:  font size in px (default 0.022*w)
    speed: pixels per second (default 180)
    The band fades in at `at`; the scroll loops for the scene's lifetime.
    """
    p = ease_out(progress_at(elapsed, layer.at, layer.dur or 0.5))
    if p <= 0:
        return
    band_h = (layer.value if layer.value is not None else 0.06) * h
    y0 = (layer.y if layer.y is not None else 0.94) * h
    col = layer.color or accent_col
    band = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    bd.rectangle([0, y0, w, y0 + band_h],
                 fill=(col[0], col[1], col[2], int(235 * a * p)))
    fs = int(layer.size) if layer.size else int(w * 0.022)
    f = _font(fs, bold=True, style=style)
    msg = layer.text + "   •   "
    msg_w = bd.textlength(msg, font=f)
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    txt_col = (20, 20, 28, int(255 * a * p)) if lum > 140 else (255, 255, 255, int(255 * a * p))
    speed = 180
    # Determine x from time via a periodic offset so it loops seamlessly over
    # one message width (kept deterministic — no Date/random).
    period = max(1.0, msg_w / speed)
    t = (elapsed - layer.at)
    offset = (t * speed) % msg_w
    ty = y0 + (band_h - fs) / 2
    # Draw enough copies to cover the band.
    x = -offset
    while x < w + msg_w:
        bd.text((x, ty), msg, font=f, fill=txt_col)
        x += msg_w
    sheet.alpha_composite(band)


def _render_stamp(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A rotated label that slams in with overshoot, like a rubber stamp.

    text:  stamp label
    x,y:   anchor (center) as fractions; defaults 0.82, 0.20
    size:  font size in px (default 0.030*w)
    color: stamp color (default accent)
    The stamp rotates from -18° with scale 0.4 to level + scale 1, overshooting.
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.5)
    if p <= 0:
        return
    fs = int(layer.size) if layer.size else int(w * 0.030)
    f = _font(fs, bold=True, style=style)
    text = layer.text.upper()
    tw = d.textlength(text, font=f)
    bbox = f.getbbox(text)
    th = bbox[3] - bbox[1]
    pad_x, pad_y = int(fs * 0.5), int(fs * 0.3)
    tile_w = int(tw + 2 * pad_x)
    tile_h = int(th + 2 * pad_y)
    tile = Image.new("RGBA", (tile_w, tile_h + 20), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    col = layer.color or accent_col
    alpha = int(255 * a * min(1.0, p * 1.5))
    td.rounded_rectangle([0, 0, tile_w, tile_h], radius=8,
                         outline=(col[0], col[1], col[2], alpha),
                         width=max(3, fs // 12))
    td.text((pad_x - bbox[0], pad_y - bbox[1]), text, font=f,
            fill=(col[0], col[1], col[2], alpha))
    # Overshoot: scale 0.4→1.1→1, rotation -18°→2°→0°.
    e = ease_out_back(min(1.0, p))
    scale = 0.4 + 0.6 * e
    rot = -18 * (1 - e)
    nw = max(1, int(tile_w * scale))
    nh = max(1, int((tile_h + 20) * scale))
    tile = tile.resize((nw, nh), Image.LANCZOS).rotate(rot, expand=True, resample=Image.BICUBIC)
    cx = w * (layer.x if layer.x is not None else 0.82)
    cy = h * (layer.y if layer.y is not None else 0.20)
    sheet.alpha_composite(tile, (int(cx - tile.width / 2), int(cy - tile.height / 2)))


def _render_ribbon(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A diagonal corner ribbon banner that slides in along the top-left corner.

    text:  ribbon label
    color: ribbon fill (default accent)
    size:  font size in px (default 0.022*w)
    A long band rotated -45° crosses the top-left corner, with tails extending
    past both edges. Slides diagonally in from off-corner over `dur`.
    """
    p = ease_out(progress_at(elapsed, layer.at, layer.dur or 0.5))
    if p <= 0:
        return
    fs = int(layer.size) if layer.size else int(w * 0.022)
    f = _font(fs, bold=True, style=style)
    text = layer.text.upper()
    tw = d.textlength(text, font=f)
    col = layer.color or accent_col
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    txt_col = (20, 20, 28) if lum > 140 else (255, 255, 255)
    # Long band so tails reach past both frame edges after rotation.
    band_w = int(w * 0.32)
    band_h = int(fs * 1.8)
    band = Image.new("RGBA", (band_w, band_h + 2), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    alpha = int(255 * a * min(1.0, p * 1.3))
    bd.rectangle([0, 0, band_w, band_h], fill=(col[0], col[1], col[2], alpha))
    # Folded tail triangles at both ends.
    fold = band_h
    bd.polygon([(0, 0), (fold, 0), (0, band_h)],
               fill=(int(col[0] * 0.7), int(col[1] * 0.7), int(col[2] * 0.7), alpha))
    bd.polygon([(band_w, 0), (band_w - fold, 0), (band_w, band_h)],
               fill=(int(col[0] * 0.7), int(col[1] * 0.7), int(col[2] * 0.7), alpha))
    bbox = f.getbbox(text)
    bd.text(((band_w - tw) / 2 - bbox[0], (band_h - (bbox[3] - bbox[1])) / 2 - bbox[1]),
            text, font=f, fill=(txt_col[0], txt_col[1], txt_col[2], alpha))
    band = band.rotate(-45, expand=True, resample=Image.BICUBIC)
    # After rotation the band runs along the top-left diagonal. Rest the text
    # center at `rest` px out along y=x; slide in from further out.
    rest = fs * 2.4
    slide = (1 - p) * w * 0.5
    cx = rest + slide
    sheet.alpha_composite(band, (int(cx - band.width / 2), int(cx - band.height / 2)))


def _render_glitch(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Large glitch text: RGB channels split horizontally and jitter over time.

    text:  glitch content
    x,y:   anchor as fractions (default center)
    size:  font size in px (default 0.085*w)
    color: base color (default on_photo/white)
    After a 0.4s settle, a periodic micro-glitch fires every ~2.2s.
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.5)
    if p <= 0:
        return
    fs = int(layer.size) if layer.size else int(w * 0.085)
    f = _font(fs, bold=True, style=style)
    text = layer.text
    tw = d.textlength(text, font=f)
    bbox = f.getbbox(text)
    th = bbox[3] - bbox[1]
    pad = int(fs * 0.3)
    tile_w = int(tw + 2 * pad + 40)
    tile_h = int(th + 2 * pad + 40)
    tile = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    col = layer.color or (245, 245, 245)
    base_a = int(255 * a * min(1.0, p * 1.5))
    t = elapsed - layer.at
    # Glitch amount: large during settle-in, then quiet, then periodic spikes.
    settle = max(0.0, 1.0 - t / 0.4) * 10
    spike = 1.0 if (t % 2.2) < 0.18 else 0.0
    # Deterministic jitter from a triangle/sine mix (no random — must resume).
    j = math.sin(t * 37.0) * 4.0 + math.sin(t * 71.3) * 2.0
    amp = abs(settle + spike * (6 + abs(j)))
    split_r = int(round(amp * 0.9))
    split_b = int(round(amp * 1.1))
    tx = pad + 20 - bbox[0]
    ty = pad + 20 - bbox[1]
    # Red and blue offsets; green/base at center.
    td.text((tx + split_r, ty), text, font=f,
            fill=(255, 40, 60, int(base_a * 0.85)))
    td.text((tx - split_b, ty), text, font=f,
            fill=(40, 120, 255, int(base_a * 0.85)))
    td.text((tx, ty), text, font=f,
            fill=(col[0], col[1], col[2], base_a))
    # Slice jitter: offset a few horizontal bands during a spike.
    if spike > 0 and tile_h > 0:
        bands = int((t * 13) % 3) + 1
        for k in range(bands):
            y0 = int((((k + 1) * 0.27 + math.sin(t * 9 + k) * 0.5) % 1.0) * tile_h)
            y1 = min(tile_h, y0 + max(2, int(fs * 0.08)))
            slice_h = y1 - y0
            if slice_h <= 0:
                continue
            crop = tile.crop((0, y0, tile_w, y1))
            dx = int(round(math.sin(t * 53 + k * 2.1) * (10 + amp)))
            tile.paste(crop, (dx, y0), crop)
    ax = layer.x if layer.x is not None else 0.5
    ay = layer.y if layer.y is not None else 0.42
    sheet.alpha_composite(tile, (int(w * ax - tile_w / 2), int(h * ay - tile_h / 2)))


def _render_card(sheet, d, layer, elapsed, w, h, a, accent_col,
                 text_left, text_right, style=None):
    """A torn paper cutout card (collage style). Place BEFORE the text it backs.

    value:  width as fraction of usable width (default 0.92)
    size:   height as fraction of h (default 0.22)
    y:      top edge as fraction of h (default 0.62)
    color:  paper fill (default style bg / off-white)
    anim:   rise (slide up + fade) | pop (scale overshoot) | fade
    Rough edge seed is fixed per layer so it doesn't shimmer.
    """
    dur = layer.dur or 0.45
    p = ease_out(progress_at(elapsed, layer.at, dur))
    if p <= 0:
        return
    cw = int((layer.value if layer.value is not None else 0.92) *
             (text_right - text_left))
    ch = int((layer.size if layer.size is not None else 0.22) * h)
    x0 = text_left + ((layer.x or 0.0) * w if layer.x is not None else 0)
    yc = (layer.y if layer.y is not None else 0.62) * h
    y0 = int(yc - ch / 2 + (1 - p) * 40)  # rise
    fill = tuple(layer.color) if layer.color else (
        tuple(style.colors["bg"]) if style else (242, 236, 224))
    inkc = tuple(style.colors.get("ink", (20, 20, 28))) if style else (30, 28, 24)
    seed = int(layer.at * 1000 + cw + ch) & 0xffff
    card = texture_mod.torn_card(
        cw, ch, fill=fill, border=inkc,
        roughness=max(3, int(w * 0.004)), seed=seed)
    if layer.anim == "pop":
        sp = ease_out_back(min(1.0, p))
        card = card.resize((max(1, int(card.width * sp)),
                            max(1, int(card.height * sp))), Image.LANCZOS)
    al = card.split()[3].point(lambda v: int(v * a * p))
    card.putalpha(al)
    import random as _random
    rot = _random.Random(seed).uniform(-1.2, 1.2)
    if abs(rot) > 0.05:
        card = card.rotate(rot, expand=True, resample=Image.BICUBIC)
    px = int(x0 + (cw - card.width) / 2)
    py = int(y0 + (ch - card.height) / 2)
    sheet.alpha_composite(card, (px, py))


def _wave_tokenize(text: str) -> list[str]:
    """Split into render units: CJK chars individually, Latin/numbers as words."""
    return re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)?|[一-鿿]|\s+", text)


def _render_wave(sheet, d, layer, elapsed, w, h, a, accent_col, style=None,
                 white_col=(255, 255, 255), title_y_frac=None, text_left=None):
    """Title text where each unit bobs up/down on a traveling sine wave.

    x/y/anchor/color behave like the title layer. After a quick fade-in, the
    wave keeps undulating for the scene's lifetime.
    """
    at = layer.at
    intro = layer.dur or 0.6
    if elapsed < at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - at) / intro)))
    fsize = int(layer.size) if layer.size else int(w * 0.072)
    f = _font(fsize, bold=True, style=style)
    col = layer.color or white_col
    tokens = _wave_tokenize(layer.text)
    units = []
    total = 0
    for t in tokens:
        wd = d.textlength(t, font=f)
        units.append((t, wd))
        total += wd
    # Anchor / x.
    anchor = layer.anchor or "center"
    if layer.x is not None:
        x0 = w * layer.x - total / 2
    elif anchor == "top-left":
        x0 = text_left if text_left is not None else w * 0.06
    elif anchor == "bottom-left":
        x0 = text_left if text_left is not None else w * 0.06
    else:
        x0 = (w - total) / 2
    y_frac = layer.y if layer.y is not None else (title_y_frac if title_y_frac is not None else 0.32)
    baseline = h * y_frac
    # Per-unit width is small; advance sequentially. Wave amplitude grows with intro.
    amp = fsize * 0.16 * p
    phase_speed = 3.2
    spacing = 0
    x = x0
    for i, (t, wd) in enumerate(units):
        # Phase delay across units so the wave travels left→right.
        phase = elapsed * phase_speed - i * 0.45
        bob = -math.sin(phase) * amp
        alpha = int(255 * a * p)
        d.text((x, baseline + bob), t, font=f,
               fill=(col[0], col[1], col[2], alpha))
        x += wd + spacing


def _draw_starburst(d, cx, cy, r, fill, alpha):
    """Draw a soft four-point sparkle (cross + diamond glow)."""
    r = max(1.0, r)
    col = (fill[0], fill[1], fill[2], int(alpha))
    # Diagonal cross arms.
    d.line([(cx - r, cy), (cx + r, cy)], fill=col, width=max(1, int(r * 0.12)))
    d.line([(cx, cy - r), (cx, cy + r)], fill=col, width=max(1, int(r * 0.12)))
    # Bright core.
    cr = max(1.0, r * 0.22)
    d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=col)


def _render_sparkle(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Twinkling four-point sparkles scattered around an anchor point.

    x,y:   center as fractions (default 0.5, 0.4)
    value: number of sparkles (default 10)
    size:  spread radius as fraction of min(w,h) (default 0.18)
    color: sparkle color (default highlight, fallback accent)
    Each sparkle twinkles on its own deterministic phase.
    """
    if elapsed < layer.at - 0.05:
        return
    n = int(layer.value) if layer.value is not None else 10
    spread = (layer.size if layer.size is not None else 0.18) * min(w, h)
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.4)
    col = layer.color or accent_col
    t = elapsed - layer.at
    for i in range(n):
        # Deterministic polar placement (no random — must be reproducible).
        ang = (i * 2.39996) % 6.2832          # golden-angle distribution
        rad = spread * (0.35 + 0.65 * ((i * 0.61803) % 1.0))
        sx = cx + math.cos(ang) * rad
        sy = cy + math.sin(ang) * rad * 0.62
        # Twinkle: independent period/phase per sparkle.
        period = 0.9 + (i % 5) * 0.22
        phase = (i * 1.7) % 6.2832
        tw = max(0.0, math.sin(t / period * 6.2832 + phase))
        tw = tw ** 2
        if tw <= 0.02:
            continue
        base_r = spread * (0.05 + 0.05 * ((i * 0.37) % 1.0))
        _draw_starburst(d, sx, sy, base_r * (0.6 + tw), col, 255 * a * tw)


def _render_radar(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A rotating radar sweep around an anchor, with outward pinging rings.

    x,y:   center as fractions (default 0.5, 0.5)
    value: radius as fraction of min(w,h) (default 0.16)
    size:  ring thickness in px (default 4)
    A translucent wedge rotates continuously; ping rings expand + fade every
    ~1.8s. Useful for "locating" a data point on a map/photo.
    """
    if elapsed < layer.at - 0.05:
        return
    fade = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.6))))
    if fade <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    R = (layer.value if layer.value is not None else 0.16) * min(w, h)
    lw = int(layer.size) if layer.size else 4
    col = layer.color or accent_col
    t = elapsed - layer.at
    # Rotating translucent wedge: draw on a temp RGBA so the pie alpha doesn't
    # punch holes in other layers.
    sweep = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sweep)
    ang = (t * 120.0) % 360       # degrees, continuous rotation
    wedge_alpha = int(110 * a * fade)
    sd.pieslice([cx - R, cy - R, cx + R, cy + R],
                start=ang - 38, end=ang,
                fill=(col[0], col[1], col[2], wedge_alpha))
    # Bright leading edge.
    lead = math.radians(ang)
    sd.line([(cx, cy), (cx + math.cos(lead) * R, cy + math.sin(lead) * R)],
            fill=(col[0], col[1], col[2], int(235 * a * fade)), width=max(1, lw))
    # Faint full track ring.
    sd.ellipse([cx - R, cy - R, cx + R, cy + R],
               outline=(col[0], col[1], col[2], int(90 * a * fade)), width=max(1, lw // 2))
    # Pinging rings: two staggered expanders.
    for k in range(2):
        phase = ((t + k * 0.9) % 1.8) / 1.8
        pr = R * phase
        pa = int(180 * a * fade * (1 - phase))
        if pa > 4:
            sd.ellipse([cx - pr, cy - pr, cx + pr, cy + pr],
                       outline=(col[0], col[1], col[2], pa), width=max(1, lw))
    sheet.alpha_composite(sweep)
    # Center dot (drawn directly on sheet).
    cr = max(2.0, R * 0.03)
    d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr],
              fill=(col[0], col[1], col[2], int(255 * a * fade)))


def _render_marker(sheet, d, layer, elapsed, w, h, a, accent_col, style=None,
                   highlight_col=None, text_left=None):
    """A hand-drawn-style underline/circle that strokes in around the text.

    text:  label to mark (rendered in body-ish size)
    x,y:   top-left anchor as fractions; default (0.5 center, 0.66)
    size:  font size in px (default 0.040*w)
    value: marker shape: 0 = squiggle underline (default), 1 = rough circle.
    color: marker stroke (default highlight color).
    Path draws progressively over `dur`, then text fades on top.
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.8)
    if p <= 0:
        return
    fs = int(layer.size) if layer.size else int(w * 0.040)
    f = _font(fs, bold=True, style=style)
    text = layer.text
    tw = d.textlength(text, font=f)
    bbox = f.getbbox(text)
    th = bbox[3] - bbox[1]
    if layer.x is not None or layer.y is not None:
        x0 = w * (layer.x if layer.x is not None else 0.5) - tw / 2
        y0 = h * (layer.y if layer.y is not None else 0.66)
    else:
        x0 = (text_left if text_left is not None else w * 0.08)
        y0 = h * 0.66
    col = layer.color or highlight_col or accent_col
    shape = layer.value if layer.value is not None else 0.0
    alpha = int(255 * a)
    pad_x, pad_y = fs * 0.25, fs * 0.18
    if shape >= 0.5:
        # Rough circle around the text, drawn as an arc that sweeps ~full circle
        # with a slight hand-drawn wobble via two offset arcs.
        box = [x0 - pad_x, y0 - pad_y, x0 + tw + pad_x, y0 + th + pad_y]
        span = 330 * p
        d.arc(box, start=-90, end=-90 + span,
              fill=(col[0], col[1], col[2], alpha), width=max(2, fs // 14))
    else:
        # Squiggle underline: a sine wave stroke drawn left→right.
        steps = 40
        drawn = int(steps * p)
        if drawn > 1:
            amp = th * 0.18
            yline = y0 + th + pad_y * 0.6
            pts = []
            for i in range(drawn + 1):
                frac = i / steps
                px = x0 + frac * tw
                py = yline + math.sin(frac * math.pi * 4) * amp
                pts.append((px, py))
            d.line(pts, fill=(col[0], col[1], col[2], alpha),
                   width=max(2, fs // 16), joint="curve")
    # Text fades in once the stroke is mostly drawn.
    ta = int(255 * a * min(1.0, max(0.0, (p - 0.55) / 0.4)))
    if ta > 0:
        d.text((x0 - bbox[0], y0 - bbox[1]), text, font=f,
               fill=(255, 255, 255, ta))


def _render_flip(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Split-flap display number: digits tumble to the target value.

    text:  display format string; digits in it flip, other chars stay.
           e.g. "2026", "82.6%", "+4×".
    value: target numeric value (optional); if given, the first numeric run
           in `text` is replaced by the interpolated number from `start`.
    start: count start (default 0).
    x,y:   anchor as fractions (default center, 0.42).
    size:  digit height in px (default 0.10*w).
    color: digit color (default white).
    Each digit flips on a staggered schedule.
    """
    p = progress_at(elapsed, layer.at, layer.dur or 1.0)
    if p <= 0:
        return
    display = layer.text
    # Numeric interpolation if value provided.
    if layer.value is not None:
        start = layer.start if layer.start is not None else 0.0
        m = re.search(r"\d[\d.,]*", display)
        if m:
            src = m.group(0)
            decimals = len(src.split(".")[1]) if "." in src else 0
            num = start + (layer.value - start) * ease_out(p)
            if decimals > 0:
                s = f"{num:.{decimals}f}"
            else:
                s = str(int(round(num)))
            display = display[:m.start()] + s + display[m.end():]

    dh = int(layer.size) if layer.size else int(w * 0.10)
    f = _font(dh, bold=True, style=style)
    col = layer.color or (245, 245, 245)
    # Digit tile geometry.
    digit_chars = set("0123456789")
    # Measure widest digit + padding for uniform tiles.
    max_dw = max((d.textlength(c, font=f) for c in "0123456789"), default=dh * 0.6)
    tile_w = max_dw + dh * 0.32
    tile_h = dh * 1.25
    # Compute total width across characters.
    widths = []
    for ch in display:
        if ch in digit_chars:
            widths.append(tile_w)
        elif ch == ".":
            widths.append(dh * 0.4)
        else:
            widths.append(d.textlength(ch, font=f) + dh * 0.1)
    total = sum(widths)
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.42)
    x = cx - total / 2
    num_digits = sum(1 for c in display if c in digit_chars)
    digit_idx = 0
    # Background card behind the whole number.
    card_pad = dh * 0.12
    card = Image.new("RGBA", (int(total + 2 * card_pad), int(tile_h + 2 * card_pad)), (0, 0, 0, 0))
    sheet.alpha_composite(card, (int(x - card_pad), int(cy - tile_h / 2 - card_pad)))
    for ch in display:
        cw = widths.pop(0)
        if ch in digit_chars:
            target = int(ch)
            # Stagger: each digit flips slightly later; progress for this digit.
            local = min(1.0, max(0.0, (p - digit_idx * 0.10) / max(0.001, 1.0 - digit_idx * 0.10)))
            local = ease_out(local)
            # During flip the shown digit cycles; settle on target.
            if local >= 1.0:
                shown = target
                flip_t = 1.0
            else:
                shown = int(local * (target + 3)) % 10
                flip_t = local
            # Tile background.
            tile_x0, tile_y0 = x, cy - tile_h / 2
            tile = Image.new("RGBA", (int(cw), int(tile_h)), (18, 20, 28, int(235 * a)))
            td = ImageDraw.Draw(tile)
            td.rectangle([0, 0, cw, tile_h], outline=(col[0], col[1], col[2], int(60 * a)), width=1)
            # Midline split.
            td.line([(0, tile_h / 2), (cw, tile_h / 2)],
                    fill=(0, 0, 0, int(120 * a)), width=2)
            # Flip "upper half" wipe: a dark band sweeping vertically to suggest
            # the flap rotating over.
            flap_h = tile_h * 0.5 * (1 - abs(flip_t - 0.5) * 2) if local < 1 else 0
            if flap_h > 0:
                td.rectangle([0, tile_h / 2 - flap_h / 2, cw, tile_h / 2 + flap_h / 2],
                             fill=(8, 9, 14, int(220 * a)))
            ch_w = d.textlength(str(shown), font=f)
            bbox = f.getbbox(str(shown))
            td.text(((cw - ch_w) / 2 - bbox[0], (tile_h - (bbox[3] - bbox[1])) / 2 - bbox[1]),
                    str(shown), font=f, fill=(col[0], col[1], col[2], int(255 * a)))
            sheet.alpha_composite(tile, (int(tile_x0), int(tile_y0)))
            digit_idx += 1
        else:
            bbox = f.getbbox(ch)
            d.text((x + (cw - d.textlength(ch, font=f)) / 2 - bbox[0],
                    cy - (bbox[3] - bbox[1]) / 2 - bbox[1]),
                   ch, font=f, fill=(col[0], col[1], col[2], int(255 * a)))
        x += cw


def _render_speedlines(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Burst of radial speed lines radiating from an anchor point.

    x,y:   origin as fractions (default 0.5, 0.5)
    value: number of lines (default 28)
    size:  line length as fraction of min(w,h) (default 0.30)
    dur:   burst fade-in/out window; lines persist with subtle shimmer after.
    Lines converge toward the center (thicker/farther out, taper inward),
    like manga/anime impact framing.
    """
    p = progress_at(elapsed, layer.at, layer.dur or 0.5)
    if p <= 0:
        return
    n = int(layer.value) if layer.value is not None else 28
    length = (layer.size if layer.size is not None else 0.30) * min(w, h)
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    # Hold at full alpha, then fade after at+dur if a total window were given;
    # here we just keep the burst alive with a shimmering per-line alpha.
    t = elapsed - layer.at
    col = layer.color or (255, 255, 255)
    inner = length * 0.18
    for i in range(n):
        ang = (i / n) * 6.2832 + 0.05 * math.sin(t * 1.5 + i)
        # Leave gaps around 0/180° so the center subject reads.
        shim = 0.55 + 0.45 * math.sin(t * 6 + i * 1.7) ** 2
        alpha = int(255 * a * p * shim)
        if alpha <= 4:
            continue
        r1 = inner
        r2 = length * (0.75 + 0.25 * ((i * 0.37) % 1.0))
        x1 = cx + math.cos(ang) * r1
        y1 = cy + math.sin(ang) * r1
        x2 = cx + math.cos(ang) * r2
        y2 = cy + math.sin(ang) * r2
        lw = max(1, int(length * 0.012 * (0.6 + 0.4 * ((i * 0.71) % 1.0))))
        d.line([(x1, y1), (x2, y2)], fill=(col[0], col[1], col[2], alpha), width=lw)


_SCRAMBLE_GLYPHS = "ABCDEFGHJKMNPQRSTUVWXYZ0123456789#%&@<>=+*/\\|"


def _render_scramble(sheet, d, layer, elapsed, w, h, a, accent_col, style=None,
                     white_col=(255, 255, 255), title_y_frac=None, text_left=None):
    """Text that decodes in place: glyphs scramble then lock left→right.

    x/y/anchor/color behave like a title. CJK characters flicker between a
    fixed set of lookalike CJK glyphs; Latin/digits flicker through a symbol set.
    """
    at = layer.at
    dur = layer.dur or 1.0
    if elapsed < at - 0.05:
        return
    p = min(1.0, max(0.0, (elapsed - at) / dur))
    fsize = int(layer.size) if layer.size else int(w * 0.058)
    f = _font(fsize, bold=True, style=style)
    col = layer.color or white_col
    text = layer.text
    units = _wave_tokenize(text)
    total = sum(d.textlength(u, font=f) for u in units)
    anchor = layer.anchor or "center"
    if layer.x is not None:
        x0 = w * layer.x - total / 2
    elif anchor in ("top-left", "bottom-left"):
        x0 = text_left if text_left is not None else w * 0.06
    else:
        x0 = (w - total) / 2
    y_frac = layer.y if layer.y is not None else (title_y_frac if title_y_frac is not None else 0.34)
    y0 = h * y_frac
    bbox = f.getbbox("Hg")
    n = len(units)
    x = x0
    for i, u in enumerate(units):
        wd = d.textlength(u, font=f)
        if u.strip() == "":
            x += wd
            continue
        # Lock window: each unit locks as p sweeps left→right. Units overlap
        # slightly but every unit is guaranteed locked by p=1.0.
        start = i / (n + 1)
        end = (i + 1.6) / (n + 1)
        lock = min(1.0, max(0.0, (p - start) / (end - start)))
        if lock >= 1.0:
            shown = u
        else:
            if re.match(r"[一-鿿]", u):
                pool = "水火土木金风月天山人大小心中日口手目"
            else:
                pool = _SCRAMBLE_GLYPHS
            # Deterministic pick per frame: mix time, unit index, and a per-glyph
            # counter so adjacent glyphs don't move in lockstep.
            step = int((elapsed - at) * 22 + i * 3.7)
            idx = (step * 1103515245 + 12345 + i * 7) % len(pool)
            shown = pool[idx]
        # Dim scrambling glyphs, full brightness when locked.
        alpha = int(255 * a * (0.45 + 0.55 * lock))
        d.text((x, y0), shown, font=f, fill=(col[0], col[1], col[2], alpha))
        x += wd


def _render_halftone(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Expanding halftone-dot ripple around an anchor (data emphasis).

    x,y:   center as fractions (default 0.5, 0.5)
    value: max radius as fraction of min(w,h) (default 0.20)
    size:  dot base radius in px (default 5)
    Dots are arranged on a staggered grid; those inside the expanding ripple
    swell from tiny to full size, giving a "sonic dot wave" look.
    """
    if elapsed < layer.at - 0.05:
        return
    R = (layer.value if layer.value is not None else 0.20) * min(w, h)
    base_r = (layer.size if layer.size is not None else 5)
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    col = layer.color or accent_col
    t = elapsed - layer.at
    # Two staggered ripple fronts.
    front1 = ((t * R * 0.9) % (R * 1.4))
    front2 = ((t * R * 0.9 + R * 0.7) % (R * 1.4))
    spacing = base_r * 3.2
    rows = int(R / spacing) + 1
    for gy in range(-rows, rows + 1):
        y = cy + gy * spacing
        off = (spacing / 2) if (gy % 2) else 0
        for gx in range(-rows, rows + 1):
            x = cx + gx * spacing + off
            dist = math.hypot(x - cx, y - cy)
            if dist > R:
                continue
            # Grow dots near either front, keep a faint baseline dot elsewhere.
            near1 = max(0.0, 1.0 - abs(dist - front1) / (spacing * 1.2))
            near2 = max(0.0, 1.0 - abs(dist - front2) / (spacing * 1.2))
            swell = max(near1, near2) ** 1.5
            r = base_r * (0.25 + 0.95 * swell)
            alpha = int(255 * a * (0.18 + 0.82 * swell))
            if alpha <= 4:
                continue
            d.ellipse([x - r, y - r, x + r, y + r],
                      fill=(col[0], col[1], col[2], alpha))


def _render_reticle(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A targeting/camera-focus reticle that locks onto a point.

    x,y:   target point as fractions (default 0.5, 0.5)
    value: bracket half-size as fraction of min(w,h) (default 0.08)
    size:  box half-extent that brackets converge to, in px (default value*h*0.6)
    Four L-shaped brackets start far out and snap inward, thin crosshairs
    extend to the frame edges, and the center pulses once locked.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(progress_at(elapsed, layer.at, layer.dur or 0.6))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    half = (layer.value if layer.value is not None else 0.08) * min(w, h)
    rest = half * 0.6
    cur = half + (rest - half) * p        # converge inward
    cur = max(8.0, cur)
    arm = cur * 0.5
    lw = max(2, int(half * 0.06))
    col = layer.color or accent_col
    alpha = int(255 * a)
    # Four corner brackets.
    brackets = [
        (cx - cur, cy - cur, 1, 1),
        (cx + cur, cy - cur, -1, 1),
        (cx - cur, cy + cur, 1, -1),
        (cx + cur, cy + cur, -1, -1),
    ]
    for bx, by, sx, sy in brackets:
        d.line([(bx, by), (bx + sx * arm, by)],
               fill=(col[0], col[1], col[2], alpha), width=lw)
        d.line([(bx, by), (bx, by + sy * arm)],
               fill=(col[0], col[1], col[2], alpha), width=lw)
    # Crosshairs (dim).
    ch_alpha = int(120 * a)
    d.line([(0, cy), (cx - cur * 1.2, cy)], fill=(col[0], col[1], col[2], ch_alpha), width=1)
    d.line([(cx + cur * 1.2, cy), (w, cy)], fill=(col[0], col[1], col[2], ch_alpha), width=1)
    d.line([(cx, 0), (cx, cy - cur * 1.2)], fill=(col[0], col[1], col[2], ch_alpha), width=1)
    d.line([(cx, cy + cur * 1.2), (cx, h)], fill=(col[0], col[1], col[2], ch_alpha), width=1)
    # Pulsing center ring once locked.
    t = elapsed - layer.at
    pulse = (math.sin(t * 4.0) * 0.5 + 0.5) * (1.0 - 0.3) + 0.3
    cr = half * 0.12 * (0.7 + pulse * 0.6)
    d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr],
              outline=(col[0], col[1], col[2], int(220 * a * pulse)), width=max(1, lw // 2))
    d.ellipse([cx - 2, cy - 2, cx + 2, cy + 2],
              fill=(col[0], col[1], col[2], int(255 * a)))


def _render_scan(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A HUD scanning region: a frame box with a bright line sweeping vertically.

    x,y:   center of the scan box as fractions (default 0.5, 0.5)
    value: box half-height as fraction of h (default 0.16)
    size:  box half-width as fraction of w (default value * 1.5)
    Draws corner ticks, a faint vertical grid, and a horizontal scan line that
    oscillates top→bottom, plus a soft glow band around the line.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    hh = (layer.value if layer.value is not None else 0.16) * h
    hw = (layer.size if layer.size is not None else 0.24) * w
    col = layer.color or accent_col
    t = elapsed - layer.at
    # Box outline + corner accents.
    box_alpha = int(180 * a * p)
    lw = 2
    d.rectangle([cx - hw, cy - hh, cx + hw, cy + hh],
                outline=(col[0], col[1], col[2], box_alpha), width=1)
    tick = min(hw, hh) * 0.12
    for sx, sy in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
        d.line([(cx + sx * hw, cy + sy * hh), (cx + sx * hw + sx * tick, cy + sy * hh)],
               fill=(col[0], col[1], col[2], int(255 * a * p)), width=lw)
        d.line([(cx + sx * hw, cy + sy * hh), (cx + sx * hw, cy + sy * hh + sy * tick)],
               fill=(col[0], col[1], col[2], int(255 * a * p)), width=lw)
    # Faint internal vertical grid lines.
    for gx in range(-2, 3):
        if gx == 0:
            continue
        xx = cx + gx * hw / 3
        d.line([(xx, cy - hh), (xx, cy + hh)],
               fill=(col[0], col[1], col[2], int(35 * a * p)), width=1)
    # Sweeping scan line (triangle wave over ~1.8s).
    period = 1.8
    phase = (t % period) / period
    frac = 2 * phase if phase < 0.5 else 2 - 2 * phase
    ly = cy - hh + frac * 2 * hh
    # Soft glow band around the line.
    band = 22
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([cx - hw, ly - band / 2, cx + hw, ly + band / 2],
                 fill=(col[0], col[1], col[2], int(55 * a * p)))
    sheet.alpha_composite(glow)
    d.line([(cx - hw, ly), (cx + hw, ly)],
           fill=(col[0], col[1], col[2], int(255 * a * p)), width=2)


def _render_lightrays(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Volumetric god rays fanning out from an anchor point.

    x,y:   source as fractions (default 0.5, 0.5)
    value: ray length as fraction of min(w,h) (default 0.55)
    size:  number of rays (default 12)
    Soft translucent wedges rotate slowly, with a per-ray breathing alpha.
    Rendered on a temp layer so overlapping wedges accumulate softly.
    """
    if elapsed < layer.at - 0.05:
        return
    fade = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.7))))
    if fade <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    R = (layer.value if layer.value is not None else 0.55) * min(w, h)
    n = int(layer.size) if layer.size else 12
    col = layer.color or (255, 255, 255)
    t = elapsed - layer.at
    rays = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rays)
    base_rot = t * 12.0
    for i in range(n):
        center = (i / n) * 360 + base_rot
        half = 360 / n * 0.42
        breath = 0.45 + 0.55 * (math.sin(t * 1.3 + i * 0.9) * 0.5 + 0.5)
        alpha = int(28 * a * fade * breath)
        # Tapered ray: draw a wide wedge triangle from source to arc.
        a0 = math.radians(center - half)
        a1 = math.radians(center + half)
        p1 = (cx + math.cos(a0) * R, cy + math.sin(a0) * R)
        p2 = (cx + math.cos(a1) * R, cy + math.sin(a1) * R)
        rd.polygon([(cx, cy), p1, p2],
                   fill=(col[0], col[1], col[2], alpha))
    # Soften the whole ray field.
    rays = rays.filter(ImageFilter.GaussianBlur(radius=R * 0.03))
    sheet.alpha_composite(rays)


def _render_equalizer(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A row of VU-meter bars that bounce on independent sine phases.

    x,y:   bottom-center anchor as fractions (default 0.5, 0.62)
    value: number of bars (default 14)
    size:  bar width in px (default w*0.012)
    dur:   intro fade duration; bars keep animating after.
    Bar heights and colors (accent → accent2) suggest audio/data energy.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    n = int(layer.value) if layer.value is not None else 14
    bw = int(layer.size) if layer.size else int(w * 0.012)
    gap = max(2, int(bw * 0.55))
    total = n * bw + (n - 1) * gap
    cx = w * (layer.x if layer.x is not None else 0.5)
    base_y = h * (layer.y if layer.y is not None else 0.62)
    max_h = (layer.size if layer.size is not None else bw * 9)
    max_h = bw * 9
    col = layer.color or accent_col
    accent2 = None
    if style and style.colors:
        accent2 = style.colors.get("accent2")
    t = elapsed - layer.at
    x0 = cx - total / 2
    for i in range(n):
        # Composite of sines for an organic, non-uniform bounce.
        v = (math.sin(t * 5.0 + i * 0.7) * 0.5 + 0.5)
        v += 0.4 * (math.sin(t * 8.7 + i * 1.3) * 0.5 + 0.5)
        v = max(0.15, min(1.0, v / 1.4))
        bh = max_h * v * p
        x = x0 + i * (bw + gap)
        # Color interpolate accent→accent2 across the row.
        if accent2:
            f2 = i / max(1, n - 1)
            rc = tuple(int(col[k] + (accent2[k] - col[k]) * f2) for k in range(3))
        else:
            rc = col
        d.rounded_rectangle(
            [x, base_y - bh, x + bw, base_y],
            radius=max(1, bw // 3),
            fill=(rc[0], rc[1], rc[2], int(240 * a)),
        )


def _render_callout(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A leader-line callout: an elbow line from a point to a small label box.

    x,y:   target point on the image (fractions, required)
    size:  label-box anchor x as fraction (default 0.78)
    value: label-box anchor y as fraction (default 0.20)
    text:  label text
    The line draws in first, then the label pill + dot fade in.
    """
    if layer.x is None or layer.y is None:
        return
    p = progress_at(elapsed, layer.at, layer.dur or 0.6)
    if p <= 0:
        return
    tx, ty = w * layer.x, h * layer.y
    lx = w * (layer.size if layer.size is not None else 0.78)
    ly = h * (layer.value if layer.value is not None else 0.20)
    col = layer.color or accent_col
    e = ease_out(p)
    # Elbow: horizontal segment from label, then diagonal to target.
    midx = lx + (tx - lx) * 0.45
    seg1_end = min(1.0, p / 0.6)
    # Segment 1: label -> elbow.
    if seg1_end > 0:
        d.line([(lx, ly), (lx + (midx - lx) * seg1_end, ly)],
               fill=(col[0], col[1], col[2], int(235 * a)), width=2)
    # Segment 2: elbow -> target.
    if p > 0.6:
        seg2 = ease_out((p - 0.6) / 0.4)
        d.line([(midx, ly), (midx + (tx - midx) * seg2, ly + (ty - ly) * seg2)],
               fill=(col[0], col[1], col[2], int(235 * a)), width=2)
    # Target dot appears as the line arrives.
    if p > 0.55:
        da = int(255 * a * ease_out((p - 0.55) / 0.45))
        d.ellipse([tx - 5, ty - 5, tx + 5, ty + 5],
                  outline=(col[0], col[1], col[2], da), width=2)
        d.ellipse([tx - 2, ty - 2, tx + 2, ty + 2],
                  fill=(col[0], col[1], col[2], da))
    # Label pill.
    if p < 0.6:
        return
    la = ease_out((p - 0.6) / 0.4)
    fs = int(w * 0.020)
    f = _font(fs, bold=True, style=style)
    tw = d.textlength(layer.text, font=f)
    bbox = f.getbbox(layer.text)
    th = bbox[3] - bbox[1]
    pad_x, pad_y = int(fs * 0.7), int(fs * 0.5)
    box_w = int(tw + 2 * pad_x)
    box_h = int(th + 2 * pad_y)
    # Place box so its left edge connects at (lx,ly), clamp to frame.
    bx = min(w - box_w - 8, max(8, lx + 8))
    by = min(h - box_h - 8, max(8, ly - box_h / 2))
    pill = Image.new("RGBA", (box_w + 8, box_h + 8), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pill)
    pd.rounded_rectangle([4, 4, box_w + 4, box_h + 4], radius=box_h // 2,
                         fill=(col[0], col[1], col[2], int(235 * a * la)))
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    txt_col = (20, 20, 28) if lum > 140 else (255, 255, 255)
    pd.text((pad_x + 4 - bbox[0], pad_y + 4 - bbox[1]),
            layer.text, font=f,
            fill=(txt_col[0], txt_col[1], txt_col[2], int(255 * a * la)))
    sheet.alpha_composite(pill, (int(bx - 4), int(by - 4)))


def _render_bokeh(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Soft floating bokeh circles drifting upward for atmosphere/depth.

    x,y:   center region as fractions (default 0.5, 0.6)
    value: number of spots (default 18)
    size:  max spot radius as fraction of min(w,h) (default 0.06)
    Spots drift upward and sideways on slow sine paths, pulsing gently.
    Rendered to a blurred temp layer for genuine soft edges.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.8))))
    if p <= 0:
        return
    n = int(layer.value) if layer.value is not None else 18
    max_r = (layer.size if layer.size is not None else 0.06) * min(w, h)
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.6)
    col = layer.color or (255, 255, 255)
    t = elapsed - layer.at
    bokeh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bokeh)
    for i in range(n):
        # Deterministic per-particle offsets.
        seed = i * 12.9898
        ox = math.sin(seed) * w * 0.42
        oy = math.cos(seed * 1.3) * h * 0.35
        # Upward drift, wrapping around the region.
        speed = 14 + (i % 5) * 6
        drift_y = (t * speed + (i * 37) % 200) % (h * 0.9)
        x = cx + ox + math.sin(t * 0.4 + i) * w * 0.03
        y = cy + oy - drift_y
        # Wrap vertically so spots keep recycling through the region.
        y = ((y - cy + h) % (h * 0.9)) + cy - h * 0.45
        breath = 0.7 + 0.3 * math.sin(t * 1.2 + i * 0.9)
        r = max_r * (0.25 + 0.55 * ((i * 0.37) % 1.0)) * breath
        alpha = int(70 * a * p * (0.4 + 0.6 * ((i * 0.61) % 1.0)))
        if alpha <= 2:
            continue
        bd.ellipse([x - r, y - r, x + r, y + r],
                   fill=(col[0], col[1], col[2], alpha))
    bokeh = bokeh.filter(ImageFilter.GaussianBlur(radius=max_r * 0.25))
    sheet.alpha_composite(bokeh)


def _render_countdown(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A ring countdown that ticks N→1, with each number popping on change.

    value: count start (default 3); ticks one per second.
    size:  ring radius in px (default 0.08*min(w,h))
    x,y:   center as fractions (default 0.5, 0.5)
    The arc depletes clockwise over each second and resets for the next digit.
    """
    if elapsed < layer.at - 0.05:
        return
    p = progress_at(elapsed, layer.at, layer.dur or 3.0)
    start_n = int(layer.value) if layer.value is not None else 3
    total_dur = layer.dur or float(start_n)
    t = elapsed - layer.at
    n = max(1, start_n - int(t))
    within = t - int(t)        # 0..1 within current second
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    R = int(layer.size) if layer.size else int(0.08 * min(w, h))
    col = layer.color or accent_col
    lw = max(4, R // 8)
    # Track ring.
    d.ellipse([cx - R, cy - R, cx + R, cy + R],
              outline=(col[0], col[1], col[2], int(70 * a)), width=lw)
    # Depleting arc (sweeps a full turn over each second).
    if n >= 1:
        frac = 1.0 - within
        d.arc([cx - R, cy - R, cx + R, cy + R],
              start=-90, end=-90 + 360 * frac,
              fill=(col[0], col[1], col[2], int(255 * a)), width=lw)
    # Number pop: scale overshoots right after each tick.
    pop = ease_out_back(min(1.0, within / 0.35)) if within < 0.35 else 1.0
    fs = max(8, int(R * 1.15 * pop))
    f = _font(fs, bold=True, style=style)
    shown = str(n)
    tw = d.textlength(shown, font=f)
    bbox = f.getbbox(shown)
    # Fade out the whole thing in the last 0.3s after reaching 0.
    fade = 1.0
    if t >= total_dur:
        fade = max(0.0, 1.0 - (t - total_dur) / 0.3)
    alpha = int(255 * a * fade)
    if alpha > 0:
        d.text((cx - tw / 2 - bbox[0], cy - (bbox[3] - bbox[1]) / 2 - bbox[1]),
               shown, font=f, fill=(col[0], col[1], col[2], alpha))


def _render_pin(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A map-pin marker that drops from above and bounces, with a pulsing ring.

    text:  optional small label under the pin
    x,y:   pin tip point on the map (fractions)
    size:  pin scale in px (default 0.07*min(w,h))
    value: pulse ring radius as fraction of pin scale (default 1.6)
    The pin is a teardrop with a hole; it settles with an overshoot bounce.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out_back(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    ty = h * (layer.y if layer.y is not None else 0.5)
    scale = (layer.size if layer.size is not None else 0.07 * min(w, h))
    col = layer.color or accent_col
    # Pin geometry: teardrop pointing down to (cx,ty).
    head_r = scale * 0.42
    head_cy = ty - scale * 0.95
    drop = (1 - p) * scale * 2.2       # start above, settle
    hcy = head_cy + drop
    # Pulsing ring at the tip.
    t = elapsed - layer.at
    pulse = (t * 1.1) % 1.0
    pr = scale * (layer.value if layer.value is not None else 1.6) * pulse
    pa = int(160 * a * p * (1 - pulse))
    if pa > 4:
        d.ellipse([cx - pr, ty - pr, cx + pr, ty + pr],
                  outline=(col[0], col[1], col[2], pa), width=max(1, int(scale * 0.04)))
    # Teardrop body: a circle head + a triangle down to the tip.
    pin = Image.new("RGBA", (int(scale * 2), int(scale * 2)), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pin)
    pcx = pin.width / 2
    tip_y = pin.height * 0.96
    head_y = pin.height * 0.32
    hr = pin.width * 0.34
    pd.polygon([(pcx - hr * 0.75, head_y + hr * 0.5),
                (pcx + hr * 0.75, head_y + hr * 0.5),
                (pcx, tip_y)],
               fill=(col[0], col[1], col[2], int(255 * a * p)))
    pd.ellipse([pcx - hr, head_y - hr, pcx + hr, head_y + hr],
               fill=(col[0], col[1], col[2], int(255 * a * p)))
    # Inner hole (contrast).
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    hole = (255, 255, 255) if lum <= 140 else (20, 20, 28)
    irr = hr * 0.42
    pd.ellipse([pcx - irr, head_y - irr, pcx + irr, head_y + irr],
               fill=(hole[0], hole[1], hole[2], int(255 * a * p)))
    sheet.alpha_composite(pin, (int(cx - pin.width / 2), int(hcy - head_y - hr)))
    # Optional label below.
    if layer.text:
        fs = int(scale * 0.30)
        f = _font(fs, bold=True, style=style)
        tw = d.textlength(layer.text, font=f)
        bbox = f.getbbox(layer.text)
        ly = ty + scale * 0.35
        d.rounded_rectangle(
            [cx - tw / 2 - 8, ly - 2, cx + tw / 2 + 8, ly + fs + 6],
            radius=fs // 2, fill=(0, 0, 0, int(150 * a * p)))
        d.text((cx - tw / 2 - bbox[0], ly - bbox[1]), layer.text, font=f,
               fill=(255, 255, 255, int(255 * a * p)))


def _draw_marching_rect(d, box, dash, gap, phase, fill, width):
    """Draw a dashed rectangle whose dashes march around with `phase` (0..1)."""
    x0, y0, x1, y1 = box
    # Build perimeter path clockwise as a list of segments, then walk it.
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    total = 2 * ((x1 - x0) + (y1 - y0))
    start = phase * (dash + gap)
    pos = -start
    seg_i = 0
    cur = corners[0]
    # Emit dash-on/dash-off spans along the perimeter by advancing a cursor.
    on = True
    span = dash
    # We iterate by spans, tracking position along perimeter and converting to
    # point coordinates by walking edges.
    while pos < total:
        end = pos + span
        # Draw the span [max(0,pos), min(total,end)] if on.
        if on:
            _draw_perimeter_span(d, corners, max(0.0, pos), min(total, end), fill, width)
        pos = end
        on = not on
        span = dash if on else gap


def _draw_perimeter_span(d, corners, a, b, fill, width):
    """Draw the portion of the closed rectangle perimeter between distances a..b."""
    edges = []
    for i in range(len(corners) - 1):
        p0, p1 = corners[i], corners[i + 1]
        elen = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        edges.append((p0, p1, elen))
    cursor = 0.0
    for (p0, p1, elen) in edges:
        e_start, e_end = cursor, cursor + elen
        if b > e_start and a < e_end:
            sa = max(0.0, (a - e_start) / elen)
            sb = min(1.0, (b - e_start) / elen)
            d.line(
                [(p0[0] + (p1[0] - p0[0]) * sa, p0[1] + (p1[1] - p0[1]) * sa),
                 (p0[0] + (p1[0] - p0[0]) * sb, p0[1] + (p1[1] - p0[1]) * sb)],
                fill=fill, width=width)
        cursor = e_end


def _render_march(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A marching-ants dashed rectangle flowing around a region.

    x,y:   box center as fractions (default 0.5, 0.5)
    value: box half-width as fraction of w (default 0.22)
    size:  box half-height as fraction of h (default value * 0.6)
    dur:   intro fade; dashes keep marching after.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    hw = (layer.value if layer.value is not None else 0.22) * w
    hh = ((layer.size if layer.size is not None else 0.22 * 0.6) * h) if layer.size is not None else hw * 0.6
    col = layer.color or accent_col
    dash = max(6.0, hw * 0.06)
    gap = dash * 0.8
    t = elapsed - layer.at
    phase = (t * 0.25) % 1.0
    alpha = int(255 * a * p)
    _draw_marching_rect(d, [cx - hw, cy - hh, cx + hw, cy + hh],
                        dash, gap, phase,
                        (col[0], col[1], col[2], alpha), width=2)


def _render_magnify(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A magnifying-glass marker that scales in over a detail point.

    x,y:   point being examined (fractions)
    value: lens radius as fraction of min(w,h) (default 0.10)
    size:  handle length multiplier (default 1.0)
    The ring fades/scales in, a highlight sweeps around it, handle extends.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out_back(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    R = (layer.value if layer.value is not None else 0.10) * min(w, h) * p
    col = layer.color or accent_col
    lw = max(3, int(R * 0.09))
    alpha = int(255 * a * min(1.0, p * 1.5))
    # Handle extending down-right.
    handle_mult = layer.size if layer.size is not None else 1.0
    hp = ease_out(min(1.0, max(0.0, ((elapsed - layer.at) / 0.5 - 0.2))))
    hx0 = cx + R * 0.68
    hy0 = cy + R * 0.68
    hx1 = hx0 + R * 1.0 * handle_mult * hp
    hy1 = hy0 + R * 1.0 * handle_mult * hp
    d.line([(hx0, hy0), (hx1, hy1)],
           fill=(col[0], col[1], col[2], alpha), width=lw)
    # Round handle cap.
    if hp > 0.9:
        d.ellipse([hx1 - lw / 2, hy1 - lw / 2, hx1 + lw / 2, hy1 + lw / 2],
                  fill=(col[0], col[1], col[2], alpha))
    # Lens ring.
    d.ellipse([cx - R, cy - R, cx + R, cy + R],
              outline=(col[0], col[1], col[2], alpha), width=lw)
    # Highlight sweep: a bright arc segment traveling around the ring.
    t = elapsed - layer.at
    sweep_start = (t * 140.0) % 360
    d.arc([cx - R, cy - R, cx + R, cy + R],
          start=sweep_start, end=sweep_start + 60,
          fill=(255, 255, 255, int(180 * a * p)), width=max(1, lw // 2))


def _render_pulse(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Looping expanding ping rings emanating from a point (live beacon).

    x,y:   center (fractions)
    value: max ring radius as fraction of min(w,h) (default 0.12)
    size:  number of staggered rings (default 2)
    Rings continuously expand and fade, staggered so the pulse loops.
    """
    at = layer.at
    dur = layer.dur or 2.0
    if elapsed < at - 0.05 or elapsed > at + dur:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    Rmax = (layer.value if layer.value is not None else 0.12) * min(w, h)
    rings = max(1, int(layer.size) if layer.size else 2)
    col = layer.color or accent_col
    period = 1.6
    t = (elapsed - at) % period
    for k in range(rings):
        phase = (t + k * period / rings) / period  # 0..1, loops
        r = Rmax * ease_out(phase)
        alpha = int(220 * a * (1.0 - phase))
        if alpha <= 2:
            continue
        lw = max(2, int(Rmax * 0.045 * (1.0 - phase * 0.5)))
        d.ellipse([cx - r, cy - r, cx + r, cy + r],
                  outline=(col[0], col[1], col[2], alpha), width=lw)
    # Solid core.
    core = max(3, int(Rmax * 0.06))
    core_a = int(255 * a)
    d.ellipse([cx - core, cy - core, cx + core, cy + core],
              fill=(col[0], col[1], col[2], core_a))


def _render_trend(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """An upward growth arrow that draws itself in (rising metric marker).

    x,y:   anchor / bottom-center of the arrow as fractions (default 0.5,0.5)
    value: arrow height as fraction of min(w,h) (default 0.16)
    size:  stem thickness in px (default 6)
    A stem rises, then the arrowhead flares in at the top.
    """
    if elapsed < layer.at - 0.05:
        return
    p = min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.6)))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    H = (layer.value if layer.value is not None else 0.16) * min(w, h)
    lw = max(2, int(layer.size) if layer.size else 6)
    col = layer.color or accent_col
    alpha = int(255 * a)
    base_y = h * (layer.y if layer.y is not None else 0.5)
    # Stem rises over first 70%.
    stem_p = ease_out(min(1.0, p / 0.7))
    top_y = base_y - H * stem_p
    d.line([(cx, base_y), (cx, top_y)],
           fill=(col[0], col[1], col[2], alpha), width=lw)
    # Arrowhead flares in during the last 40%.
    head_p = ease_out_back(min(1.0, max(0.0, (p - 0.6) / 0.4)))
    if head_p > 0:
        hspan = H * 0.28 * head_p
        vdrop = H * 0.22 * head_p
        d.line([(cx, top_y), (cx - hspan, top_y + vdrop)],
               fill=(col[0], col[1], col[2], alpha), width=lw)
        d.line([(cx, top_y), (cx + hspan, top_y + vdrop)],
               fill=(col[0], col[1], col[2], alpha), width=lw)


def _render_gauge(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A semicircular gauge dial with a sweeping needle and filling arc.

    x,y:     center/pivot as fractions (default 0.5,0.5)
    value:   target fraction 0..1 the needle eases to (default 0.7)
    size:    outer radius as fraction of min(w,h) (default 0.12)
    text:    optional center label (e.g. the value "72%")
    A track arc, a value arc that draws clockwise, and a needle sweeping to it.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.9))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    R = (layer.size if layer.size is not None else 0.12) * min(w, h)
    target = max(0.0, min(1.0, layer.value if layer.value is not None else 0.7))
    cur = target * p
    col = layer.color or accent_col
    alpha = int(255 * a)
    lw = max(4, int(R * 0.10))
    box = [cx - R, cy - R, cx + R, cy + R]
    # PIL arc: 0° at 3 o'clock, increasing clockwise (y-down). The upper
    # semicircle runs from 180° (left) through 270° (top) to 360° (right).
    start_a = 180.0
    end_a = 180.0 + 180.0 * cur
    # Track.
    d.arc(box, start=180, end=360,
          fill=(col[0], col[1], col[2], int(70 * a)), width=lw)
    # Value arc.
    if cur > 0.01:
        d.arc(box, start=start_a, end=end_a,
              fill=(col[0], col[1], col[2], alpha), width=lw)
    # Needle.
    ang = math.radians(180.0 + 180.0 * cur)
    nx = cx + math.cos(ang) * R * 0.82
    ny = cy + math.sin(ang) * R * 0.82
    d.line([(cx, cy), (nx, ny)],
           fill=(255, 255, 255, alpha), width=max(2, lw // 2))
    hub = max(3, int(R * 0.08))
    d.ellipse([cx - hub, cy - hub, cx + hub, cy + hub],
              fill=(col[0], col[1], col[2], alpha))
    # Center label.
    if layer.text:
        fs = max(8, int(R * 0.55))
        f = _font(fs, bold=True, style=style)
        tb = d.textbbox((0, 0), layer.text, font=f)
        tx = cx - (tb[2] - tb[0]) / 2
        ty = cy - R * 0.05 - (tb[3] - tb[1]) / 2
        d.text((tx, ty), layer.text, font=f, fill=(255, 255, 255, alpha))


def _render_measure(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A horizontal dimension line with end ticks that draws itself in.

    x,y:     center as fractions (default 0.5,0.5)
    value:   line length as fraction of w (default 0.30)
    size:    tick/line thickness in px (default 4)
    text:    label shown centered above the line
    A line grows from the center outward, end ticks pop in, then the label.
    """
    if elapsed < layer.at - 0.05:
        return
    p = min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.6)))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    length = (layer.value if layer.value is not None else 0.30) * w
    half = length * 0.5 * ease_out(p)
    col = layer.color or accent_col
    alpha = int(255 * a)
    lw = max(2, int(layer.size) if layer.size else 4)
    tick_h = lw * 3.0
    d.line([(cx - half, cy), (cx + half, cy)],
           fill=(col[0], col[1], col[2], alpha), width=lw)
    # End ticks pop in after the line is mostly drawn.
    tick_p = ease_out_back(min(1.0, max(0.0, (p - 0.5) / 0.5)))
    if tick_p > 0:
        th = tick_h * tick_p
        for ex in (cx - half, cx + half):
            d.line([(ex, cy - th), (ex, cy + th)],
                   fill=(col[0], col[1], col[2], alpha), width=lw)
    # Label fades in last.
    if layer.text:
        lab_p = min(1.0, max(0.0, (p - 0.7) / 0.3))
        if lab_p > 0:
            fs = max(8, int(w * 0.026))
            f = _font(fs, bold=True, style=style)
            tb = d.textbbox((0, 0), layer.text, font=f)
            tx = cx - (tb[2] - tb[0]) / 2
            ty = cy - tick_h - fs * 1.1
            la = int(255 * a * lab_p)
            d.text((tx, ty), layer.text, font=f,
                   fill=(255, 255, 255, la))


def _render_sweep(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A diagonal light sheen that sweeps across the frame once.

    x,y:     ignored (travels across whole frame)
    value:   band width as fraction of the frame diagonal (default 0.18)
    size:    number of streaks (default 1)
    A soft bright band moves top-left -> bottom-right; useful as a transition
    punctuation or a "gloss pass" over a focal element.
    """
    from PIL import ImageFilter
    at = layer.at
    dur = layer.dur or 0.9
    t = elapsed - at
    if t < -0.05 or t > dur:
        return
    p = min(1.0, max(0.0, t / dur))
    band_w = (layer.value if layer.value is not None else 0.18) * math.hypot(w, h)
    n = max(1, int(layer.size) if layer.size else 1)
    # Travel along a diagonal unit vector.
    diag = math.hypot(w, h)
    ux, uy = w / diag, h / diag
    # Center of the band sweeps from -0.5 to 1.5 along the diagonal.
    cx = w * (-0.4 + 1.8 * p)
    cy = h * (-0.4 + 1.8 * p)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for k in range(n):
        offset = (k - (n - 1) / 2) * band_w * 0.5
        # Build a long thin quad perpendicular to the travel direction.
        nx, ny = -uy, ux  # perpendicular
        half = band_w * (0.5 + k * 0.12)
        length = diag * 1.4
        a0 = int(120 * a * math.sin(p * math.pi))
        col = layer.color or (255, 255, 255)
        pts = [
            (cx + nx * half + ux * -length + offset * nx,
             cy + ny * half + uy * -length + offset * ny),
            (cx + nx * half + ux * length + offset * nx,
             cy + ny * half + uy * length + offset * ny),
            (cx - nx * half + ux * length + offset * nx,
             cy - ny * half + uy * length + offset * ny),
            (cx - nx * half + ux * -length + offset * nx,
             cy - ny * half + uy * -length + offset * ny),
        ]
        od.polygon(pts, fill=(col[0], col[1], col[2], a0))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=band_w * 0.25))
    sheet.alpha_composite(overlay)


def _render_badge(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A notification-style numbered badge that pops in with a bounce.

    x,y:     center as fractions (default 0.85,0.15)
    value:   number to display (default 1)
    size:    badge radius as fraction of min(w,h) (default 0.035)
    text:    overrides the number (e.g. "NEW")
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out_back(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.85)
    cy = h * (layer.y if layer.y is not None else 0.15)
    R = (layer.size if layer.size is not None else 0.035) * min(w, h) * p
    col = layer.color or accent_col
    alpha = int(255 * a)
    d.ellipse([cx - R, cy - R, cx + R, cy + R],
              fill=(col[0], col[1], col[2], alpha))
    label = layer.text if layer.text else str(int(layer.value) if layer.value is not None else 1)
    fs = max(8, int(R * 1.05))
    f = _font(fs, bold=True, style=style)
    tb = d.textbbox((0, 0), label, font=f)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    # Auto-contrast: pick white/dark based on the badge color luminance.
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    fg = (20, 20, 20, alpha) if lum > 140 else (255, 255, 255, alpha)
    d.text((cx - tw / 2 - tb[0], cy - th / 2 - tb[1]), label, font=f, fill=fg)


def _render_meter(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A single horizontal metric bar that fills left-to-right.

    x,y:     top-left as fractions (default 0.5,0.7)
    value:   fill fraction 0..1 (default 0.7)
    size:    bar width as fraction of w (default 0.34)
    text:    label shown to the left of the track; final value (%) at right end.
    A track and a fill that eases in, with an end-cap tick at the target.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.8))))
    if p <= 0:
        return
    bar_w = (layer.size if layer.size is not None else 0.34) * w
    bar_h = max(8, int(h * 0.018))
    x0 = w * (layer.x if layer.x is not None else 0.5) - bar_w / 2
    y0 = h * (layer.y if layer.y is not None else 0.70)
    target = max(0.0, min(1.0, layer.value if layer.value is not None else 0.7))
    col = layer.color or accent_col
    alpha = int(255 * a)
    radius = bar_h // 2
    track_box = [x0, y0, x0 + bar_w, y0 + bar_h]
    d.rounded_rectangle(track_box, radius=radius,
                        fill=(col[0], col[1], col[2], int(45 * a)))
    fill_w = bar_w * target * p
    if fill_w > 1:
        d.rounded_rectangle([x0, y0, x0 + fill_w, y0 + bar_h],
                            radius=radius,
                            fill=(col[0], col[1], col[2], alpha))
    # Left label.
    if layer.text:
        f = _font(max(8, int(bar_h * 1.5)), bold=True, style=style)
        tb = d.textbbox((0, 0), layer.text, font=f)
        d.text((x0, y0 - (tb[3] - tb[1]) - bar_h * 0.4), layer.text,
               font=f, fill=(255, 255, 255, alpha))
    # Right value.
    val_txt = f"{int(round(target * 100))}%"
    fv = _font(max(8, int(bar_h * 1.4)), bold=True, style=style)
    vb = d.textbbox((0, 0), val_txt, font=fv)
    d.text((x0 + bar_w - (vb[2] - vb[0]),
            y0 - (vb[3] - vb[1]) - bar_h * 0.4),
           val_txt, font=fv, fill=(col[0], col[1], col[2], alpha))


def _render_speech(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A rounded speech-bubble with a tail that pops in.

    x,y:     anchor (tail tip) as fractions (default 0.5,0.5)
    value:   bubble width as fraction of w (default 0.28)
    size:    bubble height as fraction of h (default 0.12)
    text:    message inside the bubble (wrapped to fit).
    The bubble scales/bounces in over dur; tail points back to (x,y).
    """
    if elapsed < layer.at - 0.05:
        return
    in_dur = layer.dur or 0.5
    p = ease_out_back(min(1.0, max(0.0, (elapsed - layer.at) / in_dur)))
    if p <= 0:
        return
    # Hold then fade so the bubble doesn't linger over later elements.
    since = elapsed - layer.at
    hold, fade = 1.1, 0.4
    if since > in_dur + hold:
        vis = max(0.0, 1.0 - (since - in_dur - hold) / fade)
        if vis <= 0:
            return
        a = a * vis
    ax = w * (layer.x if layer.x is not None else 0.5)
    ay = h * (layer.y if layer.y is not None else 0.5)
    bw = (layer.value if layer.value is not None else 0.28) * w * p
    bh = (layer.size if layer.size is not None else 0.12) * h * p
    # Place bubble above the anchor, offset to one side so the tail reads.
    bx0 = ax - bw * 0.5
    by0 = ay - bh - h * 0.04 * p
    bx1 = bx0 + bw
    by1 = by0 + bh
    col = layer.color or (255, 255, 255)
    alpha = int(255 * a)
    radius = max(4, int(bh * 0.18))
    # Bubble fill (assume light bubble; if a dark color is given use it as-is).
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    fill_col = (col[0], col[1], col[2], alpha)
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=radius, fill=fill_col)
    # Tail: triangle from bottom of bubble to the anchor point.
    tail_w = max(6, bh * 0.28)
    tail_top_y = by1 - 1
    tip_x = ax
    tip_y = ay
    base_l = ax - tail_w * 0.5
    base_r = ax + tail_w * 0.5
    d.polygon([(base_l, tail_top_y), (base_r, tail_top_y), (tip_x, tip_y)],
              fill=fill_col)
    # Text.
    if layer.text and bw > 20 and bh > 14:
        fg = (20, 20, 20, alpha) if lum > 140 else (255, 255, 255, alpha)
        fs = max(8, int(h * 0.026 * p))
        f = _font(fs, bold=False, style=style)
        pad = bw * 0.10
        inner_w = bw - pad * 2
        # Simple CJK/Latin wrapping.
        words = _wave_tokenize(layer.text)
        lines, cur = [], ""
        for tk in words:
            trial = cur + tk
            if d.textlength(trial, font=f) <= inner_w:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = tk
        if cur:
            lines.append(cur)
        line_h = fs * 1.25
        total_h = line_h * len(lines)
        ty = by0 + (bh - total_h) / 2
        for ln in lines:
            d.text((bx0 + pad, ty), ln, font=f, fill=fg)
            ty += line_h


def _render_check(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A circled check/cross marker that strokes itself in.

    x,y:     center as fractions (default 0.5,0.5)
    value:   radius as fraction of min(w,h) (default 0.05)
    text:    "x"/"cross"/"no" draws an X (decline); anything else a check.
    The ring draws first, then the glyph strokes in.
    """
    if elapsed < layer.at - 0.05:
        return
    p = min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.6)))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    R = (layer.value if layer.value is not None else 0.05) * min(w, h)
    col = layer.color or accent_col
    alpha = int(255 * a)
    lw = max(3, int(R * 0.14))
    ring_p = min(1.0, p / 0.5)
    # Ring via arc sweeping full circle.
    end = 360.0 * ease_out(ring_p)
    d.arc([cx - R, cy - R, cx + R, cy + R], start=-90, end=-90 + end,
          fill=(col[0], col[1], col[2], alpha), width=lw)
    glyph_p = min(1.0, max(0.0, (p - 0.4) / 0.6))
    if glyph_p <= 0:
        return
    is_cross = (layer.text or "").strip().lower() in ("x", "cross", "no", "false")
    if is_cross:
        # X: two diagonal strokes, second starts after the first is ~half.
        gap = R * 0.42
        segs = [
            [(cx - gap, cy - gap), (cx + gap, cy + gap)],
            [(cx + gap, cy - gap), (cx - gap, cy + gap)],
        ]
        for si, (p0, p1) in enumerate(segs):
            sp = min(1.0, max(0.0, glyph_p * 2 - si))
            if sp <= 0:
                continue
            ex = p0[0] + (p1[0] - p0[0]) * ease_out(sp)
            ey = p0[1] + (p1[1] - p0[1]) * ease_out(sp)
            d.line([p0, (ex, ey)],
                   fill=(col[0], col[1], col[2], alpha), width=lw)
    else:
        # Checkmark: two segments (short down-left, long up-right).
        a0 = (cx - R * 0.42, cy + R * 0.02)
        a1 = (cx - R * 0.10, cy + R * 0.36)
        a2 = (cx + R * 0.46, cy - R * 0.30)
        seg1_p = min(1.0, glyph_p / 0.45)
        ex = a0[0] + (a1[0] - a0[0]) * ease_out(seg1_p)
        ey = a0[1] + (a1[1] - a0[1]) * ease_out(seg1_p)
        d.line([a0, (ex, ey)], fill=(col[0], col[1], col[2], alpha), width=lw)
        seg2_p = min(1.0, max(0.0, (glyph_p - 0.45) / 0.55))
        if seg2_p > 0:
            ex2 = a1[0] + (a2[0] - a1[0]) * ease_out(seg2_p)
            ey2 = a1[1] + (a2[1] - a1[1]) * ease_out(seg2_p)
            d.line([a1, (ex2, ey2)], fill=(col[0], col[1], col[2], alpha), width=lw)


def _render_sparkline(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A small trend line that draws itself left-to-right from `text` values.

    x,y:     top-left as fractions (default 0.5,0.7)
    value:   width as fraction of w (default 0.26)
    size:    height as fraction of h (default 0.08)
    text:    comma/space-separated numbers, e.g. "37,44,53,61,69,78,82".
    The polyline draws in progressively; end dot pops in at the finish.
    """
    if elapsed < layer.at - 0.05:
        return
    p = min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 1.0)))
    if p <= 0:
        return
    raw = layer.text or ""
    vals = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", raw)]
    if len(vals) < 2:
        return
    box_w = (layer.value if layer.value is not None else 0.26) * w
    box_h = (layer.size if layer.size is not None else 0.08) * h
    x0 = w * (layer.x if layer.x is not None else 0.5) - box_w / 2
    y0 = h * (layer.y if layer.y is not None else 0.70)
    vmin, vmax = min(vals), max(vals)
    span = (vmax - vmin) or 1.0
    n = len(vals)
    pts = []
    for i, v in enumerate(vals):
        px = x0 + box_w * i / (n - 1)
        py = y0 + box_h * (1.0 - (v - vmin) / span)
        pts.append((px, py))
    col = layer.color or accent_col
    alpha = int(255 * a)
    lw = max(2, int(box_h * 0.10))
    # Draw the polyline up to progress fraction along x.
    upto = p * (n - 1)
    whole = int(upto)
    frac = upto - whole
    draw_pts = list(pts[: whole + 1])
    if whole < n - 1:
        p0, p1 = pts[whole], pts[whole + 1]
        draw_pts.append((p0[0] + (p1[0] - p0[0]) * frac,
                         p0[1] + (p1[1] - p0[1]) * frac))
    if len(draw_pts) >= 2:
        d.line(draw_pts, fill=(col[0], col[1], col[2], alpha), width=lw,
               joint="curve")
    # End dot once fully drawn.
    if p >= 0.98:
        ex, ey = pts[-1]
        r = max(3, lw * 1.4)
        d.ellipse([ex - r, ey - r, ex + r, ey + r],
                  fill=(col[0], col[1], col[2], alpha))


def _render_progress(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A thin progress bar along a screen edge, filling over a duration.

    x:       horizontal anchor/left as fraction (default 0 = full-width strip)
    y:       vertical position as fraction of h (default 0.97 = near bottom)
    value:   bar thickness as fraction of h (default 0.006)
    size:    bar width as fraction of w when x is set (default 0.30)
    The fill sweeps left-to-right across the layer's dur; useful as a
    scene-time / "loading" indicator.
    """
    if elapsed < layer.at - 0.05:
        return
    dur = layer.dur or 1.0
    p = min(1.0, max(0.0, (elapsed - layer.at) / dur))
    thick = (layer.value if layer.value is not None else 0.006) * h
    col = layer.color or accent_col
    alpha = int(255 * a)
    if layer.x is not None:
        bar_w = (layer.size if layer.size is not None else 0.30) * w
        x0 = w * layer.x
        y0 = h * (layer.y if layer.y is not None else 0.5) - thick / 2
    else:
        bar_w = w
        x0 = 0.0
        y0 = h * (layer.y if layer.y is not None else 0.97)
    # Track.
    d.rectangle([x0, y0, x0 + bar_w, y0 + thick],
                fill=(col[0], col[1], col[2], int(55 * a)))
    # Fill.
    d.rectangle([x0, y0, x0 + bar_w * ease_out(p), y0 + thick],
                fill=(col[0], col[1], col[2], alpha))


def _render_quote(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A large decorative opening quotation mark that scales/fades in.

    x,y:     top-left anchor of the mark as fractions (default 0.06,0.10)
    value:   mark size as fraction of h (default 0.16)
    text:    glyph to draw (default the curly opening quote ").
    Signals a pull-quote; pair with a body/quote line.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out_back(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.6))))
    if p <= 0:
        return
    mark = layer.text if layer.text else "“"
    fs = int((layer.value if layer.value is not None else 0.16) * h * p)
    f = _font(max(8, fs), bold=True, style=style)
    x0 = w * (layer.x if layer.x is not None else 0.06)
    y0 = h * (layer.y if layer.y is not None else 0.10)
    col = layer.color or accent_col
    alpha = int(230 * a * min(1.0, p * 1.3))
    d.text((x0, y0), mark, font=f, fill=(col[0], col[1], col[2], alpha))


def _render_rec(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A blinking "live" indicator: red dot + label.

    x,y:     top-left of the chip as fractions (default 0.06,0.06)
    value:   chip height as fraction of h (default 0.034)
    text:    label shown after the dot (default "LIVE")
    The dot pulses on a ~1s duty cycle for the layer's whole window.
    """
    at = layer.at
    dur = layer.dur or 3.0
    if elapsed < at - 0.05 or elapsed > at + dur:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - at) / 0.25)))
    if p <= 0:
        return
    chip_h = (layer.value if layer.value is not None else 0.034) * h
    x0 = w * (layer.x if layer.x is not None else 0.06)
    y0 = h * (layer.y if layer.y is not None else 0.06)
    label = layer.text if layer.text else "LIVE"
    fs = max(8, int(chip_h * 0.55))
    f = _font(fs, bold=True, style=style)
    tb = d.textbbox((0, 0), label, font=f)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad = chip_h * 0.35
    dot_r = chip_h * 0.16
    box_w = dot_r * 2 + pad * 0.7 + tw + pad
    box_h = chip_h
    col = layer.color or (225, 60, 50)
    alpha = int(255 * a * p)
    radius = int(chip_h * 0.3)
    d.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=radius,
                        fill=(18, 18, 18, int(210 * a * p)))
    # Blinking dot.
    blink = 0.45 + 0.55 * (0.5 + 0.5 * math.sin((elapsed - at) * 2 * math.pi / 1.0))
    cx = x0 + pad + dot_r
    cy = y0 + box_h / 2
    d.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r],
              fill=(col[0], col[1], col[2], int(alpha * blink)))
    d.text((cx + dot_r + pad * 0.7, cy - th / 2 - tb[1]), label, font=f,
           fill=(255, 255, 255, alpha))


def _render_divider(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A centered horizontal rule that expands from the middle, with a label.

    x,y:     center as fractions (default 0.5,0.5)
    value:   line length as fraction of w (default 0.40)
    size:    line thickness in px (default 3)
    text:    optional label centered on top of the line.
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.6))))
    if p <= 0:
        return
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.5)
    length = (layer.value if layer.value is not None else 0.40) * w * p
    lw = max(1, int(layer.size) if layer.size else 3)
    col = layer.color or accent_col
    alpha = int(255 * a)
    d.line([(cx - length / 2, cy), (cx + length / 2, cy)],
           fill=(col[0], col[1], col[2], alpha), width=lw)
    # Center diamond/tick.
    ts = lw * 2.6
    d.polygon([(cx, cy - ts), (cx + ts, cy), (cx, cy + ts), (cx - ts, cy)],
              fill=(col[0], col[1], col[2], alpha))
    if layer.text:
        lab_p = min(1.0, max(0.0, (p - 0.4) / 0.5))
        if lab_p > 0:
            fs = max(8, int(h * 0.024))
            f = _font(fs, bold=True, style=style)
            tb = d.textbbox((0, 0), layer.text, font=f)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            la = int(255 * a * lab_p)
            # Erase a gap behind the label.
            d.rectangle([cx - tw / 2 - 8, cy - th / 2 - 2,
                         cx + tw / 2 + 8, cy + th / 2 + 2],
                        fill=(10, 10, 10, int(230 * a * lab_p)))
            d.text((cx - tw / 2 - tb[0], cy - th / 2 - tb[1]), layer.text,
                   font=f, fill=(255, 255, 255, la))


def _render_grain(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """Animated film grain / noise overlay.

    x,y:     ignored; covers the whole frame (region cropping not needed)
    value:   opacity 0..1 (default 0.07)
    size:    grain coarseness — noise tile divisor (default 3.0; larger = finer)
    A fresh deterministic noise field each frame, scaled up and tinted.
    """
    import random
    at = layer.at
    dur = layer.dur or 5.0
    if elapsed < at - 0.05 or elapsed > at + dur:
        return
    strength = max(0.0, min(1.0, layer.value if layer.value is not None else 0.07))
    coarsen = max(1.0, layer.size if layer.size is not None else 3.0)
    tw = max(16, int(w / (coarsen * 8)))
    th = max(16, int(h / (coarsen * 8)))
    # Seed per frame so grain animates but is reproducible on resume.
    seed = int((elapsed - at) * 24) & 0xFFFFFFFF
    rng = random.Random(seed)
    noise = bytes(rng.getrandbits(8) for _ in range(tw * th))
    tile = Image.frombytes("L", (tw, th), noise)
    grain = tile.resize((w, h), Image.BILINEAR)
    tint = layer.color or (255, 255, 255)
    overlay = Image.new("RGBA", (w, h), tint + (0,))
    # Map noise (0..255) through a contrast curve into alpha, scaled by strength.
    alpha = grain.point(lambda v: int(pow(v / 255.0, 1.8) * 255 * strength * a))
    overlay.putalpha(alpha)
    sheet.alpha_composite(overlay)


def _render_vignette(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A dark corner/edge vignette for focus, optionally breathing.

    x,y:     ignored (centered)
    value:   strength 0..1 (default 0.6)
    size:    inner radius as fraction of the half-diagonal (default 0.45)
    """
    at = layer.at
    dur = layer.dur or 5.0
    if elapsed < at - 0.05 or elapsed > at + dur:
        return
    strength = max(0.0, min(1.0, layer.value if layer.value is not None else 0.6))
    inner = max(0.1, min(1.0, layer.size if layer.size is not None else 0.45))
    # Radial gradient: 255 at center, 0 at edge (Pillow built-in, 256x256).
    # Radial gradient: 255 at center, 0 at corners. Built at low resolution
    # then upscaled for speed (Image.radial_gradient absent in some Pillow).
    gw, gh = 96, 54
    cxg, cyg = gw / 2, gh / 2
    maxd = math.hypot(cxg, cyg)
    grad_small = Image.new("L", (gw, gh))
    gpix = grad_small.load()
    for yy in range(gh):
        for xx in range(gw):
            d = math.hypot(xx - cxg, yy - cyg) / maxd
            gpix[xx, yy] = int(max(0.0, 1.0 - d) * 255)
    grad = grad_small.resize((w, h), Image.BILINEAR)
    # grad is 255 at center, 0 at edge. Darken only outside `inner`: map edge
    # distance (1 - v/255) to alpha, so corners get strength and center stays clear.
    def _remap(v):
        edge = 1.0 - v / 255.0
        t = (edge - inner) / max(0.001, 1.0 - inner)
        return int(max(0.0, min(1.0, t)) * 255)
    mask = grad.point(_remap)
    # Optional slow breathing.
    pulse = 0.85 + 0.15 * (0.5 + 0.5 * math.sin((elapsed - at) * 1.2))
    alpha = mask.point(lambda v: int(v * strength * a * pulse))
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    overlay.putalpha(alpha)
    sheet.alpha_composite(overlay)


def _bezier_point(p0, p1, p2, t):
    mt = 1.0 - t
    return (mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
            mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1])


def _render_trajectory(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A curved arc that draws itself in with a moving head dot.

    x,y:     arc start as fractions (default 0.25,0.7)
    value:   arc end x as fraction (default 0.75); end y defaults to y
    size:    arc sag (bow upward) as fraction of h (default 0.20)
    text:    optional label placed at the end of the arc after landing
    The path eases in along a quadratic bezier; the head leaves a trail.
    """
    if elapsed < layer.at - 0.05:
        return
    p = min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 1.0)))
    if p <= 0:
        return
    sx = w * (layer.x if layer.x is not None else 0.25)
    sy = h * (layer.y if layer.y is not None else 0.70)
    ex = w * (layer.value if layer.value is not None else 0.75)
    ey = sy  # horizontal trajectory; endpoints level
    sag = (layer.size if layer.size is not None else 0.20) * h
    cx = (sx + ex) / 2
    cy = sy - sag
    p0, p1, p2 = (sx, sy), (cx, cy), (ex, ey)
    # Build points up to progress.
    steps = max(8, int(60 * ease_out(p)))
    pts = [_bezier_point(p0, p1, p2, i / steps * ease_out(p))
           for i in range(steps + 1)]
    col = layer.color or accent_col
    alpha = int(255 * a)
    lw = max(2, int(h * 0.004))
    if len(pts) >= 2:
        d.line(pts, fill=(col[0], col[1], col[2], alpha), width=lw,
               joint="curve")
    # Start dot and moving head.
    head = pts[-1]
    d.ellipse([sx - lw, sy - lw, sx + lw, sy + lw],
              fill=(col[0], col[1], col[2], int(180 * a)))
    hr = max(3, lw * 1.8)
    d.ellipse([head[0] - hr, head[1] - hr, head[0] + hr, head[1] + hr],
              fill=(col[0], col[1], col[2], alpha))
    # End label once the arc has mostly landed.
    if layer.text and p >= 0.92:
        lp = min(1.0, (p - 0.92) / 0.08)
        fs = max(8, int(h * 0.026))
        f = _font(fs, bold=True, style=style)
        tb = d.textbbox((0, 0), layer.text, font=f)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        la = int(255 * a * lp)
        d.text((ex + hr + 6, ey - th / 2 - tb[1]), layer.text, font=f,
               fill=(255, 255, 255, la))


def _render_wipe(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A hard color panel that sweeps across the frame once.

    x:       wipe direction: -1 from right, +1 from left (default 1, left→right)
    y:       ignored
    value:   panel width as fraction of w (default 0.35)
    size:    angle tilt in degrees (default 0)
    Useful as a brief transition punctuation under a title entrance.
    """
    if elapsed < layer.at - 0.05:
        return
    dur = layer.dur or 0.5
    p = min(1.0, max(0.0, (elapsed - layer.at) / dur))
    if p <= 0 or p >= 1.0:
        return
    panel_w = (layer.value if layer.value is not None else 0.35) * w
    direction = layer.x if layer.x is not None else 1.0
    col = layer.color or accent_col
    alpha = int(255 * a)
    # Travel fully across; panel is wider than the frame to cover a tilt.
    travel = w + panel_w * 2
    if direction >= 0:
        lead = -panel_w + travel * ease_in_out(p)
    else:
        lead = w + panel_w - travel * ease_in_out(p)
    # Build as a polygon so we can tilt it.
    tilt = math.radians(layer.size if layer.size is not None else 0.0)
    dx = math.sin(tilt) * h
    x0, x1 = lead, lead + panel_w
    pts = [(x0 - dx, 0), (x1 - dx, 0), (x1 + dx, h), (x0 + dx, h)]
    d.polygon(pts, fill=(col[0], col[1], col[2], alpha))


def _render_timeline(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A horizontal milestone timeline: axis draws in, nodes pop sequentially.

    x,y:     axis center as fractions (default 0.5, 0.82)
    value:   axis length as fraction of w (default 0.70)
    size:    node radius in px (default 9)
    text:    comma/space-separated labels, e.g. "1970,1990,2010,2026"
    """
    if elapsed < layer.at - 0.05:
        return
    # Line draws over first 35% of dur; nodes stagger in over the remainder.
    dur = layer.dur or 1.4
    p = min(1.0, max(0.0, (elapsed - layer.at) / dur))
    if p <= 0:
        return
    labels = [t.strip() for t in re.split(r"[,，、/]+", (layer.text or "")) if t.strip()]
    if len(labels) < 2:
        labels = labels or [""]
    cx = w * (layer.x if layer.x is not None else 0.5)
    cy = h * (layer.y if layer.y is not None else 0.82)
    length = (layer.value if layer.value is not None else 0.70) * w
    x0, x1 = cx - length / 2, cx + length / 2
    node_r = max(4, int(layer.size) if layer.size else 9)
    col = layer.color or accent_col
    alpha = int(255 * a)
    # Axis line.
    line_p = ease_out(min(1.0, p / 0.35))
    d.line([(x0, cy), (x0 + (x1 - x0) * line_p, cy)],
           fill=(col[0], col[1], col[2], alpha), width=max(2, node_r // 3))
    n = len(labels)
    fs = max(8, int(h * 0.024))
    f = _font(fs, bold=True, style=style)
    for i, lab in enumerate(labels):
        nx = x0 + length * i / max(1, n - 1)
        # Nodes stagger in during the second half of the timeline.
        np_ = min(1.0, max(0.0, (p - 0.30) / 0.70 * n - i))
        if np_ <= 0:
            continue
        pop = ease_out_back(np_)
        r = node_r * pop
        is_last = i == n - 1
        fill_col = col if is_last else (255, 255, 255)
        d.ellipse([nx - r, cy - r, nx + r, cy + r],
                  fill=(fill_col[0], fill_col[1], fill_col[2], alpha))
        d.ellipse([nx - r, cy - r, nx + r, cy + r],
                  outline=(col[0], col[1], col[2], alpha), width=max(1, node_r // 4))
        # Label below node.
        tb = d.textbbox((0, 0), lab, font=f)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        d.text((nx - tw / 2 - tb[0], cy + node_r + fs * 0.5),
               lab, font=f, fill=(255, 255, 255, int(255 * a * np_)))


def _render_scalebar(sheet, d, layer, elapsed, w, h, a, accent_col, style=None):
    """A map-style scale bar with alternating segments and a distance label.

    x,y:     bottom-left anchor as fractions (default 0.06, 0.92)
    value:   total bar length as fraction of w (default 0.16)
    size:    bar height in px (default 7)
    text:    distance label, e.g. "10 km" (default "")
    """
    if elapsed < layer.at - 0.05:
        return
    p = ease_out_back(min(1.0, max(0.0, (elapsed - layer.at) / (layer.dur or 0.5))))
    if p <= 0:
        return
    x0 = w * (layer.x if layer.x is not None else 0.06)
    y0 = h * (layer.y if layer.y is not None else 0.92)
    length = (layer.value if layer.value is not None else 0.16) * w * p
    bh = max(3, int(layer.size) if layer.size else 7)
    alpha = int(255 * a)
    segs = 4
    seg_w = length / segs
    # Outer outline, then alternating fills.
    d.rectangle([x0, y0 - bh, x0 + length, y0],
                outline=(255, 255, 255, alpha), width=max(1, bh // 5))
    for i in range(segs):
        if i % 2 == 0:
            d.rectangle([x0 + i * seg_w, y0 - bh, x0 + (i + 1) * seg_w, y0],
                        fill=(255, 255, 255, alpha))
    if layer.text:
        fs = max(8, int(h * 0.022))
        f = _font(fs, bold=True, style=style)
        tb = d.textbbox((0, 0), layer.text, font=f)
        d.text((x0, y0 - bh - fs * 1.25 - tb[1]), layer.text, font=f,
               fill=(255, 255, 255, alpha))


def render_frame(bg: Image.Image, layers: list[Layer], elapsed: float,
                 w: int, h: int, ken_burns_zoom: float = 1.0,
                 darken: float | None = None, style=None) -> Image.Image:
    """Render one RGB frame at elapsed seconds into the scene."""
    z = ken_burns_zoom
    zw, zh = int(w * z), int(h * z)
    base = bg.resize((zw, zh), Image.LANCZOS)
    left = (zw - w) // 2
    top = (zh - h) // 2
    base = base.crop((left, top, left + w, top + h)).convert("RGBA")

    if darken is None:
        darken = style.layered.get("scrim_darken", 0.45) if style else 0.45
    if darken > 0:
        scrim = Image.new("RGBA", (w, h), (0, 0, 0, int(255 * darken)))
        base = Image.alpha_composite(base, scrim)

    ts = style.type_scale if style else None
    zones = style.zones if style else {}
    palette_colors = style.colors if style else None

    def tsz(key, default):
        return (ts or {}).get(key, default)

    def zone(key, default):
        return (zones or {}).get(key, default)

    white = palette_colors["on_photo"] if palette_colors else (245, 245, 245)
    muted = palette_colors.get("muted", (180, 180, 190)) if palette_colors else (180, 180, 190)
    accent_col = palette_colors["accent"] if palette_colors else config.COLORS["accent"]
    highlight_col = palette_colors.get("highlight", (255, 230, 109)) if palette_colors else (255, 230, 109)
    fade = style.layered.get("fade_in", 0.35) if style else 0.35

    if style is None or style.layered.get("top_hairline", True):
        # Top accent hairline draws on from the left just before the first layer.
        first_at = min((l.at for l in layers), default=0.0)
        grow = grow_at(elapsed, max(0.0, first_at - 0.15), dur=0.5)
        if grow > 0:
            accent_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ad = ImageDraw.Draw(accent_layer)
            bar_w = int(w * ease_out(grow))
            ad.rectangle([0, 0, bar_w, 10], fill=accent_col + (255,))
            base = Image.alpha_composite(base, accent_layer)

    has_title = any(l.kind == "title" for l in layers)
    has_body = any(l.kind == "body" for l in layers)
    stat_size = int(w * (tsz("stat_with_body", 0.13) if has_body
                         else tsz("stat", 0.17)))
    left_margin = w * zone("left_margin", 0.08)
    text_left = left_margin
    text_right = w - left_margin
    max_text_w = text_right - text_left

    # Pre-compute where the body block ends, so source can sit below it.
    body_bottom: float | None = None
    body_layer = next((l for l in layers if l.kind == "body"), None)
    if body_layer is not None:
        bf = _font(int(w * tsz("body", 0.030)), style=style)
        by = (body_layer.y if body_layer.y is not None
              else zone("body", 0.80)) * h
        blines = cards._wrap(ImageDraw.Draw(Image.new("RGBA", (1, 1))),
                             body_layer.text, bf, max_text_w)[:2]
        body_bottom = by + sum(
            (bf.getbbox(ln)[3] - bf.getbbox(ln)[1]) + 10 for ln in blines
        )

    for layer in layers:
        dur = layer.dur if layer.dur is not None else fade
        a = alpha_at(elapsed, layer.at, dur)
        if a <= 0.01:
            continue
        sheet = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(sheet)
        col = layer.color or white
        # Most element types still fade; pop/draw override scale below.
        rgba = (col[0], col[1], col[2], int(255 * a))
        accent_rgba = (accent_col[0], accent_col[1], accent_col[2], int(255 * a))
        ox, oy = slide_offset(a, layer.kind)
        # Don't let the entrance slide push left-aligned text off-screen.
        ox = max(ox, -int(left_margin * 0.5))

        if layer.kind == "bar":
            _render_bar(d, layer, elapsed, w, h, a, accent_col,
                        text_left, text_right, style)

        elif layer.kind == "card":
            _render_card(sheet, d, layer, elapsed, w, h, a, accent_col,
                         text_left, text_right, style)

        elif layer.kind == "panel":
            ink_col = palette_colors["ink"] if palette_colors else (12, 12, 18)
            _render_panel(d, layer, elapsed, w, h, a, ink_col,
                          text_left, text_right, style)

        elif layer.kind == "spotlight":
            _render_spotlight(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "cornerframe":
            _render_cornerframe(d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "dots":
            _render_dots(d, layer, elapsed, w, h, a, accent_col,
                         text_left, text_right, style)

        elif layer.kind == "highlight":
            _render_highlight(d, layer, elapsed, w, h, a, highlight_col,
                              text_left, text_right, style)

        elif layer.kind == "chip":
            _render_chip(sheet, d, layer, elapsed, w, h, a, accent_col,
                         text_left, text_right, style)

        elif layer.kind == "confetti":
            _render_confetti(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "marquee":
            _render_marquee(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "stamp":
            _render_stamp(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "ribbon":
            _render_ribbon(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "glitch":
            _render_glitch(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "sparkle":
            _render_sparkle(sheet, d, layer, elapsed, w, h, a,
                            palette_colors.get("highlight", accent_col) if palette_colors else accent_col,
                            style)

        elif layer.kind == "radar":
            _render_radar(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "marker":
            _render_marker(sheet, d, layer, elapsed, w, h, a, accent_col, style,
                           highlight_col=highlight_col, text_left=text_left)

        elif layer.kind == "flip":
            _render_flip(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "speedlines":
            _render_speedlines(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "halftone":
            _render_halftone(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "reticle":
            _render_reticle(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "scan":
            _render_scan(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "lightrays":
            _render_lightrays(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "equalizer":
            _render_equalizer(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "callout":
            _render_callout(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "bokeh":
            _render_bokeh(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "countdown":
            _render_countdown(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "pin":
            _render_pin(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "march":
            _render_march(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "magnify":
            _render_magnify(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "icon":
            _render_icon(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "pulse":
            _render_pulse(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "trend":
            _render_trend(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "gauge":
            _render_gauge(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "measure":
            _render_measure(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "sweep":
            _render_sweep(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "badge":
            _render_badge(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "meter":
            _render_meter(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "speech":
            _render_speech(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "check":
            _render_check(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "sparkline":
            _render_sparkline(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "progress":
            _render_progress(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "quote":
            _render_quote(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "rec":
            _render_rec(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "divider":
            _render_divider(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "grain":
            _render_grain(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "vignette":
            _render_vignette(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "trajectory":
            _render_trajectory(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "wipe":
            _render_wipe(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "timeline":
            _render_timeline(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "scalebar":
            _render_scalebar(sheet, d, layer, elapsed, w, h, a, accent_col, style)

        elif layer.kind == "kicker":
            f = _font(int(w * tsz("kicker", 0.024)), bold=True, style=style)
            text = layer.text.upper()
            x0 = text_left + ox
            y0 = h * zone("kicker", 0.10) + oy
            # Underline bar draws on from the left, leading the text.
            grow = grow_at(elapsed, layer.at - 0.1, dur=0.4)
            if grow > 0:
                d.rectangle([x0, y0, x0 + int(60 * ease_out(grow)), y0 + 5],
                            fill=accent_rgba)
            _draw_text_block(d, text, f, (x0, y0 + 18), rgba,
                             max_text_w, line_gap=6)

        elif layer.kind == "title":
            if layer.anim == "wave":
                _render_wave(sheet, d, layer, elapsed, w, h, a, accent_col, style,
                             white_col=white, title_y_frac=zone("title", 0.26),
                             text_left=text_left)
            elif layer.anim == "scramble":
                _render_scramble(sheet, d, layer, elapsed, w, h, a, accent_col, style,
                                 white_col=white, title_y_frac=zone("title", 0.26),
                                 text_left=text_left)
            else:
                f = _font(int(w * tsz("title", 0.058)), bold=True, style=style)
                y = (layer.y if layer.y is not None else zone("title", 0.26)) * h + oy
                if layer.anim == "words":
                    _draw_words_stagger(d, layer.text, f,
                                        (text_left + ox, y), rgba, max_text_w, 14,
                                        elapsed, layer.at, layer.dur or 0.8,
                                        slide=24)
                elif layer.anim == "typewriter":
                    _draw_typewriter(d, layer.text, f,
                                     (text_left + ox, y), rgba, max_text_w, 14,
                                     elapsed, layer.at, layer.dur or 1.2)
                else:
                    _draw_text_block(d, layer.text, f,
                                     (text_left + ox, y), rgba, max_text_w, line_gap=14)

        elif layer.kind == "body":
            f = _font(int(w * tsz("body", 0.030)), style=style)
            rgba_m = (muted[0], muted[1], muted[2], int(255 * a))
            y = (layer.y if layer.y is not None else zone("body", 0.80)) * h + oy
            if layer.anim == "words":
                _draw_words_stagger(d, layer.text, f,
                                    (text_left + ox, y), rgba_m, max_text_w, 10,
                                    elapsed, layer.at, layer.dur or 1.2,
                                    slide=14)
            elif layer.anim == "typewriter":
                _draw_typewriter(d, layer.text, f,
                                 (text_left + ox, y), rgba_m, max_text_w, 10,
                                 elapsed, layer.at, layer.dur or 1.6)
            else:
                _draw_text_block(d, layer.text, f,
                                 (text_left + ox, y), rgba_m, max_text_w,
                                 line_gap=10, max_lines=2)

        elif layer.kind == "stat":
            f_num = _font(stat_size, bold=True, style=style)
            f_lab = _font(int(w * 0.024), bold=True, style=style)
            # Shrink the number if it would overflow the usable width.
            num_text = layer.text
            num_size = stat_size
            # Count-up animation: interpolate the leading number in the text.
            if layer.anim == "count" and layer.value is not None:
                cp = ease_out(progress_at(elapsed, layer.at,
                                          layer.dur or 0.8))
                start = layer.start if layer.start is not None else 0.0
                cur = start + (layer.value - start) * cp
                if layer.value == int(layer.value) and start == int(start):
                    num_text = f"{int(round(cur))}"
                else:
                    num_text = f"{cur:.1f}"
                # Preserve a suffix like "亿" / "%" / "万" from the original text.
                m = re.search(r"[^\d.\-].*$", layer.text.strip())
                if m:
                    num_text += m.group(0)
            while num_size > 40 and d.textlength(num_text, font=f_num) > max_text_w * 0.92:
                num_size = int(num_size * 0.88)
                f_num = _font(num_size, bold=True, style=style)
            cx = w * 0.5 + ox
            default_y = zone("stat", 0.50) if has_title else zone("stat_no_title", 0.40)
            y0 = (layer.y if layer.y is not None else default_y) * h + oy
            bbox = f_num.getbbox(num_text)
            num_h = bbox[3] - bbox[1]
            tw = d.textlength(num_text, font=f_num)
            # Pop: render number to a tile, scale around its center with overshoot.
            if layer.anim == "pop":
                sp = ease_out_back(min(1.0, progress_at(
                    elapsed, layer.at, layer.dur or 0.5)))
                tile_w = int(tw + 40)
                tile_h = int(num_h + 40)
                tile = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
                ImageDraw.Draw(tile).text(
                    (20 - bbox[0], 20 - bbox[1]), num_text,
                    font=f_num, fill=(col[0], col[1], col[2], 255))
                nw = max(1, int(tile_w * sp))
                nh = max(1, int(tile_h * sp))
                tile = tile.resize((nw, nh), Image.LANCZOS)
                sheet.alpha_composite(
                    tile, (int(cx - nw / 2), int(y0 - 20 + (tile_h - nh) / 2)))
            else:
                d.text((cx - tw / 2, y0), num_text, font=f_num, fill=rgba)
            # Shimmer: a diagonal light sweep across the number, looping.
            if layer.anim == "shimmer":
                cycle = (elapsed - layer.at - 0.3) % 1.8
                if 0 <= cycle < 0.7:
                    sp2 = cycle / 0.7
                    intensity = int(75 * (1 - abs(sp2 - 0.5) * 2))
                    band = int(w * 0.06)
                    sx = cx - tw / 2 + (tw + band * 2) * sp2 - band
                    shine = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                    ImageDraw.Draw(shine).polygon([
                        (sx, y0 - 10), (sx + band, y0 - 10),
                        (sx + band - num_h * 0.7, y0 + num_h + 10),
                        (sx - num_h * 0.7, y0 + num_h + 10),
                    ], fill=(255, 255, 255, intensity))
                    # Clip to the number's bounding box via a combined mask.
                    num_mask = Image.new("L", (w, h), 0)
                    ImageDraw.Draw(num_mask).rectangle(
                        [cx - tw / 2 - 4, y0 + bbox[1],
                         cx + tw / 2 + 4, y0 + bbox[3]], fill=255)
                    clip = Image.new("L", (w, h), 0)
                    clip.paste(num_mask, (0, 0), shine.split()[3])
                    sheet.paste(shine, (0, 0), clip)
            ly = y0 + num_h + int(h * 0.018)
            label = layer.sub.upper()
            # Dash grows out from center, label fades in just after.
            if style is None or style.layered.get("stat_label_dash", True):
                grow = grow_at(elapsed, layer.at + 0.15, dur=0.35)
                if grow > 0:
                    half = int(12 * ease_out(grow))
                    d.rectangle([cx - half + ox, ly - 6, cx + half + ox, ly - 2],
                                fill=accent_rgba)
            label_alpha = alpha_at(elapsed, layer.at + 0.2, fade)
            if label_alpha > 0.01:
                lab_rgba = (accent_col[0], accent_col[1], accent_col[2],
                            int(255 * label_alpha))
                _draw_text_block(d, label, f_lab,
                                 (text_left, ly), lab_rgba, max_text_w,
                                 line_gap=4, align="center")

        elif layer.kind == "source":
            f = _font(int(w * tsz("source", 0.017)), style=style)
            text = "来源：" + layer.text if not layer.text.startswith("来源") else layer.text
            if body_bottom is not None:
                sy = body_bottom + int(h * 0.02) + oy
            else:
                sy = h * zone("source", 0.93) + oy
            d.text((text_left + ox, sy), text, font=f,
                   fill=(muted[0], muted[1], muted[2], int(255 * a * 0.9)))

        # Blur-in: the layer starts heavily blurred and sharpens as it enters.
        if layer.anim == "blur":
            bp = 1.0 - min(1.0, progress_at(elapsed, layer.at,
                                            (layer.dur or 0.6)))
            radius = bp * 12
            if radius > 0.4:
                sheet = sheet.filter(ImageFilter.GaussianBlur(radius=radius))
                d = ImageDraw.Draw(sheet)

        base = Image.alpha_composite(base, sheet)

    return base.convert("RGB")


# ---------------------------------------------------------------------------
# Streaming renderer → mp4
# ---------------------------------------------------------------------------

def render_layered_clip(scene: dict, audio_mp3: Path | None, out: Path,
                        raw_image_path: Path, duration: float,
                        w: int, h: int, fps: int,
                        ratio: str = "16:9", style=None,
                        words: list | None = None) -> Path:
    from .style import load_style
    style = style or load_style()
    out.parent.mkdir(parents=True, exist_ok=True)
    bg = load_background(scene, raw_image_path, w, h, ratio=ratio, style=style)
    layers = parse_layers(scene)

    if not layers:
        layers = _auto_layers(scene)

    resolve_layer_times(layers, words, duration)

    total_frames = int(math.ceil(duration * fps))
    z_start = 1.0
    z_end = style.layered.get("ken_burns_end", 1.08)
    darken = scene.get("darken")

    # Stop-motion: hold frames (on twos/threes), per-step jitter, paper grain.
    sm = style.layered.get("stop_motion", {}) if style else {}
    if scene.get("stop_motion"):
        sm = {**sm, **scene["stop_motion"]} if isinstance(sm, dict) else dict(scene["stop_motion"])
    sm_on = bool(sm)
    hold = int(sm.get("hold", 2)) if sm_on else 1          # 2 = on twos (~12fps @24)
    jitter = float(sm.get("jitter", 2.0)) if sm_on else 0.0  # px per-step placement wobble
    grain = int(sm.get("grain", 0)) if sm_on else 0
    flicker_amp = float(sm.get("flicker", 0.02)) if sm_on else 0.0
    import random as _random
    rng = _random.Random(101)
    # Cache holds so repeated output frames are identical (deterministic & cheap).
    frame_cache = {}

    audio_input = (["-i", str(audio_mp3)] if audio_mp3 and audio_mp3.exists()
                   else ["-f", "lavfi", "-i",
                         "anullsrc=channel_layout=stereo:sample_rate=44100"])

    cmd = [
        "ffmpeg", "-y",
        "-f", "image2pipe", "-vcodec", "png", "-r", str(fps), "-i", "-",
        *audio_input,
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE)
    try:
        for fi in range(total_frames):
            t = fi / fps
            # Quantize animation clock to held steps (on twos/threes) and pick a
            # fixed jitter for that step so repeated frames are identical.
            if sm_on:
                step = fi // max(1, hold)
                at_key = step * max(1, hold) / fps
                jx = rng.uniform(-jitter, jitter)
                jy = rng.uniform(-jitter, jitter)
                # exposure flicker per step (subtle)
                flick = rng.uniform(-flicker_amp, flicker_amp)
            else:
                at_key, jx, jy, flick = t, 0.0, 0.0, 0.0
            z = z_start + (z_end - z_start) * (at_key / max(0.001, duration))
            if at_key in frame_cache:
                buf = frame_cache[at_key]
            else:
                frame = render_frame(bg, layers, at_key, w, h,
                                     ken_burns_zoom=z,
                                     darken=darken, style=style)
                if jitter:
                    frame = frame.transform(
                        frame.size, Image.AFFINE,
                        (1, 0, jx, 0, 1, jy), resample=Image.BILINEAR)
                if flick:
                    frame = frame.point(
                        lambda v: max(0, min(255, int(v * (1 + flick)))))
                if grain:
                    frame = texture_mod.overlay_grain(frame, strength=grain,
                                                      seed=step if sm_on else 7)
                buf = io.BytesIO()
                frame.save(buf, "PNG")
                buf = buf.getvalue()
                frame_cache[at_key] = buf
            proc.stdin.write(buf)
        proc.stdin.close()
    except BrokenPipeError:
        pass
    _, err = proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"layered ffmpeg failed:\n{err.decode()[-2000:]}")
    return out


def _auto_layers(scene: dict) -> list[Layer]:
    layers: list[Layer] = []
    if scene.get("kicker"):
        layers.append(Layer("kicker", text=scene["kicker"], at=0.2))
    if scene.get("stat"):
        layers.append(Layer(
            "stat", text=str(scene["stat"]),
            sub=scene.get("stat_label", scene.get("on_screen", "")),
            at=0.6,
        ))
    elif scene.get("on_screen"):
        layers.append(Layer("title", text=scene["on_screen"], at=0.4))
    if scene.get("body"):
        layers.append(Layer("body", text=scene["body"], at=1.2))
    if scene.get("source"):
        layers.append(Layer("source", text=scene["source"],
                            at=max(1.5, 0.5)))
    return layers

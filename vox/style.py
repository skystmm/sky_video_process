"""Style loader.

A style is a markdown file under styles/ with YAML frontmatter. The frontmatter
drives rendering (colors, type scale, zones, motion, chart theme); the markdown
body is human documentation and is also fed to the LLM as tone guidance.

Usage:
    from vox.style import load_style
    s = load_style("vox")          # by name -> styles/vox.md
    s = load_style("path/to/x.md") # or explicit path
    s.colors["accent"]
    s.type_scale["title"]
    s.markdown  # the body, for LLM prompts
"""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import re

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

from . import config

STYLES_DIR = config.ROOT / "styles"


def _to_rgb(v: Any) -> tuple[int, int, int]:
    if isinstance(v, str):
        h = v.lstrip("#")
        return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
    return tuple(int(x) for x in v)


def _to_hex(v: Any) -> str:
    if isinstance(v, str) and v.startswith("#"):
        return v
    r, g, b = _to_rgb(v)
    return f"#{r:02x}{g:02x}{b:02x}"


@dataclass
class Style:
    name: str
    display_name: str
    description: str
    palette: dict
    fonts: dict
    type_scale: dict
    zones: dict
    cards: dict
    charts: dict
    layered: dict
    subtitles: dict
    motion: dict
    image_mood: str
    markdown: str
    path: Path

    # Convenience accessors used across renderers.
    @property
    def colors(self) -> dict[str, tuple[int, int, int]]:
        return {k: _to_rgb(v) for k, v in self.palette.items()}

    @property
    def chart_colors(self) -> dict[str, str]:
        c = self.charts
        return {
            "bg": _to_hex(c.get("bg", self.palette["bg"])),
            "ink": _to_hex(c.get("ink", self.palette["ink"])),
            "accent": _to_hex(c.get("accent", self.palette["accent"])),
            "series": [_to_hex(x) for x in c.get("series", [self.palette["accent"]])],
        }


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    if yaml is None:
        raise RuntimeError("PyYAML required to parse style files")
    data = yaml.safe_load(m.group(1)) or {}
    return data, m.group(2)


def load_style(name_or_path: str | None = None) -> Style:
    """Load by style name (resolved against styles/) or explicit path."""
    if name_or_path is None:
        name_or_path = "vox"
    p = Path(name_or_path)
    if p.suffix == ".md" and p.exists():
        path = p
    else:
        path = STYLES_DIR / f"{name_or_path}.md"
    if not path.exists():
        raise FileNotFoundError(
            f"Style '{name_or_path}' not found at {path}. "
            f"Available: {[p.stem for p in STYLES_DIR.glob('*.md')]}")
    raw, body = _parse_frontmatter(path.read_text(encoding="utf-8"))

    # Shallow-merge with Vox defaults so missing keys don't crash renderers.
    defaults = _defaults()
    for key, val in defaults.items():
        if isinstance(val, dict) and key in raw and isinstance(raw[key], dict):
            merged = dict(val)
            merged.update(raw[key])
            raw[key] = merged
        else:
            raw.setdefault(key, val)

    return Style(
        name=raw.get("name", path.stem),
        display_name=raw.get("display_name", path.stem),
        description=raw.get("description", ""),
        palette=raw["palette"],
        fonts=raw["fonts"],
        type_scale=raw["type_scale"],
        zones=raw["zones"],
        cards=raw["cards"],
        charts=raw["charts"],
        layered=raw["layered"],
        subtitles=raw["subtitles"],
        motion=raw["motion"],
        image_mood=raw.get("image_mood", ""),
        markdown=body.strip(),
        path=path,
    )


def list_styles() -> list[tuple[str, str]]:
    return [(p.stem, _peek_desc(p)) for p in sorted(STYLES_DIR.glob("*.md"))]


def _peek_desc(path: Path) -> str:
    try:
        data, _ = _parse_frontmatter(path.read_text(encoding="utf-8"))
        return data.get("description", "")
    except Exception:
        return ""


def _defaults() -> dict:
    return {
        "palette": {
            "bg": [250, 245, 235], "ink": [20, 20, 28],
            "accent": [255, 107, 53], "muted": [110, 110, 120],
            "on_photo": [245, 245, 245],
        },
        "fonts": {"regular": "", "bold": "",
                  "family_hint": "sans-serif"},
        "type_scale": {"kicker": 0.022, "title": 0.060, "body": 0.030,
                       "stat": 0.16, "stat_with_body": 0.13,
                       "source": 0.018, "bullets": 0.030,
                       "chart_title": 0.034},
        "zones": {"kicker": 0.10, "title": 0.26, "stat": 0.50,
                  "stat_no_title": 0.40, "body": 0.80, "source": 0.93,
                  "left_margin": 0.08},
        "cards": {"top_bar_height": 10, "title_align": "left",
                  "quote_mark": True, "bullets_style": "numbered_chip",
                  "outro_band": "dark"},
        "charts": {"bg": "#faf5eb", "ink": "#14141c",
                   "accent": "#ff6b35",
                   "series": ["#ff6b35", "#2f4f4f", "#f0a500",
                              "#5b8c85", "#9b5de5", "#00bbf9"],
                   "grid": True, "label_size": 14},
        "layered": {"scrim_darken": 0.45, "ken_burns_end": 1.08,
                    "top_hairline": True, "fade_in": 0.35,
                    "stat_label_dash": True},
        "subtitles": {"font_name": "Hiragino Sans GB", "font_size": 22,
                      "primary_colour": "&H00FFFFFF",
                      "outline_colour": "&H0014141C",
                      "outline": 2, "margin_v": 50, "bold": 1},
        "motion": {"transition": "xfade", "transition_dur": 0.4,
                   "still_motion": "zoom_in", "chart_motion": "static"},
    }

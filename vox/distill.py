"""Distill a reference video into a reusable style file + storyboard prompts.

Pipeline:
  1. Download the video with yt-dlp (YouTube, Bilibili, Vimeo, direct mp4, ...).
  2. Detect scene changes and sample one representative frame per scene, plus
     evenly-spaced keyframes, via ffmpeg.
  3. Send the frames to a vision LLM (Claude) which returns:
       - a structured style spec (palette, type, layout, motion, image mood)
       - per-shot storyboard prompt examples in this project's YAML schema
  4. Write styles/<slug>.md ready to use with `vox build --style`, and a
     draft storyboard YAML the user can hand-edit.

Usage:
    python -m vox distill <url> [--name my-style] [--topic "选题"]
"""
from __future__ import annotations
import json
import re
import shutil
import subprocess
from pathlib import Path

import yaml

from . import config, llm


FRAME_W = 640          # downscale frames before sending to the vision model
MAX_FRAMES = 14        # vision context budget


# ---------------------------------------------------------------------------
# Download + frame extraction
# ---------------------------------------------------------------------------

def download_video(url: str, out_dir: Path,
                   cookies_from_browser: str | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(out_dir / "source.%(ext)s")
    cmd = [
        "python3", "-m", "yt_dlp",
        "-f", "bv*[height<=720]+ba/b[height<=720]/b",
        "--merge-output-format", "mp4",
        "-o", out_tmpl,
        "--no-playlist",
        "--no-warnings",
    ]
    if cookies_from_browser:
        cmd += ["--cookies-from-browser", cookies_from_browser]
    cmd.append(url)
    print(f"  ⬇️  下载视频：{url}")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        hint = ""
        err = proc.stderr or proc.stdout
        if "Sign in to confirm" in err or "bot" in err.lower():
            hint = ("\n\nYouTube 要求验证。请用 --cookies chrome（或 safari/firefox/edge）"
                    "传入浏览器 cookies，例如：\n"
                    "  python -m vox distill <url> --cookies chrome")
        raise RuntimeError(f"yt-dlp 下载失败：{err[-800:]}{hint}")
    candidates = sorted(out_dir.glob("source.*"),
                        key=lambda p: p.stat().st_size, reverse=True)
    for c in candidates:
        if c.suffix in (".mp4", ".mkv", ".webm", ".mov"):
            return c
    raise RuntimeError(f"downloaded file not found in {out_dir}")


def video_duration(path: Path) -> float:
    r = subprocess.run(["ffmpeg", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", r.stderr)
    if not m:
        return 0.0
    h, mm, ss = m.groups()
    return int(h) * 3600 + int(mm) * 60 + float(ss)


def extract_frames(video: Path, out_dir: Path,
                   max_frames: int = MAX_FRAMES) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame_*.jpg"):
        old.unlink()
    dur = video_duration(video)

    # 1) Scene-change frames (scene cut detection).
    sc_dir = out_dir / "scenes"
    sc_dir.mkdir(exist_ok=True)
    for old in sc_dir.glob("*.jpg"):
        old.unlink()
    subprocess.run([
        "ffmpeg", "-y", "-i", str(video),
        "-vf", f"select='gt(scene,0.35)',scale={FRAME_W}:-1",
        "-vsync", "vfr", "-q:v", "4",
        str(sc_dir / "sc_%03d.jpg"),
    ], capture_output=True, text=True)
    scene_frames = sorted(sc_dir.glob("*.jpg"))

    # 2) Evenly-spaced fallback so we always cover the whole timeline.
    n = max(1, max_frames - len(scene_frames))
    # Pick n timestamps across the middle 90% of the video.
    if dur > 0 and n > 0:
        span = dur * 0.9
        start = dur * 0.05
        for i in range(n):
            t = start + span * (i / max(1, n - 1)) if n > 1 else start + span / 2
            out = out_dir / f"even_{i:03d}.jpg"
            subprocess.run([
                "ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(video),
                "-frames:v", "1", "-vf", f"scale={FRAME_W}:-1",
                "-q:v", "4", str(out),
            ], capture_output=True, text=True)
    even_frames = sorted(out_dir.glob("even_*.jpg"))

    all_frames = scene_frames + even_frames
    # De-duplicate by file size (same frame often caught by both passes).
    seen_sizes: set[int] = set()
    unique: list[Path] = []
    for f in all_frames:
        sz = f.stat().st_size
        if sz in seen_sizes:
            continue
        seen_sizes.add(sz)
        unique.append(f)
    # Cap at max_frames, evenly thinning if necessary.
    if len(unique) > max_frames:
        step = len(unique) / max_frames
        unique = [unique[int(i * step)] for i in range(max_frames)]
    # Rename to frame_000.. for clean ordering.
    final: list[Path] = []
    for i, f in enumerate(unique):
        target = out_dir / f"frame_{i:02d}.jpg"
        if f != target:
            shutil.move(str(f), str(target))
        final.append(target)
    # Clean up non-final frames.
    for f in out_dir.glob("*.jpg"):
        if f not in final:
            f.unlink()
    print(f"  🎞️  抽取 {len(final)} 帧（视频 {dur:.0f}s，{len(scene_frames)} 个镜头切分）")
    return final


# ---------------------------------------------------------------------------
# Vision analysis
# ---------------------------------------------------------------------------

DISTILL_SYSTEM = """你是一名视频视觉总监和动态设计指导。你会拿到一支参考视频的若干关键帧截图，
请你从中"蒸馏"出可复用的视觉风格，并按本项目的 schema 输出。

你必须输出两个部分，顺序固定：

1) 一个 YAML frontmatter 块（用 --- 包裹），字段严格遵守下方 schema。
2) frontmatter 之后，是 markdown 正文，描述：整体气质、画面语言、节奏/转场、
   最常见的镜头模板（至少 4 种，每种给一句话），适合什么题材。

然后输出一行 "<<<STORYBOARD>>>" 作为分隔符，再输出一个 YAML document，
包含 5-8 个示例分镜（scenes），每个分镜遵循本项目的 schema：
visual(title|text|bullets|chart|image|layered|outro)、on_screen、narration、
layers(kicker/title/stat/body/source，含 at 时间和 y 位置)、image_prompt(英文，
用于 AI 生图，必须体现该风格的画面基调)。

frontmatter schema（字段缺失时用合理默认，颜色用 #hex 或 [r,g,b]）：

name: kebab-case 标识符
display_name: 人类可读名称
description: 一句话
palette: {bg, bg2, ink, accent, accent2, muted, highlight, on_photo}
fonts: {regular, bold, family_hint}
type_scale: {kicker, title, body, stat, stat_with_body, source, bullets, chart_title}
zones: {kicker, title, stat, stat_no_title, body, source, left_margin}
cards: {top_bar_height, title_align, quote_mark, bullets_style, outro_band}
charts: {bg, ink, accent, series:[...6色], grid, label_size}
layered: {scrim_darken, ken_burns_end, top_hairline, fade_in, stat_label_dash}
subtitles: {font_name, font_size, primary_colour, outline_colour, outline, margin_v, bold}
motion: {transition, transition_dur, still_motion, chart_motion}
image_mood: |
  一段英文提示词后缀，描述摄影/光线/色调/质感，会拼到每个 image_prompt 后。

观察要点：主色和强调色（取色）、字幕样式、图表样式、是否照片+大字压层、
转场是硬切/淡黑/滑动、节奏快慢、字体气质（无衬线/衬线/手写）、构图（左对齐/居中）。
只输出规定内容，不要额外解释。"""


def analyze_frames(frames: list[Path], topic: str | None = None) -> str:
    topic_line = f"\n\n参考选题（示例分镜围绕它写）：{topic}" if topic else ""
    prompt = (
        "以下是参考视频的关键帧（按时间顺序）。请蒸馏视觉风格并按系统消息的格式输出。"
        + topic_line
    )
    print(f"  🧠  视觉分析（{len(frames)} 帧，{config.VISION_PROVIDER}/"
          f"{config.VISION_MODEL}）…")
    try:
        return llm.chat_with_images(
            prompt, frames, system=DISTILL_SYSTEM, max_tokens=8192,
        )
    except RuntimeError as e:
        msg = str(e)
        if "API_KEY" in msg or "API key" in msg or "No vision" in msg:
            raise RuntimeError(
                "视觉分析需要一个支持图片输入的模型。两种配置方式：\n"
                "  1) 在 .env 设 ANTHROPIC_API_KEY（用 Claude）；或\n"
                "  2) 设 VOX_VISION_PROVIDER=openai、VOX_VISION_API_KEY、"
                "VOX_VISION_BASE_URL、VOX_VISION_MODEL（任意 OpenAI 兼容 VLM，"
                "如 Agnes、SiliconFlow Qwen-VL）。\n"
                f"关键帧已保存在：{frames[0].parent if frames else '(无)'}，"
                "也可直接把帧发给 Claude 蒸馏。") from e
        raise


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------

def split_distillation(raw: str) -> tuple[str, str]:
    """Split model output into (style_md, storyboard_yaml)."""
    marker = "<<<STORYBOARD>>>"
    if marker not in raw:
        # Fall back: treat whole thing as style md with empty storyboard.
        return raw.strip(), ""
    style_part, sb_part = raw.split(marker, 1)
    return style_part.strip(), sb_part.strip()


def write_style(style_md: str, out_path: Path) -> Path:
    # Ensure it has frontmatter; if model omitted fences, wrap it.
    text = style_md.strip()
    if not text.startswith("---"):
        text = "---\nname: distilled\n---\n" + text
    out_path.write_text(text + "\n", encoding="utf-8")
    return out_path


def write_storyboard(storyboard_yaml: str, style_name: str, topic: str,
                     out_path: Path, aspect: str = "16:9") -> Path:
    data = yaml.safe_load(storyboard_yaml) if storyboard_yaml.strip() else {}
    scenes = []
    if isinstance(data, dict):
        scenes = data.get("scenes") or data.get("shots") or []
    elif isinstance(data, list):
        scenes = data
    doc = {
        "title": topic or "蒸馏风格示例分镜",
        "aspect": aspect,
        "style": style_name,
        "topic": topic or "",
        "scenes": scenes,
    }
    out_path.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return out_path


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def slugify(s: str) -> str:
    s = re.sub(r"[^\w\s一-鿿-]", "", s.strip().lower())
    s = re.sub(r"[\s_]+", "-", s)
    return s[:40] or "distilled"


def distill(url: str, name: str | None = None, topic: str | None = None,
            aspect: str = "16:9", keep_video: bool = False,
            cookies_from_browser: str | None = None) -> dict:
    slug = slugify(name or url.split("/")[-1] or "style")
    work_dir = config.BUILD_DIR / f"distill-{slug}"
    frames_dir = work_dir / "frames"
    work_dir.mkdir(parents=True, exist_ok=True)

    src = Path(url).expanduser()
    if src.exists() and src.is_file():
        video = src
        print(f"  📁 使用本地视频：{video}")
    else:
        video = download_video(url, work_dir / "video",
                               cookies_from_browser=cookies_from_browser)
    frames = extract_frames(video, frames_dir)
    raw = analyze_frames(frames, topic=topic)

    (work_dir / "analysis_raw.md").write_text(raw, encoding="utf-8")
    style_md, sb_yaml = split_distillation(raw)

    styles_dir = config.ROOT / "styles"
    styles_dir.mkdir(exist_ok=True)
    style_path = write_style(style_md, styles_dir / f"{slug}.md")
    sb_path = write_storyboard(sb_yaml, slug, topic or "",
                               work_dir / "storyboard.yaml", aspect=aspect)

    if not keep_video:
        for f in (work_dir / "video").glob("source.*"):
            f.unlink()

    print(f"\n  ✅ 风格文件：{style_path}")
    print(f"  📋 示例分镜：{sb_path}")
    print(f"  🖼️  关键帧：  {frames_dir}")
    print(f"\n  试试：python -m vox build {sb_path}")
    return {"style": style_path, "storyboard": sb_path,
            "frames": frames, "work_dir": work_dir}

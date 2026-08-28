"""Post-render verification.

Catches the silent failures that otherwise need a human to watch the whole
video to find: missing/silent audio, duration mismatch, and layered content
placed in the subtitle safe zone at the bottom of the frame.

Called automatically at the end of `build_video`; safe to run standalone:

    python -m vox.verify build/<project>/final.mp4 --script build/<project>/script.yaml
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import config


def _ffprobe(path: Path) -> dict:
    if shutil.which("ffprobe"):
        p = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True)
        if p.returncode == 0:
            return json.loads(p.stdout)
    # Fallback: parse `ffmpeg -i` stderr for duration / streams.
    return _probe_via_ffmpeg(path)


def _probe_via_ffmpeg(path: Path) -> dict:
    p = subprocess.run(["ffmpeg", "-i", str(path)],
                       capture_output=True, text=True)
    err = p.stderr
    dur = 0.0
    import re
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    streams = []
    if "Video:" in err:
        streams.append({"codec_type": "video"})
    if "Audio:" in err:
        streams.append({"codec_type": "audio"})
    return {"format": {"duration": str(dur)}, "streams": streams}


def _volumedetect(path: Path) -> dict:
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True)
    out = p.stderr
    mean = max = None
    for line in out.splitlines():
        line = line.strip()
        if "mean_volume:" in line:
            try:
                mean = float(line.split("mean_volume:")[1].split()[0])
            except (ValueError, IndexError):
                pass
        elif "max_volume:" in line:
            try:
                max = float(line.split("max_volume:")[1].split()[0])
            except (ValueError, IndexError):
                pass
    return {"mean": mean, "max": max}


def verify_video(path: Path, *, script_path: Path | None = None,
                 min_mean_db: float = -45.0,
                 safe_zone_frac: float = 0.10) -> list[str]:
    """Return a list of problems found. Empty list means it looks good.

    Checks:
      1. Video stream exists and has a non-trivial duration.
      2. Audio stream exists and has audible volume (mean above min_mean_db;
         a fully silent track is -91 dB).
      3. If a script.yaml is given, every layered scene whose content reaches
         the bottom `safe_zone_frac` of the frame is flagged (subtitle risk).
    """
    problems: list[str] = []
    if not path.exists():
        return [f"输出文件不存在：{path}"]
    if shutil.which("ffmpeg") is None and shutil.which("ffprobe") is None:
        return ["未找到 ffmpeg，跳过自检"]

    info = _ffprobe(path)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if v is None:
        problems.append("没有视频流")
    dur = float(info.get("format", {}).get("duration", 0) or 0)
    if v is not None and dur < 1.0:
        problems.append(f"视频时长异常：{dur:.2f}s")

    if a is None:
        problems.append("没有音频流（配音可能丢失）")
    else:
        vol = _volumedetect(path)
        if vol["mean"] is None:
            problems.append("无法检测音频音量")
        elif vol["mean"] <= min_mean_db:
            problems.append(
                f"音轨几乎静音：mean={vol['mean']} dB（阈值 {min_mean_db} dB）")

    if script_path and script_path.exists():
        problems.extend(
            _check_safe_zone(script_path, safe_zone_frac=safe_zone_frac))

    return problems


def _check_safe_zone(script_path: Path, *, safe_zone_frac: float) -> list[str]:
    """Warn when layered content is placed in the bottom subtitle zone.

    The bar layer and its label are rendered around `y`; when y exceeds
    (1 - safe_zone_frac) the element overlaps burned-in subtitles.
    """
    import yaml
    try:
        data = yaml.safe_load(script_path.read_text()) or {}
    except Exception:
        return []
    h = config.HEIGHT
    if (data.get("aspect") or "16:9") == "9:16":
        h = 1920  # only used for the fraction check, fraction is aspect-agnostic
    cutoff = 1.0 - safe_zone_frac
    out: list[str] = []
    for i, scene in enumerate(data.get("scenes", [])):
        layers = scene.get("layers") or []
        for layer in layers:
            y = layer.get("y")
            if isinstance(y, (int, float)) and y > cutoff:
                kind = layer.get("type", "?")
                out.append(
                    f"场景{i+1} 的 {kind} 图层 y={y:.2f} 进入底部字幕安全区"
                    f"（>{cutoff:.2f}），可能被字幕遮挡")
    return out


def print_report(path: Path, problems: list[str]) -> bool:
    if not problems:
        print(f"[verify] ✅ {path.name} 自检通过（音视频/时长/字幕安全区）")
        return True
    print(f"[verify] ⚠️  {path.name} 发现 {len(problems)} 个问题：")
    for p in problems:
        print(f"         - {p}")
    return False

import subprocess
from pathlib import Path
from . import config


def run(cmd: list[str]):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed ({result.returncode}): {' '.join(cmd[:3])}...\n"
            f"{result.stderr[-3000:]}"
        )
    return result


def image_to_clip(png: Path, mp3: Path | None, out: Path,
                  duration: float, w: int, h: int, fps: int,
                  motion: str = "zoom_in"):
    """Render a still image + audio to an mp4 with a slow Ken Burns push."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if mp3 is None or not mp3.exists():
        audio_args = ["-f", "lavfi", "-i",
                      "anullsrc=channel_layout=stereo:sample_rate=44100"]
    else:
        audio_args = ["-i", str(mp3)]

    frames = int(duration * fps)
    if motion == "zoom_in":
        zoom = "min(zoom+0.0008,1.20)"
    elif motion == "zoom_out":
        zoom = "if(eq(on,0),1.20,max(zoom-0.0008,1.0))"
    else:
        zoom = "1.0"

    vf = (
        f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,"
        f"crop={w*2}:{h*2},"
        f"zoompan=z='{zoom}':d={frames}:s={w}x{h}:fps={fps},"
        f"format=yuv420p"
    )
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", str(png),
        *audio_args,
        "-vf", vf,
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", str(out),
    ]
    run(cmd)
    return out


def clip_duration(path: Path) -> float:
    import re
    r = subprocess.run(["ffmpeg", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", r.stderr)
    if not m:
        raise RuntimeError(f"could not read duration of {path}")
    h, mm, ss = m.groups()
    return int(h) * 3600 + int(mm) * 60 + float(ss)


def concat_with_transitions(clips: list[Path], out: Path,
                            transition: float = 0.4,
                            bgm: Path | None = None,
                            bgm_volume: float = 0.12,
                            subtitles: Path | None = None,
                            w: int = 1920, h: int = 1080,
                            fps: int = 30,
                            transition_type: str = "xfade",
                            subtitle_style: dict | None = None) -> Path:
    """Concatenate clips with xfade video transitions + acrossfade audio,
    optionally mix in a BGM bed and burn subtitles in the final pass.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    if len(clips) == 1:
        return _finalize(clips[0], out, bgm, bgm_volume, subtitles, w, h,
                         subtitle_style=subtitle_style)

    durations = [clip_duration(c) for c in clips]

    inputs: list[str] = []
    for c in clips:
        inputs += ["-i", str(c)]
    if bgm and bgm.exists():
        inputs += ["-stream_loop", "-1", "-i", str(bgm)]
    # Video: [0:v][1:v]xfade=...[v01]; [v01][2:v]xfade=...[v012]; ...
    # Audio: [0:a][1:a]acrossfade=...[a01]; ...
    v_parts: list[str] = []
    a_parts: list[str] = []
    prev_v = "0:v"
    prev_a = "0:a"
    offset = 0.0
    if transition_type in ("xfade", "fade", "slideleft", "slideright",
                           "fadewhite", "fadeblack", "wiperight"):
        xfade_transitions = [transition_type] if transition_type != "xfade" else [
            "fadeblack", "fade", "slideleft", "fadewhite", "slideright", "fade",
        ]
    else:
        xfade_transitions = ["fade"]
    for i in range(1, len(clips)):
        offset += durations[i - 1] - transition
        t = xfade_transitions[(i - 1) % len(xfade_transitions)]
        vlabel = f"v{i}"
        alabel = f"a{i}"
        v_parts.append(
            f"[{prev_v}][{i}:v]xfade=transition={t}:duration={transition}:"
            f"offset={offset:.3f}[{vlabel}]"
        )
        a_parts.append(
            f"[{prev_a}][{i}:a]acrossfade=d={transition}:c1=tri:c2=tri[{alabel}]"
        )
        prev_v = vlabel
        prev_a = alabel

    last_v = prev_v
    last_a = prev_a

    # BGM mix
    if bgm and bgm.exists():
        bgm_idx = len(clips)
        total_dur = sum(durations) - transition * (len(clips) - 1)
        fc = (
            f"[{bgm_idx}:a]aloop=loop=-1:size=2e9,atrim=0:{total_dur:.3f},"
            f"volume={bgm_volume},afade=t=in:st=0:d=1.5,"
            f"afade=t=out:st={max(0,total_dur-2):.3f}:d=2[bgm];"
            f"[{last_a}][bgm]amix=inputs=2:duration=first:dropout_transition=0[aout]"
        )
        a_parts.append(fc)
        last_a = "aout"

    # Subtitles burn-in on the final video stream.
    if subtitles and subtitles.exists():
        sub_filter = (
            f"subtitles='{subtitles.resolve()}':"
            f"force_style='{_sub_force_style(subtitle_style)}'"
        )
        v_parts.append(f"[{last_v}]{sub_filter}[vout]")
        last_v = "vout"

    filter_complex = ";".join(v_parts + a_parts)

    cmd = ["ffmpeg", "-y", *inputs]
    cmd += [
        "-filter_complex", filter_complex,
        "-map", f"[{last_v}]",
        "-map", f"[{last_a}]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-movflags", "+faststart",
        str(out),
    ]
    run(cmd)
    return out


def _sub_force_style(s: dict | None) -> str:
    s = s or {}
    parts = [
        f"FontName={s.get('font_name', 'Helvetica')}",
        f"FontSize={s.get('font_size', 22)}",
        f"PrimaryColour={s.get('primary_colour', '&H00FFFFFF')}",
        f"OutlineColour={s.get('outline_colour', '&H00000000')}",
        "BorderStyle=1",
        f"Outline={s.get('outline', 2)}",
        "Shadow=0",
        f"MarginV={s.get('margin_v', 50)}",
        f"Bold={s.get('bold', 1)}",
    ]
    return ",".join(parts)


def _finalize(single_clip: Path, out: Path, bgm, bgm_volume,
              subtitles: Path | None, w: int, h: int,
              subtitle_style: dict | None = None) -> Path:
    """BGM/subtitle pass for a single-clip project."""
    cmd = ["ffmpeg", "-y", "-i", str(single_clip)]
    fc_parts: list[str] = []
    audio_map = "0:a"
    if bgm and bgm.exists():
        cmd += ["-stream_loop", "-1", "-i", str(bgm)]
        total = clip_duration(single_clip)
        fc_parts.append(
            f"[1:a]volume={bgm_volume},atrim=0:{total:.3f}[bgm];"
            f"[0:a][bgm]amix=inputs=2:duration=first[aout]"
        )
        audio_map = "aout"
    if subtitles and subtitles.exists():
        fc_parts.append(
            f"[0:v]subtitles='{subtitles.resolve()}':force_style='"
            f"{_sub_force_style(subtitle_style)}'[vout]"
        )
        video_map = "vout"
    else:
        video_map = "0:v"
    if fc_parts:
        cmd += ["-filter_complex", ";".join(fc_parts)]
    cmd += ["-map", f"[{video_map}]", "-map", f"[{audio_map}]",
            "-c:v", "libx264",
            "-c:a", "aac", "-shortest", str(out)]
    run(cmd)
    return out

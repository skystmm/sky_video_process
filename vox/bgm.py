"""Procedural ambient BGM generation with ffmpeg lavfi sources.

Produces a simple looping pad bed (no external samples, no API calls).
Quality is 'generic YouTube ambient' — replace VOX_BGM_PATH with a real
track for production use.
"""
import subprocess
from pathlib import Path


CHORDS = [
    (220.00, 277.18, 329.63),   # A major
    (196.00, 246.94, 293.66),   # G major
    (174.61, 220.00, 261.63),   # F major
    (196.00, 246.94, 293.66),   # G major
]


def generate(out_path: Path, duration: float = 180.0,
             volume: float = 0.5) -> Path:
    """Generate a soft evolving pad bed as mp3."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    chord_dur = duration / len(CHORDS)

    parts = []
    mix_inputs = []
    for i, (a, b, c) in enumerate(CHORDS):
        for j, freq in enumerate((a, b, c)):
            label = f"n{i}_{j}"
            src = (
                f"sine=frequency={freq}:duration={chord_dur:.2f},"
                f"afade=t=in:st=0:d=2.0,afade=t=out:st={chord_dur-2.0:.2f}:d=2.0,"
                f"tremolo=f=0.2:d=0.3,"
                f"volume={volume * (0.6 if j == 0 else 0.35)}[{label}]"
            )
            parts.append(src)
            mix_inputs.append(f"[{label}]")

    fc = ";".join(parts) + ";" + "".join(mix_inputs) + \
        f"amix=inputs={len(mix_inputs)}:duration=longest:normalize=0," \
        f"lowpass=f=1800,aecho=0.8:0.7:60:0.3[out]"

    cmd = [
        "ffmpeg", "-y",
        "-filter_complex", fc,
        "-map", "[out]",
        "-t", f"{duration:.2f}",
        "-c:a", "libmp3lame", "-b:a", "128k",
        str(out_path),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"BGM generation failed:\n{r.stderr[-1500:]}")
    return out_path

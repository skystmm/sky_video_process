from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
import re


@dataclass
class Word:
    text: str
    start: float
    duration: float

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class TTSResult:
    mp3: Path
    words: list[Word] = field(default_factory=list)


class TTSProvider(ABC):
    """Subclass and implement `synthesize_segment` to add a TTS backend.

    `synthesize_segment` returns (audio_bytes, words) for one chunk of text.
    The base class handles sentence splitting, retries, ffmpeg concat and
    word-timestamp stitching.
    """

    name: str = "base"
    supports_word_timings: bool = False

    def __init__(self, voice: str | None = None, rate: str | None = None,
                 retries: int | None = None):
        from .. import config
        self.voice = voice or getattr(config, "TTS_VOICE", "")
        self.rate = rate or getattr(config, "TTS_RATE", "+0%")
        self.retries = retries or getattr(config, "TTS_RETRIES", 4)

    @abstractmethod
    def synthesize_segment(self, text: str) -> tuple[bytes, list[Word]]:
        """Return (audio_bytes, words) for one short text chunk."""

    # -- shared machinery --------------------------------------------------

    def synthesize(self, text: str, out_path: Path, **_kwargs) -> TTSResult:
        import re
        import subprocess
        import tempfile
        import time
        import os

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        segments = _split_sentences(text)
        tmp_dir = out_path.parent / f".tts_{out_path.stem}"
        tmp_dir.mkdir(exist_ok=True)

        seg_files: list[Path] = []
        all_words: list[Word] = []
        cursor = 0.0

        try:
            for i, seg in enumerate(segments):
                audio = None
                words: list[Word] = []
                last_err = None
                for attempt in range(self.retries):
                    try:
                        audio, words = self.synthesize_segment(seg)
                        if audio:
                            break
                    except Exception as e:
                        last_err = e
                        time.sleep(min(30.0, 3.0 * (attempt + 1)))
                if not audio:
                    raise RuntimeError(
                        f"{self.name} TTS failed for segment {i}: {last_err}\n{seg}"
                    )

                seg_path = tmp_dir / f"seg_{i:03d}.mp3"
                seg_path.write_bytes(audio)
                seg_files.append(seg_path)
                for w in words:
                    all_words.append(Word(w.text, cursor + w.start, w.duration))
                cursor += _audio_duration_bytes(audio) + 0.12
                time.sleep(getattr(self, "inter_segment_delay", 0.3))

            _concat_mp3(seg_files, out_path)
        finally:
            for f in seg_files:
                try: f.unlink()
                except OSError: pass
            try: tmp_dir.rmdir()
            except OSError: pass

        return TTSResult(mp3=out_path, words=all_words)


def _split_sentences(text: str, max_len: int = 80) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;])", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_len:
            cut = max(p.rfind("，", 0, max_len),
                      p.rfind(",", 0, max_len),
                      p.rfind(" ", 0, max_len))
            if cut < 20:
                cut = max_len
            out.append(p[:cut + 1].strip())
            p = p[cut + 1:]
        if p:
            out.append(p)
    return out


def _concat_mp3(files: list[Path], out: Path):
    import subprocess
    list_file = out.parent / f".{out.stem}_concat.txt"
    list_file.write_text("\n".join(f"file '{f.resolve()}'" for f in files))
    try:
        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0",
               "-i", str(list_file), "-c", "copy", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                   "-i", str(list_file), "-c:a", "libmp3lame",
                   "-b:a", "192k", str(out)]
            subprocess.run(cmd, capture_output=True, text=True, check=True)
    finally:
        list_file.unlink(missing_ok=True)


def _audio_duration_bytes(audio: bytes) -> float:
    import subprocess
    import tempfile
    import os
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
        tf.write(audio)
        tmp = tf.name
    try:
        r = subprocess.run(["ffmpeg", "-i", tmp], capture_output=True, text=True)
        import re
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", r.stderr)
        if not m:
            return 1.0
        h, mm, ss = m.groups()
        return int(h) * 3600 + int(mm) * 60 + float(ss)
    finally:
        os.unlink(tmp)

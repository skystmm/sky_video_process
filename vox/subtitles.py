from pathlib import Path
from .tts import Word


def _ts(t: float) -> str:
    if t < 0:
        t = 0
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")


def group_cues(words: list[Word], max_chars: int = 18,
               max_dur: float = 4.0, gap: float = 0.45) -> list[tuple[float, float, str]]:
    """Group word-boundary tokens into subtitle cues for CJK.

    Splits on long gaps and enforces max length / duration.
    """
    cues: list[tuple[float, float, str]] = []
    cur: list[Word] = []
    cur_chars = 0

    def flush():
        nonlocal cur, cur_chars
        if cur:
            text = "".join(w.text for w in cur).strip()
            if text:
                cues.append((cur[0].start, cur[-1].end, text))
        cur = []
        cur_chars = 0

    for i, w in enumerate(words):
        if cur and (w.start - cur[-1].end > gap):
            flush()
        cur.append(w)
        cur_chars += len(w.text)
        if cur_chars >= max_chars:
            flush()
        elif cur and (cur[-1].end - cur[0].start) >= max_dur:
            flush()
    flush()
    return cues


def write_srt(cues: list[tuple[float, float, str]], out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, (start, end, text) in enumerate(cues, 1):
        lines.append(str(i))
        lines.append(f"{_ts(start)} --> {_ts(end)}")
        lines.append(text)
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path

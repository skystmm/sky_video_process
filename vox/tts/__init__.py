"""TTS providers.

A provider implements `synthesize(text, out_path)` returning TTSResult
(an mp3 + optional word-level timings). Register new providers in
`PROVIDERS` and switch with the VOX_TTS_PROVIDER env var.

Built-in:
  - edge  : free Microsoft edge-tts, with WordBoundary timings
  - openai: any OpenAI-compatible /audio/speech endpoint
            (SiliconFlow CosyVoice, OpenAI tts-1, DashScope compat, etc.)
"""
from .base import TTSResult, Word  # noqa: F401
from .edge_provider import EdgeTTS
from .openai_provider import OpenAITTS


PROVIDERS = {
    "edge": EdgeTTS,
    "openai": OpenAITTS,
}


def get_provider(name: str | None = None):
    from .. import config
    name = (name or config.TTS_PROVIDER).lower()
    if name not in PROVIDERS:
        raise ValueError(
            f"unknown TTS provider '{name}'. "
            f"available: {', '.join(PROVIDERS)}"
        )
    return PROVIDERS[name]()


def synthesize(text: str, out_path, provider: str | None = None, **kwargs) -> TTSResult:
    """Convenience: look up provider and synthesize."""
    return get_provider(provider).synthesize(text, out_path, **kwargs)


def duration(path) -> float:
    import re
    import subprocess
    r = subprocess.run(["ffmpeg", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", r.stderr)
    if not m:
        raise RuntimeError(f"could not read duration from {path}")
    h, mm, ss = m.groups()
    return int(h) * 3600 + int(mm) * 60 + float(ss)

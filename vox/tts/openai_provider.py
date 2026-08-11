import requests
from .base import TTSProvider, Word


class OpenAITTS(TTSProvider):
    """Any OpenAI-compatible /audio/speech endpoint.

    Works with OpenAI tts-1/tts-1-hd, SiliconFlow CosyVoice, DashScope
    compat layer, local servers exposing the same route, etc.

    Word timings are not provided by this API; subtitles fall back to
    sentence-level estimates (or are skipped by the pipeline).
    """

    name = "openai"
    supports_word_timings = False
    inter_segment_delay = 0.0

    def __init__(self, voice: str | None = None, rate: str | None = None,
                 model: str | None = None, api_key: str | None = None,
                 base_url: str | None = None, response_format: str = "mp3",
                 speed: float | None = None, **kwargs):
        super().__init__(voice=voice, rate=rate, **kwargs)
        from .. import config
        self.model = model or getattr(config, "TTS_MODEL", "tts-1")
        self.api_key = api_key or getattr(config, "TTS_API_KEY", "")
        self.base_url = base_url or getattr(
            config, "TTS_BASE_URL", "https://api.openai.com/v1")
        self.response_format = response_format
        # OpenAI uses 0.25-4.0 speed; edge-tts uses "+0%". If caller gives
        # a numeric speed, use it; otherwise parse edge-style rate.
        self.speed = speed if speed is not None else _parse_rate(self.rate)

    def synthesize_segment(self, text: str) -> tuple[bytes, list[Word]]:
        if not self.api_key:
            raise RuntimeError(
                f"TTS provider 'openai' needs TTS_API_KEY ({self.base_url})"
            )
        payload = {
            "model": self.model,
            "input": text,
            "voice": self.voice,
            "response_format": self.response_format,
        }
        if self.speed is not None:
            payload["speed"] = self.speed
        r = requests.post(
            f"{self.base_url}/audio/speech",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=120,
        )
        if r.status_code >= 400:
            raise RuntimeError(
                f"OpenAI-compatible TTS {r.status_code}: {r.text[:400]}"
            )
        return r.content, []


def _parse_rate(rate: str) -> float | None:
    """'+20%' -> 1.2, '-10%' -> 0.9, '+0%' -> 1.0. Returns None if unset."""
    if not rate:
        return None
    rate = rate.strip()
    if rate.endswith("%"):
        try:
            return max(0.25, min(4.0, 1.0 + int(rate[:-1]) / 100.0))
        except ValueError:
            return None
    return None

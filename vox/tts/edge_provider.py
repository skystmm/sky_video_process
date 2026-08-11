import asyncio
from .base import TTSProvider, Word


class EdgeTTS(TTSProvider):
    """Microsoft edge-tts (free, no API key). Supports WordBoundary timings."""

    name = "edge"
    supports_word_timings = True
    inter_segment_delay = 0.3

    async def _synth(self, text: str) -> tuple[bytes, list[Word]]:
        import edge_tts
        comm = edge_tts.Communicate(
            text, self.voice, rate=self.rate, boundary="WordBoundary"
        )
        words: list[Word] = []
        audio = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append(Word(
                    chunk["text"],
                    chunk["offset"] / 1e7,
                    chunk["duration"] / 1e7,
                ))
        if not audio:
            raise RuntimeError("edge-tts returned no audio")
        return bytes(audio), words

    def synthesize_segment(self, text: str) -> tuple[bytes, list[Word]]:
        return asyncio.run(self._synth(text))

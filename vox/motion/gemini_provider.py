"""Gemini Omni Flash video provider via the official google-genai SDK.

Synchronous Interactions API: a single `client.interactions.create(...)` call
blocks until the model returns an output video URI. No submit/poll needed.

Input parts are the rendered still (inline bytes) + a text motion prompt;
response_format requests a video at the scene aspect ratio / duration.
The returned clip is downloaded and muxed with narration by the inherited
ffmpeg helper.

Config (env):
  GEMINI_API_KEY    Google AI Studio key
  GEMINI_MODEL      default gemini-omni-flash-preview
  GEMINI_DURATION   seconds ("3".."10"); empty = model default
  GEMINI_CONCURRENCY (unused by this provider; reserved for future fan-out)

pip install google-genai
"""
from __future__ import annotations

import requests

from .. import config
from .base import MotionProvider, MotionRequest, scene_camera_move
from .i2v_provider import CAMERA_VOCAB, DEFAULT_PROMPT


class GeminiOmniProvider(MotionProvider):
    name = "gemini"

    def __init__(self):
        self.api_key = getattr(config, "GEMINI_API_KEY", "")
        self.model = getattr(config, "GEMINI_MODEL", "gemini-omni-flash-preview")
        self.duration = str(getattr(config, "GEMINI_DURATION", "5") or "").strip()

    def render(self, req: MotionRequest):
        if not self.api_key:
            raise RuntimeError(
                "gemini motion selected but GEMINI_API_KEY is not set")
        if req.image is None or not req.image.exists():
            raise RuntimeError("gemini motion requires a pre-rendered still")
        try:
            from google import genai
            from google.genai import types
        except ImportError as e:
            raise RuntimeError(
                "gemini provider needs google-genai: pip install google-genai"
            ) from e

        prompt = self._build_prompt(req.scene)
        print(f"        🎬  gemini: {self.model} "
              f"({scene_camera_move(req.scene)})")

        image_bytes = req.image.read_bytes()
        input_parts = [
            types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
            types.Part.from_text(text=prompt),
        ]
        video_config = {
            "type": "video",
            "aspect_ratio": req.ratio,
            "delivery": "uri",
        }
        if self.duration:
            # API expects "<int>s" (3s..10s); clamp/suffix defensively.
            secs = max(3, min(10, int(float(self.duration))))
            video_config["duration"] = f"{secs}s"

        client = genai.Client(api_key=self.api_key)
        interaction = client.interactions.create(
            model=self.model,
            input=input_parts,
            response_format=video_config,
        )

        output = getattr(interaction, "output_video", None)
        uri = getattr(output, "uri", None) if output else None
        if not uri:
            raise RuntimeError(
                f"gemini returned no output_video: {interaction!r}")

        raw_clip = req.out.with_suffix(".raw.mp4")
        self._download(uri, raw_clip)
        # Borrow only the ffmpeg finalize step from the generic provider.
        from .i2v_provider import I2VProvider
        I2VProvider.__new__(I2VProvider)._mux_audio_and_fit(raw_clip, req)
        raw_clip.unlink(missing_ok=True)
        return req.out

    def _download(self, uri: str, dest):
        """Gemini file URIs require ?alt=media and the x-goog-api-key header."""
        sep = "&" if "?" in uri else "?"
        r = requests.get(
            f"{uri}{sep}alt=media",
            headers={"x-goog-api-key": self.api_key},
            timeout=480, stream=True)
        if r.status_code >= 400:
            raise RuntimeError(f"gemini download {r.status_code}: {r.text[:300]}")
        with open(dest, "wb") as f:
            for chunk in r.iter_content(8192):
                if chunk:
                    f.write(chunk)

    @staticmethod
    def _build_prompt(scene: dict) -> str:
        custom = scene.get("motion_prompt")
        if custom:
            return custom
        cam = CAMERA_VOCAB.get(scene_camera_move(scene), "")
        extra = scene.get("element_motion", "")
        parts = [DEFAULT_PROMPT]
        if cam:
            parts.append(f"CAMERA: {cam}.")
        if extra:
            parts.append(f"ELEMENT MOTION: {extra}.")
        return " ".join(parts)

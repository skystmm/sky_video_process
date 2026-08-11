from pathlib import Path

from .. import video
from .base import MotionProvider, MotionRequest


class KenBurnsProvider(MotionProvider):
    """Wraps video.image_to_clip — ffmpeg zoompan over a still PNG.

    Free; no network. `motion` token on the scene controls direction:
    zoom_in (default) | zoom_out | static.
    """

    name = "kenburns"

    def render(self, req: MotionRequest) -> Path:
        motion = req.scene.get("motion") or req.scene.get("camera_move")
        if not motion and req.style is not None:
            visual = req.scene.get("visual", "text")
            key = "chart_motion" if visual == "chart" else "still_motion"
            motion = (req.style.motion or {}).get(key, "zoom_in")
        motion = motion or "zoom_in"
        # Map i2v-style camera tokens onto ffmpeg zoompan behavior.
        if motion in ("push_in", "pan", "tilt", "parallax"):
            motion = "zoom_in"
        elif motion == "pull_out":
            motion = "zoom_out"
        elif motion not in ("zoom_in", "zoom_out", "static"):
            motion = "zoom_in"
        if req.image is None:
            raise ValueError("KenBurnsProvider requires a pre-rendered still image")
        return video.image_to_clip(
            req.image, req.audio, req.out, req.duration,
            req.w, req.h, req.fps, motion=motion,
        )

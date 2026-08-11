from pathlib import Path

from .. import layers as layered
from .base import MotionProvider, MotionRequest


class LayeredProvider(MotionProvider):
    """Delegates to vox.layers — Pillow keyframe compositor with Ken Burns
    background. Used automatically for scenes that declare `layers`, a
    `background` block, or an `image_prompt` (photo-backed layered scenes).
    """

    name = "layered"
    needs_still = False  # renders its own background + Pillow layers

    def render(self, req: MotionRequest) -> Path:
        if req.raw_image_path is None:
            # clips live in <proj>/clips/scene_XX.mp4; raw bg in <proj>/assets/.
            req.raw_image_path = (
                req.out.parent.parent / "assets" / (req.out.stem + "_raw.png")
            )
        return layered.render_layered_clip(
            req.scene, req.audio, req.out, req.raw_image_path,
            req.duration, req.w, req.h, req.fps,
            ratio=req.ratio, style=req.style, words=req.words,
        )

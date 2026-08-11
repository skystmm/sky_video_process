"""Motion providers — turn a rendered still (and a layered scene spec) into
an mp4 clip. Register new backends in PROVIDERS and switch with
VOX_MOTION_PROVIDER. Scenes may override per-clip with `motion_provider`.

Built-in:
  kenburns  ffmpeg zoompan over a still (free, default)
  layered   Pillow keyframe compositor (auto-selected for layered scenes)
  i2v       AI image-to-video via any OpenAI-style async endpoint
  seedance  Volcano Ark Doubao-Seedance async i2v
  gemini    Gemini Omni Flash synchronous Interactions API i2v
"""
from .base import MotionProvider, MotionRequest  # noqa: F401
from .kenburns_provider import KenBurnsProvider
from .layered_provider import LayeredProvider
from .i2v_provider import I2VProvider
from .seedance_provider import SeedanceProvider
from .gemini_provider import GeminiOmniProvider


PROVIDERS = {
    "kenburns": KenBurnsProvider,
    "layered": LayeredProvider,
    "i2v": I2VProvider,
    "seedance": SeedanceProvider,
    "gemini": GeminiOmniProvider,
}


def get_provider(name: str | None = None) -> MotionProvider:
    from .. import config
    name = (name or getattr(config, "MOTION_PROVIDER", "kenburns")).lower()
    if name not in PROVIDERS:
        raise ValueError(
            f"unknown motion provider '{name}'. available: {', '.join(PROVIDERS)}"
        )
    return PROVIDERS[name]()


def is_layered_scene(scene: dict) -> bool:
    return bool(
        scene.get("visual") == "layered"
        or scene.get("layers")
        or scene.get("background", {}).get("type") == "image"
        or scene.get("image_prompt")
    )


def resolve_provider_name(scene: dict, explicit: str | None = None) -> str:
    """Pick the provider for one scene: scene override > explicit global >
    layered auto-route > config default."""
    name = scene.get("motion_provider") or explicit
    if name:
        return name.lower()
    if is_layered_scene(scene):
        return "layered"
    return "kenburns"


def render_clip(req: MotionRequest, provider_name: str | None = None) -> Path:
    """Convenience: look up the right provider and render."""
    from pathlib import Path
    name = resolve_provider_name(req.scene, provider_name)
    return get_provider(name).render(req)

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class MotionRequest:
    """Everything a motion provider needs to turn a still scene into a clip."""
    scene: dict
    image: Path | None          # pre-rendered still (PNG), or None if provider renders its own
    audio: Path | None          # narration mp3, or None for silence
    out: Path
    duration: float
    w: int
    h: int
    fps: int
    ratio: str = "16:9"
    style: Any = None           # loaded style object
    raw_image_path: Path | None = None  # layered: AI background cache path
    words: list | None = None   # TTS word timings (tts.Word) for this scene


class MotionProvider(ABC):
    """Subclass to add a motion backend (ffmpeg Ken Burns, Pillow keyframes,
    AI image-to-video, ...). Register in vox/motion/__init__.py PROVIDERS.
    """

    name: str = "base"
    needs_still: bool = True  # pipeline renders a flat PNG first when True

    @abstractmethod
    def render(self, req: MotionRequest) -> Path:
        """Render the scene to req.out (mp4) and return it. Must honor
        req.duration and mux req.audio when present.
        """


def scene_camera_move(scene: dict) -> str:
    return scene.get("camera_move") or scene.get("motion") or "push_in"

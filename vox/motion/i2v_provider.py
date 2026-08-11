"""AI image-to-video motion provider.

Submits a rendered still + a motion prompt to an OpenAI-style async video
endpoint, polls until completion, downloads the clip, then muxes the
narration audio and trims/loops to the scene duration.

Config (env):
  VOX_VIDEO_PROVIDER     i2v (selected via VOX_MOTION_PROVIDER)
  VOX_VIDEO_API_KEY      bearer token
  VOX_VIDEO_BASE_URL     e.g. https://api.example.com/v1
  VOX_VIDEO_MODEL        e.g. google/gemini-omni-flash/image-to-video
  VOX_VIDEO_SUBMIT_PATH  default /videos/generations
  VOX_VIDEO_STATUS_PATH  default /videos/generations/{id}  ({id} substituted)
  VOX_VIDEO_CLIP_DUR     per-clip duration the model generates (default 5s)
  VOX_VIDEO_POLL_INTERVAL / VOX_VIDEO_DEADLINE

Per-scene fields in script.yaml (optional):
  camera_move:   static|push_in|pull_out|pan|tilt|parallax  (-> prompt)
  motion_prompt: free-form override
"""
from __future__ import annotations
import base64
import mimetypes
import subprocess
import time
from pathlib import Path

import requests

from .. import config
from .base import MotionProvider, MotionRequest, scene_camera_move


CAMERA_VOCAB = {
    "static":   "a locked-off static camera, no camera move",
    "push_in":  "one very slow smooth push-in (uniform scale-up, Ken Burns)",
    "pull_out": "one slow smooth pull-out revealing the full scene",
    "pan":      "one slow horizontal pan across the frame",
    "tilt":     "one slow vertical tilt",
    "parallax": "a gentle multi-layer parallax drift",
}

DEFAULT_PROMPT = (
    "Animate this still with subtle, tasteful motion. Keep all on-screen text "
    "sharp, legible and stable — do not warp or wobble lettering. One continuous "
    "move that does not loop or reset. Do not morph or re-render the picture."
)


class I2VProvider(MotionProvider):
    name = "i2v"

    def __init__(self):
        self.api_key = getattr(config, "VIDEO_API_KEY", "")
        self.base_url = getattr(
            config, "VIDEO_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = getattr(config, "VIDEO_MODEL", "")
        self.submit_path = getattr(
            config, "VIDEO_SUBMIT_PATH", "/videos/generations")
        self.status_path = getattr(
            config, "VIDEO_STATUS_PATH", "/videos/generations/{id}")
        self.clip_dur = float(getattr(config, "VIDEO_CLIP_DUR", "5"))
        self.poll_interval = float(getattr(config, "VIDEO_POLL_INTERVAL", "5"))
        self.deadline = float(getattr(config, "VIDEO_DEADLINE", "600"))
        self.resolution = getattr(config, "VIDEO_RESOLUTION", "")

    # -- provider API ------------------------------------------------------

    def render(self, req: MotionRequest) -> Path:
        if not self.api_key:
            raise RuntimeError(
                "i2v motion selected but VOX_VIDEO_API_KEY is not set")
        if not self.model:
            raise RuntimeError(
                "i2v motion selected but VOX_VIDEO_MODEL is not set")
        if req.image is None or not req.image.exists():
            raise RuntimeError("i2v motion requires a pre-rendered still image")

        prompt = self._build_prompt(req.scene)
        print(f"        🎬  i2v: {self.model.split('/')[-1]} "
              f"({scene_camera_move(req.scene)})")
        job_id = self._submit(req.image, prompt, req.ratio)
        video_url = self._poll(job_id)
        raw_clip = req.out.with_suffix(".raw.mp4")
        self._download(video_url, raw_clip)
        self._mux_audio_and_fit(raw_clip, req)
        raw_clip.unlink(missing_ok=True)
        return req.out

    # -- prompt ------------------------------------------------------------

    def _build_prompt(self, scene: dict) -> str:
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

    # -- API ---------------------------------------------------------------

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _submit(self, image: Path, prompt: str, ratio: str) -> str:
        mime = mimetypes.guess_type(str(image))[0] or "image/png"
        b64 = base64.b64encode(image.read_bytes()).decode()
        payload = {
            "model": self.model,
            "prompt": prompt,
            "image": f"data:{mime};base64,{b64}",
            "aspect_ratio": ratio,
            "duration": int(min(self.clip_dur, max(3, int(self.clip_dur)))),
        }
        if self.resolution:
            payload["resolution"] = self.resolution
        r = requests.post(
            f"{self.base_url}{self.submit_path}",
            headers=self._headers(), json=payload, timeout=120,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"i2v submit {r.status_code}: {r.text[:500]}")
        data = r.json()
        job_id = data.get("id") or data.get("data", {}).get("id")
        if not job_id:
            raise RuntimeError(f"i2v: no job id in response: {data}")
        return job_id

    def _poll(self, job_id: str) -> str:
        path = self.status_path.replace("{id}", job_id)
        deadline = time.time() + self.deadline
        last_err = ""
        while time.time() < deadline:
            time.sleep(self.poll_interval)
            r = requests.get(
                f"{self.base_url}{path}", headers=self._headers(), timeout=60)
            if r.status_code >= 400:
                last_err = f"{r.status_code}: {r.text[:200]}"
                continue
            d = r.json()
            d = d.get("data", d)
            status = (d.get("status") or "").lower()
            if status in ("completed", "succeeded"):
                out = d.get("output") or d.get("url") or d.get("video_url")
                if isinstance(out, list):
                    out = out[0]
                if not out:
                    raise RuntimeError(f"i2v: completed without url: {d}")
                return out
            if status == "failed":
                raise RuntimeError(
                    f"i2v job failed: {d.get('error') or d.get('message') or d}")
        raise TimeoutError(f"i2v job {job_id} timed out after {self.deadline}s "
                           f"(last: {last_err})")

    def _download(self, url: str, dest: Path):
        r = requests.get(url, timeout=300)
        r.raise_for_status()
        dest.write_bytes(r.content)

    # -- ffmpeg mux --------------------------------------------------------

    def _mux_audio_and_fit(self, raw_clip: Path, req: MotionRequest):
        """Loop/trim the AI clip to req.duration and mux narration audio."""
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(raw_clip)]
        if req.audio and req.audio.exists():
            cmd += ["-i", str(req.audio)]
            audio_map = ["-map", "0:v:0", "-map", "1:a:0"]
        else:
            audio_map = ["-map", "0:v:0"]
        cmd += [
            "-t", f"{req.duration:.3f}",
            "-vf", (f"scale={req.w}:{req.h}:force_original_aspect_ratio=increase,"
                    f"crop={req.w}:{req.h},setsar=1,fps={req.fps},format=yuv420p"),
            *audio_map,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-shortest", str(req.out),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"i2v ffmpeg failed: {result.stderr[-2000:]}")

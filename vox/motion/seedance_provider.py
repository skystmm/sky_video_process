"""Volcano Ark (火山方舟) Doubao-Seedance image-to-video provider.

Async task API:
  POST /api/v3/contents/generations/tasks        create
  GET  /api/v3/contents/generations/tasks/{id}   poll
The request body uses a `content` array (text + image_url) rather than the
OpenAI-style prompt/image pair, so we override submit/poll only; prompt
building and ffmpeg mux are inherited from I2VProvider.

Config (env):
  VOX_SEEDANCE_API_KEY   Ark API key (Bearer)
  VOX_SEEDANCE_BASE_URL  default https://ark.cn-beijing.volces.com/api/v3
  VOX_SEEDANCE_MODEL     e.g. doubao-seedance-1-0-pro-250528
  VOX_SEEDANCE_RESOLUTION / VOX_SEEDANCE_DURATION / poll/deadline
"""
from __future__ import annotations
import time

import requests

from .. import config
from .base import MotionRequest, scene_camera_move
from .i2v_provider import I2VProvider


class SeedanceProvider(I2VProvider):
    name = "seedance"

    def __init__(self):
        self.api_key = getattr(config, "SEEDANCE_API_KEY", "")
        self.base_url = getattr(
            config, "SEEDANCE_BASE_URL",
            "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
        self.model = getattr(config, "SEEDANCE_MODEL",
                             "doubao-seedance-1-0-pro-250528")
        self.submit_path = "/contents/generations/tasks"
        self.status_path = "/contents/generations/tasks/{id}"
        self.clip_dur = float(getattr(config, "SEEDANCE_DURATION", "5"))
        self.poll_interval = float(getattr(config, "SEEDANCE_POLL_INTERVAL", "5"))
        self.deadline = float(getattr(config, "SEEDANCE_DEADLINE", "600"))
        self.resolution = getattr(config, "SEEDANCE_RESOLUTION", "")

    def render(self, req: MotionRequest):
        if not self.api_key:
            raise RuntimeError(
                "seedance motion selected but VOX_SEEDANCE_API_KEY is not set")
        if not self.model:
            raise RuntimeError(
                "seedance motion selected but VOX_SEEDANCE_MODEL is not set")
        if req.image is None or not req.image.exists():
            raise RuntimeError("seedance motion requires a pre-rendered still")
        prompt = self._build_prompt(req.scene)
        print(f"        🎬  seedance: {self.model} "
              f"({scene_camera_move(req.scene)})")
        job_id = self._submit(req.image, prompt, req.ratio)
        video_url = self._poll(job_id)
        raw_clip = req.out.with_suffix(".raw.mp4")
        self._download(video_url, raw_clip)
        self._mux_audio_and_fit(raw_clip, req)
        raw_clip.unlink(missing_ok=True)
        return req.out

    def _submit(self, image, prompt: str, ratio: str) -> str:
        import base64
        import mimetypes
        mime = mimetypes.guess_type(str(image))[0] or "image/png"
        b64 = base64.b64encode(image.read_bytes()).decode()
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url",
             "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]
        payload = {
            "model": self.model,
            "content": content,
            "ratio": ratio,
            "duration": int(float(self.clip_dur)),
        }
        if self.resolution:
            payload["resolution"] = self.resolution
        r = requests.post(
            f"{self.base_url}{self.submit_path}",
            headers=self._headers(), json=payload, timeout=120)
        if r.status_code >= 400:
            raise RuntimeError(f"seedance submit {r.status_code}: {r.text[:500]}")
        data = r.json()
        job_id = (data.get("id")
                  or data.get("data", {}).get("id")
                  or data.get("task_id"))
        if not job_id:
            raise RuntimeError(f"seedance: no task id in response: {data}")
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
            if status in ("succeeded", "success", "completed"):
                content = d.get("content") or {}
                url = (content.get("video_url")
                       or d.get("video_url")
                       or d.get("output"))
                if isinstance(url, list):
                    url = url[0]
                if not url:
                    raise RuntimeError(f"seedance: done without url: {d}")
                return url
            if status in ("failed", "cancelled", "canceled"):
                err = d.get("error") or d.get("message") or d
                raise RuntimeError(f"seedance task failed: {err}")
        raise TimeoutError(f"seedance task {job_id} timed out after {self.deadline}s "
                           f"(last: {last_err})")

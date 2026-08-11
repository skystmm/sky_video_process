"""AI image generation for image scenes.

Providers:
  - agnes: Agnes Image 2.1 Flash (tier sizes "1K".."4K" + ratio).
           Endpoint POST {base_url}/images/generations with
           model, prompt, size, ratio, extra_body.response_format.
  - openai: any OpenAI-compatible /images/generations (SiliconFlow FLUX, etc.)
  - sdwebui: local Automatic1111 /sdapi/v1/txt2img
"""
import base64
import time
from pathlib import Path
import requests
from . import config


NEGATIVE_PROMPT = (
    "text, watermark, logo, signature, low quality, blurry, distorted, "
    "extra fingers, deformed, ugly, letters, words"
)


def generate(prompt: str, out_path: Path,
             provider: str | None = None,
             size: str | None = None,
             ratio: str | None = None,
             retries: int = 3) -> Path:
    provider = provider or config.IMAGE_PROVIDER
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if provider == "none" or not prompt.strip():
        raise RuntimeError("image generation disabled (VOX_IMAGE_PROVIDER=none)")

    last_err = None
    for attempt in range(retries):
        try:
            if provider == "agnes":
                return _agnes(prompt, out_path, size, ratio)
            if provider == "sdwebui":
                return _sdwebui(prompt, out_path, size)
            if provider == "openai":
                return _openai_compatible(prompt, out_path, size)
            raise ValueError(f"unknown image provider: {provider}")
        except Exception as e:
            last_err = e
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"image generation failed: {last_err}")


def _save_data_url_or_b64(data: dict, out_path: Path):
    item = data["data"][0]
    if "b64_json" in item and item["b64_json"]:
        out_path.write_bytes(base64.b64decode(item["b64_json"]))
    elif "url" in item and item["url"]:
        r = requests.get(item["url"], timeout=180)
        r.raise_for_status()
        out_path.write_bytes(r.content)
    else:
        raise RuntimeError(f"unexpected image response keys: {list(item.keys())}")
    return out_path


def _agnes(prompt: str, out_path: Path, size: str | None, ratio: str | None) -> Path:
    if not config.IMAGE_API_KEY:
        raise RuntimeError("VOX_IMAGE_API_KEY not set (Agnes key)")
    payload = {
        "model": config.IMAGE_MODEL,
        "prompt": prompt,
        "size": size or config.IMAGE_SIZE,         # "2K"
        "ratio": ratio or config.IMAGE_RATIO,      # "16:9"
        "extra_body": {"response_format": "url"},
    }
    r = requests.post(
        f"{config.IMAGE_BASE_URL}/images/generations",
        headers={
            "Authorization": f"Bearer {config.IMAGE_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload, timeout=300,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Agnes {r.status_code}: {r.text[:500]}")
    return _save_data_url_or_b64(r.json(), out_path)


def _openai_compatible(prompt: str, out_path: Path, size: str | None) -> Path:
    if not config.IMAGE_API_KEY:
        raise RuntimeError("VOX_IMAGE_API_KEY not set")
    size = size or config.IMAGE_SIZE
    payload = {
        "model": config.IMAGE_MODEL,
        "prompt": prompt,
        "n": 1,
        "size": size,
        "image_size": size,
    }
    r = requests.post(
        f"{config.IMAGE_BASE_URL}/images/generations",
        headers={
            "Authorization": f"Bearer {config.IMAGE_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload, timeout=180,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"image API {r.status_code}: {r.text[:500]}")
    return _save_data_url_or_b64(r.json(), out_path)


def _sdwebui(prompt: str, out_path: Path, size: str | None) -> Path:
    w, h = _parse_size(size or "1024x576")
    payload = {
        "prompt": prompt,
        "negative_prompt": NEGATIVE_PROMPT,
        "steps": 25,
        "width": w,
        "height": h,
        "cfg_scale": 6.5,
    }
    r = requests.post(f"{config.IMAGE_BASE_URL}/sdapi/v1/txt2img",
                      json=payload, timeout=300)
    r.raise_for_status()
    b64 = r.json()["images"][0]
    out_path.write_bytes(base64.b64decode(b64.split(",", 1)[-1]))
    return out_path


def _parse_size(size: str) -> tuple[int, int]:
    w, h = size.lower().split("x")
    return int(w), int(h)

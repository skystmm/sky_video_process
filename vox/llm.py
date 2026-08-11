import base64
import json
import re
from pathlib import Path
from . import config


def chat(prompt: str, system: str = "You are a helpful assistant.") -> str:
    """One-shot JSON-friendly chat. Switches provider by config."""
    if config.LLM_PROVIDER == "anthropic":
        return _anthropic(prompt, system)
    return _openai(prompt, system)


def chat_with_images(prompt: str, image_paths: list[str | Path],
                     system: str = "You are a helpful assistant.",
                     model: str | None = None, max_tokens: int = 4096,
                     provider: str | None = None) -> str:
    """Multimodal chat: send text + local images.

    provider=None follows config; pass "anthropic" or "openai" to force.
    The OpenAI path works with any OpenAI-compatible VLM endpoint
    (Agnes, SiliconFlow Qwen-VL, OpenAI gpt-4o, etc.).
    """
    prov = (provider or config.VISION_PROVIDER or config.LLM_PROVIDER).lower()
    if prov == "anthropic":
        return _anthropic_images(prompt, image_paths, system, model, max_tokens)
    return _openai_images(prompt, image_paths, system, model, max_tokens)


def _anthropic_images(prompt, image_paths, system, model, max_tokens) -> str:
    from anthropic import Anthropic
    if not config.ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Set it in .env, or set "
            "VOX_VISION_PROVIDER=openai with VOX_VISION_API_KEY/BASE_URL/MODEL "
            "to use an OpenAI-compatible VLM instead.")
    content = []
    for p in image_paths:
        p = Path(p)
        b64 = base64.standard_b64encode(p.read_bytes()).decode()
        ext = p.suffix.lower().lstrip(".")
        media = "jpeg" if ext in ("jpg", "jpeg") else ("png" if ext == "png" else ext)
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": f"image/{media}",
                       "data": b64},
        })
    content.append({"type": "text", "text": prompt})
    client = Anthropic(api_key=config.ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model=model or config.ANTHROPIC_MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
    )
    return msg.content[0].text


def _openai_images(prompt, image_paths, system, model, max_tokens) -> str:
    import requests
    if not config.VISION_API_KEY:
        raise RuntimeError(
            "No vision API key. Set VOX_VISION_API_KEY (+ VOX_VISION_BASE_URL, "
            "VOX_VISION_MODEL) in .env, or set ANTHROPIC_API_KEY to use Claude.")
    user_content = [{"type": "text", "text": prompt}]
    for p in image_paths:
        p = Path(p)
        b64 = base64.standard_b64encode(p.read_bytes()).decode()
        ext = p.suffix.lower().lstrip(".")
        media = "jpeg" if ext in ("jpg", "jpeg") else ("png" if ext == "png" else ext)
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/{media};base64,{b64}"},
        })
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user_content})
    r = requests.post(
        f"{config.VISION_BASE_URL.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {config.VISION_API_KEY}",
                 "Content-Type": "application/json"},
        json={
            "model": model or config.VISION_MODEL,
            "max_tokens": max_tokens,
            "messages": messages,
        },
        timeout=300,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"vision API error {r.status_code}: {r.text[:800]}")
    data = r.json()
    return data["choices"][0]["message"]["content"]


def _anthropic(prompt: str, system: str) -> str:
    from anthropic import Anthropic
    if not config.ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY not set. Copy .env.example to .env.")
    client = Anthropic(api_key=config.ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model=config.ANTHROPIC_MODEL,
        max_tokens=4096,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text


def _openai(prompt: str, system: str) -> str:
    import requests
    if not config.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY not set for openai-compatible provider.")
    r = requests.post(
        f"{config.OPENAI_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}",
                 "Content-Type": "application/json"},
        json={
            "model": config.OPENAI_MODEL,
            "temperature": 0.7,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        },
        timeout=120,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def extract_json(text: str):
    """Pull the first JSON object/array out of an LLM response (strips fences)."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
    if m:
        return json.loads(m.group(1))
    raise ValueError(f"No JSON found in LLM response:\n{text[:500]}")

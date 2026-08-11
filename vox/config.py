import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
BUILD_DIR.mkdir(exist_ok=True)

# LLM providers: "anthropic" or "openai" (any OpenAI-compatible endpoint)
LLM_PROVIDER = os.getenv("VOX_LLM_PROVIDER", "anthropic")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

# Cheapest Claude model by default. Override with VOX_MODEL.
ANTHROPIC_MODEL = os.getenv("VOX_MODEL", "claude-haiku-4-5-20251001")
OPENAI_MODEL = os.getenv("VOX_MODEL", "gpt-4o-mini")

# Vision (multimodal) model used by `vox distill`.
# By default follows VOX_LLM_PROVIDER; override with VOX_VISION_* to point at
# any OpenAI-compatible VLM (Agnes, SiliconFlow Qwen-VL, OpenAI, etc.).
VISION_PROVIDER = os.getenv("VOX_VISION_PROVIDER", LLM_PROVIDER)
VISION_MODEL = os.getenv("VOX_VISION_MODEL",
                         os.getenv("VOX_MODEL", "gpt-4o-mini"))
VISION_API_KEY = os.getenv("VOX_VISION_API_KEY", OPENAI_API_KEY)
VISION_BASE_URL = os.getenv("VOX_VISION_BASE_URL", OPENAI_BASE_URL)

# TTS — provider: edge | openai. Add more in vox/tts/__init__.py PROVIDERS.
TTS_PROVIDER = os.getenv("VOX_TTS_PROVIDER", "edge")
TTS_VOICE = os.getenv("VOX_TTS_VOICE", "zh-CN-YunxiNeural")  # edge-tts voice
TTS_RATE = os.getenv("VOX_TTS_RATE", "+0%")
TTS_RETRIES = int(os.getenv("VOX_TTS_RETRIES", "4"))
# OpenAI-compatible TTS (SiliconFlow CosyVoice, OpenAI tts-1, etc.)
TTS_MODEL = os.getenv("VOX_TTS_MODEL", "tts-1")
TTS_API_KEY = os.getenv("VOX_TTS_API_KEY", "")
TTS_BASE_URL = os.getenv("VOX_TTS_BASE_URL", "https://api.openai.com/v1")

# Motion stage — provider: kenburns | layered | i2v
# Scenes that declare `layers`/`background`/`image_prompt` auto-route to `layered`
# unless overridden per-scene with `motion_provider`.
MOTION_PROVIDER = os.getenv("VOX_MOTION_PROVIDER", "kenburns")

# AI image-to-video (provider name "i2v"). Talks to any OpenAI-style async
# submit/poll endpoint. Override *_PATH for non-standard API shapes.
VIDEO_API_KEY = os.getenv("VOX_VIDEO_API_KEY", "")
VIDEO_BASE_URL = os.getenv("VOX_VIDEO_BASE_URL", "https://api.openai.com/v1")
VIDEO_MODEL = os.getenv("VOX_VIDEO_MODEL", "")
VIDEO_SUBMIT_PATH = os.getenv("VOX_VIDEO_SUBMIT_PATH", "/videos/generations")
VIDEO_STATUS_PATH = os.getenv(
    "VOX_VIDEO_STATUS_PATH", "/videos/generations/{id}")
VIDEO_CLIP_DUR = float(os.getenv("VOX_VIDEO_CLIP_DUR", "5"))
VIDEO_RESOLUTION = os.getenv("VOX_VIDEO_RESOLUTION", "")
VIDEO_POLL_INTERVAL = float(os.getenv("VOX_VIDEO_POLL_INTERVAL", "5"))
VIDEO_DEADLINE = float(os.getenv("VOX_VIDEO_DEADLINE", "600"))

# Gemini Omni Flash via the official google-genai SDK (synchronous Interactions API).
# Used when VOX_MOTION_PROVIDER=gemini (or a scene sets motion_provider: gemini).
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("VOX_GEMINI_MODEL", "gemini-omni-flash-preview")
GEMINI_DURATION = os.getenv("VOX_GEMINI_DURATION", "5")  # seconds, 3..10 or empty
GEMINI_CONCURRENCY = int(os.getenv("VOX_GEMINI_CONCURRENCY", "3"))
GEMINI_CONTACT_SHEET = os.getenv("VOX_GEMINI_CONTACT_SHEET", "1") != "0"

# Volcano Ark (火山方舟) Doubao-Seedance async image-to-video (provider "seedance").
SEEDANCE_API_KEY = os.getenv("VOX_SEEDANCE_API_KEY", "")
SEEDANCE_BASE_URL = os.getenv(
    "VOX_SEEDANCE_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
SEEDANCE_MODEL = os.getenv(
    "VOX_SEEDANCE_MODEL", "doubao-seedance-1-0-pro-250528")
SEEDANCE_DURATION = os.getenv("VOX_SEEDANCE_DURATION", "5")  # seconds
SEEDANCE_RESOLUTION = os.getenv("VOX_SEEDANCE_RESOLUTION", "")
SEEDANCE_POLL_INTERVAL = float(os.getenv("VOX_SEEDANCE_POLL_INTERVAL", "5"))
SEEDANCE_DEADLINE = float(os.getenv("VOX_SEEDANCE_DEADLINE", "600"))

# Image generation. Providers:
#   agnes     Agnes Image 2.1 Flash (tier-based size, $0/image currently)
#   openai    Any OpenAI-compatible /images/generations (SiliconFlow FLUX, etc.)
#   sdwebui   Local Automatic1111
#   none      Disable — fall back to placeholder cards
IMAGE_PROVIDER = os.getenv("VOX_IMAGE_PROVIDER", "agnes")
IMAGE_API_KEY = os.getenv("VOX_IMAGE_API_KEY", "")
# Agnes defaults
IMAGE_BASE_URL = os.getenv("VOX_IMAGE_BASE_URL", "https://apihub.agnes-ai.com/v1")
IMAGE_MODEL = os.getenv("VOX_IMAGE_MODEL", "agnes-image-2.1-flash")
# Agnes uses tier sizes: "1K" | "2K" | "3K" | "4K" plus ratio
IMAGE_SIZE = os.getenv("VOX_IMAGE_SIZE", "2K")
IMAGE_RATIO = os.getenv("VOX_IMAGE_RATIO", "16:9")

# BGM — path to an mp3; empty for no BGM. Mixed under narration at low volume.
BGM_PATH = os.getenv("VOX_BGM_PATH", "")
BGM_VOLUME = float(os.getenv("VOX_BGM_VOLUME", "0.12"))  # 0.0 - 1.0

# Transition between scenes (seconds)
TRANSITION_DUR = float(os.getenv("VOX_TRANSITION", "0.4"))

# Video
FPS = int(os.getenv("VOX_FPS", "30"))
WIDTH = int(os.getenv("VOX_WIDTH", "1920"))
HEIGHT = int(os.getenv("VOX_HEIGHT", "1080"))

# Vox-like palette
COLORS = {
    "bg":        (250, 245, 235),   # warm off-white
    "ink":       (20, 20, 28),      # near-black
    "accent":    (255, 107, 53),    # Vox orange
    "accent2":   (47, 79, 79),      # teal
    "muted":     (110, 110, 120),
    "highlight": (255, 230, 109),
}

FONT = os.getenv("VOX_FONT", "")  # path to .ttf; empty => Pillow default
FONT_BOLD = os.getenv("VOX_FONT_BOLD", "")

---
name: vox
description: Produce low-cost narrated explainer/B-roll videos with the vox pipeline — generates research + script (LLM), TTS narration with word timings, layered or Ken Burns motion, AI backgrounds, subtitles, and muxes to MP4. Use when the user wants to make a "vox-style" video, turn a topic or script.yaml into a video, render a layered/collage scene, or add a motion/TTS/image backend.
---

# vox — low-cost video pipeline

vox is a Python pipeline that turns a topic (or a hand-written `script.yaml`)
into a narrated MP4: LLM research/script → TTS → per-scene motion → subtitles
→ concat with transitions. Everything runs locally except the LLM/TTS/image
backends you configure.

## When to use

- "做一个关于 X 的视频" / "make a video about X"
- "render this script.yaml", "preview the layered scenes"
- "add a new TTS / motion / image provider"
- "distill this reference video into a style"

## Setup (once)

```bash
pip install -r requirements.txt   # also needs ffmpeg on PATH
cp .env.example .env              # fill in ANTHROPIC_API_KEY / image keys
```

Key env vars (see `vox/config.py` for the full list):
- `VOX_LLM_PROVIDER` anthropic|openai, `VOX_MODEL`
- `VOX_TTS_PROVIDER` edge|openai — **edge** returns word-level timings (needed for voice-driven layer timing)
- `VOX_MOTION_PROVIDER` kenburns|layered|i2v (layered auto-selects when a scene has `layers`/`background`/`image_prompt`)
- `VOX_IMAGE_PROVIDER` agnes|openai|sdwebui|none

## The loop

1. `python -m vox new "<topic>" --style vox --aspect 16:9`
   Generates `build/<slug>/{script.yaml, materials.json}`. **Read and edit
   `script.yaml`** — facts/numbers from the LLM are starting points, verify
   anything that matters.
2. `python -m vox build build/<slug>/script.yaml`
   Renders `build/<slug>/final.mp4` and runs an automatic post-render check
   (`vox/verify.py`) that reports: missing/silent audio track, abnormal
   duration, and layered content placed in the bottom subtitle safe zone
   (`y > 0.90`). Fix any reported issues before showing the video. Clips/audio
   are cached per scene; editing the narration text (or TTS voice/rate)
   automatically invalidates that scene's mp3 + clip (a content-hash sidecar),
   so just re-run build. Delete `clips/scene_XX.mp4` to force a video re-render.
   Flags: `--no-subs`, `--bgm path.mp3`, `--synth-bgm`, `--style <name>`.
3. `python -m vox styles` lists available styles under `styles/`.

### script.yaml scene fields

- `visual`: title|text|bullets|chart|image|outro (LLM) or `layered` (hand-authored multi-layer)
- `narration`: spoken line (drives TTS + scene duration)
- `on_screen` / `layers` / `background` / `data` / `image_prompt`
- per-scene `motion_provider`, `camera_move`, `motion_prompt` (i2v)

## Layered scenes & voice-driven timing

A `layered` scene is a Pillow compositor (`vox/layers.py`) of typed layers
(kicker, title, body, stat, source, bar, icon, card, chart…). Each layer has
an `at` — normally literal seconds, but when TTS returns word timings it can
be an audio anchor:

```yaml
layers:
  - {type: kicker, text: "观察", at: "word:0"}
  - {type: stat,   text: "68%", at: "phrase:百分之"}
  - {type: body,   text: "…",  at: "word:-1"}
  - {type: title,  text: "转折", at: "40%"}
```

Forms: `word:N` (negatives count from the end), `phrase:<substring>`
(substring match against TTS word text; Chinese TTS often merges characters
into one word — match any part), `end`, `NN%`, or a number = literal seconds.
With no word timings (e.g. OpenAI TTS), anchors silently fall back to defaults.

The `collage` style adds halftone + torn paper cards + stop-motion (hold/jitter/grain/flicker); see `styles/collage.md`.

## Providers — adding a backend

- **TTS**: subclass `vox/tts/base.py::TTSProvider`, implement
  `synthesize_segment`, register in `vox/tts/__init__.py`.
- **Motion**: subclass `vox/motion/base.py::MotionProvider`, implement
  `render(MotionRequest) -> Path`, set `needs_still` (does the pipeline
  pre-render a flat PNG first?), register in `vox/motion/__init__.py`.
  `MotionRequest.words` carries the per-scene TTS word timings.
- **Image**: see `vox/imagegen.py`.

## Conventions

- Output goes only under `build/<slug>/`. Never put secrets in scenes/styles;
  `.env` is gitignored.
- Motion providers must honor `req.duration` and mux `req.audio`.
- Styles are markdown with YAML frontmatter (`styles/*.md`) merged over
  defaults in `vox/style.py`; the markdown body is the LLM style guide.
- `python -m vox distill <url>` turns a reference video into a new style file.

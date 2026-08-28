import re
import shutil
import yaml
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from . import config, llm, prompts, tts, cards, charts, video, imagegen, subtitles, bgm as bgm_mod, layers, style as style_mod, verify
from . import motion as motion_pkg
from .motion.base import MotionRequest


def slugify(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[^\w\s一-鿿-]", "", s)
    s = re.sub(r"[\s_]+", "-", s)
    return s[:60] or "topic"


def dimensions(aspect: str) -> tuple[int, int]:
    if aspect == "9:16":
        return 1080, 1920
    return config.WIDTH, config.HEIGHT


def generate_materials(topic: str, style=None) -> dict:
    prompt = prompts.MATERIALS_PROMPT.format(topic=topic)
    system = prompts.MATERIALS_SYSTEM
    if style is not None:
        system = system + "\n\n## 当前视频风格\n" + style.markdown
    raw = llm.chat(prompt, system=system)
    return llm.extract_json(raw)


def generate_script(title: str, aspect: str, materials: dict, style=None) -> dict:
    prompt = prompts.SCRIPT_PROMPT.format(
        title=title, aspect=aspect,
        materials=yaml.safe_dump(materials, allow_unicode=True))
    system = prompts.SCRIPT_SYSTEM
    if style is not None:
        system = system + "\n\n## 当前视频风格\n" + style.markdown
        if style.image_mood:
            prompt += ("\n\n为 image_prompt 字段生成英文提示词时，请遵循以下画面基调：\n"
                       + style.image_mood.strip())
    raw = llm.chat(prompt, system=system)
    return llm.extract_json(raw)


def build_project(topic: str, aspect: str = "16:9", yes: bool = False,
                  style_name: str = "vox") -> Path:
    s = style_mod.load_style(style_name)
    slug = slugify(topic)
    proj_dir = config.BUILD_DIR / slug
    proj_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/3] 研究选题：{topic}  [style: {s.display_name}]")
    materials = generate_materials(topic, style=s)
    mat_path = proj_dir / "materials.yaml"
    mat_path.write_text(
        yaml.safe_dump(materials, allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    print(f"      物料已写入 {mat_path}")

    print("[2/3] 生成分镜脚本")
    title = materials.get("core_question") or topic
    script = generate_script(title, aspect, materials, style=s)
    script.setdefault("title", title)
    script["aspect"] = aspect
    script["topic"] = topic
    script["style"] = s.name
    script_path = proj_dir / "script.yaml"
    script_path.write_text(
        yaml.safe_dump(script, allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    print(f"      脚本已写入 {script_path}")

    if not yes:
        print("\n" + "=" * 60)
        print("  请检查/编辑脚本（旁白、画面、数据、image_prompt）：")
        print(f"    {script_path}")
        print("  确认后运行：")
        print(f"    python -m vox build {script_path}")
        print("=" * 60)
    return script_path


def _overlay_caption(img: Image.Image, text: str, style=None) -> Image.Image:
    """Vox-style lower-third caption over a generated photo."""
    c = style.colors
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    band_h = int(h * 0.22)
    od.rectangle([0, h - band_h, w, h], fill=(c["ink"][0], c["ink"][1], c["ink"][2], 200))
    od.rectangle([0, h - band_h, w, h - band_h + 10],
                 fill=c["accent"] + (255,))
    f = cards._font(int(w * 0.040), bold=True, style=style)
    lines = cards._wrap(od, text, f, int(w * 0.88))
    y = h - band_h + int(band_h * 0.20)
    for line in lines:
        od.text((w * 0.06, y), line, font=f, fill=(255, 255, 255, 255))
        bbox = f.getbbox(line)
        y += (bbox[3] - bbox[1]) + 12
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    src_ratio = img.width / img.height
    dst_ratio = w / h
    if src_ratio > dst_ratio:
        new_h = h
        new_w = int(h * src_ratio)
    else:
        new_w = w
        new_h = int(w / src_ratio)
    img = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - w) // 2
    top = (new_h - h) // 2
    return img.crop((left, top, left + w, top + h))


def render_scene_image(scene: dict, idx: int, assets_dir: Path,
                       w: int, h: int, ratio: str = "16:9",
                       style=None) -> Path:
    visual = scene.get("visual", "text")
    on_screen = scene.get("on_screen", "")
    img_path = assets_dir / f"scene_{idx:02d}.png"

    if visual == "title":
        img = cards.title_card(on_screen, scene.get("subtitle", ""), w, h, style=style)
    elif visual == "text":
        img = cards.text_card(on_screen, w, h, style=style)
    elif visual == "bullets":
        img = cards.bullets_card(on_screen, scene.get("bullets", []), w, h, style=style)
    elif visual == "outro":
        img = cards.outro_card(on_screen, w, h, style=style)
    elif visual == "chart":
        charts.render_chart(
            scene.get("chart_type", "bar"),
            scene.get("data", []),
            on_screen, img_path, w, h, style=style,
        )
        return img_path
    elif visual == "image":
        raw_path = assets_dir / f"scene_{idx:02d}_raw.png"
        prompt = scene.get("image_prompt") or scene.get("image_query") or on_screen
        if style and style.image_mood and prompt:
            prompt = prompt + " " + style.image_mood.strip().replace("\n", " ")
        try:
            print(f"        🎨  AI 生图: {prompt[:60]}...")
            imagegen.generate(prompt, raw_path, ratio=ratio)
            img = Image.open(raw_path).convert("RGB")
            img = _fit_cover(img, w, h)
            img = _overlay_caption(img, on_screen, style=style)
        except Exception as e:
            print(f"        ⚠️  生图失败，回退占位卡：{e}")
            img = cards.placeholder_image(prompt, w, h, style=style)
    else:
        img = cards.text_card(on_screen, w, h, style=style)

    cards.save(img, img_path)
    return img_path


def build_video(script_path: Path, bgm_path: str | None = None,
                burn_subs: bool = True, synth_bgm: bool = False,
                style_name: str | None = None) -> Path:
    script = yaml.safe_load(script_path.read_text(encoding="utf-8"))
    proj_dir = script_path.parent
    assets_dir = proj_dir / "assets"
    clips_dir = proj_dir / "clips"
    s = style_mod.load_style(style_name or script.get("style") or "vox")
    w, h = dimensions(script.get("aspect", "16:9"))
    fps = config.FPS
    scenes = script["scenes"]
    print(f"[build] {len(scenes)} 个场景，{w}x{h}，风格：{s.display_name}")
    assets_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    # Procedural BGM if requested and no explicit path.
    if synth_bgm and not bgm_path:
        bgm_path = str(proj_dir / "bgm.mp3")
        if not Path(bgm_path).exists():
            print(f"      🎵  程序化生成 BGM → {bgm_path}")
            bgm_mod.generate(Path(bgm_path), duration=240,
                             volume=config.BGM_VOLUME)

    clip_paths: list[Path] = []
    all_words: list[tuple[float, float, str]] = []
    scene_starts: list[float] = []
    transition = s.motion.get("transition_dur", config.TRANSITION_DUR)

    cursor = 0.0
    for i, scene in enumerate(scenes):
        scene_starts.append(cursor)
        is_layered = (scene.get("visual") == "layered"
                      or scene.get("layers")
                      or scene.get("background", {}).get("type") == "image"
                      or scene.get("image_prompt"))
        label = "layered" if is_layered else scene.get("visual", "text")
        print(f"  [{i+1}/{len(scenes)}] {label} — "
              f"{scene.get('on_screen','')[:30]}")

        narration = scene.get("narration", "").strip()
        mp3 = assets_dir / f"scene_{i:02d}.mp3"
        words_path = assets_dir / f"scene_{i:02d}.words.json"
        if narration:
            import hashlib
            tts_key = hashlib.sha256(
                f"{config.TTS_PROVIDER}|{config.TTS_VOICE}|{config.TTS_RATE}|{narration}"
                .encode("utf-8")).hexdigest()[:16]
            key_path = assets_dir / f"scene_{i:02d}.ttshash"
            cached_key = key_path.read_text().strip() if key_path.exists() else ""
            if mp3.exists() and words_path.exists():
                import json
                if cached_key == tts_key:
                    data = json.loads(words_path.read_text())
                    result_words = [tts.Word(**w) for w in data]
                    print(f"        ♻️  复用配音缓存")
                elif not cached_key:
                    # Cache predates keying — trust it once, backfill the key.
                    data = json.loads(words_path.read_text())
                    result_words = [tts.Word(**w) for w in data]
                    key_path.write_text(tts_key)
                    print(f"        ♻️  复用配音缓存")
                else:
                    print(f"        🔁  旁白已变更，重新配音")
                    result = tts.synthesize(narration, mp3)
                    result_words = result.words
                    words_path.write_text(json.dumps(
                        [{"text": w.text, "start": w.start, "duration": w.duration}
                         for w in result_words], ensure_ascii=False))
                    key_path.write_text(tts_key)
                    stale_clip = clips_dir / f"scene_{i:02d}.mp4"
                    stale_clip.unlink(missing_ok=True)
            else:
                result = tts.synthesize(narration, mp3)
                result_words = result.words
                import json
                words_path.write_text(json.dumps(
                    [{"text": w.text, "start": w.start, "duration": w.duration}
                     for w in result_words], ensure_ascii=False))
                key_path.write_text(tts_key)
            audio_dur = tts.duration(mp3)
            dur = audio_dur + 0.4
            for word in result_words:
                all_words.append(
                    (cursor + word.start, cursor + word.end, word.text)
                )
        else:
            mp3 = None
            dur = 3.0
            result_words = []

        clip = clips_dir / f"scene_{i:02d}.mp4"
        if not clip.exists():
            provider_name = motion_pkg.resolve_provider_name(scene)
            prov = motion_pkg.get_provider(provider_name)

            if getattr(prov, "needs_still", True):
                png = render_scene_image(scene, i, assets_dir, w, h, style=s)
                raw_bg = None
            else:
                png = None
                raw_bg = assets_dir / f"scene_{i:02d}_raw.png"

            req = MotionRequest(
                scene=scene, image=png, audio=mp3, out=clip,
                duration=dur, w=w, h=h, fps=fps,
                ratio=script.get("aspect", "16:9"), style=s,
                raw_image_path=raw_bg, words=result_words,
            )
            prov.render(req)
        else:
            print(f"        ♻️  复用视频片段")
        clip_paths.append(clip)

        # Advance by (dur - transition): xfade overlaps scenes by `transition`.
        cursor += dur - transition

    # Subtitles
    srt_path = proj_dir / "subs.srt"
    if burn_subs:
        cues = subtitles.group_cues(
            [tts.Word(text=t, start=s, duration=e - s) for s, e, t in all_words]
        )
        if cues:
            subtitles.write_srt(cues, srt_path)
            print(f"      字幕：{len(cues)} 条 → {srt_path.name}")
        else:
            print("      字幕：无（未获取到 word boundary），跳过烧录")
            srt_path = None
    else:
        srt_path = None

    # BGM
    bgm = None
    bgm_vol = config.BGM_VOLUME
    if bgm_path:
        bgm = Path(bgm_path)
    elif config.BGM_PATH:
        bgm = Path(config.BGM_PATH)
    if bgm and not bgm.exists():
        print(f"      ⚠️  BGM 文件不存在，跳过：{bgm}")
        bgm = None

    final = proj_dir / "final.mp4"
    print(f"[build] 合成（转场 {transition}s {s.motion.get('transition')}，BGM：{'有' if bgm else '无'}，字幕烧录）…")
    video.concat_with_transitions(
        clip_paths, final,
        transition=transition,
        transition_type=s.motion.get("transition", "xfade"),
        bgm=bgm, bgm_volume=bgm_vol,
        subtitles=srt_path,
        subtitle_style=s.subtitles,
        w=w, h=h, fps=fps,
    )
    print(f"[done] {final}")
    try:
        problems = verify.verify_video(final, script_path=script_path)
        verify.print_report(final, problems)
    except Exception as e:
        print(f"[verify] 跳过：{e}")
    return final

# sky_video_process — 低成本视频生产管线

> 一条命令把选题变成成片：LLM 研究/脚本 → TTS 配音 → 分层/Ken Burns/AI 图生视频 → 字幕转场合成。内置 Vox 式解说风格、手绘 sketch、纸拼贴 collage 等视觉风格。

五阶段流水线：
1. **需求输入**：用户输入选题/要点
2. **基础物料生成**：LLM 输出大纲、关键事实、数据点、视觉建议
3. **脚本生成**：分镜脚本（旁白 + 屏幕文字 + 画面类型），输出到文件等待人工编辑/确认
4. **视频生成**：edge-tts 配音 + Pillow/matplotlib/AI 生图 生成画面 + ffmpeg 合成
   - **转场**：场景间 xfade 转场（淡入黑、左右滑动）
   - **BGM**：支持外部 mp3 混入，或 `vox/bgm.py` 用 ffmpeg 程序化生成氛围 pad
   - **字幕**：从 edge-tts 的 WordBoundary 时间戳生成 SRT 并烧录
   - **AI 画面**：`image` 场景由 LLM 写英文 prompt，调用任意 OpenAI 兼容的图像 API（默认 SiliconFlow FLUX.1-schnell，约 ¥0.02/张）

## 低成本策略

| 环节 | 选择 | 原因 |
|------|------|------|
| LLM | Claude Haiku 4.5（默认）/ 任何 OpenAI 兼容端点 | 最便宜；可换 Ollama/DeepSeek |
| TTS | edge-tts（默认，免费带字级时间戳）/ OpenAI 兼容接口 | provider 可换 |
| 画面 | Pillow 标题卡 + matplotlib 图表 + AI 生图（仅图片场景） | 不用 AI 视频生成 |
| 图像 | FLUX.1-schnell（SiliconFlow/本地 A1111） | 便宜/可本地 |
| BGM | ffmpeg 程序化 pad 或免费 CC0 素材 | 免版权费 |
| 合成 | ffmpeg（xfade/acrossfade/amix/subtitles） | 无 moviepy 重依赖 |

## 使用

```bash
cp .env.example .env       # 填 ANTHROPIC_API_KEY 和（可选）VOX_IMAGE_API_KEY
pip install -r requirements.txt

# 阶段 1-3：研究 + 物料 + 脚本，暂停等人工编辑
python -m vox new "为什么城市里的麻雀越来越少"

# 编辑 build/<topic>/script.yaml，确认后：

# （可选）生成程序化 BGM
python -c "from vox.bgm import generate; from pathlib import Path; \
           generate(Path('build/<topic>/bgm.mp3'), duration=200)"

# 阶段 4-5：配音 + 画面 + 合成（带转场/BGM/字幕）
python -m vox build build/<topic>/script.yaml --bgm build/<topic>/bgm.mp3
```

## script.yaml 场景字段

```yaml
scenes:
  - visual: title|text|bullets|chart|image|outro
    narration: "旁白文字"
    on_screen: "屏幕大字 / 图片下方 caption"
    bullets: [...]             # bullets 类型
    chart_type: bar|line|pie   # chart 类型
    data: [{label, value}]
    image_query: "中文关键词"  # image 类型
    image_prompt: "英文 50-80 词生图提示词（由 LLM 生成，可人工改）"
```

`image` 场景会自动：cover 裁切到视频比例 → 加暗色 lower-third caption（Vox 风格）→ 缓慢推近。生图失败时回退为占位卡，不阻塞整条管线。

## 关闭功能

- 不烧字幕：`--no-subs`
- 不要 BGM：不传 `--bgm`，保持 `VOX_BGM_PATH` 为空
- 不用 AI 生图：`VOX_IMAGE_PROVIDER=none`
- 竖版：`python -m vox new "..." --aspect 9:16`

## TTS 切换

TTS 用 provider 模式（见 [vox/tts/](vox/tts/)），通过 `VOX_TTS_PROVIDER` 切换：

```bash
# 默认：edge-tts，免费、中文效果好、带字级时间戳
VOX_TTS_PROVIDER=edge
VOX_TTS_VOICE=zh-CN-YunxiNeural

# OpenAI 兼容：SiliconFlow CosyVoice、OpenAI tts-1、DashScope 兼容层等
VOX_TTS_PROVIDER=openai
VOX_TTS_BASE_URL=https://api.openai.com/v1
VOX_TTS_API_KEY=sk-...
VOX_TTS_MODEL=tts-1
VOX_TTS_VOICE=alloy
```

加新 provider：在 `vox/tts/` 下建一个文件，继承 `TTSProvider` 实现 `synthesize_segment(text) -> (bytes, list[Word])`，然后在 `vox/tts/__init__.py` 的 `PROVIDERS` 里注册即可。基础类自动处理分句、重试、ffmpeg 拼接和字级时间轴拼接。

## Motion 切换

Motion 阶段也用 provider 模式（见 [vox/motion/](vox/motion/)），通过 `VOX_MOTION_PROVIDER` 切换，或在 `script.yaml` 的某个场景里用 `motion_provider` 字段单独覆盖：

```bash
# 默认：ffmpeg zoompan Ken Burns（免费、无网络）
VOX_MOTION_PROVIDER=kenburns

# 火山方舟 Doubao-Seedance（异步 submit/poll）
VOX_MOTION_PROVIDER=seedance
VOX_SEEDANCE_API_KEY=...
VOX_SEEDANCE_MODEL=doubao-seedance-1-0-pro-250528

# Gemini Omni Flash（同步 Interactions API，需 pip install google-genai）
VOX_MOTION_PROVIDER=gemini
GEMINI_API_KEY=...

# 通用：任何 OpenAI 风格的异步 submit/poll 端点（Kling 等，视平台支持）
VOX_MOTION_PROVIDER=i2v
VOX_VIDEO_API_KEY=sk-...
VOX_VIDEO_BASE_URL=https://api.example.com/v1
VOX_VIDEO_MODEL=...
VOX_VIDEO_CLIP_DUR=5
```

`layered` provider（Pillow 关键帧合成器）会在场景声明 `layers`、`background` 或 `image_prompt` 时自动选用，不需要手动指定。`seedance`/`gemini`/`i2v` 都是图生视频：管线先用 Agnes/FLUX 等生成静态画面，再交给 AI 模型做成动态片段，最后混入旁白并裁切到场景时长。

`script.yaml` 场景可选字段：

```yaml
motion_provider: seedance  # 覆盖全局；kenburns|layered|i2v|seedance|gemini
camera_move: push_in       # 图生视频/kenburns: static|push_in|pull_out|pan|tilt|parallax
motion_prompt: "..."       # 覆盖自动生成的 motion prompt
element_motion: "..."      # 补充元素运动描述
```

加新 motion backend：在 `vox/motion/` 下建文件，继承 `MotionProvider` 实现 `render(MotionRequest) -> Path`，设置 `needs_still`（是否需要管线先生成静态 PNG），然后在 `vox/motion/__init__.py` 的 `PROVIDERS` 注册。

### 语音驱动时序

`layered` 场景里每个图层的入场时间（`at`）默认是字面秒数。当 TTS provider 返回逐词时间戳时（edge-tts 默认支持；OpenAI 兼容 TTS 不支持），`at` 还可以写成词位/短语锚点，让画面元素精确卡在配音的某个词上：

```yaml
layers:
  - {type: kicker, text: "城市观察", at: "word:0"}        # 第 1 个词开始
  - {type: stat,   text: "68%",     at: "phrase:百分之"} # 首个含"百分之"的词
  - {type: body,   text: "…消失了", at: "word:-1"}       # 最后一个词
  - {type: title,  text: "转折",    at: "40%"}           # 场景时长的 40%
  - {type: source, text: "来源",    at: 1.1}             # 数字仍是字面秒数
```

锚点形式：`word:N`（支持负数，`-1` 为最后一个词）、`phrase:子串`（子串包含匹配，中文 TTS 常把多个字合成一个词，用其中任一部分即可命中）、`end`、`NN%`。无逐词时间戳时这些写法自动退回解析时的默认秒数，不会报错。场景总时长仍由配音时长加固定尾韵决定（见 `pipeline.py` 中 `audio_dur + 0.4`）。



## 风格（styles）

视觉风格抽成了 markdown 文件，放在 [`styles/`](styles/)。每个文件是 YAML frontmatter（驱动渲染）+ markdown 正文（给 LLM 当风格指导）。

内置两种：

- **vox**：暖米白、橙色点缀、数据驱动、快节奏交叉淡化（默认）
- **cinematic**：深色蓝黑、暖金点缀、衬线感、慢节奏黑场淡化、更深的 Ken Burns

用法：

```bash
# 新建项目时指定风格（会写进 script.yaml 的 style 字段，并影响 LLM 文案/画面提示词）
python -m vox new "为什么城市里的麻雀越来越少" --style cinematic

# 渲染时切换/覆盖风格
python -m vox build build/<topic>/script.yaml --style cinematic

# 列出所有风格
python -m vox styles
```

一个 style 文件控制：调色板、字号比例、图层垂直分区、卡片样式（顶条/项目符号/结尾条）、图表主题（matplotlib）、分层照片场景（暗化度/Ken Burns 幅度/淡入时长）、字幕样式、转场类型与时长、AI 画面提示词基调（自动拼到 `image_prompt`）。加新风格只需在 `styles/` 下复制一份 md 改 frontmatter，无需改代码。


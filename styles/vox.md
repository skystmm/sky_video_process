---
name: vox
display_name: Vox
description: 温暖、数据驱动、解释型新闻视频。大字+橙色点缀+照片数据时刻。

# ── 调色板（RGB 0-255 或 #hex）──────────────────────────
palette:
  bg:        [250, 245, 235]   # 暖米白卡片底
  bg2:       [240, 232, 218]   # 渐变次色
  ink:       [20, 20, 28]      # 近黑正文
  accent:    [255, 107, 53]    # Vox 橙
  accent2:   [47, 79, 79]      # 深青辅色
  muted:     [110, 110, 120]   # 次要文字
  highlight: [255, 230, 109]   # 高亮黄
  on_photo:  [245, 245, 245]   # 照片上的白字

# ── 字体（留空走自动 CJK 探测）─────────────────────────
fonts:
  regular: ""
  bold: ""
  family_hint: "Hiragino Sans GB, PingFang SC, Source Han Sans, sans-serif"

# ── 字号相对画面宽度的比例 ─────────────────────────────
type_scale:
  kicker: 0.024
  title:  0.060
  body:   0.030
  stat:   0.16
  stat_with_body: 0.13
  source: 0.018
  bullets: 0.030
  chart_title: 0.034

# ── 图层垂直分区（0..1 比例）──────────────────────────
zones:
  kicker: 0.10
  title:  0.26
  stat:   0.50
  stat_no_title: 0.40
  body:   0.80
  source: 0.93
  left_margin: 0.08

# ── 卡片样式 ──────────────────────────────────────────
cards:
  top_bar_height: 12
  title_align: left
  quote_mark: true
  bullets_style: numbered_chip   # numbered_chip | dash | plain
  outro_band: dark

# ── 图表样式（matplotlib）──────────────────────────────
charts:
  bg: "#faf5eb"
  ink: "#14141c"
  accent: "#ff6b35"
  series:
    - "#ff6b35"
    - "#2f4f4f"
    - "#f0a500"
    - "#5b8c85"
    - "#9b5de5"
    - "#00bbf9"
  grid: true
  label_size: 14

# ── 分层照片场景 ──────────────────────────────────────
layered:
  scrim_darken: 0.45
  ken_burns_end: 1.08
  top_hairline: true
  fade_in: 0.35
  stat_label_dash: true

# ── 字幕（libass force_style 片段）────────────────────
subtitles:
  font_name: "Hiragino Sans GB"
  font_size: 22
  primary_colour: "&H00FFFFFF"
  outline_colour: "&H0014141C"
  outline: 2
  margin_v: 50
  bold: 1

# ── 转场 / 节奏 ──────────────────────────────────────
motion:
  transition: xfade      # xfade | fadeblack | slideleft | none
  transition_dur: 0.4
  still_motion: zoom_in  # zoom_in | zoom_out | static
  chart_motion: static

# ── AI 画面提示词基调（拼到 image_prompt 后）──────────
image_mood: |
  warm natural light, documentary photojournalism style, candid,
  high detail, muted warm color grade, no text, no watermark, no close faces.
---

# Vox 风格

## 气质
解释型新闻：把复杂议题讲清楚。语气好奇、克制、有观点但不煽动。
视觉上**数据即主角**——每隔一两分钟给一个"数据时刻"（巨型数字+照片背景）。

## 画面语言
- 暖米白底卡片，近黑正文，橙色作为唯一强调色（数字、下划线、顶条）。
- 标题左对齐，粗体，大字号；kicker 是小写字眼+橙色短杠。
- 照片场景压暗 45%，白色大字压在上面；数字巨大居中，橙色小标签在下。
- 图表用同一橙色画主序列，其余用低饱和辅色；网格淡。

## 节奏
- 每场 8-20 秒；旁白一句一个观点。
- 转场用快速交叉淡化（0.4s），不要花哨滑屏。
- 每 2-3 场插入一个"数据时刻"分层镜头。

## 适合
人口、经济、政策解释、历史趋势、科学概念、城市/地理议题。

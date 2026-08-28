---
name: sketch
display_name: Sketch
description: vox 解释型骨架 + 手绘铅笔/水彩插画背景，米白纸张底、橙色强调，温暖手作感。

palette:
  bg:        [251, 246, 235]
  bg2:       [238, 228, 208]
  ink:       [38, 34, 30]
  accent:    [224, 94, 42]
  accent2:   [64, 96, 96]
  muted:     [120, 112, 100]
  highlight: [245, 210, 90]
  on_photo:  [251, 246, 235]

fonts:
  regular: ""
  bold: ""
  family_hint: "Hiragino Sans GB, PingFang SC, Source Han Sans, sans-serif"

type_scale:
  kicker: 0.026
  title:  0.062
  body:   0.032
  stat:   0.18
  stat_with_body: 0.14
  source: 0.018
  bullets: 0.032
  chart_title: 0.034

zones:
  kicker: 0.10
  title:  0.24
  stat:   0.46
  stat_no_title: 0.40
  body:   0.80
  source: 0.93
  left_margin: 0.08

cards:
  top_bar_height: 10
  title_align: left
  quote_mark: true
  bullets_style: numbered_chip
  outro_band: light

charts:
  bg: "#fbf6eb"
  ink: "#26221e"
  accent: "#e05e2a"
  series:
    - "#e05e2a"
    - "#406060"
    - "#d8a528"
    - "#7a9e7e"
  grid: true
  label_size: 14

layered:
  scrim_darken: 0.28
  ken_burns_end: 1.06
  top_hairline: false
  fade_in: 0.4
  stat_label_dash: true

subtitles:
  font_name: "Hiragino Sans GB"
  font_size: 22
  primary_colour: "&H00FFFFFF"
  outline_colour: "&H0026221E"
  outline: 2
  margin_v: 70
  bold: 1

motion:
  transition: xfade
  transition_dur: 0.4
  still_motion: zoom_in
  chart_motion: static

image_mood: |
  hand-drawn pencil sketch with loose watercolor wash, sketchbook paper texture,
  warm cream background, soft ink outlines, hand-lettered arrows and annotations,
  editorial illustration style, gentle orange and teal accent watercolor, slight
  paper grain, charming and explanatory, no photographs, no 3D render, no text,
  no watermark.
---

# Sketch 手绘风格

## 气质
保留 vox 的解释型骨架（大字标题、数据时刻、橙色强调），但把照片换成**手绘铅笔+水彩**插画：速写本纸张底、松弛的墨线、淡淡的橙/青水彩、手写箭头标注。温暖、手作、像白板讲解视频。

## 画面语言
- AI 背景一律是手绘 editorial 插画，不要照片/3D。
- 压暗只到 0.28，让纸纹和线条透出来；大字用米白色压在插画留白处。
- 标题左对齐粗体；kicker 带橙色短杠。
- 图表沿用橙色主序列，matplotlib 输出本身不手绘，但配纸色底与整体协调。

## 节奏
- 每场一句观点，转场快交叉淡化（0.4s）。
- Ken Burns 幅度收小（1.06），模仿镜头扫过手绘图的感觉。

## 适合
项目介绍、产品讲解、概念科普、教程类社媒视频。

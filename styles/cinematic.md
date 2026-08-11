---
name: cinematic
display_name: Cinematic Dark
description: 深色电影感纪录片风格。冷色调、大留白、衬线感标题、慢速 Ken Burns。

palette:
  bg:        [14, 16, 22]     # 近黑蓝
  bg2:       [28, 32, 44]     # 深蓝灰
  ink:       [228, 228, 232]  # 柔白
  accent:    [212, 175, 110]  # 暖金
  accent2:   [90, 130, 170]   # 钢蓝
  muted:     [150, 152, 162]
  highlight: [212, 175, 110]
  on_photo:  [235, 235, 238]

fonts:
  regular: ""
  bold: ""
  family_hint: "Georgia, 'Times New Roman', 'Songti SC', serif"

type_scale:
  kicker: 0.020
  title:  0.058
  body:   0.028
  stat:   0.18
  stat_with_body: 0.14
  source: 0.017
  bullets: 0.028
  chart_title: 0.032

zones:
  kicker: 0.12
  title:  0.30
  stat:   0.50
  stat_no_title: 0.42
  body:   0.80
  source: 0.92
  left_margin: 0.10

cards:
  top_bar_height: 0
  title_align: center
  quote_mark: false
  bullets_style: dash
  outro_band: solid

charts:
  bg: "#0e1016"
  ink: "#e4e4e8"
  accent: "#d4af6e"
  series:
    - "#d4af6e"
    - "#5a82aa"
    - "#8aa68c"
    - "#b07a8a"
    - "#7c8cad"
    - "#c9a87a"
  grid: false
  label_size: 13

layered:
  scrim_darken: 0.60
  ken_burns_end: 1.12
  top_hairline: false
  fade_in: 0.55
  stat_label_dash: false

subtitles:
  font_name: "Georgia"
  font_size: 24
  primary_colour: "&H00EAEAEE"
  outline_colour: "&H00000000"
  outline: 0
  margin_v: 60
  bold: 0

motion:
  transition: fadeblack
  transition_dur: 0.7
  still_motion: zoom_in
  chart_motion: static

image_mood: |
  cinematic anamorphic frame, shallow depth of field, soft directional light,
  desaturated cool teal-and-orange grade, film grain, moody, no text, no watermark.
---

# Cinematic Dark 风格

## 气质
慢节奏、电影感、沉思型。像短篇纪录片或剧集片头：深色画面、金色点缀、
衬线标题、长停顿。数据出现时像字幕卡，而不是新闻播报。

## 画面语言
- 深色卡（近黑蓝），柔白字，唯一强调色是暖金。
- 标题居中或左下，字间距稍宽，无顶部色条。
- 照片压暗 60%，Ken Burns 推得更慢更深（1.12）。
- 图表去网格、用金线，其他序列低饱和。
- 项目符号用短破折号，不要数字色块。

## 节奏
- 转场用 0.7s 黑场淡化（不是交叉淡化）。
- 图层淡入更慢（0.55s），给"呼吸感"。
- 每场可略长（12-25 秒），旁白句子之间留空气。

## 适合
人物故事、历史、文化、自然、慢调查、品牌片、艺术题材。
不适合快节奏数据新闻——那是 Vox 风格的活。

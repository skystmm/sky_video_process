---
name: collage
display_name: Collage
description: 半调纸拼贴 B-roll：纯色纸面 + halftone 黑白照片剪贴 + 彩色卡纸，stop-motion 逐件组装。

# ── 调色板 ────────────────────────────────────────────
palette:
  bg:        [238, 228, 206]   # 暖纸色
  bg2:       [224, 212, 188]   # 纸面次色
  ink:       [20, 18, 16]      # 印刷黑
  accent:    [214, 45, 32]     # 剪纸红
  accent2:   [240, 180, 30]    # 卡纸黄
  muted:     [90, 84, 74]      # 灰字
  highlight: [40, 90, 160]     # 卡纸蓝
  on_photo:  [20, 18, 16]      # 照片上用黑字（纸拼贴不压白）

fonts:
  regular: ""
  bold: ""
  family_hint: "Hiragino Sans GB, PingFang SC, Source Han Sans, sans-serif"

type_scale:
  kicker: 0.026
  title:  0.066
  body:   0.032
  stat:   0.18
  stat_with_body: 0.14
  source: 0.018
  bullets: 0.032
  chart_title: 0.034

zones:
  kicker: 0.09
  title:  0.24
  stat:   0.48
  stat_no_title: 0.40
  body:   0.80
  source: 0.93
  left_margin: 0.09

cards:
  top_bar_height: 0
  title_align: left
  quote_mark: false
  bullets_style: dash
  outro_band: light

charts:
  bg: "#eee4ce"
  ink: "#141210"
  accent: "#d62d20"
  series:
    - "#d62d20"
    - "#f0b41e"
    - "#285aa0"
    - "#2e7d52"
  grid: false
  label_size: 14

# ── 分层照片场景：halftone + stop-motion ──────────────
layered:
  scrim_darken: 0.0              # 纸面不压暗；halftone 已足够平
  ken_burns_end: 1.0             # stop-motion 不推镜
  top_hairline: false
  fade_in: 0.15                  # 短入场，靠卡位而非慢淡
  stat_label_dash: false
  halftone_bg: true              # AI 背景照转黑白网点
  halftone_dot: 4
  stop_motion:
    hold: 2                      # 拍二（24fps 下约 12 更新/秒）
    jitter: 2.5                  # 每步像素抖动
    grain: 12                    # 纸面颗粒强度
    flicker: 0.02

subtitles:
  font_name: "Hiragino Sans GB"
  font_size: 22
  primary_colour: "&H00141210"
  outline_colour: "&H00EEE4CE"
  outline: 2
  margin_v: 50
  bold: 1

motion:
  transition: fade               # 定格剪辑感：硬切/快淡
  transition_dur: 0.18
  still_motion: static
  chart_motion: static

image_mood: |
  high contrast black and white documentary photo, plain flat background,
  strong silhouette, newsprint halftone friendly, no text, no watermark,
  isolated subject on solid color.
---

# Collage 纸拼贴风格

## 气质
编辑风 B-roll：纯色纸面色场 + 黑白 halftone 照片剪贴 + 一两块彩色卡纸点缀。
元素**逐件滑入、卡位、组装**（stop-motion 拍二质感），不是淡入或慢推镜。

## 画面语言
- 背景 AI 照自动转黑白网点（halftone），贴在暖纸色上。
- 文字直接压在纸面上（黑字），不用半透明压暗条。
- 重点信息用彩色卡纸（红/黄/蓝）衬底，边缘是手撕 rough cut。
- 配色克制：一张画面最多一个强色点缀。

## 节奏
- 每步 hold 2 帧（约 12 更新/秒），带轻微像素抖动和纸面颗粒。
- 转场用快淡（0.18s）或硬切，营造定格剪辑感。
- 图层入场靠位置卡位（rise/pop），时长 0.15-0.4s，不要长淡入。

## 适合
观点金句、数据 B-roll、隐喻镜头、社媒短视频（9:16）。

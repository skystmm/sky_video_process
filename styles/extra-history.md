---
name: extra-history
display_name: Extra History (2D 动画叙事)
description: Extra History 风格——粗描边 2D 动画、Q 版人物、厚涂天空、卡通地图与戏剧性色块，适合历史叙事。

palette:
  bg:        [242, 232, 209]   # 羊皮纸暖黄
  bg2:       [214, 196, 160]   # 暗羊皮
  ink:       [38, 30, 28]      # 近黑棕（描边色）
  accent:    [196, 52, 42]     # 罗马红
  accent2:   [64, 132, 176]    # 地中海蓝
  muted:     [122, 104, 84]
  highlight: [242, 200, 76]    # 金
  on_photo:  [252, 249, 240]   # 暖白

fonts:
  regular: ""
  bold: ""
  family_hint: "'Hiragino Sans GB', 'PingFang SC', sans-serif"

type_scale:
  kicker: 0.024
  title:  0.062
  body:   0.028
  stat:   0.15
  stat_with_body: 0.12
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
  left_margin: 0.09

cards:
  top_bar_height: 0
  title_align: center
  quote_mark: false
  bullets_style: dash
  outro_band: solid

charts:
  bg: "#f2e8d1"
  ink: "#261e1c"
  accent: "#c4342a"
  series:
    - "#c4342a"
    - "#4084b0"
    - "#f2c84c"
    - "#6b9e6b"
    - "#8a5a9e"
    - "#d98a3d"
  grid: true
  label_size: 14

layered:
  scrim_darken: 0.40
  ken_burns_end: 1.06
  top_hairline: false
  fade_in: 0.30
  stat_label_dash: false

subtitles:
  font_name: "Hiragino Sans GB"
  font_size: 24
  primary_colour: "&H00FCF9F0"
  outline_colour: "&H00261E1C"
  outline: 3
  margin_v: 56
  bold: 1

motion:
  transition: fade
  transition_dur: 0.35
  still_motion: zoom_in
  chart_motion: static

image_mood: |
  2D cel-shaded animation in the style of Extra History, bold black outline
  strokes around all shapes, chibi-proportion characters with big heads and
  simple dot eyes, painterly soft-gradient skies (warm sunset pinks/oranges or
  pale blue), flat cel shading with 1-2 tone bands, saturated Roman-red and
  gold accents, hand-drawn cartoon maps with 3D beveled territories, parchment
  texture for UI cards, storybook illustration, no photorealism, no text,
  no watermark.
---

# Extra History 风格

## 气质
历史叙事动画：用 Q 版人物把严肃历史演成"有人物的故事"。情绪夸张但不轻浮——
愤怒、嘲讽、悲壮都通过表情和戏剧性色块传达。画面是手作感的 2D 动画，不是写实照片。

## 画面语言
- **粗黑描边**：所有形状（人物、建筑、地图、云）都有清晰的深色描边，这是最识别的特征。
- **厚涂天空**：夕阳用粉-橙-黄的柔和渐变；白天是淡蓝+大块卡通云。
- **色块戏剧化**：愤怒/战斗场景切到高饱和红/橙底色+飞溅墨迹；平静场景用暖黄羊皮纸。
- **卡通地图**：领土用鲜艳纯色块填充，带斜面"3D"厚边，海洋是柔和蓝灰。
- **Q 版人物**：2-3 头身，大头、白点眼、夸张表情；服装颜色区分阵营（罗马红、贵族紫等）。
- **无照片、无精细纹理**：所有东西都是"画出来的"。
- 文字出现场景少；标题用居中大字，配羊皮纸底或云底。

## 节奏
- 快切：镜头 2-6 秒一切，靠画面切换而非转场特效。
- 转场用快速淡入淡出（0.35s），不要滑动/花哨 xfade。
- 情绪重音：关键情绪点切到全屏色块（红/橙）或抽象背景（飞溅、漩涡）做视觉惊叹号。
- 地图镜头用慢推（Ken Burns 1.06）展示地缘变化。

## 常见镜头模板
1. **人物对话**：中近景 Q 版角色，配厚涂天空背景，角色说话时画面小幅推拉。
2. **地图叙事**：卡通地图上某块领土高饱和高亮（如罗马红），慢推+旁白讲扩张。
3. **情绪爆点**：全屏红/橙色块+飞溅墨迹+角色愤怒特写，持续 1-2 秒。
4. **场景定场**：风景/建筑远景（罗马柱、城堡、山顶），暖色调，慢推。
5. **文字卡（羊皮纸）**：暖黄羊皮纸底+居中深色粗体标题，用作章节起点。
6. **符号化道具**：一本书、一把剑、一个路标特写，承载叙事信息。

## 适合
历史故事、战争与政治、文明兴衰、人物传记、神话传说、带情节的解释类内容。
不适合纯数据新闻或现代商业题材——那是 Vox 风格的领域。

---
name: video-auto-edit
display_name: "视频剪辑配图"
description: "把一段原始素材做成成片：语音转字幕、按语义断句生成 SRT、烧录中文字幕、插入图片卡片、段间转场、调色暗角颗粒等画面包装、指定区间变速、动画素材（光斑/浮尘/墨晕/扫光/爆闪）叠加、区间裁剪与多段拼接、横版转竖版、导出平台规格。用户说“帮我剪这个视频”“自动加字幕”“给视频配图”“加个转场”“加点光效/氛围感”“这段慢放”“把横版改竖版”“把几段拼起来”时使用；纯调色 LUT 精修、AI 换背景、字幕擦除、人脸追踪不在本技能范围。"
---

# 视频剪辑配图

一段素材进来，一条能直接发的成片出去：转场接得顺、字幕烧在画面上、该出图的地方出图、氛围动画垫在最底下、比例符合目标平台。

## 一、先定路线

| 用户要什么 | 输入 | 产出 | 走哪几条 |
|---|---|---|---|
| 全自动成片 | 视频（+图片/文稿） | 带字幕、配图、转场、氛围的成片 | 全部 |
| 只加字幕 | 视频 + 文稿/SRT | 烧好字幕的视频 | 三 → 四 |
| 只配图 | 视频 + 图片 + 时间点 | 插好图的视频 | 五 |
| 加转场 / 拼接 | 多段视频 | 接顺的一条 | 六 |
| 加氛围特效/包装 | 视频 | 调色暗角颗粒抖动 | 七 |
| 加动画素材 | 视频 + 情绪/主题 | 垫好光效浮尘的成片 | 八 |
| 只要字幕文件 | 视频/文稿 | .srt（不烧录） | 三 |

路线标准不同，别把“只要字幕”做成“烧了字幕的视频”——那是白送一次画质损失。

## 二、开工前三件事（必做）

```bash
python3 scripts/video_tools.py probe in.mp4
```

读出三样东西，各自决定后面怎么做：

1. **分辨率** → 决定字号（脚本按画面自动换算，**别手填像素**）和是否需要转比例。
2. **时长** → 决定字幕条数上限（4–5 字/秒）、配图张数（每 20 秒 ≤1 张）、能塞几个转场。
3. **有没有音轨** → 决定字幕从哪来。**无音轨就别承诺自动字幕**。

## 三、字幕从哪来（按优先级取）

1. **用户给了文稿或 SRT** → 直接用。
2. **有音轨、没稿** → 走语音识别。环境里 `byted-mediakit-video` 负责语音转字幕，**先读它的 SKILL.md 再按真实命令调用**，别凭印象编参数。识别完人工过一遍同音字（“在/再”“做/作”）。
3. **只有文字、没时间轴** →

```bash
python3 scripts/make_srt.py 稿子.txt out.srt --video in.mp4 --split --max-chars 14
```

`--split` 按标点断句并回退到最近标点，不会断在词中间；竖版 `--max-chars` 降到 10。

4. **什么都没有** → 只做剪辑和配图，明确说明“这条没上字幕”。

## 四、字幕规范（硬指标，细则见 references/subtitle-spec.md）

- 单行 ≤14 全角字（竖版 ≤10），一屏最多两行，**不许断在词中间**。
- 单条 1.2–6 秒；条间留 0.08–0.2 秒；绝不重叠。
- 句末句号删掉，问号叹号保留；数字用阿拉伯数字；中英之间不加空格。
- 白字 + 黑描边 2px。**字体只能用 `Noto Sans CJK SC`**，换别的极易出方框。
- 竖版底部留 15% 安全区：`--margin-v 300`（像素，脚本换算成 libass 内部单位）。

```bash
python3 scripts/video_tools.py burn in.mp4 sub.srt out.mp4 --margin-v 300
```

## 五、配图规范

- **时机**：观点抛出前 0.2 秒、数据出现处、转场点。别均匀撒——那是 PPT。
- **密度**：每 20 秒最多 1 张，单张停 2–4 秒。
- **尺寸**：默认等比缩放 + 黑边；要满屏就先按目标比例裁好。
- 图片自带大字时，那个时间区的字幕留空。

```bash
python3 scripts/video_tools.py insert in.mp4 with_cards.mp4 \
  --img cover.png 0 3 --img data.png 12 15
```

## 六、转场（段与段之间）

```bash
python3 scripts/video_tools.py concat out.mp4 a.mp4 b.mp4 c.mp4 \
  --reencode --transition fadewhite --tdur 0.4
```

选型（完整对照见 references/fx-and-assets.md）：

| 情绪/场景 | 转场 | 时长 |
|---|---|---|
| 中性、叙事推进 | `fade` | 0.3–0.5s |
| 高光、卡点、爆点 | `fadewhite` | 0.15–0.3s |
| 情绪收、结束一段 | `fadeblack` | 0.4–0.6s |
| 同主体、同空间 | `dissolve` | 0.3–0.5s |
| 换场景、换主题 | `slideleft` / `smoothleft` | 0.3–0.4s |
| 强调、翻页感 | `circleopen` / `radial` | 0.3–0.5s |

规则：**一条片子只用 1–2 种转场**；转场总时长不超过全片 5%；字幕与转场错开（转场那 0.3 秒里别弹新字幕）。

## 七、画面包装（调色/暗角/颗粒/抖动/首尾淡入）

```bash
python3 scripts/video_tools.py pack in.mp4 out.mp4 --preset film --vignette --grain 4 --shake 6 --fade-in 0.5 --fade-out 0.6
```

| 参数 | 作用 | 建议 |
|---|---|---|
| `--preset cool/film/vivid/warm` | 清冷灰调 / 复古胶片 / 高饱和 / 暖调 | 一条片只用一个 |
| `--vignette` | 四角压暗，视线往中间收 | 氛围片开，信息片关 |
| `--grain 4-8` | 胶片颗粒，掩盖低码率色带 | 4–8，别超 12 |
| `--shake 4-12` | 轻微手持抖动（像素幅度） | 手持感素材才用 |
| `--fade-in/out` | 首尾淡入淡出 | 0.4–0.8s |

**不要全开**。调色 + 暗角 + 颗粒三者同开已是上限；信息类视频（讲课、口播）建议只调色，不加暗角和抖动。

## 八、动画素材叠加

素材来源有两条路，都不牵扯版权：

1. **本地生成**（默认）：素材 = 一张纹理 + 一条运动曲线，合成时实时产生动画。不会有素材时长不够、循环接缝、黑底遮画面这几种翻车。

```bash
python3 scripts/asset_library.py gen bokeh --size 1080x1920 --tint warm   # 光斑
python3 scripts/asset_library.py gen dust  --size 1080x1920 --tint cool   # 浮尘
python3 scripts/asset_library.py gen ink   --size 1080x1920 --tint ink    # 墨晕（古风）
python3 scripts/asset_library.py gen sweep --size 1080x1920 --tint white  # 斜向扫光
python3 scripts/asset_library.py gen spark --size 1080x1920 --tint warm   # 爆闪
python3 scripts/asset_library.py pick --mood 热血                          # 按情绪找现成的
```

2. **导入外部免版权素材**（mixkit / pexels / pixabay）：先做检索、核对许可，再下载入库留痕。

```bash
python3 scripts/asset_library.py fetch <直链> --source pixabay --license "Pixabay License" --kind external
python3 scripts/asset_library.py import ~/素材/particles.webm --source mixkit --license CC0
```

导入时自动转成带透明通道的 mov，黑底素材自动抠黑。**不许用来路不明的影视片段、meme、带水印素材。**

叠加：

```bash
python3 scripts/video_tools.py overlay in.mp4 out.mp4 \
  --asset "assets/library/bokeh_warm_1080x1920.png@0.3-8.5@center@0.7@drift" \
          "assets/library/spark_warm_1080x1920.png@3.2-4.6@center@0.85@burst" \
  --scale 1.0
```

素材参数格式：`路径@起-止@位置@不透明度@运动`

| 位置 | 含义 |
|---|---|
| `center` | 画面中央（光斑、墨晕用这个） |
| `br`/`bl` | 右下/左下，**自动避开底部字幕带** |
| `tr`/`tl` | 右上/左上 |
| `top`/`bottom` | 居中贴顶/贴底（bottom 同样避字幕） |

| 运动 | 效果 |
|---|---|
| `drift` | 缓慢漂移，最常用 |
| `breathe` | 极小幅度呼吸，静态感更强的画面用 |
| `pan` | 横扫过画面（扫光专用） |
| `burst` | 定点爆开（爆闪专用） |
| `none` | 静止 |

情绪 → 素材：

| 情绪/题材 | 素材组合 |
|---|---|
| 抒情、治愈 | `bokeh` + `dust`，不透明度 0.5–0.7 |
| 热血、高光、卡点 | `spark`（0.8–1.5 秒级短促）+ `sweep` |
| 古风、文言 | `ink` + `dust`，不透明度 0.2–0.35 |
| 商务、克制 | 只加 `sweep`，或干脆不加 |

密度红线：**一条片最多 2 种素材**；单个素材单次不超过 8 秒；不透明度 0.2–0.85，别盖住主体。

## 九、变速（慢放/快放指定区间）

```bash
python3 scripts/video_tools.py speed in.mp4 out.mp4 --range 00:00:12-00:00:15 --rate 0.6
```

`--rate` 0.5–0.8 是情绪慢放，1.2–2.0 是节奏压缩。音频同步变速且**不变调**；区间外的部分原速。同一段最低到 0.5x，再低会出现拖影和音质发闷。

## 十、比例与平台

| 平台 | 规格 | 命令 |
|---|---|---|
| 抖音 / 视频号 / Reels / 小红书 | 1080×1920 | `vertical --mode blur` |
| B站 / YouTube / 网页 | 1920×1080 | 原样输出 |
| 信息流方图 | 1080×1080 | `vertical --mode crop --size 1080x1080` |

导出：`libx264 -crf 18–20`、`aac 192k`、30fps。源文件别低于 CRF 22。

## 十一、标准顺序（严格照做，图层顺序错了要重做）

```
probe → 取字幕 → 试烧抽帧 → insert 配图 → concat 拼接加转场 → speed 变速
      → overlay 叠动画 → pack 包装 → burn 定稿字幕 → vertical 改比例 → probe 复检
```

为什么这么排：

- **overlay 在 burn 之前**：字幕永远压在最上层，任何素材都盖不住它。
- **pack 在 overlay 之后**：调色和颗粒作用于已叠好的整体，素材和主体色调才统一。
- **speed 在 concat 之后**：变速会改时长，先变完再拼，时间轴才对得上。
- **vertical 在最后**：先按最终画幅烧字幕，安全区一次到位；先转竖版再烧，边距要重调。
- 长视频（>10 分钟）：`--preset veryfast`，或分段处理再 concat。
- 配图超过 10 张：图片段单独做成片再 concat，别一次 `insert` 全塞（每张图会全长解码）。

## 十二、交付前质检（逐条过）

1. `probe`：时长、分辨率、音轨符合预期；**加过 speed 的时长要重算**。
2. 首帧不是黑屏；末帧不是黑屏（有 `--fade-out` 的属正常）。
3. 抽 3 帧：字幕无方框、无溢出、无重叠、没被裁半个字。
4. 抽 3 个时间点听：音画同步（变速段重点听）。
5. 转场处：不闪黑、不卡帧、字幕没被切半。
6. 动画素材：不盖主体、不压字幕、不糊成一片。
7. 文件能正常播放（`probe` 不报错）。

## 十三、边界

- **不做**：精细调色 LUT、逐帧特效、人脸追踪、AI 换背景、字幕擦除、直播推流。擦除、抠像、超清、人脸打码走 `byted-mediakit-video`。
- **不做**：配乐版权判断。用户给的 BGM 提醒一句“平台可能限流”即可。
- **不猜**：没说平台就不擅自转竖版；没说风格就不擅自加暗角和素材；没给时间点就不擅自插图片——问一句。

命令速查与踩坑见 `references/recipes.md`，字幕细则见 `references/subtitle-spec.md`，转场与素材选型见 `references/fx-and-assets.md`。

# video-auto-edit · 视频剪辑配图

把一段原始素材做成能直接发的成片：转场接得顺、字幕烧在画面上、该出图的地方出图、氛围动画垫在最底下、比例符合目标平台。

## 能干什么

- **字幕**：文稿→SRT 自动排版（按标点断句、按字数分配时长）、烧录中文字幕（自动字号、竖版安全区）
- **配图**：按时间点插入图片卡片，等比缩放带淡入淡出
- **转场**：淡入淡出 / 过白 / 过黑 / 溶解 / 推镜 / 圆形展开，音频自动交叉淡化
- **包装**：调色预设（清冷 / 胶片 / 高饱和 / 暖调）、暗角、胶片颗粒、轻微手持抖动、首尾淡入淡出
- **变速**：指定区间慢放/快放，音频同步且不变调
- **动画素材**：光斑 / 浮尘 / 墨晕 / 扫光 / 爆闪，本地生成纹理+运动曲线，也可导入外部免版权素材
- **规格**：横版 1920×1080、竖版 1080×1920（黑底模糊 / 满屏裁切）、方版 1080×1080

## 快速开始

```bash
python3 scripts/video_tools.py probe in.mp4                     # 先盘点
python3 scripts/make_srt.py 稿子.txt sub.srt --video in.mp4 --split
python3 scripts/video_tools.py insert in.mp4 a.mp4 --img cover.png 0 3
python3 scripts/video_tools.py concat a.mp4 b.mp4 c.mp4 --reencode --transition fade --tdur 0.4
python3 scripts/asset_library.py gen bokeh --size 1080x1920 --tint warm
python3 scripts/video_tools.py overlay c.mp4 d.mp4 --asset "assets/library/bokeh_warm_1080x1920.png@0.3-8.5@center@0.7@drift"
python3 scripts/video_tools.py pack d.mp4 e.mp4 --preset film --vignette --grain 4
python3 scripts/video_tools.py burn e.mp4 sub.srt final.mp4 --margin-v 300
```

## 硬规矩

1. 图层顺序固定：`insert → concat → speed → overlay → pack → burn → vertical`，字幕永远最后烧。
2. 字体只用 `Noto Sans CJK SC`，换别的中文会出方框。
3. `MarginV` / `FontSize` 是 libass 脚本单位，不是像素；脚本已按像素换算。
4. 一条片子只用 1–2 种转场、最多 2 种动画素材。
5. 生成物 `assets/library/*.png` 不入库，跑 `gen` 随时重建。

## 依赖

ffmpeg 4.4+（需 libass、libfreetype、libx264）、Python 3.9+（Pillow、numpy）。

## 文档

- `SKILL.md` — 完整规范与流程
- `references/subtitle-spec.md` — 字幕断行、时长、样式细则
- `references/fx-and-assets.md` — 转场与素材选型、包装参数上限
- `references/recipes.md` — 命令速查与踩坑记录

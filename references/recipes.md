# 命令速查与坑

环境基线：ffmpeg 4.4.2（Ubuntu 包），`libx264`、`aac`、`libass`、`libfreetype` 均在；中文字体 97 个，主力为 `Noto Sans CJK SC`。

## 一、脚本命令

```bash
S=scripts/video_tools.py

python3 $S probe in.mp4                                  # 盘点：时长/分辨率/fps/音轨
python3 $S burn in.mp4 sub.srt out.mp4                   # 烧字幕（字号自适应）
python3 $S burn in.mp4 sub.srt out.mp4 --pos top --margin-v 120
python3 $S insert in.mp4 out.mp4 --img a.png 3 6         # 3~6 秒插一张图
python3 $S insert in.mp4 out.mp4 --img a.png 3 6 --img b.png 12 15
python3 $S cut in.mp4 out.mp4 --from 00:00:05 --to 00:00:20
python3 $S concat out.mp4 a.mp4 b.mp4                    # 同参数直接拷流
python3 $S concat out.mp4 a.mp4 b.mp4 --reencode          # 参数不同必须加
python3 $S vertical in.mp4 out.mp4 --mode blur            # 横转竖，上下模糊
python3 $S vertical in.mp4 out.mp4 --mode crop --size 1080x1920

python3 scripts/make_srt.py 稿子.txt out.srt --video in.mp4 --split

# 转场 / 包装 / 变速 / 动画素材
python3 $S concat out.mp4 a.mp4 b.mp4 --reencode --transition fadewhite --tdur 0.4
python3 $S pack in.mp4 out.mp4 --preset film --vignette --grain 4 --shake 6
python3 $S speed in.mp4 out.mp4 --range 00:00:12-00:00:15 --rate 0.6
python3 $S overlay in.mp4 out.mp4 --asset "纹理.png@0.3-8.5@center@0.7@drift" --scale 1.0
python3 scripts/asset_library.py gen bokeh --size 1080x1920 --tint warm
python3 scripts/asset_library.py pick --mood 古风
python3 scripts/asset_library.py import 素材.webm --source mixkit --license CC0
```

## 二、手写 ffmpeg 的场景

保留原片外壳只换码率：

```bash
ffmpeg -y -i in.mp4 -c:v libx264 -crf 20 -preset medium -c:a aac -b:a 192k out.mp4
```

只去音频：

```bash
ffmpeg -y -i in.mp4 -c:v copy -an out.mp4
```

抽帧做封面：

```bash
ffmpeg -y -ss 00:00:03 -i in.mp4 -frames:v 1 cover.png
```

音量归一（素材忽大忽小）：

```bash
ffmpeg -y -i in.mp4 -af loudnorm=I=-16:TP=-1.5:LRA=11 -c:v copy out.mp4
```

两段之间加 0.5 秒交叉溶解：

```bash
ffmpeg -y -i a.mp4 -i b.mp4 -filter_complex \
"[0:v][1:v]xfade=transition=fade:duration=0.5:offset=4.5,format=yuv420p[v]" \
-map "[v]" -c:v libx264 -crf 18 out.mp4
```

图片慢慢推近（Ken Burns，用于静态图当镜头）：

```bash
ffmpeg -y -loop 1 -i pic.jpg -t 4 -vf \
"scale=1920:-1,zoompan=z='min(zoom+0.0015,1.15)':d=100:s=1920x1080:fps=25" \
-c:v libx264 -crf 18 out.mp4
```

## 三、踩过的坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 中文字幕全是方框 | 字体名写错或用了未装字体 | 用 `Noto Sans CJK SC`；`fc-list :lang=zh` 查实际名 |
| `subtitles=` 报错找不到文件 | 路径里有 `:` `/` `'`，滤镜解析器当分隔符 | 脚本已 `cd` 到字幕目录只用文件名；手写时同理 |
| 字幕死活不显示 | SRT 存成 GBK；或时间轴用了 `.` 而非 `,` | 必须 UTF-8；格式 `00:00:01,000 --> 00:00:04,000` |
| 字幕整段看不见 / 跑到画面外 | `MarginV`、`FontSize` 是 libass 脚本单位（PlayResY=288），不是像素；填 300 像素会把字幕推出画外 | `--margin-v` 传像素、脚本内部换算；手写 force_style 时按 `脚本单位 = 像素 × 288 ÷ 画面高` 折算 |
| 字幕被图片盖住 | 先烧字幕后插图 | 顺序反过来：先 insert 再 burn |
| concat 报 `unconnected output` | 音轨没接进 concat 图 | 用 `--reencode`（脚本已处理有声/无声两种情况） |
| 拼接后音画不同步 | 各段参数不一致还用了拷流 | 加 `--reencode` 统一到 1920x1080/30fps/44.1k |
| 长视频烧字幕特别慢 | `-preset medium` 逐帧重编码 | 加 `-preset veryfast`，或分段处理后 concat |
| overlay 后成片多出 1 秒 | 图片输入用 `-t` 限长会带出尾帧 | 素材无限循环 + `overlay=shortest=1`（脚本已改） |
| 抖动裁切后宽度变 1078 | 按放大后的 `iw` 算裁切尺寸 | 用原始宽高裁（脚本已改），且宽高必须偶数 |
| 变速段音画不同步 | 各段 PTS 带了原始偏移，concat 拼接错位 | 每段 `setpts=PTS-STARTPTS` 后再 concat |
| 输出比原片短几帧 | `overlay` 那段加了 `-shortest` 且图片 `-t` 不够 | 图片 `-t` 要 ≥ 视频总时长（脚本已设） |
| 竖版输出上下有黑边 | 用了 crop 但源比例不对 | 用 `--mode blur` 保留全画面 |
| ffmpeg 4.4 不认 `-fps_mode` | 该参数 5.0 才有 | 用 `-vsync` 或 `fps=` 滤镜 |

## 四、性能经验

- 1080p 每分钟素材，`medium` 重编码约 30–60 秒；`veryfast` 约 1/3 时间。
- 插图片的写法会把每张图 `-loop 1` 解码全长（10 张图 × 3 分钟＝30 分钟帧），超过 10 张图建议改用 `concat` 把图片段单独做成片再拼。
- 批量处理多集，写成 shell 循环 + `probe` 先校验，别一条命令一次手动跑。

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把只有文稿、没有时间轴的字幕文本，按视频时长自动排成 SRT。

按每条字数加权分配时间，保证最短可读时长与条间间隔。

用法：
  python3 scripts/make_srt.py 稿子.txt out.srt --duration 62
  python3 scripts/make_srt.py 稿子.txt out.srt --video in.mp4
  python3 scripts/make_srt.py 稿子.txt out.srt --duration 62 --max-chars 14 --split

  --split  把长行按标点自动拆成多屏（默认一行一屏）
"""

import argparse
import json
import re
import subprocess
import sys

PUNCT_END = "。！？；…"
PUNCT_MID = "，、：,"


def split_line(line, max_chars):
    """按语义断句：到上限时回退到最近标点，找不到才硬切。"""
    pieces, buf = [], ""
    for ch in line:
        buf += ch
        if len(buf) < max_chars:
            continue
        cut = -1
        for i in range(len(buf) - 1, int(max_chars * 0.55) - 1, -1):
            if buf[i] in PUNCT_END + PUNCT_MID:
                cut = i + 1
                break
        if cut > 0:
            pieces.append(buf[:cut])
            buf = buf[cut:]
        elif len(buf) >= max_chars * 1.3:
            # 长时间等不到标点，硬切避免整屏过宽
            pieces.append(buf)
            buf = ""
        elif ch in PUNCT_END + PUNCT_MID:
            pieces.append(buf)
            buf = ""
    if buf:
        pieces.append(buf)
    return [p.strip("，、：, ") for p in pieces if p.strip("，、：, ")]


def read_lines(path, max_chars, do_split):
    txt = open(path, encoding="utf-8-sig").read()
    raw = [l.strip() for l in txt.splitlines() if l.strip()]
    if not do_split:
        return raw
    out = []
    for line in raw:
        out.extend(split_line(line, max_chars) if len(line) > max_chars else [line])
    return out


def video_duration(path):
    p = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
                        "-show_format", path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        raise RuntimeError("ffprobe 读取失败：" + path)
    return float(json.loads(p.stdout)["format"]["duration"])


def fmt(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def build_srt(lines, duration, min_dur, gap, min_gap):
    weights = [max(len(l), 1) for l in lines]
    total_w = sum(weights)
    # 先扣掉条间间隔，剩余时长按字数加权，再保证最短可读时长，最后归一
    available = max(duration - gap * (len(lines) - 1), duration * 0.5)
    durs = [available * w / total_w for w in weights]
    durs = [max(d, min(min_dur, available / max(len(lines), 1))) for d in durs]
    norm = available / sum(durs)
    durs = [d * norm for d in durs]

    blocks, t = [], 0.0
    for i, (line, d) in enumerate(zip(lines, durs)):
        start = t
        end = min(start + d, duration)
        blocks.append((i + 1, start, max(end, start + 0.5), line))
        t = end + (gap if i < len(lines) - 1 else 0)
        if t > duration - min_gap:
            break  # 文稿比视频长，截断并提示
    return blocks, len(lines) - len(blocks)


def main():
    ap = argparse.ArgumentParser(description="文稿自动排 SRT")
    ap.add_argument("text")
    ap.add_argument("output")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--duration", type=float, help="视频总时长（秒）")
    g.add_argument("--video", help="从视频读取时长")
    ap.add_argument("--max-chars", type=int, default=14, help="单屏字数上限")
    ap.add_argument("--split", action="store_true", help="长行按标点拆屏")
    ap.add_argument("--min-dur", type=float, default=1.2, help="单条最短秒数")
    ap.add_argument("--gap", type=float, default=0.12, help="条间间隔秒数")
    ap.add_argument("--min-gap", type=float, default=0.3)
    args = ap.parse_args()

    duration = args.duration or video_duration(args.video)
    lines = read_lines(args.text, args.max_chars, args.split)
    if not lines:
        print("错误：文稿是空的", file=sys.stderr)
        return 2

    blocks, dropped = build_srt(lines, duration, args.min_dur, args.gap, args.min_gap)
    with open(args.output, "w", encoding="utf-8") as f:
        for idx, s, e, line in blocks:
            f.write("%d\n%s --> %s\n%s\n\n" % (idx, fmt(s), fmt(e), line))
    print("已输出：%s（%d 条，覆盖 %.1f 秒）" % (args.output, len(blocks), duration))
    if dropped > 0:
        print("警告：文稿超出视频时长，%d 条没能排进去" % dropped, file=sys.stderr)
    avg = sum(len(l) for l in lines) / len(lines)
    if avg > args.max_chars:
        print("提示：平均 %.1f 字/条，超过 %d 字上限，建议加 --split" % (avg, args.max_chars),
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

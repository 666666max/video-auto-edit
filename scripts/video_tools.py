#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频自动化工具（只依赖 ffmpeg / ffprobe，标准库实现）

子命令：
  probe    查看视频/音频基本信息
  burn     烧录字幕（SRT/ASS，自动中文字体、按分辨率缩放字号）
  insert   在指定时间区间插入图片（全屏卡片，带淡入淡出）
  cut      按区间裁剪
  concat   拼接多段视频（参数不一致时自动重编码）

示例：
  python3 scripts/video_tools.py probe in.mp4
  python3 scripts/video_tools.py burn in.mp4 sub.srt out.mp4 --font-size 18 --pos bottom
  python3 scripts/video_tools.py insert in.mp4 out.mp4 --img 0.png 3 6 --img 1.png 10 13
  python3 scripts/video_tools.py cut in.mp4 out.mp4 --from 00:00:05 --to 00:00:20
  python3 scripts/video_tools.py concat out.mp4 a.mp4 b.mp4 c.mp4 --reencode
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

CJK_FONT = "Noto Sans CJK SC"


def run(cmd, quiet=True):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        msg = p.stderr.strip().splitlines()
        raise RuntimeError("ffmpeg 失败：\n" + "\n".join(msg[-12:]) if msg else "ffmpeg 失败")
    return p.stdout


def probe(path):
    out = run(["ffprobe", "-v", "quiet", "-print_format", "json",
               "-show_format", "-show_streams", path])
    d = json.loads(out)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    info = {
        "file": path,
        "duration": round(float(d["format"].get("duration", 0)), 2),
        "size_mb": round(int(d["format"].get("size", 0)) / 1048576, 2),
        "video": None,
        "audio": None,
    }
    if v:
        w, h = int(v["width"]), int(v["height"])
        info["video"] = {
            "codec": v.get("codec_name"),
            "size": "%dx%d" % (w, h),
            "fps": v.get("r_frame_rate"),
            "rotate_tag": (v.get("tags") or {}).get("rotate"),
        }
    if a:
        info["audio"] = {"codec": a.get("codec_name"),
                         "sample_rate": a.get("sample_rate"),
                         "channels": a.get("channels")}
    return info


def cmd_probe(args):
    print(json.dumps(probe(args.input), ensure_ascii=False, indent=2))
    return 0


def _sub_filter(path, font_size, pos, margin_v, color, outline, height):
    # libass 的 FontSize / MarginV 是 PlayResY=288 的脚本单位，不是像素，必须换算
    d = os.path.dirname(os.path.abspath(path)) or "."
    name = os.path.basename(path)
    align = {"bottom": 2, "middle": 5, "top": 8}[pos]
    margin_script = max(8, int(round(margin_v * 288.0 / height)))
    style = ",".join([
        "FontName=" + CJK_FONT,
        "FontSize=%d" % font_size,
        "PrimaryColour=" + color,
        "OutlineColour=&H00000000",
        "BorderStyle=1",
        "Outline=%d" % outline,
        "Shadow=0",
        "Alignment=%d" % align,
        "MarginV=%d" % margin_script,
    ])
    return d, "subtitles=%s:force_style='%s'" % (name, style), margin_script


def cmd_burn(args):
    info = probe(args.input)
    if not info["video"]:
        print("错误：输入没有视频流", file=sys.stderr)
        return 2
    w, h = [int(x) for x in info["video"]["size"].split("x")]
    # 目标字号取"高度 5.5%"与"宽度 6%"里的小者（竖版不被撑爆），再换成脚本单位
    if args.font_size:
        font_size = args.font_size
    else:
        font_px = min(0.055 * h, 0.06 * w)
        font_size = max(8, int(round(font_px * 288.0 / h)))
    d, vf, margin_script = _sub_filter(args.sub, font_size, args.pos,
                                       args.margin_v if args.margin_v is not None
                                       else round(h * 0.06),
                                       args.color, args.outline, h)
    cwd = os.getcwd()
    os.chdir(d)
    try:
        run(["ffmpeg", "-y", "-i", os.path.abspath(args.input), "-vf", vf,
             "-c:v", args.vcodec, "-crf", str(args.crf), "-preset", args.preset,
             "-c:a", "aac", "-b:a", "192k",
             os.path.abspath(args.output)])
    finally:
        os.chdir(cwd)
    print("已输出：%s（字号 %d 脚本单位≈%.0fpx，距底 %dpx，位置 %s）"
          % (args.output, font_size, font_size * h / 288.0,
             margin_script * h / 288.0, args.pos))
    return 0


def cmd_insert(args):
    """--img 图片 起 止 可重复多次，坐标单位秒。"""
    if not args.img or len(args.img) % 3 != 0:
        print("错误：--img 必须成组出现：图片 起 止", file=sys.stderr)
        return 2
    info = probe(args.input)
    w, h = [int(x) for x in info["video"]["size"].split("x")]
    total = info["duration"]
    cards = [(args.img[i], float(args.img[i + 1]), float(args.img[i + 2]))
             for i in range(0, len(args.img), 3)]
    for p, _, _ in cards:
        if not os.path.exists(p):
            print("错误：找不到图片 %s" % p, file=sys.stderr)
            return 2

    ins, fc, last = [], [], "0:v"
    for idx, (p, a, b) in enumerate(cards, start=1):
        ins += ["-loop", "1", "-t", "%.3f" % total, "-i", p]
        fade = min(0.4, max(0.1, (b - a) / 6))
        fc.append(
            "[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease,"
            "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,"
            "fade=t=in:st=%.2f:d=%.2f,fade=t=out:st=%.2f:d=%.2f[c%d]"
            % (idx, w, h, w, h, a, fade, b - fade, fade, idx))
        fc.append("[%s][c%d]overlay=enable='between(t,%.3f,%.3f)'[v%d]"
                  % (last, idx, a, b, idx))
        last = "v%d" % idx

    cmd = ["ffmpeg", "-y", "-i", args.input] + ins + [
        "-filter_complex", ";".join(fc), "-map", "[%s]" % last, "-map", "0:a?",
        "-c:v", "libx264", "-crf", "18", "-preset", "medium",
        "-c:a", "copy", "-shortest", args.output]
    run(cmd)
    print("已输出：%s（插入 %d 张图）" % (args.output, len(cards)))
    return 0


def cmd_cut(args):
    run(["ffmpeg", "-y", "-ss", args.start, "-to", args.end, "-i", args.input,
         "-c:v", "libx264", "-crf", "18", "-preset", "medium",
         "-c:a", "aac", "-b:a", "192k", args.output])
    print("已输出：%s（%s → %s）" % (args.output, args.start, args.end))
    return 0


def cmd_concat(args):
    files = args.inputs
    if len(files) < 2:
        print("错误：至少两段", file=sys.stderr)
        return 2
    if args.reencode:
        infos = [probe(f) for f in files]
        w, h = [int(x) for x in infos[0]["video"]["size"].split("x")]
        has_audio = all(i["audio"] for i in infos)
        parts = []
        for i, f in enumerate(files):
            parts.append(
                "[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease,"
                "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30[v%d]"
                % (i, w, h, w, h, i))
            if has_audio:
                parts.append(
                    "[%d:a]aformat=sample_rates=44100:channel_layouts=stereo[a%d]"
                    % (i, i))
        trans = getattr(args, "transition", "none")
        if trans and trans != "none":
            # xfade 链：每段与下一段交叉过渡，偏移量按累计时长算
            durs = [i["duration"] for i in infos]
            tdur = min(args.tdur, min(durs) / 2.0)
            cur, off = "v0", durs[0] - tdur
            for i in range(1, len(files)):
                parts.append("[%s][v%d]xfade=transition=%s:duration=%.3f:offset=%.3f[x%d]"
                             % (cur, i, trans, tdur, max(off, 0), i))
                cur = "x%d" % i
                off += durs[i] - tdur
            if has_audio:
                acur = "a0"
                for i in range(1, len(files)):
                    parts.append("[%s][a%d]acrossfade=d=%.3f:c1=tri:c2=tri[ax%d]"
                                 % (acur, i, tdur, i))
                    acur = "ax%d" % i
                graph = ";".join(parts) + ";[%s]format=yuv420p[vout]" % cur
                maps = ["-map", "[vout]", "-map", "[%s]" % acur,
                        "-c:a", "aac", "-b:a", "192k"]
            else:
                graph = ";".join(parts) + ";[%s]format=yuv420p[vout]" % cur
                maps = ["-map", "[vout]", "-an"]
            cmd = ["ffmpeg", "-y"]
            for f in files:
                cmd += ["-i", f]
            cmd += ["-filter_complex", graph] + maps + [
                "-c:v", "libx264", "-crf", "18", "-preset", "medium", args.output]
            run(cmd)
            print("已输出：%s（%d 段 + %s 转场 %.2fs）"
                  % (args.output, len(files), trans, tdur))
            return 0
        if has_audio:
            stream_in = "".join("[v%d][a%d]" % (i, i) for i in range(len(files)))
            graph = ";".join(parts) + ";" + stream_in + \
                    "concat=n=%d:v=1:a=1[vout][aout]" % len(files)
            maps = ["-map", "[vout]", "-map", "[aout]",
                    "-c:a", "aac", "-b:a", "192k"]
        else:
            stream_in = "".join("[v%d]" % i for i in range(len(files)))
            graph = ";".join(parts) + ";" + stream_in + \
                    "concat=n=%d:v=1:a=0[vout]" % len(files)
            maps = ["-map", "[vout]", "-an"]
        cmd = ["ffmpeg", "-y"]
        for f in files:
            cmd += ["-i", f]
        cmd += ["-filter_complex", graph] + maps + [
            "-c:v", "libx264", "-crf", "18", "-preset", "medium", args.output]
        run(cmd)
    else:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                          encoding="utf-8")
        for f in files:
            tmp.write("file '%s'\n" % os.path.abspath(f))
        tmp.close()
        try:
            run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", tmp.name,
                 "-c", "copy", args.output])
        finally:
            os.unlink(tmp.name)
    print("已输出：%s（拼接 %d 段）" % (args.output, len(files)))
    return 0


def cmd_vertical(args):
    """横版转竖版：crop 满屏裁切，blur 上下模糊留原片。"""
    w, h = [int(x) for x in args.size.lower().split("x")]
    if args.mode == "crop":
        vf = ("scale=%d:%d:force_original_aspect_ratio=increase,"
              "crop=%d:%d,setsar=1" % (w, h, w, h))
        graph = None
    else:
        graph = ("[0:v]scale=%d:%d:force_original_aspect_ratio=increase,"
                 "crop=%d:%d,gblur=sigma=40,eq=brightness=-0.12[bg];"
                 "[0:v]scale=%d:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
                 % (w, h, w, h, w))
    cmd = ["ffmpeg", "-y", "-i", args.input]
    if graph:
        cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "0:a?"]
    else:
        cmd += ["-vf", vf, "-map", "0:v", "-map", "0:a?"]
    cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-c:a", "aac", "-b:a", "192k", args.output]
    run(cmd)
    print("已输出：%s（%s → %s，%s）" % (args.output, "横版", args.size, args.mode))
    return 0


POS = ("br", "bl", "tr", "tl", "center", "top", "bottom")
MOTIONS = ("drift", "breathe", "pan", "burst", "none")

PRESETS = {
    "cool": "eq=contrast=1.06:saturation=0.86:brightness=-0.012,"
            "colorbalance=bs=0.07:ms=0.03",
    "film": "eq=contrast=1.05:saturation=0.94,"
            "colorbalance=rs=0.05:gs=0.01:bs=-0.04,curves=preset=vintage",
    "vivid": "eq=contrast=1.10:saturation=1.25",
    "warm": "eq=contrast=1.03:saturation=1.06,colorbalance=rs=0.06:bs=-0.03",
}


def _to_sec(s):
    s = str(s).strip()
    if ":" in s:
        parts = [float(x) for x in s.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0.0)
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return float(s)


def _split_range(spec):
    a, b = spec.split("-", 1)
    return _to_sec(a), _to_sec(b)


def _parse_asset(spec):
    """格式：素材路径@起-止@位置@不透明度@运动，后面几段可省。"""
    parts = spec.split("@")
    path, t0, t1, pos, op, motion = parts[0], 0.0, None, "br", 0.9, "drift"
    for p in parts[1:]:
        pl = p.lower()
        if "-" in p and pl not in MOTIONS:
            t0, t1 = _split_range(p)
        elif pl in POS:
            pos = pl
        elif pl in MOTIONS:
            motion = pl
        else:
            op = float(p)
    return path, t0, (t1 if t1 is not None else t0 + 3.0), pos, op, motion


def _pos_expr(pos, motion, t0, t1):
    bottom_y = "H-h-Int(h*0.18)"   # 底部位置自动避开字幕带
    bx = {"br": "W-w-40", "bl": "40", "tr": "W-w-40", "tl": "40",
          "center": "(W-w)/2", "top": "(W-w)/2", "bottom": "(W-w)/2"}[pos]
    by = {"br": bottom_y, "bl": bottom_y, "tr": "70", "tl": "70",
          "center": "(H-h)/2", "top": "70", "bottom": bottom_y}[pos]
    span = max(t1 - t0, 0.1)
    if motion == "pan":
        return "-(w)+(t-%.3f)/%.3f*(W+w)" % (t0, span), by
    if motion == "drift":
        return bx + "+18*sin(t*0.7)", by + "+12*cos(t*0.55)"
    if motion == "breathe":
        return bx + "+8*sin(t*0.45)", by + "+8*sin(t*0.38)"
    return bx, by


def cmd_overlay(args):
    """把动画素材叠到画面上；素材可以是素材库纹理、带透明通道的视频、黑底光效。"""
    info = probe(args.input)
    if not info["video"]:
        print("错误：输入没有视频流", file=sys.stderr)
        return 2
    w, h = [int(x) for x in info["video"]["size"].split("x")]
    dur = info["duration"]
    specs = [_parse_asset(s) for s in args.asset]

    ins, fc, last = [], [], "0:v"
    for idx, (path, t0, t1, pos, op, motion) in enumerate(specs, start=1):
        if not os.path.exists(path):
            print("错误：找不到素材 %s" % path, file=sys.stderr)
            return 2
        is_img = path.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
        if is_img:
            ins += ["-loop", "1", "-framerate", "30", "-i", path]
        else:
            ins += ["-stream_loop", "-1", "-i", path]
        t1 = min(t1, dur)
        sw = max(16, int(w * args.scale))
        chain = "[%d:v]format=rgba,scale=%d:-2" % (idx, sw)
        if args.key and not is_img:
            chain += ",colorkey=%s:%.2f:0.06" % (args.key, args.key_sim)
        if op < 0.999:
            chain += ",colorchannelmixer=aa=%.2f" % op
        chain += ",setpts=PTS+%.3f/TB" % t0
        fade = min(0.45, max(0.12, (t1 - t0) / 5.0))
        chain += ",fade=t=in:st=%.3f:d=%.2f:alpha=1,fade=t=out:st=%.3f:d=%.2f:alpha=1" \
                 % (t0, fade, t1 - fade, fade)
        chain += "[ov%d]" % idx
        fc.append(chain)
        x, y = _pos_expr(pos, motion, t0, t1)
        fc.append("[%s][ov%d]overlay=x=%s:y=%s:enable='between(t,%.3f,%.3f)':"
                  "shortest=1[v%d]" % (last, idx, x, y, t0, t1, idx))
        last = "v%d" % idx

    cmd = ["ffmpeg", "-y", "-i", args.input] + ins + [
        "-filter_complex", ";".join(fc), "-map", "[%s]" % last, "-map", "0:a?",
        "-c:v", "libx264", "-crf", "18", "-preset", "medium",
        "-c:a", "copy", "-shortest", args.output]
    run(cmd)
    print("已输出：%s（叠加 %d 个素材）" % (args.output, len(specs)))
    return 0


def cmd_pack(args):
    """画面包装：调色预设 + 暗角 + 颗粒 + 轻微手持抖动 + 首尾淡入淡出。"""
    info = probe(args.input)
    dur = info["duration"]
    w, h = [int(x) for x in info["video"]["size"].split("x")]
    w, h = w - w % 2, h - h % 2
    chain = []
    if args.shake > 0:
        amp = args.shake
        chain.append("scale=iw*1.06:ih*1.06")
        chain.append("crop=%d:%d:'(iw-%d)/2+%.1f*sin(t*31)':'(ih-%d)/2+%.1f*cos(t*27)'"
                     % (w, h, w, amp, h, amp * 0.8))
    if args.preset != "none":
        chain.append(PRESETS[args.preset])
    if args.vignette:
        chain.append("vignette=PI/4.2")
    if args.grain:
        chain.append("noise=alls=%d:allf=t+u" % args.grain)
    if args.fade_in > 0:
        chain.append("fade=t=in:st=0:d=%.2f" % args.fade_in)
    if args.fade_out > 0:
        chain.append("fade=t=out:st=%.2f:d=%.2f" % (max(dur - args.fade_out, 0),
                                                    args.fade_out))
    if not chain:
        print("没给任何包装参数，什么都没做", file=sys.stderr)
        return 2
    run(["ffmpeg", "-y", "-i", args.input, "-vf", ",".join(chain),
         "-c:v", "libx264", "-crf", "18", "-preset", "medium",
         "-c:a", "copy", args.output])
    print("已输出：%s（%s）" % (args.output, " → ".join(chain)[:80]))
    return 0


def cmd_speed(args):
    """指定区间变速（慢放/快放），其余部分原速；音频同步处理音调不变。"""
    info = probe(args.input)
    t0, t1 = _split_range(args.range)
    dur = info["duration"]
    if not (0 <= t0 < t1 <= dur + 0.01):
        print("错误：区间 %s 超出视频时长 %.2fs" % (args.range, dur), file=sys.stderr)
        return 2
    rate = args.rate
    has_audio = bool(info["audio"])
    new_mid = (t1 - t0) / rate
    tail_start = t0 + new_mid

    g = ["[0:v]split=3[v1][v2][v3]"]
    g.append("[v1]trim=0:%.3f,setpts=PTS-STARTPTS[s1]" % t0)
    g.append("[v2]trim=%.3f:%.3f,setpts=(PTS-STARTPTS)/%.4f[s2]" % (t0, t1, rate))
    g.append("[v3]trim=%.3f,setpts=PTS-STARTPTS[s3]" % t1)
    if has_audio:
        g.append("[0:a]asplit=3[a1][a2][a3]")
        g.append("[a1]atrim=0:%.3f,asetpts=PTS-STARTPTS[b1]" % t0)
        g.append("[a2]atrim=%.3f:%.3f,asetpts=PTS-STARTPTS,atempo=%.4f[b2]" % (t0, t1, rate))
        g.append("[a3]atrim=%.3f,asetpts=PTS-STARTPTS[b3]" % t1)
        g.append("[s1][b1][s2][b2][s3][b3]concat=n=3:v=1:a=1[vout][aout]")
        maps = ["-map", "[vout]", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    else:
        g.append("[s1][s2][s3]concat=n=3:v=1:a=0[vout]")
        maps = ["-map", "[vout]", "-an"]
    run(["ffmpeg", "-y", "-i", args.input, "-filter_complex", ";".join(g)] + maps +
        ["-c:v", "libx264", "-crf", "18", "-preset", "medium", args.output])
    print("已输出：%s（%s 段 %.2fx，时长 %.2fs → %.2fs）"
          % (args.output, args.range, rate, dur, dur + new_mid - (t1 - t0)))
    return 0


def main():
    if not shutil.which("ffmpeg"):
        print("错误：环境里没有 ffmpeg", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(description="视频自动化工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("probe"); a.add_argument("input"); a.set_defaults(func=cmd_probe)

    b = sub.add_parser("burn")
    b.add_argument("input"); b.add_argument("sub"); b.add_argument("output")
    b.add_argument("--font-size", type=int, default=None,
                   help="libass 脚本单位，缺省按画面自动算（别填像素）")
    b.add_argument("--pos", choices=["bottom", "middle", "top"], default="bottom")
    b.add_argument("--margin-v", type=int, default=None,
                   help="距边距离，像素；缺省为画面高度的 6%%")
    b.add_argument("--preset", default="medium")
    b.add_argument("--color", default="&H00FFFFFF", help="ASS 色值，白=H00FFFFFF")
    b.add_argument("--outline", type=int, default=2)
    b.add_argument("--crf", type=int, default=18)
    b.add_argument("--vcodec", default="libx264")
    b.set_defaults(func=cmd_burn)

    c = sub.add_parser("insert")
    c.add_argument("input"); c.add_argument("output")
    c.add_argument("--img", nargs="+", default=[], help="图片 起 止（秒），可多组")
    c.set_defaults(func=cmd_insert)

    d = sub.add_parser("cut")
    d.add_argument("input"); d.add_argument("output")
    d.add_argument("--from", dest="start", required=True)
    d.add_argument("--to", dest="end", required=True)
    d.set_defaults(func=cmd_cut)

    e = sub.add_parser("concat")
    e.add_argument("output"); e.add_argument("inputs", nargs="+")
    e.add_argument("--reencode", action="store_true")
    e.add_argument("--transition", default="none",
                   choices=["none", "fade", "fadeblack", "fadewhite", "dissolve",
                            "slideleft", "slideup", "circleopen", "radial",
                            "pixelize", "hblur", "smoothleft"],
                   help="段与段之间的转场")
    e.add_argument("--tdur", type=float, default=0.4, help="转场时长，秒")
    e.set_defaults(func=cmd_concat)

    o = sub.add_parser("overlay")
    o.add_argument("input"); o.add_argument("output")
    o.add_argument("--asset", nargs="+", required=True,
                   help="素材@起-止@位置@不透明度@运动")
    o.add_argument("--scale", type=float, default=0.5, help="素材宽度占画面比例")
    o.add_argument("--key", default=None, help="抠掉底色，如 black")
    o.add_argument("--key-sim", type=float, default=0.18)
    o.set_defaults(func=cmd_overlay)

    pk = sub.add_parser("pack")
    pk.add_argument("input"); pk.add_argument("output")
    pk.add_argument("--preset", default="none", choices=["none"] + list(PRESETS))
    pk.add_argument("--vignette", action="store_true")
    pk.add_argument("--grain", type=int, default=0, help="颗粒强度 0-20，建议 4-8")
    pk.add_argument("--shake", type=float, default=0.0, help="手持抖动幅度（像素），建议 4-12")
    pk.add_argument("--fade-in", dest="fade_in", type=float, default=0.0)
    pk.add_argument("--fade-out", dest="fade_out", type=float, default=0.0)
    pk.set_defaults(func=cmd_pack)

    sp = sub.add_parser("speed")
    sp.add_argument("input"); sp.add_argument("output")
    sp.add_argument("--range", required=True, help="区间，如 00:00:12-00:00:15")
    sp.add_argument("--rate", type=float, default=0.6, help="0.5-2.0，小于 1 是慢放")
    sp.set_defaults(func=cmd_speed)

    f = sub.add_parser("vertical")
    f.add_argument("input"); f.add_argument("output")
    f.add_argument("--size", default="1080x1920")
    f.add_argument("--mode", choices=["crop", "blur"], default="blur")
    f.set_defaults(func=cmd_vertical)

    args = p.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()

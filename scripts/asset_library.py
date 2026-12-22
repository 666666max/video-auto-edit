#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动画素材库：本地生成纹理 + 运动曲线，或导入外部免版权素材。

为什么要生成而不是全靠下载：
  1) 拿到的都是"一张纹理 + 一条运动曲线"，合成时实时产生动画，不会出现素材时长不够、
     循环点接缝、黑底遮画面这三种最常见的翻车；
  2) 不牵扯版权，商用无风险；
  3) 外部素材仍可导入（fetch/import），manifest 里记来源与许可。

子命令：
  gen <kind>            生成纹理（bokeh/dust/ink/sweep/spark）
  import <文件>          导入外部素材：转成带透明通道的 mov 并入库
  fetch <url>           下载后导入（--license --source 必填，用于留痕）
  list                  看库里有什么
  pick --mood 抒情       按情绪推荐素材

示例：
  python3 scripts/asset_library.py gen bokeh --size 1080x1920
  python3 scripts/asset_library.py gen ink --tint warm
  python3 scripts/asset_library.py pick --mood 热血
  python3 scripts/asset_library.py import ~/下载/particles.webm --license CC0 --source pexels
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "assets", "library")
MANIFEST = os.path.join(LIB, "manifest.json")

# 情绪 → 素材标签，供 pick 使用
MOOD_TAGS = {
    "抒情": ["bokeh", "dust", "sweep"],
    "治愈": ["bokeh", "dust"],
    "热血": ["spark", "sweep"],
    "古风": ["ink", "dust"],
    "高雅": ["sweep", "ink"],
    "趣味": ["spark", "bokeh"],
    "叙事": ["dust", "bokeh"],
}

# 生成物自带的默认运动，合成时由 video_tools.py overlay 读取
MOTION = {
    "bokeh": "drift",
    "dust": "drift",
    "ink": "breathe",
    "sweep": "pan",
    "spark": "burst",
}

TINTS = {
    "warm": (255, 232, 205),
    "cool": (208, 226, 255),
    "violet": (226, 210, 255),
    "white": (255, 255, 255),
    "ink": (48, 44, 58),
}


def _load_manifest():
    if os.path.exists(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            return json.load(f)
    return {"assets": []}


def _save_manifest(m):
    os.makedirs(LIB, exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _blob(w, h, cx, cy, r, amp, soft=2.6):
    """在指定画布上叠加一个高斯光斑，返回 alpha 增量。"""
    x0, x1 = max(0, int(cx - r * 3)), min(w, int(cx + r * 3))
    y0, y1 = max(0, int(cy - r * 3)), min(h, int(cy + r * 3))
    if x1 <= x0 or y1 <= y0:
        return None, (0, 0, 0, 0)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(r, 1)
    return (slice(y0, y1), slice(x0, x1)), amp * np.exp(-(d ** 2) * soft)


def gen_bokeh(w, h, tint, seed=7):
    rng = np.random.default_rng(seed)
    alpha = np.zeros((h, w), np.float32)
    base = min(w, h)
    for _ in range(int(rng.integers(38, 50))):
        r = rng.uniform(base * 0.02, base * 0.10)
        sl, val = _blob(w, h, rng.uniform(0, w), rng.uniform(0, h), r,
                        rng.uniform(0.10, 0.45))
        if sl:
            alpha[sl] = np.maximum(alpha[sl], val)
    return _finish(alpha, tint)


def gen_dust(w, h, tint, seed=11):
    rng = np.random.default_rng(seed)
    alpha = np.zeros((h, w), np.float32)
    for _ in range(260):
        r = rng.uniform(0.8, 2.6) * (w / 1080.0)
        sl, val = _blob(w, h, rng.uniform(0, w), rng.uniform(0, h), r,
                        rng.uniform(0.25, 0.95), soft=3.5)
        if sl:
            alpha[sl] = np.maximum(alpha[sl], val)
    return _finish(alpha, tint)


def gen_ink(w, h, tint, seed=23):
    """墨晕：大块软边 + 低频噪声扰动边缘。"""
    rng = np.random.default_rng(seed)
    alpha = np.zeros((h, w), np.float32)
    base = min(w, h)
    for _ in range(int(rng.integers(4, 7))):
        r = rng.uniform(base * 0.12, base * 0.30)
        sl, val = _blob(w, h, rng.uniform(w * 0.15, w * 0.85),
                        rng.uniform(h * 0.15, h * 0.85), r, rng.uniform(0.10, 0.22), soft=1.8)
        if sl:
            alpha[sl] = np.maximum(alpha[sl], val)
    noise = rng.normal(0, 1, (h // 12 + 2, w // 12 + 2)).astype(np.float32)
    noise = np.array(Image.fromarray(((noise - noise.min()) /
                                      (noise.ptp() + 1e-6) * 255).astype(np.uint8))
                     .resize((w, h), Image.BICUBIC), np.float32) / 255.0
    noise = noise * 0.55 + 0.55
    return _finish(alpha * noise, tint if tint != "white" else "ink")


def gen_sweep(w, h, tint, seed=31):
    """斜向光带，配合 pan 运动扫过画面。"""
    yy, xx = np.mgrid[0:h, 0:w]
    ang = np.deg2rad(28)
    proj = (xx * np.cos(ang) + yy * np.sin(ang)) / (w * np.cos(ang) + h * np.sin(ang))
    band = np.exp(-(((proj - 0.5) / 0.13) ** 2)) * 0.62
    halo = np.exp(-(((proj - 0.5) / 0.32) ** 2)) * 0.16
    return _finish(np.clip(band + halo, 0, 1), tint)


def gen_spark(w, h, tint, seed=41):
    """爆闪：中心高光 + 十字星芒。"""
    base = min(w, h)
    cx, cy = w / 2, h / 2
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / base
    core = np.exp(-((d / 0.055) ** 2) * 2.2)
    star = (np.exp(-((np.abs(xx - cx) / base) / 0.006)) * np.exp(-((np.abs(yy - cy) / base) / 0.30)) +
            np.exp(-((np.abs(yy - cy) / base) / 0.006)) * np.exp(-((np.abs(xx - cx) / base) / 0.30)))
    return _finish(np.clip(core + star * 0.5, 0, 1), tint)


def _finish(alpha, tint):
    rgb = TINTS.get(tint, TINTS["white"])
    a = np.clip(alpha, 0, 1)
    out = np.zeros(a.shape + (4,), np.uint8)
    for i, c in enumerate(rgb):
        out[..., i] = c
    out[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


GENS = {"bokeh": gen_bokeh, "dust": gen_dust, "ink": gen_ink,
        "sweep": gen_sweep, "spark": gen_spark}


def cmd_gen(args):
    w, h = [int(x) for x in args.size.lower().split("x")]
    fn = GENS.get(args.kind)
    if not fn:
        print("错误：未知类型 %s（可选 %s）" % (args.kind, "/".join(GENS)), file=sys.stderr)
        return 2
    img = fn(w, h, args.tint)
    os.makedirs(LIB, exist_ok=True)
    name = "%s_%s_%dx%d.png" % (args.kind, args.tint, w, h)
    path = os.path.join(LIB, name)
    img.save(path)
    m = _load_manifest()
    item = {"id": _sha(path), "kind": args.kind, "name": name, "path": path,
            "tags": [args.kind], "motion": MOTION[args.kind], "tint": args.tint,
            "size": args.size, "source": "generated", "license": "self-made",
            "note": "本地生成，无版权风险"}
    m["assets"] = [a for a in m["assets"] if a.get("path") != path] + [item]
    _save_manifest(m)
    print("已生成：%s（运动预设 %s）" % (path, MOTION[args.kind]))
    return 0


def _to_alpha_video(src, dst):
    """把任意素材转成带透明通道的 mov（qtrle），黑底素材顺手抠黑。"""
    probe = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
                            "-show_streams", src], stdout=subprocess.PIPE, text=True)
    streams = json.loads(probe.stdout or "{}").get("streams", [])
    v = next((s for s in streams if s["codec_type"] == "video"), None)
    if not v:
        raise RuntimeError("素材里没有视频流：" + src)
    pix = v.get("pix_fmt", "")
    vf = "format=rgba"
    if "a" not in pix:
        # 无透明通道：先抠黑底，光效素材绝大多数是黑底
        vf = "format=rgba,colorkey=black:0.18:0.08"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", vf,
                    "-c:v", "qtrle", "-an", dst], check=True)
    return dst


def _register(path, kind, motion, source, license_note, tags):
    m = _load_manifest()
    h = _sha(path)
    if any(a["id"] == h for a in m["assets"]):
        print("已在库中（去重跳过）：%s" % path)
        return
    m["assets"].append({"id": h, "kind": kind, "name": os.path.basename(path),
                        "path": path, "tags": tags or [kind], "motion": motion,
                        "source": source, "license": license_note,
                        "note": ""})
    _save_manifest(m)
    print("已入库：%s（id %s）" % (path, h))


def cmd_import(args):
    src = os.path.abspath(args.file)
    if not os.path.exists(src):
        print("错误：找不到 %s（先 fetch 或用绝对路径）" % src, file=sys.stderr)
        return 2
    os.makedirs(LIB, exist_ok=True)
    base = os.path.splitext(os.path.basename(src))[0]
    dst = os.path.join(LIB, base + "_alpha.mov")
    if not src.lower().endswith(".mov"):
        _to_alpha_video(src, dst)
    else:
        shutil.copy(src, dst)
    _register(dst, args.kind, args.motion, args.source, args.license,
              [args.kind] if args.kind else None)
    return 0


def cmd_fetch(args):
    os.makedirs(LIB, exist_ok=True)
    name = args.name or os.path.basename(args.url.split("?")[0]) or "asset"
    tmp = os.path.join(LIB, "_dl_" + name)
    req = urllib.request.Request(args.url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
    except Exception as e:
        print("下载失败：%s（可能是防盗链，改用 import 本地文件）" % e, file=sys.stderr)
        return 2
    size = os.path.getsize(tmp)
    if size < 2048:
        os.unlink(tmp)
        print("下载内容过小（%d 字节），可能是错误页，放弃" % size, file=sys.stderr)
        return 2
    print("已下载 %.1f MB：%s" % (size / 1048576, args.url))
    dst = os.path.join(LIB, os.path.splitext(name)[0] + "_alpha.mov")
    _to_alpha_video(tmp, dst)
    os.unlink(tmp)
    _register(dst, args.kind, args.motion, args.source, args.license,
              [args.kind] if args.kind else None)
    return 0


def cmd_list(args):
    m = _load_manifest()
    if not m["assets"]:
        print("库里还是空的，先跑 gen 或 import")
        return 0
    for a in m["assets"]:
        print("%-34s %-8s %-8s %-10s %s" % (a["name"], a["kind"], a.get("motion"),
                                            a.get("source"), a.get("license")))
    print("共 %d 条" % len(m["assets"]))
    return 0


def cmd_pick(args):
    m = _load_manifest()
    want = MOOD_TAGS.get(args.mood, [args.mood])
    hits = [a for a in m["assets"] if set(a.get("tags") or []) & set(want)]
    if not hits:
        print("库里没有匹配「%s」的素材；建议先：python3 scripts/asset_library.py gen %s"
              % (args.mood, want[0]))
        return 1
    for a in hits[:args.limit]:
        print("%s\t%s\t%s" % (a["path"], a.get("motion"), a["name"]))
    return 0


def main():
    p = argparse.ArgumentParser(description="动画素材库")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gen"); g.add_argument("kind", choices=list(GENS))
    g.add_argument("--size", default="1080x1920")
    g.add_argument("--tint", default="white", choices=list(TINTS))
    g.set_defaults(func=cmd_gen)

    i = sub.add_parser("import"); i.add_argument("file")
    i.add_argument("--kind", default="external")
    i.add_argument("--motion", default="drift")
    i.add_argument("--source", default="local")
    i.add_argument("--license", default="unknown")
    i.set_defaults(func=cmd_import)

    f = sub.add_parser("fetch"); f.add_argument("url")
    f.add_argument("--name", default=None)
    f.add_argument("--kind", default="external")
    f.add_argument("--motion", default="drift")
    f.add_argument("--source", required=True, help="来源站名，必填留痕")
    f.add_argument("--license", required=True, help="许可类型，必填留痕")
    f.set_defaults(func=cmd_fetch)

    l = sub.add_parser("list"); l.set_defaults(func=cmd_list)
    k = sub.add_parser("pick"); k.add_argument("--mood", default="抒情")
    k.add_argument("--limit", type=int, default=3); k.set_defaults(func=cmd_pick)
    args = p.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()

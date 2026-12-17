# -*- coding: utf-8 -*-
r"""
OCR 预处理 A/B 对比实验（纯本地，不调用任何在线 AI / VLM）
=============================================================
用途：在开发阶段对比「现状预处理」与「阶段 0 标准档预处理」在 WinRT OCR 上的识别结果。
全程只使用本机 Windows 自带 WinRT OcrEngine，不联网、不发图到第三方。

用法（在项目目录下，用便携 runtime 的 python）：
  runtime\python\python.exe OCR对比实验.py 图片.png [图片2.jpg ...]
  runtime\python\python.exe OCR对比实验.py 样本目录
  runtime\python\python.exe OCR对比实验.py 整屏.png --region 129,1058,78,40
  runtime\python\python.exe OCR对比实验.py 整屏.png --target 5856

参数：
  paths            图片文件或目录（png/jpg/bmp 均可）
  --region x,y,w,h 整屏截图时按主程序口径裁 ROI；不传则整图喂入
  --target TEXT   标注该样本的正确值（仅供人工对照，不参与判定）
  --out PATH      结果表输出 md 路径（默认 项目目录\OCR对比结果.md）

预处理档位：
  current  现状：放大 → 灰度 → 对比度拉伸
  b_std    阶段0标准档：放大 → 灰度 → 轻降噪 → 对比度 → 锐化 → Otsu 二值化
  gray     中间对照：放大 → 灰度 → 对比度（不降噪/不二值化/不锐化）
"""

import os
import re
import sys
import time
import asyncio
import unicodedata
import argparse
from datetime import datetime

import numpy as np
from PIL import Image, ImageOps, ImageFilter

# ---------------------------------------------------------------- 本地 OCR 链路

OCR_MOD = {}


def ensure_ocr():
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import InMemoryRandomAccessStream, DataWriter
    OCR_MOD.update({
        "OcrEngine": OcrEngine,
        "BitmapDecoder": BitmapDecoder,
        "InMemoryRandomAccessStream": InMemoryRandomAccessStream,
        "DataWriter": DataWriter,
    })


async def _recognize_bytes(engine, data):
    BitmapDecoder = OCR_MOD["BitmapDecoder"]
    InMemoryRandomAccessStream = OCR_MOD["InMemoryRandomAccessStream"]
    DataWriter = OCR_MOD["DataWriter"]
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream.get_output_stream_at(0))
    writer.write_bytes(data)
    await writer.store_async()
    await writer.flush_async()
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    res = await engine.recognize_async(bitmap)
    return res.text or ""


def _png_bytes(img):
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- 预处理档位

TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|[A-Za-z]+|[\u4e00-\u9fff]+")


def normalize_text(text, digit_mode=True):
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("\n", "").replace("\r", "").replace(" ", "")
    if digit_mode:
        t = t.replace("O", "0").replace("o", "0")
        t = t.replace("l", "1").replace("I", "1").replace("|", "1")
    t = t.replace("，", ",").replace("。", ".")
    return t


def extract_tokens(text, digit_mode=True):
    t = normalize_text(text, digit_mode=digit_mode)
    return TOKEN_RE.findall(t), t


def _scale(img):
    w, h = img.size
    scale = 3 if w < 300 else 2
    return img.resize((max(1, w * scale), max(1, h * scale)), Image.LANCZOS)


def _otsu(gray):
    a = np.asarray(gray)
    hist = np.bincount(a.ravel(), minlength=256)
    total = a.size
    sumg = np.dot(np.arange(256), hist)
    wB = 0
    sumB = 0
    best = 0.0
    th = 127
    for t in range(256):
        wB += hist[t]
        if wB == 0:
            continue
        wF = total - wB
        if wF == 0:
            break
        sumB += t * hist[t]
        mB = sumB / wB
        mF = (sumg - sumB) / wF
        v = wB * wF * (mB - mF) ** 2
        if v > best:
            best = v
            th = t
    return (a > th).astype(np.uint8) * 255


def prep_current(img):
    big = _scale(img)
    g = ImageOps.grayscale(big)
    return ImageOps.autocontrast(g, cutoff=1)


def prep_gray(img):
    big = _scale(img)
    g = ImageOps.grayscale(big)
    return ImageOps.autocontrast(g, cutoff=1)


def prep_b_std(img):
    big = _scale(img)
    g = ImageOps.grayscale(big)
    g = g.filter(ImageFilter.GaussianBlur(0.8))
    g = ImageOps.autocontrast(g, cutoff=1)
    g = g.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=0))
    arr = _otsu(g)
    return Image.fromarray(arr)


def prep_b_gray(img):
    """降噪 + 对比度 + 锐化，但不做 Otsu 二值化（保留灰度给引擎）。"""
    big = _scale(img)
    g = ImageOps.grayscale(big)
    g = g.filter(ImageFilter.GaussianBlur(0.8))
    g = ImageOps.autocontrast(g, cutoff=1)
    g = g.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=0))
    return g


PREPS = {
    "current": prep_current,
    "gray": prep_gray,
    "b_gray": prep_b_gray,
    "b_std": prep_b_std,
}


# ---------------------------------------------------------------- 单样本识别

def recognize_one(loop, engine, img, prep_name, invert=False):
    proc = PREPS[prep_name](img)
    if invert:
        proc = ImageOps.invert(proc)
    t0 = time.perf_counter()
    text = loop.run_until_complete(_recognize_bytes(engine, _png_bytes(proc)))
    ms = (time.perf_counter() - t0) * 1000
    tokens, _ = extract_tokens(text, digit_mode=True)
    return text or "", tokens, ms, proc


def run_sample(loop, engine, img, save_dir=None, base_name=""):
    """正反相都跑（实验对照）。返回 {prep: {text, tokens, ms, text_inv, ...}}"""
    out = {}
    for name in PREPS:
        text, tokens, ms, proc = recognize_one(loop, engine, img, name, invert=False)
        text_inv, tokens_inv, ms_inv, proc_inv = "", [], 0.0, None
        # 实验阶段反相也跑一遍对照；主程序口径仍是“正相无 token 才反相”
        text_inv, tokens_inv, ms_inv, proc_inv = recognize_one(loop, engine, img, name, invert=True)
        if save_dir:
            proc.save(os.path.join(save_dir, "%s_%s_正相.png" % (base_name, name)))
            proc_inv.save(os.path.join(save_dir, "%s_%s_反相.png" % (base_name, name)))
        out[name] = {
            "text": text, "tokens": tokens, "ms": ms,
            "text_inv": text_inv, "tokens_inv": tokens_inv, "ms_inv": ms_inv,
        }
    return out


def collect_images(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                for n in names:
                    if n.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")):
                        files.append(os.path.join(root, n))
        elif os.path.isfile(p):
            files.append(p)
    return sorted(files)


def main():
    ap = argparse.ArgumentParser(description="OCR 预处理 A/B 对比（纯本地 WinRT）")
    ap.add_argument("paths", nargs="+", help="图片文件或目录")
    ap.add_argument("--region", help="x,y,w,h，整屏截图时裁 ROI")
    ap.add_argument("--target", default="", help="标注正确值（仅供对照）")
    ap.add_argument("--out", default="")
    ap.add_argument("--save-prep", action="store_true", help="保存各档预处理中间图到 中间图/")
    args = ap.parse_args()

    ensure_ocr()
    engine = OCR_MOD["OcrEngine"].try_create_from_user_profile_languages()
    if engine is None:
        print("错误：系统没有可用的 OCR 语言包")
        sys.exit(1)

    region = None
    if args.region:
        region = [int(x) for x in args.region.split(",")]
        if len(region) != 4:
            print("错误：--region 格式应为 x,y,w,h")
            sys.exit(1)

    files = collect_images(args.paths)
    if not files:
        print("未找到图片")
        sys.exit(1)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    save_dir = None
    if args.save_prep:
        save_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "OCR样本", "中间图")
        os.makedirs(save_dir, exist_ok=True)

    rows = []
    print("=" * 90)
    for f in files:
        img = Image.open(f).convert("RGB")
        if region:
            x, y, w, h = region
            img = img.crop((x, y, x + w, y + h))
        base_name = os.path.splitext(os.path.basename(f))[0]
        print(f"\n样本: {os.path.basename(f)}  尺寸={img.size}  标注目标={args.target or '—'}")
        res = run_sample(loop, engine, img, save_dir=save_dir, base_name=base_name)
        rows.append((f, img.size, args.target, res))
        for name in PREPS:
            r = res[name]
            inv = "  | 反相: %r %s (%.1fms)" % (r["text_inv"], r["tokens_inv"], r["ms_inv"]) if r["tokens_inv"] else ""
            print("  [%-8s] 原文=%r tokens=%s (%.1fms)%s" %
                  (name, r["text"], r["tokens"], r["ms"], inv))

    loop.close()

    # 写结果 md
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "OCR对比结果.md")
    lines = [
        "# OCR 预处理 A/B 对比结果",
        "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "- 引擎：本机 WinRT OcrEngine（纯本地，未调用在线模型）",
        f"- 样本数：{len(rows)}",
        "",
        "| 样本 | 尺寸 | 标注目标 | 档位 | 正相原文 | tokens | 反相原文 | 正相耗时ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for f, size, target, res in rows:
        for name in PREPS:
            r = res[name]
            lines.append("| %s | %dx%d | %s | %s | %r | %s | %r | %.1f |" % (
                os.path.basename(f), size[0], size[1], target or "—", name,
                r["text"], ",".join(r["tokens"]) or "—", r["text_inv"], r["ms"]))
    with open(out, "w", encoding="utf-8") as fp:
        fp.write("\n".join(lines))
    print("\n" + "=" * 90)
    print("结果表已写入：", out)


if __name__ == "__main__":
    main()

"""Create a non-generative reading copy of an exam crop; preserve source coordinates."""
import argparse
from io import BytesIO
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageCms, ImageFilter, ImageOps


def _tone_curve(luma, mask, strength):
    histogram = luma.histogram(mask=mask)
    total = sum(histogram)
    if not total:
        return list(range(256))
    low_target, high_target = total * .005, total * .995
    end = low = 0
    high = 255
    for value, count in enumerate(histogram):
        end += count
        if end < low_target:
            low = value + 1
        if end >= high_target:
            high = value
            break
    if high - low < 16:
        return list(range(256))
    # Limit the gain, even for a very flat specimen. Keep gradations in both tails.
    gain = min(strength, 255 / (high - low))
    mid = (low + high) / 2
    low_out = max(low * .45, mid + (low - mid) * gain)
    high_out = min(high + (255 - high) * .55, mid + (high - mid) * gain)
    result = []
    for x in range(256):
        if x < low:
            y = low_out * x / low
        elif x > high:
            y = high_out + (255 - high_out) * (x - high) / (255 - high)
        else:
            y = low_out + (high_out - low_out) * (x - low) / (high - low)
        result.append(round(y))
    return result


def enhance_crop(image, *, kind="photo", scale=2):
    """Return a sharpened view in display orientation. Geometric scale is uniform."""
    if kind not in {"photo", "linework"} or scale not in (1, 2, 3, 4):
        raise ValueError("请选择 photo 或 linework，并指定 1 至 4 的整数倍率。")
    frame = ImageOps.exif_transpose(image)
    alpha = frame.convert("RGBA").getchannel("A") if "A" in frame.getbands() or "transparency" in frame.info else None
    gray16 = frame.mode.startswith("I;16")
    display = frame.convert("I").point(lambda n: n * (1 / 257)).convert("L") if gray16 else frame
    rgb = display.convert("RGB")
    if frame.info.get("icc_profile"):
        native = display if display.mode in {"L", "RGB", "CMYK", "LAB"} else rgb
        try:
            rgb = ImageCms.profileToProfile(native, ImageCms.ImageCmsProfile(BytesIO(frame.info["icc_profile"])),
                                            ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError):
            # An invalid embedded profile must not prevent reading the underlying pixels.
            pass
    y, cb, cr = rgb.convert("YCbCr").split()
    mask = alpha.point(lambda a: 255 if a >= 64 else 0) if alpha is not None else None
    linework = kind == "linework"
    y = y.point(_tone_curve(y, mask, 1.6 if linework else 1.28))
    # Unsharp masking only acts on luminance at native scale. Bound light/dark halos.
    sharpened = y.filter(ImageFilter.UnsharpMask(radius=.85, percent=115 if linework else 75, threshold=3))
    limit = 22 if linework else 12
    sharpened = ImageChops.lighter(y.point(lambda n: max(0, n - limit)),
                                   ImageChops.darker(y.point(lambda n: min(255, n + limit)), sharpened))
    out = Image.merge("YCbCr", (sharpened, cb, cr)).convert("RGB")
    if gray16 or frame.mode in {"1", "L", "LA"}:
        out = sharpened
    if alpha is not None:
        out.putalpha(alpha)
    # Large crops retain their native resolution; avoid a redundant giant preview.
    factor = min(scale, max(1, math.sqrt(16_000_000 / (frame.width * frame.height))))
    size = (max(1, int(frame.width * factor)), max(1, int(frame.height * factor)))
    return out.resize(size, Image.Resampling.LANCZOS) if size != out.size else out


def main():
    parser = argparse.ArgumentParser(description="为模糊题图生成独立的清晰化 PNG。")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--kind", choices=["photo", "linework"], default="photo")
    parser.add_argument("--scale", type=int, choices=[1, 2, 3, 4], default=2)
    args = parser.parse_args()
    output = args.output or args.source.with_name(args.source.stem + ".clear.png")
    if output.suffix.lower() != ".png" or output.resolve() == args.source.resolve():
        parser.error("输出须为独立的 PNG 文件。")
    with Image.open(args.source) as frame:
        result = enhance_crop(frame, kind=args.kind, scale=args.scale)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output, format="PNG")
    print(f"{output}  {result.width} × {result.height}")


if __name__ == "__main__":
    main()

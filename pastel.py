#!/usr/bin/env python3
"""
pastel_mean.py — mean RGB of an image, de-weighting low-saturation pixels,
returned as a light pastel shade.

Low-saturation pixels are not hard-cut: each pixel's weight is its
saturation raised to --sat-power (default 2), so grey/near-white/near-black
pixels contribute almost nothing while the saturated pixels dominate the
mean. --sat-threshold remains as a hard floor (pixels below it get zero
weight). Transparent pixels (alpha < 50%) are always excluded.

Usage:
    python pastel_mean.py photo.jpg
    python pastel_mean.py photo.png --sat-threshold 0.25 --pastel 0.55
    python pastel_mean.py photo.jpg --sat-power 4      # ignore greys harder
    python pastel_mean.py photo.jpg --json
    python pastel_mean.py photo.jpg --no-pastel        # raw mean only
"""
import argparse, json, sys
import numpy as np
from PIL import Image


def rgb_to_hsv(rgb: np.ndarray) -> np.ndarray:
    """Vectorised RGB->HSV; input (...,3) in [0,1], output H,S,V in [0,1]."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc, minc = rgb.max(-1), rgb.min(-1)
    c = maxc - minc
    v = maxc
    s = np.where(maxc > 0, c / np.maximum(maxc, 1e-12), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        rc, gc, bc = (maxc - r) / c, (maxc - g) / c, (maxc - b) / c
    h = np.zeros_like(maxc)
    h = np.where(maxc == r, bc - gc, h)
    h = np.where(maxc == g, 2.0 + rc - bc, h)
    h = np.where(maxc == b, 4.0 + gc - rc, h)
    h = (h / 6.0) % 1.0
    return np.stack([h, s, v], -1)


def to_hex(u8) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(int(round(x)) for x in u8))


def main() -> int:
    p = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("image")
    p.add_argument("--sat-threshold", type=float, default=0.10,
                   help="hard floor: pixels with saturation below this get zero weight (0..1)")
    p.add_argument("--sat-power", type=float, default=2.0,
                   help="weight = saturation ** this; higher ignores low-sat pixels harder")
    p.add_argument("--pastel", type=float, default=0.50,
                   help="blend mean toward white: 0=raw mean, 1=white")
    p.add_argument("--no-pastel", action="store_true")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    try:
        img = Image.open(args.image)
    except Exception as e:
        print(f"error: cannot open {args.image!r}: {e}", file=sys.stderr)
        return 2

    # Palette ("P") images must go through RGBA: converting P->RGB maps
    # palette indices >= 16 to black, silently corrupting the image.
    has_alpha = (img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
                 or img.mode == "P")
    arr = np.asarray(img.convert("RGBA" if has_alpha else "RGB"), float) / 255.0
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, -1)
        has_alpha = False

    rgb = arr[..., :3]
    keep = arr[..., 3] >= 128 / 255 if has_alpha else np.ones(arr.shape[:2], bool)
    flat = rgb.reshape(-1, 3)[keep.reshape(-1)]

    sat = rgb_to_hsv(flat)[:, 1]
    weights = np.where(sat >= args.sat_threshold,
                       np.maximum(sat, 0.0) ** args.sat_power, 0.0)
    fallback = bool(weights.sum() == 0)
    if fallback:
        weights = np.ones_like(sat)

    mean = (flat * weights[:, None]).sum(0) / weights.sum()  # [0,1]
    mean_u8 = np.clip(np.round(mean * 255), 0, 255)
    pastel = mean_u8 if args.no_pastel else \
        np.clip(np.round(mean * 255 * (1 - args.pastel) + 255 * args.pastel), 0, 255)

    n_above = int((sat >= args.sat_threshold).sum())
    out = {
        "mean_rgb": [int(x) for x in mean_u8], "mean_hex": to_hex(mean_u8),
        "pastel_rgb": [int(x) for x in pastel], "pastel_hex": to_hex(pastel),
        "pixels_above_threshold": n_above, "pixels_opaque": int(len(flat)),
        "fallback_to_all": fallback,
    }
    if args.json:
        print(json.dumps(out, indent=2)); return 0

    print(f"pixels above threshold : {n_above:,} / {len(flat):,} "
          f"(low-saturation pixels de-weighted to ~0)"
          + (" — FALLBACK: none above threshold, used all" if fallback else ""))
    print(f"raw mean    : {out['mean_rgb']}  {out['mean_hex']}")
    if not args.no_pastel:
        print(f"pastel      : {out['pastel_rgb']}  {out['pastel_hex']}  "
              f"({args.pastel:.0%} toward white)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

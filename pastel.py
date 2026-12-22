""" Generates the list of icon means that should be copied to bottom of activities.js
    it computes the means for all images referred to in activities.js
"""

import json
import re
from pathlib import Path
import numpy as np
from PIL import Image


def extract_image_paths(js_text: str) -> list[str]:
    """Extract unique image filenames from img/img2 fields in activities.js."""
    matches = re.findall(r'\bimg2?\s*:\s*["\']([^"\']+)["\']', js_text)
    return list(dict.fromkeys(matches))


def luminance_bt601(rgb: np.ndarray) -> float:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def extract_opaque_mask_and_rgb(im: Image.Image, alpha_threshold: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Return (rgb_array, opaque_mask) without compositing transparent pixels onto white/black."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        arr = np.asarray(rgba, dtype=np.float64)
        opaque_mask = arr[:, :, 3] >= alpha_threshold
        rgb_im = Image.fromarray(arr[:, :, :3].astype(np.uint8), mode="RGB")
        return np.asarray(rgb_im, dtype=np.float64), opaque_mask

    rgb_im = im.convert("RGB")
    arr = np.asarray(rgb_im, dtype=np.float64)
    opaque_mask = np.ones(arr.shape[:2], dtype=bool)
    return arr, opaque_mask


def saturated_mean_rgb(
    rgb_arr: np.ndarray,
    opaque_mask: np.ndarray,
    min_saturation: float = 0.15,
) -> np.ndarray:
    """Compute mean RGB over opaque pixels with HSV saturation >= min_saturation."""
    rgb_im = Image.fromarray(np.clip(np.round(rgb_arr), 0, 255).astype(np.uint8), mode="RGB")
    hsv = np.asarray(rgb_im.convert("HSV"), dtype=np.float64)
    saturation = hsv[:, :, 1] / 255.0

    flat_rgb = rgb_arr.reshape(-1, 3)
    flat_opaque = opaque_mask.reshape(-1)
    flat_sat = saturation.reshape(-1)

    if np.any(flat_opaque):
        opaque_rgb = flat_rgb[flat_opaque]
        sat_mask = flat_sat[flat_opaque] >= min_saturation
        if np.any(sat_mask):
            return opaque_rgb[sat_mask].mean(axis=0)
        return opaque_rgb.mean(axis=0)

    # Fallback only if an image is 100% transparent
    return flat_rgb.mean(axis=0)


def desaturate_toward_gray(rgb: np.ndarray, factor: float = 0.5) -> np.ndarray:
    """Blend RGB toward its own luminance-matched neutral gray so high targets don't clip."""
    factor = max(0.0, min(1.0, factor))
    luma = luminance_bt601(rgb)
    gray = np.array([luma, luma, luma], dtype=np.float64)
    return (1.0 - factor) * rgb + factor * gray


def rgb_to_luminance_target(
    mean_rgb: np.ndarray,
    target_luma: float = 200.0,
    desaturate: float = 0.55,
    max_saturation: float = 0.35,
) -> list[int]:
    """Desaturate/cap saturation, then shift luminance toward target_luma without hard-pinning."""
    rgb = desaturate_toward_gray(mean_rgb, factor=desaturate)

    # Optional HSV saturation cap so strongly skewed colors (like bmvc2002.gif) stay pastel
    if max_saturation is not None:
        pil_px = Image.fromarray(
            np.clip(np.round(rgb), 0, 255).astype(np.uint8)[None, None, :],
            mode="RGB",
        )
        hsv = np.asarray(pil_px.convert("HSV"), dtype=np.float64).copy()
        hsv[0, 0, 1] = min(hsv[0, 0, 1], max_saturation * 255.0)
        rgb = np.asarray(
            Image.fromarray(hsv.astype(np.uint8), mode="HSV").convert("RGB"),
            dtype=np.float64,
        )[0, 0]

    # Adjust luminance by shifting along gray rather than multiplying raw channels
    current_luma = luminance_bt601(rgb)
    delta_luma = target_luma - current_luma
    shifted = rgb + delta_luma

    # If shifting pushes above 255, blend toward white (255) to preserve hue & brightness
    max_val = float(np.max(shifted))
    if max_val > 255.0:
        min_val = float(np.min(shifted))
        if 255.0 - min_val > 1e-6:
            t = (max_val - 255.0) / (max_val - min_val)
            shifted = (1.0 - t) * shifted + t * 255.0

    # If shifting pushes below 0, blend toward black (0)
    min_val = float(np.min(shifted))
    if min_val < 0.0:
        max_val = float(np.max(shifted))
        if max_val > 1e-6:
            t = (-min_val) / max_val
            shifted = (1.0 - t) * shifted

    return [int(round(max(0.0, min(255.0, c)))) for c in shifted]


def compute_activity_means(
    activities_js_path: Path,
    base_dir: Path,
    target_luma: float = 200.0,
    min_saturation: float = 0.15,
    desaturate: float = 0.55,
    max_saturation: float = 0.35,
    alpha_threshold: int = 1,
) -> dict[str, list[int]]:
    js_text = activities_js_path.read_text(encoding="utf-8")
    paths = extract_image_paths(js_text)
    means: dict[str, list[int]] = {}

    for rel_path in paths:
        img_path = base_dir / rel_path
        if not img_path.exists():
            print(f"Warning: missing image {img_path}", flush=True)
            continue

        with Image.open(img_path) as im:
            rgb_arr, opaque_mask = extract_opaque_mask_and_rgb(im, alpha_threshold=alpha_threshold)
            mean_rgb = saturated_mean_rgb(
                rgb_arr,
                opaque_mask=opaque_mask,
                min_saturation=min_saturation,
            )
            means[rel_path] = rgb_to_luminance_target(
                mean_rgb,
                target_luma=target_luma,
                desaturate=desaturate,
                max_saturation=max_saturation,
            )

    return dict(sorted(means.items()))


def main() -> None:
    root = Path(".")
    means = compute_activity_means(
        activities_js_path=root / "activities.js",
        base_dir=root,
        target_luma=220.0,
        min_saturation=0.5,
        desaturate=0.55,
        max_saturation=0.5,
        alpha_threshold=1,
    )

    entries = [f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'))}" for k, v in means.items()]
    print("window.ACTIVITY_MEANS = {")
    print(",\n".join(entries))
    print("};")


if __name__ == "__main__":
    main()
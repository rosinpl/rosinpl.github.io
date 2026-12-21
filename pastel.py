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


def saturated_mean_rgb(rgb_im: Image.Image, min_saturation: float = 0.15) -> np.ndarray:
    """Compute mean RGB over pixels with HSV saturation >= min_saturation."""
    hsv = np.asarray(rgb_im.convert("HSV"), dtype=np.float64)
    saturation = hsv[:, :, 1] / 255.0

    rgb = np.asarray(rgb_im, dtype=np.float64).reshape(-1, 3)
    mask = (saturation.reshape(-1) >= min_saturation)

    if np.any(mask):
        return rgb[mask].mean(axis=0)

    # Fallback if the image has no sufficiently saturated pixels (e.g., pure grayscale)
    return rgb.mean(axis=0)


def scale_rgb_to_luminance(mean_rgb: np.ndarray, target_luma: float = 222.0) -> list[int]:
    """Scale an RGB mean vector so its BT.601 luminance matches target_luma."""
    current_luma = luminance_bt601(mean_rgb)
    if current_luma <= 1e-6:
        return [int(round(target_luma))] * 3

    scale = target_luma / current_luma
    scaled = mean_rgb * scale

    max_val = float(np.max(scaled))
    if max_val > 255.0:
        scaled = scaled * (255.0 / max_val)

    return [int(round(max(0.0, min(255.0, c)))) for c in scaled]


def compute_activity_means(
    activities_js_path: Path,
    base_dir: Path,
    target_luma: float = 222.0,
    min_saturation: float = 0.15,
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
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                rgb_im = Image.alpha_composite(bg, rgba).convert("RGB")
            else:
                rgb_im = im.convert("RGB")

            mean_rgb = saturated_mean_rgb(rgb_im, min_saturation=min_saturation)
            means[rel_path] = scale_rgb_to_luminance(mean_rgb, target_luma=target_luma)

    return dict(sorted(means.items()))


def main() -> None:
    root = Path(".")
    means = compute_activity_means(
        activities_js_path=root / "activities.js",
        base_dir=root,
        target_luma=222.0,
        min_saturation=0.15,
    )

    entries = [f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'))}" for k, v in means.items()]
    print("window.ACTIVITY_MEANS = {")
    print(",\n".join(entries))
    print("};")


if __name__ == "__main__":
    main()

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


@dataclass
class QualityMetrics:
    width: int
    height: int
    mean_brightness: float
    contrast_std: float
    sharpness_score: float
    estimated_skew_deg: float
    is_low_quality: bool


def assess_image_quality(img: Image.Image) -> QualityMetrics:
    """Measure brightness, contrast, blur/sharpness, and small skew to guide preprocessing."""
    gray = ImageOps.grayscale(img)
    arr = np.asarray(gray, dtype=np.float32)

    mean_brightness = float(np.mean(arr))
    contrast_std = float(np.std(arr))
    dynamic_range = float(np.percentile(arr, 99) - np.percentile(arr, 1))

    # Laplacian-like variance approximation for sharpness (pure numpy, fast)
    if arr.shape[0] >= 3 and arr.shape[1] >= 3:
        lap = (
            -4.0 * arr[1:-1, 1:-1]
            + arr[:-2, 1:-1]
            + arr[2:, 1:-1]
            + arr[1:-1, :-2]
            + arr[1:-1, 2:]
        )
        sharpness_score = float(np.var(lap))
    else:
        sharpness_score = 0.0

    skew_deg = estimate_skew_angle(gray)
    # Use dynamic_range so clean sparse-text white pages aren't mistaken for low-contrast scans
    is_low_quality = (
        dynamic_range < 140.0
        or mean_brightness < 85.0
        or abs(skew_deg) > 1.5
        or min(img.size) < 700
        or (sharpness_score < 60.0 and dynamic_range < 200.0)
    )

    return QualityMetrics(
        width=img.width,
        height=img.height,
        mean_brightness=round(mean_brightness, 2),
        contrast_std=round(contrast_std, 2),
        sharpness_score=round(sharpness_score, 2),
        estimated_skew_deg=round(skew_deg, 2),
        is_low_quality=is_low_quality,
    )


def estimate_skew_angle(gray_img: Image.Image, max_angle: float = 10.0, step: float = 1.0) -> float:
    """Estimate small document rotation via horizontal projection variance."""
    # Downscale for speed
    w, h = gray_img.size
    scale = min(1.0, 500.0 / max(w, h, 1))
    small = gray_img.resize(
        (max(32, int(w * scale)), max(32, int(h * scale))),
        Image.Resampling.BILINEAR,
    )
    arr = np.asarray(small, dtype=np.float32)
    threshold = float(np.mean(arr)) - 0.3 * float(np.std(arr))
    binary = (arr < threshold).astype(np.uint8) * 255
    bin_img = Image.fromarray(binary)

    best_angle = 0.0
    best_score = -1.0
    angle = -max_angle
    while angle <= max_angle + 1e-6:
        rotated = bin_img.rotate(angle, resample=Image.Resampling.NEAREST, fillcolor=0)
        proj = np.sum(np.asarray(rotated, dtype=np.float32), axis=1)
        score = float(np.var(proj))
        if score > best_score:
            best_score = score
            best_angle = angle
        angle += step
    return best_angle


def preprocess_for_ocr(
    img: Image.Image,
    aggressive: bool = False,
) -> Tuple[Image.Image, QualityMetrics]:
    """
    Enhance scanned / poor-quality images before OCR:
    1. Respect EXIF orientation & convert to RGB/grayscale
    2. Upscale low-resolution images
    3. Deskew if tilted > 1.5 degrees
    4. Denoise (median filter), auto-contrast, sharpen
    5. Optional adaptive thresholding (aggressive mode for very noisy/faded scans)
    """
    img = ImageOps.exif_transpose(img)
    metrics = assess_image_quality(img)

    work = ImageOps.grayscale(img)

    # Upscale small scans so OCR engines can resolve small invoice fonts
    min_dim = min(work.size)
    if min_dim < 1000:
        scale = min(2.5, 1200.0 / max(min_dim, 1))
        work = work.resize(
            (int(work.width * scale), int(work.height * scale)),
            Image.Resampling.LANCZOS,
        )

    # Deskew tilted scans
    if abs(metrics.estimated_skew_deg) > 1.5:
        work = work.rotate(
            metrics.estimated_skew_deg,
            resample=Image.Resampling.BICUBIC,
            expand=True,
            fillcolor=255,
        )

    # Denoise speckle / scanner noise
    if metrics.is_low_quality or aggressive:
        work = work.filter(ImageFilter.MedianFilter(size=3))

    # Normalize contrast & brightness
    work = ImageOps.autocontrast(work, cutoff=1)
    if metrics.contrast_std < 45.0 or aggressive:
        work = ImageEnhance.Contrast(work).enhance(1.5)

    # Mild sharpening for slightly blurred scans
    if metrics.sharpness_score < 200.0 or aggressive:
        work = work.filter(ImageFilter.UnsharpMask(radius=1.5, percent=140, threshold=3))

    # Otsu-style adaptive binarization in aggressive pass
    if aggressive:
        arr = np.asarray(work, dtype=np.uint8)
        thresh = _otsu_threshold(arr)
        binary = np.where(arr > thresh, 255, 0).astype(np.uint8)
        work = Image.fromarray(binary)

    return work.convert("RGB"), metrics


def _otsu_threshold(gray_arr: np.ndarray) -> int:
    hist, _ = np.histogram(gray_arr.ravel(), bins=256, range=(0, 256))
    total = gray_arr.size
    if total == 0:
        return 128
    sum_total = float(np.dot(np.arange(256), hist))
    sum_b = 0.0
    weight_b = 0.0
    max_var = -1.0
    threshold = 128
    for i in range(256):
        weight_b += float(hist[i])
        if weight_b == 0:
            continue
        weight_f = total - weight_b
        if weight_f == 0:
            break
        sum_b += float(i * hist[i])
        mean_b = sum_b / weight_b
        mean_f = (sum_total - sum_b) / weight_f
        between_var = weight_b * weight_f * (mean_b - mean_f) ** 2
        if between_var > max_var:
            max_var = between_var
            threshold = i
    return threshold

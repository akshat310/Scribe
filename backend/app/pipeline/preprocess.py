"""Page clean-up before layout detection and OCR: perspective correction for
photographed pages, deskew, noise reduction and contrast normalisation.
All of this is classical OpenCV -- no model involved."""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np


def _order_quad(pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array(
        [pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
        dtype=np.float32,
    )


def _detect_page_quad(gray: np.ndarray) -> np.ndarray | None:
    h, w = gray.shape[:2]
    scale = 800.0 / max(h, w)
    small = cv2.resize(gray, None, fx=scale, fy=scale) if scale < 1 else gray.copy()
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]
    area_small = small.shape[0] * small.shape[1]
    for c in contours:
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4 and cv2.contourArea(approx) > 0.25 * area_small:
            quad = approx.reshape(4, 2).astype(np.float32)
            if scale < 1:
                quad /= scale
            return quad
    return None


def perspective_correct(bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """Flatten a photographed page. Only warps when the frame really looks
    like a document on a background -- on a flatbed scan the strongest
    quad is the printed table border, and warping to it would crop the
    header row away."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    quad = _detect_page_quad(gray)
    if quad is None:
        return bgr, False
    h, w = gray.shape[:2]
    pts = _order_quad(quad)
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillConvexPoly(mask, pts.astype(np.int32), 255)
    if float((mask > 0).mean()) > 0.92:
        return bgr, False
    inside, outside = gray[mask > 0], gray[mask == 0]
    if outside.size < 0.02 * h * w:
        return bgr, False
    brightness_gap = float(inside.mean()) - float(outside.mean())
    if not (brightness_gap > 25.0 or float(outside.std()) > 45.0):
        return bgr, False
    tl, tr, br, bl = pts
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    if width < 200 or height < 200:
        return bgr, False
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                   dtype=np.float32)
    m = cv2.getPerspectiveTransform(pts, dst)
    return cv2.warpPerspective(bgr, m, (width, height), flags=cv2.INTER_CUBIC), True


def estimate_skew(gray: np.ndarray) -> float:
    edges = cv2.Canny(gray, 60, 180, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 360, threshold=120,
                            minLineLength=max(60, gray.shape[1] // 6), maxLineGap=20)
    if lines is None or len(lines) == 0:
        return 0.0
    angles = []
    for x1, y1, x2, y2 in lines[:, 0]:
        if x2 == x1:
            continue
        ang = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        if -45 < ang < 45:
            angles.append(ang)
    return float(np.median(angles)) if angles else 0.0


def deskew(bgr: np.ndarray, max_correction: float = 20.0) -> tuple[np.ndarray, float]:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    angle = estimate_skew(gray)
    if abs(angle) < 0.15 or abs(angle) > max_correction:
        return bgr, 0.0
    h, w = bgr.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(bgr, m, (nw, nh), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE), float(angle)


def estimate_noise(gray: np.ndarray) -> float:
    kernel = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float32)
    conv = cv2.filter2D(gray.astype(np.float32), -1, kernel)
    return float(np.abs(conv).mean() * np.sqrt(np.pi / 2) / 6.0)


def denoise(bgr: np.ndarray) -> tuple[np.ndarray, str]:
    """Cheapest filter that will do, chosen by measured noise."""
    sigma = estimate_noise(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
    if sigma < 1.2:
        return bgr, "none"
    if sigma > 6.0:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        small = cv2.resize(l, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        small = cv2.fastNlMeansDenoising(small, None, 7, 7, 21)
        l = cv2.resize(small, (l.shape[1], l.shape[0]), interpolation=cv2.INTER_CUBIC)
        return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR), "nlm"
    return cv2.bilateralFilter(bgr, 5, 45, 45), "bilateral"


def enhance_contrast(bgr: np.ndarray) -> np.ndarray:
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(l)
    return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)


def remove_ruling_lines(gray: np.ndarray) -> np.ndarray:
    """Erase printed horizontal/vertical rules so handwriting stands alone."""
    inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                cv2.THRESH_BINARY_INV, 25, 12)
    h, w = gray.shape[:2]
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 12), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 12)))
    horiz = cv2.morphologyEx(inv, cv2.MORPH_OPEN, hk)
    vert = cv2.morphologyEx(inv, cv2.MORPH_OPEN, vk)
    lines = cv2.dilate(cv2.bitwise_or(horiz, vert), np.ones((3, 3), np.uint8))
    cleaned = gray.copy()
    cleaned[lines > 0] = 255
    return cleaned


def prepare_crop(crop_bgr: np.ndarray, strip_lines: bool = True) -> np.ndarray:
    """Normalise one cell crop before it goes to a recogniser."""
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY) if crop_bgr.ndim == 3 else crop_bgr
    if strip_lines:
        gray = remove_ruling_lines(gray)
    gray = cv2.bilateralFilter(gray, 5, 45, 45)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    if gray.shape[0] < 48:
        scale = 48.0 / max(gray.shape[0], 1)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.copyMakeBorder(gray, 6, 6, 8, 8, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def ink_ratio(crop_bgr: np.ndarray) -> float:
    """Fraction of dark pixels once printed rules are removed -- used to skip
    blank cells without running any model on them."""
    if crop_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY) if crop_bgr.ndim == 3 else crop_bgr
    gray = remove_ruling_lines(gray)
    # Ignore a thin border so a slightly misaligned grid line does not count.
    m = max(2, int(0.06 * min(gray.shape)))
    inner = gray[m:-m or None, m:-m or None]
    if inner.size == 0:
        return 0.0
    inv = cv2.adaptiveThreshold(inner, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                cv2.THRESH_BINARY_INV, 31, 15)
    return float((inv > 0).mean())


def run(bgr: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    report: dict[str, Any] = {}
    out, warped = perspective_correct(bgr)
    report["perspective_corrected"] = warped
    out, angle = deskew(out)
    report["deskew_deg"] = round(angle, 2)
    out, filt = denoise(out)
    report["denoise"] = filt
    out = enhance_contrast(out)
    report["size"] = [int(out.shape[1]), int(out.shape[0])]
    return out, report

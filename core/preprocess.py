"""Subtitle-region preprocessing for OCR."""
import cv2
import numpy as np


def to_gray(bgr, scale: float = 2.0, contrast: float = 1.6):
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if scale and scale != 1.0:
        g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if contrast and contrast != 1.0:
        g = cv2.convertScaleAbs(g, alpha=contrast, beta=-(contrast - 1.0) * 128)
    return g


def thresh(gray, mode: str = "otsu"):
    if mode == "otsu":
        _, out = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return out
    th = int(np.clip(gray.mean() * 0.85, 40, 200))
    return ((gray > th) * 255).astype(np.uint8)


def bgr_from_gray(gray) -> np.ndarray:
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def variants(bgr, scale: float = 2.0, contrast: float = 1.6, invert: bool = False):
    """Yield (name, BGR image) candidates, cheapest/most-likely first."""
    g = to_gray(bgr, scale, contrast)
    if invert:
        g = 255 - g
    yield "gray", bgr_from_gray(g)
    yield "otsu", bgr_from_gray(thresh(g, "otsu"))
    yield "adapt", bgr_from_gray(cv2.adaptiveThreshold(
        g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10))

"""Detect the '首领，欢迎回来！' summary dialog and locate its '确定' button (1600×900 base)."""

import cv2
import numpy as np

from autoclash.vision.ocr import has_text


RED_BANNER = (250, 72, 1350, 150)
TITLE_REGION = (538, 78, 1062, 150)
BUTTON_SEARCH = (562, 625, 1038, 838)


def _has_red_banner(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in RED_BANNER)
    banner = frame[top:bottom, left:right]
    if not banner.size:
        return False
    hsv = cv2.cvtColor(banner, cv2.COLOR_BGR2HSV)
    red = ((hsv[:, :, 0] <= 10) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 110) & (hsv[:, :, 2] >= 80)
    return float(red.mean()) >= 0.70


def _find_green_button(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in BUTTON_SEARCH)
    search = frame[top:bottom, left:right]
    if not search.size:
        return None
    hsv = cv2.cvtColor(search, cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 35)
        & (hsv[:, :, 0] <= 75)
        & (hsv[:, :, 1] >= 100)
        & (hsv[:, :, 2] >= 110)
    ).astype(np.uint8)
    contours, _ = cv2.findContours(green, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        logical_w = width / scale
        logical_h = height / scale
        if not (125 <= logical_w <= 262 and 50 <= logical_h <= 106):
            continue
        if float(green[y:y + height, x:x + width].mean()) < 0.75:
            continue
        area = width * height
        if best is None or area > best[0]:
            best = (area, left + x, top + y, width, height)
    return best[1:] if best is not None else None


def detect_welcome_back(frame):
    """Return the (x, y) center of '确定' when the welcome-back dialog is visible."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    scale = width / 1600
    if not _has_red_banner(frame, scale):
        return None
    button = _find_green_button(frame, scale)
    if button is None:
        return None
    gx, gy, gw, gh = button
    tx1, ty1, tx2, ty2 = (round(value * scale) for value in TITLE_REGION)
    if not has_text(frame[ty1:ty2, tx1:tx2], '欢迎回来', exact=False):
        return None
    pad_x = round(gw * 0.25)
    pad_y = round(gh * 0.22)
    if not has_text(frame[gy + pad_y:gy + gh - pad_y, gx + pad_x:gx + gw - pad_x], '确定'):
        return None
    return gx + gw // 2, gy + gh // 2

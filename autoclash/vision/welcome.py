"""Detect the '首领，欢迎回来！' summary dialog and locate its '确定' button (1600×900 base)."""

import cv2

from autoclash.vision._common import crop_scaled, frame_scale, hsv_red_mask
from autoclash.vision.ocr import has_text


RED_BANNER = (250, 72, 1350, 150)
TITLE_REGION = (538, 78, 1062, 150)
BUTTON_SEARCH = (562, 625, 1038, 838)


def _has_red_banner(frame, scale):
    banner = crop_scaled(frame, RED_BANNER, scale)
    if not banner.size:
        return False
    hsv = cv2.cvtColor(banner, cv2.COLOR_BGR2HSV)
    red = hsv_red_mask(hsv, min_sat=110, min_val=80)
    return (cv2.countNonZero(red) / (banner.shape[0] * banner.shape[1])) >= 0.70


def _find_green_button(frame, scale):
    left, top = round(BUTTON_SEARCH[0] * scale), round(BUTTON_SEARCH[1] * scale)
    search = crop_scaled(frame, BUTTON_SEARCH, scale)
    if not search.size:
        return None
    hsv = cv2.cvtColor(search, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (35, 100, 110), (75, 255, 255))
    contours, _ = cv2.findContours(green, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        logical_w = width / scale
        logical_h = height / scale
        if not (125 <= logical_w <= 262 and 50 <= logical_h <= 106):
            continue
        if (cv2.countNonZero(green[y:y + height, x:x + width]) / (width * height)) < 0.75:
            continue
        area = width * height
        if best is None or area > best[0]:
            best = (area, left + x, top + y, width, height)
    return best[1:] if best is not None else None


def detect_welcome_back(frame):
    """Return the (x, y) center of '确定' when the welcome-back dialog is visible."""
    scale = frame_scale(frame)
    if scale is None or not _has_red_banner(frame, scale):
        return None
    button = _find_green_button(frame, scale)
    if button is None:
        return None
    gx, gy, gw, gh = button
    if not has_text(crop_scaled(frame, TITLE_REGION, scale), '欢迎回来', exact=False):
        return None
    pad_x = round(gw * 0.25)
    pad_y = round(gh * 0.22)
    if not has_text(frame[gy + pad_y:gy + gh - pad_y, gx + pad_x:gx + gw - pad_x], '确定'):
        return None
    return gx + gw // 2, gy + gh // 2

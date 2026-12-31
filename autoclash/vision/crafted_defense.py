"""Detect the '精工防御阶段已结束！' popup and locate its '继续' button (1600×900 base)."""

import cv2

from autoclash.vision._common import color_coverage, crop_scaled, frame_scale
from autoclash.vision.ocr import has_text


PANEL_INTERIOR = (375, 265, 1225, 650)
TITLE_REGION = (560, 180, 1040, 250)
BODY_REGION = (380, 480, 1220, 580)
BUTTON_SEARCH = (620, 620, 980, 795)


def _has_dialog_panel(frame, scale):
    panel = crop_scaled(frame, PANEL_INTERIOR, scale)
    if not panel.size:
        return False
    hsv = cv2.cvtColor(panel, cv2.COLOR_BGR2HSV)
    return color_coverage(hsv, (0, 0, 200), (179, 30, 255)) >= 0.70


def _find_continue_button(frame, scale):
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
        if not (180 <= logical_w <= 320 and 65 <= logical_h <= 130):
            continue
        if (cv2.countNonZero(green[y:y + height, x:x + width]) / (width * height)) < 0.75:
            continue
        area = width * height
        if best is None or area > best[0]:
            best = (area, left + x, top + y, width, height)
    return best[1:] if best is not None else None


def detect_crafted_defense_dialog(frame):
    """Return the (x, y) center of '继续' when the crafted-defense phase-end dialog is visible."""
    scale = frame_scale(frame)
    if scale is None or not _has_dialog_panel(frame, scale):
        return None
    button = _find_continue_button(frame, scale)
    if button is None:
        return None
    if not (
        has_text(crop_scaled(frame, TITLE_REGION, scale), '精工防御', exact=False)
        or has_text(crop_scaled(frame, BODY_REGION, scale), '精制阶段', '精制台', exact=False)
    ):
        return None
    gx, gy, gw, gh = button
    pad_x = round(gw * 0.22)
    pad_y = round(gh * 0.22)
    if not has_text(frame[gy + pad_y:gy + gh - pad_y, gx + pad_x:gx + gw - pad_x], '继续'):
        return None
    return gx + gw // 2, gy + gh // 2

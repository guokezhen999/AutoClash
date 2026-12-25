"""Detect the optional '可以更新啦！' prompt and return a dismiss point outside the dialog."""

import cv2

from autoclash.vision._common import color_coverage, crop_scaled, frame_scale
from autoclash.vision.ocr import has_text


PANEL_INTERIOR = (435, 225, 1165, 500)
TITLE_REGION = (580, 245, 1020, 325)
UPDATE_BUTTON = (660, 520, 940, 635)
# Outside the dialog window (x=408..1192, y=204..688) and clear of all HUD buttons.
DISMISS_POINT = (800, 80)


def _has_update_panel(frame, scale):
    panel = crop_scaled(frame, PANEL_INTERIOR, scale)
    if not panel.size:
        return False
    hsv = cv2.cvtColor(panel, cv2.COLOR_BGR2HSV)
    return color_coverage(hsv, (0, 0, 200), (179, 30, 255)) >= 0.70


def _has_update_button(frame, scale):
    button = crop_scaled(frame, UPDATE_BUTTON, scale)
    if not button.size:
        return False
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    return color_coverage(hsv, (35, 100, 110), (75, 255, 255)) >= 0.65


def detect_update_dialog(frame):
    """Return an outside-window (x, y) dismiss point when the update dialog is visible."""
    scale = frame_scale(frame)
    if scale is None or not _has_update_panel(frame, scale) or not _has_update_button(frame, scale):
        return None
    if not has_text(crop_scaled(frame, TITLE_REGION, scale), '可以更新', exact=False):
        return None
    if not has_text(crop_scaled(frame, UPDATE_BUTTON, scale), '更新'):
        return None
    return round(DISMISS_POINT[0] * scale), round(DISMISS_POINT[1] * scale)

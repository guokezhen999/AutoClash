"""Detect the optional '可以更新啦！' prompt and return a dismiss point outside the dialog."""

import cv2

from autoclash.vision.ocr import has_text


PANEL_INTERIOR = (435, 225, 1165, 500)
TITLE_REGION = (580, 245, 1020, 325)
UPDATE_BUTTON = (660, 520, 940, 635)
# Outside the dialog window (x=408..1192, y=204..688) and clear of all HUD buttons.
DISMISS_POINT = (800, 80)


def _has_update_panel(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in PANEL_INTERIOR)
    panel = frame[top:bottom, left:right]
    if not panel.size:
        return False
    hsv = cv2.cvtColor(panel, cv2.COLOR_BGR2HSV)
    cream = (hsv[:, :, 1] <= 30) & (hsv[:, :, 2] >= 200)
    return float(cream.mean()) >= 0.70


def _has_update_button(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in UPDATE_BUTTON)
    button = frame[top:bottom, left:right]
    if not button.size:
        return False
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 35)
        & (hsv[:, :, 0] <= 75)
        & (hsv[:, :, 1] >= 100)
        & (hsv[:, :, 2] >= 110)
    )
    return float(green.mean()) >= 0.65


def detect_update_dialog(frame):
    """Return an outside-window (x, y) dismiss point when the update dialog is visible."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    scale = width / 1600
    if not _has_update_panel(frame, scale) or not _has_update_button(frame, scale):
        return None
    tx1, ty1, tx2, ty2 = (round(value * scale) for value in TITLE_REGION)
    if not has_text(frame[ty1:ty2, tx1:tx2], '可以更新', exact=False):
        return None
    bx1, by1, bx2, by2 = (round(value * scale) for value in UPDATE_BUTTON)
    if not has_text(frame[by1:by2, bx1:bx2], '更新'):
        return None
    return round(DISMISS_POINT[0] * scale), round(DISMISS_POINT[1] * scale)

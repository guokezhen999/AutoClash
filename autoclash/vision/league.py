"""Detect the league overview popup and locate its top-right close button."""

import cv2

from autoclash.vision.ocr import has_text


CLOSE_BUTTON_REGION = (1516, 62, 1576, 120)
CLOSE_BUTTON = (1545, 91)
LEAGUE_TAB_REGION = (300, 72, 475, 122)
TOWN_HALL_TAB_REGION = (720, 72, 875, 122)
TOP_CLANS_TAB_REGION = (1120, 72, 1295, 122)


def _has_close_button(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in CLOSE_BUTTON_REGION)
    button = frame[top:bottom, left:right]
    if not button.size:
        return False
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    red = (
        ((hsv[:, :, 0] <= 10) | (hsv[:, :, 0] >= 170))
        & (hsv[:, :, 1] >= 120)
        & (hsv[:, :, 2] >= 110)
    )
    white = (hsv[:, :, 1] <= 40) & (hsv[:, :, 2] >= 210)
    return float(red.mean()) >= 0.35 and float(white.mean()) >= 0.08


def detect_league_dialog(frame):
    """Return the (x, y) center of the top-right 'X' button when the league dialog is visible."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    scale = width / 1600
    if not _has_close_button(frame, scale):
        return None
    lx1, ly1, lx2, ly2 = (round(value * scale) for value in LEAGUE_TAB_REGION)
    if not has_text(frame[ly1:ly2, lx1:lx2], '联赛概况', exact=False):
        return None
    tx1, ty1, tx2, ty2 = (round(value * scale) for value in TOWN_HALL_TAB_REGION)
    cx1, cy1, cx2, cy2 = (round(value * scale) for value in TOP_CLANS_TAB_REGION)
    if not (
        has_text(frame[ty1:ty2, tx1:tx2], '大本营', exact=False)
        or has_text(frame[cy1:cy2, cx1:cx2], '顶级部', exact=False)
    ):
        return None
    return round(CLOSE_BUTTON[0] * scale), round(CLOSE_BUTTON[1] * scale)
